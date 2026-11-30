#!/usr/bin/env python3
"""bench_runner_speed.py: how fast one model runs behind a runner on this Mac, and whether two runners are as fast.

    python3 scripts/bench_runner_speed.py run --runner ollama|osaurus --model ID --out FILE [options]
    python3 scripts/bench_runner_speed.py run --runner other --base URL --speculative on|off|unknown --model ID
                                              --out FILE [options]
    python3 scripts/bench_runner_speed.py combine [--same-weights yes|no] [--refuse NAME ...] --out FILE
                                                  FIRST.json SECOND.json
    python3 scripts/bench_runner_speed.py table PAIR.json

What it measures. `run` measures one model behind one runner: Ollama, Osaurus, or another server with an
OpenAI-compatible /v1/chat/completions. The method is a port of `osaurus bench` (Osaurus's own benchmark), checked
against it, so the same test runs unchanged on every runner. Per prompt size and run it sends the same streaming
request twice: first a filler prompt with a unique nonce up front, so no cache can hold it (uncached), then the
identical prompt again (cached, which shows whether the runner reuses its cache). From each stream it takes:
  - time to the first token: from sending the request to the first delta that carries text;
  - prefill tok/s: the server's prompt_tokens over the uncached time to the first token (templating and
    tokenising included);
  - decode tok/s: (completion_tokens - 1) over the time from the first delta to the last, so prefill is left out.
Token counts come from the server's usage block (stream_options.include_usage); a server that sends none can't be
measured. Sampling is greedy (temperature 0, presence and frequency penalties 0, sent explicitly since a model's own
defaults can set them). A reasoning delta (thinking text) counts as a generated token, as in `osaurus bench`, and is
counted apart from the content deltas, so a run where thinking stayed on shows. A short warm-up request comes
first, so loading the model isn't measured. Three runs per size by default, and the medians are what is compared.
A sample whose answer ends well before --max-tokens (under SHORT_ANSWER_SHARE of it) is counted as short: decode
over a handful of tokens is noisy.

Thinking off. Each runner takes its own field, and the run records which it sent: Ollama `reasoning_effort: "none"`
(it ignores enable_thinking), Osaurus `enable_thinking: false` (Ollama's field doesn't reach it), another runner
nothing unless --thinking-off names a field. Thinking text arrives as delta.reasoning (Ollama) or
delta.reasoning_content (Osaurus); either counts as reasoning.

Speculative decoding. "The same model" must mean the same draft head. Some models carry one (Qwen's MTP layers) or
come with a separate drafter (DFlash 2), which lets a runner propose several tokens and check them in one pass:
decode gets faster, and more so on this test's repetitive filler than in real chat, so read decode with a draft as a
ceiling. Ollama uses any draft a model ships, on every request, with no setting; the run counts the model's mtp
tensors in /api/show (draft tensors or a dflash2 tag name mean a DFlash 2 drafter). Osaurus uses one only as its
Speculative Decoding setting says (Server, Server Settings: Off, Default or On (Adaptive), or a DFlash 2 drafter
folder; on Default most models, a Qwen3.8 27B among them, run without), and its /health says what the loaded model
uses; the run counts the mtp entries in the model's weight index in the models folder Osaurus reports, and never
writes that folder's path. For another runner, give --speculative, and --draft-head when you know it.

What it records. The run file (contract "hayfind-bench-runner-speed", version 1) holds what the run can see about
the Mac and the runner, and nothing that identifies the person: the Mac's model id, chip, memory in GB and macOS
version, the power source and Low Power Mode (and the thermal state at the start and the end); the runner's name and
version (Ollama's /api/version, Osaurus's app bundle, another runner's as --runner-version declares it); the model
id, its quantisation and size where the runner or its model folder says; the draft head, the speculative decoding
setting and where it came from; the thinking field sent and the reasoning seen anyway; the run's date (UTC, no time
of day); and every sample with the medians. It prints progress on stderr and writes nothing but the --out file.

What it refuses, and why (exit 3):
  - Any address off this Mac. Only 127.0.0.1, ::1 and localhost are taken (localhost is reached as 127.0.0.1, so no
    name is ever looked up); any other host is refused before anything connects, and a request follows no
    redirect and no proxy. It sends nothing but its own filler prompt and warm-up line, and reads what the runner
    reports about the model and what is loaded.
  - A model loaded in another runner it knows (Ollama at --ollama-base, Osaurus at --osaurus-base), or another
    model loaded in the Ollama under test: two models share the Mac's memory and the measurement. The refusal
    names the command that frees it. --unload-other unloads the other Ollama's models itself (keep_alive 0) and
    nothing else: it never unloads the runner under test, and Osaurus has no unload request (it unloads a model
    after it has been idle for its Unload After time, 30 s by default).
  - An Ollama cloud model (it runs off the Mac), an --out file that is there already, and a --model,
    --runner-name or --runner-version holding a path, the account's or this Mac's name, or a time of day.
Osaurus, once exposed to the network (as pairing a phone does), wants an access key for /v1: the run sends
OSAURUS_API_KEY from the environment as a bearer token, to Osaurus only, and never writes it.

The pair. `combine` takes two run files, the first runner's and the second's, and writes the one file to attach to
a GitHub issue (contract "hayfind-bench-runner-speed-pair", version 1). It refuses (exit 3) an input, and a result,
holding what could be private: the account's home folder, any /Users/<name> path (the Shared folder there aside),
the account's name, its full name or a word of it of four letters or more, this Mac's host name, computer name or
local host name, or a name given with --refuse (each as a whole word, in any letter case), and a time of day. The
message names the file and the kind of string, never the string. It checks that the pair is fair, and records each
check, held or not:
  1. same Mac: the same model id, chip and memory;
  2. same settings: the same prompt sizes, runs and max tokens;
  3. on power: both runs on AC power with Low Power Mode off;
  4. thinking off: no reasoning seen in either run;
  5. same weights: the two model ids are a matched pair of MATCHED_PAIRS (the same model and quantisation; no
     pair there is byte for byte the same), the same id on the same runner, or the same Ollama digest; else as
     --same-weights says;
  6. same draft head: mtp, dflash2 or none, known in both runs;
  7. same speculative decoding: on or off, known in both runs;
  8. complete: every run of every prompt size measured in both;
  9. every delta streamed: no run reports Osaurus grouping its deltas (generation.streamInterval above 1),
     which delays both timings.
A pair that fails a check is still combined, with the failed checks listed, the verdict "not comparable" and exit 1,
since a report of what went wrong helps too. Checks 6 and 7 touch decode only (a draft doesn't change prefill), so
prefill is still judged when they are the only ones that fail.

The verdict. Per prompt size and overall, for decode and prefill apart, from the medians: the second runner's rate
over the first's (the ratio), and "faster", "about as fast" or "slower". About as fast means each runner reaches at
least ABOUT_AS_FAST (0.90, a proposal kept in this one constant) of the other's rate. Overall is the median of the
sizes' ratios. The time to the first token and the repeated (cached) prompt are reported, not judged.

`table` prints a pair file as a Markdown table to paste into the issue. It holds no path and no time of day, and a
file holding private text is refused, as combine refuses it.

Exit codes: 0 done; 1 a check failed (a measurement or a request the runner refused, an input combine can't read,
or a pair that isn't comparable); 2 usage; 3 refused (an address off this Mac, a model loaded elsewhere, an out
file that is there already, a cloud model, or private text).

Standard library only; Python 3.9 and later (the Mac's /usr/bin/python3 runs it). It needs no hayfind.
"""
from __future__ import annotations

import argparse
import copy
import http.client
import json
import os
import plistlib
import pwd
import re
import socket
import statistics
import struct
import subprocess
import sys
import time
import urllib.parse
import uuid
from datetime import datetime, timezone

SCRIPT_VERSION = 1
CONTRACT = "hayfind-bench-runner-speed"
PAIR_CONTRACT = "hayfind-bench-runner-speed-pair"
# "About as fast": each runner reaches at least this share of the other's rate. A project decision, proposed here;
# this is the one place it is set, and every verdict reads it.
ABOUT_AS_FAST = 0.90
RUNNERS = ("ollama", "osaurus", "other")
KNOWN_RUNNERS = ("ollama", "osaurus")
DEFAULT_BASE = {"ollama": "http://127.0.0.1:11434", "osaurus": "http://127.0.0.1:1337"}
# The hosts a request may go to, and the address each is reached at: never a name lookup.
LOCAL_HOSTS = {"127.0.0.1": "127.0.0.1", "::1": "::1", "localhost": "127.0.0.1"}
CONNECT_HOSTS = ("127.0.0.1", "::1")
CHAT_PATH = "/v1/chat/completions"
USER_AGENT = "hayfind-bench/1"
SENTENCE = ("The quick brown fox jumps over the lazy dog while the observer takes "
            "careful notes about latency. ")
WARMUP_PROMPT, WARMUP_TOKENS = "Say hello.", 8
REQUEST_TIMEOUT_S = 1800
PROBE_TIMEOUT_S = 10
SHOW_TIMEOUT_S = 60
UNLOAD_WAIT_S = 15.0
MAX_ANSWER_BYTES = 16 << 20
MAX_HEADER_BYTES = 64 << 20
# Thinking off, by the field each runner reads: what is added to the request.
THINKING_OFF = {"reasoning_effort": {"reasoning_effort": "none"},
                "enable_thinking": {"enable_thinking": False},
                "chat_template_kwargs": {"chat_template_kwargs": {"enable_thinking": False}},
                "none": {}}
THINKING_DEFAULT = {"ollama": "reasoning_effort", "osaurus": "enable_thinking", "other": "none"}
REASONING_KEYS = ("reasoning_content", "reasoning")      # Osaurus's and Ollama's names for thinking text
SPECULATIVE = ("on", "off", "unknown")
DRAFT_KINDS = ("mtp", "dflash2", "none", "unknown")
# The default prompt sizes by the Mac's memory: (below this many GB, the sizes). A long prompt needs memory for its
# cache on top of the model's, and its prefill takes minutes on a small Mac.
PROMPT_SIZES_BY_MEMORY = ((24, (1024, 4096)), (48, (1024, 8192)), (None, (1024, 8192, 32768)))
PROMPT_SIZES_UNKNOWN = (1024, 8192)
PROMPT_TOKENS_MIN, PROMPT_TOKENS_MAX = 16, 262144
MAX_TOKENS_MIN, MAX_TOKENS_MAX = 2, 4096
RUNS_MAX = 50
SHORT_ANSWER_SHARE = 0.5      # a sample whose completion_tokens is under this share of --max-tokens is short
OSAURUS_APP_PLISTS = ("/Applications/Osaurus.app/Contents/Info.plist",)
OSAURUS_MTP_MODES = ("off", "family_default", "auto", "force_on")
OSAURUS_PLAIN_STRATEGIES = ("none", "autoregressive")
MODEL_PART = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
# Models known to be the same model and quantisation in Ollama and in Osaurus (from the Hugging Face repos and
# Ollama's registry, read 2026-11-30). None of them holds the same weights byte for byte: Ollama's NVFP4 builds
# are quantised by another tool than the MLX repos, and Ollama keeps the embeddings in BF16. Ids in lower case.
MATCHED_PAIRS = {
    "qwen3.8-27b-nvfp4": {
        "ollama": ("qwen3.8:27b-mlx", "qwen3.8:27b-nvfp4"),
        "osaurus": ("mlx-community/qwen3.8-27b-nvfp4",),
        "note": "Ollama's copy carries Qwen's MTP head and always uses it, the MLX copy has none: compare prefill"},
    "qwen3.8-27b-mxfp8": {
        "ollama": ("qwen3.8:27b-mxfp8",),
        "osaurus": ("osaurusai/qwen3.8-27b-mxfp8",),
        "note": "both carry the MTP head; Osaurus uses it only with Speculative Decoding set to On (Adaptive)"},
    "qwen3.8-27b-dflash2": {
        "ollama": ("qwen3.8:27b-dflash2-nvfp4",),
        "osaurus": ("mlx-community/qwen3.8-27b-nvfp4",),
        "note": "Osaurus with incoai/Qwen3.8-27B-DFlash2 as its DFlash 2 drafter folder; the drafters' precision "
                "differs"},
    "qwen3.5-4b-nvfp4": {
        "ollama": ("qwen3.5:4b-nvfp4", "qwen3.5:4b-mlx"),
        "osaurus": ("mlx-community/qwen3.5-4b-nvfp4",),
        "note": "Ollama keeps the tied embedding and output head in BF16, the MLX copy quantises it: prefill is the "
                "fairer number"},
}
# A time of day, which no file of this script holds: with the date it says roughly where on earth a run was. A date
# with a clock time after it, a clock time with its seconds, or one with a zone.
TIME_OF_DAY = re.compile(r"\d{4}-\d{2}-\d{2}[T ]\d{1,2}:\d{2}|(?<![\d:])\d{1,2}:\d{2}:\d{2}"
                         r"|(?<![\d:])\d{1,2}:\d{2} ?(?:UTC|GMT|[+-]\d{2}:?\d{2})(?![\d:])")
NAME_MIN = 3                  # a name shorter than this is too common a word to refuse
NAME_PART_MIN = 4             # a word of the full name shorter than this is refused only with the rest
CHECKS = ("same_mac", "same_settings", "on_power", "thinking_off", "same_weights", "same_draft_head",
          "same_speculative", "complete", "every_delta")
DECODE_ONLY_CHECKS = ("same_draft_head", "same_speculative")
MEASURES = ("decode", "prefill")

monotonic = time.monotonic    # the clock every timing reads (as osaurus bench's port does)


class Usage(Exception):
    """A command line this script can't run (exit 2)."""


class CheckFailed(Exception):
    """A measurement, a request or an input that didn't do what it must (exit 1)."""


class Refused(Exception):
    """An address, a loaded model, an out file or a text this script won't touch or write (exit 3)."""


class SampleError(Exception):
    """One request that gave no measurement."""


class KeyNeeded(SampleError):
    """Osaurus answered 401: it wants an access key."""


def say(msg):
    print(msg, file=sys.stderr, flush=True)


def utc_date():
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def account_home():
    """The account's own home folder, from the password database (never $HOME)."""
    return pwd.getpwuid(os.getuid()).pw_dir


def _num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _int(v):
    return v if isinstance(v, int) and not isinstance(v, bool) else None


def _str(v, limit=200):
    return v[:limit] if isinstance(v, str) and v.strip() else None

# ------------------------------------------------------------------ addresses: this Mac only


class Address(object):
    """A runner's address, http://HOST:PORT with HOST one of LOCAL_HOSTS; anything else is refused or a usage
    error before any connection exists."""

    def __init__(self, url, what):
        self.what = what
        try:
            parts = urllib.parse.urlsplit(str(url).strip())
            host = (parts.hostname or "").lower()
            port = parts.port
        except ValueError:
            raise Usage("%s isn't an address like http://127.0.0.1:11434" % what)
        if not parts.netloc:
            raise Usage("%s isn't an address like http://127.0.0.1:11434" % what)
        if host not in LOCAL_HOSTS:
            raise Refused("%s isn't on this Mac: this script talks only to 127.0.0.1, ::1 or localhost" % what)
        if parts.scheme != "http":
            raise Usage("%s must start with http:// (a runner on this Mac serves plain HTTP)" % what)
        if parts.username is not None or parts.password is not None:
            raise Usage("%s holds a user name or password; give http://HOST:PORT only" % what)
        if parts.path not in ("", "/") or parts.query or parts.fragment:
            raise Usage("%s holds a path; give http://HOST:PORT only (the script adds /v1/...)" % what)
        self.host = LOCAL_HOSTS[host]
        self.port = port or 80
        self.key = (self.host, self.port)


def open_connection(host, port, timeout):
    """The one place a connection is made. http.client follows no redirect and uses no proxy."""
    return http.client.HTTPConnection(host, port, timeout=timeout)


def connect(addr, timeout):
    if addr.host not in CONNECT_HOSTS:              # Address made sure; checked again where the socket starts
        raise Refused("%s isn't on this Mac" % addr.what)
    return open_connection(addr.host, addr.port, timeout)


def call(addr, method, path, body=None, headers=None, timeout=PROBE_TIMEOUT_S):
    """(status, the answer's JSON or None) of one request. A connection that fails raises OSError."""
    conn = connect(addr, timeout)
    try:
        hdrs = {"Accept": "application/json", "User-Agent": USER_AGENT}
        payload = None
        if body is not None:
            payload = json.dumps(body).encode("utf-8")
            hdrs["Content-Type"] = "application/json"
        hdrs.update(headers or {})
        conn.request(method, path, body=payload, headers=hdrs)
        resp = conn.getresponse()
        raw = resp.read(MAX_ANSWER_BYTES + 1)
        status = resp.status
    finally:
        conn.close()
    if len(raw) > MAX_ANSWER_BYTES:
        return status, None
    try:
        return status, json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return status, None


def answers(addr, method, path, body=None, headers=None, timeout=PROBE_TIMEOUT_S):
    """call(), with a connection that fails read as (None, None): nothing answers there."""
    try:
        return call(addr, method, path, body, headers, timeout)
    except (OSError, http.client.HTTPException):
        return None, None

# ------------------------------------------------------------------ the measurement (osaurus bench's method)


def make_prompt(target_tokens, nonce):
    body = "[%s] Please summarize the following text in one short sentence.\n\n" % nonce
    target_chars = target_tokens * 4
    while len(body) < target_chars:
        body += SENTENCE
    return body


def chat_request(model, prompt, max_tokens, thinking):
    body = {"model": model, "messages": [{"role": "user", "content": prompt}], "temperature": 0,
            "max_tokens": max_tokens, "stream": True, "stream_options": {"include_usage": True},
            "presence_penalty": 0, "frequency_penalty": 0}
    body.update(copy.deepcopy(THINKING_OFF[thinking]))
    return body


def read_stream(lines, clock=None):
    """Walk a streamed answer as osaurus bench does: each `data:` line's JSON, until [DONE]; anything else (Osaurus's
    `: ping` lines, its prefill and metrics chunks) is passed over. The clock is read at every delta that carries
    content or reasoning text, in the first choice. The usage block is the one with prompt_tokens and
    completion_tokens."""
    clock = clock or monotonic
    first = last = None
    usage = cached = reasoning_tokens = None
    content = reasoning = 0
    for raw in lines:
        line = (raw.decode("utf-8", "replace") if isinstance(raw, bytes) else str(raw)).strip()
        if not line.startswith("data: "):
            continue
        data = line[6:]
        if data == "[DONE]":
            break
        try:
            obj = json.loads(data)
        except ValueError:
            continue
        if not isinstance(obj, dict):
            continue
        u = obj.get("usage")
        if isinstance(u, dict) and "prompt_tokens" in u and "completion_tokens" in u:
            p, c = _int(u.get("prompt_tokens")), _int(u.get("completion_tokens"))
            if p is not None and c is not None and p >= 0 and c >= 0:
                usage = (p, c)
                details = u.get("prompt_tokens_details")
                cached = _int(details.get("cached_tokens")) if isinstance(details, dict) else None
                done = u.get("completion_tokens_details")
                reasoning_tokens = _int(done.get("reasoning_tokens")) if isinstance(done, dict) else None
        for choice in obj.get("choices") or []:
            delta = (choice.get("delta") if isinstance(choice, dict) else None) or {}
            if not isinstance(delta, dict):
                break
            said = bool(delta.get("content"))
            thought = any(delta.get(k) for k in REASONING_KEYS)
            if said or thought:
                now = clock()
                if first is None:
                    first = now
                last = now
                content += 1 if said else 0
                reasoning += 1 if thought else 0
            break
    return {"first": first, "last": last, "usage": usage, "cached_tokens": cached,
            "reasoning_tokens": reasoning_tokens, "content_deltas": content, "reasoning_deltas": reasoning}


def measure(start, seen):
    """One sample from read_stream's walk, by osaurus bench's arithmetic."""
    if seen["first"] is None:
        raise SampleError("no content delta")
    if seen["usage"] is None:
        raise SampleError("server sent no usage block")
    prompt_tokens, completion_tokens = seen["usage"]
    ttft = (seen["first"] - start) * 1000
    decode_s = seen["last"] - seen["first"]
    return {"ttft_ms": ttft,
            "decode_tps": (completion_tokens - 1) / decode_s if decode_s > 0 else 0.0,
            "prefill_tps": prompt_tokens / (ttft / 1000) if ttft > 0 else 0.0,
            "prompt_tokens": prompt_tokens, "completion_tokens": completion_tokens,
            "cached_tokens": seen["cached_tokens"], "reasoning_tokens": seen["reasoning_tokens"],
            "content_deltas": seen["content_deltas"], "reasoning_deltas": seen["reasoning_deltas"]}


def _problem(resp):
    """A short reason for a request the server refused: its status and its own error message, cut short."""
    try:
        raw = resp.read(4096)
        data = json.loads(raw.decode("utf-8", "replace"))
        err = data.get("error") if isinstance(data, dict) else None
        msg = err.get("message") if isinstance(err, dict) else err
    except (ValueError, OSError, http.client.HTTPException):
        msg = None
    return "HTTP %d%s" % (resp.status, (": " + " ".join(msg.split())[:160]) if isinstance(msg, str) else "")


def sample(addr, body, headers=None):
    """Send one streaming chat request and measure it."""
    payload = json.dumps(body).encode("utf-8")
    hdrs = {"Content-Type": "application/json", "Accept": "text/event-stream", "User-Agent": USER_AGENT}
    hdrs.update(headers or {})
    conn = connect(addr, REQUEST_TIMEOUT_S)
    try:
        start = monotonic()
        conn.request("POST", CHAT_PATH, body=payload, headers=hdrs)
        resp = conn.getresponse()
        if resp.status == 401:
            raise KeyNeeded(_problem(resp))
        if resp.status != 200:
            raise SampleError(_problem(resp))
        seen = read_stream(resp)
    finally:
        conn.close()
    return measure(start, seen)


def med(xs):
    return statistics.median(xs) if xs else None


def _r(v, n=3):
    return round(v, n) if _num(v) else v


def size_result(size, unc, cac, failed, max_tokens):
    """One prompt size's record: speed.py's keys (the medians and their samples), and what each sample said."""
    def stat(samples, key):
        vals = [_r(s[key]) for s in samples]
        return {"median": _r(med(vals)), "samples": vals}
    short = sum(1 for s in unc + cac if s["completion_tokens"] < SHORT_ANSWER_SHARE * max_tokens)
    rt = [s["reasoning_tokens"] for s in unc + cac if s["reasoning_tokens"] is not None]
    return {"target_prompt_tokens": size,
            "actual_prompt_tokens": [s["prompt_tokens"] for s in unc],
            "uncached": {k: stat(unc, k) for k in ("ttft_ms", "decode_tps", "prefill_tps")},
            "cached_ttft_ms": stat(cac, "ttft_ms"),
            "completion_tokens": {"uncached": [s["completion_tokens"] for s in unc],
                                  "cached": [s["completion_tokens"] for s in cac]},
            "cached_tokens": {"uncached": [s["cached_tokens"] for s in unc],
                              "cached": [s["cached_tokens"] for s in cac]},
            "content_deltas": sum(s["content_deltas"] for s in unc + cac),
            "reasoning_deltas": sum(s["reasoning_deltas"] for s in unc + cac),
            "reasoning_tokens": sum(rt) if rt else None,
            "short_answers": short, "runs_done": len(unc), "runs_failed": failed}


def default_sizes(memory_gb):
    """The prompt sizes for a Mac with this much memory (PROMPT_SIZES_BY_MEMORY)."""
    if not _num(memory_gb) or memory_gb <= 0:
        return PROMPT_SIZES_UNKNOWN
    for below, sizes in PROMPT_SIZES_BY_MEMORY:
        if below is None or memory_gb < below:
            return sizes
    return PROMPT_SIZES_UNKNOWN

# ------------------------------------------------------------------ the Mac


def _text(argv, timeout=20):
    try:
        r = subprocess.run(argv, capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL)
        return r.stdout if r.returncode == 0 else ""
    except (OSError, subprocess.SubprocessError):
        return ""


PROCESS_INFO_CODE = r"""
import ctypes
objc = ctypes.cdll.LoadLibrary("/usr/lib/libobjc.A.dylib")
ctypes.cdll.LoadLibrary("/System/Library/Frameworks/Foundation.framework/Foundation")
objc.objc_getClass.restype = ctypes.c_void_p
objc.objc_getClass.argtypes = [ctypes.c_char_p]
objc.sel_registerName.restype = ctypes.c_void_p
objc.sel_registerName.argtypes = [ctypes.c_char_p]
addr = ctypes.cast(objc.objc_msgSend, ctypes.c_void_p).value
obj = ctypes.CFUNCTYPE(ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p)(addr)
num = ctypes.CFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.c_void_p)(addr)
flag = ctypes.CFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)(addr)
has = ctypes.CFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p)(addr)
info = obj(objc.objc_getClass(b"NSProcessInfo"), objc.sel_registerName(b"processInfo"))
sel = objc.sel_registerName(b"isLowPowerModeEnabled")
low = ("1" if flag(info, sel) else "0") if has(info, objc.sel_registerName(b"respondsToSelector:"), sel) else "-"
print(low, num(info, objc.sel_registerName(b"thermalState")))
"""
THERMAL_STATES = {"0": "nominal", "1": "fair", "2": "serious", "3": "critical"}


def parse_process_info(text):
    """(Low Power Mode True/False/None, the thermal state) from PROCESS_INFO_CODE's line."""
    parts = (text or "").split()
    low = {"1": True, "0": False}.get(parts[0]) if parts else None
    return low, THERMAL_STATES.get(parts[1] if len(parts) > 1 else "", "unknown")


def process_info():
    """NSProcessInfo's Low Power Mode and thermal state, read in a child so a fault there can't stop the run."""
    return parse_process_info(_text([sys.executable or "/usr/bin/python3", "-I", "-B", "-c", PROCESS_INFO_CODE]))


def parse_pmset_batt(text):
    """ac, battery, ups or unknown, from `pmset -g batt`'s first line."""
    m = re.search(r"drawing from '([^']+)'", text or "")
    return {"ac power": "ac", "battery power": "battery", "ups power": "ups"}.get(
        m.group(1).strip().lower() if m else "", "unknown")


def parse_pmset_modes(text):
    """`pmset -g`'s lowpowermode and powermode values (None when absent)."""
    out = {}
    for key in ("lowpowermode", "powermode"):
        m = re.search(r"^\s*%s\s+(\d+)\s*$" % key, text or "", re.M)
        out[key] = int(m.group(1)) if m else None
    return out


def read_machine():
    """The Mac by its model id, chip, memory and macOS version, and how it runs now: power, Low Power Mode, heat."""
    mem = _text(["/usr/sbin/sysctl", "-n", "hw.memsize"]).strip()
    low, thermal = process_info()
    modes = parse_pmset_modes(_text(["/usr/bin/pmset", "-g"]))
    if low is None and modes["lowpowermode"] is not None:
        low = modes["lowpowermode"] == 1
    return {"model": _text(["/usr/sbin/sysctl", "-n", "hw.model"]).strip() or None,
            "chip": _text(["/usr/sbin/sysctl", "-n", "machdep.cpu.brand_string"]).strip() or None,
            "memory_gb": round(int(mem) / 2 ** 30) if mem.isdigit() else None,
            "macos": _text(["/usr/bin/sw_vers", "-productVersion"]).strip() or None,
            "power_source": parse_pmset_batt(_text(["/usr/bin/pmset", "-g", "batt"])),
            "low_power_mode": low, "pmset_powermode": modes["powermode"], "thermal_state": thermal}


def read_thermal():
    return process_info()[1]

# ------------------------------------------------------------------ private strings


def names_of(account, full_name, hosts):
    """The names no file may hold, from an account's name, its full name (whole, and each run of letters in it of
    NAME_PART_MIN or more on its own) and a Mac's names (each as given, and its first label)."""
    full_name = (full_name or "").strip()
    names = [account, full_name] + [w for w in re.findall(r"[^\W\d_]+", full_name) if len(w) >= NAME_PART_MIN]
    for h in hosts:
        h = (h or "").strip()
        names += [h, h.split(".")[0]]
    return [n for n in dict.fromkeys((n or "").strip() for n in names) if n]


def own_names():
    """names_of the account running this and this Mac (its host name, and the computer name and local host name
    System Settings shows under Sharing, read best effort)."""
    try:
        pw = pwd.getpwuid(os.getuid())
        account, full_name = pw.pw_name, (pw.pw_gecos or "").split(",")[0]
    except KeyError:
        account, full_name = "", ""
    try:
        host = socket.gethostname()
    except OSError:
        host = ""
    return names_of(account, full_name, [host] + [_text(["/usr/sbin/scutil", "--get", k], timeout=5)
                                                  for k in ("ComputerName", "LocalHostName")])


def private_names(text, names):
    """Which of `names` appear in `text` as whole words, in any letter case. A name shorter than NAME_MIN, or the
    generic "localhost", is too common a word to look for."""
    found = []
    for n in names:
        n = (n or "").strip()
        if len(n) < NAME_MIN or n.lower() == "localhost":
            continue
        if re.search(r"(?<![A-Za-z0-9])%s(?![A-Za-z0-9])" % re.escape(n), text, re.I):
            found.append(n)
    return found


def user_folders(text):
    """Whether `text` names a folder in /Users other than Shared, with or without a slash after it, in any case."""
    return any(m.rstrip(".").lower() != "shared"
               for m in re.findall(r"/Users/([^/\s\"'`$<>{}()\[\],;:*|\\]+)", text, re.I))


def private_kinds(text, home, names, secrets=()):
    """What kinds of private string `text` holds: "a path" (the account's home folder or any /Users/<name>), "a
    name" (one of `names`), "a time of day" (TIME_OF_DAY), "a secret" (one of `secrets`). Never the strings."""
    kinds = []
    homes = [h for h in {home, os.path.realpath(home)} if h and h != "/"]
    if any(h in text for h in homes) or user_folders(text):
        kinds.append("a path")
    if private_names(text, names):
        kinds.append("a name (the account's, this Mac's or one given with --refuse)")
    if TIME_OF_DAY.search(text):
        kinds.append("a time of day")
    if any(s and s in text for s in secrets):
        kinds.append("an access key")
    return kinds


def dump(doc):
    return json.dumps(doc, ensure_ascii=False, indent=1, sort_keys=True) + "\n"


def write_new(path, text):
    """Write `text` to `path`, which must not be there yet: created, never replaced, and nothing else written."""
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
    except FileExistsError:
        raise Refused("%s is there already: this script never writes over a file" % os.path.basename(path))
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(text)


def check_out(path):
    """An --out file this script may write: not there yet (exit 3), in a folder that is (exit 2)."""
    if os.path.lexists(path):
        raise Refused("%s is there already: this script never writes over a file" % os.path.basename(path))
    parent = os.path.dirname(os.path.abspath(path))
    if not os.path.isdir(parent):
        raise Usage("the folder for %s isn't there" % os.path.basename(path))

# ------------------------------------------------------------------ the runners


def same_ollama_name(name, model):
    n, m = (name or "").lower(), (model or "").lower()
    return n == m or n == m + ":latest" or m == n + ":latest"


def osaurus_names(name, model):
    """Whether a name in Osaurus's loaded list is `model`: its full org/repo id or its repo, in any case."""
    n, m = (name or "").lower(), (model or "").lower()
    return bool(n) and (n == m or n == m.split("/")[-1])


def loaded_models(kind, addr):
    """The models `kind` has loaded at `addr` (Ollama's /api/ps, Osaurus's /health), or None when no such runner
    answers there."""
    if kind == "ollama":
        st, data = answers(addr, "GET", "/api/ps")
        if st != 200 or not isinstance(data, dict) or not isinstance(data.get("models"), list):
            return None
        return [str(m.get("name") or m.get("model") or "?") for m in data["models"] if isinstance(m, dict)]
    st, data = answers(addr, "GET", "/health")
    if st != 200 or not isinstance(data, dict) or not isinstance(data.get("loaded"), list):
        return None
    return [str(x) for x in data["loaded"]]


def ollama_stop_commands(names):
    return "; ".join("ollama stop %s" % n for n in names)


def unload_ollama(addr, names):
    """Unload each of `names` from the Ollama at `addr` (keep_alive 0), then wait until /api/ps lists none."""
    for n in names:
        st, _ = answers(addr, "POST", "/api/generate", {"model": n, "keep_alive": 0}, timeout=60)
        if st != 200:
            raise CheckFailed("Ollama didn't unload %s (HTTP %s); unload it with: ollama stop %s" % (n, st, n))
    end = monotonic() + UNLOAD_WAIT_S
    while True:
        left = loaded_models("ollama", addr)
        if not left:
            return len(names)
        if monotonic() > end:
            raise CheckFailed("Ollama still has %d model(s) loaded; unload them with: %s"
                              % (len(left), ollama_stop_commands(left)))
        time.sleep(0.5)


def read_app_version(plists):
    """CFBundleShortVersionString of the first app bundle's Info.plist in `plists` that reads, else None."""
    for p in plists:
        try:
            with open(p, "rb") as f:
                v = plistlib.load(f).get("CFBundleShortVersionString")
        except (OSError, ValueError, plistlib.InvalidFileException, AttributeError):
            continue
        if isinstance(v, str) and re.match(r"^[0-9][0-9A-Za-z.+-]{0,40}$", v):
            return v
    return None


def _read_json(path, limit=MAX_HEADER_BYTES):
    with open(path, "rb") as f:
        raw = f.read(limit + 1)
    if len(raw) > limit:
        raise ValueError("too big")
    return json.loads(raw.decode("utf-8"))


def safetensors_names(path):
    """The tensor names in a .safetensors file's header (the 8-byte length and the JSON after it; no weights read)."""
    with open(path, "rb") as f:
        head = f.read(8)
        if len(head) != 8:
            raise ValueError("no header")
        n = struct.unpack("<Q", head)[0]
        if n > MAX_HEADER_BYTES:
            raise ValueError("header too big")
        data = json.loads(f.read(n).decode("utf-8"))
    return [k for k in data if k != "__metadata__"] if isinstance(data, dict) else []


def osaurus_folder(root, model):
    """What the model's folder in Osaurus's models folder says: the draft head (mtp entries in its weight index, or a
    dflash2/ drafter), its quantisation, its size and whether it carries an MTP tuning file. The folder's path is
    never returned."""
    unknown = {"kind": "unknown", "count": None, "source": "the model's folder in Osaurus's models folder isn't "
               "there (or Osaurus doesn't report its models folder)"}
    out = {"draft_head": unknown, "quantization": None, "size_bytes": None, "mtp_tuning_file": None}
    parts = (model or "").split("/")
    if (len(parts) != 2 or not all(MODEL_PART.match(p) and p not in (".", "..") for p in parts)
            or not isinstance(root, str) or not os.path.isabs(root)):
        return out
    folder = os.path.join(root, parts[0], parts[1])
    if not os.path.isdir(folder):
        return out
    names = None
    try:
        index = _read_json(os.path.join(folder, "model.safetensors.index.json"))
        wm = index.get("weight_map") if isinstance(index, dict) else None
        if isinstance(wm, dict):
            names = list(wm)
            total = (index.get("metadata") or {}).get("total_size") if isinstance(index.get("metadata"), dict) \
                else None
            out["size_bytes"] = _int(total)
    except (OSError, ValueError, UnicodeDecodeError):
        try:
            names = safetensors_names(os.path.join(folder, "model.safetensors"))
            out["size_bytes"] = os.path.getsize(os.path.join(folder, "model.safetensors"))
        except (OSError, ValueError, UnicodeDecodeError, struct.error):
            names = None
    try:
        cfg = _read_json(os.path.join(folder, "config.json"), 4 << 20)
        q = cfg.get("quantization") if isinstance(cfg, dict) else None
        if isinstance(q, dict):
            mode, bits, group = _str(q.get("mode"), 40), _int(q.get("bits")), _int(q.get("group_size"))
            out["quantization"] = " ".join(x for x in (mode or ("%d-bit" % bits if bits else None),
                                                       "gs%d" % group if group else None) if x) or None
    except (OSError, ValueError, UnicodeDecodeError):
        pass
    out["mtp_tuning_file"] = os.path.isfile(os.path.join(folder, "vmlx_mtp_tuning.json"))
    drafter = os.path.isdir(os.path.join(folder, "dflash2"))
    if names is None and not drafter:
        out["draft_head"] = dict(unknown, source="the model's folder has no weight index to read")
        return out
    n = sum(1 for k in (names or []) if "mtp" in k)
    if n:
        out["draft_head"] = {"kind": "mtp", "count": n, "source": "mtp entries in the model's weight index"}
    elif drafter:
        out["draft_head"] = {"kind": "dflash2", "count": 0, "source": "a dflash2 drafter in the model's folder"}
    else:
        out["draft_head"] = {"kind": "none", "count": 0, "source": "no mtp entries in the model's weight index"}
    return out


class SpeedRun(object):
    """One `run`: the checks before it, the runner's probes, the warm-up, the samples and the run file."""

    def __init__(self, a):
        self.a = a
        self.runner = a.runner
        self.model = a.model
        self.notes = []
        own = {"ollama": "--ollama-base", "osaurus": "--osaurus-base"}.get(a.runner)
        self.addr = Address(a.base or getattr(a, "%s_base" % a.runner, None),
                            "--base" if a.base or not own else own)
        self.others = {"ollama": Address(a.ollama_base, "--ollama-base"),
                       "osaurus": Address(a.osaurus_base, "--osaurus-base")}
        key = os.environ.get("OSAURUS_API_KEY", "").strip() if a.runner == "osaurus" else ""
        self.secret = key
        self.auth = {"Authorization": "Bearer %s" % key} if key else {}
        self.thinking = a.thinking_off or THINKING_DEFAULT[a.runner]

    def tag(self, msg):
        say("[%s] %s" % (self.runner_name(), msg))

    def runner_name(self):
        return self.a.runner_name if self.runner == "other" else self.runner

    # -------------------------------------------------------------- before anything is sent
    def check_others(self):
        """Refuse while another runner it knows has a model loaded (or, with --unload-other, unload Ollama's)."""
        out = {}
        for kind in KNOWN_RUNNERS:
            addr = self.others[kind]
            if kind == self.runner or addr.key == self.addr.key:
                continue
            names = loaded_models(kind, addr)
            out[kind] = {"answered": names is not None, "unloaded": 0}
            if not names:
                continue
            if kind == "ollama":
                if self.a.unload_other:
                    self.tag("unloading %d model(s) from Ollama (keep_alive 0): %s" % (len(names), ", ".join(names)))
                    out[kind]["unloaded"] = unload_ollama(addr, names)
                    continue
                raise Refused("Ollama has %d model(s) loaded (%s), which would share the Mac's memory with the run. "
                              "Unload them first: %s (or run this again with --unload-other)"
                              % (len(names), ", ".join(names), ollama_stop_commands(names)))
            raise Refused("Osaurus has %s loaded, which would share the Mac's memory with the run. Osaurus has no "
                          "unload request%s: wait until it unloads the model by itself (after its Unload After time, "
                          "30 s by default, in Osaurus's server settings) or quit Osaurus, then run this again"
                          % (", ".join(names), " (so --unload-other can't do it)" if self.a.unload_other else ""))
        return out

    # -------------------------------------------------------------- the runner under test
    def probe(self):
        if self.runner == "ollama":
            return self.probe_ollama()
        if self.runner == "osaurus":
            return self.probe_osaurus()
        return {"name": self.a.runner_name, "version": self.a.runner_version,
                "version_source": "declared" if self.a.runner_version else None}, \
            {"id": self.model, "source": None}, self.declared_head(None), None

    def declared_head(self, seen):
        """The draft head seen, or the one --draft-head declares when none could be seen."""
        if seen and seen["kind"] != "unknown":
            if self.a.draft_head and self.a.draft_head != seen["kind"]:
                self.notes.append("--draft-head said %s; the run saw %s" % (self.a.draft_head, seen["kind"]))
            return seen
        if self.a.draft_head:
            return {"kind": self.a.draft_head, "count": None, "source": "declared (--draft-head)"}
        return seen or {"kind": "unknown", "count": None, "source": "not visible to this script"}

    def probe_ollama(self):
        addr = self.addr
        st, v = answers(addr, "GET", "/api/version")
        if st != 200 or not isinstance(v, dict):
            raise CheckFailed("no Ollama answers at the address given (GET /api/version: %s)"
                              % ("nothing listening" if st is None else "HTTP %s" % st))
        version = _str(v.get("version"), 40)
        names = loaded_models("ollama", addr) or []
        busy = [n for n in names if not same_ollama_name(n, self.model)]
        if busy:
            raise Refused("the Ollama under test has %d other model(s) loaded (%s), which would share the Mac's "
                          "memory with the run. Unload them first: %s"
                          % (len(busy), ", ".join(busy), ollama_stop_commands(busy)))
        st, show = answers(addr, "POST", "/api/show", {"model": self.model, "verbose": True}, timeout=SHOW_TIMEOUT_S)
        if st == 404:
            raise CheckFailed("Ollama has no model %s: pull it first (ollama pull %s)" % (self.model, self.model))
        if st != 200 or not isinstance(show, dict):
            raise CheckFailed("Ollama didn't describe %s (POST /api/show: HTTP %s)" % (self.model, st))
        if show.get("remote_host") or show.get("remote_model"):
            raise Refused("%s is a cloud model: Ollama runs it off this Mac, so this script doesn't measure it"
                          % self.model)
        details = show.get("details") if isinstance(show.get("details"), dict) else {}
        info = show.get("model_info") if isinstance(show.get("model_info"), dict) else {}
        tensors = show.get("tensors")
        if isinstance(tensors, list):
            tnames = [t.get("name") or "" for t in tensors if isinstance(t, dict)]
            mtp = sum(1 for n in tnames if "mtp" in n)                   # the original's rule
            draft = sum(1 for n in tnames if n.startswith("draft."))
            if mtp:
                head = {"kind": "mtp", "count": mtp, "source": "mtp tensors in Ollama's /api/show"}
            elif draft:
                head = {"kind": "dflash2", "count": draft, "source": "draft tensors in Ollama's /api/show"}
            elif "dflash2" in self.model.lower():
                head = {"kind": "dflash2", "count": 0, "source": "the tag's name (/api/show lists no draft tensors)"}
            else:
                head = {"kind": "none", "count": 0, "source": "no mtp or draft tensors in Ollama's /api/show"}
        else:
            head = {"kind": "unknown", "count": None, "source": "Ollama's /api/show listed no tensors"}
        thinking = show.get("thinking") if isinstance(show.get("thinking"), dict) else {}
        values = thinking.get("values") if isinstance(thinking.get("values"), list) else None
        if values is not None and False not in values:
            self.notes.append("Ollama doesn't list thinking off (false) for this model: it may think anyway")
        size = digest = None
        st, tags = answers(addr, "GET", "/api/tags")
        for m in (tags.get("models") if isinstance(tags, dict) and isinstance(tags.get("models"), list) else []):
            if isinstance(m, dict) and same_ollama_name(m.get("name") or m.get("model"), self.model):
                size = _int(m.get("size"))
                digest = (_str(m.get("digest"), 80) or "")[:12] or None
                break
        model = {"id": self.model, "quantization": _str(details.get("quantization_level"), 40),
                 "parameter_size": _str(details.get("parameter_size"), 40), "format": _str(details.get("format"), 40),
                 "architecture": _str(info.get("general.architecture"), 60), "engine": _str(details.get("runner"), 40),
                 "size_bytes": size, "digest": digest,
                 "thinking_values": [x for x in values if isinstance(x, (bool, str))] if values is not None else None,
                 "source": "Ollama's /api/show and /api/tags"}
        source = "api" if version else None
        if not version and self.a.runner_version:
            version, source = self.a.runner_version, "declared"
        return {"name": "ollama", "version": version, "version_source": source}, model, \
            self.declared_head(head), None

    def probe_osaurus(self):
        addr = self.addr
        st, h = answers(addr, "GET", "/health")
        if st != 200 or not isinstance(h, dict) or "loaded" not in h:
            raise CheckFailed("no Osaurus answers at the address given (GET /health: %s)"
                              % ("nothing listening" if st is None else "HTTP %s" % st))
        busy = {"chat_active": _int(h.get("chat_active")) or 0, "http_inflight": _int(h.get("http_inflight")) or 0,
                "inflight": sum(v for v in (h.get("inflight") or {}).values() if _int(v))
                if isinstance(h.get("inflight"), dict) else 0}
        dist = h.get("distillation") if isinstance(h.get("distillation"), dict) else {}
        busy["distillation"] = bool(dist.get("active")) or bool(_int(dist.get("queued")))
        if any(busy.values()):
            self.notes.append("Osaurus was busy when the run began (a chat, a request or its memory work)")
            self.tag("note: Osaurus is busy with something else (%s); the samples may be slower"
                     % ", ".join(k for k, v in sorted(busy.items()) if v))
        version = read_app_version(OSAURUS_APP_PLISTS)
        source = "the app bundle" if version else None
        if not version and self.a.runner_version:
            version, source = self.a.runner_version, "declared"
        settings = {"readable": False, "mtp_mode": None, "drafter_folder_set": None, "stream_interval": None}
        st, s = answers(addr, "GET", "/admin/runtime-settings", headers=self.auth)
        doc = s.get("settings") if st == 200 and isinstance(s, dict) else None
        if isinstance(doc, dict):
            mtp = doc.get("mtp") if isinstance(doc.get("mtp"), dict) else {}
            gen = doc.get("generation") if isinstance(doc.get("generation"), dict) else {}
            mode = mtp.get("mode")
            settings = {"readable": True,
                        "mtp_mode": mode if mode in OSAURUS_MTP_MODES else ("other" if mode is not None else None),
                        "drafter_folder_set": bool(mtp.get("dflash2DrafterPath")),
                        "stream_interval": _int(gen.get("streamInterval"))}
            if (settings["stream_interval"] or 1) > 1:
                self.notes.append("Osaurus groups its deltas (generation.streamInterval %d): both timings are late"
                                  % settings["stream_interval"])
        scan = h.get("local_model_scan") if isinstance(h.get("local_model_scan"), dict) else {}
        folder = osaurus_folder(scan.get("root"), self.model)
        model = {"id": self.model, "quantization": folder["quantization"], "size_bytes": folder["size_bytes"],
                 "mtp_tuning_file": folder["mtp_tuning_file"],
                 "source": "the model's folder" if folder["draft_head"]["kind"] != "unknown" else None}
        self.osaurus_busy = busy
        return {"name": "osaurus", "version": version, "version_source": source}, model, \
            self.declared_head(folder["draft_head"]), settings

    # -------------------------------------------------------------- after the warm-up
    def after_warm_up(self, model, head):
        """What the runner says once the model is loaded: Osaurus's draft strategy (and that it ran the model
        itself), Ollama's engine and context. Returns (speculative, head)."""
        declared = self.a.speculative
        if self.runner == "ollama":
            st, ps = answers(self.addr, "GET", "/api/ps")
            for m in (ps.get("models") if isinstance(ps, dict) and isinstance(ps.get("models"), list) else []):
                if isinstance(m, dict) and same_ollama_name(m.get("name") or m.get("model"), self.model):
                    det = m.get("details") if isinstance(m.get("details"), dict) else {}
                    model["engine"] = model.get("engine") or _str(m.get("runner"), 40) or _str(det.get("runner"), 40)
                    model["context_length"] = _int(m.get("context_length"))
            value = {"mtp": "on", "dflash2": "on", "none": "off"}.get(head["kind"], "unknown")
            spec = {"value": value, "source": "the draft head: Ollama uses any draft a model ships, on every "
                    "request, with no setting", "strategy": None, "depth": None, "declared": declared}
            if value == "unknown" and declared:
                spec.update(value=declared, source="declared (--speculative)")
            elif declared and declared != value:
                self.notes.append("--speculative said %s; Ollama's rule gives %s" % (declared, value))
            return spec, head
        if self.runner == "osaurus":
            st, h = answers(self.addr, "GET", "/health")
            loaded = h.get("loaded") if isinstance(h, dict) and isinstance(h.get("loaded"), list) else []
            mine = [str(n) for n in loaded if osaurus_names(str(n), self.model)]
            if not mine:
                raise CheckFailed("after the warm-up Osaurus doesn't list %s among its loaded models, so it didn't run "
                                  "the model itself (a model id with a provider's prefix, such as ollama/, is passed "
                                  "on to that provider). Give the model's own org/repo id" % self.model)
            row = {}
            for r in (h.get("resident_models") if isinstance(h.get("resident_models"), list) else []):
                if isinstance(r, dict) and str(r.get("name")) in mine:
                    row = r
                    break
            strategy = _str(row.get("draft_strategy"), 60)
            depth = _int(row.get("native_mtp_depth"))
            if strategy:
                value = "off" if strategy in OSAURUS_PLAIN_STRATEGIES else "on"
                spec = {"value": value, "source": "Osaurus's /health (the loaded model's draft strategy)",
                        "strategy": strategy, "depth": depth, "declared": declared}
                if declared and declared != value:
                    self.notes.append("--speculative said %s; Osaurus reports %s" % (declared, value))
                if strategy.startswith("dflash2") and head["kind"] in ("none", "unknown"):
                    head = {"kind": "dflash2", "count": None, "source": "Osaurus's /health: a DFlash 2 drafter"}
                elif strategy.startswith("native_mtp") and head["kind"] == "unknown":
                    head = {"kind": "mtp", "count": None, "source": "Osaurus's /health: the model's MTP head"}
                return spec, head
            return ({"value": declared or "unknown", "source": "declared (--speculative)" if declared else
                     "Osaurus's /health didn't report it", "strategy": None, "depth": None, "declared": declared},
                    head)
        return ({"value": declared, "source": "declared (--speculative)", "strategy": None, "depth": None,
                 "declared": declared}, head)

    # -------------------------------------------------------------- the run
    def go(self):
        a = self.a
        check_out(a.out)
        machine = read_machine()
        sizes = tuple(a.sizes) if a.sizes else default_sizes(machine.get("memory_gb"))
        if machine["power_source"] != "ac" or machine["low_power_mode"] is not False:
            self.tag("note: the Mac is on %s power%s; combine will call such a pair not comparable"
                     % (machine["power_source"], " with Low Power Mode on" if machine["low_power_mode"] else
                        "" if machine["low_power_mode"] is False else ", Low Power Mode unknown"))
        others = self.check_others()
        runner, model, head, settings = self.probe()
        self.tag("draft head: %s (%s)" % (head["kind"], head["source"]))
        self.tag("thinking off with: %s" % self.thinking)
        self.tag("warm-up (model load excluded from samples)...")
        thoughts = {"reasoning_deltas": 0, "reasoning_tokens": None}
        t = monotonic()
        try:
            warm = sample(self.addr, chat_request(self.model, WARMUP_PROMPT, WARMUP_TOKENS, self.thinking), self.auth)
        except KeyNeeded as e:
            raise CheckFailed("%s asks for an access key (%s). Osaurus does once it is exposed to the network, as "
                              "pairing a phone does: set OSAURUS_API_KEY to a key made in Osaurus and run this again"
                              % (self.runner_name(), e))
        except (SampleError, OSError, http.client.HTTPException) as e:
            raise CheckFailed("the warm-up request failed: %s" % _why(e))
        warm_s = monotonic() - t
        thoughts["reasoning_deltas"] += warm["reasoning_deltas"]
        spec, head = self.after_warm_up(model, head)
        self.tag("speculative decoding: %s (%s)" % (spec["value"], spec["source"]))
        results, failed_total = [], 0
        for size in sizes:
            unc, cac, failed = [], [], 0
            for run in range(a.runs):
                prompt = make_prompt(size, "run%d-%s" % (run, uuid.uuid4()))
                body = chat_request(self.model, prompt, a.max_tokens, self.thinking)
                try:
                    s1 = sample(self.addr, body, self.auth)
                    s2 = sample(self.addr, body, self.auth)
                except (SampleError, OSError, http.client.HTTPException) as e:   # reported, and the run goes on
                    say("  prompt~%d run %d failed: %s" % (size, run + 1, _why(e)))
                    failed += 1
                    continue
                unc.append(s1)
                cac.append(s2)
                say("  prompt~%d run %d: uncached TTFT %.0f ms -> cached %.0f ms, decode %.1f tok/s%s"
                    % (size, run + 1, s1["ttft_ms"], s2["ttft_ms"], s1["decode_tps"],
                       ", %d reasoning deltas" % (s1["reasoning_deltas"] + s2["reasoning_deltas"])
                       if s1["reasoning_deltas"] + s2["reasoning_deltas"] else ""))
            failed_total += failed
            r = size_result(size, unc, cac, failed, a.max_tokens)
            thoughts["reasoning_deltas"] += r["reasoning_deltas"]
            if r["reasoning_tokens"] is not None:
                thoughts["reasoning_tokens"] = (thoughts["reasoning_tokens"] or 0) + r["reasoning_tokens"]
            results.append(r)
        if not any(r["runs_done"] for r in results):
            raise CheckFailed("no run gave a measurement; nothing written")
        machine["thermal_state_end"] = read_thermal()
        thoughts["warmup_reasoning_deltas"] = warm["reasoning_deltas"]
        thoughts["seen"] = bool(thoughts["reasoning_deltas"] or thoughts["reasoning_tokens"])
        if thoughts["seen"]:
            self.tag("note: the model thought anyway (%d reasoning deltas): combine will call such a pair not "
                     "comparable" % thoughts["reasoning_deltas"])
        report = {"contract": CONTRACT, "version": SCRIPT_VERSION, "date": utc_date(), "machine": machine,
                  "runner": runner, "model": model, "draft_head": head, "speculative": spec,
                  "runner_settings": settings, "other_runners": others,
                  "request": {"endpoint": CHAT_PATH, "temperature": 0, "presence_penalty": 0, "frequency_penalty": 0,
                              "stream_usage": True, "thinking_off": self.thinking,
                              "thinking_fields": copy.deepcopy(THINKING_OFF[self.thinking])},
                  "settings": {"prompt_tokens": list(sizes),
                               "prompt_tokens_from": "--prompt-tokens" if a.sizes else "the Mac's memory",
                               "runs": a.runs, "max_tokens": a.max_tokens},
                  "warmup_seconds": _r(warm_s), "thinking": thoughts, "results": results,
                  "notes": self.notes}
        if self.runner == "osaurus":
            report["runner_busy_at_start"] = self.osaurus_busy
        text = dump(report)
        kinds = private_kinds(text, account_home(), own_names(), [self.secret] if self.secret else [])
        if kinds:
            raise Refused("the run file would hold %s; not written" % " and ".join(kinds))
        write_new(a.out, text)
        say("wrote %s" % os.path.basename(a.out))
        if failed_total:
            say("failed: %d run(s) gave no measurement; the file says which sizes" % failed_total)
            return 1
        return 0


def _why(e):
    return str(e) if isinstance(e, SampleError) else "%s%s" % (type(e).__name__, (": %s" % e) if str(e) else "")

# ------------------------------------------------------------------ the pair


def load_run(path):
    """A run file's text and its JSON, or CheckFailed."""
    name = os.path.basename(str(path))
    try:
        with open(str(path), "r", encoding="utf-8") as f:
            doc = json.loads(f.read())
    except (OSError, ValueError) as e:
        raise CheckFailed("%s can't be read as JSON (%s)" % (name, type(e).__name__))
    return name, doc


def check_run(name, doc):
    if not isinstance(doc, dict) or doc.get("contract") != CONTRACT:
        raise CheckFailed("%s isn't a run file of this script (contract %s)"
                          % (name, json.dumps(doc.get("contract") if isinstance(doc, dict) else None)))
    v = doc.get("version")
    if not isinstance(v, int) or isinstance(v, bool) or v != SCRIPT_VERSION:
        raise CheckFailed("%s is version %s of the run file, not %d" % (name, json.dumps(v), SCRIPT_VERSION))
    if not isinstance(doc.get("results"), list) or not isinstance(doc.get("settings"), dict):
        raise CheckFailed("%s holds no results" % name)


def _get(d, *keys):
    for k in keys:
        d = d.get(k) if isinstance(d, dict) else None
    return d


def pairs_of(runner, model_id):
    m = (model_id or "").lower()
    return {k for k, p in MATCHED_PAIRS.items() if m in p.get(runner, ())}


def same_weights(a, b, declared):
    """(held, how) for check 5."""
    ra, rb = _get(a, "runner", "name"), _get(b, "runner", "name")
    ma, mb = _get(a, "model", "id"), _get(b, "model", "id")
    if ra == rb and isinstance(ma, str) and ma.lower() == (mb or "").lower():
        return True, "the same model id on the same runner"
    da, db = _get(a, "model", "digest"), _get(b, "model", "digest")
    if ra == rb == "ollama" and da and da == db:
        return True, "the same Ollama digest"
    pa, pb = pairs_of(ra, ma), pairs_of(rb, mb)
    if pa and pb:
        common = sorted(pa & pb)
        if common:
            return True, "a matched pair, %s: the same model and quantisation, not the same bytes (%s)" % (
                common[0], MATCHED_PAIRS[common[0]]["note"])
        return False, "the two models are from different matched pairs (%s against %s)" % (
            ", ".join(sorted(pa)), ", ".join(sorted(pb)))
    if declared == "yes":
        return True, "declared the same with --same-weights yes (not in the table of matched pairs)"
    if declared == "no":
        return False, "declared different with --same-weights no"
    return False, "can't tell: the models aren't a matched pair in the table; give --same-weights yes or no"


def _sizes(run):
    return [r.get("target_prompt_tokens") for r in run.get("results") or [] if isinstance(r, dict)]


def fairness(a, b, declared):
    """The nine checks of the docstring, in CHECKS order: each {"check", "held", "detail", "affects"}."""
    out = []

    def add(name, held, detail):
        out.append({"check": name, "held": bool(held), "detail": detail,
                    "affects": ["decode"] if name in DECODE_ONLY_CHECKS else list(MEASURES)})
    mac = [(k, _get(a, "machine", k), _get(b, "machine", k)) for k in ("model", "chip", "memory_gb")]
    bad = [k for k, x, y in mac if x is None or x != y]
    add("same_mac", not bad, "the same Mac model, chip and memory" if not bad else
        "these differ or are unknown: %s" % ", ".join(bad))
    st = [(k, _get(a, "settings", k), _get(b, "settings", k)) for k in ("prompt_tokens", "runs", "max_tokens")]
    bad = [k for k, x, y in st if x is None or x != y]
    add("same_settings", not bad, "the same prompt sizes, runs and max tokens" if not bad else
        "these differ: %s" % ", ".join(bad))
    power = []
    for label, r in (("first", a), ("second", b)):
        src, low = _get(r, "machine", "power_source"), _get(r, "machine", "low_power_mode")
        if src != "ac":
            power.append("the %s run was on %s power" % (label, src or "unknown"))
        if low is not False:
            power.append("the %s run had Low Power Mode %s" % (label, "on" if low else "unknown"))
    add("on_power", not power, "both on AC power with Low Power Mode off" if not power else "; ".join(power))
    thought = [label for label, r in (("first", a), ("second", b))
               if _get(r, "thinking", "seen") is not False]
    add("thinking_off", not thought, "no reasoning seen in either run" if not thought else
        "reasoning seen (or not recorded) in the %s run" % " and the ".join(thought))
    held, how = same_weights(a, b, declared)
    add("same_weights", held, how)
    ka, kb = _get(a, "draft_head", "kind"), _get(b, "draft_head", "kind")
    known = ka in ("mtp", "dflash2", "none") and kb in ("mtp", "dflash2", "none")
    add("same_draft_head", known and ka == kb, "%s on both" % ka if known and ka == kb else
        "%s against %s" % (ka or "unknown", kb or "unknown"))
    sa, sb = _get(a, "speculative", "value"), _get(b, "speculative", "value")
    known = sa in ("on", "off") and sb in ("on", "off")
    add("same_speculative", known and sa == sb, "%s on both" % sa if known and sa == sb else
        "%s against %s" % (sa or "unknown", sb or "unknown"))
    gaps = []
    for label, r in (("first", a), ("second", b)):
        runs = _get(r, "settings", "runs")
        for res in r.get("results") or []:
            if not isinstance(res, dict) or res.get("runs_done") != runs:
                gaps.append("the %s run measured %s of %s runs at %s tokens" % (
                    label, res.get("runs_done") if isinstance(res, dict) else "?", runs,
                    res.get("target_prompt_tokens") if isinstance(res, dict) else "?"))
    if _sizes(a) != _sizes(b):
        gaps.append("the two runs measured other prompt sizes")
    add("complete", not gaps, "every run of every size measured in both" if not gaps else "; ".join(gaps))
    grouped = [label for label, r in (("first", a), ("second", b))
               if (_int(_get(r, "runner_settings", "stream_interval")) or 1) > 1]
    add("every_delta", not grouped, "no run reports grouped deltas" if not grouped else
        "the %s run's Osaurus groups its deltas (generation.streamInterval above 1)" % " and the ".join(grouped))
    return out


def judge(ratio, tolerance=None):
    """The second runner against the first from its rate's ratio: "faster", "about as fast" or "slower". About as
    fast means each reaches at least the tolerance (ABOUT_AS_FAST, read at each call) of the other's rate; ratios
    are compared to 6 decimals, so a ratio of exactly the tolerance is about as fast."""
    tolerance = ABOUT_AS_FAST if tolerance is None else tolerance
    if not _num(ratio) or ratio <= 0:
        return None
    if round(ratio, 6) < tolerance:
        return "slower"
    if round(1.0 / ratio, 6) < tolerance:
        return "faster"
    return "about as fast"


def _ratio(x, y):
    return y / x if _num(x) and _num(y) and x > 0 and y > 0 else None


def verdicts(a, b, checks):
    """By prompt size and overall: decode and prefill judged (or "not comparable" where a check that touches them
    failed), the first token and the cached prompt reported."""
    tainted = {m: [c["check"] for c in checks if not c["held"] and m in c["affects"]] for m in MEASURES}
    by_b = {r.get("target_prompt_tokens"): r for r in b.get("results") or [] if isinstance(r, dict)}
    rows, ratios = [], {m: [] for m in MEASURES}
    for ra in a.get("results") or []:
        if not isinstance(ra, dict) or ra.get("target_prompt_tokens") not in by_b:
            continue
        rb = by_b[ra["target_prompt_tokens"]]
        row = {"target_prompt_tokens": ra["target_prompt_tokens"],
               "actual_prompt_tokens": {"first": med(ra.get("actual_prompt_tokens") or []),
                                        "second": med(rb.get("actual_prompt_tokens") or [])}}
        for m, key in (("decode", "decode_tps"), ("prefill", "prefill_tps")):
            x, y = _get(ra, "uncached", key, "median"), _get(rb, "uncached", key, "median")
            r = _ratio(x, y)
            if r is not None:
                ratios[m].append(r)
            row[m] = {"first": x, "second": y, "ratio": _r(r),
                      "verdict": "no data" if r is None else "not comparable" if tainted[m] else judge(r)}
        for m, path in (("ttft_ms", ("uncached", "ttft_ms", "median")), ("cached_ttft_ms", ("cached_ttft_ms",
                                                                                            "median"))):
            x, y = _get(ra, *path), _get(rb, *path)
            row[m] = {"first": x, "second": y, "ratio": _r(_ratio(x, y)), "verdict": "reported, not judged"}
        rows.append(row)
    overall = {}
    for m in MEASURES:
        r = med(ratios[m])
        overall[m] = {"ratio": _r(r), "sizes": len(ratios[m]),
                      "verdict": "no data" if r is None else "not comparable" if tainted[m] else judge(r),
                      "not_comparable_because": tainted[m]}
    return rows, overall


def combine(paths, out, same=None, refuse=(), home=None, names=None):
    """Write the pair file for two run files (the first runner's, then the second's). Returns the pair."""
    if len(paths) != 2:
        raise Usage("combine takes two run files, the first runner's and the second's")
    check_out(out)
    home = home or account_home()
    names = list(own_names() if names is None else names) + list(refuse)
    runs = []
    for p in paths:
        name, doc = load_run(p)
        kinds = private_kinds(dump(doc), home, names)
        if kinds:
            raise Refused("%s holds %s; not combined" % (name, " and ".join(kinds)))
        check_run(name, doc)
        runs.append(doc)
    a, b = runs
    checks = fairness(a, b, same)
    rows, overall = verdicts(a, b, checks)
    comparable = all(c["held"] for c in checks)
    pair = {"contract": PAIR_CONTRACT, "version": SCRIPT_VERSION, "tolerance": ABOUT_AS_FAST,
            "first": a, "second": b, "checks": checks,
            "comparable": {m: not overall[m]["not_comparable_because"] for m in MEASURES},
            "verdict": "comparable" if comparable else "not comparable",
            "results": {"by_size": rows, "overall": overall},
            "same_weights_declared": same}
    text = dump(pair)
    kinds = private_kinds(text, home, names)
    if kinds:
        raise Refused("the pair would hold %s; not written" % " and ".join(kinds))
    write_new(out, text)
    return pair

# ------------------------------------------------------------------ the table


def _rate(v):
    return "-" if not _num(v) else "%.1f tok/s" % v


def _secs(ms):
    return "-" if not _num(ms) else "%.2f s" % (ms / 1000.0)


def _x(r):
    return "-" if not _num(r) else "%.2f" % r


def _count(v):
    return "-" if not _num(v) else "%d" % round(v)


def _gb(b):
    return "-" if not _num(b) else "%.1f GB" % (b / 1e9)


def _runner_line(r):
    run = r.get("runner") or {}
    return "%s %s" % (run.get("name") or "?", run.get("version") or "(version unknown)")


def _cell(v):
    return str(v if v is not None else "-").replace("|", "/").replace("\n", " ")


def table(pair):
    """The pair as Markdown: what ran, the checks, and a row per prompt size and measure."""
    a, b = pair["first"], pair["second"]
    m = a.get("machine") or {}
    lines = ["**Runner speed: %s against %s** (%s, %s GB, %s, macOS %s)" % (
        _cell(_runner_line(b)), _cell(_runner_line(a)), _cell(m.get("chip")), _cell(m.get("memory_gb")),
        _cell(m.get("model")), _cell(m.get("macos"))), "",
        "| | First runner | Second runner |", "|---|---|---|"]

    def both(label, f):
        lines.append("| %s | %s | %s |" % (label, _cell(f(a)), _cell(f(b))))
    both("Runner", _runner_line)
    both("Model", lambda r: _get(r, "model", "id"))
    both("Quantisation, size", lambda r: "%s, %s" % (_get(r, "model", "quantization") or "-",
                                                    _gb(_get(r, "model", "size_bytes"))))
    both("Draft head", lambda r: "%s%s" % (_get(r, "draft_head", "kind"), " (%s)" % _get(r, "draft_head", "count")
                                           if _get(r, "draft_head", "count") else ""))
    both("Speculative decoding", lambda r: "%s%s" % (_get(r, "speculative", "value"),
                                                     " (%s)" % _get(r, "speculative", "strategy")
                                                     if _get(r, "speculative", "strategy") else ""))
    both("Thinking off with", lambda r: _get(r, "request", "thinking_off"))
    both("Reasoning deltas seen", lambda r: _get(r, "thinking", "reasoning_deltas"))
    both("Power", lambda r: "%s, Low Power Mode %s" % (_get(r, "machine", "power_source"),
                                                       {True: "on", False: "off"}.get(
                                                           _get(r, "machine", "low_power_mode"), "unknown")))
    both("Date", lambda r: r.get("date"))
    failed = [c for c in pair.get("checks") or [] if not c.get("held")]
    lines += ["", "Fairness: %d of %d checks hold.%s" % (
        len(pair.get("checks") or []) - len(failed), len(pair.get("checks") or []),
        (" Failed: " + "; ".join("%s (%s)" % (c["check"].replace("_", " "), c["detail"]) for c in failed))
        if failed else ""), "",
        "| Prompt (tokens) | Measure | First | Second | Second / first | Verdict |",
        "|---|---|---|---|---|---|"]
    for row in (pair.get("results") or {}).get("by_size") or []:
        act = row.get("actual_prompt_tokens") or {}
        head = "%s (%s / %s)" % (row["target_prompt_tokens"], _count(act.get("first")), _count(act.get("second")))
        for i, (label, key, fmt) in enumerate((("Prefill", "prefill", _rate), ("Decode", "decode", _rate),
                                               ("First token", "ttft_ms", _secs),
                                               ("Same prompt again", "cached_ttft_ms", _secs))):
            c = row.get(key) or {}
            lines.append("| %s | %s | %s | %s | %s | %s |" % (
                head if i == 0 else "", label, fmt(c.get("first")), fmt(c.get("second")), _x(c.get("ratio")),
                _cell(c.get("verdict"))))
    overall = (pair.get("results") or {}).get("overall") or {}
    for i, (label, key) in enumerate((("Prefill", "prefill"), ("Decode", "decode"))):
        c = overall.get(key) or {}
        lines.append("| %s | %s | | | %s | %s |" % ("Overall" if i == 0 else "", label, _x(c.get("ratio")),
                                                    _cell(c.get("verdict"))))
    lines += ["", "Verdict: %s. \"About as fast\" means each runner reaches at least %d%% of the other's rate; "
              "overall is the median of the sizes' ratios." % (pair.get("verdict"),
                                                               round(100 * (pair.get("tolerance") or 0)))]
    return "\n".join(lines) + "\n"


def show_table(path, home=None, names=None):
    name, doc = load_run(path)
    home = home or account_home()
    names = own_names() if names is None else names
    kinds = private_kinds(dump(doc), home, names)
    if kinds:
        raise Refused("%s holds %s; no table printed" % (name, " and ".join(kinds)))
    if not isinstance(doc, dict) or doc.get("contract") != PAIR_CONTRACT or doc.get("version") != SCRIPT_VERSION \
            or not isinstance(doc.get("first"), dict) or not isinstance(doc.get("second"), dict):
        raise CheckFailed("%s isn't a pair file of this script (combine writes one)" % name)
    text = table(doc)
    kinds = private_kinds(text, home, names)
    if kinds:
        raise Refused("the table would hold %s; not printed" % " and ".join(kinds))
    return text

# ------------------------------------------------------------------ the command line


def _sizes_arg(text):
    try:
        sizes = [int(x) for x in str(text).split(",") if x.strip()]
    except ValueError:
        raise argparse.ArgumentTypeError("a comma-separated list of token counts, such as 1024,8192")
    if not sizes or any(not PROMPT_TOKENS_MIN <= s <= PROMPT_TOKENS_MAX for s in sizes):
        raise argparse.ArgumentTypeError("each size from %d to %d tokens" % (PROMPT_TOKENS_MIN, PROMPT_TOKENS_MAX))
    if len(set(sizes)) != len(sizes):
        raise argparse.ArgumentTypeError("each size once")
    return sizes


def _memory_help():
    rows = []
    low = 0
    for below, sizes in PROMPT_SIZES_BY_MEMORY:
        rows.append("%s: %s" % ("under %d GB" % below if below else "%d GB or more" % low,
                                ",".join(str(s) for s in sizes)))
        low = below or low
    return "; ".join(rows)


def build_parser():
    ap = argparse.ArgumentParser(
        prog="bench_runner_speed.py", formatter_class=argparse.RawDescriptionHelpFormatter,
        description="How fast one model runs behind a runner on this Mac (Ollama, Osaurus or another), and whether "
                    "two runners are as fast. The script's docstring says what it measures and refuses.",
        epilog="Exit codes: 0 done; 1 a check failed (a measurement, a refused request, an unreadable input, or a "
               "pair that isn't comparable); 2 usage; 3 refused (an address off this Mac, a model loaded elsewhere, "
               "an out file that is there already, a cloud model, or private text).")
    sub = ap.add_subparsers(dest="cmd", metavar="run|combine|table")
    p = sub.add_parser("run", help="measure one model behind one runner and write a run file",
                       description="Measure one model behind one runner and write a run file.")
    p.add_argument("--runner", required=True, choices=RUNNERS,
                   help="the runner under test: ollama, osaurus, or other (any server with an OpenAI-compatible "
                        "/v1/chat/completions; needs --base and --speculative)")
    p.add_argument("--model", required=True, metavar="ID",
                   help="the model id as the runner names it: an Ollama tag (name it fully, such as "
                        "qwen3.5:4b-nvfp4) or, for Osaurus, the model's full Hugging Face id, org/repo")
    p.add_argument("--out", required=True, metavar="FILE",
                   help="the run file to write; refused if it is there already, and its folder must be")
    p.add_argument("--base", metavar="URL",
                   help="the address of the runner under test, http://HOST:PORT with HOST 127.0.0.1, ::1 or "
                        "localhost: required for other; for ollama and osaurus it defaults to --ollama-base and "
                        "--osaurus-base")
    p.add_argument("--prompt-tokens", dest="sizes", type=_sizes_arg, metavar="N,N,...",
                   help="the prompt sizes in tokens, comma-separated (default by the Mac's memory: %s)"
                        % _memory_help())
    p.add_argument("--runs", type=int, default=3, metavar="N",
                   help="runs per prompt size, each an uncached and a cached request (default %(default)s)")
    p.add_argument("--max-tokens", type=int, default=128, metavar="N",
                   help="the most tokens each answer may have (default %(default)s)")
    p.add_argument("--thinking-off", choices=sorted(THINKING_OFF), metavar="FIELD",
                   help="the request field that turns thinking off: reasoning_effort (\"none\"), enable_thinking "
                        "(false), chat_template_kwargs (enable_thinking false) or none (send nothing). Default: "
                        "reasoning_effort for ollama, enable_thinking for osaurus, none for other")
    p.add_argument("--speculative", choices=SPECULATIVE,
                   help="whether the runner uses speculative decoding, for a runner that doesn't report it: "
                        "required for other; for ollama and osaurus what they report wins")
    p.add_argument("--draft-head", choices=DRAFT_KINDS,
                   help="the model's draft head (mtp, dflash2, none or unknown), when this script can't see it: "
                        "another runner's model, or an Osaurus model outside the models folder it reports")
    p.add_argument("--runner-name", default="other", metavar="NAME",
                   help="with --runner other: the runner's name in the run file (default %(default)s)")
    p.add_argument("--runner-version", metavar="TEXT",
                   help="the runner's version, when this script can't read it: another runner's, or an Osaurus "
                        "app that isn't in /Applications")
    p.add_argument("--ollama-base", default=DEFAULT_BASE["ollama"], metavar="URL",
                   help="where Ollama listens: the runner under test with --runner ollama (unless --base names "
                        "another address), and checked for loaded models before any other runner's run (default "
                        "%(default)s)")
    p.add_argument("--osaurus-base", default=DEFAULT_BASE["osaurus"], metavar="URL",
                   help="where Osaurus listens: the runner under test with --runner osaurus (unless --base names "
                        "another address), and checked for loaded models before any other runner's run (default "
                        "%(default)s)")
    p.add_argument("--unload-other", action="store_true",
                   help="unload the models another runner's Ollama has loaded (keep_alive 0) instead of refusing; "
                        "never the runner under test, and Osaurus has no unload request")
    p = sub.add_parser("combine", help="check two run files for fairness and write the pair file to attach",
                       description="Check two run files for fairness and write the pair file to attach to an issue.")
    p.add_argument("--out", required=True, metavar="FILE",
                   help="the pair file to write; refused if it is there already")
    p.add_argument("--same-weights", choices=("yes", "no"),
                   help="whether the two models hold the same weights, for models the table of matched pairs "
                        "doesn't know")
    p.add_argument("--refuse", action="append", default=[], metavar="NAME",
                   help="another name the pair must not hold, such as another Mac's host name (repeatable; at least "
                        "%d characters; matched as a whole word in any letter case)" % NAME_MIN)
    p.add_argument("runs", nargs="+", metavar="RUN.json",
                   help="the two run files: the first runner's, then the second's (the ratios are second over "
                        "first)")
    p = sub.add_parser("table", help="print a pair file as a Markdown table to paste into the issue",
                       description="Print a pair file as a Markdown table to paste into the issue.")
    p.add_argument("pair", metavar="PAIR.json", help="the file combine wrote")
    return ap


def check_run_args(ap, a):
    if a.runner == "other":
        if not a.base:
            ap.error("--runner other needs --base (the runner's address on this Mac)")
        if not a.speculative:
            ap.error("--runner other needs --speculative on, off or unknown (this script can't see it)")
    elif a.runner_name != "other":
        ap.error("--runner-name is for --runner other")
    if a.runner == "osaurus":
        parts = a.model.split("/")
        if len(parts) != 2 or not all(p.strip() for p in parts):
            ap.error("for osaurus, give the model's full Hugging Face id, org/repo (Osaurus would match a bare "
                     "name to any org's copy)")
    if not 1 <= a.runs <= RUNS_MAX:
        ap.error("--runs from 1 to %d" % RUNS_MAX)
    if not MAX_TOKENS_MIN <= a.max_tokens <= MAX_TOKENS_MAX:
        ap.error("--max-tokens from %d to %d (decode needs two tokens)" % (MAX_TOKENS_MIN, MAX_TOKENS_MAX))
    if not a.model.strip() or not a.runner_name.strip():
        ap.error("--model and --runner-name can't be empty")


def check_given_text(a):
    """Refuse a --model, --runner-name or --runner-version that holds private text, before anything is sent."""
    given = "\n".join(x for x in (a.model, a.runner_name, a.runner_version) if x)
    kinds = private_kinds(given, account_home(), own_names())
    if kinds:
        raise Refused("--model, --runner-name or --runner-version holds %s; nothing was sent" % " and ".join(kinds))


def main(argv=None):
    ap = build_parser()
    a = ap.parse_args(argv)
    if not a.cmd:
        ap.print_help()
        return 2
    try:
        if a.cmd == "table":
            sys.stdout.write(show_table(a.pair))
            return 0
        if a.cmd == "combine":
            if len(a.runs) != 2:
                ap.error("combine takes two run files, the first runner's and the second's")
            short = [n for n in a.refuse if len(n.strip()) < NAME_MIN]
            if short:
                ap.error("--refuse takes names of %d characters or more" % NAME_MIN)
            pair = combine(a.runs, a.out, same=a.same_weights, refuse=a.refuse)
            failed = [c["check"] for c in pair["checks"] if not c["held"]]
            say("wrote %s: %s%s" % (os.path.basename(a.out), pair["verdict"],
                                    " (failed: %s)" % ", ".join(failed) if failed else ""))
            return 0 if not failed else 1
        check_run_args(ap, a)
        run = SpeedRun(a)              # the addresses: a host off this Mac is refused here, before any connection
        check_given_text(a)
        return run.go()
    except Usage as e:
        say("usage: %s" % e)
        return 2
    except Refused as e:
        say("refused: %s" % e)
        return 3
    except CheckFailed as e:
        say("failed: %s" % e)
        return 1


if __name__ == "__main__":
    sys.exit(main())
