"""test_s_setup_venv_pins.py: `hayfind setup --venv` makes the venv on one exact Python, with every package at an
exact version, on the system Python (3.9).

    scripts/run-tests.sh test_s_setup_venv_pins

- uv makes the venv with `--python 3.14.8` (setup.VENV_PYTHON_VERSION, three parts), then installs the models
  extra's pins with `--constraints` naming the file shipped inside the package (src/hayfind/venv-constraints.txt),
  whose bytes are what uv reads;
- that file holds only comments and exact name==version lines, each package once, every pin of setup.VENV_PINS and
  of pyproject.toml's models extra at the same version, and names the same Python;
- a constraints file that is missing, holds a line that isn't exact, or holds a pin at another version stops setup
  (exit 1) with a message naming the file, before anything is made: no state folder, uv and the hub never called;
- --plan names the Python and the constraints file and writes nothing; make_venv called on its own says the same
  problem instead of making a venv;
- a venv that is there is kept only when its own interpreter answers CPython 3.14.8; one on another version or
  implementation, or whose Python can't be run, is made again with `uv venv --clear` (pyvenv.cfg isn't trusted),
  setup says what it found, and a remake uv refuses is a problem with nothing installed.

uv and the hub are reached only through stand-ins that log their calls; nothing is installed or downloaded. A
package copied into the temp tree stands in for an install that lost or changed its constraints file. stdlib only;
runs on /usr/bin/python3 3.9 and the venv (test_v_setup_pins_and_lock).
"""
from __future__ import annotations

import os
import re
import shutil
import sys
import tempfile
import unittest

from _harness import ROOT, require_temp_home   # noqa: E402

require_temp_home("test_s_setup_venv_pins")

from test_s_setup import World, write_exec                     # noqa: E402
from test_s_setup_models import HubWorld                        # noqa: E402
from hayfind import setup as S                                  # noqa: E402

# A uv stand-in: logs each call, and copies the file --constraints names (what uv would read) into the calls folder.
UV = r'''#!/bin/bash
echo "$*" >> "$CALLS_DIR/uv.txt"
while [ $# -gt 0 ]; do
  if [ "$1" = --constraints ]; then /bin/cp "$2" "$CALLS_DIR/constraints-read.txt"; fi
  shift
done
exit 0
'''
EXACT = re.compile(r"^[a-z0-9][a-z0-9.-]*==[0-9][0-9A-Za-z.]*$")


def pins_of(path):
    """The non-comment lines of a constraints file."""
    with open(str(path), encoding="utf-8") as f:
        return [ln.strip() for ln in f.read().splitlines() if ln.strip() and not ln.strip().startswith("#")]


def name_of(pin):
    return re.sub(r"[-_.]+", "-", re.sub(r"\[[^\]]*\]", "", pin.split("==", 1)[0])).lower()


class VenvWorld(HubWorld):
    """A temp tree with the hub stand-in and the uv stand-in above; copy_package puts the package in the tree."""

    def __init__(self, case, copy_package=False):
        HubWorld.__init__(self, case)
        if copy_package:
            pkg = os.path.join(self.root, "src", "hayfind")
            shutil.copytree(os.path.dirname(self.libexec), pkg,
                            ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".DS_Store"))
            self.libexec = os.path.join(pkg, "libexec")
            self.constraints = os.path.join(pkg, "venv-constraints.txt")
        else:
            self.constraints = str(S.VENV_CONSTRAINTS)
        self.uv = os.path.join(self.bin, "uv-stand-in")
        write_exec(self.uv, UV)

    def env(self, **kw):
        kw.setdefault("_HAYFIND_UV", self.uv)
        kw.setdefault("HAYFIND_FAKE_MEMSIZE_GB", "16")              # tier 1: a tier that runs a model
        return HubWorld.env(self, **kw)

    def uv_calls(self):
        return [ln.split() for ln in self.lines("uv.txt")]


class TestTheVenvIsExact(unittest.TestCase):
    def test_the_venv_is_made_on_the_exact_python_under_the_shipped_constraints(self):
        w = VenvWorld(self)
        r = w.setup("--no-deploy", "--venv")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        venv = os.path.join(w.state, "venv")
        py = os.path.join(venv, "bin", "python")
        self.assertEqual(w.uv_calls(), [
            ["venv", "--managed-python", "--python", "3.14.8", venv],
            ["pip", "install", "--python", py, "--constraints", str(S.VENV_CONSTRAINTS), "--compile-bytecode"]
            + list(S.VENV_PINS)])
        with open(str(S.VENV_CONSTRAINTS), "rb") as a, open(os.path.join(w.calls, "constraints-read.txt"), "rb") as b:
            self.assertEqual(a.read(), b.read(), "uv reads the shipped file as it is")
        self.assertEqual(os.path.dirname(str(S.VENV_CONSTRAINTS)), str(S.PKG), "shipped inside the package")
        self.assertIn("every package exact", r.stdout)

    def test_the_shipped_constraints_are_exact_and_hold_every_pin(self):
        self.assertEqual(S.VENV_PYTHON_VERSION, "3.14.8")
        self.assertRegex(S.VENV_PYTHON_VERSION, r"^3\.[0-9]+\.[0-9]+$", "the interpreter is exact too")
        lines = pins_of(S.VENV_CONSTRAINTS)
        self.assertTrue(lines)
        for ln in lines:
            self.assertRegex(ln, EXACT)
        names = [ln.split("==")[0] for ln in lines]
        self.assertEqual(len(names), len(set(names)), "each package once")
        held = dict(ln.split("==") for ln in lines)
        for pin in S.VENV_PINS:
            self.assertEqual(held.get(name_of(pin)), pin.split("==")[1], pin)
        with open(str(S.VENV_CONSTRAINTS), encoding="utf-8") as f:
            self.assertIn(S.VENV_PYTHON_VERSION, f.read(), "the file names the Python it was resolved on")
        self.assertEqual(S.venv_constraints(), (str(S.VENV_CONSTRAINTS), lines))

    def test_the_models_extra_is_held_at_the_same_versions(self):
        p = os.path.join(str(ROOT), "pyproject.toml")
        if not os.path.exists(p):
            self.skipTest("no pyproject.toml beside the tests")
        with open(p, encoding="utf-8") as f:
            block = f.read().split("\nmodels = [", 1)[1].split("\n]", 1)[0]
        held = dict(ln.split("==") for ln in pins_of(S.VENV_CONSTRAINTS))
        extra = re.findall(r'^\s*"([^"]+)"', block, re.M)
        self.assertTrue(extra)
        for pin in extra:
            self.assertEqual(held.get(name_of(pin)), pin.split("==")[1], pin)


class TestABrokenConstraintsFileStopsSetup(unittest.TestCase):
    def broken(self, change):
        """A copied package whose constraints file `change(path)` broke: (the world, setup --venv's result)."""
        w = VenvWorld(self, copy_package=True)
        change(w.constraints)
        before = w.listing()
        r = w.setup("--no-deploy", "--venv")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn(w.constraints, r.stderr)
        self.assertIn("reinstall hayfind", r.stderr)
        self.assertFalse(os.path.exists(w.state), "nothing is made")
        self.assertEqual(w.uv_calls(), [])
        self.assertEqual(w.hub_calls(), [])
        self.assertEqual(w.listing(), before)
        return w, r

    def test_a_missing_constraints_file_stops_setup_before_anything_is_made(self):
        w, r = self.broken(os.unlink)
        self.assertIn("can't be read", r.stderr)
        self.assertIn("no venv is made without an exact version for every package", r.stderr)

    def test_a_line_that_isnt_exact_stops_setup(self):
        def loosen(p):
            with open(p, "a", encoding="utf-8") as f:
                f.write("regex>=2026\n")
        w, r = self.broken(loosen)
        self.assertRegex(r.stderr, r"aren't an exact name==version \(line [0-9]+\)")

    def test_a_pin_held_at_another_version_stops_setup(self):
        def move(p):
            with open(p, encoding="utf-8") as f:
                text = f.read()
            self.assertIn("\ntorch==2.13.0\n", text)
            with open(p, "w", encoding="utf-8") as f:
                f.write(text.replace("\ntorch==2.13.0\n", "\ntorch==2.12.0\n"))
        w, r = self.broken(move)
        self.assertIn("doesn't hold torch==2.13.0", r.stderr)

    def test_a_file_with_no_pin_stops_setup(self):
        def empty(p):
            with open(p, "w", encoding="utf-8") as f:
                f.write("# nothing\n")
        w, r = self.broken(empty)
        self.assertIn("holds no pin", r.stderr)

    def test_setup_without_venv_doesnt_need_it(self):
        w = VenvWorld(self, copy_package=True)
        os.unlink(w.constraints)
        r = w.setup("--no-deploy")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(w.uv_calls(), [])


class TestPlanAndTheFunction(unittest.TestCase):
    def test_plan_names_the_python_and_the_constraints_and_writes_nothing(self):
        w = VenvWorld(self)
        before = w.listing()
        r = w.setup("--plan", "--venv")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("Python 3.14.8", r.stdout)
        self.assertIn(str(S.VENV_CONSTRAINTS), r.stdout)
        self.assertEqual(w.listing(), before)
        self.assertEqual(w.uv_calls(), [])

    def test_make_venv_says_the_problem_instead_of_making_a_venv(self):
        w = VenvWorld(self)
        os.mkdir(w.state, 0o700)
        missing = os.path.join(w.root, "no-such-constraints.txt")
        said = []
        why = S.make_venv(w.state, w.uv, said.append, constraints=missing)
        self.assertIn(missing, why)
        self.assertIn("can't be read", why)
        self.assertEqual(said, [])
        self.assertFalse(os.path.exists(os.path.join(w.state, "venv")))
        self.assertEqual(w.uv_calls(), [])



class TestAVenvThatIsThere(unittest.TestCase):
    """A venv that is there is kept only when its own interpreter says it is CPython 3.14.8; any other is made
    again in place (uv venv --clear), and setup says which Python it found."""

    def world_with_venv(self, python_script, cfg=None):
        """A set-up state folder whose venv/bin/python is `python_script` (and pyvenv.cfg `cfg` when given)."""
        w = VenvWorld(self)
        r = w.setup("--no-deploy")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        venv = os.path.join(w.state, "venv")
        os.makedirs(os.path.join(venv, "bin"))
        write_exec(os.path.join(venv, "bin", "python"), python_script)
        if cfg is not None:
            with open(os.path.join(venv, "pyvenv.cfg"), "w") as f:
                f.write(cfg)
        return w, venv

    def calls_after(self, w):
        r = w.setup("--no-deploy", "--venv")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return r, w.uv_calls()

    def test_one_on_another_python_is_made_again(self):
        # a real interpreter answers the probe: the system Python, 3.9, whatever pyvenv.cfg claims
        w, venv = self.world_with_venv('#!/bin/sh\nexec /usr/bin/python3 "$@"\n',
                                       cfg="home = /usr/bin\nversion_info = 3.14.8\n")
        found = S.venv_python(os.path.join(venv, "bin", "python"))
        self.assertRegex(found or "", r"^cpython 3\.9\.[0-9]+$")
        r, calls = self.calls_after(w)
        py = os.path.join(venv, "bin", "python")
        self.assertEqual(calls, [
            ["venv", "--clear", "--managed-python", "--python", "3.14.8", venv],
            ["pip", "install", "--python", py, "--constraints", str(S.VENV_CONSTRAINTS), "--compile-bytecode"]
            + list(S.VENV_PINS)])
        self.assertIn("made again on Python 3.14.8: it was %s" % found, r.stdout)
        self.assertNotIn("kept: its Python", r.stdout)

    def test_one_on_another_patch_release_or_implementation_is_made_again(self):
        for answer in ("cpython 3.14.7", "cpython 3.14.9", "pypy 3.14.8", "cpython 3.15.0"):
            with self.subTest(answer=answer):
                w, venv = self.world_with_venv("#!/bin/sh\necho '%s'\n" % answer)
                r, calls = self.calls_after(w)
                self.assertEqual(calls[0], ["venv", "--clear", "--managed-python", "--python", "3.14.8", venv])
                self.assertIn("it was %s" % answer, r.stdout)

    def test_one_whose_python_cant_be_run_is_made_again(self):
        w, venv = self.world_with_venv("#!/bin/sh\nexit 1\n")
        r, calls = self.calls_after(w)
        self.assertEqual(calls[0], ["venv", "--clear", "--managed-python", "--python", "3.14.8", venv])
        self.assertIn("it was one whose Python can't be run", r.stdout)

    def test_one_on_the_exact_python_is_kept(self):
        w, venv = self.world_with_venv("#!/bin/sh\necho 'cpython 3.14.8'\n")
        r, calls = self.calls_after(w)
        self.assertEqual([c[:2] for c in calls], [["pip", "install"]], "no uv venv: the venv is kept")
        self.assertIn("kept: its Python is 3.14.8", r.stdout)

    def test_a_failed_remake_is_a_problem(self):
        w, venv = self.world_with_venv("#!/bin/sh\necho 'cpython 3.9.6'\n")
        log = 'echo "$*" >> "$CALLS_DIR/uv.txt"\n'
        self.assertIn(log, UV)
        write_exec(w.uv, UV.replace(log, log + 'if [ "$1" = venv ]; then echo "not a venv" >&2; exit 2; fi\n'))
        r = w.setup("--no-deploy", "--venv")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("uv venv exited 2 not a venv", r.stdout)
        self.assertEqual([c[0] for c in w.uv_calls()], ["venv"], "nothing installed into the wrong venv")

    def test_the_probe_reads_this_interpreter(self):
        want = "%s %d.%d.%d" % ((sys.implementation.name,) + tuple(sys.version_info[:3]))
        self.assertEqual(S.venv_python(sys.executable), want)
        self.assertEqual(S.VENV_PYTHON, "cpython " + S.VENV_PYTHON_VERSION)
        self.assertIsNone(S.venv_python(os.path.join(tempfile.gettempdir(), "no-such-python-here")))


if __name__ == "__main__":
    unittest.main()
