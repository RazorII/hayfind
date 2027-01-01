"""sources.py: the sources this process knows, read from the reader registry (split from common.py).

Every reader declares what its source is called and keeps (docs/contracts.md, part 2); registry() finds them
(the built-in readers, then the entry points, then the folders the profile's plugin_paths names) on first use,
and again whenever the profile or one of those folders has changed, so a long-running process follows an
install or an uninstall; held() keeps one registry for the length of a collect run. Everything here answers
from it:

  names()            the installed sources, in listing order (below)
  names_in(order)    names() with the built-ins in another order: the report's panels
  run_order()        the installed sources collect reads, in run order, without those the profile switches off
  switch_state()     each installed source "on" or "off" under the profile's `sources` switches (a contract key,
                     a reader's name or alias), and "missing" for a key a switch turns on that no installed reader
                     answers to
  off_sources()      every source the profile switches off, one whose reader isn't installed included: what every
                     way in leaves out (visible_sql, link_sql, hidden, hidden_pages); off_apps(db) with the
                     number of entries the index still holds of each
  code_order(known)  names() and then any source the index holds whose reader is gone, sorted: the in-memory
                     source codes of a vector matrix or a replay table, so those documents stay searchable
  known(db)          the sources an index has recorded (its sources table, else its documents)
  covers_all(asked)  whether a scope names every installed source, which means no source filter at all
  spec(name), resolve(word), extra_keys(name), label(name), header_prefixes(), grouped(),
  result_fields(), claimed(rel, besides), module_of(name), is_builtin(name), stat_keys()
  relative_to_places(name, path)   a document's absolute path relative to its reader's named place
  build_roots(c)     the places the collector reads, per source: each reader's named_places

Listing order: the five built-in sources keep the order every list of them has always had (the scope a search
logs, status, the report), so a logged scope stays byte-identical. A reader whose spec sets listed_after comes
right after the source it names (several after one source, and one after another, in run order), and at that
built-in's place when it names a built-in that isn't installed; any other reader, and a loop of listed_after,
follows the built-ins in run order. The report's panels show the built-ins in the order the report has always
shown them in (report_pdf.SOURCE_LABELS), and listed_after places a reader among them the same way (names_in,
report_pdf.source_panels). The tables below (SOURCES to EXTRA_KEYS) are the five built-ins' values from before
the registry, which their specs reproduce (tests/test_s_reader_specs.py); of them only SOURCES (that listing
order), STAT_KEYS and STAT_PREFIXES are still read. The package names no source it doesn't ship: a plug-in reader
declares how it is listed, shown and redacted in its own spec.

stdlib only; runs on /usr/bin/python3 3.9. Importing it does no I/O; the registry is built on first use.
"""
from __future__ import annotations

import contextlib
import importlib
import os
import sqlite3
import sys
import threading
import types
from collections.abc import Mapping
from pathlib import Path

SOURCES = ("convo", "page", "file", "note", "reminder")
GROUPED_SOURCES = ("file", "page")            # only these fold into duplicate groups (fold_and_group)

# How each source names itself in a withheld chunk's line and a withheld title.
SOURCE_LABELS = {"convo": "Session", "file": "File", "page": "Page", "note": "Note", "reminder": "Reminder"}
# The first line of every chunk is one of these headers; result_for strips it for the snippet.
HEADER_PREFIXES = ("Session: ", "File: ", "Page: ", "Note: ", "Reminder · ")

# Every stats counter a run may write, by runs.kind. `status` reads only these names, plus the keys that
# start with one of STAT_PREFIXES: "access.<source>" ("ok" | "denied" | "evicted") and
# "redactions.<RuleID>" (the per-rule redaction counts redact.redact_docs returns).
STAT_KEYS = {
    "collect": ("docs_changed", "docs_unchanged", "docs_deleted", "deletes_refused_cap", "docs_kept_unlisted",
                "chunks_added", "chunks_deleted", "evicted_skipped", "evicted_dirs", "unlisted_dirs", "refused",
                "refused_secret_path", "redactions", "chunks_withheld", "meta_withheld", "pdf_no_text", "too_big",
                "stores_copied", "errors", "docs_missing",      # docs_missing: expired transcripts kept
                "forgotten_skipped", "roots_unreachable",       # what the owner forgot; roots it couldn't reach
                "roots_denied", "roots_refused",                # of those, the ones macOS denies; ones never read
                "cant_tell", "docs_kept_left_out",              # files the disk doesn't say it of; left out, kept
                "docs_removed", "pages_removed", "docs_refused",      # taken out (left out, an app's); of those, refused
                "chats_kept_left_out", "clean_up_due",          # their transcript is gone; the files still hold text
                "names_added", "names_removed", "names_withheld",     # the list of names (readers.names)
                # documents a limit left a part of out; those the secret scan couldn't finish (collect._Left); files there
                # was no time for, and those whose reader doesn't work now (readers.files): the last three wait for the
                # next run
                "truncated", "put_aside", "left", "not_looked"),
    "pages": ("queued", "fetched_ok", "thin", "blocked", "dead", "routed", "skipped", "wayback_ok",
              "wayback_retry", "errors"),
    "job": ("steps_ok", "steps_failed", "embed_exit", "challenger_exit", "replay_exit", "deferred_battery",
            "deferred_gpu", "deployed",        # "deferred_deadline" too until 2026-11-17 (no deadline since)
            "mode", "reason", "deferred_user",    # the scheduler's call for the tick (defer, yield, light, heavy),
                                                  # why, and the heavy steps the user's return ended (77)
            "stopped"),                           # why the last step that had to end did (scheduler.stop_cause), or ""
}
STAT_PREFIXES = ("access.", "redactions.")

# The keys `extra` may carry, per source. Readers write exactly these; result_for reads only these.
EXTRA_KEYS = {
    "convo": ("project", "cwd", "title_source"),           # title_source: customTitle | aiTitle | none
    "file": ("folder", "ext", "pdf_title", "eml_from", "eml_to", "eml_subject"),
    "page": ("url", "fetched_at", "origin", "wayback_ts", "snapshot"),
    "note": ("folder",),
    "reminder": ("list", "open", "due", "done", "store"),
}

# The order a result has always listed the built-in readers' objects in; any other reader's object follows,
# in run order. Only an installed reader's field is in a result.
RESULT_FIELD_ORDER = ("session", "page", "note", "reminder")

# ------------------------------------------------------------------ the registry of this process

_LOCK = threading.RLock()
_STATE = {"registry": None, "building": False, "views": None, "identity": None, "held": 0}


def plugin_paths(profile=None):
    """The profile's plugin_paths (each ~ expanded, NFC). A named profile that can't be read raises
    config.ProfileError: a typo must not silently drop a reader."""
    from hayfind import config
    prof = profile if profile is not None else config.load()
    return prof.path_list("plugin_paths")


def _stat_key(path):
    """What changes when a file or folder is rewritten, replaced, added to or emptied (one stat)."""
    try:
        st = os.stat(path)
    except OSError as e:
        return ("error", e.errno)
    return (st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns)


def _profile_identity():
    """Which profile this process reads (the variable as set, else the default path) and its file as it is."""
    from hayfind import config
    raw = os.environ.get(config.ENV_PROFILE)
    if raw is None:
        path = config.expand(config.DEFAULT_PATH, os.environ)
    else:
        path = config.expand(raw, os.environ) if raw.strip() else raw
    return (raw, path, _stat_key(path))


def _folders_identity(paths):
    """The plug-in folders as they are: a reader file added to or taken out of one changes its folder."""
    return tuple((p, _stat_key(p)) for p in paths or ())


def _current(ident):
    """True while the profile and the plug-in folders the registry was built from are as they were."""
    prof, folders = ident
    return _profile_identity() == prof and _folders_identity([p for p, _ in folders]) == folders


def registry(refresh=False):
    """This process's Registry, built on first use and built again whenever the profile, or a plug-in folder
    it names, has changed since (checked on every call: one stat each), so a long-running server drops a reader
    the profile no longer installs and finds one it newly does. refresh=True builds it again regardless. A
    reader that can't be registered, a built-in included, is in .refused, never raised (_discover). When a
    changed profile can't be read, the readers this process had stay in use until it changes again
    (refresh=True raises instead); inside held() nothing is rebuilt."""
    with _LOCK:
        reg = _STATE["registry"]
        if reg is not None and not refresh:
            ident = _STATE["identity"]
            if _STATE["held"] or ident is None or _current(ident):
                return reg
        if _STATE["building"]:
            raise RuntimeError("the reader registry is being built: a reader can't ask for it at import")
        _STATE["building"] = True
        try:
            prof = _profile_identity()                   # before reading anything: a change from here on shows
            try:
                paths = plugin_paths()
                folders = _folders_identity(paths)
                new = _discover(paths)
            except Exception:
                if reg is None or refresh:
                    raise
                _STATE["identity"] = (prof, _folders_identity([p for p, _ in _STATE["identity"][1]]))
                return reg
        finally:
            _STATE["building"] = False
        _STATE["registry"], _STATE["views"], _STATE["identity"] = new, None, (prof, folders)
        return new


@contextlib.contextmanager
def held():
    """The registry as it is now, kept for the duration: nothing in it changes under a collect run."""
    reg = registry()
    with _LOCK:
        _STATE["held"] += 1
    try:
        yield reg
    finally:
        with _LOCK:
            _STATE["held"] -= 1


def _discover(paths):
    """registry.discover with a built-in that fails put in .refused, not raised: the other readers still load,
    searches go on (its documents stay searchable as a source whose reader is gone), `status` names it, and
    collect counts it as a failed run."""
    from hayfind import registry as R
    try:
        importlib.import_module("hayfind.guard")
    except ImportError as e:
        with _guard_unavailable(e):
            return R.discover(plugin_paths=paths, builtin_errors="refuse")
    return R.discover(plugin_paths=paths, builtin_errors="refuse")


class _GuardUnavailable(types.ModuleType):
    """Stands in for hayfind.guard while the readers are imported for their specs in a process whose guard
    can't load its deny lists. Such a process only searches: it needs what the specs say, never a scan, and
    any use of the guard through it raises the ImportError the real import gave."""

    def __init__(self, err):
        super().__init__("hayfind.guard")
        self.__dict__["_err"] = err

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        raise ImportError("the guard can't load here (%s), so no reader may scan in this process"
                          % self.__dict__["_err"])


@contextlib.contextmanager
def _guard_unavailable(err):
    name = "hayfind.guard"
    stand_in = _GuardUnavailable(err)
    sys.modules[name] = stand_in
    try:
        yield
    finally:
        if sys.modules.get(name) is stand_in:
            del sys.modules[name]
        pkg = sys.modules.get("hayfind")
        if pkg is not None and pkg.__dict__.get("guard") is stand_in:
            del pkg.__dict__["guard"]


def _views():
    """What the code asks of the registry over and over, worked out once per registry."""
    reg = registry()
    with _LOCK:
        v = _STATE["views"]
        if v is not None and v["registry"] is reg:
            return v
        specs = reg.specs()
        listing = _listing(reg, specs)
        fields = [s.result_field for s in specs if s.result_field]
        v = {
            "registry": reg,
            "names": listing,
            "headers": tuple(s.header_prefix for s in specs if s.header_prefix),
            "grouped": frozenset(s.name for s in specs if s.grouped),
            "fields": [f for f in RESULT_FIELD_ORDER if f in fields] + [f for f in fields
                                                                        if f not in RESULT_FIELD_ORDER],
            "claims": [(s.name, s.claims) for s in specs if s.claims is not None],
            "stat_keys": tuple(k for s in specs for k in s.stat_keys),
            "roots": {s.name: [Path(p) for p in s.named_places] for s in specs},
            "places": {s.name: _places(s) for s in specs},
        }
        _STATE["views"] = v
        return v


def _listing(reg, specs, order=SOURCES):
    """The installed sources in listing order (the module doc): the built-ins in `order` (SOURCES' unless the
    caller gives another; a built-in it leaves out follows in SOURCES' order) and every other reader in run
    order, each reader whose listed_after names an installed reader (by its name or an alias) placed right
    after that one, and each whose listed_after names a built-in that isn't installed (by its name) where that
    built-in would be, so one missing built-in moves no other source. A reader whose listed_after names nothing
    else is listed with the rest, in run order; so is a loop of listed_after, at the place of its first reader
    in run order, each of the others right after the one it names."""
    run = [s.name for s in specs]
    parent, after = {}, {}
    for s in specs:
        want = s.listed_after
        if not want or s.name in SOURCES:
            continue
        try:
            target = reg.resolve(want)
        except KeyError:
            if want not in SOURCES:
                continue
            target = want                   # a built-in that isn't installed keeps its place for its readers
        if target != s.name:
            parent[s.name] = target
            after.setdefault(target, []).append(s.name)

    def on_a_loop(name):
        """Whether following listed_after from this reader comes back to it (no root ever reaches it then)."""
        chain, at = set(), name
        while at in parent and at not in chain:
            chain.add(at)
            at = parent[at]
            if at == name:
                return True
        return False

    out, seen = [], set()

    def emit(name):
        if name in seen:
            return
        seen.add(name)
        out.append(name)
        for kid in after.get(name, ()):
            emit(kid)

    for n in [n for n in order if n in SOURCES] + [n for n in SOURCES if n not in order]:
        if n in reg:
            emit(n)
        else:
            for kid in after.get(n, ()):
                emit(kid)
    for n in run:
        if n not in SOURCES and n not in seen and (n not in parent or on_a_loop(n)):
            emit(n)
    for n in run:                       # every installed source is listed, whatever the above missed
        if n not in seen:
            emit(n)
    return out


def names():
    """The installed sources, in listing order (the module doc)."""
    return list(_views()["names"])


def names_in(order):
    """The installed sources in listing order, but with the built-ins in `order` (their names) where names()
    has SOURCES' order: a reader whose listed_after names a source still comes right after it. The report's
    panels keep the order the report has always shown the built-ins in (report_pdf.source_panels)."""
    reg = registry()
    return _listing(reg, reg.specs(), tuple(order))


def run_order(include_off=False, profile=None):
    """The installed sources in the order collect runs them (`after`, then `order`, then name), without the ones
    the profile switches off (switch_state); include_off=True keeps them, for resolving a name a user typed."""
    have = registry().names()
    if include_off:
        return have
    state = switch_state(profile)
    return [s for s in have if state.get(s) != "off"]

# ------------------------------------------------------------------ the profile's switches

# The profile's `sources` object (docs/contracts.md 4.1) switches readers on and off. The contract names three
# built-in sources by what they read; every reader can also be switched by its own name.
SWITCH_KEYS = {"claude_transcripts": "convo", "apple_notes": "note", "apple_reminders": "reminder"}


def _switches(profile):
    """{key: bool} from the profile's `sources` object, keeping only booleans under a reader-shaped key (what
    config's schema lets through)."""
    if profile is None:
        from hayfind import config
        profile = config.load()
    raw = profile.get("sources")
    if not isinstance(raw, dict):
        return {}
    return {str(k): v for k, v in raw.items() if isinstance(v, bool) and isinstance(k, str) and k}


def _switch_target(reg, key):
    """The source a `sources` key switches: a contract key's source (SWITCH_KEYS), else the reader that answers
    to the key as a name or alias (the one alias map every command uses), else the built-in source it is an
    alias of, else the key itself (a source no installed reader serves)."""
    if key in SWITCH_KEYS:
        return SWITCH_KEYS[key]
    try:
        return reg.resolve(key)
    except KeyError:                                     # a built-in that wouldn't load: its aliases still count
        from hayfind.cmd_search import SOURCE_ALIASES
        return SOURCE_ALIASES.get(key, key)


def switch_state(profile=None):
    """{source: "on" | "off" | "missing"} under the profile (a config.Profile; None: the profile as it is now).
    Every installed reader is listed: "off" when one of its switches is false (its contract key in SWITCH_KEYS,
    its own name or any of its aliases), else "on" (a plug-in reader is on unless its switch says
    false). A switch that turns on a key no installed reader answers to lists that key as "missing". Collect
    never reads an "off" source and deletes nothing of it, and no search finds its documents (off_sources)."""
    sw = _switches(profile)
    reg = registry()
    by_source = {}
    for key, on in sw.items():
        by_source.setdefault(_switch_target(reg, key), []).append(on)
    out = {}
    for name in reg.names():
        out[name] = "off" if False in by_source.get(name, ()) else "on"
    for name, vals in sorted(by_source.items()):
        if name not in out and all(vals):
            out[name] = "missing"
    return out


def off_sources(profile=None):
    """The sources no search, show, mark or page fetch may take anything from: every source one of whose switches is
    false. Unlike switch_state it names a source whose reader isn't installed too, so an app that is off stays
    hidden when its reader goes. Read from the profile at each call, never from a mark in the index: a running
    server, and an index nothing has collected since, answer by the profile as it is now. A profile that can't be
    read raises config.ProfileError, so nothing is shown by mistake."""
    sw = _switches(profile)
    if all(sw.values()):
        return frozenset()
    reg = registry()
    return frozenset(_switch_target(reg, k) for k, on in sw.items() if not on)


def off_apps(db, profile=None):
    """{source: how many entries the index still holds of it} for every source that is off (off_sources): kept, and
    hidden from every search. Every count is None without an index (db None)."""
    off = off_sources(profile)
    if db is None or not off:
        return dict.fromkeys(sorted(off))
    n = dict(db.execute("SELECT source, COUNT(*) FROM documents WHERE source IN (%s) GROUP BY source"
                        % ",".join("?" * len(off)), sorted(off)))
    return {s: n.get(s, 0) for s in sorted(off)}

# What is hidden while an app is off, as SQL, so that it is left out before anything is ranked or counted. A
# conversation is what puts a page in the index, so while conversations are off a page counts only when a document
# that is in the index and isn't hidden links to it. links.session_id is a conversation's id, or a document's own.


def link_sql(off, link_alias="l"):
    """(clause, its parameters) that keeps the rows of `links` that don't come from a hidden document; ("1", [])
    when conversations are on."""
    if "convo" not in off:
        return "1", []
    return ("EXISTS (SELECT 1 FROM documents ld WHERE ld.doc_id IN ('convo:' || {l}.session_id, {l}.session_id) AND "
            "ld.source NOT IN ({m}))".format(l=link_alias, m=",".join("?" * len(off))), sorted(off))


def visible_sql(off, doc_alias="d"):
    """(clauses, their parameters) that keep a row of `documents` when it isn't hidden: no document of a source in
    `off`, and no page only hidden documents link to. ([], []) when nothing is off."""
    if not off:
        return [], []
    where, args = ["%s.source NOT IN (%s)" % (doc_alias, ",".join("?" * len(off)))], sorted(off)
    if "convo" in off and "page" not in off:
        seen, more = link_sql(off, "pl")
        where.append("(%s.source != 'page' OR EXISTS (SELECT 1 FROM links pl WHERE pl.url_norm = "
                     "substr(%s.doc_id, 6) AND %s))" % (doc_alias, doc_alias, seen))
        args = args + more
    return where, args


def hidden(db, doc_id, off=None):
    """Whether `doc_id`, a document the index holds, is hidden because an app is off."""
    where, args = visible_sql(off_sources() if off is None else off)
    return bool(where) and db.execute("SELECT 1 FROM documents d WHERE d.doc_id=? AND " + " AND ".join(where),
                                      [doc_id] + args).fetchone() is None


def hidden_pages(db, off):
    """The doc ids of the pages in the index that are hidden though pages are on: those only hidden documents link
    to."""
    if "convo" not in off or "page" in off:
        return set()
    where, args = visible_sql(off)
    return {r[0] for r in db.execute("SELECT d.doc_id FROM documents d WHERE d.source='page' AND NOT (%s)"
                                     % " AND ".join(where), args)}


def switch_keys(name):
    """The profile keys that switch source `name`: its contract key, if it has one, then its own name (any of
    its aliases works too)."""
    return [k for k, v in sorted(SWITCH_KEYS.items()) if v == name] + [name]


def code_order(known=()):
    """names(), then every source in `known` that no installed reader serves, sorted."""
    have = names()
    return have + sorted(set(k for k in known if k and k not in have))


def known(db):
    """The sources an index has recorded: its sources table, or (an index without one) its documents."""
    try:
        rows = db.execute("SELECT name FROM sources").fetchall()
    except sqlite3.OperationalError:
        rows = db.execute("SELECT DISTINCT source FROM documents").fetchall()
    return sorted(set(r[0] for r in rows if r[0]))


def not_installed(known_names):
    """The names in `known_names` that no installed reader serves, sorted."""
    reg = registry()
    return sorted(set(k for k in known_names if k and k not in reg))


def covers_all(asked):
    """True when `asked` names every installed source: such a scope filters nothing, so the documents of a
    reader that is no longer installed are found too."""
    return set(asked or ()) >= set(names())


def spec(name):
    """The installed reader `name`'s spec, else None."""
    reg = registry()
    return reg.get(name) if name in reg else None


def resolve(word):
    """A source name or alias (any case) -> the reader's name; KeyError when no installed reader answers."""
    return registry().resolve(word)


def extra_keys(name):
    """The keys a document of `name` may carry in extra; None when no installed reader serves it."""
    s = spec(name)
    return None if s is None else s.extra_keys


def label(name):
    """How a source names itself in a withheld title or chunk line: its reader's label, else its name."""
    s = spec(name)
    return (s.label if s is not None and s.label else None) or name


def header_prefixes():
    """Every installed reader's chunk header prefix (a snippet starts after it)."""
    return _views()["headers"]


def grouped():
    """The installed sources whose identical copies fold into one result."""
    return _views()["grouped"]


def result_fields():
    """The source-object keys a result carries, in their order (RESULT_FIELD_ORDER, then run order)."""
    return list(_views()["fields"])


def stat_keys():
    """The collect counters the installed readers declare as their own."""
    return _views()["stat_keys"]


def claimed(rel, besides=()):
    """True when an installed reader other than those in `besides` claims the file `rel` (its spec's claims):
    that reader indexes it itself, so no other reader reads it as a whole file."""
    for name, fn in _views()["claims"]:
        if name not in besides and fn(rel):
            return True
    return False


def module_of(name):
    """The module that serves reader `name` (the one collect imports again when it runs it), else None: no
    reader by that name, or a scan that names no module (a functools.partial, say), which is called as it is."""
    reg = registry()
    if name not in reg:
        return None
    origin = reg.origin(name)
    if origin.startswith("builtin:"):
        return origin[len("builtin:"):]
    mod = getattr(reg.get(name).scan, "__module__", None)
    return mod if isinstance(mod, str) and mod else None


def is_builtin(name):
    """True when reader `name` is one of the package's own (a failure there is a bug, not a plug-in's)."""
    reg = registry()
    return name in reg and reg.origin(name).startswith("builtin:")


def _places(spec):
    """A reader's named places as the prefixes its documents' absolute paths start with (NFC, normalised)."""
    import unicodedata
    out = []
    for p in spec.named_places:
        p = os.path.normpath(unicodedata.normalize("NFC", os.path.expanduser(str(p))))
        if os.path.isabs(p) and p not in out:
            out.append(p)
    return tuple(out)


def relative_to_places(name, path):
    """`path` relative to the named place of reader `name` it lies in ("" for the place itself); any other path
    as it is. A reader that walks its place with guard.walk records the folders it couldn't list relative to it,
    and may store its documents' paths absolute (as the contract's example reader does)."""
    if not path or not os.path.isabs(path):
        return path
    places = _views()["places"].get(name, ())
    best = None
    for r in places:
        if (path == r or path.startswith(r.rstrip("/") + "/")) and (best is None or len(r) > len(best)):
            best = r
    if best is None:
        return path
    return "" if path == best else path[len(best.rstrip("/")) + 1:]

# ------------------------------------------------------------------ the places the collector reads


class _Roots(Mapping):
    """source -> [Path]: each installed reader's named_places, read from the registry when looked at (so the
    readers are imported on first use, never while common is still loading). The dict is built once per
    registry (sources._views), so the guard's per-file root lookup costs one dict walk; callers only read it."""

    def _now(self):
        return _views()["roots"]

    def __getitem__(self, key):
        return self._now()[key]

    def __iter__(self):
        return iter(self._now())

    def __len__(self):
        return len(self._now())

    def __contains__(self, key):
        return key in self._now()

    def get(self, key, default=None):
        return self._now().get(key, default)

    def keys(self):
        return self._now().keys()

    def values(self):
        return self._now().values()

    def items(self):
        return self._now().items()

    def __repr__(self):
        return "Roots(%r)" % (self._now(),)


def build_roots(c):
    """The places the collector reads, per source: every installed reader's named_places. `c` (the common
    module) keeps common.ROOTS a plain binding there that a test can patch."""
    del c
    return _Roots()
