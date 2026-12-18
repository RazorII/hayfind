"""cmd_search.py: the search, mark and show commands (split from cli.py).

Every mode of search, and mark and show, goes through the server (client.request, docs/contracts.md 3): the
command line never opens the index or the search log for them. It checks only that an index exists, and the
server decides the rest, a source name no reader answers to included. Their text output, and history's, goes
through term_text, so a control character in a document, a page or a stored query never reaches the terminal;
--json prints what json.dumps gives through json_text, which writes DEL and the C1 controls as escapes too.

stdlib only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import dataclasses
import json
import os
import re
import sys

from hayfind import common as C
from hayfind.cli import EXIT_OK, EXIT_NONE, EXIT_USAGE, EXIT_NO_INDEX, EXIT_SERVER, EXIT_REFUSED, die
from hayfind.cli import json_text, term_text

# The built-in readers' names and aliases as the command line took them before the reader registry; their
# specs reproduce it (tests/test_s_reader_specs.py) and parse_sources() reads the registry instead.
SOURCE_ALIASES = {"convo": "convo", "conversation": "convo", "conversations": "convo", "chat": "convo",
                  "chats": "convo", "page": "page", "pages": "page", "file": "file", "files": "file",
                  "note": "note", "notes": "note", "reminder": "reminder", "reminders": "reminder"}


def asker_now(explicit=None):
    if explicit:
        return explicit
    if os.environ.get("HAYFIND_ASKER"):
        return os.environ["HAYFIND_ASKER"]
    return "claude-session" if os.environ.get("CLAUDE_CODE_SESSION_ID") else "cli"


def owner_initiator():
    """searchlog.OWNER_INITIATOR, read late: a log module that can't load must not stop the command line (None
    then; the search still runs, unlogged)."""
    try:
        from hayfind import searchlog
        return searchlog.OWNER_INITIATOR
    except Exception:                                    # noqa: BLE001
        return None


def owner_askers():
    """searchlog.OWNER_ASKERS, read late like owner_initiator (() when the log module can't load)."""
    try:
        from hayfind import searchlog
        return searchlog.OWNER_ASKERS
    except Exception:                                    # noqa: BLE001
        return ()


NOT_LOGGED_NO_LOG = "not logged: searchlog unavailable"
# `--initiator owner` always means the profile's owner, whatever log.owner_initiator names: a front end that can't
# know that name (the Claude plugin's skill) passes this word, and the search is logged under the owner's name.
OWNER_WORD = "owner"


class InitiatorChoices(tuple):
    """--initiator's choices as help and the golden show them, (OWNER_WORD, "claude"), whatever the profile names
    the owner, so the help is the same on every install. The owner's own initiator (the profile's
    log.owner_initiator) is taken too; cmd_search turns OWNER_WORD into it."""

    def __contains__(self, value):
        if tuple.__contains__(self, value):
            return True
        owner = owner_initiator()
        return owner is not None and value == owner


def default_initiator(asker):
    """The initiator of a search that names none: the owner's when one of the owner's askers (the profile's
    log.owner_askers) asked, else "unknown"."""
    owner = owner_initiator()
    return owner if owner is not None and asker in owner_askers() else "unknown"


def parse_sources(values, known=None):
    """Source names or aliases (any case; comma lists too) -> the installed readers' names, in the order given,
    each once; every installed source when none is given. A word no installed reader answers to is still taken
    when the index holds documents of that source (its reader was uninstalled: they stay searchable); `known`
    is a callable giving those names, asked only then. Anything else raises ValueError."""
    from hayfind import sources as S
    out, held = [], None
    for v in values or []:
        for s in str(v).split(","):
            s = s.strip().lower()
            if not s:
                continue
            try:
                name = S.resolve(s)
            except KeyError:
                if held is None:
                    held = set(known() if known is not None else ())
                if s not in held:
                    raise ValueError("unknown source %r (%s)" % (s, ", ".join(S.names()))) from None
                name = s
            if name not in out:
                out.append(name)
    return out or S.names()


def _date(s, what):
    if s is None:
        return None
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", s):
        raise ValueError("%s takes YYYY-MM-DD, got %r" % (what, s))
    return s

# ------------------------------------------------------------------ search

def _as_given(values):
    """Every word of --source as parse_sources reads it: a word no installed reader answers to goes to the
    server as given, which takes it when the index holds that source and refuses it otherwise."""
    return [s.strip().lower() for v in values or [] for s in str(v).split(",") if s.strip()]


def _disk_spelling(base, parts, seen, fold=True):
    """`parts` below the folder `base` as the volume spells them: each name is looked up in its folder's listing
    (guard._listing, so a folder the guard won't list is never listed: `seen` is the one lookup cache of a
    resolve_in call). The name as written first; with `fold` (the volume ignores letter case) else the one that
    folds to the same name. A name the listing lacks, a folder with no listing or none on disk, and every name after
    it, stays as given."""
    from hayfind import guard as G
    out = []
    for i, name in enumerate(parts):
        listing = G._listing(base, seen)
        if listing is None or listing is G._NO_FOLDER:
            return out + list(parts[i:])
        name = C.nfc(name)
        hit = name if name in listing.names else (next(iter(listing.matches(name)), None) if fold else None)
        if hit is None:
            return out + list(parts[i:])
        out.append(hit)
        base = os.path.join(base, hit)
    return out


def resolve_in(values):
    """`--in FOLDER`s -> Scope.paths: each folder as documents.path spells the files under it. The folder is made
    absolute, ~ expanded, normalised (NFC, no trailing slash) and its links resolved (guard._resolve, as exclude.paths
    are), then placed against each profile root as the files reader names its documents: a folder in the first root
    is its path relative to it ("." the whole root), one in a later root its absolute path. Names compare as the
    volume holding the root does (guard.folded: letter case and Unicode form on a volume that ignores letter case,
    as written on one that doesn't: setup.ignores_case) and take the volume's spelling, so the stored path compares
    as plain text. A folder in or above a root is accepted (above: that root, whole); a folder that is none of these
    raises C.FolderRefused, so an empty answer is never silent, and so does a folder the guard refuses (a
    credential store, a link into one, a browser profile or a folder in one): nothing in it is listed."""
    if not values:                                     # no --in: nothing to resolve, and the guard stays unimported
        return []
    try:
        from hayfind import guard as G
        from hayfind.setup import ignores_case        # here: standard library only, no I/O on import
    except ImportError as e:                           # a process that can't load the deny lists lists nothing
        raise C.FolderRefused("--in %s is refused: the guard can't load here (%s)" % (str(values[0]).strip(), e)) from None
    seen = {}                                          # guard._listing's cache, one for this call
    no_root = os.path.normpath(str(C.NO_ROOT))

    def norm(p):
        p = os.path.normpath(os.path.abspath(C.nfc(os.path.expanduser(p))))
        return "/" + p.lstrip("/") if p.startswith("//") else p

    def real(p):
        try:
            return C.nfc(G._resolve(p, is_dir=True))
        except G.Refused:                              # inside a store the guard refuses: compared as written
            return p

    def refused(p):
        """The guard's reason this --in folder may not be listed, else None: it resolves into a refused place, or
        it is or sits in a browser profile (as guard._listing judges a folder)."""
        try:
            d = C.nfc(G._resolve(p, is_dir=True))
        except G.Refused as e:
            return e.reason
        while d not in ("/", G.HOME_DIR, ""):
            if G._profile_marker(d):
                return "inside a browser profile"
            d = os.path.dirname(d)
        return None

    roots = []
    for r in [C.FIRST_ROOT] + list(C.ROOT_PATHS[1:]):
        r = norm(str(r))
        if r != no_root and r not in [x for x, _ in roots]:
            roots.append((r, real(r)))
    out = []
    for raw in values:
        if not str(raw).strip():
            raise ValueError("--in takes a folder")
        spelled = norm(str(raw))
        why = refused(spelled)
        if why:
            raise C.FolderRefused("--in %s is refused: %s" % (str(raw).strip(), why))
        mine = [spelled] if real(spelled) == spelled else [spelled, real(spelled)]
        forms = []
        for i, (root, rroot) in enumerate(roots):
            rels = []
            for want in mine:                          # as written and with its links resolved: a folder link
                for base in (root, rroot):             # inside a root names the real folder's documents
                    fold = ignores_case(base)
                    if (G._under_folded if fold else G._under)(want, base):
                        below = want.split("/")[len(base.split("/")) if base != "/" else 1:]
                        rel = "/".join(_disk_spelling(base, below, seen, fold))
                        if rel not in rels:
                            rels.append(rel)
                        break
            if not rels and any((G._under_folded if ignores_case(b) else G._under)(b, w)
                                for b in (root, rroot) for w in mine):
                rels = [""]                            # the folder holds this root: all of it
            for rel in rels:
                form = (rel or C.IN_FIRST_ROOT) if i == 0 else (root.rstrip("/") + "/" + rel if rel else root)
                if form not in forms:
                    forms.append(form)
        if not forms:
            raise C.FolderRefused("--in %s is not a root, not inside one and holds none (roots: %s)"
                                  % (spelled, ", ".join(r for r, _ in roots) or "none in the profile"))
        out += [f for f in forms if f not in out]
    return out


def build_scope(a):
    from hayfind import registry as R
    try:
        sources = parse_sources(a.source, known=lambda: _as_given(a.source))
    except R.RegistryError as e:                     # a built-in reader that can't be imported: said, no traceback
        raise ValueError("the readers can't be loaded: %s" % e) from None
    ws = []
    for name in a.ws or []:
        for t in C.ws_resolve(name):
            if t not in ws:
                ws.append(t)
    paths = resolve_in(getattr(a, "in_folders", None) or [])
    session = os.environ.get("CLAUDE_CODE_SESSION_ID") or None
    excl = []
    for s in a.exclude_session or []:
        s = C.nfc(s.strip()).lower()
        if s.startswith("convo:"):
            s = s[6:]
        if s and s not in excl:
            excl.append(s)
    if session and not a.include_self and session.lower() not in excl:
        excl.append(session.lower())
    return C.Scope(sources=sources, ws=ws, since=_date(a.since, "--since"), until=_date(a.until, "--until"),
                   exclude_sessions=excl, paths=paths), session


# The server's no-vectors detail before the first embed (Server.vectors_missing and ensure_matrix), and the next
# step a search refused with it names, as a busy search names its own (the other no-vectors details, from a
# server on the system Python, already name theirs). The index job's clause goes in first_embed_next only where
# the job would build the first vectors.
NO_VECTORS_YET = re.compile(r"no vectors for \S+ yet")
FIRST_EMBED_NEXT = ("Run `hayfind embed run --full` with the Mac on power%s. Meanwhile, rerun with --exact (exact "
                    "words, at once)")
FIRST_EMBED_JOB = (", or, once `hayfind setup --load all` has loaded the jobs, leave it to the index job, which "
                   "embeds on its own while the Mac is idle and on power")


def first_embed_next():
    """The next step a search refused no-vectors before the first embed names. The index job is named only under
    schedule.policy "idle", the default: a light tick never does a first build, and "off" (or a policy the
    scheduler doesn't know) defers every tick but a manual one, which runs light (scheduler.py)."""
    return FIRST_EMBED_NEXT % (FIRST_EMBED_JOB if C.SETTINGS.get("schedule.policy", "idle") == "idle" else "")


def gpu_busy_why(o):
    """Who holds the GPU, as a busy search says it: `o` is the GPU lock's owner record (gpu.owner()), or None."""
    return "GPU held by the %s" % ("benchmark" if o and o.get("role") == "bench"
                                   else (o or {}).get("role", "another job"))


def gpu_holder():
    try:
        from hayfind import gpu as gpu_lock
        o = gpu_lock.owner()
    except Exception:                                # noqa: BLE001 — gpu_lock missing or broken: read the file
        o = None
        try:
            o = json.loads(C.GPU.owner.read_text())
            os.kill(int(o.get("pid")), 0)
        except (OSError, ValueError, TypeError, AttributeError):
            o = None
    return o


def _folder_exists(folder):
    """Whether the --in folder is there now (or the file it names: --in on a file searches that one document), asked
    of the path resolve_in judged (as it normalises and resolves it: guard._resolve), never of the string as typed:
    the kernel follows a link before a `..`, so `<root>/lnk/../x` typed would stat inside whatever `lnk` points to,
    a credential store among them. A folder the guard refuses has been refused by resolve_in already: nothing is
    stat'ed, nothing more is said."""
    from hayfind import guard as G
    p = os.path.normpath(os.path.abspath(C.nfc(os.path.expanduser(str(folder)))))
    try:
        return os.path.exists(G._resolve(p, is_dir=True))
    except G.Refused:
        return True


def cmd_search(a):
    query = C.nfc(" ".join(a.query)).strip()
    if not query:
        return die(EXIT_USAGE, "search needs a question")
    if not 1 <= a.k <= 50:
        return die(EXIT_USAGE, "-k takes 1 to 50")
    try:
        scope, session = build_scope(a)
    except ValueError as e:
        return die(EXIT_REFUSED if isinstance(e, C.FolderRefused) or "folder tag" in str(e) or "matches" in str(e)
                   else EXIT_USAGE, str(e))
    for folder in getattr(a, "in_folders", None) or []:
        if not _folder_exists(folder):                 # accepted (its documents stay searchable), said
            print("note: --in %s: no such folder now; searching what the index holds under it" % term_text(folder),
                  file=sys.stderr)
    if not C.P.index_db.exists():
        return die(EXIT_NO_INDEX, "no index at %s yet: run collect" % C.P.index_db)
    asker = asker_now(a.asker)
    initiator = a.initiator or default_initiator(asker)
    if initiator == OWNER_WORD:
        initiator = owner_initiator() or OWNER_WORD
    log = not a.no_log
    unlogged = None
    if log and owner_initiator() is None:
        # The log module can't load here, so this can't tell whose search it is: never logged as "unknown".
        log, unlogged = False, NOT_LOGGED_NO_LOG
    if initiator == "unknown" and log:
        # Session searches were once logged 'unknown' because the commands the docs gave left the flag out.
        # Not defaulted (that would skew the yardstick) and not refused (tests, --no-log callers): said, so the
        # session can pass it next time.
        print("hayfind: logged as initiator 'unknown': pass --initiator %s (the owner asked) "
              "or --initiator claude (your own search)" % OWNER_WORD, file=sys.stderr)
    mode = "exact" if a.exact else "fast" if a.fast else "full"
    fields = {"query": query, "mode": mode, "scope": dataclasses.asdict(scope), "k": a.k, "asker": asker,
              "initiator": initiator, "session_id": session, "log": log}
    if a.fallback_exact and mode != "exact":
        fields["fallback_exact"] = True                  # the server answers in exact mode when it can't by meaning
    from hayfind import client
    try:
        resp = client.request("search", **fields)
    except client.ServerError as e:
        return die(EXIT_SERVER, str(e))
    if not resp.get("ok"):
        why = resp.get("error") or "the server refused"
        if why in ("bad-request", "empty-query"):
            return die(EXIT_USAGE, resp.get("detail") or why)
        if why == "busy":
            why = gpu_busy_why(gpu_holder())
            if not a.fallback_exact:            # a session reading this should know its next move
                return die(EXIT_SERVER, "busy: %s. Rerun with --fallback-exact (exact words, at once) "
                                        "or later for a search by meaning" % why)
            return die(EXIT_SERVER, "busy: %s" % why)
        if why == "no-vectors" and NO_VECTORS_YET.fullmatch(str(resp.get("detail") or "")):
            return die(EXIT_SERVER, "%s. %s" % (_with_detail(why, resp), first_embed_next()))
        return die(EXIT_SERVER, _with_detail(why, resp))
    if scope.paths and resp.get("paths") != scope.paths:
        # A server on older code drops scope.paths and answers over every folder: its answer is not this search.
        # Usually a warm server that answers once on the code before the deploy it is about to notice: wait for
        # it to be gone and ask once more, as the client does for `restarting`.
        print("hayfind: the running server is on older code that ignores --in; waiting up to %d s for it to "
              "restart" % client.RETRY_WAIT_S, file=sys.stderr)
        if not client.wait_server_gone(client.RETRY_WAIT_S):
            return die(EXIT_SERVER, "the running server doesn't apply --in: rerun; if it repeats, run `hayfind deploy`")
        try:
            resp = client.request("search", **fields)
        except client.ServerError as e:
            return die(EXIT_SERVER, str(e))
        if resp.get("ok") and resp.get("paths") != scope.paths:
            # Exit 4 like the other answers of a server that can't run the request (busy, no-vectors, restarting).
            return die(EXIT_SERVER, "the running server doesn't apply --in: rerun; if it repeats, run `hayfind deploy`")
        if not resp.get("ok"):
            return die(EXIT_SERVER, _with_detail(resp.get("error") or "the server refused", resp))
    resp["query"] = query
    if unlogged:
        resp.setdefault("notes", []).append(unlogged)
    out = client.format_results(resp, a.json)
    print(json_text(out) if a.json else term_text(out))
    return EXIT_OK if resp.get("results") else EXIT_NONE


def _with_detail(why, resp):
    detail = resp.get("detail")
    return "%s: %s" % (why, detail) if detail and detail != why else why

# ------------------------------------------------------------------ mark, show

def _search_ref(ref):
    """`mark`'s first word as the server takes it: a number, else as typed ("last", or what it refuses)."""
    r = str(ref).strip()
    return int(r) if re.fullmatch(r"\d+", r) else ref


def cmd_mark(a):
    asker = asker_now(a.asker)
    if not C.HOME.is_dir():
        return die(EXIT_NO_INDEX, "%s doesn't exist: `hayfind setup` creates it, with its Time Machine exclusion"
                   % C.HOME)
    from hayfind import client
    try:
        resp = client.request("mark", search_id=_search_ref(a.ref), outcome=a.outcome, docs=list(a.items or []),
                                 found=a.found, note=a.note, asker=asker,
                                 session_id=os.environ.get("CLAUDE_CODE_SESSION_ID"))
    except client.ServerError as e:
        return die(EXIT_SERVER, str(e))
    if not resp.get("ok"):
        if resp.get("error") == "bad-request":
            return die(EXIT_REFUSED, resp.get("detail") or "the mark was refused")
        return die(EXIT_SERVER, _with_detail(resp.get("error") or "the server refused", resp))
    r = {k: resp.get(k) for k in ("search_id", "outcome", "doc_ids", "ranks")}
    if a.json:
        print(json_text(json.dumps(r, ensure_ascii=False)))
    else:
        bits = ", ".join("%s%s" % (d, " (#%d)" % k if k else " (not shown)") for d, k in zip(r["doc_ids"], r["ranks"]))
        print(term_text("search %d marked %s%s" % (r["search_id"], r["outcome"].replace("_", "-"),
                                                    ": " + bits if bits else "")))
    return EXIT_OK


def cmd_show(a):
    if not C.P.index_db.exists():
        return die(EXIT_NO_INDEX, "no index at %s (run collect first)" % C.P.index_db)
    from hayfind import client
    try:
        resp = client.request("show", doc_id=a.doc, chunk=a.chunk, asker=asker_now(),
                              session_id=os.environ.get("CLAUDE_CODE_SESSION_ID") or None)
    except client.ServerError as e:
        return die(EXIT_SERVER, str(e))
    if not resp.get("ok"):
        why = resp.get("error") or "the server refused"
        return die(EXIT_USAGE if why == "bad-request" else EXIT_SERVER, _with_detail(why, resp))
    d = resp.get("doc")
    if d is None:
        return die(EXIT_NONE, "no document matches %r" % a.doc)
    if a.json:
        print(json_text(json.dumps(d, ensure_ascii=False, indent=1)))
        return EXIT_OK

    def say(line):
        print(term_text(line))

    say("%s · %s · %s%s" % (d["source"], d["date"] or "-", d["title"],
                            "   (%s)" % d["state"] if d["state"] != "live" else ""))
    say("id: %s" % d["doc_id"])
    if d["path"]:
        say("path: %s" % d["path"])
    for k, v in (d["extra"] if isinstance(d["extra"], dict) else {}).items():
        if v not in (None, ""):
            say("%s: %s" % (k, v))
    ws = [v for kind, v in d.get("tags") or [] if kind == "ws"]
    if ws:
        say("folder tags: %s" % "; ".join(ws))
    if d.get("flags"):
        say("flags: %s" % ", ".join(d["flags"]))
    say("chunks: %d" % d["n_chunks"])
    for c in d.get("chunks") or []:
        s, dt_, text, n = c.get("seq"), c.get("date"), c.get("text"), c.get("redactions")
        say("\n--- chunk %d%s%s ---" % (s, " · %s" % dt_ if dt_ else "", " · %d redacted" % n if n else ""))
        say(text)
    if a.chunk is not None and not d.get("chunks"):
        return die(EXIT_NONE, "%s has no chunk %d" % (term_text(d["doc_id"]), a.chunk))
    return EXIT_OK

# ------------------------------------------------------------------ the subcommands


def register(sub):
    s = sub.add_parser("search")
    s.add_argument("query", nargs="+")
    m = s.add_mutually_exclusive_group()
    m.add_argument("--fast", action="store_true")
    m.add_argument("--exact", action="store_true")
    s.add_argument("--source", action="append")
    s.add_argument("--ws", action="append")
    s.add_argument("--in", dest="in_folders", action="append", metavar="FOLDER")
    s.add_argument("--since")
    s.add_argument("--until")
    s.add_argument("--exclude-session", action="append")
    s.add_argument("--include-self", action="store_true")
    s.add_argument("-k", type=int, default=8)
    s.add_argument("--json", action="store_true")
    s.add_argument("--fallback-exact", action="store_true")
    s.add_argument("--asker")
    owner = owner_initiator()
    s.add_argument("--initiator", choices=InitiatorChoices((OWNER_WORD, "claude")) if owner is not None else None)
    s.add_argument("--no-log", action="store_true")

    s = sub.add_parser("mark")
    s.add_argument("ref")
    s.add_argument("outcome", choices=("used", "reworded", "kept-prompting", "not-it"))
    s.add_argument("items", nargs="*")
    s.add_argument("--found")
    s.add_argument("--note")
    s.add_argument("--asker")
    s.add_argument("--json", action="store_true")

    s = sub.add_parser("show")
    s.add_argument("doc")
    s.add_argument("--chunk", type=int)
    s.add_argument("--json", action="store_true")
    return {"search": cmd_search, "mark": cmd_mark, "show": cmd_show}
