"""registry.py - the source-reader registry (docs/contracts.md, part 2).

A reader module declares ``READER = ReaderSpec(...)``, or ``READERS = [...]`` when one module serves
two sources. ``discover()`` finds readers in three places, in this order:

1. the built-in ``hayfind.readers`` package (the modules its ``READER_MODULES`` names, sorted; a package without that
   list: every module in it, by ``pkgutil.iter_modules``);
2. the Python entry-point group ``hayfind.readers`` (sorted by distribution, then entry-point name; read from
   ``importlib.metadata.distributions()``, one distribution per normalised name, the first on sys.path, so
   3.9 and 3.10+ load the same entry points in the same order and name the same distributions);
3. every folder in the profile's ``plugin_paths``, in profile order, each module compiled from its own source
   with nothing written into the folder (``load_plugin_modules``).

A reader whose name or alias collides with one already loaded is refused, and the error names both
readers and where each came from. Refusals are kept in ``Registry.refused``; they raise only when
``strict`` is set, except for the built-ins, whose failures raise unless ``builtin_errors="refuse"`` puts
them in ``Registry.refused`` too.

Standard library only; runs on /usr/bin/python3 3.9 and on the venv's Python. Importing this module
does no I/O.
"""
from __future__ import annotations

import contextlib
import hashlib
import importlib
import importlib.machinery
import importlib.util
import inspect
import json
import os
import pkgutil
import re
import sys
import threading
import unicodedata
from dataclasses import dataclass, fields
from typing import Callable, Optional

API_VERSIONS = (1,)
GROUP = "hayfind.readers"
NAME_RE = re.compile(r"[a-z][a-z0-9_]{1,23}\Z")

# The keys every result carries (docs/contracts.md 3.3). A reader's result_field may not reuse one.
RESERVED_RESULT_KEYS = ("rank", "doc_id", "source", "title", "date", "path", "locations", "snippet",
                        "chunk_seq", "chunk_date", "score_vec", "score_rr", "state", "flags",
                         "full_path", "where", "link", "folder_link", "mac_link", "called", "mentions", "place",
                        "inside")
PROBE_RESULTS = ("ok", "denied", "evicted", "missing")
ON_GONE = ("delete", "missing")
WITHHELD_TITLES = ("id", "path")      # what a withheld document shows after its label
ID_PREFIX_RE = re.compile(r"[a-z][a-z0-9_]{0,23}\Z")   # an id_prefix: what a reader's doc ids start with
ERROR_CODES = ("collision", "bad_spec", "unknown_api", "import_failed")
BUILTIN_ERRORS = ("raise", "refuse")    # what discover() does with a built-in reader that fails

# Contract fields (version 1), in order, then the optional trailing fields of the version 1 amendments.
CONTRACT_FIELDS = ("name", "scan", "api", "aliases", "label", "header_prefix", "extra_keys", "result_field",
                   "result_from_extra", "grouped", "order", "after", "probe", "permissions", "others_words",
                   "named_places")
AMENDMENT_FIELDS = ("result", "on_gone", "meta_prefix", "claims", "stat_keys",
                    "listed_after", "plural", "id_prefix", "describe", "withheld_title", "card_exempt_keys")
CALLABLE_FIELDS = ("scan", "probe", "result", "claims", "describe")
_TUPLE_FIELDS = ("aliases", "extra_keys", "result_from_extra", "after", "permissions", "named_places",
                 "stat_keys", "card_exempt_keys")
_STR_FIELDS = ("label", "header_prefix", "meta_prefix", "listed_after", "plural", "id_prefix")
_BOOL_FIELDS = ("grouped", "others_words")


class RegistryError(Exception):
    """A reader that can't be registered. ``code`` is one of ERROR_CODES; ``reader`` and ``origin`` name
    the refused reader, ``other`` and ``other_origin`` the one it collided with."""

    def __init__(self, code, message, reader=None, origin=None, other=None, other_origin=None):
        if code not in ERROR_CODES:
            raise ValueError("unknown RegistryError code %r" % (code,))
        super().__init__(message)
        self.code = code
        self.message = message
        self.reader = reader
        self.origin = origin
        self.other = other
        self.other_origin = other_origin

    def __str__(self):
        return "%s: %s" % (self.code, self.message)


# Runs on /usr/bin/python3 3.9: no `X | None`, and fields without a default come first.
@dataclass(frozen=True)
class ReaderSpec:
    name: str                    # stored as the document's source; [a-z][a-z0-9_]{1,23}
    scan: Callable               # scan(ctx) generator
    api: int = 1                 # this contract's version; the core refuses an api it doesn't know
    aliases: tuple = ()
    label: str = ""              # shown when a chunk is withheld
    header_prefix: str = ""      # the chunk's first-line prefix, stripped for snippets
    extra_keys: tuple = ()       # the only keys allowed in Doc.extra; anything else is an error
    result_field: Optional[str] = None  # key of this source's object in a result
    result_from_extra: tuple = ()       # extra keys copied into that object
    grouped: bool = False        # identical copies fold into one result with several locations
    order: int = 50              # run order; a reader that consumes another's output runs after it
    after: tuple = ()
    probe: Optional[Callable] = None    # probe(source, fresh=False, stats=None) -> "ok" | "denied" | "evicted" | "missing"
    permissions: tuple = ()      # e.g. ("full_disk_access",); shown by status and doctor
    others_words: bool = False   # holds other people's words (messages, recordings, mail)
    named_places: tuple = ()     # the paths it reads, as shown to the user
    # Optional trailing fields (version 1 amendments).
    result: Optional[Callable] = None   # result(doc_id, extra, db) -> the source object, when it is computed
    on_gone: str = "delete"      # a known document no longer yielded: "delete" it, or keep it as "missing"
    meta_prefix: str = ""        # the meta keys this reader owns start with it (ctx.meta, ctx.meta_out)
    claims: Optional[Callable] = None   # claims(rel_path) -> True when this reader indexes a file itself
    stat_keys: tuple = ()        # extra collect counters this reader writes
    # optional trailing fields (amendment 9)
    listed_after: str = ""       # in every listing this source comes right after the one named; "" puts it after the built-ins, in run order
    plural: str = ""             # the report's title for this source's panel; "" uses label
    id_prefix: str = ""          # what this reader's doc ids start with before the ':', when that isn't its name
    describe: Optional[Callable] = None  # describe(result) -> str, the middle of a result's line in the text output
    withheld_title: str = "id"   # what a withheld document shows after its label: "id" (its doc id's tail) or "path" (its file name)
    card_exempt_keys: tuple = () # line keys whose numbers the card-number rule leaves alone, in this reader's documents only


def _is_name(s):
    return isinstance(s, str) and NAME_RE.match(s) is not None


def _accepts_probe_call(fn):
    """True when fn can be called as fn(source, fresh=..., stats=...); also True when Python can't tell."""
    try:
        sig = inspect.signature(fn)
    except (TypeError, ValueError):
        return True
    try:
        sig.bind("x", fresh=False, stats=None)
    except TypeError:
        return False
    return True


def validate(spec):
    """The problems with `spec`, as a list of strings; an empty list means it is valid. The `api` check
    is included; discover() reports an unknown api with its own error code."""
    if not isinstance(spec, ReaderSpec):
        return ["not a ReaderSpec: %r" % (type(spec).__name__,)]
    out = []
    if not _is_name(spec.name):
        out.append("name %r doesn't match %s" % (spec.name, NAME_RE.pattern))
    if not callable(spec.scan):
        out.append("scan is not callable")
    if isinstance(spec.api, bool) or not isinstance(spec.api, int):
        out.append("api must be an int")
    elif spec.api not in API_VERSIONS:
        out.append("api %d is not one of %s" % (spec.api, API_VERSIONS))
    for f in _TUPLE_FIELDS:
        v = getattr(spec, f)
        if not isinstance(v, tuple):
            out.append("%s must be a tuple" % f)
        elif not all(isinstance(x, str) and x for x in v):
            out.append("%s must hold non-empty strings" % f)
        elif len(set(v)) != len(v):
            out.append("%s holds a duplicate" % f)
    for f in _STR_FIELDS:
        if not isinstance(getattr(spec, f), str):
            out.append("%s must be a str" % f)
    for f in _BOOL_FIELDS:
        if not isinstance(getattr(spec, f), bool):
            out.append("%s must be a bool" % f)
    if isinstance(spec.order, bool) or not isinstance(spec.order, int):
        out.append("order must be an int")
    if isinstance(spec.aliases, tuple):
        for a in spec.aliases:
            if not _is_name(a):
                out.append("alias %r doesn't match %s" % (a, NAME_RE.pattern))
            elif a == spec.name:
                out.append("alias %r repeats the name" % a)
    if isinstance(spec.after, tuple):
        own = (spec.name,) + (spec.aliases if isinstance(spec.aliases, tuple) else ())
        for a in spec.after:
            if not _is_name(a):
                out.append("after names %r, which isn't a reader name" % (a,))
            elif a in own:
                out.append("a reader can't run after itself")
    if spec.result_field is not None:
        if not _is_name(spec.result_field):
            out.append("result_field %r doesn't match %s" % (spec.result_field, NAME_RE.pattern))
        elif spec.result_field in RESERVED_RESULT_KEYS:
            out.append("result_field %r is a key every result already carries" % spec.result_field)
    if isinstance(spec.result_from_extra, tuple) and isinstance(spec.extra_keys, tuple):
        missing = [k for k in spec.result_from_extra if k not in spec.extra_keys]
        if missing:
            out.append("result_from_extra names keys outside extra_keys: %s" % ", ".join(map(str, missing)))
        if spec.result_from_extra and spec.result_field is None:
            out.append("result_from_extra needs a result_field")
    if spec.result is not None and not callable(spec.result):
        out.append("result is not callable")
    if spec.result is not None and spec.result_field is None:
        out.append("result needs a result_field")
    if spec.probe is not None:
        if not callable(spec.probe):
            out.append("probe is not callable")
        elif not _accepts_probe_call(spec.probe):
            out.append("probe must accept (source, fresh=False, stats=None)")
    if spec.claims is not None and not callable(spec.claims):
        out.append("claims is not callable")
    if spec.on_gone not in ON_GONE:
        out.append("on_gone must be one of %s" % (ON_GONE,))
    if isinstance(spec.listed_after, str) and spec.listed_after:
        own = (spec.name,) + (spec.aliases if isinstance(spec.aliases, tuple) else ())
        if not _is_name(spec.listed_after):
            out.append("listed_after names %r, which isn't a reader name" % (spec.listed_after,))
        elif spec.listed_after in own:
            out.append("a reader can't be listed after itself")
    if isinstance(spec.id_prefix, str) and spec.id_prefix and ID_PREFIX_RE.match(spec.id_prefix) is None:
        out.append("id_prefix %r doesn't match %s" % (spec.id_prefix, ID_PREFIX_RE.pattern))
    if spec.describe is not None and not callable(spec.describe):
        out.append("describe is not callable")
    if not isinstance(spec.withheld_title, str) or spec.withheld_title not in WITHHELD_TITLES:
        out.append("withheld_title must be one of %s" % (WITHHELD_TITLES,))
    if isinstance(spec.card_exempt_keys, tuple):
        for k in spec.card_exempt_keys:
            if isinstance(k, str) and k and (":" in k or k.splitlines() != [k]):
                out.append("card_exempt_keys holds %r, a key with a ':' or a line break" % (k,))
    return out


def specs_from_module(mod):
    """The ReaderSpecs a module declares: [READER], or the entries of READERS; [] when it declares none."""
    has_one, has_many = hasattr(mod, "READER"), hasattr(mod, "READERS")
    name = getattr(mod, "__name__", repr(mod))
    if has_one and has_many:
        raise RegistryError("bad_spec", "%s declares both READER and READERS" % name)
    if has_one:
        return [mod.READER]
    if has_many:
        many = mod.READERS
        if not isinstance(many, (list, tuple)):
            raise RegistryError("bad_spec", "%s.READERS must be a list or tuple" % name)
        return list(many)
    return []


def _jsonable(v):
    """Tuples as lists, and every string NFC-normalised (the contract hashes text in NFC)."""
    if isinstance(v, (tuple, list)):
        return [_jsonable(x) for x in v]
    if isinstance(v, dict):
        return {(unicodedata.normalize("NFC", k) if isinstance(k, str) else k): _jsonable(x) for k, x in v.items()}
    if isinstance(v, str):
        return unicodedata.normalize("NFC", v)
    return v


def spec_hash(spec):
    """SHA-256 (lowercase hex) of the sorted, compact JSON of the spec's non-callable fields."""
    d = {f.name: _jsonable(getattr(spec, f.name)) for f in fields(spec) if f.name not in CALLABLE_FIELDS}
    raw = json.dumps(d, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _sha8(s):
    return hashlib.sha256(s.encode("utf-8")).hexdigest()[:8]


def _nfc(s):
    return unicodedata.normalize("NFC", s) if s else s


def _plugin_files(folder):
    try:
        names = sorted(os.listdir(folder))
    except OSError as e:
        raise RegistryError("import_failed", "plug-in folder %s can't be listed: %s" % (folder, e),
                            origin="plugin:%s" % folder)
    return [n for n in names if n.endswith(".py") and not n.startswith(("_", "test_"))
            and os.path.isfile(os.path.join(folder, n))]


class _SourceOnlyLoader(importlib.machinery.SourceFileLoader):
    """A plug-in module's loader: its code is compiled from the file's source every time, so no bytecode cache
    is written beside it (a plug-in folder is code the core only reads, often in a synced folder) or read from
    there (what runs is the source the deny-list reader parses and a deploy copies, never a stale or planted
    cache), whatever the interpreter's own settings are."""

    def get_code(self, fullname):
        path = self.get_filename(fullname)
        return self.source_to_code(self.get_data(path), path)


_NO_BYTECODE_LOCK = threading.Lock()
_NO_BYTECODE = {"depth": 0, "saved": False}


@contextlib.contextmanager
def _no_bytecode():
    """sys.dont_write_bytecode set while a plug-in module runs at import, so a module it imports then (a helper
    beside it) leaves no bytecode either. The value from before the first of any loads at once (another thread's,
    or a plug-in loading a folder at import) is put back when the last ends, whatever ended it."""
    with _NO_BYTECODE_LOCK:
        if _NO_BYTECODE["depth"] == 0:
            _NO_BYTECODE["saved"] = sys.dont_write_bytecode
            sys.dont_write_bytecode = True
        _NO_BYTECODE["depth"] += 1
    try:
        yield
    finally:
        with _NO_BYTECODE_LOCK:
            _NO_BYTECODE["depth"] -= 1
            if _NO_BYTECODE["depth"] == 0:
                sys.dont_write_bytecode = _NO_BYTECODE["saved"]


def load_plugin_modules(paths, on_error=None):
    """Load every ``*.py`` in each folder of `paths` (in that order; files sorted by name; ``_*`` and
    ``test_*`` skipped) as a module named ``hayfind_plugin_<sha8(folder)>_<stem>``.

    Returns [(module, origin)], origin being ``plugin:<file>``. A folder that can't be listed or a file
    that fails to import (an exception, or a SystemExit at import) raises RegistryError("import_failed"),
    unless `on_error` is given: then it is called with the error and loading goes on. A folder listed twice
    (the same real path) is loaded once. `paths` must be a list (or tuple) of folders: one string, bytes or
    path object raises TypeError rather than being read letter by letter.

    Nothing is written into a plug-in folder: each module is compiled from its source (_SourceOnlyLoader),
    and sys.dont_write_bytecode is set while it runs at import and put back afterwards (_no_bytecode)."""
    if isinstance(paths, (str, bytes, os.PathLike)):
        raise TypeError("plugin_paths must be a list of folders, not one %s" % type(paths).__name__)
    out = []
    seen = set()
    for raw in paths or ():
        folder = os.path.realpath(os.path.expanduser(_nfc(str(raw))))
        if folder in seen:
            continue
        seen.add(folder)
        try:
            files = _plugin_files(folder)
        except RegistryError as e:
            if on_error is None:
                raise
            on_error(e)
            continue
        for fn in files:
            path = os.path.join(folder, fn)
            origin = "plugin:%s" % path
            modname = "hayfind_plugin_%s_%s" % (_sha8(folder), fn[:-3])
            mod = sys.modules.get(modname)
            if mod is not None and os.path.realpath(getattr(mod, "__file__", "") or "") == path:
                out.append((mod, origin))
                continue
            try:
                ispec = importlib.util.spec_from_file_location(modname, path,
                                                               loader=_SourceOnlyLoader(modname, path))
                if ispec is None or ispec.loader is None:
                    raise ImportError("no loader for %s" % path)
                mod = importlib.util.module_from_spec(ispec)
                sys.modules[modname] = mod
                with _no_bytecode():
                    ispec.loader.exec_module(mod)
            except (Exception, SystemExit) as e:        # a plug-in's own error, whatever it is (not ^C)
                sys.modules.pop(modname, None)
                err = RegistryError("import_failed", "%s failed to import: %s: %s" % (path, type(e).__name__, e),
                                    origin=origin)
                if on_error is None:
                    raise err
                on_error(err)
                continue
            out.append((mod, origin))
    return out


def _normalise(name):
    return re.sub(r"[-_.]+", "-", name).lower().replace("-", "_")


def _dist_name(dist):
    """(Name as written, Name normalised as importlib.metadata does on 3.10+); ("", "") when unreadable."""
    try:
        name = dist.metadata["Name"] or ""
    except Exception:                                   # a distribution with broken metadata
        name = ""
    return name, _normalise(name)


def _stem_key(dist):
    """The normalised name in the distribution's own folder name (`<name>-<version>.dist-info` or
    `.egg-info`, the part before the first "-"), or "" when it has no such folder."""
    path = getattr(dist, "_path", None)                 # PathDistribution's folder, on 3.9 and later
    if path is None:
        return ""
    stem, ext = os.path.splitext(os.path.basename(str(path).rstrip("/")))
    if ext not in (".dist-info", ".egg-info"):
        return ""
    return _normalise(stem.partition("-")[0])


def _entry_points(group=GROUP):
    """[(dist, name, entry point)] of `group`, sorted by (dist, name).

    Built from importlib.metadata.distributions() on every Python, in sys.path order, keeping the first
    distribution for each key and skipping every later one with the same key. The key is the distribution's
    metadata Name, normalised (runs of "-", "_" and "." become "_", lower case); when the Name can't be read,
    it is the name in its dist-info or egg-info folder name (the part before the first "-"), normalised the
    same way; a distribution with neither is never skipped. Python 3.9's entry_points() keeps every copy of a
    distribution and its EntryPoint has no .dist, so it could name neither the distribution nor the order;
    this way 3.9 (collect) and 3.10+ (the venv) load the same readers, in the same order, with the same
    origins. Native 3.10+ entry_points() keys on the folder name first and the Name second, so a distribution
    whose Name differs from its folder name is de-duplicated by its Name here, not by its folder."""
    try:
        from importlib import metadata
    except ImportError:                                 # pragma: no cover (3.8 and older)
        return []
    out, seen = [], set()
    for dist in metadata.distributions():
        name, key = _dist_name(dist)
        key = key or _stem_key(dist)
        if key:
            if key in seen:
                continue
            seen.add(key)
        try:
            eps = list(dist.entry_points)
        except Exception:                               # an unreadable entry_points.txt: none from it
            continue
        for ep in eps:
            if getattr(ep, "group", None) == group:
                out.append((name, ep.name, ep))
    out.sort(key=lambda t: (t[0], t[1]))
    return out


def _specs_from_object(obj):
    if isinstance(obj, ReaderSpec):
        return [obj]
    if isinstance(obj, (list, tuple)):
        return list(obj)
    return specs_from_module(obj)


class Registry:
    """The readers one run may use, keyed by name, with their origins and alias map."""

    def __init__(self):
        self._specs = {}
        self._origins = {}
        self._words = {}            # name or alias -> reader name
        self._result_fields = {}    # result_field -> reader name
        self.refused = []           # RegistryError, in the order they happened

    # ---------------------------------------------------------------- building

    def add(self, spec, origin):
        """Register one spec, or raise RegistryError (unknown_api, bad_spec or collision)."""
        if not isinstance(spec, ReaderSpec):
            raise RegistryError("bad_spec", "%s: not a ReaderSpec (%s)" % (origin, type(spec).__name__),
                                origin=origin)
        if not isinstance(spec.api, bool) and isinstance(spec.api, int) and spec.api not in API_VERSIONS:
            raise RegistryError("unknown_api", "reader %r from %s wants api %d; this core knows %s"
                                % (spec.name, origin, spec.api, API_VERSIONS), reader=spec.name, origin=origin)
        problems = validate(spec)
        if problems:
            raise RegistryError("bad_spec", "reader %r from %s: %s" % (spec.name, origin, "; ".join(problems)),
                                reader=spec.name, origin=origin)
        for word in (spec.name,) + spec.aliases:
            other = self._words.get(word)
            if other is not None:
                raise RegistryError(
                    "collision", "reader %r from %s uses %r, which reader %r from %s already has"
                    % (spec.name, origin, word, other, self._origins[other]),
                    reader=spec.name, origin=origin, other=other, other_origin=self._origins[other])
        if spec.result_field is not None and spec.result_field in self._result_fields:
            other = self._result_fields[spec.result_field]
            raise RegistryError(
                "collision", "reader %r from %s uses result_field %r, which reader %r from %s already has"
                % (spec.name, origin, spec.result_field, other, self._origins[other]),
                reader=spec.name, origin=origin, other=other, other_origin=self._origins[other])
        self._specs[spec.name] = spec
        self._origins[spec.name] = origin
        for word in (spec.name,) + spec.aliases:
            self._words[word] = spec.name
        if spec.result_field is not None:
            self._result_fields[spec.result_field] = spec.name

    def _offer(self, spec, origin, strict):
        try:
            self.add(spec, origin)
        except RegistryError as e:
            self.refused.append(e)
            if strict:
                raise

    def _refuse(self, err, strict):
        self.refused.append(err)
        if strict:
            raise err

    def _remove(self, name):
        spec = self._specs.pop(name)
        self._origins.pop(name, None)
        for word in (spec.name,) + spec.aliases:
            if self._words.get(word) == name:
                del self._words[word]
        if spec.result_field is not None and self._result_fields.get(spec.result_field) == name:
            del self._result_fields[spec.result_field]

    def _cycles(self):
        """The readers caught in an `after` cycle, as sorted lists, one per strongly connected group."""
        deps = {n: sorted(set(self._words[a] for a in s.after if a in self._words)) for n, s in self._specs.items()}
        index, low, stack, on, groups, counter = {}, {}, [], set(), [], [0]

        def visit(v):                                   # Tarjan; the registries are small, recursion is fine
            index[v] = low[v] = counter[0]
            counter[0] += 1
            stack.append(v)
            on.add(v)
            for w in deps[v]:
                if w not in index:
                    visit(w)
                    low[v] = min(low[v], low[w])
                elif w in on:
                    low[v] = min(low[v], index[w])
            if low[v] == index[v]:
                group = []
                while True:
                    w = stack.pop()
                    on.discard(w)
                    group.append(w)
                    if w == v:
                        break
                if len(group) > 1 or v in deps[v]:
                    groups.append(sorted(group))
        for v in sorted(deps):
            if v not in index:
                visit(v)
        return sorted(groups)

    def _refuse_cycles(self, strict, refuse_builtins=False):
        """discover()'s last step: a reader in an `after` cycle is refused (bad_spec naming the cycle), so the
        rest keep a run order. A cycle made only of built-ins raises, or with refuse_builtins every reader in
        it is refused; in a mixed one the others are refused."""
        while True:
            groups = self._cycles()
            if not groups:
                return
            for group in groups:
                cycle = ", ".join(group)
                outside = [n for n in group if not self._origins[n].startswith("builtin:")]
                if not outside and refuse_builtins:
                    outside = list(group)
                if not outside:
                    raise RegistryError("bad_spec", "built-in readers' `after` form a cycle among: %s" % cycle,
                                        reader=group[0], origin=self._origins[group[0]])
                for n in outside:
                    origin = self._origins[n]
                    self._remove(n)
                    self._refuse(RegistryError("bad_spec", "reader %r from %s is in an `after` cycle among: %s"
                                               % (n, origin, cycle), reader=n, origin=origin), strict)

    # ---------------------------------------------------------------- reading

    def __contains__(self, name):
        return name in self._specs

    def __len__(self):
        return len(self._specs)

    def __iter__(self):
        return iter(self.names())

    def specs(self):
        """The specs in run order."""
        return [self._specs[n] for n in self.names()]

    def names(self):
        """Reader names in run order: topological on `after` (each entry a reader's name or alias; ones no
        installed reader answers to are ignored), ties broken by `order`, then by name. A cycle raises
        RegistryError("bad_spec")."""
        deps = {n: set(self._words[a] for a in s.after if a in self._words) for n, s in self._specs.items()}
        done, out = set(), []
        while len(out) < len(deps):
            ready = [n for n in deps if n not in done and deps[n] <= done]
            if not ready:
                stuck = sorted(n for n in deps if n not in done)
                raise RegistryError("bad_spec", "readers' `after` form a cycle among: %s" % ", ".join(stuck))
            nxt = min(ready, key=lambda n: (self._specs[n].order, n))
            done.add(nxt)
            out.append(nxt)
        return out

    def get(self, name):
        """The spec of reader `name`; KeyError when it isn't installed."""
        try:
            return self._specs[name]
        except KeyError:
            raise KeyError("no reader named %r" % (name,)) from None

    def resolve(self, word):
        """A reader name or alias (case-insensitive, NFC) -> the reader's name. KeyError, listing the
        choices, when nothing matches: a typo must never widen a search."""
        w = _nfc(str(word)).strip().lower()
        if w in self._words:
            return self._words[w]
        raise KeyError("no reader is called %r (known: %s)" % (word, ", ".join(sorted(self._words))))

    def alias_map(self):
        """{word: reader name} for every name and alias, sorted by word."""
        return {w: self._words[w] for w in sorted(self._words)}

    def origin(self, name):
        """Where reader `name` came from: builtin:<module>, entry_point:<dist>:<name> or plugin:<file>."""
        try:
            return self._origins[name]
        except KeyError:
            raise KeyError("no reader named %r" % (name,)) from None

    def code_order(self, known=()):
        """Installed readers in run order, then any `known` source (rows of the index's sources table) with
        no reader installed, sorted, so their documents keep a code and stay searchable."""
        installed = self.names()
        rest = sorted(set(k for k in known if k not in self._specs))
        return installed + rest


def discover(plugin_paths=(), entry_points=True, builtin_package="hayfind.readers", strict=False,
             builtin_errors="raise"):
    """Build a Registry from the built-ins, then entry points, then `plugin_paths` (see the module doc).

    By default (builtin_errors="raise") the built-ins must load cleanly: any failure there raises.
    builtin_errors="refuse" puts a built-in that fails (its package or its module won't import, at import it
    raises anything or exits, its spec can't be registered, or built-ins alone form an `after` cycle) in
    `.refused` like any other reader, and the rest load: for a process that must keep searching and say what
    is wrong (`status`), where a raise would stop it. Other refusals go to `.refused` and raise only with
    `strict` (which raises a refused built-in too). Last, a reader in an `after` cycle is refused (bad_spec
    naming the cycle) so the rest keep a run order; a cycle among built-ins raises unless they are refused.
    `plugin_paths` must be a list: one string raises TypeError."""
    if isinstance(plugin_paths, (str, bytes, os.PathLike)):
        raise TypeError("plugin_paths must be a list of folders, not one %s" % type(plugin_paths).__name__)
    if builtin_errors not in BUILTIN_ERRORS:
        raise ValueError("builtin_errors must be one of %s, not %r" % (BUILTIN_ERRORS, builtin_errors))
    refuse_builtins = builtin_errors == "refuse"
    caught = (Exception, SystemExit) if refuse_builtins else (Exception,)   # never ^C
    reg = Registry()

    if builtin_package:
        found = []
        try:
            pkg = importlib.import_module(builtin_package)
        except caught as e:
            err = RegistryError("import_failed", "built-in readers %s failed to import: %s: %s"
                                % (builtin_package, type(e).__name__, e), origin="builtin:%s" % builtin_package)
            if not refuse_builtins:
                raise err
            reg._refuse(err, strict)
        else:
            found = sorted(info.name for info in pkgutil.iter_modules(getattr(pkg, "__path__", []) or [])
                           if not info.name.startswith("_"))
            named = getattr(pkg, "READER_MODULES", None) # the package's own word on which of them hold a reader
            if named is not None:
                found = sorted(named)
        for short in found:
            modname = "%s.%s" % (builtin_package, short)
            origin = "builtin:%s" % modname
            try:
                mod = importlib.import_module(modname)
            except caught as e:
                err = RegistryError("import_failed", "built-in reader %s failed to import: %s: %s"
                                    % (modname, type(e).__name__, e), origin=origin)
                if not refuse_builtins:
                    raise err
                reg._refuse(err, strict)
                continue
            if not refuse_builtins:
                for spec in specs_from_module(mod):
                    reg.add(spec, origin)               # a built-in that can't register is a bug: raise
                continue
            try:
                specs = specs_from_module(mod)
            except RegistryError as e:
                e.origin = e.origin or origin
                reg._refuse(e, strict)
                continue
            for spec in specs:
                reg._offer(spec, origin, strict)

    if entry_points:
        for dist, name, ep in _entry_points(GROUP):
            origin = "entry_point:%s:%s" % (dist or "?", name)
            try:
                obj = ep.load()
                specs = _specs_from_object(obj)
            except RegistryError as e:
                e.origin = e.origin or origin
                reg._refuse(e, strict)
                continue
            except (Exception, SystemExit) as e:        # a plug-in's own error (not ^C)
                reg._refuse(RegistryError("import_failed", "entry point %s failed to load: %s: %s"
                                          % (origin, type(e).__name__, e), origin=origin), strict)
                continue
            for spec in specs:
                reg._offer(spec, origin, strict)

    def _err(e):
        reg._refuse(e, strict)

    for mod, origin in load_plugin_modules(plugin_paths, on_error=_err):
        try:
            specs = specs_from_module(mod)
        except RegistryError as e:
            e.origin = e.origin or origin
            reg._refuse(e, strict)
            continue
        for spec in specs:
            reg._offer(spec, origin, strict)
    reg._refuse_cycles(strict, refuse_builtins)
    return reg
