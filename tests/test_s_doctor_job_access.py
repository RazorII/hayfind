"""test_s_doctor_job_access.py: doctor shows beside a reader's own probe what the index job's last collect got for
it, when the two differ, on /usr/bin/python3 (3.9).

    scripts/run-tests.sh test_s_doctor_job_access

doctor probes from the process the user started, so a terminal can read a place the index job can't, and the other
way round. The job marks its collect (job_run in the runs row's stats, from _HAYFIND_JOB_RUN), and doctor reads the
newest collect row that names the job's run and holds a source's answer (access.<source>), read-only. So:
- this process ok and the job denied: warn, the row saying what the job got, with the Full Disk Access fix; a newer
  collect from a terminal (no job_run) doesn't count;
- this process denied and the job ok or evicted: ok, saying what the job got, with no fix (the job is what reads it);
- the job missing for a source the index holds: warn, with the fix of collect's missing-source alert; missing for a
  source it doesn't hold: the row's level as it was, saying what the job got;
- a reader that needs no permission, denied for the job: warn, with the row's own fix (none);
- equal answers, no job row, a newest job row without the reader (an older one with it doesn't count), an answer
  that isn't one of the contract's four words, a reader off, a reader with no probe, readers not probed (the
  deny-lists can't be put together) and no index: the row as it was;
- the page collect the job starts (collect --source page) names the job's run and holds no source's answer, so
  doctor leaves it out and reads the collect before it;
- --share keeps what the job got, which holds no name or path, and cleans the rest as before (a plug-in reader's
  name, its own words), in the text report and with --json alike; the cleaner keeps it only as the row's last
  words and only with one of the four answers;
- doctor still writes nothing.

Every run is a subprocess on this interpreter with a temp HOME and temp state (test_s_doctor's world, stand-ins for
tmutil and launchctl). The readers, run ids and texts are invented. stdlib only.
"""
from __future__ import annotations

import json
import os
import shutil
import sqlite3
import tempfile
import unittest

from _harness import require_temp_home   # noqa: E402

require_temp_home("test_s_doctor_job_access")

from test_s_doctor_missing_root import SOURCE_FIX   # noqa: E402
from test_s_doctor_rule import World as RuleWorld   # noqa: E402

FDA_FIX = "grant /bin/bash Full Disk Access, then prove it from launchd (launchd_proof)"
GOT = "; the index job's last collect got %s"
FDA = " (needs full_disk_access)"
NO_PERMISSION = " (needs no permission)"
JOB_RUN = "job-20260301-020000"
LATER_JOB_RUN = "job-20260302-020000"
READER = "quillet"                       # an invented plug-in reader
OTHER_READER = "brandock"                # another
OWN_WORDS = "stale since the tumbrel move"
# Invented plug-in readers: a probe that answers (its answer and name given), or none.
PLUGIN = '''from hayfind.registry import ReaderSpec


def scan(ctx):
    return iter(())


def probe(source, fresh=False, stats=None):
    return %r


READER = ReaderSpec(name=%r, scan=scan, probe=%s)
'''
# Run with the world's environment: makes the index (its own schema) and adds one collect runs row, its run id,
# started stamp and stats (JSON) given as the second to fourth arguments.
ADD_RUN = r"""
import sys
sys.path.insert(0, sys.argv[1])
from hayfind import common as C
db = C.open_index()
db.execute("INSERT INTO runs(run_id, kind, started, ended, ok, stats) VALUES (?, 'collect', ?, ?, 1, ?)",
           (sys.argv[2], sys.argv[3], sys.argv[3], sys.argv[4]))
db.commit()
db.close()
"""


class World(RuleWorld):
    """test_s_doctor_rule's world, with a Notes store this process reads and runs rows written into the index."""

    def __init__(self, case):
        super(World, self).__init__(case)
        self.notes_db = self.path("notes-store")
        self.runs = 0

    def notes(self, mode=0o600):
        """The Notes store there: readable (the probe answers ok) or not (mode 0: denied)."""
        with open(self.notes_db, "wb") as f:
            f.write(bytes(200))
        os.chmod(self.notes_db, mode)
        if mode != 0o600:
            self.case.addCleanup(os.chmod, self.notes_db, 0o600)

    def add_run(self, prof, stats, hour):
        """A collect runs row started on 2026-03-01 at `hour` UTC, with `stats` as its stats."""
        import subprocess
        import sys
        from _harness import SRC
        self.runs += 1
        r = subprocess.run([sys.executable, "-I", "-B", "-c", ADD_RUN, str(SRC), "collect-test-%d" % self.runs,
                            "2026-03-01T%02d:00:00+00:00" % hour, json.dumps(stats, sort_keys=True)],
                           env=self.env(HAYFIND_PROFILE=prof), capture_output=True, text=True, timeout=120,
                           stdin=subprocess.DEVNULL, cwd=self.root)
        self.case.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def job(self, prof, hour=2, run=JOB_RUN, **access):
        self.add_run(prof, dict({"access." + k: v for k, v in access.items()}, job_run=run), hour)

    def terminal(self, prof, hour=3, **access):
        self.add_run(prof, {"access." + k: v for k, v in access.items()}, hour)

    def readers(self, prof, *args, **env):
        """doctor --json's reader rows {id: row}, its exit code and its whole output."""
        r = self.hf("doctor", "--json", *args, HAYFIND_PROFILE=prof, HAYFIND_NOTES_DB=self.notes_db, **env)
        self.case.assertNotIn("Traceback", r.stderr)
        out = json.loads(r.stdout)
        return {c["id"]: c for c in out["checks"] if c["id"].startswith("reader.")}, r.returncode, out

    def text(self, prof, *args, **env):
        r = self.hf("doctor", *args, HAYFIND_PROFILE=prof, HAYFIND_NOTES_DB=self.notes_db, **env)
        self.case.assertNotIn("Traceback", r.stderr)
        return r.returncode, r.stdout

    def plug_in(self, name, answer, probe="probe"):
        folder = self.path("plugins")
        if not os.path.isdir(folder):
            os.mkdir(folder, 0o700)
        with open(os.path.join(folder, name + "_reader.py"), "w") as f:
            f.write(PLUGIN % (answer, name, probe))
        return folder


def view(row):
    return row["level"], row["message"], row.get("hint")


class JobCase(unittest.TestCase):
    def setUp(self):
        self.w = World(self)
        self.prof = self.profile()

    def profile(self, **extra):
        """A profile naming a root that is there, with Notes switched on (a profile that doesn't say keeps them
        off)."""
        extra.setdefault("sources", {"apple_notes": True})
        root = self.w.path("root-here")
        if not os.path.isdir(root):
            self.w.folder("root-here")
        return self.w.with_roots(root, **extra)

    def note(self, **env):
        rows, rc, out = self.w.readers(self.prof, **env)
        self.assertEqual(rc, 0, json.dumps(out, indent=1))
        return rows["reader.note"]


class TestTheJobGotAnother(JobCase):
    def test_this_process_ok_and_the_job_denied_warns_with_the_fda_fix(self):
        self.w.notes()
        self.w.job(self.prof, note="denied", file="ok")
        self.w.terminal(self.prof, note="ok", file="ok")        # a newer collect, from a terminal
        rows, rc, out = self.w.readers(self.prof)
        self.assertEqual((rc, out["ok"]), (0, True))
        self.assertEqual(view(rows["reader.note"]), ("warn", "ok from this process" + GOT % "denied" + FDA, FDA_FIX))
        self.assertEqual(view(rows["reader.file"]), ("ok", "ok from this process" + FDA, None))   # the same answer

    def test_this_process_denied_and_the_job_ok_or_evicted_is_ok(self):
        if os.geteuid() == 0:
            self.skipTest("root reads any file")
        self.w.notes(mode=0)
        self.assertEqual(view(self.note()), ("warn", "denied from this process" + FDA, FDA_FIX))   # as it was
        for hour, got in ((4, "ok"), (5, "evicted")):
            with self.subTest(job=got):
                self.w.job(self.prof, hour=hour, note=got)
                self.assertEqual(view(self.note()), ("ok", "denied from this process" + GOT % got + FDA, None))

    def test_the_job_missing_for_a_source_the_index_holds_warns_with_its_fix(self):
        self.w.notes()
        self.w.add_doc(self.prof, "note:n-1", "note")
        self.w.job(self.prof, note="missing")
        self.assertEqual(view(self.note()), ("warn", "ok from this process" + GOT % "missing" + FDA, SOURCE_FIX))

    def test_the_job_missing_for_a_source_the_index_doesnt_hold(self):
        self.w.notes()
        self.w.add_doc(self.prof, "file:a.md", "file")
        self.w.job(self.prof, note="missing")
        self.assertEqual(view(self.note()), ("ok", "ok from this process" + GOT % "missing" + FDA, None))

    def test_a_reader_that_needs_no_permission_denied_for_the_job(self):
        folder = self.w.plug_in(READER, "ok")
        prof = self.profile(plugin_paths=[folder])
        self.w.job(prof, **{READER: "denied"})
        rows, rc, _ = self.w.readers(prof)
        self.assertEqual(view(rows["reader." + READER]),
                         ("warn", "ok from this process" + GOT % "denied" + NO_PERMISSION, None))

    def test_the_text_report(self):
        if os.geteuid() == 0:
            self.skipTest("root reads any file")
        self.w.notes()
        self.w.job(self.prof, note="denied")
        rc, out = self.w.text(self.prof)
        self.assertEqual(rc, 0, out)
        lines = out.splitlines()
        i = lines.index("warn reader.note: ok from this process; the index job's last collect got denied (needs "
                        "full_disk_access)")
        self.assertEqual(lines[i + 1], "       fix: " + FDA_FIX)
        self.w.notes(mode=0)
        self.w.job(self.prof, hour=4, note="ok")
        rc, out = self.w.text(self.prof)
        lines = out.splitlines()
        i = lines.index("ok   reader.note: denied from this process; the index job's last collect got ok (needs "
                        "full_disk_access)")
        self.assertFalse(lines[i + 1].startswith("       fix: "), out)

    def test_doctor_writes_nothing(self):
        self.w.notes()
        self.w.job(self.prof, note="denied")
        before = self.w.state_files()
        self.assertEqual(self.note()["level"], "warn")
        self.assertEqual(self.w.state_files(), before)


class TestTheRowAsItWas(JobCase):
    AS_IT_WAS = ("ok", "ok from this process" + FDA, None)

    def test_equal_answers(self):
        self.w.notes()
        self.w.job(self.prof, note="ok")
        self.assertEqual(view(self.note()), self.AS_IT_WAS)

    def test_no_job_row(self):
        self.w.notes()
        self.w.terminal(self.prof, note="denied")              # a collect from a terminal names no job run
        self.assertEqual(view(self.note()), self.AS_IT_WAS)

    def test_the_newest_job_row_without_the_reader(self):
        self.w.notes()
        self.w.job(self.prof, hour=2, note="denied")
        self.w.job(self.prof, hour=3, run=LATER_JOB_RUN, file="ok")
        self.assertEqual(view(self.note()), self.AS_IT_WAS)

    def test_an_answer_that_isnt_one_of_the_four_words(self):
        self.w.notes()
        for hour, got in ((2, "error: x"), (3, "Denied"), (4, ""), (5, None), (6, ["denied"])):
            with self.subTest(job=got):
                self.w.job(self.prof, hour=hour, note=got)
                self.assertEqual(view(self.note()), self.AS_IT_WAS)

    def test_no_index(self):
        self.w.notes()
        index = os.path.join(self.w.state, "index.db")
        self.assertFalse(os.path.exists(index))
        self.assertEqual(view(self.note()), self.AS_IT_WAS)
        self.assertFalse(os.path.exists(index))

    def test_a_reader_off(self):
        self.w.notes()
        prof = self.profile(sources={"apple_notes": False})
        self.w.job(prof, note="denied")
        rows, rc, _ = self.w.readers(prof)
        self.assertEqual(view(rows["reader.note"]), ("info", "off in the profile" + FDA, None))

    def test_a_reader_with_no_probe(self):
        folder = self.w.plug_in(READER, "ok", probe="None")
        prof = self.profile(plugin_paths=[folder])
        self.w.job(prof, **{READER: "denied"})
        rows, rc, _ = self.w.readers(prof)
        self.assertEqual(view(rows["reader." + READER]), ("info", "no probe" + NO_PERMISSION, None))

    def test_readers_not_probed(self):
        self.w.notes()
        prof = self.profile(plugin_paths=[self.w.path("plugins-gone")])
        self.w.job(prof, note="denied", file="denied")
        rows, rc, out = self.w.readers(prof)
        self.assertEqual(rc, 3, json.dumps(out, indent=1))      # the deny-lists fail
        self.assertEqual(view(rows["reader.note"]),
                         ("warn", "not probed: the deny-lists can't be put together, so collect reads nothing (see "
                          "deny_lists)" + FDA, None))
        for cid, row in rows.items():
            self.assertNotIn("index job", row["message"], cid)


class TestThePageCollect(JobCase):
    def test_it_names_the_jobs_run_holds_no_answer_and_is_left_out(self):
        self.w.notes()
        self.w.job(self.prof, note="denied")
        r = self.w.hf("collect", "--source", "page", "--json", HAYFIND_PROFILE=self.prof,
                      HAYFIND_NOTES_DB=self.w.notes_db, _HAYFIND_JOB_RUN=LATER_JOB_RUN)
        self.assertEqual(r.returncode, 0, r.stdout[-2000:] + r.stderr[-2000:])
        db = sqlite3.connect(os.path.join(self.w.state, "index.db"))
        try:
            rows = db.execute("SELECT stats FROM runs WHERE kind='collect' ORDER BY julianday(started) DESC, "
                              "rowid DESC").fetchall()
        finally:
            db.close()
        newest = json.loads(rows[0][0])
        self.assertEqual(newest.get("job_run"), LATER_JOB_RUN, newest)
        self.assertEqual([k for k in newest if k.startswith("access.")], [], newest)
        self.assertEqual(view(self.note()), ("warn", "ok from this process" + GOT % "denied" + FDA, FDA_FIX))


class TestShare(JobCase):
    def test_what_the_job_got_is_kept_and_the_rest_cleaned(self):
        self.w.notes()
        self.w.plug_in(READER, "ok")
        folder = self.w.plug_in(OTHER_READER, OWN_WORDS)
        prof = self.profile(plugin_paths=[folder])
        self.w.job(prof, note="denied", **{READER: "denied", OTHER_READER: "ok"})
        want = sorted(["ok from this process" + GOT % "denied" + NO_PERMISSION,
                       "<text>" + GOT % "ok" + NO_PERMISSION])
        rows, rc, out = self.w.readers(prof, "--share")
        self.assertEqual(rc, 0)
        self.assertEqual(view(rows["reader.note"]), ("warn", "ok from this process" + GOT % "denied" + FDA, FDA_FIX))
        self.assertEqual(sorted(m["message"] for cid, m in rows.items() if cid.startswith("reader.plugin-")), want)
        rc, text = self.w.text(prof, "--share")
        self.assertEqual(rc, 0, text)
        self.assertIn("warn reader.note: ok from this process" + GOT % "denied" + FDA + "\n", text)
        got = sorted(line.split(": ", 1)[1] for line in text.splitlines() if " reader.plugin-" in line)
        self.assertEqual(got, want)
        for s in (READER, OTHER_READER, "tumbrel", self.w.root, self.w.home):
            self.assertNotIn(s, json.dumps(out) + text)


class TestTheCleaner(unittest.TestCase):
    """The cleaner in this process, with no profile and a plug-in reader's name it is told."""

    def setUp(self):
        from hayfind import doctor
        self.root = os.path.realpath(tempfile.mkdtemp(prefix="hf-ja-", dir="/tmp"))
        self.addCleanup(shutil.rmtree, self.root, True)
        home = os.path.join(self.root, "h")
        os.makedirs(home)
        env = {"HOME": home, "HAYFIND_HOME": os.path.join(self.root, "st"),
               "HAYFIND_PROFILE": os.path.join(self.root, "p.json")}
        with open(env["HAYFIND_PROFILE"], "w") as f:
            f.write("{}")
        self.sh = doctor.Sharer(env, None)
        self.assertEqual(self.sh.plugin(READER), "plugin-1")

    def test_rows(self):
        roots = ("root 2 of 2 (.../tumbrel) isn't there, so collect leaves it out, keeping its documents, and alerts "
                 "(at most once a day) until it is fixed; it reads the other roots")
        for raw, want in (
                ("ok from this process" + GOT % "denied" + FDA, "ok from this process" + GOT % "denied" + FDA),
                ("denied from this process" + GOT % "evicted" + FDA,
                 "denied from this process" + GOT % "evicted" + FDA),
                ("nothing there to read" + GOT % "missing" + NO_PERMISSION,
                 "nothing there to read" + GOT % "missing" + NO_PERMISSION),
                (roots + GOT % "denied" + FDA,
                 roots.replace("tumbrel", "folder") + GOT % "denied" + FDA),
                ("error: KeyError: 'tumbrel'" + GOT % "ok" + NO_PERMISSION,
                 "error: KeyError: <text>" + GOT % "ok" + NO_PERMISSION),
                (OWN_WORDS + GOT % "ok" + NO_PERMISSION, "<text>" + GOT % "ok" + NO_PERMISSION),
                (OWN_WORDS + GOT % "ok" + " and more" + NO_PERMISSION, "<text>" + NO_PERMISSION),
                (OWN_WORDS + GOT % "fine" + NO_PERMISSION, "<text>" + NO_PERMISSION),
                ("ok from this process" + GOT % "ok tumbrel" + NO_PERMISSION, "<text>" + NO_PERMISSION)):
            with self.subTest(raw=raw):
                got = self.sh.row({"level": "warn", "id": "reader." + READER, "message": raw})
                self.assertEqual((got["id"], got["message"]), ("reader.plugin-1", want))


if __name__ == "__main__":
    unittest.main()
