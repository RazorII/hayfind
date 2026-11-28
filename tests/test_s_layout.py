"""test_s_layout.py - the package layout, on the system Python (3.9):

- `import hayfind` loads nothing else;
- nothing in src/ changes sys.path, except the two shims in libexec/;
- no module in the package has the name of a standard-library module;
- `guard` reads the package's own deny-list (denylist.py), never a vendored copy of a list, and imports with
  no vendor/ folder at all;
- `libexec/hayfind-run` runs only the modules it lists and refuses every other name;
- the shims and shell scripts are inside the package, the legacy files and the tests are not.

The paths come from _harness, so the same checks run in a work tree (src/hayfind) and in a deploy
(code-<stamp>/hayfind), where install's selftest runs them.

    scripts/run-tests.sh test_s_layout

Every subprocess runs under `env -i` semantics (an explicit, minimal environment) with a temp HOME and a
temp HAYFIND_HOME; nothing reads or writes a real state folder.
"""
from __future__ import annotations

import ast
import json
import os
import pkgutil
import shutil
import subprocess
import sys
import sysconfig
import tempfile
import unittest
from pathlib import Path

from _harness import LIBEXEC, PKG, ROOT, SRC, SWEEP_DIR, WORK_TREE      # noqa: E402

SHIMS = ("hayfind", "hayfind-run")
RUNNABLE = ("server", "embed", "replay", "collect", "fetch", "report", "notify", "gpu", "config")
LIBEXEC_FILES = ("hayfind", "hayfind-run", "run_job.sh", "job_steps.sh", "deploy.sh",
                 "freshness_check.sh", "build_full.sh")              # install.sh: the owner's, private since the split
SYS_PATH_METHODS = ("insert", "append", "extend", "remove", "pop", "clear", "__setitem__", "__delitem__")


def vendored_list_name():
    """A deny-list module planted in a deploy's vendor/, as an old deploy vendored the guard's lists there.
    deploy.sh no longer copies one, and the guard never reads one."""
    return "vendored_lists.py"


def package_modules():
    """[(dotted name, path)] of every .py module and package in src/hayfind, libexec/ excluded."""
    out = []
    for p in sorted(PKG.rglob("*.py")):
        rel = p.relative_to(SRC)
        if "libexec" in rel.parts or "__pycache__" in rel.parts:
            continue
        parts = list(rel.with_suffix("").parts)
        if parts[-1] == "__init__":
            parts = parts[:-1]
        out.append((".".join(parts), p))
    return out


def stdlib_names():
    """The standard library's top-level module names on this Python."""
    names = set(getattr(sys, "stdlib_module_names", ()))
    if names:
        return names
    names = set(sys.builtin_module_names)
    stdlib = sysconfig.get_paths()["stdlib"]
    for d in (stdlib, os.path.join(stdlib, "lib-dynload")):
        for info in pkgutil.iter_modules([d]):
            names.add(info.name)
    names.discard("site-packages")
    return names


def sys_path_changes(path):
    """[(line, what)] for every statement in the file that changes sys.path."""
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    sys_names = {"sys"}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                if a.name == "sys":
                    sys_names.add(a.asname or "sys")

    def is_sys_path(n):
        return (isinstance(n, ast.Attribute) and n.attr == "path" and isinstance(n.value, ast.Name)
                and n.value.id in sys_names)

    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module == "sys" and any(a.name == "path" for a in node.names):
            found.append((node.lineno, "from sys import path"))
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            if node.func.attr in SYS_PATH_METHODS and is_sys_path(node.func.value):
                found.append((node.lineno, "sys.path.%s()" % node.func.attr))
            elif node.func.attr == "addsitedir":
                found.append((node.lineno, "site.addsitedir()"))
        elif isinstance(node, (ast.Assign, ast.AugAssign, ast.AnnAssign, ast.Delete)):
            targets = node.targets if isinstance(node, (ast.Assign, ast.Delete)) else [node.target]
            for t in targets:
                if is_sys_path(t) or (isinstance(t, ast.Subscript) and is_sys_path(t.value)):
                    found.append((node.lineno, "sys.path assignment"))
    return found


def clean_env(tmp, **extra):
    home = os.path.join(tmp, "home")
    state = os.path.join(tmp, "state")
    for d in (home, state):
        os.makedirs(d, exist_ok=True)
    env = {"HOME": home, "HAYFIND_HOME": state, "PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "LANG": "en_US.UTF-8",
           "TMPDIR": tmp, "HAYFIND_NO_AUTODEPLOY": "1", "HAYFIND_FAKE_MODELS": "1"}
    env.update(extra)
    return env


def run(python, args, env, cwd=None, timeout=120):
    return subprocess.run([python, "-I", "-B"] + [str(a) for a in args], capture_output=True, text=True, env=env,
                          cwd=cwd, timeout=timeout)


class LayoutChecks:
    """Checks that hold on every interpreter; PYTHON is the interpreter the subprocesses use."""

    PYTHON = sys.executable

    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="hf-lay-", dir="/tmp"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_import_hayfind_loads_nothing_else(self):
        code = ("import json, sys\nsys.path.insert(0, %r)\nbefore = set(sys.modules)\nimport hayfind\n"
                "print(json.dumps(sorted(set(sys.modules) - before)))\n" % str(SRC))
        r = run(self.PYTHON, ["-c", code], clean_env(self.tmp))
        self.assertEqual(r.returncode, 0, r.stderr)
        loaded = set(json.loads(r.stdout)) - {"__future__"}
        self.assertEqual(loaded, {"hayfind"})

    def test_no_module_shadows_the_standard_library(self):
        std = stdlib_names()
        self.assertIn("json", std)
        clashes = []
        for dotted, _p in package_modules():
            for part in dotted.split(".")[1:]:
                if part in std:
                    clashes.append(dotted)
        self.assertEqual(clashes, [])

    def test_hayfind_run_refuses_unknown_names(self):
        shim = LIBEXEC / "hayfind-run"
        env = clean_env(self.tmp)
        for args in ([], ["this"], ["registry"], ["cli"], ["os"], ["../config"], ["hayfind.config"], ["config.x"],
                     ["Config"], [""], ["readers.convo"]):
            r = run(self.PYTHON, [shim] + args, env, cwd=self.tmp)
            with self.subTest(args=args):
                self.assertNotEqual(r.returncode, 0, r.stdout)
                self.assertNotIn("Beautiful is better", r.stdout)       # `this` never ran

    def test_hayfind_run_runs_a_listed_module(self):
        r = run(self.PYTHON, [LIBEXEC / "hayfind-run", "config", "defaults"], clean_env(self.tmp), cwd=self.tmp)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout)["contract"], "profile")


class TestLayout(LayoutChecks, unittest.TestCase):
    def test_nothing_in_the_package_changes_sys_path(self):
        bad = {}
        for dotted, p in package_modules():
            found = sys_path_changes(p)
            if found:
                bad[dotted] = found
        self.assertEqual(bad, {})

    def test_the_detector_sees_every_form(self):
        p = Path(self.tmp) / "probe.py"
        p.write_text("import sys\nimport sys as s2\nfrom sys import path\nsys.path.insert(0, 'x')\n"
                     "s2.path.append('y')\nsys.path = []\nsys.path[0] = 'z'\ndel sys.path[0]\n"
                     "import site\nsite.addsitedir('w')\nsys.path += ['v']\n", encoding="utf-8")
        self.assertEqual(len(sys_path_changes(p)), 8)

    def test_init_holds_only_the_version(self):
        tree = ast.parse((PKG / "__init__.py").read_text(encoding="utf-8"))
        body = [n for n in tree.body if not (isinstance(n, ast.Expr) and isinstance(getattr(n, "value", None), ast.Constant)
                                             and isinstance(n.value.value, str))]
        body = [n for n in body if not (isinstance(n, ast.ImportFrom) and n.module == "__future__")]
        self.assertEqual(len(body), 1, ast.dump(tree))
        self.assertIsInstance(body[0], ast.Assign)
        self.assertEqual([t.id for t in body[0].targets], ["__version__"])

    def test_shims_and_scripts_live_in_the_package(self):
        for name in LIBEXEC_FILES:
            self.assertTrue((LIBEXEC / name).is_file(), name)
        for name in SHIMS:
            first = (LIBEXEC / name).read_text(encoding="utf-8").splitlines()[0]
            self.assertTrue(first.startswith("#!"), name)
        self.assertFalse((PKG / "legacy").exists())
        self.assertFalse((PKG / "tests").exists())
        self.assertFalse((ROOT / "legacy").exists())    # the old launchd files and launcher are the owner's plug-in's
        self.assertFalse(any(p.name.endswith(".plist") for p in PKG.rglob("*")))

    def test_shims_are_the_only_sys_path_writers(self):
        # The shims do change sys.path (that is their job), and they are not importable modules.
        for name in SHIMS:
            self.assertFalse((LIBEXEC / (name + ".py")).exists(), name)
        self.assertFalse((LIBEXEC / "__init__.py").exists())

    def test_guard_reads_its_own_list_not_a_vendored_one(self):
        # A deployed copy made earlier may still carry a vendored list in vendor/; the guard never reads it: its
        # lists are denylist.py's, and nothing named like the vendored module is imported.
        vendored = vendored_list_name()
        code = Path(self.tmp) / "code-test"
        shutil.copytree(str(PKG), str(code / "hayfind"), ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        for d in (code / "vendor", code / "hayfind" / "vendor"):
            d.mkdir(parents=True, exist_ok=True)
            (d / vendored).write_text("raise SystemExit('the vendored list was read')\n")
        probe = ("import sys\nsys.path.insert(0, %r)\nimport hayfind.guard as G\nfrom hayfind import denylist as D\n"
                 "print(all(getattr(G.S, n) == getattr(D, n) for n in D.NAMES), %r in sys.modules or any("
                 "'/vendor/' in (getattr(m, '__file__', None) or '') for m in list(sys.modules.values())))\n"
                 % (str(code), vendored[:-3]))
        r = run(self.PYTHON, ["-c", probe], clean_env(self.tmp), cwd=self.tmp)
        self.assertEqual(r.returncode, 0, r.stderr[-2000:])
        self.assertEqual(r.stdout.split(), ["True", "False"])

    def test_guard_imports_with_no_vendor_folder(self):
        code = Path(self.tmp) / "code-bare"
        shutil.copytree(str(PKG), str(code / "hayfind"), ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "vendor"))
        probe = ("import sys\nsys.path.insert(0, %r)\nimport hayfind.guard as G\n"
                 "print(len(G.CRED_PATHS) > 0)\n" % str(code))
        r = run(self.PYTHON, ["-c", probe], clean_env(self.tmp), cwd=self.tmp)
        self.assertEqual(r.returncode, 0, r.stderr[-2000:])
        self.assertEqual(r.stdout.strip(), "True")


if __name__ == "__main__":
    unittest.main()
