"""cmd_mcp.py: `hayfind mcp`, an MCP server over stdio, and `hayfind mcp connect`, which prints the settings an
app needs to start it.

    hayfind mcp [--asker NAME] [--no-log]
    hayfind mcp connect claude-desktop
    hayfind mcp connect osaurus --model ID

`hayfind mcp` is the server an app on this Mac starts as a child process (the Model Context Protocol, MCP): one
JSON-RPC 2.0 message per line on stdin and stdout, protocol versions 2024-11-05 to 2025-11-25. It offers two
tools, both read-only:

  search  `query` (1 to 500 characters), `mode` (fast, the default; full; exact), `limit` (1 to 15, 8 by default)
          and `sources`, a list of source names the server checks (the tool's description lists this install's
          sources); a search by meaning that can't run is answered by exact words (fallback_exact, always on)
  read    `id` and `from_chunk`: one document's text, about READ_BUDGET characters a call, ending with a line that
          says how to read on (call read again with from_chunk=K)

Both ask the search server the way the command line does (client.request, docs/contracts.md 3), as the user
whose app started this process, and never start one (spawn=False): when the server job isn't loaded, a tool
answers an error that names `hayfind setup --load server`, so a model never loads under another app. No other
op is reachable: not forget, mark, history, shutdown, replay or report, and no tool writes anything. The tools'
annotations say so (readOnlyHint), but what keeps them read-only is that no other op is offered.

How it treats what a model sends: an id loses the quotes, backticks, white space and literal trailing `\\n` a
model leaves around an id it copies (clean_id); hayfind's own errors (no result or no such document, a refused
request, no vectors, a busy or restarting server, a server that isn't there) come back as tool results marked
isError, in words the model can act on, never as protocol errors. One call runs at a time. While a call runs,
a client that sent a progress token gets a progress notification about every PROGRESS_EVERY_S seconds, and a
call that runs past BUDGET_S seconds ends with "busy, ask again with mode fast".

The search log: searches are logged with `--asker` (default `mcp`) as their asker, and as the owner's only when
that asker is one of the profile's log.owner_askers (the server doesn't apply that list, so this front end does,
as the command line does); otherwise their initiator is `unknown`. `--no-log` logs nothing (tests use it).

What it writes besides its answers: one line per tool call on stderr (an app such as Claude Desktop keeps a
server's stderr in its own log files), holding the tool, the mode, whether it worked, how many items it gave,
the milliseconds and the kind of failure, never the question, an id or any text. Anything else that would print
to stdout while it serves goes nowhere, so stdout carries only protocol messages.

`hayfind mcp connect claude-desktop` prints the `mcpServers` block for Claude Desktop's configuration file, and
`hayfind mcp connect osaurus --model ID` a document for `osaurus config plan` and `apply` with one stdio MCP
server and one agent, both named hayfind. Each holds the full path of the `hayfind` command that ran it (an app
started from the Dock gets neither `~` nor the shell's PATH). Neither reads or writes any file of the app's.

Exit codes: 0 (the server ended when its input did; a block printed) · 2 usage.
stdlib only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import dataclasses
import io
import json
import os
import queue
import re
import shutil
import sys
import threading
import time

from hayfind import common as C
from hayfind.cli import EXIT_OK, EXIT_USAGE, die

PROTOCOL_VERSIONS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")   # newest first
SERVER_NAME = "hayfind"
DEFAULT_ASKER = "mcp"
ASKER = re.compile(r"[A-Za-z0-9][A-Za-z0-9._@+-]{0,63}\Z")
MODES = ("fast", "full", "exact")
MAX_QUERY = 500
LIMIT_MIN, LIMIT_MAX, LIMIT_DEFAULT = 1, 15, 8
MAX_ID = 4096
READ_BUDGET = 12000                      # characters of document text per read call
SNIPPET = 300                            # characters of a result's snippet
NOTE_WIDTH = 300
BUDGET_S = 110                           # one call's time; a client gives up on a silent call after 45 s or so
PROGRESS_EVERY_S = 10
GRACE_S = 5                              # how long past its budget a call may take to come back before it is left
RETRY_WAIT_S = 20                        # how long a retry waits for a restarting server to let go of its lock
SETUP_HINT = "hayfind setup --load server"
OSAURUS_TOOLS = ("hayfind_search", "hayfind_read")   # how Osaurus names the tools of the server named hayfind
# The agent's description and prompt for Osaurus, as approved for the release's texts.
AGENT_DESCRIPTION = "Searches what hayfind has indexed on this Mac. Read-only."
AGENT_PROMPT = ("You search what hayfind has indexed on this Mac: files, notes and conversations. Use "
                "hayfind_search for every question about them, and hayfind_read when you need a result in full. "
                "Say which document each answer comes from, with its title and date. When nothing fits, say so and "
                "ask the user for other words to search with. A quick question gets one search and a short "
                "answer; a question that needs several documents gets several searches.")
INSTRUCTIONS = ("Read-only search over what hayfind has indexed on this Mac. Search first, then read the results "
                "you need in full, and say which document each answer comes from.")

# JSON-RPC error codes
PARSE_ERROR, INVALID_REQUEST, METHOD_NOT_FOUND, INVALID_PARAMS, INTERNAL_ERROR = -32700, -32600, -32601, -32602, -32603
# Methods answered with an empty list: some clients ask for them whatever the server's capabilities say.
EMPTY_LISTS = {"resources/list": "resources", "resources/templates/list": "resourceTemplates",
               "prompts/list": "prompts"}

ANNOTATIONS = {"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False}

# ------------------------------------------------------------------ the tools


class ToolError(Exception):
    """A call that can't give what was asked: answered as a tool result marked isError, with `text` for the
    model, and `kind` (a fixed word, never anything the model sent) for the call log."""

    def __init__(self, kind, text):
        super(ToolError, self).__init__(text)
        self.kind = kind
        self.text = text


def source_names():
    """This install's sources (sources.names(): the built-in readers and every installed plug-in reader), or None
    when the readers can't be loaded."""
    try:
        from hayfind import sources as S
        return list(S.names())
    except Exception:                                    # noqa: BLE001  (a broken plug-in never stops tools/list)
        return None


def tool_list():
    """The two tools, with this install's sources in the search tool's description."""
    names = source_names()
    listed = (", ".join(names) if names else "they can't be listed right now")
    search = {
        "name": "search",
        "title": "Search hayfind",
        "description": (
            "Search what hayfind has indexed on this Mac, by meaning or by exact words. Returns ranked results, "
            "each with an id, a title, its source, a date, a path where it has one, and a short snippet; give an "
            "id to read for the whole text. Mode fast (the default) answers quickest; full ranks more carefully "
            "and takes longer; exact finds the exact words, for a name, a number or a phrase. A search by meaning "
            "that can't run is answered by exact words, with a note saying so. Secrets are redacted from the "
            "text. This Mac's sources: %s." % listed),
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "minLength": 1, "maxLength": MAX_QUERY,
                          "description": "What to look for, in plain words, or the exact words with mode exact."},
                "mode": {"type": "string", "enum": list(MODES), "default": "fast",
                         "description": "fast (the default), full (slower, ranked more carefully) or exact."},
                "limit": {"type": "integer", "minimum": LIMIT_MIN, "maximum": LIMIT_MAX, "default": LIMIT_DEFAULT,
                          "description": "How many results, %d to %d." % (LIMIT_MIN, LIMIT_MAX)},
                "sources": {"type": "array", "items": {"type": "string"},
                            "description": "Only these sources (this Mac's: %s). Leave it out to search them all."
                                           % listed},
            },
            "required": ["query"],
            "additionalProperties": False,
        },
        "annotations": dict(ANNOTATIONS, title="Search hayfind"),
    }
    read = {
        "name": "read",
        "title": "Read a hayfind result",
        "description": (
            "Read the text of one document hayfind has indexed, by the id search gave it, about %d characters "
            "at a time. When more is left, the answer ends with a line saying so: call read again with "
            "from_chunk set to the number it gives. Secrets are redacted from the text." % READ_BUDGET),
        "inputSchema": {
            "type": "object",
            "properties": {
                "id": {"type": "string", "minLength": 1,
                       "description": "The id exactly as search gave it."},
                "from_chunk": {"type": "integer", "minimum": 0, "default": 0,
                               "description": "The part to start from: 0 for the start, or the number the last "
                                              "read gave."},
            },
            "required": ["id"],
            "additionalProperties": False,
        },
        "annotations": dict(ANNOTATIONS, title="Read a hayfind result"),
    }
    return [search, read]


TOOL_NAMES = ("search", "read")

_STRAY_TAIL = re.compile(r"(?:\s|\\[ntr])+\Z")
_QUOTES = "`\"'"


def clean_id(value):
    """An id as a model copied it, without what models add around one: white space, quotes and backticks at
    either end, and a literal backslash-n (or -t, -r) at the end. Anything that isn't a string is left as it is."""
    if not isinstance(value, str):
        return value
    s = value
    for _ in range(8):
        t = _STRAY_TAIL.sub("", s.strip()).strip(_QUOTES)
        if t == s:
            break
        s = t
    return s


def _one_line(s, width):
    s = " ".join(str(s or "").split())
    return s if len(s) <= width else s[:width - 1].rstrip() + "…"


def _whole(value, what, low, high, default):
    """A whole number from `low` to `high` from what a model sent (a number, or digits as text); `default` when it
    sent none."""
    if value is None:
        return default
    if isinstance(value, bool):
        raise ToolError("bad-input", "%s must be a whole number from %d to %d." % (what, low, high))
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    if isinstance(value, str) and re.fullmatch(r"\s*\d{1,6}\s*", value):
        value = int(value)
    if not isinstance(value, int) or not low <= value <= high:
        raise ToolError("bad-input", "%s must be a whole number from %d to %d." % (what, low, high))
    return value


def _no_server(e):
    """The tool error for a server that can't be reached (client.ServerError), in words a model can pass on."""
    msg = str(e)
    if "no answer from the server within" in msg:
        return ToolError("busy", "hayfind is busy: the search server didn't answer in time. Ask again with mode "
                                 "fast, or with mode exact for exact words.")
    if "another protocol version" in msg:
        return ToolError("server", "hayfind's search server runs other code than this command: run "
                                   "`hayfind deploy` in Terminal, then ask again.")
    return ToolError("no-server", "hayfind's search server isn't running, and `hayfind mcp` never starts it. "
                                  "Run `%s` in Terminal, then ask again." % SETUP_HINT)


def _refused(resp, what):
    """The tool error for an answer with ok false (docs/contracts.md 3.5)."""
    why = resp.get("error") or "internal"
    detail = _one_line(resp.get("detail") or "", NOTE_WIDTH)
    tail = (": %s" % detail) if detail and detail != why else ""
    if why in ("bad-request", "empty-query"):
        return ToolError("bad-request", "hayfind refused the %s%s." % (what, tail))
    if why == "no-vectors":
        return ToolError("no-vectors", "hayfind can't answer that yet%s. If it has no index yet, its index job "
                                       "builds one once `hayfind setup --load all` has loaded the jobs." % tail)
    if why == "busy":
        return ToolError("busy", "hayfind is busy%s. Ask again in a minute, or with mode exact." % tail)
    if why == "restarting":
        return ToolError("restarting", "hayfind's search server is restarting with new settings. Ask again in a "
                                       "moment.")
    if why == "forbidden":
        return ToolError("forbidden", "hayfind answers that only to the user it runs for.")
    return ToolError("server", "hayfind's search server failed (%s)%s. Ask again, or with mode exact."
                               % (_one_line(why, 40), tail))


def ask(op, deadline, **fields):
    """One request to the search server through client.request, never starting one (spawn=False), within the
    call's deadline. An answer `restarting` (the server left for settings that moved) is asked once more, once the
    old server has let go of its lock, of the server launchd starts again; nothing here starts one."""
    from hayfind import client
    client._LAUNCHD = None          # look again each call: the server job may have been loaded or unloaded since
    left = deadline - time.monotonic()
    if left <= 0:
        raise ToolError("budget", BUSY_TEXT)
    try:
        resp = client.request(op, timeout_s=max(1.0, left), spawn=False, **fields)
        if not resp.get("ok") and resp.get("error") == "restarting" and resp.get("retry") is True:
            client.wait_server_gone(max(0.0, min(RETRY_WAIT_S, deadline - time.monotonic() - 1)))
            left = deadline - time.monotonic()
            if left > 1:
                client._LAUNCHD = None
                resp = client.request(op, timeout_s=left, spawn=False, **fields)
    except client.ServerError as e:
        if time.monotonic() >= deadline - 0.5:
            raise ToolError("budget", BUSY_TEXT)
        raise _no_server(e)
    return resp


BUSY_TEXT = ("hayfind is busy: this call took more than about %d seconds and was stopped. Ask again with mode "
             "fast, or with mode exact for exact words." % BUDGET_S)


def _state_note(r):
    st = r.get("state")
    if st in (None, "", "live"):
        return None
    return {"evicted": "the file is in iCloud, not on this Mac; its indexed text is kept",
            "missing": "the original is gone; its indexed text is kept"}.get(st, "state: %s" % _one_line(st, 40))


def format_results(resp, mode):
    """The search tool's text: a head line, then per result its rank and title, id, source and date, path, state
    and snippet, then the server's notes."""
    res = resp.get("results") or []
    used = resp.get("mode_used") or mode
    how = "%s search" % used if used == mode else "%s search, asked as %s" % (used, mode)
    lines = ["%d result%s (%s):" % (len(res), "" if len(res) == 1 else "s", how)]
    for r in res:
        lines.append("")
        lines.append("%s. %s" % (r.get("rank") or "?", _one_line(r.get("title") or "(untitled)", 160)))
        lines.append("   id: %s" % r.get("doc_id"))
        lines.append("   source: %s · date: %s" % (r.get("source") or "?", r.get("date") or "unknown"))
        if r.get("path"):
            lines.append("   path: %s" % _one_line(r["path"], 400))
        note = _state_note(r)
        if note:
            lines.append("   note: %s" % note)
        if r.get("snippet"):
            lines.append("   snippet: %s" % _one_line(r["snippet"], SNIPPET))
    for n in resp.get("notes") or []:
        lines.append("")
        lines.append("note: %s" % _one_line(n, NOTE_WIDTH))
    if res:
        lines.append("")
        lines.append("Read one in full with read and its id.")
    return "\n".join(lines)


def _given_sources(value):
    """The source words a model sent: a list of strings (one string is taken as a list of one; commas split)."""
    if value is None:
        return []
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, list) or not all(isinstance(s, str) for s in value):
        raise ToolError("bad-input", "sources must be a list of source names.")
    words = [w.strip().lower() for s in value for w in s.split(",") if w.strip()]
    if any(len(w) > 64 for w in words):
        raise ToolError("bad-input", "sources must be a list of source names.")
    return words


def tool_search(srv, args, deadline):
    """(text, items, mode). The arguments are checked here, the sources by the server."""
    q = args.get("query")
    if not isinstance(q, str):
        raise ToolError("bad-input", "query must be text, 1 to %d characters." % MAX_QUERY)
    q = C.nfc(q).strip()
    if not 1 <= len(q) <= MAX_QUERY:
        raise ToolError("bad-input", "query must be text, 1 to %d characters." % MAX_QUERY)
    mode = args.get("mode")
    mode = "fast" if mode is None else (mode.strip().lower() if isinstance(mode, str) else mode)
    if mode not in MODES:
        raise ToolError("bad-input", "mode must be fast, full or exact.")
    limit = _whole(args.get("limit"), "limit", LIMIT_MIN, LIMIT_MAX, LIMIT_DEFAULT)
    words = _given_sources(args.get("sources"))
    from hayfind import cmd_search as CS
    from hayfind import registry as R
    try:
        srcs = CS.parse_sources(words, known=lambda: words)      # an unknown word goes to the server, which checks it
    except (R.RegistryError, ValueError):
        raise ToolError("server", "hayfind's readers can't be loaded on this Mac right now; `hayfind doctor` in "
                                  "Terminal says why.")
    log = srv.log and CS.owner_initiator() is not None
    fields = {"query": q, "mode": mode, "scope": dataclasses.asdict(C.Scope(sources=srcs)), "k": limit,
              "asker": srv.asker, "initiator": CS.default_initiator(srv.asker), "session_id": None, "log": log}
    if mode != "exact":
        fields["fallback_exact"] = True
    resp = ask("search", deadline, **fields)
    if not resp.get("ok"):
        err = _refused(resp, "search")
        if err.kind == "bad-request" and words:
            names = source_names()
            if names:
                err.text += " This Mac's sources: %s." % ", ".join(names)
        raise err
    res = resp.get("results") or []
    if not res:
        raise ToolError("none", "No results for that search. Try other words, or mode exact for a name, a number "
                                "or a phrase.")
    return format_results(resp, mode), len(res), mode


def _doc_head(d):
    lines = [_one_line(d.get("title") or "(untitled)", 300), "id: %s" % d.get("doc_id")]
    lines.append("source: %s · date: %s" % (d.get("source") or "?", d.get("date") or "unknown"))
    if d.get("path"):
        lines.append("path: %s" % _one_line(d["path"], 400))
    note = _state_note(d)
    if note:
        lines.append("note: %s" % note)
    extra = d.get("extra") if isinstance(d.get("extra"), dict) else {}
    for k, v in extra.items():
        if isinstance(v, (str, int, float)) and not isinstance(v, bool) and "%s" % v != "":
            lines.append("%s: %s" % (_one_line(k, 40), _one_line(v, 200)))
    if d.get("flags"):
        lines.append("flags: %s" % ", ".join(_one_line(f, 40) for f in d["flags"]))
    return lines


def format_document(d, start):
    """(text, parts given) for document `d` (a show answer's doc) from part `start` on: whole parts while they fit
    READ_BUDGET characters (always at least one, cut short at READ_BUDGET), then the line saying how to read on."""
    chunks = sorted(d.get("chunks") or [], key=lambda c: (c.get("seq") is None, c.get("seq") or 0))
    total = len(chunks)
    if total and start >= total:
        raise ToolError("bad-input", "This document has %d part%s, so from_chunk %d is past its end (the last is %d)."
                                     % (total, "" if total == 1 else "s", start, total - 1))
    body, used = [], 0
    for c in chunks[start:]:
        text = c.get("text") or ""
        if body and used + len(text) > READ_BUDGET:
            break
        if len(text) > READ_BUDGET:
            text = text[:READ_BUDGET] + " …[part cut short]"
        body.append(text)
        used += len(text)
    head = _doc_head(d)
    if total > 1:
        end = start + len(body)
        head.append("part%s %s of %d, numbered from 0 as from_chunk is"
                    % ("" if len(body) == 1 else "s", "%d" % start if len(body) == 1 else "%d to %d" % (start, end - 1),
                       total))
    out = "\n".join(head) + "\n\n" + ("\n\n".join(body) if body else "(no text)")
    left = total - start - len(body)
    if left > 0:
        out += ("\n\n[%d more part%s: call read again with from_chunk=%d]"
                % (left, "" if left == 1 else "s", start + len(body)))
    return out, len(body)


def tool_read(srv, args, deadline):
    """(text, parts, "-")."""
    doc = clean_id(args.get("id"))
    if (not isinstance(doc, str) or not doc or len(doc) > MAX_ID
            or any(ord(ch) < 32 or ord(ch) == 127 for ch in doc)):
        raise ToolError("bad-input", "id must be an id exactly as search gave it.")
    start = _whole(args.get("from_chunk"), "from_chunk", 0, 10 ** 6, 0)
    resp = ask("show", deadline, doc_id=doc, chunk=None)
    if not resp.get("ok"):
        raise _refused(resp, "read")
    d = resp.get("doc")
    if not isinstance(d, dict):
        raise ToolError("none", "No document has that id. Search again and give an id exactly as search gave it.")
    text, n = format_document(d, start)
    return text, n, "-"


HANDLERS = {"search": tool_search, "read": tool_read}

# ------------------------------------------------------------------ the protocol


class Server(object):
    """The MCP server: handle(msg) answers one JSON-RPC message (None for a notification), serve(inp, out) reads
    messages from `inp` until it ends and writes the answers to `out`, one per line."""

    def __init__(self, asker=DEFAULT_ASKER, log=True, err=None):
        self.asker = asker
        self.log = log
        self.err = err                     # where the call log goes (sys.stderr when None)
        self.out = None
        self.protocol = None               # the version agreed at initialize
        self.write_lock = threading.Lock()
        self.current = None                # the id of the call running now
        self.cancelled = set()
        self.closed = False

    # --- writing

    def write(self, obj):
        # "replace": a lone surrogate in a document's text must not end the session (UnicodeEncodeError)
        data = json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8", "replace") + b"\n"
        with self.write_lock:
            if self.closed or self.out is None:
                return
            try:
                self.out.write(data)
                self.out.flush()
            except (OSError, ValueError):            # the app closed our stdout: stop quietly
                self.closed = True

    def log_call(self, tool, mode, ok, items, ms, why=None):
        line = "hayfind mcp: tool=%s mode=%s ok=%d items=%d ms=%d%s\n" % (tool, mode, 1 if ok else 0, items, ms,
                                                                          " why=%s" % why if why else "")
        try:
            (self.err or sys.stderr).write(line)
            (self.err or sys.stderr).flush()
        except (OSError, ValueError):
            pass

    # --- one message

    def handle(self, msg):
        """One JSON-RPC message -> its answer (a dict), or None for a notification."""
        if not isinstance(msg, dict):
            return _error(None, INVALID_REQUEST, "Invalid Request")
        mid = msg.get("id")
        if msg.get("jsonrpc") != "2.0" or not isinstance(msg.get("method"), str):
            return _error(mid if _good_id(mid) else None, INVALID_REQUEST, "Invalid Request")
        method, params = msg["method"], msg.get("params")
        if "id" not in msg:                                # a notification: nothing to answer
            if (method == "notifications/cancelled" and isinstance(params, dict) and self.current is not None
                    and _key(params.get("requestId")) == self.current):
                self.cancelled.add(self.current)            # only the call running now can be cancelled
            return None
        if not _good_id(mid):
            return _error(None, INVALID_REQUEST, "Invalid Request")
        if params is not None and not isinstance(params, dict):
            return _error(mid, INVALID_PARAMS, "Invalid params")
        params = params or {}
        if method == "initialize":
            return _result(mid, self.initialize(params))
        if method == "ping":
            return _result(mid, {})
        if method == "tools/list":
            return _result(mid, {"tools": tool_list()})
        if method == "tools/call":
            return self.tools_call(mid, params)
        if method in EMPTY_LISTS:
            return _result(mid, {EMPTY_LISTS[method]: []})
        return _error(mid, METHOD_NOT_FOUND, "Method not found")

    def initialize(self, params):
        want = params.get("protocolVersion")
        self.protocol = want if want in PROTOCOL_VERSIONS else PROTOCOL_VERSIONS[0]
        from hayfind import __version__
        info = {"name": SERVER_NAME, "version": __version__}
        if self.protocol >= "2025-06-18":
            info["title"] = "hayfind"
        out = {"protocolVersion": self.protocol, "capabilities": {"tools": {"listChanged": False}},
               "serverInfo": info}
        if self.protocol >= "2025-03-26":
            out["instructions"] = INSTRUCTIONS
        return out

    def tools_call(self, mid, params):
        name = params.get("name")
        if not isinstance(name, str) or name not in HANDLERS:
            return _error(mid, INVALID_PARAMS, "Unknown tool: hayfind mcp has only search and read")
        args = params.get("arguments")
        args = args if isinstance(args, dict) else {}
        meta = params.get("_meta")
        token = meta.get("progressToken") if isinstance(meta, dict) else None
        if not isinstance(token, (str, int)) or isinstance(token, bool):
            token = None
        self.current = _key(mid)
        try:
            result, fields = self.run_tool(name, args, token)
        finally:
            self.current = None
        self.log_call(**fields)
        if _key(mid) in self.cancelled:                   # the client gave up on it: no answer (MCP cancellation)
            self.cancelled.discard(_key(mid))
            return None
        return _result(mid, result)

    def run_tool(self, name, args, token):
        """(result, call-log fields). The tool runs in a thread of its own, so this one can send progress while
        it waits, and leave a call that runs past its budget."""
        t0 = time.monotonic()
        deadline = t0 + BUDGET_S
        box = {}

        def work():
            try:
                box["out"] = HANDLERS[name](self, args, deadline)
            except ToolError as e:
                box["err"] = e
            except BaseException as e:                   # noqa: BLE001  (the class only, never its message)
                box["err"] = ToolError("internal", "hayfind mcp failed on that call (%s). Ask again."
                                                   % type(e).__name__)

        th = threading.Thread(target=work, name="hayfind-mcp-call")
        th.daemon = True
        th.start()
        sent, got = 0, box
        while True:
            th.join(max(0.0, min(PROGRESS_EVERY_S, deadline + GRACE_S - time.monotonic())))
            if not th.is_alive():
                break
            if time.monotonic() >= deadline + GRACE_S:      # left to end on its own; its answer goes nowhere
                got = {"err": ToolError("budget", BUSY_TEXT)}
                break
            if token is not None and _key(self.current) not in self.cancelled:
                sent += 1
                note = {"progressToken": token, "progress": sent}
                if self.protocol is not None and self.protocol >= "2025-03-26":
                    note["message"] = "still searching" if name == "search" else "still reading"
                self.write({"jsonrpc": "2.0", "method": "notifications/progress", "params": note})
        ms = int((time.monotonic() - t0) * 1000)
        mode = _logged_mode(name, args)
        if "out" in got:
            text, items, mode = got["out"]
            return ({"content": [{"type": "text", "text": text}], "isError": False},
                    {"tool": name, "mode": mode, "ok": True, "items": items, "ms": ms})
        err = got.get("err") or ToolError("internal", "hayfind mcp failed on that call. Ask again.")
        return ({"content": [{"type": "text", "text": err.text}], "isError": True},
                {"tool": name, "mode": mode, "ok": False, "items": 0, "ms": ms, "why": err.kind})

    # --- the loop

    def serve(self, inp, out):
        """Read messages from `inp` (binary, one per line) until it ends; answer each on `out`. A reader thread
        takes the lines in, so a ping or a cancellation is seen while a call runs; the calls themselves run one at
        a time, in order."""
        self.out = out
        todo = queue.Queue()
        end = object()

        def reader():
            try:
                for raw in iter(inp.readline, b""):
                    line = raw.strip()
                    if not line:
                        continue
                    try:
                        msg = json.loads(line.decode("utf-8"))
                    except (ValueError, UnicodeDecodeError):
                        self.write(_error(None, PARSE_ERROR, "Parse error"))
                        continue
                    if isinstance(msg, dict) and msg.get("method") in ("ping", "notifications/cancelled"):
                        resp = self.safe_handle(msg)
                        if resp is not None:
                            self.write(resp)
                        continue
                    todo.put(msg)
            except (OSError, ValueError):
                pass
            finally:
                todo.put(end)

        th = threading.Thread(target=reader, name="hayfind-mcp-reader")
        th.daemon = True
        th.start()
        while not self.closed:
            msg = todo.get()
            if msg is end:
                break
            if isinstance(msg, list):                    # a batch (protocol 2025-03-26): one array back
                if not msg:
                    self.write(_error(None, INVALID_REQUEST, "Invalid Request"))
                    continue
                answers = [a for a in (self.safe_handle(m) for m in msg) if a is not None]
                if answers:
                    self.write(answers)
                continue
            resp = self.safe_handle(msg)
            if resp is not None:
                self.write(resp)
        return EXIT_OK

    def safe_handle(self, msg):
        """handle(msg), with a failure inside it answered as an internal error (its class only) instead of
        ending the loop."""
        try:
            return self.handle(msg)
        except Exception as e:                           # noqa: BLE001
            mid = msg.get("id") if isinstance(msg, dict) else None
            if isinstance(msg, dict) and "id" not in msg:
                return None
            return _error(mid if _good_id(mid) else None, INTERNAL_ERROR, "Internal error (%s)" % type(e).__name__)


def _logged_mode(name, args):
    """The mode a call log line names: one of MODES for a search (fast when none was sent), "-" for anything
    else, and "-" for a mode no tool knows, since what a model sent is never logged."""
    if name != "search":
        return "-"
    m = args.get("mode")
    if m is None:
        return "fast"
    m = m.strip().lower() if isinstance(m, str) else None
    return m if m in MODES else "-"


def _good_id(mid):
    return isinstance(mid, str) or (isinstance(mid, int) and not isinstance(mid, bool))


def _key(mid):
    """A request id as a set key: 1 and "1" are different ids."""
    return (type(mid).__name__, mid) if _good_id(mid) else None


def _result(mid, result):
    return {"jsonrpc": "2.0", "id": mid, "result": result}


def _error(mid, code, message):
    return {"jsonrpc": "2.0", "id": mid, "error": {"code": code, "message": message}}

# ------------------------------------------------------------------ connect


class ConnectError(Exception):
    """The settings can't be written: said in one line, exit 2."""


SYSTEM_PYTHON = "/usr/bin/python3"
DEVELOPER_PYTHONS = ("/Applications/Xcode", "/Library/Developer/CommandLineTools/")


def interpreter():
    """This interpreter as an app should start it: /usr/bin/python3 when this is the system Python, whose
    sys.executable is the developer tools' own copy (it moves when they update), else sys.executable."""
    exe = os.path.abspath(sys.executable)
    if any(exe.startswith(d) for d in DEVELOPER_PYTHONS) and os.path.isfile(SYSTEM_PYTHON):
        return SYSTEM_PYTHON
    return exe


def command_line(argv0=None):
    """(command, args before `mcp`) that start this hayfind from an app: the full path of the `hayfind` command
    that ran this (sys.argv[0], made absolute, links left as they are); a script that isn't executable (the
    deployed copy, run with an explicit interpreter) is given to this interpreter (interpreter()). Without either,
    the `hayfind` found on PATH."""
    argv0 = sys.argv[0] if argv0 is None and sys.argv else argv0
    if argv0:
        p = os.path.abspath(os.path.expanduser(argv0))
        if os.path.isfile(p):
            if os.access(p, os.X_OK):
                return p, []
            if sys.executable:
                return interpreter(), [p]
    found = shutil.which("hayfind")
    if found:
        return os.path.abspath(found), []
    raise ConnectError("can't tell the full path of the hayfind command: run this as `hayfind mcp connect …` "
                       "from the hayfind you installed")


def _q(s):
    """A JSON string, which is also a YAML double-quoted scalar."""
    return json.dumps(s, ensure_ascii=False)


def _flow(items):
    return "[" + ", ".join(_q(x) for x in items) + "]"


def claude_desktop_block(command, lead=()):
    """Claude Desktop's mcpServers block for this command, laid out as its configuration file shows one."""
    return "\n".join([
        "{",
        '  "mcpServers": {',
        '    "hayfind": {',
        '      "command": %s,' % _q(command),
        '      "args": %s' % _flow(list(lead) + ["mcp", "--asker", "claude-desktop"]),
        "    }",
        "  }",
        "}",
    ]) + "\n"


def osaurus_document(command, model, lead=()):
    """The document for `osaurus config plan` and `apply`: one stdio MCP server and one custom agent, both named
    hayfind, and nothing else (no top-level settings, which apply would merge into every agent's, no relay key,
    no provider). The agent runs `model`, has exactly the two tools, and has web search, knowledge, browser use,
    computer use, AppleScript, its sandbox and subagents off; orchestrator_spawnable false keeps an agent
    Osaurus creates out of the Orchestrator's allowed subagents."""
    return "\n".join([
        "version: 1",
        "mcp_servers:",
        "  - name: hayfind",
        "    transport: stdio",
        "    command: %s" % _q(command),
        "    args: %s" % _flow(list(lead) + ["mcp", "--asker", "osaurus"]),
        "    execution_host: host",
        "    enabled: true",
        "agents:",
        "  - name: hayfind",
        "    description: %s" % _q(AGENT_DESCRIPTION),
        "    model: %s" % _q(model),
        "    system_prompt: %s" % _q(AGENT_PROMPT),
        "    orchestrator_spawnable: false",
        "    capabilities:",
        "      tools_enabled: true",
        "      web_search_enabled: false",
        "      knowledge_enabled: false",
        "      browser_use_enabled: false",
        "      computer_use_enabled: false",
        "      applescript_enabled: false",
        "    tools:",
        "      mode: manual",
        "      enabled: [%s]" % ", ".join(OSAURUS_TOOLS),
        "    sandbox:",
        "      enabled: false",
        "    subagents:",
        "      enabled: false",
    ]) + "\n"


def _bad_text(s, most):
    return not isinstance(s, str) or not s.strip() or len(s) > most or any(ord(c) < 32 or ord(c) == 127 for c in s)


def cmd_connect(a):
    if a.mcp_app == "osaurus" and (a.model is None or _bad_text(a.model, 300)):
        return die(EXIT_USAGE, "connect osaurus needs --model ID: the model the hayfind agent runs, as Osaurus "
                               "names it (a provider's name, a slash and the model's name, or a local model's id); "
                               "it never leaves the model unset, since an agent without one takes the "
                               "Orchestrator's")
    try:
        command, lead = command_line()
    except ConnectError as e:
        return die(EXIT_USAGE, str(e))
    if a.mcp_app == "claude-desktop":
        text = claude_desktop_block(command, lead)
    else:
        text = osaurus_document(command, a.model.strip(), lead)
    sys.stdout.write(text)
    sys.stdout.flush()
    return EXIT_OK

# ------------------------------------------------------------------ the command


def cmd_mcp(a):
    if getattr(a, "mcp_cmd", None) == "connect":
        return cmd_connect(a)
    if not ASKER.match(a.asker or ""):
        return die(EXIT_USAGE, "--asker takes a name of up to 64 letters, digits and . _ @ + -")
    srv = Server(asker=a.asker, log=not a.no_log, err=sys.stderr)
    inp = sys.stdin.buffer
    out = sys.stdout.buffer
    try:
        if sys.stdin.isatty():
            sys.stderr.write("hayfind mcp: an MCP server for an app on this Mac, reading JSON-RPC messages on stdin; "
                             "the app starts it (`hayfind mcp connect` prints its settings). Control-D ends it.\n")
    except (OSError, ValueError):
        pass
    saved = sys.stdout
    sys.stdout = io.TextIOWrapper(open(os.devnull, "wb"), encoding="utf-8")   # stdout carries only the protocol
    try:
        return srv.serve(inp, out)
    except KeyboardInterrupt:
        return EXIT_OK
    finally:
        try:
            sys.stdout.close()
        finally:
            sys.stdout = saved


def register(sub):
    s = sub.add_parser("mcp", description="Serve hayfind's search to an app on this Mac over MCP (stdio): two "
                                          "read-only tools, search and read. The app starts it; it never starts "
                                          "the search server.")
    s.add_argument("--asker", default=DEFAULT_ASKER, help="the name searches are logged under (default: mcp)")
    s.add_argument("--no-log", action="store_true", help="log no search")
    apps = s.add_subparsers(dest="mcp_cmd")
    c = apps.add_parser("connect", description="Print the settings an app needs to start `hayfind mcp`, with this "
                                               "Mac's full path of the hayfind command. hayfind never edits "
                                               "another app's files.")
    which = c.add_subparsers(dest="mcp_app")
    which.required = True
    which.add_parser("claude-desktop", description="Print the mcpServers block for Claude Desktop's configuration "
                                                   "file.")
    o = which.add_parser("osaurus", description="Print a document for `osaurus config plan` and `apply`: the "
                                                "hayfind MCP server and a hayfind agent with only its two tools.")
    o.add_argument("--model", help="the model the agent runs, as Osaurus names it (required)")
    return {"mcp": cmd_mcp}
