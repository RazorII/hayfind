"""test_v_server_pinned.py: a server knows which deployed code it runs.

    scripts/run-tests.sh test_v_server_pinned

The shims pin one resolved code-<stamp>/ folder, so a server started just before a deploy swaps the `code` link
runs the older folder's code. It takes its tree hash from that folder's own DEPLOYED.json, not from wherever the
link points by the time it starts: its status reports the code it really runs, and its first request after
the swap ends it ("new code deployed"), so the next search starts the new code.

That pin holds only for one of the state home's own deploys. A deployed copy run against another home (install's
selftest runs the deployed tests with a temp home that has no `code` link) compares the link with itself, as
before, and keeps answering.

Every subprocess gets a temp HOME and a temp HAYFIND_HOME (test_v_layout's Layout); the models are fake.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from _harness import require_temp_home          # noqa: E402
from test_v_layout import HAVE_VENV, PY, Layout  # noqa: E402


@unittest.skipUnless(HAVE_VENV, "needs the venv (numpy, sqlite-vec)")
class TestServerKnowsItsCode(unittest.TestCase):
    def setUp(self):
        require_temp_home("test_v_server_pinned")
        self.w = Layout()
        self.addCleanup(self.w.close)

    def start(self, folder, env=None):
        w = self.w
        err = open(str(w.w.root / "server.err"), "w")
        p = subprocess.Popen([PY, str(w.ls / folder / "hayfind" / "libexec" / "hayfind-run"), "server", "serve",
                              "--bind", w.sock, "--idle", "120"],
                             env=env or w.env, stdout=err, stderr=subprocess.STDOUT, cwd=str(w.w.root))
        err.close()
        w.procs.append(p)
        t0 = time.monotonic()
        while time.monotonic() - t0 < 30:
            if p.poll() is not None:
                raise AssertionError("server exited %s: %s" % (p.returncode, w.server_err()))
            if os.path.exists(w.sock):
                return p
            time.sleep(0.05)
        raise AssertionError("server never listened: %s" % w.server_err())

    def tree_hash(self, folder):
        with open(str(self.w.ls / folder / "DEPLOYED.json"), encoding="utf-8") as f:
            return json.load(f)["tree_hash"]

    def test_a_server_from_an_older_folder_reports_it_and_restarts_on_its_first_request(self):
        w = self.w
        r = w.deploy()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        a = os.readlink(str(w.ls / "code"))
        r = w.deploy("v2\n")                                  # the link moves on before the server starts
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        b = os.readlink(str(w.ls / "code"))
        self.assertNotEqual(a, b)
        self.assertNotEqual(self.tree_hash(a), self.tree_hash(b))
        p = self.start(a)                                     # runs folder a's code, pinned by the shim
        st = w.ask({"v": 1, "op": "status"}, timeout=30)
        self.assertTrue(st.get("ok"), (st, w.server_err()))
        self.assertEqual(st.get("tree_hash"), self.tree_hash(a), "the hash of the code it runs, not the link's")
        self.assertEqual(p.wait(30), 0, w.server_err())       # its first request was answered; then it left
        self.assertIn("exiting: new code deployed", w.server_err())

    def test_a_server_on_the_current_code_stays(self):
        w = self.w
        r = w.deploy()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        a = os.readlink(str(w.ls / "code"))
        p = self.start(a)
        st = w.ask({"v": 1, "op": "status"}, timeout=30)
        self.assertEqual(st.get("tree_hash"), self.tree_hash(a))
        st = w.ask({"v": 1, "op": "status"}, timeout=30)      # a second request: still the same server
        self.assertTrue(st.get("ok"), (st, w.server_err()))
        self.assertIsNone(p.poll())
        w.ask({"v": 1, "op": "shutdown"}, timeout=30)
        self.assertEqual(p.wait(30), 0, w.server_err())

    def test_a_deployed_copy_run_against_another_home_answers_every_request(self):
        w = self.w
        r = w.deploy()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        a = os.readlink(str(w.ls / "code"))
        other = w.w.root / "other-home"                       # like a selftest's temp home: no code link
        other.mkdir(mode=0o700)
        env = dict(w.env, HAYFIND_HOME=str(other))
        p = self.start(a, env=env)
        self.assertFalse(os.path.lexists(str(other / "code")))
        for _ in range(3):
            st = w.ask({"v": 1, "op": "status"}, timeout=30)
            self.assertTrue(st.get("ok"), (st, w.server_err()))
            self.assertIsNone(p.poll(), "the server left after a request: %s" % w.server_err())
        self.assertNotIn("new code deployed", w.server_err())
        w.ask({"v": 1, "op": "shutdown"}, timeout=30)
        self.assertEqual(p.wait(30), 0, w.server_err())


if __name__ == "__main__":
    unittest.main()
