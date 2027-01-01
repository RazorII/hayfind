"""_mcp_handover_checks.py: `hayfind mcp` running a new install of hayfind in its own place after an upgrade (the
module doc's switch), which test_s_mcp_handover (/usr/bin/python3) and test_v_mcp_handover (the venv) both run.

What they hold the code to:
  * an idle server whose package was installed again runs the new install in its own process: the same pid and
    pipes, the new version answering initialize and the calls, no sooner than SWITCH_SETTLE_S after the install and
    within the time its constants allow (SWITCH_POLL_S, SWITCH_SETTLE_S, SWITCH_TEST_S), its start test begun
    within 10 s of the install; the same version installed again (a new file, nothing else changed) switches too;
  * nothing lost: bursts of pings and initialize written around the switch are each answered once, in order; a line
    cut in two across the switch is answered by the new version; a line's first part in the server's own buffer
    holds the switch until the line is answered;
  * nothing pending: a call in flight is answered by the old version, and the switch comes SWITCH_SETTLE_S after it;
    a call cancelled before its turn doesn't hold the switch;
  * an install that keeps changing isn't tried until it has stayed the same for SWITCH_SETTLE_S;
  * a new install that doesn't start (a syntax error) is never run: the old version answers on, one stderr line,
    the next start test SWITCH_GAP_S later, and a working install after it switches; nor is one installed while
    another was tested, untested; a start test past its time leaves no in-use marker;
  * no second switch within SWITCH_GAP_S of the first;
  * the in-use marker: the old code folder's goes with the exec, the new one's is there after it;
  * what the new version takes over: the protocol agreed at initialize (a progress message's form), the state
    variable gone from its environment, one stderr line; listChanged true, and notifications/tools/list_changed only
    after a switch whose tools differ; a state another process left in the environment is dropped unread;
  * in this process: an input without a descriptor (a BytesIO) is read as before and never checked; with one, no
    check while a call is pending or a message taken in is being answered; take_over reads only a state it can
    trust, the one this process wrote; one constant turns listChanged and the notification off together; the
    check's own rules (the settle time, the gap, one line per install, the line without a version for an install
    whose version it can't read, an install replaced while it was tested settles and is tested again);
  * no import during calls: after start, searches and a read through the in-process server import no hayfind
    module in the threads of `hayfind mcp`; and in a process that never imports the search server, every hayfind
    module cmd_mcp imports inside a function, and each in PRELOAD, is loaded before it serves.
Every version, path and tool here is invented. The tests set the four times through SWITCH_TIMES (a hook honoured
only with HAYFIND_FAKE_MODELS=1); the first runs on the constants themselves.

stdlib only; runs on /usr/bin/python3 3.9 and the venv.
"""
from __future__ import annotations

import ast
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from unittest import mock

import _mcp_checks as M                    # noqa: E402  (the temp home, the fake server, the messages)
from _harness import HERE, PKG, SRC, FIRST_ROOT_VAR   # noqa: E402
from _reader_plugin import write_profile   # noqa: E402

from hayfind import cmd_mcp as MCP         # noqa: E402

VERSION_A, VERSION_B, VERSION_C = "9.4.1", "9.4.2", "9.4.3"
FAST = (0.2, 1.0, 30.0, 3.0)        # poll, settle, test, gap: short, with a start test that may take long
WAIT = 90                           # the most one step waits, far past what it needs, for a loaded Mac
SWITCHED = r"^hayfind mcp: switched to hayfind %s from %s, in the same process$"
FAILED = r"^hayfind mcp: hayfind %s is installed but doesn't start \((\w+)\); hayfind %s answers until it does$"
LIST_CHANGED = "notifications/tools/list_changed"
TAG = re.compile(r"v=(\S+) pid=(\d+) state=(\w+)")

# The command an app runs, at a fixed path, on whichever copy of the package sits in the site folder. Its stand-in
# search server answers with what it runs as: the version, the pid and whether the switch's state variable is set.
LAUNCHER = '''#!@EXE@ -IB
import os
import sys
import time

sys.dont_write_bytecode = True
sys.path.insert(0, @SITE@)
with open(@STARTS@, "a") as f:
    f.write("%d %.6f\\n" % (os.getpid(), time.time()))
import hayfind
if not hayfind.__file__.startswith(@SITE@ + os.sep):
    sys.exit(97)
from hayfind import client


def fake(op, timeout_s=150, spawn=True, **fields):
    q = str(fields.get("query") or "")
    if q.startswith("slow "):
        time.sleep(float(q.split()[1]))
    tag = "v=%s pid=%d state=%s" % (hayfind.__version__, os.getpid(), "set" if @STATE@ in os.environ else "unset")
    if op != "search":
        return {"ok": False, "error": "bad-request"}
    return {"ok": True, "search_id": 4, "mode_used": "fast", "notes": [], "results": [
        {"rank": 1, "doc_id": "file:yard/shed.md", "source": "file", "title": tag, "date": "2026-05-10",
         "path": "yard/shed.md", "snippet": "an invented snippet", "state": "live", "flags": []}]}


client.request = fake
if os.environ.get("HFSW_PROGRESS_S"):
    from hayfind import cmd_mcp
    cmd_mcp.PROGRESS_EVERY_S = float(os.environ["HFSW_PROGRESS_S"])
from hayfind import cli
sys.exit(cli.main())
'''


class _Installs(object):
    """A site folder whose `hayfind` is one copy of the package or another, installed by renaming (as an upgrade
    replaces the files), and the launcher that runs it."""

    def setUp(self):
        M.wipe_home()
        for v in ("CLAUDE_CODE_SESSION_ID", "HAYFIND_ASKER", "HAYFIND_FAKE_PEER_UID"):
            os.environ.pop(v, None)
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="hf-sw-", dir="/tmp"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.n = 0
        self.site = os.path.join(self.tmp, "site")
        self.state = os.path.join(self.tmp, "state")
        self.home = os.path.join(self.tmp, "home")
        self.root = os.path.join(self.tmp, "root")
        for d in (self.site, self.state, self.home, self.root, os.path.join(self.tmp, "bin")):
            os.makedirs(d, mode=0o700)
        self.starts_path = os.path.join(self.tmp, "starts.txt")
        self.launcher = os.path.join(self.tmp, "bin", "hayfind")
        text = LAUNCHER
        for k, v in (("@EXE@", sys.executable), ("@SITE@", repr(self.site)), ("@STARTS@", repr(self.starts_path)),
                     ("@STATE@", repr(MCP.SWITCH_STATE))):
            text = text.replace(k, v)
        self.assertFalse(re.search(r"\s", sys.executable), "a launcher line can't hold this interpreter's path")
        with open(self.launcher, "w", encoding="utf-8") as f:
            f.write(text)
        os.chmod(self.launcher, 0o755)
        self.profile = write_profile(os.path.join(self.tmp, "profile.json"))

    def copy(self, version, edit=None, broken=False):
        """A copy of the package with `version`, `edit` ((old, new) once in its cmd_mcp.py) made, or a syntax
        error in its cmd_mcp.py."""
        self.n += 1
        dst = os.path.join(self.tmp, "copies", str(self.n), "hayfind")
        shutil.copytree(str(PKG), dst, ignore=shutil.ignore_patterns("__pycache__"))
        init = os.path.join(dst, "__init__.py")
        with open(init, encoding="utf-8") as f:
            text = f.read()
        text, k = re.subn(r'^__version__ = "[^"]*"$', '__version__ = "%s"' % version, text, flags=re.M)
        self.assertEqual(k, 1)
        with open(init, "w", encoding="utf-8") as f:
            f.write(text)
        mod = os.path.join(dst, "cmd_mcp.py")
        with open(mod, encoding="utf-8") as f:
            text = f.read()
        if edit is not None:
            self.assertEqual(text.count(edit[0]), 1)
            text = text.replace(edit[0], edit[1])
        if broken:
            text += "\nthis line is not python\n"
        with open(mod, "w", encoding="utf-8") as f:
            f.write(text)
        return dst

    def install(self, copy):
        here = os.path.join(self.site, "hayfind")
        if os.path.exists(here):
            self.n += 1
            os.rename(here, os.path.join(self.tmp, "gone-%d" % self.n))
        os.rename(copy, here)

    def init_file(self):
        return os.path.join(self.site, "hayfind", "__init__.py")

    def starts(self):
        """(pid, wall-clock time) of each start of the launcher: the server's, each start test's, and each exec."""
        try:
            with open(self.starts_path, encoding="utf-8") as f:
                return [(int(a), float(b)) for a, b in (x.split() for x in f if x.strip())]
        except FileNotFoundError:
            return []

    def wait_starts(self, n):
        end = time.monotonic() + WAIT
        while len(self.starts()) < n:
            self.assertLess(time.monotonic(), end, "the launcher didn't start %d times" % n)
            time.sleep(0.02)
        return self.starts()

    def deploy(self, name):
        """A code folder in the state folder as deploy.sh leaves one, with a copied plug-in folder, and the state
        folder's `code` link moved to it."""
        code = os.path.join(self.state, name)
        os.makedirs(os.path.join(code, "plugins", "p1"))
        with open(os.path.join(code, "DEPLOYED.json"), "w", encoding="utf-8") as f:
            json.dump({"plugins": {os.path.join(self.tmp, "an-invented-plugin-folder"): "plugins/p1"}}, f)
        link = os.path.join(self.state, "code")
        os.symlink(name, link + ".new")
        os.rename(link + ".new", link)

    def start(self, times=FAST, env=None):
        return Proc(self, times, env)


class Proc(object):
    """`hayfind mcp --no-log` started from the launcher through pipes; its stdout read as messages and its stderr as
    lines, each with the monotonic time it came."""

    def __init__(self, case, times, env):
        self.case = case
        e = {"HOME": case.home, "PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "LANG": "en_US.UTF-8",
             "HAYFIND_HOME": case.state, "HAYFIND_PROFILE": case.profile, "HAYFIND_NO_AUTODEPLOY": "1",
             "HAYFIND_FAKE_MODELS": "1", "HAYFIND_NO_LAUNCHD": "1", "HAYFIND_DRY_MAIL": "1",
             "PYTHONDONTWRITEBYTECODE": "1", FIRST_ROOT_VAR: case.root}
        for var in ("HAYFIND_PROJECTS", "HAYFIND_REM_DIR", "HAYFIND_GPU_DIR", "HAYFIND_NOTES_DB", "TZ"):
            if os.environ.get(var):
                e[var] = os.environ[var]
        if times is not None:
            e[MCP.SWITCH_TIMES] = ",".join("%g" % x for x in times)
        e.update(env or {})
        self.cv = threading.Condition()
        self.msgs = []
        self.err = []
        self.proc = subprocess.Popen([case.launcher, "mcp", "--no-log"], stdin=subprocess.PIPE,
                                     stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=e, cwd=case.tmp)
        case.addCleanup(self.kill)
        for fn in (self._out, self._err):
            t = threading.Thread(target=fn)
            t.daemon = True
            t.start()

    def _out(self):
        for raw in iter(self.proc.stdout.readline, b""):
            with self.cv:
                self.msgs.append((time.monotonic(), json.loads(raw.decode("utf-8"))))
                self.cv.notify_all()

    def _err(self):
        for raw in iter(self.proc.stderr.readline, b""):
            with self.cv:
                self.err.append((time.monotonic(), raw.decode("utf-8", "replace").rstrip("\n")))
                self.cv.notify_all()

    def wait(self, find, what, timeout=WAIT):
        end = time.monotonic() + timeout
        with self.cv:
            while True:
                got = find()
                if got:
                    return got
                left = end - time.monotonic()
                self.case.assertGreater(left, 0, "%s didn't come in time; stderr: %s"
                                        % (what, [x for _, x in self.err]))
                self.cv.wait(min(left, 0.5))

    def answer(self, mid, timeout=WAIT):
        """(when the answer to `mid` came, the answer)."""
        return self.wait(lambda: next(((t, m) for t, m in self.msgs if isinstance(m, dict) and m.get("id") == mid),
                                      None), "the answer to %r" % (mid,), timeout)

    def err_line(self, pattern, timeout=WAIT):
        """(when the first stderr line matching `pattern` came, the line)."""
        return self.wait(lambda: next(((t, x) for t, x in self.err if re.match(pattern, x)), None),
                         "a stderr line like %r" % pattern, timeout)

    def err_lines(self, pattern):
        with self.cv:
            return [x for _, x in self.err if re.match(pattern, x)]

    def notes(self, method):
        with self.cv:
            return [(t, m) for t, m in self.msgs if isinstance(m, dict) and m.get("method") == method]

    def send_raw(self, data):
        self.proc.stdin.write(data)
        self.proc.stdin.flush()

    def send(self, *msgs):
        self.send_raw(M.lines(*msgs))

    def init(self, mid, version="2025-06-18"):
        self.send(M.req("initialize", mid, {"protocolVersion": version, "capabilities": {},
                                            "clientInfo": {"name": "an-invented-client", "version": "1"}}))
        return self.answer(mid)[1]["result"]

    def search(self, mid, query="lantern", meta=None):
        """(when the answer came, (version, pid, the state variable) as its stand-in server answered)."""
        self.send(M.tool_req("search", {"query": query}, mid, meta))
        t, m = self.answer(mid)
        self.case.assertFalse(m["result"]["isError"], m)
        found = TAG.search(m["result"]["content"][0]["text"])
        self.case.assertIsNotNone(found, m)
        return t, (found.group(1), int(found.group(2)), found.group(3))

    def end(self):
        self.proc.stdin.close()
        return self.proc.wait(timeout=WAIT)

    def kill(self):
        if self.proc.poll() is None:
            self.proc.kill()
            self.proc.wait(timeout=WAIT)
        for s in (self.proc.stdin, self.proc.stdout, self.proc.stderr):
            try:
                s.close()
            except (OSError, ValueError):
                pass


class SwitchChecks(_Installs):
    def test_an_idle_server_runs_the_new_install_in_its_own_place(self):
        self.install(self.copy(VERSION_A))
        p = self.start(times=None)                       # the constants themselves
        res = p.init("a")
        self.assertEqual(res["serverInfo"]["version"], VERSION_A)
        self.assertEqual(res["capabilities"], {"tools": {"listChanged": True}})
        self.assertEqual(p.search(1)[1], (VERSION_A, p.proc.pid, "unset"))
        copy = self.copy(VERSION_B)
        t0, w0 = time.monotonic(), time.time()
        self.install(copy)
        t, _ = p.err_line(SWITCHED % (re.escape(VERSION_B), re.escape(VERSION_A)))
        self.assertGreaterEqual(t - t0, MCP.SWITCH_SETTLE_S - 0.1)
        self.assertLess(t - t0, MCP.SWITCH_POLL_S * 2 + MCP.SWITCH_SETTLE_S + MCP.SWITCH_TEST_S + 15)
        self.assertEqual(p.init("b")["serverInfo"]["version"], VERSION_B)
        self.assertEqual(p.search(2)[1], (VERSION_B, p.proc.pid, "unset"))
        starts = self.starts()
        self.assertEqual([pid for pid, _ in starts][::2], [p.proc.pid, p.proc.pid])   # served, exec'd
        # Without the start test's own time (a loaded Mac's dry start may take most of SWITCH_TEST_S), an idle
        # server starts it within 10 s of the install: the next check, SWITCH_SETTLE_S, the check after it.
        idle = starts[1][1] - w0
        self.assertGreaterEqual(idle, MCP.SWITCH_SETTLE_S - 0.1)
        self.assertLess(idle, MCP.SWITCH_POLL_S * 2 + MCP.SWITCH_SETTLE_S + 1, "%.2f s to the start test" % idle)
        self.assertLessEqual(MCP.SWITCH_POLL_S * 2 + MCP.SWITCH_SETTLE_S + 1, 10)
        self.assertEqual(p.end(), 0)

    def test_the_same_version_installed_again_switches_too(self):
        self.install(self.copy(VERSION_A))
        p = self.start()
        p.init("a")
        before = os.stat(self.init_file())
        again = self.copy(VERSION_A)
        os.utime(os.path.join(again, "__init__.py"), ns=(before.st_atime_ns, before.st_mtime_ns))
        self.install(again)
        after = os.stat(self.init_file())
        self.assertEqual((after.st_size, after.st_mtime_ns), (before.st_size, before.st_mtime_ns))
        self.assertNotEqual(after.st_ino, before.st_ino)
        p.err_line(SWITCHED % (re.escape(VERSION_A), re.escape(VERSION_A)))
        self.assertEqual(p.search(1)[1], (VERSION_A, p.proc.pid, "unset"))

    def test_bursts_around_the_switch_are_each_answered_once_in_order(self):
        self.install(self.copy(VERSION_A))
        p = self.start()
        p.init("init")
        sent = []
        stop = threading.Event()

        def bursts():
            i = 0
            while not stop.is_set():
                batch = [M.req("ping", "p%06d" % (i + k)) for k in range(4)]
                batch.append(M.req("initialize", "i%06d" % (i + 4), {"protocolVersion": "2025-06-18"}))
                i += 5
                p.send(*batch)                       # one write each
                sent.extend(m["id"] for m in batch)
                time.sleep(0.03)

        th = threading.Thread(target=bursts)
        th.start()
        try:
            time.sleep(0.5)
            self.install(self.copy(VERSION_B))
            p.err_line(SWITCHED % (re.escape(VERSION_B), re.escape(VERSION_A)))
            time.sleep(1.0)
        finally:
            stop.set()
            th.join()
        p.wait(lambda: {m.get("id") for _, m in p.msgs if isinstance(m, dict)} >= set(sent), "every answer")
        got = [m for _, m in p.msgs if isinstance(m, dict) and str(m.get("id")).startswith(("p", "i0"))]
        ids = [m["id"] for m in got]
        self.assertEqual(sorted(ids), sorted(sent))                  # each once, nothing more
        self.assertTrue(all("result" in m for m in got))
        for kind in ("p", "i"):
            mine = [x for x in ids if x.startswith(kind)]
            self.assertEqual(mine, sorted(mine), "in the order they were sent")
        versions = [m["result"]["serverInfo"]["version"] for m in got if m["id"].startswith("i")]
        self.assertEqual(versions, sorted(versions))
        self.assertEqual((versions[0], versions[-1]), (VERSION_A, VERSION_B))

    def test_a_line_cut_across_the_switch_is_answered_by_the_new_version(self):
        self.install(self.copy(VERSION_A))
        p = self.start()
        p.init("init")
        self.install(self.copy(VERSION_B))
        self.wait_starts(2)                              # the server's start and the start test's: it reads nothing now
        line = M.lines(M.req("initialize", "cut", {"protocolVersion": "2025-06-18"}))
        p.send_raw(line[:20])
        p.err_line(SWITCHED % (re.escape(VERSION_B), re.escape(VERSION_A)))
        p.send_raw(line[20:])
        self.assertEqual(p.answer("cut")[1]["result"]["serverInfo"]["version"], VERSION_B)

    def test_a_call_in_flight_is_answered_by_the_old_version_and_the_switch_comes_after(self):
        self.install(self.copy(VERSION_A))
        p = self.start()
        p.init("init")
        p.send(M.tool_req("search", {"query": "slow 3"}, 1))
        time.sleep(0.5)
        self.install(self.copy(VERSION_B))
        t_answer, m = p.answer(1)
        self.assertEqual(TAG.search(m["result"]["content"][0]["text"]).group(1), VERSION_A)
        t_switch, _ = p.err_line(SWITCHED % (re.escape(VERSION_B), re.escape(VERSION_A)))
        self.assertGreaterEqual(t_switch - t_answer, FAST[1] - 0.2)  # the change counted only once nothing pended
        self.assertEqual(p.search(2)[1], (VERSION_B, p.proc.pid, "unset"))

    def test_an_install_that_keeps_changing_is_tried_once_it_stays_the_same(self):
        times = (0.2, 5.0, 30.0, 3.0)
        self.install(self.copy(VERSION_A))
        p = self.start(times=times)
        p.init("init")
        self.install(self.copy(VERSION_B))
        ns = os.stat(self.init_file()).st_mtime_ns
        end = time.monotonic() + times[1] * 1.5
        while time.monotonic() < end:
            ns += 10 ** 9
            os.utime(self.init_file(), ns=(ns, ns))
            last = time.monotonic()
            time.sleep(0.2)
        self.assertEqual(len(self.starts()), 1, "no start test while the install kept changing")
        t, _ = p.err_line(SWITCHED % (re.escape(VERSION_B), re.escape(VERSION_A)))
        self.assertGreaterEqual(t - last, times[1] - 0.2)

    def test_a_new_install_that_doesnt_start_is_never_run(self):
        times = (0.2, 1.0, 30.0, 4.0)
        self.install(self.copy(VERSION_A))
        p = self.start(times=times)
        p.init("init")
        self.install(self.copy(VERSION_B, broken=True))
        failed = FAILED % (re.escape(VERSION_B), re.escape(VERSION_A))
        _, line = p.err_line(failed)
        self.assertNotEqual(re.match(failed, line).group(1), "0")
        self.assertEqual(p.init("again")["serverInfo"]["version"], VERSION_A)
        self.assertEqual(p.search(1)[1], (VERSION_A, p.proc.pid, "unset"))
        tests = self.wait_starts(3)[1:]                 # the two start tests of the broken install
        self.assertGreaterEqual(tests[1][1] - tests[0][1], times[3] - 0.1)
        self.assertNotIn(p.proc.pid, [pid for pid, _ in tests])
        time.sleep(2.0)
        self.assertEqual(len(p.err_lines(failed)), 1, "one line for that install")
        self.assertEqual(p.init("still")["serverInfo"]["version"], VERSION_A)
        self.install(self.copy(VERSION_C))
        p.err_line(SWITCHED % (re.escape(VERSION_C), re.escape(VERSION_A)))
        self.assertEqual(p.search(2)[1], (VERSION_C, p.proc.pid, "unset"))

    def test_no_second_switch_within_the_gap(self):
        times = (0.2, 1.0, 30.0, 6.0)
        self.install(self.copy(VERSION_A))
        p = self.start(times=times)
        p.init("init")
        self.install(self.copy(VERSION_B))
        t_b, _ = p.err_line(SWITCHED % (re.escape(VERSION_B), re.escape(VERSION_A)))
        self.install(self.copy(VERSION_C))
        t_c, _ = p.err_line(SWITCHED % (re.escape(VERSION_C), re.escape(VERSION_B)))
        self.assertGreaterEqual(t_c - t_b, times[3] - 1.0)
        self.assertEqual(p.search(1)[1], (VERSION_C, p.proc.pid, "unset"))

    def test_the_in_use_marker_moves_to_the_new_code_folder(self):
        self.deploy("code-1")
        self.install(self.copy(VERSION_A))
        p = self.start()
        p.init("init")
        inuse = os.path.join(self.state, "run", "code-inuse")
        self.assertEqual(os.listdir(inuse), ["code-1.%d" % p.proc.pid])
        self.deploy("code-2")
        self.install(self.copy(VERSION_B))
        p.err_line(SWITCHED % (re.escape(VERSION_B), re.escape(VERSION_A)))
        p.init("b")
        self.assertEqual(os.listdir(inuse), ["code-2.%d" % p.proc.pid])   # the start test's own is gone too

    def test_the_new_version_takes_over_the_protocol_and_drops_the_state(self):
        self.install(self.copy(VERSION_A))
        p = self.start(env={"HFSW_PROGRESS_S": "0.3"})
        p.init("init", "2025-06-18")
        self.install(self.copy(VERSION_B))
        p.err_line(SWITCHED % (re.escape(VERSION_B), re.escape(VERSION_A)))
        _, tag = p.search(1, query="slow 1.5", meta={"progressToken": "tok"})
        self.assertEqual(tag, (VERSION_B, p.proc.pid, "unset"))
        notes = [m["params"] for _, m in p.notes("notifications/progress") if m["params"]["progressToken"] == "tok"]
        self.assertTrue(notes)
        self.assertTrue(all("message" in n for n in notes), notes)       # 2025-06-18's form, with no new initialize

    def test_list_changed_only_after_a_switch_whose_tools_differ(self):
        times = (0.2, 1.0, 30.0, 1.0)
        self.install(self.copy(VERSION_A))
        p = self.start(times=times)
        self.assertEqual(p.init("init")["capabilities"], {"tools": {"listChanged": True}})
        self.install(self.copy(VERSION_B))
        p.err_line(SWITCHED % (re.escape(VERSION_B), re.escape(VERSION_A)))
        p.send(M.req("ping", "after-b"))
        p.answer("after-b")
        self.assertEqual(p.notes(LIST_CHANGED), [])
        self.install(self.copy(VERSION_C, edit=("    return [search, read, link]\n",
                                                "    return [search, read, dict(link, title=\"Another\")]\n")))
        p.err_line(SWITCHED % (re.escape(VERSION_C), re.escape(VERSION_B)))
        p.send(M.req("ping", "after-c"))
        t_ping, _ = p.answer("after-c")
        notes = p.notes(LIST_CHANGED)
        self.assertEqual(len(notes), 1)
        self.assertLess(notes[0][0], t_ping + 0.001)
        self.assertEqual(notes[0][1], {"jsonrpc": "2.0", "method": LIST_CHANGED})
        p.send(M.req("tools/list", "list"))
        tools = p.answer("list")[1]["result"]["tools"]
        self.assertEqual([t["name"] for t in tools], ["search", "read", "link"])
        self.assertEqual(tools[2]["title"], "Another")

    def test_a_call_cancelled_before_its_turn_doesnt_hold_the_switch(self):
        self.install(self.copy(VERSION_A))
        p = self.start()
        p.init("init")
        p.send(M.tool_req("search", {"query": "slow 2"}, 1), M.tool_req("search", {"query": "lantern"}, 2))
        time.sleep(0.3)                                  # 2 waits for its turn behind 1
        p.send({"jsonrpc": "2.0", "method": "notifications/cancelled", "params": {"requestId": 2}})
        self.assertEqual(TAG.search(p.answer(1)[1]["result"]["content"][0]["text"]).group(1), VERSION_A)
        self.install(self.copy(VERSION_B))               # no call comes after: the place 2 gave up must not pend
        p.err_line(SWITCHED % (re.escape(VERSION_B), re.escape(VERSION_A)))
        self.assertEqual(p.search(3)[1], (VERSION_B, p.proc.pid, "unset"))
        self.assertEqual([m for _, m in p.msgs if isinstance(m, dict) and m.get("id") == 2], [])

    def test_a_partial_line_in_its_buffer_holds_the_switch_until_it_is_answered(self):
        self.install(self.copy(VERSION_A))
        p = self.start()
        p.init("init")
        self.install(self.copy(VERSION_B))
        line = M.lines(M.req("initialize", "held", {"protocolVersion": "2025-06-18"}))
        p.send_raw(line[:20])                            # read before the install has settled
        time.sleep(FAST[1] + FAST[0] * 2 + 2.0)          # past the settle time and the checks after it
        self.assertEqual(len(self.starts()), 1, "no start test while a line's first part waits in the buffer")
        self.assertEqual(p.err_lines(r"^hayfind mcp: "), [])
        p.send_raw(line[20:])
        self.assertEqual(p.answer("held")[1]["result"]["serverInfo"]["version"], VERSION_A)
        p.err_line(SWITCHED % (re.escape(VERSION_B), re.escape(VERSION_A)))
        self.assertEqual(p.search(1)[1], (VERSION_B, p.proc.pid, "unset"))
        self.assertEqual([m["id"] for _, m in p.msgs if isinstance(m, dict) and "id" in m],
                         ["init", "held", 1], "each answered once, and no parse error")

    def test_an_install_replaced_during_its_start_test_isnt_run_untested(self):
        self.install(self.copy(VERSION_A))
        p = self.start()
        p.init("init")
        slow = ("from __future__ import annotations\n",
                "from __future__ import annotations\nimport time as _t\n_t.sleep(4)\n")
        self.install(self.copy(VERSION_B, edit=slow))
        self.wait_starts(2)                              # the server's start, then B's start test
        time.sleep(1.5)                                  # B's start test runs
        self.install(self.copy(VERSION_C, broken=True))
        _, line = p.err_line(FAILED % (re.escape(VERSION_C), re.escape(VERSION_A)))
        self.assertIsNone(p.proc.poll(), "the server ended")
        self.assertEqual(p.init("after")["serverInfo"]["version"], VERSION_A)
        self.assertEqual(p.search(1)[1], (VERSION_A, p.proc.pid, "unset"))
        starts = self.starts()
        self.assertEqual(len(starts), 3, "the server, B's start test and C's: nothing exec'd")
        self.assertNotIn(p.proc.pid, [pid for pid, _ in starts[1:]])
        self.assertEqual(p.err_lines(r"^hayfind mcp: switched"), [])
        self.assertEqual(p.err_lines(FAILED % (re.escape(VERSION_B), re.escape(VERSION_A))), [])

    def test_a_start_test_past_its_time_leaves_no_marker(self):
        self.deploy("code-1")
        self.install(self.copy(VERSION_A))
        p = self.start(times=(0.2, 1.0, 4.0, 60.0))
        p.init("init")
        inuse = os.path.join(self.state, "run", "code-inuse")
        mine = "code-1.%d" % p.proc.pid
        self.assertEqual(os.listdir(inuse), [mine])
        begins = "def preload(names=PRELOAD):\n"
        self.install(self.copy(VERSION_B, edit=(begins, begins + "    time.sleep(60)\n")))
        p.wait(lambda: len(os.listdir(inuse)) == 2, "the start test's own marker")
        _, line = p.err_line(FAILED % (re.escape(VERSION_B), re.escape(VERSION_A)))
        self.assertEqual(re.match(FAILED % (re.escape(VERSION_B), re.escape(VERSION_A)), line).group(1),
                         "TimeoutExpired")
        self.assertEqual(os.listdir(inuse), [mine], "the killed start test's marker is gone")
        tested = self.starts()[1][0]
        self.assertRaises(OSError, os.kill, tested, 0)
        self.assertEqual(p.init("again")["serverInfo"]["version"], VERSION_A)

    def test_a_state_another_process_left_is_dropped_unread(self):
        self.install(self.copy(VERSION_A))
        st = {"protocol": "2025-03-26", "from": "9.3.0", "tools": "0" * 16, "at": time.time(), "pid": os.getpid()}
        p = self.start(env={MCP.SWITCH_STATE: json.dumps(st)})
        self.assertEqual(p.init("init")["protocolVersion"], "2025-06-18")
        self.assertEqual(p.search(1)[1], (VERSION_A, p.proc.pid, "unset"))
        self.assertEqual(p.notes(LIST_CHANGED), [])
        self.assertEqual(p.err_lines(r"^hayfind mcp: switched"), [])
        self.assertEqual([m.get("id") for _, m in p.msgs], ["init", 1], "nothing before initialize's answer")

# ------------------------------------------------------------------ in this process


class _Counting(object):
    """A stand-in switch: counts its checks, and notes each one made while something was pending."""

    def __init__(self, srv, poll=0.02, busy=None):
        self.srv = srv
        self.poll = poll
        self.busy = busy                        # an Event set while the test holds a message in its answering
        self.checks = 0
        self.pending = 0

    def check(self):
        with self.srv.turn:
            self.checks += 1
            if self.srv.calls or self.srv.holder is not None or (self.busy is not None and self.busy.is_set()):
                self.pending += 1


class InProcessChecks(object):
    def setUp(self):
        M.wipe_home()

    def test_an_input_without_a_descriptor_never_checks(self):
        srv = M.new_server()
        sw = _Counting(srv)
        out = io.BytesIO()
        rc = srv.serve(io.BytesIO(M.lines(M.req("ping", 1), M.req("initialize", 2, {"protocolVersion": "2025-06-18"}))),
                       out, sw)
        self.assertEqual(rc, 0)
        self.assertEqual([m["id"] for m in map(json.loads, out.getvalue().decode("utf-8").splitlines())], [1, 2])
        self.assertEqual(sw.checks, 0)

    def test_with_a_descriptor_it_checks_only_while_nothing_is_pending(self):
        srv = M.new_server()
        sw = _Counting(srv)
        r, w = os.pipe()
        inp, wf, out = os.fdopen(r, "rb"), os.fdopen(w, "wb"), io.BytesIO()
        done = threading.Event()

        def slow(op, fields):
            time.sleep(1.0)
            return M.found(M.hit(1, M.SHED))

        with M.fake_server(fn=slow):
            t = threading.Thread(target=lambda: (srv.serve(inp, out, sw), done.set()))
            t.daemon = True
            t.start()
            time.sleep(0.3)
            self.assertGreater(sw.checks, 0)
            wf.write(M.lines(M.tool_req("search", {"query": "lantern"}, 1)))
            wf.flush()
            end = time.monotonic() + WAIT
            while b'"id":1' not in out.getvalue():
                self.assertLess(time.monotonic(), end)
                time.sleep(0.02)
            wf.close()
            self.assertTrue(done.wait(WAIT))
        inp.close()
        self.assertEqual(sw.pending, 0, "no check while the call was pending")

    def test_no_check_while_a_message_taken_in_is_being_answered(self):
        srv = M.new_server()
        busy = threading.Event()
        sw = _Counting(srv, busy=busy)
        real = srv.safe_handle

        def slow_initialize(msg, *args, **kwargs):     # an initialize that takes its time, after the reader took it
            if not (isinstance(msg, dict) and msg.get("method") == "initialize"):
                return real(msg, *args, **kwargs)
            busy.set()
            try:
                time.sleep(1.0)
                return real(msg, *args, **kwargs)
            finally:
                busy.clear()

        srv.safe_handle = slow_initialize
        r, w = os.pipe()
        inp, wf, out = os.fdopen(r, "rb"), os.fdopen(w, "wb"), io.BytesIO()
        done = threading.Event()
        t = threading.Thread(target=lambda: (srv.serve(inp, out, sw), done.set()))
        t.daemon = True
        t.start()
        time.sleep(0.3)
        before = sw.checks
        self.assertGreater(before, 0)
        wf.write(M.lines(M.req("initialize", 1, {"protocolVersion": "2025-06-18"})))
        wf.flush()
        end = time.monotonic() + WAIT
        while b'"id":1' not in out.getvalue():
            self.assertLess(time.monotonic(), end)
            time.sleep(0.02)
        time.sleep(0.3)
        self.assertGreater(sw.checks, before, "it checks again once the answer is out")
        wf.close()
        self.assertTrue(done.wait(WAIT))
        inp.close()
        self.assertEqual(sw.pending, 0, "no check while initialize was being answered")

    def test_take_over_reads_only_a_state_it_can_trust(self):
        good = {"protocol": "2025-06-18", "from": "9.4.1", "tools": MCP.tools_hash(), "at": time.time() - 2,
                "pid": os.getpid()}
        cases = [
            (dict(good, pid=os.getpid() + 1), False, None, False),     # another process's state
            ({k: v for k, v in good.items() if k != "pid"}, False, None, False),
            (dict(good, pid=str(os.getpid())), False, None, False),
            (dict(good, pid=float(os.getpid())), False, None, False),
            (good, True, "2025-06-18", False),
            (dict(good, tools="0" * 16), True, "2025-06-18", True),
            (dict(good, protocol="1999-01-01"), True, None, False),
            (dict(good, protocol=None), True, None, False),
            ("not json", False, None, False),
            ([good], False, None, False),
            (dict(good, **{"from": "9.4.1\nhayfind mcp: an invented line"}), False, None, False),
            (dict(good, at=True), False, None, False),
            (dict(good, at=float("nan")), False, None, False),
            ({k: v for k, v in good.items() if k != "tools"}, False, None, False),
        ]
        for state, trusted, protocol, changed in cases:
            with self.subTest(state=state):
                srv = M.new_server()
                out, err = io.BytesIO(), io.StringIO()
                raw = state if isinstance(state, str) else json.dumps(state)
                with mock.patch.dict(os.environ, {MCP.SWITCH_STATE: raw}), mock.patch.object(sys, "stderr", err):
                    nb = MCP.take_over(srv, out, 60)
                    self.assertNotIn(MCP.SWITCH_STATE, os.environ)
                self.assertEqual(srv.protocol, protocol)
                if trusted:
                    self.assertAlmostEqual(nb, good["at"] + 60, delta=0.01)
                    self.assertEqual(err.getvalue(), "hayfind mcp: switched to hayfind %s from 9.4.1, in the same "
                                                     "process\n" % version_now())
                else:
                    self.assertEqual((nb, err.getvalue()), (0.0, ""))
                notes = [json.loads(x) for x in out.getvalue().decode("utf-8").splitlines()]
                self.assertEqual(notes, [{"jsonrpc": "2.0", "method": LIST_CHANGED}] if changed else [])
        srv = M.new_server()
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop(MCP.SWITCH_STATE, None)
            self.assertEqual(MCP.take_over(srv, io.BytesIO(), 60), 0.0)

    def test_one_constant_turns_the_capability_and_the_notification_off_together(self):
        self.assertIs(MCP.TOOLS_LIST_CHANGED, True)
        state = {"protocol": "2025-06-18", "from": "9.4.1", "tools": "0" * 16, "at": time.time(), "pid": os.getpid()}
        for on in (True, False):
            with self.subTest(on=on), mock.patch.object(MCP, "TOOLS_LIST_CHANGED", on):
                srv = M.new_server()
                res = srv.handle(M.req("initialize", 1, {"protocolVersion": "2025-06-18"}))["result"]
                self.assertEqual(res["capabilities"], {"tools": {"listChanged": on}})
                out, err = io.BytesIO(), io.StringIO()
                with mock.patch.dict(os.environ, {MCP.SWITCH_STATE: json.dumps(state)}), \
                        mock.patch.object(sys, "stderr", err):
                    self.assertGreater(MCP.take_over(srv, out, 60), 0)
                self.assertIn("switched to hayfind", err.getvalue())
                notes = [json.loads(x) for x in out.getvalue().decode("utf-8").splitlines()]
                self.assertEqual(notes, [{"jsonrpc": "2.0", "method": LIST_CHANGED}] if on else [])

    def test_the_tools_hash_leaves_out_this_macs_sources(self):
        with mock.patch.object(MCP, "source_names", lambda: ["file", "an-invented-reader"]):
            a = MCP.tools_hash()
        with mock.patch.object(MCP, "source_names", lambda: None):
            b = MCP.tools_hash()
        self.assertEqual(a, b)
        with mock.patch.object(MCP, "tool_list", lambda names=None: []):
            self.assertNotEqual(MCP.tools_hash(), a)

    def test_the_times_hook_counts_only_with_fake_models(self):
        consts = (MCP.SWITCH_POLL_S, MCP.SWITCH_SETTLE_S, MCP.SWITCH_TEST_S, MCP.SWITCH_GAP_S)
        self.assertEqual(consts, (2, 5, 20, 60))
        for fake, raw, want in ((True, "0.5,1,2,3", (0.5, 1.0, 2.0, 3.0)), (False, "0.5,1,2,3", consts),
                                (True, "1,2,3", consts), (True, "a,b,c,d", consts), (True, "0,1,2,3", consts),
                                (True, "", consts)):
            with self.subTest(fake=fake, raw=raw), mock.patch.object(MCP.C, "FAKE_MODELS", fake), \
                    mock.patch.dict(os.environ, {MCP.SWITCH_TIMES: raw}):
                self.assertEqual(MCP.switch_times(), want)


def version_now():
    import hayfind
    return hayfind.__version__


class _Became(Exception):
    pass


class CheckRuleChecks(object):
    """_Switch.check's rules on a file standing in for the package's __init__.py, on a clock the test moves, with
    the start test and the exec stood in for: what it tries, when, and what it writes."""

    def setUp(self):
        M.wipe_home()
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="hf-sr-", dir="/tmp"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.path = os.path.join(self.tmp, "__init__.py")
        self.write('"""an invented package."""\n__version__ = "9.4.1"\n')
        self.err = io.StringIO()
        p = mock.patch.object(sys, "stderr", self.err)
        p.start()
        self.addCleanup(p.stop)
        self.now = 100.0

    def write(self, text):
        with open(self.path + ".tmp", "w", encoding="utf-8") as f:
            f.write(text)
        os.rename(self.path + ".tmp", self.path)

    def switch(self, result, not_before=0.0):
        """A switch with settle 5 and gap 60 on the test's clock (the wall clock 1000 s ahead of it)."""
        sw = MCP._Switch(M.new_server(), None, not_before, (2.0, 5.0, 20.0, 60.0))
        sw.path, sw.base = self.path, MCP._identity(self.path)
        sw.clock, sw.wall = (lambda: self.now), (lambda: self.now + 1000)
        sw.tested, sw.became = [], []

        def start_test(argv):
            sw.tested.append(self.now)
            return result[0]

        def become(argv, ident):
            sw.became.append(ident)
            raise _Became()

        sw.start_test, sw.become = start_test, become
        cm = mock.patch.object(MCP, "command_line", lambda argv0=None: ("/invented/bin/hayfind", []))
        cm.start()
        self.addCleanup(cm.stop)
        return sw

    def at(self, sw, now):
        self.now = now
        sw.check()

    def test_a_change_counts_once_it_has_stayed_the_same_for_the_settle_time(self):
        sw = self.switch([None])
        self.at(sw, 100)
        self.write('"""an invented package."""\n__version__ = "9.4.2"\n')
        self.at(sw, 101)
        self.at(sw, 105.9)
        self.write('"""an invented package, written again."""\n__version__ = "9.4.2"\n')
        self.at(sw, 106.5)
        self.at(sw, 111.4)
        self.assertEqual(sw.tested, [], "a change that changed again starts its settle time again")
        with self.assertRaises(_Became):
            self.at(sw, 111.5)
        self.assertEqual(sw.tested, [111.5])

    def test_a_failed_install_says_so_once_and_is_tried_again_after_the_gap(self):
        result = ["1"]
        sw = self.switch(result)
        self.write('__version__ = "9.4.2"\n')
        self.at(sw, 101)
        self.at(sw, 106)
        self.at(sw, 107)
        self.at(sw, 165.9)
        self.assertEqual(sw.tested, [106], "not again before the gap")
        self.at(sw, 166)
        self.assertEqual(sw.tested, [106, 166])
        self.assertEqual(self.err.getvalue(), "hayfind mcp: hayfind 9.4.2 is installed but doesn't start (1); "
                                              "hayfind %s answers until it does\n" % version_now())
        self.write('__version__ = "9.4.3"\n')                 # another install: tried once it has settled
        result[0] = "TimeoutExpired"
        self.at(sw, 167)
        self.at(sw, 172)
        self.assertEqual(sw.tested, [106, 166, 172])
        self.assertEqual(self.err.getvalue().count("doesn't start"), 2)
        self.assertIn("hayfind 9.4.3 is installed but doesn't start (TimeoutExpired)", self.err.getvalue())

    def test_no_switch_before_the_gap_after_the_last_one(self):
        sw = self.switch([None], not_before=1000 + 120)
        self.write('__version__ = "9.4.2"\n')
        self.at(sw, 101)
        self.at(sw, 119.9)
        self.assertEqual(sw.tested, [])
        with self.assertRaises(_Became):
            self.at(sw, 120)

    def test_a_package_gone_counts_as_a_change_and_says_so_without_a_version(self):
        sw = self.switch(["FileNotFoundError"])
        os.unlink(self.path)
        self.at(sw, 101)
        self.at(sw, 106)
        self.assertEqual(sw.tested, [106])
        self.assertEqual(self.err.getvalue(), "hayfind mcp: the new hayfind install doesn't start (FileNotFoundError); "
                                              "hayfind %s answers until it does\n" % version_now())
        self.at(sw, 107)
        self.at(sw, 166)
        self.assertEqual(sw.tested, [106, 166])
        self.assertEqual(self.err.getvalue().count("\n"), 1, "once for that install")

    def test_an_install_without_a_version_line_says_so_once_in_the_other_form(self):
        result = ["1"]
        sw = self.switch(result)
        self.write('"""an invented package, its version line gone."""\n')
        self.at(sw, 101)
        self.at(sw, 106)
        self.at(sw, 166)
        self.assertEqual(sw.tested, [106, 166])
        self.assertEqual(self.err.getvalue(), "hayfind mcp: the new hayfind install doesn't start (1); hayfind %s "
                                              "answers until it does\n" % version_now())
        self.write('__version__ = "9.4.3"\n')                 # another install, with a version: the first form
        result[0] = "TimeoutExpired"
        self.at(sw, 167)
        self.at(sw, 172)
        self.assertEqual(self.err.getvalue().splitlines()[1], "hayfind mcp: hayfind 9.4.3 is installed but doesn't "
                                                              "start (TimeoutExpired); hayfind %s answers until it "
                                                              "does" % version_now())

    def test_back_to_the_same_file_is_no_change(self):
        sw = self.switch([None])
        st = os.stat(self.path)
        os.utime(self.path, ns=(st.st_atime_ns, st.st_mtime_ns + 10 ** 9))
        self.at(sw, 101)
        os.utime(self.path, ns=(st.st_atime_ns, st.st_mtime_ns))
        self.at(sw, 107)
        self.at(sw, 113)
        self.assertEqual(sw.tested, [])

    def test_a_package_it_couldnt_read_at_start_never_switches(self):
        sw = self.switch([None])
        sw.base = None
        self.write('__version__ = "9.4.2"\n')
        for now in (101, 110, 200):
            self.at(sw, now)
        self.assertEqual(sw.tested, [])

    def test_a_failed_exec_puts_the_marker_and_the_environment_back(self):
        marker = os.path.join(self.tmp, "code-1.%d" % os.getpid())
        open(marker, "w").close()
        srv = M.new_server()
        srv.out = io.BytesIO()
        sw = MCP._Switch(srv, marker, 0.0, (2.0, 5.0, 20.0, 60.0))
        with mock.patch.object(MCP.os, "execv", side_effect=PermissionError(13, "invented")):
            why = sw.become([os.path.join(self.tmp, "no-such-command"), "mcp"], MCP._identity(sw.path))
        self.assertEqual(why, "PermissionError")
        self.assertTrue(os.path.exists(marker))
        self.assertNotIn(MCP.SWITCH_STATE, os.environ)

    def test_an_install_replaced_while_it_was_tested_settles_and_is_tested_again(self):
        sw = self.switch([None])
        self.write('__version__ = "9.4.2"\n')
        tested = sw.start_test

        def replaced_meanwhile(argv):
            why = tested(argv)
            if len(sw.tested) == 1:
                self.write('__version__ = "9.4.3"\n')
            return why

        sw.start_test = replaced_meanwhile
        self.at(sw, 101)
        self.at(sw, 106)
        self.assertEqual((sw.tested, sw.became, self.err.getvalue()), ([106], [], ""), "no exec, no line")
        self.at(sw, 110.9)
        self.assertEqual(sw.tested, [106], "the new install settles first")
        with self.assertRaises(_Became):
            self.at(sw, 111)
        self.assertEqual(sw.tested, [106, 111])
        self.assertEqual(sw.became, [MCP._identity(self.path)])

    def test_become_runs_nothing_when_the_install_changed_since_its_test(self):
        marker = os.path.join(self.tmp, "code-1.%d" % os.getpid())
        open(marker, "w").close()
        srv = M.new_server()
        srv.out = io.BytesIO()
        sw = MCP._Switch(srv, marker, 0.0, (2.0, 5.0, 20.0, 60.0))
        sw.path = self.path
        tested = MCP._identity(self.path)
        self.write('__version__ = "9.4.3"\n')
        with mock.patch.object(MCP.os, "execv") as execv:
            self.assertIsNone(sw.become([os.path.join(self.tmp, "no-such-command"), "mcp"], tested))
        execv.assert_not_called()
        self.assertTrue(os.path.exists(marker))
        self.assertNotIn(MCP.SWITCH_STATE, os.environ)

    def test_the_state_names_this_process(self):
        srv = M.new_server()
        srv.out = io.BytesIO()
        sw = MCP._Switch(srv, None, 0.0, (2.0, 5.0, 20.0, 60.0))
        got = {}

        def execv(path, argv):
            got.update(json.loads(os.environ[MCP.SWITCH_STATE]))
            raise PermissionError(13, "invented")

        with mock.patch.object(MCP.os, "execv", execv):
            sw.become([os.path.join(self.tmp, "no-such-command"), "mcp"], MCP._identity(sw.path))
        self.assertEqual(sorted(got), ["at", "from", "pid", "protocol", "tools"])
        self.assertEqual(got["pid"], os.getpid())

# ------------------------------------------------------------------ no import during calls

IMPORTS_SCRIPT = r'''
import io
import json
import sys
import threading

sys.dont_write_bytecode = True
sys.path[:0] = [@TESTS@, @SRC@]
from hayfind import common as C
from hayfind import cmd_mcp as MCP
from hayfind import links as L
from hayfind import server              # the search server's side: here only because the test runs it in process

db = C.open_index()
now = C.now_iso()
texts = ["File: yard/shed.md\nThe heron lantern hangs behind the violet shed."]
db.execute("INSERT INTO documents(doc_id, source, title, date, born, date_last, path, content_hash, source_key, "
           "state, first_seen, last_seen, n_chunks, extra) VALUES (?,'file',?,'2026-05-10',?,'2026-05-10',?,?,"
           "'k','live',?,?,?,'{}')", ("file:yard/shed.md", "shed.md", "2026-05-10T10:00:00+00:00", "yard/shed.md",
                                      C.sha256_text("file:yard/shed.md"), now, now, len(texts)))
for seq, text in enumerate(texts):
    cur = db.execute("INSERT INTO chunks(doc_id, seq, date, ts, text, text_hash) VALUES (?,?,'2026-05-10',NULL,?,?)",
                     ("file:yard/shed.md", seq, text, C.sha256_text(text)))
    db.execute("INSERT INTO fts(rowid, body) VALUES (?, ?)", (cur.lastrowid, C.fts_text(text)))
C.meta_set(db, "index_gen", "3")
db.commit()
db.close()

preload = getattr(MCP, "preload", None)        # what cmd_mcp does before it serves
if preload is not None:
    preload()
L.shared().start()
L.shared().loaded.wait(60)

seen = []


class Seen(object):
    def find_spec(self, name, path=None, target=None):
        t = threading.current_thread()
        if name.split(".")[0] == "hayfind" and name not in sys.modules and (
                t is threading.main_thread() or t.name.startswith("hayfind-mcp")):
            seen.append(name)
        return None


sys.meta_path.insert(0, Seen())
from _inproc_server import inproc_server
srv = MCP.Server(asker="mcp", log=False, err=io.StringIO())
calls = [("search", {"query": "heron lantern", "mode": "exact"}), ("search", {"query": "heron lantern"}),
         ("search", {"query": "violet shed", "mode": "full"}), ("read", {"id": "file:yard/shed.md"})]
errors = []
with inproc_server():
    for mid, (name, args) in enumerate(calls, 1):
        r = srv.handle({"jsonrpc": "2.0", "id": mid, "method": "tools/call", "params": {"name": name,
                                                                                       "arguments": args}})
        errors.append(r["result"]["isError"])
print(json.dumps({"imported": sorted(set(seen)), "errors": errors}))
'''


LOADED_SCRIPT = r'''
import json
import sys

sys.dont_write_bytecode = True
sys.path[:0] = [@SRC@]
from hayfind import cmd_mcp as MCP
MCP.preload()
print(json.dumps(sorted(n for n in sys.modules if n.split(".")[0] == "hayfind")))
'''


# `hayfind mcp connect osaurus --apply` and the extension hayfind setup opens: a command of their own, which ends, and
# nothing the server runs. The next check holds them to that.
CONNECT_ONLY = {"open_extension", "_find_osaurus", "_run_osaurus", "_apply_once", "_look_at_export",
                "_first_look", "needs_provider", "_add_ollama", "_document_file", "_read_export", "_export_list", "agents_model",
                "_agent_with_model", "settings_with_thinking",
                "_providers", "on_this_mac", "_choose", "_in_osaurus", "_osaurus_path",
                "osaurus_started", "_wait_for_osaurus", "_hand_over", "cmd_connect_osaurus_apply",
                "_osaurus_preview"}


class ImportChecks(object):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="hf-si-", dir="/tmp"))
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def test_no_module_is_imported_during_calls(self):
        state = os.path.join(self.tmp, "state")
        os.makedirs(state, mode=0o700)
        script = os.path.join(self.tmp, "imports.py")
        with open(script, "w", encoding="utf-8") as f:
            f.write(IMPORTS_SCRIPT.replace("@TESTS@", repr(str(HERE))).replace("@SRC@", repr(str(SRC))))
        env = dict(os.environ, HAYFIND_HOME=state)
        p = subprocess.run([sys.executable, "-I", "-B", script], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, env=env, cwd=self.tmp, timeout=WAIT * 2)
        self.assertEqual(p.returncode, 0, p.stderr.decode("utf-8", "replace")[-2000:])
        got = json.loads(p.stdout.decode("utf-8").strip().splitlines()[-1])
        self.assertEqual(got["errors"], [False, False, False, False], got)
        self.assertEqual(got["imported"], [], "imported by `hayfind mcp`'s threads during calls")

    def named(self, tree):
        """[(line, name)] where `tree` names one of CONNECT_ONLY: as a name, an attribute, an import or a string (for
        getattr), outside those functions themselves."""
        apart = [fn for fn in tree.body if getattr(fn, "name", None) in CONNECT_ONLY]
        inside = {id(node) for fn in apart for node in ast.walk(fn)}
        return sorted({(node.lineno, name) for node in ast.walk(tree) if id(node) not in inside
                       for name in ([x.name for x in node.names] if isinstance(node, (ast.Import, ast.ImportFrom)) else
                                    [getattr(node, k, None) for k in ("id", "attr", "value")])
                       if isinstance(name, str) and name in CONNECT_ONLY})

    def test_nothing_the_server_runs_names_a_connect_function(self):
        """In every module of the package, but for `hayfind setup`, which opens the extension in its own program;
        newcommands.py has the command's name in its table."""
        found = {}
        for folder, _, files in os.walk(str(PKG)):
            for name in files:
                path = os.path.join(folder, name)
                rel = os.path.relpath(path, str(PKG))
                if name.endswith(".py") and rel != "newcommands.py":
                    with open(path, encoding="utf-8") as f:
                        text = f.read()
                    found[rel] = self.named(ast.parse(text))
                    if rel == "cmd_mcp.py":
                        mcp = ast.parse(text)
                    if rel == "cmd_mcp_setup.py":
                        setup = text
        self.assertTrue({"cmd_mcp.py", "server.py", "guided.py"} <= set(found), sorted(found))
        self.assertEqual([name for _line, name in found.pop("guided.py")], ["open_extension"])
        connect = next(fn for fn in mcp.body if getattr(fn, "name", None) == "cmd_connect")      # it ends, too
        self.assertEqual([name for _line, name in self.named(connect)], ["_osaurus_preview"])
        self.assertEqual([name for _line, name in found.pop("cmd_mcp.py")], ["_osaurus_preview"])
        self.assertEqual({k: v for k, v in found.items() if v}, {}, "used outside the connect commands")
        for line in ("cmd_mcp.open_extension(1)", "from hayfind.cmd_mcp import open_extension",
                     "from hayfind.cmd_mcp import open_extension as x", "getattr(cmd_mcp, 'open_extension')"):
            self.assertEqual([x[1] for x in self.named(ast.parse(setup + "\n" + line + "\n"))], ["open_extension"])

    def test_every_module_cmd_mcp_imports_in_a_function_is_loaded_before_it_serves(self):
        """The check above can't see a module the search server's side imported first in its process; this one
        runs where nothing of the server is imported: each hayfind module cmd_mcp imports inside a function, and
        each in PRELOAD, is loaded once cmd_mcp is imported and preload() has run. CONNECT_ONLY's functions are left
        out, and nothing outside them names one, in cmd_mcp or another module (the next check)."""
        with open(os.path.join(str(PKG), "cmd_mcp.py"), encoding="utf-8") as f:
            tree = ast.parse(f.read())
        wanted, apart = set(MCP.PRELOAD), [fn for fn in tree.body if getattr(fn, "name", None) in CONNECT_ONLY]
        self.assertEqual({fn.name for fn in apart}, CONNECT_ONLY)
        inside = {id(node) for fn in apart for node in ast.walk(fn)}
        for fn in ast.walk(tree):
            if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)) or id(fn) in inside:
                continue
            for node in ast.walk(fn):
                if isinstance(node, ast.Import):
                    wanted.update(x.name for x in node.names if x.name.split(".")[0] == "hayfind")
                elif isinstance(node, ast.ImportFrom) and not node.level and (node.module or "").split(".")[0] == \
                        "hayfind":
                    for x in node.names:
                        sub = "%s.%s" % (node.module, x.name)
                        found = os.path.exists(os.path.join(str(SRC), *sub.split("."))) or \
                            os.path.exists(os.path.join(str(SRC), *sub.split(".")) + ".py")
                        wanted.add(sub if found else node.module)
        self.assertTrue({"hayfind.client", "hayfind.cmd_search", "hayfind.registry"} <= wanted, wanted)
        script = os.path.join(self.tmp, "loaded.py")
        with open(script, "w", encoding="utf-8") as f:
            f.write(LOADED_SCRIPT.replace("@SRC@", repr(str(SRC))))
        env = dict(os.environ, HAYFIND_HOME=os.path.join(self.tmp, "state"))
        p = subprocess.run([sys.executable, "-I", "-B", script], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, env=env, cwd=self.tmp, timeout=WAIT)
        self.assertEqual(p.returncode, 0, p.stderr.decode("utf-8", "replace")[-2000:])
        got = json.loads(p.stdout.decode("utf-8").strip().splitlines()[-1])
        self.assertNotIn("hayfind.server", got)
        self.assertEqual(sorted(wanted - set(got)), [], "imported only when a call needs it")
