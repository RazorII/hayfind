"""test_s_doctor.py: `hayfind doctor`, on the system Python (3.9).

    scripts/run-tests.sh test_s_doctor

- a missing gitleaks stops a run (exit 3) and says how to install it; a missing pdftotext is named, with how;
- a state folder in a synced folder (its name in any letter case on a case-insensitive volume), in ~/Downloads,
  at or above the home folder, or with a socket path over 103 bytes, stops a run;
- the Time Machine exclusion is checked through the tmutil stand-in;
- a profile that names a zone whose UTC offset differs from the index's is a warning;
- every installed reader gets a line: its probe from this process and the permission it needs;
- the installed launchd jobs are checked (interpreter, logs, socket, home), and loaded through the stand-in;
- how to prove the /bin/bash grant from launchd is printed, never run;
- it writes nothing.

Every run is a subprocess on this interpreter with a temp HOME and temp state; tmutil and launchctl are stand-ins.
test_v_setup runs the same tests on the venv's Python. stdlib only.
"""
from __future__ import annotations

import json
import os
import plistlib
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest

from _harness import LIBEXEC, require_temp_home   # noqa: E402

require_temp_home("test_s_doctor")

from test_s_setup import World    # noqa: E402
from hayfind import labels         # noqa: E402
from hayfind import setup as S       # noqa: E402


class Doctor(World):
    def doctor(self, **env):
        r = subprocess.run([sys.executable, "-I", "-B", str(LIBEXEC / "hayfind"), "doctor", "--json"],
                           env=self.env(**env), capture_output=True, text=True, timeout=300,
                           stdin=subprocess.DEVNULL, cwd=self.root)
        try:
            out = json.loads(r.stdout)
        except ValueError:
            raise AssertionError("doctor printed no JSON: %s %s" % (r.stdout[-2000:], r.stderr[-2000:]))
        return r.returncode, {c["id"]: c for c in out["checks"]}, out

    def profile(self, data, name="profile.json"):
        p = os.path.join(self.root, name)
        d = {"contract": "profile", "contract_version": 1}
        d.update(data)
        with open(p, "w") as f:
            json.dump(d, f)
        return p


def tools(gitleaks="/usr/bin/true", pdftotext="/usr/bin/true", pdfinfo="/usr/bin/true"):
    return {"tools": {"gitleaks": gitleaks, "pdftotext": pdftotext, "pdfinfo": pdfinfo}}


class TestDoctor(unittest.TestCase):
    def setUp(self):
        self.w = Doctor(self)

    def ready(self, **profile):
        """A set-up state folder and a profile with every tool present (Apple's /usr/bin/true stands in)."""
        data = tools()
        data.update(profile)
        prof = self.w.profile(data)
        r = self.w.setup("--no-deploy", HAYFIND_PROFILE=prof)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return prof

    def test_a_ready_setup_passes(self):
        prof = self.ready()
        rc, c, out = self.w.doctor(HAYFIND_PROFILE=prof)
        self.assertEqual(rc, 0, json.dumps(out, indent=1))
        self.assertTrue(out["ok"])
        for cid in ("state", "state_synced", "socket_path", "time_machine", "tool.gitleaks", "tool.pdftotext"):
            self.assertEqual(c[cid]["level"], "ok", c[cid])
        self.assertIn(c["python3"]["level"], ("ok", "warn"))       # this Mac's developer tools, as they are

    def test_gitleaks_is_required(self):
        prof = self.ready(**tools(gitleaks="/nonexistent/gitleaks"))
        rc, c, out = self.w.doctor(HAYFIND_PROFILE=prof)
        self.assertEqual(rc, 3)
        self.assertFalse(out["ok"])
        self.assertEqual(c["tool.gitleaks"]["level"], "fail")
        self.assertIn("brew install gitleaks", c["tool.gitleaks"]["hint"])

    def test_a_missing_pdftotext_is_named_with_its_hint(self):
        prof = self.ready(**tools(pdftotext="/nonexistent/pdftotext"))
        rc, c, _ = self.w.doctor(HAYFIND_PROFILE=prof)
        self.assertEqual(rc, 0)
        self.assertEqual(c["tool.pdftotext"]["level"], "warn")
        self.assertIn("pdftotext is missing", c["tool.pdftotext"]["message"])
        self.assertIn("poppler", c["tool.pdftotext"]["hint"])

    def test_a_synced_state_folder_is_refused(self):
        prof = self.w.profile(tools())
        state = os.path.join(self.w.home, "Library", "Mobile Documents", "com~apple~CloudDocs", "hf")
        os.makedirs(state)
        rc, c, _ = self.w.doctor(HAYFIND_PROFILE=prof, HAYFIND_HOME=state)
        self.assertEqual(rc, 3)
        self.assertEqual(c["state_synced"]["level"], "fail")
        self.assertIn("iCloud", c["state_synced"]["message"])

    def test_a_synced_state_folder_in_other_letter_case_is_refused(self):
        if not S.ignores_case(self.w.root):
            self.skipTest("this volume tells letter case apart")
        prof = self.w.profile(tools())
        os.makedirs(os.path.join(self.w.home, "Library", "Mobile Documents", "com~apple~CloudDocs"))
        os.makedirs(os.path.join(self.w.home, "Dropbox"))
        for rel, what in (("library/mobile documents/com~apple~CloudDocs/hf", "iCloud"), ("dropbox/hf", "Dropbox"),
                          ("documents/hf", "Documents")):
            with self.subTest(rel=rel):
                rc, c, _ = self.w.doctor(HAYFIND_PROFILE=prof, HAYFIND_HOME=os.path.join(self.w.home, rel))
                self.assertEqual(rc, 3)
                self.assertEqual(c["state_synced"]["level"], "fail")
                self.assertIn(what, c["state_synced"]["message"])

    def test_a_state_folder_in_downloads_or_at_the_home_folder_is_refused(self):
        prof = self.w.profile(tools())
        for state, says in ((os.path.join(self.w.home, "Downloads", "hf"), "macOS protects"),
                            (self.w.home, "home folder"), (self.w.root, "home folder")):
            with self.subTest(state=state):
                rc, c, _ = self.w.doctor(HAYFIND_PROFILE=prof, HAYFIND_HOME=state)
                self.assertEqual(rc, 3)
                self.assertEqual(c["state_synced"]["level"], "ok")
                self.assertEqual(c["state_place"]["level"], "fail")
                self.assertIn(says, c["state_place"]["message"])
        self.ready()
        rc, c, _ = self.w.doctor(HAYFIND_PROFILE=os.path.join(self.w.root, "profile.json"))
        self.assertEqual(c["state_place"]["level"], "ok", c["state_place"])

    def test_the_socket_path_must_be_103_bytes_or_less(self):
        prof = self.w.profile(tools())
        ok = os.path.join(self.w.root, "s" * (103 - len(self.w.root) - 1 - len("/run/server-direct.sock")))
        for state, level, rc_want in ((ok, "ok", 0), (ok + "x", "fail", 3)):
            with self.subTest(n=len(state)):
                r = self.w.setup("--no-deploy", HAYFIND_PROFILE=prof, HAYFIND_HOME=ok)
                self.assertEqual(r.returncode, 0, r.stderr)
                os.makedirs(state, exist_ok=True)
                rc, c, _ = self.w.doctor(HAYFIND_PROFILE=prof, HAYFIND_HOME=state)
                self.assertEqual(c["socket_path"]["level"], level, c["socket_path"])
                if level == "fail":
                    self.assertEqual(rc, rc_want)

    def test_a_missing_state_folder_stops_a_run(self):
        prof = self.w.profile(tools())
        rc, c, _ = self.w.doctor(HAYFIND_PROFILE=prof)
        self.assertEqual(rc, 3)
        self.assertEqual(c["state"]["level"], "fail")
        self.assertEqual(c["state"]["hint"], "run `hayfind setup --no-deploy`")          # there is a profile

    def test_time_machine_through_the_stand_in(self):
        prof = self.ready()
        rc, c, _ = self.w.doctor(HAYFIND_PROFILE=prof, STUB_NOT_EXCLUDED="1")
        self.assertEqual(rc, 0)
        self.assertEqual(c["time_machine"]["level"], "warn")
        self.assertEqual(self.w.lines("tmutil.txt")[-1].split()[:2], ["isexcluded", self.w.state])

    def index_with_zone(self, zone):
        os.makedirs(self.w.state, exist_ok=True)
        db = sqlite3.connect(os.path.join(self.w.state, "index.db"))
        db.execute("CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT)")
        db.execute("INSERT OR REPLACE INTO meta VALUES ('timezone', ?)", (zone,))
        db.commit()
        db.close()

    def test_a_profile_zone_of_another_offset_is_a_warning(self):
        prof = self.ready(timezone="Etc/GMT+5")
        self.index_with_zone("Etc/GMT-3")
        before = os.stat(os.path.join(self.w.state, "index.db")).st_mtime_ns
        rc, c, _ = self.w.doctor(HAYFIND_PROFILE=prof)
        self.assertEqual(rc, 0)
        self.assertEqual(c["zone"]["level"], "warn")
        self.assertIn("Etc/GMT-3", c["zone"]["message"])
        self.assertEqual(os.stat(os.path.join(self.w.state, "index.db")).st_mtime_ns, before)
        prof = self.w.profile(dict(tools(), timezone="Etc/GMT-3"), "same.json")
        self.assertEqual(self.w.doctor(HAYFIND_PROFILE=prof)[1]["zone"]["level"], "ok")
        prof = self.w.profile(tools(), "none.json")
        self.assertEqual(self.w.doctor(HAYFIND_PROFILE=prof)[1]["zone"]["level"], "ok")

    def test_every_reader_gets_its_probe_and_permission(self):
        prof = self.ready()
        rc, c, _ = self.w.doctor(HAYFIND_PROFILE=prof)
        readers = [k for k in c if k.startswith("reader.")]
        self.assertIn("reader.convo", readers)
        self.assertIn("reader.file", readers)
        for k in readers:
            self.assertIn("needs", c[k]["message"], c[k])
        self.assertIn("full_disk_access", c["reader.file"]["message"])

    def test_the_jobs_are_checked_and_the_proof_is_only_described(self):
        prof = self.ready()
        rc, c, _ = self.w.doctor(HAYFIND_PROFILE=prof)
        for kind in labels.KINDS:
            self.assertEqual(c["job." + kind]["level"], "info", c["job." + kind])     # not installed
        r = self.w.setup("--load", "all", HAYFIND_PROFILE=prof)      # deployed: the server job's program is there
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        os.unlink(os.path.join(self.w.calls, "launchctl.txt"))
        rc, c, _ = self.w.doctor(HAYFIND_PROFILE=prof, STUB_LOADED="1")
        self.assertEqual(rc, 0)
        for kind in labels.KINDS:
            self.assertEqual(c["job." + kind]["level"], "ok", c["job." + kind])
        self.assertEqual(sorted(set(x.split()[0] for x in self.w.lines("launchctl.txt"))), ["print"])
        proof = c["launchd_proof"]["message"]
        for s in ("/bin/bash", "manual-run", "kickstart", labels.label("index"), "Operation not permitted"):
            self.assertIn(s, proof)
        p = os.path.join(self.w.home, "Library", "LaunchAgents", labels.label("index") + ".plist")
        with open(p, "rb") as f:
            d = plistlib.load(f)
        d["ProgramArguments"][0] = "/usr/bin/python3"
        with open(p, "wb") as f:
            plistlib.dump(d, f)
        rc, c, _ = self.w.doctor(HAYFIND_PROFILE=prof, STUB_LOADED="1")
        self.assertEqual(rc, 3)
        self.assertEqual(c["job.index"]["level"], "fail")
        self.assertIn("/bin/bash", c["job.index"]["message"])
        p = os.path.join(self.w.home, "Library", "LaunchAgents", labels.label("freshness") + ".plist")
        with open(p, "rb") as f:
            d = plistlib.load(f)
        d["ProgramArguments"][1] = os.path.join(self.w.root, "gone", "freshness_check.sh")
        with open(p, "wb") as f:
            plistlib.dump(d, f)
        rc, c, _ = self.w.doctor(HAYFIND_PROFILE=prof, STUB_LOADED="1")
        self.assertEqual(c["job.freshness"]["level"], "fail")
        self.assertIn("is gone", c["job.freshness"]["message"])

    def test_it_writes_nothing(self):
        prof = self.ready()
        self.index_with_zone("Etc/GMT-3")
        before = self.w.listing()
        rc, c, _ = self.w.doctor(HAYFIND_PROFILE=prof)
        self.assertEqual(self.w.listing(), before)
        rc, c, _ = self.w.doctor(HAYFIND_PROFILE=prof, HAYFIND_HOME=os.path.join(self.w.root, "gone"))
        self.assertEqual(rc, 3)
        self.assertFalse(os.path.exists(os.path.join(self.w.root, "gone")))
        self.assertEqual(self.w.listing(), before)

    def test_the_text_report(self):
        prof = self.ready(**tools(gitleaks="/nonexistent/gitleaks"))
        r = subprocess.run([sys.executable, "-I", "-B", str(LIBEXEC / "hayfind"), "doctor"],
                           env=self.w.env(HAYFIND_PROFILE=prof), capture_output=True, text=True, timeout=300,
                           cwd=self.w.root)
        self.assertEqual(r.returncode, 3)
        self.assertIn("fail tool.gitleaks: gitleaks is missing", r.stdout)
        self.assertIn("fix: brew install gitleaks", r.stdout)
        self.assertTrue(r.stdout.rstrip().splitlines()[-1].startswith("doctor: BLOCKED"))


if __name__ == "__main__":
    unittest.main()
