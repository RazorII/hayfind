"""test_s_bench_runner_speed.py - scripts/bench_runner_speed.py, the runner speed test: its measurement against
stand-in runners with known delays (the rates, and the medians of the raw samples), thinking left on and seen, the
draft head both ways (Ollama's tensors, a DFlash 2 tag's drafter ahead of its MTP head, Osaurus's model folder and
every draft strategy its /health names), the speculative setting each runner gives, the refusals (an address off
this Mac never connects, port 0, a model loaded in another runner, the out file, a cloud model, private text or a
path in what it is given or would write), --unload-other on the other runner only (one port on 127.0.0.1 and ::1 is
one runner), Osaurus's access key, the pair combine writes (every privacy refusal, the date, only the fields run
writes, every fairness check both ways, a grouped stream told by its settings or by counting, the warnings, the
verdict at, just above and just below the tolerance), the table it prints (its notes and warnings, no path, no time
of day, and nothing printed when it would hold private text), its command line and its 3.9 grammar.

    scripts/run-tests.sh test_s_bench_runner_speed

Standard library only. The runners are this file's stand-ins: HTTP servers on 127.0.0.1 at a free port or, where a
sandbox denies TCP even on loopback, the same servers over socket pairs behind the script's one connection
function. Ollama and Osaurus themselves are never reached: every run names stand-in or closed addresses for both,
and an audit hook stops (and fails the test for) any connection to their usual ports. Every file it writes is in a
temp folder.
"""
from __future__ import annotations

import argparse
import ast
import contextlib
import copy
import http.client
import http.server
import importlib.util
import io
import json
import os
import plistlib
import pwd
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
        self.prompt_tokens = 1000       # usage.prompt_tokens of a test prompt; the warm-up's is 12
        self.first_s = 0.0              # before the first delta of a new prompt
        self.cached_first_s = 0.0       # before the first delta of a prompt seen before
        self.step_s = 0.0               # between deltas
        self.late_headers = False       # the headers go out only with the first delta, after the first-token delay
        self.reasoning_tokens = None    # usage's completion_tokens_details.reasoning_tokens, when it sends them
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
        self.__dict__.update(kw)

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
        ptoks = 12 if warm else self.prompt_tokens
        delay = 0 if warm else self.cached_first_s if seen else self.first_s
        if self.late_headers:
            time.sleep(delay)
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
            time.sleep(delay)
        key = "reasoning_content" if self.kind == "osaurus" else "reasoning"
        group = max(1, int(self.group))
        for i in range(-(-n // group)):
            if i:
                time.sleep(0 if warm else self.step_s * group)
            chunk({"choices": [{"index": 0, "delta": {key: "hmm "} if i < self.reasoning else {"content": "w "}}]})
        chunk({"choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]})
        if self.kind == "osaurus":
            chunk({"choices": [], "generation_metrics": {"tokens": n}})
        if self.usage:
            usage = {"prompt_tokens": ptoks, "completion_tokens": n, "total_tokens": ptoks + n,
                     "prompt_tokens_details": {"cached_tokens": ptoks - 1 if seen else 0}}
            if self.reasoning_tokens is not None:
                usage["completion_tokens_details"] = {"reasoning_tokens": self.reasoning_tokens}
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


class Net(object):
    """Stand-ins on 127.0.0.1 at free ports, or (no TCP here) on made-up ports served over socket pairs."""

    def __init__(self, case):
        self.case = case
        self.routes = {}
        self.port = 40000
        self.calls = []
        if not TCP:
            def fake(host, port, timeout):
                self.calls.append((host, port))
                if port in REAL_PORTS:
                    REAL_REACHED.append(port)
                    raise ConnectionRefusedError("a test reached for a real runner's port")
                st = self.routes.get((host, port))
                if st is None:
                    raise ConnectionRefusedError(61, "nothing listens there (stand-in net)")
                return PairConnection(st, host, port, timeout)
            case.patch("open_connection", fake)

    def add(self, st):
        if TCP:
            srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), make_handler(st))
            srv.daemon_threads = True
            threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
            self.case.addCleanup(srv.server_close)
            self.case.addCleanup(srv.shutdown)
            return "http://127.0.0.1:%d" % srv.server_address[1]
        self.port += 1
        self.routes[("127.0.0.1", self.port)] = st
        return "http://127.0.0.1:%d" % self.port

    def closed(self):
        if TCP:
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
    """A temp folder, a fixed Mac, invented names, a stand-in Osaurus app bundle, and no real runner reached."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="brs-", dir="/tmp"))
        self.addCleanup(shutil.rmtree, str(self.tmp), True)
        self.mac = dict(MAC)
        self.patch("read_machine", lambda: dict(self.mac))
        self.patch("read_thermal", lambda: "nominal")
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
        self.net = Net(self)

    def no_real_runner(self):
        self.assertEqual(REAL_REACHED, [], "a test reached for a real runner's port")

    def patch(self, name, value):
        old = getattr(B, name)
        setattr(B, name, value)
        self.addCleanup(setattr, B, name, old)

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
        p = B.make_prompt(256, "run0-abc")
        self.assertTrue(p.startswith("[run0-abc] Please summarize"))
        self.assertGreaterEqual(len(p), 1024)
        self.assertLess(len(p), 1024 + len(B.SENTENCE))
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
        def s(ttft, dec, pre, comp=128, rt=None, rd=0):
            return {"ttft_ms": ttft, "decode_tps": dec, "prefill_tps": pre, "prompt_tokens": 1000,
                    "completion_tokens": comp, "cached_tokens": 0, "reasoning_tokens": rt, "content_deltas": comp - rd,
                    "reasoning_deltas": rd}
        unc = [s(500.0, 40.0, 2000.0), s(700.0, 44.4444, 1428.5714, comp=20, rd=3), s(600.0, 42.0, 1666.6667, rt=5)]
        cac = [s(100.0, 41.0, 1.0), s(90.0, 43.0, 1.0), s(110.0, 40.0, 1.0, comp=30)]
        r = B.size_result(1024, unc, cac, 1, 128)
        self.assertEqual(r["uncached"]["ttft_ms"], {"median": 600.0, "samples": [500.0, 700.0, 600.0]})
        self.assertEqual(r["uncached"]["decode_tps"]["median"], statistics.median([40.0, 44.444, 42.0]))
        self.assertEqual(r["uncached"]["prefill_tps"]["samples"], [2000.0, 1428.571, 1666.667])
        self.assertEqual(r["cached_ttft_ms"]["median"], 100.0)
        self.assertEqual((r["short_answers"], r["reasoning_deltas"], r["reasoning_tokens"]), (2, 3, 5))
        self.assertEqual((r["runs_done"], r["runs_failed"], r["actual_prompt_tokens"]), (3, 1, [1000] * 3))
        empty = B.size_result(64, [], [], 2, 128)
        self.assertEqual((empty["uncached"]["decode_tps"]["median"], empty["runs_done"]), (None, 0))

    def test_medians_are_of_the_raw_samples(self):
        # as speed.py takes them: the median of the measured values, rounded only for the record
        raw = [1.00049, 1.00149]
        unc = [{"ttft_ms": 1.0, "decode_tps": v, "prefill_tps": 1.0, "prompt_tokens": 1000, "completion_tokens": 128,
                "cached_tokens": 0, "reasoning_tokens": None, "content_deltas": 128, "reasoning_deltas": 0}
               for v in raw]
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
        self.assertEqual(len(st.requests), 8)   # version, ps, show, tags, the warm-up, ps, one uncached, one cached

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
        # 25 ms apart (decode 20 / 0.5 s = 40 tok/s); the bounds leave room for a loaded Mac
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
        self.assertEqual(r["short_answers"], 6)                              # 21 of --max-tokens 128
        bodies = st.chat_bodies()
        self.assertEqual(len(bodies), 7)                                     # the warm-up, then 3 pairs
        self.assertEqual((bodies[0]["messages"][0]["content"], bodies[0]["max_tokens"]), ("Say hello.", 8))
        prompts = [b["messages"][0]["content"] for b in bodies[1:]]
        self.assertEqual(prompts[0::2], prompts[1::2])                      # each pair sends one prompt twice
        self.assertEqual(len(set(prompts)), 3)                               # a new nonce each run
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
                                           "max_tokens": 128})
        self.assertRegex(doc["date"], r"^\d{4}-\d{2}-\d{2}$")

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
        self.assertEqual((doc["thinking"]["seen"], doc["thinking"]["reasoning_deltas"]), (True, 15))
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
        st = StandIn("ollama", fail_after=3)                    # the warm-up and one pair, then 500s
        code, doc, err = self.run_speed("ollama", "tiny-model:1b", ollama=self.net.add(st),
                                        extra=["--prompt-tokens", "64", "--runs", "2"])
        self.assertEqual(code, 1)
        self.assertIn("run 2 failed: HTTP 500: stand-in failure", err)
        self.assertEqual((doc["results"][0]["runs_done"], doc["results"][0]["runs_failed"]), (1, 1))
        st = StandIn("ollama", fail_after=1)                    # nothing measured: no file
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
                                                  "stream_interval": 2})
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
        self.assertIn("Unload After", err)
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
    """A run file as `run` writes one, with these medians."""
    results = []
    for i, size in enumerate(sizes):
        def stat(v):
            return {"median": v, "samples": [v] * runs}
        results.append({"target_prompt_tokens": size, "actual_prompt_tokens": [size - 10] * runs,
                        "uncached": {"ttft_ms": stat(ttft[i]), "decode_tps": stat(decode[i]),
                                     "prefill_tps": stat(prefill[i])},
                        "cached_ttft_ms": stat(cached[i]),
                        "completion_tokens": {"uncached": [128] * runs, "cached": [128] * runs},
                        "cached_tokens": {"uncached": [0] * runs, "cached": [size - 11] * runs},
                        "content_deltas": 256 * runs, "reasoning_deltas": 0, "reasoning_tokens": None,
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
                        "max_tokens": 128},
           "warmup_seconds": 1.0, "thinking": {"seen": False, "reasoning_deltas": 0, "reasoning_tokens": None},
           "results": results, "notes": []}
    for k, v in over.items():
        setp(doc, k.replace("__", "."), v)
    return doc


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
            "every_delta": [{"runner_settings": {"readable": True, "mtp_mode": None, "drafter_folder_set": None,
                                                 "stream_interval": 2}},
                            {"results__0__content_deltas": 3 * 64}],           # 768 tokens in 192 deltas, not drafted
            "same_prompt_tokens": [{"results__1__actual_prompt_tokens": [1000] * 3}],   # 8192 cut to 1000
            "runner_idle": [{"runner_busy_at_start": {"chat_active": 2, "http_inflight": 1, "inflight": 0,
                                                      "distillation": True}},
                            {"runner_busy_at_start": {"chat_active": 0, "http_inflight": 0, "inflight": 0,
                                                      "distillation": True}}],
            "cool": [{"machine__thermal_state": "serious"}, {"machine__thermal_state_end": "critical"}],
        }
        self.assertEqual(sorted(cases), sorted(B.CHECKS))
        for check, variants in cases.items():
            for over in variants:
                doc = self.pair(b=run_doc("osaurus", OSA_MODEL, **over))
                self.assertEqual(self.failed(doc), [check], over)
                self.assertEqual(doc["verdict"], "not comparable", over)
                decode_only = check in ("same_draft_head", "same_speculative")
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
        self.assertEqual(self.failed(self.pair(b=other_pair, same="yes")), ["same_weights"])   # the table wins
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

    def test_every_delta_counts_the_deltas_when_osaurus_settings_cant_be_read(self):
        unread = {"readable": False, "mtp_mode": None, "drafter_folder_set": None, "stream_interval": None}
        both_on = {"draft_head__kind": "mtp", "speculative__value": "on"}
        for over, a_over, held, words in (
                ({}, {}, True, "counted"),                                             # one delta per token
                ({"results__0__content_deltas": 3 * 64}, {}, False, "grouped"),        # 768 tokens, 192 deltas
                (dict(both_on, results__0__content_deltas=3 * 64), both_on, False, "can't tell"),
                ({"runner_settings__stream_interval": 1, "runner_settings__readable": True}, {}, True, "1")):
            b = run_doc("osaurus", OSA_MODEL, runner_settings=dict(unread), **over)
            doc = self.pair(a=run_doc(**a_over), b=b)
            c = self.check(doc, "every_delta")
            self.assertEqual(c["held"], held, (over, c))
            self.assertIn(words, c["detail"], over)
        # Ollama has no setting that groups: fewer deltas than tokens with a draft is the draft
        a = run_doc(results__0__content_deltas=3 * 64, **both_on)
        doc = self.pair(a=a, b=run_doc("osaurus", OSA_MODEL, runner_settings=dict(unread), **both_on))
        self.assertTrue(self.check(doc, "every_delta")["held"], self.check(doc, "every_delta"))
        # and Ollama without a draft still can't hide grouping
        doc = self.pair(a=run_doc(results__0__content_deltas=3 * 64))
        self.assertEqual(self.failed(doc), ["every_delta"])

    def test_what_can_skew_a_pair_but_doesnt_fail_it_is_a_warning(self):
        doc = self.pair()
        self.assertEqual(doc["warnings"], [])
        for over, words in (({"machine__pmset_powermode": 2}, "powermode"),
                            ({"machine__thermal_state_end": "unknown"}, "thermal state"),
                            ({"results__0__short_answers": 4}, "4 of 6 answers")):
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
    def test_two_stand_in_runners_measured_combined_and_tabled(self):
        oll = StandIn("ollama", model="qwen3.5:4b-nvfp4", first_s=0.2, step_s=0.02, completion=11)
        osa = StandIn("osaurus", model=OSA_MODEL, first_s=0.08, step_s=0.008, completion=11,
                      root=self.osaurus_folder(org="mlx-community", repo="Qwen3.5-4B-nvfp4"))
        ob, sb = self.net.add(oll), self.net.add(osa)
        first, second = self.tmp / "ollama.json", self.tmp / "osaurus.json"
        extra = ["--prompt-tokens", "64,128", "--runs", "1"]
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
        code, doc, err = self.measured_pair(oll, osa, "qwen3.8:27b-dflash2-nvfp4", "mlx-community/Qwen3.8-27B-nvfp4")
        self.assertEqual(code, 0, err)
        held = {c["check"]: c for c in doc["checks"]}
        self.assertTrue(held["same_draft_head"]["held"], held["same_draft_head"])
        self.assertEqual(held["same_draft_head"]["detail"], "dflash2 on both")
        self.assertIn("qwen3.8-27b-dflash2", held["same_weights"]["detail"])
        self.assertEqual(doc["verdict"], "comparable")

    def test_a_grouped_stream_fails_every_delta_though_the_settings_cant_be_read(self):
        oll = StandIn("ollama", model="qwen3.5:4b-nvfp4", completion=21)
        osa = StandIn("osaurus", model=OSA_MODEL, completion=21, group=3, settings=None,     # the admin route: 401
                      root=self.osaurus_folder(org="mlx-community", repo="Qwen3.5-4B-nvfp4"))
        code, doc, err = self.measured_pair(oll, osa, "qwen3.5:4b-nvfp4", OSA_MODEL)
        self.assertEqual(code, 1, err)
        self.assertEqual([c["check"] for c in doc["checks"] if not c["held"]], ["every_delta"])
        self.assertIn("grouped", [c for c in doc["checks"] if c["check"] == "every_delta"][0]["detail"])

# ------------------------------------------------------------------ the method against two wrong ways to time it


@needs_script
class TestTheMethodsClock(Case):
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
            code, _d, err = self.run_speed("ollama", "qwen3.5:4b-nvfp4", ollama=ob, osaurus=sb, out=first)
            self.assertEqual(code, 0, (account, full, err))
            oll.ps = []
            code, _d, err = self.run_speed("osaurus", OSA_MODEL, ollama=ob, osaurus=sb, out=second)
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

# ------------------------------------------------------------------ the command line and the grammar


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
                         (3, 128, None, "http://127.0.0.1:11434", "http://127.0.0.1:1337", False))

    def test_the_docstring_says_what_it_must(self):
        doc = B.__doc__
        for phrase in ("What it measures", "What it refuses", "exit 3", "same Mac", "on power", "thinking off",
                       "same weights", "same draft head", "same speculative decoding", "complete",
                       "every delta streamed", "same prompt tokens", "runner idle", "cool", "Warnings",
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
        self.assertEqual(mods, {"__future__", "argparse", "copy", "datetime", "http", "json", "os", "plistlib", "pwd",
                                "re", "socket", "statistics", "struct", "subprocess", "sys", "time", "urllib",
                                "uuid"})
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


if __name__ == "__main__":
    unittest.main()
