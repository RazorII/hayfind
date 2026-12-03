"""test_s_fetch_runner_env.py: everything page fetching starts runs without its interpreter's user site-packages.

    scripts/run-tests.sh test_s_fetch_runner_env

fetch.RUNNER starts every process page fetching runs: curl, a route's helper (fetch.run_helper, which adds -s) and a
page fetcher's own helpers, which a plug-in starts through RUNNER.run with whatever flags it chooses. A Python among
them that isn't a venv's reads the user site-packages of $HOME at start-up, where a .pth file runs code with the
index job's permissions. So RUNNER's clean environment holds PYTHONNOUSERSITE=1:

- a Python started through RUNNER without -s still never runs a .pth file from its user site, and sees the user
  site turned off; the same interpreter started outside RUNNER does run it (so the check proves something);
- the clean environment holds no PYTHON* variable but PYTHONDONTWRITEBYTECODE and PYTHONNOUSERSITE, whatever the
  caller's environment holds;
- -E would add nothing: it only makes Python ignore those two, so a helper started with -E reads its user site
  again and may write bytecode, which is why no flag of RUNNER's or run_helper's is -E.

The interpreter is /usr/bin/python3, a stand-in for a Python outside a venv; the helper is invented. stdlib only;
runs on /usr/bin/python3 3.9 (test_v_fetch_runner_env runs the same tests on the venv's Python).
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from _harness import require_temp_home   # noqa: E402

os.environ.setdefault("HAYFIND_FAKE_MODELS", "1")
os.environ.setdefault("HAYFIND_DRY_MAIL", "1")
require_temp_home("test_s_fetch_runner_env")

from hayfind import fetch as L             # noqa: E402

SYSTEM_PY = "/usr/bin/python3"

PROBE = '''
import json
import site
import sys

print(json.dumps({"user_site": bool(site.ENABLE_USER_SITE), "no_user_site": sys.flags.no_user_site,
                  "dont_write_bytecode": bool(sys.dont_write_bytecode), "args": sys.argv[1:]}))
'''


class RunnerCase(unittest.TestCase):
    def setUp(self):
        self.dir = Path(os.path.realpath(tempfile.mkdtemp(prefix="hf-re-", dir="/tmp")))
        self.addCleanup(shutil.rmtree, str(self.dir), True)
        self.home = self.dir / "home"
        self.home.mkdir(mode=0o700)
        self.helpers = self.dir / "helpers"
        self.helpers.mkdir()
        self.probe = self.helpers / "_probe_fetcher.py"
        self.probe.write_text(PROBE, encoding="utf-8")
        self.mark = self.dir / "pth-ran"
        site = self.user_site()
        os.makedirs(site)
        with open(os.path.join(site, "zz-probe.pth"), "w") as f:
            f.write("import os; open(%r, 'a').write('ran\\n')\n" % str(self.mark))

    def user_site(self):
        r = subprocess.run([SYSTEM_PY, "-I", "-B", "-c", "import site; print(site.getusersitepackages())"],
                           env={"HOME": str(self.home), "PATH": "/usr/bin:/bin"}, capture_output=True, text=True,
                           timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        path = r.stdout.strip()
        self.assertTrue(path.startswith(str(self.home) + os.sep), path)
        return path

    def run_through(self, argv, **caller):
        """`argv` through the real RUNNER with $HOME the temp home (and `caller` added to the caller's environment)."""
        env = {"HOME": str(self.home)}
        env.update(caller)
        with mock.patch.dict(os.environ, env):
            rc, out, err = L.RUNNER.run(argv, 60)
        self.assertEqual(rc, 0, err.decode("utf-8", "replace"))
        return out.decode("utf-8")


class TestUserSiteOff(RunnerCase):
    def test_the_stand_in_interpreter_reads_the_user_site_on_its_own(self):
        """Started outside RUNNER with no flag, the .pth runs: the checks below prove something."""
        r = subprocess.run([SYSTEM_PY, str(self.probe)], env={"HOME": str(self.home), "PATH": "/usr/bin:/bin",
                                                              "PYTHONDONTWRITEBYTECODE": "1"},
                           cwd=str(self.home), capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(json.loads(r.stdout)["user_site"])
        self.assertTrue(self.mark.exists())

    def test_a_python_started_without_s_never_runs_a_pth_file(self):
        got = json.loads(self.run_through([SYSTEM_PY, str(self.probe), "--batch", "x"]))
        self.assertFalse(self.mark.exists(), "a .pth in the user site ran in a process RUNNER started")
        self.assertFalse(got["user_site"])
        self.assertEqual(got["no_user_site"], 1)
        self.assertTrue(got["dont_write_bytecode"])
        self.assertEqual(got["args"], ["--batch", "x"])

    def test_a_route_helper_still_runs_with_s(self):
        """run_helper's own -s stays: both guards hold at once."""
        seen = []

        class Recorder(object):
            def run(self, argv, timeout):
                seen.append(list(argv))
                return 0, b"{}", b""

        route = L.Route("probe", lambda *a: None, python=SYSTEM_PY)
        budget = type("Run", (), {"budget": staticmethod(lambda seconds: (seconds, False))})()
        with mock.patch.object(L, "RUNNER", Recorder()):
            L.run_helper(budget, route, self.probe, ["--json"], 60)
        self.assertEqual(seen, [[SYSTEM_PY, "-s", str(self.probe), "--json"]])


class TestTheCleanEnvironment(RunnerCase):
    def environment(self, **caller):
        out = self.run_through(["/usr/bin/env"], **caller)
        return dict(line.split("=", 1) for line in out.splitlines() if "=" in line)

    def test_only_its_own_python_variables_whatever_the_caller_holds(self):
        planted = {"PYTHONPATH": str(self.helpers), "PYTHONSTARTUP": str(self.probe), "PYTHONUSERBASE": str(self.dir),
                   "PYTHONNOUSERSITE": "", "PYTHONINSPECT": "1", "PYTHONHOME": str(self.dir)}
        env = self.environment(**planted)
        self.assertEqual({k: v for k, v in env.items() if k.startswith("PYTHON")},
                         {"PYTHONDONTWRITEBYTECODE": "1", "PYTHONNOUSERSITE": "1"})
        self.assertEqual(env["HOME"], str(self.home))

    def test_e_would_undo_it(self):
        """-E makes Python ignore PYTHONNOUSERSITE (and PYTHONDONTWRITEBYTECODE): a helper started with it reads its
        user site again. Neither RUNNER nor run_helper passes -E, so this is what it would cost, not what happens.
        (The bytecode half isn't checked here: this stand-in, Apple's Python, writes no bytecode by default.)"""
        got = json.loads(self.run_through([SYSTEM_PY, "-E", str(self.probe)]))
        self.assertTrue(got["user_site"])
        self.assertEqual(got["no_user_site"], 0)
        self.assertTrue(self.mark.exists())


if __name__ == "__main__":
    unittest.main()
