"""test_s_calibrate_state.py: writing the reword calibration never makes the state folder.

    scripts/run-tests.sh test_s_calibrate_state

Only `hayfind setup` makes the state folder (0700, excluded from Time Machine before anything lands in it). So
`hayfind calibrate-reword --queries F --reword F --write` without one refuses, exit 3, naming the folder and
`hayfind setup`, and makes nothing: not the state folder, its state/ or a missing folder above it. With the state
folder there it writes state/reword-calibration.json as before.

Every child runs on this interpreter with a temp state home and invented benchmark files (one-hot query vectors,
made-up questions). stdlib only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

from _harness import LIBEXEC, require_temp_home   # noqa: E402

require_temp_home("test_s_calibrate_state")

PROMPT = "query: "


class TestCalibrateState(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="hf-cs-", dir="/tmp"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        vecs, reword = {}, {}

        def key(t):
            return hashlib.sha1((PROMPT + "\x00" + t).encode()).hexdigest()
        for i in range(30):
            q, w = "invented question %d" % i, "invented rewrite %d" % i
            vecs[key(q)] = [1.0 if j == i else 0.0 for j in range(32)]
            vecs[key(w)] = [1.0 if j == i else (0.05 if j == 31 else 0.0) for j in range(32)]
            reword[q] = {"rewrite": w}
        self.q, self.r = os.path.join(self.tmp, "q.json"), os.path.join(self.tmp, "r.json")
        for path, obj in ((self.q, vecs), (self.r, reword)):
            with open(path, "w") as f:
                json.dump(obj, f)

    def cli(self, home, *args):
        e = dict(os.environ)
        e.update({"HAYFIND_HOME": home, "HAYFIND_NO_LAUNCHD": "1", "PYTHONDONTWRITEBYTECODE": "1"})
        return subprocess.run([sys.executable, "-I", "-B", str(LIBEXEC / "hayfind"), "calibrate-reword",
                               "--queries", self.q, "--reword", self.r] + list(args), env=e, capture_output=True,
                              text=True, timeout=120, stdin=subprocess.DEVNULL, cwd=self.tmp)

    def test_write_refuses_without_the_state_folder_and_makes_nothing(self):
        home = os.path.join(self.tmp, "a", "state")
        r = self.cli(home, "--write")
        self.assertEqual(r.returncode, 3, r.stdout + r.stderr)
        self.assertIn(home, r.stderr)
        self.assertIn("`hayfind setup --no-deploy`", r.stderr)
        self.assertFalse(os.path.lexists(os.path.join(self.tmp, "a")), "a folder was made")

    def test_without_write_nothing_is_made_either(self):
        home = os.path.join(self.tmp, "a", "state")
        r = self.cli(home)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("not written", r.stdout)
        self.assertFalse(os.path.lexists(os.path.join(self.tmp, "a")))

    def test_write_with_the_state_folder_writes_the_calibration(self):
        home = os.path.join(self.tmp, "state")
        os.mkdir(home, 0o700)
        r = self.cli(home, "--write")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        with open(os.path.join(home, "state", "reword-calibration.json")) as f:
            self.assertIn("threshold", json.load(f))


if __name__ == "__main__":
    unittest.main()
