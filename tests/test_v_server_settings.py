"""test_v_server_settings.py: a running server follows a change of tier, a promotion and a new venv, end to end on
the venv, with fake models; and the checks of test_s_server_settings on the venv's Python.

    scripts/run-tests.sh test_v_server_settings

- Tier 0, then `profile set-tier small` while the direct server started on /usr/bin/python3 for the exact tier is
  still up: the next `search --fast` is answered fast, by a server on the venv, not in exact mode.
- `set-tier medium`, then a server on the venv is up (an exact search started it, so the profile is the one it
  read); a new note collected, and the new space built and promoted: the next `search --fast` searches the new
  space, which holds the new note, with no "index building" note; the server left because the space moved.
- The server job setup renders on tier 0 with a venv runs the venv: started from its own argv and environment,
  it answers in exact mode; after `set-tier small` it leaves (`restarting`), and the same job started again, as
  launchd would, answers fast from the new tier.
- A direct server started on /usr/bin/python3 because there was no venv: once a venv exists, the next search by
  meaning is answered fast (the client asks again, of a server on the venv), not refused.

The command line runs on /usr/bin/python3 and embed on this venv, as in production; every note is invented.
"""
from __future__ import annotations

import json
import os
import plistlib
import subprocess
import sys
import time
import unittest

from _harness import LIBEXEC, require_temp_home   # noqa: E402

require_temp_home("test_v_server_settings")
os.environ.setdefault("HAYFIND_FAKE_MODELS", "1")

import test_s_server_settings as _s       # noqa: E402
from test_v_tiers import VPY, World        # noqa: E402

SMALL = {"contract": "profile", "contract_version": 1, "tier": "small",
         "models": {"embedder": "f2llm-v2-0.6b", "reranker": None}}


class TestStamps(_s.TestStamps):
    pass


class TestTheServerLeaves(_s.TestTheServerLeaves):
    pass


class TestTheClientAsksAgain(_s.TestTheClientAsksAgain):
    pass


class TestTheVenvHandover(_s.TestTheVenvHandover):
    pass


class EndToEnd(unittest.TestCase):
    def setUp(self):
        self.w = World(SMALL)
        self.addCleanup(self.w.close)
        self.venv = VPY
        self.addCleanup(self.stop)
        self.w.ok(self.w.cli("collect", "--source", "file", "--json"))
        self.w.ok(self.w.embed("run", "--model", "main"))

    def stop(self):
        self.w.cli("server", "stop", HAYFIND_VENV_PYTHON=self.venv)

    def search(self, *words):
        r = self.w.cli("search", *(list(words) + ["-k", "3", "--json", "--no-log"]), HAYFIND_VENV_PYTHON=self.venv)
        if r.returncode != 0:
            raise AssertionError("search exited %d: %s" % (r.returncode, (r.stdout + r.stderr)[-2000:]))
        return json.loads(r.stdout)

    def server_log(self):
        p = self.w.state / "logs" / "server.log"
        return p.read_text() if p.exists() else ""


class TestAChangeOfTierReachesARunningServer(EndToEnd):
    def test_tier_0_then_small(self):
        w = self.w
        w.ok(w.cli("profile", "set-tier", "exact"))
        before = self.search("lantern", "--fast")
        self.assertEqual(before["mode_used"], "exact", before)
        w.ok(w.cli("profile", "set-tier", "small"))
        after = self.search("lantern", "--fast")
        self.assertEqual(after["mode_used"], "fast", after)
        self.assertTrue(after["results"], after)
        self.assertFalse([n for n in after["notes"] if "index building" in n], after["notes"])
        self.assertIn("exiting: the profile changed since this server started", self.server_log())


class TestAPromotionReachesARunningServer(EndToEnd):
    def test_the_new_space_and_its_new_note(self):
        w = self.w
        w.ok(w.cli("profile", "set-tier", "medium"))          # before the server starts: only the space moves
        self.assertEqual(self.search("kayak", "--exact")["mode_used"], "exact")     # a server on the venv is up
        (w.root / "note-new.md").write_text("# Hangar\n\nthe zeppelin hangar opens at dawn.\n", encoding="utf-8")
        w.ok(w.cli("collect", "--source", "file", "--json"))
        r = w.ok(w.embed("run", "--model", "next", "--incremental", "--max-minutes", "20"))
        self.assertIn("promoted", r.stderr)
        self.assertEqual(w.record()["key"], "f2llm-v2-4b")
        got = self.search("zeppelin", "--fast")
        self.assertEqual(got["mode_used"], "fast", got)
        self.assertTrue(got["results"][0]["doc_id"].endswith("note-new.md"), got["results"])
        self.assertFalse([n for n in got["notes"] if "index building" in n], got["notes"])
        log = self.server_log()
        self.assertIn("exiting: the space searches use changed since this server started", log)
        self.assertNotIn("exiting: the profile changed", log)


def ask(sock, req, wait_s=60):
    """One request on `sock`, waiting up to wait_s for a server to listen there."""
    t0 = time.monotonic()
    while True:
        try:
            return _s.raw(sock, req)
        except (ConnectionRefusedError, FileNotFoundError):
            if time.monotonic() - t0 > wait_s:
                raise
            time.sleep(0.05)


class TestTheServerJobFollowsAChangeOfTier(EndToEnd):
    """The server job as setup renders it on tier 0 with a venv, run from its own argv and environment (launchd's
    socket swapped for one of its own, the package here for the deployed one), started again as launchd would."""

    def test_tier_0_with_a_venv_then_small(self):
        from hayfind import setup as S
        w = self.w
        w.ok(w.cli("profile", "set-tier", "exact"))
        venv = w.state / "venv" / "bin" / "python"
        venv.parent.mkdir(parents=True)
        venv.write_text('#!/bin/sh\nexec "%s" "$@"\n' % VPY)
        venv.chmod(0o755)
        env = w.env()
        job = plistlib.loads(S.render("server", str(w.state), env)[1])
        args = list(job["ProgramArguments"])
        self.assertEqual(args[0], str(venv), "a venv: the job runs it, tier 0 or not")
        self.assertNotIn(S.STDLIB_SERVER, job["EnvironmentVariables"])
        self.assertEqual(args[1:], ["-I", "-B", str(w.state / "code" / "hayfind" / "libexec" / "hayfind-run"), "server",
                                    "serve", "--launchd"])
        sock = str(w.state / "run" / "job.sock")
        args[3:] = [str(LIBEXEC / "hayfind-run"), "server", "serve", "--bind", sock]
        run_env = dict(env)
        run_env.update(job["EnvironmentVariables"])
        log = w.base / "job.log"

        def start():
            with open(str(log), "a") as f:
                p = subprocess.Popen(args, env=run_env, cwd=job["WorkingDirectory"], stdin=subprocess.DEVNULL,
                                     stdout=f, stderr=f)
            self.addCleanup(lambda: p.poll() is None and (p.kill(), p.wait(10)))
            return p

        req = {"v": 1, "op": "search", "query": "lantern", "mode": "fast", "k": 3, "log": False}
        first = start()
        r = ask(sock, req)
        self.assertEqual((r.get("ok"), r.get("mode_used")), (True, "exact"), r)
        w.ok(w.cli("profile", "set-tier", "small"))
        r = ask(sock, req)
        self.assertEqual((r.get("ok"), r.get("error"), r.get("retry")), (False, "restarting", True), r)
        self.assertEqual(first.wait(30), 0)
        self.assertIn("exiting: the profile changed since this server started", log.read_text())
        second = start()                                         # launchd starts the same job again
        r = ask(sock, req)
        self.assertEqual((r.get("ok"), r.get("mode_used")), (True, "fast"), r)
        self.assertTrue(r["results"], r)
        self.assertEqual(ask(sock, {"v": 1, "op": "shutdown"}), {"ok": True, "bye": True})
        self.assertEqual(second.wait(30), 0)


class TestANewVenvReachesARunningServer(EndToEnd):
    def test_a_search_by_meaning_after_the_venv_appears(self):
        w = self.w
        self.venv = str(w.base / "later" / "python")                 # no venv yet: the server on /usr/bin/python3
        first = self.search("lantern", "--exact")
        self.assertEqual(first["mode_used"], "exact")
        os.makedirs(os.path.dirname(self.venv))
        with open(self.venv, "w") as f:
            f.write('#!/bin/sh\nexec "%s" "$@"\n' % VPY)
        os.chmod(self.venv, 0o755)
        got = self.search("lantern", "--fast")                     # not exit 4: asked again, of a venv server
        self.assertEqual(got["mode_used"], "fast", got)
        self.assertTrue(got["results"])
        self.assertIn("exiting: a venv exists now", self.server_log())


if __name__ == "__main__":
    unittest.main()
