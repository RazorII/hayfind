"""test_s_selftest_compile.py: selftest's compile step runs /usr/bin/python3 isolated, with a bytecode folder of its
own.

    scripts/run-tests.sh test_s_selftest_compile

`hayfind selftest` first compiles the package's stdlib modules on /usr/bin/python3, from a terminal and with the
caller's environment. That Python runs with -I -B and -X pycache_prefix naming a folder inside the selftest's own
temp folder, so:

- a module named like one it imports (py_compile.py) in the engine root, its working folder, or on the caller's
  PYTHONPATH, and a .pth file in the user site-packages of the caller's $HOME, never run;
- the bytecode lands only in that folder (one .pyc for each module compiled), never beside the sources and never
  in a PYTHONPYCACHEPREFIX the caller set, and goes with the selftest's temp folder;
- the step still compiles every module, and still fails on one the 3.9 grammar can't read.

Each case builds an invented engine root (hayfind/ and an empty tests/) in a temp folder and runs the selftest on it
in-process, under the test's own temp HOME. stdlib only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import argparse
import contextlib
import io
import os
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

from _harness import SRC as _SRC, require_temp_home   # noqa: E402,F401  (puts the package on sys.path)

require_temp_home("test_s_selftest_compile")

from hayfind import cmd_admin   # noqa: E402

SYSTEM_PY = "/usr/bin/python3"
MARK = "_HF_TEST_PLANT_MARK"                        # where a planted module or .pth would write that it ran
MODULES = {"alpha.py": "X = 1\n", "beta.py": "def f():\n    return 2\n"}


def planted(suffix):
    return "import os\nopen(os.environ[%r] + %r, 'a').write('ran\\n')\n" % (MARK, suffix)


class TestSelftestCompile(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="hf-sc-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.root = os.path.join(self.tmp, "engine")
        for sub in ("hayfind", "tests"):
            os.makedirs(os.path.join(self.root, sub))
        for n, text in MODULES.items():
            self.put(os.path.join(self.root, "hayfind", n), text)
        self.mark = os.path.join(self.tmp, "mark")
        self.home = os.path.join(self.tmp, "home")
        os.makedirs(self.home)
        self.callers_pyc = os.path.join(self.tmp, "callers-pyc")
        env = mock.patch.dict(os.environ, {"HOME": self.home, MARK: self.mark,
                                           "PYTHONPYCACHEPREFIX": self.callers_pyc})
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("PYTHONPATH", None)

    def put(self, path, text):
        with open(path, "w") as f:
            f.write(text)

    def ran(self, suffix):
        return os.path.exists(self.mark + suffix)

    def selftest(self):
        """(exit code, output, the compile step's (command, the .pyc files under its bytecode folder right after it
        ran)), the selftest run in-process on the invented engine root."""
        calls, real = [], subprocess.run

        def spy(cmd, *args, **kw):
            r = real(cmd, *args, **kw)
            prefix = [a.split("=", 1)[1] for a in cmd if a.startswith("pycache_prefix=")]
            pyc = None
            if prefix:
                pyc = sorted(os.path.relpath(os.path.join(d, f), prefix[0])
                             for d, _, fs in os.walk(prefix[0]) for f in fs if f.endswith(".pyc"))
            calls.append((list(cmd), prefix[0] if prefix else None, pyc))
            return r

        out = io.StringIO()
        with mock.patch.object(cmd_admin.subprocess, "run", side_effect=spy), contextlib.redirect_stdout(out):
            rc = cmd_admin.cmd_selftest(argparse.Namespace(engine=self.root, quick=True, timeout=120))
        self.assertEqual(len(calls), 1, calls)                   # the compile step only: no test file here
        return rc, out.getvalue(), calls[0]

    def assert_compiled(self, rc, out, n=len(MODULES)):
        self.assertEqual(rc, 0, out)
        self.assertIn("py_compile (/usr/bin/python3, %d modules)" % n, out)
        self.assertIn("selftest: compiled %d modules; no tests in this install" % n, out)

    def test_the_step_runs_the_system_python_isolated(self):
        rc, out, (cmd, prefix, pyc) = self.selftest()
        self.assert_compiled(rc, out)
        self.assertEqual(cmd[:3], [SYSTEM_PY, "-I", "-B"], cmd)

    def test_a_module_named_like_an_import_in_the_engine_root_never_runs(self):
        self.put(os.path.join(self.root, "py_compile.py"), planted(".root"))
        rc, out, _ = self.selftest()
        self.assertFalse(self.ran(".root"), out)
        self.assert_compiled(rc, out)

    def test_a_module_on_the_callers_pythonpath_never_runs(self):
        pp = os.path.join(self.tmp, "pythonpath")
        os.makedirs(pp)
        self.put(os.path.join(pp, "py_compile.py"), planted(".pythonpath"))
        with mock.patch.dict(os.environ, {"PYTHONPATH": pp}):
            rc, out, _ = self.selftest()
        self.assertFalse(self.ran(".pythonpath"), out)
        self.assert_compiled(rc, out)

    def test_a_pth_file_in_the_user_site_never_runs(self):
        r = subprocess.run([SYSTEM_PY, "-I", "-B", "-c", "import site; print(site.getusersitepackages())"],
                           env={"HOME": self.home, "PATH": "/usr/bin:/bin"}, capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        site = r.stdout.strip()
        self.assertTrue(site.startswith(self.home + os.sep), site)
        os.makedirs(site)
        self.put(os.path.join(site, "zz-probe.pth"), "import os; open(os.environ[%r] + '.pth', 'a').write('ran')\n"
                 % MARK)
        rc, out, _ = self.selftest()
        self.assertFalse(self.ran(".pth"), out)
        self.assert_compiled(rc, out)

    def test_the_bytecode_lands_only_in_the_selftests_own_folder(self):
        rc, out, (cmd, prefix, pyc) = self.selftest()
        self.assert_compiled(rc, out)
        self.assertIsNotNone(prefix, "the step names no bytecode folder of its own: %s" % cmd)
        self.assertRegex(prefix, r"^(/private)?/tmp/ls-st-[^/]+/pyc$")
        self.assertEqual(len(pyc), len(MODULES), pyc)
        self.assertEqual(sorted(os.path.basename(p).split(".", 1)[0] for p in pyc), ["alpha", "beta"])
        self.assertFalse(os.path.exists(prefix), "the selftest's temp folder is left")
        left = [os.path.join(d, x) for d, ds, fs in os.walk(self.root) for x in ds + fs
                if x == "__pycache__" or x.endswith(".pyc")]
        self.assertEqual(left, [])
        self.assertFalse(os.path.exists(self.callers_pyc))

    def test_a_module_the_39_grammar_cant_read_still_fails_the_step(self):
        self.put(os.path.join(self.root, "hayfind", "newer.py"), "match 1:\n    case 1:\n        pass\n")
        rc, out, (cmd, prefix, pyc) = self.selftest()
        self.assertEqual(rc, 1, out)
        self.assertIn("py_compile (/usr/bin/python3, 3 modules)", out)
        self.assertIn("newer.py", out)
        self.assertIn("selftest: FAILED", out)
        self.assertEqual(cmd[:3], [SYSTEM_PY, "-I", "-B"], cmd)


if __name__ == "__main__":
    unittest.main()
