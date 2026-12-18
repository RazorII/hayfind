"""common.py: the conventions every hayfind module shares.

Paths, tools, the time zone and the folder tags come from the profile (hayfind.config: HAYFIND_PROFILE, else
~/.config/hayfind/profile.json, else the defaults), read once at import; each path can still be overridden
with a HAYFIND_* variable, which wins over the profile, so tests and the smoke run never touch real state.
Also here: the constants the model benchmark measured with, text helpers lifted verbatim from it,
the index.db schema, the dataclasses readers hand the collector, URL normalising, folder tags, result
grouping, and the battery checks.

stdlib only; runs on /usr/bin/python3 3.9.6 (and on the venv's 3.14). It writes nothing inside the roots.

Environment variables read here (each wins over the profile key named after it):
  HAYFIND_HOME          state folder (default ~/.hayfind)
  HAYFIND_FIRST_ROOT    the files root (profile: the first of `roots`; none by default)
  HAYFIND_PROJECTS      Claude Code transcripts (profile: readers.convo.projects; default ~/.claude/projects)
  HAYFIND_NOTES_DB      NoteStore.sqlite
  HAYFIND_REM_DIR       the Reminders Stores folder
  HAYFIND_GPU_DIR       the GPU lock folder (profile: gpu.lock_dir; default <state>/run): refused unless
                        HAYFIND_FAKE_MODELS=1 (unit tests only)
  HAYFIND_FAKE_MODELS   1 = fake models (every unit test sets it)
  HAYFIND_FAKE_BATTERY  with fake models only: "1" on battery, "0" on AC, or a file whose content
                        "1" means on battery (lets a test flip the state under a running process)
"""
from __future__ import annotations

import datetime as dt
import functools
import hashlib
import json
import os
import re
import shutil
import sqlite3
import sys
import time
import unicodedata
import urllib.parse
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

from hayfind import config
from hayfind import sources

# ------------------------------------------------------------------ the profile

def _load_profile():
    """(profile, its effective settings). A profile that can't be used stops the process with the reason:
    a named profile that is missing or wrong must never fall back to the defaults (it would drop the roots)."""
    try:
        prof = config.load()
        return prof, config.effective(prof)
    except config.ProfileError as e:
        raise SystemExit("hayfind: the profile can't be used: %s" % e)


PROFILE, SETTINGS = _load_profile()


def reader_setting(reader, key, default=None):
    """One reader's own setting from the profile (readers.<reader>.<key>), as written; `default` when unset."""
    v = SETTINGS.get("readers.%s.%s" % (reader, key))
    return default if v is None else v

# ------------------------------------------------------------------ paths

def _env_path(var, default):
    return Path(os.environ.get(var) or default).expanduser()


NO_ROOT = Path("/nonexistent/hayfind/no-root")  # FIRST_ROOT when the profile names no root: never a folder, so
                                                # the files probe says missing and nothing is read or deleted
HOME = _env_path("HAYFIND_HOME", "~/.hayfind")
ROOT_PATHS = tuple(Path(p) for p in SETTINGS["roots"])   # the profile's roots, in order; FIRST_ROOT is the first
FIRST_ROOT = _env_path("HAYFIND_FIRST_ROOT", ROOT_PATHS[0] if ROOT_PATHS else NO_ROOT)
def _reader_path(reader, key, default):
    v = reader_setting(reader, key, default)
    if not isinstance(v, str) or not v.strip():
        raise SystemExit("hayfind: the profile can't be used: readers.%s.%s must be a path" % (reader, key))
    return config.expand(v)


PROJECTS = _env_path("HAYFIND_PROJECTS", _reader_path("convo", "projects", "~/.claude/projects"))
NOTES_DB = _env_path("HAYFIND_NOTES_DB", "~/Library/Group Containers/group.com.apple.notes/NoteStore.sqlite")
REM_DIR = _env_path("HAYFIND_REM_DIR",
                    "~/Library/Group Containers/group.com.apple.reminders/Container_v1/Stores")

FAKE_MODELS = os.environ.get("HAYFIND_FAKE_MODELS") == "1"

_run = HOME / "run"
P = SimpleNamespace(
    index_db=HOME / "index.db",
    log_db=HOME / "log.db",
    vec_dir=HOME / "vec",
    pages=HOME / "pages",
    snap=HOME / "pages" / "snap",
    manifest=HOME / "pages" / "manifest.jsonl",
    staging=HOME / "staging",
    stores=HOME / "stores",
    run=_run,
    sock=_run / "server.sock",
    sock_direct=_run / "server-direct.sock",
    server_lock=_run / "server.lock",
    job_lock=_run / "job.lock",
    collect_lock=_run / "collect.lock",
    manual_run=_run / "manual-run",
    logs=HOME / "logs",
    reports=HOME / "reports",              # the real-use report's PDFs (report.write_pdf)
    state=HOME / "state",
    code=HOME / "code",
    venv_python=HOME / "venv" / "bin" / "python",
)

# The GPU lock: one folder every process that loads a real model shares (the server, embed, replay, a smoke
# run with a scratch home, a model check, a benchmark), so no two models are ever loaded at once.
# The profile's gpu.lock_dir names it; unset, it is <state>/run. A scratch-home run that must wait for the real
# server needs a profile naming the same folder. Only fake-model unit tests may move it with HAYFIND_GPU_DIR.
_gpu_override = os.environ.get("HAYFIND_GPU_DIR")
if _gpu_override and not FAKE_MODELS:
    raise RuntimeError("HAYFIND_GPU_DIR is refused unless HAYFIND_FAKE_MODELS=1: a real model always takes the "
                       "lock in the profile's gpu.lock_dir (else <state>/run)")
GPU_DIR = (Path(_gpu_override).expanduser() if _gpu_override
           else Path(SETTINGS["gpu.lock_dir"]) if SETTINGS.get("gpu.lock_dir") else HOME / "run")
GPU = SimpleNamespace(lock=GPU_DIR / "gpu.lock", owner=GPU_DIR / "gpu.owner.json",
                      yield_req=GPU_DIR / "yield.request")

# The ONLY places the collector reads. guard.check_root() runs on each at the start of a run, and
# guard.safe_open() refuses any path outside them. stores/ holds the sqlite copies the apple reader makes.
ROOTS = sources.build_roots(sys.modules[__name__])

# ------------------------------------------------------------------ constants (the model benchmark's)

WINDOW, OVERLAP, MSG_CAP = 3000, 300, 6000    # characters (corpus.py)
MAX_TOKENS, PAD_MULTIPLE, SLICE = 1024, 64, 512
ENCODE_BATCH, YIELD_EVERY = 8, 32             # encode batch_size (bench.default_batch for 8B; the ~24 GB peak
                                              # assumes it); texts between should_yield()/on_battery() checks
POOL, DEPTH, RR_CHARS, TOP_LOGGED = 300, 20, 2400, 50   # chunks before folding; reranked docs; chars per
                                                        # reranked passage; documents logged per search
def claude_project_dir(path):
    """The folder Claude Code keeps a working folder's transcripts in, under PROJECTS: the absolute path with
    every UTF-16 code unit that isn't an ASCII letter or digit replaced by "-" (/Users/me/My App becomes
    -Users-me-My-App; a character outside the BMP becomes two dashes)."""
    out = []
    for ch in str(path):
        if ch.isascii() and ch.isalnum():
            out.append(ch)
        else:
            out.append("--" if ord(ch) > 0xFFFF else "-")
    return "".join(out)


def _skip_projects(entries):
    """readers.convo.skip_projects: transcript folders never read. An entry starting with / or ~ is a working
    folder, turned into its transcript folder's name (a ~ path is resolved against $HOME); any other entry
    is such a name already."""
    if entries is None:
        return set()
    if isinstance(entries, str) or not isinstance(entries, (list, tuple)) \
            or not all(isinstance(e, str) and e.strip() for e in entries):
        raise SystemExit("hayfind: the profile can't be used: readers.convo.skip_projects must be a list of "
                         "folder names or paths")
    return {claude_project_dir(config.expand(e)) if e.startswith(("/", "~")) else e for e in entries}


SKIP_PROJECTS = _skip_projects(reader_setting("convo", "skip_projects"))

# The zone every date and time is written in: the index's own (open_index adopts the `timezone` its meta
# records), else the profile's, else the system's (an IANA name either way); set_zone() changes both.
ZONE_NAME = None
ZONE = None


def _zone(name):
    from zoneinfo import ZoneInfo
    return ZoneInfo(name)


def set_zone(name):
    """Write every date and time from now on in zone `name` (an IANA name). ValueError for a zone this Mac
    doesn't know; nothing changes then."""
    global ZONE, ZONE_NAME
    try:
        z = _zone(name)
    except Exception as e:                           # ZoneInfoNotFoundError, a bad key, a bad type
        raise ValueError("not a time zone this Mac knows: %r (%s)" % (name, type(e).__name__)) from None
    ZONE, ZONE_NAME = z, name


set_zone(SETTINGS["timezone"])

# External programs: the profile's tools.<name>, else the first on this process's PATH, the profile's job PATH
# or the usual package-manager folders (absolute folders only), else a path that never exists, so running it
# fails as a missing program would and every check of it says missing.
MISSING_TOOL_DIR = "/nonexistent/not-on-path"
TOOL_DIRS = ("/opt/homebrew/bin", "/usr/local/bin")     # Homebrew on Apple silicon; Homebrew on Intel and others


def tool(name):
    """The absolute path of the external program `name` (see above)."""
    p = SETTINGS.get("tools." + name)
    if isinstance(p, str) and p:
        return p
    dirs = []
    for d in ((os.environ.get("PATH") or "").split(os.pathsep) + (SETTINGS.get("path") or "").split(os.pathsep)
              + list(TOOL_DIRS)):
        if d.startswith("/") and d not in dirs:
            dirs.append(d)
    found = shutil.which(name, path=os.pathsep.join(dirs)) if dirs else None
    return found if found else MISSING_TOOL_DIR + "/" + name


def physical_gib():
    """The Mac's memory in GiB (hw.memsize), None when it can't be read."""
    try:
        return os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE") / 2.0 ** 30
    except (ValueError, OSError, AttributeError):
        return None


def reranker_floor_gib():
    """The free memory a search needs before it loads the reranker: the profile's
    memory.reranker_min_free_gib, else 3/8 of the Mac's memory (24 GiB on a 64 GiB Mac)."""
    v = SETTINGS.get("memory.reranker_min_free_gib")
    if v is not None:
        return v
    gib = physical_gib()
    return round(gib * 3 / 8, 1) if gib else 24

# Folder tags: every folder under FIRST_ROOT, down to TAG_DEPTH levels, holding the profile's tags.marker_file.
# No marker (the default): no tags.
TAG_MARKER = SETTINGS.get("tags.marker_file") or None
TAG_DEPTH = SETTINGS.get("tags.depth") or 0
SF_DATALESS = 0x40000000
IDLE_EXIT_S = 600
REWORD_WINDOW_S = 900
MIN_FOUND = 50
REWORD_SIM_DEFAULT = 0.60                     # measured 2026-11-02; state/reword-calibration.json overrides
DELETE_CAP = (20, 0.05)                       # a run may delete at most max(20, 5 %) of a source's documents

# ------------------------------------------------------------------ text (the bench's, verbatim)

def nfc(s):
    """macOS stores some file names decomposed (NFD: 'cafe\u0301'), while text typed or copied elsewhere
    is composed (NFC: 'café'). The two never compare equal, so every path, id, URL and tag is NFC."""
    return unicodedata.normalize("NFC", s) if s else s


def windows(text, size=WINDOW, overlap=OVERLAP):
    """corpus.windows, verbatim."""
    if len(text) <= size:
        return [text]
    out, i = [], 0
    while i < len(text):
        out.append(text[i:i + size])
        if i + size >= len(text):
            break
        i += size - overlap
    return out


def heading_chunks(text):
    """(heading, body) per corpus.file_chunks' split: blocks start at markdown headings, a block's heading
    carries over until the next one, and blocks under 40 characters are dropped (as the eval did)."""
    out, section = [], ""
    for b in re.split(r"\n(?=#{1,6} )", text):
        m = re.match(r"#{1,6} (.+)", b)
        if m:
            section = m.group(1).strip()[:120]
        body = b.strip()
        if len(body) < 40:
            continue
        out.append((section, body))
    return out


THAI = re.compile(r"[฀-๿]+")


def thai_bigrams(s):
    """bench.thai_bigrams, verbatim. FTS5's unicode61 tokenizer can't segment Thai (no spaces between
    words), so a Thai run becomes overlapping character bigrams on both the index and the query side."""
    return THAI.sub(lambda m: " ".join(m.group(0)[i:i + 2] for i in range(max(1, len(m.group(0)) - 1))), s)


def fts_text(s):
    """What the FTS table stores and exact mode's phrases are built from: thai_bigrams with a space on each
    side of every Thai run. Without the spaces a run's edge bigram fuses with digits or Latin letters it
    touches (a Thai word glued to a number, with no space, became one token), so an exact search for the word
    missed it.
    Only FTS uses this; chunk text and vectors never change."""
    return THAI.sub(lambda m: " " + " ".join(m.group(0)[i:i + 2] for i in range(max(1, len(m.group(0)) - 1)))
                    + " ", s)


def sha256_text(s):
    return hashlib.sha256(s.encode("utf-8", "surrogatepass")).hexdigest()


def sha256_bytes(b):
    return hashlib.sha256(b).hexdigest()

# ------------------------------------------------------------------ time

def now_iso():
    """Now in the index's zone, ISO 8601 to the second with its offset: 2026-11-02T17:40:00+01:00."""
    return datetime.now(ZONE).isoformat(timespec="seconds")


def parse_ts(ts):
    """A datetime (aware, in the index's zone) from a datetime, a date, a POSIX epoch number or an ISO string
    ('Z' allowed). Naive values are taken as UTC, which is what transcripts and file stamps mean. None if it
    can't parse."""
    if ts is None or ts == "":
        return None
    try:
        if isinstance(ts, datetime):
            d = ts
        elif isinstance(ts, dt.date):
            d = datetime(ts.year, ts.month, ts.day, tzinfo=ZONE)
        elif isinstance(ts, (int, float)):
            d = datetime.fromtimestamp(float(ts), tz=timezone.utc)
        else:
            s = str(ts).strip()
            if s.endswith("Z"):
                s = s[:-1] + "+00:00"
            if len(s) == 10:                                 # a bare date means that day in the index's zone
                return datetime.strptime(s, "%Y-%m-%d").replace(tzinfo=ZONE)
            d = datetime.fromisoformat(s)
    except (ValueError, OverflowError, OSError, TypeError):
        return None
    if d.tzinfo is None:
        d = d.replace(tzinfo=timezone.utc)
    return d.astimezone(ZONE)


def day_start_iso(day):
    """`day` (YYYY-MM-DD) at midnight in the index's zone, ISO 8601 with that midnight's offset, written as
    isoformat writes it (and so as parse_ts gives it, to the second): 2026-10-02T00:00:00+01:00, and
    1900-01-01T00:00:00-05:08:36 in a zone that kept local mean time then. The text of `day` is kept as it
    is; one that isn't a date gets today's offset."""
    try:
        d = datetime.strptime(str(day)[:10], "%Y-%m-%d").replace(tzinfo=ZONE)
    except ValueError:
        d = datetime.now(ZONE)
    return "%sT00:00:00%s" % (day, d.isoformat(timespec="seconds")[19:])


def zone_date(ts):
    """YYYY-MM-DD in the index's zone for anything parse_ts takes; None when there's nothing to parse."""
    d = parse_ts(ts)
    return d.strftime("%Y-%m-%d") if d else None


def parse_deadline(hhmm):
    """`--deadline HH:MM` → today at that time in the index's zone (already past if the time has gone). None
    stays None."""
    if not hhmm:
        return None
    if isinstance(hhmm, datetime):
        return hhmm if hhmm.tzinfo else hhmm.replace(tzinfo=ZONE)
    m = re.fullmatch(r"(\d{1,2}):(\d{2})", str(hhmm).strip())
    if not m or int(m.group(1)) > 23 or int(m.group(2)) > 59:
        raise ValueError("a deadline is HH:MM, got %r" % (hhmm,))
    now = datetime.now(ZONE)
    return now.replace(hour=int(m.group(1)), minute=int(m.group(2)), second=0, microsecond=0)


def deadline_passed(deadline):
    if deadline is None:
        return False
    if deadline.tzinfo is None:
        deadline = deadline.replace(tzinfo=ZONE)
    return datetime.now(ZONE) >= deadline


def _private_file(path):
    """Create `path` 0600 if it doesn't exist (sqlite gives -wal and -shm the main file's mode)."""
    if not path.exists():
        os.close(os.open(str(path), os.O_CREAT | os.O_WRONLY, 0o600))


def open_index(readonly=False):
    """index.db with WAL, busy_timeout 30000 and foreign keys on; creates or migrates the index schema.
    Rows come back as plain tuples. Writes are the caller's transaction: commit when done.
    It never creates HOME: `hayfind setup` does that, with the Time Machine exclusion, before private text
    lands."""
    path = P.index_db
    if readonly:
        if not path.exists():
            raise FileNotFoundError("no index at %s (run collect first)" % path)
        db = sqlite3.connect("file:%s?mode=ro" % urllib.parse.quote(str(path)), uri=True, timeout=30)
        try:
            db.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchall()
        except sqlite3.OperationalError:
            # Apple's SQLite (/usr/bin/python3) can't open a WAL database read-only while its -shm is missing:
            # the venv's SQLite deletes -wal and -shm on its last close, and a `.backup` copy put back by restore
            # arrives without them (searchlog.open_log does the same). A plain open recreates the -shm; a reader
            # writes nothing.
            db.close()
            db = sqlite3.connect(str(path), timeout=30)
    else:
        if not HOME.is_dir():
            raise FileNotFoundError("%s doesn't exist: `hayfind setup` creates it, with its Time Machine exclusion"
                                    % HOME)
        _private_file(path)
        db = sqlite3.connect(str(path), timeout=30)
        db.execute("PRAGMA journal_mode=WAL")
    db.execute("PRAGMA busy_timeout=30000")
    db.execute("PRAGMA foreign_keys=ON")
    schema.on_open(db, readonly)
    _adopt_index_zone(db, readonly)
    return db


def _adopt_index_zone(db, readonly):
    """One index, one zone: the `timezone` its meta records becomes the zone of every date and time this process
    writes or compares (set_zone). An index that records none (a new one, or one made before the zone was
    recorded) leaves the profile's zone, else the system's, in place. A recorded zone this Mac doesn't know
    stops a writer (its rows would land in another zone); a reader keeps the current zone and logs it."""
    try:
        row = db.execute("SELECT value FROM meta WHERE key='timezone'").fetchone()
    except sqlite3.Error:                            # no meta table yet: a read-only look at an unbuilt index
        return
    name = row[0] if row else None
    if not name or name == ZONE_NAME:
        return
    try:
        set_zone(name)
    except ValueError:
        log_event("index-zone-unknown", zone=str(name)[:64], readonly=bool(readonly))
        if not readonly:
            db.close()
            raise RuntimeError("index.db records the time zone %r, which this Mac doesn't know: refusing to write "
                               "rows in another zone" % (name,))

# ------------------------------------------------------------------ URLs

_URL_TRAIL = ".,;:!?*_'\"`>»”’)]}"


def normalize_url(url):
    """The key a link and its page are stored under. Strips markdown punctuation around it, the fragment
    and utm_* parameters; lower-cases scheme and host; drops a default port; NFC. Credential-like values
    are replaced first (redact.redact_url), so a key never carries a token. None for non-http(s)."""
    if not url:
        return None
    u = nfc(str(url)).strip()
    if "](" in u:                                    # [text](url)
        u = u.split("](", 1)[1]
    u = re.split(r"\s", u, maxsplit=1)[0] if u else u
    u = u.lstrip("<([{\"'`*_")
    while u and u[-1] in _URL_TRAIL:
        c = u[-1]
        if c == ")" and u.count("(") >= u.count(")"):   # balanced: part of the URL (Foo_(bar))
            break
        if c == "]" and u.count("[") >= u.count("]"):
            break
        u = u[:-1]
    from hayfind import redact                                # here, not at the top: redact imports this module
    u, _ = redact.redact_url(u)
    try:
        parts = urllib.parse.urlsplit(u)
    except ValueError:
        return None
    scheme = parts.scheme.lower()
    if scheme not in ("http", "https") or not parts.netloc:
        return None
    userinfo, at, hostport = parts.netloc.rpartition("@")
    if hostport.startswith("["):                     # IPv6
        host, _, port = hostport.partition("]")
        host, port = host + "]", port.lstrip(":")
    else:
        host, _, port = hostport.partition(":")
    host = host.lower().rstrip(".")
    if not host:
        return None
    if (scheme, port) in (("http", "80"), ("https", "443")):
        port = ""
    netloc = (userinfo + "@" if at else "") + host + (":" + port if port else "")
    query = "&".join(p for p in parts.query.split("&")
                     if p and not urllib.parse.unquote(p.split("=", 1)[0]).lower().startswith("utm_"))
    return nfc("%s://%s%s%s" % (scheme, netloc, parts.path or "/", "?" + query if query else ""))

# ------------------------------------------------------------------ folder tags

@functools.lru_cache(maxsize=8)
def _workstations(root, marker=None, depth=1):
    """{tag: tag} for every folder under `root`, down to `depth` levels, that holds a file named `marker`;
    the tag is the folder's NFC path relative to `root`. Hidden folders and symlinked folders are skipped.
    No marker, or a depth under 1: no tags."""
    out = {}
    if not marker or not depth or depth < 1:
        return out

    def subdirs(d):
        try:
            with os.scandir(d) as it:
                return sorted((e.name, e.path) for e in it
                              if not e.name.startswith(".") and e.is_dir(follow_symlinks=False))
        except OSError:
            return []

    def walk(d, rel, level):
        for name, path in subdirs(d):
            tag = rel + "/" + nfc(name) if rel else nfc(name)
            if os.path.lexists(os.path.join(path, marker)):
                out[tag] = tag
            if level < depth:
                walk(path, tag, level + 1)

    walk(str(Path(root)), "", 1)
    return out


def workstations(refresh=False):
    """Folder tags: every folder under FIRST_ROOT holding the profile's tags.marker_file, down to tags.depth levels
    (depth 2: the top level and one level down). Keyed by the folder's NFC path relative to FIRST_ROOT, which is
    also its tag: {"Garden": "Garden", "Garden/Tools": "Garden/Tools"}. No marker in the profile: {}."""
    if refresh:
        _workstations.cache_clear()
    return dict(_workstations(str(FIRST_ROOT), TAG_MARKER, TAG_DEPTH))


def ws_tags_for(path_rel):
    """The folder tags a root-relative path sits under, outermost first."""
    p = nfc(str(path_rel)).strip("/")
    tags = [t for t in workstations().values() if p == t or p.startswith(t + "/")]
    return sorted(tags, key=lambda t: (t.count("/"), t))


def _ws_key(s):
    out = []
    for c in nfc(s).casefold():
        out.append(c if c == "/" or unicodedata.category(c)[0] in "LN" else " ")
    return "/".join(" ".join(part.split()) for part in "".join(out).split("/")).strip("/")


def ws_resolve(name):
    """`--ws NAME` → [tag]. Case-folded, emoji and symbols stripped; matches a tagged folder's own name or its
    full path ("tools", "garden", "garden/tools"), exact first, then by prefix. Raises ValueError with the
    options when nothing or more than one matches (a typo must never widen a search)."""
    want = _ws_key(name)
    if not want:
        raise ValueError("an empty folder tag name")
    tags = list(workstations().values())
    keys = {t: (_ws_key(t.split("/")[-1]), _ws_key(t)) for t in tags}
    exact = [t for t, (own, full) in keys.items() if want in (own, full)]
    hits = exact or [t for t, (own, full) in keys.items() if own.startswith(want) or full.startswith(want)]
    if len(hits) == 1:
        return hits
    if not hits:
        raise ValueError("no folder tag matches %r" % name)
    raise ValueError("%r matches more than one folder tag: %s" % (name, "; ".join(sorted(hits))))

# ------------------------------------------------------------------ iCloud eviction

IOPOL_TYPE_VFS_MATERIALIZE_DATALESS_FILES, IOPOL_SCOPE_PROCESS, IOPOL_OFF = 3, 0, 1


def downloads_off():
    """setiopolicy_np (Apple TN3150): this process, and its children, never download an
    evicted iCloud file; touching one fails with EDEADLK instead. Raises if the setting doesn't stick."""
    import ctypes
    libc = ctypes.CDLL("/usr/lib/libSystem.B.dylib", use_errno=True)
    if libc.setiopolicy_np(IOPOL_TYPE_VFS_MATERIALIZE_DATALESS_FILES, IOPOL_SCOPE_PROCESS, IOPOL_OFF) != 0:
        raise RuntimeError("setiopolicy_np failed (errno %d): refusing to read with iCloud downloads on"
                           % ctypes.get_errno())
    got = libc.getiopolicy_np(IOPOL_TYPE_VFS_MATERIALIZE_DATALESS_FILES, IOPOL_SCOPE_PROCESS)
    if got != IOPOL_OFF:
        raise RuntimeError("the iCloud download policy reads %d after setting it off: refusing to read" % got)


def is_dataless(st):
    return bool(getattr(st, "st_flags", 0) & SF_DATALESS)

# ------------------------------------------------------------------ resolving a reference to a document

_UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", re.I)


def resolve_doc(db, ref):
    """A doc_id from anything a person or session would type: a doc_id, a files-root path (absolute, ~ or
    relative), a transcript path, a URL, a session uuid or its 8-character prefix. None if nothing (or
    more than one document) matches."""
    if ref is None:
        return None
    r = nfc(str(ref).strip())
    if not r:
        return None

    def exists(d):
        return d if db.execute("SELECT 1 FROM documents WHERE doc_id=?", (d,)).fetchone() else None

    if exists(r):
        return r
    if re.match(r"(?i)https?://", r):
        u = normalize_url(r)
        if u:
            return exists("page:" + u) or _one(db, "path", u)
        return None
    if r.startswith("~"):
        r = nfc(os.path.expanduser(r))
    if r.endswith(".jsonl"):
        m = _UUID.search(os.path.basename(r))
        if m:
            return exists("convo:" + m.group(0).lower())
    if r.startswith("/"):
        for base in (FIRST_ROOT, PROJECTS):
            b = nfc(str(base))
            if r == b or r.startswith(b + "/"):
                r = r[len(b) + 1:]
                break
        else:                                        # a later root's file is named by its absolute path
            a = os.path.normpath(r)
            hit = exists("file:" + a) or _one(db, "path", a)
            if hit:
                return hit
    m = _UUID.fullmatch(r)
    if m:
        return exists("convo:" + r.lower())
    if re.fullmatch(r"[0-9a-f]{8}", r, re.I):
        rows = db.execute("SELECT doc_id FROM documents WHERE doc_id LIKE ? LIMIT 2",
                          ("convo:" + r.lower() + "%",)).fetchall()
        return rows[0][0] if len(rows) == 1 else None
    rel = r.strip("/")
    return exists("file:" + rel) or _one(db, "path", rel)


def _one(db, col, value):
    rows = db.execute("SELECT doc_id FROM documents WHERE %s=? LIMIT 2" % col, (value,)).fetchall()
    return rows[0][0] if len(rows) == 1 else None

# ------------------------------------------------------------------ grouping and the result dict

def _batched(seq, n=500):
    seq = list(seq)
    for i in range(0, len(seq), n):
        yield seq[i:i + n]

# ------------------------------------------------------------------ logging

def log_event(kind, **fields):
    """One JSON line to logs/events-YYYY-MM.jsonl. Best effort: a log that can't be written never stops
    a run, and it never creates HOME itself."""
    try:
        if not HOME.is_dir():
            return
        P.logs.mkdir(mode=0o700, exist_ok=True)
        now = datetime.now(ZONE)
        f = P.logs / ("events-%s.jsonl" % now.strftime("%Y-%m"))
        line = json.dumps(dict({"ts": now.isoformat(timespec="seconds"), "kind": kind, "pid": os.getpid()}, **fields),
                          ensure_ascii=False, default=str)
        fd = os.open(str(f), os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
        try:
            os.write(fd, (line + "\n").encode("utf-8", "replace"))
        finally:
            os.close(fd)
    except OSError:
        pass

# ------------------------------------------------------------------ processes for hayfind mcp's switch

def start_test(argv, env, timeout, after=None):
    """None when `argv` started with empty input ends with exit 0 within `timeout` seconds; else why not: its exit
    code, or the exception's class name. `after(pid)` runs once the process has ended, however it ended."""
    import subprocess
    try:
        p = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env)
    except (OSError, ValueError, subprocess.SubprocessError) as e:
        return type(e).__name__
    with p:
        try:
            p.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            p.kill()
            p.wait()
            return "TimeoutExpired"
        finally:
            if after is not None:
                after(p.pid)
    return None if p.returncode == 0 else str(p.returncode)


def exec_in_place(argv):
    """Runs `argv` in this process's place (os.execv). Returns only by raising the exec's OSError."""
    os.execv(argv[0], argv)


# ------------------------------------------------------------------ power

AC_POLL_S = 60


def on_battery():
    """`pmset -g batt`'s first line says "Battery Power" (bench.on_battery's test). With fake models,
    HAYFIND_FAKE_BATTERY decides instead ("1", "0", or a file holding "1")."""
    fake = os.environ.get("HAYFIND_FAKE_BATTERY")
    if fake is not None and FAKE_MODELS:
        if fake in ("0", "1"):
            return fake == "1"
        try:
            return Path(fake).read_text().strip() == "1"
        except OSError:
            return False
    try:
        import subprocess
        out = subprocess.run(["/usr/bin/pmset", "-g", "batt"], capture_output=True, text=True, timeout=10).stdout
    except Exception:                                # no pmset, a timeout: assume AC, as the bench does
        return False
    return "Battery Power" in out.split("\n", 1)[0]


def wait_ac(what, deadline=None):
    """Block until the Mac is on AC. Holds no lock and no model, so it's for callers that haven't taken the
    GPU yet (build_full.sh, a smoke run, a model check), never inside a process holding
    gpu.lock. True once on AC; False if the deadline passed first."""
    if not on_battery():
        return True
    print("%s: on battery, waiting for the charger" % what, file=sys.stderr, flush=True)
    t0 = time.time()
    while on_battery():
        if deadline is not None:
            dl = deadline if deadline.tzinfo else deadline.replace(tzinfo=ZONE)
            left = (dl - datetime.now(ZONE)).total_seconds()
            if left <= 0:
                print("%s: deadline passed while on battery" % what, file=sys.stderr, flush=True)
                return False
            time.sleep(max(0.01, min(AC_POLL_S, left)))
        else:
            time.sleep(AC_POLL_S)
    print("%s: on AC again after %.0f min" % (what, (time.time() - t0) / 60), file=sys.stderr, flush=True)
    return True

# Re-exported: the names split out of this module (import-time snapshots). Here, not at
# the top: each of those modules reads a few names of this one, so both import orders work.
from hayfind.sources import (  # noqa: E402,F401
    SOURCES, GROUPED_SOURCES, SOURCE_LABELS, HEADER_PREFIXES, STAT_KEYS, STAT_PREFIXES, EXTRA_KEYS
)
from hayfind import schema  # noqa: E402
from hayfind.schema import SCHEMA_VERSION, SCHEMA, _migrate, meta_get, meta_set, bump  # noqa: E402,F401

# ------------------------------------------------------------------ search --in

IN_FIRST_ROOT = "."        # a Scope.paths entry for the whole first root, whose documents' paths are relative


class FolderRefused(ValueError):
    """An --in folder that is not a root, not inside one and holds none: refused, like a --ws matching nothing."""


def in_folder_hit(path, folders):
    """True when a files document's `path` (as documents.path holds it: relative to the first root, or the absolute
    path of a later root's file) is one of `folders` (Scope.paths entries) or lies below it. Whole path parts: a
    folder /x/Shared never takes /x/Shared-private. IN_FIRST_ROOT takes every relative path. No path, no hit."""
    if not path:
        return False
    for f in folders:
        if f == IN_FIRST_ROOT:
            if not path.startswith("/"):
                return True
        elif path == f or path.startswith(f.rstrip("/") + "/"):
            return True
    return False


def first_root_form(paths):
    """True when a Scope.paths holds a first-root form: IN_FIRST_ROOT or a relative path."""
    return any(isinstance(p, str) and not p.startswith("/") for p in paths or ())


def in_folder_text(p, first_root=None):
    """A logged --in folder as `--in` takes it, quoted for the shell, as history and replay print it: absolute
    as it is, a first-root form joined to `first_root` (the first root's absolute path when the search was made;
    IN_FIRST_ROOT is that root itself). Without one (a row logged before it was recorded) the folder stays as
    logged, never joined to today's root."""
    import shlex
    p = str(p)
    root = str(first_root).rstrip("/") if isinstance(first_root, str) and first_root else None
    if p.startswith("/") or root is None:
        return shlex.quote(p)
    return shlex.quote(root or "/" if p == IN_FIRST_ROOT else root + "/" + p)


from hayfind.records import ScanCtx, Scope, ChunkIn, Link, FileRef, Doc, Seen, EvictedDoc  # noqa: E402,F401
from hayfind.results import _is_archive, fold_and_group, _f, _snippet, result_for, _round  # noqa: E402,F401
