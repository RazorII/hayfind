"""test_s_server_start_state.py: a server the client starts itself never makes the state folder.

    scripts/run-tests.sh test_s_server_start_state

Only `hayfind setup` makes the state folder (0700, excluded from Time Machine before anything lands in it). So
when the state folder isn't there:
  - `hayfind server start` (and any request that would start a direct server) refuses, exit 4, naming the folder
    and `hayfind setup`, and leaves no folder behind: not the state folder, its run/ or logs/, or a missing
    folder above it;
  - client.spawn_direct() raises ServerError the same way, before it starts anything.
When the state folder is there (a folder, or a link to one), spawn_direct still makes its run/ and logs/, 0700.

Every child runs on this interpreter with a temp state home, no launchd and /usr/bin/false as the server's
interpreter, so no server ever starts. stdlib only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest

from _harness import SRC, LIBEXEC, require_temp_home   # noqa: E402

require_temp_home("test_s_server_start_state")

PROBE = r'''
import json, os, sys
sys.path.insert(0, sys.argv[1])
from hayfind import client, common as C
out = {"home": str(C.HOME)}
try:
    pid = client.spawn_direct()
    out["spawned"] = True
except client.ServerError as e:
    out["error"] = str(e)
print(json.dumps(out))
'''


class TestServerStartState(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="hf-ss-", dir="/tmp"))
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def env(self, home):
        e = dict(os.environ)
        e.update({"HAYFIND_HOME": home, "HAYFIND_NO_LAUNCHD": "1", "HAYFIND_VENV_PYTHON": "/usr/bin/false",
                  "PYTHONDONTWRITEBYTECODE": "1"})
        return e

    def probe(self, home):
        r = subprocess.run([sys.executable, "-I", "-B", "-c", PROBE, str(SRC)], env=self.env(home),
                           capture_output=True, text=True, timeout=120, stdin=subprocess.DEVNULL, cwd=self.tmp)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return json.loads(r.stdout.strip().splitlines()[-1])

    def cli(self, home, *args):
        return subprocess.run([sys.executable, "-I", "-B", str(LIBEXEC / "hayfind")] + list(args),
                              env=self.env(home), capture_output=True, text=True, timeout=120,
                              stdin=subprocess.DEVNULL, cwd=self.tmp)

    def assert_refused(self, home, text):
        self.assertIn(home, text)
        self.assertIn("`hayfind setup --no-deploy`", text)
        self.assertFalse(os.path.lexists(home), "the state folder was made: %s" % home)

    def test_server_start_refuses_without_the_state_folder(self):
        home = os.path.join(self.tmp, "state")
        r = self.cli(home, "server", "start")
        self.assertEqual(r.returncode, 4, r.stdout + r.stderr)
        self.assert_refused(home, r.stderr)

    def test_no_missing_folder_above_it_is_made_either(self):
        home = os.path.join(self.tmp, "a", "b", "state")
        r = self.cli(home, "server", "start")
        self.assertEqual(r.returncode, 4, r.stdout + r.stderr)
        self.assert_refused(home, r.stderr)
        self.assertFalse(os.path.lexists(os.path.join(self.tmp, "a")))

    def test_spawn_direct_refuses_before_it_starts_anything(self):
        home = os.path.join(self.tmp, "state")
        out = self.probe(home)
        self.assertNotIn("spawned", out)
        self.assert_refused(home, out.get("error", ""))

    def test_an_existing_state_folder_gets_run_and_logs_0700(self):
        real = os.path.join(self.tmp, "real")
        os.mkdir(real, 0o700)
        link = os.path.join(self.tmp, "link")
        os.symlink(real, link)
        for home in (real, link):
            with self.subTest(home=home):
                for sub in ("run", "logs"):
                    shutil.rmtree(os.path.join(real, sub), True)
                out = self.probe(home)
                self.assertIs(out.get("spawned"), True, out)
                for sub in ("run", "logs"):
                    st = os.lstat(os.path.join(real, sub))
                    self.assertTrue(stat.S_ISDIR(st.st_mode))
                    self.assertEqual(stat.S_IMODE(st.st_mode), 0o700, sub)


if __name__ == "__main__":
    unittest.main()
