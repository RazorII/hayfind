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
  HAYFIND_FIRST_ROOT    the files root (profile: the first of `roots`; none by default; not beside `locations`)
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

import codecs
import datetime as dt
import errno
import fcntl
import functools
import hashlib
import itertools
import json
import os
import re
import shutil
import sqlite3
import sys
import time
import unicodedata
import urllib.parse
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

from hayfind import config
from hayfind import sources
from hayfind import statefolder as SF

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
_LOADED = config.place()[0], PROFILE.data   # which file, and what it said when this process started (profile_changed)


def reader_setting(reader, key, default=None):
    """One reader's own setting from the profile (readers.<reader>.<key>), as written; `default` when unset."""
    v = SETTINGS.get("readers.%s.%s" % (reader, key))
    return default if v is None else v

# ------------------------------------------------------------------ paths

def _env_path(var, default):
    return Path(config.one_slash(str(Path(os.environ.get(var) or default).expanduser())))


NO_ROOT = Path("/nonexistent/hayfind/no-root")  # FIRST_ROOT when the profile names no root: never a folder, so
                                                # the files probe says missing and nothing is read or deleted
HOME = _env_path("HAYFIND_HOME", "~/.hayfind")


def folder_key(key):
    """A folder key of the profile as hayfind.locations.settings() asks for it: SETTINGS where it has the key (its
    paths are expanded), else the profile's own value (`locations`, `id_roots`, `exclude.patterns`)."""
    return SETTINGS[key] if key in SETTINGS else PROFILE.get(key)


def has_rows():
    """True when the profile keeps its folders in `locations`, False for one from before 0.1.7 (`roots`)."""
    return folder_key("locations") is not None


# The folders a files document's name is made from, in order: beside `locations` the profile's `id_roots`, else its
# roots. A name relative to the first one (FIRST_ROOT) says nothing about whether the folder is read: rules() does.
ROOT_PATHS = tuple(Path(config.expand(str(p))) for p in folder_key("id_roots") or ()) if has_rows() else tuple(
    Path(p) for p in SETTINGS["roots"])
FIRST_ROOT = _env_path("HAYFIND_FIRST_ROOT", ROOT_PATHS[0] if ROOT_PATHS else NO_ROOT)
if has_rows():                                           # the variable names a root, and there are none beside rows
    FIRST_ROOT = ROOT_PATHS[0] if ROOT_PATHS else NO_ROOT


def _plainer(p):
    """An exclude.paths entry with one of macOS's own prefixes before another (/.nofollow/.vol/…) without the first,
    which names nothing: locations takes one off."""
    from hayfind import denylist
    q = "/" + str(p).lstrip("/") if str(p).startswith("/") else str(p)
    while denylist.system_prefix(q) in ("/.nofollow", "/.resolve"):
        rest = "/" + "/".join(q.split("/")[2 if q.startswith("/.nofollow") else 3:])
        if not denylist.system_prefix(rest):
            return p
        p = q = rest
    return p


def rules(disk=True, dir_names=None, leads=None):
    """A new hayfind.locations.Rules for the profile this process runs with: which places are read, which are left
    out, and what a document is called. Make one for each run and each request (it keeps what it looked up).
    `dir_names`: the folder names never entered, when they aren't the profile's. `leads` (file_links.leads(db)): for rules
    that don't ask the disk, where the profile's folders led in the last run."""
    from hayfind import locations

    def key(k):
        v = folder_key(k)
        return [_plainer(p) for p in v] if k == "exclude.paths" and v else v
    if has_rows():
        s = locations.settings(key)
    else:                                                # FIRST_ROOT and ROOT_PATHS as they are now (tests move them)
        roots = [str(p) for p in (FIRST_ROOT,) + tuple(ROOT_PATHS[1:])]
        if roots == [str(NO_ROOT)]:
            roots = []
        s = locations.settings(lambda k: roots if k == "roots" else key(k))
    if dir_names is not None:
        s = s._replace(dir_names=tuple(sorted(dir_names)))
    return locations.Rules(s, disk=disk, leads=leads)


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


_CODE_PAGE = re.compile(r"(?:x-)?(?:cp|ms|win|windows|ibm|dos)-?(\d{3,5})\Z")
# Names in use that Python has under another one: RFC 1556's two for Hebrew (the letters' order, not other bytes), and
# IANA's for Microsoft's Shift JIS.
_ALIASES = {"iso-8859-8-i": "iso-8859-8", "iso-8859-8-e": "iso-8859-8", "windows-31j": "cp932"}
# Read as browsers read them: as the Windows code page that has the same letters, and more where these have none.
_WIDER = {"iso8859-1": "cp1252", "tis-620": "cp874", "iso8859-11": "cp874"}
_MARK = re.compile("[\u2010-\u2026]")                    # dashes, curly quotes, bullet, ellipsis
_ACCENT = re.compile("[a-z]{0}|{0}[a-z][a-z]".format("[\xc0-\xd6\xd8-\xf6\xf8-\u024f\u1e00-\u1eff]"))
_SMALL_LATIN = re.compile("[\xdf-\xf6\xf8-\xff]")


def _can_encode(ch, codec):
    try:
        return bool(ch.encode(codec))
    except UnicodeError:
        return False


def _as_utf8(raw, text, codec):
    """decode_text's rule: the bytes read as UTF-8 where they are UTF-8 under a wrong label, else None; `text` is what
    they read as in the label's charset."""
    utf8 = raw.decode("utf-8", "replace")
    count = Counter(c for c in utf8 if c > "\x7f")
    chars = [c for c in count if c != "\ufffd" and unicodedata.category(c) not in ("Cc", "Cn", "Co")]
    good = sum(count[c] for c in chars)
    if good < 4 * (sum(count.values()) - good):          # one bad byte can cost three characters
        return None
    if text.replace("\ufffd", "").isascii() or _MARK.search(utf8):
        return utf8
    need = 3 if _SMALL_LATIN.search(text) else 1         # more where the label reads small accented letters itself
    if len(list(itertools.islice(_ACCENT.finditer(utf8), need))) == need:
        return utf8
    known = sum(_can_encode(c, codec) for c in chars)
    if known > 1 and len(utf8) < len(text):
        return utf8
    signs = sum(unicodedata.category(c)[0] not in "LM" for c in set(text) if "\x7f" < c != "\ufffd")
    few = 2 * signs >= len(chars) or "\ufffd" in text and "\ufffd" not in utf8
    return utf8 if len(chars) >= (3 if few else 12) else None


def decode_text(raw, charset):
    """A mail part's or a web page's bytes as text: read in the charset the label names, else as UTF-8, a replacement
    character for each byte that has no letter. Python doesn't know every name in use (windows-874, Outlook's for
    Thai mail, only from 3.14, and x-windows-874 not even then), so an unknown one is tried again as cp<its number>,
    without its "x-", or by _ALIASES.

    The label can be wrong. The bytes are read as UTF-8 instead where that loses at most one in five of the characters
    beyond ASCII and gives what another charset's bytes hardly ever give by accident: a dash, a curly quote or an
    ellipsis; an accented letter beside small ones (three where the label reads small accented letters too); two
    characters the label's charset has, in a text shorter than the label's; or many different characters (twelve; three
    where the label loses some or reads mostly signs). Also where the label reads nothing beyond ASCII. Pure ASCII
    bytes always follow the label.

    A few short words can be either. Those stay with the label when UTF-8 shows none of that (a Chinese word under a
    Thai or Japanese label, whether or not Python knows its name; a word in capitals with one accent), and come out as
    UTF-8 when it does though the label was right (half-width katakana or a Polish word before a sign, a Thai word
    joined to a Latin one, a Polish, Thai, Korean or Chinese word with a damaged byte)."""
    name = (charset or "utf-8").strip().lower().replace("_", "-")
    page = _CODE_PAGE.match(name)
    other = "cp" + page.group(1) if page else name[2:] if name.startswith("x-") else _ALIASES.get(name, name)
    for n in (name, other, "utf-8"):
        try:
            codec = codecs.lookup(n).name
            codec = _WIDER.get(codec, codec)
            text = raw.decode(codec, "replace")
            break
        except (LookupError, ValueError):                # unknown, or no charset for text ("hex", "undefined")
            pass
    if codec.startswith("utf-8") or raw.isascii():
        return text
    return _as_utf8(raw, text, codec) or text


_LIGATURES = {0xFB00: "ff", 0xFB01: "fi", 0xFB02: "fl", 0xFB03: "ffi", 0xFB04: "ffl", 0xFB05: "st", 0xFB06: "st"}


def _thai(pattern):
    """The pattern compiled, its K a Thai consonant, S a sign that only follows a letter (a vowel after, above or
    below it, a tone mark or another mark) and T a tone mark."""
    for k, chars in (("K", "\u0e01-\u0e2e"), ("S", "\u0e30-\u0e3a\u0e45\u0e47-\u0e4e"), ("T", "\u0e48-\u0e4b")):
        pattern = pattern.replace(k, chars)
    return re.compile(pattern)


# Spaces no Thai spelling has. Before a sign the character before it can carry (two signs that can't meet stay apart,
# as in a list of vowels), and between a leading vowel and its consonant.
_THAI_SIGN = _thai(" (?:(?<=[K] )(?=[S])|(?<=[\u0e31\u0e34-\u0e39\u0e4d] )(?=[T])|(?<=[T] )(?=[\u0e30\u0e32\u0e33])|"
                   "(?<=[KT]\u0e4d )(?=\u0e32)|(?<=[K][T] )(?=\u0e4d\u0e32)|"    # sara am as two characters
                   "(?<=[\u0e34\u0e38] )(?=\u0e4c)|(?<=\u0e32 )(?=\u0e30)|(?<=[\u0e40-\u0e44] )(?=[K]))")
# Before a consonant, after what ends no syllable: mai han-akat, or sara e with a consonant and sara i or ii, a tone
# mark on them or not. And before one or two silent consonants (the last has a thanthakhat).
_THAI_OPEN = _thai(" (?:(?:(?<=\u0e31 )|(?<=\u0e31[T] )|(?<=\u0e40[K][\u0e34\u0e35] )|(?<=\u0e40[K][\u0e34\u0e35][T] ))"
                   "(?=[K])|(?<=[KS] )(?=[K]{1,2}[\u0e34\u0e38]?\u0e4c))")
# The same before a consonant without a sign of its own, so one that closes the syllable: after sara uee, with a tone
# mark or not; after maitaikhu, but for the word KO KAI + maitaikhu; after a tone mark on a consonant that has no
# vowel above, below or in front, but for the word BO BAIMAI + mai ek. KO KAI with a tone mark is a word too, in
# Northern Thai and in casual writing, and CHO CHAN and O ANG with one are taken for casual ones: after these three
# only the space in the words that end in O ANG + NO NU goes ("before", "lump", "soft").
_THAI_CLOSED = _thai(" (?:(?<=\u0e37 )|(?<=\u0e37[T] )|(?<=[\u0e02-\u0e2e]\u0e47 )|(?<=[\u0e40\u0e41]\u0e01\u0e47 )|"
                     "(?<=[K][T] )(?<![\u0e40-\u0e44][K][T] )(?<![\u0e40-\u0e44][K][K][T] )(?<!\u0e1a\u0e48 )"
                     "(?:(?<![\u0e01\u0e08\u0e2d][T] )|(?=\u0e2d\u0e19(?![S]))))(?=[K](?![S]))")
_STARTS = re.compile("[\x00-\x7f]|(?![\u1160-\u11ff\U00016d40-\U00016d7f])[^\\W_]")   # composes with nothing before it


def pdf_clean(text):
    """A PDF's text without the spaces pdftotext puts inside a Thai word where the PDF places a mark by hand, as far
    as the spelling shows them (an exact search misses a word split so), the Latin ligatures as letters, in NFC (but
    for a run of over 500 combining marks). A space that could stand between two words stays, so some words stay
    split."""
    text = text.translate(_LIGATURES)
    for rule in (_THAI_SIGN, _THAI_OPEN, _THAI_CLOSED):  # the signs first: the other two look at whole syllables
        text = rule.sub("", text)
    out, i = [], 0
    while i < len(text):                                 # NFC in pieces that end before a letter or an ASCII
        m = _STARTS.search(text, i + 500, i + 1000)      # character: on Python 3.9 its time grows with the square of
        j = m.start() if m else i + 1000                 # a run of combining marks
        out.append(nfc(text[i:j]))
        i = j
    return "".join(out)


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
    """`--deadline HH:MM`, as a person types it → today at that time in the index's zone (already past if the
    time has gone). None stays None. Parsed once, when the command starts: what it returns carries the date."""
    if not hhmm:
        return None
    if isinstance(hhmm, datetime):
        return hhmm if hhmm.tzinfo else hhmm.replace(tzinfo=ZONE)
    m = re.fullmatch(r"(\d{1,2}):(\d{2})", str(hhmm).strip())
    if not m or int(m.group(1)) > 23 or int(m.group(2)) > 59:
        raise ValueError("a deadline is HH:MM, got %r" % (hhmm,))
    now = datetime.now(ZONE)
    return now.replace(hour=int(m.group(1)), minute=int(m.group(2)), second=0, microsecond=0)


def step_deadline(minutes):
    """A deadline `minutes` from now (deadline_left has the rules); None stays None."""
    return None if minutes is None else time.monotonic() + 60.0 * float(minutes)


def deadline_left(deadline):
    """Seconds until a deadline, 0 or less once it has passed; None without one. The one place that says when a step
    that ends on time ends. A deadline is one of two things:

    - How long a step may take: step_deadline(minutes), which the step itself asks for when it starts, so its time is
      whole however long the steps before it took. It counts on time.monotonic(): midnight and a changed system time
      don't move it, and time the Mac sleeps doesn't count. The value never leaves its process (no file, argument or
      environment variable): Apple's Python 3.9 counts time.monotonic() from each process's own start. Between
      processes go minutes.
    - A time of day a person gave: parse_deadline()'s datetime. It carries the date, so after midnight it has passed
      and never means the next evening.

    A step the job starts is given minutes, never an HH:MM: that has no date, and the step may start after midnight."""
    if deadline is None:
        return None
    if isinstance(deadline, (int, float)):
        return deadline - time.monotonic()
    if deadline.tzinfo is None:
        deadline = deadline.replace(tzinfo=ZONE)
    return deadline.timestamp() - time.time()


def deadline_passed(deadline):
    """Whether a step has to end now: its time is up, or it holds the collect or the page lock and has to make way
    (must_stop), which goes for a step without a deadline too."""
    if must_stop():
        return True
    left = deadline_left(deadline)
    return left is not None and left <= 0


# Making way. Whoever takes something out of the index at once (hayfind.removal) holds a lock on run/make-way.lock while
# it waits for the collect and page locks. The step that holds one of those looks here wherever it asks whether its
# time is up, and ends itself. The kernel drops the lock with the process, so a request never outlives who made it.
#
# The order of the locks. Whoever holds one takes only what stands further down, or tries once without waiting:
#   1. job.lock (the index job)
#   2. collect.lock (a collect, a re-read, `removal tidy`, a command that takes something out)
#   3. pages.lock (a page fetch, which never takes collect.lock; a command that takes something out, after 2)
#   4. make-way.lock (only ever tried)
#   5. the lock of the profile's folder, then the state folder's (profile_store._locked, _state_locked: both give up
#      after some seconds)
# The GPU's, the server's and the update's locks stand apart: nobody waits for one of these while holding one of those.
WAY_FILE = "make-way.lock"   # in run/: held by a command that waits for a step to stop (removal.make_way)
WAY_LOOK_S = 0.25
# A step that ends early every time never comes to its last part. After STOPS_ENOUGH stops in a row the next one goes on
# although somebody waits, for STOPS_REST_S seconds, twice as long after each further stop. A changed profile still
# ends it.
STOPS_FILE = "way-stops"     # in run/: how many collects in a row ended for a command that waited
STOPS_ENOUGH, STOPS_REST_S = 3, 300


class _Way(object):
    def __init__(self):
        self.on, self.stop, self.next, self.stamp, self.rest = False, None, 0.0, None, 0.0


_WAY = _Way()


def heed_way(on, rest=0):
    """Called with True by a step that has just taken the collect or the page lock, and with False when it gives it
    back. In between must_stop() answers for it. `rest`: for so many seconds it doesn't make way (way_rest)."""
    _WAY.__init__()
    if on:
        _WAY.stamp = _profile_stamp()
        _WAY.rest = time.monotonic() + rest
        _WAY.on = True


def way_stops():
    """How many collects in a row ended for a command that waited, the last one included."""
    try:
        with open(str(P.run / STOPS_FILE)) as f:
            return max(0, int(f.read(20)))
    except (OSError, ValueError):
        return 0


def way_rest():
    """How long the collect that starts now goes on although a command waits, in seconds."""
    n = way_stops() - STOPS_ENOUGH
    return 0 if n < 0 else STOPS_REST_S * 2 ** min(n, 5)


def way_counted(stopped):
    """At the end of a collect: `stopped` says that it ended for a command that waited, else it came to its end and
    the count starts again. The count is only a help: that it can't be written stops nobody."""
    try:
        if stopped:
            fd = os.open(str(P.run / STOPS_FILE), os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW, 0o600)
            try:
                n = b"%d\n" % (way_stops() + 1)
                os.ftruncate(fd, 0)
                os.pwrite(fd, n, 0)
            finally:
                os.close(fd)
        else:
            os.unlink(str(P.run / STOPS_FILE))
    except OSError:
        pass


def must_stop(now=False):
    """Why this step has to end, or None: "way" when somebody waits for its lock, "profile" when the profile isn't the
    one this process loaded, so that nothing more is read or stored by rules that are over. Once said it stays. It
    looks at most every WAY_LOOK_S seconds, or `now`."""
    w = _WAY
    if not w.on or w.stop:
        return w.stop
    t = time.monotonic()
    if now or t >= w.next:
        w.next = t + WAY_LOOK_S
        if t >= w.rest and _way_wanted():
            w.stop = "way"
        else:
            stamp = _profile_stamp()
            if stamp != w.stamp:
                w.stamp = stamp
                if profile_changed():
                    w.stop = "profile"
        if w.stop:
            log_event("step-stops", why=w.stop)
    return w.stop


def _way_wanted():
    try:
        fd = os.open(str(P.run / WAY_FILE), os.O_RDONLY)
    except OSError:                                      # nobody ever asked
        return False
    try:
        fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
        return False
    except OSError as e:
        return e.errno in (errno.EWOULDBLOCK, errno.EAGAIN)
    finally:
        os.close(fd)


def _profile_stamp():
    try:
        st = os.stat(config.place()[0])
        return st.st_ino, st.st_mtime_ns, st.st_ctime_ns, st.st_size
    except (OSError, ValueError):                        # none at all, or one nobody may look at
        return None


def profile_changed():
    """True when the profile's file says something else than what this process loaded, or can't be read now."""
    try:
        return config.place()[0] == _LOADED[0] and config.load().data not in (_LOADED[1], PROFILE.data)
    except Exception:                                    # noqa: BLE001 (half written, or not to be used)
        return True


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
            raise FileNotFoundError(SF.missing_text(HOME))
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
def _workstations(root, marker=None, depth=1, rows=None):
    """{tag: tag} for every folder under `root`, down to `depth` levels, that holds a file named `marker`;
    the tag is the folder's NFC path relative to `root`. Hidden folders and symlinked folders are skipped.
    No marker, or a depth under 1: no tags. `rows` (a fingerprint of the rules) says that the profile has `locations`:
    then only folders that are read are listed or looked into, those brought back inside a left-out one too."""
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

    if rows is None:
        walk(str(Path(root)), "", 1)
        return out
    judge = rules()

    def read(d):
        a = judge.read(d, is_dir=True)
        return a.known and a.yes

    def look(d, level):
        if level and os.path.lexists(os.path.join(d, marker)):
            tag = judge.id(d)
            if tag and not os.path.isabs(tag):
                out[tag] = tag
        if level < depth:
            for _name, path in subdirs(d):
                if read(path):
                    look(path, level + 1)

    if read(root):
        look(root, 0)
    for start in judge.starts():                         # a folder brought back inside one that isn't read
        tag = "" if start.missing else judge.id(start.real)
        if tag and not os.path.isabs(tag) and tag.count("/") < depth:
            look(start.real, tag.count("/") + 1)
    return out


def workstations(refresh=False):
    """Folder tags: every folder under FIRST_ROOT holding the profile's tags.marker_file, down to tags.depth levels
    (depth 2: the top level and one level down). Keyed by the folder's NFC path relative to FIRST_ROOT, which is
    also its tag: {"Garden": "Garden", "Garden/Tools": "Garden/Tools"}. No marker in the profile: {}."""
    if refresh:
        _workstations.cache_clear()
    if not has_rows():
        return dict(_workstations(str(FIRST_ROOT), TAG_MARKER, TAG_DEPTH))
    if not TAG_MARKER:
        return {}
    from hayfind import locations
    return dict(_workstations(str(FIRST_ROOT), TAG_MARKER, TAG_DEPTH, locations.fingerprint(rules(disk=False).s)))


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


class NoAnswer(Exception):
    """The disk didn't say in time what a question needs (infolder.in_time): a drive that stopped answering. Neither
    a yes nor a no, and no OSError, which many places take for "not there"."""


def _name_on_disk(typed, leads):
    """What the file at the absolute path `typed` is called in the index, None for a place that isn't read. Asked by
    its text first, so that nothing outside the folders that are read is looked at; then on the disk, in one go with a
    time limit, since the rules look at the folder of every row. For a place that is left out below a folder that is
    read, that folder is asked about instead: so as long as a drive doesn't answer, both raise NoAnswer, and the answer
    doesn't tell which places are left out. `leads` is file_links.leads(), where the folders were last seen to
    lead."""
    def ask(judge):
        a = judge.read(typed)
        return None if a.known and not a.yes else judge.id(typed)

    def by_text():
        """typed itself, the nearest folder above it that is read, or None."""
        judge = rules(disk=False, leads=leads)
        if ask(judge) is not None:
            return typed
        up = os.path.dirname(typed)
        while up != os.path.dirname(up):
            if judge.read(up, is_dir=True).yes:
                return up
            up = os.path.dirname(up)
        return None
    from hayfind import infolder
    near = infolder.in_time(infolder.LINKS, by_text)
    if near is None:
        return None
    if near == typed:
        return infolder.in_time("the rules", lambda: ask(rules()))
    infolder.in_time("the rules", lambda: rules().place(near))
    return None


def resolve_doc(db, ref):
    """A doc_id from anything a person or session would type: a doc_id, a files-root path (absolute, ~ or
    relative), a transcript path, a URL, a session uuid or its 8-character prefix. None if nothing (or
    more than one document) matches. Raises NoAnswer when only the disk could tell (a path spelled otherwise than in
    the index) and a drive doesn't answer."""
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
    r = config.one_slash(r)                          # as the folders below are spelled
    if r.endswith(".jsonl"):
        m = _UUID.search(os.path.basename(r))
        if m:
            return exists("convo:" + m.group(0).lower())
    typed = r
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
    hit = exists("file:" + rel) or _one(db, "path", rel)
    if hit is None and typed.startswith("/") and has_rows():     # another spelling, or below a later naming folder
        try:                                         # a place that isn't read answers like one that isn't there
            from hayfind import file_links
            name = _name_on_disk(typed, file_links.leads(db))
            hit = exists("file:" + name) if name is not None else None
        except (OSError, ValueError, RecursionError):    # a NUL, half a surrogate pair, a path too deep to look up
            return None
    return hit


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


# Where sqlite's and FTS5's errors begin to repeat a value: a title or a whole chunk that isn't UTF-8, or the query.
_VALUE_RE = re.compile(" with text |(?<=malformed MATCH expression: )| ?\\bnear [\"']|, got \"|(?<=no such column: )|"
                       "(?<=unrecognized token: )|(?<=unknown special query: )|(?<=bad JSON path: )")


def error_words(e):
    """What an error says, for a log line or an answer: cut where sqlite repeats a value of a database or of a
    query (_VALUE_RE)."""
    said = str(e)
    m = _VALUE_RE.search(said)
    return said[:m.start()] if m else said


def error_text(e):
    """The error's type and its error_words."""
    return "%s: %s" % (type(e).__name__, error_words(e))


def print_error(e):
    """The traceback of `e` and of the errors behind it on stderr (a log, for the server and the job), each error's own
    line as error_text gives it, which traceback.print_exc wouldn't cut."""
    import traceback
    chain = []
    while e is not None and e not in chain:
        chain.append(e)
        e = e.__cause__ or (None if e.__suppress_context__ else e.__context__)
    for x in reversed(chain):
        print("Traceback (most recent call last):\n%s%s" % ("".join(traceback.format_tb(x.__traceback__)),
                                                            error_text(x)), file=sys.stderr, flush=True)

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
        left = deadline_left(deadline)
        if left is not None:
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


def in_folder_text(p):
    """A logged --in folder as `--in` takes it, quoted for the shell, as history and replay print it: as logged."""
    import shlex
    return shlex.quote(str(p))


from hayfind.records import ScanCtx, Scope, ChunkIn, Link, FileRef, Doc, Seen, EvictedDoc  # noqa: E402,F401
from hayfind.results import _is_archive, fold_and_group, _f, _snippet, result_for, _round  # noqa: E402,F401
