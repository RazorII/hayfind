"""test_s_setup_server_job.py: the server job setup renders runs on an interpreter that exists, and doctor fails one
that doesn't, on the system Python (3.9).

    scripts/run-tests.sh test_s_setup_server_job

- With no venv yet the server job runs /usr/bin/python3 -I -B marked _HAYFIND_SERVER_STDLIB=1 (what
  client.server_python picks for a server it starts itself), and setup says why; with a venv it runs the venv's
  Python, unmarked, on every tier (tier 0 included: launchd starts the job as rendered after a change of tier).
  The rendered program, run with the job's environment, answers on its socket.
- `setup --load all` on a tier-0 home with no venv loads a server job whose interpreter and program exist, and
  doctor says it is ok. A job whose interpreter or program is gone fails doctor (exit 3) and names
  `hayfind setup --load server`, and setup says when the program isn't deployed yet; one on /usr/bin/python3
  without its flags, or there though a venv exists (on a model tier, or on tier 0, where a change of tier would
  break it), is a warning, and `setup --load server` moves it to the venv.
- A setup run that renders a server job other than the installed one says so, with the --load that installs it.

Every run is a subprocess on this interpreter with a temp HOME and temp state; tmutil and launchctl are stand-ins.
stdlib only; runs on /usr/bin/python3 3.9 and the venv (test_v_setup_steps).
"""
from __future__ import annotations

import json
import os
import plistlib
import socket
import subprocess
import sys
import time
import unittest

from _harness import LIBEXEC, require_temp_home   # noqa: E402

require_temp_home("test_s_setup_server_job")

from test_s_doctor import Doctor, tools            # noqa: E402
from test_s_setup import write_exec                 # noqa: E402
from hayfind import client             # noqa: E402
from hayfind import labels                          # noqa: E402
from hayfind import setup as S                      # noqa: E402

SERVER = labels.label("server")
EXACT = {"tier": "exact", "models": {"embedder": None, "reranker": None}}
SMALL = {"tier": "small", "models": {"embedder": "f2llm-v2-0.6b", "reranker": None}}


class Home(Doctor):
    def prof(self, data):
        d = tools()
        d.update(data)
        return self.profile(d, "p-%d.json" % len(os.listdir(self.root)))

    def make_venv(self):
        py = os.path.join(self.state, "venv", "bin", "python")
        os.makedirs(os.path.dirname(py), exist_ok=True)
        write_exec(py, "#!/bin/sh\nexit 0\n")
        return py

    def rendered(self):
        return self.plists()[SERVER]

    def installed(self):
        with open(os.path.join(self.home, "Library", "LaunchAgents", SERVER + ".plist"), "rb") as f:
            return plistlib.load(f)

    def install(self, d):
        with open(os.path.join(self.home, "Library", "LaunchAgents", SERVER + ".plist"), "wb") as f:
            plistlib.dump(d, f)


def stdlib_args(state):
    return [S.SYSTEM_PYTHON, "-I", "-B", os.path.join(state, "code", "hayfind", "libexec", "hayfind-run"),
            "server", "serve", "--launchd"]


class TestTheServerJobsInterpreter(unittest.TestCase):
    def setUp(self):
        self.w = Home(self)

    def test_the_same_names_as_the_client(self):
        self.assertEqual((S.SYSTEM_PYTHON, S.STDLIB_SERVER), (client.SYSTEM_PYTHON, client.STDLIB_SERVER))

    def test_no_venv_yet_runs_the_system_python(self):
        w = self.w
        prof = w.prof(SMALL)
        r = w.setup("--no-deploy", HAYFIND_PROFILE=prof)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        job = w.rendered()
        self.assertEqual(job["ProgramArguments"], stdlib_args(w.state))
        self.assertEqual(job["EnvironmentVariables"][S.STDLIB_SERVER], "1")
        self.assertIn("runs on /usr/bin/python3", r.stdout)
        self.assertIn("no venv yet", r.stdout)

    def test_tier_0_with_a_venv_runs_the_venv(self):
        w = self.w
        py = w.make_venv()
        prof = w.prof(EXACT)
        r = w.setup("--no-deploy", HAYFIND_PROFILE=prof)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        job = w.rendered()
        self.assertEqual(job["ProgramArguments"][0], py)
        self.assertNotIn(S.STDLIB_SERVER, job["EnvironmentVariables"])
        self.assertNotIn("runs on /usr/bin/python3", r.stdout)

    def test_a_venv_and_a_model_tier_run_the_venv(self):
        w = self.w
        py = w.make_venv()
        r = w.setup("--no-deploy", HAYFIND_PROFILE=w.prof(SMALL))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        job = w.rendered()
        self.assertEqual(job["ProgramArguments"][0], py)
        self.assertNotIn(S.STDLIB_SERVER, job["EnvironmentVariables"])
        self.assertNotIn("runs on /usr/bin/python3", r.stdout)

    def test_the_rendered_program_answers(self):
        """The job's own argv and environment, with launchd's socket swapped for one of its own."""
        w = self.w
        prof = w.prof(EXACT)
        self.assertEqual(w.setup("--no-deploy", HAYFIND_PROFILE=prof).returncode, 0)
        job = w.rendered()
        args = list(job["ProgramArguments"])
        self.assertEqual(args[0], S.SYSTEM_PYTHON)
        args[3] = str(LIBEXEC / "hayfind-run")              # the package here: --no-deploy made no code folder
        sock = os.path.join(w.state, "run", "t.sock")
        args[-1:] = ["--bind", sock]
        env = dict(job["EnvironmentVariables"])
        env.update(HOME=w.home, HAYFIND_PROFILE=prof, HAYFIND_FAKE_MODELS="1", HAYFIND_DRY_MAIL="1")
        p = subprocess.Popen(args, env=env, cwd=job["WorkingDirectory"], stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL)
        try:
            self.assertEqual(ask(sock, {"v": 1, "op": "ping"})["pid"], p.pid)
            r = ask(sock, {"v": 1, "op": "search", "query": "anything", "mode": "fast", "log": False})
            self.assertNotEqual(r.get("error"), "internal", r)
            self.assertEqual(ask(sock, {"v": 1, "op": "shutdown"}), {"ok": True, "bye": True})
            self.assertEqual(p.wait(15), 0)
        finally:
            if p.poll() is None:
                p.kill()
                p.wait(10)


def ask(sock, req, wait_s=30):
    t0 = time.monotonic()
    while True:
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.settimeout(30)
        try:
            s.connect(sock)
        except OSError:
            s.close()
            if time.monotonic() - t0 > wait_s:
                raise
            time.sleep(0.05)
            continue
        try:
            s.sendall((json.dumps(req) + "\n").encode())
            buf = b""
            while b"\n" not in buf:
                part = s.recv(65536)
                if not part:
                    break
                buf += part
        finally:
            s.close()
        return json.loads(buf.split(b"\n", 1)[0].decode())


class TestDoctorOnTheServerJob(unittest.TestCase):
    def setUp(self):
        self.w = Home(self)

    def test_a_tier_0_home_loads_a_server_job_that_can_start(self):
        w = self.w
        prof = w.prof(EXACT)
        r = w.setup("--load", "all", HAYFIND_PROFILE=prof)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        args = w.installed()["ProgramArguments"]
        self.assertTrue(os.path.exists(args[0]))
        self.assertTrue(os.path.isfile(S.server_program(args)), args)
        self.assertNotIn("isn't there yet", r.stdout)
        rc, c, out = w.doctor(HAYFIND_PROFILE=prof, STUB_LOADED="1")
        self.assertEqual(rc, 0, json.dumps(out, indent=1))
        self.assertEqual(c["job.server"]["level"], "ok", c["job.server"])

    def test_a_job_whose_program_isnt_deployed_fails(self):
        w = self.w
        prof = w.prof(EXACT)
        r = w.setup("--no-deploy", "--load", "all", HAYFIND_PROFILE=prof)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        prog = S.server_program(w.installed()["ProgramArguments"])
        self.assertEqual(prog, os.path.join(w.state, "code", "hayfind", "libexec", "hayfind-run"))
        self.assertIn("the server job's program %s isn't there yet" % prog, r.stdout)
        rc, c, _ = w.doctor(HAYFIND_PROFILE=prof, STUB_LOADED="1")
        self.assertEqual((rc, c["job.server"]["level"]), (3, "fail"), c["job.server"])
        self.assertIn("its program %s is gone" % prog, c["job.server"]["message"])
        self.assertIn("`hayfind setup --load server`", c["job.server"]["hint"])
        self.assertEqual(w.setup("--load", "server", HAYFIND_PROFILE=prof).returncode, 0)    # deploys it
        rc, c, _ = w.doctor(HAYFIND_PROFILE=prof, STUB_LOADED="1")
        self.assertEqual((rc, c["job.server"]["level"]), (0, "ok"), c["job.server"])
        self.assertEqual(S.server_program(["/x", "-I", "-B", "/p", "server"]), "/p")
        self.assertEqual(S.server_program(["/x", "/p"]), "/p")
        self.assertIsNone(S.server_program(["/x", "-I"]))

    def test_a_job_whose_interpreter_is_gone_fails(self):
        w = self.w
        prof = w.prof(SMALL)
        py = w.make_venv()
        self.assertEqual(w.setup("--load", "server", HAYFIND_PROFILE=prof).returncode, 0)
        self.assertEqual(w.installed()["ProgramArguments"][0], py)
        self.assertEqual(w.doctor(HAYFIND_PROFILE=prof, STUB_LOADED="1")[1]["job.server"]["level"], "ok")
        os.unlink(py)                                     # the venv is gone, the job still names it
        rc, c, _ = w.doctor(HAYFIND_PROFILE=prof, STUB_LOADED="1")
        self.assertEqual(rc, 3)
        self.assertEqual(c["job.server"]["level"], "fail", c["job.server"])
        self.assertIn("doesn't exist", c["job.server"]["message"])
        self.assertIn("`hayfind setup --load server`", c["job.server"]["hint"])

    def test_a_system_python_job_without_its_flags_or_with_a_venv_now_warns(self):
        w = self.w
        prof = w.prof(SMALL)
        self.assertEqual(w.setup("--load", "server", HAYFIND_PROFILE=prof).returncode, 0)
        self.assertEqual(w.doctor(HAYFIND_PROFILE=prof, STUB_LOADED="1")[1]["job.server"]["level"], "ok")
        d = w.installed()
        bare = dict(d, ProgramArguments=[S.SYSTEM_PYTHON] + d["ProgramArguments"][3:])
        w.install(bare)
        rc, c, _ = w.doctor(HAYFIND_PROFILE=prof, STUB_LOADED="1")
        self.assertEqual((rc, c["job.server"]["level"]), (0, "warn"), c["job.server"])
        self.assertIn(S.STDLIB_SERVER, c["job.server"]["message"])
        w.install(d)
        w.make_venv()                                     # a venv now, the job still on the system Python
        rc, c, _ = w.doctor(HAYFIND_PROFILE=prof, STUB_LOADED="1")
        self.assertEqual((rc, c["job.server"]["level"]), (0, "warn"), c["job.server"])
        self.assertIn("though a venv exists", c["job.server"]["message"])

    def test_on_tier_0_a_system_python_job_warns_once_a_venv_exists_and_load_moves_it(self):
        """A job rendered before the venv: it answers on tier 0, but launchd would start it again on
        /usr/bin/python3 after a change of tier, so doctor warns, and `setup --load server` moves it."""
        w = self.w
        prof = w.prof(EXACT)
        self.assertEqual(w.setup("--load", "server", HAYFIND_PROFILE=prof).returncode, 0)
        self.assertEqual(w.installed()["ProgramArguments"][0], S.SYSTEM_PYTHON)
        self.assertEqual(w.doctor(HAYFIND_PROFILE=prof, STUB_LOADED="1")[1]["job.server"]["level"], "ok")
        py = w.make_venv()
        rc, c, _ = w.doctor(HAYFIND_PROFILE=prof, STUB_LOADED="1")
        self.assertEqual((rc, c["job.server"]["level"]), (0, "warn"), c["job.server"])
        self.assertIn("after a change of tier searches by meaning would answer no-vectors", c["job.server"]["message"])
        self.assertIn("`hayfind setup --load server`", c["job.server"]["hint"])
        r = w.setup("--no-deploy", HAYFIND_PROFILE=prof)
        self.assertIn("the installed server job differs from this render: `hayfind setup --load server`", r.stdout)
        self.assertEqual(w.setup("--no-deploy", "--load", "server", HAYFIND_PROFILE=prof).returncode, 0)
        self.assertEqual(w.installed()["ProgramArguments"][0], py)
        rc, c, _ = w.doctor(HAYFIND_PROFILE=prof, STUB_LOADED="1")
        self.assertEqual((rc, c["job.server"]["level"]), (0, "ok"), c["job.server"])

    def test_setup_names_an_installed_job_it_would_change(self):
        w = self.w
        prof = w.prof(SMALL)
        self.assertEqual(w.setup("--no-deploy", "--load", "all", HAYFIND_PROFILE=prof).returncode, 0)
        r = w.setup("--no-deploy", HAYFIND_PROFILE=prof)
        self.assertNotIn("differs from this render", r.stdout)
        w.make_venv()
        r = w.setup("--no-deploy", HAYFIND_PROFILE=prof)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("the installed server job differs from this render: `hayfind setup --load server`", r.stdout)
        self.assertNotIn("installed index job", r.stdout)
        self.assertEqual(w.installed()["ProgramArguments"][0], S.SYSTEM_PYTHON, "nothing loaded unless asked")
        r = w.setup("--no-deploy", "--load", "server", HAYFIND_PROFILE=prof)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(w.installed()["ProgramArguments"][0], os.path.join(w.state, "venv", "bin", "python"))


if __name__ == "__main__":
    unittest.main()
