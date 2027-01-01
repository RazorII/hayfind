"""_mcp_checks.py: `hayfind mcp` and `hayfind mcp connect`, which test_s_mcp (/usr/bin/python3) and test_v_mcp (the
venv) both run, each on its own interpreter.

What they hold the code to:
  * the protocol: newline-delimited JSON-RPC 2.0 on stdin and stdout; initialize agrees on one of the versions
    2024-11-05 to 2025-11-25 (the newest for any other), ping, tools/list, tools/call, empty lists for the
    resources and prompts a client may ask for anyway, every other method "not found", malformed messages and
    lines answered as JSON-RPC errors, notifications never answered, batches answered as one array, and stdout
    carrying nothing but protocol messages, whatever else would print;
  * exactly three tools, search, read and link, each annotated read-only (readOnlyHint true, destructiveHint false,
    idempotentHint true, openWorldHint false); the search tool's sources a plain list of strings whose
    description names this install's sources, never a fixed enum; no other op reachable through them (forget,
    mark, history, shutdown, replay, report, status and the rest are unknown tools and unknown methods), and the
    module asks the server for nothing but search, show and link;
  * search: the query 1 to 500 characters (NFC), mode fast by default, full or exact, limit 1 to 15 (8 by
    default), the sources the server checks, fallback to exact always on for fast and full; the asker the
    process was started with, and the owner's initiator only when that asker is one of the profile's
    log.owner_askers, else unknown; --no-log logs nothing; wrong arguments are tool errors, sent to no server;
  * read: show with the id cleaned of the quotes (ASCII and typographic), backticks, markdown emphasis, angle
    brackets, white space and literal trailing backslash-n models leave around it (the ids replayed here are the
    shapes a model sent), asked once more as sent when the clean id finds nothing; parts of about 12,000
    characters, a last line naming from_chunk when more is left, and offset too when a part longer than that was
    cut, so reading on gives back every character;
  * hayfind's errors (no result or no such document, bad-request, no-vectors, busy, restarting, a server that
    isn't there) become tool results marked isError, in words a model can act on; restarting is asked once more;
  * it never starts a server: every request has spawn=False, and with no server the tools answer an error
    naming `hayfind setup --load server` and nothing is spawned;
  * progress notifications about every PROGRESS_EVERY_S seconds while a call runs or waits its turn, only when
    the client sent a progress token; a call past its budget answers "busy, ask again with mode fast"; a ping is
    answered while a call runs, and a cancelled call gets no answer;
  * one call at a time, in the order they came: a cancel drops a waiting call before it asks the server and a
    running one at once, the next call waits until the request of the one before it has come back (cancelled or
    given up after its budget too), so the fake server never sees two at once; MAX_CALLS calls at most, and an
    id still in use refused;
  * a lone surrogate in what a model sends is a space in a query and a wrong id or source, never an internal
    error; a refusal that lists the sources already doesn't list them again;
  * the call log on stderr: one line per call with the tool, the mode, ok, the item count, the milliseconds and
    the kind of failure, never the question, an id, a mode a model made up or any text;
  * `hayfind mcp connect claude-desktop` and `hayfind mcp connect osaurus --model ID` print exactly their golden
    texts, with the full path of the command that ran them, and osaurus refuses to run without a model;
  * each connect form adds its app's asker to the profile's log.owner_askers once (cli kept when the key is
    absent), keeping every other key and the file's mode, in the profile HAYFIND_PROFILE names, else the default
    file; a profile it can't read, use or write is left as it is, with the other stderr line, and the settings
    still print with exit 0; one hayfind wouldn't load is left alone in config.load's own words, and one whose
    text can't be written leaves no temp file beside it; a refused connect leaves the profile alone.
Every question, document and path here is invented.

stdlib only; runs on /usr/bin/python3 3.9 and the venv.
"""
from __future__ import annotations

import ast
import atexit
import contextlib
import io
import json
import os
import re
import shutil
import sys
import tempfile
import threading
import time
import tracemalloc
import unicodedata
from pathlib import Path
from unittest import mock

from _harness import PKG, require_temp_home  # noqa: E402

if not os.environ.get("HAYFIND_HOME"):
    _T = os.path.realpath(tempfile.mkdtemp(prefix="hf-mc-", dir="/tmp"))
    atexit.register(shutil.rmtree, _T, True)
    for _var, _sub in (("HAYFIND_HOME", "home"), ("HAYFIND_PROJECTS", "projects"), ("HAYFIND_REM_DIR", "rem"),
                       ("HAYFIND_GPU_DIR", "gpu")):
        os.makedirs(os.path.join(_T, _sub), mode=0o700)
        os.environ[_var] = os.path.join(_T, _sub)
    os.environ["HAYFIND_NOTES_DB"] = os.path.join(_T, "notes", "NoteStore.sqlite")
os.environ.setdefault("HAYFIND_FAKE_MODELS", "1")
os.environ.setdefault("HAYFIND_DRY_MAIL", "1")
os.environ["HAYFIND_NO_AUTODEPLOY"] = "1"
os.environ["HAYFIND_NO_LAUNCHD"] = "1"
os.environ.pop("HAYFIND_FAKE_PEER_UID", None)
require_temp_home("_mcp_checks")
os.makedirs(os.environ["HAYFIND_HOME"], mode=0o700, exist_ok=True)

import hayfind                             # noqa: E402
from hayfind import cli                    # noqa: E402
from hayfind import client                 # noqa: E402
from hayfind import config                 # noqa: E402
from hayfind import cmd_mcp as MCP         # noqa: E402
from hayfind import cmd_search             # noqa: E402
from hayfind import common as C            # noqa: E402
from hayfind import newcommands as N       # noqa: E402
from hayfind import searchlog              # noqa: E402
from hayfind import sources as S           # noqa: E402
from _inproc_server import inproc_server   # noqa: E402

VERSIONS = ("2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25")
OWNER_ONLY_AND_OTHERS = ("forget", "mark", "history", "shutdown", "replay", "report", "show", "status", "ping",
                         "search_my_stuff", "read_item", "collect", "write")
SHED = "file:yard/shed.md"
ORCHARD = "file:yard/orchard-notes.md"
DIRECT_FORMS = ('"%s"', "`%s`", "'%s'", "  %s \n", "%s\\n", "%s\\n\\n", "`%s`\\n", "\"%s\\n\"", "%s \\n ", "``%s``")
SECRET_WORDS = ("heron", "lantern", "violet", "orchard", "quince", "shed.md")


def wipe_home():
    for p in C.HOME.iterdir():
        if p.is_dir() and not p.is_symlink():
            shutil.rmtree(str(p))
        else:
            p.unlink()


def add_doc(db, doc_id, title, texts, path):
    now = C.now_iso()
    db.execute("INSERT INTO documents(doc_id, source, title, date, born, date_last, path, content_hash, source_key, "
               "state, first_seen, last_seen, n_chunks, extra) VALUES (?,'file',?,'2026-05-10',?,'2026-05-10',?,?,"
               "'k','live',?,?,?,'{}')", (doc_id, title, "2026-05-10T10:00:00+00:00", path, C.sha256_text(doc_id),
                                          now, now, len(texts)))
    for seq, text in enumerate(texts):
        cur = db.execute("INSERT INTO chunks(doc_id, seq, date, ts, text, text_hash) VALUES (?,?,'2026-05-10',NULL,"
                         "?,?)", (doc_id, seq, text, C.sha256_text(text)))
        db.execute("INSERT INTO fts(rowid, body) VALUES (?, ?)", (cur.lastrowid, C.fts_text(text)))


def build_index():
    db = C.open_index()
    add_doc(db, SHED, "shed.md", ["File: yard/shed.md › Plan\nThe heron lantern hangs behind the violet shed."],
            "yard/shed.md")
    add_doc(db, ORCHARD, "orchard-notes.md",
            ["File: yard/orchard-notes.md\npart %d of the quince orchard notes " % i + "y" * 5000 for i in range(5)],
            "yard/orchard-notes.md")
    C.meta_set(db, "index_gen", "3")
    db.commit()
    db.close()


def hit(rank, doc_id, title="Invented title", snippet="an invented snippet", **extra):
    d = {"rank": rank, "doc_id": doc_id, "source": "file", "title": title, "date": "2026-05-10",
         "path": doc_id.split(":", 1)[1], "snippet": snippet, "state": "live", "flags": []}
    d.update(extra)
    return d


def found(*hits, **kw):
    d = {"ok": True, "search_id": 4, "mode_used": kw.get("mode_used", "fast"), "notes": list(kw.get("notes", [])),
         "results": list(hits)}
    return d


def doc(doc_id=SHED, chunks=None, **extra):
    chunks = ["File: yard/shed.md › Plan\nThe heron lantern hangs behind the violet shed."] if chunks is None \
        else chunks
    d = {"doc_id": doc_id, "source": "file", "title": "shed.md", "date": "2026-05-10", "date_last": "2026-05-10",
         "path": doc_id.split(":", 1)[1], "state": "live", "extra": {}, "n_chunks": len(chunks), "tags": [],
         "flags": [], "chunks": [{"seq": i, "date": "2026-05-10", "text": t, "redactions": 0}
                                 for i, t in enumerate(chunks)]}
    d.update(extra)
    return {"ok": True, "doc": d}


class FakeServer(object):
    """client.request's stand-in: records every request and answers from `answers` (one per call, the last one
    again), or from `fn(op, fields)`."""

    def __init__(self, *answers, **kw):
        self.answers = list(answers) or [found(hit(1, SHED))]
        self.fn = kw.get("fn")
        self.calls = []
        self.lock = threading.Lock()

    def __call__(self, op, timeout_s=150, spawn=True, **fields):
        with self.lock:
            self.calls.append(dict(fields, op=op, timeout_s=timeout_s, spawn=spawn))
            n = len(self.calls)
        if self.fn is not None:
            return self.fn(op, fields)
        a = self.answers[min(n, len(self.answers)) - 1]
        if isinstance(a, BaseException):
            raise a
        return json.loads(json.dumps(a))


@contextlib.contextmanager
def fake_server(*answers, **kw):
    f = FakeServer(*answers, **kw)
    with mock.patch.object(client, "request", f):
        yield f


def new_server(asker="mcp", log=False):
    return MCP.Server(asker=asker, log=log, err=io.StringIO())


def call(srv, name, args=None, mid=1, meta=None):
    params = {"name": name, "arguments": {} if args is None else args}
    if meta is not None:
        params["_meta"] = meta
    return srv.handle({"jsonrpc": "2.0", "id": mid, "method": "tools/call", "params": params})


def text_of(resp):
    return resp["result"]["content"][0]["text"]


def serve_bytes(data, srv=None):
    """(exit code, messages written, the call log) for the bytes `data` read as stdin."""
    srv = srv or new_server()
    out = io.BytesIO()
    rc = srv.serve(io.BytesIO(data), out)
    return rc, [json.loads(l) for l in out.getvalue().decode("utf-8").splitlines()], srv.err.getvalue()


def deep(n=400000):
    """A JSON list nested so deeply that no Python here reads it: 3.9 gives up near 1,000, 3.14 by the size of the
    thread's stack, below 100,000 in the main thread and at 100,000 to 150,000 in another."""
    return b"[" * n + b"]" * n


def served(line, srv, wrap=None):
    """The answers to `line` and to a ping after it, served in this process. An exception that leaves a thread fails: in a
    process of its own it could still be printing while Python ends."""
    out, died, was = io.BytesIO(), [], threading.excepthook
    inp = io.BytesIO(line + b"\n" + lines(req("ping", 99)))
    threading.excepthook = lambda a: died.append(a.exc_type.__name__)
    try:
        srv.serve(wrap(inp, srv) if wrap else inp, out)
        for t in threading.enumerate():
            if t.name.startswith("hayfind-mcp"):
                t.join(20)
    finally:
        threading.excepthook = was
    if died:
        raise AssertionError("a thread died: %s" % died)
    return [json.loads(x) for x in out.getvalue().splitlines()]


def piped(chunks, srv, wrap=None):
    """(the answers to the bytes of `chunks` and to a ping after them, the most memory it took), read from a pipe as an
    app's are."""
    r, w = os.pipe()

    def feed():
        with os.fdopen(w, "wb") as f:
            for c in chunks:
                f.write(c)
            f.write(b"\n" + lines(req("ping", 99)))
    out, th = io.BytesIO(), threading.Thread(target=feed)
    with os.fdopen(r, "rb") as inp:
        tracemalloc.start()
        try:
            th.start()
            srv.serve(wrap(inp, srv) if wrap else inp, out)
            most = tracemalloc.get_traced_memory()[1]
        finally:
            tracemalloc.stop()
            th.join(20)
    return [json.loads(x) for x in out.getvalue().splitlines()], most


def long_line(mb):
    """A message of `mb` megabytes, in parts, whose last part alone would be a request."""
    yield b'{"jsonrpc":"2.0","id":5,"method":"ping","x":"'
    for _n in range(mb):
        yield b"a" * 1000000
    yield b'"}'


def call_around(value):
    """The line of a tools/call with `value` (bytes) in its arguments."""
    return b'{"jsonrpc":"2.0","id":5,"method":"tools/call","params":{"name":"x","arguments":{"a":' + value + b"}}}"


PONG = {"jsonrpc": "2.0", "id": 99, "result": {}}
NOT_READ = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}}


def lines(*msgs):
    return b"".join((m if isinstance(m, bytes) else (json.dumps(m) + "\n").encode("utf-8")) for m in msgs)


def req(method, mid=1, params=None):
    m = {"jsonrpc": "2.0", "id": mid, "method": method}
    if params is not None:
        m["params"] = params
    return m


def tool_req(name, args, mid=1, meta=None):
    p = {"name": name, "arguments": args}
    if meta is not None:
        p["_meta"] = meta
    return req("tools/call", mid, p)


def run_cli(args, stdin=b""):
    """cli.main(args) with stdin, stdout and stderr of its own: (exit code, stdout bytes, stderr text)."""
    out_b = io.BytesIO()
    fake_in = io.TextIOWrapper(io.BytesIO(stdin), encoding="utf-8")
    fake_out = io.TextIOWrapper(out_b, encoding="utf-8", write_through=True)
    err = io.StringIO()
    with mock.patch.object(sys, "stdin", fake_in), mock.patch.object(sys, "stdout", fake_out), \
            contextlib.redirect_stderr(err):
        try:
            rc = cli.main(list(args))
        except SystemExit as e:
            rc = e.code if isinstance(e.code, int) else 2
        try:
            fake_out.flush()
        except ValueError:
            pass
    return rc, out_b.getvalue(), err.getvalue()


class _Base(object):
    def setUp(self):
        wipe_home()
        for v in ("CLAUDE_CODE_SESSION_ID", "HAYFIND_ASKER", "HAYFIND_FAKE_PEER_UID"):
            os.environ.pop(v, None)

# ------------------------------------------------------------------ the protocol


class ProtocolChecks(_Base):
    def test_initialize_agrees_on_each_version_and_the_newest_for_any_other(self):
        srv = new_server()
        for v in VERSIONS:
            with self.subTest(version=v):
                r = srv.handle(req("initialize", 1, {"protocolVersion": v, "capabilities": {},
                                                     "clientInfo": {"name": "an-invented-client", "version": "1"}}))
                res = r["result"]
                self.assertEqual(res["protocolVersion"], v)
                self.assertEqual(res["capabilities"], {"tools": {"listChanged": True}})
                self.assertEqual((res["serverInfo"]["name"], res["serverInfo"]["version"]),
                                 ("hayfind", hayfind.__version__))
                self.assertEqual("instructions" in res, v >= "2025-03-26")
        for other in ("1999-01-01", None, 7, "2026-12-31"):
            with self.subTest(other=other):
                r = srv.handle(req("initialize", 2, {"protocolVersion": other}))
                self.assertEqual(r["result"]["protocolVersion"], "2025-11-25")
        self.assertEqual(MCP.PROTOCOL_VERSIONS, tuple(sorted(VERSIONS, reverse=True)))

    def test_ping_notifications_and_methods_it_doesnt_have(self):
        srv = new_server()
        self.assertEqual(srv.handle(req("ping", 5)), {"jsonrpc": "2.0", "id": 5, "result": {}})
        for n in ("notifications/initialized", "notifications/cancelled", "notifications/roots/list_changed",
                  "tools/call", "initialize"):
            with self.subTest(notification=n):
                self.assertIsNone(srv.handle({"jsonrpc": "2.0", "method": n, "params": {}}))
        for m, key in (("resources/list", "resources"), ("resources/templates/list", "resourceTemplates"),
                       ("prompts/list", "prompts")):
            self.assertEqual(srv.handle(req(m, 6))["result"], {key: []})
        for m in ("sampling/createMessage", "logging/setLevel", "completion/complete", "forget", "history",
                  "shutdown", "search", "show", "resources/read", "prompts/get"):
            with self.subTest(method=m):
                self.assertEqual(srv.handle(req(m, 7))["error"]["code"], -32601)

    def test_malformed_messages_are_json_rpc_errors(self):
        srv = new_server()
        self.assertEqual(srv.handle([1])["error"]["code"], -32600)
        self.assertEqual(srv.handle({"id": 1, "method": "ping"})["error"]["code"], -32600)
        self.assertEqual(srv.handle({"jsonrpc": "1.0", "id": 1, "method": "ping"})["error"]["code"], -32600)
        self.assertEqual(srv.handle({"jsonrpc": "2.0", "id": 1, "method": 5})["error"]["code"], -32600)
        for bad in (None, True, 1.5, [1], {"a": 1}):
            with self.subTest(id=bad):
                r = srv.handle({"jsonrpc": "2.0", "id": bad, "method": "ping"})
                self.assertEqual((r["id"], r["error"]["code"]), (None, -32600))
        self.assertEqual(srv.handle(req("tools/list", 3, [1, 2]))["error"]["code"], -32602)
        self.assertEqual(srv.handle(req("tools/list", "a-string-id"))["id"], "a-string-id")

    def test_serve_reads_lines_until_its_input_ends(self):
        data = lines(req("initialize", 1, {"protocolVersion": "2025-06-18"}),
                     {"jsonrpc": "2.0", "method": "notifications/initialized"}) + b"\n   \n" + \
            b"this is not json\n" + b"\xff\xfe\n" + lines(req("tools/list", 2), [req("ping", 3),
                                                                                  {"jsonrpc": "2.0",
                                                                                   "method": "notifications/x"}],
                                                          [], req("ping", 4))
        rc, msgs, log = serve_bytes(data)
        self.assertEqual(rc, 0)
        self.assertEqual(log, "")
        by_id = {}
        for m in msgs:
            if isinstance(m, list):
                self.assertEqual([x["id"] for x in m], [3])
                continue
            by_id.setdefault(m.get("id"), []).append(m)
        self.assertEqual(by_id[1][0]["result"]["protocolVersion"], "2025-06-18")
        self.assertEqual([t["name"] for t in by_id[2][0]["result"]["tools"]], ["search", "read", "link"])
        self.assertEqual(by_id[4][0]["result"], {})
        errors = sorted(m["error"]["code"] for m in by_id[None])
        self.assertEqual(errors, [-32700, -32700, -32600])
        self.assertEqual(len(msgs), 7)              # 1, 2, the batch, 4 and the three errors

    def test_a_ping_is_answered_while_a_call_runs(self):
        gate = threading.Event()

        def slow(op, fields):
            gate.wait(5)
            return found(hit(1, SHED))

        r, w = os.pipe()
        inp, out = os.fdopen(r, "rb"), io.BytesIO()
        srv = new_server()
        with fake_server(fn=slow) as f:
            t = threading.Thread(target=srv.serve, args=(inp, out))
            t.start()
            with os.fdopen(w, "wb") as wf:
                wf.write(lines(tool_req("search", {"query": "lantern"}, 1)))
                wf.flush()
                _until(lambda: f.calls)
                wf.write(lines(req("ping", 2)))
                wf.flush()
                _until(lambda: b'"id":2' in out.getvalue())
                gate.set()
            t.join(10)
        ids = [json.loads(l).get("id") for l in out.getvalue().decode("utf-8").splitlines()]
        self.assertEqual(ids, [2, 1])

    def test_a_cancelled_call_gets_no_answer(self):
        gate = threading.Event()

        def slow(op, fields):
            gate.wait(5)
            return found(hit(1, SHED))

        r, w = os.pipe()
        inp, out = os.fdopen(r, "rb"), io.BytesIO()
        srv = new_server()
        with fake_server(fn=slow) as f:
            t = threading.Thread(target=srv.serve, args=(inp, out))
            t.start()
            with os.fdopen(w, "wb") as wf:
                wf.write(lines(tool_req("search", {"query": "lantern"}, "c-1")))
                wf.flush()
                _until(lambda: f.calls)
                wf.write(lines({"jsonrpc": "2.0", "method": "notifications/cancelled",
                                "params": {"requestId": "c-1", "reason": "the user gave up"}}))
                wf.flush()
                _until(lambda: "why=cancelled" in srv.err.getvalue())    # at once, while the request still runs
                gate.set()
                wf.write(lines(req("ping", 9)))
            t.join(10)
        ids = [json.loads(l).get("id") for l in out.getvalue().decode("utf-8").splitlines()]
        self.assertEqual(ids, [9])
        self.assertEqual(srv.calls, {})
        self.assertEqual(len(srv.err.getvalue().splitlines()), 1)      # the call is logged all the same

    def test_stdout_carries_only_protocol_messages(self):
        def noisy(op, fields):
            print("stray words from somewhere inside")
            sys.stdout.write("more stray words\n")
            return found(hit(1, SHED, title="a lantern title"))

        data = lines(req("initialize", 1, {"protocolVersion": "2025-11-25"}),
                     tool_req("search", {"query": "heron lantern"}, 2), req("ping", 3))
        with fake_server(fn=noisy):
            rc, out, err = run_cli(["mcp", "--no-log"], stdin=data)
        self.assertEqual(rc, 0, err)
        msgs = {m["id"]: m for m in (json.loads(l) for l in out.decode("utf-8").splitlines())}
        self.assertEqual(sorted(msgs), [1, 2, 3])                     # a ping may be answered first
        self.assertEqual(len(out.decode("utf-8").splitlines()), 3)
        self.assertIn("a lantern title", msgs[2]["result"]["content"][0]["text"])
        self.assertNotIn("stray", out.decode("utf-8"))
        self.assertNotIn("stray", err)
        self.assertEqual(len(err.splitlines()), 1, err)
        self.assertTrue(err.startswith("hayfind mcp: tool=search mode=fast ok=1 items=1 ms="), err)

    def test_text_that_isnt_valid_unicode_never_ends_the_session(self):
        lone = "a" + chr(0xD800) + "b"
        with fake_server(doc(chunks=["half of a pair: " + lone])):
            rc, msgs, _ = serve_bytes(lines(tool_req("read", {"id": SHED}, 1), req("ping", 2)))
        self.assertEqual(sorted(m["id"] for m in msgs), [1, 2])
        self.assertIn("half of a pair: a?b", [m for m in msgs if m["id"] == 1][0]["result"]["content"][0]["text"])

    def test_a_closed_stdout_ends_it_quietly(self):
        class Shut(io.BytesIO):
            def write(self, b):
                raise BrokenPipeError(32, "Broken pipe")

        srv = new_server()
        rc = srv.serve(io.BytesIO(lines(req("ping", 1), req("ping", 2))), Shut())
        self.assertEqual(rc, 0)
        self.assertTrue(srv.closed)

    def test_a_line_nested_too_deeply_ends_that_line_alone(self):
        for line in (call_around(deep()), b"[" + call_around(deep()) + b"]", deep()):
            with self.subTest(start=line[:9]):
                self.assertEqual(served(line, new_server()), [NOT_READ, PONG])

    def test_a_long_line_takes_little_memory_and_ends_alone(self):
        got, most = piped(long_line(20), new_server())
        self.assertEqual(got, [NOT_READ, PONG])
        self.assertLess(most, 6000000)
        self.assertEqual(piped([b" " * 1000000 + lines(req("ping", 5)).strip()], new_server())[0], [dict(PONG, id=5), PONG])

    def test_a_failure_while_a_line_is_taken_ends_that_line_alone(self):
        """And the message it had counted is given back, so the process counts as idle again and can switch."""
        def boom(*_args):
            raise KeyError("invented")
        srv = new_server()
        srv.admit = boom
        got = served(call_around(b"1"), srv)
        self.assertEqual([m.get("error", {}).get("message") for m in got], ["Internal error", None])
        r, w = os.pipe()
        os.write(w, call_around(b"1") + b"\n")

        class Idle(object):
            poll = 0.01

            def check(self):
                if w not in shut and out.getvalue():             # asked after the line, so nothing is pending
                    shut.append(w)
                    os.close(w)
        shut, out, srv = [], io.BytesIO(), new_server()
        srv.admit = boom
        late = threading.Timer(10, lambda: w not in shut and os.close(w))
        late.start()
        with os.fdopen(r, "rb") as inp:
            srv.serve(inp, out, Idle())
        late.cancel()
        self.assertEqual(shut, [w])

    def test_the_readers_thread_has_ended_when_serve_returns(self):
        """What it still printed while Python ends could end Python in disorder."""
        class Slow(threading.Thread):
            def run(self):
                super().run()
                time.sleep(0.3)
        with mock.patch.object(MCP.threading, "Thread", Slow):
            new_server().serve(io.BytesIO(lines(req("ping"))), io.BytesIO())
        self.assertEqual([t.name for t in threading.enumerate() if t.name == "hayfind-mcp-reader"], [])

    def test_a_failure_inside_a_method_is_an_internal_error(self):
        srv = new_server()
        with mock.patch.object(MCP, "tool_list", side_effect=RuntimeError("an invented failure")):
            r = srv.safe_handle(req("tools/list", 3))
        self.assertEqual(r["error"], {"code": -32603, "message": "Internal error (RuntimeError)"})

    def test_asker_names_are_checked(self):
        rc, out, err = run_cli(["mcp", "--asker", "two words"])
        self.assertEqual((rc, out), (2, b""))
        self.assertIn("--asker", err)
        rc, out, err = run_cli(["mcp", "--asker", "claude-desktop", "--no-log"], stdin=lines(req("ping", 1)))
        self.assertEqual(rc, 0, err)
        self.assertEqual(json.loads(out.decode("utf-8"))["result"], {})


def _until(cond, timeout=5):
    t0 = time.monotonic()
    while not cond():
        if time.monotonic() - t0 > timeout:
            raise AssertionError("timed out waiting")
        time.sleep(0.01)


class Pipe(object):
    """serve() on a pipe, in a thread of its own: send(*msgs) writes lines to it, msgs() is what it wrote so far,
    close() ends its input and waits for it to return."""

    def __init__(self, srv):
        r, w = os.pipe()
        self.srv = srv
        self.inp, self.w, self.out = os.fdopen(r, "rb"), os.fdopen(w, "wb"), io.BytesIO()
        self.t = threading.Thread(target=srv.serve, args=(self.inp, self.out))
        self.t.daemon = True
        self.t.start()

    def send(self, *msgs):
        self.w.write(lines(*msgs))
        self.w.flush()

    def msgs(self):
        return [json.loads(l) for l in self.out.getvalue().decode("utf-8").splitlines()]

    def answered(self, mid):
        return any(m.get("id") == mid for m in self.msgs() if isinstance(m, dict))

    def progress(self, token):
        return [m["params"] for m in self.msgs()
                if isinstance(m, dict) and m.get("method") == "notifications/progress"
                and m["params"]["progressToken"] == token]

    def close(self, timeout=10):
        if not self.w.closed:
            self.w.close()
        self.t.join(timeout)
        return not self.t.is_alive()


def cancel(mid):
    return {"jsonrpc": "2.0", "method": "notifications/cancelled", "params": {"requestId": mid, "reason": "invented"}}


class Counted(object):
    """A fake server's fn that counts the requests inside it at once (peak) and holds the ones whose query is in
    `hold` until release()."""

    def __init__(self, hold=("first",), answer=None):
        self.hold = hold
        self.gate = threading.Event()
        self.lock = threading.Lock()
        self.inside = 0
        self.peak = 0
        self.answer = answer

    def __call__(self, op, fields):
        with self.lock:
            self.inside += 1
            self.peak = max(self.peak, self.inside)
        try:
            if fields.get("query") in self.hold or fields.get("doc_id") in self.hold:
                self.gate.wait(10)                  # a request that ignores its own timeout
            return self.answer(op, fields) if self.answer else (found(hit(1, SHED)) if op == "search" else doc())
        finally:
            with self.lock:
                self.inside -= 1

    def release(self):
        self.gate.set()


class SlotChecks(_Base):
    """One call at a time, in order, with a budget from when the call came: a call that waits its turn gets
    progress, a cancel drops a waiting call before it runs and a running one at once, and the next call waits until
    the one before it has its answer from the server, even when that one was given up."""

    def test_a_cancel_for_a_waiting_call_drops_it(self):
        fn = Counted()
        srv = new_server()
        with fake_server(fn=fn) as f:
            p = Pipe(srv)
            try:
                p.send(tool_req("search", {"query": "first"}, "a"))
                _until(lambda: len(f.calls) == 1)
                p.send(tool_req("search", {"query": "second"}, "b"), cancel("b"), req("ping", "p"))
                _until(lambda: p.answered("p"))
                _until(lambda: "why=cancelled" in srv.err.getvalue())
                fn.release()
                _until(lambda: p.answered("a"))
            finally:
                fn.release()
                self.assertTrue(p.close())
        self.assertEqual([c["query"] for c in f.calls], ["first"])         # the cancelled call never ran
        self.assertEqual(sorted(m["id"] for m in p.msgs() if "id" in m), ["a", "p"])
        log = srv.err.getvalue().splitlines()
        self.assertEqual(len(log), 2, log)
        self.assertRegex(log[0], r"^hayfind mcp: tool=search mode=fast ok=0 items=0 ms=\d+ why=cancelled$")
        self.assertRegex(log[1], r"^hayfind mcp: tool=search mode=fast ok=1 items=1 ms=\d+$")

    def test_a_cancelled_running_call_is_dropped_and_the_next_waits_for_it(self):
        fn = Counted()
        srv = new_server()
        with fake_server(fn=fn) as f:
            p = Pipe(srv)
            try:
                p.send(tool_req("search", {"query": "first"}, "a"))
                _until(lambda: len(f.calls) == 1)
                p.send(cancel("a"))
                _until(lambda: "why=cancelled" in srv.err.getvalue())    # at once, while its request still runs
                p.send(tool_req("search", {"query": "second"}, "b"), req("ping", "p"))
                _until(lambda: p.answered("p"))
                time.sleep(0.3)
                self.assertEqual(len(f.calls), 1)                           # b waits for a's request to end
                fn.release()
                _until(lambda: p.answered("b"))
            finally:
                fn.release()
                self.assertTrue(p.close())
        self.assertEqual([m["id"] for m in p.msgs() if "id" in m], ["p", "b"])
        self.assertEqual([c["query"] for c in f.calls], ["first", "second"])
        self.assertEqual(fn.peak, 1)

    def test_a_call_waiting_its_turn_gets_progress(self):
        fn = Counted()
        srv = new_server()
        with mock.patch.object(MCP, "PROGRESS_EVERY_S", 0.05), fake_server(fn=fn) as f:
            p = Pipe(srv)
            try:
                p.send(req("initialize", 0, {"protocolVersion": "2025-06-18"}),
                       tool_req("search", {"query": "first"}, "a"))
                _until(lambda: f.calls)
                p.send(tool_req("search", {"query": "second"}, "b", {"progressToken": "tb"}))
                _until(lambda: len(p.progress("tb")) >= 2)
                self.assertEqual(len(f.calls), 1)                           # still waiting its turn
                fn.release()
                _until(lambda: p.answered("b"))
            finally:
                fn.release()
                self.assertTrue(p.close())
        tb = p.progress("tb")
        self.assertEqual([n["progress"] for n in tb], list(range(1, len(tb) + 1)))
        self.assertTrue(tb[0]["message"].startswith("waiting"), tb[0])

    def test_after_the_budget_gives_up_the_next_call_waits_for_the_last_to_end(self):
        fn = Counted(hold=("stuck",))
        srv = new_server()
        try:
            with mock.patch.object(MCP, "BUDGET_S", 0.3), mock.patch.object(MCP, "GRACE_S", 0.2), \
                    fake_server(fn=fn) as f:
                r1 = call(srv, "search", {"query": "stuck"}, mid=1)
                r2 = call(srv, "search", {"query": "next"}, mid=2)
                self.assertEqual(len(f.calls), 1)          # the second never reached the server beside the first
                fn.release()
                _until(lambda: fn.inside == 0)
                r3 = call(srv, "search", {"query": "next"}, mid=3)
        finally:
            fn.release()
        for r in (r1, r2):
            self.assertTrue(r["result"]["isError"], r)
            self.assertIn("Ask again with mode fast", text_of(r))
        self.assertFalse(r3["result"]["isError"], r3)
        self.assertEqual(fn.peak, 1)
        self.assertEqual(srv.err.getvalue().count("why=budget"), 2)

    def test_too_many_calls_at_once_are_answered_busy(self):
        fn = Counted()
        srv = new_server()
        with fake_server(fn=fn) as f:
            p = Pipe(srv)
            try:
                p.send(tool_req("search", {"query": "first"}, 0))
                _until(lambda: f.calls)
                p.send(*[tool_req("search", {"query": "more"}, i) for i in range(1, MCP.MAX_CALLS + 1)])
                _until(lambda: p.answered(MCP.MAX_CALLS))
                last = [m for m in p.msgs() if m.get("id") == MCP.MAX_CALLS][0]
                self.assertTrue(last["result"]["isError"])
                self.assertIn("busy", last["result"]["content"][0]["text"])
                self.assertFalse(any(p.answered(i) for i in range(MCP.MAX_CALLS)))
                fn.release()
                _until(lambda: all(p.answered(i) for i in range(MCP.MAX_CALLS)))
            finally:
                fn.release()
                self.assertTrue(p.close())
        self.assertEqual(len(f.calls), MCP.MAX_CALLS)
        self.assertEqual(fn.peak, 1)

    def test_an_id_still_in_use_is_refused(self):
        fn = Counted()
        srv = new_server()
        with fake_server(fn=fn) as f:
            p = Pipe(srv)
            try:
                p.send(tool_req("search", {"query": "first"}, 7))
                _until(lambda: f.calls)
                p.send(tool_req("search", {"query": "again"}, 7))
                _until(lambda: p.answered(7))
                self.assertEqual(p.msgs()[0]["error"]["code"], -32600)
                fn.release()
                _until(lambda: len([m for m in p.msgs() if m.get("id") == 7]) == 2)
            finally:
                fn.release()
                self.assertTrue(p.close())
        self.assertEqual([c["query"] for c in f.calls], ["first"])
        self.assertFalse(p.msgs()[1]["result"]["isError"])

    def test_input_that_ends_while_calls_wait_still_answers_them(self):
        with fake_server() as f:
            rc, msgs, log = serve_bytes(lines(*[tool_req("search", {"query": "x%d" % i}, i) for i in range(4)]))
        self.assertEqual(rc, 0)
        self.assertEqual([m["id"] for m in msgs], [0, 1, 2, 3])            # in the order they came
        self.assertEqual([c["query"] for c in f.calls], ["x0", "x1", "x2", "x3"])
        self.assertEqual(len(log.splitlines()), 4)

# ------------------------------------------------------------------ the tools and what they reach


class ToolListChecks(_Base):
    def test_exactly_three_read_only_tools(self):
        tools = new_server().handle(req("tools/list", 1))["result"]["tools"]
        self.assertEqual([t["name"] for t in tools], ["search", "read", "link"])
        self.assertEqual(MCP.TOOL_NAMES, ("search", "read", "link"))
        for t in tools:
            with self.subTest(tool=t["name"]):
                a = t["annotations"]
                self.assertEqual((a["readOnlyHint"], a["destructiveHint"], a["idempotentHint"], a["openWorldHint"]),
                                 (True, False, True, False))
                self.assertEqual(t["inputSchema"]["type"], "object")
                self.assertTrue(t["description"])
        search, read, link = tools
        p = search["inputSchema"]["properties"]
        self.assertEqual(search["inputSchema"]["required"], ["query", "links"])
        self.assertEqual((p["query"]["minLength"], p["query"]["maxLength"]), (1, 500))
        self.assertEqual((p["mode"]["enum"], p["mode"]["default"]), (["fast", "full", "exact"], "fast"))
        self.assertEqual((p["limit"]["minimum"], p["limit"]["maximum"], p["limit"]["default"]), (1, 15, 8))
        self.assertEqual(p["sources"]["items"], {"type": "string"})          # the server checks, never an enum
        self.assertEqual(set(p), {"query", "mode", "limit", "sources", "folders", "links"})
        self.assertEqual(read["inputSchema"]["required"], ["id", "links"])
        self.assertEqual(set(read["inputSchema"]["properties"]), {"id", "from_chunk", "offset", "links"})
        self.assertEqual(link["inputSchema"]["required"], ["path", "links"])
        self.assertEqual(set(link["inputSchema"]["properties"]), {"path", "links"})

    def test_the_search_tool_lists_this_installs_sources(self):
        names = S.names()
        self.assertIn("file", names)
        search = MCP.tool_list()[0]
        for n in names:
            self.assertIn(n, search["description"])
            self.assertIn(n, search["inputSchema"]["properties"]["sources"]["description"])
        self.assertIn("This Mac's sources: %s." % ", ".join(names), search["description"])
        with mock.patch.object(S, "names", return_value=["file", "an-invented-reader"]):
            self.assertIn("This Mac's sources: file, an-invented-reader.", MCP.tool_list()[0]["description"])
        with mock.patch.object(S, "names", side_effect=RuntimeError("a broken plug-in")):
            self.assertIn("can't be listed", MCP.tool_list()[0]["description"])

    def test_no_other_op_is_reachable(self):
        srv = new_server()
        with fake_server() as f:
            for name in OWNER_ONLY_AND_OTHERS + ("", None, 5, "Search", "search "):
                with self.subTest(tool=name):
                    r = call(srv, name, {"doc_id": SHED, "id": SHED, "query": "x"})
                    self.assertEqual(r["error"]["code"], -32602)
                    if name:                                     # what was sent is never echoed back
                        self.assertNotIn(str(name), r["error"]["message"].replace("search, read and link", ""))
            self.assertEqual(f.calls, [])
            call(srv, "search", {"query": "lantern"})
            call(srv, "read", {"id": SHED})
        self.assertEqual([c["op"] for c in f.calls], ["search", "show"])
        self.assertEqual(srv.err.getvalue().count("\n"), 2)                 # unknown tools are never logged

    def test_the_module_asks_the_server_for_search_show_and_link_only(self):
        tree = ast.parse((PKG / "cmd_mcp.py").read_text(encoding="utf-8"))
        asked, direct = [], []
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            f = node.func
            if isinstance(f, ast.Name) and f.id == "ask":
                asked.append(node.args[0].value if node.args and isinstance(node.args[0], ast.Constant) else None)
            if isinstance(f, ast.Attribute) and f.attr == "request":
                direct.append((node.args[0].id if node.args and isinstance(node.args[0], ast.Name) else None,
                               [k.arg for k in node.keywords if k.arg == "spawn" and isinstance(k.value, ast.Constant)
                                and k.value.value is False]))
        self.assertEqual(sorted(asked), ["link", "search", "show"])
        self.assertEqual(direct, [("op", ["spawn"]), ("op", ["spawn"])])    # both in ask(), both spawn=False
        runs = set()                                    # the functions and methods that start a process
        for top in tree.body:
            fns = [top] if isinstance(top, ast.FunctionDef) else \
                [n for n in top.body if isinstance(n, ast.FunctionDef)] if isinstance(top, ast.ClassDef) else []
            for fn in fns:
                if any(isinstance(n, ast.Name) and n.id == "subprocess" or isinstance(n, ast.Attribute)
                       and isinstance(n.value, ast.Name) and n.value.id == "C" and n.attr in ("start_test",
                                                                                              "exec_in_place")
                       for n in ast.walk(fn)):
                    runs.add(fn.name)
        self.assertEqual(runs, {"start_test", "become"})    # the switch's start test and its exec, through common

# ------------------------------------------------------------------ search


class SearchChecks(_Base):
    def test_the_defaults(self):
        srv = new_server()
        with fake_server() as f:
            r = call(srv, "search", {"query": "  heron lantern  "})
        self.assertFalse(r["result"]["isError"], r)
        c = f.calls[0]
        self.assertEqual((c["op"], c["query"], c["mode"], c["k"], c["fallback_exact"], c["spawn"]),
                         ("search", "heron lantern", "fast", 8, True, False))
        self.assertEqual(c["scope"]["sources"], S.names())
        self.assertEqual((c["asker"], c["session_id"], c["log"]), ("mcp", None, False))
        self.assertLessEqual(c["timeout_s"], MCP.BUDGET_S)

    def test_modes_limits_and_sources(self):
        srv = new_server()
        with fake_server() as f:
            call(srv, "search", {"query": "x", "mode": "full", "limit": 3, "sources": ["file", "NOTES"]})
            call(srv, "search", {"query": "QT-7781", "mode": "exact", "limit": "15"})
            call(srv, "search", {"query": "x", "mode": " Fast ", "limit": 2.0, "sources": "file,reminders"})
        full, exact, fast = f.calls
        self.assertEqual((full["mode"], full["k"], full["fallback_exact"], full["scope"]["sources"]),
                         ("full", 3, True, ["file", "note"]))
        self.assertEqual((exact["mode"], exact["k"]), ("exact", 15))
        self.assertNotIn("fallback_exact", exact)
        self.assertEqual((fast["mode"], fast["k"], fast["scope"]["sources"]), ("fast", 2, ["file", "reminder"]))

    def test_an_unknown_source_goes_to_the_server_which_checks_it(self):
        srv = new_server()
        refused = {"ok": False, "error": "bad-request", "detail": "unknown source 'scrolls'"}
        with fake_server(refused) as f:
            r = call(srv, "search", {"query": "x", "sources": ["scrolls"]})
        self.assertEqual(f.calls[0]["scope"]["sources"], ["scrolls"])
        self.assertTrue(r["result"]["isError"])
        t = text_of(r)
        self.assertIn("unknown source 'scrolls'", t)
        self.assertIn("This Mac's sources: %s." % ", ".join(S.names()), t)

    def test_sources_the_server_named_are_not_named_again(self):
        srv = new_server()
        refused = {"ok": False, "error": "bad-request", "detail": "unknown source 'scrolls' (file, note, page)"}
        with fake_server(refused):
            t = text_of(call(srv, "search", {"query": "x", "sources": ["scrolls"]}))
        self.assertIn("unknown source 'scrolls' (file, note, page)", t)
        self.assertNotIn("This Mac's sources", t)
        self.assertEqual(t.count("note"), 1, t)

    def test_a_list_of_sources_too_long_to_show_whole_is_followed_by_the_list(self):
        srv = new_server()
        many = ", ".join("plugin%02d" % i for i in range(60))
        refused = {"ok": False, "error": "bad-request", "detail": "unknown source 'scrolls' (%s)" % many}
        with fake_server(refused):
            t = text_of(call(srv, "search", {"query": "x", "sources": ["scrolls"]}))
        self.assertIn("unknown source 'scrolls' (plugin00, plugin01", t)
        self.assertNotIn("plugin59", t)
        self.assertIn("This Mac's sources: %s." % ", ".join(S.names()), t)
        fits = ", ".join("plugin%02d" % i for i in range(20))
        refused = {"ok": False, "error": "bad-request", "detail": "unknown source 'scrolls' (%s)" % fits}
        with fake_server(refused):
            t = text_of(call(srv, "search", {"query": "x", "sources": ["scrolls"]}))
        self.assertIn("(%s)" % fits, t)
        self.assertNotIn("This Mac's sources", t)

    def test_text_a_model_sent_that_isnt_valid_unicode(self):
        srv = new_server()
        lone = chr(0xD800)
        with fake_server() as f:
            r = call(srv, "search", {"query": "heron" + lone + "lantern"})
            self.assertFalse(r["result"]["isError"], r)
            self.assertEqual(ascii(f.calls[-1]["query"]), ascii("heron lantern"))     # no raw surrogate in a message
            for bad in ({"query": lone}, {"query": "x", "sources": ["fi" + lone + "le"]}):
                with self.subTest(args=sorted(bad)):
                    r = call(srv, "search", bad)
                    self.assertTrue(r["result"]["isError"])
                    self.assertIn("must", text_of(r))
        self.assertEqual(len(f.calls), 1)
        self.assertNotIn("why=internal", srv.err.getvalue())

    def test_the_query_is_composed(self):
        srv = new_server()
        decomposed = "cafe" + chr(0x301) + " lantern"
        with fake_server() as f:
            call(srv, "search", {"query": decomposed})
        self.assertEqual(f.calls[0]["query"], unicodedata.normalize("NFC", decomposed))
        self.assertNotEqual(f.calls[0]["query"], decomposed)

    def test_wrong_arguments_are_tool_errors_sent_nowhere(self):
        srv = new_server()
        with fake_server() as f:
            for args in ({}, {"query": ""}, {"query": "   "}, {"query": "x" * 501}, {"query": 5},
                         {"query": ["x"]}, {"query": "x", "mode": "slow"}, {"query": "x", "mode": 1},
                         {"query": "x", "limit": 0}, {"query": "x", "limit": 16}, {"query": "x", "limit": True},
                         {"query": "x", "limit": "many"}, {"query": "x", "limit": 2.5},
                         {"query": "x", "sources": 5}, {"query": "x", "sources": [1]},
                         {"query": "x", "sources": ["s" * 65]}):
                with self.subTest(args=args):
                    r = call(srv, "search", args)
                    self.assertTrue(r["result"]["isError"], r)
                    self.assertIn("must", text_of(r))
            self.assertEqual(f.calls, [])
            self.assertFalse(call(srv, "search", {"query": "x" * 500})["result"]["isError"])
            self.assertFalse(call(srv, "search", {"query": "x", "unknown-key": 1})["result"]["isError"])

    def test_the_text_a_model_reads(self):
        srv = new_server()
        long_snip = "a  long\nsnippet " * 60
        answer = found(hit(1, SHED, title="Plan for the shed", snippet=long_snip),
                       hit(2, ORCHARD, title="", snippet="", state="evicted"),
                       mode_used="exact", notes=["busy; answered in exact mode"])
        with fake_server(answer):
            r = call(srv, "search", {"query": "lantern"})
        t = text_of(r)
        self.assertTrue(t.startswith("2 results (exact search, asked as fast):"), t)
        self.assertIn("1. Plan for the shed\n   id: %s\n   source: file · date: 2026-05-10\n   path: yard/shed.md"
                      % SHED, t)
        self.assertIn("2. (untitled)\n   id: %s" % ORCHARD, t)
        self.assertIn("note: the file is in iCloud", t)
        snip = [l for l in t.splitlines() if l.strip().startswith("snippet:")]
        self.assertEqual(len(snip), 1)
        self.assertLessEqual(len(snip[0].split("snippet: ", 1)[1]), MCP.SNIPPET)
        self.assertIn("\nnote: busy; answered in exact mode", t)
        self.assertTrue(t.endswith("Read one in full with read and its id."), t)

    def test_no_results_is_a_tool_error_saying_so(self):
        with fake_server(found()):
            r = call(new_server(), "search", {"query": "lantern"})
        self.assertTrue(r["result"]["isError"])
        self.assertIn("No results", text_of(r))
        srv = new_server()
        with fake_server(found()):
            call(srv, "search", {"query": "lantern"})
        self.assertIn("why=none", srv.err.getvalue())

    def test_hayfinds_errors_become_text_a_model_can_act_on(self):
        cases = (
            ({"ok": False, "error": "bad-request", "detail": "mode is full or fast"}, "refused", "bad-request"),
            ({"ok": False, "error": "empty-query"}, "refused", "bad-request"),
            ({"ok": False, "error": "no-vectors", "detail": "no index yet: run collect"}, "no index yet",
             "no-vectors"),
            ({"ok": False, "error": "busy"}, "busy", "busy"),
            ({"ok": False, "error": "forbidden", "op": "search"}, "only to the user", "forbidden"),
            ({"ok": False, "error": "internal", "detail": "ValueError: invented"}, "failed (internal)", "server"),
            ({"ok": False, "error": "lock-mismatch"}, "failed (lock-mismatch)", "server"),
        )
        for answer, words, kind in cases:
            with self.subTest(error=answer["error"]):
                srv = new_server()
                with fake_server(answer):
                    r = call(srv, "search", {"query": "lantern"})
                self.assertTrue(r["result"]["isError"])
                self.assertIn(words, text_of(r))
                self.assertIn("why=%s" % kind, srv.err.getvalue())

    def test_restarting_is_asked_once_more(self):
        restarting = {"ok": False, "error": "restarting", "retry": True, "detail": "the profile moved; ask again"}
        srv = new_server()
        with fake_server(restarting, found(hit(1, SHED))) as f, \
                mock.patch.object(client, "wait_server_gone", return_value=True) as gone:
            r = call(srv, "search", {"query": "lantern"})
        self.assertFalse(r["result"]["isError"], r)
        self.assertEqual(len(f.calls), 2)
        self.assertTrue(all(c["spawn"] is False for c in f.calls))
        gone.assert_called_once()
        srv = new_server()
        with fake_server(restarting) as f, mock.patch.object(client, "wait_server_gone", return_value=True):
            r = call(srv, "search", {"query": "lantern"})
        self.assertEqual(len(f.calls), 2)
        self.assertTrue(r["result"]["isError"])
        self.assertIn("restarting", text_of(r))
        self.assertIn("why=restarting", srv.err.getvalue())

    def test_a_closed_connection_is_asked_once_more(self):
        closed = client.ClosedError("the server closed the connection without answering")
        srv = new_server()
        with fake_server(closed, found(hit(1, SHED))) as f, \
                mock.patch.object(client, "wait_server_gone", return_value=True) as gone:
            r = call(srv, "search", {"query": "lantern"})
        self.assertFalse(r["result"]["isError"], r)
        self.assertEqual((len(f.calls), f.calls[0]), (2, dict(f.calls[1], timeout_s=f.calls[0]["timeout_s"])))
        gone.assert_called_once()
        srv = new_server()
        with fake_server(closed) as f, mock.patch.object(client, "wait_server_gone", return_value=True):
            r = call(srv, "search", {"query": "lantern"})
        self.assertEqual((len(f.calls), r["result"]["isError"]), (2, True))
        with fake_server(closed) as f, self.assertRaises(MCP.ToolError):
            MCP.ask("mark", time.monotonic() + 30, search_id="x")
        self.assertEqual(len(f.calls), 1)

    def test_a_server_that_isnt_there_or_runs_other_code(self):
        for exc, words, kind in ((client.ServerError("no server is running"), MCP.SETUP_HINT, "no-server"),
                                 (client.ServerError("launchd's socket refused the connection"), MCP.SETUP_HINT,
                                  "no-server"),
                                 (client.ProtocolError("the server speaks another protocol version: run deploy"),
                                  "hayfind deploy", "server")):
            with self.subTest(error=str(exc)):
                srv = new_server()
                with fake_server(exc):
                    r = call(srv, "search", {"query": "lantern"})
                    r2 = call(srv, "read", {"id": SHED}, mid=2)
                for resp in (r, r2):
                    self.assertTrue(resp["result"]["isError"])
                    self.assertIn(words, text_of(resp))
                self.assertEqual(srv.err.getvalue().count("why=%s" % kind), 2)

    def test_the_asker_and_the_owners_askers(self):
        owner = cmd_search.owner_initiator()
        self.assertIsNotNone(owner)
        for asker in ("mcp", "claude-desktop", "osaurus"):
            with self.subTest(asker=asker):
                with fake_server() as f:
                    call(new_server(asker=asker, log=True), "search", {"query": "x"})
                want = owner if asker in cmd_search.owner_askers() else "unknown"
                self.assertEqual((f.calls[0]["asker"], f.calls[0]["initiator"], f.calls[0]["log"]),
                                 (asker, want, True))
        with mock.patch.object(searchlog, "OWNER_ASKERS", ("cli", "an-invented-app")):
            with fake_server() as f:
                call(new_server(asker="an-invented-app", log=True), "search", {"query": "x"})
                call(new_server(asker="another-app", log=True), "search", {"query": "x"})
        self.assertEqual([c["initiator"] for c in f.calls], [owner, "unknown"])

    def test_no_log_and_no_log_module(self):
        with fake_server() as f:
            call(new_server(log=False), "search", {"query": "x"})
        self.assertIs(f.calls[0]["log"], False)
        with mock.patch.object(cmd_search, "owner_initiator", return_value=None), fake_server() as f:
            call(new_server(log=True), "search", {"query": "x"})
        self.assertIs(f.calls[0]["log"], False)                 # it can't tell whose search it is: unlogged

# ------------------------------------------------------------------ read


class ReadChecks(_Base):
    def test_ids_are_cleaned_of_what_models_add(self):
        for clean in (SHED, "page:https://example.org/a-page/", "convo:0f3c9a1e-1111-4222-8333-444455556666",
                      "note:x-coredata://ABCD/ICNote/p12"):
            for form in DIRECT_FORMS:
                sent = form % clean
                with self.subTest(sent=sent):
                    self.assertEqual(MCP.clean_id(sent), clean)
        self.assertEqual(MCP.clean_id("file:a b; c $(d)"), "file:a b; c $(d)")
        self.assertEqual(MCP.clean_id("file:it's.md"), "file:it's.md")
        self.assertEqual(MCP.clean_id(7), 7)
        self.assertIsNone(MCP.clean_id(None))

    def test_typographic_quotes_and_markup_around_an_id(self):
        dq, sq, gu = (chr(0x201C), chr(0x201D)), (chr(0x2018), chr(0x2019)), (chr(0xAB), chr(0xBB))
        for clean in (SHED, "page:https://example.org/a-page/"):
            for sent in (dq[0] + clean + dq[1], sq[0] + clean + sq[1], gu[0] + clean + gu[1], chr(0x201E) + clean +
                         dq[0], "**%s**" % clean, "*%s*" % clean, "<%s>" % clean, "`**%s**`" % clean,
                         "**`%s`**" % clean, dq[0] + clean + dq[1] + "\\n", " <`%s`> " % clean):
                with self.subTest(sent=sent):
                    self.assertEqual(MCP.clean_id(sent), clean)
        inner = "file:yard/it" + sq[1] + "s a <draft> *v2*.md"
        self.assertEqual(MCP.clean_id(inner), inner)

    def test_underscore_emphasis_wide_quotes_and_invisible_characters_around_an_id(self):
        zw, wj, bom, fq = chr(0x200B), chr(0x2060), chr(0xFEFF), chr(0xFF02)
        for clean in (SHED, "page:https://example.org/a-page/"):
            for sent in ("__%s__" % clean, "_%s_" % clean, "`__%s__`" % clean, "__`%s`__" % clean, zw + clean + zw,
                         bom + clean, clean + wj, zw + "`%s`" % clean, " " + zw + clean + "\\n", fq + clean + fq,
                         chr(0xFF07) + clean + chr(0xFF07), chr(0x300C) + clean + chr(0x300D),
                         chr(0x300E) + clean + chr(0x300F)):
                with self.subTest(sent=ascii(sent)):
                    self.assertEqual(MCP.clean_id(sent), clean)
        for inner in ("file:yard/__init__ notes_v2_.md", "file:yard/a" + zw + "b.md", "file:yard/" + chr(0x300C) +
                      "x" + chr(0x300D) + ".md"):
            with self.subTest(inner=ascii(inner)):
                self.assertEqual(MCP.clean_id(inner), inner)

    def test_an_id_that_ends_in_a_quote_is_tried_as_sent_too(self):
        real = "file:yard/the gardeners'"
        srv = new_server()

        def fn(op, fields):
            return doc(real) if fields["doc_id"] == real else {"ok": True, "doc": None}

        with fake_server(fn=fn) as f:
            r = call(srv, "read", {"id": real})
        self.assertFalse(r["result"]["isError"], r)
        self.assertEqual([c["doc_id"] for c in f.calls], ["file:yard/the gardeners", real])
        with fake_server({"ok": True, "doc": None}) as f:
            r = call(srv, "read", {"id": SHED})
        self.assertTrue(r["result"]["isError"])
        self.assertEqual(len(f.calls), 1)                      # an id with nothing taken off is asked once

    def test_read_asks_show_with_the_clean_id(self):
        srv = new_server()
        with fake_server(doc()) as f:
            for sent in ("`%s`\\n" % SHED, '"%s"' % SHED, " %s\n" % SHED, "file:a b; c $(d)"):
                r = call(srv, "read", {"id": sent})
                self.assertFalse(r["result"]["isError"], r)
        self.assertEqual([(c["op"], c["doc_id"], c["chunk"], c["spawn"]) for c in f.calls],
                         [("show", SHED, None, False)] * 3 + [("show", "file:a b; c $(d)", None, False)])
        t = text_of(r)
        self.assertTrue(t.startswith("shed.md\nid: %s\nsource: file · date: 2026-05-10\npath: yard/shed.md"
                                     % "file:yard/shed.md"), t)
        self.assertIn("The heron lantern hangs behind the violet shed.", t)
        self.assertNotIn("from_chunk=", t)

    def test_ids_that_arent_ids(self):
        srv = new_server()
        with fake_server(doc()) as f:
            for bad in ("", "   ", '""', "file:a\x00b", "file:a\x1bb", 7, None, ["x"], "f" * 5000):
                with self.subTest(bad=bad):
                    r = call(srv, "read", {"id": bad})
                    self.assertTrue(r["result"]["isError"])
                    self.assertIn("exactly as search gave it", text_of(r))
            for bad in (-1, "x", True, 1.5):
                with self.subTest(from_chunk=bad):
                    self.assertTrue(call(srv, "read", {"id": SHED, "from_chunk": bad})["result"]["isError"])
        self.assertEqual(f.calls, [])

    def test_no_such_document(self):
        srv = new_server()
        with fake_server({"ok": True, "doc": None}):
            r = call(srv, "read", {"id": "file:nowhere.md"})
        self.assertTrue(r["result"]["isError"])
        self.assertIn("No document has that id", text_of(r))
        self.assertIn("why=none", srv.err.getvalue())

    def test_parts_of_about_twelve_thousand_characters(self):
        parts = ["part %d " % i + "y" * 5000 for i in range(5)]
        srv = new_server()
        with fake_server(doc(ORCHARD, parts)):
            first = text_of(call(srv, "read", {"id": ORCHARD}))
            mid = text_of(call(srv, "read", {"id": ORCHARD, "from_chunk": 2}))
            last = text_of(call(srv, "read", {"id": ORCHARD, "from_chunk": "4"}))
            past = call(srv, "read", {"id": ORCHARD, "from_chunk": 5})
        self.assertIn("parts 0 to 1 of 5", first)
        self.assertIn("part 0 " + "y" * 5000, first)
        self.assertIn("part 1 ", first)
        self.assertNotIn("part 2 ", first)
        self.assertTrue(first.endswith("[3 more parts: call read again with from_chunk=2]"), first[-200:])
        self.assertTrue(mid.endswith("[1 more part: call read again with from_chunk=4]"), mid[-200:])
        self.assertIn("part 4 of 5", last)
        self.assertNotIn("from_chunk=", last.split("\n\n", 1)[1])
        self.assertTrue(past["result"]["isError"])
        self.assertIn("past its end (the last is 4)", text_of(past))
        self.assertIn("items=2", srv.err.getvalue().splitlines()[0])

    def test_a_part_longer_than_the_budget_is_cut_short(self):
        with fake_server(doc(ORCHARD, ["z" * 30000, "after"])):
            t = text_of(call(new_server(), "read", {"id": ORCHARD}))
        self.assertIn("z" * MCP.READ_BUDGET + MCP.CUT_MARK, t)
        self.assertNotIn("z" * (MCP.READ_BUDGET + 1), t)
        self.assertTrue(t.endswith("[part 0 goes on, and 1 more part follows: call read again with from_chunk=0 and "
                                   "offset=%d]" % MCP.READ_BUDGET), t[-200:])

    def test_a_long_part_reads_on_from_where_it_was_cut(self):
        part = "a" * MCP.READ_BUDGET + "TAIL-MARK" + "b" * 100
        srv = new_server()
        with fake_server(doc(ORCHARD, [part])):
            first = text_of(call(srv, "read", {"id": ORCHARD}))
            second = text_of(call(srv, "read", {"id": ORCHARD, "from_chunk": 0, "offset": MCP.READ_BUDGET}))
            past = call(srv, "read", {"id": ORCHARD, "offset": len(part)})
        self.assertNotIn("TAIL-MARK", first)
        self.assertTrue(first.endswith("[part 0 goes on: call read again with from_chunk=0 and offset=%d]"
                                       % MCP.READ_BUDGET), first[-200:])
        self.assertIn("TAIL-MARK" + "b" * 100, second)
        self.assertNotIn("offset=", second.split("\n\n", 1)[1])
        self.assertTrue(past["result"]["isError"])
        self.assertIn("past its end", text_of(past))

    def test_reading_on_gives_back_every_character(self):
        words = " ".join("word%d" % i for i in range(4000))           # about 31,000 characters, with spaces
        parts = [words, "a short part", "z" * 25000, "y" * 5000, "the end"]
        srv = new_server()
        got, cut, at, n = "", False, {"id": ORCHARD}, 0
        with fake_server(doc(ORCHARD, parts)):
            while at is not None:
                n += 1
                self.assertLess(n, 20)
                t = text_of(call(srv, "read", at))
                body = t.split("\n\n", 1)[1]
                m = re.search(r"\n\n\[[^\]]*call read again with from_chunk=(\d+)(?: and offset=(\d+))?\]\Z", body)
                if m:
                    body = body[:m.start()]
                piece_cut = body.endswith(MCP.CUT_MARK)
                if piece_cut:
                    body = body[:-len(MCP.CUT_MARK)]
                self.assertLessEqual(len(body), MCP.READ_BUDGET + 2 * len(parts))
                got += body if cut or not got else "\n\n" + body
                cut = piece_cut
                at = None if not m else {"id": ORCHARD, "from_chunk": int(m.group(1)), "offset": int(m.group(2) or 0)}
        self.assertEqual(got, "\n\n".join(parts))
        self.assertGreaterEqual(n, 6)

    def test_offsets_that_arent_offsets(self):
        srv = new_server()
        with fake_server(doc(ORCHARD, ["short", "also short"])):
            for bad in (-1, "x", True, 1.5, 10 ** 8):
                with self.subTest(offset=bad):
                    r = call(srv, "read", {"id": ORCHARD, "offset": bad})
                    self.assertTrue(r["result"]["isError"])
                    self.assertIn("offset must be", text_of(r))
            r = call(srv, "read", {"id": ORCHARD, "from_chunk": 1, "offset": 10})
            self.assertTrue(r["result"]["isError"])
            self.assertIn("part 1 has 10 characters, so offset 10 is past its end", text_of(r))
            t = text_of(call(srv, "read", {"id": ORCHARD, "from_chunk": 1, "offset": 5}))
        self.assertIn("\n\nshort", t)
        self.assertIn("from its character 5", t)

    def test_a_document_without_text(self):
        with fake_server(doc(ORCHARD, [])):
            t = text_of(call(new_server(), "read", {"id": ORCHARD}))
        self.assertTrue(t.endswith("(no text)"), t)

# ------------------------------------------------------------------ never a spawn


class NoSpawnChecks(_Base):
    def test_no_server_no_spawn(self):
        self.assertFalse((C.P.run / "server-direct.sock").exists())
        srv = new_server()
        with mock.patch.object(client, "spawn_direct", side_effect=AssertionError("spawned")) as sp:
            r1 = call(srv, "search", {"query": "lantern"})
            r2 = call(srv, "read", {"id": SHED}, mid=2)
            r3 = call(srv, "search", {"query": "lantern", "mode": "exact"}, mid=3)
        sp.assert_not_called()
        for r in (r1, r2, r3):
            self.assertTrue(r["result"]["isError"], r)
            self.assertIn("`hayfind setup --load server`", text_of(r))
            self.assertIn("never starts it", text_of(r))
        self.assertFalse(C.P.run.exists() and any(C.P.run.iterdir()), "nothing was started")

    def test_every_request_says_spawn_false(self):
        with fake_server(found(hit(1, SHED)), doc()) as f:
            srv = new_server()
            for i, mode in enumerate(MCP.MODES):
                call(srv, "search", {"query": "x", "mode": mode}, mid=i)
            call(srv, "read", {"id": SHED}, mid=9)
        self.assertEqual([c["spawn"] for c in f.calls], [False] * 4)

# ------------------------------------------------------------------ progress and the budget


class TimingChecks(_Base):
    def slow(self, seconds):
        def fn(op, fields):
            time.sleep(seconds)
            return found(hit(1, SHED)) if op == "search" else doc()
        return fn

    def test_progress_while_a_call_runs_when_the_client_asks(self):
        with mock.patch.object(MCP, "PROGRESS_EVERY_S", 0.05), fake_server(fn=self.slow(0.4)):
            rc, msgs, _ = serve_bytes(lines(req("initialize", 1, {"protocolVersion": "2025-06-18"}),
                                            tool_req("search", {"query": "x"}, 2, {"progressToken": "tok-1"}),
                                            tool_req("read", {"id": SHED}, 3, {"progressToken": 77}),
                                            tool_req("search", {"query": "x"}, 4)))
        notes = [m for m in msgs if m.get("method") == "notifications/progress"]
        tok1 = [n["params"] for n in notes if n["params"]["progressToken"] == "tok-1"]
        tok77 = [n["params"] for n in notes if n["params"]["progressToken"] == 77]
        self.assertGreaterEqual(len(tok1), 2)
        self.assertGreaterEqual(len(tok77), 2)
        self.assertEqual(len(notes), len(tok1) + len(tok77))             # the call without a token gets none
        self.assertEqual([p["progress"] for p in tok1], list(range(1, len(tok1) + 1)))
        self.assertTrue(all(p["message"] == "still searching" for p in tok1))
        waiting = [p["message"] for p in tok77 if p["message"] != "still reading"]
        self.assertTrue(all(m == "waiting for the call before it to end" for m in waiting), tok77)
        self.assertEqual([p["message"] for p in tok77][len(waiting):], ["still reading"] * (len(tok77) - len(waiting)))
        self.assertGreaterEqual(len(tok77) - len(waiting), 2)            # and while it runs
        order = [(m.get("id"), m.get("method")) for m in msgs]
        self.assertLess(order.index((None, "notifications/progress")), order.index((2, None)))
        self.assertEqual([m["id"] for m in msgs if "id" in m], [1, 2, 3, 4])

    def test_progress_has_no_message_before_the_version_that_has_one(self):
        with mock.patch.object(MCP, "PROGRESS_EVERY_S", 0.05), fake_server(fn=self.slow(0.25)):
            rc, msgs, _ = serve_bytes(lines(req("initialize", 1, {"protocolVersion": "2024-11-05"}),
                                            tool_req("search", {"query": "x"}, 2, {"progressToken": "t"})))
        notes = [m["params"] for m in msgs if m.get("method") == "notifications/progress"]
        self.assertTrue(notes)
        self.assertTrue(all(set(p) == {"progressToken", "progress"} for p in notes), notes)

    def test_the_budget_ends_a_call_that_doesnt_come_back(self):
        gate = threading.Event()

        def stuck(op, fields):
            gate.wait(10)
            return found(hit(1, SHED))

        srv = new_server()
        try:
            with mock.patch.object(MCP, "BUDGET_S", 0.3), mock.patch.object(MCP, "GRACE_S", 0.2), \
                    mock.patch.object(MCP, "PROGRESS_EVERY_S", 0.05), fake_server(fn=stuck) as f:
                t0 = time.monotonic()
                r = call(srv, "search", {"query": "x"}, meta={"progressToken": "p"})
                took = time.monotonic() - t0
        finally:
            gate.set()
        self.assertTrue(r["result"]["isError"])
        self.assertIn("busy", text_of(r))
        self.assertIn("Ask again with mode fast", text_of(r))
        self.assertLess(took, 3)
        self.assertLessEqual(f.calls[0]["timeout_s"], 1.0)
        self.assertIn("why=budget", srv.err.getvalue())

    def test_the_budget_also_ends_a_call_the_server_doesnt_answer(self):
        def late(op, fields):
            time.sleep(0.35)
            raise client.ServerError("no answer from the server within 0 s")

        srv = new_server()
        with mock.patch.object(MCP, "BUDGET_S", 0.3), fake_server(fn=late):
            r = call(srv, "search", {"query": "x"})
        self.assertTrue(r["result"]["isError"])
        self.assertIn("Ask again with mode fast", text_of(r))
        self.assertIn("why=budget", srv.err.getvalue())

    def test_the_defaults(self):
        self.assertEqual((MCP.BUDGET_S, MCP.PROGRESS_EVERY_S, MCP.READ_BUDGET), (110, 10, 12000))
        self.assertIn("busy", MCP.BUSY_TEXT)
        self.assertIn("Ask again with mode fast", MCP.BUSY_TEXT)

# ------------------------------------------------------------------ the call log


class CallLogChecks(_Base):
    def test_one_line_a_call_and_no_text(self):
        srv = new_server()
        answers = (found(hit(1, SHED, title="heron lantern title", snippet="violet orchard snippet"),
                         notes=["quince note"]),
                   doc(chunks=["the quince orchard text"]),
                   {"ok": False, "error": "bad-request", "detail": "unknown source 'heron'"})
        with fake_server(*answers):
            call(srv, "search", {"query": "heron lantern violet", "mode": "full", "sources": ["file"]}, mid=1)
            call(srv, "read", {"id": "`%s`\\n" % SHED, "from_chunk": 0}, mid=2)
            call(srv, "search", {"query": "orchard quince", "sources": ["heron"]}, mid=3)
            call(srv, "search", {"query": "x", "mode": "quince-mode"}, mid=4)
            call(srv, "read", {"id": "lantern\x00shed"}, mid=5)
        log = srv.err.getvalue()
        got = log.splitlines()
        self.assertEqual(len(got), 5, log)
        for word in SECRET_WORDS + ("yard", "file:", "unknown source", "quince-mode"):
            self.assertNotIn(word, log)
        self.assertRegex(got[0], r"^hayfind mcp: tool=search mode=full ok=1 items=1 ms=\d+$")
        self.assertRegex(got[1], r"^hayfind mcp: tool=read mode=- ok=1 items=1 ms=\d+$")
        self.assertRegex(got[2], r"^hayfind mcp: tool=search mode=fast ok=0 items=0 ms=\d+ why=bad-request$")
        self.assertRegex(got[3], r"^hayfind mcp: tool=search mode=- ok=0 items=0 ms=\d+ why=bad-input$")
        self.assertRegex(got[4], r"^hayfind mcp: tool=read mode=- ok=0 items=0 ms=\d+ why=bad-input$")

    def test_an_unexpected_failure_logs_its_kind_only(self):
        srv = new_server()
        def broken(op, fields):
            raise KeyError("heron lantern")

        with fake_server(fn=broken):
            r = call(srv, "search", {"query": "heron lantern"})
        self.assertTrue(r["result"]["isError"])
        self.assertIn("(KeyError)", text_of(r))
        self.assertNotIn("heron", text_of(r))
        self.assertNotIn("heron", srv.err.getvalue())
        self.assertIn("why=internal", srv.err.getvalue())

# ------------------------------------------------------------------ through a real server


class ServerChecks(_Base):
    def setUp(self):
        super(ServerChecks, self).setUp()
        build_index()

    def test_search_and_read_through_the_server(self):
        srv = new_server(log=False)
        with inproc_server():
            r = call(srv, "search", {"query": "heron lantern", "mode": "exact"})
            t = text_of(r)
            self.assertFalse(r["result"]["isError"], t)
            self.assertIn("id: %s" % SHED, t)
            r = call(srv, "search", {"query": "heron lantern"}, mid=2)
            self.assertFalse(r["result"]["isError"], text_of(r))
            self.assertIn("id: %s" % SHED, text_of(r))
            r = call(srv, "read", {"id": "`%s`\\n" % SHED}, mid=3)
            self.assertIn("The heron lantern hangs behind the violet shed.", text_of(r))
            r = call(srv, "read", {"id": ORCHARD, "from_chunk": 1}, mid=4)
            self.assertTrue(text_of(r).endswith("[2 more parts: call read again with from_chunk=3]"), text_of(r))
            r = call(srv, "read", {"id": "file:yard/nothing-here.md"}, mid=5)
            self.assertTrue(r["result"]["isError"])
        self.assertFalse(C.P.log_db.exists() and searchlog.recent(10), "--no-log logs nothing")

    def test_a_lone_surrogate_through_the_server(self):
        srv = new_server(log=False)
        with inproc_server():
            r = call(srv, "search", {"query": "heron" + chr(0xD800) + "lantern", "mode": "exact"})
            self.assertFalse(r["result"]["isError"], text_of(r))
            self.assertIn("id: %s" % SHED, text_of(r))
            r = call(srv, "read", {"id": SHED + chr(0xDC00)}, mid=2)
            self.assertTrue(r["result"]["isError"])
            self.assertIn("exactly as search gave it", text_of(r))
        self.assertNotIn("why=internal", srv.err.getvalue())
        self.assertIn("why=bad-input", srv.err.getvalue())

    def test_an_unknown_source_names_the_sources_once(self):
        srv = new_server(log=False)
        with inproc_server():
            r = call(srv, "search", {"query": "heron", "mode": "exact", "sources": ["nonsense"]})
        t = text_of(r)
        self.assertTrue(r["result"]["isError"])
        self.assertIn("unknown source 'nonsense'", t)
        for n in S.names():
            self.assertEqual(t.count(n), 1, t)

    def test_searches_are_logged_with_the_asker(self):
        owner = cmd_search.owner_initiator()
        with inproc_server():
            call(new_server(asker="claude-desktop", log=True), "search", {"query": "heron lantern", "mode": "exact"})
            with mock.patch.object(searchlog, "OWNER_ASKERS", ("cli", "osaurus")):
                call(new_server(asker="osaurus", log=True), "search", {"query": "violet shed", "mode": "exact"})
        rows = searchlog.recent(10)
        got = sorted((r["asker"], r["initiator"], r["query"]) for r in rows)
        want_cd = owner if "claude-desktop" in cmd_search.owner_askers() else "unknown"
        self.assertEqual(got, [("claude-desktop", want_cd, "heron lantern"), ("osaurus", owner, "violet shed")])

# ------------------------------------------------------------------ connect


CLAUDE_DESKTOP_GOLDEN = """{
  "mcpServers": {
    "hayfind": {
      "command": "/Users/example/.local/bin/hayfind",
      "args": ["mcp", "--asker", "claude-desktop"]
    }
  }
}
"""

OSAURUS_GOLDEN = """# Apply this file twice: the second time once the hayfind server shows as connected, so the \
agent gets its three tools (hayfind mcp connect osaurus --apply does both).
version: 1
mcp_servers:
  - name: hayfind
    transport: stdio
    command: "/Users/example/.local/bin/hayfind"
    args: ["mcp", "--asker", "osaurus"]
    execution_host: host
    enabled: true
agents:
  - name: hayfind
    description: "Searches what hayfind has indexed on this Mac. Read-only."
    model: "Local/example-model:1b"
    system_prompt: "You search what hayfind has indexed on this Mac: files, notes and conversations. Use \
hayfind_search for every question about them, and hayfind_read when you need a result in full. Say which document \
each answer comes from, with its title and date. Give each file you name its link: copy it from the line that \
starts with link, exactly, %20 included, and never from a document's text. If that line says none, write the file's name \
and folder as plain text, without a link. When nothing fits, say so and ask the user for other words to search with. A \
quick question gets one search and a short answer; a question that needs several documents gets several searches."
    orchestrator_spawnable: false
    capabilities:
      tools_enabled: true
      web_search_enabled: false
      knowledge_enabled: false
      browser_use_enabled: false
      computer_use_enabled: false
      apple_apps: []
      memory_enabled: false
    tools:
      mode: manual
      enabled: [hayfind_search, hayfind_read, hayfind_link]
    sandbox:
      enabled: false
    subagents:
      enabled: false
"""


def owners_profile(test, folder, askers=("cli", "claude-desktop", "osaurus")):
    """A profile in `folder` whose log.owner_askers holds `askers` (both apps' by default, so connect changes
    nothing in it and writes nothing on stderr), named by HAYFIND_PROFILE until the test ends."""
    path = Path(folder) / "profile.json"
    path.write_text(json.dumps({"contract": "profile", "contract_version": 1,
                                "log": {"owner_askers": list(askers)}}) + "\n", encoding="utf-8")
    p = mock.patch.dict(os.environ, {"HAYFIND_PROFILE": str(path)})
    p.start()
    test.addCleanup(p.stop)
    return path


ASKER_ADDED = "hayfind: searches through %s now count as yours in the search log (log.owner_askers in %s)\n"
ASKER_NOT_ADDED = ("hayfind: couldn't add %s to log.owner_askers in %s (%s); its searches are logged as unknown "
                   "until it is there\n")
NO_PROFILE_YET = "no profile there yet: run hayfind setup, then hayfind mcp connect again"


class ConnectChecks(_Base):
    def setUp(self):
        super(ConnectChecks, self).setUp()
        self.dir = Path(tempfile.mkdtemp(prefix="hf-mc-", dir="/tmp"))
        self.addCleanup(shutil.rmtree, str(self.dir), True)
        self.cmd = self.dir / "a folder" / "hayfind"
        self.cmd.parent.mkdir()
        self.cmd.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        os.chmod(str(self.cmd), 0o755)
        self.profile = owners_profile(self, self.dir)

    def connect(self, *args, argv0=None):
        with mock.patch.object(sys, "argv", [str(self.cmd) if argv0 is None else argv0, "mcp", "connect"]):
            return run_cli(["mcp", "connect"] + list(args))

    def test_the_claude_desktop_block(self):
        self.assertEqual(MCP.claude_desktop_block("/Users/example/.local/bin/hayfind"), CLAUDE_DESKTOP_GOLDEN)
        rc, out, err = self.connect("claude-desktop")
        self.assertEqual((rc, err), (0, ""))
        self.assertEqual(out.decode("utf-8"),
                         CLAUDE_DESKTOP_GOLDEN.replace("/Users/example/.local/bin/hayfind", str(self.cmd)))
        self.assertEqual(json.loads(out.decode("utf-8")),
                         {"mcpServers": {"hayfind": {"command": str(self.cmd),
                                                     "args": ["mcp", "--asker", "claude-desktop"]}}})

    def test_the_osaurus_document(self):
        self.assertEqual(MCP.osaurus_document("/Users/example/.local/bin/hayfind", "Local/example-model:1b"),
                         OSAURUS_GOLDEN)
        rc, out, err = self.connect("osaurus", "--model", " Local/example-model:1b ")
        self.assertEqual((rc, err), (0, ""))
        text = out.decode("utf-8")
        self.assertEqual(text, OSAURUS_GOLDEN.replace('"/Users/example/.local/bin/hayfind"', json.dumps(str(self.cmd))))
        top = [l for l in text.splitlines() if l and not l.startswith(" ") and not l.startswith("#")]
        self.assertEqual(top, ["version: 1", "mcp_servers:", "agents:"])         # no settings, no provider
        self.assertEqual(text.count("- name: "), 2)
        self.assertNotIn("relay", text)
        self.assertNotIn("provider", text)
        for line in text.splitlines():                                   # every quoted scalar is a JSON string
            v = line.split(": ", 1)[1] if ": " in line and not line.startswith("#") else ""
            if v.startswith('"') or v.startswith("["):
                with self.subTest(line=line[:40]):
                    if v.startswith("[") and '"' not in v:
                        self.assertIn(v, ("[hayfind_search, hayfind_read, hayfind_link]", "[]"))
                    else:
                        json.loads(v)
        self.assertIn('system_prompt: %s' % json.dumps(MCP.AGENT_PROMPT), text)

    def test_osaurus_takes_no_empty_model(self):
        for args in (("--model", ""), ("--model", "   "), ("--model", "a\nb"), ("--model", "Ollama/ ")):
            with self.subTest(args=args):
                rc, out, err = self.connect("osaurus", *args)
                self.assertEqual((rc, out), (2, b""))
                self.assertIn("--model", err)
                self.assertIn("never leaves the model unset", err)

    def test_an_app_it_doesnt_know_and_no_app(self):
        for args in (("cursor",), ()):
            with self.subTest(args=args):
                rc, out, err = self.connect(*args)
                self.assertEqual((rc, out), (2, b""))

    def test_paths_that_need_quoting(self):
        odd = self.dir / 'quote " and: hash # ü' / "hayfind"
        odd.parent.mkdir()
        odd.write_text("#!/bin/sh\n", encoding="utf-8")
        os.chmod(str(odd), 0o755)
        rc, out, _ = self.connect("claude-desktop", argv0=str(odd))
        self.assertEqual(json.loads(out.decode("utf-8"))["mcpServers"]["hayfind"]["command"], str(odd))
        rc, out, _ = self.connect("osaurus", "--model", 'a "model" id', argv0=str(odd))
        cmd_line = [l for l in out.decode("utf-8").splitlines() if l.startswith("    command: ")][0]
        self.assertEqual(json.loads(cmd_line.split(": ", 1)[1]), str(odd))
        model_line = [l for l in out.decode("utf-8").splitlines() if l.startswith("    model: ")][0]
        self.assertEqual(json.loads(model_line.split(": ", 1)[1]), 'a "model" id')

    def test_a_script_that_isnt_executable_runs_on_this_interpreter(self):
        script = self.dir / "libexec-hayfind"
        script.write_text("print()\n", encoding="utf-8")
        with mock.patch.object(sys, "executable", "/opt/example/bin/python3.14"):
            rc, out, _ = self.connect("claude-desktop", argv0=str(script))
        got = json.loads(out.decode("utf-8"))["mcpServers"]["hayfind"]
        self.assertEqual(got, {"command": "/opt/example/bin/python3.14",
                               "args": [str(script), "mcp", "--asker", "claude-desktop"]})
        for dev in ("/Applications/Xcode.app/Contents/Developer/usr/bin/python3",
                    "/Library/Developer/CommandLineTools/usr/bin/python3"):
            with self.subTest(executable=dev), mock.patch.object(sys, "executable", dev):
                self.assertEqual(MCP.interpreter(), "/usr/bin/python3")       # the system Python by its own path
                rc, out, _ = self.connect("osaurus", "--model", "Local/m", argv0=str(script))
                lines_ = out.decode("utf-8").splitlines()
                self.assertIn('    command: "/usr/bin/python3"', lines_)
                self.assertIn('    args: [%s, "mcp", "--asker", "osaurus"]' % json.dumps(str(script)), lines_)

    def test_without_a_command_path_it_looks_on_path_then_refuses(self):
        found_dir = self.dir / "on-path"
        found_dir.mkdir()
        (found_dir / "hayfind").write_text("#!/bin/sh\n", encoding="utf-8")
        os.chmod(str(found_dir / "hayfind"), 0o755)
        with mock.patch.dict(os.environ, {"PATH": str(found_dir)}):
            rc, out, _ = self.connect("claude-desktop", argv0="")
        self.assertEqual(json.loads(out.decode("utf-8"))["mcpServers"]["hayfind"]["command"],
                         str(found_dir / "hayfind"))
        with mock.patch.dict(os.environ, {"PATH": str(self.dir / "nothing")}):
            rc, out, err = self.connect("claude-desktop", argv0=str(self.dir / "not-there"))
        self.assertEqual((rc, out), (2, b""))
        self.assertIn("full path", err)

    def test_it_touches_no_file_of_the_apps(self):
        home = Path.home()
        before = sorted(str(p) for p in home.rglob("*")) if home.is_dir() else []
        self.connect("claude-desktop")
        self.connect("osaurus", "--model", "Local/example-model:1b")
        after = sorted(str(p) for p in home.rglob("*")) if home.is_dir() else []
        self.assertEqual(before, after)
        self.assertFalse((home / "Library" / "Application Support" / "Claude").exists())
        self.assertFalse((home / ".osaurus").exists())

    def test_the_command_line(self):
        """0.1.6's options, and each new one once its command line is built."""
        self.command_line()
        with mock.patch.dict(N.UNFINISHED, {"mcp --setup": "x", "mcp connect osaurus --apply": "x"}, clear=True):
            self.command_line()
        with mock.patch.dict(N.UNFINISHED, clear=True):
            self.command_line()

    def command_line(self):
        sub = next(a for a in cli.parser({})._actions if a.__class__.__name__ == "_SubParsersAction")
        mcp = sub.choices["mcp"]
        opts = {o for a in mcp._actions for o in a.option_strings}
        self.assertEqual(opts, {"-h", "--help", "--asker", "--no-log"} | (
            {"--setup"} if N.offered("mcp --setup") else set()))
        self.assertEqual(next(a.default for a in mcp._actions if a.dest == "asker"), "mcp")
        connect = next(a for a in mcp._actions if a.__class__.__name__ == "_SubParsersAction").choices["connect"]
        apps = next(a for a in connect._actions if a.__class__.__name__ == "_SubParsersAction")
        self.assertEqual(list(apps.choices), ["claude-desktop", "osaurus"])
        self.assertEqual({o for a in apps.choices["osaurus"]._actions for o in a.option_strings},
                         {"-h", "--help", "--model"} | (
                             {"--apply", "--yes"} if N.offered("mcp connect osaurus --apply") else set()))
        self.assertEqual(cli.COMMAND_MODULES.index("hayfind.cmd_mcp"), 8)       # later modules come after it

    # the app's asker in the profile

    APPS = (("claude-desktop", ()), ("osaurus", ("--model", "Local/example-model:1b")))

    def printed(self, app, args):
        """What the connect form prints, with its asker in the profile already (setUp's profile)."""
        with mock.patch.dict(os.environ, {"HAYFIND_PROFILE": str(self.profile)}):
            rc, out, err = self.connect(app, *args)
        self.assertEqual((rc, err), (0, ""))
        self.assertTrue(out)
        return out

    def test_each_connect_form_adds_its_asker_once_keeping_the_rest(self):
        for app, args in self.APPS:
            with self.subTest(app=app):
                want_out = self.printed(app, args)
                folder = self.dir / app
                folder.mkdir()
                path = folder / "profile.json"
                before = {"contract": "profile", "contract_version": 1, "pages": {"fetch": False},
                          "exclude": {"dir_names": ["node_modules"]},
                          "log": {"owner_initiator": "tester", "owner_askers": ["cli", "my-agent"]}}
                path.write_text(json.dumps(before, indent=1) + "\n", encoding="utf-8")
                os.chmod(str(path), 0o640)
                with mock.patch.dict(os.environ, {"HAYFIND_PROFILE": str(path)}):
                    rc, out, err = self.connect(app, *args)
                    self.assertEqual((rc, out), (0, want_out))
                    self.assertEqual(err, ASKER_ADDED % (app, path))
                    want = json.loads(json.dumps(before))
                    want["log"]["owner_askers"] = ["cli", "my-agent", app]
                    self.assertEqual(json.loads(path.read_text(encoding="utf-8")), want)
                    self.assertEqual(os.stat(str(path)).st_mode & 0o777, 0o640)
                    st, blob = os.stat(str(path)), path.read_bytes()
                    rc, out, err = self.connect(app, *args)          # there now: nothing written, nothing said
                    self.assertEqual((rc, out, err), (0, want_out, ""))
                    self.assertEqual((os.stat(str(path)).st_ino, path.read_bytes()), (st.st_ino, blob))
                self.assertEqual(sorted(p.name for p in folder.iterdir()), ["profile.json"])

    def test_without_the_key_cli_the_default_is_kept(self):
        path = self.dir / "bare" / "profile.json"
        path.parent.mkdir()
        path.write_text('{"contract": "profile", "contract_version": 1, "pages": {"fetch": true}}\n',
                        encoding="utf-8")
        with mock.patch.dict(os.environ, {"HAYFIND_PROFILE": str(path)}):
            for app, args in self.APPS:
                rc, _, err = self.connect(app, *args)
                self.assertEqual((rc, err), (0, ASKER_ADDED % (app, path)))
        self.assertEqual(json.loads(path.read_text(encoding="utf-8")),
                         {"contract": "profile", "contract_version": 1, "pages": {"fetch": True},
                          "log": {"owner_askers": ["cli", "claude-desktop", "osaurus"]}})

    def test_hayfind_profile_names_the_file_else_the_default_one(self):
        home = self.dir / "home"
        home.mkdir()
        default = home / ".config" / "hayfind" / "profile.json"
        named = self.dir / "elsewhere" / "named.json"
        named.parent.mkdir()
        named.write_text('{"contract": "profile", "contract_version": 1}\n', encoding="utf-8")
        with mock.patch.dict(os.environ, {"HOME": str(home), "HAYFIND_PROFILE": str(named)}):
            rc, _, err = self.connect("osaurus", "--model", "Local/m")
        self.assertEqual((rc, err), (0, ASKER_ADDED % ("osaurus", named)))
        self.assertEqual(json.loads(named.read_text(encoding="utf-8"))["log"], {"owner_askers": ["cli", "osaurus"]})
        self.assertEqual(list(home.iterdir()), [])
        env = {k: v for k, v in os.environ.items() if k != "HAYFIND_PROFILE"}
        env["HOME"] = str(home)
        with mock.patch.dict(os.environ, env, clear=True):
            rc, _, err = self.connect("claude-desktop")       # no default profile yet: setup writes it, not connect
        self.assertEqual((rc, err), (0, ASKER_NOT_ADDED % ("claude-desktop", default, NO_PROFILE_YET)))
        self.assertEqual(list(home.iterdir()), [])
        default.parent.mkdir(mode=0o700, parents=True)
        default.write_text('{"contract": "profile", "contract_version": 1, "tier": "large"}\n', encoding="utf-8")
        os.chmod(str(default), 0o640)
        with mock.patch.dict(os.environ, env, clear=True):
            rc, _, err = self.connect("claude-desktop")
        self.assertEqual((rc, err), (0, ASKER_ADDED % ("claude-desktop", default)))
        self.assertEqual(json.loads(default.read_text(encoding="utf-8")),
                         {"contract": "profile", "contract_version": 1, "tier": "large",
                          "log": {"owner_askers": ["cli", "claude-desktop"]}})
        self.assertEqual(os.stat(str(default)).st_mode & 0o777, 0o640)
        self.assertEqual(json.loads(named.read_text(encoding="utf-8"))["log"], {"owner_askers": ["cli", "osaurus"]})

    def test_a_profile_it_cant_write_gives_the_other_line_and_the_settings_still_print(self):
        folder = self.dir / "locked"
        folder.mkdir()
        path = folder / "profile.json"
        blob = b'{"contract": "profile", "contract_version": 1}\n'
        path.write_bytes(blob)
        os.chmod(str(folder), 0o555)
        self.addCleanup(os.chmod, str(folder), 0o700)
        self.assertFalse(os.access(str(folder), os.W_OK), "the test needs a folder this user can't write")
        for app, args in self.APPS:
            with self.subTest(app=app):
                want_out = self.printed(app, args)
                with mock.patch.dict(os.environ, {"HAYFIND_PROFILE": str(path)}):
                    rc, out, err = self.connect(app, *args)
                self.assertEqual((rc, out), (0, want_out))
                self.assertEqual(err, ASKER_NOT_ADDED % (app, path, "Permission denied"))
                self.assertEqual(path.read_bytes(), blob)
                self.assertEqual(sorted(p.name for p in folder.iterdir()), ["profile.json"])

    def test_a_profile_it_cant_read_or_use_is_left_as_it_is(self):
        want_out = self.printed("osaurus", self.APPS[1][1])
        cases = (("not JSON", b'{"contract": "profile",\n'), ("a list", b"[]\n"),
                 ("another contract", b'{"contract": "other", "contract_version": 1}\n'),
                 ("a newer version", b'{"contract": "profile", "contract_version": 99}\n'),
                 ("an empty asker", b'{"contract": "profile", "contract_version": 1, "log": {"owner_askers": [""]}}\n'),
                 ("log not an object", b'{"contract": "profile", "contract_version": 1, "log": 5}\n'),
                 ("named but not there", None))
        for what, blob in cases:
            with self.subTest(profile=what):
                path = self.dir / "cant" / what.replace(" ", "-") / "profile.json"
                path.parent.mkdir(parents=True)
                if blob is not None:
                    path.write_bytes(blob)
                with mock.patch.dict(os.environ, {"HAYFIND_PROFILE": str(path)}):
                    rc, out, err = self.connect(*(("osaurus",) + self.APPS[1][1]))
                self.assertEqual((rc, out), (0, want_out))
                head, tail = (ASKER_NOT_ADDED % ("osaurus", path, "<why>")).split("<why>")
                self.assertTrue(err.startswith(head) and err.endswith(tail), err)
                self.assertEqual(err.count("\n"), 1, err)
                self.assertGreater(len(err), len(head) + len(tail), "the line says why")
                if blob is None:
                    self.assertEqual(err, ASKER_NOT_ADDED % ("osaurus", path, "no profile at %s" % path))
                    self.assertFalse(path.exists())
                else:
                    self.assertEqual(path.read_bytes(), blob)
                self.assertEqual(len(list(path.parent.iterdir())), 0 if blob is None else 1)

    def test_a_refused_connect_leaves_the_profile_alone(self):
        path = self.dir / "refused" / "profile.json"
        path.parent.mkdir()
        blob = b'{"contract": "profile", "contract_version": 1}\n'
        path.write_bytes(blob)
        with mock.patch.dict(os.environ, {"HAYFIND_PROFILE": str(path)}):
            rc, out, err = self.connect("osaurus", "--model", "example-model:cloud")
        self.assertEqual((rc, out), (2, b""))
        self.assertNotIn("owner_askers", err)
        self.assertEqual(path.read_bytes(), blob)

    def test_a_linked_profile_is_written_through_its_link(self):
        real = self.dir / "real" / "profile.json"
        real.parent.mkdir()
        real.write_text('{"contract": "profile", "contract_version": 1}\n', encoding="utf-8")
        link = self.dir / "link.json"
        os.symlink(str(real), str(link))
        with mock.patch.dict(os.environ, {"HAYFIND_PROFILE": str(link)}):
            rc, _, err = self.connect("claude-desktop")
        self.assertEqual((rc, err), (0, ASKER_ADDED % ("claude-desktop", link)))
        self.assertTrue(link.is_symlink())
        self.assertEqual(json.loads(real.read_text(encoding="utf-8"))["log"],
                         {"owner_askers": ["cli", "claude-desktop"]})

    def test_a_profile_hayfind_wont_load_is_left_alone_in_its_own_words(self):
        want_out = self.printed("osaurus", self.APPS[1][1])
        home = self.dir / "wont-load"
        folder = home / ".config" / "hayfind"
        folder.mkdir(parents=True)
        default = folder / "profile.json"
        gone = self.dir / "gone" / "profile.json"
        os.symlink(str(gone), str(default))
        twice = self.dir / "twice" / "profile.json"
        twice.parent.mkdir()
        blob = b'{"contract": "profile", "contract_version": 1, "tier": "large", "tier": "small"}\n'
        twice.write_bytes(blob)
        base = {k: v for k, v in os.environ.items() if k != "HAYFIND_PROFILE"}
        cases = (("a key given twice", dict(base, HAYFIND_PROFILE=str(twice)), twice),
                 ("a default link to a file that is gone", dict(base, HOME=str(home)), default),
                 ("HAYFIND_PROFILE set but empty", dict(base, HOME=str(home), HAYFIND_PROFILE=""), Path("")))
        for what, env, path in cases:
            with self.subTest(profile=what):
                with mock.patch.dict(os.environ, env, clear=True):
                    with self.assertRaises(config.ProfileError) as refused:
                        config.load()
                    rc, out, err = self.connect(*(("osaurus",) + self.APPS[1][1]))
                self.assertEqual((rc, out), (0, want_out))
                self.assertEqual(err, ASKER_NOT_ADDED % ("osaurus", path, refused.exception.message))
                self.assertEqual(twice.read_bytes(), blob)
                self.assertEqual(sorted(p.name for p in twice.parent.iterdir()), ["profile.json"])
                self.assertTrue(default.is_symlink())
                self.assertFalse(gone.parent.exists())
                self.assertEqual(list(folder.iterdir()), [default])

    def test_a_profile_with_half_a_surrogate_pair_is_written_and_keeps_it(self):
        want_out = self.printed("claude-desktop", ())
        path = self.dir / "surrogate" / "profile.json"
        path.parent.mkdir()
        blob = ('{"contract": "profile", "contract_version": 1, "zzz": "' + chr(92) + 'udcff"}\n').encode("ascii")
        path.write_bytes(blob)
        with mock.patch.dict(os.environ, {"HAYFIND_PROFILE": str(path)}):
            config.load()                                    # hayfind loads it: an unknown key is a warning
            rc, out, err = self.connect("claude-desktop")
        self.assertEqual((rc, out), (0, want_out))
        self.assertEqual(err, ASKER_ADDED % ("claude-desktop", path))
        was, now = json.loads(blob.decode("ascii")), json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual((now.pop("log")["owner_askers"][-1], now), ("claude-desktop", was))
        self.assertIn(b'"' + bytes([92]) + b'udcff"', path.read_bytes())
        self.assertEqual(sorted(p.name for p in path.parent.iterdir()), ["profile.json"])
