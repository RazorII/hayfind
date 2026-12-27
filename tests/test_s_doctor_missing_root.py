"""test_s_doctor_missing_root.py: doctor and collect on a source collect counts as required while its probe finds
nothing there, on /usr/bin/python3 (3.9).

    scripts/run-tests.sh test_s_doctor_missing_root

A missing source fails every collect only when collect's own rule counts it as required (docs/contracts.md 2.4): a
root the profile names, or a source whose documents the index holds. So:
- doctor's reader row warns for it (exit 0: collect still starts and reads the rest), saying what is missing and
  the fix ("make the folder, or take it out of your folders" for a root), and never the path; a missing source collect
  skips stays info, a later root that is missing warns as collect's root-missing alert does (test_s_doctor_rule
  has the rest), and once the folder is made the row is ok;
- a convo folder that isn't there warns only once the index holds a conversation, and an index that can't be read
  warns that doctor can't tell, while the files reader still goes by its roots alone (none named: info; a missing
  one named: the root's text and fix); doctor still writes nothing;
- collect's alert for such a source keeps its kind, says what is missing and the fix and never that a permission
  dropped or may have, and names no path; a denied root keeps the permission alert as it was; both in one run give
  one alert each; once the folder is made, collect is clean and doctor agrees;
- in raw mode (HAYFIND_APPLE_RAW=1, job_steps.sh's /bin/cp copies), a Notes copy that isn't there while the index
  holds a note keeps the permission alert as it was (Full Disk Access may have dropped), since bash's lost grant
  explains it as well as a gone store.

Every run is a subprocess on this interpreter with a temp HOME and temp state (test_s_doctor's world, stand-ins for
tmutil and launchctl). test_v_doctor_missing_root runs the same tests on the venv's Python. stdlib only.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import unittest

from _harness import LIBEXEC, SRC, require_temp_home   # noqa: E402

require_temp_home("test_s_doctor_missing_root")

from test_s_doctor import Doctor, tools    # noqa: E402

ROOT_TEXT = "none of your folders is there"
ROOT_FIX = "make the folder, or take it out of your folders"
INDEXED_TEXT = "what it reads isn't there, though the index holds its documents"
UNKNOWN_TEXT = "what it reads isn't there, and the index can't be read to tell whether it holds its documents"
SOURCE_FIX = ("bring it back, or switch the source off in the profile's sources (its documents are kept, but no search "
              "finds them while it's off)")
FDA = "Full Disk Access may have dropped"

# Run with the world's environment: makes the index (its own schema) and adds one invented document, its id and
# source given as the second and third arguments.
ADD_DOC = r"""
import sys
sys.path.insert(0, sys.argv[1])
from hayfind import common as C
db = C.open_index()
when = "2026-01-01T00:00:00+00:00"
db.execute("INSERT INTO documents(doc_id, source, title, born, content_hash, source_key, first_seen, last_seen) "
           "VALUES (?, ?, 'x', ?, 'h', 'k', ?, ?)", (sys.argv[2], sys.argv[3], when, when, when))
db.commit()
db.close()
"""


class Home(Doctor):
    """A set-up state folder, and profiles naming roots and a conversations folder under the temp tree."""

    def __init__(self, case):
        super(Home, self).__init__(case)
        self.case = case
        r = self.setup("--no-deploy", HAYFIND_PROFILE=self.profile(tools(), name="plain.json"))
        case.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.projects = os.path.join(self.root, "projects-not-there")

    def path(self, name):
        return os.path.join(self.root, name)

    def folder(self, name, mode=0o700):
        p = self.path(name)
        os.mkdir(p, 0o700)
        os.chmod(p, mode)
        if mode != 0o700:
            self.case.addCleanup(os.chmod, p, 0o700)
        return p

    def with_roots(self, *roots, **extra):
        data = tools()
        data["roots"] = list(roots)
        data["readers"] = {"convo": {"projects": extra.pop("projects", self.projects)}}
        data.update(extra)
        return self.profile(data, name="roots.json")

    def hf(self, *args, **env):
        return subprocess.run([sys.executable, "-I", "-B", str(LIBEXEC / "hayfind")] + list(args),
                              env=self.env(**env), capture_output=True, text=True, timeout=300,
                              stdin=subprocess.DEVNULL, cwd=self.root)

    def add_doc(self, prof, doc_id, source):
        r = subprocess.run([sys.executable, "-I", "-B", "-c", ADD_DOC, str(SRC), doc_id, source],
                           env=self.env(HAYFIND_PROFILE=prof), capture_output=True, text=True, timeout=120,
                           stdin=subprocess.DEVNULL, cwd=self.root)
        self.case.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def add_convo(self, prof):
        self.add_doc(prof, "convo:s-1", "convo")

    def alerts(self):
        """The alerts collect raised, as the dry run keeps them: (kind, subject, body)."""
        p = os.path.join(self.state, "state", "alerts-dry.jsonl")
        if not os.path.exists(p):
            return []
        with open(p) as f:
            return [(a["kind"], a["subject"], a["body"]) for a in map(json.loads, f.read().splitlines())]

    def clear_alerts(self):
        for n in ("alerts-dry.jsonl", "alerts.json"):        # the dry log, and the debounce state
            p = os.path.join(self.state, "state", n)
            if os.path.exists(p):
                os.unlink(p)


class TestDoctorMissingRoot(unittest.TestCase):
    def setUp(self):
        self.w = Home(self)

    def reader(self, prof, name="file"):
        rc, c, out = self.w.doctor(HAYFIND_PROFILE=prof)
        self.assertIn("reader." + name, c, json.dumps(out, indent=1))
        return rc, c["reader." + name], out

    def assert_no_path(self, out, *paths):
        text = json.dumps(out)
        for p in paths:
            self.assertNotIn(os.path.basename(p), text)

    def test_a_named_root_that_is_missing_warns(self):
        gone = self.w.path("root-not-there")
        rc, row, out = self.reader(self.w.with_roots(gone))
        self.assertEqual((rc, out["ok"], row["level"]), (0, True, "warn"), row)
        self.assertTrue(row["message"].startswith(ROOT_TEXT), row)
        self.assertIn("every collect fails", row["message"])
        self.assertIn("full_disk_access", row["message"])
        self.assertEqual(row["hint"], ROOT_FIX)
        self.assertNotIn("Full Disk Access", row["message"] + row["hint"])
        self.assert_no_path(out, gone)

    def test_every_named_root_missing_warns_once(self):
        a, b = self.w.path("root-a-not-there"), self.w.path("root-b-not-there")
        rc, row, out = self.reader(self.w.with_roots(a, b))
        self.assertEqual((rc, row["level"], row["hint"]), (0, "warn", ROOT_FIX), row)
        self.assertEqual(len([c for c in out["checks"] if c["id"] == "reader.file"]), 1)
        self.assert_no_path(out, a, b)

    def test_no_root_named_is_still_info(self):
        rc, row, _ = self.reader(self.w.with_roots())
        self.assertEqual((rc, row["level"]), (0, "info"), row)
        self.assertTrue(row["message"].startswith("nothing there to read"), row)
        self.assertNotIn("hint", row)

    def test_once_the_folder_is_made_it_is_ok(self):
        root = self.w.path("root-later")
        prof = self.w.with_roots(root)
        self.assertEqual(self.reader(prof)[1]["level"], "warn")
        os.mkdir(root, 0o700)                                  # an empty folder: nothing to read yet, and no fault
        rc, row, _ = self.reader(prof)
        self.assertEqual((rc, row["level"]), (0, "ok"), row)
        with open(os.path.join(root, "a.md"), "w") as f:
            f.write("# An invented note\n\nCompost heaps and firewood.\n")
        self.assertEqual(self.reader(prof)[1]["level"], "ok")

    def test_a_later_root_that_is_missing_warns_as_collect_alerts(self):
        one = self.w.folder("root-one")
        rc, row, _ = self.reader(self.w.with_roots(one, self.w.path("root-two-not-there")))
        self.assertEqual((rc, row["level"]), (0, "warn"), row)
        self.assertTrue(row["message"].startswith("root 2 of 2 (.../root-two-not-there) isn't there"), row)
        self.assertNotIn(ROOT_TEXT, row["message"])

    def test_a_denied_root_is_as_before(self):
        if os.geteuid() == 0:
            self.skipTest("root lists any folder")
        shut = self.w.folder("root-shut", mode=0)
        rc, row, _ = self.reader(self.w.with_roots(shut))
        self.assertEqual((rc, row["level"]), (0, "warn"), row)
        self.assertTrue(row["message"].startswith("denied from this process"), row)
        self.assertIn("Full Disk Access", row["hint"])

    def test_a_missing_conversations_folder_warns_only_once_the_index_holds_one(self):
        root = self.w.folder("root-here")
        prof = self.w.with_roots(root)
        rc, row, _ = self.reader(prof, "convo")
        self.assertEqual((rc, row["level"]), (0, "info"), row)            # no index yet: holds nothing
        self.assertTrue(row["message"].startswith("nothing there to read"), row)
        self.w.add_convo(prof)
        before = self.w.listing()
        rc, row, out = self.reader(prof, "convo")
        self.assertEqual((rc, out["ok"], row["level"]), (0, True, "warn"), row)
        self.assertTrue(row["message"].startswith(INDEXED_TEXT), row)
        self.assertEqual(row["hint"], SOURCE_FIX)
        self.assertEqual(self.w.listing(), before)                       # it read the index and wrote nothing
        self.assert_no_path(out, self.w.projects)

    def test_an_index_that_cant_be_read_warns_that_it_cant_tell(self):
        prof = self.w.with_roots(self.w.folder("root-here"))
        with open(os.path.join(self.w.state, "index.db"), "wb") as f:
            f.write(b"not an index, only invented bytes\n" * 64)
        rc, row, _ = self.reader(prof, "convo")
        self.assertEqual((rc, row["level"]), (0, "warn"), row)
        self.assertTrue(row["message"].startswith(UNKNOWN_TEXT), row)
        self.assertEqual(row["hint"], SOURCE_FIX)

    def test_an_index_that_cant_be_opened_leaves_the_files_reader_to_its_roots(self):
        if os.geteuid() == 0:
            self.skipTest("root opens any file")
        here = self.w.folder("root-here")
        prof = self.w.with_roots(here)
        self.w.add_convo(prof)                                   # a real index, then one doctor can't open
        index = os.path.join(self.w.state, "index.db")
        os.chmod(index, 0)
        self.addCleanup(os.chmod, index, 0o600)
        rc, c, out = self.w.doctor(HAYFIND_PROFILE=self.w.with_roots())
        self.assertEqual((rc, c["reader.file"]["level"]), (0, "info"), c["reader.file"])
        self.assertTrue(c["reader.file"]["message"].startswith("nothing there to read"), c["reader.file"])
        self.assertEqual(c["reader.convo"]["level"], "warn", c["reader.convo"])     # the rule reads the index there
        self.assertTrue(c["reader.convo"]["message"].startswith(UNKNOWN_TEXT), c["reader.convo"])
        gone = self.w.path("root-not-there")
        rc, row, out = self.reader(self.w.with_roots(gone))
        self.assertEqual((rc, row["level"], row["hint"]), (0, "warn", ROOT_FIX), row)
        self.assertTrue(row["message"].startswith(ROOT_TEXT), row)
        self.assert_no_path(out, gone)

    def test_doctor_writes_nothing(self):
        prof = self.w.with_roots(self.w.path("root-not-there"))
        self.w.add_convo(prof)
        index = os.path.join(self.w.state, "index.db")
        before, st = self.w.listing(), os.stat(index)
        rc, c, _ = self.w.doctor(HAYFIND_PROFILE=prof)
        self.assertEqual((rc, c["reader.file"]["level"], c["reader.convo"]["level"]), (0, "warn", "warn"))
        self.assertEqual(self.w.listing(), before)
        self.assertEqual(os.stat(index).st_mtime_ns, st.st_mtime_ns)

    def test_the_text_report(self):
        r = self.w.hf("doctor", HAYFIND_PROFILE=self.w.with_roots(self.w.path("root-not-there")))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("warn reader.file: " + ROOT_TEXT, r.stdout)
        self.assertIn("fix: " + ROOT_FIX, r.stdout)
        self.assertTrue(r.stdout.rstrip().splitlines()[-1].startswith("doctor: OK"), r.stdout)
        self.assertNotIn("root-not-there", r.stdout)


class TestCollectMissingAlert(unittest.TestCase):
    def setUp(self):
        self.w = Home(self)

    def collect(self, prof, **env):
        r = self.w.hf("collect", "--json", HAYFIND_PROFILE=prof, **env)
        self.assertNotIn("Traceback", r.stderr)
        try:
            return r.returncode, json.loads(r.stdout)
        except ValueError:
            raise AssertionError("collect printed no JSON: %s %s" % (r.stdout[-2000:], r.stderr[-2000:]))

    def test_a_named_root_that_is_missing_says_so(self):
        gone = self.w.path("root-not-there")
        rc, res = self.collect(self.w.with_roots(gone))
        self.assertEqual((rc, res["ok"], res["access.file"]), (6, False, "missing"))
        alerts = self.w.alerts()
        self.assertEqual(len(alerts), 1, alerts)
        kind, subject, body = alerts[0]
        self.assertEqual(kind, "permission")                   # the kind the contracts' tests know, as before
        self.assertTrue(subject.endswith("collect couldn't find file"), subject)
        self.assertIn("file=missing", body)
        self.assertIn("file: %s: %s." % (ROOT_TEXT, ROOT_FIX), body)
        self.assertIn("\nEvery collect fails until it is fixed.\nLog: ", body)
        self.assertNotIn("permission dropped", body.lower())
        self.assertNotIn(FDA, body)
        self.assertNotIn("root-not-there", subject + body)

    def test_a_conversations_folder_the_index_held_says_so(self):
        prof = self.w.with_roots(self.w.folder("root-here"))
        self.w.add_convo(prof)
        rc, res = self.collect(prof)
        self.assertEqual((rc, res["ok"], res["access.convo"]), (6, False, "missing"))
        alerts = self.w.alerts()
        self.assertEqual([a[0] for a in alerts], ["permission"], alerts)
        self.assertTrue(alerts[0][1].endswith("collect couldn't find convo"), alerts[0][1])
        self.assertIn("convo: %s: %s." % (INDEXED_TEXT, SOURCE_FIX), alerts[0][2])
        self.assertNotIn(FDA, alerts[0][2])

    def test_a_denied_root_keeps_the_permission_alert(self):
        if os.geteuid() == 0:
            self.skipTest("root lists any folder")
        shut = self.w.folder("root-shut", mode=0)
        rc, res = self.collect(self.w.with_roots(shut))
        self.assertEqual((rc, res["ok"], res["access.file"]), (6, False, "denied"))
        alerts = self.w.alerts()
        self.assertEqual(len(alerts), 1, alerts)
        kind, subject, body = alerts[0]
        self.assertEqual(kind, "permission")
        self.assertTrue(subject.endswith("collect couldn't read file"), subject)
        self.assertIn("collect: the access probe got file=denied, so file was skipped and nothing in it was deleted.\n"
                      + FDA + " for /usr/bin/python3 or /bin/bash.\nLog: ", body)
        self.assertNotIn(ROOT_TEXT, body)

    def test_a_denied_source_and_a_missing_root_get_one_alert_each(self):
        if os.geteuid() == 0:
            self.skipTest("root lists any folder")
        shut = self.w.folder("projects-shut", mode=0)
        rc, res = self.collect(self.w.with_roots(self.w.path("root-not-there"), projects=shut))
        self.assertEqual((rc, res["access.convo"], res["access.file"]), (6, "denied", "missing"))
        alerts = sorted(self.w.alerts(), key=lambda a: a[1])
        self.assertEqual([a[0] for a in alerts], ["permission", "permission"], alerts)
        (_, find_subject, find_body), (_, read_subject, read_body) = alerts
        self.assertTrue(find_subject.endswith("collect couldn't find file"), find_subject)
        self.assertTrue(read_subject.endswith("collect couldn't read convo"), read_subject)
        self.assertIn(ROOT_TEXT, find_body)
        self.assertNotIn(FDA, find_body)
        self.assertIn("convo=denied", read_body)
        self.assertIn(FDA, read_body)
        self.assertNotIn("file=", read_body)

    def test_a_raw_copy_that_isnt_there_keeps_the_permission_alert(self):
        prof = self.w.with_roots(self.w.folder("root-here"), sources={"apple_notes": True})
        self.w.add_doc(prof, "note:n-1", "note")
        raw = os.path.join(self.w.state, "stores", "raw")
        self.assertFalse(os.path.exists(os.path.join(raw, "NoteStore.sqlite")))   # bash made no copy
        rc, res = self.collect(prof, HAYFIND_APPLE_RAW="1")
        self.assertEqual((rc, res["ok"], res["access.note"]), (6, False, "missing"))
        alerts = self.w.alerts()
        self.assertEqual(len(alerts), 1, alerts)
        kind, subject, body = alerts[0]
        self.assertEqual(kind, "permission")
        self.assertTrue(subject.endswith("collect couldn't read note"), subject)
        self.assertIn("collect: the access probe got note=missing, so note was skipped and nothing in it was deleted.\n"
                      + FDA + " for /usr/bin/python3 or /bin/bash.\nLog: ", body)
        self.assertNotIn(INDEXED_TEXT, body)
        self.assertNotIn("permission dropped", body.lower())
        self.w.clear_alerts()                                   # without raw mode, the store itself is missing
        rc, res = self.collect(prof)
        self.assertEqual((rc, res["access.note"]), (6, "missing"))
        alerts = self.w.alerts()
        self.assertEqual(len(alerts), 1, alerts)
        self.assertTrue(alerts[0][1].endswith("collect couldn't find note"), alerts[0][1])
        self.assertIn("note: %s: %s." % (INDEXED_TEXT, SOURCE_FIX), alerts[0][2])
        self.assertNotIn(FDA, alerts[0][2])

    def test_once_the_folder_is_made_collect_and_doctor_are_clean(self):
        root = self.w.path("root-later")
        prof = self.w.with_roots(root)
        rc, c, _ = self.w.doctor(HAYFIND_PROFILE=prof)
        self.assertEqual((rc, c["reader.file"]["level"]), (0, "warn"))
        self.assertEqual(self.collect(prof)[0], 6)
        os.mkdir(root, 0o700)
        self.w.clear_alerts()
        rc, res = self.collect(prof)
        self.assertEqual((rc, res["ok"], res["access.file"]), (0, True, "ok"))
        self.assertEqual(self.w.alerts(), [])
        rc, c, out = self.w.doctor(HAYFIND_PROFILE=prof)
        self.assertEqual((rc, c["reader.file"]["level"]), (0, "ok"))
        self.assertEqual([r for r in out["checks"] if r["id"].startswith("reader.") and r["level"] == "warn"], [])


if __name__ == "__main__":
    unittest.main()
