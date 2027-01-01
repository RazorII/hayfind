"""test_s_first_embed.py: the stdlib half of the first-embed fix: the GPU lock's waiting callback, and the command
line's no-vectors refusal.

    scripts/run-tests.sh test_s_first_embed

GpuLock.acquire(on_wait=…) tells its caller who holds the lock while it waits: once when the wait starts, at once
when another holder takes over, and every gpu.WAIT_SAY_S seconds while the same one holds it, never on a one-try
or a wait that has ended (`embed run` prints it, in the lines embed._waiting_for makes, checked here word for word;
test_v_first_embed runs it). `hayfind search` refused no-vectors before the first embed names the next step, as its
busy refusal does, naming the index job only under a schedule policy that builds the first vectors; the other
no-vectors answers keep their own words. The lock folders are test_s_gpu's (GpuDir), temp folders under /tmp; the search server is
never reached (client.request answers from the test).
"""
from __future__ import annotations

import contextlib
import io
import json
import os
import threading
import time
import unittest
from unittest import mock

import test_s_gpu as SG                    # noqa: E402  (its temp tree, GpuDir and holder; sets the env up)
from test_s_gpu import C, G                # noqa: E402

from hayfind import cli                    # noqa: E402
from hayfind import client                 # noqa: E402
from hayfind import cmd_mcp                # noqa: E402
from hayfind import cmd_search             # noqa: E402
from hayfind import config                 # noqa: E402
from hayfind import embed                  # noqa: E402

NEXT_STEP = ("Run `hayfind embed run --full` with the Mac on power, or, once `hayfind setup --load all` has loaded "
             "the jobs, leave it to the index job, which embeds on its own while the Mac is idle and on power. "
             "Meanwhile, rerun with --exact (exact words, at once)")
BY_HAND = "Run `hayfind embed run --full` with the Mac on power. Meanwhile, rerun with --exact (exact words, at once)"
STOP_HINT = "; `hayfind server stop` lets it go now"
WHO = {"server": "the server", "embed": "the embed", "challenger": "the challenger", "replay": "the replay",
       "smoke": "the smoke", "check": "the check", "bench": "the benchmark"}


class TestOnWait(unittest.TestCase):

    def wait(self, g, wait_s, **kw):
        heard = []
        t0 = time.monotonic()
        got = G.GpuLock("embed", []).acquire(wait_s, on_wait=lambda o, s: heard.append((o, s)), **kw)
        return got, heard, time.monotonic() - t0

    def test_once_when_the_wait_starts_then_at_the_interval(self):
        with SG.GpuDir() as g:
            h = g.hold("server")
            got, heard, _ = self.wait(g, 0.6)
            self.assertFalse(got)
            self.assertEqual([(o["role"], o["pid"]) for o, _ in heard], [("server", h.pid)], "once within the interval")
            self.assertLess(heard[0][1], 0.5, "said when the wait starts")
            with mock.patch.object(G, "WAIT_SAY_S", 0.3):
                got, heard, _ = self.wait(g, 1.3)
            self.assertFalse(got)
            self.assertIn(len(heard), (2, 3, 4, 5), heard)           # 5 when a slow Mac stretches a pause to 0.3 s
            self.assertTrue(all((o["role"], o["pid"]) == ("server", h.pid) for o, _ in heard))
            gaps = [b - a for (_, a), (_, b) in zip(heard, heard[1:])]
            self.assertTrue(all(0.3 <= x < 1.0 for x in gaps), gaps)

    def test_never_on_a_one_try_or_when_the_lock_comes_at_once(self):
        with SG.GpuDir() as g:
            got, heard, _ = self.wait(g, 5)
            self.assertEqual((got, heard), (True, []), "a free lock: nothing to say")
        with SG.GpuDir() as g:
            g.hold("server")
            self.assertEqual(self.wait(g, 0)[:2], (False, []), "a one-try never waits")

    def test_another_holder_is_said_at_once_and_a_missing_label_keeps_the_last(self):
        with SG.GpuDir() as g:
            h = g.hold("embed")
            relabel = threading.Timer(0.4, G._write_json, (C.GPU.owner, {"pid": h.pid, "role": "check", "models": [],
                                                                        "started": "x", "started_epoch": 0}))
            relabel.start()
            try:
                got, heard, _ = self.wait(g, 1.0)
            finally:
                relabel.cancel()
            self.assertFalse(got)
            self.assertEqual([o["role"] for o, _ in heard], ["embed", "check"], "said again for the new holder")
            self.assertLess(heard[1][1], 0.4 + 3 * G.POLL_S, "at once, not at the interval")
        with SG.GpuDir() as g:
            h = g.hold("server")
            unlabel = threading.Timer(0.3, os.unlink, (str(C.GPU.owner),))
            unlabel.start()
            try:
                with mock.patch.object(G, "WAIT_SAY_S", 0.5):
                    got, heard, _ = self.wait(g, 1.2)
            finally:
                unlabel.cancel()
            self.assertFalse(got)
            self.assertFalse(C.GPU.owner.exists())
            self.assertGreaterEqual(len(heard), 2)
            self.assertTrue(all(o is not None and (o["role"], o["pid"]) == ("server", h.pid) for o, _ in heard),
                            "a label gone between looks: the last holder heard stands")

    def test_an_unlabelled_holder_is_said_as_none(self):
        with SG.GpuDir() as g:
            g.hold("server")
            C.GPU.owner.unlink()
            got, heard, _ = self.wait(g, 0.5)
            self.assertFalse(got)
            self.assertEqual([o for o, _ in heard], [None])


class TestTheWaitingLines(unittest.TestCase):
    """embed run's on_wait (embed._waiting_for), called as acquire calls it: the exact line for the start of the
    wait, then the later ones in seconds or whole minutes; who holds the GPU by role and pid only."""

    def lines(self, calls, key="m-key"):
        err = io.StringIO()
        say = embed._waiting_for(key)
        with contextlib.redirect_stderr(err):
            for holder, waited_s in calls:
                say(holder, waited_s)
        return err.getvalue().splitlines()

    def holder(self, role, pid=4321):
        return {"pid": pid, "role": role, "models": ["m-key@abc"], "started": "x", "started_epoch": 0,
                "cwd": "/tmp/an-invented-folder"}

    def test_the_first_line_then_seconds_then_whole_minutes(self):
        h = self.holder("server")
        self.assertEqual(self.lines([(h, 0.01), (h, 30.4), (h, 125.7)]), [
            "m-key: waiting for the GPU, held by the server (pid 4321)" + STOP_HINT,
            "m-key: still waiting for the GPU after 30 s, held by the server (pid 4321)" + STOP_HINT,
            "m-key: still waiting for the GPU after 2 min, held by the server (pid 4321)" + STOP_HINT])
        h = self.holder("replay", 77)
        self.assertEqual(self.lines([(h, 0.0), (h, 60.0), (self.holder("check", 78), 61.2)], key="other-key"), [
            "other-key: waiting for the GPU, held by the replay (pid 77)",
            "other-key: still waiting for the GPU after 1 min, held by the replay (pid 77)",
            "other-key: still waiting for the GPU after 1 min, held by the check (pid 78)"])

    def test_every_role_by_its_name_and_the_server_hint_only_for_the_server(self):
        self.assertEqual(set(WHO), set(G.ROLES))
        for role, who in WHO.items():
            hint = STOP_HINT if role == "server" else ""
            self.assertEqual(self.lines([(self.holder(role), 0.2), (self.holder(role), 95.0)]), [
                "m-key: waiting for the GPU, held by %s (pid 4321)%s" % (who, hint),
                "m-key: still waiting for the GPU after 1 min, held by %s (pid 4321)%s" % (who, hint)], role)

    def test_a_label_without_a_known_role_and_a_whole_pid_is_another_process(self):
        for o in (None, {}, "server", self.holder("gremlin"), self.holder("server", "4321"),
                  self.holder("server", True), self.holder("server", 43.0), {"role": "server"}):
            self.assertEqual(self.lines([(o, 0.3), (o, 180.0)]), [
                "m-key: waiting for the GPU, held by another process",
                "m-key: still waiting for the GPU after 3 min, held by another process"], repr(o))

    def test_never_a_path_or_anything_else_of_the_label(self):
        out = "\n".join(self.lines([(self.holder("embed"), 0.0), (self.holder("server"), 5.0)]))
        for part in ("/tmp", "an-invented-folder", "m-key@abc", "started"):
            self.assertNotIn(part, out)


def run_search(args, answer):
    """`hayfind search ARGS` with the server's answer given; (exit code, stderr, the request's fields)."""
    C.P.index_db.parent.mkdir(parents=True, exist_ok=True)
    C.P.index_db.touch()                 # the command line checks only that an index exists
    err = io.StringIO()
    env = {"CLAUDE_CODE_SESSION_ID": "", "HAYFIND_ASKER": "", "HAYFIND_NO_AUTODEPLOY": "1", "HAYFIND_NO_LAUNCHD": "1"}
    with mock.patch.dict(os.environ, env), mock.patch.object(client, "request", return_value=answer) as req, \
            contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
        rc = cli.main(list(args) + ["--no-log"])
    return rc, err.getvalue(), req.call_args


def scheduled(**schedule):
    """The profile in force with that schedule object."""
    data = {"contract": "profile", "contract_version": 1, "schedule": schedule}
    return mock.patch.object(C, "PROFILE", config.loads(json.dumps(data).encode()))


class TestTheNoVectorsRefusal(unittest.TestCase):

    def test_before_the_first_embed_it_names_the_next_step(self):
        answer = {"ok": False, "error": "no-vectors", "detail": "no vectors for m-key yet"}
        for mode in ([], ["--fast"]):
            with scheduled(policy="idle"):
                rc, err, call = run_search(["search", "which", "churn"] + mode, answer)
            self.assertEqual(rc, cli.EXIT_SERVER)
            self.assertEqual(err, "hayfind: no-vectors: no vectors for m-key yet. %s\n" % NEXT_STEP)
            self.assertNotIn("fallback_exact", call.kwargs)
        with scheduled():
            self.assertEqual(run_search(["search", "churn"], answer)[1],
                             "hayfind: no-vectors: no vectors for m-key yet. %s\n" % NEXT_STEP, "idle is the default")

    def test_a_policy_that_never_builds_the_first_vectors_leaves_the_index_job_out(self):
        """schedule.policy light never does a first build and off runs nothing (scheduler.py), so the index job
        is named only under idle."""
        answer = {"ok": False, "error": "no-vectors", "detail": "no vectors for m-key yet"}
        for policy in ({"policy": "light"}, {"policy": "off"}, {"big": "never", "new": "now"}):
            with scheduled(**policy):
                rc, err, _ = run_search(["search", "which", "churn"], answer)
            self.assertEqual(rc, cli.EXIT_SERVER)
            self.assertEqual(err, "hayfind: no-vectors: no vectors for m-key yet. %s\n" % BY_HAND, policy)

    def test_at_night_it_names_the_hours(self):
        with scheduled(big="night", new="now", night="23:00-07:00"):
            _, err, _ = run_search(["search", "churn"], {"ok": False, "error": "no-vectors",
                                                         "detail": "no vectors for m-key yet"})
        self.assertIn("embeds on its own at night, 23:00 to 07:00, on power. Meanwhile", err)

    def test_the_other_no_vectors_answers_keep_their_words(self):
        for detail in (None, "no venv at /x/bin/python: `hayfind setup --venv` makes it", "no index yet: run collect",
                       "no vectors for two words yet", "no vectors for m-key yet, really"):
            answer = {"ok": False, "error": "no-vectors"}
            if detail is not None:
                answer["detail"] = detail
            rc, err, _ = run_search(["search", "churn"], answer)
            self.assertEqual(rc, cli.EXIT_SERVER)
            self.assertEqual(err, "hayfind: no-vectors%s\n" % (": " + detail if detail else ""))
        rc, err, _ = run_search(["search", "churn"], {"ok": False, "error": "busy"})
        self.assertNotIn("embed run", err, "busy keeps its own next move")

    def test_the_mcp_tools_get_the_same_facts(self):
        """`hayfind mcp`'s search always asks with fallback_exact, so it is answered in exact mode; its refusal
        for a no-vectors answer keeps the server's detail."""
        e = cmd_mcp._refused({"ok": False, "error": "no-vectors", "detail": "no vectors for m-key yet"}, "search")
        self.assertEqual(e.kind, "no-vectors")
        self.assertIn("no vectors for m-key yet", e.text)


if __name__ == "__main__":
    unittest.main()
