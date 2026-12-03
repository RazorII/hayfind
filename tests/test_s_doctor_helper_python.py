"""test_s_doctor_helper_python.py: `hayfind doctor` warns when pages.helper_python isn't a venv's Python, on the system
Python (3.9).

    scripts/run-tests.sh test_s_doctor_helper_python

A route's helper runs on pages.helper_python with -s, and page fetching starts it with the user site-packages off.
Neither reaches the interpreter's own site-packages: a Python you can install into without sudo (Homebrew's) runs a
.pth file someone put there before the helper does. A venv made for the helper is the way out, so doctor checks
whether Python would run that path as a venv's, the way Python itself decides: a pyvenv.cfg file beside the path as
the profile names it (folded like os.path.abspath, links not followed), or in the folder above. So:

- a venv's bin/python3, and its bin/python linking to it, are a venv's; a link to one from another folder, a
  framework Python, a Homebrew-style link into one, a pyvenv.cfg two folders up, and a folder named pyvenv.cfg are
  not (the last on the safe side: 3.9 reads no such folder, 3.14 counts one);
- a path that isn't a program this account can run (none there, a broken link, a folder, a file without x) is
  its own warning;
- the decisions match what the interpreter running these tests does with a venv made by it, a link from another
  folder into it, and links one and two folders below it;
- the row is there only when the profile sets the key: ok, or warn with a fix; the exit code stays 0;
- --share keeps the row's id, level and words and cleans the path, with no folder or file name of the owner's
  left, in the text and the JSON, whether the path is there or not.

The interpreters in the doctor rows are stand-ins (shell scripts); the reality check runs the interpreter running
the tests. The names are invented. test_v_doctor_helper_python runs the same tests on the venv's Python. stdlib only.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

from _harness import require_temp_home   # noqa: E402

require_temp_home("test_s_doctor_helper_python")

from test_s_doctor_share_routes import RouteCase   # noqa: E402
from hayfind import doctor as D                    # noqa: E402

FOLDER = "Quorvane"                      # a folder of the owner's
PLANTED = (FOLDER, "brindlemoss", "tollywick")
OK_TEXT = "pages.helper_python %s is a venv's Python"
PLAIN_TEXT = ("pages.helper_python %s isn't a venv's Python: a route's helper runs on it with -s, but a .pth file in "
              "that Python's own site-packages still runs first, and a Python you can install into without sudo "
              "(Homebrew's) lets any program of yours put one there")
PLAIN_HINT = ("make a venv for it (/usr/bin/python3 -m venv <folder>) and name the venv's bin/python3 in "
              "pages.helper_python: a link to it from another folder isn't one, since Python looks for pyvenv.cfg "
              "beside the path it is started by and one folder up")
MISSING_TEXT = ("pages.helper_python %s isn't a program this account can run: a route whose helper runs on it "
                "fails")
MISSING_HINT = "name a venv's bin/python3 in pages.helper_python, or take the key out of the profile"
STANDIN = "#!/bin/sh\nexit 0\n"


def write_exec(path, text=STANDIN, mode=0o755):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)
    os.chmod(path, mode)
    return path


def link(target, path):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    os.symlink(target, path)
    return path


def make_venv(folder, base):
    """A venv's shape around a stand-in base interpreter: pyvenv.cfg, bin/python3 linking to the base, and
    bin/python linking to python3 (relative), as python -m venv makes them."""
    with open(os.path.join(folder, "pyvenv.cfg"), "w") as f:
        f.write("home = %s\ninclude-system-site-packages = false\n" % os.path.dirname(base))
    link(base, os.path.join(folder, "bin", "python3"))
    link("python3", os.path.join(folder, "bin", "python"))
    return os.path.join(folder, "bin", "python3")


class TestHowPythonFindsAVenv(unittest.TestCase):
    """helper_venv on stand-in trees: what doctor decides, path by path."""

    def setUp(self):
        self.d = os.path.realpath(tempfile.mkdtemp(prefix="hf-hp-", dir="/tmp"))
        self.addCleanup(shutil.rmtree, self.d, True)
        self.fw = write_exec(self.at("fw", "Python.framework", "Versions", "3.12", "bin", "python3.12"))
        self.venv = self.at("venv")
        os.makedirs(self.venv)
        self.py = make_venv(self.venv, self.fw)

    def at(self, *parts):
        return os.path.join(self.d, *parts)

    def decide(self, path):
        return D.helper_venv(path)

    def test_a_venvs_own_python_and_its_links_inside_it(self):
        cfg = os.path.join(self.venv, "pyvenv.cfg")
        self.assertEqual(self.decide(self.py), ("venv", cfg))
        self.assertEqual(self.decide(os.path.join(self.venv, "bin", "python")), ("venv", cfg))

    def test_a_link_into_a_venv_from_another_folder_isnt_one(self):
        self.assertEqual(self.decide(link(self.py, self.at("elsewhere", "bin", "python3"))), ("plain", None))
        self.assertEqual(self.decide(link(self.py, self.at("elsewhere", "python3"))), ("plain", None))

    def test_a_link_to_the_venvs_folder_is_one(self):
        """Python doesn't follow links to find pyvenv.cfg: through a linked folder it reads the venv's own."""
        alias = link(self.venv, self.at("alias"))
        self.assertEqual(self.decide(os.path.join(alias, "bin", "python3")), ("venv", os.path.join(alias, "pyvenv.cfg")))

    def test_a_framework_python_and_a_homebrew_style_link_into_it_arent(self):
        self.assertEqual(self.decide(self.fw), ("plain", None))
        brew = link(self.fw, self.at("brew", "bin", "python3"))
        self.assertEqual(self.decide(brew), ("plain", None))

    def test_beside_and_one_up_count_two_up_doesnt(self):
        beside = write_exec(self.at("beside", "python3"))
        with open(self.at("beside", "pyvenv.cfg"), "w") as f:
            f.write("home = /nowhere\n")
        self.assertEqual(self.decide(beside), ("venv", self.at("beside", "pyvenv.cfg")))
        one_up = link(self.fw, os.path.join(self.venv, "extra", "python3"))
        self.assertEqual(self.decide(one_up), ("venv", os.path.join(self.venv, "pyvenv.cfg")))
        two_up = link(self.fw, os.path.join(self.venv, "extra", "deeper", "python3"))
        self.assertEqual(self.decide(two_up), ("plain", None))

    def test_a_folder_named_pyvenv_cfg_isnt_counted(self):
        os.makedirs(self.at("odd", "pyvenv.cfg"))
        self.assertEqual(self.decide(link(self.fw, self.at("odd", "bin", "python3"))), ("plain", None))

    def test_dot_dot_is_folded_as_python_folds_it(self):
        self.assertEqual(self.decide(os.path.join(self.venv, "bin", "..", "bin", "python3"))[0], "venv")
        self.assertEqual(self.decide(self.at("elsewhere", "..", "venv", "bin", "python3"))[0], "venv")
        self.assertEqual(self.decide(os.path.join(self.venv, "bin", "..", "..", "fw", "Python.framework", "Versions",
                                                  "3.12", "bin", "python3.12"))[0], "plain")

    def test_what_isnt_a_program_this_account_can_run(self):
        self.assertEqual(self.decide(self.at("none", "python3")), ("missing", None))
        self.assertEqual(self.decide(link(self.at("gone", "python3"), self.at("broken", "bin", "python3"))),
                         ("missing", None))
        os.makedirs(self.at("afolder", "bin", "python3"))
        self.assertEqual(self.decide(self.at("afolder", "bin", "python3")), ("missing", None))
        plain_file = write_exec(self.at("noexec", "bin", "python3"), mode=0o644)
        self.assertEqual(self.decide(plain_file), ("missing", None))


class TestMatchesPython(unittest.TestCase):
    """The interpreter running these tests makes a venv; doctor's decision for each path matches whether that
    interpreter, started by the path, runs as a venv's (sys.prefix != sys.base_prefix)."""

    def setUp(self):
        self.d = os.path.realpath(tempfile.mkdtemp(prefix="hf-hm-", dir="/tmp"))
        self.addCleanup(shutil.rmtree, self.d, True)
        self.home = os.path.join(self.d, "home")
        os.mkdir(self.home, 0o700)
        self.venv = os.path.join(self.d, "venv")
        r = subprocess.run([sys.executable, "-I", "-m", "venv", "--without-pip", self.venv], capture_output=True,
                           text=True, timeout=120, env={"PATH": "/usr/bin:/bin", "HOME": self.home}, cwd=self.d)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def is_venv(self, path):
        r = subprocess.run([path, "-I", "-c", "import sys; print(sys.prefix != sys.base_prefix)"],
                           capture_output=True, text=True, timeout=60, cwd=self.d,
                           env={"PATH": "/usr/bin:/bin", "HOME": self.home})
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout.strip() == "True"

    def test_doctor_decides_as_python_does(self):
        py = os.path.join(self.venv, "bin", "python3")
        base = os.path.realpath(py)
        paths = {"the venv's python3": py,
                 "a link from another folder": link(py, os.path.join(self.d, "elsewhere", "python3")),
                 "a link one folder below the venv": link(base, os.path.join(self.venv, "extra", "python3")),
                 "a link two folders below it": link(base, os.path.join(self.venv, "extra", "deeper", "python3")),
                 "the base interpreter": base}
        seen = {}
        for what, path in paths.items():
            python, doctor = self.is_venv(path), D.helper_venv(path)[0] == "venv"
            self.assertEqual(doctor, python, "%s: doctor %s, Python %s" % (what, doctor, python))
            seen[what] = python
        self.assertEqual(seen, {"the venv's python3": True, "a link from another folder": False,
                                "a link one folder below the venv": True, "a link two folders below it": False,
                                "the base interpreter": False})


class RowCase(RouteCase):
    def setUp(self):
        RouteCase.setUp(self)
        w = self.w
        self.fw = write_exec(w.at(FOLDER + " Frameworks", "Versions", "3.12", "bin", "python3.12"))
        self.venv = w.at(FOLDER + " Tools", "brindlemoss venv")
        os.makedirs(self.venv)
        self.in_venv = make_venv(self.venv, self.fw)
        self.plain = link(self.fw, w.at(FOLDER + " Tools", "tollywick bin", "python3"))
        self.missing = w.at(FOLDER + " Gone", "tollywick py", "python3")

    def profile(self, helper=None, name="profile.json"):
        pages = {"fetch": True}
        if helper is not None:
            pages["helper_python"] = helper
        return self.ready(self.w.at(name), pages=pages)

    def row(self, prof):
        rc, out = self.w.json(HAYFIND_PROFILE=prof)
        rows = [c for c in out["checks"] if c["id"] == "helper_python"]
        return rc, rows, out


class TestDoctorRow(RowCase):
    def test_no_row_when_the_key_is_unset(self):
        rc, rows, out = self.row(self.profile())
        self.assertEqual(rows, [])
        self.assertEqual(rc, 0, json.dumps(out, indent=1))

    def test_a_venvs_python_is_ok(self):
        rc, rows, out = self.row(self.profile(self.in_venv))
        self.assertEqual(rows, [{"level": "ok", "id": "helper_python", "message": OK_TEXT % self.in_venv}])
        self.assertEqual(rc, 0, json.dumps(out, indent=1))

    def test_a_python_outside_a_venv_warns_with_the_fix(self):
        rc, rows, out = self.row(self.profile(self.plain))
        self.assertEqual(rows, [{"level": "warn", "id": "helper_python", "message": PLAIN_TEXT % self.plain,
                                 "hint": PLAIN_HINT}])
        self.assertEqual(rc, 0, json.dumps(out, indent=1))
        text = self.w.run(HAYFIND_PROFILE=self.profile(self.plain, "again.json")).stdout.splitlines()
        self.assertIn("warn helper_python: " + PLAIN_TEXT % self.plain, text)
        self.assertIn("       fix: " + PLAIN_HINT, text)

    def test_a_path_that_cant_be_run_warns(self):
        rc, rows, out = self.row(self.profile(self.missing))
        self.assertEqual(rows, [{"level": "warn", "id": "helper_python", "message": MISSING_TEXT % self.missing,
                                 "hint": MISSING_HINT}])
        self.assertEqual(rc, 0, json.dumps(out, indent=1))

    def test_a_tilde_path_is_read_as_the_profile_expands_it(self):
        rel = os.path.relpath(self.in_venv, self.w.home)
        rc, rows, out = self.row(self.profile("~/" + rel))
        self.assertEqual([(r["level"], r["message"]) for r in rows], [("ok", OK_TEXT % self.in_venv)])


class TestShared(RowCase):
    """--share: the row's id, level and words stay; the path is ~/<path>, there or not, with nothing of the owner's."""

    def test_each_level_is_cleaned(self):
        for helper, level, text, hint in ((self.in_venv, "ok", OK_TEXT, None),
                                          (self.plain, "warn", PLAIN_TEXT, PLAIN_HINT),
                                          (self.missing, "warn", MISSING_TEXT, MISSING_HINT)):
            prof = self.profile(helper)
            rows, out, stdout = self.shared(prof, planted=PLANTED)
            want = {"level": level, "id": "helper_python", "message": text % "~/<path>"}
            if hint:
                want["hint"] = hint
            self.assertEqual([c for c in out["checks"] if c["id"] == "helper_python"], [want])
            self.assertIn("%-4s helper_python: %s" % (level, text % "~/<path>"), stdout.splitlines())


if __name__ == "__main__":
    unittest.main()
