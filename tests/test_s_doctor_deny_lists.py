"""test_s_doctor_deny_lists.py: doctor's deny_lists check and collect's refusal to start without its deny-lists, on
/usr/bin/python3 (3.9).

    scripts/run-tests.sh test_s_doctor_deny_lists

The guard collect reads through puts its deny-lists together from the core's lists and the DENYLIST_EXTRA literals
of the profile's plugin_paths (docs/contracts.md 4.5); a plug-in folder that can't be listed, or a plug-in whose
extras can't be used, stops it. So:
- doctor's deny_lists check is ok with no plug-in folder and with one whose extras load, and then collect starts;
- it fails (exit 3) for a folder that isn't there or can't be listed, naming the folder, with the fix "restore the
  folder or take it out of plugin_paths", for a plug-in whose extras can't be used, naming the file, with the
  plug-in's fix, and for a plug-in file that can't be read, with the fix to make it readable; with two folders,
  the fix is the first broken folder's, as the guard stops at it;
- while it fails, no reader is probed: each reader switched on warns "not probed", none reads as healthy, and with
  the deny-lists in order the readers are probed as before;
- doctor still writes nothing;
- collect then refuses in one line on stderr, exit 5, no traceback, from the command line and from hayfind-run,
  reading nothing and leaving an index as it was; a usage error is still exit 2;
- the collect module still imports, and any use of its guard raises an ImportError naming the cause.

Every run is a subprocess on this interpreter with a temp HOME and temp state (test_s_doctor's world, stand-ins for
tmutil and launchctl). test_v_doctor_deny_lists runs the same tests on the venv's Python. stdlib only.
"""
from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import subprocess
import sys
import unittest

from _harness import LIBEXEC, SRC, require_temp_home   # noqa: E402

require_temp_home("test_s_doctor_deny_lists")

from test_s_doctor import Doctor, tools    # noqa: E402

LISTING_FIX = "restore the folder or take it out of plugin_paths"
PLUGIN_FIX = "fix that plug-in's DENYLIST_EXTRA, or take its folder out of plugin_paths"
READ_FIX = "make that plug-in file readable, or take its folder out of plugin_paths"
GOOD_EXTRA = 'DENYLIST_EXTRA = {"CREDENTIAL_FILE_PARTS": ["example-token-cache"]}\n'
BAD_EXTRA = 'DENYLIST_EXTRA = {"SAFARI_ALLOWED": ["History.db"]}\n'     # a list a plug-in may not add to

IMPORT_CHECK = r"""
import json, sys
sys.path.insert(0, sys.argv[1])
from hayfind import collect as L
out = {"guard_error": None if L.GUARD_ERROR is None else type(L.GUARD_ERROR).__name__}
try:
    L.G.walk
    out["use"] = "ok"
except ImportError as e:
    out["use"] = "ImportError: " + str(e)
print(json.dumps(out))
"""


def sha(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


class Home(Doctor):
    """A set-up state folder (made under a profile with no plug-in folder), and profiles naming plug-in folders."""

    def __init__(self, case):
        super(Home, self).__init__(case)
        self.case = case
        r = self.setup("--no-deploy", HAYFIND_PROFILE=self.profile(tools(), name="plain.json"))
        case.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def folder(self, name, files=None, mode=0o700):
        p = os.path.join(self.root, name)
        os.mkdir(p, 0o700)
        for fn, text in sorted((files or {}).items()):
            with open(os.path.join(p, fn), "w") as f:
                f.write(text)
        os.chmod(p, mode)
        if mode != 0o700:
            self.case.addCleanup(os.chmod, p, 0o700)
        return p

    def with_folders(self, *folders):
        data = tools()
        data["plugin_paths"] = list(folders)
        return self.profile(data, name="plugins.json")

    def hf(self, *args, **env):
        return subprocess.run([sys.executable, "-I", "-B", str(LIBEXEC / "hayfind")] + list(args),
                              env=self.env(**env), capture_output=True, text=True, timeout=300,
                              stdin=subprocess.DEVNULL, cwd=self.root)

    def hf_run(self, *args, **env):
        return subprocess.run([sys.executable, "-I", "-B", str(LIBEXEC / "hayfind-run")] + list(args),
                              env=self.env(**env), capture_output=True, text=True, timeout=300,
                              stdin=subprocess.DEVNULL, cwd=self.root)


class TestDoctorDenyLists(unittest.TestCase):
    def setUp(self):
        self.w = Home(self)

    def check(self, prof):
        rc, c, out = self.w.doctor(HAYFIND_PROFILE=prof)
        self.assertIn("deny_lists", c, json.dumps(out, indent=1))
        return rc, c["deny_lists"], out

    def test_no_plugin_folder_is_ok(self):
        rc, row, out = self.check(self.w.with_folders())
        self.assertEqual((rc, row["level"], out["ok"]), (0, "ok", True), row)
        self.assertIn("no plug-in folder", row["message"])

    def test_a_plugin_folder_whose_extras_load_is_ok(self):
        good = self.w.folder("extras-a", {"extras.py": GOOD_EXTRA, "other.py": "X = 1\n"})
        rc, row, _ = self.check(self.w.with_folders(good))
        self.assertEqual((rc, row["level"]), (0, "ok"), row)
        self.assertIn("1 plug-in file(s)", row["message"])

    def test_a_missing_plugin_folder_fails(self):
        gone = os.path.join(self.w.root, "gone-plugins")
        rc, row, out = self.check(self.w.with_folders(gone))
        self.assertEqual((rc, row["level"], out["ok"]), (3, "fail", False), row)
        self.assertIn(gone, row["message"])
        self.assertIn("can't be listed", row["message"])
        self.assertIn("collect refuses to start", row["message"])
        self.assertEqual(row["hint"], LISTING_FIX)

    def test_a_plugin_folder_that_cant_be_listed_fails(self):
        if os.geteuid() == 0:
            self.skipTest("root lists any folder")
        shut = self.w.folder("shut-plugins", {"extras.py": GOOD_EXTRA}, mode=0)
        rc, row, _ = self.check(self.w.with_folders(shut))
        self.assertEqual((rc, row["level"]), (3, "fail"), row)
        self.assertIn(shut, row["message"])
        self.assertEqual(row["hint"], LISTING_FIX)

    def test_a_plugin_whose_extras_cant_be_used_fails_naming_the_file(self):
        bad = self.w.folder("extras-bad", {"extras.py": BAD_EXTRA})
        rc, row, _ = self.check(self.w.with_folders(bad))
        self.assertEqual((rc, row["level"]), (3, "fail"), row)
        self.assertIn(os.path.join(bad, "extras.py"), row["message"])
        self.assertEqual(row["hint"], PLUGIN_FIX)

    def test_a_plugin_that_doesnt_parse_fails(self):
        bad = self.w.folder("extras-broken", {"extras.py": "DENYLIST_EXTRA = {\n"})
        rc, row, _ = self.check(self.w.with_folders(bad))
        self.assertEqual((rc, row["level"]), (3, "fail"), row)
        self.assertEqual(row["hint"], PLUGIN_FIX)

    def test_a_plugin_file_that_cant_be_read_fails_with_the_read_fix(self):
        if os.geteuid() == 0:
            self.skipTest("root reads any file")
        plugs = self.w.folder("extras-shut-file", {"extras.py": GOOD_EXTRA})
        shut = os.path.join(plugs, "extras.py")
        os.chmod(shut, 0)
        self.addCleanup(os.chmod, shut, 0o600)
        rc, row, _ = self.check(self.w.with_folders(plugs))
        self.assertEqual((rc, row["level"]), (3, "fail"), row)
        self.assertIn(shut, row["message"])
        self.assertIn("can't be read", row["message"])
        self.assertEqual(row["hint"], READ_FIX)

    def test_no_reader_is_probed_while_it_fails(self):
        gone = os.path.join(self.w.root, "gone-plugins")
        bad = self.w.folder("extras-bad", {"extras.py": BAD_EXTRA})
        for prof in (self.w.with_folders(gone), self.w.with_folders(bad)):
            rc, c, out = self.w.doctor(HAYFIND_PROFILE=prof)
            self.assertEqual((rc, c["deny_lists"]["level"]), (3, "fail"))
            readers = dict((k, v) for k, v in c.items() if k.startswith("reader."))
            self.assertTrue(readers, json.dumps(out, indent=1))
            switched_on = 0
            for cid, row in sorted(readers.items()):
                with self.subTest(reader=cid):
                    if row["message"].startswith("off in the profile"):
                        self.assertEqual(row["level"], "info", row)
                        continue
                    switched_on += 1
                    self.assertEqual(row["level"], "warn", row)
                    self.assertTrue(row["message"].startswith("not probed: "), row)
                    self.assertIn("see deny_lists", row["message"])
            self.assertGreater(switched_on, 0, json.dumps(readers, indent=1))

    def test_readers_are_probed_when_it_passes(self):
        good = self.w.folder("extras-a", {"extras.py": GOOD_EXTRA})
        for prof in (self.w.with_folders(), self.w.with_folders(good)):
            rc, c, out = self.w.doctor(HAYFIND_PROFILE=prof)
            self.assertEqual(c["deny_lists"]["level"], "ok")
            readers = [row for cid, row in c.items() if cid.startswith("reader.")]
            self.assertTrue(readers, json.dumps(out, indent=1))
            for row in readers:
                self.assertNotIn("not probed", row["message"], row)

    def test_the_fix_is_the_first_broken_folders(self):
        good = self.w.folder("extras-a", {"extras.py": GOOD_EXTRA})
        bad = self.w.folder("extras-bad", {"extras.py": BAD_EXTRA})
        gone = os.path.join(self.w.root, "gone-plugins")
        for folders, fix, named in (((good, gone, bad), LISTING_FIX, gone), ((good, bad, gone), PLUGIN_FIX, bad)):
            with self.subTest(folders=[os.path.basename(f) for f in folders]):
                rc, row, _ = self.check(self.w.with_folders(*folders))
                self.assertEqual((rc, row["level"], row["hint"]), (3, "fail", fix), row)
                self.assertIn(named, row["message"])

    def test_the_text_report_says_blocked(self):
        prof = self.w.with_folders(os.path.join(self.w.root, "gone-plugins"))
        r = self.w.hf("doctor", HAYFIND_PROFILE=prof)
        self.assertEqual(r.returncode, 3, r.stdout + r.stderr)
        self.assertIn("fail deny_lists: the deny-lists can't be put together", r.stdout)
        self.assertIn("fix: " + LISTING_FIX, r.stdout)
        self.assertIn("doctor: BLOCKED", r.stdout)
        self.assertNotIn("Traceback", r.stdout + r.stderr)

    def test_doctor_writes_nothing(self):
        bad = self.w.folder("extras-bad", {"extras.py": BAD_EXTRA})
        prof = self.w.with_folders(bad, os.path.join(self.w.root, "gone-plugins"))
        before = self.w.listing()
        self.assertEqual(self.check(prof)[0], 3)
        self.assertEqual(self.w.listing(), before)


class TestCollectRefusal(unittest.TestCase):
    def setUp(self):
        self.w = Home(self)
        self.gone = os.path.join(self.w.root, "gone-plugins")

    def assert_refused(self, r, named):
        self.assertEqual(r.returncode, 5, r.stdout + r.stderr)
        self.assertEqual(r.stdout, "")
        lines = r.stderr.splitlines()
        self.assertEqual(len(lines), 1, r.stderr)
        self.assertTrue(lines[0].startswith("collect: refused: "), lines[0])
        self.assertIn(named, lines[0])
        self.assertIn("plugin_paths", lines[0])
        self.assertNotIn("Traceback", r.stderr)

    def test_collect_refuses_in_one_line(self):
        prof = self.w.with_folders(self.gone)
        before = self.w.listing()
        for args in (("collect",), ("collect", "--incremental"), ("collect", "--source", "page")):
            with self.subTest(args=args):
                self.assert_refused(self.w.hf(*args, HAYFIND_PROFILE=prof), self.gone)
        self.assertEqual(self.w.listing(), before)
        self.assertFalse(os.path.exists(os.path.join(self.w.state, "index.db")))

    def test_hayfind_run_collect_refuses_too(self):
        prof = self.w.with_folders(self.gone)
        self.assert_refused(self.w.hf_run("collect", "--incremental", HAYFIND_PROFILE=prof), self.gone)

    def test_a_plugin_whose_extras_cant_be_used_refuses_collect(self):
        bad = self.w.folder("extras-bad", {"extras.py": BAD_EXTRA})
        self.assert_refused(self.w.hf("collect", HAYFIND_PROFILE=self.w.with_folders(bad)),
                            os.path.join(bad, "extras.py"))

    def test_an_index_is_left_as_it_was(self):
        index = os.path.join(self.w.state, "index.db")
        db = sqlite3.connect(index)
        db.execute("CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT)")
        db.execute("INSERT INTO meta VALUES ('example', 'kept')")
        db.commit()
        db.close()
        st, digest = os.stat(index), sha(index)
        self.assert_refused(self.w.hf("collect", HAYFIND_PROFILE=self.w.with_folders(self.gone)), self.gone)
        self.assertEqual((sha(index), os.stat(index).st_mtime_ns), (digest, st.st_mtime_ns))
        self.assertEqual(sorted(n for n in os.listdir(self.w.state) if n.startswith("index.db")), ["index.db"])

    def test_a_usage_error_is_still_one(self):
        r = self.w.hf("collect", "--limit", "0", HAYFIND_PROFILE=self.w.with_folders(self.gone))
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertNotIn("Traceback", r.stderr)

    def test_doctor_and_collect_agree(self):
        good = self.w.folder("extras-a", {"extras.py": GOOD_EXTRA})
        for folders, doctor_rc in (((), 0), ((good,), 0), ((self.gone,), 3)):
            with self.subTest(folders=[os.path.basename(f) for f in folders]):
                prof = self.w.with_folders(*folders)
                rc, c, out = self.w.doctor(HAYFIND_PROFILE=prof)
                self.assertEqual(c["deny_lists"]["level"], "ok" if doctor_rc == 0 else "fail")
                r = self.w.hf("collect", HAYFIND_PROFILE=prof)
                self.assertNotIn("Traceback", r.stderr)
                if doctor_rc:
                    self.assertEqual(rc, 3)
                    self.assertEqual(r.returncode, 5, r.stderr)
                else:
                    self.assertNotEqual(r.returncode, 5, r.stderr)
                    self.assertNotIn("collect: refused", r.stderr)

    def test_the_module_imports_and_its_guard_refuses(self):
        for folders, want in (((), None), ((self.gone,), "DenyListError")):
            with self.subTest(folders=folders):
                r = subprocess.run([sys.executable, "-I", "-B", "-c", IMPORT_CHECK, str(SRC)],
                                   env=self.w.env(HAYFIND_PROFILE=self.w.with_folders(*folders)),
                                   capture_output=True, text=True, timeout=120, stdin=subprocess.DEVNULL,
                                   cwd=self.w.root)
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                got = json.loads(r.stdout)
                self.assertEqual(got["guard_error"], want)
                if want is None:
                    self.assertEqual(got["use"], "ok")
                else:
                    self.assertTrue(got["use"].startswith("ImportError: the guard can't load here"), got)
                    self.assertIn(self.gone, got["use"])


if __name__ == "__main__":
    unittest.main()
