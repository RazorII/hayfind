"""test_s_stranger_messages.py: what a stranger reads names `hayfind setup`, never the owner's installer, on the
system Python (3.9).

    scripts/run-tests.sh test_s_stranger_messages

- No string the package's modules print, raise or return (any string but a docstring) names install.sh, and no
  line of a libexec script but install.sh's own and comments does.
- With no state folder, collect, the page fetcher and mark say `hayfind setup --no-deploy` creates it; with no venv, a
  command that runs on the venv says `hayfind setup --venv` makes it, and a missing model snapshot says
  `hayfind setup --models` downloads it.

stdlib only; runs on /usr/bin/python3 3.9 and the venv (test_v_setup_steps).
"""
from __future__ import annotations

import ast
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

from _harness import LIBEXEC, PKG, require_temp_home   # noqa: E402

require_temp_home("test_s_stranger_messages")

OLD = "install" + ".sh"


def docstrings(tree):
    out = set()
    for n in ast.walk(tree):
        if isinstance(n, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and n.body:
            first = n.body[0]
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant) \
                    and isinstance(first.value.value, str):
                out.add(id(first.value))
    return out


class TestNoMessageNamesTheOldInstaller(unittest.TestCase):
    def test_the_modules(self):
        found = []
        for p in sorted(PKG.rglob("*.py")):
            tree = ast.parse(p.read_text(encoding="utf-8"))
            skip = docstrings(tree)
            for n in ast.walk(tree):
                if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in skip and OLD in n.value:
                    found.append("%s:%d" % (p.relative_to(PKG), n.lineno))
        self.assertEqual(found, [])

    def test_the_scripts(self):
        found = []
        for p in sorted(LIBEXEC.iterdir()):
            if p.name == OLD or not p.is_file():
                continue
            for i, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
                if OLD in line and not line.lstrip().startswith("#"):
                    found.append("%s:%d" % (p.name, i))
        self.assertEqual(found, [])

    def test_the_detector_sees_one(self):
        tree = ast.parse('"""a %s docstring"""\nx = "run %s"\n' % (OLD, OLD))
        skip = docstrings(tree)
        hits = [n for n in ast.walk(tree) if isinstance(n, ast.Constant) and id(n) not in skip
                and OLD in str(n.value)]
        self.assertEqual(len(hits), 1)


class TestWhatAStrangerReads(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="hf-sm-", dir="/tmp"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.home = os.path.join(self.tmp, "h")
        os.mkdir(self.home)
        self.state = os.path.join(self.tmp, "no-state")                  # never made

    def env(self, **kw):
        e = {"HOME": self.home, "PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "LANG": "en_US.UTF-8",
             "PYTHONDONTWRITEBYTECODE": "1", "HAYFIND_HOME": self.state, "HAYFIND_FAKE_MODELS": "1",
             "HAYFIND_DRY_MAIL": "1", "HAYFIND_NO_AUTODEPLOY": "1", "HAYFIND_NO_LAUNCHD": "1",
             "HAYFIND_GPU_DIR": os.path.join(self.tmp, "gpu")}
        e.update(kw)
        return e

    def run_it(self, prog, *args, **env):
        return subprocess.run([sys.executable, "-I", "-B", str(LIBEXEC / prog)] + list(args), env=self.env(**env),
                              capture_output=True, text=True, timeout=120, cwd=self.tmp, stdin=subprocess.DEVNULL)

    def test_no_state_folder(self):
        for prog, args, code in (("hayfind-run", ("collect",), 3), ("hayfind-run", ("fetch", "list"), 3),
                                 ("hayfind", ("mark", "1", "used"), 3)):
            with self.subTest(args=args):
                r = self.run_it(prog, *args)
                self.assertEqual(r.returncode, code, r.stdout + r.stderr)
                self.assertIn("`hayfind setup`", r.stderr)
                self.assertNotIn(OLD, r.stdout + r.stderr)
        self.assertFalse(os.path.exists(self.state))

    def test_no_venv(self):
        os.mkdir(self.state, 0o700)
        missing = os.path.join(self.tmp, "venv", "bin", "python")
        r = self.run_it("hayfind", "embed", "check", HAYFIND_VENV_PYTHON=missing)
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("no venv at %s: `hayfind setup --venv` makes it" % missing, r.stderr)

    def test_no_snapshot(self):
        code = ("import sys\nsys.path.insert(0, sys.argv[1])\nfrom hayfind import models as M\n"
                "print(M.weights_present('f2llm-v2-0.6b')[1])\n")
        r = subprocess.run([sys.executable, "-I", "-B", "-c", code, str(PKG.parent)],
                           env=self.env(HF_HOME=os.path.join(self.tmp, "hf")), capture_output=True, text=True,
                           timeout=60, cwd=self.tmp)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("`hayfind setup --models` downloads it", r.stdout)


if __name__ == "__main__":
    unittest.main()
