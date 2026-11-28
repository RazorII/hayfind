"""test_s_selftest_profile.py: the selftest gives every test file a test profile of its own.

    scripts/run-tests.sh test_s_selftest_profile

The caller's HAYFIND_PROFILE never reaches a test file: its plug-in folders and paths belong to another home
(under a test's temp HOME a ~ plug-in path points at nothing, and the guard would refuse to import). Each file
gets the tests' fixture (tests/fixtures/profile-legacy.template.json) with {ROOT} and {PROJECTS} set to its own
temp folders, the values of the JSON file _HAYFIND_SELFTEST_OVERLAY names on top (else those of the tests' invented
overlay, tests/fixtures/profile-test-overlay.json, as under pytest), its own root and transcripts folder again,
and no plug-in folders. Without a fixture, a bare profile the same way; with no tests at all (a
deploy), the modules are only compiled.

test_v_setup runs the same tests on the venv's Python. stdlib only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

from _harness import FIRST_ROOT_VAR, LIBEXEC, require_temp_home   # noqa: E402

require_temp_home("test_s_selftest_profile")

PROBE_TEST = r'''
import json, os, unittest


class T(unittest.TestCase):
    def test_its_own_profile(self):
        path = os.environ["HAYFIND_PROFILE"]
        with open(path) as f:
            prof = json.load(f)
        expect = json.loads(os.environ["EXPECT"])
        self.assertNotEqual(path, expect["caller"])
        self.assertTrue(path.startswith("/tmp/ls-st-") or path.startswith("/private/tmp/ls-st-"), path)
        self.assertEqual(prof["roots"], [os.environ[expect["root_var"]]])     # the selftest tree's files root
        self.assertEqual(prof["readers"]["convo"]["projects"], os.environ["HAYFIND_PROJECTS"])
        self.assertEqual(prof["plugin_paths"], [])
        self.assertNotIn("caller_marker", json.dumps(prof))
        for k, v in expect["has"].items():
            cur = prof
            for part in k.split("."):
                cur = cur[part]
            self.assertEqual(cur, v, k)
'''

FIXTURE = {"contract": "profile", "contract_version": 1, "roots": ["{ROOT}"],
           "readers": {"convo": {"projects": "{PROJECTS}"}}, "tags": {"marker_file": "MARKER.md", "depth": 2},
           "plugin_paths": ["~/plug"]}


class TestSelftestProfile(unittest.TestCase):
    def setUp(self):
        self.root = os.path.realpath(tempfile.mkdtemp(prefix="hf-sp-", dir="/tmp"))
        self.addCleanup(shutil.rmtree, self.root, True)
        self.home = os.path.join(self.root, "h")
        os.makedirs(os.path.join(self.home, "plug"))
        self.caller = os.path.join(self.root, "caller.json")
        with open(self.caller, "w") as f:
            json.dump({"contract": "profile", "contract_version": 1, "plugin_paths": ["~/plug"],
                       "readers": {"caller_marker": {"x": 1}}}, f)

    def engine(self, fixture=True, tests=True):
        d = os.path.join(self.root, "eng")
        os.makedirs(os.path.join(d, "hayfind"))
        with open(os.path.join(d, "hayfind", "mod.py"), "w") as f:
            f.write("X = 1\n")
        if tests:
            os.makedirs(os.path.join(d, "tests", "fixtures"))
            with open(os.path.join(d, "tests", "test_s_probe.py"), "w") as f:
                f.write(PROBE_TEST)
            if fixture:
                with open(os.path.join(d, "tests", "fixtures", "profile-legacy.template.json"), "w") as f:
                    json.dump(FIXTURE, f)
        return d

    def selftest(self, eng, has, overlay=None):
        env = {"HOME": self.home, "PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "LANG": "en_US.UTF-8",
               "HAYFIND_HOME": os.path.join(self.root, "st"), "HAYFIND_PROFILE": self.caller,
               "HAYFIND_FAKE_MODELS": "1", "HAYFIND_NO_AUTODEPLOY": "1", "PYTHONDONTWRITEBYTECODE": "1",
               "EXPECT": json.dumps({"caller": self.caller, "has": has, "root_var": FIRST_ROOT_VAR})}
        os.makedirs(env["HAYFIND_HOME"], exist_ok=True)
        if overlay is not None:
            env["_HAYFIND_SELFTEST_OVERLAY"] = overlay
        return subprocess.run([sys.executable, "-I", "-B", str(LIBEXEC / "hayfind"), "selftest", "--quick",
                               "--engine", eng], env=env, capture_output=True, text=True, timeout=300,
                              cwd=self.root)

    def test_fixture_and_overlay_never_the_callers(self):
        ov = os.path.join(self.root, "overlay.json")
        with open(ov, "w") as f:
            json.dump({"exclude": {"dir_names": ["skipme"]}, "tags": {"depth": 3}, "plugin_paths": ["~/plug"],
                       "roots": ["/elsewhere"]}, f)
        r = self.selftest(self.engine(), {"exclude.dir_names": ["skipme"], "tags.marker_file": "MARKER.md",
                                          "tags.depth": 3}, overlay=ov)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("test_s_probe.py (stdlib)", r.stdout)
        self.assertIn("selftest: PASSED", r.stdout)

    def test_without_an_overlay_the_tests_invented_one_and_a_named_one_wins(self):
        eng = self.engine()
        with open(os.path.join(eng, "tests", "fixtures", "profile-test-overlay.json"), "w") as f:
            json.dump({"timezone": "Etc/GMT-11", "tags": {"depth": 4}}, f)
        r = self.selftest(eng, {"timezone": "Etc/GMT-11", "tags.depth": 4, "tags.marker_file": "MARKER.md"})
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("selftest: PASSED", r.stdout)
        ov = os.path.join(self.root, "overlay.json")
        with open(ov, "w") as f:
            json.dump({"timezone": "Etc/GMT+3"}, f)
        r = self.selftest(eng, {"timezone": "Etc/GMT+3", "tags.depth": 2}, overlay=ov)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("selftest: PASSED", r.stdout)

    def test_without_a_fixture_a_bare_profile(self):
        r = self.selftest(self.engine(fixture=False), {"contract": "profile"})
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("selftest: PASSED", r.stdout)

    def test_a_bad_overlay_is_a_usage_error(self):
        bad = os.path.join(self.root, "bad.json")
        with open(bad, "w") as f:
            f.write("[1]")
        for ov in (bad, os.path.join(self.root, "missing.json")):
            with self.subTest(ov=ov):
                r = self.selftest(self.engine() if not os.path.exists(os.path.join(self.root, "eng"))
                                  else os.path.join(self.root, "eng"), {}, overlay=ov)
                self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
                self.assertIn("_HAYFIND_SELFTEST_OVERLAY", r.stderr)

    def test_a_bad_invented_overlay_stops_it_unless_one_is_named(self):
        eng = self.engine()
        invented = os.path.join(eng, "tests", "fixtures", "profile-test-overlay.json")
        for text in ("[1]", "{"):
            with self.subTest(invented=text):
                with open(invented, "w") as f:
                    f.write(text)
                r = self.selftest(eng, {})
                self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
                self.assertIn("the tests' invented values", r.stderr)
                self.assertIn(invented, r.stderr)
                self.assertNotIn("_HAYFIND_SELFTEST_OVERLAY", r.stderr)
        ov = os.path.join(self.root, "overlay.json")
        with open(ov, "w") as f:
            json.dump({"tags": {"depth": 3}}, f)
        r = self.selftest(eng, {"tags.depth": 3}, overlay=ov)   # a named overlay wins: the bad one isn't read
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("selftest: PASSED", r.stdout)

    def test_no_tests_only_compiles(self):
        r = self.selftest(self.engine(tests=False), {})
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("no test files", r.stdout)
        self.assertIn("selftest: compiled 1 module; no tests in this install", r.stdout)
        self.assertNotIn("PASSED", r.stdout)


if __name__ == "__main__":
    unittest.main()
