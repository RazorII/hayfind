"""config.py - the profile (docs/contracts.md, part 4).

One JSON file says how one Mac runs hayfind. It is read from, in this order: the `path` argument, the
HAYFIND_PROFILE variable, ~/.config/hayfind/profile.json. A missing file at the default path means the
defaults; a missing file at a path someone named is an error, so a typo can't silently drop the roots.
Objects merge deeply into the defaults; lists and null replace. A value of the wrong type on a known key
raises ProfileError naming the key; an unknown key (one with a dot in its name included: keys nest, they are
never written dotted) is left out of the profile and listed in `Profile.warnings`. The folder keys (FOLDER_KEYS) are
checked by hayfind.locations. Only profile_store.py writes the file; it works on parse()'s object, which still holds
the unknown keys.

The module is called `config` because the standard library already has a module named `profile`.

    hayfind-run config get KEY | show | defaults | check FILE | schema
    exit 0 ok, 2 usage, 3 invalid profile

Standard library only; runs on /usr/bin/python3 3.9 and on the venv's Python. Importing it does no I/O.
"""
from __future__ import annotations

import argparse
import copy
import json
import math
import os
import re
import sys
import unicodedata

CONTRACT = "profile"
# A profile with `roots` is version 1, and so is one that doesn't say. One with `locations` is NEWEST_VERSION; this
# hayfind reads both.
CONTRACT_VERSION = 1
NEWEST_VERSION = 2
DEFAULT_PATH = "~/.config/hayfind/profile.json"
ENV_PROFILE = "HAYFIND_PROFILE"
ENV_HOME = "HAYFIND_HOME"
DEFAULT_HOME = "~/.hayfind"
LOG_DIR = "~/Library/Logs/hayfind"
BASE_PATH = ("/usr/bin", "/bin", "/usr/sbin", "/sbin")       # the PATH every job starts from

ERROR_CODES = ("unreadable", "not_json", "not_object", "wrong_contract", "newer_version", "bad_value")
EXIT_OK, EXIT_USAGE, EXIT_INVALID = 0, 2, 3

# The defaults: the block in docs/contracts.md 4.1, with the version 1 amendments (roots is empty).
_DEFAULTS = {
    "contract": "profile", "contract_version": 1,
    "tier": "small",
    "models": {"embedder": "f2llm-v2-0.6b", "reranker": None, "device": "auto"},
    "roots": [],
    "sources": {"claude_transcripts": True, "apple_notes": False, "apple_reminders": False},
    "exclude": {"paths": [], "marker_file": ".hayfind-ignore"},
    "tags": {"marker_file": None, "depth": 1},
    "plugin_paths": [],
    "schedule": {"policy": "idle", "idle_min_s": 300, "heavy_needs_ac": True, "light_on_battery": False,
                 "thermal_max": "nominal", "pressure_max": "normal", "quiet_hours": None},
    "memory": {"reranker_min_free_gib": None, "max_model_procs": 1},
    "timezone": None,
    "notify": {"backend": "macos"},
    "launchd": {"label_prefix": "io.github.razorii.hayfind"},
    "tools": {},
    "pools": {},
}


class ProfileError(ValueError):
    """A profile that can't be used. `code` is one of ERROR_CODES; `key` is the dotted key at fault, if any."""

    def __init__(self, code, message, key=None, path=None):
        if code not in ERROR_CODES:
            raise ValueError("unknown ProfileError code %r" % (code,))
        super().__init__(message)
        self.code = code
        self.key = key
        self.path = path
        self.message = message

    def __str__(self):
        return "%s: %s" % (self.code, self.message)


def defaults():
    """A deep copy of the default profile."""
    return copy.deepcopy(_DEFAULTS)

# ------------------------------------------------------------------ the schema

_NAME = re.compile(r"[a-z][a-z0-9_]{0,63}\Z")
# A reader's name, as the registry takes it (registry.NAME_RE; test_s_config checks they agree). sources.<name>,
# readers.<name> and a pool's sources name readers, so they take this one.
_READER = re.compile(r"[a-z][a-z0-9_]{1,23}\Z")
_READER_PARENTS = ("sources", "readers")
# launchd.label_prefix: reverse DNS, as labels.check_prefix takes it (test_s_config checks they agree; the
# labels module is not imported here).
_PREFIX = re.compile(r"[A-Za-z][A-Za-z0-9-]*(?:\.[A-Za-z0-9][A-Za-z0-9-]*)+\Z")
MAX_PREFIX = 200
_HHMM = r"(?:[01][0-9]|2[0-3]):[0-5][0-9]"
_QUIET = re.compile(r"%s-%s\Z" % (_HHMM, _HHMM))
TIERS = ("exact", "small", "medium", "large")
DEVICES = ("auto", "mps", "cpu")
THERMAL = ("nominal", "fair", "serious", "critical")          # macOS thermal states
PRESSURE = ("normal", "warn", "critical")                     # macOS memory-pressure levels
POLICIES = ("idle", "light", "off")                           # schedule.policy (scheduler.POLICIES)
BIG = ("idle", "night", "never")                              # schedule.big: when big jobs run
NEW = ("now", "idle", "night")                                # schedule.new: when new files are embedded
SCANS = ("index", "pdf", "none")                              # scans.answer
SHARE = ("counts", "names")                                   # suggest.share
MARK = "going_back"                        # in a profile written for 0.1.6 (profile_store.going_back)
LENIENT = ("order", "order.first")         # a wrong value is left out, with a warning: an order stops no run
NOT_FIRST = " (ignored, so hayfind's own order is used)"
FOLDER_KEYS = ("locations", "id_roots", "exclude.patterns")   # beside `roots` and `exclude.paths`; hayfind.locations


def _v_name(v):
    return None if _NAME.match(v) else "must be a lowercase name ([a-z][a-z0-9_]*)"


def _v_nonempty(v):
    return None if v.strip() else "must not be empty"


def _v_path(v):
    if not v.strip():
        return "must not be empty"
    return None if v.startswith(("/", "~/")) or v == "~" else "must be an absolute path or start with ~/"


def _v_paths(v):
    for x in v:
        if not isinstance(x, str):
            return "must hold strings"
        bad = _v_path(x)
        if bad:
            return "holds %r, which %s" % (x, bad)
    return None


def _v_strings(v):
    return None if all(isinstance(x, str) and x for x in v) else "must hold non-empty strings"


def _v_first(v):
    from hayfind import order
    return order.wrong(v)


def _v_names(v):
    for x in v:
        if not isinstance(x, str) or not _READER.match(x):
            return "must hold reader names ([a-z][a-z0-9_], 2 to 24 characters)"
    return None


def _v_quiet(v):
    return None if _QUIET.match(v) else "must look like 22:00-07:00"


def _v_night(v):
    if not _QUIET.match(v):
        return "must look like 01:00-06:00"
    return "must not start and end at the same time" if v[:5] == v[6:] else None


def _v_timezone(v):
    try:
        import zoneinfo
    except ImportError:                                 # pragma: no cover (3.8 and older)
        return None
    try:
        zoneinfo.ZoneInfo(v)
    except Exception:
        return "is not a time zone this Mac knows (an IANA name such as America/New_York)"
    return None


_AGENT = re.compile(r"[\x20-\x7e]{1,200}\Z")              # a user agent: printable ASCII
_FETCHER = re.compile(r"[a-z][a-z0-9_]{0,23}\Z")          # a page fetcher's name (fetch.ROUTE_NAME_RE)


def _v_agent(v):
    return None if _AGENT.match(v) else "must be 1 to 200 printable ASCII characters"


def _v_fetcher(v):
    return None if _FETCHER.match(v) else "must be a page fetcher's name ([a-z][a-z0-9_], up to 24 characters)"


def _v_addresses(v):
    if isinstance(v, str):
        return _v_nonempty(v)
    if not v:
        return "must name at least one address"
    return _v_strings(v)


def _v_prefix(v):
    if len(v) > MAX_PREFIX:
        return "may be at most %d characters" % MAX_PREFIX
    return None if _PREFIX.match(v) else "must be a reverse-DNS name (like io.github.razorii.hayfind)"


def _v_min(n):
    def check(v):
        return None if v >= n else "must be %s or more" % n
    return check


def _v_range(lo, hi):
    def check(v):
        return None if lo <= v <= hi else "must be between %s and %s" % (lo, hi)
    return check


class Field:
    """One schema entry: the JSON types it accepts ("str", "int", "number", "bool", "list", "object",
    "null"), an optional enum and validator, its default, and whether its object is open (not checked
    below it)."""

    __slots__ = ("types", "enum", "check", "default", "open", "doc")

    def __init__(self, types, enum=None, check=None, default=None, open=False, doc=""):
        self.types = tuple(types.split("|")) if isinstance(types, str) else tuple(types)
        self.enum = tuple(enum) if enum else None
        self.check = check
        self.default = default
        self.open = open
        self.doc = doc

    def describe(self):
        d = {"type": "|".join(self.types)}
        if self.enum:
            d["enum"] = list(self.enum)
        if self.default is not None:
            d["default"] = self.default
        if self.open:
            d["open"] = True
        if self.doc:
            d["doc"] = self.doc
        return d


def _d(key):
    """The default of a dotted key in the defaults block (None when it isn't there)."""
    cur = _DEFAULTS
    for part in key.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return None
        cur = cur[part]
    return copy.deepcopy(cur)


# Every key of the 4.1 block, plus the additions the contract allows (unknown fields are ignored, so new
# optional keys need no version change). "<name>" stands for any lowercase name.
SCHEMA = {
    "contract": Field("str", enum=(CONTRACT,), default=CONTRACT),
    "contract_version": Field("int", check=_v_min(1), default=CONTRACT_VERSION),
    "tier": Field("str", enum=TIERS, default=_d("tier"), doc="which models run (the rows of tiers.json)"),
    "models": Field("object", default=_d("models")),
    "models.embedder": Field("str|null", default=_d("models.embedder"),
                             doc="the main embedder (a row of models.MODELS)"),
    "models.reranker": Field("str|null", default=None),
    "models.device": Field("str", enum=DEVICES, default="auto"),
    "models.challenger": Field("str|null", default=None, doc="a second embedder built beside the main one"),
    "models.dtype": Field("str", enum=("auto", "bfloat16", "float16"), default="auto",
                          doc="the dtype an embedder's vector space is built in (part of its lock); auto: the "
                              "tier's, unless setup's timing probe chose one"),
    "roots": Field("list", check=_v_paths, default=[]),
    "locations": Field("list|null", default=None, doc="the folders to index and to leave out; in place of roots and "
                                                      "exclude.paths in a version 2 profile"),
    "id_roots": Field("list|null", default=None, doc="the folders document ids are made from; hayfind writes it"),
    "sources": Field("object", default=_d("sources")),
    "sources.<name>": Field("bool"),
    "exclude": Field("object", default=_d("exclude")),
    "exclude.paths": Field("list", check=_v_paths, default=[]),
    "exclude.marker_file": Field("str|null", check=_v_nonempty, default=".hayfind-ignore"),
    "exclude.dir_names": Field("list", check=_v_strings, default=[],
                               doc="folder names never descended into, wherever they are; a name matches in any "
                                   "letter case and Unicode form, as a case-insensitive volume compares names (a "
                                   "sharp s matches \"ss\", a name in NFC matches it in NFD), and a symlinked file "
                                   "whose target lies under one is not read"),
    "exclude.patterns": Field("list", default=[], doc="file name patterns left out in every folder (beside "
                                                      "locations only)"),
    "archives": Field("bool", default=True, doc="whether hayfind looks into archives (locations.archives_on)"),
    "tags": Field("object", default=_d("tags")),
    "tags.marker_file": Field("str|null", check=_v_nonempty, default=None),
    "tags.depth": Field("int", check=_v_range(0, 8), default=1),
    "plugin_paths": Field("list", check=_v_paths, default=[]),
    "schedule": Field("object", default=_d("schedule")),
    "schedule.policy": Field("str", enum=POLICIES, default="idle", doc="the key before schedule.big and schedule.new"),
    "schedule.big": Field("str", enum=BIG, default="idle", doc="when big jobs run"),
    "schedule.new": Field("str", enum=NEW, default="now", doc="when new and changed files are embedded"),
    "schedule.night": Field("str", check=_v_night, default="01:00-06:00", doc="the hours night means"),
    "schedule.idle_min_s": Field("int", check=_v_min(0), default=300),
    "schedule.heavy_needs_ac": Field("bool", default=True),
    "schedule.light_on_battery": Field("bool", default=False),
    "schedule.thermal_max": Field("str", enum=THERMAL, default="nominal"),
    "schedule.pressure_max": Field("str", enum=PRESSURE, default="normal"),
    "schedule.quiet_hours": Field("str|null", check=_v_quiet, default=None),
    "memory": Field("object", default=_d("memory")),
    "memory.reranker_min_free_gib": Field("number|null", check=_v_min(0), default=None),
    "memory.max_model_procs": Field("int", check=_v_min(1), default=1),
    "timezone": Field("str|null", check=_v_timezone, default=None,
                      doc="the zone a new index is created in; null means the system's zone"),
    "notify": Field("object", default=_d("notify")),
    "notify.backend": Field("str", check=_v_name, default="macos"),
    "notify.subject_prefix": Field("str|null", default=None,
                                   doc="every alert subject's prefix; null: the backend's own, else 'hayfind: '"),
    "notify.smtp": Field("object", doc="the smtp backend's server"),
    "notify.smtp.host": Field("str", check=_v_nonempty),
    "notify.smtp.port": Field("int|null", check=_v_range(1, 65535), default=None,
                              doc="null: 465 with ssl, else 587"),
    "notify.smtp.security": Field("str", enum=("starttls", "ssl"), default="starttls"),
    "notify.smtp.from": Field("str", check=_v_nonempty),
    "notify.smtp.to": Field("str|list", check=_v_addresses, doc="one address or a list"),
    "notify.smtp.user": Field("str|null", check=_v_nonempty, default=None, doc="null: from"),
    "notify.smtp.keychain_service": Field("str|null", check=_v_nonempty, default=None,
                                          doc="the login-Keychain service whose item holds the password, read when "
                                              "a mail goes out; a name, never the password. null: no login"),
    "notify.<name>": Field("object", open=True, doc="settings of a plug-in notify backend; it checks them itself"),
    "launchd": Field("object", default=_d("launchd")),
    "launchd.label_prefix": Field("str", check=_v_prefix, default="io.github.razorii.hayfind"),
    "tools": Field("object", default={}),
    "tools.extra_path": Field("list", check=_v_paths, default=[],
                              doc="folders added after /usr/bin:/bin:/usr/sbin:/sbin in every job's PATH"),
    "tools.<name>": Field("str", check=_v_path, doc="the absolute path of one external tool"),
    "pools": Field("object", default={}),
    "pools.<name>": Field("object"),
    "pools.<name>.sources": Field("list", check=_v_names, default=[]),
    "pools.<name>.path_prefixes": Field("list", check=_v_paths, default=[]),
    "pools.<name>.deny_path_prefixes": Field("list", check=_v_paths, default=[]),
    "readers": Field("object", default={}),
    "readers.<name>": Field("object", open=True, doc="settings of one reader; the reader checks them itself"),
    "gpu": Field("object", default={}),
    "gpu.lock_dir": Field("str|null", check=_v_path, default=None,
                          doc="the folder holding the GPU lock; null means <state>/run"),
    "pages": Field("object", default={}),
    "pages.fetch": Field("bool", default=False, doc="fetch linked pages; this sends their URLs off the Mac"),
    "pages.user_agent": Field("str|null", check=_v_agent, default=None,
                              doc="the User-Agent of every page request; null: the core's own"),
    "pages.fetcher": Field("str|null", check=_v_fetcher, default=None,
                           doc="the page fetcher to use; null: the first one installed"),
    "pages.helper_python": Field("str|null", check=_v_path, default=None,
                                 doc="the interpreter a route's helper runs on, for routes that use it"),
    "scans": Field("object", default={}),
    "scans.answer": Field("str|null", enum=SCANS, default=None, doc="the answer about scanned PDFs"),
    "names": Field("object", default={}),
    "names.search": Field("bool", default=False, doc="let searches find files no reader takes, by name"),
    "order": Field("object", default={}),
    "order.first": Field("list", check=_v_first, default=[],
                         doc="what search by meaning gets ready first: notes, files, … or folders"),
    "suggest": Field("object", default={}),
    "suggest.share": Field("str", enum=SHARE, default="counts",
                           doc="what the setup server may tell an app about folders"),
    "bench": Field("object", default={}),
    "bench.dir": Field("str|null", check=_v_path, default=None,
                       doc="the embedding benchmark folder whose model rows the install's drift check compares"),
    "log": Field("object", default={}),
    "log.owner_initiator": Field("str", check=_v_name, default="owner",
                                 doc="the initiator recorded for the owner's own searches"),
    "log.owner_askers": Field("list", check=_v_strings, default=["cli"],
                              doc="the askers whose searches naming no initiator are the owner's"),
}


def schema_entry(dotted):
    """(pattern, Field) for a dotted key, matching '<name>' wildcards; (None, None) for an unknown key.
    An exact entry wins over a wildcard one (tools.extra_path over tools.<name>); a key below an open
    object gets that object's entry."""
    if dotted in SCHEMA:
        return dotted, SCHEMA[dotted]
    parts = dotted.split(".")
    best = None
    for pat, fld in SCHEMA.items():
        pp = pat.split(".")
        if len(pp) != len(parts):
            continue
        ok, wild = True, 0
        for i, (a, b) in enumerate(zip(pp, parts)):
            if a == "<name>":
                rx = _READER if i == 1 and pp[0] in _READER_PARENTS else _NAME
                if not rx.match(b):
                    ok = False
                    break
                wild += 1
            elif a != b:
                ok = False
                break
        if ok and (best is None or wild < best[0]):
            best = (wild, pat, fld)
    if best:
        return best[1], best[2]
    for n in range(len(parts) - 1, 0, -1):              # a key below an open object (readers.<name>.*)
        pat, fld = schema_entry(".".join(parts[:n]))
        if fld is not None and fld.open:
            return pat, fld
    return None, None


def _type_ok(v, types):
    for t in types:
        if t == "null" and v is None:
            return True
        if t == "str" and isinstance(v, str):
            return True
        if t == "bool" and isinstance(v, bool):
            return True
        if t == "int" and isinstance(v, int) and not isinstance(v, bool):
            return True
        if t == "number" and isinstance(v, (int, float)) and not isinstance(v, bool):
            return True
        if t == "list" and isinstance(v, list):
            return True
        if t == "object" and isinstance(v, dict):
            return True
    return False


def _wrong(dotted, v, fld):
    """What is wrong with the value of a key the schema has, or None."""
    if not _type_ok(v, fld.types):
        return "%s must be %s, not %s" % (dotted, " or ".join(fld.types), _json_type(v))
    if v is None:
        return None
    if fld.enum and v not in fld.enum:
        return "%s must be one of %s, not %r" % (dotted, ", ".join(fld.enum), v)
    bad = fld.check(v) if fld.check is not None else None
    return "%s %s" % (dotted, bad) if bad else None


def _check_tree(data, prefix, warnings, path):
    """Check every key of `data` (a user's profile, before merging) against SCHEMA. Returns a copy without the
    unknown keys and the LENIENT ones with a wrong value, each of which gets a warning: an ignored key must not reach
    the merged profile."""
    kept = {}
    for k, v in data.items():
        dotted = "%s.%s" % (prefix, k) if prefix else str(k)
        if "." in str(k):
            warnings.append("unknown key %s (ignored; keys nest: write %s as an object)" % (dotted, k))
            continue
        pat, fld = schema_entry(dotted)
        if fld is None:
            warnings.append("unknown key %s (ignored)" % dotted)
            continue
        kept[k] = v
        if dotted in FOLDER_KEYS:                           # _check_folders, with a sentence for each mistake
            continue
        bad = _wrong(dotted, v, fld)
        if bad and dotted in LENIENT:
            del kept[k]
            warnings.append(bad + NOT_FIRST)
            continue
        if bad:
            raise ProfileError("bad_value", bad, key=dotted, path=path)
        if isinstance(v, dict) and not fld.open:
            kept[k] = _check_tree(v, dotted, warnings, path)
    return kept


def _check_folders(prof, warnings, path):
    """The folder keys of a profile, checked by hayfind.locations."""
    from hayfind import locations
    try:
        rows = locations.settings(prof.get, prof._env).rows
    except locations.LocationsError as e:
        raise ProfileError("bad_value", str(e).partition(": ")[2], key=e.key, path=path)
    if rows is None:
        warnings.append("exclude.patterns counts only beside locations (ignored)")


def _json_type(v):
    if v is None:
        return "null"
    if isinstance(v, bool):
        return "a bool"
    if isinstance(v, (int, float)):
        return "a number"
    if isinstance(v, str):
        return "a string"
    if isinstance(v, list):
        return "a list"
    if isinstance(v, dict):
        return "an object"
    return type(v).__name__


def at(data, dotted):
    """The value at a dotted key of plain JSON data, or None."""
    for part in dotted.split("."):
        if not isinstance(data, dict) or part not in data:
            return None
        data = data[part]
    return copy.deepcopy(data)


def old_policy(big):
    """schedule.policy for a value of schedule.big, for a hayfind before 0.1.7, which knows no hours for work."""
    return "light" if big == "never" else "idle"


def schedule_in_force(prof):
    """(big, new, why): when heavy and light embedding run, and which of the profile's keys say so. `why` is
    "default" (none is there), "new" (schedule.big and schedule.new), "old" (schedule.policy alone) or "changed back":
    both are there and don't fit each other, so the old key was changed after going back to 0.1.6, and it counts.
    big is "off", and new with it, for the old key's `off`: every tick defers."""
    old = prof.given("schedule.policy")
    given = any(prof.given(k) is not None for k in ("schedule.big", "schedule.new"))
    big, new = prof.get("schedule.big"), prof.get("schedule.new")
    if old is None or given and old == old_policy(big):
        return big, new, "new" if given else "default"
    return {"idle": ("idle", "now"), "light": ("never", "now"), "off": ("off", "off")}[old] + (
        "changed back" if given else "old",)


def merge(base, over):
    """`over` merged into a deep copy of `base`: objects merge key by key; lists, null and scalars replace."""
    out = copy.deepcopy(base)
    for k, v in over.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = merge(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out

# ------------------------------------------------------------------ paths


def _nfc(s):
    return unicodedata.normalize("NFC", s) if s else s


def one_slash(p):
    """`p` with one slash where it begins with more: macOS reads //Users/example as /Users/example, but
    os.path.normpath and pathlib keep two, so the same folder would be compared as two places."""
    return "/" + p.lstrip("/") if p.startswith("//") else p


def expand(p, env=None):
    """`~` expanded (from env["HOME"] when `env` carries one), NFC-normalised, with one leading slash (one_slash).
    Nothing is resolved on disk."""
    p = _nfc(str(p))
    if p == "~" or p.startswith("~/"):
        home = (env or {}).get("HOME") if env is not None else None
        if home:
            return one_slash(_nfc(home.rstrip("/") + p[1:]) if p != "~" else _nfc(home))
        return one_slash(_nfc(os.path.expanduser(p)))
    return one_slash(p)


def state_home(env=None):
    """The state folder: HAYFIND_HOME, else ~/.hayfind."""
    env = os.environ if env is None else env
    return expand(env.get(ENV_HOME) or DEFAULT_HOME, env)


def log_dir(env=None):
    """Where launchd's stdout and stderr go (launchd can't write logs inside ~/Documents)."""
    env = os.environ if env is None else env
    return expand(LOG_DIR, env)


def system_zone(env=None):
    """The system's IANA zone name: TZ when it names one, else the /etc/localtime link, else "UTC"."""
    env = os.environ if env is None else env
    tz = (env.get("TZ") or "").lstrip(":")
    if tz and not tz.startswith("/") and _v_timezone(tz) is None:
        return tz
    try:
        target = os.path.realpath("/etc/localtime")
    except OSError:
        return "UTC"
    marker = "/zoneinfo/"
    if marker in target:
        name = target.split(marker, 1)[1]
        if name and _v_timezone(name) is None:
            return name
    return "UTC"

# ------------------------------------------------------------------ the profile


class Profile:
    """A loaded profile (frozen). `data` is a copy of the merged JSON; `source` the file it came from
    (None for the defaults); `warnings` the unknown keys and other notes; given() what the file itself says."""

    __slots__ = ("_data", "_given", "_source", "_warnings", "_env")

    def __init__(self, data, source=None, warnings=(), env=None, given=None):
        object.__setattr__(self, "_data", copy.deepcopy(data))
        object.__setattr__(self, "_given", copy.deepcopy(data if given is None else given))
        object.__setattr__(self, "_source", source)
        object.__setattr__(self, "_warnings", tuple(warnings))
        object.__setattr__(self, "_env", dict(env) if env is not None else None)

    def __setattr__(self, name, value):
        raise AttributeError("a Profile is read-only")

    def __delattr__(self, name):
        raise AttributeError("a Profile is read-only")

    def __repr__(self):
        return "Profile(source=%r, warnings=%d)" % (self._source, len(self._warnings))

    @property
    def data(self):
        return copy.deepcopy(self._data)

    @property
    def source(self):
        return self._source

    @property
    def warnings(self):
        return self._warnings

    _MISSING = object()

    def get(self, dotted, default=_MISSING):
        """The value at a dotted key. Missing: `default` when given, else the schema's default, else None."""
        cur = self._data
        for part in dotted.split("."):
            if isinstance(cur, dict) and part in cur:
                cur = cur[part]
            else:
                if default is not Profile._MISSING:
                    return default
                _, fld = schema_entry(dotted)
                return copy.deepcopy(fld.default) if fld is not None else None
        return copy.deepcopy(cur)

    def given(self, dotted):
        """The value at a dotted key when the profile itself has it, else None: never a default."""
        return at(self._given, dotted)

    def path_list(self, key, env=None):
        """The paths at `key` (a list, or one string), with ~ expanded and NFC-normalised; [] for null. For
        plugin_paths, run from a deploy, a folder deploy.sh copied is its copy (deployed_plugins())."""
        v = self.get(key)
        if v is None:
            return []
        if isinstance(v, str):
            v = [v]
        e = env if env is not None else self._env
        out = [expand(x, e) for x in v]
        if key == "plugin_paths":
            copies = deployed_plugins()
            out = [copies.get(os.path.abspath(x), x) for x in out]
        return out


_DEPLOYED = []
_STATE_CODE = []           # use_state_deploy's code folder (None: the state folder holds no deploy)


def use_state_deploy(state):
    """From now on in this process, deployed_plugins() reads the deploy in the state folder `state` instead of the
    one beside this package: its `code` link resolved now, once, to the code-<stamp>/ folder it points at, whose
    DEPLOYED.json maps each plug-in folder deploy.sh copied to its copy; the map read before is dropped. `hayfind
    mcp` sets it before it serves: it runs from the installed package, beside no deploy, and the app that starts it
    then reads none of the profile's plug-in folders that the deploy copied. That code folder, or None when the
    state folder holds no deploy (the profile's own folders are read then)."""
    real = os.path.realpath(os.path.join(str(state), "code"))
    found = os.path.basename(real).startswith("code-") and os.path.isfile(os.path.join(real, "DEPLOYED.json"))
    _STATE_CODE[:] = [real if found else None]
    del _DEPLOYED[:]
    return real if found else None


def deployed_plugins():
    """{plug-in folder: its copy} when this package runs from a deploy: code-<stamp>/hayfind beside a
    DEPLOYED.json whose "plugins" maps each folder deploy.sh copied to plugins/<id>/ in that code folder (a copy
    that isn't there is left out), or, after use_state_deploy, the state folder's deploy it resolved. {} anywhere
    else. Read once per process, on first use: a deploy never changes."""
    if not _DEPLOYED:
        root = _STATE_CODE[0] if _STATE_CODE else os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
        found = {}
        plugins = None
        if root is not None:
            try:
                with open(os.path.join(root, "DEPLOYED.json"), encoding="utf-8") as f:
                    plugins = json.load(f).get("plugins")
            except (OSError, ValueError, AttributeError):
                plugins = None
        for folder, rel in (plugins.items() if isinstance(plugins, dict) else ()):
            if isinstance(folder, str) and isinstance(rel, str) and rel.startswith("plugins/") and ".." not in rel:
                copy_dir = os.path.join(root, rel)
                if os.path.isdir(copy_dir):
                    found[folder] = copy_dir
        _DEPLOYED.append(found)
    return _DEPLOYED[0]


def place(path=None, env=None):
    """(path, named): where load() looks: `path`, else $HAYFIND_PROFILE, else the default, which nobody named."""
    env_map = os.environ if env is None else env
    named = True
    if path:
        raw = str(path)
    elif ENV_PROFILE in env_map:
        raw = env_map[ENV_PROFILE]
        if not raw.strip():
            raise ProfileError("unreadable", "%s is set but empty: name a profile file, or unset it for the "
                               "default (%s)" % (ENV_PROFILE, DEFAULT_PATH))
    else:
        raw, named = DEFAULT_PATH, False
    return expand(raw, env_map), named


def load(path=None, env=None):
    """The profile at `path`, else at $HAYFIND_PROFILE, else at the default path (see the module doc)."""
    blob, p = read_bytes(path, env)
    return Profile(defaults(), None, (), env=env, given={}) if blob is None else loads(blob, source=p, env=env)


def read_bytes(path=None, env=None):
    """(the profile file's bytes, its path) as load() reads it; None for the bytes when the default file isn't there.
    ProfileError unreadable for one that should be there and isn't, or that can't be read."""
    p, named = place(path, env)
    try:
        with open(p, "rb") as f:
            return f.read(), p
    except FileNotFoundError:
        if not named and not os.path.lexists(p):       # nothing there at all: the defaults
            return None, p
        raise ProfileError("unreadable", "no profile at %s%s" % (p, " (a link to a file that is gone)"
                                                                 if os.path.lexists(p) else ""), path=p)
    except OSError as e:
        raise ProfileError("unreadable", "can't read %s: %s" % (p, e.strerror or e), path=p)


class _Pairs(list):
    """One JSON object's (key, value) pairs as parsed, kept until _unpair() knows the object's dotted key."""


MAX_DEPTH = 100     # objects and lists nested deeper are not_json: every later step (merge's deepcopy, a reader's
                    # own walk of its settings) recurses too, and where it runs out differs between 3.9 and 3.14


def _too_deep(source):
    return ProfileError("not_json", "%s is nested too deeply to read (more than %d levels of objects and lists)"
                        % (source or "the profile", MAX_DEPTH), path=source)


def _unpair(node, prefix, source, depth=1):
    """The parsed JSON with every object a dict. A key given twice in one object is bad_value naming its full
    dotted key (an object inside a list is named by the list's key and the index, as roots[0].x); an object or
    list more than MAX_DEPTH levels down is not_json."""
    if isinstance(node, (_Pairs, list)) and depth > MAX_DEPTH:
        raise _too_deep(source)
    if isinstance(node, _Pairs):
        out = {}
        for k, v in node:
            dotted = "%s.%s" % (prefix, k) if prefix else k
            if k in out:
                raise ProfileError("bad_value", "%s gives the key %s twice in one object; JSON keeps only the last, "
                                   "so one of them would be dropped" % (source or "the profile", dotted),
                                   key=dotted, path=source)
            out[k] = _unpair(v, dotted, source, depth + 1)
        return out
    if isinstance(node, list):
        return [_unpair(v, "%s[%d]" % (prefix, i), source, depth + 1) for i, v in enumerate(node)]
    return node


def _not_a_number(word):
    raise ValueError("%s is not JSON" % word)


def _finite_float(text):
    """A JSON number with a fraction or an exponent; one too large for a float (1e999) is not JSON here."""
    v = float(text)
    if not math.isfinite(v):
        raise ValueError("%s is too large for a number" % text)
    return v


def parse(blob, source=None):
    """The JSON object in a profile's text or bytes as it stands, unknown keys and all. Strict JSON: a key given
    twice in one object is bad_value (naming its dotted key), and NaN, Infinity, -Infinity, a number too large
    for a float (1e999) and nesting more than MAX_DEPTH levels deep are not_json. A RecursionError from the
    parser (about 1000 levels) or from _unpair() becomes not_json too, so none ever leaves here."""
    try:
        text = blob.decode("utf-8-sig") if isinstance(blob, bytes) else blob.lstrip("\ufeff")
        data = json.loads(text, object_pairs_hook=_Pairs, parse_constant=_not_a_number, parse_float=_finite_float)
    except (UnicodeDecodeError, ValueError) as e:
        raise ProfileError("not_json", "%s is not JSON: %s" % (source or "the profile", e), path=source)
    except RecursionError:
        raise _too_deep(source) from None
    try:
        data = _unpair(data, "", source)
    except RecursionError:
        raise _too_deep(source) from None
    if not isinstance(data, dict):
        raise ProfileError("not_object", "%s must hold a JSON object" % (source or "the profile"), path=source)
    return data


def loads(blob, source=None, env=None):
    """A Profile from JSON text or bytes (what load() does once the file is read), checked: parse()'s errors, and
    those for a wrong contract, a newer version and a bad value."""
    data = parse(blob, source)
    warnings = []
    if data.get("contract") != CONTRACT:
        raise ProfileError("wrong_contract", "%s says contract %r; a profile says %r"
                           % (source or "the profile", data.get("contract"), CONTRACT), key="contract", path=source)
    if "contract_version" not in data:
        warnings.append("contract_version is missing; read as %d" % CONTRACT_VERSION)
        data["contract_version"] = CONTRACT_VERSION
    if MARK in data:                                     # written for 0.1.6, and 0.1.7 is back
        from hayfind import profile_store
        data, note = profile_store.opened(data, env)
        warnings += [note] if note else []
    ver = data["contract_version"]
    if isinstance(ver, bool) or not isinstance(ver, int):
        raise ProfileError("bad_value", "contract_version must be an integer", key="contract_version", path=source)
    if ver > NEWEST_VERSION:
        raise ProfileError("newer_version", "%s is profile version %d; this hayfind reads up to %d"
                           % (source or "the profile", ver, NEWEST_VERSION), key="contract_version", path=source)
    data = _check_tree(data, "", warnings, source)
    if ver != CONTRACT_VERSION or any(at(data, k) is not None for k in FOLDER_KEYS):
        _check_folders(Profile(merge(_DEFAULTS, data), source, env=env, given=data), warnings, source)
    return Profile(merge(_DEFAULTS, data), source, warnings, env=env, given=data)


def effective(profile=None, env=None):
    """The resolved settings, flat: one key per value the core and its jobs use. Paths are expanded;
    the timezone is the profile's, else the system's; `path` is the PATH every job runs with."""
    env = os.environ if env is None else env
    prof = profile if profile is not None else load(env=env)
    g = prof.get
    out = {
        "contract_version": g("contract_version"),
        "tier": g("tier"),
        "models.embedder": g("models.embedder"),
        "models.reranker": g("models.reranker"),
        "models.device": g("models.device"),
        "models.challenger": g("models.challenger"),
        "models.dtype": g("models.dtype"),
        "roots": prof.path_list("roots", env),
        "exclude.paths": prof.path_list("exclude.paths", env),
        "exclude.marker_file": g("exclude.marker_file"),
        "exclude.dir_names": sorted(g("exclude.dir_names") or []),
        "tags.marker_file": g("tags.marker_file"),
        "tags.depth": g("tags.depth"),
        "plugin_paths": prof.path_list("plugin_paths", env),
        "memory.reranker_min_free_gib": g("memory.reranker_min_free_gib"),
        "memory.max_model_procs": g("memory.max_model_procs"),
        "timezone": g("timezone") or system_zone(env),
        "notify.backend": g("notify.backend"),
        "notify.subject_prefix": g("notify.subject_prefix"),
        "launchd.label_prefix": g("launchd.label_prefix"),
        "gpu.lock_dir": expand(g("gpu.lock_dir"), env) if g("gpu.lock_dir") else None,
        "pages.fetch": g("pages.fetch"),
        "pages.user_agent": g("pages.user_agent"),
        "pages.fetcher": g("pages.fetcher"),
        "pages.helper_python": expand(g("pages.helper_python"), env) if g("pages.helper_python") else None,
        "log.owner_initiator": g("log.owner_initiator"),
        "log.owner_askers": list(g("log.owner_askers") or []),
        "bench.dir": expand(g("bench.dir"), env) if g("bench.dir") else None,
        "state_home": state_home(env),
        "log_dir": log_dir(env),
    }
    # Below: only what load() let through. A Profile built by hand can hold anything, so each entry is taken
    # only in the shape the schema gives it.
    for k, v in sorted(_obj(g("schedule")).items()):
        out["schedule.%s" % k] = v
    for k, v in sorted(_obj(g("sources")).items()):
        if _READER.match(str(k)) and isinstance(v, bool):
            out["sources.%s" % k] = v
    extra = [expand(x, env) for x in (g("tools.extra_path") or []) if isinstance(x, str)]
    for k, v in sorted(_obj(g("tools")).items()):
        if k != "extra_path" and _NAME.match(str(k)) and isinstance(v, str):
            out["tools.%s" % k] = expand(v, env)
    out["tools.extra_path"] = extra
    path = []
    for d in list(BASE_PATH) + extra:
        if d not in path:
            path.append(d)
    out["path"] = ":".join(path)
    for name, conf in sorted(_obj(g("readers")).items()):
        if _READER.match(str(name)):
            for k, v in sorted(_obj(conf).items()):
                out["readers.%s.%s" % (name, k)] = v
    for name, conf in sorted(_obj(g("pools")).items()):
        if not _NAME.match(str(name)):
            continue
        for k in ("sources", "path_prefixes", "deny_path_prefixes"):
            vals = _obj(conf).get(k)
            vals = [x for x in vals if isinstance(x, str)] if isinstance(vals, list) else []
            out["pools.%s.%s" % (name, k)] = list(vals) if k == "sources" else [expand(x, env) for x in vals]
    return out


def _obj(v):
    return v if isinstance(v, dict) else {}

# ------------------------------------------------------------------ the command line


def _dump(obj):
    sys.stdout.write(json.dumps(obj, indent=2, ensure_ascii=False, sort_keys=False) + "\n")


def _usage_error(msg):
    sys.stderr.write("hayfind config: %s\n" % msg)
    return EXIT_USAGE


def main(argv=None):
    ap = argparse.ArgumentParser(prog="hayfind-run config", description="Read and check the hayfind profile.")
    ap.add_argument("--profile", help="the profile file (default: $%s, else %s)" % (ENV_PROFILE, DEFAULT_PATH))
    sub = ap.add_subparsers(dest="cmd")
    p_get = sub.add_parser("get", help="one resolved value, as JSON")
    p_get.add_argument("key")
    sub.add_parser("show", help="the merged profile and the resolved values")
    sub.add_parser("defaults", help="the default profile")
    p_check = sub.add_parser("check", help="check a profile file")
    p_check.add_argument("file")
    sub.add_parser("schema", help="every key the profile accepts")
    try:
        a = ap.parse_args(argv)
    except SystemExit as e:
        return EXIT_USAGE if e.code not in (0, None) else EXIT_OK
    if not a.cmd:
        ap.print_usage(sys.stderr)
        return EXIT_USAGE
    if a.cmd == "defaults":
        _dump(defaults())
        return EXIT_OK
    if a.cmd == "schema":
        _dump({k: f.describe() for k, f in SCHEMA.items()})
        return EXIT_OK
    try:
        prof = load(a.file if a.cmd == "check" else a.profile)
    except ProfileError as e:
        sys.stderr.write("hayfind config: %s\n" % e)
        _dump({"ok": False, "error": e.code, "key": e.key})
        return EXIT_INVALID
    if a.cmd == "check":
        _dump({"ok": True, "source": prof.source, "warnings": list(prof.warnings)})
        return EXIT_OK
    eff = effective(prof)
    if a.cmd == "show":
        _dump({"source": prof.source, "warnings": list(prof.warnings), "profile": prof.data, "effective": eff})
        return EXIT_OK
    # get
    if a.key in eff:
        _dump(eff[a.key])
        return EXIT_OK
    _, fld = schema_entry(a.key)
    if fld is None:
        return _usage_error("no such key: %s" % a.key)
    _dump(prof.get(a.key))
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
