"""test_s_venv_starts.py: every start of the model environment's Python runs it isolated, with -I -B, on the system
Python (3.9).

    scripts/run-tests.sh test_s_venv_starts

The job scripts and setup's own runs of the venv's Python (its probe, compileall and the hub) already pass -I -B, and
selftest's test runs are not covered here. Besides those, the venv's Python is started in four places, and each
passes -I -B before the program, so no PYTHON* variable (PYTHONPATH, PYTHONHOME, PYTHONSTARTUP), user site-packages
or script folder reaches it, and it writes no bytecode:
  - client.spawn_direct: `<venv> -I -B <hayfind-run> server serve --bind <sock>`;
  - cli.exec_venv (`hayfind embed`, `hayfind embed gc`, `hayfind replay`): `<venv> -I -B <hayfind-run> embed|replay
    ...`;
  - `hayfind gc`'s embed step: `<venv> -I -B <hayfind-run> embed gc`;
  - the server job setup renders, run as launchd runs it: `<state>/venv/bin/python -I -B <hayfind-run> server serve
    --launchd`; with no venv yet it runs /usr/bin/python3 with -I -B once, marked _HAYFIND_SERVER_STDLIB=1.
Each start runs a stand-in interpreter, a shell script that writes the arguments it was started with to a file and
exits 0, so no server, embed or model ever runs. Every child gets a temp state folder, fake models, no launchd and no
autodeploy. stdlib only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import json
import os
import plistlib
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

from _harness import LIBEXEC, SRC, require_temp_home   # noqa: E402

require_temp_home("test_s_venv_starts")

from hayfind import setup as S          # noqa: E402

FLAGS = ["-I", "-B"]
RUN = str(LIBEXEC / "hayfind-run")
TIMEOUT = 120

SPAWN = r'''
import json, sys
sys.path.insert(0, sys.argv[1])
from hayfind import client, common as C
py, stdlib = client.server_python()
pid = client.spawn_direct()
print(json.dumps({"pid": pid, "py": str(py), "stdlib": stdlib, "sock": str(C.P.sock_direct)}))
'''


def stand_in(path):
    """A stand-in interpreter at `path`: a shell script that writes each argument it was started with on a line of
    its own to `path`.argv (written whole, then moved into place) and exits 0. Returns the record's path."""
    os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
    record = path + ".argv"
    with open(path, "w", encoding="utf-8") as f:
        f.write("#!/bin/sh\n"
                "for a in \"$@\"; do printf '%%s' \"$a\"; echo; done > '%s.tmp'\n"
                "mv '%s.tmp' '%s'\n" % (record, record, record))
    os.chmod(path, 0o755)
    return record


def recorded(record, wait_s=30.0):
    """The arguments the stand-in wrote to `record`, once it is there (None when it never came)."""
    t0 = time.time()
    while time.time() - t0 < wait_s:
        if os.path.exists(record):
            with open(record, encoding="utf-8") as f:
                return f.read().splitlines()
        time.sleep(0.05)
    return None


class Home(object):
    """A temp state folder (0700) with its own HOME, and the environment a child runs in."""

    def __init__(self, case):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="hf-vs-", dir="/tmp"))
        case.addCleanup(shutil.rmtree, self.tmp, True)
        self.user = os.path.join(self.tmp, "user")
        self.state = os.path.join(self.tmp, "state")
        os.mkdir(self.user, 0o700)
        os.mkdir(self.state, 0o700)
        self.venv = os.path.join(self.tmp, "venv", "bin", "python")
        self.record = stand_in(self.venv)

    def env(self, **extra):
        e = dict(os.environ)
        e.update({"HOME": self.user, "HAYFIND_HOME": self.state, "HAYFIND_VENV_PYTHON": self.venv,
                  "HAYFIND_NO_LAUNCHD": "1", "HAYFIND_NO_AUTODEPLOY": "1", "HAYFIND_FAKE_MODELS": "1",
                  "PYTHONDONTWRITEBYTECODE": "1"})
        e.update(extra)
        return e

    def cli(self, *args):
        return subprocess.run([sys.executable, "-I", "-B", str(LIBEXEC / "hayfind")] + list(args), env=self.env(),
                              capture_output=True, text=True, timeout=TIMEOUT, stdin=subprocess.DEVNULL, cwd=self.tmp)


class TestTheDirectServer(unittest.TestCase):
    def test_spawn_direct_starts_the_venv_isolated(self):
        h = Home(self)
        r = subprocess.run([sys.executable, "-I", "-B", "-c", SPAWN, str(SRC)], env=h.env(), capture_output=True,
                           text=True, timeout=TIMEOUT, stdin=subprocess.DEVNULL, cwd=h.tmp)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        out = json.loads(r.stdout.strip().splitlines()[-1])
        self.assertEqual((out["py"], out["stdlib"]), (h.venv, False), "the profile runs a model: the venv")
        got = recorded(h.record)
        self.assertIsNotNone(got, "the stand-in never ran")
        self.assertEqual(got, FLAGS + [RUN, "server", "serve", "--bind", out["sock"]])


class TestTheVenvCommands(unittest.TestCase):
    def check(self, args, want):
        h = Home(self)
        r = h.cli(*args)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(recorded(h.record, 5.0), FLAGS + [RUN] + want)

    def test_embed_runs_the_venv_isolated(self):
        self.check(["embed"], ["embed", "run"])

    def test_embed_gc_runs_the_venv_isolated(self):
        self.check(["embed", "gc"], ["embed", "gc"])

    def test_replay_runs_the_venv_isolated(self):
        self.check(["replay"], ["replay", "run"])

    def test_gc_runs_its_embed_step_on_the_venv_isolated(self):
        h = Home(self)
        r = h.cli("gc")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("gc: embed gc exit 0", r.stdout)
        self.assertEqual(recorded(h.record, 5.0), FLAGS + [RUN, "embed", "gc"])


class TestTheServerJob(unittest.TestCase):
    def render(self, h):
        env = h.env()
        env.pop("HAYFIND_VENV_PYTHON")
        return plistlib.loads(S.render("server", h.state, env)[1])

    def test_the_job_runs_the_venv_isolated_as_launchd_starts_it(self):
        h = Home(self)
        py = os.path.join(h.state, "venv", "bin", "python")
        record = stand_in(py)
        job = self.render(h)
        args = list(job["ProgramArguments"])
        prog = os.path.join(h.state, "code", "hayfind", "libexec", "hayfind-run")
        self.assertEqual(args, [py] + FLAGS + [prog, "server", "serve", "--launchd"])
        self.assertNotIn(S.STDLIB_SERVER, job["EnvironmentVariables"])
        self.assertEqual(S.server_program(args), prog)
        env = dict(job["EnvironmentVariables"], HOME=h.user)
        r = subprocess.run(args, env=env, cwd=job["WorkingDirectory"], capture_output=True, text=True,
                           timeout=TIMEOUT, stdin=subprocess.DEVNULL)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(recorded(record, 5.0), FLAGS + [prog, "server", "serve", "--launchd"])

    def test_with_no_venv_yet_the_system_python_gets_the_flags_once(self):
        h = Home(self)
        job = self.render(h)
        prog = os.path.join(h.state, "code", "hayfind", "libexec", "hayfind-run")
        self.assertEqual(job["ProgramArguments"], [S.SYSTEM_PYTHON] + FLAGS + [prog, "server", "serve", "--launchd"])
        self.assertEqual(job["EnvironmentVariables"][S.STDLIB_SERVER], "1")


if __name__ == "__main__":
    unittest.main()
