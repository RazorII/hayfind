"""test_s_missing_state_wording.py: the server and a first embed name a missing state folder in the one wording, on the
system Python (3.9).

    scripts/run-tests.sh test_s_missing_state_wording

Only `hayfind setup` makes the state folder (0700, excluded from Time Machine before anything lands in it). Without it:
  - `hayfind-run server serve` logs "<state folder> doesn't exist: `hayfind setup` creates it, with its Time Machine
    exclusion" and exits 3, making nothing;
  - embed.open_vec(create=True), what a first embed calls before its first commit, raises FileNotFoundError with that
    same text, making nothing.

Every child runs on this interpreter with a temp state folder that isn't there, fake models and no launchd, so no
server listens and no model loads. stdlib only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

from _harness import LIBEXEC, SRC, require_temp_home   # noqa: E402

require_temp_home("test_s_missing_state_wording")

SENTENCE = "%s doesn't exist: `hayfind setup` creates it, with its Time Machine exclusion"
EXIT_NO_HOME = 3

OPEN_VEC = r'''
import json, sys
sys.path.insert(0, sys.argv[1])
from hayfind import embed, models as M
out = {"key": str(M.MAIN)}
try:
    embed.open_vec(M.MAIN, create=True)
    out["opened"] = True
except FileNotFoundError as e:
    out["error"] = str(e)
print(json.dumps(out))
'''


class TestMissingStateWording(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="hf-msw-", dir="/tmp"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.home = os.path.join(self.tmp, "a", "state")          # a missing folder above it too

    def env(self):
        e = dict(os.environ)
        e.update({"HAYFIND_HOME": self.home, "HAYFIND_NO_LAUNCHD": "1", "HAYFIND_FAKE_MODELS": "1",
                  "PYTHONDONTWRITEBYTECODE": "1"})
        return e

    def assert_nothing_made(self):
        self.assertFalse(os.path.lexists(self.home), "the state folder was made")
        self.assertFalse(os.path.lexists(os.path.join(self.tmp, "a")), "a folder above it was made")

    def test_the_server_logs_the_one_wording_and_exits(self):
        sock = os.path.join(self.tmp, "s.sock")
        r = subprocess.run([sys.executable, "-I", "-B", str(LIBEXEC / "hayfind-run"), "server", "serve", "--bind", sock],
                           env=self.env(), capture_output=True, text=True, timeout=120, stdin=subprocess.DEVNULL,
                           cwd=self.tmp)
        self.assertEqual(r.returncode, EXIT_NO_HOME, r.stdout + r.stderr)
        lines = [ln for ln in r.stderr.splitlines() if "doesn't exist" in ln]
        self.assertEqual(len(lines), 1, r.stderr)
        self.assertTrue(lines[0].endswith(" " + SENTENCE % self.home), lines[0])
        self.assertFalse(os.path.lexists(sock))
        self.assert_nothing_made()

    def test_a_first_embed_refuses_in_the_one_wording(self):
        r = subprocess.run([sys.executable, "-I", "-B", "-c", OPEN_VEC, str(SRC)], env=self.env(),
                           capture_output=True, text=True, timeout=120, stdin=subprocess.DEVNULL, cwd=self.tmp)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        out = json.loads(r.stdout.strip().splitlines()[-1])
        self.assertNotIn("opened", out)
        self.assertEqual(out.get("error"), SENTENCE % self.home, out)
        self.assert_nothing_made()


if __name__ == "__main__":
    unittest.main()
