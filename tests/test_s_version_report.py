"""test_s_version_report.py: hayfind says which version it is, on the system Python (3.9).

    scripts/run-tests.sh test_s_version_report

- `hayfind doctor --json` carries `version`, the package's own (hayfind.__version__, the line in its
  __init__.py), beside `ok` and `checks`, on a ready setup and on one doctor blocks;
- `hayfind --version` prints `hayfind <version>` and exits 0 before the command line deploys or hands anything
  to the venv: from a work tree (a copy of the package whose deploy.sh is a stand-in that records its runs) with
  the automatic deploy on, a deployed copy's folder in the state and a venv stand-in that records its runs,
  neither runs, while a command that deploys and one that runs on the venv each do (the controls); with no venv
  at all it answers the same; in-process, with subprocess.run and os.execve replaced, nothing is called, by
  main()'s own answer or by the parser's action (an abbreviation reaches it);
- with a profile it can't use (one for a newer contract version, one that isn't JSON, a named one that is
  missing), --version still answers, and doctor runs: --json carries the version and a failed `profile` check
  naming the reason, exit 3, and the text report says so; every other command, --help too, stops as before (exit
  1, the reason, nothing on stdout); nothing is written in the home folder;
- the line is never split, however narrow the terminal (COLUMNS 10, 14, 15, 80), by main() or the parser, while
  argparse's own version action does split it at 10 (the control);
- the top-level --help lists --version, and the parser's golden dump (tests/_cli_golden.py) is the same
  whatever the version is, so a version bump leaves tests/golden/cli_help.json alone.

The children run on this interpreter with a temp HOME and temp state (test_s_setup's World, test_s_doctor's
doctor). stdlib only.
"""
from __future__ import annotations

import argparse
import contextlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from _harness import LIBEXEC, PKG, require_temp_home   # noqa: E402

require_temp_home("test_s_version_report")

import hayfind                             # noqa: E402
import _cli_golden                         # noqa: E402
from test_s_doctor import Doctor, tools    # noqa: E402
from test_s_setup import World             # noqa: E402
from hayfind import cli                    # noqa: E402
from hayfind import common as C            # noqa: E402
from hayfind import config                 # noqa: E402

VERSION_LINE = re.compile(r'^__version__ = "(\d+\.\d+\.\d+)"$', re.M)
# A stand-in for deploy.sh in the package's copy: it records that it ran, and whether it was asked to record the
# commit, and changes nothing.
DEPLOY_STANDIN = '#!/bin/bash\nprintf "deploy git=%s\\n" "${_HAYFIND_DEPLOY_GIT:-}" >> "$CALLS_DIR/deploy.txt"\n'
# A stand-in for the venv's Python: it records its arguments and exits 0.
VENV_STANDIN = '#!/bin/bash\nprintf "%s\\n" "$*" >> "$CALLS_DIR/venv.txt"\nexit 0\n'


def write_exec(path, text):
    with open(path, "w") as f:
        f.write(text)
    os.chmod(path, 0o755)


class Executed(Exception):
    pass


class TestDoctorVersion(unittest.TestCase):
    def setUp(self):
        self.w = Doctor(self)

    def test_the_package_version_is_its_init_line(self):
        m = VERSION_LINE.search((PKG / "__init__.py").read_text(encoding="utf-8"))
        self.assertIsNotNone(m)
        self.assertEqual(hayfind.__version__, m.group(1))

    def test_doctor_json_carries_the_version_on_a_ready_setup(self):
        prof = self.w.profile(tools())
        r = self.w.setup("--no-deploy", HAYFIND_PROFILE=prof)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        rc, _, out = self.w.doctor(HAYFIND_PROFILE=prof)
        self.assertEqual(rc, 0, out)
        self.assertTrue(out["ok"])
        self.assertEqual(out["version"], hayfind.__version__)
        self.assertEqual(sorted(out), ["checks", "ok", "version"])

    def test_a_blocked_doctor_still_says_its_version(self):
        prof = self.w.profile(tools(gitleaks="/nonexistent/gitleaks"))
        r = self.w.setup("--no-deploy", HAYFIND_PROFILE=prof)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        rc, c, out = self.w.doctor(HAYFIND_PROFILE=prof)
        self.assertEqual(rc, 3)
        self.assertFalse(out["ok"])
        self.assertEqual(c["tool.gitleaks"]["level"], "fail")
        self.assertEqual(out["version"], hayfind.__version__)


class TestVersionFlag(unittest.TestCase):
    def setUp(self):
        self.w = World(self, copy_package=True)          # the package in the temp tree: a work tree's layout
        # with a checkout's .git and pyproject.toml beside src/: only a git work tree of hayfind deploys first
        with open(os.path.join(self.w.root, ".git"), "w") as f:
            f.write("gitdir: %s\n" % os.path.join(self.w.root, "git-data"))
        with open(os.path.join(self.w.root, "pyproject.toml"), "w") as f:
            f.write('[project]\nname = "hayfind"\n')
        write_exec(os.path.join(self.w.libexec, "deploy.sh"), DEPLOY_STANDIN)
        self.venv = os.path.join(self.w.bin, "venv-python")
        write_exec(self.venv, VENV_STANDIN)
        self.code = os.path.join(self.w.state, "code")   # a deployed copy's folder: the automatic deploy needs it
        os.makedirs(self.code, mode=0o700)

    def hayfind(self, *args, **env):
        e = {"HAYFIND_NO_AUTODEPLOY": None, "HAYFIND_VENV_PYTHON": self.venv}
        e.update(env)
        return subprocess.run([sys.executable, "-I", "-B", os.path.join(self.w.libexec, "hayfind")] + list(args),
                              env=self.w.env(**e), capture_output=True, text=True, timeout=300,
                              stdin=subprocess.DEVNULL, cwd=self.w.root)

    def test_version_answers_before_any_deploy_or_venv_run(self):
        r = self.hayfind("--version")
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "hayfind %s\n" % hayfind.__version__, ""))
        self.assertEqual(self.w.lines("deploy.txt"), [])
        self.assertEqual(self.w.lines("venv.txt"), [])
        self.assertEqual(os.listdir(self.code), [])
        # the controls: in the same world a command that deploys first does, and one on the venv runs it
        r = self.hayfind("jobmeta", "get", "no-such-key")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertEqual(self.w.lines("deploy.txt"), ["deploy git=1"])
        r = self.hayfind("embed", "check")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(len(self.w.lines("venv.txt")), 1)
        self.assertTrue(self.w.lines("venv.txt")[0].endswith("embed check"), self.w.lines("venv.txt"))

    def test_version_answers_with_no_venv(self):
        missing = os.path.join(self.w.root, "no-venv", "bin", "python")
        r = self.hayfind("--version", HAYFIND_VENV_PYTHON=missing)
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "hayfind %s\n" % hayfind.__version__, ""))
        r = self.hayfind("embed", "check", HAYFIND_VENV_PYTHON=missing)     # the control: there is no venv
        self.assertEqual(r.returncode, 2)
        self.assertIn("no venv at", r.stderr)

    def test_the_top_level_help_lists_version(self):
        r = self.hayfind("--help")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("--version", r.stdout)
        self.assertIn("[--version]", " ".join(r.stdout.split()))
        self.assertEqual(self.w.lines("deploy.txt"), [])


class TestVersionInProcess(unittest.TestCase):
    def test_nothing_runs_before_the_version_is_printed(self):
        root = Path(os.path.realpath(tempfile.mkdtemp(prefix="hf-vr-", dir="/tmp")))
        self.addCleanup(shutil.rmtree, str(root), True)
        (root / "code").mkdir()
        venv = root / "venv-python"
        venv.write_text("")
        runs, execs = [], []

        def fake_run(argv, *a, **kw):
            runs.append([str(x) for x in argv])
            return subprocess.CompletedProcess(argv, 0, "", "")

        def fake_execve(path, argv, env):
            execs.append(list(argv))
            raise Executed()

        env = dict((k, v) for k, v in os.environ.items() if k != "HAYFIND_NO_AUTODEPLOY")
        env["HAYFIND_VENV_PYTHON"] = str(venv)
        out = io.StringIO()
        with mock.patch.dict(os.environ, env, clear=True), mock.patch.object(C.P, "code", root / "code"), \
                mock.patch.object(cli, "running_from_deploy", lambda: False), \
                mock.patch.object(cli.subprocess, "run", fake_run), \
                mock.patch.object(cli.os, "execve", fake_execve), mock.patch.object(cli.os, "chdir", lambda p: None):
            with contextlib.redirect_stdout(out):
                rc = cli.main(["--version"])                # main()'s own answer, before the parser is built
            self.assertEqual((rc, out.getvalue()), (0, "hayfind %s\n" % hayfind.__version__))
            out = io.StringIO()
            with contextlib.redirect_stdout(out), self.assertRaises(SystemExit) as e:
                cli.main(["--vers"])                         # an abbreviation: the parser's action answers
            self.assertEqual((e.exception.code, out.getvalue()), (0, "hayfind %s\n" % hayfind.__version__))
            self.assertEqual((runs, execs), ([], []))
            cli.maybe_autodeploy("gc")                   # the controls: a deploy and a venv hand-off are seen
            with self.assertRaises(Executed):
                cli.main(["embed", "check"])
        self.assertEqual(len([r for r in runs if r[-1].endswith("deploy.sh")]), 1, runs)
        self.assertEqual(len(execs), 1)


class TestUnusableProfile(unittest.TestCase):
    """Profiles this hayfind can't use, each with the reason common stops with."""

    def setUp(self):
        self.w = Doctor(self)
        newer = os.path.join(self.w.root, "newer.json")
        with open(newer, "w") as f:
            f.write('{"contract": "profile", "contract_version": %d, "tier": "small"}' % (config.NEWEST_VERSION + 1))
        not_json = os.path.join(self.w.root, "not-json.json")
        with open(not_json, "w") as f:
            f.write("{not json")
        self.profiles = (("newer_version", newer), ("not_json", not_json),
                         ("unreadable", os.path.join(self.w.root, "no-such-profile.json")))

    def hayfind(self, prof, *args):
        return subprocess.run([sys.executable, "-I", "-B", os.path.join(self.w.libexec, "hayfind")] + list(args),
                              env=self.w.env(HAYFIND_PROFILE=prof), capture_output=True, text=True, timeout=300,
                              stdin=subprocess.DEVNULL, cwd=self.w.root)

    def home_listing(self):
        return sorted(os.path.relpath(os.path.join(dp, n), self.w.home)
                      for dp, dns, fns in os.walk(self.w.home) for n in dns + fns)

    def test_version_still_answers(self):
        before = self.home_listing()
        for why, prof in self.profiles:
            with self.subTest(why=why):
                r = self.hayfind(prof, "--version")
                self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "hayfind %s\n" % hayfind.__version__, ""))
        self.assertEqual(self.home_listing(), before)

    def test_doctor_reports_the_profile_and_its_version(self):
        before = self.home_listing()
        for why, prof in self.profiles:
            with self.subTest(why=why):
                r = self.hayfind(prof, "doctor", "--json")
                self.assertEqual(r.returncode, 3, r.stdout + r.stderr)
                out = json.loads(r.stdout)
                self.assertEqual(sorted(out), ["checks", "ok", "version"])
                self.assertEqual(out["version"], hayfind.__version__)
                self.assertFalse(out["ok"])
                rows = [c for c in out["checks"] if c["id"] == "profile"]
                self.assertEqual([c["level"] for c in rows], ["fail"])
                self.assertIn("the profile can't be used: %s" % why, rows[0]["message"])
                r = self.hayfind(prof, "doctor")
                self.assertEqual(r.returncode, 3, r.stdout + r.stderr)
                self.assertIn("fail profile: hayfind: the profile can't be used: %s" % why, r.stdout)
                self.assertIn("doctor: BLOCKED", r.stdout)
        self.assertEqual(self.home_listing(), before)

    def test_every_other_command_stops_as_before(self):
        for why, prof in self.profiles:
            for args in ([], ["--help"], ["status"], ["search", "anything"], ["gc"]):
                with self.subTest(why=why, args=args):
                    r = self.hayfind(prof, *args)
                    self.assertEqual((r.returncode, r.stdout), (1, ""), r.stderr)
                    self.assertIn("hayfind: the profile can't be used: %s" % why, r.stderr)
                    self.assertNotIn("Traceback", r.stderr)


class TestOneLineAtAnyWidth(unittest.TestCase):
    def test_a_narrow_terminal_never_splits_it(self):
        w = World(self)
        for cols in ("10", "14", "15", "80"):
            for flag in ("--version", "--vers"):            # main()'s own answer, and the parser's
                with self.subTest(cols=cols, flag=flag):
                    r = subprocess.run([sys.executable, "-I", "-B", os.path.join(w.libexec, "hayfind"), flag],
                                       env=w.env(COLUMNS=cols), capture_output=True, text=True, timeout=300,
                                       stdin=subprocess.DEVNULL, cwd=w.root)
                    self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "hayfind %s\n" % hayfind.__version__, ""))

    def test_the_parsers_action_at_ten_columns(self):
        def parse(p):
            out = io.StringIO()
            with mock.patch.dict(os.environ, {"COLUMNS": "10"}), contextlib.redirect_stdout(out), \
                    self.assertRaises(SystemExit) as e:
                p.parse_args(["--version"])
            self.assertIn(e.exception.code, (0, None))
            return out.getvalue()

        line = "hayfind %s" % hayfind.__version__
        self.assertEqual(parse(cli.parser()), line + "\n")
        own = argparse.ArgumentParser(prog="hayfind")     # the control: argparse's own action splits the line
        own.add_argument("--version", action="version", version=line)
        self.assertEqual(parse(own), line.replace(" ", "\n") + "\n")


class TestGoldenIgnoresTheVersion(unittest.TestCase):
    def test_the_golden_dump_is_the_same_for_any_version(self):
        def dump_and_line():
            p = cli.parser()
            self.assertEqual(len([a for a in p._actions if "--version" in a.option_strings]), 1)
            out = io.StringIO()
            with contextlib.redirect_stdout(out), self.assertRaises(SystemExit):
                p.parse_args(["--version"])
            said = io.StringIO()
            with contextlib.redirect_stdout(said):
                self.assertEqual(cli.main(["--version"]), 0)
            self.assertEqual(said.getvalue(), out.getvalue())
            return _cli_golden.dump(p), out.getvalue()

        now, said_now = dump_and_line()
        with mock.patch.object(hayfind, "__version__", "98.76.54"):
            other, said_other = dump_and_line()
        self.assertEqual((said_now, said_other), ("hayfind %s\n" % hayfind.__version__, "hayfind 98.76.54\n"))
        self.assertEqual(now, other)
        self.assertNotIn("98.76.54", repr(other))


if __name__ == "__main__":
    unittest.main()
