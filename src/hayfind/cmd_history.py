"""cmd_history.py: the history command, the newest searches in the search log (docs/contracts.md 3).

    history [--limit N] [--json]

It asks the server (op `history`, the owner's alone), so the command line never opens log.db itself, as for
search, mark and show. Newest first, each search on one line: its number, when, the mode asked for (and the
one that answered, when they differ), who started it, what was marked, and the question. --json prints the
server's rows as they are (searchlog.recent) under "searches", and under "owner_initiator" the name a front end
passes as `search --initiator` when the owner asked for a search. Exit 0 with searches, 1 when the log holds none
yet, 2 for a --limit out of range, 3 without a state folder, 4 when the server fails.

The log is private: only the owner's user gets it back, the owner's own searches and the sessions' alike. Run
`mark` on a number shown here to say what answered it; `report` and `replay` use those marks.

stdlib only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import json

from hayfind import common as C
from hayfind.cli import EXIT_OK, EXIT_NONE, EXIT_USAGE, EXIT_NO_INDEX, EXIT_SERVER, die, json_text, term_text

DEFAULT_LIMIT = 20                       # searchlog.HISTORY_DEFAULT; read here without importing the log module
MAX_LIMIT = 1000                         # searchlog.HISTORY_MAX
QUERY_WIDTH = 100


def _when(ts):
    """'2026-11-19 08:33' from an ISO time; the text as it is when it isn't one."""
    t = C.parse_ts(ts) if ts else None
    return t.strftime("%Y-%m-%d %H:%M") if t is not None else (ts or "-")


def _marked(outcomes):
    """What was marked, newest first: explicit marks as given (`used #1,#3`, `not-it`), an inferred reword as
    `reworded (inferred)`; '-' for none."""
    out = []
    for o in reversed(outcomes or []):
        name = str(o.get("outcome") or "").replace("_", "-")
        if o.get("inferred"):
            name += " (inferred)"
        ranks = [r for r in (o.get("ranks") or []) if isinstance(r, int)]
        if ranks:
            name += " " + ",".join("#%d" % r for r in ranks)
        elif o.get("doc_ids"):
            name += " (not shown)"
        if name not in out:
            out.append(name)
    return "; ".join(out) or "-"


def _one_line(s, width=QUERY_WIDTH):
    s = " ".join(str(s or "").split())
    return s if len(s) <= width else s[:width - 1] + "…"


def _folder(p):
    """A logged --in folder as `--in` takes it: absolute (a first-root form joined to the current first root, "."
    the first root itself), quoted for the shell."""
    import shlex
    p = str(p)
    first = str(C.FIRST_ROOT).rstrip("/")
    return shlex.quote(first or "/" if p == C.IN_FIRST_ROOT else p if p.startswith("/") else first + "/" + p)


def format_history(searches):
    """The text form: one line per search, newest first."""
    lines = []
    for s in searches:
        mode = s.get("mode") or "-"
        if s.get("mode_used") and s.get("mode_used") != mode:
            mode += "→" + s["mode_used"]
        who = s.get("initiator") or "-"
        if s.get("asker") and s.get("asker") != "cli":
            who += " via " + s["asker"]
        scope = s.get("scope") if isinstance(s.get("scope"), dict) else {}
        in_ = "".join("  --in " + _folder(p) for p in scope.get("paths") or () if isinstance(p, str))
        lines.append("#%-5s %s  %-11s %-22s %-24s %s%s" % (s.get("search_id"), _when(s.get("ts")), mode, who,
                                                          _marked(s.get("outcomes")), _one_line(s.get("query")), in_))
    return "\n".join(lines)


def cmd_history(a):
    if not 1 <= a.limit <= MAX_LIMIT:
        return die(EXIT_USAGE, "--limit takes 1 to %d" % MAX_LIMIT)
    if not C.HOME.is_dir():
        return die(EXIT_NO_INDEX, "%s doesn't exist: `hayfind setup` creates it, with its Time Machine exclusion"
                   % C.HOME)
    from hayfind import client
    try:
        resp = client.request("history", limit=a.limit)
    except client.ServerError as e:
        return die(EXIT_SERVER, str(e))
    if not resp.get("ok"):
        why = resp.get("error") or "the server refused"
        detail = resp.get("detail")
        if why == "bad-request":
            return die(EXIT_USAGE, detail or why)
        return die(EXIT_SERVER, "%s: %s" % (why, detail) if detail and detail != why else why)
    searches = resp.get("searches") or []
    if a.json:
        print(json_text(json.dumps({"owner_initiator": resp.get("owner_initiator"), "searches": searches},
                                   ensure_ascii=False, indent=1)))
    elif searches:
        print(term_text(format_history(searches)))      # a stored query's control characters stay out
    else:
        print("no searches in the log yet")
    return EXIT_OK if searches else EXIT_NONE


def register(sub):
    s = sub.add_parser("history")
    s.add_argument("--limit", type=int, default=DEFAULT_LIMIT)
    s.add_argument("--json", action="store_true")
    return {"history": cmd_history}
