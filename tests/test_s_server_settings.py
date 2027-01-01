"""test_s_server_settings.py: a running server answers only from the settings it started with, and the client
asks once more when it leaves; on the system Python (3.9).

    scripts/run-tests.sh test_s_server_settings

- A server stamps the profile file and the record of the space searches use (vec/main.json) when it starts:
  path, inode, size and mtime_ns. A file written in place, replaced, made or removed moves its stamp.
- After a profile change (one written in place, one replaced, one that appears where there was none) or a new
  space record, the next request is answered `restarting` with "retry": true and the server leaves; a shutdown is
  still answered as always; unchanged settings keep it answering. A server whose profile or selection already
  differed from the files when it started leaves on its first request (loaded_settings_current).
- client.request asks once more, of a server it starts afresh, when an answer carries "retry": once only, never
  with spawn False, and only after the old server let go of run/server.lock; end to end, a direct server that
  left for a new profile is replaced by a new one, which answers. So it does when the server closes the connection
  without an answer, for the requests that change nothing alone (client.ASKED_AGAIN).
- A server the client started on /usr/bin/python3 before there was a venv leaves on a search by meaning once one
  exists (`restarting`); a server job launchd runs on /usr/bin/python3 can't move itself, so it answers no-vectors
  naming `hayfind setup --load server`; with no venv the answer names `hayfind setup --venv`.
- A request nested too deeply to be read is a bad-request, as any line that is no JSON.

Servers are spawned on this interpreter with fake models in this file's temp state home; every profile here is a
copy of the one the runner gives, so the tier is the same. stdlib only; runs on /usr/bin/python3 3.9 and the venv
(test_v_server_settings).
"""
from __future__ import annotations

import fcntl
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import types
import unittest
from pathlib import Path
from unittest import mock

from _harness import LIBEXEC, require_temp_home   # noqa: E402

require_temp_home("test_s_server_settings")
os.makedirs(os.environ["HAYFIND_HOME"], mode=0o700, exist_ok=True)

from hayfind import client   # noqa: E402
from hayfind import common as C           # noqa: E402
from hayfind import config                # noqa: E402
from hayfind import server                # noqa: E402
from hayfind import tiers                 # noqa: E402

REQ = {"v": 1, "op": "search", "query": "lantern kite", "mode": "fast", "asker": "qa", "log": False}


def temp_dir(case, prefix):
    d = os.path.realpath(tempfile.mkdtemp(prefix=prefix, dir="/tmp"))
    case.addCleanup(shutil.rmtree, d, True)
    return d


def profile_copy(case):
    """A copy of the profile this process runs under, in a temp folder: (its path, its text)."""
    src = config.load().source
    folder = temp_dir(case, "hf-ss-p-")
    path = os.path.join(folder, "profile.json")
    if src:
        shutil.copyfile(src, path)
    else:
        with open(path, "w", encoding="utf-8") as f:
            f.write('{"contract": "profile", "contract_version": 1}\n')
    with open(path, encoding="utf-8") as f:
        return path, f.read()


def replace_file(path, text):
    """Writes `text` at `path` in one rename (a new inode), as set-tier and the space record do."""
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(tmp, path)


def remove_record():
    p = C.P.vec_dir / tiers.RECORD_NAME
    if p.exists():
        p.unlink()


def gone(pid, timeout_s=10):
    """True once no process has this pid (within timeout_s)."""
    t0 = time.monotonic()
    while time.monotonic() - t0 < timeout_s:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return True
        time.sleep(0.05)
    return False


def raw(sock, req):
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.settimeout(30)
    try:
        s.connect(sock)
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


class TestStamps(unittest.TestCase):
    def test_a_stamp_moves_with_its_file(self):
        p = os.path.join(temp_dir(self, "hf-ss-s-"), "f.json")
        gone = server._stamp(p)
        self.assertEqual(gone, (p, None, None, None))
        with open(p, "w") as f:
            f.write("{}")
        made = server._stamp(p)
        self.assertNotEqual(made, gone)
        replace_file(p, "{}")                                   # the same bytes, a new inode
        self.assertNotEqual(server._stamp(p), made)
        before = server._stamp(p)
        with open(p, "a") as f:                                 # written in place: the size moves
            f.write(" ")
        self.assertNotEqual(server._stamp(p), before)
        os.unlink(p)
        self.assertEqual(server._stamp(p), gone)

    def test_the_settings_are_the_profile_file_and_the_space_record(self):
        path, text = profile_copy(self)
        self.addCleanup(remove_record)
        with mock.patch.dict(os.environ, {"HAYFIND_PROFILE": path}):
            self.assertEqual(server.profile_file(), path)
            start = server.settings_stamps()
            self.assertEqual(start["profile"][0], path)
            self.assertEqual(start["space"], (str(C.P.vec_dir / "main.json"), None, None, None))
            replace_file(path, text)
            moved = server.settings_stamps()
            self.assertNotEqual(moved["profile"], start["profile"])
            self.assertEqual(moved["space"], start["space"])
            C.P.vec_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
            tiers.write_record(C.P.vec_dir, "f2llm-v2-0.6b", "float16", "0123abcd", "f2llm-v2-0.6b-0123abcd", "now")
            self.assertNotEqual(server.settings_stamps()["space"], moved["space"])
        home = temp_dir(self, "hf-ss-h-")
        env = {k: v for k, v in os.environ.items() if k != "HAYFIND_PROFILE"}
        env["HOME"] = home
        with mock.patch.dict(os.environ, env, clear=True):     # no variable: the default place, under HOME
            self.assertEqual(server.profile_file(), os.path.join(home, ".config", "hayfind", "profile.json"))

    def test_what_was_loaded_is_compared_with_the_files(self):
        same = types.SimpleNamespace(_select=lambda: {"main": "a"}, SELECTION={"main": "a"})
        other = types.SimpleNamespace(_select=lambda: {"main": "b"}, SELECTION={"main": "a"})
        broken = types.SimpleNamespace(_select=lambda: {}["x"], SELECTION={})
        self.assertTrue(server.loaded_settings_current(same))
        self.assertFalse(server.loaded_settings_current(other), "the selection moved")
        self.assertFalse(server.loaded_settings_current(broken), "unreadable counts as moved")
        self.assertTrue(server.loaded_settings_current(), "nothing changed since this process loaded them")
        tier0 = config.loads('{"contract": "profile", "contract_version": 1, "tier": "exact"}')
        with mock.patch.object(C, "PROFILE", tier0):
            self.assertFalse(server.loaded_settings_current(same), "the profile on disk isn't the one loaded")

    def test_a_server_that_started_on_stale_settings_leaves_on_its_first_request(self):
        with mock.patch.object(server, "loaded_settings_current", return_value=False):
            srv = server.Server("bind", None, None, 600, 5, 0, 0)
        self.assertEqual(srv.settings_moved(), "the profile changed since this server started")
        srv = server.Server("bind", None, None, 600, 5, 0, 0)
        self.assertIsNone(srv.settings_moved())


class TestTheServerLeaves(unittest.TestCase):
    """A server spawned on this interpreter on its own socket, under a profile copy."""

    def setUp(self):
        self.path, self.text = profile_copy(self)
        self.addCleanup(remove_record)
        self.procs = []
        self.log = C.P.logs / "ss-server.log"

    def tearDown(self):
        for p in self.procs:
            if p.poll() is None:
                p.kill()
            p.wait(10)

    def spawn(self, **extra):
        sock = str(C.P.run / "ss.sock")
        C.P.run.mkdir(mode=0o700, parents=True, exist_ok=True)
        C.P.logs.mkdir(mode=0o700, parents=True, exist_ok=True)
        env = client.spawn_env()
        env["HAYFIND_PROFILE"] = self.path
        env.update(extra)
        with open(str(self.log), "a") as log:
            p = subprocess.Popen([sys.executable, "-B", str(LIBEXEC / "hayfind-run"), "server", "serve", "--bind",
                                  sock], env={k: v for k, v in env.items() if v is not None}, stdout=log,
                                 stderr=subprocess.STDOUT, cwd=str(C.HOME))
        self.procs.append(p)
        t0 = time.monotonic()
        while time.monotonic() - t0 < 30:
            if p.poll() is not None:
                self.fail("the server exited (%s): %s" % (p.returncode, self.log.read_text()[-2000:]))
            if os.path.exists(sock):
                try:
                    r = raw(sock, {"v": 1, "op": "ping"})
                    if r.get("ok"):
                        return p, sock
                except OSError:
                    pass
            time.sleep(0.05)
        self.fail("the server never answered")

    def assertLeft(self, p, why):
        self.assertEqual(p.wait(15), 0)
        self.assertIn("exiting: %s" % why, self.log.read_text())

    def test_a_profile_replaced_is_answered_restarting(self):
        p, sock = self.spawn()
        replace_file(self.path, self.text)                       # set-tier writes in one rename
        r = raw(sock, {"v": 1, "op": "status"})
        self.assertEqual((r["ok"], r["error"], r["retry"]), (False, "restarting", True), r)
        self.assertIn("the profile changed", r["detail"])
        self.assertLeft(p, "the profile changed since this server started")

    def test_a_profile_written_in_place_is_answered_restarting(self):
        p, sock = self.spawn()
        with open(self.path, "w", encoding="utf-8") as f:       # a hand edit: the size moves
            f.write(self.text.rstrip("\n") + "\n\n")
        r = raw(sock, dict(REQ, mode="exact"))
        self.assertEqual((r["error"], r["retry"]), ("restarting", True), r)
        self.assertLeft(p, "the profile changed since this server started")

    def test_a_new_space_record_is_answered_restarting(self):
        p, sock = self.spawn()
        C.P.vec_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        tiers.write_record(C.P.vec_dir, "f2llm-v2-4b", "bfloat16", "0123abcd", "f2llm-v2-4b-0123abcd", "now")
        r = raw(sock, REQ)
        self.assertEqual((r["error"], r["retry"]), ("restarting", True), r)
        self.assertIn("the space searches use changed", r["detail"])
        self.assertLeft(p, "the space searches use changed since this server started")

    def test_a_profile_that_appears_where_there_was_none(self):
        home = temp_dir(self, "hf-ss-h-")
        self.path = os.path.join(home, ".config", "hayfind", "profile.json")
        p, sock = self.spawn(HOME=home, HAYFIND_PROFILE=None)      # the default place, empty: the defaults
        os.makedirs(os.path.dirname(self.path))
        with open(self.path, "w", encoding="utf-8") as f:
            f.write('{"contract": "profile", "contract_version": 1, "tier": "exact"}\n')
        r = raw(sock, {"v": 1, "op": "ping"})
        self.assertEqual(r["error"], "restarting", r)
        self.assertLeft(p, "the profile changed since this server started")

    def test_a_shutdown_is_still_answered(self):
        p, sock = self.spawn()
        replace_file(self.path, self.text)
        self.assertEqual(raw(sock, {"v": 1, "op": "shutdown"}), {"ok": True, "bye": True})
        self.assertEqual(p.wait(15), 0)
        p, sock = self.spawn()
        replace_file(self.path, self.text)
        self.assertEqual(raw(sock, {"op": "ping"})["error"], "protocol", "a request in another version: as always")
        self.assertLeft(p, "the profile changed since this server started")

    def test_unchanged_settings_keep_it_answering(self):
        p, sock = self.spawn()
        pids = set(raw(sock, {"v": 1, "op": "ping"})["pid"] for _ in range(3))
        self.assertEqual(pids, {p.pid})
        self.assertNotEqual(raw(sock, dict(REQ, mode="exact")).get("error"), "restarting")
        self.assertIsNone(p.poll(), "still up")
        self.assertEqual(raw(sock, {"v": 1, "op": "shutdown"}), {"ok": True, "bye": True})
        self.assertEqual(p.wait(15), 0)


class TestALineNobodyCanRead(unittest.TestCase):
    def test_nested_too_deeply_is_a_bad_request(self):
        """Through Server.handle in this process, over a socket pair."""
        deep = b'{"v": 1, "op": "ping", "x": ' + b"[" * 100000 + b"]" * 100000 + b"}\n"
        for line in (deep, b"{not json\n"):
            with self.subTest(start=line[:9]):
                a, b = socket.socketpair(socket.AF_UNIX, socket.SOCK_STREAM)
                self.addCleanup(a.close)
                self.addCleanup(b.close)
                t = threading.Thread(target=a.sendall, args=(line,), daemon=True)
                t.start()
                server.Server("bind", None, None, 600, 5, 0, 0).handle(b)
                t.join(10)
                a.settimeout(10)
                self.assertEqual(json.loads(a.makefile().readline()), {"ok": False, "error": "bad-request"})


class TestTheClientAsksAgain(unittest.TestCase):
    RESTARTING = {"ok": False, "error": "restarting", "retry": True, "detail": "x"}

    def ask(self, answers, op="search", **kw):
        calls, waits = [], []

        def once(op, timeout_s, spawn, fields):
            calls.append((op, spawn, dict(fields)))
            if isinstance(answers[len(calls) - 1], Exception):
                raise answers[len(calls) - 1]
            return dict(answers[len(calls) - 1])
        with mock.patch.object(client, "_request_once", once), \
                mock.patch.object(client, "wait_server_gone", lambda *a: waits.append(1) or True):
            try:
                r = client.request(op, query="q", **kw)
            except client.ServerError as e:
                r = e
        return r, calls, waits

    def test_once_on_a_retry_answer(self):
        r, calls, waits = self.ask([self.RESTARTING, {"ok": True, "pong": True}])
        self.assertEqual((r, len(calls), len(waits)), ({"ok": True, "pong": True}, 2, 1))
        self.assertEqual(calls[0], calls[1], "the same request again")

    def test_only_once(self):
        r, calls, _ = self.ask([self.RESTARTING, self.RESTARTING, {"ok": True}])
        self.assertEqual((r["error"], len(calls)), ("restarting", 2))

    def test_never_without_spawn_or_without_retry(self):
        r, calls, waits = self.ask([self.RESTARTING, {"ok": True}], spawn=False)
        self.assertEqual((r["error"], len(calls), waits), ("restarting", 1, []))
        r, calls, _ = self.ask([{"ok": False, "error": "no-vectors"}, {"ok": True}])
        self.assertEqual((r["error"], len(calls)), ("no-vectors", 1))
        r, calls, _ = self.ask([dict(self.RESTARTING, retry="yes"), {"ok": True}])
        self.assertEqual(len(calls), 1, "retry must be true itself")

    def test_a_closed_connection_is_asked_again_once_and_only_for_what_changes_nothing(self):
        closed, fine = client.ClosedError("closed"), {"ok": True}
        for op in ("ping", "status", "search", "show", "link", "history"):
            with self.subTest(op=op):
                r, calls, waits = self.ask([closed, fine], op=op)
                self.assertEqual((r, len(calls), len(waits)), (fine, 2, 1))
                r, calls, _ = self.ask([closed, closed, fine], op=op)
                self.assertEqual((r, len(calls)), (closed, 2))
        for op in ("mark", "forget", "shutdown", "replay", "report", "an-op-of-another-version"):
            with self.subTest(op=op):
                r, calls, waits = self.ask([closed, fine], op=op)
                self.assertEqual((r, len(calls), waits), (closed, 1, []))
        r, calls, _ = self.ask([closed, fine], spawn=False)
        self.assertEqual((r, len(calls)), (closed, 1))
        r, calls, _ = self.ask([client.ServerError("no answer within 1 s"), fine])
        self.assertEqual(len(calls), 1, "a server that didn't answer in time is asked no second time")
        r, calls, _ = self.ask([closed, self.RESTARTING, fine])
        self.assertEqual((r["error"], len(calls)), ("restarting", 2), "one more in all")

    def test_end_to_end_a_server_that_leaves_with_the_connection_open(self):
        """The listener takes the connection and closes it without a word, as one that is leaving does."""
        where = tempfile.mkdtemp(prefix="hf-cl-", dir="/tmp")
        self.addCleanup(shutil.rmtree, where, True)
        for closes, reset in ((1, False), (1, True), (2, False)):
            with self.subTest(closes=closes, reset=reset):
                path = os.path.join(where, "s%d%d" % (closes, reset))
                srv, asked = socket.socket(socket.AF_UNIX), []
                srv.bind(path)
                srv.listen(4)
                srv.settimeout(20)

                def answer():
                    for n in range(2):
                        try:
                            conn, _ = srv.accept()
                        except OSError:
                            return
                        with conn:
                            if n < closes:
                                asked.append(None if reset else conn.recv(65536))    # unread: the reset of a closed one
                            else:
                                asked.append(conn.recv(65536))
                                conn.sendall(b'{"ok": true, "pong": true}\n')
                t = threading.Thread(target=answer, daemon=True)
                t.start()
                with mock.patch.object(client, "ensure_server", lambda **kw: client._connect(path)), \
                        mock.patch.object(client, "wait_server_gone", lambda *a: True):
                    try:
                        got = client.request("ping", timeout_s=20)
                    except client.ServerError as e:
                        got = e
                srv.close()
                t.join(20)
                self.assertEqual(len(asked), 2)
                if closes == 1:
                    self.assertTrue(got["pong"], got)
                else:
                    self.assertIsInstance(got, client.ClosedError)
                    self.assertEqual(str(got), "the server closed the connection without answering")

    def test_it_waits_for_the_old_server_to_let_go_of_the_lock(self):
        C.P.run.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.assertTrue(client.wait_server_gone(15), "no server of an earlier test still holds it")
        fd = os.open(str(C.P.server_lock), os.O_RDWR | os.O_CREAT, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            t0 = time.monotonic()
            self.assertFalse(client.wait_server_gone(0.4))
            self.assertGreaterEqual(time.monotonic() - t0, 0.35)
            fcntl.flock(fd, fcntl.LOCK_UN)
            self.assertTrue(client.wait_server_gone(5))
        finally:
            os.close(fd)

    def test_end_to_end_a_new_server_answers_after_a_profile_change(self):
        path, text = profile_copy(self)
        missing = os.path.join(temp_dir(self, "hf-ss-v-"), "no-venv", "bin", "python")
        env = {"HAYFIND_PROFILE": path, "HAYFIND_VENV_PYTHON": missing}
        with mock.patch.dict(os.environ, env):
            self.addCleanup(self.stop_direct, env)
            first = client.request("ping")
            self.assertEqual((first["ok"], first["via"]), (True, "direct"), first)
            replace_file(path, text)
            second = client.request("ping")
            self.assertTrue(second["ok"], second)
            self.assertNotEqual(second["pid"], first["pid"], "answered by a server started afresh")
            self.assertTrue(gone(first["pid"]), "the first server left")
            third = client.request("ping")
            self.assertEqual(third["pid"], second["pid"], "settings unchanged since: the same server")

    @staticmethod
    def stop_direct(env):
        with mock.patch.dict(os.environ, env):
            try:
                client.request("shutdown", timeout_s=30, spawn=False)
            except client.ServerError:
                pass
            client.wait_server_gone(15)


class TestTheVenvHandover(unittest.TestCase):
    """A server on /usr/bin/python3 (client.STDLIB_SERVER) asked to search by meaning."""

    def answer(self, mode, venv):
        srv = server.Server(mode, None, None, 600, 5, 0, 0)
        with mock.patch.dict(os.environ, {client.STDLIB_SERVER: "1", "HAYFIND_VENV_PYTHON": venv}), \
                mock.patch.object(server.Server, "ensure_embedder", side_effect=AssertionError("loaded a model")), \
                mock.patch.object(server, "exact_only_profile", return_value=False):
            return srv, srv.dispatch(dict(REQ), os.geteuid())

    def test_a_direct_server_leaves_for_the_venv(self):
        srv, r = self.answer("bind", sys.executable)
        self.assertEqual((r["ok"], r["error"], r["retry"]), (False, "restarting", True), r)
        self.assertEqual(srv.stop, "a venv exists now")

    def test_a_job_on_the_system_python_names_the_command_that_moves_it(self):
        srv, r = self.answer("launchd", sys.executable)
        self.assertEqual(r["error"], "no-vectors", r)
        self.assertIn("`hayfind setup --load server`", r["detail"])
        self.assertNotIn("retry", r)
        self.assertIsNone(srv.stop, "launchd would start the same job again: it stays for exact searches")

    def test_with_no_venv_the_answer_names_the_command_that_makes_it(self):
        missing = str(Path(C.HOME) / "no-venv" / "bin" / "python")
        for mode in ("bind", "launchd"):
            srv, r = self.answer(mode, missing)
            self.assertEqual(r, {"ok": False, "error": "no-vectors",
                                 "detail": "no venv at %s: `hayfind setup --venv` makes it" % missing})
            self.assertIsNone(srv.stop)


if __name__ == "__main__":
    unittest.main()
