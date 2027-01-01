"""tests/conftest.py, checked from outside: each test runs pytest in a child process on a copy of the conftest (with
the two profile fixtures, pyproject.toml and the common.py it reads) beside made-up test files.

* **The network guard covers the whole session.** A lookup is refused while a test file is imported, in
  setUpModule, setUpClass, a test, tearDownClass and tearDownModule, and the proxy variables point at the dead
  proxy throughout; in a test marked ``network`` the lookup goes through and the caller's proxy is back, and after
  it the guard is on again. The lookup is of a numeric address (``AI_NUMERICHOST``), so nothing leaves the Mac
  either way.
* **One test_s_/test_v_ file a process.** A plain ``pytest`` over a folder holding two of them stops with a usage
  error naming scripts/run-tests.sh, and the second file is never imported; ``-m stdlib`` passes over a venv
  file unimported.
* **The collector's programs.** One the overlay doesn't name is written into the test profile from the PATH,
  ahead of the package-manager folders, and one that can't be found is named in the report's header with how to
  install it.
* **The zone.** The fixture names none, so the test profile takes the overlay's: the invented overlay's by
  default and for a maintainer's file that names none, the maintainer's own when it names one; with no zone in
  either, the run stops with a usage error.

The child needs pytest in this interpreter; without it (the per-merge gate runs these files with unittest on
interpreters without pytest) every test here skips. Standard library only.
"""
from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SUITE = "stdlib"

TESTS = Path(__file__).resolve().parent
ROOT = TESTS.parent
HAVE_PYTEST = importlib.util.find_spec("pytest") is not None
needs_pytest = unittest.skipUnless(HAVE_PYTEST, "this interpreter has no pytest, and the conftest is pytest's")
CALLERS_PROXY = "http://proxy.invalid:3128"
DEAD_PROXY = "http://127.0.0.1:9"

PROBE = '''
import json, os, socket, unittest
import pytest

SEEN = {}


def lookup():
    try:
        socket.getaddrinfo("192.0.2.1", 80, 0, 0, 0, socket.AI_NUMERICHOST)
    except OSError as e:
        return type(e).__name__
    return "allowed"


SEEN["import"] = lookup()
SEEN["proxy_import"] = os.environ.get("HTTPS_PROXY")


def setUpModule():
    SEEN["setUpModule"] = lookup()


def tearDownModule():
    SEEN["tearDownModule"] = lookup()
    with open(os.environ["PROBE_OUT"], "w") as f:
        json.dump(SEEN, f)


class TestA(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        SEEN["setUpClass"] = lookup()

    @classmethod
    def tearDownClass(cls):
        SEEN["tearDownClass"] = lookup()

    def test_body(self):
        SEEN["test"] = lookup()
        SEEN["proxy_test"] = os.environ.get("HTTPS_PROXY")


@pytest.mark.network
class TestB(unittest.TestCase):
    def test_marked(self):
        SEEN["network"] = lookup()
        SEEN["proxy_network"] = os.environ.get("HTTPS_PROXY")


class TestC(unittest.TestCase):
    def test_after(self):
        SEEN["after"] = lookup()
        SEEN["proxy_after"] = os.environ.get("HTTPS_PROXY")
'''

MARK_IMPORT = '''
import os
open(os.path.join(os.environ["PROBE_DIR"], "imported-" + __name__), "w").close()
%s

def test_nothing():
    pass
'''

TOOLS_PROBE = '''
import json, os


def test_dump_the_profile_tools():
    with open(os.environ["HAYFIND_PROFILE"], encoding="utf-8") as f:
        tools = json.load(f).get("tools") or {}
    with open(os.environ["PROBE_OUT"], "w") as f:
        json.dump(dict(tools, named=os.environ.get("_HAYFIND_TEST_SCANNER")), f)
'''

ZONE_PROBE = '''
import json, os


def test_dump_the_profile_zone():
    with open(os.environ["HAYFIND_PROFILE"], encoding="utf-8") as f:
        zone = json.load(f).get("timezone")
    with open(os.environ["PROBE_OUT"], "w") as f:
        json.dump(zone, f)
'''


class Mini(object):
    """A copy of the repo's test set-up in a temp folder: conftest, fixtures, pyproject.toml, common.py."""

    def __init__(self):
        self.d = Path(os.path.realpath(tempfile.mkdtemp(prefix="hf-conftest-")))
        for rel in ("tests/conftest.py", "tests/fixtures/profile-legacy.template.json",
                    "tests/fixtures/profile-test-overlay.json", "src/hayfind/common.py", "pyproject.toml"):
            dst = self.d / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(str(ROOT / rel), str(dst))
        self.out = self.d / "probe-out.json"

    def write(self, name, text):
        (self.d / "tests" / name).write_text(text, encoding="utf-8")

    def env(self, **extra):
        e = {k: v for k, v in os.environ.items()
             if k.upper() not in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY")}
        e.update({"HTTPS_PROXY": CALLERS_PROXY, "PROBE_OUT": str(self.out), "PROBE_DIR": str(self.d),
                  "PYTHONDONTWRITEBYTECODE": "1"})
        e.update(extra)
        return e

    def pytest(self, *args, **env):
        return subprocess.run([sys.executable, "-B", "-m", "pytest", "-p", "no:cacheprovider"] + list(args),
                              cwd=str(self.d), env=self.env(**env), capture_output=True, text=True, timeout=300)

    def imported(self):
        return sorted(p.name[len("imported-"):] for p in self.d.glob("imported-*"))

    def close(self):
        shutil.rmtree(str(self.d), ignore_errors=True)


@needs_pytest
class TestGuard(unittest.TestCase):
    def setUp(self):
        self.m = Mini()
        self.addCleanup(self.m.close)

    def test_the_guard_is_on_from_import_to_teardown_and_off_only_around_a_network_test(self):
        self.m.write("test_s_probe.py", PROBE)
        r = self.m.pytest("-q", "tests/test_s_probe.py")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        seen = json.loads(self.m.out.read_text(encoding="utf-8"))
        for phase in ("import", "setUpModule", "setUpClass", "test", "tearDownClass", "after", "tearDownModule"):
            self.assertEqual(seen.get(phase), "NetworkBlocked", phase)
        self.assertEqual(seen.get("network"), "allowed")
        self.assertEqual((seen["proxy_import"], seen["proxy_test"], seen["proxy_after"]), (DEAD_PROXY,) * 3)
        self.assertEqual(seen["proxy_network"], CALLERS_PROXY)


@needs_pytest
class TestOneFileAProcess(unittest.TestCase):
    def setUp(self):
        self.m = Mini()
        self.addCleanup(self.m.close)

    def test_a_plain_run_over_two_suite_files_is_refused_and_imports_only_the_first(self):
        self.m.write("test_s_a.py", MARK_IMPORT % "")
        self.m.write("test_s_b.py", MARK_IMPORT % "")
        r = self.m.pytest("-q")
        self.assertEqual(r.returncode, 4, r.stdout + r.stderr)
        self.assertIn("scripts/run-tests.sh", r.stderr)
        self.assertIn("test_s_a.py, test_s_b.py", r.stderr)
        self.assertEqual(self.m.imported(), ["test_s_a"])

    def test_a_marker_selection_never_imports_the_other_suites_files(self):
        self.m.write("test_s_a.py", MARK_IMPORT % "")
        self.m.write("test_v_c.py", MARK_IMPORT % "raise ImportError('the store extra is not here')")
        r = self.m.pytest("-q", "-m", "stdlib")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.m.imported(), ["test_s_a"])
        self.assertIn("1 passed", r.stdout)

    def test_one_named_file_runs_and_the_repo_level_files_may_join_it(self):
        self.m.write("test_s_a.py", MARK_IMPORT % "")
        self.m.write("test_s_b.py", MARK_IMPORT % "")
        self.m.write("test_tree.py", "SUITE = \"stdlib\"\n" + MARK_IMPORT % "")
        r = self.m.pytest("-q", "tests/test_s_b.py", "tests/test_tree.py")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.m.imported(), ["test_s_b", "test_tree"])


@needs_pytest
class TestTools(unittest.TestCase):
    def setUp(self):
        self.m = Mini()
        self.addCleanup(self.m.close)

    def test_a_program_on_the_path_comes_before_the_package_manager_folders(self):
        bin_dir = self.m.d / "bin"
        bin_dir.mkdir()
        fakes = {n: bin_dir / n for n in ("betterleaks", "gitleaks")}
        for fake in fakes.values():
            fake.write_text("#!/bin/sh\necho 1.0\n", encoding="utf-8")
            fake.chmod(0o755)
        self.m.write("test_s_tools.py", TOOLS_PROBE)
        for named, want in (("", "betterleaks"), ("betterleaks", "betterleaks"), ("gitleaks", "gitleaks")):
            with self.subTest(named=named):
                r = self.m.pytest("-q", "tests/test_s_tools.py", PATH="%s:/usr/bin:/bin" % bin_dir,
                                  _HAYFIND_TEST_SCANNER=named)
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                tools = json.loads(self.m.out.read_text(encoding="utf-8"))
                self.assertEqual({n: tools[n] for n in fakes if n in tools}, {want: str(fakes[want])})
                self.assertEqual(tools.get("textutil"), "/usr/bin/textutil", "what the overlay names stays")
                self.assertEqual(tools["named"], named, "tests/_scanners.py reads it too")

    def test_the_scanner_named_for_the_run_comes_before_the_overlays(self):
        overlay = self.m.d / "overlay.json"
        self.m.write("test_s_tools.py", TOOLS_PROBE)
        for there, named in (("gitleaks", "betterleaks"), ("betterleaks", "gitleaks")):
            with self.subTest(there=there):
                overlay.write_text(json.dumps({"tools": {there: "/usr/bin/true"}}), encoding="utf-8")
                for name, kept in (("", True), (there, True), (named, False)):
                    r = self.m.pytest("-q", "tests/test_s_tools.py", HAYFIND_TEST_OVERLAY=str(overlay),
                                      _HAYFIND_TEST_SCANNER=name)
                    self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                    tools = json.loads(self.m.out.read_text(encoding="utf-8"))
                    self.assertEqual(tools.get(there), "/usr/bin/true" if kept else None)
                    self.assertNotIn(named if kept else there, tools)

    def test_a_scanner_that_is_none_is_a_usage_error(self):
        self.m.write("test_s_tools.py", TOOLS_PROBE)
        r = self.m.pytest("tests/test_s_tools.py", _HAYFIND_TEST_SCANNER="trufflehog")
        self.assertEqual(r.returncode, 4, r.stdout + r.stderr)
        self.assertIn("_HAYFIND_TEST_SCANNER is betterleaks or gitleaks, not 'trufflehog'", r.stdout + r.stderr)

    def test_a_missing_program_is_named_in_the_header(self):
        overlay = self.m.d / "overlay.json"
        self.m.write("test_s_tools.py", TOOLS_PROBE)
        for name, version in (("betterleaks", "2.0.3"), ("gitleaks", "8.30.1")):
            with self.subTest(name=name):
                overlay.write_text(json.dumps({"tools": {name: "/nonexistent/" + name}}), encoding="utf-8")
                r = self.m.pytest("tests/test_s_tools.py", HAYFIND_TEST_OVERLAY=str(overlay))
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                self.assertIn("%s MISSING" % name, r.stdout)
                self.assertIn("%s is missing: install %s %s" % (name, name, version), r.stdout)


@needs_pytest
class TestZone(unittest.TestCase):
    def setUp(self):
        self.m = Mini()
        self.addCleanup(self.m.close)
        self.m.write("test_s_zone.py", ZONE_PROBE)
        self.public = self.m.d / "tests" / "fixtures" / "profile-test-overlay.json"
        self.invented = json.loads(self.public.read_text(encoding="utf-8")).get("timezone")

    def run_probe(self, overlay=None):
        env = {"HAYFIND_TEST_OVERLAY": ""}           # the caller's own overlay never reaches the probe
        if overlay is not None:
            path = self.m.d / "overlay.json"
            path.write_text(json.dumps(overlay), encoding="utf-8")
            env["HAYFIND_TEST_OVERLAY"] = str(path)
        if self.m.out.exists():
            self.m.out.unlink()
        return self.m.pytest("-q", "tests/test_s_zone.py", **env)

    def zone(self, overlay=None):
        r = self.run_probe(overlay)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return json.loads(self.m.out.read_text(encoding="utf-8"))

    def test_the_invented_zone_by_default_and_for_an_overlay_that_names_none(self):
        fixture = (self.m.d / "tests" / "fixtures" / "profile-legacy.template.json").read_text(encoding="utf-8")
        self.assertNotIn("timezone", json.loads(fixture))
        self.assertTrue(isinstance(self.invented, str) and self.invented, "the invented overlay names a zone")
        self.assertEqual(self.zone(), self.invented)
        self.assertEqual(self.zone({"tools": {}}), self.invented)

    def test_an_overlays_own_zone_wins_and_no_zone_anywhere_is_refused(self):
        self.assertEqual(self.zone({"timezone": "Pacific/Honolulu"}), "Pacific/Honolulu")
        body = json.loads(self.public.read_text(encoding="utf-8"))
        del body["timezone"]
        self.public.write_text(json.dumps(body), encoding="utf-8")
        r = self.run_probe({"tools": {}})
        self.assertEqual(r.returncode, 4, r.stdout + r.stderr)
        self.assertIn("names a timezone", r.stderr)
        self.assertFalse(self.m.out.exists(), "a test ran without a zone")


if __name__ == "__main__":
    unittest.main()
