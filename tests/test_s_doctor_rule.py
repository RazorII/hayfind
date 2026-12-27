"""test_s_doctor_rule.py: doctor warns whenever collect would alert, by collect's own rule, on /usr/bin/python3 (3.9).

    scripts/run-tests.sh test_s_doctor_rule

collect._alert_reason is the one rule collect's alerts and doctor's reader check both read. So:
- a files root the probe leaves out while it reads the others (one that isn't there, or can't be listed) warns in
  doctor (exit 0) exactly when collect sends its root-missing alert, naming each such root by its place in roots
  (its first entry there, a duplicate or another spelling of it counted as an entry) and its last path part, never
  the path, with the fix for what the probe found there; with every root there the row is ok and collect sends
  nothing;
- doctor writes nothing then: the event lines the probe would log (which name the root) are kept in memory;
- in raw mode (HAYFIND_APPLE_RAW=1: the copies the index job makes with /bin/cp) a Notes copy that isn't there while
  the index holds a note warns with the permission alert's own words and fix, as collect alerts; while the index
  holds none it stays info, as collect sends nothing;
- doctor reads rows a writer still holds in the index's write-ahead log: through the -shm when it is there (a
  writer that runs, or one that was killed), writing none of the index's files and leaving the writer free to
  commit and checkpoint beside it; a new index whose rows are all in its WAL gives its zone; a WAL holding rows with
  no -shm beside it is read through the main file alone, no -shm is made, and an index_read line says the newest
  rows may be missing, while the zone row of a new index whose zone is in that WAL alone says so instead of sending
  the owner to migrate; with no such WAL there is no such line.

Every run is a subprocess on this interpreter with a temp HOME and temp state (test_s_doctor's world, stand-ins for
tmutil and launchctl); a writer that holds the index open is a subprocess on it too, so its SQLite is the one doctor
runs on. test_v_doctor_rule runs the same tests on the venv's Python. stdlib only.
"""
from __future__ import annotations

import hashlib
import json
import os
import select
import signal
import subprocess
import sys
import unittest

from _harness import SRC, require_temp_home   # noqa: E402

require_temp_home("test_s_doctor_rule")

from test_s_doctor_missing_root import Home, INDEXED_TEXT, ROOT_TEXT   # noqa: E402

FDA = "Full Disk Access may have dropped for /usr/bin/python3 or /bin/bash"
FDA_FIX = "grant /bin/bash Full Disk Access, then prove it from launchd (launchd_proof)"
MISSING_FIX = "make the folder (or mount its volume), or take it out of roots"
DENIED_FIX = ("let this account list it (Full Disk Access for /bin/bash, or the folder's permissions), or take it "
              "out of roots")
LEFT_OUT = ", so collect leaves %s out, keeping %s documents, and alerts (at most once a day) until it is fixed; it " \
           "reads the other roots (needs full_disk_access)"

# Run with the world's environment: a writer that opens the index (making it when there is none), stops its own
# checkpoints, stores one invented document (id and source the second and third arguments) and keeps the index
# open, so the row stays in the WAL. On stdin: "add ID SOURCE" stores another, "checkpoint" runs a TRUNCATE
# checkpoint; each answers one line.
HOLD = r"""
import sys
sys.path.insert(0, sys.argv[1])
from hayfind import common as C
db = C.open_index()
db.execute("PRAGMA wal_autocheckpoint=0")
when = "2026-01-01T00:00:00+00:00"
def add(doc_id, source):
    db.execute("INSERT INTO documents(doc_id, source, title, born, content_hash, source_key, first_seen, last_seen) "
               "VALUES (?, ?, 'x', ?, 'h', 'k', ?, ?)", (doc_id, source, when, when, when))
    db.commit()
add(sys.argv[2], sys.argv[3])
print("ready", flush=True)
for line in sys.stdin:
    cmd = line.split()
    if cmd[0] == "add":
        add(cmd[1], cmd[2])
        print("added", flush=True)
    elif cmd[0] == "checkpoint":
        print("checkpoint %s" % ",".join(map(str, db.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone())),
              flush=True)
"""


def sha(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


class World(Home):
    def state_files(self):
        """Every file and folder under the state folder: (size, mtime, inode, sha256) of each file, so a write of
        any kind (an event line, a -shm made or touched) shows."""
        out = {}
        for dp, dns, fns in os.walk(self.state):
            for n in dns + fns:
                p = os.path.join(dp, n)
                st = os.lstat(p)
                out[os.path.relpath(p, self.state)] = ((st.st_size, st.st_mtime_ns, st.st_ino, sha(p))
                                                       if os.path.isfile(p) else "folder")
        return out

    def index_files(self):
        return {n: v for n, v in self.state_files().items() if n.startswith("index.db")}

    def collect(self, prof, **env):
        r = self.hf("collect", "--json", HAYFIND_PROFILE=prof, **env)
        self.case.assertNotIn("Traceback", r.stderr)
        return r.returncode, json.loads(r.stdout)

    def hold(self, prof, doc_id, source):
        """A writer holding `doc_id` in the index's WAL (HOLD), on this interpreter; stopped at cleanup."""
        p = subprocess.Popen([sys.executable, "-I", "-B", "-c", HOLD, str(SRC), doc_id, source],
                             env=self.env(HAYFIND_PROFILE=prof), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE, text=True, cwd=self.root)
        self.case.addCleanup(self._stop, p)
        self.case.assertEqual(self.answer(p, 60), "ready")
        return p

    def answer(self, p, timeout=10):
        ready, _, _ = select.select([p.stdout], [], [], timeout)
        if not ready:
            raise AssertionError("the writer didn't answer within %s s" % timeout)
        return p.stdout.readline().strip()

    def ask(self, p, line, timeout=10):
        p.stdin.write(line + "\n")
        p.stdin.flush()
        return self.answer(p, timeout)

    @staticmethod
    def _stop(p):
        if p.poll() is None:
            p.kill()
        p.wait()
        for f in (p.stdin, p.stdout, p.stderr):
            f.close()

    def kill(self, p):
        """The writer killed: its -wal and -shm stay as they were, and no checkpoint runs."""
        p.send_signal(signal.SIGKILL)
        p.wait()


class TestRootsLeftOut(unittest.TestCase):
    def setUp(self):
        self.w = World(self)

    def assert_agrees(self, prof, subject, kind="root-missing"):
        """Collect's alert, the one the rule names: exit 0 (the run goes on), the alert's kind and subject."""
        rc, res = self.w.collect(prof)
        self.assertEqual((rc, res["ok"], res["access.file"]), (0, True, "ok"), res)
        alerts = self.w.alerts()
        self.assertEqual([(a[0], a[1].split(": ", 1)[-1]) for a in alerts], [(kind, subject)], alerts)

    def test_a_later_root_that_isnt_there(self):
        here, gone = self.w.folder("root-here"), self.w.path("root-gone")
        prof = self.w.with_roots(here, gone)
        rc, c, out = self.w.doctor(HAYFIND_PROFILE=prof)
        row = c["reader.file"]
        self.assertEqual((rc, out["ok"], row["level"], row["hint"]), (0, True, "warn", MISSING_FIX), row)
        self.assertEqual(row["message"], "root 2 of 2 (.../root-gone) isn't there" + LEFT_OUT % ("it", "its"))
        self.assertNotIn(gone, json.dumps(out))                 # its last path part only, never the path
        self.assertNotIn(ROOT_TEXT, row["message"])
        self.assert_agrees(prof, "collect couldn't reach 1 of its folders")

    def test_the_first_root_isnt_there_and_a_later_one_is(self):
        gone, here = self.w.path("root-first-gone"), self.w.folder("root-later-here")
        prof = self.w.with_roots(gone, here)
        rc, c, out = self.w.doctor(HAYFIND_PROFILE=prof)
        row = c["reader.file"]
        self.assertEqual((rc, row["level"]), (0, "warn"), row)
        self.assertTrue(row["message"].startswith("root 1 of 2 (.../root-first-gone) isn't there, so collect"), row)
        self.assertNotIn(gone, json.dumps(out))
        self.assert_agrees(prof, "collect couldn't reach 1 of its folders")

    def test_two_of_three_named_each(self):
        here = self.w.folder("root-a-here")
        b, c3 = self.w.path("root-b-gone"), self.w.path("root-c-gone")
        prof = self.w.with_roots(here, b, c3)
        rc, c, out = self.w.doctor(HAYFIND_PROFILE=prof)
        row = c["reader.file"]
        self.assertEqual((rc, row["level"], row["hint"]), (0, "warn", MISSING_FIX), row)
        self.assertEqual(row["message"], "root 2 of 3 (.../root-b-gone) isn't there; root 3 of 3 (.../root-c-gone) "
                         "isn't there" + LEFT_OUT % ("them", "their"))
        self.assertEqual(len([r for r in out["checks"] if r["id"] == "reader.file"]), 1)
        self.assert_agrees(prof, "collect couldn't reach 2 of its folders")

    def test_a_root_listed_twice_is_named_by_its_first_entry(self):
        here, gone = self.w.folder("root-here"), self.w.path("root-gone")
        prof = self.w.with_roots(here, gone, gone)
        rc, c, out = self.w.doctor(HAYFIND_PROFILE=prof)
        row = c["reader.file"]
        self.assertEqual((rc, row["level"], row["hint"]), (0, "warn", MISSING_FIX), row)
        self.assertEqual(row["message"], "root 2 of 3 (.../root-gone) isn't there" + LEFT_OUT % ("it", "its"))
        self.assertNotIn(gone, json.dumps(out))
        self.assert_agrees(prof, "collect couldn't reach 1 of its folders")

    def test_a_root_spelled_two_ways_is_named_by_its_own_entry(self):
        here, gone = self.w.folder("root-here"), self.w.path("root-deep-gone")
        prof = self.w.with_roots(here + "/", here, gone + "/")
        rc, c, out = self.w.doctor(HAYFIND_PROFILE=prof)
        row = c["reader.file"]
        self.assertEqual((rc, row["level"], row["hint"]), (0, "warn", MISSING_FIX), row)
        self.assertEqual(row["message"], "root 3 of 3 (.../root-deep-gone) isn't there" + LEFT_OUT % ("it", "its"))
        self.assertNotIn(gone, json.dumps(out))
        self.assert_agrees(prof, "collect couldn't reach 1 of its folders")

    def test_a_later_root_that_cant_be_listed(self):
        if os.geteuid() == 0:
            self.skipTest("root lists any folder")
        here, shut = self.w.folder("root-here"), self.w.folder("root-shut", mode=0)
        prof = self.w.with_roots(here, shut)
        rc, c, out = self.w.doctor(HAYFIND_PROFILE=prof)
        row = c["reader.file"]
        self.assertEqual((rc, row["level"], row["hint"]), (0, "warn", DENIED_FIX), row)
        self.assertEqual(row["message"], "root 2 of 2 (.../root-shut) can't be listed" + LEFT_OUT % ("it", "its"))
        self.assertNotIn(shut, json.dumps(out))
        self.assert_agrees(prof, "collect can't read 1 of its folders", "folder-denied")

    def test_one_missing_and_one_unlisted_give_both_fixes(self):
        if os.geteuid() == 0:
            self.skipTest("root lists any folder")
        here, gone, shut = self.w.folder("root-here"), self.w.path("root-gone"), self.w.folder("root-shut", mode=0)
        rc, c, _ = self.w.doctor(HAYFIND_PROFILE=self.w.with_roots(here, gone, shut))
        row = c["reader.file"]
        self.assertEqual(row["hint"], MISSING_FIX + "; " + DENIED_FIX, row)
        self.assertTrue(row["message"].startswith("root 2 of 3 (.../root-gone) isn't there; root 3 of 3 "
                                                  "(.../root-shut) can't be listed, so collect leaves them out"), row)

    def test_every_root_there_is_ok_and_collect_sends_nothing(self):
        prof = self.w.with_roots(self.w.folder("root-a"), self.w.folder("root-b"))
        rc, c, out = self.w.doctor(HAYFIND_PROFILE=prof)
        self.assertEqual((rc, c["reader.file"]["level"]), (0, "ok"), c["reader.file"])
        self.assertNotIn("index_read", c)
        rc, res = self.w.collect(prof)
        self.assertEqual((rc, res["ok"], res["access.file"]), (0, True, "ok"), res)
        self.assertEqual(self.w.alerts(), [])

    def test_doctor_writes_nothing_and_logs_no_event(self):
        prof = self.w.with_roots(self.w.folder("root-here"), self.w.path("root-gone"))
        self.w.add_doc(prof, "file:a.md", "file")
        before = self.w.state_files()
        rc, c, _ = self.w.doctor(HAYFIND_PROFILE=prof)
        self.assertEqual((rc, c["reader.file"]["level"]), (0, "warn"))
        self.assertEqual(self.w.state_files(), before)

    def test_the_text_report(self):
        r = self.w.hf("doctor", HAYFIND_PROFILE=self.w.with_roots(self.w.folder("root-here"), self.w.path("root-gone")))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("warn reader.file: root 2 of 2 (.../root-gone) isn't there, so collect leaves it out", r.stdout)
        self.assertIn("fix: " + MISSING_FIX, r.stdout)
        self.assertTrue(r.stdout.rstrip().splitlines()[-1].startswith("doctor: OK"), r.stdout)
        self.assertNotIn(self.w.path("root-gone"), r.stdout)


class TestRawCopy(unittest.TestCase):
    def setUp(self):
        self.w = World(self)
        self.prof = self.w.with_roots(self.w.folder("root-here"), sources={"apple_notes": True})

    def test_a_copy_that_isnt_there_warns_as_the_permission_alert(self):
        self.w.add_doc(self.prof, "note:n-1", "note")
        rc, c, out = self.w.doctor(HAYFIND_PROFILE=self.prof, HAYFIND_APPLE_RAW="1")
        row = c["reader.note"]
        self.assertEqual((rc, out["ok"], row["level"], row["hint"]), (0, True, "warn", FDA_FIX), row)
        self.assertEqual(row["message"], "the copy the index job makes of it with /bin/cp isn't there "
                         "(HAYFIND_APPLE_RAW=1): %s, so every collect fails until it is fixed (needs full_disk_access)"
                         % FDA)
        self.assertNotIn(INDEXED_TEXT, row["message"])
        rc, res = self.w.collect(self.prof, HAYFIND_APPLE_RAW="1")
        self.assertEqual((rc, res["access.note"]), (6, "missing"))
        (kind, subject, body), = self.w.alerts()
        self.assertEqual((kind, subject.split(": ", 1)[-1]), ("permission", "collect couldn't read note"))
        self.assertIn("\n%s.\n" % FDA, body)                    # the same words as doctor's row

    def test_without_raw_mode_it_is_the_indexed_text(self):
        self.w.add_doc(self.prof, "note:n-1", "note")
        rc, c, _ = self.w.doctor(HAYFIND_PROFILE=self.prof)
        self.assertEqual(c["reader.note"]["level"], "warn")
        self.assertTrue(c["reader.note"]["message"].startswith(INDEXED_TEXT), c["reader.note"])

    def test_with_no_note_indexed_it_stays_info(self):
        self.w.add_doc(self.prof, "file:a.md", "file")
        rc, c, _ = self.w.doctor(HAYFIND_PROFILE=self.prof, HAYFIND_APPLE_RAW="1")
        self.assertEqual((rc, c["reader.note"]["level"]), (0, "info"), c["reader.note"])
        self.assertTrue(c["reader.note"]["message"].startswith("nothing there to read"), c["reader.note"])
        rc, res = self.w.collect(self.prof, HAYFIND_APPLE_RAW="1")
        self.assertEqual((rc, res["ok"], res["access.note"]), (0, True, "missing"), res)
        self.assertEqual(self.w.alerts(), [])


class TestWalRead(unittest.TestCase):
    """The conversations folder isn't there, so whether doctor warns for the convo reader says whether it saw a
    conversation the index holds only in its WAL."""

    def setUp(self):
        self.w = World(self)
        self.prof = self.w.with_roots(self.w.folder("root-here"))

    def convo(self):
        rc, c, out = self.w.doctor(HAYFIND_PROFILE=self.prof)
        self.assertEqual(rc, 0, json.dumps(out, indent=1))
        return c

    def test_a_writer_that_runs(self):
        self.w.add_doc(self.prof, "file:a.md", "file")          # an index that holds no conversation yet
        p = self.w.hold(self.prof, "convo:s-1", "convo")
        self.assertGreater(os.path.getsize(os.path.join(self.w.state, "index.db-wal")), 32)
        before = self.w.state_files()
        c = self.convo()
        self.assertEqual(c["reader.convo"]["level"], "warn", c["reader.convo"])
        self.assertTrue(c["reader.convo"]["message"].startswith(INDEXED_TEXT), c["reader.convo"])
        self.assertNotIn("index_read", c)
        self.assertEqual(self.w.state_files(), before)          # none of the index's files written, nothing made
        self.assertEqual(self.w.ask(p, "add convo:s-2 convo"), "added")
        self.assertEqual(self.w.ask(p, "checkpoint").split(" ")[1].split(",")[0], "0")   # not busy: no lock left

    def test_the_writer_goes_on_beside_doctors_read(self):
        from hayfind import doctor as D
        self.w.add_doc(self.prof, "file:a.md", "file")
        p = self.w.hold(self.prof, "convo:s-1", "convo")
        db, lag = D.read_index(os.path.join(self.w.state, "index.db"))
        try:
            self.assertFalse(lag)
            self.assertEqual(db.execute("SELECT 1 FROM documents WHERE source='convo' LIMIT 1").fetchone(), (1,))
            self.assertEqual(self.w.ask(p, "add convo:s-2 convo", timeout=5), "added")     # while it is open
            busy, logged, done = self.w.ask(p, "checkpoint", timeout=5).split(" ")[1].split(",")
            self.assertEqual((busy, logged), ("0", done))
        finally:
            db.close()

    def test_a_writer_that_was_killed(self):
        self.w.add_doc(self.prof, "file:a.md", "file")
        self.w.kill(self.w.hold(self.prof, "convo:s-1", "convo"))
        self.assertTrue(os.path.exists(os.path.join(self.w.state, "index.db-shm")))
        before = self.w.state_files()
        c = self.convo()
        self.assertEqual(c["reader.convo"]["level"], "warn", c["reader.convo"])
        self.assertNotIn("index_read", c)
        self.assertEqual(self.w.state_files(), before)

    def test_a_new_index_with_every_row_in_its_wal_gives_its_zone(self):
        self.w.hold(self.prof, "convo:s-1", "convo")             # the writer makes the index
        c = self.convo()
        self.assertEqual(c["zone"]["level"], "ok", c["zone"])
        self.assertTrue(c["zone"]["message"].startswith("the index's zone "), c["zone"])
        self.assertEqual(c["reader.convo"]["level"], "warn", c["reader.convo"])

    def test_a_wal_with_no_shm_is_said(self):
        self.w.add_doc(self.prof, "file:a.md", "file")
        self.w.kill(self.w.hold(self.prof, "convo:s-1", "convo"))
        os.unlink(os.path.join(self.w.state, "index.db-shm"))
        before = self.w.state_files()
        c = self.convo()
        self.assertEqual(c["reader.convo"]["level"], "info", c["reader.convo"])     # its row is in the WAL alone
        row = c["index_read"]
        self.assertEqual(row["level"], "info", row)
        self.assertIn("write-ahead log", row["message"])
        self.assertIn("may miss the newest rows", row["message"])
        self.assertEqual(self.w.state_files(), before)          # no -shm made, nothing written
        self.assertFalse(os.path.exists(os.path.join(self.w.state, "index.db-shm")))

    def test_a_new_index_all_in_its_wal_with_no_shm_isnt_sent_to_migrate(self):
        self.w.kill(self.w.hold(self.prof, "convo:s-1", "convo"))   # the writer makes the index, then is killed
        os.unlink(os.path.join(self.w.state, "index.db-shm"))
        before = self.w.state_files()
        c = self.convo()
        self.assertEqual(c["index_read"]["level"], "info", c)    # its zone is in the WAL alone
        row = c["zone"]
        self.assertEqual(row["level"], "info", row)
        self.assertNotIn("migrate", row["message"])
        self.assertNotIn("version 1", row["message"])
        self.assertIn("write-ahead log", row["message"])
        self.assertIn("(index_read)", row["message"])
        self.assertEqual(self.w.state_files(), before)

    def test_no_wal_rows_no_line(self):
        self.w.add_doc(self.prof, "file:a.md", "file")
        c = self.convo()
        self.assertNotIn("index_read", c)
        self.assertEqual(c["reader.convo"]["level"], "info", c["reader.convo"])


if __name__ == "__main__":
    unittest.main()
