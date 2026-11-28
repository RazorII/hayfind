"""test_s_autodeploy_setup.py: the command line's automatic deploy and its venv runs, beside setup and doctor, on
the system Python (3.9).

    scripts/run-tests.sh test_s_autodeploy_setup

- `setup` and `doctor` never deploy first (doctor changes nothing; setup deploys as one of its own steps), while
  another command does, and that deploy asks deploy.sh to record the commit (_HAYFIND_DEPLOY_GIT=1);
- a module run on the venv (exec_venv) gets the offline and telemetry-off variables a server the client starts
  itself gets (client.OFFLINE_ENV).

In-process, with subprocess.run, os.execve and os.chdir replaced (the venv's Python named through
HAYFIND_VENV_PYTHON): nothing runs and nothing is deployed. stdlib only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from _harness import require_temp_home   # noqa: E402

require_temp_home("test_s_autodeploy_setup")

from hayfind import cli                 # noqa: E402
from hayfind import client              # noqa: E402
from hayfind import common as C         # noqa: E402


class Executed(Exception):
    pass


class TestAutodeploy(unittest.TestCase):
    def test_setup_and_doctor_never_deploy_first(self):
        root = Path(os.path.realpath(tempfile.mkdtemp(prefix="hf-ad-", dir="/tmp")))
        self.addCleanup(shutil.rmtree, str(root), True)
        (root / "code").mkdir()
        calls = []

        def fake_run(argv, *a, **kw):
            calls.append(([str(x) for x in argv], kw.get("env")))
            return subprocess.CompletedProcess(argv, 0, "", "")

        env = dict((k, v) for k, v in os.environ.items() if k != "HAYFIND_NO_AUTODEPLOY")
        with mock.patch.dict(os.environ, env, clear=True), mock.patch.object(C.P, "code", root / "code"), \
                mock.patch.object(cli, "running_from_deploy", lambda: False), \
                mock.patch.object(cli.subprocess, "run", fake_run):
            for cmd in ("setup", "doctor"):
                cli.maybe_autodeploy(cmd)
            self.assertEqual(calls, [])
            cli.maybe_autodeploy("gc")                         # the control: another command deploys
        deploys = [c for c in calls if c[0][-1].endswith("deploy.sh")]
        self.assertEqual(len(deploys), 1, calls)
        self.assertEqual((deploys[0][1] or {}).get("_HAYFIND_DEPLOY_GIT"), "1")


class TestExecVenv(unittest.TestCase):
    def test_a_venv_run_has_telemetry_off(self):
        got = {}

        def fake_execve(path, argv, env):
            got.update(env)
            raise Executed()

        with mock.patch.dict(os.environ, {"HAYFIND_VENV_PYTHON": "/usr/bin/true"}), \
                mock.patch.object(cli.os, "chdir", lambda p: None), \
                mock.patch.object(cli.os, "execve", fake_execve):
            with self.assertRaises(Executed):
                cli.exec_venv("embed", ["run"])
        self.assertTrue(set(client.OFFLINE_ENV) >= {"HF_HUB_DISABLE_TELEMETRY", "DO_NOT_TRACK",
                                                     "ORT_DISABLE_TELEMETRY"})
        for k, v in sorted(client.OFFLINE_ENV.items()):
            self.assertEqual(got.get(k), v, k)


if __name__ == "__main__":
    unittest.main()
