"""estimate.py: how many files the chosen folders hold, and about how long a first index of them takes on this Mac,
before anybody has said yes to a folder.

    count(folders, profile)            the counter: files, documents and files that aren't downloaded, per folder
    take_sample(counts, profile)       the sampler: reads a few files of the ticked folders in a program of its own
                                       and times it; the pace of this Mac, or why there is none
    estimate(counts, sample)           the two together: pieces of text and seconds of work, None where not known
    start_count(started_by)            the one-shot launchd job that counts for the setup server, and
    read_counts()                      what it wrote

- **The counter opens no file to read it.** It lists folders and looks at each entry's stat, by the same rules as the
  index (hayfind.locations, guard.walk_files), so the deny list, the left-out places and the marker file hold here
  too. It may look into a folder nobody has ticked: it only counts there.
- **The sampler reads ticked folders only**, and of those the ones the counter could count. It runs in a child process
  with a profile, a state folder and a staging folder of its own in one temporary folder. The caller removes that
  folder when the child is done, and the child does when its caller is gone. When both are killed at once, it stays
  until the next sweep_leftovers(): setup's step, the job and every sample begin with one. What the child reads goes
  through the secret scan like everything the index reads, and into no index. It takes the real GPU lock.
- **Nothing is downloaded**: a file or a folder that lies only in iCloud is counted, never opened or listed.
- **What is kept is numbers.** Neither the counts nor the sample hold a file's name or any text; the counts note
  the patterns that were left out.
- **"Not counted" is never 0.** A folder has one of STATES, and its numbers are None unless it was counted. "No time"
  is a normal answer as well: estimate() then gives None for the time and says why.

The job (labels.ONE_SHOT, launchd/count.plist.in, libexec/count_job.sh) runs with the index job's permission, counts
and never samples, and takes itself away. Who started it decides what it looks at: for an app only the folders indexed
now, and none that lies in a place macOS asks about (_ASKS) or holds one, whatever hayfind may read; once an hour at
most.

    hayfind-run estimate job --by app|person      the job's own step
    hayfind-run estimate sample                   the sampler's child (its profile and folders come from take_sample)
    hayfind-run estimate compare [--json]         estimate and real time side by side, on a Mac that has an index

Standard library only (Python 3.9); a model is loaded in the sampler's child alone.
"""
from __future__ import annotations

import argparse
import collections
import contextlib
import errno
import fcntl
import json
import os
import random
import re
import shutil
import signal
import stat
import sys
import tempfile
import threading
import time
from pathlib import Path

from hayfind.readers.kinds import ARCHIVE, KINDS as _K

VERSION = 1                                # of the counts, the sample and the job's file

# A folder's `state`. Its numbers are None in every state but COUNTED.
COUNTED = "counted"
NOT_ALLOWED = "not_allowed"                # macOS doesn't let this program list it, or (`only_person`) nobody looked:
#                                            an app asked, and macOS may ask about the folder
NOT_YET = "not_yet"                        # nobody has counted it so far
REFUSED = "refused"                        # on the deny list, or hayfind's own folder: not looked at
LEFT_OUT = "left_out"                      # a marker file or a left-out row covers it
MISSING = "missing"                        # nothing is there
NO_FOLDER = "no_folder"                    # a file
NOT_DOWNLOADED = "not_downloaded"          # the folder itself lies only in iCloud
CANT_TELL = "cant_tell"                    # the disk didn't say
STATES = (COUNTED, NOT_ALLOWED, NOT_YET, REFUSED, LEFT_OUT, MISSING, NO_FOLDER, NOT_DOWNLOADED, CANT_TELL)

SAID = {
    NOT_ALLOWED: "not counted: macOS didn't allow it",
    NOT_YET: "not counted yet: hayfind counts files in the background, and that hasn't run since setup",
    # The states SRV-6 and SETUP-6 have no sentence for.
    REFUSED: "not counted: hayfind never reads this folder",
    LEFT_OUT: "not counted: this folder is left out",
    MISSING: "not counted: the folder isn't there",
    NO_FOLDER: "not counted: this is a file, not a folder",
    NOT_DOWNLOADED: "not counted: the folder isn't downloaded from iCloud",
    CANT_TELL: "not counted: the Mac couldn't say what's in it",
}
# NOT_ALLOWED with `only_person`.
SAID_TO_AN_APP = "not counted: macOS may ask about this folder, so an app can't have it counted"

KINDS = tuple(dict.fromkeys(["md", "txt", "html", "pdf", "office", "eml"] + [k.kind for k in _K.values()]))
BY_SIZE = ("md", "txt", "html", "csv")          # their text grows with the file; the others' is taken per document
# For the suggestions (hayfind.suggest), by name alone: installers, photos and source code, is the folder a git
# repository itself, how many it holds (not those inside another one), and how many of the documents lie in one of either.
FOR_SUGGEST = ("dmg", "pkg", "photos", "code", "repository", "repositories", "in_repositories")
NUMBERS = ("files", "documents", "not_downloaded", "too_big", "folders_not_downloaded", "folders_unread",
           "kinds") + FOR_SUGGEST
INSTALLERS = ("dmg", "pkg")
PHOTOS = frozenset("jpg jpeg heic heif png tif tiff webp avif raw dng cr2 cr3 nef arw orf rw2 raf".split())
# Programs, shell, SQL and stylesheets. What a person may have written as a text or keeps as data isn't in here: LaTeX,
# notebooks, Markdown and HTML, or json, xml, yaml and csv.
CODE = frozenset("""c h cc cpp cxx hh hpp hxx ino m mm swift metal java kt kts scala groovy gradle clj cljs cs fs vb go
    rs zig nim d dart py pyi pyx rb php pl pm lua tcl r jl js jsx mjs cjs ts tsx vue svelte coffee ex exs erl hrl hs ml
    mli elm lisp el scm f f90 f95 pas asm s v sv vhd vhdl sol glsl wgsl cmake sh bash zsh fish ps1 bat cmd applescript
    awk sql css scss sass less styl""".split())

SAMPLE = 30                                # files of each kind in each ticked folder, at most
READ_S = 60.0                              # the sampler stops reading after this,
EMBED_S = 40.0                             # and embedding after this (a search waits up to 90 s for the GPU lock)
GPU_WAIT_S = 60.0
SAMPLE_LIMIT_S = 600.0                     # the child is stopped after this, a cold model load included
END_LIMIT_S = 30                           # a child without a caller is gone after this, whatever holds it up
SMALL_KIND = 0.05                          # a kind without a sample is guessed only up to this share of the documents

NAMED = ("~/Documents", "~/Desktop", "~/Downloads", "~/Library/Mobile Documents/com~apple~CloudDocs")
_ASKS = ("~/Documents", "~/Desktop", "~/Downloads", "~/Library/Mobile Documents", "~/Library/CloudStorage",
         "~/Library/Containers", "~/Library/Group Containers", "/Volumes")
_SYSTEM_LINKS = ("/tmp", "/var", "/etc")

COUNTS_FILE, PACE_FILE, STAMP_FILE = "folder-counts.json", "folder-pace.json", "folder-counts.stamp"      # in run/
APP, PERSON = "app", "person"
APP_EVERY_S = 3600
JOB_LIMIT_S = 1800                         # the job ends after this: a listing can hang

_TEMP_PREFIX = "hayfind-sample-"
_TEMP_NAME = re.compile(re.escape(_TEMP_PREFIX) + r"([0-9]+)-")
_IN_JOB = False                            # is this process the job's own step? main() says so

# ------------------------------------------------------------------ the counter


def _list(folders):
    """[{"path", "ticked", "skip"}] of what a caller hands in: paths, or rows like the profile's `locations`
    ({"path", "index", "skip"}); a plain path is ticked."""
    out = []
    for f in folders:
        row = {"path": str(f)} if isinstance(f, (str, os.PathLike)) else dict(f)
        ticked = row.get("ticked", row.get("index", True))
        out.append({"path": str(row["path"]), "ticked": ticked is True, "skip": list(row.get("skip") or ())})
    return out


def indexed_folders(profile):
    """The folders the profile has indexed now, as rows for count(): its indexed `locations`, else its `roots`."""
    rows = profile.get("locations")
    if rows is None:
        return [{"path": str(r), "index": True} for r in profile.get("roots") or ()]
    return [dict(r) for r in rows if isinstance(r, dict) and r.get("index") is True]


def _fits(f, profile, env):
    """Can the rules take this row at all? Not a path that isn't absolute, say, or one in a spelling of macOS's own."""
    try:
        _settings([{"path": f["path"], "index": True, "skip": f["skip"]}], profile, env)
        return True
    except ValueError:
        return False


def _profile(profile, env):
    from hayfind import config
    return config.load(env=env) if profile is None else profile


def _rows_for(one, listed, profile, env):
    """The `locations` rows to count (or read) with: the profile's left-out rows, the ticked folders, the unticked ones
    left out (one lying in a ticked folder isn't read there), and `one`, if given, as an indexed row."""
    from hayfind import config, locations

    def at(p):
        return locations._norm(config.expand(p, env))
    mine = {at(f["path"]) for f in listed}
    rows = [dict(r) for r in profile.get("locations") or () if isinstance(r, dict) and r.get("index") is not True
            and isinstance(r.get("path"), str) and at(r["path"]) not in mine]
    done = set()
    for f in ([one] if one is not None else []) + listed:
        if at(f["path"]) in done or f["ticked"] and f is not one and not f["fits"]:
            continue                                     # a ticked row nobody can read stops no other folder
        done.add(at(f["path"]))
        row = {"path": f["path"], "index": f is one or f["ticked"]}
        if f["skip"] and row["index"]:
            row["skip"] = f["skip"]
        rows.append(row)
    return rows


def _settings(rows, profile, env):
    """hayfind.locations' Settings for `rows` beside everything else the profile says about folders."""
    from hayfind import locations
    asked = [r["path"] for r in rows if r.get("index")]

    def get(key):
        if key == "locations":
            return rows
        if key == "contract_version":
            return 2
        if key == "id_roots":
            return asked
        return () if key == "roots" else profile.get(key)
    return locations.settings(get, env)


@contextlib.contextmanager
def _no_downloads():
    """While it lasts, listing a folder or opening a file that lies only in iCloud fails instead of fetching it
    (common.downloads_off); afterwards the process is as it was. RuntimeError when macOS doesn't take the setting."""
    import ctypes
    from hayfind import common as C
    libc = ctypes.CDLL("/usr/lib/libSystem.B.dylib", use_errno=True)
    was = libc.getiopolicy_np(C.IOPOL_TYPE_VFS_MATERIALIZE_DATALESS_FILES, C.IOPOL_SCOPE_PROCESS)
    C.downloads_off()
    try:
        yield
    finally:
        if was >= 0:
            libc.setiopolicy_np(C.IOPOL_TYPE_VFS_MATERIALIZE_DATALESS_FILES, C.IOPOL_SCOPE_PROCESS, was)


@contextlib.contextmanager
def _nothing_logged():
    """The guard logs what a walk can't list, by its path. A count before anybody has agreed to a folder leaves no
    trace in the log."""
    from hayfind import common as C
    was, C.log_event = C.log_event, lambda kind, **fields: None
    try:
        yield
    finally:
        C.log_event = was


def _of_errno(e):
    return NOT_ALLOWED if e in (errno.EPERM, errno.EACCES) else NOT_DOWNLOADED if e == errno.EDEADLK else CANT_TELL


Way = collections.namedtuple("Way", "link inside holds")


def way(path, env=None, closed=()):
    """The way to the folder `path`, looked at part by part, and at nothing on the deny list or in a place of `closed`:
    `link` is True when the folder or one above it is a link (for a place in the home folder, one below the home), False
    when none is, None when that can't be told. `inside`: the way leads into a place of `closed`; `holds`: such a place
    lies below the folder. Where a link leads is never handed on."""
    from hayfind import config, guard, locations
    home, closed = (locations._norm(config.expand("~", env)),
                    [locations._norm(config.expand(c, env)) for c in closed])
    rest = [(x, True) for x in locations._norm(config.expand(str(path), env)).split("/") if x]
    at, link, hops = "/", False, 0

    def unknown():                                       # with parts of its own left that nobody looked at
        return link or (None if any(own for _x, own in rest) else False)
    while rest:
        part, own = rest.pop(0)
        if part == "..":
            at = os.path.dirname(at)
            continue
        at = os.path.join(at, part)
        plain = locations._nfc(guard._without_data_volume(at))
        if any(guard._under_folded(plain, c) for c in closed):
            rest.insert(0, (part, own))                  # whether this one is a link isn't known either
            return Way(unknown(), True, False)
        if guard.refuse(plain, is_dir=True):
            return Way(link or None, False, False)
        try:
            to = os.readlink(at) if stat.S_ISLNK(os.lstat(at).st_mode) else None
        except OSError:
            return Way(link or None, False, False)
        if to is None:
            continue
        hops += 1
        if hops > 40:
            return Way(None, False, False)
        link = link or (own and plain not in _SYSTEM_LINKS and not guard._under_folded(home, plain))
        rest[:0] = [(x, False) for x in to.split("/") if x not in ("", ".")]
        at = "/" if to.startswith("/") else os.path.dirname(at)
    plain = locations._nfc(guard._without_data_volume(at))
    return Way(link, False, any(guard._under_folded(c, plain) for c in closed))


def _no_numbers(f, state, link=None):
    out = {"path": f["path"], "ticked": f["ticked"], "indexed": None, "state": state, "only_person": False,
           "link": link}
    if f["skip"]:
        out["skip"] = f["skip"]
    out.update((k, None) for k in NUMBERS)
    return out


def _listed(profile, env, disk=True):
    """The rules of the profile's list for _indexed(); None when it can't be read. `disk` False: they look at no folder,
    and where each leads is what the last index run found."""
    from hayfind import config, locations as L
    names = None if profile.get("locations") is None else [r.get("path") for r in indexed_folders(profile)]

    def get(key):                                        # id_roots says nothing here, and a profile being put together
        return names if key == "id_roots" else profile.get(key)              # may not have it yet
    try:
        s = L.settings(get, env)
    except ValueError:
        return None
    if disk:
        return L.Rules(s)
    from hayfind import overview
    db = overview._index()
    try:
        return L.Rules(s, disk=False, leads=overview.leads(db))
    finally:
        if db is not None:
            db.close()


def _indexed(path, rules, env):
    """Does the profile have the folder `path` indexed now, by a row of its own or one above it? None when `rules`
    (_listed()) can't tell."""
    from hayfind import config, locations as L
    a = rules.read(L._norm(config.expand(path, env)), is_dir=True) if rules is not None else None
    return a.yes if a is not None and a.known else None


def _settled(f, rules, env):
    """(state, None) when the folder `f` can't be counted, else (None, its walks: files.one_folder's)."""
    from hayfind import common as C, config, guard as G, locations as L
    from hayfind.readers import files
    at = L._norm(config.expand(f["path"], env))
    why = {p.rule for p in rules.problems() if p.row.index and p.row.path == at}
    if why & {L.DENIED, L.OWN_FOLDER}:
        return REFUSED, None
    for rule, state in ((L.MISSING, MISSING), (L.FILE_ROW, NO_FOLDER), (L.MARKER, LEFT_OUT)):
        if rule in why:
            return state, None
    walks = None
    if not why:                                          # the rules first: what they leave out isn't opened
        a = rules.read(rules.follow(at).stored, is_dir=True)
        if a.known and a.rule in (L.DENIED, L.OWN_FOLDER):
            return REFUSED, None
        try:
            walks = files.one_folder(rules, at)[0]
        except files.NoFolder:
            return LEFT_OUT, None                        # another row at the same place, or one closer, says so
    real = rules.follow(at).real
    try:
        if C.is_dataless(os.lstat(real)):
            return NOT_DOWNLOADED, None
        os.scandir(real).close()                         # here macOS asks, or says no
    except OSError as e:
        return _of_errno(e.errno), None
    return (CANT_TELL, None) if why else (None, walks)


class _Repositories(object):
    """The git repositories a count comes by: the walk stops at each .git folder and says so (on_skip), so nothing is
    looked at for it. A .git that is a file (a submodule, a second worktree) is none here."""

    def __init__(self):
        self.found, self.at, self.walks = set(), None, []

    def walk(self, rules, start, begin):
        """The walk that comes next, from `begin` or the start's folder on."""
        begin = start.real if begin is None else begin
        self.at = collections.Counter()                  # {a folder as the walk names it: the documents right in it}
        self.walks.append((begin, rules.place(begin).stored, self.at))

    def on_skip(self, a, name):
        if name == ".git" and a is not None and a.folder is not None and os.path.basename(a.folder) == name:
            self.found.add(os.path.dirname(a.folder))

    def document(self, path):
        """`path` is one the walk gave: below where it began, as the disk has it."""
        self.at[path.rpartition("/")[0]] += 1

    def _documents(self):
        """(folder, its documents), the folder's name worked out once and not for every file."""
        from hayfind import common as C
        for begin, top, at in self.walks:
            for d, n in at.items():
                rest = os.path.relpath(d, begin)
                yield top if rest == "." else os.path.join(top, C.nfc(rest)), n

    def numbers(self, folder):
        def above(d):                                    # `d` and the folders above it
            while True:
                yield d
                if os.path.dirname(d) == d:
                    return
                d = os.path.dirname(d)
        outer = [d for d in self.found if not any(x in self.found for x in above(os.path.dirname(d)))]
        return {"repository": folder in self.found, "repositories": len([d for d in outer if d != folder]),
                "in_repositories": sum(n for d, n in self._documents() if any(x in self.found for x in above(d)))}


def names_at(rules, path):
    """The name patterns left out in the folder `path`: its own, those of the indexed folders above it and those for
    everywhere. A folder that is a link has those of where it leads and none of the folders around the link: `rules`
    with the disk look there, others go by what the last index run found, so the job and hayfind.suggest say the same of
    the same settings."""
    if rules.old:
        return list(rules.s.patterns)
    return list(dict.fromkeys(p for p, row in rules.patterns_at(rules.follow(path)) if row is None or row.index))


def _count_one(f, listed, profile, env, total, told):
    from hayfind import common as C, config, denylist, guard as G, locations as L
    from hayfind.readers import files
    if denylist.system_prefix(L._norm(config.expand(f["path"], env))):
        return _no_numbers(f, REFUSED)                   # a spelling of macOS's own: it can't be judged
    try:
        rules = L.Rules(_settings(_rows_for(f, listed, profile, env), profile, env))
        state, walks = _settled(f, rules, env)
        link = None if state == REFUSED else way(f["path"], env).link
        if state is not None:
            return _no_numbers(f, state, link)
        n = collections.Counter()
        kinds, git, packed = {}, _Repositories(), L.archives_on(profile.get)

        def want(name):
            if not name.startswith("."):
                n["files"] += 1
                _stem, dot, end = name.rpartition(".")
                end = end.lower() if dot else ""
                if end in INSTALLERS:
                    n[end] += 1
                elif end in PHOTOS:
                    n["photos"] += 1
                elif end in CODE:
                    n["code"] += 1
            return files._takes(name)
        ctx = C.ScanCtx(full=False, known={}, stats=collections.Counter(), staging=Path("/nonexistent"))
        for start, begin in walks:
            git.walk(rules, start, begin)
            for names, p, st, _target in G.walk_files(rules, start, ctx, want=want, on_skip=git.on_skip, begin=begin,
                                                      package=files.closed_package):
                rel = names()[0]
                if files.claimed(rel):
                    continue
                kind = files.kind_of(rel)
                if kind == ARCHIVE and not packed:
                    continue
                here, big = not C.is_dataless(st), files._too_big(kind, st.st_size)
                n["too_big" if big else "documents"] += 1
                n["not_downloaded"] += 0 if here or big else 1
                if not big:
                    git.document(p)
                if here and not big:
                    held = kinds.setdefault(kind, [0, 0])
                    held[0], held[1] = held[0] + 1, held[1] + st.st_size
                if not f["ticked"] or hash(p) in told:
                    continue
                told.add(hash(p))                        # two ticked folders may both hold it
                total["too_big" if big else "documents"] += 1
                total["not_downloaded"] += 0 if here or big else 1
                if here and not big:
                    total[(kind, 0)] += 1
                    total[(kind, 1)] += st.st_size
        n["folders_not_downloaded"], n["folders_unread"] = ctx.stats["evicted_dirs"], ctx.stats["unlisted_dirs"]
        if not n["documents"] and (n["folders_unread"] or n["folders_not_downloaded"]):      # not all seen: no 0
            return _no_numbers(f, CANT_TELL if n["folders_unread"] else NOT_DOWNLOADED, link)
        out = _no_numbers(f, COUNTED, link)
        out.update((k, n[k]) for k in NUMBERS)
        at = L._norm(config.expand(f["path"], env))
        out.update(git.numbers(rules.follow(at).stored), kinds=kinds, names=names_at(rules, at))
        return out
    except G.Refused:
        return _no_numbers(f, REFUSED)
    except (OSError, ValueError, L.CantTell) as e:       # one folder never stops the others
        return _no_numbers(f, _of_errno(getattr(e, "errno", None)))


def count(folders, profile=None, env=None):
    """Count each of `folders` (paths, or rows like the profile's `locations`; "index" or "ticked" False for one that is
    only listed), as if it were indexed beside the ticked ones, with everything else the profile leaves out. Reads no
    file, fetches nothing and writes nothing.

    {"version", "at" (seconds since 1970), "folders": [one per folder, in order], "total": the ticked ones together}.
    A folder: "path" as handed in, "ticked", "indexed" (does the profile have it indexed now, as its list says), "state"
    (STATES), "only_person" (True in the job's answer alone: count_for_job), "link" (way()), and NUMBERS, each None
    unless the state is COUNTED: "files" (all but hidden ones), "documents" (those the index would take, not downloaded
    ones included; without one, and with a part nobody could look into, the folder isn't COUNTED),
    "not_downloaded", "too_big", "folders_not_downloaded" and "folders_unread" (their files aren't in the numbers),
    "kinds" ({kind: [documents that can be read now, their bytes]}) and FOR_SUGGEST, told by names alone. One that was
    counted has "names" as well: the patterns left out in it then. The total has a file in two ticked folders once,
    "counted" and "not_counted" (how many ticked folders), and None for its numbers when none could be counted. PDFs
    without text (scans) aren't told apart here: only the sample sees them."""
    prof = _profile(profile, env)
    listed = [dict(f, fits=_fits(f, prof, env)) for f in _list(folders)]
    total, told, out = collections.Counter(), set(), []
    with _nothing_logged():
        try:
            with _no_downloads():
                for f in listed:
                    out.append(_count_one(f, listed, prof, env, total, told))
        except (RuntimeError, ImportError):              # without that setting, or the deny list, nothing is listed
            out = [_no_numbers(f, CANT_TELL) for f in listed]
        rules = _listed(prof, env)
        for f in out:
            f["indexed"] = _indexed(f["path"], rules, env)
    return {"version": VERSION, "at": int(time.time()), "folders": out, "total": _total(out, total)}


def _total(folders, total):
    ticked = [f for f in folders if f["ticked"]]
    done = [f for f in ticked if f["state"] == COUNTED]
    out = {"counted": len(done), "not_counted": len(ticked) - len(done), "documents": None, "not_downloaded": None,
           "too_big": None, "kinds": None}
    if done:
        out.update((k, total[k]) for k in ("documents", "not_downloaded", "too_big"))
        out["kinds"] = {k: [total[(k, 0)], total[(k, 1)]] for k in KINDS if total[(k, 0)]}
    return out


def said(folder):
    """The sentence for a folder that wasn't counted ("not counted: ..."), None for one that was."""
    return SAID_TO_AN_APP if folder.get("only_person") else SAID.get(folder["state"])

# ------------------------------------------------------------------ the estimate


def estimate(counts, sample=None, model=None):
    """{"documents", "pieces", "seconds", "why"} for what count() gave (its total) or for one folder of it. `pieces` and
    `seconds` are None where they can't be told, and `why` says so: "not_counted", "no_sample" (nobody has measured
    yet, or the sample failed), "kind" (many documents of a kind the sample holds none of), "no_speed" (no model could
    be timed) or "other_model" (`model`, a models.model_tag, isn't the one that was timed). The seconds are work, not
    the time until it's done: reading, the secret scan, and embedding where the profile runs a model. An archive is one
    document, and pieces and seconds leave out what is in it: whoever shows them says so (archives())."""
    e = counts["total"] if "total" in counts else counts
    out = {"documents": e["documents"], "pieces": None, "seconds": None, "why": None}
    if e["kinds"] is None:
        return dict(out, why="not_counted")
    want = {k: v for k, v in e["kinds"].items() if v[0] and k != ARCHIVE}
    n = sum(v[0] for v in want.values())
    if not n:
        return dict(out, pieces=0, seconds=0.0)
    timed = {k: v for k, v in ((sample or {}).get("kinds") or {}).items() if v["files"]}
    if not timed:
        return dict(out, why="no_sample")
    known = sum(v[0] for k, v in want.items() if k in timed)
    size, unknown = (sum(v[1] for k, v in want.items() if k in BY_SIZE and k not in left) for left in ((), timed))
    if n - known > SMALL_KIND * n or unknown > SMALL_KIND * size:        # a few files can hold most of the text
        return dict(out, why="kind")
    pieces = chars = seconds = 0.0
    for k, (docs, size) in want.items():
        s = timed.get(k)
        if s is None:                                    # a handful: each as the average document of the sample
            s = {x: sum(v[x] for v in timed.values()) for x in ("files", "pieces", "chars", "read_s", "bytes")}
        times = float(size) / s["bytes"] if k in BY_SIZE and k in timed and s["bytes"] else float(docs) / s["files"]
        pieces, chars = pieces + s["pieces"] * times, chars + s["chars"] * times
        seconds += s["read_s"] * docs / s["files"]
    out["pieces"] = int(round(pieces))
    if sample.get("embeds"):
        if model is not None and sample.get("model") != model:
            return dict(out, why="other_model")
        if not sample.get("chars_per_s"):
            return dict(out, why="no_speed")
        seconds += chars / sample["chars_per_s"] + (sample.get("load_s") or 0.0)
    return dict(out, seconds=round(seconds, 1))


# What stands for {TIME} in "about {TIME} of work" and "{S} scans {TIME}".
def time_words(seconds):
    """{TIME} for a number of seconds: "a minute", "20 minutes", "an hour", "2 and a half hours", "14 hours"."""
    m = seconds / 60.0
    if m < 1.5:
        return "a minute"
    if m < 9.5:
        return "%d minutes" % round(m)
    if m < 52.5:
        return "%d minutes" % (5 * round(m / 5.0))
    halves = int(round(m / 30.0))
    if halves <= 2:
        return "an hour"
    if halves < 12 and halves % 2:
        return "%d and a half hours" % (halves // 2)
    return "%d hours" % round(m / 60.0)


def about(n):
    """{CHUNKS} after the word "about": two digits that count, "12,000"; a number under 100 as it is."""
    if n < 100:
        return "%d" % n
    ten = 10 ** (len("%d" % n) - 2)
    return "{:,}".format(int(round(n / float(ten))) * ten)

# ------------------------------------------------------------------ the sampler, as its caller sees it


def _state(env):
    from hayfind import config
    return config.state_home(env)


def _none(why):
    return {"version": VERSION, "at": int(time.time()), "why": why, "kinds": None, "embeds": None, "model": None,
            "chars_per_s": None, "pieces_per_s": None, "load_s": None}


def sample_argv(env):
    """The sampler's child: the state folder's Python (it has the model library), or None when there is none yet."""
    py = os.path.join(_state(env), "venv", "bin", "python")
    if not os.path.exists(py):
        if (os.environ if env is None else env).get("HAYFIND_FAKE_MODELS") != "1":
            return None
        py = sys.executable
    return [py, "-I", "-B", str(Path(__file__).resolve().parent / "libexec" / "hayfind-run"), "estimate", "sample"]


def _sample_profile(counts, profile, env, state):
    """The child's profile: the person's, with only the folders that are ticked and were counted, everything else in
    the list left out, no app and no other source, and the real GPU lock. plugin_paths stays: a plug-in may add to the
    deny list."""
    from hayfind import config
    data = json.loads(json.dumps(profile.data))
    listed = [{"path": f["path"], "ticked": f["ticked"] and f["state"] == COUNTED, "skip": f.get("skip") or []}
              for f in counts["folders"] if f["state"] == COUNTED or not f["ticked"]
              or _fits({"path": f["path"], "skip": []}, profile, env)]
    for f in listed:
        f["fits"] = True
    rows = _rows_for(None, listed, profile, env) + [{"path": state, "index": False}]
    data.update(contract_version=2, locations=rows, id_roots=[r["path"] for r in rows if r.get("index")], roots=[])
    data["sources"] = {"claude_transcripts": False}
    lock = config.effective(profile, os.environ if env is None else env).get("gpu.lock_dir")
    if not lock and os.path.isdir(state):
        lock = os.path.join(state, "run")
    if lock:
        data.setdefault("gpu", {})["lock_dir"] = str(lock)
    return data


def _sample_env(env, folder):
    e = dict(os.environ if env is None else env)
    fake = e.get("HAYFIND_FAKE_MODELS") == "1"
    for k in list(e):
        if k.lstrip("_").startswith("HAYFIND_") and not fake or k in ("HAYFIND_FIRST_ROOT", "HAYFIND_PROJECTS"):
            del e[k]
    e.update(HAYFIND_HOME=os.path.join(folder, "state"), HAYFIND_PROFILE=os.path.join(folder, "profile.json"),
             TMPDIR=os.path.join(folder, "tmp"), HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1",
             HF_HUB_DISABLE_TELEMETRY="1", DO_NOT_TRACK="1", ORT_DISABLE_TELEMETRY="1", TOKENIZERS_PARALLELISM="false",
             PYTHONDONTWRITEBYTECODE="1")
    return e


def _runs(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except (OSError, OverflowError):                     # another account's program; no number of a program
        return True
    return True


def sweep_leftovers():
    """Remove the folders of earlier samplers from this account's temporary folder: one whose program is gone, and any
    that is older than a sample can get, since its number may be another program's by now. How many went; it raises
    nothing."""
    gone = 0
    with contextlib.suppress(OSError):
        base = tempfile.gettempdir()
        for n in os.listdir(base):
            m = _TEMP_NAME.match(n)
            p = os.path.join(base, n)
            try:
                st = os.lstat(p) if m else None
            except OSError:
                continue
            if st is None or not stat.S_ISDIR(st.st_mode) or st.st_uid != os.getuid():
                continue
            if time.time() - st.st_mtime > 2 * SAMPLE_LIMIT_S or not _runs(int(m.group(1))):
                shutil.rmtree(p, ignore_errors=True)
                gone += not os.path.lexists(p)
    return gone


def take_sample(counts, profile=None, env=None, limit_s=SAMPLE_LIMIT_S):
    """Read up to SAMPLE files of each kind in each ticked folder that `counts` (count()'s answer) could count, and time
    the work: a dict of numbers for estimate(). {"kinds": {kind: files, pieces, chars, bytes, no_text (PDFs without
    text), failed, read_s}, "embeds" (does the profile run a model?), "model", "chars_per_s", "pieces_per_s", "load_s",
    "why", "at", "version"}. `kinds` is None when there is no sample, and `why` says so: "nothing" (no ticked folder
    was counted, or nothing in them is on this Mac), "not_ready" (setup hasn't installed what it takes), "scan" (the
    secret scan couldn't run: nothing goes on without it) or "failed". A sample whose model couldn't be timed has its
    kinds and `why` "busy" (the GPU), "no_model" or "model".

    What `counts` says is believed about the numbers only: a folder is read when `profile` has it indexed (someone who
    chose folders and hasn't saved them yet hands in a profile that holds them), and when it hasn't become a link since
    it was counted, or stopped being one. Everything the sampler makes lies in one temporary folder, which is removed
    before this returns or raises (Ctrl-C too)."""
    from hayfind import setup as S
    prof, state = _profile(profile, env), _state(env)
    folders, rules = [], _listed(prof, env)
    for f in counts["folders"]:
        if f["ticked"] and not (_indexed(f["path"], rules, env)
                                and (f["state"] != COUNTED or way(f["path"], env).link == f["link"])):
            if not _fits({"path": f["path"], "skip": []}, prof, env):
                continue                                 # no rule can name it, and nobody asked to keep it out
            f = dict(f, ticked=False)
        folders.append(f)
    counts = dict(counts, folders=folders)
    if not any(f["ticked"] and f["state"] == COUNTED and f["documents"] for f in counts["folders"]):
        return _none("nothing")
    argv = sample_argv(env)
    if argv is None:
        return _none("not_ready")
    sweep_leftovers()
    folder = None
    try:
        folder = os.path.realpath(tempfile.mkdtemp(prefix="%s%d-" % (_TEMP_PREFIX, os.getpid())))    # 0700
        for d in ("state", "tmp"):
            os.mkdir(os.path.join(folder, d), 0o700)
        fd = os.open(os.path.join(folder, "profile.json"), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(_sample_profile(counts, prof, env, state), f, ensure_ascii=False)
        out = S.run_held(argv, _sample_env(env, folder), limit_s)
    finally:
        if folder is not None:
            shutil.rmtree(folder, ignore_errors=True)
    try:
        got = json.loads(out)
        return got if got["version"] == VERSION else _none("failed")
    except (TypeError, ValueError, KeyError):
        return _none("failed")

# ------------------------------------------------------------------ the sampler's child


def _own_folder():
    """The temporary folder this child was started in, or None: nothing else is ever removed."""
    home = os.environ.get("HAYFIND_HOME") or ""
    folder = os.path.dirname(home)
    try:
        st = os.lstat(folder)
    except OSError:
        return None
    ok = (os.path.basename(folder).startswith(_TEMP_PREFIX) and os.path.basename(home) == "state"
          and os.environ.get("HAYFIND_PROFILE") == os.path.join(folder, "profile.json")
          and stat.S_ISDIR(st.st_mode) and st.st_uid == os.getuid())
    return folder if ok else None


def _end_with_the_caller(folder):
    """The caller holds the other end of stdin. When it is gone, however it ended, stop what this process started,
    remove the folder and end. run_held gave this process a group of its own; without one only the folder goes.
    Returns what this process calls when it is done: it removes the folder too, so that it goes when the caller is
    killed just then. Only one thread ends things: any other waits here to be ended with the process. It writes nothing
    into the folder any more, and doesn't end the process while the folder is being removed."""
    one, ending, leads = threading.RLock(), [], os.getpgid(0) == os.getpid()

    def end(*_a):
        one.acquire()
        if ending:                                       # the SIGTERM below, in the thread that sent it
            return
        ending.append(True)
        signal.alarm(END_LIMIT_S)                        # SIGALRM has no handler here: it ends the process
        with contextlib.suppress(OSError):               # the converters, the secret scan and this one's main thread
            (os.killpg if leads else os.kill)(os.getpid(), signal.SIGTERM)
        for _ in range(20):                              # one of them may still be writing
            shutil.rmtree(folder, ignore_errors=True)
            if not os.path.lexists(folder):
                break
            time.sleep(0.05)
        if leads:                                        # what doesn't listen to SIGTERM, and this process with it
            with contextlib.suppress(OSError):
                os.killpg(os.getpid(), signal.SIGKILL)
        os._exit(1)

    def done():
        one.acquire()
        ending.append(True)
        shutil.rmtree(folder, ignore_errors=True)

    def wait():
        with contextlib.suppress(OSError):
            while os.read(0, 1):
                pass
        end()
    signal.signal(signal.SIGTERM, end)
    threading.Thread(target=wait, daemon=True).start()
    return done


def _pick(rules, ctx, rng):
    """[(kind, name, path, stat)]: up to SAMPLE files of each kind in each ticked folder, taken at random, the kinds and
    folders in turn, so that a sample cut short still has some of each. No archives: what is in one isn't counted."""
    from hayfind import common as C, guard as G
    from hayfind.readers import files
    seen, held = set(), collections.OrderedDict()
    for row in [r for r in rules.s.rows if r.index]:
        try:
            walks = files.one_folder(rules, row.path)[0]
        except (files.NoFolder, OSError, G.Refused):
            continue
        met = collections.Counter()
        for start, begin in walks:
            for names, p, st, _target in G.walk_files(rules, start, ctx, want=files._takes, begin=begin,
                                                      package=files.closed_package):
                rel = names()[0]
                kind = files.kind_of(rel)
                if kind == ARCHIVE or p in seen or files.claimed(rel) or C.is_dataless(
                        st) or files._too_big(kind, st.st_size):
                    continue
                seen.add(p)
                met[kind] += 1
                take = held.setdefault((row.path, kind), [])
                if len(take) < SAMPLE:
                    take.append((kind, rel, p, st))
                else:
                    i = rng.randrange(met[kind])         # each file met so far is as likely as any other
                    if i < SAMPLE:
                        take[i] = (kind, rel, p, st)
    return [g[i] for i in range(SAMPLE) for g in held.values() if i < len(g)]


def _read(rules, picked, ctx, clock):
    """({kind: numbers}, [the pieces' texts, as the index would hold them]), or None when the secret scan can't run."""
    from hayfind import common as C, redact as X
    from hayfind.readers import files
    kinds, docs, end = {}, {}, clock() + READ_S
    for kind, rel, p, st in picked:
        if clock() > end:
            break
        s = kinds.setdefault(kind, dict.fromkeys(("files", "pieces", "chars", "bytes", "no_text", "failed"), 0))
        s.setdefault("read_s", 0.0)
        t0, empty = clock(), ctx.stats["pdf_no_text"]
        try:
            doc = files.read_doc(p, rel, st, ctx, None, rules)
        except Exception:                                # noqa: BLE001  (one bad document never stops the rest)
            s["failed"] += 1
        else:
            docs.setdefault(kind, []).append(doc)
            s["files"], s["bytes"] = s["files"] + 1, s["bytes"] + st.st_size
            s["no_text"] += ctx.stats["pdf_no_text"] - empty
        s["read_s"] += clock() - t0
    texts = []
    for kind, held in docs.items():
        t0 = clock()
        try:
            kept, _counters = X.redact_docs(held, C.P.staging)
        except X.SecretScanError:
            return None
        mine = [c.text for d in kept for c in d.chunks]
        kinds[kind]["read_s"] += clock() - t0
        kinds[kind]["pieces"], kinds[kind]["chars"] = len(mine), sum(len(t) for t in mine)
        texts += mine
    return kinds, texts


def _spread(n):
    """0..n-1 in an order whose every beginning is spread over the whole: 0, the middle, the quarters, ..."""
    def place(i):
        x, f = 0.0, 0.5
        while i:
            x, i, f = x + f * (i & 1), i >> 1, f / 2
        return x
    return list(dict.fromkeys(int(place(i) * n) for i in range(4 * n)))


def _time_model(texts, clock):
    """The model's pace over `texts`: {"embeds", "model", "chars_per_s", "pieces_per_s", "load_s", "why"}."""
    from hayfind import common as C, gpu, models as M
    out = {"embeds": not M.exact_only(), "model": None, "chars_per_s": None, "pieces_per_s": None, "load_s": None,
           "why": None}
    if not out["embeds"]:
        return out
    key = M.resolve_key("main")
    out["model"] = M.model_tag(key)
    if not M.fake_models() and not M.weights_present(key)[0]:
        return dict(out, why="no_model")
    if not texts:
        return dict(out, why="nothing")
    lock = gpu.GpuLock("check", [out["model"]])
    if not lock.acquire(GPU_WAIT_S):
        return dict(out, why="busy")
    emb = None
    try:
        t0 = clock()
        emb = M.load_embedder(key)
        if not M.sanity(emb)[0]:
            return dict(out, why="model")
        texts = sorted(texts, key=len)                   # as the index embeds: in a block of 1,024 (hayfind.order) nearly so
        groups = [texts[i:i + C.YIELD_EVERY] for i in range(0, len(texts), C.YIELD_EVERY)]
        order = [groups[i] for i in _spread(len(groups))]
        emb.encode_docs(order[0])                        # the first call of a loaded model is slower than any other
        out["load_s"] = round(clock() - t0, 2)
        spent, chars, pieces, end = 0.0, 0, 0, clock() + EMBED_S
        for g in order:
            t0 = clock()
            emb.encode_docs(g)
            spent += clock() - t0
            chars, pieces = chars + sum(len(t) for t in g), pieces + len(g)
            if clock() > end:
                break
        spent = max(spent, 1e-6)
        return dict(out, chars_per_s=round(chars / spent, 1), pieces_per_s=round(pieces / spent, 3))
    except Exception:                                    # noqa: BLE001  (no pace is an answer, a traceback isn't)
        return dict(out, why="model")
    finally:
        try:
            if emb is not None:
                emb.unload()
            M.mps_flush()
        finally:
            lock.release()


def sample_child(clock=time.monotonic):
    """What the child does: walk, pick, read, scan, time; its answer is one JSON object of numbers on stdout."""
    folder = _own_folder()
    if folder is None:
        sys.stderr.write("hayfind-run estimate sample: only hayfind starts this, in a folder it makes for it\n")
        return 2
    done = _end_with_the_caller(folder)
    try:
        return _sample(clock)
    finally:
        done()


def _sample(clock):
    out = os.dup(1)
    with open(os.devnull, "w") as nowhere:               # a library that prints doesn't get into the answer
        os.dup2(nowhere.fileno(), 1)
    from hayfind import common as C, statefolder
    from hayfind.readers import files
    C.downloads_off()
    statefolder.make(C.P.staging, C.HOME)
    rules = files.new_rules()
    ctx = C.ScanCtx(full=True, known={}, stats=collections.Counter(), staging=C.P.staging)
    ctx.rules = rules
    got = _none("nothing")
    picked = _pick(rules, ctx, random.Random(0))
    if picked:
        read = _read(rules, picked, ctx, clock)
        if read is None:
            got = _none("scan")
        else:
            got.update(_time_model(read[1], clock))
            got["kinds"] = {k: dict(v, read_s=round(v["read_s"], 3)) for k, v in read[0].items()}
    os.write(out, json.dumps(got).encode("ascii"))
    return 0

# ------------------------------------------------------------------ what is kept in the state folder


def _run_file(name, env):
    return os.path.join(_state(env), "run", name)


def _write(name, data, env):
    """0600, replaced as a whole. Makes run/ when it isn't there, never the state folder."""
    from hayfind import gpu, statefolder
    state = _state(env)
    statefolder.make(os.path.join(state, "run"), state)
    gpu._write_json(_run_file(name, env), data)


def _read_json(name, env):
    try:
        with open(_run_file(name, env), encoding="utf-8") as f:
            d = json.load(f)
    except (OSError, ValueError):
        return None
    return d if isinstance(d, dict) and d.get("version") == VERSION else None


def keep_pace(sample, env=None):
    """Keep a sample taken from Terminal (its numbers), for an estimate beside the counts of the job, which reads no
    file and so measures nothing. A sample without kinds isn't kept."""
    if sample.get("kinds"):
        _write(PACE_FILE, sample, env)


def read_pace(env=None):
    """The sample kept last, or None: also for one estimate() couldn't work with."""
    def number(x):
        return isinstance(x, (int, float)) and not isinstance(x, bool) and 0 <= x < float("inf")
    d = _read_json(PACE_FILE, env)
    kinds = d.get("kinds") if d else None
    if not isinstance(kinds, dict) or not all(isinstance(v, dict) and all(
            number(v.get(k)) for k in ("files", "pieces", "chars", "bytes", "read_s")) for v in kinds.values()):
        return None
    return d if all(d.get(k) is None or number(d[k]) for k in ("chars_per_s", "load_s")) else None


def read_counts(env=None):
    """What the job wrote last: count_for_job()'s answer, or None when it hasn't run."""
    d = _read_json(COUNTS_FILE, env)
    folders = d.get("folders") if d else None
    return d if isinstance(folders, list) and all(
        isinstance(f, dict) and isinstance(f.get("path"), str) and f.get("state") in STATES for f in folders) else None


def archives(folder):
    """How many archives a counted folder holds that can be read now."""
    return ((folder.get("kinds") or {}).get(ARCHIVE) or [0])[0]


def folder_in(counts, path, env=None):
    """The entry of the folder `path` in read_counts()' answer (None: no answer yet), or one that says NOT_YET."""
    from hayfind import config, locations

    def at(p):
        return locations._norm(config.expand(p, env))
    for f in (counts or {}).get("folders") or ():
        if at(f["path"]) == at(path):
            return f
    return _no_numbers({"path": path, "ticked": False, "skip": []}, NOT_YET)

# ------------------------------------------------------------------ the one-shot job


def _closed(env):
    """The places of _ASKS, and where one leads that is itself a link."""
    from hayfind import config, locations
    out = [locations._norm(config.expand(p, env)) for p in _ASKS]
    for p in list(out):
        with contextlib.suppress(OSError):
            for _hop in range(8):
                if not os.path.islink(p):
                    break
                p = os.path.normpath(os.path.join(os.path.dirname(p), os.readlink(p)))
                out.append(locations._nfc(p))
    return out


def _without_closed(profile, env, closed):
    """The profile without the left-out places that lie in one of `closed`: the rules look at each place they are given,
    and no folder that is counted then holds one of these."""
    from hayfind import config
    data = json.loads(json.dumps(profile.data))
    if data.get("locations"):
        data["locations"] = [r for r in data["locations"] if r.get("index") is True
                             or not way(r["path"], env, closed).inside]
    out = data.get("exclude") or {}
    if out.get("paths"):
        out["paths"] = [p for p in out["paths"] if not way(p, env, closed).inside]
    return config.Profile(data, env=env)


@contextlib.contextmanager
def _closed_to_links(closed):
    """While it lasts the guard refuses the places of `closed` as it does the deny list's, so that a link to a file in
    one is left out before anything there is opened or listed. It changes the guard for the whole process, so only the
    job's own step may do it: RuntimeError anywhere else."""
    from hayfind import guard
    if not _IN_JOB:
        raise RuntimeError("only the counting job's own process counts for an app")
    was = guard.CRED_PATHS
    guard.CRED_PATHS = list(was) + closed
    guard._KEPT.clear()
    try:
        yield
    finally:
        guard.CRED_PATHS = was
        guard._KEPT.clear()


def count_for_job(started_by=APP, profile=None, env=None):
    """The job's count: count()'s answer with "started_by", for the folders indexed now and, unticked, those of NAMED.
    Started by an app, no folder is looked at that lies in a place macOS asks about, or holds one, whatever hayfind may
    read: those say NOT_ALLOWED with `only_person` True, and for one with `indexed` True the index has a number of its
    own. Only a person's own start (PERSON) may lead to macOS asking, and only about folders the person has indexed: one
    of NAMED that isn't is looked at when the count before this one had looked into it, and says the same as for an app
    otherwise. For an app it runs in the job's process alone."""
    from hayfind import config, locations
    prof = _profile(profile, env)
    folders = _list(indexed_folders(prof))
    have = {locations._norm(config.expand(f["path"], env)) for f in folders}
    folders += [{"path": p, "ticked": False, "skip": []} for p in NAMED if locations._norm(config.expand(p, env))
                not in have]
    shut, mine, shield, rules = [], prof, contextlib.nullcontext(), None
    if started_by == PERSON:                             # without the disk: a look at a folder is what macOS asks about
        before, rules = read_counts(env), _listed(prof, env, disk=False)
        for i, f in enumerate(folders):
            was = folder_in(before, f["path"], env)
            if not f["ticked"] and not _indexed(f["path"], rules, env) and (
                    was["state"] not in (COUNTED, NOT_ALLOWED) or was.get("only_person")):
                shut.append(i)
    else:
        closed = _closed(env)
        for i, f in enumerate(folders):
            w = way(f["path"], env, closed)
            if w.inside or w.holds:
                shut.append(i)
        mine, shield = _without_closed(prof, env, closed), _closed_to_links(closed)
    with shield:
        got = count([f for i, f in enumerate(folders) if i not in shut], mine, env)
    if shut and rules is None:
        rules = _listed(prof, env, disk=False)
    for i in shut:                                       # each back in its place
        got["folders"].insert(i, dict(_no_numbers(folders[i], NOT_ALLOWED), only_person=True,
                                      indexed=_indexed(folders[i]["path"], rules, env)))
    got["total"]["not_counted"] += sum(1 for i in shut if folders[i]["ticked"])
    return dict(got, started_by=PERSON if started_by == PERSON else APP)


def run_job(started_by, env=None):
    """The job's step: count and write, in JOB_LIMIT_S at most: then the process ends, and count_job.sh takes the job
    away. The state folder has to be there."""
    if not os.path.isdir(_state(env)):
        return 0
    signal.alarm(JOB_LIMIT_S)
    try:
        sweep_leftovers()
        _write(COUNTS_FILE, count_for_job(started_by, env=env), env)
    finally:
        signal.alarm(0)
    return 0


def render_job(started_by, state, env=None, prefix=None):
    """(label, the job's plist as bytes), made from launchd/count.plist.in as setup makes the other jobs'."""
    import plistlib
    from hayfind import config, labels, setup as S
    with open(str(S.TEMPLATES / "count.plist.in"), "rb") as f:
        tpl = plistlib.load(f)
    logs = config.log_dir(env)
    v = S.job_values("index", state, env, prefix)
    v.update(LABEL=labels.label("count", prefix), BY=PERSON if started_by == PERSON else APP,
             SCRIPT=os.path.join(os.path.dirname(v["SCRIPT"]), "count_job.sh"),
             LOG_OUT=os.path.join(logs, "count.out.log"), LOG_ERR=os.path.join(logs, "count.err.log"))
    d = S._fill(tpl, v)
    d["EnvironmentVariables"].update(S.non_default_env(S.jobs_env(env, prefix)))
    return d["Label"], plistlib.dumps(d)


def started_at(env=None):
    """When the job was started last (seconds since 1970), or None."""
    try:
        fd = os.open(_run_file(STAMP_FILE, env), os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, encoding="ascii") as f:
            return float(f.read(64))
    except (OSError, ValueError):
        return None


def start_count(started_by=APP, env=None, now=None, again=True, before=None):
    """Start the one-shot job. "started", or why not: "not_set_up" (the index job isn't installed: then the numbers come
    from Terminal), "recent" (an app asked, and a count was started less than an hour ago), "running", or "failed": also
    when something in run/ isn't the plain file or folder it should be, the job's script isn't there, or a path can't
    stand in a plist. Say PERSON only when a person asked for the count in this moment. With `again` False it's
    "unfinished", and nothing starts, when a count started less than an hour ago has left no numbers and runs no more.
    `before`() is called right before a start, so before macOS can ask anything."""
    from hayfind import config, labels, setup as S
    now, state = time.time() if now is None else now, _state(env)
    prefix = config.effective(_profile(None, env), os.environ if env is None else env)["launchd.label_prefix"]
    if not os.path.isdir(state) or not os.path.isfile(
            os.path.join(S.agents_dir(env), labels.label("index", prefix) + ".plist")):
        return "not_set_up"
    try:
        return _start(started_by, state, prefix, now, env, again, before)
    except (OSError, ValueError):
        return "failed"


def _finished(started, env):
    """Has the count that was started at `started` written its numbers?"""
    at = (read_counts(env) or {}).get("at")
    return type(at) is int and at >= int(started)


def _start(started_by, state, prefix, now, env, again, before):
    import plistlib
    from hayfind import config, setup as S, statefolder
    statefolder.make(os.path.join(state, "run"), state)
    fd = os.open(_run_file(STAMP_FILE, env), os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)                   # two askers at once start one job
        try:
            last = float(os.read(fd, 64) or b"nan")
        except ValueError:
            last = float("nan")
        if started_by != PERSON and last > now - APP_EVERY_S:
            if last - now >= APP_EVERY_S:                # the clock was set back: an hour from now, not at once
                os.ftruncate(fd, 0)
                os.pwrite(fd, b"%d" % now, 0)
            return "recent"
        launchctl = S.resolve_tool("launchctl", env)
        label, data = render_job(started_by, state, env, prefix)
        if not os.path.isfile(plistlib.loads(data)["ProgramArguments"][1]):
            return "failed"                              # nothing would take the plist away
        listed, _said, pid = S.job_listing(launchctl, label)
        if listed and pid:
            return "running"
        if not again and abs(now - last) < APP_EVERY_S and not _finished(last, env):
            return "unfinished"
        if before is not None:
            before()
        os.ftruncate(fd, 0)
        os.pwrite(fd, b"%d" % now, 0)                    # before the start: one that fails isn't tried all the time
        end = time.monotonic() + S.RELOAD_BUDGET_S
        if listed:                                       # one that ended without taking itself away
            S._run([launchctl, "bootout", "gui/%d/%s" % (os.getuid(), label)], timeout=60)
            if S.wait_unlisted(launchctl, label, end) is not None:
                return "failed"
        os.makedirs(config.log_dir(env), exist_ok=True)
        dest = os.path.join(S.agents_dir(env), label + ".plist")
        started = False
        try:
            S._write_file(dest, data, 0o644)
            started = S.bootstrap_job(launchctl, label, dest, end)[0] == 0
        finally:
            if not started:
                with contextlib.suppress(OSError):
                    os.unlink(dest)                      # or it would run at the next login
        return "started" if started else "failed"
    finally:
        os.close(fd)

# ------------------------------------------------------------------ estimate and real time, side by side


def real_work(env=None):
    """What the index of this Mac took, from its own records: {"documents", "pieces", "read_s", "embed_s", "chunks_timed"}
    for the files, None where nothing is recorded. Reading: the collect runs' time by documents changed; embedding: the
    model's recorded runs by pieces."""
    import sqlite3
    from hayfind import common as C, members, models as M
    out = {"documents": None, "pieces": None, "read_s": None, "embed_s": None, "chunks_timed": 0}
    try:
        db = sqlite3.connect("file:%s?mode=ro" % C.urllib.parse.quote(str(C.P.index_db)), uri=True)
    except sqlite3.Error:
        return out
    with contextlib.closing(db):
        try:
            every, out["documents"] = db.execute("SELECT count(*), count(DISTINCT %s) FROM documents WHERE source='file'"
                                                 % members.ONE_FILE).fetchone()
            out["pieces"] = db.execute("SELECT count(*) FROM chunks WHERE doc_id IN "
                                       "(SELECT doc_id FROM documents WHERE source='file')").fetchone()[0]
            secs, docs = 0.0, 0
            for a, b, stats in db.execute("SELECT started, ended, stats FROM runs WHERE kind LIKE 'collect%' AND ok=1"):
                n = json.loads(stats or "{}").get("docs_changed") or 0
                if n and b:
                    secs, docs = secs + (C.parse_ts(b) - C.parse_ts(a)).total_seconds(), docs + n
            out["read_s"] = round(secs / docs * every, 1) if docs else None
        except (sqlite3.Error, ValueError, TypeError):
            pass
    if M.exact_only():
        return dict(out, embed_s=0.0)
    spent, load = 0.0, 0.0
    for p in M.vec_folder(M.resolve_key("main")).glob("perf-*.json"):
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
            if d.get("chunks") and d.get("embed_s"):
                out["chunks_timed"] += d["chunks"]
                spent, load = spent + d["embed_s"], max(load, d.get("load_s") or 0.0)
        except (OSError, ValueError, TypeError):
            continue
    if out["chunks_timed"] and out["pieces"] is not None:
        out["embed_s"] = round(spent / out["chunks_timed"] * out["pieces"] + load, 1)
    return out


def compare(env=None):
    """{"counts", "sample", "estimate", "real", "real_s", "off_percent"} for the folders indexed now."""
    counts = count(indexed_folders(_profile(None, env)), env=env)
    sample = take_sample(counts, env=env)
    guess, real = estimate(counts, sample), real_work(env)
    whole = None if real["read_s"] is None or real["embed_s"] is None else round(real["read_s"] + real["embed_s"], 1)
    off = round(100.0 * (guess["seconds"] - whole) / whole, 1) if whole and guess["seconds"] is not None else None
    return {"counts": counts, "sample": sample, "estimate": guess, "real": real, "real_s": whole, "off_percent": off}


def _print_compare(d):
    def show(name, a, b):
        print("%-28s %14s %14s" % (name, "-" if a is None else a, "-" if b is None else b))
    show("", "estimate", "real")
    show("documents", d["estimate"]["documents"], d["real"]["documents"])
    show("pieces of text", d["estimate"]["pieces"], d["real"]["pieces"])
    show("seconds of work", d["estimate"]["seconds"], d["real_s"])
    s = d["sample"]
    print("sample: %s characters a second, model load %s s%s" % (s["chars_per_s"], s["load_s"],
                                                                 ", no time: %s" % s["why"] if s["why"] else ""))
    print("off by: %s" % ("not known" if d["off_percent"] is None else "%+.1f %%" % d["off_percent"]))


def main(argv=None):
    global _IN_JOB
    ap = argparse.ArgumentParser(prog="hayfind-run estimate")
    sub = ap.add_subparsers(dest="cmd")
    p = sub.add_parser("job")
    p.add_argument("--by", default=APP)
    sub.add_parser("sample")
    p = sub.add_parser("compare")
    p.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    if a.cmd == "job":
        _IN_JOB = True
        try:
            return run_job(a.by)
        except Exception as e:                           # noqa: BLE001  (its log gets no traceback: that names folders)
            sys.stderr.write("the count failed: %s\n" % type(e).__name__)
            return 1
    if a.cmd == "sample":
        return sample_child()
    if a.cmd == "compare":
        d = compare()
        if a.json:
            print(json.dumps(d, ensure_ascii=False, indent=1, sort_keys=True))
        else:
            _print_compare(d)
        return 0
    ap.print_usage(sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
