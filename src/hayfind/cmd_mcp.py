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
  read    `id`, `from_chunk` and `offset`: one document's text, about READ_BUDGET characters a call, ending with
          a line that says how to read on (call read again with from_chunk=K, and offset=N when a part longer
          than READ_BUDGET was cut: N is the character of that part the next call starts from)

Both ask the search server the way the command line does (client.request, docs/contracts.md 3), as the user
whose app started this process, and never start one (spawn=False): when the server job isn't loaded, a tool
answers an error that names `hayfind setup --load server`, so a model never loads under another app. No other
op is reachable: not forget, mark, history, shutdown, replay or report, and no tool writes anything. The tools'
annotations say so (readOnlyHint), but what keeps them read-only is that no other op is offered.

How it treats what a model sends: an id loses the quotes (ASCII, typographic and full-width), backticks,
markdown emphasis (asterisks or underscores), angle brackets, corner brackets, white space, invisible characters
(zero-width space, word joiner, byte order mark) and literal trailing `\\n` a model leaves around an id it copies
(clean_id), and an id that isn't found that way is asked once more with only its white space taken off; half of a
UTF-16 pair (a lone surrogate, which can't be sent to the server) becomes a space in a query and makes an id or a
source name a wrong argument. hayfind's own errors (no result or no such document, a refused request, no
vectors, a busy or restarting server, a server that isn't there) come back as tool results marked isError, in
words the model can act on, never as protocol errors.

One call at a time: calls ask the server one after another, in the order they came, and a call waits its turn
until the one before it has its answer from the server. Each call has BUDGET_S seconds from when it came, its
wait included, and ends with "busy, ask again with mode fast" when they run out. A client that sent a progress
token gets a progress notification about every PROGRESS_EVERY_S seconds, while the call waits its turn too. A
cancelled call gets no answer: one still waiting never asks the server, and one already asking is answered at
once with nothing, while its request is left to end on its own (the server can't be told to stop one) and the
next call waits for it. A call given up after its budget holds its turn the same way, so the server never has
two of this process's requests at once. At most MAX_CALLS calls wait or run at once; one more is answered busy.

The search log: searches are logged with `--asker` (default `mcp`) as their asker, and as the owner's only when
that asker is one of the profile's log.owner_askers (the server doesn't apply that list, so this front end does,
as the command line does); otherwise their initiator is `unknown`. `--no-log` logs nothing (tests use it).

What it writes besides its answers: one line per tool call on stderr (an app such as Claude Desktop keeps a
server's stderr in its own log files), holding the tool, the mode, whether it worked, how many items it gave,
the milliseconds and the kind of failure, and with a link hook installed how many results got a link and a word
for what went wrong with the links (links.PROBLEMS), never the question, an id, a link, a path or any text.
Anything else that would print to stdout while it serves goes nowhere, so stdout carries only protocol messages.

After an upgrade it switches to the new version in the same process. Each time its input is ready, and every
SWITCH_POLL_S seconds while it isn't, it checks whether the hayfind package it runs from was installed again: its
__init__.py is gone or another file now, and has stayed so for SWITCH_SETTLE_S seconds. When it was, and no message
or call is still being answered, it starts the command its app runs (command_line(), with this process's arguments)
with empty input, which must end with exit 0 within SWITCH_TEST_S seconds, and then runs that command in its own
place (os.execv): the app keeps the same process and pipes, and the new version reads the next message. The new
version takes over the protocol version agreed at initialize, says on stderr that it switched, and sends
notifications/tools/list_changed when its tools differ from the old version's. A process switches at most once in
SWITCH_GAP_S seconds. Until it switches, this one answers, with every module its tools use loaded at its start, so it
never runs two versions at once. When the new version doesn't start, it says so once on stderr and tries again
SWITCH_GAP_S seconds later.

`hayfind mcp connect claude-desktop` prints the `mcpServers` block for Claude Desktop's configuration file, and
`hayfind mcp connect osaurus --model ID` a document for `osaurus config plan` and `apply` with one stdio MCP
server and one agent, both named hayfind. Each holds the full path of the `hayfind` command that ran it (an app
started from the Dock gets neither `~` nor the shell's PATH). Neither reads or writes any file of the app's.

Exit codes: 0 (the server ended when its input did; a block printed) · 2 usage.
stdlib only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import copy
import dataclasses
import hashlib
import importlib
import io
import json
import os
import queue
import re
import select
import shutil
import sys
import threading
import time

from hayfind import cmd_tier
from hayfind import common as C
from hayfind import config
from hayfind import links as L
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
MAX_OFFSET = 10 ** 7                     # the furthest character into a part a read may start from
CUT_SLACK = 200                          # a long part is cut after the last white space in its last 200 characters
CUT_MARK = " …[the part goes on]"        # what ends the text of a part that was cut
MAX_CALLS = 16                           # calls that may wait or run at once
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

# The switch after an upgrade (the module doc). SWITCH_STATE is what a switching process hands the new one in its
# environment; SWITCH_TIMES is a test hook, honoured only with HAYFIND_FAKE_MODELS=1, that sets the four times as
# "poll,settle,test,gap" in seconds.
SWITCH_POLL_S = 2                        # how often a server whose input is quiet checks its package
SWITCH_SETTLE_S = 5                      # how long a new install must stay the same before it is tried
SWITCH_TEST_S = 20                       # how long the new install's start test may take
SWITCH_GAP_S = 60                        # the least time between two switches, and between two tries of an install
SWITCH_STATE = "_HAYFIND_MCP_STATE"
TOOLS_LIST_CHANGED = True                # initialize's tools.listChanged, and the notification after a switch whose
                                         # tools differ: one switch for both, should an app not take the notification
SWITCH_TIMES = "_HAYFIND_SWITCH_S"
READ_CHUNK = 65536                       # bytes the reader takes from its input at a time
# The modules a search or a read imports on its way (the handover tests' import check finds them), imported before
# serving: a process that answers then runs one version throughout, even while a new install replaces its files.
PRELOAD = ("hayfind.client", "hayfind.cmd_search", "hayfind.infolder", "hayfind.registry", "hayfind.labels",
           "hayfind.searchlog")

# JSON-RPC error codes
PARSE_ERROR, INVALID_REQUEST, METHOD_NOT_FOUND, INVALID_PARAMS, INTERNAL_ERROR = -32700, -32600, -32601, -32602, -32603
# Methods answered with an empty list: some clients ask for them whatever the server's capabilities say.
EMPTY_LISTS = {"resources/list": "resources", "resources/templates/list": "resourceTemplates",
               "prompts/list": "prompts"}

ANNOTATIONS = {"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False}
# What a result's path is and isn't, for the model: in both tools' descriptions' sense, and after the results of a
# search or in a read's head whenever a path shows without an open link.
PLAIN_PATH = "A path is not a link: give it as plain text, and never make a file:// link from it."
WHERE_LABEL = "where: "
LINK_LABEL = "open link (pass it on as a markdown link): "

# ------------------------------------------------------------------ the tools


class ToolError(Exception):
    """A call that can't give what was asked: answered as a tool result marked isError, with `text` for the
    model, and `kind` (a fixed word, never anything the model sent) for the call log."""

    def __init__(self, kind, text):
        super(ToolError, self).__init__(text)
        self.kind = kind
        self.text = text


def source_names():
    """This install's sources (sources.names(): the built-in readers and every installed plug-in reader), as the
    process's one plug-in loader gives them from its own thread (links.Plugins), or None when the readers can't be
    loaded or aren't loaded in time: by links.LOAD_WAIT_S after the load began (a broken or slow plug-in never
    stops tools/list)."""
    return L.shared().names()


def tool_list(names=None):
    """The two tools, with this install's sources in the search tool's description (`names`, else the loader's),
    or the words saying they can't be listed right now when there are none (the loader had no names in time; a
    client keeps this list until a switch says the list changed)."""
    names = source_names() if names is None else names
    listed = (", ".join(names) if names else "they can't be listed right now")
    search = {
        "name": "search",
        "title": "Search hayfind",
        "description": (
            "Search what hayfind has indexed on this Mac, by meaning or by exact words. Returns ranked results, "
            "each with an id, a title, its source, a date, a path where it has one, and a short snippet; give an "
            "id to read for the whole text. A result can also say where its document is and give an open link: "
            "pass that link on as a markdown link, exactly as given. " + PLAIN_PATH + " Mode fast (the default) "
            "answers quickest; full ranks more carefully and takes longer; exact finds the exact words, for a "
            "name, a number or a phrase. A search by meaning that can't run is answered by exact words, with a "
            "note saying so. Secrets are redacted from the text. Give folders to search only files in them. "
            "This Mac's sources: %s." % (listed,)),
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
                "folders": {"type": "array", "items": {"type": "string", "minLength": 1, "maxLength": 1024},
                            "maxItems": MAX_FOLDERS,
                            "description": "Only files in these folders or below them. Absolute paths, or paths "
                                           "starting with ~ (such as ~/Projects/plan). Notes, reminders and "
                                           "conversations are left out. Leave it out to search everywhere."},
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
            "from_chunk, and offset when the line names one, set to the numbers it gives. Its path and open link "
            "follow search's rule: pass an open link on as given, and give a path as plain text, never as a "
            "file:// link. Secrets are redacted from the text." % READ_BUDGET),
        "inputSchema": {
            "type": "object",
            "properties": {
                "id": {"type": "string", "minLength": 1,
                       "description": "The id exactly as search gave it."},
                "from_chunk": {"type": "integer", "minimum": 0, "default": 0,
                               "description": "The part to start from: 0 for the start, or the number the last "
                                              "read gave."},
                "offset": {"type": "integer", "minimum": 0, "maximum": MAX_OFFSET, "default": 0,
                           "description": "The character of that part to start from: 0, or the number the last "
                                          "read gave for a part too long for one answer."},
            },
            "required": ["id"],
            "additionalProperties": False,
        },
        "annotations": dict(ANNOTATIONS, title="Read a hayfind result"),
    }
    return [search, read]


TOOL_NAMES = ("search", "read")

_STRAY_TAIL = re.compile(r"(?:\s|\\[ntr])+\Z")
# Quotes a model may leave at either end of an id it copies: backticks, the ASCII quotes, the typographic ones
# (single and double curly quotes, low-9 quotes, guillemets) and the full-width ones, named by code point.
_QUOTES = "`\"'" + "".join(chr(c) for c in (0x2018, 0x2019, 0x201A, 0x201B, 0x201C, 0x201D, 0x201E, 0x201F,
                                              0xAB, 0xBB, 0x2039, 0x203A, 0xFF02, 0xFF07))
# Characters that show as nothing, taken off either end with the white space: the zero-width space, the word
# joiner and the byte order mark.
_INVISIBLE = "".join(chr(c) for c in (0x200B, 0x2060, 0xFEFF))
# Markup around a whole id (markdown emphasis with asterisks or underscores, angle brackets, corner brackets):
# taken off only as a pair, since an id starts with its source's name and never with one of these.
_WRAPPERS = (("**", "**"), ("__", "__"), ("*", "*"), ("_", "_"), ("<", ">"), (chr(0x300C), chr(0x300D)),
             (chr(0x300E), chr(0x300F)))
_SURROGATE = re.compile("[%s-%s]" % (chr(0xD800), chr(0xDFFF)))


def _unwrap(s):
    for a, b in _WRAPPERS:
        if len(s) > len(a) + len(b) and s.startswith(a) and s.endswith(b):
            return s[len(a):-len(b)]
    return s


def clean_id(value):
    """An id as a model copied it, without what models add around one: white space and invisible characters,
    quotes (ASCII, typographic and full-width) and backticks at either end, markdown emphasis, angle brackets or
    corner brackets around it, and a literal backslash-n (or -t, -r) at the end. Anything that isn't a string is
    left as it is."""
    if not isinstance(value, str):
        return value
    s = value
    for _ in range(12):
        t = _unwrap(_STRAY_TAIL.sub("", s.strip().strip(_INVISIBLE).strip()).strip(_QUOTES + _INVISIBLE).strip())
        if t == s:
            break
        s = t
    return s


def _as_sent(value):
    """The id with only white space and a literal trailing backslash-n taken off: asked when the clean id finds
    nothing, for an id that really ends in a quote."""
    return _STRAY_TAIL.sub("", value.strip()) if isinstance(value, str) else value


def _good_doc_id(s):
    return (isinstance(s, str) and 0 < len(s) <= MAX_ID and not _SURROGATE.search(s)
            and not any(ord(ch) < 32 or ord(ch) == 127 for ch in s))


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


# A search by meaning the server answered in exact mode because there are no vectors yet (before the first embed);
# when those exact words find nothing, the tool names the next step, as `hayfind search` does (cmd_search
# first_embed_next): the index job only under schedule.policy "idle".
NO_VECTORS_NOTE = re.compile(r"(no-vectors|no vectors for \S+ yet); answered in exact mode")
NO_VECTORS_NONE = ("hayfind has no vectors yet, so it searched by exact words, and nothing matched. Its first "
                   "vectors are built by `hayfind embed run --full`, run in Terminal with the Mac on power%s. "
                   "Until then, ask with other exact words: a name, a number or a phrase.")
NO_VECTORS_JOB = (", or, once `hayfind setup --load all` has loaded the jobs, by its index job while the Mac is "
                  "idle and on power")


MAX_FOLDERS = 8
MAX_FOLDER = 1024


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
    if why == "refused":
        return ToolError("refused", "hayfind won't search that folder: %s." % (detail.rstrip(".") or "refused"))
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


def _link_lines(link, path, indent):
    """The lines a result's OpenLink (links.check's) adds after its path: where, unless it is the path, and the
    open link."""
    if link is None:
        return []
    out = []
    if link.where and link.where != path:
        out.append(indent + WHERE_LABEL + link.where)
    if link.url:
        out.append(indent + LINK_LABEL + link.url)
    return out


def _plain(d, link):
    """Whether the result shows a path without an open link, so the model needs PLAIN_PATH."""
    return bool(d.get("path")) and not (link is not None and link.url)


def format_results(resp, mode, links=None):
    """The search tool's text: a head line, then per result its rank and title, id, source and date, path, where
    and open link (`links`: {result index: OpenLink}), state and snippet, then the server's notes, and PLAIN_PATH
    when a result shows a path without an open link."""
    res = resp.get("results") or []
    used = resp.get("mode_used") or mode
    how = "%s search" % used if used == mode else "%s search, asked as %s" % (used, mode)
    lines = ["%d result%s (%s):" % (len(res), "" if len(res) == 1 else "s", how)]
    plain = False
    for i, r in enumerate(res):
        lines.append("")
        lines.append("%s. %s" % (r.get("rank") or "?", _one_line(r.get("title") or "(untitled)", 160)))
        lines.append("   id: %s" % r.get("doc_id"))
        lines.append("   source: %s · date: %s" % (r.get("source") or "?", r.get("date") or "unknown"))
        if r.get("path"):
            lines.append("   path: %s" % _one_line(r["path"], 400))
        link = (links or {}).get(i)
        lines.extend(_link_lines(link, r.get("path"), "   "))
        plain = plain or _plain(r, link)
        note = _state_note(r)
        if note:
            lines.append("   note: %s" % note)
        if r.get("snippet"):
            lines.append("   snippet: %s" % _one_line(r["snippet"], SNIPPET))
    for n in resp.get("notes") or []:
        lines.append("")
        lines.append("note: %s" % _one_line(n, NOTE_WIDTH))
    if res:
        if plain:
            lines.append("")
            lines.append(PLAIN_PATH)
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
    if any(len(w) > 64 or _SURROGATE.search(w) for w in words):
        raise ToolError("bad-input", "sources must be a list of source names.")
    return words


def _given_folders(value):
    """The folders a model sent, as the absolute, normalised paths the server wants: a list of strings (one
    string is a list of one). A leading ~ is expanded here, since this process runs as the user."""
    if value is None:
        return []
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, list) or not all(isinstance(s, str) for s in value):
        raise ToolError("bad-input", "folders must be a list of absolute folder paths.")
    if len(value) > MAX_FOLDERS:                         # counted as sent, before any is read
        raise ToolError("bad-input", "folders takes at most %d folders." % MAX_FOLDERS)
    too_long = ToolError("bad-input", "folders must be a list of absolute folder paths, each 1 to %d characters."
                         % MAX_FOLDER)
    out = []
    for raw in value:
        f = raw.strip("\r\n\t")                       # a model's stray line breaks; a space is part of a name
        if not f or len(f) > MAX_FOLDER or _SURROGATE.search(f):
            raise too_long
        if f == "~" or f.startswith("~/"):
            f = os.path.expanduser(f)
        if not f.startswith("/"):
            raise ToolError("bad-input", "folders must be absolute paths or start with ~, such as "
                                         "~/Documents/project.")
        f = os.path.normpath(C.nfc(f))
        if f.startswith("//"):
            f = "/" + f.lstrip("/")
        if len(f) > 1:
            f = f.rstrip("/")
        if len(f) > MAX_FOLDER or _SURROGATE.search(f):  # ~ expanded from HOME: checked again as it is sent
            raise too_long
        if f not in out:
            out.append(f)
    return out


# The end of a refusal that already names the sources the server knows ("unknown source 'x' (file, note)"), as
# the answer shows it: a list cut short to fit isn't one.
_NAMES_GIVEN = re.compile(r"\([^()]+\)\s*\Z")


def _keep_links(call, found, problem):
    """The two call-log fields of the links an answer got, kept on its call for run_tool (calls are one at a
    time)."""
    if call is not None:
        call.link_log = (found, problem)


def tool_search(srv, args, deadline, call=None):
    """(text, items, mode). The arguments are checked here, the sources by the server. The source words resolve
    through the plug-in loader (links.Plugins): when it has no answer in time, they go to the server as given, which
    checks them. The results' links come from links.for_answer, within its own budget."""
    q = args.get("query")
    if not isinstance(q, str):
        raise ToolError("bad-input", "query must be text, 1 to %d characters." % MAX_QUERY)
    q = C.nfc(_SURROGATE.sub(" ", q)).strip()     # half of a UTF-16 pair can't be sent: a space in its place
    if not 1 <= len(q) <= MAX_QUERY:
        raise ToolError("bad-input", "query must be text, 1 to %d characters." % MAX_QUERY)
    mode = args.get("mode")
    mode = "fast" if mode is None else (mode.strip().lower() if isinstance(mode, str) else mode)
    if mode not in MODES:
        raise ToolError("bad-input", "mode must be fast, full or exact.")
    limit = _whole(args.get("limit"), "limit", LIMIT_MIN, LIMIT_MAX, LIMIT_DEFAULT)
    folders = _given_folders(args.get("folders"))
    words = _given_sources(args.get("sources"))
    from hayfind import cmd_search as CS
    from hayfind import registry as R
    try:
        srcs = L.shared().sources(words, deadline)       # an unknown word goes to the server, which checks it
    except (R.RegistryError, ValueError):
        raise ToolError("server", "hayfind's readers can't be loaded on this Mac right now; `hayfind doctor` in "
                                  "Terminal says why.")
    if srcs is None:                                     # the readers aren't loaded in time: the words as given
        srcs = list(dict.fromkeys(words))
    log = srv.log and CS.owner_initiator() is not None
    fields = {"query": q, "mode": mode, "scope": dataclasses.asdict(C.Scope(sources=srcs, paths=folders)), "k": limit,
              "asker": srv.asker, "initiator": CS.default_initiator(srv.asker), "session_id": None, "log": log}
    if mode != "exact":
        fields["fallback_exact"] = True
    resp = ask("search", deadline, **fields)
    if not resp.get("ok"):
        err = _refused(resp, "search")
        shown = _one_line(resp.get("detail") or "", NOTE_WIDTH)
        if err.kind == "bad-request" and words and not _NAMES_GIVEN.search(shown):
            names = source_names()
            if names is None:
                err.text += " This Mac's sources can't be listed right now."
            elif names:
                err.text += " This Mac's sources: %s." % ", ".join(names)
        raise err
    if folders and resp.get("paths") != folders:
        raise ToolError("server", "hayfind's search server is on older code that ignores folders. Run `hayfind "
                                  "deploy` in Terminal, then ask again.")
    res = resp.get("results") or []
    if not res:
        from hayfind import infolder                      # a root that wasn't searched is said with "nothing" too
        missing = "".join("\nnote: %s" % _one_line(n, NOTE_WIDTH) for n in resp.get("notes") or []
                          if str(n).startswith(infolder.ROOT_NOTE.split("%s")[0]))
        if mode != "exact" and any(NO_VECTORS_NOTE.fullmatch(str(n)) for n in resp.get("notes") or []):
            job = NO_VECTORS_JOB if C.SETTINGS.get("schedule.policy", "idle") == "idle" else ""
            raise ToolError("no-vectors", NO_VECTORS_NONE % job + missing)
        raise ToolError("none", "No results for that search. Try other words, or mode exact for a name, a number "
                                "or a phrase." + missing)
    found, n, problem = L.for_answer(res, deadline)
    _keep_links(call, n, problem)
    return format_results(resp, mode, found), len(res), mode


def _doc_head(d, link=None):
    lines = [_one_line(d.get("title") or "(untitled)", 300), "id: %s" % d.get("doc_id")]
    lines.append("source: %s · date: %s" % (d.get("source") or "?", d.get("date") or "unknown"))
    if d.get("path"):
        lines.append("path: %s" % _one_line(d["path"], 400))
    lines.extend(_link_lines(link, d.get("path"), ""))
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


def _cut(text, most):
    """Where to cut a text longer than `most` characters: after the last white space in its last CUT_SLACK
    characters, else at `most`."""
    lo = max(0, most - CUT_SLACK)
    last = None
    for last in re.finditer(r"\s", text[lo:most]):
        pass
    return lo + last.end() if last is not None else most


def _plural(n, word):
    return "%d %s%s" % (n, word, "" if n == 1 else "s")


def format_document(d, start, offset=0, link=None):
    """(text, parts given) for document `d` (a show answer's doc) from character `offset` of part `start` on:
    whole parts while they fit READ_BUDGET characters, then the line saying how to read on. A part longer than
    READ_BUDGET on its own is cut (_cut), and the line names the from_chunk and offset its next character has, so
    every character of every part can be read. The head shows the document's where and open link (`link`, an
    OpenLink) after its path, and ends with PLAIN_PATH when the path shows without an open link."""
    chunks = sorted(d.get("chunks") or [], key=lambda c: (c.get("seq") is None, c.get("seq") or 0))
    total = len(chunks)
    if total and start >= total:
        raise ToolError("bad-input", "This document has %s, so from_chunk %d is past its end (the last is %d)."
                                     % (_plural(total, "part"), start, total - 1))
    if offset:
        first = (chunks[start].get("text") or "") if total else ""
        if offset >= len(first):
            if not total:
                raise ToolError("bad-input", "This document has no text, so offset %d is past its end." % offset)
            raise ToolError("bad-input", "part %d has %s, so offset %d is past its end."
                                         % (start, _plural(len(first), "character"), offset))
    body, used, resume = [], 0, None          # resume: (part, offset) where a part that was cut goes on
    for i in range(start, total):
        skip = offset if i == start else 0
        text = (chunks[i].get("text") or "")[skip:]
        if body and used + len(text) > READ_BUDGET:
            break
        if len(text) > READ_BUDGET:                       # only ever the first part of this answer
            cut = _cut(text, READ_BUDGET)
            body.append(text[:cut] + CUT_MARK)
            resume = (i, skip + cut)
            break
        body.append(text)
        used += len(text)
    head = _doc_head(d, link)
    if total > 1 or offset or resume:
        end = start + len(body)
        which = "part %d" % start if len(body) == 1 else "parts %d to %d" % (start, end - 1)
        line = "%s of %d" % (which, total)
        if offset:
            line += ", from its character %d" % offset if len(body) == 1 else \
                ", part %d from its character %d" % (start, offset)
        if total > 1:
            line += ", numbered from 0 as from_chunk is"
        head.append(line)
    if _plain(d, link):
        head.append(PLAIN_PATH)
    out = "\n".join(head) + "\n\n" + ("\n\n".join(body) if body else "(no text)")
    if resume:
        i, at = resume
        after = total - i - 1
        more = ", and %s follow%s" % (_plural(after, "more part"), "s" if after == 1 else "") if after else ""
        out += "\n\n[part %d goes on%s: call read again with from_chunk=%d and offset=%d]" % (i, more, i, at)
    else:
        left = total - start - len(body)
        if left > 0:
            out += "\n\n[%s: call read again with from_chunk=%d]" % (_plural(left, "more part"), start + len(body))
    return out, len(body)


def tool_read(srv, args, deadline, call=None):
    """(text, parts, "-"). The id as clean_id leaves it is asked first, and when no document has it and the id
    was sent with more around it than white space, the id as sent (_as_sent) once more. The document's link comes
    from links.for_answer once its from_chunk and offset are known to fit."""
    raw = args.get("id")
    doc = clean_id(raw)
    if not _good_doc_id(doc):
        raise ToolError("bad-input", "id must be an id exactly as search gave it.")
    start = _whole(args.get("from_chunk"), "from_chunk", 0, 10 ** 6, 0)
    offset = _whole(args.get("offset"), "offset", 0, MAX_OFFSET, 0)
    tries = [doc]
    if _as_sent(raw) != doc and _good_doc_id(_as_sent(raw)):
        tries.append(_as_sent(raw))
    from hayfind import cmd_search as CS
    log = srv.log and CS.owner_initiator() is not None
    d = None
    for doc_id in tries:
        resp = ask("show", deadline, doc_id=doc_id, chunk=None, asker=srv.asker, session_id=None, log=log)
        if not resp.get("ok"):
            raise _refused(resp, "read")
        d = resp.get("doc")
        if isinstance(d, dict):
            break
    if not isinstance(d, dict):
        raise ToolError("none", "No document has that id. Search again and give an id exactly as search gave it.")
    format_document(d, start, offset)                    # a from_chunk or offset past the end is refused first
    found, links, problem = L.for_answer([d], deadline)
    _keep_links(call, links, problem)
    text, n = format_document(d, start, offset, found.get(0))
    return text, n, "-"


HANDLERS = {"search": tool_search, "read": tool_read}
FULL_TEXT = ("hayfind is busy: %d calls from this app are waiting already. Ask again once they are answered."
             % MAX_CALLS)

# ------------------------------------------------------------------ the protocol


def _progress_token(params):
    """The progress token a tools/call's _meta carries (a string or a whole number), else None."""
    meta = params.get("_meta") if isinstance(params, dict) else None
    token = meta.get("progressToken") if isinstance(meta, dict) else None
    if not isinstance(token, (str, int)) or isinstance(token, bool):
        return None
    return token


class _Call(object):
    """One tools/call from when it came until it is answered or dropped: its id's key, its progress token, its
    place in the order (`ticket`), when it came and its deadline (BUDGET_S later). `cancel` is set by a
    cancellation; `wake` whenever the thread waiting on the call should look again; `started` once its turn came
    and it may ask the server; `worker_done` once its worker came back and `answered` once its answer is out (or
    dropped): a call that took the slot frees it only when both are."""

    def __init__(self, key, token, ticket):
        self.key = key
        self.token = token
        self.ticket = ticket
        self.came = time.monotonic()
        self.deadline = self.came + BUDGET_S
        self.cancel = threading.Event()
        self.wake = threading.Event()
        self.started = False
        self.worker_done = False
        self.answered = False


class Server(object):
    """The MCP server: handle(msg) answers one JSON-RPC message (None for a notification), serve(inp, out) reads
    messages from `inp` until it ends and writes the answers to `out`, one per line.

    The call slot: `turn` guards the pending calls (`calls`, by id), the order (`tickets` hands out places,
    `serving` is the first place whose turn hasn't come, `gave_up` the places left before their turn) and
    `holder`, the call that has the slot. A call's worker asks the server only once its place's turn has come and
    the slot is free, and the slot is free again only when the worker's request has come back and the call's
    answer is out, whether the call was still waiting for it or not: so this process never has two requests at
    the server, and the answers of the calls that ran come out in the order the calls came."""

    def __init__(self, asker=DEFAULT_ASKER, log=True, err=None):
        self.asker = asker
        self.log = log
        self.err = err                     # where the call log goes (sys.stderr when None)
        self.out = None
        self.protocol = None               # the version agreed at initialize
        self.write_lock = threading.Lock()
        self.log_lock = threading.Lock()
        self.turn = threading.Condition()
        self.calls = {}
        self.tickets = 0
        self.serving = 0
        self.gave_up = set()
        self.holder = None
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

    def log_call(self, tool, mode, ok, items, ms, why=None, links=None, link_problem=None):
        """One line on stderr: the tool, the mode, ok, the items, the milliseconds, the kind of failure, and with a
        link hook installed the results that got a link or a place (links), and the word for what went wrong with
        the links (links.PROBLEMS), never a url, a place, a path, an id or any text."""
        line = "hayfind mcp: tool=%s mode=%s ok=%d items=%d ms=%d%s%s%s\n" % (
            tool, mode, 1 if ok else 0, items, ms, " why=%s" % why if why else "",
            " links=%d" % links if links is not None else "", " link_problem=%s" % link_problem if link_problem else "")
        with self.log_lock:
            try:
                (self.err or sys.stderr).write(line)
                (self.err or sys.stderr).flush()
            except (OSError, ValueError):
                pass

    # --- the calls and their turns

    def admit(self, mid, params):
        """(call, None) for a tools/call that may wait its turn, with its place in the order; else (None, why):
        "in-use" when a pending call has its id, "full" when MAX_CALLS calls are pending already."""
        key = _key(mid)
        with self.turn:
            if key in self.calls:
                return None, "in-use"
            if len(self.calls) >= MAX_CALLS:
                return None, "full"
            call = _Call(key, _progress_token(params), self.tickets)
            self.tickets += 1
            self.calls[key] = call
            return call, None

    def unlist(self, call):
        """The call is about to be answered or dropped: it leaves the pending calls (so its id may come again),
        and its place, if its turn hasn't come, is given up so the calls after it go on. Calling it again changes
        nothing."""
        if call is None:
            return
        with self.turn:
            if self.calls.get(call.key) is call:
                del self.calls[call.key]
            if not call.started and call.ticket >= self.serving:
                self.gave_up.add(call.ticket)
            self.turn.notify_all()

    def let_go(self, call, worker=False, answered=False):
        """The call's worker came back (worker) or its answer is out (answered); the slot it holds is free once
        both are."""
        if call is None:
            return
        with self.turn:
            call.worker_done = call.worker_done or worker
            call.answered = call.answered or answered
            if self.holder is call and call.worker_done and call.answered:
                self.holder = None
                self.turn.notify_all()

    def cancel_call(self, key):
        """A cancellation (notifications/cancelled) for a pending call; one for any other id is ignored."""
        with self.turn:
            call = self.calls.get(key)
            if call is None:
                return
            call.cancel.set()
            call.wake.set()
            self.turn.notify_all()

    def take_turn(self, call):
        """Waits until the call's turn has come and the slot is free, then holds the slot: True. False when the
        call is cancelled or its deadline passes first, or its place was given up; its place is then given up, so
        the calls after it go on."""
        with self.turn:
            while True:
                while self.serving in self.gave_up:
                    self.gave_up.discard(self.serving)
                    self.serving += 1
                if call.ticket < self.serving and not call.started:
                    return False                              # its place was given up (unlist)
                left = call.deadline - time.monotonic()
                if call.cancel.is_set() or left <= 0:
                    self.gave_up.add(call.ticket)
                    self.turn.notify_all()
                    return False
                if self.serving == call.ticket and self.holder is None:
                    self.holder = call
                    self.serving += 1
                    call.started = True
                    return True
                self.turn.wait(min(left, 1.0))

    # --- one message

    def handle(self, msg, admitted=None, answer_later=False):
        """One JSON-RPC message -> its answer (a dict), or None for a notification. `admitted` is what admit()
        gave a tools/call when serve() took it in; a call handled here without it is admitted here. With
        answer_later the caller says when the call's answer is out (let_go), after writing it; otherwise the
        answer counts as out when this returns."""
        if not isinstance(msg, dict):
            return _error(None, INVALID_REQUEST, "Invalid Request")
        mid = msg.get("id")
        if msg.get("jsonrpc") != "2.0" or not isinstance(msg.get("method"), str):
            return _error(mid if _good_id(mid) else None, INVALID_REQUEST, "Invalid Request")
        method, params = msg["method"], msg.get("params")
        if "id" not in msg:                                # a notification: nothing to answer
            if method == "notifications/cancelled" and isinstance(params, dict):
                self.cancel_call(_key(params.get("requestId")))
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
            return self.tools_call(mid, params, admitted, answer_later)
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
        out = {"protocolVersion": self.protocol, "capabilities": {"tools": {"listChanged": TOOLS_LIST_CHANGED}},
               "serverInfo": info}
        if self.protocol >= "2025-03-26":
            out["instructions"] = INSTRUCTIONS
        return out

    def tools_call(self, mid, params, admitted=None, answer_later=False):
        call, why = admitted if admitted is not None else self.admit(mid, params)
        try:
            if why == "in-use":
                return _error(mid, INVALID_REQUEST, "Invalid Request")
            name = params.get("name")
            if not isinstance(name, str) or name not in HANDLERS:
                return _error(mid, INVALID_PARAMS, "Unknown tool: hayfind mcp has only search and read")
            args = params.get("arguments")
            args = args if isinstance(args, dict) else {}
            if why == "full":
                self.log_call(tool=name, mode=_logged_mode(name, args), ok=False, items=0, ms=0, why="busy")
                return _result(mid, {"content": [{"type": "text", "text": FULL_TEXT}], "isError": True})
            result, fields = self.run_tool(name, args, call)
            self.log_call(**fields)
            if call.cancel.is_set():                      # the client gave up on it: no answer (MCP cancellation)
                return None
            return _result(mid, result)
        finally:
            self.unlist(call)
            if not answer_later:
                self.let_go(call, answered=True)

    def run_tool(self, name, args, call):
        """(result, call-log fields). The tool runs in a worker thread of its own, which waits for the call's
        turn (take_turn) and then asks the server; this thread sends progress meanwhile, and stops waiting when
        the call is cancelled or BUDGET_S plus GRACE_S have passed since it came. A worker it stopped waiting for
        keeps the slot until its request comes back (let_go)."""
        box = {}
        done = threading.Event()

        def work():
            try:
                if not self.take_turn(call):
                    raise ToolError("cancelled" if call.cancel.is_set() else "budget", BUSY_TEXT)
                try:
                    if call.cancel.is_set():
                        raise ToolError("cancelled", BUSY_TEXT)
                    box["out"] = HANDLERS[name](self, args, call.deadline, call)
                finally:
                    self.let_go(call, worker=True)
            except ToolError as e:
                box["err"] = e
            except BaseException as e:                   # noqa: BLE001  (the class only, never its message)
                box["err"] = ToolError("internal", "hayfind mcp failed on that call (%s). Ask again."
                                                   % type(e).__name__)
            finally:
                done.set()
                call.wake.set()

        th = threading.Thread(target=work, name="hayfind-mcp-call")
        th.daemon = True
        th.start()
        sent = 0
        tick = call.came + PROGRESS_EVERY_S
        while True:
            if done.is_set():
                got = box
                break
            if call.cancel.is_set():                        # answered with nothing; the worker ends on its own
                got = {"err": ToolError("cancelled", BUSY_TEXT)}
                break
            now = time.monotonic()
            if now >= call.deadline + GRACE_S:              # left to end on its own; its answer goes nowhere
                got = {"err": ToolError("budget", BUSY_TEXT)}
                break
            if call.token is not None and now >= tick:
                sent += 1
                note = {"progressToken": call.token, "progress": sent}
                if self.protocol is not None and self.protocol >= "2025-03-26":
                    note["message"] = (("still searching" if name == "search" else "still reading") if call.started
                                       else "waiting for the call before it to end")
                self.write({"jsonrpc": "2.0", "method": "notifications/progress", "params": note})
                tick = now + PROGRESS_EVERY_S
            until = call.deadline + GRACE_S
            if call.token is not None:
                until = min(until, tick)
            call.wake.wait(max(0.0, until - time.monotonic()))
            call.wake.clear()
        ms = int((time.monotonic() - call.came) * 1000)
        mode = _logged_mode(name, args)
        if "out" in got:
            text, items, mode = got["out"]
            fields = {"tool": name, "mode": mode, "ok": True, "items": items, "ms": ms}
            found, problem = getattr(call, "link_log", None) or (None, None)
            if found is not None:
                fields["links"] = found
            if problem:
                fields["link_problem"] = problem
            return {"content": [{"type": "text", "text": text}], "isError": False}, fields
        err = got.get("err") or ToolError("internal", "hayfind mcp failed on that call. Ask again.")
        return ({"content": [{"type": "text", "text": err.text}], "isError": True},
                {"tool": name, "mode": mode, "ok": False, "items": 0, "ms": ms, "why": err.kind})

    # --- the loop

    def serve(self, inp, out, switch=None):
        """Read messages from `inp` (binary, one per line) until it ends; answer each on `out`. A reader thread
        takes the lines in, answers a ping or a cancellation at once, and admits each tools/call in the order it
        came (admit), so a cancellation finds it however long it waits; each call is then answered from a thread
        of its own, and the calls take their turns at the server one at a time (take_turn). When the input ends,
        every call that came is answered before this returns. An input with a file descriptor is read from the
        descriptor (select, os.read), so no byte past a line waits in a buffer, and each time select returns while
        nothing is pending, `switch` (a _Switch) may run a new install in this process's place; an input without
        one (a BytesIO) is read line by line and never switches."""
        self.out = out
        todo = queue.Queue()
        end = object()
        taken = [0]                                      # messages taken in that the loop hasn't answered yet

        def admitted(msg):
            if (isinstance(msg, dict) and msg.get("jsonrpc") == "2.0" and msg.get("method") == "tools/call"
                    and "id" in msg and _good_id(msg.get("id"))):
                return self.admit(msg["id"], msg.get("params"))
            return None

        def take(raw):
            line = bytes(raw).strip()
            if not line:
                return
            try:
                msg = json.loads(line.decode("utf-8"))
            except (ValueError, UnicodeDecodeError):
                self.write(_error(None, PARSE_ERROR, "Parse error"))
                return
            if isinstance(msg, dict) and msg.get("method") in ("ping", "notifications/cancelled"):
                resp = self.safe_handle(msg)
                if resp is not None:
                    self.write(resp)
                return
            with self.turn:
                taken[0] += 1
            if isinstance(msg, list):
                todo.put((msg, [admitted(m) for m in msg]))
            else:
                todo.put((msg, admitted(msg)))

        def answered():
            with self.turn:
                taken[0] -= 1

        def idle():
            """Nothing pending: nothing taken in and unanswered, no call admitted, running, or holding the slot,
            and no place given up that the turns haven't passed yet (passed here as take_turn passes them)."""
            with self.turn:
                while self.serving in self.gave_up:
                    self.gave_up.discard(self.serving)
                    self.serving += 1
                return (not self.closed and taken[0] == 0 and not self.calls and self.holder is None
                        and not self.gave_up)

        fd = _descriptor(inp)

        def reader():
            try:
                if fd is None:
                    for raw in iter(inp.readline, b""):
                        take(raw)
                    return
                buf = bytearray()
                wait = switch.poll if switch is not None else None
                while True:
                    ready = select.select([fd], [], [], wait)[0]
                    if switch is not None and not buf and idle():
                        try:
                            switch.check()                   # returns unless this process became the new version
                        except Exception:                    # noqa: BLE001  (a failed check never ends the reading)
                            pass
                    if not ready:
                        continue
                    try:
                        chunk = os.read(fd, READ_CHUNK)
                    except (BlockingIOError, InterruptedError):
                        continue
                    if not chunk:
                        break
                    seen = len(buf)
                    buf.extend(chunk)
                    if buf.find(b"\n", seen) < 0:
                        continue
                    lines = buf.split(b"\n")
                    buf = bytearray(lines.pop())
                    for raw in lines:
                        take(raw)
                if buf:
                    take(buf)                                # the last line, without its line end
            except (OSError, ValueError):
                pass
            finally:
                todo.put(end)

        def answer_call(msg, adm):
            try:
                self._answer_call(msg, adm)
            finally:
                answered()

        th = threading.Thread(target=reader, name="hayfind-mcp-reader")
        th.daemon = True
        th.start()
        calls = []
        while not self.closed:
            item = todo.get()
            if item is end:
                break
            msg, adm = item
            if adm is not None and not isinstance(msg, list):
                t = threading.Thread(target=answer_call, args=(msg, adm), name="hayfind-mcp-answer")
                t.daemon = True
                t.start()
                calls = [c for c in calls if c.is_alive()] + [t]
                continue
            try:
                if isinstance(msg, list):                # a batch (protocol 2025-03-26): one array back
                    if not msg:
                        self.write(_error(None, INVALID_REQUEST, "Invalid Request"))
                        continue
                    answers = [a for a in (self.answer(m, x) for m, x in zip(msg, adm)) if a is not None]
                    if answers:
                        self.write(answers)
                    continue
                resp = self.safe_handle(msg)
                if resp is not None:
                    self.write(resp)
            finally:
                answered()
        if self.closed:                                  # nobody reads the answers: drop the pending calls
            with self.turn:
                pending = list(self.calls)
            for key in pending:
                self.cancel_call(key)
        for t in calls:
            t.join()
        return EXIT_OK

    def answer(self, msg, adm=None):
        """safe_handle(msg, adm) for a message of a batch, its admitted call let go however handling ended."""
        try:
            return self.safe_handle(msg, adm)
        finally:
            if adm is not None:
                self.unlist(adm[0])
                self.let_go(adm[0], answered=True)

    def _answer_call(self, msg, adm):
        """One tools/call that came on its own, from a thread of its own: its answer is written before the call
        lets go of the slot, so the answers come out in the order the calls came."""
        try:
            resp = self.safe_handle(msg, adm, answer_later=True)
            if resp is not None:
                self.write(resp)
        finally:
            self.unlist(adm[0])
            self.let_go(adm[0], answered=True)

    def safe_handle(self, msg, admitted=None, answer_later=False):
        """handle(msg), with a failure inside it answered as an internal error (its class only) instead of
        ending the loop."""
        try:
            return self.handle(msg, admitted, answer_later)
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
    no provider). Its first line, a YAML comment, says to apply it twice: the first apply creates the agent before
    Osaurus has started the server, so it skips the two tools as not installed, and the second, once the server
    shows as connected, sets them. The agent runs `model`, has exactly the two tools, and has web search,
    knowledge, browser use, computer use, the Apple apps' tools (apple_apps: [], the key Osaurus 1.0.15 knows; it
    refuses the whole document over applescript_enabled), Osaurus's memory, its sandbox and subagents off;
    orchestrator_spawnable false keeps an agent Osaurus creates out of the Orchestrator's allowed subagents. It
    writes no generation_settings: in Osaurus 1.0.15 enable_thinking on an Ollama model, which has no thinking
    switch there, makes the agent's chats fail."""
    return "\n".join([
        ("# Apply this file twice: the second time once the hayfind server shows as connected, so the agent gets "
         "its two tools."),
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
        "      apple_apps: []",
        "      memory_enabled: false",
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
    add_asker(a.mcp_app)                    # each app's settings start hayfind mcp with --asker <the app's name>
    return EXIT_OK

# ------------------------------------------------------------------ the app's asker in the profile

ASKER_ADDED = "hayfind: searches through %s now count as yours in the search log (log.owner_askers in %s)\n"
ASKER_NOT_ADDED = ("hayfind: couldn't add %s to log.owner_askers in %s (%s); its searches are logged as unknown "
                   "until it is there\n")
NO_PROFILE_YET = "no profile there yet: run hayfind setup, then hayfind mcp connect again"


def _why(e):
    """A failure in its own words: a profile's sentence (config.ProfileError), an OSError's strerror."""
    if isinstance(e, config.ProfileError):
        return e.message
    return getattr(e, "strerror", None) or str(e) or type(e).__name__


def add_asker(asker, env=None):
    """Adds `asker` to the profile's log.owner_askers when it isn't there yet, keeping every other key and the
    names already in the list (cli, the default, when the key is absent), through cmd_tier's profile_path,
    _read_raw and _write (one rename, the file's mode kept), and says so on stderr. No profile at the default
    path (setup writes the first one, with the Mac's tier), a profile it can't read, one hayfind wouldn't load
    (config.load: a key given twice, a link to a file that is gone, HAYFIND_PROFILE set but empty), one whose text
    can't be written as UTF-8, or one it can't write is left as it is, with the other line. True when it was
    added, False when it was there already, None when it couldn't be added; never raises."""
    path, named = cmd_tier.profile_path(env)
    try:
        config.load(env=env)                        # what hayfind refuses to load is left alone, in its own words
        if not named and not os.path.lexists(str(path)):    # setup writes the first profile, with the Mac's tier
            raise config.ProfileError("unreadable", NO_PROFILE_YET, path=str(path))
        raw = cmd_tier._read_raw(path, named)
        new = copy.deepcopy(raw)
        new.setdefault("contract", config.CONTRACT)              # as cmd_tier's writers do, for a new file
        new.setdefault("contract_version", config.CONTRACT_VERSION)
        have = config.loads(json.dumps(new), source=str(path), env=env).get("log.owner_askers")
        if asker in have:
            return False
        log = dict(new.get("log") or {})
        log["owner_askers"] = list(have) + [asker]
        new["log"] = log
        config.loads(json.dumps(new), source=str(path), env=env)   # refuses what wouldn't load, before writing
        json.dumps(new, ensure_ascii=False).encode("utf-8")       # a lone surrogate: refused before _write's temp file
        cmd_tier._write(path, new)
    except (ValueError, OSError, RecursionError) as e:                  # config.ProfileError is a ValueError
        line, added = ASKER_NOT_ADDED % (asker, path, _why(e)), None
    else:
        line, added = ASKER_ADDED % (asker, path), True
    try:
        sys.stderr.write(line)
        sys.stderr.flush()
    except (OSError, ValueError):
        pass
    return added

# ------------------------------------------------------------------ the switch after an upgrade


def _descriptor(inp):
    """The file descriptor `inp` reads, when select can wait on it; else None (a BytesIO, or a descriptor past
    select's range), and the input is read line by line as before."""
    try:
        fd = inp.fileno()
        select.select([fd], [], [], 0)
    except (AttributeError, OSError, ValueError):
        return None
    return fd


def _identity(path):
    """(device, inode, size, mtime in ns) of the file at `path`, or None when it can't be read (gone)."""
    try:
        st = os.stat(path)
    except OSError:
        return None
    return (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns)


_NO_FAILURE = object()                   # no start test has failed yet: unlike None, the identity of a package gone

_VERSION_LINE = re.compile(r"""^__version__\s*=\s*["']([0-9A-Za-z.+!-]{1,64})["']\s*$""", re.M)
_VERSION_WORD = re.compile(r"[0-9A-Za-z.+!-]{1,64}\Z")


def _version_at(path):
    """The __version__ the package file at `path` declares, read as text (a new install is never imported into
    this process), or None when it can't be read."""
    try:
        with open(path, encoding="utf-8") as f:
            m = _VERSION_LINE.search(f.read(65536))
    except (OSError, ValueError):
        return None
    return m.group(1) if m else None


def tools_hash():
    """A hash of this version's tool list without this Mac's sources (the loader may not have them yet), so two
    versions with the same tools give the same hash."""
    blob = json.dumps(tool_list(names=()), sort_keys=True, ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(blob).hexdigest()[:16]


def switch_times():
    """(poll, settle, test, gap) in seconds: the SWITCH_ constants, or with HAYFIND_FAKE_MODELS=1 the four numbers
    SWITCH_TIMES holds, when it holds four between 0 and 3600 (a test hook)."""
    times = (SWITCH_POLL_S, SWITCH_SETTLE_S, SWITCH_TEST_S, SWITCH_GAP_S)
    raw = os.environ.get(SWITCH_TIMES) if C.FAKE_MODELS else None
    if not raw:
        return times
    try:
        got = tuple(float(x) for x in raw.split(","))
    except ValueError:
        return times
    return got if len(got) == 4 and all(0 < x < 3600 for x in got) else times


def preload():
    """Imports PRELOAD now. A module that can't be imported is left: the call that needs it fails as it would
    have without this."""
    for name in PRELOAD:
        try:
            importlib.import_module(name)
        except Exception:                                # noqa: BLE001
            pass


def _unmark_pid(pid):
    """Takes away the in-use markers of a start test that has ended (run/code-inuse/<folder>.<pid>): one ended by
    its time runs no atexit, so links.unmark never ran in it."""
    inuse = os.path.join(str(C.P.run), "code-inuse")
    try:
        names = os.listdir(inuse)
    except OSError:
        return
    for name in names:
        if name.rsplit(".", 1)[-1] == str(pid):
            L.unmark(os.path.join(inuse, name))


def _remark(marker):
    """Puts back an in-use marker the switch took away before an execv that failed."""
    if marker:
        try:
            os.close(os.open(marker, os.O_WRONLY | os.O_CREAT, 0o600))
        except OSError:
            pass


def take_over(srv, out, gap):
    """When this process is the new version a switch started (SWITCH_STATE in its environment, taken out of it
    here): the protocol agreed at initialize, if it is one of PROTOCOL_VERSIONS; T-mcp-08's first line on stderr;
    notifications/tools/list_changed on `out` when its tools differ from the old version's. The wall-clock time
    before which it doesn't switch again (`gap` after the switch); 0 when there was no switch."""
    raw = os.environ.pop(SWITCH_STATE, None)
    if not raw:
        return 0.0
    try:
        st = json.loads(raw)
    except ValueError:
        return 0.0
    if not isinstance(st, dict):
        return 0.0
    old, at, tools, pid = st.get("from"), st.get("at"), st.get("tools"), st.get("pid")
    if not (isinstance(old, str) and _VERSION_WORD.match(old) and isinstance(at, (int, float))
            and not isinstance(at, bool) and at == at and isinstance(tools, str)
            and type(pid) is int and pid == os.getpid()):
        return 0.0                               # not the state this process wrote before its exec
    if st.get("protocol") in PROTOCOL_VERSIONS:
        srv.protocol = st["protocol"]
    from hayfind import __version__
    try:
        sys.stderr.write("hayfind mcp: switched to hayfind %s from %s, in the same process\n" % (__version__, old))
        sys.stderr.flush()
    except (OSError, ValueError):
        pass
    if TOOLS_LIST_CHANGED and tools != tools_hash():
        srv.out = out
        srv.write({"jsonrpc": "2.0", "method": "notifications/tools/list_changed"})
    return min(float(at), time.time()) + gap


class _Switch(object):
    """The switch (the module doc) for one server. serve()'s reader calls check() each time select returns while
    nothing is pending. check() returns when there is nothing to switch to yet, or the new install failed its start
    test (T-mcp-08's second line, once for that install); otherwise this process becomes the new version
    (os.execv) and it doesn't return."""

    def __init__(self, srv, marker, not_before=0.0, times=None):
        import hayfind
        self.srv = srv
        self.marker = marker                     # this process's in-use marker (links.use_deploy), or None
        self.path = os.path.abspath(hayfind.__file__)
        self.base = _identity(self.path)         # None: never switches (its package can't be read)
        self.poll, self.settle, self.test_s, self.gap = times or switch_times()
        self.not_before = not_before             # wall clock: no switch before it
        self.changed = None                      # (the changed identity, when it was first seen)
        self.failed_for = _NO_FAILURE            # the identity whose start test failed last
        self.retry_at = 0.0
        self.clock, self.wall = time.monotonic, time.time

    def check(self):
        now = self.clock()
        ident = _identity(self.path)
        if self.base is None or ident == self.base:
            self.changed = None
            return
        if self.changed is None or self.changed[0] != ident:
            self.changed = (ident, now)
            return
        if now - self.changed[1] < self.settle or self.wall() < self.not_before:
            return
        if ident == self.failed_for and now < self.retry_at:
            return
        try:
            command, lead = command_line()
        except ConnectError:
            why = "ConnectError"
        else:
            argv = [command] + list(lead) + sys.argv[1:]
            why = self.start_test(argv)
            if why is None and _identity(self.path) == ident:
                why = self.become(argv, ident)   # returns only when it didn't run the command
            if why is None:                      # installed again since it was tested: that one settles first
                self.changed = (_identity(self.path), self.clock())
                return
        if ident != self.failed_for:
            from hayfind import __version__
            new = _version_at(self.path)
            if new is not None:
                line = ("hayfind mcp: hayfind %s is installed but doesn't start (%s); hayfind %s answers until it "
                        "does\n" % (new, why, __version__))
            else:                                # gone, or no __version__ line to name it by
                line = ("hayfind mcp: the new hayfind install doesn't start (%s); hayfind %s answers until it "
                        "does\n" % (why, __version__))
            try:
                sys.stderr.write(line)
                sys.stderr.flush()
            except (OSError, ValueError):
                pass
        self.failed_for, self.retry_at = ident, self.clock() + self.gap

    def start_test(self, argv):
        """None when `argv` started with empty input ends with exit 0 within the test's time; else why not: its
        exit code, or the exception's class name."""
        env = dict(os.environ)
        env.pop(SWITCH_STATE, None)
        return C.start_test(argv, env, self.test_s, after=_unmark_pid)

    def become(self, argv, ident):
        """Runs `argv` in this process's place, with what the new version takes over in SWITCH_STATE, when the
        package is still the install `ident` that was tested. Returns None, running nothing, when it isn't; the
        exception's class name when the execv fails, with the marker and the environment as they were."""
        from hayfind import __version__
        srv = self.srv
        state = json.dumps({"protocol": srv.protocol, "from": __version__, "tools": tools_hash(), "at": time.time(),
                            "pid": os.getpid()})
        with srv.write_lock:
            for f in (srv.out, sys.stderr):
                try:
                    f.flush()
                except (AttributeError, OSError, ValueError):
                    pass
            if _identity(self.path) != ident:
                return None
            L.unmark(self.marker)                # atexit doesn't run on an exec, and the pid stays
            os.environ[SWITCH_STATE] = state
            try:
                C.exec_in_place(argv)
            except OSError as e:
                os.environ.pop(SWITCH_STATE, None)
                _remark(self.marker)
                return type(e).__name__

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
    marker = L.use_deploy()                    # the deploy's copies of the plug-ins when it made them, kept in use
    preload()                                  # every module a call imports, before any call (the switch)
    times = switch_times()
    switch = _Switch(srv, marker, take_over(srv, out, times[3]), times)
    L.shared().start()                         # the plug-ins load on their own thread while initialize is answered
    try:
        return srv.serve(inp, out, switch)
    except KeyboardInterrupt:
        return EXIT_OK
    finally:
        L.unmark(marker)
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
