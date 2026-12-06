"""test_s_bench_runner_speed.py - scripts/bench_runner_speed.py, the runner speed test: its measurement against
stand-in runners with known delays (the rates, and the medians of the raw samples), thinking left on and seen, the
draft head both ways (Ollama's tensors, a DFlash 2 tag's drafter ahead of its MTP head, Osaurus's model folder and
every draft strategy its /health names), the speculative setting each runner gives, the refusals (an address off
this Mac never connects, port 0, a model loaded in another runner, the out file, a cloud model, private text or a
path in what it is given or would write), --unload-other on the other runner only (one port on 127.0.0.1 and ::1 is
one runner), Osaurus's access key, the pair combine writes (every privacy refusal, the date, only the fields run
writes, every fairness check both ways, a grouped stream told by its settings or by counting, the warnings, the
verdict at, just above and just below the tolerance), the table it prints (its notes and warnings, no path, no time
of day, and nothing printed when it would hold private text), a held-back start told by each answer's early deltas,
the draft warm-up's rule and decode that rose after it, the script's own SHA-256 in every run file (and in both
runs of a pair), the version that moves with the measuring code (VERSION_PINS), its command line and its 3.9
grammar.

    scripts/run-tests.sh test_s_bench_runner_speed

Standard library only. The runners are this file's stand-ins: HTTP servers on 127.0.0.1 at a free port or, where a
sandbox denies TCP even on loopback, the same servers over socket pairs behind the script's one connection
function. The tests that read the times of an answer's deltas run their stand-ins on a virtual clock instead: the
same handler answers in the test's own thread behind that connection function, and the script's clock reads the time
each line was written, so what they measure doesn't depend on how fast the machine runs. Ollama and Osaurus
themselves are never reached: every run names stand-in or closed addresses for both, and an audit hook stops (and
fails the test for) any connection to their usual ports. Every file it writes is in a temp folder.
"""
from __future__ import annotations

import argparse
import ast
import bisect
import contextlib
import copy
import hashlib
import http.client
import http.server
import importlib.util
import io
import json
import os
import plistlib
import pwd
import random
import re
import shutil
import socket
import statistics
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace

import _harness  # noqa: F401  (refuses a real HOME before anything here runs)

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "bench_runner_speed.py"
REAL_PORTS = (11434, 1337)          # Ollama's and Osaurus's own ports: never reached from here
USERS = "/" + "Users/"              # written apart, so this file holds no home folder path itself
NAMES = ["standinacct", "Stand In Person", "Stand", "Person", "bench-host-77", "bench-host-77.local"]


def load_script():
    sys.dont_write_bytecode = True
    spec = importlib.util.spec_from_file_location("bench_runner_speed", str(SCRIPT))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


B = load_script() if SCRIPT.is_file() else None
needs_script = unittest.skipUnless(B is not None, "scripts/ is only in a work tree")
ORIGINAL = {k: getattr(B, k) for k in ("read_machine", "read_thermal", "own_names", "open_connection")} if B else {}

REAL_REACHED = []                   # connections a test tried to a real runner's port
EVENTS = []                         # the socket events seen while RECORDING
RECORDING = [False]


def _audit(event, args):
    if not event.startswith("socket."):
        return
    if RECORDING[0]:
        EVENTS.append(event)
    if event == "socket.connect" and len(args) > 1:
        addr = args[1]
        if isinstance(addr, tuple) and len(addr) >= 2 and addr[1] in REAL_PORTS:
            REAL_REACHED.append(addr[1])
            raise ConnectionRefusedError("a test reached for a real runner's port")


sys.addaudithook(_audit)


def loopback_tcp():
    """Whether this process may listen on 127.0.0.1 (a network-denying sandbox refuses even that)."""
    s = socket.socket()
    try:
        s.bind(("127.0.0.1", 0))
        return True
    except OSError:
        return False
    finally:
        s.close()


TCP = loopback_tcp()
MAC = {"model": "Mac00,1", "chip": "Apple M0 Test", "memory_gb": 32, "macos": "99.1", "power_source": "ac",
       "low_power_mode": False, "pmset_powermode": 0, "thermal_state": "nominal"}
STAMP = "2026-01-02T03:04:05Z"      # a time of day the stand-ins put in what they answer; no file may keep it

# ------------------------------------------------------------------ the stand-in runners


class StandIn(object):
    """A runner's stand-in: kind "ollama", "osaurus" or "plain" (only /v1/chat/completions). It records every request
    and streams answers with the delays and deltas it is given."""

    def __init__(self, kind, model="tiny-model:1b", **kw):
        self.kind = kind
        self.models = {model}
        self.requests = []
        self.lock = threading.Lock()
        self.prompts = set()
        self.chats = 0
        self.usage = True
        self.reasoning = 0              # how many of an answer's first deltas are thinking text
        self.completion = 9             # tokens per answer (completion_tokens), at most max_tokens
        self.group = 1                  # tokens per delta (Osaurus's streamInterval above 1 groups them)
        self.hold = None                # tokens held back into the first delta (Osaurus 1.0.16 with thinking off)
        self.burst_s = None             # set: the held-back tokens go out as deltas of a group each, this far apart
        self.burst_group = None         # set: the held-back tokens' deltas carry this many tokens each instead
        self.head = None                # (tokens, step_s): an answer's first tokens are written at this step instead
        self.prompt_tokens = 1000       # usage.prompt_tokens of a test prompt; the warm-up's is 12
        self.chars_per_token = None     # set: a prompt's tokens follow its length (overhead + characters / this)
        self.overhead = 30              # the template's tokens, with chars_per_token
        self.climb = []                 # step_s of the first answers that decode (a draft that deepens), then step_s
        self.outlier = None             # (n, factor): the n-th new prompt that decodes waits factor times first_s
        self.slow = None                # (n, factor): the n-th new prompt that decodes, and its repeat, decode factor
        #                                 times slower
        self.decodes = 0                # answers of more than 2 tokens to a test prompt so far
        self.new_decodes = 0            # of them, to a prompt not seen before
        self.order = {}                 # each prompt that decoded: its place among the new ones
        self.first_s = 0.0              # before the first delta of a new prompt
        self.cached_first_s = 0.0       # before the first delta of a prompt seen before
        self.step_s = 0.0               # between deltas
        self.late_headers = False       # the headers go out only with the first delta, after the first-token delay
        self.reasoning_tokens = None    # usage's completion_tokens_details.reasoning_tokens, when it sends them
        self.tps = None                 # usage's tokens_per_second, when it sends one (as Osaurus does)
        self.repeat_tps = None          # set: the tokens_per_second of an answer to a prompt seen before
        self.fail_after = None          # chat requests answered before every later one gets a 500
        self.key = None                 # Osaurus's access key, when it wants one
        self.version = "0.0.0-standin"
        self.ps = []                    # Ollama: the names loaded
        self.unloads = True             # Ollama: keep_alive 0 unloads
        self.tensors = [{"name": "model.layers.0.mlp.down_proj.weight", "type": "nvfp4", "shape": [8, 8]}]
        self.remote = False
        self.thinking_values = [False, True]
        self.digest = "0123456789abcdef" * 4
        self.loaded = []                # Osaurus: the names loaded
        self.loaded_name = None         # the name /health lists after a chat (default: the model id lowercased)
        self.strategy = "none"
        self.depth = None
        self.root = None                # /health's local_model_scan.root
        self.settings = None            # /admin/runtime-settings' settings; None answers 401
        self.busy = 0
        self.vclock = None              # a VirtualClock: the delays are kept on it, never slept (Net sets it)
        self.__dict__.update(kw)

    def time_now(self):
        return self.vclock.writer if self.vclock else time.monotonic()

    def pause(self, seconds):
        if self.vclock:
            self.vclock.writer += max(0.0, seconds)
        else:
            time.sleep(seconds)

    def paths(self, method=None):
        return [(m, p) for m, p, _h, _b in self.requests if method is None or m == method]

    def chat_bodies(self):
        return [b for m, p, _h, b in self.requests if p == "/v1/chat/completions"]

    # -------------------------------------------------------------- answers
    def answer(self, h, method, path, body):
        if path == "/v1/chat/completions" and method == "POST":
            return self.chat(h, body or {})
        if self.kind == "ollama":
            if path == "/api/version":
                return h.send_json(200, {"version": self.version})
            if path == "/api/ps":
                return h.send_json(200, {"models": [
                    {"name": n, "model": n, "size": 10, "size_vram": 10, "expires_at": STAMP, "context_length": 4096,
                     "details": {"runner": "mlx"}} for n in self.ps]})
            if path == "/api/tags":
                return h.send_json(200, {"models": [
                    {"name": m, "model": m, "size": 3973304734, "digest": self.digest, "modified_at": STAMP,
                     "details": {"quantization_level": "nvfp4", "runner": "mlx"}} for m in sorted(self.models)]})
            if path == "/api/show" and method == "POST":
                if (body or {}).get("model") not in self.models:
                    return h.send_json(404, {"error": "model not found"})
                show = {"details": {"format": "safetensors", "family": "standin", "parameter_size": "4.5B",
                                    "quantization_level": "nvfp4", "runner": "mlx"},
                        "model_info": {"general.architecture": "standin_arch", "general.parameter_count": 4},
                        "thinking": {"values": self.thinking_values, "default": True}, "modified_at": STAMP,
                        "capabilities": ["completion", "thinking"]}
                if self.tensors is not None:
                    show["tensors"] = self.tensors
                if self.remote:
                    show["remote_host"] = "https://ollama.example.invalid"
                return h.send_json(200, show)
            if path == "/api/generate" and method == "POST":
                if (body or {}).get("keep_alive") == 0 and self.unloads:
                    with self.lock:
                        self.ps = [n for n in self.ps if n != body.get("model")]
                return h.send_json(200, {"model": (body or {}).get("model"), "done": True, "done_reason": "unload"})
        if self.kind == "osaurus":
            if path == "/health":
                return h.send_json(200, {
                    "status": "healthy", "timestamp": STAMP, "loaded": list(self.loaded),
                    "current_model": self.loaded[0] if self.loaded else None,
                    "resident_models": [{"name": n, "is_current": True, "inflight": 0, "draft_strategy": self.strategy,
                                         "native_mtp_depth": self.depth, "idle_unload_at": STAMP,
                                         "idle_seconds_remaining": 30} for n in self.loaded],
                    "chat_active": self.busy, "http_inflight": 0, "inflight": {},
                    "distillation": {"active": False, "queued": 0},
                    "local_model_scan": {"root": self.root, "model_count": 1, "scanned_at": STAMP},
                    "hardware": {"chip": "Apple M0 Test", "physical_memory_bytes": 1}})
            if path == "/admin/runtime-settings":
                if self.settings is None or not self.authorised(h):
                    return h.send_json(401, {"error": {"message": "Invalid access key"}})
                return h.send_json(200, {"status": "ok", "timestamp": STAMP, "settings": self.settings})
        return h.send_json(404, {"error": "not found"})

    def authorised(self, h):
        return self.key is None or h.headers.get("Authorization") == "Bearer %s" % self.key

    def chat(self, h, body):
        if self.kind == "osaurus" and not self.authorised(h):
            return h.send_json(401, {"error": {"message": "Invalid access key", "type": "authentication_error"}})
        model = body.get("model")
        if model not in self.models:
            return h.send_json(404, {"error": {"message": "model not found"}})
        with self.lock:
            self.chats += 1
            n_chat = self.chats
        if self.fail_after is not None and n_chat > self.fail_after:
            return h.send_json(500, {"error": {"message": "stand-in failure"}})
        if self.kind == "ollama" and model not in self.ps:
            self.ps.append(model)
        if self.kind == "osaurus":
            self.loaded = [self.loaded_name or model.lower()]
        prompt = body["messages"][0]["content"]
        warm = prompt == "Say hello."
        seen = prompt in self.prompts
        self.prompts.add(prompt)
        n = min(self.completion, int(body.get("max_tokens") or self.completion))
        ptoks = 12 if warm else self.prompt_tokens if not self.chars_per_token else \
            self.overhead + int(round(len(prompt) / float(self.chars_per_token)))
        delay = 0 if warm else self.cached_first_s if seen else self.first_s
        step = self.step_s
        if not warm and n > 2:                      # a calibration request (2 tokens) decodes nothing to speak of
            with self.lock:
                self.decodes += 1
                self.new_decodes += 0 if seen else 1
                k, fresh = self.decodes, self.new_decodes
                if not seen:
                    self.order[prompt] = fresh
                place = self.order.get(prompt)
            step = self.climb[k - 1] if k <= len(self.climb) else self.step_s
            if self.outlier and not seen and fresh == self.outlier[0]:
                delay *= self.outlier[1]
            if self.slow and place == self.slow[0]:
                step *= self.slow[1]
        if self.late_headers:
            self.pause(delay)
        h.send_response(200)
        h.send_header("Content-Type", "text/event-stream")
        h.end_headers()

        def chunk(obj):
            h.wfile.write(("data: %s\n\n" % json.dumps(obj)).encode("utf-8"))
        if self.kind == "osaurus":
            h.wfile.write(b": ping\n\n")
            chunk({"choices": [], "osaurus_prefill": {"done": 0, "total": ptoks}})
        chunk({"choices": [{"index": 0, "delta": {"role": "assistant", "content": ""}}]})
        if not self.late_headers:
            self.pause(delay)
        key = "reasoning_content" if self.kind == "osaurus" else "reasoning"
        group = max(1, int(self.group))
        # a delta goes out as its last token is written, a token every `step` from the first (by the clock, so a
        # sleep's own overhead doesn't add up over the deltas; an answer's first `head` tokens at the head's own
        # step): the first delta carries `hold` tokens (or a group), each later one a group. With burst_s the
        # held-back tokens go out once the last of them is written, as deltas of a group (or of burst_group) each,
        # burst_s apart
        head_n, head_s = self.head or (0, step)

        def written(j):                             # when token j (from 1) is written, after the first
            if j <= head_n:
                return head_s * (j - 1)
            return (head_s * (head_n - 1) if head_n else -step) + step * (j - max(head_n, 0))
        held = min(n, int(self.hold)) if self.hold and n > 0 else 0
        burst = held and self.burst_s is not None
        bg = max(1, int(self.burst_group or group))
        ends = (list(range(bg, held, bg)) + [held]) if burst else [min(n, held or group)] if n > 0 else []
        while ends and ends[-1] < n:
            ends.append(min(n, ends[-1] + group))
        t0 = self.time_now() - (0 if held else written(ends[0]) if ends else 0)
        for i, end in enumerate(ends):
            due = written(held) + i * self.burst_s if burst and end <= held else written(end)
            if not warm:
                self.pause(max(0.0, t0 + due - self.time_now()))
            chunk({"choices": [{"index": 0, "delta": {key: "hmm "} if i < self.reasoning else {"content": "w "}}]})
        chunk({"choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]})
        if self.kind == "osaurus":
            chunk({"choices": [], "generation_metrics": {"tokens": n}})
        if self.usage:
            usage = {"prompt_tokens": ptoks, "completion_tokens": n, "total_tokens": ptoks + n,
                     "prompt_tokens_details": {"cached_tokens": ptoks - 1 if seen else 0}}
            if self.reasoning_tokens is not None:
                usage["completion_tokens_details"] = {"reasoning_tokens": self.reasoning_tokens}
            if self.tps is not None and not warm:
                usage["tokens_per_second"] = self.repeat_tps if seen and self.repeat_tps is not None else self.tps
            chunk({"choices": [], "usage": usage})
        h.wfile.write(b"data: [DONE]\n\n")


def make_handler(st):
    class Handler(http.server.BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.0"

        def log_message(self, *args):
            pass

        def send_json(self, status, obj):
            data = json.dumps(obj).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def route(self, method):
            n = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(n) if n else b""
            try:
                body = json.loads(raw.decode("utf-8")) if raw else None
            except ValueError:
                body = None
            with st.lock:
                st.requests.append((method, self.path, dict(self.headers), body))
            st.answer(self, method, self.path, body)

        def do_GET(self):
            self.route("GET")

        def do_POST(self):
            self.route("POST")
    return Handler


class PairConnection(http.client.HTTPConnection):
    """An HTTP connection to a stand-in over a socket pair, for a process that may not use TCP at all."""

    def __init__(self, st, host, port, timeout):
        http.client.HTTPConnection.__init__(self, host, port, timeout=timeout)
        self.standin = st

    def connect(self):
        mine, theirs = socket.socketpair()
        mine.settimeout(self.timeout)
        self.sock = mine
        handler = make_handler(self.standin)

        def serve():
            try:
                handler(theirs, ("127.0.0.1", 0), SimpleNamespace())
            except Exception:
                pass
            finally:
                with contextlib.suppress(OSError):
                    theirs.shutdown(socket.SHUT_RDWR)
                theirs.close()
        threading.Thread(target=serve, daemon=True).start()


class VirtualClock(object):
    """The clock a timed test runs on. The script's clock (its `monotonic`) reads `now`; a stand-in answering keeps
    its delays on `writer` and never sleeps; and `now` moves only as the script reads what the stand-in wrote, to the
    time it was written. So every time the script measures is the one the stand-in was given, however fast the
    machine runs and however its threads are scheduled."""

    LINK_S = 0.001                  # a request reaches the stand-in this long after the script sends it

    def __init__(self):
        self.now = 1000.0           # the time the script reads
        self.writer = self.now      # the time the stand-in writes at, while it answers

    def __call__(self):
        return self.now


class _StandInEnd(object):
    """The stand-in's end of a clocked connection: the request to read, and each write kept with its clock time."""

    def __init__(self, request, clock):
        self.request, self.clock, self.writes = request, clock, []

    def makefile(self, mode, *args):
        return io.BytesIO(self.request)

    def sendall(self, data):
        self.writes.append((bytes(data), self.clock.writer))

    def settimeout(self, timeout):
        pass

    def close(self):
        pass


class TimedAnswer(io.BytesIO):
    """The script's end of a clocked connection: the stand-in's whole answer, each read of which moves the clock to
    the time the last byte it read was written, the time that byte would have come in."""

    def __init__(self, writes, clock):
        io.BytesIO.__init__(self, b"".join(data for data, _t in writes))
        self.clock, self.ends, self.times, end = clock, [], [], 0
        for data, t in writes:
            end += len(data)
            self.ends.append(end)
            self.times.append(t)

    def came_in(self, n):
        if n:
            t = self.times[bisect.bisect_left(self.ends, self.tell())]
            self.clock.now = max(self.clock.now, t)

    def read(self, size=-1):
        data = io.BytesIO.read(self, size)
        self.came_in(len(data))
        return data

    def read1(self, size=-1):
        data = io.BytesIO.read1(self, size)
        self.came_in(len(data))
        return data

    def readline(self, size=-1):
        data = io.BytesIO.readline(self, size)
        self.came_in(len(data))
        return data

    def readinto(self, b):
        n = io.BytesIO.readinto(self, b)
        self.came_in(n)
        return n


class ClockedSocket(object):
    """The script's socket to a stand-in on a VirtualClock: what it sends is the request; the answer is made when the
    script first reads it, by the stand-in's handler in the test's own thread, writing from LINK_S after `now`."""

    def __init__(self, st, clock):
        self.standin, self.clock, self.sent = st, clock, []

    def sendall(self, data):
        self.sent.append(bytes(data))

    def makefile(self, mode, *args):
        end = _StandInEnd(b"".join(self.sent), self.clock)
        self.clock.writer = self.clock.now + VirtualClock.LINK_S
        try:
            make_handler(self.standin)(end, ("127.0.0.1", 0), SimpleNamespace())
        except Exception:
            pass                    # as a server would: the answer ends where the handler stopped
        return TimedAnswer(end.writes, self.clock)

    def settimeout(self, timeout):
        pass

    def close(self):
        pass


class ClockedConnection(http.client.HTTPConnection):
    """An HTTP connection to a stand-in on a VirtualClock (ClockedSocket), made by the script's connection function."""

    def __init__(self, st, clock, host, port, timeout):
        http.client.HTTPConnection.__init__(self, host, port, timeout=timeout)
        self.standin, self.clock = st, clock

    def connect(self):
        self.sock = ClockedSocket(self.standin, self.clock)


class Net(object):
    """Stand-ins on 127.0.0.1 at free ports, or (no TCP here) on made-up ports served over socket pairs, or (with a
    VirtualClock, which the script's clock then reads) on made-up ports answered on that clock."""

    def __init__(self, case, clock=None):
        self.case = case
        self.clock = clock
        self.routes = {}
        self.port = 40000
        self.calls = []
        self.routed = clock is not None or not TCP
        if self.routed:
            def fake(host, port, timeout):
                self.calls.append((host, port))
                if port in REAL_PORTS:
                    REAL_REACHED.append(port)
                    raise ConnectionRefusedError("a test reached for a real runner's port")
                st = self.routes.get((host, port))
                if st is None:
                    raise ConnectionRefusedError(61, "nothing listens there (stand-in net)")
                if clock is not None:
                    return ClockedConnection(st, clock, host, port, timeout)
                return PairConnection(st, host, port, timeout)
            case.patch("open_connection", fake)
        if clock is not None:
            case.patch("monotonic", clock)

    def add(self, st):
        if not self.routed:
            srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), make_handler(st))
            srv.daemon_threads = True
            threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
            self.case.addCleanup(srv.server_close)
            self.case.addCleanup(srv.shutdown)
            return "http://127.0.0.1:%d" % srv.server_address[1]
        st.vclock = self.clock
        self.port += 1
        self.routes[("127.0.0.1", self.port)] = st
        return "http://127.0.0.1:%d" % self.port

    def closed(self):
        if not self.routed:
            s = socket.socket()
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
            s.close()
            return "http://127.0.0.1:%d" % port
        self.port += 1
        return "http://127.0.0.1:%d" % self.port


def main_of(args):
    """(exit code, stdout, stderr) of the script's main."""
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = B.main(list(args))
        except SystemExit as e:
            code = e.code
    return code, out.getvalue(), err.getvalue()


class Case(unittest.TestCase):
    """A temp folder, a fixed Mac, invented names, a stand-in Osaurus app bundle, and no real runner reached; with
    CLOCKED, the stand-ins and the script's clock on a VirtualClock."""
    CLOCKED = False

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="brs-", dir="/tmp"))
        self.addCleanup(shutil.rmtree, str(self.tmp), True)
        self.mac = dict(MAC)
        self.patch("read_machine", lambda: dict(self.mac))
        self.patch("read_thermal", lambda: "nominal")
        self.free_gb = [500]                # the free disk a run reads, at its start and its end (the last repeats)
        self.patch("free_disk_gb", lambda path=None: self.free_gb.pop(0) if len(self.free_gb) > 1 else self.free_gb[0])
        self.patch("own_names", lambda: list(NAMES))
        plist = self.tmp / "Info.plist"
        plist.write_bytes(plistlib.dumps({"CFBundleShortVersionString": "0.0.1-standin"}))
        self.patch("OSAURUS_APP_PLISTS", (str(plist),))
        self.patch("UNLOAD_WAIT_S", 1.0)
        key = os.environ.pop("OSAURUS_API_KEY", None)
        if key is not None:
            self.addCleanup(os.environ.__setitem__, "OSAURUS_API_KEY", key)
        del REAL_REACHED[:]
        self.addCleanup(self.no_real_runner)
        self.net = Net(self, VirtualClock() if self.CLOCKED else None)

    def no_real_runner(self):
        self.assertEqual(REAL_REACHED, [], "a test reached for a real runner's port")

    def patch(self, name, value):
        old = getattr(B, name)
        setattr(B, name, value)
        self.addCleanup(setattr, B, name, old)

    def clocked(self):
        """This test's stand-ins, added from here on, and the script's clock on a VirtualClock, as CLOCKED does."""
        self.net = Net(self, VirtualClock())

    def run_speed(self, runner, model, ollama=None, osaurus=None, base=None, extra=(), out=None):
        out = str(out or self.tmp / "run.json")
        args = ["run", "--runner", runner, "--model", model, "--out", out,
                "--ollama-base", ollama or self.net.closed(), "--osaurus-base", osaurus or self.net.closed()]
        if base:
            args += ["--base", base]
        args += list(extra) or ["--prompt-tokens", "64", "--runs", "1"]
        code, so, se = main_of(args)
        try:
            doc = json.loads(Path(out).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            doc = None
        return code, doc, se

    def osaurus_folder(self, org="org-x", repo="Model-X-nvfp4", mtp=0, quant=True, tuning=False, drafter=False,
                       single=False):
        """A models folder of its own (models-*), as Osaurus keeps one: <root>/<org>/<repo>/ with a weight index."""
        root = Path(tempfile.mkdtemp(prefix="models-", dir=str(self.tmp)))
        folder = root / org / repo
        folder.mkdir(parents=True)
        names = ["language_model.model.layers.0.mlp.down_proj.weight"] + ["mtp.layers.0.w%d.weight" % i
                                                                          for i in range(mtp)]
        if single:
            header = json.dumps({n: {"dtype": "F16", "shape": [1], "data_offsets": [0, 2]} for n in names}).encode()
            (folder / "model.safetensors").write_bytes(struct.pack("<Q", len(header)) + header + b"\0\0")
        else:
            (folder / "model.safetensors.index.json").write_text(json.dumps(
                {"metadata": {"total_size": 3061076048}, "weight_map": {n: "model.safetensors" for n in names}}),
                encoding="utf-8")
        if quant:
            (folder / "config.json").write_text(json.dumps(
                {"model_type": "standin", "quantization": {"group_size": 16, "bits": 4, "mode": "nvfp4"}}),
                encoding="utf-8")
        if tuning:
            (folder / "vmlx_mtp_tuning.json").write_text(json.dumps({"best_depth": 2}), encoding="utf-8")
        if drafter:
            (folder / "dflash2").mkdir()
        return str(root)

# ------------------------------------------------------------------ the measurement


class FakeClock(object):
    def __init__(self, times):
        self.times = list(times)

    def __call__(self):
        return self.times.pop(0)


def sse(*objs):
    return [("data: %s\n" % (o if isinstance(o, str) else json.dumps(o))).encode() for o in objs]


@needs_script
class TestMeasure(unittest.TestCase):
    def test_the_arithmetic_is_osaurus_benchs(self):
        seen = {"first": 10.5, "last": 11.5, "usage": (1000, 21), "cached_tokens": 0, "reasoning_tokens": None,
                "content_deltas": 21, "reasoning_deltas": 0}
        s = B.measure(10.0, seen)
        self.assertEqual((s["ttft_ms"], s["prefill_tps"], s["decode_tps"]), (500.0, 2000.0, 20.0))
        self.assertEqual((s["prompt_tokens"], s["completion_tokens"]), (1000, 21))
        one = B.measure(10.0, dict(seen, last=10.5, usage=(1000, 1)))       # one delta: no decode span
        self.assertEqual(one["decode_tps"], 0.0)
        with self.assertRaises(B.SampleError) as cm:
            B.measure(10.0, dict(seen, first=None))
        self.assertIn("no content delta", str(cm.exception))
        with self.assertRaises(B.SampleError) as cm:
            B.measure(10.0, dict(seen, usage=None))
        self.assertIn("no usage block", str(cm.exception))

    def test_decode_counts_the_usage_blocks_tokens_whatever_the_deltas(self):
        # decode is (completion_tokens - 1) over the span: a stream with fewer deltas than tokens (a draft, or a
        # runner that groups its tokens) or more must give the same rate, never (deltas - 1) over the span
        seen = {"first": 10.5, "last": 11.5, "usage": (1000, 21), "cached_tokens": 0, "reasoning_tokens": None,
                "content_deltas": 7, "reasoning_deltas": 0}
        self.assertEqual(B.measure(10.0, seen)["decode_tps"], 20.0)                # not (7 - 1) / 1.0
        self.assertEqual(B.measure(10.0, dict(seen, content_deltas=5, reasoning_deltas=2))["decode_tps"], 20.0)
        self.assertEqual(B.measure(10.0, dict(seen, content_deltas=40))["decode_tps"], 20.0)

    def test_a_stream_by_a_fake_clock(self):
        lines = [b": ping\n", b"\n"] + sse(
            {"choices": [], "osaurus_prefill": {"done": 0}},
            {"choices": [{"delta": {"role": "assistant", "content": ""}}]},        # empty: no delta counted
            {"choices": [{"delta": {"reasoning": "a"}}]},
            {"choices": [{"delta": {"reasoning_content": "b"}}]},
            {"choices": [{"delta": {"content": "c"}}, {"delta": {"content": "second choice, never read"}}]},
            "not json", [1, 2],
            {"choices": [{"delta": {"content": "d"}}]},
            {"choices": [], "generation_metrics": {"x": 1}},
            {"choices": [], "usage": {"prompt_tokens": 800, "completion_tokens": 4, "total_tokens": 804,
                                      "prompt_tokens_details": {"cached_tokens": 7},
                                      "completion_tokens_details": {"reasoning_tokens": 2}}},
            "[DONE]",
            {"choices": [{"delta": {"content": "after the end"}}]})
        seen = B.read_stream(lines, clock=FakeClock([20.4, 20.5, 20.6, 20.7]))
        self.assertEqual((seen["first"], seen["last"]), (20.4, 20.7))
        self.assertEqual((seen["content_deltas"], seen["reasoning_deltas"]), (2, 2))
        for got, want in zip(seen["early_ms"], (100.0, 200.0, 300.0)):          # the deltas after the first
            self.assertAlmostEqual(got, want, places=6)
        self.assertEqual(len(seen["early_ms"]), 3)
        many = B.read_stream(sse(*[{"choices": [{"delta": {"content": "w"}}]}] * 30), clock=FakeClock(range(30)))
        self.assertEqual(many["early_ms"], [1000.0 * i for i in range(1, B.EARLY_DELTAS + 1)])   # the first 16 kept
        self.assertEqual((seen["usage"], seen["cached_tokens"], seen["reasoning_tokens"]), ((800, 4), 7, 2))
        s = B.measure(20.0, seen)
        self.assertAlmostEqual(s["ttft_ms"], 400.0, places=6)
        self.assertAlmostEqual(s["prefill_tps"], 2000.0, places=6)
        self.assertAlmostEqual(s["decode_tps"], 3 / 0.3, places=6)               # reasoning counts as tokens

    def test_a_usage_block_needs_both_counts_as_numbers(self):
        for u in ({"prompt_tokens": 1}, {"prompt_tokens": "9", "completion_tokens": 2},
                  {"prompt_tokens": True, "completion_tokens": 2}, {"prompt_tokens": -1, "completion_tokens": 2}):
            seen = B.read_stream(sse({"choices": [{"delta": {"content": "x"}}]}, {"choices": [], "usage": u}),
                                 clock=FakeClock([1.0]))
            self.assertIsNone(seen["usage"], u)

    def test_the_prompt_and_the_request(self):
        # the nonce first, the filler, then the ask for a long answer (one short sentence ran 16 to 31 tokens)
        p = B.make_prompt(256, "run0-abc")
        self.assertTrue(p.startswith("[run0-abc] The quick brown fox"))
        self.assertTrue(p.endswith(B.INSTRUCTION))
        self.assertNotIn("short sentence", p)
        self.assertIn("long story", B.INSTRUCTION)
        self.assertIn("at least 800 words", B.INSTRUCTION)
        self.assertTrue(1024 - 12 <= len(p) <= 1024, len(p))                 # 4 characters a token, cut at a word
        self.assertEqual(B.Sizing().chars_for(256), 1024)
        for field, want in (("reasoning_effort", {"reasoning_effort": "none"}),
                            ("enable_thinking", {"enable_thinking": False}),
                            ("chat_template_kwargs", {"chat_template_kwargs": {"enable_thinking": False}}),
                            ("none", {})):
            body = B.chat_request("m", "hi", 128, field)
            base = {"model": "m", "messages": [{"role": "user", "content": "hi"}], "temperature": 0,
                    "max_tokens": 128, "stream": True, "stream_options": {"include_usage": True},
                    "presence_penalty": 0, "frequency_penalty": 0}
            self.assertEqual(body, dict(base, **want), field)
        B.chat_request("m", "hi", 128, "chat_template_kwargs")["chat_template_kwargs"]["enable_thinking"] = True
        self.assertEqual(B.THINKING_OFF["chat_template_kwargs"], {"chat_template_kwargs": {"enable_thinking": False}})

    def test_a_sizes_record(self):
        def s(ttft, dec, pre, comp=128, rt=None, rd=0, span=1000.0, cd=None):
            return {"ttft_ms": ttft, "span_ms": span, "decode_tps": dec, "prefill_tps": pre, "prompt_tokens": 1000,
                    "completion_tokens": comp, "cached_tokens": 0, "reasoning_tokens": rt,
                    "content_deltas": comp - rd if cd is None else cd, "reasoning_deltas": rd}
        unc = [s(500.0, 40.0, 2000.0, span=3175.0), s(700.0, 44.4444, 1428.5714, comp=20, rd=3),
               s(600.0, 42.0, 1666.6667, rt=5, span=3000.0)]
        cac = [s(100.0, 41.0, 1.0, comp=32, span=775.0), s(90.0, 43.0, 1.0), s(110.0, 40.0, 1.0, comp=30, cd=1)]
        r = B.size_result(1024, unc, cac, 1, 128)
        self.assertEqual(r["uncached"]["ttft_ms"], {"median": 600.0, "samples": [500.0, 700.0, 600.0]})
        self.assertEqual(r["uncached"]["decode_tps"]["median"], statistics.median([40.0, 44.444, 42.0]))
        self.assertEqual(r["uncached"]["prefill_tps"]["samples"], [2000.0, 1428.571, 1666.667])
        self.assertEqual(r["cached_ttft_ms"]["median"], 100.0)
        self.assertEqual((r["short_answers"], r["reasoning_deltas"], r["reasoning_tokens"]), (3, 3, 5))
        self.assertEqual((r["runs_done"], r["runs_failed"], r["actual_prompt_tokens"]), (3, 1, [1000] * 3))
        # each answer's deltas and span; decode by two answers per run: (128 - 32) / (3.175 - 0.775) s = 40 tok/s,
        # none where the second answer isn't shorter or came in one delta
        self.assertEqual(r["deltas"], {"uncached": [128, 20, 128], "cached": [32, 128, 1]})
        self.assertEqual(r["span_ms"], {"uncached": [3175.0, 1000.0, 3000.0], "cached": [775.0, 1000.0, 1000.0]})
        self.assertEqual(r["decode_diff_tps"], {"median": 40.0, "samples": [40.0, None, None]})
        # an answer is short against its own request's --max-tokens: the repeat's 32 makes its 30 long
        self.assertEqual(B.size_result(1024, unc, cac, 1, 128, 32)["short_answers"], 1)
        empty = B.size_result(64, [], [], 2, 128)
        self.assertEqual((empty["uncached"]["decode_tps"]["median"], empty["runs_done"]), (None, 0))
        self.assertEqual(empty["decode_diff_tps"], {"median": None, "samples": []})

    def test_medians_are_of_the_raw_samples(self):
        # as speed.py takes them: the median of the measured values, rounded only for the record
        raw = [1.00049, 1.00149]
        unc = [{"ttft_ms": 1.0, "span_ms": 1.0, "decode_tps": v, "prefill_tps": 1.0, "prompt_tokens": 1000,
                "completion_tokens": 128, "cached_tokens": 0, "reasoning_tokens": None, "content_deltas": 128,
                "reasoning_deltas": 0} for v in raw]
        r = B.size_result(1024, unc, [dict(s) for s in unc], 0, 128)
        self.assertEqual(r["uncached"]["decode_tps"]["median"], round(statistics.median(raw), 3))
        self.assertNotEqual(round(statistics.median(raw), 3), round(statistics.median([round(v, 3) for v in raw]), 3))
        self.assertEqual(r["uncached"]["decode_tps"]["samples"], [1.0, 1.001])          # the record, rounded

    def test_default_sizes_by_memory(self):
        for gb, want in ((8, (1024, 4096)), (16, (1024, 4096)), (23.9, (1024, 4096)), (24, (1024, 8192)),
                         (36, (1024, 8192)), (47, (1024, 8192)), (48, (1024, 8192, 32768)),
                         (64, (1024, 8192, 32768)), (512, (1024, 8192, 32768)), (None, (1024, 8192)),
                         (0, (1024, 8192))):
            self.assertEqual(B.default_sizes(gb), want, gb)


@needs_script
class TestMachine(unittest.TestCase):
    def test_pmset_parsers(self):
        self.assertEqual(B.parse_pmset_batt("Now drawing from 'AC Power'\n -InternalBattery-0 100%"), "ac")
        self.assertEqual(B.parse_pmset_batt("Now drawing from 'Battery Power'\n"), "battery")
        self.assertEqual(B.parse_pmset_batt("Now drawing from 'UPS Power'\n"), "ups")
        for t in ("", "something else", None):
            self.assertEqual(B.parse_pmset_batt(t), "unknown")
        text = "System-wide power settings:\nCurrently in use:\n standby              1\n lowpowermode         1\n" \
               " powermode            2\n"
        self.assertEqual(B.parse_pmset_modes(text), {"lowpowermode": 1, "powermode": 2})
        self.assertEqual(B.parse_pmset_modes(" powermode 0\n"), {"lowpowermode": None, "powermode": 0})
        self.assertEqual(B.parse_pmset_modes(""), {"lowpowermode": None, "powermode": None})

    def test_process_info_line(self):
        self.assertEqual(B.parse_process_info("0 0\n"), (False, "nominal"))
        self.assertEqual(B.parse_process_info("1 2"), (True, "serious"))
        self.assertEqual(B.parse_process_info("- 3"), (None, "critical"))
        self.assertEqual(B.parse_process_info(""), (None, "unknown"))

    def test_this_macs_readings_have_their_shape(self):
        m = ORIGINAL["read_machine"]()
        self.assertEqual(sorted(m), sorted(MAC))
        self.assertIn(m["power_source"], ("ac", "battery", "ups", "unknown"))
        self.assertIn(m["low_power_mode"], (True, False, None))
        self.assertTrue(m["memory_gb"] is None or isinstance(m["memory_gb"], int))
        self.assertIn(ORIGINAL["read_thermal"](), ("nominal", "fair", "serious", "critical", "unknown"))

# ------------------------------------------------------------------ addresses


@needs_script
class TestThisMacOnly(Case):
    OFF_THE_MAC = ["http://192.0.2.10:11434", "http://example.com:11434", "http://127.0.0.1.example.org:1",
                   "http://localhost.example.org:1", "http://0.0.0.0:1337", "http://127.0.0.2:1", "http://127.1:1",
                   "http://[::ffff:127.0.0.1]:1", "http://[::ffff:8.8.8.8]:1", "http://10.0.0.5:1",
                   "http://127.0.0.1@example.com:1", "https://example.com",
                   "http://2130706433:1"]

    def test_the_hosts_it_takes(self):
        for url, host, port in (("http://127.0.0.1:11434", "127.0.0.1", 11434), ("http://[::1]:1337", "::1", 1337),
                                ("http://localhost:8080/", "127.0.0.1", 8080), ("http://LOCALHOST:1", "127.0.0.1", 1),
                                ("http://127.0.0.1", "127.0.0.1", 80)):
            a = B.Address(url, "--base")
            self.assertEqual((a.host, a.port), (host, port), url)

    def test_every_other_host_is_refused(self):
        for url in self.OFF_THE_MAC:
            with self.assertRaises(B.Refused, msg=url):
                B.Address(url, "--base")

    def test_what_isnt_an_address_is_a_usage_error(self):
        for url in ("127.0.0.1:11434", "localhost:11434", "https://127.0.0.1:1", "ftp://localhost:1",
                    "http://127.0.0.1:1/v1", "http://u:p@127.0.0.1:1", "http://u@localhost:1",
                    "http://127.0.0.1:99999", "http://127.0.0.1:1?x=1", "http://127.0.0.1:1#f", "http://[::1"):
            with self.assertRaises(B.Usage, msg=url):
                B.Address(url, "--base")

    def test_port_zero_is_a_usage_error_not_port_80(self):
        for url in ("http://127.0.0.1:0", "http://[::1]:0", "http://localhost:0/"):
            with self.assertRaises(B.Usage, msg=url):
                B.Address(url, "--base")
        code, _o, err = main_of(["run", "--runner", "other", "--base", "http://127.0.0.1:0", "--speculative", "off",
                                 "--model", "m", "--out", str(self.tmp / "run.json")])
        self.assertEqual(code, 2, err)
        self.assertIn("port", err)

    def test_one_port_on_two_loopback_addresses_is_one_runner(self):
        # a dual-stack server answers on 127.0.0.1 and ::1 alike: --unload-other must not take it for the other
        # runner and unload the model about to be measured
        st = StandIn("ollama", ps=["tiny-model:1b"])
        made = []

        def dual_stack(host, port, timeout):
            made.append((host, port))
            if port != 47123:
                raise ConnectionRefusedError(61, "nothing listens there")
            return PairConnection(st, host, port, timeout)
        self.patch("open_connection", dual_stack)
        code, doc, err = self.run_speed("other", "tiny-model:1b", base="http://[::1]:47123",
                                        ollama="http://127.0.0.1:47123", osaurus="http://127.0.0.1:47124",
                                        extra=["--prompt-tokens", "64", "--runs", "1", "--speculative", "off",
                                               "--unload-other"])
        self.assertEqual(code, 0, err)
        self.assertEqual([b for m, p, h, b in st.requests if p == "/api/generate"], [])
        self.assertEqual(st.ps, ["tiny-model:1b"])
        self.assertNotIn("ollama", doc["other_runners"])                 # the runner under test, not another one
        self.assertIn(("::1", 47123), made)
        self.assertEqual(B.Address("http://[::1]:47123", "a").key, B.Address("http://127.0.0.1:47123", "b").key)
        self.assertEqual(B.Address("http://localhost:47123", "a").key, B.Address("http://[::1]:47123", "b").key)
        self.assertNotEqual(B.Address("http://[::1]:47123", "a").key, B.Address("http://[::1]:47124", "b").key)

    def test_a_host_off_this_mac_never_gets_a_connection(self):
        st = StandIn("ollama")
        local = self.net.add(st)
        made = []
        real = B.open_connection

        def counted(host, port, timeout):
            made.append((host, port))
            return real(host, port, timeout)
        self.patch("open_connection", counted)
        out = self.tmp / "run.json"
        cases = [["--runner", "other", "--base", u, "--speculative", "off"] for u in self.OFF_THE_MAC]
        cases += [["--runner", "ollama", "--ollama-base", local, "--osaurus-base", u] for u in self.OFF_THE_MAC[:4]]
        cases += [["--runner", "osaurus", "--osaurus-base", local, "--ollama-base", u] for u in self.OFF_THE_MAC[:4]]
        cases += [["--runner", "ollama", "--base", u] for u in self.OFF_THE_MAC[:4]]
        for i, extra in enumerate(cases):
            model = "org/model" if "osaurus" in extra[1] else "tiny-model:1b"
            del EVENTS[:]
            RECORDING[0] = True
            try:
                code, _o, err = main_of(["run", "--model", model, "--out", str(out)] + extra)
            finally:
                RECORDING[0] = False
            self.assertEqual(code, 3, (i, err))
            self.assertIn("isn't on this Mac", err)
            self.assertEqual(EVENTS, [], "case %d: a socket was used" % i)       # no connect, no name lookup
        self.assertEqual(made, [])
        self.assertEqual(st.requests, [])
        self.assertFalse(out.exists())

    def test_every_request_goes_through_the_one_connection_function_to_this_mac(self):
        made = []
        inner = B.open_connection

        def counted(host, port, timeout):
            made.append(host)
            return inner(host, port, timeout)
        self.patch("open_connection", counted)
        st = StandIn("ollama")
        code, doc, err = self.run_speed("ollama", "tiny-model:1b", ollama=self.net.add(st))
        self.assertEqual(code, 0, err)
        self.assertGreaterEqual(len(made), len(st.requests))          # the closed Osaurus address was tried too
        self.assertEqual(set(made), {"127.0.0.1"})
        # version, ps, show, tags, the warm-up, ps, two calibration requests, one uncached, one cached
        self.assertEqual(len(st.requests), 10)

    def test_the_connection_function_is_guarded_too(self):
        made = []
        self.patch("open_connection", lambda *a: made.append(a))
        for host in ("10.0.0.1", "example.com", "localhost", ""):
            with self.assertRaises(B.Refused):
                B.connect(SimpleNamespace(host=host, port=1, what="x"), 1)
        self.assertEqual(made, [])

    def test_a_fresh_process_refuses_without_a_socket(self):
        wrapper = ("import runpy, sys\nseen = []\n"
                   "sys.addaudithook(lambda e, a: seen.append(e) if e.startswith('socket.') else None)\n"
                   "sys.argv = [sys.argv[1]] + sys.argv[2:]\n"
                   "try:\n    runpy.run_path(sys.argv[0], run_name='__main__')\n"
                   "except SystemExit as e:\n    code = e.code\n"
                   "print('sockets', len([e for e in seen if e != 'socket.gethostname']))\nsys.exit(code)\n")
        out = self.tmp / "run.json"
        r = subprocess.run([sys.executable, "-I", "-B", "-c", wrapper, str(SCRIPT), "run", "--runner", "other",
                            "--base", "http://192.0.2.10:11434", "--speculative", "off", "--model", "m",
                            "--out", str(out)], capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 3, r.stderr)
        self.assertIn("sockets 0", r.stdout)
        self.assertFalse(out.exists())

# ------------------------------------------------------------------ runs


@needs_script
class TestOllamaRun(Case):
    def test_rates_and_medians_against_known_delays(self):
        self.clocked()
        st = StandIn("ollama", first_s=0.25, cached_first_s=0.05, step_s=0.025, completion=21, prompt_tokens=1000)
        code, doc, err = self.run_speed("ollama", "tiny-model:1b", ollama=self.net.add(st),
                                        extra=["--prompt-tokens", "64", "--runs", "3"])
        self.assertEqual(code, 0, err)
        r = doc["results"][0]
        self.assertEqual((r["target_prompt_tokens"], r["actual_prompt_tokens"], r["runs_done"]), (64, [1000] * 3, 3))
        for name in ("ttft_ms", "decode_tps", "prefill_tps"):
            got = r["uncached"][name]
            self.assertEqual(len(got["samples"]), 3)
            self.assertEqual(got["median"], round(statistics.median(got["samples"]), 3), name)
        # the stand-in's delays give 250 ms to the first token (prefill 1000 / 0.25 s = 4000 tok/s) and 20 deltas
        # 25 ms apart (decode 20 / 0.5 s = 40 tok/s), on the virtual clock (LINK_S adds 1 ms to the first token)
        for v in r["uncached"]["ttft_ms"]["samples"]:
            self.assertTrue(250 <= v <= 500, v)
        for v in r["uncached"]["prefill_tps"]["samples"]:
            self.assertTrue(2000 <= v <= 4000, v)
        for v in r["uncached"]["decode_tps"]["samples"]:
            self.assertTrue(40 * 0.6 <= v <= 40 * 1.3, v)
        for v in r["cached_ttft_ms"]["samples"]:
            self.assertTrue(50 <= v <= 240, v)
        self.assertEqual(r["completion_tokens"], {"uncached": [21] * 3, "cached": [21] * 3})
        self.assertEqual(r["cached_tokens"], {"uncached": [0] * 3, "cached": [999] * 3})
        self.assertEqual(r["short_answers"], 6)                     # 21 of --max-tokens 256, and of the repeat's 64
        # answers of 21 tokens whatever was asked: two the same length give no decode by two answers
        self.assertEqual(r["decode_diff_tps"], {"median": None, "samples": [None] * 3})
        self.assertEqual(r["deltas"], {"uncached": [21] * 3, "cached": [21] * 3})
        bodies = st.chat_bodies()
        self.assertEqual(len(bodies), 9)                     # the warm-up, two calibration requests, then 3 pairs
        self.assertEqual((bodies[0]["messages"][0]["content"], bodies[0]["max_tokens"]), ("Say hello.", 8))
        self.assertEqual([b["max_tokens"] for b in bodies[1:3]], [2, 2])
        self.assertEqual([len(b["messages"][0]["content"]) for b in bodies[1:3]], [2047, 8189])   # cut at a word
        prompts = [b["messages"][0]["content"] for b in bodies[3:]]
        self.assertEqual(prompts[0::2], prompts[1::2])                      # each pair sends one prompt twice
        self.assertEqual(len(set(prompts)), 3)                               # a new nonce each run
        self.assertEqual([b["max_tokens"] for b in bodies[3:]], [256, 64] * 3)   # the repeat a quarter as long
        for b in bodies:
            self.assertEqual((b["temperature"], b["stream"], b["stream_options"], b["presence_penalty"],
                              b["frequency_penalty"], b["reasoning_effort"]),
                             (0, True, {"include_usage": True}, 0, 0, "none"))
            self.assertNotIn("enable_thinking", b)
        self.assertEqual(doc["request"]["thinking_off"], "reasoning_effort")
        self.assertEqual(doc["request"]["thinking_fields"], {"reasoning_effort": "none"})
        self.assertEqual((doc["runner"]["name"], doc["runner"]["version"], doc["runner"]["version_source"]),
                         ("ollama", "0.0.0-standin", "api"))
        m = doc["model"]
        self.assertEqual((m["id"], m["quantization"], m["size_bytes"], m["digest"], m["engine"], m["context_length"]),
                         ("tiny-model:1b", "nvfp4", 3973304734, "0123456789ab", "mlx", 4096))
        self.assertEqual(doc["draft_head"]["kind"], "none")
        self.assertEqual(doc["speculative"]["value"], "off")
        self.assertEqual(doc["thinking"]["seen"], False)
        self.assertEqual(doc["settings"], {"prompt_tokens": [64], "prompt_tokens_from": "--prompt-tokens", "runs": 3,
                                           "max_tokens": 256, "prompt": "story", "repeat_max_tokens": 64})
        self.assertRegex(doc["date"], r"^\d{4}-\d{2}-\d{2}$")
        # the stand-in counts every prompt as 1000 tokens, so the calibration can't size them: the guess, and a note
        self.assertEqual(doc["prompt_sizing"], {"calibrated": False, "chars": [2047, 8189], "tokens": [1000, 1000]})
        self.assertIn(B.NOTE_UNCALIBRATED % 4, doc["notes"])
        self.assertEqual(doc["draft_warmup"], {"drafting": False, "requests": 0, "decode_tps": [], "settled": None})

    def test_the_run_file_holds_no_time_path_or_stand_in_stamp(self):
        st = StandIn("ollama")
        code, doc, err = self.run_speed("ollama", "tiny-model:1b", ollama=self.net.add(st))
        self.assertEqual(code, 0, err)
        text = (self.tmp / "run.json").read_text(encoding="utf-8")
        self.assertIsNone(B.TIME_OF_DAY.search(text))
        self.assertNotIn("03:04", text)                                      # /api/ps and /api/tags' times
        self.assertNotIn(USERS, text)
        self.assertNotIn(str(self.tmp), text)
        self.assertEqual(sorted(os.listdir(str(self.tmp))), ["Info.plist", "run.json"])   # nothing else written
        self.assertEqual(doc["machine"], dict(MAC, thermal_state_end="nominal"))

    def test_default_prompt_sizes_follow_the_macs_memory(self):
        st = StandIn("ollama")
        self.mac["memory_gb"] = 16
        code, doc, err = self.run_speed("ollama", "tiny-model:1b", ollama=self.net.add(st), extra=["--runs", "1"])
        self.assertEqual(code, 0, err)
        self.assertEqual(doc["settings"]["prompt_tokens"], [1024, 4096])
        self.assertEqual(doc["settings"]["prompt_tokens_from"], "the Mac's memory")
        self.assertEqual([r["target_prompt_tokens"] for r in doc["results"]], [1024, 4096])

    def test_thinking_left_on_is_seen_and_counted_apart(self):
        st = StandIn("ollama", reasoning=3, completion=9)
        code, doc, err = self.run_speed("ollama", "tiny-model:1b", ollama=self.net.add(st),
                                        extra=["--prompt-tokens", "64", "--runs", "2"])
        self.assertEqual(code, 0, err)
        r = doc["results"][0]
        self.assertEqual((r["reasoning_deltas"], r["content_deltas"]), (4 * 3, 4 * 6))
        self.assertEqual(doc["thinking"]["warmup_reasoning_deltas"], 3)
        # the warm-up's 3, the two calibration answers' 2 each, the samples' 12
        self.assertEqual((doc["thinking"]["seen"], doc["thinking"]["reasoning_deltas"]), (True, 19))
        self.assertIn("thought anyway", err)
        # decode still counts every generated token, the reasoning ones included, as the original does
        self.assertEqual(r["completion_tokens"]["uncached"], [9, 9])

    def test_the_draft_head_both_ways(self):
        mtp = [{"name": "mtp.fc.weight"}, {"name": "mtp.layers.0.input_layernorm.weight"},
               {"name": "model.layers.0.mlp.weight"}]
        for i, (tensors, model, want, spec, extra) in enumerate((
                (mtp, "tiny-model:1b", ("mtp", 2), "on", []),
                ([{"name": "model.layers.0.mlp.weight"}], "tiny-model:1b", ("none", 0), "off", []),
                ([{"name": "draft.fc.weight"}, {"name": "x"}], "tiny-model:1b", ("dflash2", 1), "on", []),
                ([{"name": "x"}], "tiny-model:27b-dflash2-nvfp4", ("dflash2", 0), "on", []),
                (None, "tiny-model:1b", ("unknown", None), "unknown", []),
                (None, "tiny-model:1b", ("none", None), "off", ["--draft-head", "none"]),
                (None, "tiny-model:1b", ("unknown", None), "off", ["--speculative", "off"]))):
            st = StandIn("ollama", model=model, tensors=tensors)
            out = self.tmp / ("run-%d.json" % i)
            code, doc, err = self.run_speed("ollama", model, ollama=self.net.add(st), out=out,
                                            extra=["--prompt-tokens", "64", "--runs", "1"] + extra)
            self.assertEqual(code, 0, (i, err))
            self.assertEqual((doc["draft_head"]["kind"], doc["draft_head"]["count"]), want, i)
            self.assertEqual(doc["speculative"]["value"], spec, i)

    def test_a_dflash2_tag_drafts_with_its_drafter_not_its_mtp_head(self):
        # a DFlash 2 tag carries the target's own MTP head and a separate drafter; Ollama loads the drafter ahead of
        # the inline head, so the run records dflash2 with the drafter's tensors, and says the head goes unused
        tensors = ([{"name": "mtp.fc.weight"}] + [{"name": "mtp.layers.0.w%d.weight" % i} for i in range(14)]
                   + [{"name": "draft.fc.weight"}] + [{"name": "draft.layers.%d.weight" % i} for i in range(80)]
                   + [{"name": "model.layers.0.mlp.down_proj.weight"}])
        for i, (model, tensors_, want) in enumerate((
                ("qwen3.8:27b-dflash2-nvfp4", tensors, ("dflash2", 81, 15)),
                ("tiny-model:1b", tensors, ("dflash2", 81, 15)),                       # by its tensors alone
                ("qwen3.8:27b-dflash2-nvfp4", [t for t in tensors if not t["name"].startswith("draft.")],
                 ("dflash2", 0, 15)))):                                                # by its name alone
            st = StandIn("ollama", model=model, tensors=tensors_)
            code, doc, err = self.run_speed("ollama", model, ollama=self.net.add(st), out=self.tmp / ("d%d.json" % i))
            self.assertEqual(code, 0, (i, err))
            head = doc["draft_head"]
            self.assertEqual((head["kind"], head["count"], head.get("unused_mtp")), want, i)
            self.assertEqual(doc["speculative"]["value"], "on", i)
            self.assertTrue(any("MTP head" in n and "unused" in n for n in doc["notes"]), (i, doc["notes"]))

    def test_no_usage_block_fails_at_the_warm_up(self):
        st = StandIn("ollama", usage=False)
        code, doc, err = self.run_speed("ollama", "tiny-model:1b", ollama=self.net.add(st))
        self.assertEqual(code, 1)
        self.assertIn("no usage block", err)
        self.assertIsNone(doc)

    def test_a_failed_run_is_written_down(self):
        st = StandIn("ollama", fail_after=5)            # the warm-up, the calibration and one pair, then 500s
        code, doc, err = self.run_speed("ollama", "tiny-model:1b", ollama=self.net.add(st),
                                        extra=["--prompt-tokens", "64", "--runs", "2"])
        self.assertEqual(code, 1)
        self.assertIn("run 2 failed: HTTP 500: stand-in failure", err)
        self.assertEqual((doc["results"][0]["runs_done"], doc["results"][0]["runs_failed"]), (1, 1))
        st = StandIn("ollama", fail_after=1)        # nothing measured (the calibration fails too, noted): no file
        out = self.tmp / "none.json"
        code, doc, err = self.run_speed("ollama", "tiny-model:1b", ollama=self.net.add(st), out=out)
        self.assertEqual(code, 1)
        self.assertIn("no run gave a measurement", err)
        self.assertFalse(out.exists())

    def test_a_cloud_model_is_refused(self):
        st = StandIn("ollama", remote=True)
        code, doc, err = self.run_speed("ollama", "tiny-model:1b", ollama=self.net.add(st))
        self.assertEqual(code, 3)
        self.assertIn("cloud model", err)
        self.assertEqual(st.chat_bodies(), [])
        self.assertIsNone(doc)

    def test_a_model_ollama_doesnt_have(self):
        st = StandIn("ollama")
        code, doc, err = self.run_speed("ollama", "absent:1b", ollama=self.net.add(st))
        self.assertEqual(code, 1)
        self.assertIn("ollama pull absent:1b", err)

    def test_no_ollama_there(self):
        code, doc, err = self.run_speed("ollama", "tiny-model:1b", ollama=self.net.closed())
        self.assertEqual(code, 1)
        self.assertIn("no Ollama answers", err)

    def test_thinking_that_cant_be_switched_off_is_noted(self):
        st = StandIn("ollama", thinking_values=["low", "high"])
        code, doc, err = self.run_speed("ollama", "tiny-model:1b", ollama=self.net.add(st))
        self.assertEqual(code, 0, err)
        self.assertEqual(doc["model"]["thinking_values"], ["low", "high"])
        self.assertTrue(any("thinking off" in n for n in doc["notes"]))


@needs_script
class TestOsaurusRun(Case):
    MODEL = "org-x/Model-X-nvfp4"

    def osaurus(self, **kw):
        if "root" not in kw:
            kw["root"] = self.osaurus_folder()
        return StandIn("osaurus", model=self.MODEL, **kw)

    def test_the_model_folder_and_health_give_the_draft(self):
        st = self.osaurus(root=self.osaurus_folder(mtp=31, tuning=True), strategy="native_mtp:d2", depth=2)
        code, doc, err = self.run_speed("osaurus", self.MODEL, osaurus=self.net.add(st))
        self.assertEqual(code, 0, err)
        self.assertEqual((doc["draft_head"]["kind"], doc["draft_head"]["count"]), ("mtp", 31))
        self.assertEqual(doc["speculative"]["value"], "on")
        self.assertEqual((doc["speculative"]["strategy"], doc["speculative"]["depth"]), ("native_mtp:d2", 2))
        self.assertIn("/health", doc["speculative"]["source"])
        m = doc["model"]
        self.assertEqual((m["quantization"], m["size_bytes"], m["mtp_tuning_file"]), ("nvfp4 gs16", 3061076048, True))
        self.assertEqual((doc["runner"]["name"], doc["runner"]["version"], doc["runner"]["version_source"]),
                         ("osaurus", "0.0.1-standin", "the app bundle"))
        for b in st.chat_bodies():
            self.assertEqual(b["enable_thinking"], False)
            self.assertNotIn("reasoning_effort", b)
        text = (self.tmp / "run.json").read_text(encoding="utf-8")
        self.assertNotIn(str(self.tmp), text)                         # the models folder's path is never written
        self.assertNotIn("models", json.dumps(doc["model"]))
        self.assertIsNone(B.TIME_OF_DAY.search(text))
        self.assertEqual(doc["runner_settings"]["readable"], False)  # the stand-in's admin route answers 401

    def test_no_mtp_entries_and_a_plain_strategy(self):
        st = self.osaurus(strategy="none")
        code, doc, err = self.run_speed("osaurus", self.MODEL, osaurus=self.net.add(st))
        self.assertEqual(code, 0, err)
        self.assertEqual((doc["draft_head"]["kind"], doc["speculative"]["value"]), ("none", "off"))
        st = self.osaurus(root=self.osaurus_folder(org="org-y"), strategy=None)    # /health names no strategy
        st.models = {"org-y/Model-X-nvfp4"}
        code, doc, err = self.run_speed("osaurus", "org-y/Model-X-nvfp4", osaurus=self.net.add(st),
                                        out=self.tmp / "r2.json")
        self.assertEqual((code, doc["speculative"]["value"], doc["draft_head"]["kind"]), (0, "unknown", "none"), err)

    def test_every_drafting_strategy_is_speculative_with_a_draft(self):
        # only "none" is plain decoding: autoregressive is classic speculative decoding with a separate draft
        # model, and the others draft with a drafter of their own, so none of them may leave the head at "none"
        for i, (strategy, kind) in enumerate((("autoregressive", "other"), ("dspark", "other"), ("uno", "other"),
                                              ("dflash", "other"), ("ddtree", "other"), ("dflash2", "dflash2"),
                                              ("native_mtp:d3", "mtp"))):
            st = self.osaurus(strategy=strategy)                  # the model's folder: no mtp entries, no drafter
            code, doc, err = self.run_speed("osaurus", self.MODEL, osaurus=self.net.add(st),
                                            out=self.tmp / ("s%d.json" % i))
            self.assertEqual(code, 0, (strategy, err))
            self.assertEqual((doc["speculative"]["value"], doc["speculative"]["strategy"]), ("on", strategy))
            self.assertEqual(doc["draft_head"]["kind"], kind, strategy)
            if kind == "other":
                self.assertEqual(doc["draft_head"]["strategy"], strategy)
        # a DFlash 2 drafter takes the place of a head the model's folder shows
        st = self.osaurus(root=self.osaurus_folder(mtp=31), strategy="dflash2")
        code, doc, err = self.run_speed("osaurus", self.MODEL, osaurus=self.net.add(st), out=self.tmp / "s-x.json")
        self.assertEqual((code, doc["draft_head"]["kind"]), (0, "dflash2"), err)
        self.assertTrue(any("in its place" in n for n in doc["notes"]), doc["notes"])

    def test_a_single_weights_file_is_read_by_its_header(self):
        st = self.osaurus(root=self.osaurus_folder(mtp=4, single=True))
        code, doc, err = self.run_speed("osaurus", self.MODEL, osaurus=self.net.add(st))
        self.assertEqual(code, 0, err)
        self.assertEqual((doc["draft_head"]["kind"], doc["draft_head"]["count"]), ("mtp", 4))

    def test_a_drafter_folder_or_strategy(self):
        st = self.osaurus(root=self.osaurus_folder(drafter=True), strategy="dflash2")
        code, doc, err = self.run_speed("osaurus", self.MODEL, osaurus=self.net.add(st))
        self.assertEqual(code, 0, err)
        self.assertEqual((doc["draft_head"]["kind"], doc["speculative"]["value"]), ("dflash2", "on"))
        st = self.osaurus(strategy="dflash2")                    # the drafter set in Osaurus, not in the folder
        code, doc, err = self.run_speed("osaurus", self.MODEL, osaurus=self.net.add(st), out=self.tmp / "r2.json")
        self.assertEqual(code, 0, err)
        self.assertEqual(doc["draft_head"]["kind"], "dflash2")
        self.assertIn("/health", doc["draft_head"]["source"])

    def test_no_folder_is_unknown_unless_declared(self):
        st = self.osaurus(root=str(self.tmp / "nowhere"), strategy=None)
        code, doc, err = self.run_speed("osaurus", self.MODEL, osaurus=self.net.add(st))
        self.assertEqual(code, 0, err)
        self.assertEqual((doc["draft_head"]["kind"], doc["speculative"]["value"]), ("unknown", "unknown"))
        st = self.osaurus(root=None, strategy=None)
        code, doc, err = self.run_speed("osaurus", self.MODEL, osaurus=self.net.add(st), out=self.tmp / "r2.json",
                                        extra=["--prompt-tokens", "64", "--runs", "1", "--draft-head", "none",
                                               "--speculative", "off"])
        self.assertEqual(code, 0, err)
        self.assertEqual((doc["draft_head"]["kind"], doc["draft_head"]["source"]), ("none", "declared (--draft-head)"))
        self.assertEqual((doc["speculative"]["value"], doc["speculative"]["source"]),
                         ("off", "declared (--speculative)"))
        for bad in ("../x", "org/../x", "org/x/y"):
            self.assertEqual(B.osaurus_folder(str(self.tmp), bad)["draft_head"]["kind"], "unknown", bad)

    def test_the_runtime_settings_when_osaurus_shows_them(self):
        st = self.osaurus(settings={"mtp": {"mode": "auto", "dflash2DrafterPath": "/opt/drafters/one"},
                                    "generation": {"streamInterval": 2}, "cache": {"x": 1}})
        code, doc, err = self.run_speed("osaurus", self.MODEL, osaurus=self.net.add(st))
        self.assertEqual(code, 0, err)
        self.assertEqual(doc["runner_settings"], {"readable": True, "mtp_mode": "auto", "drafter_folder_set": True,
                                                  "stream_interval": 2, "ssd_cache": None, "drafter": dict(
                                                      B.drafter_identity(None))})
        self.assertNotIn("/opt/drafters", (self.tmp / "run.json").read_text(encoding="utf-8"))
        self.assertTrue(any("streamInterval 2" in n for n in doc["notes"]))

    def test_a_model_osaurus_passed_on_isnt_measured(self):
        st = self.osaurus(loaded_name="some-other-model")
        code, doc, err = self.run_speed("osaurus", self.MODEL, osaurus=self.net.add(st))
        self.assertEqual(code, 1)
        self.assertIn("didn't run the model itself", err)
        self.assertIsNone(doc)
        st = self.osaurus(loaded_name="model-x-nvfp4")           # the repo's name alone is the model
        code, doc, err = self.run_speed("osaurus", self.MODEL, osaurus=self.net.add(st), out=self.tmp / "r2.json")
        self.assertEqual(code, 0, err)

    def test_an_access_key_from_the_environment_only_to_osaurus(self):
        st = self.osaurus(key="sk-standin-key-123", settings={"mtp": {"mode": "off"}})
        other = StandIn("ollama")
        code, doc, err = self.run_speed("osaurus", self.MODEL, osaurus=self.net.add(st), ollama=self.net.add(other))
        self.assertEqual(code, 1)
        self.assertIn("OSAURUS_API_KEY", err)
        os.environ["OSAURUS_API_KEY"] = "sk-standin-key-123"
        self.addCleanup(os.environ.pop, "OSAURUS_API_KEY", None)
        st.requests, other.requests = [], []
        code, doc, err = self.run_speed("osaurus", self.MODEL, osaurus=self.net.add(st), ollama=self.net.add(other),
                                        out=self.tmp / "r2.json")
        self.assertEqual(code, 0, err)
        self.assertEqual(doc["runner_settings"]["mtp_mode"], "off")
        sent = [h.get("Authorization") for m, p, h, b in st.requests if p in ("/v1/chat/completions",
                                                                                "/admin/runtime-settings")]
        self.assertTrue(sent and all(x == "Bearer sk-standin-key-123" for x in sent), sent)
        self.assertEqual([h.get("Authorization") for m, p, h, b in other.requests if h.get("Authorization")], [])
        self.assertNotIn("sk-standin-key-123", (self.tmp / "r2.json").read_text(encoding="utf-8"))
        self.assertTrue(any(p == "/admin/runtime-settings" for m, p in st.paths()))

    def test_the_model_id_is_org_and_repo(self):
        st = self.osaurus()
        for model in ("Model-X-nvfp4", "a/b/c", "/x", "x/"):
            code, doc, err = self.run_speed("osaurus", model, osaurus=self.net.add(st))
            self.assertEqual(code, 2, model)
        self.assertEqual(st.requests, [])

    def test_a_busy_osaurus_is_noted(self):
        st = self.osaurus(busy=1)
        code, doc, err = self.run_speed("osaurus", self.MODEL, osaurus=self.net.add(st))
        self.assertEqual(code, 0, err)
        self.assertEqual(doc["runner_busy_at_start"]["chat_active"], 1)
        self.assertIn("busy", err)


@needs_script
class TestOtherRunner(Case):
    def test_another_runner_needs_its_address_and_the_speculative_setting(self):
        st = StandIn("plain")
        base = self.net.add(st)
        for extra in (["--speculative", "off"], ["--base", base]):
            code, _o, err = main_of(["run", "--runner", "other", "--model", "m", "--out", str(self.tmp / "o.json"),
                                     "--ollama-base", self.net.closed(), "--osaurus-base", self.net.closed()] + extra)
            self.assertEqual(code, 2, err)
        code, _o, err = main_of(["run", "--runner", "ollama", "--model", "m", "--runner-name", "x",
                                 "--out", str(self.tmp / "o.json")])
        self.assertEqual(code, 2)
        self.assertEqual(st.requests, [])

    def test_a_run_of_another_runner(self):
        st = StandIn("plain")
        code, doc, err = self.run_speed("other", "tiny-model:1b", base=self.net.add(st), extra=[
            "--prompt-tokens", "64", "--runs", "1", "--speculative", "off", "--draft-head", "none",
            "--runner-name", "lmtest", "--runner-version", "1.2.3", "--thinking-off", "chat_template_kwargs"])
        self.assertEqual(code, 0, err)
        self.assertEqual(doc["runner"], {"name": "lmtest", "version": "1.2.3", "version_source": "declared"})
        self.assertEqual((doc["speculative"]["value"], doc["speculative"]["source"]),
                         ("off", "declared (--speculative)"))
        self.assertEqual(doc["draft_head"]["kind"], "none")
        for b in st.chat_bodies():
            self.assertEqual(b["chat_template_kwargs"], {"enable_thinking": False})
        self.assertEqual(sorted(doc["other_runners"]), ["ollama", "osaurus"])
        self.assertEqual(doc["other_runners"]["ollama"], {"answered": False, "unloaded": 0})

    def test_thinking_off_none_sends_no_field(self):
        st = StandIn("plain")
        code, doc, err = self.run_speed("other", "tiny-model:1b", base=self.net.add(st), extra=[
            "--prompt-tokens", "64", "--runs", "1", "--speculative", "unknown"])
        self.assertEqual(code, 0, err)
        for b in st.chat_bodies():
            for k in ("reasoning_effort", "enable_thinking", "chat_template_kwargs"):
                self.assertNotIn(k, b)
        self.assertEqual(doc["request"]["thinking_off"], "none")
        self.assertEqual(doc["draft_head"]["kind"], "unknown")

# ------------------------------------------------------------------ the other runner's model


@needs_script
class TestLoadedElsewhere(Case):
    def test_a_model_loaded_in_osaurus_stops_an_ollama_run(self):
        osa, oll = StandIn("osaurus", loaded=["org/big-model"]), StandIn("ollama")
        code, doc, err = self.run_speed("ollama", "tiny-model:1b", ollama=self.net.add(oll), osaurus=self.net.add(osa))
        self.assertEqual(code, 3)
        self.assertIn("Osaurus has org/big-model loaded", err)
        self.assertIn("after the idle time in Osaurus's server settings", err)
        self.assertEqual(oll.requests, [])                        # nothing reached the runner under test
        self.assertEqual(osa.paths(), [("GET", "/health")])
        self.assertIsNone(doc)

    def test_a_model_loaded_in_ollama_stops_an_osaurus_run_with_the_command(self):
        oll = StandIn("ollama", ps=["big:27b"])
        osa = StandIn("osaurus", model="org/m", root=None)
        code, doc, err = self.run_speed("osaurus", "org/m", ollama=self.net.add(oll), osaurus=self.net.add(osa))
        self.assertEqual(code, 3)
        self.assertIn("ollama stop big:27b", err)
        self.assertIn("--unload-other", err)
        self.assertEqual(osa.requests, [])
        self.assertEqual(oll.paths("POST"), [])                   # nothing unloaded without the flag

    def test_unload_other_unloads_the_other_ollama_only(self):
        oll = StandIn("ollama", ps=["big:27b", "small:4b"])
        osa = StandIn("osaurus", model="org/m", root=None)
        code, doc, err = self.run_speed("osaurus", "org/m", ollama=self.net.add(oll), osaurus=self.net.add(osa),
                                        extra=["--prompt-tokens", "64", "--runs", "1", "--unload-other"])
        self.assertEqual(code, 0, err)
        sent = [b for m, p, h, b in oll.requests if p == "/api/generate"]
        self.assertEqual(sent, [{"model": "big:27b", "keep_alive": 0}, {"model": "small:4b", "keep_alive": 0}])
        self.assertEqual(oll.chat_bodies(), [])
        self.assertEqual(doc["other_runners"]["ollama"], {"answered": True, "unloaded": 2})
        self.assertNotIn("/api/generate", [p for m, p in osa.paths()])

    def test_the_ollama_under_test_is_never_unloaded(self):
        oll = StandIn("ollama", ps=["other:7b"])
        code, doc, err = self.run_speed("ollama", "tiny-model:1b", ollama=self.net.add(oll),
                                        extra=["--prompt-tokens", "64", "--runs", "1", "--unload-other"])
        self.assertEqual(code, 3)
        self.assertIn("ollama stop other:7b", err)
        self.assertEqual(oll.paths("POST"), [])
        oll = StandIn("ollama", ps=["tiny-model:1b"])               # the model under test itself, warm: fine
        code, doc, err = self.run_speed("ollama", "tiny-model:1b", ollama=self.net.add(oll), out=self.tmp / "r2.json")
        self.assertEqual(code, 0, err)

    def test_osaurus_cant_be_unloaded_even_with_the_flag(self):
        osa, oll = StandIn("osaurus", loaded=["org/big-model"]), StandIn("ollama")
        code, doc, err = self.run_speed("ollama", "tiny-model:1b", ollama=self.net.add(oll), osaurus=self.net.add(osa),
                                        extra=["--prompt-tokens", "64", "--runs", "1", "--unload-other"])
        self.assertEqual(code, 3)
        self.assertIn("can't do it", err)
        self.assertEqual(osa.paths(), [("GET", "/health")])

    def test_an_unload_that_doesnt_take_fails(self):
        oll = StandIn("ollama", ps=["big:27b"], unloads=False)
        osa = StandIn("osaurus", model="org/m", root=None)
        code, doc, err = self.run_speed("osaurus", "org/m", ollama=self.net.add(oll), osaurus=self.net.add(osa),
                                        extra=["--prompt-tokens", "64", "--runs", "1", "--unload-other"])
        self.assertEqual(code, 1)
        self.assertIn("still has 1 model(s) loaded", err)
        self.assertEqual(osa.chat_bodies(), [])

    def test_another_runner_that_isnt_there_or_isnt_it(self):
        osa = StandIn("plain")                                     # something else on Osaurus's port: /health 404
        oll = StandIn("ollama")
        code, doc, err = self.run_speed("ollama", "tiny-model:1b", ollama=self.net.add(oll), osaurus=self.net.add(osa))
        self.assertEqual(code, 0, err)
        self.assertEqual(doc["other_runners"], {"osaurus": {"answered": False, "unloaded": 0}})

# ------------------------------------------------------------------ the out file and what the run is given


@needs_script
class TestRefusals(Case):
    def test_the_out_file(self):
        st = StandIn("ollama")
        base = self.net.add(st)
        there = self.tmp / "there.json"
        there.write_text("mine", encoding="utf-8")
        (self.tmp / "folder").mkdir()
        os.symlink(str(self.tmp / "nowhere"), str(self.tmp / "dangling.json"))
        for out, want in ((there, 3), (self.tmp / "folder", 3), (self.tmp / "dangling.json", 3),
                          (self.tmp / "missing" / "run.json", 2)):
            code, doc, err = self.run_speed("ollama", "tiny-model:1b", ollama=base, out=out)
            self.assertEqual(code, want, (out, err))
        self.assertEqual(there.read_text(encoding="utf-8"), "mine")
        self.assertEqual(st.requests, [])
        with self.assertRaises(B.Refused):
            B.write_new(str(there), "x")
        self.assertEqual(there.read_text(encoding="utf-8"), "mine")

    def test_private_text_given_is_refused_before_anything_is_sent(self):
        st = StandIn("plain")
        base = self.net.add(st)
        for i, extra in enumerate((["--model", "m" + USERS + "someone"], ["--model", "for standinacct"],
                                   ["--model", "m", "--runner-version", "built 09:41:30"],
                                   ["--model", "m", "--runner-name", "bench-host-77"],
                                   ["--model", "m", "--runner-name", "x " + B.account_home()])):
            out = self.tmp / ("p%d.json" % i)
            code, _o, err = main_of(["run", "--runner", "other", "--base", base, "--speculative", "off",
                                     "--out", str(out), "--ollama-base", self.net.closed(),
                                     "--osaurus-base", self.net.closed()] + extra)
            self.assertEqual(code, 3, (i, err))
            self.assertIn("nothing was sent", err)
            self.assertNotIn("standinacct", err)
            self.assertFalse(out.exists())
        self.assertEqual(st.requests, [])

    def test_a_path_anywhere_in_what_is_given_is_refused(self):
        # a model folder's path names a disk or a folder, which can be personal, wherever it is
        st = StandIn("plain")
        base = self.net.add(st)
        for i, extra in enumerate((["--model", "/Volumes/Stand Disk/models/qwen.gguf"], ["--model", "~/models/q"],
                                   ["--model", "models/sub/qwen.gguf"], ["--model", "./qwen.gguf"],
                                   ["--model", "../qwen"], ["--model", "C:" + chr(92) + "models"],
                                   ["--model", "/opt/models/qwen"], ["--model", "m", "--runner-name", "/opt/lm"],
                                   ["--model", "m", "--runner-name", "lm/dev"],
                                   ["--model", "m", "--runner-version", "1.2/beta"],
                                   ["--model", "m", "--runner-version", "~1.2"])):
            out = self.tmp / ("q%d.json" % i)
            code, _o, err = main_of(["run", "--runner", "other", "--base", base, "--speculative", "off",
                                     "--out", str(out), "--ollama-base", self.net.closed(),
                                     "--osaurus-base", self.net.closed()] + extra)
            self.assertEqual(code, 3, (i, err))
            self.assertIn("a path", err)
            self.assertIn("nothing was sent", err)
            self.assertNotIn("Stand Disk", err)
            self.assertFalse(out.exists())
        self.assertEqual(st.requests, [])
        # what isn't a path: an Ollama tag, a namespaced tag, Hugging Face's org/repo and Ollama's hf.co form
        for model in ("qwen3.5:4b-nvfp4", "someone/model:7b", "mlx-community/Qwen3.5-4B-nvfp4",
                      "hf.co/org-x/Model-X-GGUF:Q4_K_M"):
            st = StandIn("plain", model=model)
            code, doc, err = self.run_speed("other", model, base=self.net.add(st), out=self.tmp / "ok.json",
                                            extra=["--prompt-tokens", "64", "--runs", "1", "--speculative", "off"])
            self.assertEqual(code, 0, (model, err))
            os.remove(str(self.tmp / "ok.json"))

    def test_a_run_file_that_would_hold_a_name_isnt_written(self):
        st = StandIn("ollama")
        self.mac["chip"] = "Apple M0 by Standinacct"
        code, doc, err = self.run_speed("ollama", "tiny-model:1b", ollama=self.net.add(st))
        self.assertEqual(code, 3)
        self.assertIn("would hold a name", err)
        self.assertIsNone(doc)

    def test_usage_errors(self):
        out = str(self.tmp / "u.json")
        for extra in (["--prompt-tokens", "abc"], ["--prompt-tokens", "8"], ["--prompt-tokens", "64,64"],
                      ["--prompt-tokens", "999999"], ["--runs", "0"], ["--runs", "51"], ["--max-tokens", "1"],
                      ["--max-tokens", "5000"], ["--thinking-off", "maybe"], ["--speculative", "yes"]):
            code, _o, err = main_of(["run", "--runner", "ollama", "--model", "m", "--out", out] + extra)
            self.assertEqual(code, 2, extra)
        self.assertEqual(main_of([])[0], 2)

# ------------------------------------------------------------------ the pair


def setp(doc, path, value):
    keys = path.split(".")
    d = doc
    for k in keys[:-1]:
        d = d[int(k)] if isinstance(d, list) else d[k]
    if isinstance(d, list):
        d[int(keys[-1])] = value
    else:
        d[keys[-1]] = value


def run_doc(runner="ollama", model="qwen3.5:4b-nvfp4", decode=(50.0, 40.0), prefill=(1000.0, 900.0),
            ttft=(500.0, 4000.0), cached=(100.0, 120.0), sizes=(1024, 8192), runs=3, **over):
    """A run file as `run` writes one, with these medians: each answer a delta a token, the uncached one 128 tokens
    and the repeat 32, so decode by two answers and from the first delta to the last both come to `decode`."""
    results = []
    for i, size in enumerate(sizes):
        def stat(v):
            return {"median": v, "samples": [v] * runs}
        results.append({"target_prompt_tokens": size, "actual_prompt_tokens": [size - 10] * runs,
                        "uncached": {"ttft_ms": stat(ttft[i]), "decode_tps": stat(decode[i]),
                                     "prefill_tps": stat(prefill[i])},
                        "cached_ttft_ms": stat(cached[i]), "decode_diff_tps": stat(decode[i]),
                        "span_ms": {"uncached": [127000.0 / decode[i]] * runs, "cached": [31000.0 / decode[i]] * runs},
                        "completion_tokens": {"uncached": [128] * runs, "cached": [32] * runs},
                        "cached_tokens": {"uncached": [0] * runs, "cached": [size - 11] * runs},
                        "deltas": {"uncached": [128] * runs, "cached": [32] * runs},
                        "content_deltas": 160 * runs, "reasoning_deltas": 0, "reasoning_tokens": None,
                        "short_answers": 0, "runs_done": runs, "runs_failed": 0})
    doc = {"contract": "hayfind-bench-runner-speed", "version": 1, "date": "2026-11-30",
           "machine": dict(MAC, thermal_state_end="nominal"),
           "runner": {"name": runner, "version": "1.0", "version_source": "api"},
           "model": {"id": model, "quantization": "nvfp4", "size_bytes": 3061076048,
                     "source": "Ollama's /api/show and /api/tags"},
           "draft_head": {"kind": "none", "count": 0, "source": "no mtp or draft tensors in Ollama's /api/show"},
           "speculative": {"value": "off", "source": "the draft head: Ollama uses any draft a model ships, on every "
                           "request, with no setting", "strategy": None, "depth": None, "declared": None},
           "runner_settings": None, "other_runners": {},
           "request": {"endpoint": "/v1/chat/completions", "thinking_off": "reasoning_effort"},
           "settings": {"prompt_tokens": list(sizes), "prompt_tokens_from": "--prompt-tokens", "runs": runs,
                        "max_tokens": 128, "prompt": "story", "repeat_max_tokens": 32},
           "warmup_seconds": 1.0, "prompt_sizing": {"calibrated": True, "chars": [2047, 8189], "tokens": [430, 1625]},
           "draft_warmup": {"drafting": False, "requests": 0, "decode_tps": [], "settled": None},
           "thinking": {"seen": False, "reasoning_deltas": 0, "reasoning_tokens": None},
           "results": results, "notes": []}
    for k, v in over.items():
        setp(doc, k.replace("__", "."), v)
    return doc


def old_file(doc, short=0):
    """`doc` as a run file from before the two answers: no decode by two answers, spans or deltas per answer, the
    repeat as long as the first, and the prompt one short sentence; `short` deltas fewer than tokens an answer."""
    d = copy.deepcopy(doc)
    for k in ("prompt", "repeat_max_tokens"):
        d["settings"].pop(k, None)
    for k in ("prompt_sizing", "draft_warmup"):
        d.pop(k, None)
    for r in d["results"]:
        for k in ("decode_diff_tps", "span_ms", "deltas"):
            r.pop(k, None)
        n = len(r["completion_tokens"]["uncached"])
        r["completion_tokens"]["cached"] = list(r["completion_tokens"]["uncached"])
        r["content_deltas"] = sum(r["completion_tokens"]["uncached"]) * 2 - short * 2 * n
    return d


OSA_MODEL = "mlx-community/Qwen3.5-4B-nvfp4"


class CombineCase(Case):
    """Run files written to the temp folder, and combine on them with a stand-in account home."""

    def setUp(self):
        super().setUp()
        self.home = str(self.tmp / "acct")
        os.makedirs(self.home)
        self.n = 0

    def put(self, doc):
        self.n += 1
        p = self.tmp / ("run-%d.json" % self.n)
        p.write_text(json.dumps(doc, indent=1), encoding="utf-8")
        return str(p)

    def pair(self, a=None, b=None, same=None, refuse=(), names=()):
        a = a if a is not None else run_doc()
        b = b if b is not None else run_doc("osaurus", OSA_MODEL)
        paths = [self.put(a), self.put(b)]
        out = self.last_pair = self.tmp / ("pair-%d.json" % self.n)
        doc = B.combine(paths, str(out), same=same, refuse=refuse, home=self.home, names=list(names))
        self.assertEqual(json.loads(out.read_text(encoding="utf-8")), doc)
        return doc

    def failed(self, doc):
        return [c["check"] for c in doc["checks"] if not c["held"]]


@needs_script
class TestCombine(CombineCase):
    def test_a_fair_pair(self):
        doc = self.pair()
        self.assertEqual([c["check"] for c in doc["checks"]], list(B.CHECKS))
        self.assertEqual(self.failed(doc), [])
        self.assertEqual((doc["verdict"], doc["comparable"], doc["tolerance"]),
                         ("comparable", {"decode": True, "prefill": True}, 0.9))
        self.assertEqual((doc["contract"], doc["version"]), ("hayfind-bench-runner-speed-pair", 1))
        self.assertEqual((doc["first"]["runner"]["name"], doc["second"]["runner"]["name"]), ("ollama", "osaurus"))
        held = {c["check"]: c["detail"] for c in doc["checks"]}
        self.assertIn("a matched pair, qwen3.5-4b-nvfp4", held["same_weights"])

    def test_each_check_fails_alone_and_the_pair_is_still_written(self):
        cases = {
            "same_mac": [{"machine__chip": "Apple M9"}, {"machine__memory_gb": 64}, {"machine__model": "Mac99,9"},
                         {"machine__chip": None}],
            "same_settings": [{"settings__max_tokens": 256}],
            "on_power": [{"machine__power_source": "battery"}, {"machine__low_power_mode": True},
                         {"machine__low_power_mode": None}, {"machine__power_source": "unknown"}],
            "thinking_off": [{"thinking__seen": True}, {"thinking": {}}],
            "same_weights": [{"model__id": "mlx-community/qwen3.8-27b-nvfp4"}, {"model__id": "org/unknown-model"}],
            "same_draft_head": [{"draft_head__kind": "mtp"}, {"draft_head__kind": "unknown"}],
            "same_speculative": [{"speculative__value": "on"}, {"speculative__value": "unknown"}],
            "complete": [{"results__0__runs_done": 2}],
            # judged from the first delta to the last (no decode by two answers there): settings that group, or
            # 480 tokens in 192 deltas
            "every_delta": [{"runner_settings": {"readable": True, "mtp_mode": None, "drafter_folder_set": None,
                                                 "stream_interval": 2}, "results__0__decode_diff_tps": None},
                            {"results__0__content_deltas": 3 * 64, "results__0__deltas": None,
                             "results__0__decode_diff_tps": None}],
            "same_prompt_tokens": [{"results__1__actual_prompt_tokens": [1000] * 3}],   # 8192 cut to 1000
            "runner_idle": [{"runner_busy_at_start": {"chat_active": 2, "http_inflight": 1, "inflight": 0,
                                                      "distillation": True}},
                            {"runner_busy_at_start": {"chat_active": 0, "http_inflight": 0, "inflight": 0,
                                                      "distillation": True}}],
            "cool": [{"machine__thermal_state": "serious"}, {"machine__thermal_state_end": "critical"}],
            "long_answers": [{"results__0__completion_tokens__uncached": [20, 20, 128]},     # of --max-tokens 128
                             {"results__1__completion_tokens__uncached": [63, 63, 63]}],
        }
        self.assertEqual(sorted(cases), sorted(B.CHECKS))
        for check, variants in cases.items():
            for over in variants:
                doc = self.pair(b=run_doc("osaurus", OSA_MODEL, **over))
                self.assertEqual(self.failed(doc), [check], over)
                self.assertEqual(doc["verdict"], "not comparable", over)
                decode_only = check in ("same_draft_head", "same_speculative", "every_delta", "long_answers")
                self.assertEqual(doc["comparable"], {"decode": False, "prefill": decode_only}, over)
        # the command line: written, and exit 1
        out = self.tmp / "cli.json"
        code, _o, err = main_of(["combine", "--out", str(out), self.put(run_doc()),
                                 self.put(run_doc("osaurus", OSA_MODEL, machine__power_source="battery"))])
        self.assertEqual(code, 1, err)
        self.assertIn("not comparable (failed: on_power)", err)
        self.assertTrue(out.exists())

    def test_the_ways_weights_count_as_the_same(self):
        same = self.pair(b=run_doc())                              # the same id on the same runner
        self.assertIn("same model id on the same runner", same["checks"][4]["detail"])
        dig = self.pair(a=run_doc(model="x:1", model__digest="abcdef012345"),
                        b=run_doc(model="y:1", model__digest="abcdef012345"))
        self.assertIn("digest", dig["checks"][4]["detail"])
        b = run_doc("osaurus", "org/unknown-model")
        self.assertEqual(self.failed(self.pair(b=b, same="yes")), [])
        self.assertIn("declared the same", self.pair(b=b, same="yes")["checks"][4]["detail"])
        self.assertEqual(self.failed(self.pair(b=b, same="no")), ["same_weights"])
        self.assertIn("give --same-weights", self.pair(b=b)["checks"][4]["detail"])
        other_pair = run_doc("osaurus", "mlx-community/qwen3.8-27b-nvfp4")
        self.assertEqual(self.failed(self.pair(b=other_pair)), ["same_weights"])   # the table knows them apart
        with self.assertRaises(B.Usage):                    # and a yes against it is refused, not overridden
            self.pair(b=other_pair, same="yes")
        for oll, osa in (("qwen3.8:27b-mlx", "mlx-community/Qwen3.8-27B-nvfp4"),
                         ("QWEN3.8:27B-NVFP4", "mlx-community/qwen3.8-27b-nvfp4"),
                         ("qwen3.8:27b-mxfp8", "OsaurusAI/Qwen3.8-27B-MXFP8"),
                         ("qwen3.8:27b-dflash2-nvfp4", "mlx-community/Qwen3.8-27B-nvfp4"),
                         ("qwen3.5:4b-mlx", "mlx-community/Qwen3.5-4B-nvfp4")):
            doc = self.pair(a=run_doc(model=oll), b=run_doc("osaurus", osa))
            self.assertEqual(self.failed(doc), [], (oll, osa))
        bare = self.pair(a=run_doc(model="qwen3.5:4b"), b=run_doc("osaurus", OSA_MODEL))
        self.assertEqual(self.failed(bare), ["same_weights"])     # the bare tag can be another build

    def test_a_draft_mismatch_leaves_prefill_judged(self):
        b = run_doc("osaurus", OSA_MODEL, prefill=(800.0, 700.0), draft_head__kind="mtp", speculative__value="on")
        doc = self.pair(b=b)
        self.assertEqual(self.failed(doc), ["same_draft_head", "same_speculative"])
        rows = doc["results"]["by_size"]
        self.assertEqual([r["prefill"]["verdict"] for r in rows], ["slower", "slower"])
        self.assertEqual([r["decode"]["verdict"] for r in rows], ["not comparable"] * 2)
        self.assertEqual(doc["results"]["overall"]["prefill"]["verdict"], "slower")
        self.assertEqual(doc["results"]["overall"]["decode"]["verdict"], "not comparable")
        self.assertEqual(doc["results"]["overall"]["decode"]["not_comparable_because"],
                         ["same_draft_head", "same_speculative"])
        self.assertEqual(doc["verdict"], "not comparable")

    def test_the_verdict_at_and_around_the_tolerance(self):
        self.assertEqual(B.ABOUT_AS_FAST, 0.90)
        for ratio, want in ((0.9, "about as fast"), (0.9000001, "about as fast"), (0.9001, "about as fast"),
                            (0.8999, "slower"), (0.899999, "slower"), (0.5, "slower"), (1.0, "about as fast"),
                            (1 / 0.9, "about as fast"), (1.1111, "about as fast"), (1.1112, "faster"),
                            (3.0, "faster"), (0, None), (None, None), (-1.0, None)):
            self.assertEqual(B.judge(ratio), want, ratio)
        # from the medians of a pair: the second over the first, decode and prefill apart
        for second, want in ((90.0, "about as fast"), (89.9, "slower"), (90.1, "about as fast"),
                             (111.11, "about as fast"), (111.12, "faster"), (100.0, "about as fast")):
            doc = self.pair(a=run_doc(decode=(100.0, 100.0), prefill=(100.0, 100.0)),
                            b=run_doc("osaurus", OSA_MODEL, decode=(second, second), prefill=(100.0, 100.0)))
            for r in doc["results"]["by_size"]:
                self.assertEqual((r["decode"]["verdict"], r["prefill"]["verdict"]), (want, "about as fast"), second)
                self.assertEqual(r["decode"]["ratio"], round(second / 100.0, 3))
            self.assertEqual(doc["results"]["overall"]["decode"]["verdict"], want, second)

    def test_every_verdict_reads_the_one_constant(self):
        tree = ast.parse(SCRIPT.read_text(encoding="utf-8"))
        sets = [n for n in ast.walk(tree) if isinstance(n, ast.Assign)
                and any(isinstance(t, ast.Name) and t.id == "ABOUT_AS_FAST" for t in n.targets)]
        self.assertEqual(len(sets), 1)
        self.assertEqual(SCRIPT.read_text(encoding="utf-8").count("0.90"), 2)   # the constant and its docstring
        self.patch("ABOUT_AS_FAST", 0.8)
        self.assertEqual(B.judge(0.85), "about as fast")
        doc = self.pair(a=run_doc(decode=(100.0, 100.0)), b=run_doc("osaurus", OSA_MODEL, decode=(85.0, 85.0)))
        self.assertEqual((doc["tolerance"], doc["results"]["overall"]["decode"]["verdict"]), (0.8, "about as fast"))

    def test_overall_is_the_median_of_the_sizes_ratios(self):
        doc = self.pair(a=run_doc(decode=(100.0, 100.0, 100.0), prefill=(1.0, 1.0, 1.0), ttft=(1, 1, 1),
                                  cached=(1, 1, 1), sizes=(64, 128, 256)),
                        b=run_doc("osaurus", OSA_MODEL, decode=(50.0, 100.0, 200.0), prefill=(1.0, 1.0, 1.0),
                                  ttft=(1, 1, 1), cached=(1, 1, 1), sizes=(64, 128, 256)))
        self.assertEqual([r["decode"]["verdict"] for r in doc["results"]["by_size"]],
                         ["slower", "about as fast", "faster"])
        self.assertEqual((doc["results"]["overall"]["decode"]["ratio"], doc["results"]["overall"]["decode"]["sizes"],
                          doc["results"]["overall"]["decode"]["verdict"]), (1.0, 3, "about as fast"))
        doc = self.pair(a=run_doc(decode=(100.0, 100.0)), b=run_doc("osaurus", OSA_MODEL, decode=(80.0, 95.0)))
        self.assertEqual((doc["results"]["overall"]["decode"]["ratio"],
                          doc["results"]["overall"]["decode"]["verdict"]), (0.875, "slower"))

    def test_first_token_and_the_cached_prompt_are_reported_not_judged(self):
        doc = self.pair(b=run_doc("osaurus", OSA_MODEL, ttft=(5000.0, 9000.0), cached=(900.0, 900.0)))
        r = doc["results"]["by_size"][0]
        self.assertEqual(r["ttft_ms"], {"first": 500.0, "second": 5000.0, "ratio": 10.0,
                                        "verdict": "reported, not judged"})
        self.assertEqual(r["cached_ttft_ms"]["verdict"], "reported, not judged")
        self.assertEqual(self.failed(doc), [])

    def check(self, doc, name):
        return [c for c in doc["checks"] if c["check"] == name][0]

    def test_every_delta_reads_the_counts_whatever_the_settings_say(self):
        # a run file from before the two answers is judged from the first delta to the last, so its delta counts
        # decide, also where Osaurus's settings say it sends every delta (Osaurus 1.0.16 did, and held its first
        # delta back), where both runs draft, and on Ollama
        unread = {"readable": False, "mtp_mode": None, "drafter_folder_set": None, "stream_interval": None}
        every = {"readable": True, "mtp_mode": "off", "drafter_folder_set": False, "stream_interval": 1}
        both_on = {"draft_head__kind": "mtp", "speculative__value": "on"}
        for i, (a_doc, b_doc, held, words) in enumerate((
                (old_file(run_doc()), old_file(run_doc("osaurus", OSA_MODEL, runner_settings=dict(unread))), True,
                 "a delta a token"),
                (old_file(run_doc()), old_file(run_doc("osaurus", OSA_MODEL, runner_settings=dict(every)), short=7),
                 False, "the second run at 1024 tokens: 121 deltas for 128 tokens an answer"),
                (old_file(run_doc(**both_on)), old_file(run_doc("osaurus", OSA_MODEL, runner_settings=dict(unread),
                                                                **both_on), short=2), False, "grouped or held back"),
                (old_file(run_doc(**both_on), short=3), old_file(run_doc("osaurus", OSA_MODEL, **both_on)), False,
                 "the first run at 1024 tokens"),
                (old_file(run_doc(), short=1), old_file(run_doc("osaurus", OSA_MODEL), short=1), True,
                 "a delta a token"),                                    # one token an answer may carry no text
                (run_doc(), run_doc("osaurus", OSA_MODEL, runner_settings=dict(every, stream_interval=4)), True,
                 "decode by two answers at every size"))):                # two answers: no stream can move them
            doc = self.pair(a=a_doc, b=b_doc)
            c = self.check(doc, "every_delta")
            self.assertEqual(c["held"], held, (i, c))
            self.assertIn(words, c["detail"], i)
            self.assertEqual(c["affects"], ["decode"], i)
            self.assertEqual(doc["comparable"]["prefill"], True, i)               # prefill kept, decode marked
            self.assertEqual(doc["comparable"]["decode"], held, i)
            want = B.FIRST_TO_LAST if i < 5 else B.BY_TWO_ANSWERS
            self.assertEqual({r["decode_by"] for r in doc["results"]["by_size"]}, {want}, i)
        # settings that group still fail a size judged from the first delta to the last
        doc = self.pair(a=old_file(run_doc()), b=old_file(run_doc("osaurus", OSA_MODEL,
                                                                  runner_settings=dict(every, stream_interval=2))))
        self.assertIn("generation.streamInterval 2", self.check(doc, "every_delta")["detail"])
        self.assertEqual(self.failed(doc), ["every_delta"])

    def test_a_run_file_with_the_older_prompt_fails_same_settings(self):
        # a review's case: the same sizes, runs and --max-tokens, but one file from before the story prompt (it
        # asked for one short sentence, and names no prompt): check 2 fails on the prompt, both ways round
        for a, b in ((old_file(run_doc()), run_doc("osaurus", OSA_MODEL)),
                     (run_doc(), old_file(run_doc("osaurus", OSA_MODEL)))):
            doc = self.pair(a=a, b=b)
            self.assertEqual(self.failed(doc), ["same_settings"])
            self.assertEqual(self.check(doc, "same_settings")["detail"], "these differ: prompt")

    def test_an_answer_whose_deltas_arent_known_fails_every_delta(self):
        # a review's case: a file from before the two answers whose delta counts are gone can't show that its
        # stream sent a delta a token, so a size judged from its first delta to its last fails check 9, and says so
        b = old_file(run_doc("osaurus", OSA_MODEL))
        b["results"][0]["content_deltas"] = None
        doc = self.pair(a=old_file(run_doc()), b=b)
        self.assertEqual(self.failed(doc), ["every_delta"])
        self.assertIn("the second run at 1024 tokens: its answers' deltas aren't known, so its stream can't be shown "
                      "to have sent a delta a token", self.check(doc, "every_delta")["detail"])
        self.assertEqual(doc["comparable"], {"decode": False, "prefill": True})

    def test_thinking_text_is_named_where_a_stream_sent_fewer_deltas_than_tokens(self):
        # a review's case: the rerun's thinking-on Ollama runs, judged from the first delta to the last, sent 109
        # deltas for 128 tokens, since a runner sends no delta for the tokens that open and close its thinking.
        # Check 9 still fails, as it can't tell those from a held-back start, but it names thinking as a cause, and
        # so does the prefill warning
        a = old_file(run_doc(), short=19)
        for r in a["results"]:
            r["reasoning_deltas"], r["content_deltas"] = 300, r["content_deltas"] - 300
        a["thinking"] = {"seen": True, "reasoning_deltas": 600, "reasoning_tokens": None}
        doc = self.pair(a=a, b=old_file(run_doc("osaurus", OSA_MODEL)))
        self.assertEqual(self.failed(doc), ["thinking_off", "every_delta"])
        detail = self.check(doc, "every_delta")["detail"]
        self.assertIn("the first run at 1024 tokens: 109 deltas for 128 tokens an answer, thinking text among them",
                      detail)
        self.assertIn("a runner sends no delta for the tokens that open and close its thinking", detail)
        flags = [w for w in doc["warnings"] if "could be up to" in w]
        self.assertEqual(len(flags), 1, doc["warnings"])                  # at 8192 the bound is under 5%
        self.assertIn("at 1024 tokens the first run sent 109 deltas for 128 tokens an answer, thinking text among "
                      "them, so its first delta may have come some tokens in", flags[0])

    def test_what_can_skew_a_pair_but_doesnt_fail_it_is_a_warning(self):
        doc = self.pair()
        self.assertEqual(doc["warnings"], [])
        for over, words in (({"machine__pmset_powermode": 2}, "powermode"),
                            ({"machine__thermal_state_end": "unknown"}, "thermal state"),
                            ({"results__0__short_answers": 3}, "3 of 6 answers")):     # half: long_answers holds
            doc = self.pair(b=run_doc("osaurus", OSA_MODEL, **over))
            self.assertEqual(self.failed(doc), [], over)
            self.assertEqual(doc["verdict"], "comparable", over)
            self.assertEqual(len(doc["warnings"]), 1, (over, doc["warnings"]))
            self.assertIn(words, doc["warnings"][0], over)
        self.assertIn("pmset", B.table(self.pair(b=run_doc("osaurus", OSA_MODEL, machine__pmset_powermode=2))))

    def test_a_date_with_more_than_the_day_is_refused(self):
        for date, kind in (("2026-11-30T14Z", "a time of day"), ("2026-11-30T14", "a time of day"),
                           ("2026-11-30 14h", "a date"), ("30/11/2026", "a date"), ("2026-11-30Z", "a date"),
                           (20261130, "a date"), (None, "a date")):
            self.refused(run_doc("osaurus", OSA_MODEL, date=date), kind=kind)

    def test_more_forms_of_private_text_are_refused(self):
        for planted, kind in (("2:05 PM", "a time of day"), ("2:05pm", "a time of day"), ("11 a.m.", "a time of day"),
                              ("14h05", "a time of day"), ("20261130T140512Z", "a time of day"),
                              ("2026-11-30T14", "a time of day"), ("+05:30", "a time zone"),
                              ("UTC-05:00", "a time zone"), ("Europe/Oslo", "a time zone"),
                              ("America/Argentina/Buenos_Aires", "a time zone"),
                              ("someone@example.com", "an email address"), ("192.168.1.20", "a network address"),
                              ("10.0.0.7", "a network address"), ("198.51.100.23", "a network address"),
                              ("8.8.4.4", "a network address"), ("fe80::1c2b:3d4e", "a network address")):
            self.refused(run_doc("osaurus", OSA_MODEL, model__quantization=planted), kind=kind, planted=planted)
        # not private: versions, a loopback address, ratios, durations, a chip, a quantisation
        ok = run_doc("osaurus", OSA_MODEL, runner__version="0.40.19", model__quantization="nvfp4 gs16",
                     notes=["127.0.0.1", "ratio 3:2", "in 00:18", "Q4_K_M", "Apple M4 Max", "PM2.5"])
        self.assertEqual(self.failed(self.pair(b=ok)), [])

    def test_a_path_in_a_run_files_model_or_runner_is_refused(self):
        for over in ({"model__id": "/Volumes/Stand Disk/models/q.gguf"}, {"model__id": "models/sub/q.gguf"},
                     {"model__id": "~/q"}, {"runner__name": "/opt/lm"}, {"runner__version": "1.0/x"}):
            self.refused(run_doc("osaurus", OSA_MODEL, **over), kind="a path", planted="Stand Disk")

    def test_only_what_run_writes_reaches_the_pair(self):
        b = run_doc("osaurus", OSA_MODEL, notes=["a note run never writes", B.NOTE_BUSY])
        b["serial"] = "C02XK0ABCDEF"
        b["started"] = 1764500000
        b["machine"]["uuid"] = "6F9619FF-8B86-D011-B42D-00C04FC964FF"
        b["model"]["note"] = "free text"
        b["results"][0]["started_s"] = 1764500000.5
        b["model"]["quantization"] = "nvfp4; notes: free text"       # a value run wouldn't write
        doc = self.pair(b=b)
        second = doc["second"]
        for gone in ("serial", "started"):
            self.assertNotIn(gone, second)
        self.assertNotIn("uuid", second["machine"])
        self.assertNotIn("note", second["model"])
        self.assertNotIn("started_s", second["results"][0])
        self.assertIsNone(second["model"]["quantization"])
        self.assertEqual(second["notes"], [B.NOTE_BUSY])
        self.assertEqual(doc["left_out"], {"first": 0, "second": 7})
        text = self.last_pair.read_text(encoding="utf-8")
        for planted in ("C02XK0ABCDEF", "1764500000", "6F9619FF", "free text", "never writes"):
            self.assertNotIn(planted, text)
        self.assertIn("7 values this script doesn't write were left out of the second run",
                      B.table(doc))

    def refused(self, b, names=(), refuse=(), kind=None, planted=None):
        out = self.tmp / "refused.json"
        with self.assertRaises(B.Refused) as cm:
            B.combine([self.put(run_doc()), self.put(b)], str(out), home=self.home, names=list(names),
                      refuse=list(refuse))
        self.assertFalse(out.exists())
        msg = str(cm.exception)
        if kind:
            self.assertIn(kind, msg)
        if planted:
            self.assertNotIn(planted.lower(), msg.lower())
        self.assertIn("not combined", msg)
        return msg

    def test_every_private_kind_is_refused(self):
        for planted in (self.home + "/bench/run.json", os.path.realpath(self.home) + "/x", USERS + "otheracct/x",
                        "home " + USERS + "otheracct", USERS.upper() + "otheracct"):
            self.refused(run_doc("osaurus", OSA_MODEL, notes=["in " + planted]), kind="a path", planted=planted)
        names = B.names_of("standinacct", "Maxi Max Example-Person", ["bench-host-77.local", "Stand-In Mac Mini"])
        for planted in ("standinacct", "STANDINACCT", "Maxi Max Example-Person", "example", "PERSON",
                        "bench-host-77", "bench-host-77.local", "stand-in mac mini"):
            self.refused(run_doc("osaurus", OSA_MODEL, notes=["by " + planted]), names, kind="a name",
                         planted=planted)
        self.refused(run_doc("osaurus", OSA_MODEL, model__id="org/other-mac-9"), refuse=["Other-Mac-9"],
                     kind="a name", planted="other-mac-9")
        for planted in ("2026-01-02T09:41:30Z", "2026-01-02 09:41", "09:41:30", "09:41 UTC", "09:41+01:00",
                        "09:41 -0500", "09:41 GMT"):
            self.refused(run_doc("osaurus", OSA_MODEL, notes=["at " + planted]), kind="a time of day",
                         planted=planted)
        self.refused(run_doc("osaurus", OSA_MODEL, date="2026-11-30T09:41:30Z"), kind="a time of day")
        # in the first file too, and the message names the file, never the string
        out = self.tmp / "refused.json"
        with self.assertRaises(B.Refused) as cm:
            B.combine([self.put(run_doc(notes=["by standinacct"])), self.put(run_doc("osaurus", OSA_MODEL))],
                      str(out), home=self.home, names=names)
        self.assertIn("run-%d.json holds a name" % (self.n - 1), str(cm.exception))
        # what is no private text: short words, a chip's word, a duration, the Shared folder, a date
        ok = run_doc("osaurus", OSA_MODEL, notes=["Max", "Mac", "an M4 Max", "in 00:18", "ratio 3:2", USERS + "Shared",
                                                  "on 2026-11-30", "qwen3.8:27b-mlx"], machine__chip="Apple M4 Max")
        self.assertEqual(self.failed(self.pair(b=ok, names=names + ["ab"])), ["same_mac"])

    def test_this_accounts_and_this_macs_own_names_are_refused(self):
        own = ORIGINAL["own_names"]()
        pw = pwd.getpwuid(os.getuid())
        full = (pw.pw_gecos or "").split(",")[0].strip()
        host = socket.gethostname()
        macs = [host, host.split(".")[0]]
        for key in ("ComputerName", "LocalHostName"):
            try:
                got = subprocess.run(["/usr/sbin/scutil", "--get", key], capture_output=True, text=True, timeout=5,
                                     stdin=subprocess.DEVNULL)
            except (OSError, subprocess.SubprocessError):
                continue
            n = got.stdout.strip() if got.returncode == 0 else ""
            macs += [n, n.split(".")[0]]
        words = [w for w in re.findall(r"[^\W\d_]+", full) if len(w) >= B.NAME_PART_MIN]
        planted = [n for n in dict.fromkeys([pw.pw_name, full] + words + macs) if len(n) >= B.NAME_MIN
                   and n != "localhost"]
        if not planted:
            self.skipTest("no name of 3 characters or more to plant")
        out = self.tmp / "own.json"
        for i, n in enumerate(planted):
            self.assertTrue(n in own, "planted name %d isn't one of own_names()" % i)    # never print a name
            with self.assertRaises(B.Refused, msg="planted name %d" % i) as cm:
                B.combine([self.put(run_doc()), self.put(run_doc("osaurus", OSA_MODEL, notes=["by " + n.upper()]))],
                          str(out), home=self.home, names=own)
            self.assertFalse(n.lower() in str(cm.exception).lower(), "planted name %d is in the message" % i)
            self.assertFalse(out.exists())
        with self.assertRaises(B.Refused):                     # the account's real home folder, by default
            B.combine([self.put(run_doc()), self.put(run_doc("osaurus", OSA_MODEL, notes=[B.account_home()]))],
                      str(out), names=[])

    def test_what_combine_takes(self):
        good = [self.put(run_doc()), self.put(run_doc("osaurus", OSA_MODEL))]
        out = str(self.tmp / "p.json")
        self.assertEqual(main_of(["combine", "--out", out, good[0]])[0], 2)
        self.assertEqual(main_of(["combine", "--out", out] + good + [good[0]])[0], 2)
        self.assertEqual(main_of(["combine", "--out", out, "--refuse", "ab"] + good)[0], 2)
        self.assertEqual(main_of(["combine", "--out", str(self.tmp / "no" / "p.json")] + good)[0], 2)
        for bad in (run_doc(contract="other"), run_doc(version=2), run_doc(version=True), run_doc(results=None),
                    [run_doc()]):
            self.assertEqual(main_of(["combine", "--out", out, good[0], self.put(bad)])[0], 1)
        broken = self.tmp / "broken.json"
        broken.write_text("{not json", encoding="utf-8")
        self.assertEqual(main_of(["combine", "--out", out, good[0], str(broken)])[0], 1)
        self.assertFalse(os.path.exists(out))
        self.assertEqual(main_of(["combine", "--out", out] + good)[0], 0)
        self.assertEqual(main_of(["combine", "--out", out] + good)[0], 3)              # there already
        self.assertEqual(main_of(["combine", "--out", good[0]] + good)[0], 3)          # nor over an input
        self.assertEqual(json.loads(Path(good[0]).read_text(encoding="utf-8"))["runner"]["name"], "ollama")

# ------------------------------------------------------------------ the table


@needs_script
class TestTable(CombineCase):
    def test_the_table(self):
        doc = self.pair(b=run_doc("osaurus", OSA_MODEL, decode=(60.0, 48.0), prefill=(800.0, 700.0)))
        text = B.table(doc)
        self.assertIsNone(B.TIME_OF_DAY.search(text))
        self.assertNotIn(USERS, text)
        self.assertNotIn(str(self.tmp), text)
        lines = text.splitlines()
        self.assertIn("osaurus 1.0 against ollama 1.0", lines[0])
        rows = [ln for ln in lines if ln.startswith("| 1024") or ln.startswith("| 8192")]
        self.assertEqual(len(rows), 2)
        self.assertIn("| 1024 (1014 / 1014) | Prefill | 1000.0 tok/s | 800.0 tok/s | 0.80 | slower |", lines)
        self.assertIn("|  | Decode | 50.0 tok/s | 60.0 tok/s | 1.20 | faster |", lines)
        self.assertIn("|  | First token | 0.50 s | 0.50 s | 1.00 | reported, not judged |", lines)
        self.assertIn("| Overall | Prefill | | | 0.79 | slower |", lines)
        self.assertIn("Fairness: %d of %d checks hold." % (len(B.CHECKS), len(B.CHECKS)), text)
        self.assertIn("Verdict: comparable.", text)
        self.assertIn("at least 90% of the other's rate", text)
        unfair = self.pair(b=run_doc("osaurus", OSA_MODEL, machine__power_source="battery"))
        self.assertIn("Failed: on power (the second run was on battery power)", B.table(unfair))

    def test_the_command_line_and_its_refusals(self):
        doc = self.pair()
        code, out, err = main_of(["table", str(self.last_pair)])
        self.assertEqual(code, 0, err)
        self.assertEqual(out, B.table(doc))
        planted = dict(doc, first=dict(doc["first"], notes=["in " + B.account_home() + "/x"]))
        bad = self.tmp / "bad-pair.json"
        bad.write_text(json.dumps(planted), encoding="utf-8")
        code, out, err = main_of(["table", str(bad)])
        self.assertEqual((code, out), (3, ""))
        self.assertIn("holds a path", err)
        timed = self.tmp / "timed-pair.json"
        timed.write_text(json.dumps(dict(doc, verdict="comparable at 09:41:30")), encoding="utf-8")
        self.assertEqual(main_of(["table", str(timed)])[0], 3)
        code, out, err = main_of(["table", self.put(run_doc())])            # a run file isn't a pair
        self.assertEqual(code, 1)
        self.assertIn("isn't a pair file", err)
        piped = dict(doc, first=dict(doc["first"], model={"id": "a|b:1"}))     # combine never writes a pipe there
        self.assertIn("a/b:1", B.table(piped))

    def test_the_table_carries_the_notes_that_decide_how_to_read_it(self):
        b = run_doc("osaurus", OSA_MODEL, notes=["Osaurus was busy when the run began (a chat, a request or its memory "
                                                 "work)"], results__0__short_answers=2)
        doc = self.pair(a=run_doc(model="qwen3.5:4b-mlx", notes=[
            "Ollama doesn't list thinking off (false) for this model: it may think anyway"]), b=b)
        text = B.table(doc)
        self.assertIn("Notes:", text)
        self.assertIn("a matched pair, qwen3.5-4b-nvfp4", text)
        self.assertIn("prefill is the fairer number", text)                 # the matched pair's own caveat
        self.assertIn("the first run: Ollama doesn't list thinking off", text)
        self.assertIn("the second run: Osaurus was busy", text)
        self.assertIn("| Short answers | 0 of 12 | 2 of 12 |", text)                # two sizes, six answers each
        self.assertIn("| Thermal state, start and end | nominal, nominal | nominal, nominal |", text)
        self.assertIn("Warnings:", text)
        # a note no run writes, put into a pair file by hand, isn't printed
        hand = dict(doc, second=dict(doc["second"], notes=["call me on the stand-in line"]))
        self.assertNotIn("stand-in line", B.table(hand))

    def test_a_table_that_would_hold_private_text_isnt_printed(self):
        self.pair()
        real = B.table
        for planted in ("in " + B.account_home() + "/x", "at 09:41:30", "from 192.168.1.20"):
            self.patch("table", lambda pair, planted=planted: real(pair) + planted + "\n")
            code, out, err = main_of(["table", str(self.last_pair)])
            self.assertEqual((code, out), (3, ""), planted)
            self.assertIn("the table would hold", err)
            self.assertNotIn(planted.split()[-1], err)
        self.patch("table", real)
        # a name is looked for among the values the table prints, never in its own words: a value that would carry
        # one (planted here where the pair is cleaned for the table) stops it as well
        real_clean = B.clean_pair

        def named(doc):
            pair, left = real_clean(doc)
            pair["second"]["model"]["quantization"] = "nvfp4 by standinacct"
            return pair, left
        self.patch("clean_pair", named)
        code, out, err = main_of(["table", str(self.last_pair)])
        self.assertEqual((code, out), (3, ""), err)
        self.assertIn("the table would hold a name", err)
        self.assertNotIn("standinacct", err.lower())

# ------------------------------------------------------------------ end to end


@needs_script
class TestEndToEnd(Case):
    CLOCKED = True

    def test_two_stand_in_runners_measured_combined_and_tabled(self):
        oll = StandIn("ollama", model="qwen3.5:4b-nvfp4", first_s=0.2, step_s=0.02, completion=11)
        osa = StandIn("osaurus", model=OSA_MODEL, first_s=0.08, step_s=0.008, completion=11,
                      root=self.osaurus_folder(org="mlx-community", repo="Qwen3.5-4B-nvfp4"))
        ob, sb = self.net.add(oll), self.net.add(osa)
        first, second = self.tmp / "ollama.json", self.tmp / "osaurus.json"
        extra = ["--prompt-tokens", "64,128", "--runs", "1", "--max-tokens", "11"]     # answers of 11 and 2 tokens
        code, a, err = self.run_speed("ollama", "qwen3.5:4b-nvfp4", ollama=ob, osaurus=sb, out=first, extra=extra)
        self.assertEqual(code, 0, err)
        oll.ps = []                                              # unloaded, as a tester does between the runs
        code, b, err = self.run_speed("osaurus", OSA_MODEL, ollama=ob, osaurus=sb, out=second, extra=extra)
        self.assertEqual(code, 0, err)
        pair = self.tmp / "pair.json"
        code, _o, err = main_of(["combine", "--out", str(pair), str(first), str(second)])
        self.assertEqual(code, 0, err)
        doc = json.loads(pair.read_text(encoding="utf-8"))
        self.assertEqual(doc["verdict"], "comparable")
        for r in doc["results"]["by_size"]:
            self.assertEqual((r["decode"]["verdict"], r["prefill"]["verdict"]), ("faster", "faster"), r)
            self.assertEqual(r["decode_by"], B.BY_TWO_ANSWERS)
        code, table, err = main_of(["table", str(pair)])
        self.assertEqual(code, 0, err)
        self.assertIsNone(B.TIME_OF_DAY.search(table))
        self.assertNotIn(str(self.tmp), table)
        self.assertNotIn(USERS, table)
        self.assertEqual(doc["left_out"], {"first": 0, "second": 0})                # run writes only what combine takes
        self.assertEqual(doc["first"], a)
        self.assertEqual(doc["second"], b)
        self.assertEqual(sorted(n for n in os.listdir(str(self.tmp)) if not n.startswith("models-")),
                         ["Info.plist", "ollama.json", "osaurus.json", "pair.json"])

    def measured_pair(self, oll, osa, ollama_model, osaurus_model, extra=("--prompt-tokens", "64", "--runs", "1")):
        ob, sb = self.net.add(oll), self.net.add(osa)
        first, second, pair = self.tmp / "ollama.json", self.tmp / "osaurus.json", self.tmp / "pair.json"
        code, a, err = self.run_speed("ollama", ollama_model, ollama=ob, osaurus=sb, out=first, extra=list(extra))
        self.assertEqual(code, 0, err)
        oll.ps = []
        code, b, err = self.run_speed("osaurus", osaurus_model, ollama=ob, osaurus=sb, out=second, extra=list(extra))
        self.assertEqual(code, 0, err)
        code, _o, err = main_of(["combine", "--out", str(pair), str(first), str(second)])
        return code, json.loads(pair.read_text(encoding="utf-8")), err

    def test_the_dflash2_matched_pair_is_comparable(self):
        tensors = ([{"name": "mtp.fc.weight"}] + [{"name": "mtp.layers.0.w%d.weight" % i} for i in range(14)]
                   + [{"name": "draft.fc.weight"}] + [{"name": "draft.layers.%d.weight" % i} for i in range(80)])
        oll = StandIn("ollama", model="qwen3.8:27b-dflash2-nvfp4", tensors=tensors)
        osa = StandIn("osaurus", model="mlx-community/Qwen3.8-27B-nvfp4", strategy="dflash2",
                      root=self.osaurus_folder(org="mlx-community", repo="Qwen3.8-27B-nvfp4"))
        code, doc, err = self.measured_pair(oll, osa, "qwen3.8:27b-dflash2-nvfp4", "mlx-community/Qwen3.8-27B-nvfp4",
                                            extra=("--prompt-tokens", "64", "--runs", "1", "--max-tokens", "9"))
        self.assertEqual(code, 0, err)
        held = {c["check"]: c for c in doc["checks"]}
        self.assertTrue(held["same_draft_head"]["held"], held["same_draft_head"])
        self.assertEqual(held["same_draft_head"]["detail"], "dflash2 on both")
        self.assertIn("qwen3.8-27b-dflash2", held["same_weights"]["detail"])
        self.assertEqual(doc["verdict"], "comparable")

    def test_a_grouped_stream_is_measured_by_two_answers_and_fails_every_delta_without_them(self):
        # three tokens a delta, a token every 10 ms on both: decode by two answers gives both 100 tok/s, and the
        # same Osaurus file with only its first-to-last figure (as a file from before the two answers) fails
        # every_delta though its settings can't be read
        oll = StandIn("ollama", model="qwen3.5:4b-nvfp4", completion=10 ** 6, step_s=0.01)
        osa = StandIn("osaurus", model=OSA_MODEL, completion=10 ** 6, group=3, step_s=0.01, settings=None,
                      root=self.osaurus_folder(org="mlx-community", repo="Qwen3.5-4B-nvfp4"))
        code, doc, err = self.measured_pair(oll, osa, "qwen3.5:4b-nvfp4", OSA_MODEL,
                                            extra=("--prompt-tokens", "64", "--runs", "1", "--max-tokens", "24"))
        self.assertEqual(code, 0, err)
        self.assertEqual(doc["verdict"], "comparable")
        self.assertEqual(doc["second"]["results"][0]["deltas"], {"uncached": [8], "cached": [2]})
        for side in ("first", "second"):
            got = doc[side]["results"][0]["decode_diff_tps"]["median"]
            self.assertTrue(100 * 0.7 <= got <= 100 * 1.25, (side, got))
        old = json.loads((self.tmp / "osaurus.json").read_text(encoding="utf-8"))
        del old["results"][0]["decode_diff_tps"]
        (self.tmp / "osaurus-old.json").write_text(json.dumps(old), encoding="utf-8")
        code, _o, err = main_of(["combine", "--out", str(self.tmp / "pair-old.json"), str(self.tmp / "ollama.json"),
                                 str(self.tmp / "osaurus-old.json")])
        self.assertEqual(code, 1, err)
        doc = json.loads((self.tmp / "pair-old.json").read_text(encoding="utf-8"))
        self.assertEqual([c["check"] for c in doc["checks"] if not c["held"]], ["every_delta"])
        self.assertIn("8 deltas for 24 tokens", [c for c in doc["checks"] if c["check"] == "every_delta"][0]["detail"])
        self.assertIn("grouped", [c for c in doc["checks"] if c["check"] == "every_delta"][0]["detail"])
        self.assertEqual(doc["comparable"], {"decode": False, "prefill": True})

# ------------------------------------------------------------------ the method against two wrong ways to time it


@needs_script
class TestTheMethodsClock(Case):
    CLOCKED = True

    def test_the_clock_starts_before_the_request_is_sent(self):
        # on a fake clock: sending takes 10 ms, the headers come 290 ms later with the first delta, then a delta
        # every 50 ms; the time to the first token is from before the request, so 300 ms, never 0 (a clock started
        # after the headers) or 290 (one started after sending)
        now = [100.0]
        lines = sse({"choices": [{"delta": {"content": "a"}}]}, {"choices": [{"delta": {"content": "b"}}]},
                    {"choices": [{"delta": {"content": "c"}}]},
                    {"choices": [], "usage": {"prompt_tokens": 600, "completion_tokens": 3}}, "[DONE]")

        class Resp(object):
            status = 200

            def __iter__(self):
                for i, line in enumerate(lines):
                    if i in (1, 2):
                        now[0] += 0.05
                    yield line

        class Conn(object):
            def request(self, *args, **kw):
                now[0] += 0.01

            def getresponse(self):
                now[0] += 0.29
                return Resp()

            def close(self):
                pass
        self.patch("monotonic", lambda: now[0])
        self.patch("open_connection", lambda host, port, timeout: Conn())
        s = B.sample(B.Address("http://127.0.0.1:47001", "--base"), {"model": "m"})
        self.assertAlmostEqual(s["ttft_ms"], 300.0, places=6)
        self.assertAlmostEqual(s["prefill_tps"], 600 / 0.3, places=6)
        self.assertAlmostEqual(s["decode_tps"], 2 / 0.1, places=6)

    def test_a_runner_that_sends_its_headers_with_the_first_token(self):
        # the stand-in holds its headers back until the first token, 300 ms (150 ms for the prompt it has seen):
        # the samples show that delay, where a clock started after the headers would show next to nothing
        st = StandIn("ollama", late_headers=True, first_s=0.3, cached_first_s=0.15, step_s=0.01, completion=11,
                     prompt_tokens=1200)
        code, doc, err = self.run_speed("ollama", "tiny-model:1b", ollama=self.net.add(st),
                                        extra=["--prompt-tokens", "64", "--runs", "2"])
        self.assertEqual(code, 0, err)
        r = doc["results"][0]
        for v in r["uncached"]["ttft_ms"]["samples"]:
            self.assertTrue(300 <= v <= 600, v)
        for v in r["uncached"]["prefill_tps"]["samples"]:
            self.assertTrue(1200 / 0.6 <= v <= 1200 / 0.3, v)
        for v in r["cached_ttft_ms"]["samples"]:
            self.assertTrue(150 <= v <= 450, v)

    def test_decode_counts_the_usage_tokens_not_the_deltas(self):
        # 21 tokens in 7 deltas of 3, 60 ms apart: decode is (21 - 1) / 0.36 s = 55.6 tok/s by the method, and
        # would be (7 - 1) / 0.36 s = 16.7 tok/s by a count of the deltas
        st = StandIn("ollama", group=3, completion=21, step_s=0.02)
        code, doc, err = self.run_speed("ollama", "tiny-model:1b", ollama=self.net.add(st),
                                        extra=["--prompt-tokens", "64", "--runs", "2"])
        self.assertEqual(code, 0, err)
        r = doc["results"][0]
        self.assertEqual((r["content_deltas"], r["completion_tokens"]["uncached"]), (7 * 4, [21, 21]))
        want = 20 / 0.36
        for v in r["uncached"]["decode_tps"]["samples"]:
            self.assertTrue(want * 0.6 <= v <= want * 1.15, v)

# ------------------------------------------------------------------ combine's privacy refusals on the command line


@needs_script
class TestCombineCommandLine(CombineCase):
    STAND_IN_ACCOUNT = ("standinacct", "Maxi Max Example-Person")
    STAND_IN_MAC = ["bench-host-77.local", "Stand-In Mac Mini", "bench-host-77"]

    def cli(self, b, *opts):
        out = self.tmp / ("cli-%d.json" % self.n)
        code, _o, err = main_of(["combine", "--out", str(out)] + list(opts) + [self.put(run_doc()), self.put(b)])
        return code, err, out

    def own_stand_ins(self):
        # own_names() itself, reading stand-ins where it reads the account and the Mac
        self.patch("own_names", ORIGINAL["own_names"])
        self.patch("account_names", lambda: self.STAND_IN_ACCOUNT)
        self.patch("mac_names", lambda: list(self.STAND_IN_MAC))

    def test_own_names_are_the_accounts_and_the_macs(self):
        self.own_stand_ins()
        self.assertEqual(B.own_names(), ["standinacct", "Maxi Max Example-Person", "Maxi", "Example", "Person",
                                         "bench-host-77.local", "bench-host-77", "Stand-In Mac Mini"])

    def test_combine_refuses_the_accounts_and_the_macs_names_by_default(self):
        self.own_stand_ins()
        for planted in ("standinacct", "STANDINACCT", "Maxi Max Example-Person", "example", "PERSON", "bench-host-77",
                        "bench-host-77.local", "stand-in mac mini"):
            code, err, out = self.cli(run_doc("osaurus", OSA_MODEL, model__quantization="nvfp4 " + planted))
            self.assertEqual(code, 3, (planted, err))
            self.assertIn("holds a name", err)
            self.assertIn("not combined", err)
            self.assertNotIn(planted.lower(), err.lower())
            self.assertFalse(out.exists(), planted)
        code, err, out = self.cli(run_doc("osaurus", OSA_MODEL, model__quantization="nvfp4 max"))   # a short word
        self.assertEqual(code, 0, err)
        self.assertTrue(out.exists())

    def test_combine_passes_refuse_on(self):
        b = run_doc("osaurus", "org/other-mac-9")
        for opts in (["--refuse", "Other-Mac-9"], ["--refuse", "spare-name", "--refuse", "OTHER-MAC-9"]):
            code, err, out = self.cli(b, *opts)
            self.assertEqual(code, 3, (opts, err))
            self.assertIn("holds a name", err)
            self.assertNotIn("other-mac-9", err.lower())
            self.assertFalse(out.exists())
        code, err, out = self.cli(b)                  # the same files without --refuse: combined (not a matched pair)
        self.assertEqual(code, 1, err)
        self.assertTrue(out.exists())

    def test_combine_checks_the_pair_before_it_writes_it(self):
        # what combine adds to the pair is checked again before it is written: a warning or a value that would carry
        # private text (planted through the functions that make them; the run files hold none) stops it
        real_warnings, real_clean = B.warnings_of, B.clean_run
        for planted, kind in (("in " + B.account_home() + "/x", "a path"), ("at 09:41:30", "a time of day"),
                              ("UTC+05:30", "a time zone"), ("for someone@example.com", "an email address"),
                              ("from 192.168.1.20", "a network address")):
            self.patch("warnings_of", lambda a, b, planted=planted: real_warnings(a, b) + [planted])
            code, err, out = self.cli(run_doc("osaurus", OSA_MODEL))
            self.assertEqual(code, 3, (kind, err))
            self.assertIn("the pair would hold %s" % kind, err)
            self.assertIn("not written", err)
            self.assertNotIn(planted.split()[-1], err)
            self.assertFalse(out.exists(), kind)
        self.patch("warnings_of", real_warnings)

        def named(doc):
            clean, left = real_clean(doc)
            if _get(clean, "runner", "name") == "osaurus":
                clean["model"]["quantization"] = "nvfp4 by standinacct"
            return clean, left
        self.patch("clean_run", named)
        code, err, out = self.cli(run_doc("osaurus", OSA_MODEL))
        self.assertEqual(code, 3, err)
        self.assertIn("the pair would hold a name", err)
        self.assertNotIn("standinacct", err.lower())
        self.assertFalse(out.exists())

# ------------------------------------------------------------------ names among the values; a version is no address


def _get(d, *keys):
    for k in keys:
        d = d.get(k) if isinstance(d, dict) else None
    return d


@needs_script
class TestNamesAmongTheValues(CombineCase):
    """A name is looked for among the values a file holds, never in this script's field names or its own words."""
    LIKE_ITS_OWN_WORDS = (("someacct", "Kevin Power"), ("someacct", "Anna Short"), ("someacct", "Mark Speed"),
                          ("someacct", "Lee Kind"), ("someacct", "Sam Head"), ("someacct", "Chip Example"),
                          ("someacct", "Example Bench"), ("someacct", "Nora Thinking Draft"), ("mac", ""),
                          ("model", ""), ("other", ""), ("date", ""), ("power", ""), ("speed", ""), ("runner", ""),
                          ("ollama", ""), ("osaurus", ""), ("first", ""), ("second", ""), ("decode", ""),
                          ("verdict", ""), ("notes", ""))
    refused = TestCombine.refused

    def test_names_like_the_scripts_own_words_lose_no_run(self):
        for i, (account, full) in enumerate(self.LIKE_ITS_OWN_WORDS):
            names = B.names_of(account, full, ["bench-host-77.local"])
            self.patch("own_names", lambda names=names: list(names))
            oll = StandIn("ollama", model="qwen3.5:4b-nvfp4")
            osa = StandIn("osaurus", model=OSA_MODEL, root=self.osaurus_folder(org="mlx-community",
                                                                                repo="Qwen3.5-4B-nvfp4"))
            ob, sb = self.net.add(oll), self.net.add(osa)
            first, second, pair = (self.tmp / ("%s-%d.json" % (w, i)) for w in ("ollama", "osaurus", "pair"))
            short = ["--prompt-tokens", "64", "--runs", "1", "--max-tokens", "9"]     # the stand-ins' 9 tokens
            code, _d, err = self.run_speed("ollama", "qwen3.5:4b-nvfp4", ollama=ob, osaurus=sb, out=first, extra=short)
            self.assertEqual(code, 0, (account, full, err))
            oll.ps = []
            code, _d, err = self.run_speed("osaurus", OSA_MODEL, ollama=ob, osaurus=sb, out=second, extra=short)
            self.assertEqual(code, 0, (account, full, err))
            code, _o, err = main_of(["combine", "--out", str(pair), str(first), str(second)])
            self.assertEqual(code, 0, (account, full, err))
            code, text, err = main_of(["table", str(pair)])
            self.assertEqual(code, 0, (account, full, err))
            code, _d, err = self.run_speed("other", "qwen3.5:4b-nvfp4",
                                           base=self.net.add(StandIn("plain", model="qwen3.5:4b-nvfp4")),
                                           out=self.tmp / ("other-%d.json" % i),
                                           extra=["--prompt-tokens", "64", "--runs", "1", "--speculative", "off"])
            self.assertEqual(code, 0, (account, full, err))

    def test_table_looks_for_names_in_a_text_combine_didnt_compose(self):
        # the checks' details, the warnings and the verdicts are combine's words around the runs' values, so a name
        # is looked for in the runs; a pair whose text was edited by hand to hold one is refused all the same
        doc = self.pair(a=run_doc(machine__power_source="battery"),
                        b=run_doc("osaurus", OSA_MODEL, results__0__short_answers=2))
        self.assertTrue(doc["warnings"] and any(not c["held"] for c in doc["checks"]))
        p = self.tmp / "hand-pair.json"
        p.write_text(json.dumps(doc), encoding="utf-8")
        self.assertEqual(main_of(["table", str(p)])[0], 0)
        for where in ("detail", "warning", "verdict"):
            hand = copy.deepcopy(doc)
            if where == "detail":
                hand["checks"][2]["detail"] += " at standinacct's desk"
            elif where == "warning":
                hand["warnings"][0] = "ask standinacct"
            else:
                hand["results"]["by_size"][0]["decode"]["verdict"] = "standinacct"
            p.write_text(json.dumps(hand), encoding="utf-8")
            code, out, err = main_of(["table", str(p)])
            self.assertEqual((code, out), (3, ""), (where, err))
            self.assertIn("holds a name", err)
            self.assertNotIn("standinacct", err.lower())

    def test_a_name_among_what_is_read_first_refuses_before_anything_is_measured(self):
        st = StandIn("ollama")
        self.mac["chip"] = "Apple M0 by Standinacct"
        code, doc, err = self.run_speed("ollama", "tiny-model:1b", ollama=self.net.add(st))
        self.assertEqual(code, 3, err)
        self.assertIn("would hold a name", err)
        self.assertIn("before anything was measured", err)
        self.assertEqual(st.chat_bodies(), [])
        self.assertIsNone(doc)
        self.mac["chip"] = MAC["chip"]
        # a name only the runner reports after the warm-up is still caught before the file is written
        osa = StandIn("osaurus", model=OSA_MODEL, strategy="standinacct_x",
                      root=self.osaurus_folder(org="mlx-community", repo="Qwen3.5-4B-nvfp4"))
        out = self.tmp / "late.json"
        code, doc, err = self.run_speed("osaurus", OSA_MODEL, osaurus=self.net.add(osa), out=out)
        self.assertEqual(code, 3, err)
        self.assertIn("would hold a name", err)
        self.assertIn("not written", err)
        self.assertNotEqual(osa.chat_bodies(), [])
        self.assertFalse(out.exists())

    def test_a_version_of_four_numbers_isnt_an_address(self):
        st = StandIn("ollama", version="1.0.9.2")
        code, doc, err = self.run_speed("ollama", "tiny-model:1b", ollama=self.net.add(st))
        self.assertEqual(code, 0, err)
        self.assertEqual(doc["runner"]["version"], "1.0.9.2")
        code, doc, err = self.run_speed("other", "tiny-model:1b", base=self.net.add(StandIn("plain")),
                                        out=self.tmp / "o.json", extra=["--prompt-tokens", "64", "--runs", "1",
                                                                        "--speculative", "off", "--runner-version",
                                                                        "10.0.0.7"])
        self.assertEqual(code, 0, err)
        self.assertEqual(doc["runner"]["version"], "10.0.0.7")
        a = run_doc(runner__version="1.0.9.2")
        b = run_doc("osaurus", OSA_MODEL, runner__version="192.168.1.20", machine__macos="10.0.0.1")
        self.assertEqual(self.failed(self.pair(a=a, b=b)), [])
        code, out, err = main_of(["table", str(self.last_pair)])
        self.assertEqual(code, 0, err)
        self.assertIn("ollama 1.0.9.2", out)
        # an address anywhere else is still one, and a version still holds no time of day
        self.refused(run_doc("osaurus", OSA_MODEL, model__quantization="10.0.0.7"), kind="a network address")
        self.refused(run_doc("osaurus", OSA_MODEL, runner__name="lm 10.0.0.7"), kind="a network address")
        self.refused(run_doc("osaurus", OSA_MODEL, runner__version="1.0 09:41:30"), kind="a time of day")
        code, _o, err = main_of(["run", "--runner", "other", "--base", self.net.add(StandIn("plain")), "--speculative",
                                 "off", "--model", "m", "--runner-name", "lm 10.0.0.7", "--out",
                                 str(self.tmp / "r.json"), "--ollama-base", self.net.closed(), "--osaurus-base",
                                 self.net.closed()])
        self.assertEqual(code, 3, err)
        self.assertIn("a network address", err)

# ------------------------------------------------------------------ the medians, thinking by its tokens, hand edits


REMOVE = object()
BAD_VALUES = (None, "x", -1, True, 1e308, 10 ** 30, [], {}, [None, "x"], {"k": "x"}, REMOVE)


def paths_in(doc, at=()):
    """Every place in a JSON document, the first element standing for each list's others."""
    if isinstance(doc, dict):
        for k in doc:
            yield at + (k,)
            for p in paths_in(doc[k], at + (k,)):
                yield p
    elif isinstance(doc, list) and doc:
        yield at + (0,)
        for p in paths_in(doc[0], at + (0,)):
            yield p


def edited(doc, path, value):
    d = copy.deepcopy(doc)
    parent = d
    for k in path[:-1]:
        parent = parent[k]
    if value is REMOVE:
        del parent[path[-1]]
    else:
        parent[path[-1]] = value
    return d


def outcome(fn):
    """main's exit code for what fn raises; anything else propagates."""
    try:
        fn()
        return 0
    except B.Refused:
        return 3
    except B.CheckFailed:
        return 1
    except B.Usage:
        return 2


@needs_script
class TestMediansThinkingAndHandEdits(CombineCase):
    def test_the_verdicts_come_from_the_medians_not_a_sample(self):
        def spread(doc, key, samples):
            for r in doc["results"]:
                r["uncached"][key] = {"median": statistics.median(samples), "samples": list(samples)}
                if key == "decode_tps":                               # decode by two answers is what's judged
                    r["decode_diff_tps"] = {"median": statistics.median(samples), "samples": list(samples)}
            return doc
        a = spread(spread(run_doc(), "decode_tps", [10.0, 100.0, 400.0]), "prefill_tps", [5000.0, 1000.0, 1000.0])
        b = spread(spread(run_doc("osaurus", OSA_MODEL), "decode_tps", [400.0, 100.0, 10.0]), "prefill_tps",
                   [100.0, 1000.0, 1000.0])
        doc = self.pair(a=a, b=b)
        for r in doc["results"]["by_size"]:
            self.assertEqual((r["decode"]["ratio"], r["decode"]["verdict"]), (1.0, "about as fast"))
            self.assertEqual((r["prefill"]["ratio"], r["prefill"]["verdict"]), (1.0, "about as fast"))
        for m in ("decode", "prefill"):
            self.assertEqual(doc["results"]["overall"][m]["verdict"], "about as fast", m)

    def test_thinking_seen_counts_the_usage_blocks_reasoning_tokens(self):
        # a runner that thinks without streaming the thinking: no reasoning delta, only usage's reasoning_tokens
        st = StandIn("ollama", reasoning_tokens=5)
        code, doc, err = self.run_speed("ollama", "tiny-model:1b", ollama=self.net.add(st),
                                        extra=["--prompt-tokens", "64", "--runs", "2"])
        self.assertEqual(code, 0, err)
        r = doc["results"][0]
        self.assertEqual((r["reasoning_deltas"], r["reasoning_tokens"]), (0, 5 * 4))
        self.assertEqual((doc["thinking"]["seen"], doc["thinking"]["reasoning_deltas"],
                          doc["thinking"]["reasoning_tokens"]), (True, 0, 20))
        self.assertIn("thought anyway", err)
        st = StandIn("ollama", reasoning_tokens=0)             # a usage block that says none is no thinking
        code, doc, err = self.run_speed("ollama", "tiny-model:1b", ollama=self.net.add(st), out=self.tmp / "r2.json")
        self.assertEqual(code, 0, err)
        self.assertEqual((doc["thinking"]["seen"], doc["thinking"]["reasoning_tokens"]), (False, 0))
        self.assertNotIn("thought anyway", err)

    def test_a_hand_edited_run_file_never_ends_in_a_traceback(self):
        good = self.put(run_doc())
        base = run_doc("osaurus", OSA_MODEL)
        crashed, n = [], 0
        for path in paths_in(base):
            for value in BAD_VALUES:
                n += 1
                p = self.tmp / "edited.json"
                p.write_text(json.dumps(edited(base, path, value)), encoding="utf-8")
                out = self.tmp / ("e-%d.json" % n)
                try:
                    code = outcome(lambda: B.combine([good, str(p)], str(out), home=self.home, names=list(NAMES)))
                except Exception as e:
                    crashed.append((path, "removed" if value is REMOVE else repr(value)[:12], type(e).__name__))
                    continue
                self.assertEqual(out.exists(), code == 0, (path, value, code))
        self.assertGreater(n, 500)
        self.assertEqual(crashed, [], (len(crashed), crashed[:8]))

    def test_a_hand_edited_pair_file_never_ends_in_a_traceback(self):
        doc = self.pair()
        crashed, n = [], 0
        p = self.tmp / "edited-pair.json"
        for path in paths_in(doc):
            values = BAD_VALUES
            if path[0] in ("first", "second") and len(path) > 2:
                if path[0] == "second":
                    continue                                # the first run's places stand for the second's
                values = (None, "x", {"k": "x"}, REMOVE)      # cleaned as combine cleans a run (the test above)
            for value in values:
                n += 1
                p.write_text(json.dumps(edited(doc, path, value)), encoding="utf-8")
                try:
                    outcome(lambda: B.show_table(str(p), home=self.home, names=list(NAMES)))
                except Exception as e:
                    crashed.append((path, "removed" if value is REMOVE else repr(value)[:12], type(e).__name__))
        self.assertGreater(n, 1000)
        self.assertEqual(crashed, [], (len(crashed), crashed[:8]))

    def test_the_two_hand_edits_on_the_command_line(self):
        b = run_doc("osaurus", OSA_MODEL)
        b["results"][0]["actual_prompt_tokens"] = [1014, "x", 1014]
        out = self.tmp / "edited-pair.json"
        code, _o, err = main_of(["combine", "--out", str(out), self.put(run_doc()), self.put(b)])
        self.assertEqual(code, 0, err)
        self.assertIn("left out", err)
        doc = json.loads(out.read_text(encoding="utf-8"))
        self.assertEqual((doc["left_out"]["second"], doc["results"]["by_size"][0]["actual_prompt_tokens"]["second"]),
                         (1, 1014))
        del doc["results"]["by_size"][0]["target_prompt_tokens"]
        edited_pair = self.tmp / "hand-edited-pair.json"
        edited_pair.write_text(json.dumps(doc), encoding="utf-8")
        code, text, err = main_of(["table", str(edited_pair)])
        self.assertEqual(code, 0, err)
        self.assertIn("| - (1014 / 1014) | Prefill |", text)
        deep = self.tmp / "deep.json"
        deep.write_text("[" * 100000 + "]" * 100000, encoding="utf-8")
        for args in (["combine", "--out", str(self.tmp / "deep-pair.json"), self.put(run_doc()), str(deep)],
                     ["table", str(deep)]):
            code, _o, err = main_of(args)
            self.assertEqual(code, 1, err)
            self.assertIn("failed:", err)

# ------------------------------------------------------------------ every other runner it knows


@needs_script
class TestEveryOtherRunner(Case):
    def test_another_ollama_is_checked_when_the_ollama_under_test_listens_elsewhere(self):
        under, other = StandIn("ollama"), StandIn("ollama", ps=["big:27b"])
        code, doc, err = self.run_speed("ollama", "tiny-model:1b", base=self.net.add(under),
                                        ollama=self.net.add(other))
        self.assertEqual(code, 3, err)
        self.assertIn("ollama stop big:27b", err)
        self.assertEqual(under.requests, [])
        self.assertEqual(other.paths("POST"), [])
        # with --unload-other that one is unloaded, and never the Ollama under test
        under, other = StandIn("ollama", ps=["tiny-model:1b"]), StandIn("ollama", ps=["big:27b"])
        code, doc, err = self.run_speed("ollama", "tiny-model:1b", base=self.net.add(under),
                                        ollama=self.net.add(other), out=self.tmp / "r2.json",
                                        extra=["--prompt-tokens", "64", "--runs", "1", "--unload-other"])
        self.assertEqual(code, 0, err)
        self.assertEqual([b for m, p, h, b in other.requests if p == "/api/generate"],
                         [{"model": "big:27b", "keep_alive": 0}])
        self.assertEqual([p for m, p in under.paths() if p == "/api/generate"], [])
        self.assertEqual(under.ps, ["tiny-model:1b"])
        self.assertEqual(other.chat_bodies(), [])
        self.assertEqual(doc["other_runners"]["ollama"], {"answered": True, "unloaded": 1})

    def test_another_osaurus_is_checked_when_the_osaurus_under_test_listens_elsewhere(self):
        under = StandIn("osaurus", model="org/m", root=None)
        other = StandIn("osaurus", loaded=["org/big-model"])
        code, doc, err = self.run_speed("osaurus", "org/m", base=self.net.add(under), osaurus=self.net.add(other))
        self.assertEqual(code, 3, err)
        self.assertIn("Osaurus has org/big-model loaded", err)
        self.assertEqual(under.requests, [])

# ------------------------------------------------------------------ the rerun's shapes: held-back streams, drafts


@needs_script
class TestStreamsDraftsSpreadAndSizes(CombineCase):
    """The shapes the 2026-12-03 rerun met, each by a stand-in: Osaurus 1.0.16's stream with thinking off (its first
    delta held back, then a delta a token or one per two, while its settings say every delta), Ollama's delta a
    token, short answers, a draft whose rate climbs over requests, an outlier sample, and prompts that undershoot the
    size asked for. The stand-ins run on a VirtualClock, so each delta comes at the time it was given."""
    CLOCKED = True
    EXTRA = ["--prompt-tokens", "64", "--runs", "2", "--max-tokens", "80"]      # answers of 80 and 20 tokens

    def standins(self, **osa):
        # both write a token every 10 ms (100 tok/s) after a 200 ms prompt; Osaurus's first delta carries 8 tokens
        oll = StandIn("ollama", model="qwen3.5:4b-nvfp4", completion=10 ** 6, step_s=0.01, first_s=0.2)
        kw = dict(model=OSA_MODEL, completion=10 ** 6, step_s=0.01, first_s=0.2, hold=8,
                  settings={"generation": {"streamInterval": 1}, "mtp": {"mode": "off"}},
                  root=self.osaurus_folder(org="mlx-community", repo="Qwen3.5-4B-nvfp4"))
        kw.update(osa)
        return oll, StandIn("osaurus", **kw)

    def measured(self, oll, osa, extra=None, name=""):
        ob, sb = self.net.add(oll), self.net.add(osa)
        first, second, pair = (self.tmp / (name + n) for n in ("ollama.json", "osaurus.json", "pair.json"))
        code, a, err = self.run_speed("ollama", "qwen3.5:4b-nvfp4", ollama=ob, osaurus=sb, out=first,
                                      extra=extra or self.EXTRA)
        self.assertEqual(code, 0, err)
        oll.ps = []
        code, b, err = self.run_speed("osaurus", OSA_MODEL, ollama=ob, osaurus=sb, out=second,
                                      extra=extra or self.EXTRA)
        self.assertEqual(code, 0, err)
        code, _o, err = main_of(["combine", "--out", str(pair), str(first), str(second)])
        return code, json.loads(pair.read_text(encoding="utf-8")), a, b, err

    def check_of(self, doc, name):
        return [c for c in doc["checks"] if c["check"] == name][0]

    def test_a_held_back_first_delta_doesnt_make_decode_look_faster(self):
        # finding 1: the same rate on both. From the first delta to the last, Osaurus reads 79 / 0.72 s = 110
        # against Ollama's 79 / 0.79 s = 100; by two answers both read 100, "about as fast"
        oll, osa = self.standins()
        code, doc, a, b, err = self.measured(oll, osa)
        self.assertEqual(code, 0, err)
        ra, rb = a["results"][0], b["results"][0]
        self.assertEqual(rb["deltas"], {"uncached": [73, 73], "cached": [13, 13]})  # 80 and 20 tokens, 8 in one
        self.assertEqual(ra["deltas"], {"uncached": [80, 80], "cached": [20, 20]})
        self.assertEqual((ra["repeat_in_hold"], rb["repeat_in_hold"]), (0, 0))   # 8 tokens: under half the repeat
        for v in rb["uncached"]["decode_tps"]["samples"]:
            self.assertTrue(110 * 0.9 <= v <= 110 * 1.1, v)                     # osaurus bench's figure, high
        for r in (ra, rb):
            self.assertTrue(100 * 0.85 <= r["decode_diff_tps"]["median"] <= 100 * 1.12, r["decode_diff_tps"])
        row = doc["results"]["by_size"][0]
        self.assertEqual((row["decode_by"], row["decode"]["verdict"]), (B.BY_TWO_ANSWERS, "about as fast"))
        self.assertTrue(self.check_of(doc, "every_delta")["held"], self.check_of(doc, "every_delta"))
        self.assertIn("two answers", self.check_of(doc, "every_delta")["detail"])
        self.assertEqual(doc["verdict"], "comparable")

    def test_a_held_back_first_delta_flags_prefill(self):
        # finding 2: Osaurus's first delta came 8 tokens in, so its time to the first token (0.27 s) holds 0.07 s of
        # writing, so its prefill is 35% higher than it reads: the pair says so for that run and size, and still
        # judges prefill
        oll, osa = self.standins()
        code, doc, a, b, err = self.measured(oll, osa)
        self.assertEqual(code, 0, err)
        flags = [w for w in doc["warnings"] if "first delta came about" in w]
        self.assertEqual(len(flags), 1, doc["warnings"])
        held = re.match(r"at 64 tokens the second run's first delta came about (\d+) tokens into its answer", flags[0])
        self.assertTrue(held and int(held.group(1)) == 8, flags[0])              # the 8 it held back
        share = int(re.search(r"about (\d+)% higher than it reads", flags[0]).group(1))
        self.assertEqual(share, 35, flags[0])                                   # 0.27 / 0.20 - 1
        # the same prompt again holds the same start: its time to the first token holds the same 0.07 s or so
        secs = re.search(r"includes about (\d+\.\d\d) s of writing", flags[0]).group(1)
        self.assertTrue(flags[0].endswith(", and the same prompt again's time to the first token includes about the "
                                          "same %s s" % secs), flags[0])
        self.assertEqual(doc["results"]["by_size"][0]["prefill"]["verdict"], "slower")
        self.assertEqual(doc["comparable"]["prefill"], True)
        self.assertIn(flags[0], B.table(doc))

    def test_a_runner_that_sends_every_delta_gets_no_prefill_warning_when_its_rate_drifts(self):
        # finding 2, a review's case: a delta a token and nothing held back, but its first 16 tokens come a little
        # faster than the rest (8 ms against 10). Decode by two answers reads the rest (100 tok/s), so the start it
        # infers, c - R * s, comes to about 4 tokens, which would say prefill reads about 40% low. A stream that
        # sent a delta a token held nothing back: its counts bound the start, and no warning is given
        st = StandIn("ollama", model="qwen3.5:4b-nvfp4", completion=10 ** 6, first_s=0.1, step_s=0.01,
                     head=(16, 0.008))
        code, doc, err = self.run_speed("ollama", "qwen3.5:4b-nvfp4", ollama=self.net.add(st), extra=self.EXTRA)
        self.assertEqual(code, 0, err)
        r = doc["results"][0]
        self.assertEqual(r["deltas"], {"uncached": [80, 80], "cached": [20, 20]})
        for rate, c, s in zip(r["decode_diff_tps"]["samples"], r["completion_tokens"]["uncached"],
                              r["span_ms"]["uncached"]):
            self.assertTrue(100 * 0.85 <= rate <= 100 * 1.12, r["decode_diff_tps"])
            self.assertTrue(2.5 <= c - rate * s / 1000.0 <= 5.5, (c, rate, s))     # the inferred start: about 4
        self.assertIsNone(B.prefill_flag("first", r))
        self.assertEqual(B.held_back(r)["tokens"], 1)
        pair = self.pair(a=doc, b=copy.deepcopy(doc))
        self.assertEqual([w for w in pair["warnings"] if "first delta" in w], [], pair["warnings"])

    def test_a_held_back_start_as_long_as_the_repeat_gets_no_decode_verdict(self):
        # finding 1, a review's case: a runner holds back 30 tokens, more than the repeat's whole answer of 20,
        # and then sends them in a burst (a delta a token, or one per two, a millisecond apart). Both answers start
        # inside the burst, so their difference reads about 122 tok/s where the runner writes 100 ("faster"). Where
        # the start the two answers infer reaches half the repeat's answer, decode by two answers is withheld, and
        # decode from the first delta to the last too: every_delta fails at that size, prefill is still judged and
        # its warning says it can't be read
        extra = ["--prompt-tokens", "64", "--runs", "1", "--max-tokens", "80"]
        for group in (1, 2):
            oll, osa = self.standins(hold=30, burst_s=0.001, group=group)
            code, doc, a, b, err = self.measured(oll, osa, extra=extra, name="g%d-" % group)
            self.assertEqual(code, 1, err)
            rb = b["results"][0]
            self.assertEqual((rb["repeat_in_hold"], rb["decode_diff_tps"]["samples"]), (1, [None]), group)
            self.assertIn(B.NOTE_REPEAT_IN_HOLD % (64, 20), b["notes"])
            self.assertEqual(a["results"][0]["repeat_in_hold"], 0)
            self.assertEqual(self.failed(doc), ["every_delta"], group)
            c = self.check_of(doc, "every_delta")
            self.assertIn("the second run at 64 tokens held back the start of 1 of its 1 answers as far as its "
                          "repeat's answer (20 tokens) or further", c["detail"])
            row = doc["results"]["by_size"][0]
            self.assertEqual(row["decode"]["verdict"], "not comparable", row)
            self.assertEqual(row["prefill"]["verdict"], "slower", row)
            self.assertEqual(doc["comparable"], {"decode": False, "prefill": True})
            flags = [w for w in doc["warnings"] if "can't be read" in w]
            self.assertEqual(len(flags), 1, doc["warnings"])
            self.assertTrue(flags[0].startswith("at 64 tokens the second run held back the start of its answers as "
                                                "far as its repeat's answer or further"), flags[0])

    def test_a_decode_outlier_is_warned_too(self):
        # finding 7, a review's case: the third run decodes twice as slowly (both its answers), so its decode by
        # two answers lies about half below the others; the run notes it, the pair warns once, the table says it
        # once, among the warnings
        st = StandIn("ollama", model="qwen3.5:4b-nvfp4", completion=10 ** 6, first_s=0.05, step_s=0.004,
                     slow=(3, 2.0))
        osa_st = StandIn("osaurus", model=OSA_MODEL, completion=10 ** 6, first_s=0.05, step_s=0.004,
                         root=self.osaurus_folder(org="mlx-community", repo="Qwen3.5-4B-nvfp4"))
        oll, osa = self.net.add(st), self.net.add(osa_st)
        extra = ["--prompt-tokens", "64", "--runs", "3", "--max-tokens", "24"]
        code, a, err = self.run_speed("ollama", "qwen3.5:4b-nvfp4", ollama=oll, osaurus=osa,
                                      out=self.tmp / "o.json", extra=extra)
        self.assertEqual(code, 0, err)
        samples = a["results"][0]["decode_diff_tps"]["samples"]
        self.assertLess(samples[2], 0.6 * min(samples[:2]), samples)
        spread = [n for n in a["notes"] if B.SPREAD_PATTERNS[1].fullmatch(n)]
        self.assertEqual(len(spread), 1, a["notes"])
        self.assertTrue(spread[0].startswith("at 64 tokens a decode sample lies "), spread)
        self.assertIn("note: " + spread[0], err)
        st.ps = []
        code, b, err = self.run_speed("osaurus", OSA_MODEL, ollama=oll, osaurus=osa, out=self.tmp / "s.json",
                                      extra=extra)
        self.assertEqual(code, 0, err)
        doc = self.pair(a=a, b=b)
        warned = [w for w in doc["warnings"] if "a decode sample of the first run lies" in w]
        self.assertEqual(len(warned), 1, doc["warnings"])
        self.assertIn("(more than 20%), which the median hides", warned[0])
        self.assertFalse([w for w in doc["warnings"] if "a decode sample of the second run" in w], doc["warnings"])
        text = B.table(doc)
        self.assertEqual(text.count("a decode sample of the first run lies"), 1)
        self.assertNotIn("the first run: at 64 tokens a decode sample", text)

    def test_one_delta_per_two_tokens_gets_no_decode_verdict_from_its_first_and_last_deltas(self):
        # finding 1, the counts: the rerun's Osaurus sent 8 deltas for 16 tokens while its settings said every
        # delta (streamInterval 1). By two answers its decode is still right; a file without them (as the rerun's)
        # is judged from the first delta to the last, so the counts fail every_delta whatever the settings say,
        # decode gets no verdict and prefill keeps its own, flagged by the most the repeat allows
        oll, osa = self.standins(group=2)
        code, doc, a, b, err = self.measured(oll, osa)
        self.assertEqual(code, 0, err)
        rb = b["results"][0]
        self.assertEqual(rb["deltas"], {"uncached": [37, 37], "cached": [7, 7]})
        self.assertEqual(b["runner_settings"]["stream_interval"], 1)
        self.assertTrue(100 * 0.85 <= rb["decode_diff_tps"]["median"] <= 100 * 1.12, rb["decode_diff_tps"])
        self.assertTrue(self.check_of(doc, "every_delta")["held"])
        for r in b["results"]:
            del r["decode_diff_tps"]
        old = self.tmp / "osaurus-without-two-answers.json"
        old.write_text(json.dumps(b), encoding="utf-8")
        out = self.tmp / "pair-old.json"
        code, _o, err = main_of(["combine", "--out", str(out), str(self.tmp / "ollama.json"), str(old)])
        self.assertEqual(code, 1, err)
        doc = json.loads(out.read_text(encoding="utf-8"))
        c = self.check_of(doc, "every_delta")
        self.assertFalse(c["held"], c)
        self.assertIn("the second run at 64 tokens: 37 deltas for 80 tokens an answer", c["detail"])
        self.assertEqual(c["affects"], ["decode"])
        self.assertEqual(self.failed(doc), ["every_delta"])
        row = doc["results"]["by_size"][0]
        self.assertEqual((row["decode_by"], row["decode"]["verdict"]), (B.FIRST_TO_LAST, "not comparable"))
        self.assertEqual(row["prefill"]["verdict"], "slower")
        self.assertEqual(doc["comparable"], {"decode": False, "prefill": True})
        self.assertTrue(any("sent 37 deltas for 80 tokens" in w and "could be up to" in w for w in doc["warnings"]),
                        doc["warnings"])
        self.assertIn("decode at 64 tokens is from the first delta to the last", B.table(doc))

    def test_the_rerun_s_4b_pair_gets_no_decode_verdict_and_flagged_prefill(self):
        # the rerun's 4B numbers (thinking off: 20 and 16 tokens an answer at 1024, 20 and 20 at 8192; Osaurus 8 and
        # 15 deltas an answer), as its run files hold them: before this, both decode verdicts said "faster"
        def rerun(doc, tokens, deltas, actual):
            doc = old_file(doc)
            for r, t, d, n in zip(doc["results"], tokens, deltas, actual):
                r["completion_tokens"] = {"uncached": [t] * 3, "cached": [t] * 3}
                r["content_deltas"], r["actual_prompt_tokens"], r["short_answers"] = d * 6, [n] * 3, 6
            return doc
        a = rerun(run_doc(decode=(73.5, 70.1), prefill=(2908.2, 3094.7), ttft=(275.1, 1962.7), cached=(35.5, 41.9)),
                  (20, 20), (20, 20), (799, 6073))
        b = rerun(run_doc("osaurus", OSA_MODEL, decode=(263.8, 131.3), prefill=(1693.0, 2372.9),
                          ttft=(470.8, 2558.4), cached=(196.7, 245.4)), (16, 20), (8, 15), (797, 6072))
        doc = self.pair(a=a, b=b)
        self.assertEqual(self.failed(doc), ["every_delta", "long_answers"])
        rows = doc["results"]["by_size"]
        self.assertEqual([r["decode"]["verdict"] for r in rows], ["not comparable"] * 2)
        self.assertEqual([(r["prefill"]["ratio"], r["prefill"]["verdict"]) for r in rows],
                         [(0.582, "slower"), (0.767, "slower")])
        flags = [w for w in doc["warnings"] if "could be up to" in w]
        self.assertEqual(len(flags), 2, doc["warnings"])
        self.assertIn("at 1024 tokens the second run sent 8 deltas for 16 tokens an answer", flags[0])
        self.assertIn("up to 72% higher", flags[0])                               # 470.8 / (470.8 - 196.7) - 1
        self.assertIn("up to 11% higher", flags[1])
        text = B.table(doc)
        self.assertIn("| 799 / 797 (asked for 1024) | Prefill |", text)
        self.assertIn("| 6073 / 6072 (asked for 8192) | Prefill |", text)

    def test_most_answers_short_withholds_decode(self):
        # finding 3: answers of 30 tokens of 80 (the rerun's ran 16 to 31 of 128) are timed over too few tokens
        oll, osa = self.standins(completion=30)
        oll.completion = 30
        code, doc, a, b, err = self.measured(oll, osa)
        self.assertEqual(code, 1, err)
        self.assertEqual(self.failed(doc), ["long_answers"])
        self.assertIn("at 64 tokens 2 of 2 first answers in the first run ended before 50% of --max-tokens",
                      self.check_of(doc, "long_answers")["detail"])
        self.assertEqual(doc["comparable"], {"decode": False, "prefill": True})
        self.assertEqual(doc["results"]["by_size"][0]["decode"]["verdict"], "not comparable")
        # the prompt asks for a long answer, so a model runs on to --max-tokens (as the stand-ins above do)
        prompts = [bd["messages"][0]["content"] for bd in oll.chat_bodies()[3:]]
        self.assertTrue(prompts and all(p.endswith(B.INSTRUCTION) for p in prompts))

    def test_a_drafting_runner_warms_up_until_its_rate_settles(self):
        # finding 5: a draft that deepens over the first answers after a load (25, 40, 62 tok/s, then 125): the
        # samples come only once the last four warm-up answers agree and no longer climb, so none depends on the
        # order
        mtp = [{"name": "mtp.fc.weight"}, {"name": "model.layers.0.mlp.weight"}]
        st = StandIn("ollama", tensors=mtp, completion=10 ** 6, climb=[0.04, 0.025, 0.016], step_s=0.008)
        code, doc, err = self.run_speed("ollama", "tiny-model:1b", ollama=self.net.add(st),
                                        extra=["--prompt-tokens", "64", "--runs", "2", "--max-tokens", "24"])
        self.assertEqual(code, 0, err)
        dw = doc["draft_warmup"]
        self.assertEqual((dw["drafting"], dw["settled"]), (True, True), dw)
        self.assertEqual(dw["requests"], 7, dw)                       # the four at 125 tok/s agree at the 7th
        for got, want in zip(dw["decode_tps"], (25.0, 40.0, 62.5, 125.0, 125.0, 125.0, 125.0)):
            self.assertTrue(want * 0.75 <= got <= want * 1.2, dw)
        r = doc["results"][0]
        for v in r["decode_diff_tps"]["samples"]:
            self.assertTrue(125 * 0.75 <= v <= 125 * 1.2, r["decode_diff_tps"])
        self.assertIn("draft warm-up: %d requests" % dw["requests"], err)
        bodies = st.chat_bodies()
        self.assertEqual([bd["max_tokens"] for bd in bodies[3:3 + dw["requests"]]], [24] * dw["requests"])
        self.assertEqual(len(bodies), 1 + 2 + dw["requests"] + 4)
        self.assertEqual(B._draft_cell(doc), "%d requests, settled" % dw["requests"])
        self.assertFalse([n for n in doc["notes"] if B._note_pattern(B.NOTE_DECODE_RISING).fullmatch(n)], doc["notes"])
        # a runner that doesn't draft gets none
        st = StandIn("ollama", completion=10 ** 6, step_s=0.002)
        code, doc, err = self.run_speed("ollama", "tiny-model:1b", ollama=self.net.add(st), out=self.tmp / "p.json",
                                        extra=["--prompt-tokens", "64", "--runs", "2", "--max-tokens", "24"])
        self.assertEqual(code, 0, err)
        self.assertEqual(doc["draft_warmup"], {"drafting": False, "requests": 0, "decode_tps": [], "settled": None})
        self.assertEqual(len(st.chat_bodies()), 1 + 2 + 4)
        self.assertEqual(B._draft_cell(doc), "none (no drafting)")

    def test_a_draft_that_keeps_climbing_isnt_called_settled(self):
        # finding 5, a review's case: a draft whose rate climbs 7.5% a request. Two answers in a row are within 10%
        # of each other from the start, so a rule that stops there stops at the third with the rate still climbing.
        # Settled means the last four agree and the later two are no faster than the earlier two: this one never
        # is, so the warm-up runs to its most, says so, and the samples' own climb is noted as well
        mtp = [{"name": "mtp.fc.weight"}, {"name": "model.layers.0.mlp.weight"}]
        st = StandIn("ollama", tensors=mtp, completion=10 ** 6, climb=[0.01 * 0.93 ** i for i in range(40)])
        code, doc, err = self.run_speed("ollama", "tiny-model:1b", ollama=self.net.add(st),
                                        extra=["--prompt-tokens", "64", "--runs", "3", "--max-tokens", "24"])
        self.assertEqual(code, 0, err)
        dw = doc["draft_warmup"]
        self.assertEqual((dw["drafting"], dw["requests"], dw["settled"]), (True, B.DRAFT_WARMUP_MAX, False), dw)
        self.assertIn(B.NOTE_DRAFT_UNSETTLED % B.DRAFT_WARMUP_MAX, doc["notes"])
        self.assertEqual(B._draft_cell(doc), "%d requests, not settled" % B.DRAFT_WARMUP_MAX)
        rising = [n for n in doc["notes"] if B._note_pattern(B.NOTE_DECODE_RISING).fullmatch(n)]
        self.assertEqual(len(rising), 1, doc["notes"])
        self.assertTrue(rising[0].startswith("at 64 tokens decode rose run after run, by "), rising)
        self.assertIn("note: " + rising[0], err)
        # the rule itself: the rerun's Ollama rates in the order it measured them never settle (it stopped at the
        # third under two in a row), a slow climb never does, a step settles once four agree, and noise settles
        rerun = (35.7, 49.7, 51.5, 45.3, 51.8, 58.0, 47.0, 52.8, 66.1)
        self.assertEqual([n for n in range(1, len(rerun) + 1) if B.draft_settled(list(rerun[:n]))], [])
        for share in (1.03, 1.075):
            ramp = [100 * share ** i for i in range(12)]
            self.assertEqual([n for n in range(1, 13) if B.draft_settled(ramp[:n])], [], share)
        step = [25.0, 40.0, 62.5, 125.0, 125.0, 125.0, 125.0]
        self.assertEqual([n for n in range(1, 8) if B.draft_settled(step[:n])], [7])
        self.assertTrue(B.draft_settled([100.0, 104.0, 97.0, 102.0]))
        self.assertFalse(B.draft_settled([100.0, 104.0, 0.0, 102.0]))
        self.assertFalse(B.draft_settled([100.0, 104.0, None, 102.0]))

    def test_a_runner_whose_drafting_isnt_known_gets_no_warm_up_and_says_so(self):
        # a review's case: speculative decoding unknown is neither on nor off, so the run gets no draft warm-up, a
        # note says why, and the table doesn't claim there was no drafting
        st = StandIn("plain", completion=10 ** 6, step_s=0.002)
        code, doc, err = self.run_speed("other", "tiny-model:1b", base=self.net.add(st), extra=[
            "--prompt-tokens", "64", "--runs", "1", "--max-tokens", "24", "--speculative", "unknown"])
        self.assertEqual(code, 0, err)
        self.assertEqual(doc["speculative"]["value"], "unknown")
        self.assertEqual(doc["draft_warmup"], {"drafting": None, "requests": 0, "decode_tps": [], "settled": None})
        self.assertIn(B.NOTE_DRAFT_UNKNOWN, doc["notes"])
        self.assertEqual(len(st.chat_bodies()), 1 + 2 + 2)
        self.assertEqual(B._draft_cell(doc), "unknown (no warm-up)")
        self.assertEqual(B._draft_cell({}), "-")                                 # a run file from before the warm-up
        pair = self.pair(a=doc, b=copy.deepcopy(doc))
        self.assertIn("| Draft warm-up | unknown (no warm-up) | unknown (no warm-up) |", B.table(pair))
        self.assertIn("the first run: " + B.NOTE_DRAFT_UNKNOWN, B.table(pair))

    def test_an_outlier_sample_is_warned_in_the_run_the_pair_and_the_table(self):
        # finding 7: the third run's prompt took six times as long; its median hides it, the rule names it
        st = StandIn("ollama", model="qwen3.5:4b-nvfp4", first_s=0.05, outlier=(3, 6.0))
        oll, osa = self.net.add(st), self.net.add(StandIn("osaurus", model=OSA_MODEL, first_s=0.05,
                                                          root=self.osaurus_folder(org="mlx-community",
                                                                                   repo="Qwen3.5-4B-nvfp4")))
        extra = ["--prompt-tokens", "64", "--runs", "3", "--max-tokens", "9"]
        code, a, err = self.run_speed("ollama", "qwen3.5:4b-nvfp4", ollama=oll, osaurus=osa,
                                      out=self.tmp / "o.json", extra=extra)
        self.assertEqual(code, 0, err)
        samples = a["results"][0]["uncached"]["prefill_tps"]["samples"]
        self.assertLess(samples[2], 0.5 * min(samples[:2]), samples)
        spread = [n for n in a["notes"] if B.SPREAD_PATTERNS[0].fullmatch(n)]
        self.assertEqual(len(spread), 1, a["notes"])
        self.assertTrue(spread[0].startswith("at 64 tokens a prefill sample lies "), spread)
        self.assertIn("note: " + spread[0], err)
        st.ps = []
        code, b, err = self.run_speed("osaurus", OSA_MODEL, ollama=oll, osaurus=osa, out=self.tmp / "s.json",
                                      extra=extra)
        self.assertEqual(code, 0, err)
        doc = self.pair(a=a, b=b)
        warned = [w for w in doc["warnings"] if "a prefill sample of the first run lies" in w]
        self.assertEqual(len(warned), 1, doc["warnings"])
        self.assertIn("(more than 20%), which the median hides", warned[0])
        text = B.table(doc)
        self.assertEqual(text.count("a prefill sample of the first run lies"), 1)        # a warning, said once
        self.assertNotIn("the first run: at 64 tokens a prefill sample", text)
        self.assertEqual(B.spread_of([425.0, 425.0, 229.0]), (425.0 - 229.0) / 425.0)   # the rerun's 32k outlier
        self.assertIsNone(B.spread_of([1.0]))
        self.assertIsNone(B.spread_of(None))

    def test_prompts_are_sized_in_the_runner_s_own_tokens(self):
        # finding 11: a runner that counts 5.14 characters a token (the rerun's: 1024 asked, 797 sent) gets each
        # size in its own tokens once the two calibration requests have measured it
        st = StandIn("ollama", chars_per_token=5.14, overhead=30)
        code, doc, err = self.run_speed("ollama", "tiny-model:1b", ollama=self.net.add(st),
                                        extra=["--prompt-tokens", "1024,4096", "--runs", "1", "--max-tokens", "9"])
        self.assertEqual(code, 0, err)
        self.assertEqual(doc["prompt_sizing"], {"calibrated": True, "chars": [2047, 8189],
                                                "tokens": [30 + round(2047 / 5.14), 30 + round(8189 / 5.14)]})
        for r in doc["results"]:
            for n in r["actual_prompt_tokens"]:
                self.assertTrue(abs(n - r["target_prompt_tokens"]) <= 0.01 * r["target_prompt_tokens"], (n, r))
        self.assertNotIn(B.NOTE_UNCALIBRATED % 4, doc["notes"])
        # the old sizing, 4 characters a token, falls 19% short on such a runner
        n = 30 + round(len(B.make_prompt(1024, "run0-" + "0" * 36)) / 5.14)
        self.assertTrue(0.75 * 1024 < n < 0.85 * 1024, n)

    def test_the_table_never_claims_a_size_that_wasn_t_sent(self):
        doc = self.pair(a=run_doc(results__0__actual_prompt_tokens=[797] * 3),
                        b=run_doc("osaurus", OSA_MODEL, results__0__actual_prompt_tokens=[799] * 3))
        text = B.table(doc)
        self.assertIn("| 797 / 799 (asked for 1024) | Prefill |", text)
        self.assertIn("| 8192 (8182 / 8182) | Prefill |", text)                   # within 5%: the size stands
        self.assertEqual([w for w in doc["warnings"] if "the prompts were" in w],
                         ["at 1024 tokens the prompts were 797 and 799 tokens as each runner counted them, more than "
                          "5% off the size: the table labels the row by those counts"])


MTP_TENSORS = [{"name": "mtp.fc.weight"}, {"name": "model.layers.0.mlp.weight"}]


def notes_of(text):
    """A table's Notes, in their order, each without its dash."""
    lines = text.splitlines()
    if "Notes:" not in lines:
        return []
    out = []
    for line in lines[lines.index("Notes:") + 1:]:
        if not line.startswith("- "):
            break
        out.append(line[2:])
    return out


@needs_script
class TestHeldStartsAndDraftRises(CombineCase):
    """A held-back start told by each answer's early deltas (a burst split over a few deltas, or sent a delta a token,
    against a start only written faster), the same prompt again's time it holds, the draft warm-up's rule, decode
    that rose in request order after it, and the figure decode's spread is judged on. The stand-ins run on a
    VirtualClock, so each delta comes at the time it was given."""
    CLOCKED = True
    EXTRA = ["--prompt-tokens", "64", "--runs", "2", "--max-tokens", "128"]      # answers of 128 and 32 tokens

    def check_of(self, doc, name):
        return [c for c in doc["checks"] if c["check"] == name][0]

    def held_run(self, **kw):
        # a token every 10 ms (100 tok/s) after a 200 ms prompt, the first 10 tokens held back and then sent at once
        st = StandIn("ollama", completion=10 ** 6, first_s=0.2, step_s=0.01, hold=10, burst_s=0.0, **kw)
        code, doc, err = self.run_speed("ollama", "tiny-model:1b", ollama=self.net.add(st), extra=self.EXTRA)
        self.assertEqual(code, 0, err)
        return doc["results"][0]

    def assert_held_ten(self, r):
        # 10 tokens held back, written in 0.09 s of the 0.29 s to the first token: prefill is 45% higher than it reads
        self.assertEqual(r["repeat_in_hold"], 0)                                 # 10 is under half the repeat's 32
        hb = B.held_back(r)
        self.assertTrue(9 <= hb["tokens"] <= 11, hb)
        flag = B.prefill_flag("first", r)
        held = re.match(r"at 64 tokens the first run's first delta came about (\d+) tokens into its answer", flag or "")
        self.assertTrue(held and 9 <= int(held.group(1)) <= 11, flag)
        share = int(re.search(r"its prefill is about (\d+)% higher than it reads", flag).group(1))
        self.assertTrue(37 <= share <= 55, flag)

    def test_a_held_back_start_split_over_a_few_deltas_is_counted_whole(self):
        # the rerun's shape (about 10 tokens held back on the 27B, in about 2 to 3 deltas): the start goes out as 3
        # deltas of 4, 4 and 2 tokens, then a delta a token, so 121 deltas for 128 tokens. The counts would put at
        # most 8 in the first delta, and prefill 32% low; the start was 10, and the rate says so
        r = self.held_run(burst_group=4)
        self.assertEqual(r["deltas"]["uncached"], [121, 121])
        self.assert_held_ten(r)

    def test_a_held_back_start_sent_as_a_burst_of_a_delta_a_token_is_seen(self):
        # the same start sent as 10 deltas of a token each, at once: the counts say a delta a token, which would
        # clear it; its early deltas show the burst (none a token's time from the one before), so it is counted
        r = self.held_run()
        self.assertEqual(r["deltas"]["uncached"], [128, 128])
        for rate, early in zip(r["decode_diff_tps"]["samples"], r["early_deltas_ms"]["uncached"]):
            self.assertEqual(len(early), B.EARLY_DELTAS)
            # the first delta and the 9 sent with it
            self.assertEqual(B.burst_len(early, rate), 9, early)
        self.assert_held_ten(r)

    def test_a_start_only_written_faster_isnt_held_back(self):
        # a review's stream: 256 deltas for 256 tokens, the first 64 written twice as fast as the rest (200 tok/s,
        # then 100). By the rate alone its start reaches about half the repeat's answer of 64, as a burst would; its
        # early deltas, 5 ms apart where a token takes 10, are no burst, so nothing was held back: decode by two
        # answers is read (the rest's 100 tok/s), every_delta holds and prefill gets no warning
        st = StandIn("ollama", completion=10 ** 6, first_s=0.1, step_s=0.01, head=(64, 0.005))
        code, doc, err = self.run_speed("ollama", "tiny-model:1b", ollama=self.net.add(st),
                                        extra=["--prompt-tokens", "64", "--runs", "1", "--max-tokens", "256"])
        self.assertEqual(code, 0, err)
        r = doc["results"][0]
        self.assertEqual((r["deltas"], r["repeat_in_hold"]), ({"uncached": [256], "cached": [64]}, 0))
        rate = r["decode_diff_tps"]["samples"][0]
        self.assertTrue(100 * 0.9 <= rate <= 100 * 1.1, r["decode_diff_tps"])
        self.assertEqual(B.burst_len(r["early_deltas_ms"]["uncached"][0], rate), 0)
        self.assertFalse([n for n in doc["notes"] if "held back" in n], doc["notes"])
        self.assertIsNone(B.prefill_flag("first", r))
        pair = self.pair(a=doc, b=copy.deepcopy(doc))
        self.assertTrue(self.check_of(pair, "every_delta")["held"], self.check_of(pair, "every_delta"))
        self.assertFalse([w for w in pair["warnings"] if "held back" in w or "can't be read" in w], pair["warnings"])
        # the same file without its early deltas, as before they were kept, where the rate alone withheld decode:
        # still withheld, conservatively, and said as what it is, a start the runner may have held back
        old = copy.deepcopy(doc)
        for res in old["results"]:
            del res["early_deltas_ms"]
            res["repeat_in_hold"], res["decode_diff_tps"] = 1, {"median": None, "samples": [None]}
        self.assertEqual((B.hold_unsure(old["results"][0]), B.hold_unsure(r)), (True, False))
        pair = self.pair(a=old, b=doc)
        c = self.check_of(pair, "every_delta")
        self.assertFalse(c["held"], c)
        self.assertIn("the first run at 64 tokens may have held back the start of 1 of its 1 answers as far as its "
                      "repeat's answer (64 tokens) or further (it sent a delta a token, and the file keeps no early "
                      "deltas to tell a burst from a start written faster)", c["detail"])
        flags = [w for w in pair["warnings"] if "held back" in w]
        self.assertEqual(len(flags), 1, pair["warnings"])
        self.assertTrue(flags[0].startswith("at 64 tokens the first run may have held back the start of its answers "
                                            "as far as its repeat's answer or further"), flags[0])
        self.assertIn("so its prefill can't be read", flags[0])
        self.assertTrue(B.prefill_unreadable(old["results"][0]))
        self.assertTrue(B.known_note(B.NOTE_REPEAT_MAYBE_IN_HOLD % (64, 64)))

    def test_repeat_in_hold_tells_a_burst_from_a_fast_start_by_the_early_deltas(self):
        # an answer of 256 tokens, a delta each, whose span at 100 tok/s puts 41 tokens at or before its first delta
        # by the rate alone (half the repeat's 64 is 31.5)
        long = {"completion_tokens": 256, "content_deltas": 256, "reasoning_deltas": 0, "span_ms": 2150.0}
        short = {"completion_tokens": 64, "content_deltas": 64, "reasoning_deltas": 0, "span_ms": 0.0}
        fast = [5.0 * i for i in range(1, 17)]                  # a delta every 5 ms where a token takes 10: no burst
        burst = [0.01 * i for i in range(1, 17)]                # 16 more within a fraction of a millisecond
        brief = [0.01, 0.02, 0.03] + [10.0 * i for i in range(1, 14)]   # a burst of 4 deltas, then a token each
        for early, held in ((fast, False), (burst, True), (brief, False), ([], True), (None, True)):
            self.assertEqual(B.repeat_in_hold(dict(long, early_ms=early), short, rate=100.0), held, early)
        self.assertEqual(B.held_tokens(256, 256, 2150.0, 100.0, fast), (1.0, True))
        self.assertEqual(B.held_tokens(256, 256, 2150.0, 100.0, brief), (4.0, True))
        self.assertEqual(B.held_tokens(256, 256, 2150.0, 100.0, burst), (41.0, True))
        self.assertEqual(B.held_tokens(256, 256, 2150.0, 100.0, []), (41.0, False))
        self.assertEqual(B.held_tokens(256, 250, 2150.0, 100.0, fast), (41.0, True))   # a quick run: not capped
        self.assertIsNone(B.burst_len([], 100.0))
        self.assertIsNone(B.burst_len(fast, None))

    def test_a_first_delta_that_came_alone_is_counted_by_the_deltas(self):
        # the shape seen from Osaurus 1.0.16 on a real 4B: 256 tokens in 248 deltas, the later ones a token each about
        # 11.8 ms apart, the two-answer rate 83.2 tok/s and a span of 2916 ms. The rate alone puts 13 tokens at or
        # before the first delta; the counts say the first carried 9, and with the deltas at the token pace that is it
        paced_ = [11.8 * i for i in range(1, 17)]
        k, known = B.held_tokens(256, 248, 2916.0, 83.235, paced_)
        self.assertEqual((k, known), (9.0, True))
        self.assertTrue(B.paced(paced_, 83.235))
        # a quick run of deltas after the first (a held-back start flushed at twice the token pace): the rate decides
        quick = [6.0 * i for i in range(1, 17)]
        self.assertFalse(B.paced(quick, 83.235))
        self.assertAlmostEqual(B.held_tokens(256, 248, 2916.0, 83.235, quick)[0], 256 - 83.235 * 2.916, places=6)
        # a stream that merges a token into the next now and then, as Ollama does with thinking on (256 tokens in 219
        # deltas), held nothing back: the rate says about 1, and the counts' 38 doesn't raise it
        merged = [13.2, 26.7, 54.8, 68.5, 96.0, 109.3, 123.2, 137.0, 150.3, 164.4, 206.5, 234.0, 247.9, 261.7]
        k, _ = B.held_tokens(256, 219, 3576.0, 71.3, merged)
        self.assertLess(k, 2.0)
        self.assertTrue(B.paced(merged, 71.3))                  # paced, so capped, and the cap is the larger
        # too few early deltas to tell the pace: the rate decides
        self.assertFalse(B.paced(paced_[:3], 83.235))
        self.assertFalse(B.paced(paced_, None))

    def test_a_held_start_also_shows_in_the_same_prompt_again(self):
        # at 8192 tokens a stream of two tokens a delta came about 5 tokens in, written in 0.10 s of the 4 s to its
        # first token: prefill reads 2.6% low, within the margin, but the same prompt again took 0.12 s in all
        doc = run_doc("osaurus", OSA_MODEL)
        res = doc["results"][1]                                 # 8192 tokens: 40 tok/s, 4 s to the first token
        res["deltas"]["uncached"] = [64] * 3
        res["span_ms"]["uncached"] = [3075.0] * 3               # (128 - 5) tokens at 40 tok/s
        flag = B.prefill_flag("second", res)
        self.assertEqual(flag, "at 8192 tokens the second run's first delta came about 5 tokens into its answer: its "
                               "time to the first token includes about 0.10 s of writing, which leaves its prefill "
                               "no more than 5% low, but the same prompt again's time to the first token (0.12 s) "
                               "includes about the same")
        self.assertFalse(B.prefill_unreadable(res))
        self.assertIn(flag, self.pair(b=doc)["warnings"])
        self.assertIsNone(B.prefill_flag("second", run_doc("osaurus", OSA_MODEL)["results"][1]))   # nothing held

    def test_the_draft_warm_up_settles_only_with_no_measurable_rise(self):
        # a climb of 2% a request, and the review's replay (150.8, 154.3, 158.0 and 161.4 tok/s, 2.4% a request,
        # whose later half within 5% of the earlier was called settled), never settle; neither does the rerun's own
        # sequence; a steady rate with up to 3% of noise a request settles within a few requests
        for share in (1.02, 1.024):
            ramp = [100 * share ** i for i in range(B.DRAFT_WARMUP_MAX)]
            self.assertEqual([n for n in range(1, len(ramp) + 1) if B.draft_settled(ramp[:n])], [], share)
        self.assertFalse(B.draft_settled([150.8, 154.3, 158.0, 161.4]))
        rerun = (35.7, 49.7, 51.5, 45.3, 51.8, 58.0, 47.0, 52.8, 66.1)
        self.assertEqual([n for n in range(1, len(rerun) + 1) if B.draft_settled(list(rerun[:n]))], [])
        first = []
        for seed in range(50):
            rnd = random.Random(seed)
            rates = [100 * (1 + rnd.uniform(-0.03, 0.03)) for _ in range(B.DRAFT_WARMUP_MAX)]
            first.append(next((n for n in range(1, len(rates) + 1) if B.draft_settled(rates[:n])), None))
        self.assertTrue(all(n is not None and n <= 6 for n in first), first)
        self.assertGreaterEqual(first.count(B.DRAFT_SETTLE_WINDOW), 40, first)
        self.assertEqual((B.trend([1.0, 2.0, 3.0, 4.0]), B.trend([5.0] * 4), B.trend([4.0, 3.0, 2.0, 1.0])),
                         (1.0, 0.0, -1.0))

    def test_decode_that_rose_after_the_draft_warm_up_is_a_warning(self):
        # a drafting runner whose warm-up settles at 100 tok/s over four requests, and whose samples then decode 43%
        # faster: the first sample against the warm-up's last request
        st = StandIn("ollama", tensors=MTP_TENSORS, completion=10 ** 6, climb=[0.01] * 4, step_s=0.007)
        code, doc, err = self.run_speed("ollama", "tiny-model:1b", ollama=self.net.add(st),
                                        extra=["--prompt-tokens", "64", "--runs", "1", "--max-tokens", "24"])
        self.assertEqual(code, 0, err)
        self.assertEqual((doc["draft_warmup"]["requests"], doc["draft_warmup"]["settled"]), (4, True))
        rises = B.decode_rises(doc)
        self.assertEqual([r[:3] for r in rises], [("warm-up", 64, None)])
        self.assertTrue(0.3 <= rises[0][3] <= 0.6, rises)
        self.assertIn("note: at 64 tokens this run's first sample decoded ", err)
        pair = self.pair(a=doc, b=copy.deepcopy(doc))
        warned = [w for w in pair["warnings"] if "faster than the last request of its draft warm-up" in w]
        self.assertEqual(len(warned), 2, pair["warnings"])
        self.assertTrue(warned[0].startswith("at 64 tokens the first run's first sample decoded "), warned[0])
        self.assertIn(warned[0], B.table(pair))
        # the warm-up and the first size alike, the next size 43% faster, though a longer prompt decodes no faster
        st = StandIn("ollama", tensors=MTP_TENSORS, completion=10 ** 6, climb=[0.01] * 6, step_s=0.007)
        code, doc, err = self.run_speed("ollama", "tiny-model:1b", ollama=self.net.add(st), out=self.tmp / "sizes.json",
                                        extra=["--prompt-tokens", "64,128", "--runs", "1", "--max-tokens", "24"])
        self.assertEqual(code, 0, err)
        rises = B.decode_rises(doc)
        self.assertEqual([r[:3] for r in rises], [("size", 128, 64)])
        self.assertIn("note: this run decoded ", err)
        warned = [w for w in self.pair(a=doc, b=copy.deepcopy(doc))["warnings"] if "the size before it" in w]
        self.assertEqual(len(warned), 2, warned)
        self.assertTrue(warned[0].startswith("the first run decoded ") and " faster at 128 tokens than at 64 tokens"
                        in warned[0], warned[0])
        # a runner that doesn't draft, with the same climb: neither
        st = StandIn("ollama", completion=10 ** 6, climb=[0.01] * 2, step_s=0.007)
        code, doc, err = self.run_speed("ollama", "tiny-model:1b", ollama=self.net.add(st), out=self.tmp / "p.json",
                                        extra=["--prompt-tokens", "64,128", "--runs", "1", "--max-tokens", "24"])
        self.assertEqual(code, 0, err)
        self.assertEqual(doc["draft_warmup"]["drafting"], False)
        self.assertEqual(B.decode_rises(doc), [])
        self.assertNotIn("decoded ", err)

    def test_a_rise_is_read_only_where_decode_can_be_read(self):
        # a drafting run file from before the two answers, decode from the first delta to the last 105 tok/s at 1024
        # tokens and 141 at 8192 (the rerun's DFlash 2 Osaurus): with a delta a token that is a rise, but where its
        # answers sent fewer deltas than tokens a held-back start inflates the shorter answers' figure more, and the
        # rise isn't read
        doc = old_file(run_doc("osaurus", OSA_MODEL, decode=(104.9, 141.0), speculative__value="on",
                               draft_head__kind="dflash2"))
        self.assertEqual([r[:3] for r in B.decode_rises(doc)], [("size", 8192, 1024)])
        self.assertEqual(B.decode_rises(old_file(run_doc("osaurus", OSA_MODEL, decode=(104.9, 141.0),
                                                         speculative__value="on", draft_head__kind="dflash2"),
                                                 short=8)), [])
        self.assertEqual(B.decode_rises(dict(doc, speculative={"value": "off"})), [])           # no draft, no rise

    def test_a_shorter_prompt_measured_after_a_longer_one_is_no_rise(self):
        # sizes given longest first, a drafting runner that decodes 55.8 tok/s at 8192 tokens and 68.8 at 1024 (the
        # rerun's DFlash 2 Ollama, in the other order): a shorter prompt may simply decode faster, so no warning;
        # the same rates in ascending order with the longer prompt faster still are one
        doc = run_doc(decode=(55.8, 68.8), sizes=(8192, 1024), speculative__value="on", draft_head__kind="dflash2")
        self.assertEqual(B.decode_rises(doc), [])
        self.assertEqual([w for w in self.pair(a=doc, b=copy.deepcopy(doc))["warnings"] if "the size before it" in w],
                         [])
        doc = run_doc(decode=(55.8, 68.8), sizes=(1024, 8192), speculative__value="on", draft_head__kind="dflash2")
        self.assertEqual([r[:3] for r in B.decode_rises(doc)], [("size", 8192, 1024)])

    def test_only_a_runner_that_drafts_gets_the_note_that_decode_rose_run_after_run(self):
        # a runner that doesn't draft whose decode rises run after run (100, 111 and 125 tok/s): no draft to blame,
        # so no note and no warning. The same climb in a drafting runner's samples, after a warm-up that settled:
        # the note in the run, and once in the table, as the pair's warning
        climb = [0.01, 0.01, 0.009, 0.009, 0.008, 0.008]
        extra = ["--prompt-tokens", "64", "--runs", "3", "--max-tokens", "24"]
        st = StandIn("ollama", completion=10 ** 6, climb=climb)
        code, doc, err = self.run_speed("ollama", "tiny-model:1b", ollama=self.net.add(st), extra=extra)
        self.assertEqual(code, 0, err)
        self.assertEqual(doc["draft_warmup"]["drafting"], False)
        self.assertIsNotNone(B.decode_rising(doc["results"][0]["decode_diff_tps"]["samples"]))   # the climb is there
        rising = B._note_pattern(B.NOTE_DECODE_RISING)
        self.assertFalse([n for n in doc["notes"] if rising.fullmatch(n)], doc["notes"])
        self.assertNotIn("rose run after run", err)
        self.assertFalse([w for w in self.pair(a=doc, b=copy.deepcopy(doc))["warnings"] if "rose" in w])
        st = StandIn("ollama", tensors=MTP_TENSORS, completion=10 ** 6, climb=[0.01] * 4 + climb)
        code, doc, err = self.run_speed("ollama", "tiny-model:1b", ollama=self.net.add(st), out=self.tmp / "d.json",
                                        extra=extra)
        self.assertEqual(code, 0, err)
        self.assertEqual((doc["draft_warmup"]["requests"], doc["draft_warmup"]["settled"]), (4, True))
        notes = [n for n in doc["notes"] if rising.fullmatch(n)]
        self.assertEqual(len(notes), 1, doc["notes"])
        pair = self.pair(a=doc, b=copy.deepcopy(doc))
        warned = [w for w in pair["warnings"] if "decode rose run after run" in w]
        self.assertEqual(len(warned), 2, pair["warnings"])
        self.assertTrue(warned[0].startswith("at 64 tokens the first run's decode rose run after run, by "), warned)
        text = B.table(pair)
        self.assertEqual(text.count("decode rose run after run"), 2, text)       # once a run, as a warning
        self.assertNotIn("the first run: " + notes[0], text)

    def test_decode_spread_is_judged_on_the_figure_that_is_judged(self):
        # from the first delta to the last one run's sample spreads (its held-back start grew: 100, 100 and 70
        # tok/s) while decode by two answers held steady: no decode spread. The reverse, one run's repeat answer
        # slowed, so its two answers read 146 tok/s against 100 while its first answer's own rate held: a spread
        steady = run_doc(sizes=(1024,), decode=(100.0, 100.0))
        steady["results"][0]["uncached"]["decode_tps"]["samples"] = [100.0, 100.0, 70.0]
        moved = run_doc(sizes=(1024,), decode=(100.0, 100.0))
        moved["results"][0]["decode_diff_tps"]["samples"] = [100.0, 100.0, 146.0]
        self.assertEqual(B.spread_notes(steady["results"][0]), [])
        self.assertEqual(B.spread_notes(moved["results"][0]), [B.NOTE_SPREAD_DECODE % (1024, 46, 20)])
        pair = self.pair(a=steady, b=moved)
        spread = [w for w in pair["warnings"] if "a decode sample of the" in w]
        self.assertEqual(len(spread), 1, pair["warnings"])
        self.assertTrue(spread[0].startswith("at 1024 tokens a decode sample of the second run lies 46% "), spread)


# ------------------------------------------------------------------ the command line and the grammar


# ------------------------------------------------------------------ the kit's records: the weights flag, free disk, a
# pair planned for prefill only, the drafter Osaurus's settings name, and Osaurus's own speed figure

FREE_DISK_GB = B.free_disk_gb if B else None        # the real reading, taken before any test patches it
REVISION = "0123456789abcdef0123456789abcdef01234567"
WEIGHTS = "ab" * 32
NVFP4_27B = ("qwen3.8:27b-mlx", "mlx-community/Qwen3.8-27B-nvfp4")
MTP_HEAD = {"kind": "mtp", "count": 15, "source": "mtp tensors in Ollama's /api/show"}


@needs_script
class TestKitRecords(CombineCase):
    def osaurus(self, **kw):
        return StandIn("osaurus", model=OSA_MODEL,
                       root=self.osaurus_folder(org="mlx-community", repo="Qwen3.5-4B-nvfp4"), **kw)

    def drafter_config(self, folder, **extra):
        cfg = dict({"architectures": ["DFlash2DraftModel"], "dtype": "bfloat16", "model_type": "standin"}, **extra)
        (folder / "config.json").write_text(json.dumps(cfg), encoding="utf-8")

    # -------------------------------------------------------------- --same-weights against what the script knows
    def test_a_same_weights_flag_against_what_the_script_knows_is_refused(self):
        matched = run_doc("osaurus", OSA_MODEL)            # with run_doc()'s Ollama tag: the 4B matched pair
        other = run_doc("osaurus", NVFP4_27B[1])           # from another matched pair
        digest = {"model__digest": "abcdef012345"}
        for a, b, same, why in ((run_doc(), matched, "no", "a matched pair, qwen3.5-4b-nvfp4"),
                                (run_doc(), other, "yes", "different matched pairs"),
                                (run_doc(), run_doc(), "no", "the same model id on the same runner"),
                                (run_doc(model="x:1", **digest), run_doc(model="y:1", **digest), "no",
                                 "the same Ollama digest")):
            with self.assertRaises(B.Usage) as cm:
                self.pair(a=a, b=b, same=same)
            self.assertIn("--same-weights %s contradicts" % same, str(cm.exception))
            self.assertIn(why, str(cm.exception))
        agree = self.pair(b=matched, same="yes")           # a flag that agrees is taken, and recorded
        self.assertEqual((self.failed(agree), agree["same_weights_declared"]), ([], "yes"))
        unknown = run_doc("osaurus", "org/unknown-model")  # and it decides for models the script can't tell
        self.assertEqual(self.failed(self.pair(b=unknown, same="no")), ["same_weights"])
        out = self.tmp / "cli.json"
        code, _o, err = main_of(["combine", "--same-weights", "no", "--out", str(out), self.put(run_doc()),
                                 self.put(matched)])
        self.assertEqual(code, 2, err)
        self.assertIn("usage: --same-weights no contradicts", err)
        self.assertFalse(out.exists())
        # a pair file from before, holding the contradiction: still tabled, and the table says so
        doc = self.pair(b=matched)
        old = self.tmp / "old-pair.json"
        old.write_text(json.dumps(dict(doc, same_weights_declared="no")), encoding="utf-8")
        code, text, err = main_of(["table", str(old)])
        self.assertEqual(code, 0, err)
        self.assertIn("combined with --same-weights no, which this script's own rules contradict", text)
        self.assertNotIn("own rules contradict", B.table(doc))

    # -------------------------------------------------------------- a pair planned for prefill only
    def test_the_27b_nvfp4_pair_is_prefill_only_as_planned_and_exits_4(self):
        # as the 27B NVFP4 pair runs: Ollama's copy drafts with its MTP head, the MLX copy has none
        ollama = run_doc(model=NVFP4_27B[0], draft_head=dict(MTP_HEAD), speculative__value="on")
        osaurus = run_doc("osaurus", NVFP4_27B[1])
        doc = self.pair(a=ollama, b=osaurus)
        self.assertEqual(self.failed(doc), ["same_draft_head", "same_speculative"])
        self.assertEqual(doc["planned_prefill_only"], "qwen3.8-27b-nvfp4")
        self.assertEqual((doc["verdict"], doc["comparable"]), ("not comparable", {"decode": False, "prefill": True}))
        self.assertIn(doc["results"]["overall"]["prefill"]["verdict"], ("faster", "about as fast", "slower"))
        self.assertIn("prefill only, as planned: the matched pair qwen3.8-27b-nvfp4", B.table(doc))
        # the Notes start with the same weights, as the rules' step 1 checks, and say the planned outcome too
        notes = notes_of(B.table(doc))
        self.assertTrue(notes[0].startswith("same weights: a matched pair, qwen3.8-27b-nvfp4"), notes)
        self.assertTrue([n for n in notes[1:] if n.startswith("prefill only, as planned: the matched pair "
                                                               "qwen3.8-27b-nvfp4")], notes)
        out = self.tmp / "planned.json"
        code, _o, err = main_of(["combine", "--out", str(out), self.put(ollama), self.put(osaurus)])
        self.assertEqual(code, 4, err)
        self.assertIn("prefill only, as the matched pair qwen3.8-27b-nvfp4 plans (exit 4)", err)
        self.assertTrue(out.exists())
        # a check that touches prefill failed as well (thinking, as a run with thinking on fails it): a failure
        thought = run_doc("osaurus", NVFP4_27B[1], thinking__seen=True)
        self.assertIsNone(self.pair(a=ollama, b=thought)["planned_prefill_only"])
        code, _o, err = main_of(["combine", "--out", str(self.tmp / "thought.json"), self.put(ollama),
                                 self.put(thought)])
        self.assertEqual(code, 1, err)
        self.assertNotIn("exit 4", err)
        self.assertNotIn("not prefill only", err)
        # a pair meant to compare both measures, with a draft mismatch: a failure
        drafting = run_doc("osaurus", OSA_MODEL, draft_head=dict(MTP_HEAD), speculative__value="on")
        self.assertIsNone(self.pair(b=drafting)["planned_prefill_only"])
        code, _o, err = main_of(["combine", "--out", str(self.tmp / "4b.json"), self.put(run_doc()),
                                 self.put(drafting)])
        self.assertEqual(code, 1, err)
        self.assertNotIn("not prefill only", err)
        # the 27B NVFP4 pair with both drafting alike holds every check: comparable, exit 0, and nothing planned
        alike = run_doc("osaurus", NVFP4_27B[1], draft_head=dict(MTP_HEAD), speculative__value="on")
        code, _o, err = main_of(["combine", "--out", str(self.tmp / "alike.json"), self.put(ollama),
                                 self.put(alike)])
        self.assertEqual(code, 0, err)
        doc = json.loads((self.tmp / "alike.json").read_text(encoding="utf-8"))
        self.assertEqual((self.failed(doc), doc["planned_prefill_only"]), ([], None))
        self.assertNotIn("as planned", B.table(doc))
        # on a stream like Osaurus's the checks on its deltas and its answers' length fail as well, as on the rerun's
        # files: both touch decode only, so still as planned, exit 4
        grouped = run_doc("osaurus", NVFP4_27B[1])
        for r in grouped["results"]:
            r["completion_tokens"]["uncached"] = [40] * 3          # under half of --max-tokens
        grouped = old_file(grouped, short=8)                       # 32 deltas for 40 tokens an answer
        grouped["settings"].update(prompt="story", repeat_max_tokens=32)
        doc = self.pair(a=ollama, b=grouped)
        self.assertEqual(self.failed(doc), ["same_draft_head", "same_speculative", "every_delta", "long_answers"])
        self.assertEqual(doc["planned_prefill_only"], "qwen3.8-27b-nvfp4")
        self.assertTrue([w for w in doc["warnings"] if "could be up to" in w], doc["warnings"])  # bounded: read
        code, _o, err = main_of(["combine", "--out", str(self.tmp / "grouped.json"), self.put(ollama),
                                 self.put(grouped)])
        self.assertEqual(code, 4, err)

    def test_a_planned_prefill_only_pair_whose_prefill_cant_be_read_exits_1(self):
        # the 27B NVFP4 pair where every failed check touches decode only, but a held-back stream leaves Osaurus's
        # prefill at the 1024-token size with no reading: its warning says so, and the pair isn't as planned
        ollama = run_doc(model=NVFP4_27B[0], draft_head=dict(MTP_HEAD), speculative__value="on")
        in_hold = run_doc("osaurus", NVFP4_27B[1], results__0__repeat_in_hold=1)   # held back as far as the repeat
        past_ttft = run_doc("osaurus", NVFP4_27B[1])           # 120 tokens held back at 50 tok/s: past its 0.5 s
        setp(past_ttft, "results.0.span_ms.uncached", [160.0] * 3)
        setp(past_ttft, "results.0.deltas.uncached", [8] * 3)
        unbounded = run_doc("osaurus", NVFP4_27B[1])           # a file from before the two answers, whose repeat
        unbounded = old_file(unbounded, short=8)                # came no sooner than the first answer
        unbounded["settings"].update(prompt="story", repeat_max_tokens=32)
        setp(unbounded, "results.0.cached_ttft_ms.median", 600.0)
        for name, osaurus, failed, words in (
                ("in-hold", in_hold, ["same_draft_head", "same_speculative", "every_delta"], "can't be read"),
                ("past-ttft", past_ttft, ["same_draft_head", "same_speculative"], "can't be read"),
                ("unbounded", unbounded, ["same_draft_head", "same_speculative", "every_delta"],
                 "can't be bounded")):
            doc = self.pair(a=ollama, b=osaurus)
            self.assertEqual(self.failed(doc), failed, name)
            self.assertTrue(any(words in w and w.startswith("at 1024 tokens the second") for w in doc["warnings"]),
                            (name, doc["warnings"]))
            self.assertIsNone(doc["planned_prefill_only"], name)
            self.assertNotIn("as planned", B.table(doc), name)
            self.assertTrue(B.prefill_unreadable(osaurus["results"][0]), name)
            self.assertFalse(B.prefill_unreadable(osaurus["results"][1]), name)
            code, _o, err = main_of(["combine", "--out", str(self.tmp / ("%s.json" % name)), self.put(ollama),
                                     self.put(osaurus)])
            self.assertEqual(code, 1, (name, err))
            self.assertNotIn("exit 4", err, name)
            self.assertIn("; not prefill only as the matched pair qwen3.8-27b-nvfp4 plans, since a run's prefill "
                          "can't be read at some size (the warnings say where)", err, name)
        # prefill_unreadable says what prefill_flag's words say, for every size of every run file in this class
        for res in [r for d in (ollama, in_hold, past_ttft, unbounded) for r in d["results"]]:
            flag = B.prefill_flag("second", res) or ""
            self.assertEqual(B.prefill_unreadable(res), "can't be read" in flag or "can't be bounded" in flag, flag)

    def test_the_27b_nvfp4_pair_held_back_as_far_as_the_repeat_exits_1(self):
        # a review's replay, by stand-ins: Ollama's 27B drafts with its MTP head, the plain Osaurus holds back the
        # first 30 tokens of its answers, past the repeat's whole answer of 20, then sends them a millisecond apart.
        # Every failed check touches decode only, but Osaurus's prefill can't be read: exit 1, not 4
        self.clocked()
        extra = ["--prompt-tokens", "64", "--runs", "1", "--max-tokens", "80"]
        mtp = [{"name": "mtp.layers.0.mlp.down_proj.weight", "type": "nvfp4", "shape": [8, 8]},
               {"name": "model.layers.0.mlp.down_proj.weight", "type": "nvfp4", "shape": [8, 8]}]
        oll = StandIn("ollama", model=NVFP4_27B[0], tensors=mtp, completion=10 ** 6, step_s=0.005, first_s=0.2)
        osa = StandIn("osaurus", model=NVFP4_27B[1], completion=10 ** 6, step_s=0.01, first_s=0.2, hold=30,
                      burst_s=0.001, group=2, settings={"generation": {"streamInterval": 1}, "mtp": {"mode": "off"}},
                      root=self.osaurus_folder(org="mlx-community", repo="Qwen3.8-27B-nvfp4"))
        ob, sb = self.net.add(oll), self.net.add(osa)
        first, second, pair = (self.tmp / n for n in ("ollama.json", "osaurus.json", "pair.json"))
        code, a, err = self.run_speed("ollama", NVFP4_27B[0], ollama=ob, osaurus=sb, out=first, extra=extra)
        self.assertEqual(code, 0, err)
        self.assertEqual((a["draft_head"]["kind"], a["speculative"]["value"]), ("mtp", "on"))
        oll.ps = []
        code, b, err = self.run_speed("osaurus", NVFP4_27B[1], ollama=ob, osaurus=sb, out=second, extra=extra)
        self.assertEqual(code, 0, err)
        self.assertEqual(b["results"][0]["repeat_in_hold"], 1)
        code, _o, err = main_of(["combine", "--out", str(pair), str(first), str(second)])
        doc = json.loads(pair.read_text(encoding="utf-8"))
        self.assertEqual(self.failed(doc), ["same_draft_head", "same_speculative", "every_delta"])
        self.assertTrue([w for w in doc["warnings"] if "second run held back the start of its answers" in w and
                         "can't be read" in w], doc["warnings"])
        self.assertIsNone(doc["planned_prefill_only"])
        self.assertEqual(code, 1, err)
        self.assertNotIn("exit 4", err)

    # -------------------------------------------------------------- free disk
    def test_too_little_free_disk_is_refused_before_anything_is_sent(self):
        st = StandIn("ollama")
        self.free_gb[:] = [B.DISK_FREE_FLOOR_GB - 1]
        code, doc, err = self.run_speed("ollama", "tiny-model:1b", ollama=self.net.add(st))
        self.assertEqual((code, doc), (3, None), err)
        self.assertIn("refused: this Mac has %d GB of free disk" % (B.DISK_FREE_FLOOR_GB - 1), err)
        self.assertIn("nothing was sent", err)
        self.assertEqual(st.requests, [])
        for free, noted in ((B.DISK_FREE_FLOOR_GB, True), (B.DISK_FREE_WARN_GB - 1, True),
                            (B.DISK_FREE_WARN_GB, False), (None, False)):
            self.free_gb[:] = [free]
            code, doc, err = self.run_speed("ollama", "tiny-model:1b", ollama=self.net.add(st),
                                            out=self.tmp / ("run-%s.json" % free))
            self.assertEqual(code, 0, err)
            self.assertEqual(doc["disk_free_gb"], {"start": free, "end": free})
            self.assertEqual(any(n.startswith("the Mac had %s GB of free disk" % free) for n in doc["notes"]), noted,
                             free)
            self.assertNotIn("Clear SSD Cache", err)         # an Ollama run gets no word about Osaurus's cache

    def test_an_osaurus_run_ends_saying_how_to_clear_its_ssd_cache(self):
        self.free_gb[:] = [72, 50]                         # settings that can't be read: the cache may be on
        code, doc, err = self.run_speed("osaurus", OSA_MODEL, osaurus=self.net.add(self.osaurus()))
        self.assertEqual(code, 0, err)
        self.assertEqual(doc["disk_free_gb"], {"start": 72, "end": 50})
        fell = [n for n in doc["notes"] if "fell by" in n]
        self.assertEqual(fell, ["free disk fell by 22 GB during the run; Osaurus's SSD cache keeps what it cached "
                                "of each prompt on disk"])
        self.assertTrue(B.known_note(fell[0]))
        last = err.strip().splitlines()[-1]
        self.assertIn("note: Osaurus keeps what it caches of each prompt on disk", last)
        self.assertIn("free disk went from 72 to 50 GB during this run", last)
        self.assertIn("Server Settings, and under Cache click Clear SSD Cache", last)
        self.assertIn("the second run: free disk fell by 22 GB", B.table(self.pair(b=doc)))
        # the cache on and free disk that didn't fall: the closing line, no note
        self.free_gb[:] = [80]
        on = self.osaurus(settings={"cache": {"blockDisk": {"enabled": True}}})
        code, doc, err = self.run_speed("osaurus", OSA_MODEL, osaurus=self.net.add(on), out=self.tmp / "r2.json")
        self.assertEqual(code, 0, err)
        self.assertIs(doc["runner_settings"]["ssd_cache"], True)
        self.assertIn("Clear SSD Cache", err.strip().splitlines()[-1])
        self.assertFalse(any("fell by" in n for n in doc["notes"]))
        # the cache off: neither
        self.free_gb[:] = [72, 50]
        off = self.osaurus(settings={"cache": {"blockDisk": {"enabled": False}}})
        code, doc, err = self.run_speed("osaurus", OSA_MODEL, osaurus=self.net.add(off), out=self.tmp / "r3.json")
        self.assertEqual(code, 0, err)
        self.assertIs(doc["runner_settings"]["ssd_cache"], False)
        self.assertNotIn("Clear SSD Cache", err)
        self.assertFalse(any("fell by" in n for n in doc["notes"]))

    def test_an_osaurus_run_that_fails_once_it_has_sent_still_says_how_to_clear_its_ssd_cache(self):
        # the warm-up answered, then every request failed: what was sent may be cached on disk, so the line comes
        # all the same, before the failure; a run refused before anything was sent gets none
        self.free_gb[:] = [72, 70]
        st = self.osaurus(fail_after=1)
        code, doc, err = self.run_speed("osaurus", OSA_MODEL, osaurus=self.net.add(st))
        self.assertEqual((code, doc), (1, None), err)
        self.assertIn("failed: no run gave a measurement", err)
        notes = [line for line in err.splitlines() if "Clear SSD Cache" in line]
        self.assertEqual(len(notes), 1, err)
        self.assertIn("free disk went from 72 to 70 GB during this run", notes[0])
        self.free_gb[:] = [B.DISK_FREE_FLOOR_GB - 1]
        st = self.osaurus()
        code, doc, err = self.run_speed("osaurus", OSA_MODEL, osaurus=self.net.add(st), out=self.tmp / "r2.json")
        self.assertEqual((code, doc), (3, None), err)
        self.assertEqual(st.chat_bodies(), [])
        self.assertNotIn("Clear SSD Cache", err)
        # a warm-up that failed (a 500): the runner answered nothing, so nothing it was sent is cached: no line
        self.free_gb[:] = [72, 70]
        st = self.osaurus(fail_after=0)
        code, doc, err = self.run_speed("osaurus", OSA_MODEL, osaurus=self.net.add(st), out=self.tmp / "r3.json")
        self.assertEqual((code, doc), (1, None), err)
        self.assertIn("failed: the warm-up request failed: HTTP 500", err)
        self.assertEqual(len(st.chat_bodies()), 1)
        self.assertNotIn("Clear SSD Cache", err)

    def test_free_disk_that_fell_by_a_gb_is_noted_and_by_less_isnt(self):
        for end, noted in ((71, True), (72, False)):
            self.free_gb[:] = [72, end]
            code, doc, err = self.run_speed("osaurus", OSA_MODEL, osaurus=self.net.add(self.osaurus()),
                                            out=self.tmp / ("r-%d.json" % end))
            self.assertEqual(code, 0, err)
            self.assertEqual([n for n in doc["notes"] if "fell by" in n],
                             ["free disk fell by 1 GB during the run; Osaurus's SSD cache keeps what it cached of each "
                              "prompt on disk"] if noted else [], end)
            self.assertIn("free disk went from 72 to %d GB during this run" % end, err)

    def test_free_disk_is_read_from_the_volume_in_whole_gb(self):
        st = os.statvfs(str(self.tmp))                      # the real reading, once
        got = FREE_DISK_GB(str(self.tmp))
        self.assertIsInstance(got, int)
        self.assertLessEqual(abs(got - st.f_bavail * st.f_frsize // 10 ** 9), 1)
        # by a stand-in statvfs: the volume of the path given (the account's home by default), the blocks free to
        # the account (f_bavail, not f_bfree, which counts the root's reserve), in fragments, in whole GB
        asked = []

        def statvfs(path):
            asked.append(path)
            if path.endswith("not-there"):
                raise FileNotFoundError(path)
            return SimpleNamespace(f_bavail=7 * 10 ** 6, f_bfree=9 * 10 ** 6, f_frsize=4096, f_bsize=1 << 20,
                                   f_blocks=10 ** 8)
        self.patch("account_home", lambda: "/stand-in/home")
        real = os.statvfs
        os.statvfs = statvfs
        self.addCleanup(setattr, os, "statvfs", real)
        self.assertEqual(FREE_DISK_GB("/stand-in/volume"), 28)    # 7e6 x 4096 bytes = 28.7 GB
        self.assertEqual(FREE_DISK_GB(), 28)
        self.assertIsNone(FREE_DISK_GB(str(self.tmp / "not-there")))
        self.assertEqual(asked, ["/stand-in/volume", "/stand-in/home", str(self.tmp / "not-there")])

    # -------------------------------------------------------------- the drafter Osaurus's settings name
    def test_the_drafter_by_repo_revision_and_weights_never_its_path(self):
        repo = self.tmp / "hub" / "models--org-x--Drafter-X"
        snap = repo / "snapshots" / REVISION
        (repo / "blobs").mkdir(parents=True)
        snap.mkdir(parents=True)
        (repo / "blobs" / WEIGHTS).write_bytes(b"\0" * 64)
        os.symlink(os.path.join("..", "..", "blobs", WEIGHTS), str(snap / "model.safetensors"))
        self.drafter_config(snap)
        self.assertEqual(B.drafter_identity(str(snap)), {
            "found": True, "repo": "org-x/Drafter-X", "revision": REVISION[:12], "weights_sha256": WEIGHTS[:12],
            "size_bytes": 64, "architecture": "DFlash2DraftModel", "dtype": "bfloat16", "config_name": None})
        # a folder `hf download --local-dir` filled: the first two lines of its .metadata (the third is a time)
        local = self.tmp / "drafters" / "Drafter-X"
        meta = local / ".cache" / "huggingface" / "download"
        meta.mkdir(parents=True)
        (local / "model.safetensors").write_bytes(b"\0" * 32)
        (meta / "model.safetensors.metadata").write_text("%s\n%s\n1764733800.25\n" % (REVISION, WEIGHTS),
                                                         encoding="utf-8")
        self.drafter_config(local, dtype=None, torch_dtype="float16", _name_or_path=str(self.tmp / "train" / "out"))
        self.assertEqual(B.drafter_identity("file://" + str(local)), {
            "found": True, "repo": None, "revision": REVISION[:12], "weights_sha256": WEIGHTS[:12],
            "size_bytes": 32, "architecture": "DFlash2DraftModel", "dtype": "float16", "config_name": None})
        self.drafter_config(local, _name_or_path="org-x/Drafter-X")
        self.assertEqual(B.drafter_identity(str(local))["config_name"], "org-x/Drafter-X")
        # only config.json's own .metadata: the revision, and no weights hash from a regular file's etag
        (meta / "model.safetensors.metadata").unlink()
        (meta / "config.json.metadata").write_text("%s\n%s\n1.0\n" % (REVISION, "c" * 40), encoding="utf-8")
        got = B.drafter_identity(str(local))
        self.assertEqual((got["revision"], got["weights_sha256"]), (REVISION[:12], None))
        for bad in (str(self.tmp / "gone"), "drafters/Drafter-X", "", None, 7, "file://drafters/x"):
            self.assertEqual(B.drafter_identity(bad), B.drafter_identity(None), bad)
        self.assertFalse(B.drafter_identity(None)["found"])
        # a run whose Osaurus names the snapshot: the drafter recorded, its path nowhere
        st = self.osaurus(strategy="dflash2", settings={"mtp": {"mode": "auto", "dflash2DrafterPath": str(snap)},
                                                        "cache": {"blockDisk": {"enabled": True}}})
        code, doc, err = self.run_speed("osaurus", OSA_MODEL, osaurus=self.net.add(st))
        self.assertEqual(code, 0, err)
        self.assertEqual(doc["runner_settings"]["drafter"], B.drafter_identity(str(snap)))
        written = (self.tmp / "run.json").read_text(encoding="utf-8")
        for part in (str(self.tmp), "snapshots", "models--"):
            self.assertNotIn(part, written)
        self.assertIn("the second run: Osaurus's DFlash 2 drafter: org-x/Drafter-X, revision 0123456789ab, weights "
                      "SHA-256 abababababab (DFlash2DraftModel, bfloat16, 0.0 GB)", B.table(self.pair(b=doc)))
        gone = run_doc("osaurus", OSA_MODEL, runner_settings={
            "readable": True, "mtp_mode": "auto", "drafter_folder_set": True, "stream_interval": 1,
            "ssd_cache": True, "drafter": B.drafter_identity(None)})
        self.assertIn("a DFlash 2 drafter folder that wasn't there to read", B.table(self.pair(b=gone)))

    # -------------------------------------------------------------- Osaurus's own speed figure
    def test_osauruss_own_speed_figure_is_kept_beside_the_kits(self):
        st = self.osaurus(tps=96.5, repeat_tps=12.0)        # the repeat's figure is another: each first answer's kept
        code, doc, err = self.run_speed("osaurus", OSA_MODEL, osaurus=self.net.add(st),
                                        extra=["--prompt-tokens", "64", "--runs", "2"])
        self.assertEqual(code, 0, err)
        self.assertEqual(doc["results"][0]["runner_tps"], {"median": 96.5, "samples": [96.5, 96.5]})
        self.assertIn("the runner's own figure 96.5 tok/s", err)
        oll = StandIn("ollama")
        code, plain, err = self.run_speed("ollama", "tiny-model:1b", ollama=self.net.add(oll), out=self.tmp / "r2.json")
        self.assertEqual(code, 0, err)
        self.assertEqual(plain["results"][0]["runner_tps"], {"median": None, "samples": [None]})
        self.assertNotIn("own figure", err)

        def walk(rate):
            usage = {"prompt_tokens": 5, "completion_tokens": 1}
            if rate is not None:
                usage["tokens_per_second"] = rate
            return B.read_stream(sse({"choices": [{"delta": {"content": "w"}}]}, {"choices": [], "usage": usage},
                                     "[DONE]"), clock=FakeClock([1.0]))["runner_tps"]
        self.assertEqual(walk(41.5), 41.5)
        for bad in (0, -1, "41.5", True, None):             # a number above 0 only
            self.assertIsNone(walk(bad), bad)
        pair = self.pair(b=doc)                             # kept through combine into the pair
        self.assertEqual(pair["second"]["results"][0]["runner_tps"]["samples"], [96.5, 96.5])
        self.assertEqual(pair["left_out"], {"first": 0, "second": 0})

    def test_the_docstring_and_the_help_say_it(self):
        for phrase in ("tokens_per_second", "UNVERIFIED", "runner_tps", "Free disk", "DISK_FREE_FLOOR_GB",
                       "Clear SSD Cache", "drafter_identity", "weights_conflict", "planned_prefill_only",
                       "4, from combine only", "prefill_unreadable"):
            self.assertIn(phrase, B.__doc__)
        top = B.build_parser().format_help()
        self.assertIn("4, from combine only", top)
        self.assertIn("less than %d GB of free disk" % B.DISK_FREE_FLOOR_GB, top)


# ------------------------------------------------------------------ which version of the script made a run

# The definitions that measure or judge: a change to any of them makes a run of the new script measure or judge
# differently from one of the old, unless its pin below says why runs of the two still compare. A top-level
# function, class or assignment by its name, or a method as Class.method. They include what a run records for a check
# to judge (its draft head and speculative decoding) and what combine takes in and keeps of a run before it judges
# (check_run, clean_run). Left out on purpose: the probes and readers that find the Mac's and the runners' facts, the
# network and file code, the texts of notes and messages, the private-string checks, the pair's own fields, which only
# table reads, and the table; a run's script_sha256 names its exact version all the same.
MEASURING = (
    "SENTENCE", "INSTRUCTION", "PROMPT_KIND", "DEFAULT_MAX_TOKENS", "REPEAT_DIVISOR", "WARMUP_PROMPT",
    "CALIBRATION_CHARS", "CALIBRATION_TOKENS", "CHARS_PER_TOKEN_GUESS", "DRAFT_SETTLE_WINDOW", "DRAFT_SETTLE_SHARE",
    "DRAFT_SLOPE_SHARE", "THINKING_OFF", "THINKING_DEFAULT", "REASONING_KEYS", "PROMPT_SIZES_BY_MEMORY",
    "PROMPT_SIZES_UNKNOWN", "SHORT_ANSWER_SHARE", "STREAM_MARGIN", "STREAM_SLACK", "EARLY_DELTAS", "BURST_SHARE",
    "PACE_SHARE", "PACE_DELTAS", "HOLD_SHARE", "HOLD_MIN_TOKENS", "SPREAD_SHARE", "PROMPT_SIZE_MARGIN",
    "PROMPT_TOKENS_MARGIN", "ABOUT_AS_FAST", "CHECKS", "DECODE_ONLY_CHECKS", "MATCHED_PAIRS",
    "prompt_of_length", "Sizing", "make_prompt", "chat_request", "read_stream", "measure", "send", "sample", "med",
    "_r", "repeat_tokens", "_two_answer_rate", "burst_len", "paced", "held_tokens", "repeat_in_hold",
    "decode_between", "size_result", "trend", "draft_settled", "decode_rising", "decode_rises", "_delta_a_token",
    "rising_at", "spread_of", "judged_samples", "default_sizes",
    "SpeedRun.calibrate", "SpeedRun.draft_warm_up", "SpeedRun._go",
    "pairs_of", "matched_pair", "known_weights", "weights_conflict", "same_weights", "_sizes", "_results",
    "_answers", "_deltas_by_answer", "decode_basis", "stream_counts", "hold_unsure", "_thinking_at",
    "_repeat_tokens", "_osaurus_groups", "stream_check", "held_back", "prefill_flag", "_repeat_bound",
    "prefill_unreadable", "_same_draft", "fairness", "warnings_of", "judge", "_ratio", "_counts_median", "verdicts",
    "planned_prefill_only", "planned_by_checks", "combine",
    "SpeedRun.declared_head", "SpeedRun.after_warm_up", "SpeedRun.osaurus_draft", "check_run", "RUN_FIELDS", "_clean",
    "clean_run")

# (SCRIPT_VERSION, the SHA-256 of MEASURING's source, why). When the test below fails, raise SCRIPT_VERSION in the
# same change, or, if runs of the new script still compare with runs of the old, add a pin for the same version
# with the reason.
VERSION_PINS = (
    (1, "1bdc5ad28c926b52e125af452e13a48c449ae37776908835b85c1010582632bd",
     "the measuring code as the script first shipped"),
    (1, "6514f0b2e36ca55a3fabe2c66878de6ef61eeae7e6b0bc5952b1a98f6f7046a6",
     "SpeedRun._go says the access-key message of a runner other than Osaurus in its own words; runs measure and "
     "judge as before"),
)


def measuring_source(src, names=MEASURING):
    """(each of `names` with its source as `src` holds it, in that order; the names `src` doesn't hold)."""
    tree = ast.parse(src)
    top = {}
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.ClassDef)):
            top[node.name] = node
        elif isinstance(node, ast.Assign):
            for target in node.targets:
                for n in [target] if isinstance(target, ast.Name) else getattr(target, "elts", []):
                    if isinstance(n, ast.Name):
                        top[n.id] = node
    parts, missing = [], []
    for name in names:
        outer, _, inner = name.partition(".")
        node = top.get(outer)
        if inner:
            node = next((n for n in node.body if isinstance(n, ast.FunctionDef) and n.name == inner), None) \
                if isinstance(node, ast.ClassDef) else None
        if node is None:
            missing.append(name)
            continue
        parts.append("%s\n%s\n" % (name, ast.get_source_segment(src, node)))
    return "".join(parts), missing


def measuring_sha256(src):
    text, missing = measuring_source(src)
    return hashlib.sha256(text.encode("utf-8")).hexdigest(), missing


@needs_script
class TestTheScriptsOwnSha256(Case):
    def test_a_run_file_names_the_scripts_own_sha256_and_combine_keeps_it_in_both_runs(self):
        own = hashlib.sha256(SCRIPT.read_bytes()).hexdigest()
        self.assertEqual(B.SCRIPT_SHA256, own)
        oll = StandIn("ollama", model="qwen3.5:4b-nvfp4")
        osa = StandIn("osaurus", model=OSA_MODEL, root=self.osaurus_folder(org="mlx-community",
                                                                          repo="Qwen3.5-4B-nvfp4"))
        ob, sb = self.net.add(oll), self.net.add(osa)
        first, second, pair = self.tmp / "ollama.json", self.tmp / "osaurus.json", self.tmp / "pair.json"
        code, a, err = self.run_speed("ollama", "qwen3.5:4b-nvfp4", ollama=ob, osaurus=sb, out=first)
        self.assertEqual(code, 0, err)
        oll.ps = []
        code, b, err = self.run_speed("osaurus", OSA_MODEL, ollama=ob, osaurus=sb, out=second)
        self.assertEqual(code, 0, err)
        self.assertEqual((a["script_sha256"], b["script_sha256"]), (own, own))
        code, _o, err = main_of(["combine", "--out", str(pair), str(first), str(second)])
        doc = json.loads(pair.read_text(encoding="utf-8"))
        self.assertEqual((doc["first"]["script_sha256"], doc["second"]["script_sha256"]), (own, own))
        self.assertEqual(doc["left_out"], {"first": 0, "second": 0})

    def test_a_value_that_isnt_a_sha256_is_left_out(self):
        for bad in ("A" * 64, "0" * 63, 7, ["0" * 64]):
            doc, left = B.clean_run(run_doc(script_sha256=bad))
            self.assertIsNone(doc["script_sha256"], bad)
            self.assertEqual(left, 1, bad)
        doc, left = B.clean_run(run_doc(script_sha256="0" * 64))
        self.assertEqual((doc["script_sha256"], left), ("0" * 64, 0))

    def test_a_script_run_from_standard_input_names_none(self):
        src = SCRIPT.read_text(encoding="utf-8")
        ns = {"__name__": "a_script_without_a_file"}
        exec(compile(src, "<stdin>", "exec"), ns)
        self.assertIsNone(ns["SCRIPT_SHA256"])
        r = subprocess.run([sys.executable, "-I", "-B", "-", "--help"], input=src.encode("utf-8"),
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd="/", timeout=120)
        self.assertEqual(r.returncode, 0, r.stderr.decode("utf-8", "replace"))


@needs_script
class TestTheVersionMovesWithTheMeasuringCode(unittest.TestCase):
    def test_the_measuring_code_is_the_pinned_one_for_this_version(self):
        got, missing = measuring_sha256(SCRIPT.read_text(encoding="utf-8"))
        self.assertEqual(missing, [], "a name in MEASURING is gone from the script: update MEASURING and the pin")
        pins = [p for p in VERSION_PINS if p[0] == B.SCRIPT_VERSION]
        self.assertTrue(pins, "SCRIPT_VERSION %d has no pin in VERSION_PINS: add one" % B.SCRIPT_VERSION)
        self.assertEqual(got, pins[-1][1], "the measuring code changed while SCRIPT_VERSION stayed %d: raise it, or "
                                           "add a pin with the reason if runs of the two still compare"
                         % B.SCRIPT_VERSION)
        for version, sha, why in VERSION_PINS:
            self.assertTrue(isinstance(version, int) and re.fullmatch(r"[0-9a-f]{64}", sha) and why.strip())
        self.assertEqual([p[0] for p in VERSION_PINS], sorted(p[0] for p in VERSION_PINS))

    def test_the_version_rule_catches_what_it_is_for(self):
        src = SCRIPT.read_text(encoding="utf-8")
        base, _missing = measuring_sha256(src)

        def changed(old, new):
            self.assertEqual(src.count(old), 1, old)
            return src.replace(old, new)
        for old, new in (("ABOUT_AS_FAST = 0.90\n", "ABOUT_AS_FAST = 0.85\n"),
                         ('        if strategy.startswith("native_mtp"):\n',
                          '        if strategy.startswith("native_mtp_"):\n'),
                         ('        if seen and seen["kind"] != "unknown":\n', '        if seen:\n'),
                         ('"power_source": _one_of("ac", "battery", "ups", "unknown")',
                          '"power_source": _one_of("ac", "battery", "unknown")'),
                         ('    if not isinstance(doc, dict) or doc.get("contract") != CONTRACT:\n',
                          '    if not isinstance(doc, dict):\n'),
                         ("SHORT_ANSWER_SHARE = 0.5 ", "SHORT_ANSWER_SHARE = 0.4 "),
                         ("    if round(ratio, 6) < tolerance:\n", "    if round(ratio, 3) < tolerance:\n"),
                         ("WARMUP_PROMPT, WARMUP_TOKENS = \"Say hello.\", 8\n",
                          "WARMUP_PROMPT, WARMUP_TOKENS = \"Say hello.\", 16\n")):
            self.assertNotEqual(measuring_sha256(changed(old, new))[0], base, old)
        # what neither measures nor judges leaves it as it was
        self.assertEqual(measuring_sha256(changed('USER_AGENT = "hayfind-bench/1"\n',
                                                  'USER_AGENT = "hayfind-bench/2"\n'))[0], base)
        # a measuring name that goes is named
        renamed = changed("def decode_between(long, short):\n", "def decode_between_two(long, short):\n")
        self.assertEqual(measuring_sha256(renamed)[1], ["decode_between"])


@needs_script
class TestCommandLine(unittest.TestCase):
    def subparsers(self):
        ap = B.build_parser()
        return [a for a in ap._actions if isinstance(a, argparse._SubParsersAction)][0].choices

    def test_help_lists_every_option_with_a_text(self):
        subs = self.subparsers()
        self.assertEqual(sorted(subs), ["combine", "run", "table"])
        want = {"run": ["--runner", "--model", "--out", "--base", "--prompt-tokens", "--runs", "--max-tokens",
                        "--thinking-off", "--speculative", "--draft-head", "--runner-name", "--runner-version",
                        "--ollama-base", "--osaurus-base", "--unload-other"],
                "combine": ["--out", "--same-weights", "--refuse"], "table": []}
        for name, p in subs.items():
            opts = [o for a in p._actions if not isinstance(a, argparse._HelpAction) for o in a.option_strings]
            self.assertEqual(opts, want[name], name)
            text = p.format_help()
            for a in p._actions:
                if isinstance(a, argparse._HelpAction):
                    continue
                self.assertTrue((a.help or "").strip(), (name, a.dest))
                for o in a.option_strings:
                    self.assertIn(o, text)
        top = B.build_parser().format_help()
        for word in ("run", "combine", "table", "Exit codes"):
            self.assertIn(word, top)
        a = B.build_parser().parse_args(["run", "--runner", "ollama", "--model", "m", "--out", "o"])
        self.assertEqual((a.runs, a.max_tokens, a.sizes, a.ollama_base, a.osaurus_base, a.unload_other),
                         (3, 256, None, "http://127.0.0.1:11434", "http://127.0.0.1:1337", False))

    def test_the_docstring_says_what_it_must(self):
        doc = B.__doc__
        for phrase in ("What it measures", "What it refuses", "exit 3", "same Mac", "on power", "thinking off",
                       "same weights", "same draft head", "same speculative decoding", "complete",
                       "every delta streamed", "same prompt tokens", "runner idle", "cool", "long answers", "Warnings",
                       "two answers", "Prompt sizes", "Draft warm-up", "spread widely",
                       "left out", "not comparable", "about as fast", "Exit codes", "Python 3.9"):
            self.assertIn(phrase, doc)

    def test_the_39_grammar_and_the_standard_library_only(self):
        src = SCRIPT.read_text(encoding="utf-8")
        tree = ast.parse(src, feature_version=(3, 9))
        mods = set()
        for n in ast.walk(tree):
            if isinstance(n, ast.Import):
                mods |= {a.name.split(".")[0] for a in n.names}
            elif isinstance(n, ast.ImportFrom) and n.level == 0:
                mods.add(n.module.split(".")[0])
        self.assertEqual(mods, {"__future__", "argparse", "copy", "datetime", "hashlib", "http", "json", "os",
                                "plistlib", "pwd", "re", "socket", "statistics", "struct", "subprocess", "sys", "time",
                                "urllib", "uuid"})
        self.assertEqual([c for c in src if ord(c) > 126 or (ord(c) < 32 and c not in "\n")], [])

    def test_the_systems_python_runs_it(self):
        py = "/usr/bin/python3"
        if not os.path.exists(py):
            self.skipTest("no /usr/bin/python3")
        for args in ([], ["run"], ["combine"], ["table"]):
            r = subprocess.run([py, "-I", "-B", str(SCRIPT)] + args + ["--help"], capture_output=True, text=True,
                               timeout=60)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("usage: bench_runner_speed.py", r.stdout)
        r = subprocess.run([py, "-I", "-B", str(SCRIPT)], capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 2)


@needs_script
class TestTheDecodeVerdictByTwoAnswers(unittest.TestCase):
    """Where both runs have decode by two answers at a size, decode is judged on that rate, not on the rate from the
    first delta to the last, which here says the second runner is 60% faster."""

    @staticmethod
    def side(first_to_last, two_answers):
        return {"results": [{"target_prompt_tokens": 1024, "actual_prompt_tokens": [1014],
                             "uncached": {"decode_tps": {"median": first_to_last}, "prefill_tps": {"median": 1000.0},
                                          "ttft_ms": {"median": 500.0}},
                             "decode_diff_tps": {"median": two_answers}, "cached_ttft_ms": {"median": 100.0}}]}

    def test_decode_is_judged_on_the_two_answers_rate_where_both_runs_have_it(self):
        checks = [{"check": "same_mac", "held": True, "affects": list(B.MEASURES)}]
        rows, overall = B.verdicts(self.side(50.0, 50.0), self.side(80.0, 50.5), checks)
        self.assertEqual(rows[0]["decode_by"], B.BY_TWO_ANSWERS)
        self.assertEqual(rows[0]["decode"], {"first": 50.0, "second": 50.5, "ratio": 1.01, "verdict": "about as fast"})
        self.assertEqual((overall["decode"]["ratio"], overall["decode"]["verdict"]), (1.01, "about as fast"))

    def test_without_them_in_one_run_decode_is_judged_from_the_first_delta_to_the_last(self):
        checks = [{"check": "same_mac", "held": True, "affects": list(B.MEASURES)}]
        rows, overall = B.verdicts(self.side(50.0, 50.0), self.side(80.0, None), checks)
        self.assertEqual(rows[0]["decode_by"], B.FIRST_TO_LAST)
        self.assertEqual(rows[0]["decode"], {"first": 50.0, "second": 80.0, "ratio": 1.6, "verdict": "faster"})
        self.assertEqual((overall["decode"]["ratio"], overall["decode"]["verdict"]), (1.6, "faster"))

# ------------------------------------------------------------------ what the help, the notes and the refusals say


class KeyedRunner(StandIn):
    """A runner other than Osaurus that answers a chat request without its access key with 401, as a server behind
    a key does."""

    def chat(self, h, body):
        if not self.authorised(h):
            return h.send_json(401, {"error": {"message": "Invalid access key", "type": "authentication_error"}})
        return StandIn.chat(self, h, body)


class BusierOsaurus(StandIn):
    """Osaurus with requests in flight besides its active chats, as /health says them."""

    def answer(self, h, method, path, body):
        if path == "/health":
            send = h.send_json
            h.send_json = lambda status, obj: send(status, dict(obj, http_inflight=2))
        return StandIn.answer(self, h, method, path, body)


@needs_script
class TestWhatTheTextsSay(CombineCase):
    """The help of run's --out and --unload-other, the busy note, the name a refusal names, the access-key message
    for a runner other than Osaurus and the verdict line of a pair planned for prefill only, word for word."""

    NAME_RUN = "a name (the account's or this Mac's)"
    NAME_COMBINE = "a name (the account's, this Mac's or one given with --refuse)"

    @staticmethod
    def said(before, after):
        """A line that reads `before`, the server's answer to the key's absence in parentheses, then `after`."""
        return "(?m)%s\\(HTTP 401[^\n]*\\)%s$" % (re.escape(before), re.escape(after))

    def help_of(self, command, dest):
        subs = [a for a in B.build_parser()._actions if isinstance(a, argparse._SubParsersAction)][0].choices
        return [a.help for a in subs[command]._actions if a.dest == dest][0]

    def test_run_out_says_its_folder_must_already_be_there(self):
        self.assertEqual(self.help_of("run", "out"), ("the run file to write; refused if it is there already, and its "
                                                      "folder must already be there"))

    def test_unload_other_names_an_ollama_that_isnt_the_runner_under_test(self):
        self.assertEqual(self.help_of("run", "unload_other"), ("unload the models an Ollama that isn't the runner "
                                                               "under test has loaded (keep_alive 0) instead of "
                                                               "refusing; never the runner under test, and Osaurus has "
                                                               "no unload request"))

    def test_the_busy_note_writes_osauruss_fields_with_spaces(self):
        st = BusierOsaurus("osaurus", model=OSA_MODEL, busy=1,
                           root=self.osaurus_folder(org="mlx-community", repo="Qwen3.5-4B-nvfp4"))
        code, doc, err = self.run_speed("osaurus", OSA_MODEL, osaurus=self.net.add(st))
        self.assertEqual(code, 0, err)
        self.assertEqual((doc["runner_busy_at_start"]["chat_active"], doc["runner_busy_at_start"]["http_inflight"]),
                         (1, 2))
        self.assertIn(("note: Osaurus is busy with something else (chat active, http inflight); the samples may be "
                       "slower") + "\n", err)
        self.assertNotIn("_", [line for line in err.splitlines() if "busy with something else" in line][0])

    def test_run_names_the_accounts_and_this_macs_names_only(self):
        st = StandIn("plain")
        out = self.tmp / "given.json"
        code, _o, err = main_of(["run", "--runner", "other", "--base", self.net.add(st), "--speculative", "off",
                                 "--model", "for standinacct", "--out", str(out), "--ollama-base", self.net.closed(),
                                 "--osaurus-base", self.net.closed()])
        self.assertEqual(code, 3, err)
        self.assertIn("--model, --runner-name or --runner-version holds %s; nothing was sent" % self.NAME_RUN, err)
        self.assertNotIn("--refuse", err)
        self.assertEqual(st.requests, [])
        self.mac["chip"] = "Apple M0 by Standinacct"
        code, doc, err = self.run_speed("ollama", "tiny-model:1b", ollama=self.net.add(StandIn("ollama")))
        self.assertEqual((code, doc), (3, None), err)
        self.assertIn("the run file would hold %s;" % self.NAME_RUN, err)
        self.assertNotIn("--refuse", err)

    def test_table_names_the_accounts_and_this_macs_names_only(self):
        doc = self.pair()
        named = self.tmp / "named-pair.json"
        setp(doc, "second.model.quantization", "nvfp4 by standinacct")
        named.write_text(json.dumps(doc), encoding="utf-8")
        code, out, err = main_of(["table", str(named)])
        self.assertEqual((code, out), (3, ""), err)
        self.assertIn("named-pair.json holds %s; no table printed" % self.NAME_RUN, err)
        real_clean = B.clean_pair

        def planted(doc):
            pair, left = real_clean(doc)
            pair["second"]["model"]["quantization"] = "nvfp4 by standinacct"
            return pair, left
        self.patch("clean_pair", planted)
        code, out, err = main_of(["table", str(self.last_pair)])
        self.assertEqual((code, out), (3, ""), err)
        self.assertIn("the table would hold %s; not printed" % self.NAME_RUN, err)
        self.assertNotIn("--refuse", err)

    def test_combine_keeps_its_words_with_refuse_in_them(self):
        for opts in ([], ["--refuse", "spare-name"]):
            runs = [self.put(run_doc(notes=["by standinacct"])), self.put(run_doc("osaurus", OSA_MODEL))]
            code, _o, err = main_of(["combine", "--out", str(self.tmp / ("c%d.json" % len(opts)))] + opts + runs)
            self.assertEqual(code, 3, (opts, err))
            self.assertIn("holds %s; not combined" % self.NAME_COMBINE, err)

    def test_a_runner_other_than_osaurus_that_asks_for_a_key(self):
        other = "%s asks for an access key (%s), and this script sends a key only to Osaurus (OSAURUS_API_KEY)"
        before, after = other.split("(%s)")
        os.environ["OSAURUS_API_KEY"] = "sk-standin-key-123"             # sent to Osaurus only, never to these
        self.addCleanup(os.environ.pop, "OSAURUS_API_KEY", None)
        for runner, name in (("ollama", "ollama"), ("other", "lmtest")):
            st = KeyedRunner("ollama" if runner == "ollama" else "plain", key="sk-standin-key-123")
            addr = self.net.add(st)
            extra = ["--prompt-tokens", "64", "--runs", "1"]
            if runner == "other":
                extra += ["--speculative", "off", "--runner-name", "lmtest"]
            code, doc, err = self.run_speed(runner, "tiny-model:1b", ollama=addr if runner == "ollama" else None,
                                            base=addr if runner == "other" else None, extra=extra,
                                            out=self.tmp / ("%s.json" % name))
            self.assertEqual(code, 1, err)
            self.assertRegex(err, self.said(before % name, after))
            self.assertNotIn("Osaurus does once", err)
            self.assertEqual([h.get("Authorization") for m, p, h, b in st.requests if h.get("Authorization")], [])
        # Osaurus keeps its own words
        os.environ.pop("OSAURUS_API_KEY", None)
        osa = StandIn("osaurus", model=OSA_MODEL, key="sk-standin-key-123",
                      root=self.osaurus_folder(org="mlx-community", repo="Qwen3.5-4B-nvfp4"))
        code, doc, err = self.run_speed("osaurus", OSA_MODEL, osaurus=self.net.add(osa), out=self.tmp / "osa.json")
        self.assertEqual(code, 1, err)
        osaurus_text = ("%s asks for an access key (%s). Osaurus does once it is exposed to the network, as pairing a "
                        "phone does: set OSAURUS_API_KEY to a key made in Osaurus and run this again")
        before, after = osaurus_text.split("(%s)")
        self.assertRegex(err, self.said(before % "osaurus", after))

    def test_the_verdict_line_of_a_pair_planned_for_prefill_only(self):
        ollama = run_doc(model=NVFP4_27B[0], draft_head=dict(MTP_HEAD), speculative__value="on")
        doc = self.pair(a=ollama, b=run_doc("osaurus", NVFP4_27B[1]))
        self.assertEqual((doc["planned_prefill_only"], doc["verdict"]), ("qwen3.8-27b-nvfp4", "not comparable"))
        planned = ("Verdict: not comparable on decode; prefill judged, as the matched pair qwen3.8-27b-nvfp4 plans. "
                   "\"About as fast\" means each runner reaches at least 90% of the other's rate; overall is the "
                   "median of the sizes' ratios.")
        self.assertEqual(B.table(doc).splitlines()[-1], planned)
        code, out, err = main_of(["table", str(self.last_pair)])
        self.assertEqual((code, out.splitlines()[-1]), (0, planned), err)
        self.assertEqual(json.loads(self.last_pair.read_text(encoding="utf-8"))["verdict"], "not comparable")
        # every other pair: the line as it was
        self.assertEqual(B.table(self.pair()).splitlines()[-1], ("Verdict: comparable. \"About as fast\" means each "
                                                                 "runner reaches at least 90% of the other's rate; "
                                                                 "overall is the median of the sizes' ratios."))
        thought = self.pair(b=run_doc("osaurus", OSA_MODEL, thinking__seen=True))
        self.assertEqual((thought["planned_prefill_only"], thought["verdict"]), (None, "not comparable"))
        self.assertEqual(B.table(thought).splitlines()[-1], ("Verdict: not comparable. \"About as fast\" means each "
                                                             "runner reaches at least 90% of the other's rate; overall "
                                                             "is the median of the sizes' ratios."))


@needs_script
class TestWhatTheOsaurusTextsSay(CombineCase):
    """The refusal when Osaurus holds a model, the docstring's words on how Osaurus unloads one, and the line an
    Osaurus run prints last in its two forms (the second only when free disk rose during the run), word for word."""

    HELD = ("Osaurus has %s loaded, which would share the Mac's memory with the run. Osaurus has no unload request%s: "
            "wait until it unloads the model by itself (after the idle time in Osaurus's server settings) or quit "
            "Osaurus, then run this again")
    UNLOADS = ("and Osaurus has no unload request (it unloads a model by itself only after the idle time in its "
               "server settings).")
    CLOSING = ("Osaurus keeps what it caches of each prompt on disk, in its SSD cache: free disk went from %s to %s "
               "GB during this run. To give that space back, open Osaurus's Settings, then Server, Server Settings, "
               "and under Cache click Clear SSD Cache (chats and models stay)")
    CLOSING_ROSE = ("Osaurus keeps what it caches of each prompt on disk, in its SSD cache: free disk went from %s to "
                    "%s GB during this run, so something else freed space while it ran. To clear that cache, open "
                    "Osaurus's Settings, then Server, Server Settings, and under Cache click Clear SSD Cache (chats "
                    "and models stay)")

    def osaurus(self, **kw):
        return StandIn("osaurus", model=OSA_MODEL,
                       root=self.osaurus_folder(org="mlx-community", repo="Qwen3.5-4B-nvfp4"), **kw)

    def closing_lines(self, err):
        return [line for line in err.splitlines() if "Clear SSD Cache" in line]

    def test_a_model_loaded_in_osaurus_is_refused_in_these_words(self):
        for extra, flag in (([], ""), (["--unload-other"], " (so --unload-other can't do it)")):
            osa, oll = StandIn("osaurus", loaded=["org/big-model"]), StandIn("ollama")
            code, doc, err = self.run_speed("ollama", "tiny-model:1b", ollama=self.net.add(oll),
                                            osaurus=self.net.add(osa),
                                            extra=["--prompt-tokens", "64", "--runs", "1"] + extra)
            self.assertEqual((code, doc), (3, None), err)
            self.assertIn("refused: " + self.HELD % ("org/big-model", flag), err.splitlines(), err)

    def test_the_docstring_says_osaurus_unloads_a_model_after_its_own_idle_time(self):
        self.assertIn(self.UNLOADS, " ".join(B.__doc__.split()))
        src = SCRIPT.read_text(encoding="utf-8")
        for stale in ("Unload After", "30 s by default"):
            self.assertNotIn(stale, src)

    def test_the_closing_line_takes_its_second_form_only_when_free_disk_rose(self):
        for start, end, rose in ((70, 72, True), (71, 72, True), (72, 72, False), (72, 71, False), (72, 50, False),
                                 (None, 72, False), (72, None, False)):
            self.free_gb[:] = [start, end]
            code, doc, err = self.run_speed("osaurus", OSA_MODEL, osaurus=self.net.add(self.osaurus()),
                                            out=self.tmp / ("r-%s-%s.json" % (start, end)))
            self.assertEqual(code, 0, err)
            self.assertEqual(doc["disk_free_gb"], {"start": start, "end": end})
            shown = ("-" if start is None else start, "-" if end is None else end)
            want = "[osaurus] note: " + (self.CLOSING_ROSE if rose else self.CLOSING) % shown
            self.assertEqual(err.strip().splitlines()[-1], want, (start, end))
            self.assertEqual(self.closing_lines(err), [want], (start, end))
            if rose:
                self.assertNotIn("To give that space back", err)
            else:
                self.assertNotIn("something else freed space", err)

    def test_a_run_that_fails_after_it_sent_takes_the_same_form(self):
        for start, end, rose in ((70, 72, True), (72, 70, False)):
            self.free_gb[:] = [start, end]
            code, doc, err = self.run_speed("osaurus", OSA_MODEL, osaurus=self.net.add(self.osaurus(fail_after=1)),
                                            out=self.tmp / ("f-%s-%s.json" % (start, end)))
            self.assertEqual((code, doc), (1, None), err)
            want = "[osaurus] note: " + (self.CLOSING_ROSE if rose else self.CLOSING) % (start, end)
            self.assertEqual(self.closing_lines(err), [want], (start, end))


if __name__ == "__main__":
    unittest.main()
