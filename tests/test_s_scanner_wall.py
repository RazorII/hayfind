"""test_s_scanner_wall.py: what Betterleaks can reach behind its wall (scanner.py's rules for sandbox-exec).

    scripts/run-tests.sh test_s_scanner_wall

The rules themselves, tried with small programs in Betterleaks' place: no connection, not even to this Mac, no file,
no other program. Then Betterleaks behind them, and once more where the first try to reach
the network ends it at once: a scan and its version go through all the same, so it neither asks a service nor looks for
an update. Nothing here leaves this Mac: the listener is on 127.0.0.1. sandbox-exec can't start inside a sandbox with
other rules, so these tests are skipped where the suite itself runs in one; test_s_scanner.py tests the rest there.

stdlib only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import os
import secrets
import shutil
import socket
import string
import subprocess
import tempfile
import unittest
from unittest import mock

from _harness import require_temp_home, temp_tree  # noqa: E402

_T = temp_tree("hf-sw-")         # a temp tree for every folder, unless the runner gave one
os.environ.setdefault("HAYFIND_FAKE_MODELS", "1")
os.environ.setdefault("HAYFIND_DRY_MAIL", "1")
require_temp_home("test_s_scanner_wall")

from hayfind import redact as X            # noqa: E402
from hayfind import scanner as S           # noqa: E402
import _scanners as SC                     # noqa: E402

CAN = subprocess.run([S.SANDBOX_EXEC, "-p", "(version 1)(allow default)", "/usr/bin/true"],
                     stderr=subprocess.DEVNULL).returncode == 0
KILLS = S._WALL.replace("(deny network*)", "(deny network* (with send-signal SIGKILL))")


@unittest.skipUnless(CAN, "sandbox-exec can't start here: this test runs in a sandbox already")
class TestTheWall(unittest.TestCase):
    def setUp(self):
        self.dir = os.path.realpath(tempfile.mkdtemp(prefix="hf-sw-", dir="/tmp"))
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.work = os.path.join(self.dir, "work")
        os.mkdir(self.work)

    def run_(self, cmd, wall=True):
        return subprocess.run(S._walled(cmd) if wall else cmd, capture_output=True, timeout=60).returncode

    def connect(self):
        one = socket.socket()
        self.addCleanup(one.close)
        one.bind(("127.0.0.1", 0))
        one.listen(5)
        return ["/usr/bin/nc", "-z", "-w", "5", "127.0.0.1", str(one.getsockname()[1])]

    def test_no_connection(self):
        cmd = self.connect()
        self.assertEqual(self.run_(cmd, wall=False), 0, "the listener answers")
        self.assertNotEqual(self.run_(cmd), 0)

    def test_a_try_can_end_it(self):
        """What the test below rests on."""
        with mock.patch.object(S, "_WALL", KILLS):
            self.assertEqual(self.run_(self.connect()), -9)
            self.assertEqual(self.run_(["/usr/bin/true"]), 0)

    def test_no_file(self):
        path = os.path.join(self.work, "in")
        for wall in (True, False):
            self.run_(["/usr/bin/touch", path], wall)
            self.assertEqual(os.path.exists(path), not wall)

    def test_no_other_program(self):
        self.assertEqual(self.run_(["/usr/bin/env", "/usr/bin/true"], wall=False), 0)
        self.assertNotEqual(self.run_(["/usr/bin/env", "/usr/bin/true"]), 0)

    @unittest.skipUnless(SC.have(SC.BETTERLEAKS), "needs Betterleaks")
    def test_betterleaks_behind_it(self):
        letters = string.ascii_letters.replace("l", "").replace("L", "") + string.digits
        for name, wall in (("refused", S._WALL), ("ended", KILLS)):
            pat = "ghp_" + "".join(secrets.choice(letters) for _ in range(36))      # GitHub's token shape, random
            with self.subTest(a_try=name), mock.patch.object(S, "_WALL", wall), SC.use(SC.BETTERLEAKS), \
                    mock.patch.dict(S.Scanner._versions, clear=True):
                self.assertEqual(X._scanner_version(), SC.BETTERLEAKS.measured)
                out = X.scan_and_redact([("a", "my token is %s ok\n" % pat)], self.work)
                self.assertEqual(out["a"], ("my token is [redacted: github-pat] ok\n", 1, ["github-pat"]))


if __name__ == "__main__":
    unittest.main()
