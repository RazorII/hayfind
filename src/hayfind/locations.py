"""locations.py: the one place that answers questions about the profile's folders (docs/contracts.md 4.1 and 4.5).

Every caller asks here, for both kinds of profile: one with `locations` (a list of rows, the closest one decides) and
an older one with `roots` and `exclude.paths`, whose answers are 0.1.6's. Nothing here writes, opens a file to read it
or reaches the network, and a folder is listed only for the guard's own name rules and for the name of a file that has
several (hard links).

    s = settings(profile.get, env)         the folder keys of a profile, checked (LocationsError: they can't be used)
    r = Rules(s)                           one picture of the disk: make a new one for each run or request
    r.read(path)                           is this file (or folder) read, and if not, by which rule and row? -> Answer
    r.left_out(path)                       is it left out for conversations, Notes, Reminders, plug-ins? -> Answer
    r.id(path), r.ids(path)                the documents.path a file has; every one (an older profile can give two)
    r.names_below(folder), r.where(name)   for --in and tags: the names under a folder; for removal: a name's place
    r.patterns_at(path)                    the skip patterns that count there, each with its row
    r.starts()                             where a walk starts
    r.problems()                           rows that are refused, or whose place isn't there
    moved(s, keep)                         an older profile's folders as rows
    old_keys(s)                            today's list in 0.1.6's keys, for going back, and what is set only for it
    difference(old, new, items)            which documents come, go or get another name between two sets of rules
    store_places()                         where Notes and Reminders lie, to ask left_out() and difference() about
    fingerprint(s)                         one hash of the rules in force

The disk is asked only for what a rule needs: where a path leads (guard's own resolve, which never touches a refused
place), how the disk spells it, its device and inode, and whether a marker file lies in a folder. Rules(s, disk=False)
asks it for nothing about the path in question: rows and names decide, a link isn't noticed and a marker isn't seen.
So a place left out by a marker, or by a row that reaches it through a link, gets a yes there: that yes is never a
reason to read, show or keep something.

A folder that is missing, not downloaded or can't be listed is no answer of these rules: they judge its path, and the
walk keeps its documents. When the disk refuses to say what is at a path (a permission, a read error, a volume that is
away), and the rules can't say no without it, the answer is a third one, CANT_TELL: such a place isn't read or shown
now, and what is stored of it stays. Its `yes` and `gone` raise CantTell, so ask `known` first:

    a = r.read(path)
    if not a.known: keep what there is
    elif a.yes: ...

An Answer raises where it's used as a truth value or compared. Two mistakes no code can catch: `a is not None` is true
for every Answer, and `a.target`, `a.other` and `a.row` are None in most answers, so test those with `is not None`.

Standard library only (Python 3.9, the system Python). hayfind.guard loads the profile on import, so it is imported
when Rules is made, never by settings() or fingerprint(), which config.py can use while it checks a profile.
"""
from __future__ import annotations

import collections
import errno
import fcntl
import fnmatch
import functools
import hashlib
import json
import os
import re
import stat
import unicodedata

from hayfind import denylist
from hayfind import members

PATTERNS_KEY = "exclude.patterns"          # name patterns that count in every folder
NAMING_KEY = "id_roots"                    # the folders document ids are made from
ROW_KEYS = ("path", "index", "skip")

# Left-out rows of the lowest rank, for files only and only beside `locations`: any row at or below one wins.
DEFAULT_PLACES = ("~/Library", "/Applications", "~/Applications")
DEFAULT_FOLDER_NAMES = ("*.app", "*.photoslibrary", "*.musiclibrary")

# Answer.rule: what decided. From DEFAULT_SKIP to PATTERN, `folder` is the place whose name or path decided and
# `other` the indexed row above it.
INDEXED = "indexed"                        # read: `row` is the closest row, `other` a farther one that says otherwise
DENIED = "denied"                          # the deny list, by `reason`
OWN_FOLDER = "own_folder"                  # hayfind's own state folder
MARKER = "marker"                          # `folder` holds the marker file
NO_ROW = "no_row"                          # no row at or above it (an older profile: no root)
LEFT_OUT = "left_out"                      # `row` leaves it out
DEFAULT_SKIP = "default_skip"              # `folder` is left out unless a row brings it back
HIDDEN = "hidden"                          # `folder` is a name with a leading dot
TOOL_FOLDER = "tool_folder"                # `folder` is one the files reader never enters (.git, node_modules)
DIR_NAME = "dir_name"                      # `folder` is named in exclude.dir_names
ARCHIVES_OFF = "archives_off"              # the person doesn't want hayfind to look into archives (left_inside)
PATTERN = "pattern"                        # `folder` fits `pattern`, from `row` (None: from every folder's list)
LINK_FOLDER = "link_folder"                # a link to a folder, never followed
LINK_OUTSIDE = "link_outside"              # its target isn't under the link's own outermost indexed row
LINK_TARGET = "link_target"                # its target isn't read: `target` says why
LINK_GONE = "link_gone"                    # nothing is where it leads
CANT_TELL = "cant_tell"                    # the disk doesn't say now, by `reason`: neither yes nor no
NOT_LOOKED = "no run has looked yet at a folder that is left out"          # a reason of CANT_TELL, without the disk
NOT_LEFT_OUT = "not_left_out"              # left_out()'s other answer
FILE_ROW = "file_row"                      # problems(): an indexed row names a file
HARD_LINK = "hard_link"                    # problems(): a left-out row names a file that has other names as well
MISSING = "missing"                        # problems(): nothing is at the row's place

_O_EVTONLY, _O_SYMLINK = 0x8000, 0x200000  # <fcntl.h>: open for its events only; the link itself
_GONE = (errno.ENOENT, errno.ENOTDIR, errno.ENAMETOOLONG)       # nothing is there; any other error says nothing
_CASE_SENSITIVE = 11                       # <unistd.h>: _PC_CASE_SENSITIVE

# The guard's sentence (guard._system_spelling) for a path in one of macOS's own spellings, denylist.SYSTEM_PREFIXES.
_SYSTEM = "it begins with %s, a prefix of macOS's own; write the folder's usual path"

FILE = "file"                              # difference(): the kind of a document that read() decides about
# The switches of `sources` (4.1) that old_keys() sets: the contract key, and the reader's other keys, its documents'
# kind first.
APPS = {"apple_notes": ("note", "notes"), "apple_reminders": ("reminder", "reminders"),
        "claude_transcripts": ("convo", "conversation", "conversations", "chat", "chats")}

# What the person reads when the folder keys can't be used, each after _SAID.
_SAID = "hayfind can't use your profile: "
_TEXTS = {
    "list": "`locations` must be a list, in square brackets, with one entry for each folder",
    "entry": 'entry %d in `locations` must look like {"path": "~/Documents", "index": true}',
    "no path": "entry %d in `locations` doesn't say which folder it's for; it needs a `path`",
    "relative": "the row for %s in `locations` needs a path that starts with / or ~/",
    "system": "`locations` has %s, and " + _SYSTEM,
    "key": "the entry for %s in `locations` has a setting hayfind doesn't know, `%s`; it can have `path`, `index` and "
           "`skip`",
    "index": "`index` of the row for %s in `locations` must be true or false, without quotation marks",
    "patterns": '%s must be a list, such as ["*.log"]',
    "pattern": "%s has %r. It takes names only, such as *.log, never a path",
    "backwards": "%s has %r. The range %r in it runs backwards, so it fits nothing. If the name has a [ in it, write "
                 "[[] for that",
    "version": "it has `locations`, but its `contract_version` is 1. Take `locations` out again, then add the folders "
               "with `hayfind locations add`.",
    "missing": "the list of your folders, `locations`, is missing. `hayfind config undo` brings back your settings "
               "from before the last change.",
    "no naming": "it has `locations`, but not `id_roots`, a list hayfind writes itself. `hayfind config undo` brings "
                 "back your settings from before the last change.",
    "naming": "`id_roots` must be a list of folders. hayfind writes it itself: `hayfind config undo` brings back your "
              "settings from before the last change.",
}


class LocationsError(ValueError):
    """The profile's folder keys can't be used. str(e) is the message; `code` is missing (no `locations` where there
    must be one), version, row, key, value, path or naming; `key` the profile's dotted key, `path` the row's path as
    written and `name` the key inside the row."""

    def __init__(self, code, text, said=(), key=None, path=None, name=None):
        ValueError.__init__(self, _SAID + (_TEXTS[text] % said if said else _TEXTS[text]))
        self.code, self.key, self.path, self.name = code, key, path, name


# One row. `path` is absolute and normalised, `written` as the profile has it; `index` True, False or None (as the
# row above says); `source` the key it came from: locations, roots, exclude.paths or default.
Row = collections.namedtuple("Row", "path index skip written source")

# `rows` is None for an older profile, which has `roots` and `exclude` instead. Beside rows, `roots` holds what still
# stands in that key and isn't read, and an entry of exclude.paths is a left-out row. `apps` are the keys of APPS that
# are on, and `archives` whether hayfind looks into archives.
Settings = collections.namedtuple("Settings", "rows roots exclude patterns id_roots marker dir_names own apps archives",
                                  defaults=(True,))

Problem = collections.namedtuple("Problem", "row rule folder reason")
Start = collections.namedtuple("Start", "row path real missing reason")
Moved = collections.namedtuple("Moved", "settings inside dropped")
OldKeys = collections.namedtuple("OldKeys", "keys only_old")


class CantTell(Exception):
    """`yes` or `gone` was asked of an Answer that has neither, because the disk doesn't say now (CANT_TELL)."""


class Answer(object):
    """The answer to read() or left_out(). `yes` answers the question asked, and `gone` says whether a link leads to
    nothing. When `known` is False there is neither, and asking for one raises CantTell: keep what is stored, read and
    show nothing. An Answer has no truth value of its own and can't be compared with == or !=, so that a forgotten
    `.yes` fails instead of reading what is left out; `is not None` can't be caught, and is true for every Answer.
    `rule` says what decided; the rest is set where that rule has it: `row` and `other` (a Row), `folder` (the place on
    the disk), `pattern`, `reason` (the guard's words, or the disk's) and `target` (the Answer for a link's target)."""
    __slots__ = ("_yes", "rule", "row", "other", "folder", "pattern", "reason", "target")

    def __init__(self, yes, rule, row=None, other=None, folder=None, pattern=None, reason=None, target=None):
        self._yes, self.rule, self.row, self.other = None if rule == CANT_TELL else bool(yes), rule, row, other
        self.folder, self.pattern, self.reason, self.target = folder, pattern, reason, target

    @property
    def known(self):
        return self._yes is not None

    @property
    def yes(self):
        if self._yes is None:
            raise CantTell("can't tell now: %s" % self.reason)
        return self._yes

    @property
    def gone(self):
        return self.rule == LINK_GONE if self.known else self.yes

    def __bool__(self):
        raise TypeError("an Answer has no truth value: use .yes")

    def __eq__(self, other):
        raise TypeError("an Answer can't be compared: use .known, .yes or .rule")

    __ne__ = __eq__
    __hash__ = None

    def __repr__(self):
        said = ["%s=%r" % (k, getattr(self, k)) for k in self.__slots__[2:] if getattr(self, k) is not None]
        return "Answer(%s)" % ", ".join([str(self._yes), self.rule] + said)


class Change(collections.namedtuple("Change", "kind path before after old_names new_names")):
    """One document that two sets of rules treat differently. `kind` is FILE, or what the caller asked with
    (conversation, note, a plug-in's name). For a FILE `before` and `after` are read()'s Answers, and `old_names` and
    `new_names` what the document is called; for any other kind they are left_out()'s, whose yes means the opposite. So
    ask `leaves` and `comes`, which mean the same for every kind; both are False for a document that only gets another
    name. A document that is certainly out afterwards leaves, also when the disk doesn't say whether it was in before;
    every other Change that isn't `known` neither leaves nor comes: keep what is stored."""
    __slots__ = ()

    @property
    def known(self):
        return self.before.known and self.after.known

    @property
    def leaves(self):
        return self.after.known and not self._in(self.after) and (not self.before.known or self._in(self.before))

    @property
    def comes(self):
        return self.known and self._in(self.after) and not self._in(self.before)

    def _in(self, a):
        return a.yes if self.kind == FILE else not a.yes


# ------------------------------------------------------------------ the profile's keys, no disk

def _nfc(s):
    return unicodedata.normalize("NFC", s)


def _norm(p):
    p = _nfc(str(p))
    if denylist.is_normal(p):
        return p
    p = os.path.normpath(os.path.abspath(p))
    return "/" + p.lstrip("/") if p.startswith("//") else p


def _system_spelling(p):
    """Why the normalised path `p` can't be judged as it is spelled (denylist.system_prefix), else None."""
    x = denylist.system_prefix(p)
    return _SYSTEM % x if x else None


def _usual(p):
    """The usual path of `p`, spelled with one of macOS's own prefixes; `p` when the disk doesn't say. Nothing is read:
    the system is asked for the path of an inode."""
    parts = p.split("/")
    if parts[1] == ".nofollow":
        return _norm("/" + "/".join(parts[2:]))
    if parts[1] == ".resolve":
        return _norm("/" + "/".join(parts[3:]))
    try:
        fd = os.open("/".join(parts[:4]), _O_EVTONLY | _O_SYMLINK | os.O_NONBLOCK | os.O_CLOEXEC)
        try:
            top = os.fsdecode(fcntl.fcntl(fd, fcntl.F_GETPATH, b"\0" * 1024).split(b"\0", 1)[0])
        finally:
            os.close(fd)
    except OSError:
        return p
    return _norm(os.path.join(top, *parts[4:]))


def _under(p, base):
    return p == base or p.startswith(base.rstrip("/") + "/")


def _ups(p):
    """`p` and every folder above it, "/" last."""
    while True:
        yield p
        i = p.rfind("/")                                 # as os.path.dirname, which looks for a doubled "/" as well
        up = p[:i] if i > 0 and p[i - 1] != "/" else os.path.dirname(p)
        if up == p:
            return
        p = up


def _moved(p, top, to):
    """The path `p`, which is `top` or lies below it, with the folder `to` in place of `top`."""
    return "/".join(x for x in (to.rstrip("/"), p[len(top):].strip("/")) if x) or "/"


def _paths(values, expand):
    out = []
    for v in values or ():
        p = _norm(expand(v))
        if p not in out:
            out.append(p)
    return tuple(out)


def _backwards(pattern):
    """The first range of a skip pattern that runs backwards, as written ("4-1" of "[2024-11]*"), or None. Python 3.9
    can't compile such a pattern, and a later Python drops the range without a word. The brackets are read as
    fnmatch.translate() of both reads them, and in the folded pattern, the one that is compared: "[Z-a]" is "[z-a]"
    there. A "[" that nothing closes stands for itself."""
    p = denylist.folded(pattern)
    i = p.find("[") + 1
    while i:
        k = i + p.startswith("!", i)
        end = p.find("]", k + 1)                         # a "]" that comes first is one of the characters
        while k + 2 < end:                               # a "-" that comes first or last is one, too
            if p[k + 1] != "-":
                k += 1
            elif p[k] <= p[k + 2]:
                k += 3
            else:                                        # the fold makes no "-" and takes none away
                at = [j for j, c in enumerate(pattern) if c == "-"][p.count("-", 0, k + 1)]
                return pattern[at - 1:at + 2]
        i = p.find("[", max(i, end + 1)) + 1
    return None


def _patterns(value, key, path=None):
    where = "`%s`" % key if path is None else "`skip` of the row for %s in `locations`" % path
    if not isinstance(value, (list, tuple)):
        raise LocationsError("value", "patterns", where, key=key, path=path, name="skip")
    for x in value:
        if not isinstance(x, str) or not x or "/" in x or "\x00" in x:
            raise LocationsError("value", "pattern", (where, x), key=key, path=path, name="skip")
        wrong = _backwards(_nfc(x))
        if wrong is not None:
            raise LocationsError("value", "backwards", (where, x, wrong), key=key, path=path, name="skip")
    return tuple(_nfc(x) for x in value)


def parse_rows(value, expand):
    """The profile's `locations` as Rows, in its order. An unknown key in a row, or an `index` that isn't true or
    false, is an error: left unread, a misspelt "index": false would index what was to be left out. So is a path in one
    of macOS's own spellings, for either kind of row: a left-out one would work only while its folder is there."""
    if not isinstance(value, (list, tuple)):
        raise LocationsError("value", "list", key="locations")
    out = []
    for i, row in enumerate(value):
        if not isinstance(row, dict):
            raise LocationsError("row", "entry", i + 1, key="locations")
        path = row.get("path")
        if not isinstance(path, str) or not path.strip() or "\x00" in path:
            raise LocationsError("path", "no path", i + 1, key="locations")
        full = expand(path)
        if not full.startswith("/"):
            raise LocationsError("path", "relative", path, key="locations", path=path)
        prefix = denylist.system_prefix(_norm(full))
        if prefix:
            raise LocationsError("path", "system", (path, prefix), key="locations", path=path)
        for k in row:
            if k not in ROW_KEYS:
                raise LocationsError("key", "key", (path, k), key="locations", path=path, name=k)
        index = row.get("index")
        if "index" in row and not isinstance(index, bool):
            raise LocationsError("value", "index", path, key="locations", path=path, name="index")
        out.append(Row(_norm(full), index, _patterns(row.get("skip", ()), "locations", path), path, "locations"))
    return tuple(out)


ARCHIVES_KEY = "archives"


def archives_on(get):
    """Whether hayfind looks into archives by the profile, which `get` reads as settings() does: unless it says
    something else than true. Then it holds nothing of them, and an archive is known by its name as any file of a kind
    it doesn't read. It is one of the rules: what goes is counted, needs a yes and is held as for a left-out folder."""
    said = get(ARCHIVES_KEY)
    return said is None or said is True


def settings(get, env=None, first_root=None):
    """The folder keys of a profile, checked. `get(dotted key)` gives a value as the profile has it, None for one that
    isn't there (config.Profile.get). `first_root` takes the first root's place in an older profile
    (HAYFIND_FIRST_ROOT). Reads no disk."""
    from hayfind import config

    def expand(p):
        return config.expand(p, env)
    own = _paths([config.state_home(env)], expand)
    marker = get("exclude.marker_file") or None
    dir_names = tuple(sorted(_nfc(n) for n in get("exclude.dir_names") or ()))
    roots, exclude = [str(r) for r in get("roots") or ()], _paths(get("exclude.paths"), expand)
    if first_root is not None:
        roots[:1] = [str(first_root)]
    roots = _paths(roots, expand)
    rows, naming, version = get("locations"), get(NAMING_KEY), get("contract_version")
    on = {k: get("sources." + k) for k in APPS}          # conversations are on unless a switch says no
    apps = tuple(k for k, names in APPS.items() if (on[k] is not False if k == "claude_transcripts" else on[k] is True)
                 and not any(get("sources." + n) is False for n in names))
    if rows is None and (naming is not None or version not in (None, 1)):
        raise LocationsError("missing", "missing", key="locations")
    archives = archives_on(get)
    if rows is None:
        return Settings(None, roots, exclude, (), roots, marker, dir_names, own, apps, archives)
    if version == 1:
        raise LocationsError("version", "version", key="contract_version")
    rows = parse_rows(rows, expand)
    if naming is not None and not (isinstance(naming, (list, tuple)) and all(
            isinstance(p, str) and expand(p).startswith("/") for p in naming)):
        raise LocationsError("naming", "naming", key=NAMING_KEY)
    if not naming and any(r.index for r in rows):
        raise LocationsError("naming", "no naming", key=NAMING_KEY)
    rows += tuple(Row(e, False, (), e, "exclude.paths") for e in exclude)
    return Settings(rows, roots, (), _patterns(get(PATTERNS_KEY) or (), PATTERNS_KEY), _paths(naming, expand), marker,
                    dir_names, own, apps, archives)


def is_archive(path):
    """By its name, whether archives can be read now or not."""
    from hayfind.readers import kinds
    k = kinds.KINDS.get(kinds.ending(path))
    return k is not None and k.kind == kinds.ARCHIVE


def fingerprint(s):
    """One SHA-256 of the rules in force: equal for two profiles that read and leave out the same by their rules,
    whatever the order of their rows. The naming list isn't in it, since it changes no answer about what is read. A
    release that changes the default skips changes it."""
    if s.rows is None:
        said = {"roots": list(s.roots), "exclude": sorted(s.exclude)}
    else:
        said = {"rows": sorted([r.path, str(r.index), sorted(set(r.skip))] for r in s.rows),
                "patterns": sorted(set(s.patterns)), "default": [list(DEFAULT_PLACES), list(DEFAULT_FOLDER_NAMES)]}
    said.update(marker=s.marker, dir_names=sorted(set(s.dir_names)))
    if not s.archives:                                   # only then: a yes from before there was a choice still holds
        said["archives"] = False
    return hashlib.sha256(json.dumps(said, sort_keys=True, ensure_ascii=False,
                                     separators=(",", ":")).encode("utf-8", "surrogatepass")).hexdigest()


# ------------------------------------------------------------------ places

class Place(object):
    """One place: `path` as asked (normalised), `real` with its links followed, `raw` as the disk stores it and
    `stored` the same in NFC; `key` its device and inode (None: nothing there); `kind` dir, file, link, other or None;
    `refused` the guard's reason when it won't look there; `error` the disk's errno when it doesn't say what is there
    (then `kind` and `key` are None too, though something may well be there); `kept` what its folder gives it, once
    read() has found it a plain file (Rules._plain)."""
    __slots__ = ("path", "real", "raw", "stored", "key", "kind", "refused", "error", "kept")

    def __init__(self, path, real, raw, st, refused=None, error=None):
        self.path, self.real, self.raw, self.stored = path, real, raw, _nfc(raw)
        self.key = (st.st_dev, st.st_ino) if st is not None else None
        self.kind = _kind(st)
        self.refused, self.error, self.kept = refused, error, None


def _kind(st):
    if st is None:
        return None
    if stat.S_ISLNK(st.st_mode):
        return "link"
    if stat.S_ISDIR(st.st_mode):
        return "dir"
    return "file" if stat.S_ISREG(st.st_mode) else "other"


def _key_at(p):
    """The device and inode of what lies at `p`, itself if it's a link; None when nothing is there or the disk doesn't
    say."""
    try:
        st = os.lstat(p)
    except (OSError, ValueError):
        return None
    return st.st_dev, st.st_ino


def _look(p, stat_=None):
    """(the lstat of `p`, None), or (None, None) when nothing is there, or (None, errno) when the disk doesn't say."""
    try:
        return (stat_ or os.lstat)(p), None
    except ValueError:                                   # a NUL in the name: no such file can be
        return None, None
    except OSError as e:
        return None, None if e.errno in _GONE else e.errno or errno.EIO


_SPECIAL = re.compile(r"[*?\[]")          # what fnmatch doesn't take as it stands


@functools.lru_cache(maxsize=1024)
def _glob(folded_pattern):
    return re.compile(fnmatch.translate(folded_pattern)).match


def _one_fits(folded_patterns):
    """fn(folded name): whether one of the patterns fits it, as _glob would say of each. Most patterns are a name, or a
    beginning or an end beside one "*", and those are compared without looking at each in turn."""
    names, begins, ends, others = set(), [], [], []
    for p in folded_patterns:
        if not _SPECIAL.search(p):
            names.add(p)
        elif p[0] == "*" and not _SPECIAL.search(p[1:]):
            ends.append(p[1:])
        elif p[-1] == "*" and not _SPECIAL.search(p[:-1]):
            begins.append(p[:-1])
        else:
            others.append(_glob(p))
    begins, ends = tuple(begins), tuple(ends)
    return lambda name: (name in names or name.endswith(ends) or name.startswith(begins)
                         or any(fits(name) for fits in others))


class _Group(object):
    """Every row for one place, as one: left out wins, then indexed; their patterns add up."""
    __slots__ = ("rows", "index", "row")

    def __init__(self, rows):
        self.rows = rows
        self.index = False if any(r.index is False for r in rows) else True if any(r.index for r in rows) else None
        self.row = next((r for r in rows if r.index is self.index), rows[0])


# What a plain file directly in one folder gets, so that a walk judges the folder once and not each of its files
# again: `key` the folder's device and inode, `answer` read()'s of the folder, `fits` fn(a file's folded name):
# whether a pattern that counts there fits it (None without a pattern), and what a file's name is put behind to name
# its document: `names` in an older profile, `prefix` beside rows.
_Kept = collections.namedtuple("_Kept", "key answer fits names prefix")


def _hashed(folded):
    return hashlib.sha256(folded.encode("utf-8", "surrogatepass")).hexdigest()[:16]


def mark(path):
    """The key Rules.leads() has for the folder `path` when it leads nowhere."""
    from hayfind import guard
    return _hashed(guard.folded(guard._without_data_volume(path)))


def unlooked(paths, leads):
    """Those of the profile's folders `paths` that `leads`, as Rules.leads() gives them, says nothing of: no run of the
    index job has looked at them yet, or the disk didn't answer it."""
    from hayfind import guard

    def fold(p):
        return guard.folded(guard._without_data_volume(p))
    seen, folds = {fold(p) for p, to in leads.items() if to}, [(p, fold(p)) for p in paths]
    return [p for p, f in folds if f not in seen and _hashed(f) not in leads]


def by_text(s, leads):
    """The Rules of `s` that don't ask the disk, with `leads`; a folder that is left out and isn't in them is taken by
    its text alone. For what can't wait until a run has looked."""
    out = s.exclude if s.rows is None else [r.path for r in s.rows if r.index is False]
    return Rules(s, disk=False, leads=dict({mark(p): "" for p in out}, **leads))


class Inside(object):
    """What the rules say to the names in an archive: inside(name) is the Answer that leaves the file `name` (as
    members.judged gives it) out, for a folder it lies in or itself, else None; without the name, which nobody is told.
    They count as if the archive were a folder; nothing is asked of the disk. What a marker file or a browser's profile
    inside means is the reader's to say, since it takes the whole list. `mark`: short, the same for the same rules, so
    that an archive can be told to have been listed under others."""

    def __init__(self, rules, rows, below):
        self._r, self._rows, self._below = rules, rows, below
        self._may = rules._may_fit(tuple(patterns for _r, _top, patterns in rows))
        self._app = rules._may_fit((DEFAULT_FOLDER_NAMES,))
        self.old, self.marker = rules.old, rules.s.marker
        self._folders = {}                               # folder -> (the Answer that leaves it out, the row closest to it)
        fold = rules.G.folded
        said = [rules.old, sorted({top + "|" + fold(p) for _r, top, patterns in rows for p in patterns}),
                sorted((k, r.index is True) for k, r in below.items()), sorted(map(fold, rules.s.dir_names)),
                list(DEFAULT_FOLDER_NAMES), rules.s.marker and fold(rules.s.marker)]
        self.mark = hashlib.sha256(json.dumps(said).encode("utf-8", "surrogatepass")).hexdigest()[:12]

    def __call__(self, name):
        up, _, _last = name.rpartition("/")
        return self._one(name, self._folder(up) if up else (None, None), False)[0]

    def _folder(self, path):
        said, start = self._folders.get(path), 0
        if said is not None:
            return said
        said = None, None
        while start <= len(path):
            end = path.find("/", start)
            end = len(path) if end < 0 else end
            d, start = path[:end], end + 1
            above, said = said, self._folders.get(d)
            if said is None:
                said = self._one(d, above, True)
                if len(self._folders) > 20_000:
                    self._folders.clear()
                self._folders[d] = said
        return said

    def _one(self, path, above, is_dir):
        """(the Answer that leaves out the file or folder at `path`, the row that holds it), where `above` is that of the
        folder it lies in. As in Rules.read(): what is never read stays so, and an indexed row begins anew."""
        r, x, (no, row) = self._r, path.rpartition("/")[2], above
        if no is not None and no.rule == DENIED:
            return above
        key = r.G.folded(path) if self._below or any(top for _r, top, _p in self._rows) else ""
        why = r.G.inside(x, is_dir)
        if why:
            return Answer(False, DENIED, reason=why), row
        if key in self._below:
            row = self._below[key]
            return None if row.index else Answer(False, LEFT_OUT, row=row), row
        if no is not None:
            return above
        name = r.G.folded(x)
        if is_dir and not r.old and self._app(name) and any(r._fits(x, p) for p in DEFAULT_FOLDER_NAMES):
            return Answer(False, DEFAULT_SKIP), row
        if x.startswith("."):
            return Answer(False, HIDDEN), row
        if is_dir and x in r._tool:
            return Answer(False, TOOL_FOLDER), row
        if is_dir and x in r._named:
            return Answer(False, DIR_NAME, pattern=x), row
        if self._may(name):
            for by, top, patterns in self._rows:
                for p in patterns if not top or key.startswith(top) else ():
                    if r._fits(x, p):
                        return Answer(False, PATTERN, row=by, pattern=p), row
        return None, row


class Rules(object):
    """The rules of one profile against the disk as it is now. What it looks up is kept, so make a new one for each
    run or request, and never keep one while folders change. A folder that is swapped for another all the same during
    a run is noticed: every question by path looks at each folder on the way again, a walk's at each folder it comes
    to and, for a file, at the one it lies in, and what was kept is let go when one isn't the folder it was.

    `leads`, for rules that don't ask the disk: {folder: where it lies} of the profile's folders, as leads() of the last
    run's rules had them. A place is then judged by where it lies, whichever of its paths it is asked by. A row that
    leaves out a folder and isn't in `leads` came after that run: it may be written through a link, so nothing can be
    told to be read until a run has looked (_unlooked). None: the rules go by the rows' text alone."""

    def __init__(self, s, disk=True, leads=None):
        from hayfind import guard
        from hayfind.readers import files
        self.s, self.disk, self.G, self.old = s, disk, guard, s.rows is None
        self._tool = guard.skip_names(files.BUILTIN_SKIP_DIRS)
        self._named = guard.skip_names(s.dir_names)
        self._skip = guard.skip_names(set(files.BUILTIN_SKIP_DIRS) | set(s.dir_names))
        self._seen, self._folders, self._keys, self._marks, self._why, self._groups = {}, {}, {}, {}, {}, {}
        self._errors = {}                                # folder -> the errno that kept its key or marker unknown
        self._swapped = False                            # was a folder found not to be the one it was?
        self._asked = None                               # (the last archive left_inside() was asked about, its Inside)
        self._insides = {}                               # what within() goes by -> Inside: most archives have the same
        self._kept, self._typed = {}, {}                 # folder -> _Kept; folder -> it and those above (_resolved)
        self._fitting = {}                               # patterns -> _one_fits of them: many places have the same
        self._fold = functools.lru_cache(maxsize=8192)(lambda p: guard.folded(guard._without_data_volume(p)))
        self._leads, self._vias, self._led_ways, self._unlooked = {}, {}, None, None
        if leads is not None and not disk:
            self._take_leads(leads)
            self._unlooked = next(iter(unlooked(
                s.exclude if self.old else [r.path for r in s.rows if r.index is False], leads)), None)
        self.led = bool(self._leads)                     # does any folder of the profile's lead elsewhere?
        # the deny list's own links, as the guard looks them up
        self._linked = guard._linked_paths(fresh=True) if disk else ()
        self._own = [self._follow(p) for p in s.own]
        self._naming = [(p, self._follow(p)) for p in s.id_roots]
        self._refused = []
        self._special_keys, self._special_names = set(), set()
        if self.old:
            self._roots = [(Row(p, True, (), p, "roots"), self._follow(p)) for p in s.roots]
            self._out = [(Row(p, False, (), p, "exclude.paths"), self._follow(p)) for p in s.exclude]
            self._out_at = {}                            # an entry's folded path and its key -> its place in _out
            for i, (_row, e) in enumerate(self._out):
                for x in (guard.folded(e.path), guard.folded(e.real), e.key):
                    if x is not None:
                        self._out_at.setdefault(x, i)
            for _row, pl in self._roots:
                pl.refused = pl.refused or self._no_root(pl)
            self._special(self._own + [pl for _x, pl in self._naming + self._roots + self._out])
            return
        self._defaults = [self.follow(p.replace("~", guard.HOME_DIR, 1)) for p in DEFAULT_PLACES]
        self._rows = []
        for r in s.rows:
            pl = self._follow(r.path)
            why = self._refuses(r, pl) if r.index else None
            if why is not None:
                self._refused.append(why)                # as if it weren't there; the other rows are read
            else:
                self._rows.append((r, pl))
        self._by_key, self._by_path, self._gone = {}, {}, {}
        for r, pl in self._rows:
            if pl.key is not None:
                self._by_key.setdefault(pl.key, []).append(r)
            else:
                self._gone.setdefault(self._fold(pl.stored), []).append(r)
            self._by_path.setdefault(self._fold(pl.stored), []).append((r, pl))
        self._special(self._own + self._defaults + [pl for _x, pl in self._naming + self._rows])
        self._row_error = next((os.strerror(pl.error) for r, pl in self._rows if r.index and pl.error), None)
        self._ways = [(pl, {x.key for x, _dir in self._links(r.path)}) for r, pl in self._rows if r.index]

    # -------------------------------------------------------------- what is kept from one question to the next

    def _special(self, places):
        """Remember the places the rules name: a file that may be one of them is never a plain one (_plain)."""
        for pl in places:
            self._special_keys.add(pl.key)
            for p in (pl.path, pl.real, pl.stored):
                self._special_names.update(self._name_keys(os.path.basename(p)))

    def _name_keys(self, name):
        return (name.lower(),) if name.isascii() else (self.G.folded(name), self.G._nfc_casefold(name))

    def _forget(self):
        """A folder isn't the one it was: let go of everything found out about places."""
        self._swapped = True
        for kept in (self._seen, self._folders, self._keys, self._marks, self._why, self._groups, self._errors,
                     self._kept, self._typed):
            kept.clear()

    def _changed(self, pl):
        """Forget everything when a folder above the Place `pl`, or `pl` itself when it is one, isn't the one it was
        when its key was kept. Nothing is looked at on the way to a refused place."""
        if not self.disk or pl.refused:
            return
        for d in _ups(pl.stored):
            if d in self._keys and (pl.key if d == pl.stored else _key_at(d)) != self._keys[d]:
                return self._forget()

    def _resolved(self, up, first=True):
        """guard._resolve() of the folder `up`. When no link is on the way that is kept, with every folder's key, for
        the next question by path, as long as each is the one it was; a folder below it then needs only a look at
        itself. Raises guard.Refused."""
        ups = self._typed.get(up)
        if ups is not None:
            if all(_key_at(d) == self._keys[d] for d in ups):
                return up
            self._forget()
        if first:
            self._homes()
        above = os.path.dirname(up)
        if above == up or self._resolved(above, False) != above or above not in self._typed:
            real = self.G._resolve(up, self._seen, is_dir=True)
            if real != up or above != up:
                return real
        why = self.G.refuse(up, is_dir=True, on_disk=True, _seen=self._seen)     # as guard._resolve() asks of each part
        if why:
            raise self.G.Refused(up, why)
        st, _error = _look(up)
        if _kind(st) == "link":
            return self.G._resolve(up, self._seen, is_dir=True)
        key = (st.st_dev, st.st_ino) if st is not None else None
        if self._keys.get(up, key) != key:
            self._forget()
        elif key is not None:                            # else _key() finds out why
            self._keys[up], self._typed[up] = key, [up] + self._typed.get(above, [])
        return up

    def _homes(self):
        """Look the home's spellings up once for the folder in hand, as the guard's own walk does."""
        self._seen[self.G._HOMES] = self.G._home_spellings()

    def _keep(self, pl, a, names=()):
        """Keep the Answer `a` that read() gives the folder `pl`, for the plain files in it."""
        if not self.disk or pl.kind != "dir" or not a.known or a.rule == DENIED:
            return
        fits = prefix = None
        if not self.old:
            patterns = set(self.s.patterns)
            patterns.update(p for _u, g in self._chain(pl) for r in g.rows for p in r.skip)
            patterns, prefix = frozenset(patterns), self._prefix(pl)
            if patterns and patterns not in self._fitting:
                self._fitting[patterns] = _one_fits([self.G.folded(p) for p in patterns])
            fits = self._fitting.get(patterns)
        self._kept[pl.real] = _Kept(pl.key, a, fits, tuple(names), prefix)

    def _plain(self, pl):
        """The _Kept of the folder the Place `pl` lies in, when it is a plain file that gets just what its folder says:
        no link, none of the places the rules name (by inode, or by name wherever it lies), no name with a leading dot
        or one that fits a pattern, and nothing the guard refuses; else None, and every rule is asked."""
        if pl.kind != "file" or pl.refused or not self.disk or pl.key in self._special_keys:
            return None
        up, name = os.path.split(pl.real)
        key = _key_at(up)
        kept = self._kept.get(up)
        if kept is None or key is None or kept.key != key:
            folder = self.place(up)
            if folder.kind != "dir":
                return None
            self._read_folder(folder)
            kept = self._kept.get(up)
            if kept is None or folder.real != up:
                return None
        name = _nfc(name)
        if name.startswith(".") or any(k in self._special_names for k in self._name_keys(name)):
            return None
        if kept.fits and kept.fits(self.G.folded(name)):
            return None
        if self.G.refuse(pl.stored, is_dir=False, on_disk=True, _seen=self._seen):
            return None
        pl.kept = kept
        return kept

    # -------------------------------------------------------------- places

    def place(self, path):
        """The Place of `path` itself: the folders above it resolved, and a link not followed."""
        if isinstance(path, Place):
            return path
        p = _norm(path)
        if not self.disk:
            return self._unseen(p)
        why = _system_spelling(p)
        if why:
            return self._unseen(p, why)
        up, name = os.path.split(p)
        try:
            real = os.path.join(self._resolved(up), name) if name else "/"
            why = self.G.refuse(real, is_dir=None, on_disk=True, _seen=self._seen)
        except self.G.Refused as e:
            real, why = p, e.reason
        if why:
            return self._unseen(p, why)
        st, error = _look(real)
        pl = Place(p, real, self._spelled(real, st), st, None, error)
        if up not in self._typed or not _under(pl.stored, up) or self._keys.get(pl.stored, pl.key) != pl.key:
            self._changed(pl)                            # else _resolved() has just looked at each folder above it
        return pl

    def follow(self, path):
        """The Place `path` leads to, every link followed."""
        p = _norm(path)
        why = _system_spelling(p)
        return self._unseen(p, why) if why else self._follow(p)

    def _follow(self, p):
        """follow() for a path of the profile's: an exclude.paths entry in one of macOS's own spellings, which 0.1.6
        took, is looked up under its usual path, so that it still leaves its place out."""
        if not self.disk:
            return self._unseen(p)
        if _system_spelling(p):
            q = _usual(p)
            if _system_spelling(q):
                return self._unseen(p, _system_spelling(p))
            pl = self._follow(q)
            pl.path = p
            return pl
        try:
            real = self.G._resolve(p, self._seen, is_dir=None)
        except self.G.Refused as e:
            return self._unseen(p, e.reason)
        st, error = _look(real)
        pl = Place(p, real, self._spelled(real, st), st, None, error)
        self._changed(pl)
        return pl

    def child(self, folder, name, st=None):
        """The Place of an entry a walk found in `folder` (a Place), as listed, without looking for it again. `st` is
        its lstat, when the walk has it."""
        real, error = os.path.join(folder.real, name), None
        if st is None:
            st, error = _look(real)
        return Place(_nfc(os.path.join(folder.path, name)), real, os.path.join(folder.raw, name), st, folder.refused,
                     error)

    def _links(self, path):
        """[(Place, leads on to a folder?)] of every link on the way `path` goes, each where it lies, in order: the
        path's own links, and those that their targets go through. It ends where the guard refuses the way."""
        out, at, todo = [], "/", _norm(path).split("/")[1:] if self.disk else []
        while todo and len(out) <= 40:
            name = todo.pop(0)
            if name in ("", "."):
                continue
            if name == "..":
                at = os.path.dirname(at)
                continue
            p = os.path.join(at, name)
            if self.G.refuse(p, is_dir=True, on_disk=True, _seen=self._seen):
                break
            st, _error = _look(p)
            if _kind(st) != "link":
                at = p
                continue
            try:
                target = os.readlink(p)
            except OSError:
                break
            out.append((Place(p, p, self._spelled(p, st), st) if todo else self.place(p), bool(todo)))
            todo = target.split("/") + todo
            at = "/" if target.startswith("/") else at
        return out

    def _unseen(self, p, why=None):
        """A place nothing is asked about: refused, or without the disk. Its text stands for it, and what `leads` said
        of the folder it lies in."""
        q = self.G._without_data_volume(p)
        if why is None and self._leads:
            q = self._lies(q)
        return Place(p, q, q, None, why)

    # -------------------------------------------------------------- without the disk: where the profile's folders lead

    def leads(self, held=None):
        """{folder as the profile has it: where it lies} of each one that is a link or is reached through one, and
        {_mark() of it: ""} of each other one: it was looked at and leads nowhere. One that isn't there keeps what
        `held`, the last run's, has for it, else it leads nowhere. So does one of which the disk doesn't say it now, but
        without anything held it isn't in the answer: nobody has looked at it."""
        out, held = {}, held or {}
        for p, pl in self._naming + [(r.path, pl) for r, pl in (self._roots + self._out if self.old else self._rows)]:
            mark, told = self._mark(p), pl.error is None and pl.kind is not None
            if not pl.refused and pl.error is None and self._fold(pl.stored) != self._fold(p):
                out[p] = pl.stored
            elif not pl.refused and not told and p in held:
                out[p] = held[p]
            elif pl.refused or pl.error is None or mark in held:      # what's refused is never read, whichever way
                out[mark] = ""
        return out

    def _mark(self, p):
        """A hash for the path `p`, so that the index doesn't hold the name of a folder that's left out."""
        return _hashed(self._fold(p))

    def _take_leads(self, leads):
        """Keeps `leads` by the folded path of each folder, and with it the other path of a link that lies in a folder
        itself reached through one; and from where a folder lies back to each path that leads there."""
        leads = {p: to for p, to in leads.items() if to}
        for p, to in leads.items():
            self._leads[self._fold(p)] = _nfc(to)
        for p, to in leads.items():
            up, name = os.path.split(p)
            for way in (p, os.path.join(self._lies(up), name)):
                self._leads.setdefault(self._fold(way), _nfc(to))
                ways = self._vias.setdefault(self._fold(to), [])
                if way not in ways:
                    ways.append(way)

    def _lies(self, p):
        """Where the path `p` leads by `leads`, the closest folder first; `p` itself when none of them holds it."""
        for _n in range(40):                             # as many links as macOS follows
            for d in _ups(p):
                to = self._leads.get(self._fold(d))
                if to is not None and to != d:
                    p = _moved(p, d, to)
                    break
            else:
                break
        return p

    def spellings(self, path):
        """The paths of one place, as far as `leads` tells: `path`, where it lies, and every other way that leads
        there. By their text alone."""
        p = self.G._without_data_volume(_norm(path))
        at = self._lies(p)
        out = [p, at] + [_moved(at, d, way) for d in _ups(at) for way in self._vias.get(self._fold(d), ())]
        return list(dict.fromkeys(out))

    def _led(self, path):
        """[(the folder a link of `leads` lies in, the link's own path)] of those on the way `path` goes, by its text."""
        out = []
        for d in _ups(path) if self._leads else ():
            to = self._leads.get(self._fold(d))
            up, name = os.path.split(d)
            if to is not None and name:
                up = self._lies(up)
                link = os.path.join(up, name)
                if self._fold(link) != self._fold(to):   # else it's reached through a link and is none itself
                    out.append((up, self._fold(link)))
        return out

    def _led_no(self, end):
        """_through() without the disk: the no of a link of `leads` that lies in a left-out folder, on the way to the Place
        `end` by the path it was asked by; None when an indexed row written through that link holds `end`."""
        led = self._led(end.path) if not self.old and end.path != end.stored else ()
        if led and self._led_ways is None:
            self._led_ways = [(pl, {link for _up, link in self._led(r.path)}) for r, pl in self._rows if r.index]
        for up, link in led:
            chain = self._chain(self._unseen(up))
            i, other = self._decide(chain)
            if i is not None and not chain[i][1].index and not any(
                    link in links and self._holds(top, end) for top, links in self._led_ways):
                return Answer(False, LEFT_OUT, row=chain[i][1].row, other=other)
        return None

    def _spelled(self, real, st):
        """`real` (resolved, not refused) as the disk stores it, without the data volume's prefix. Nothing is opened
        that isn't downloaded, and what can't be opened keeps the name it was asked by. For a file with several names
        (hard links) the system gives whichever was used last, by any program, so its name is found in the guard's
        listing of its folder; when that has none, or two, it keeps the one it was asked by."""
        folder = st is not None and stat.S_ISDIR(st.st_mode)
        if folder and real in self._folders:
            return self._folders[real]
        out = None
        if st is not None and (folder or st.st_nlink == 1) and not self._dataless(st) and _kind(st) != "other":
            try:
                fd = os.open(real, _O_EVTONLY | _O_SYMLINK | os.O_NONBLOCK | os.O_CLOEXEC)
                try:
                    out = os.fsdecode(fcntl.fcntl(fd, fcntl.F_GETPATH, b"\0" * 1024).split(b"\0", 1)[0])
                finally:
                    os.close(fd)
            except OSError:
                out = None
        if out is None:
            up, name = os.path.split(real)
            if st is not None and not folder and st.st_nlink > 1:
                held = self.G._listing(up, self._seen)
                same = ()
                if isinstance(held, self.G._Names) and _nfc(name) not in held.names:
                    same = held.matches(_nfc(name))
                name = same[0] if len(same) == 1 else name
            out = os.path.join(self._spelled(up, _look(up)[0]), name) if name else real
        out = self.G._without_data_volume(out)
        if folder:
            self._folders[real] = out
        return out

    def _dataless(self, st):
        from hayfind import common
        return common.is_dataless(st)

    def _key(self, d, place=None):
        """The device and inode of the resolved folder `d`, None when nothing is there. `place` is the Place asked
        about, at or below `d`: when it's refused, nothing refused on the way to it is looked at either."""
        if place is not None and place.refused and self.G.refuse(d, is_dir=True):
            return None
        if d not in self._keys:
            st, error = _look(d, os.stat) if self.disk else (None, None)
            self._keys[d] = (st.st_dev, st.st_ino) if st is not None else None
            if error is not None:
                self._errors[d] = error
        return self._keys[d]

    def _same(self, d, key, pl):
        """True when the stored path `d` with `key` is the Place `pl`: the same device and inode, or, once something
        else has come to lie at that path (a file saved anew, a folder made again), the same path."""
        if key is not None and pl.key is not None:
            return key == pl.key or d == pl.stored or (self._fold(d) == self._fold(pl.stored) and self._now(pl) == key)
        return self._fold(d) == self._fold(pl.stored)

    def _now(self, pl):
        """The device and inode of what lies at the path of `pl` now. It tells another letter case of that path from
        another place, on a volume where `Docs` and `docs` are two."""
        st = _look(pl.stored)[0]
        return (st.st_dev, st.st_ino) if st is not None else None

    def _holds(self, pl, place):
        """True when the Place `pl` is `place` or lies above it."""
        return any(self._same(d, place.key if d == place.stored else self._key(d, place), pl)
                   for d in _ups(place.stored))

    # -------------------------------------------------------------- lines 1 and 2

    def _denied(self, pl, is_dir):
        """The guard's reason for never reading `pl`, else None."""
        if pl.refused:
            return pl.refused
        if not self.disk:
            return self.G.refuse(pl.stored, is_dir=is_dir) or (
                self.G.refuse(pl.path, is_dir=is_dir) if self._leads and pl.path != pl.stored else None)
        if is_dir:
            return self._denied_folder(pl.stored)
        above = self._denied_folder(os.path.dirname(pl.stored))
        if above:
            try:
                return self.G.refuse_deep(pl.stored, _owner_check=False, on_disk=True, _seen=self._seen)
            except self.G.CantTell:
                return above
        return self.G.refuse(pl.stored, is_dir=False, on_disk=True, _seen=self._seen)    # nothing above it is denied

    def _denied_folder(self, d):
        """The guard's reason against the stored folder `d`, judged as the parent of a file with a plain name; None too
        when the disk doesn't say whether it's in a browser profile, which _unsure() then knows."""
        if d not in self._why:
            try:
                self._why[d] = (self.G.refuse(d, is_dir=True, on_disk=True, _seen=self._seen)
                                or self.G.refuse_deep(os.path.join(d, "x"), _owner_check=False, on_disk=True,
                                                      _seen=self._seen))
            except self.G.CantTell as e:
                self._why[d], self._errors[d] = None, e.error
        return self._why[d]

    def _marked(self, d):
        """The folder that holds the marker file, `d` or one above it (of two, the upper one); else None."""
        if not self.disk or not self.s.marker:
            return None
        if d not in self._marks:
            up = os.path.dirname(d)
            held = self._marked(up) if up != d else None
            if held is None:
                st, error = _look(os.path.join(d, self.s.marker))
                if st is not None:
                    held = d
                elif error is not None:                  # not there, or does the disk not say?
                    self._errors[d] = error
            self._marks[d] = held
        return self._marks[d]

    def _never(self, pl, is_dir, own=True):
        """The Answer of lines 1 and 2, or None when neither applies."""
        why = self._denied(pl, is_dir)
        if why:
            return Answer(False, DENIED, reason=why)
        if own and any(self._holds(o, pl) for o in self._own):
            return Answer(False, OWN_FOLDER)
        held = self._marked(pl.stored if is_dir else os.path.dirname(pl.stored))
        return Answer(False, MARKER, folder=held) if held else None

    def _unsure(self, pl, is_dir):
        """Why the disk doesn't say what these rules need to know about `pl` (a word for people), else None."""
        if not self.disk or pl.refused:
            return None
        error = pl.error
        self._marked(pl.stored if is_dir else os.path.dirname(pl.stored))
        for d in _ups(pl.stored if is_dir else os.path.dirname(pl.stored)):
            self._key(d)
            error = error or self._errors.get(d)
        return os.strerror(error) if error else None

    def _sure(self, a, pl, is_dir):
        """The Answer `a`, or CANT_TELL when it rests on what the disk doesn't say now. What a row, a name, the deny
        list or a marker file says no to stays a no: the path is enough for it."""
        if a.known and (a.yes and a.rule == INDEXED or a.rule in (NO_ROW, NOT_LEFT_OUT)):
            why = self._unsure(pl, is_dir)
            if why is None and a.rule == NO_ROW and not self.old:
                why = self._row_error                    # that row may be written through a link that leads here
            if why:
                return Answer(None, CANT_TELL, row=a.row, folder=pl.stored, reason=why)
            if self._unlooked is not None and a.rule != NO_ROW:      # a place no row holds stays a no
                return Answer(None, CANT_TELL, row=a.row, folder=pl.stored, reason=NOT_LOOKED)
        return a

    def _away(self, to):
        """Why the link target `to`, which isn't there, may only be away for now; None when it's gone."""
        if to.error is not None:
            return os.strerror(to.error)
        parts = to.stored.split("/")
        if parts[1:2] == ["Volumes"] and len(parts) > 2 and _look("/".join(parts[:3]))[0] is None:
            return "its volume isn't connected"
        return None

    def _no_root(self, pl):
        """The guard's reason why no walk may start at `pl`, else None (_unsure() has what the disk doesn't say)."""
        if not self.disk:
            return self.G.refuse(pl.stored, is_dir=True)
        try:
            self.G.check_root(pl.path)
        except self.G.Refused as e:
            return e.reason
        except self.G.CantTell:
            pass
        return None

    # -------------------------------------------------------------- the rows

    def _refuses(self, r, pl):
        """The Problem of an indexed row that is refused, else None."""
        why = pl.refused or self._no_root(pl)
        if why:
            return Problem(r, DENIED, None, why)
        if any(self._holds(o, pl) for o in self._own):
            return Problem(r, OWN_FOLDER, None, None)
        if pl.kind in ("file", "other"):
            return Problem(r, FILE_ROW, os.path.dirname(pl.stored), None)
        return None

    def _group(self, d, key):
        """The rows at exactly the stored path `d`, as one _Group, or None."""
        at = self._by_path.get(self._fold(d), [])
        if key is None:
            rows = [r for r, _pl in at]
        else:                                            # by inode, and by path when its place was replaced since
            rows = self._by_key.get(key, []) + self._gone.get(self._fold(d), []) + [
                r for r, pl in at if pl.key not in (None, key) and self._same(d, key, pl)]
        return _Group(rows) if rows else None

    def _chain(self, pl):
        """[(folder, _Group)] of the places at or above `pl` that have rows, closest first."""
        out = []
        for d in _ups(pl.stored):
            if d == pl.stored or pl.refused:
                g = self._group(d, pl.key if d == pl.stored else self._key(d, pl))
            else:
                if d not in self._groups:
                    self._groups[d] = self._group(d, self._key(d))
                g = self._groups[d]
            if g is not None:
                out.append((d, g))
        return out

    def _decide(self, chain):
        """(position in the chain, the farther row that says the opposite) of the closest row that sets `index`;
        (None, None) when none does."""
        for i, (_d, g) in enumerate(chain):
            if g.index is not None:
                return i, next((x.row for _u, x in chain[i + 1:] if x.index is (not g.index)), None)
        return None, None

    def _names(self, pl, base, is_dir, chain):
        """The Answer of the first name below the folder `base` that leaves `pl` out, else None: a default skip, then
        a hidden or skipped folder's name or a pattern."""
        rest = os.path.relpath(pl.stored, base)
        if rest == ".":
            return None
        way, d = [], base
        for x in rest.split("/"):
            d = os.path.join(d, x)
            way.append((d, x))
        last = len(way) - 1
        if not self.old:
            may = self._may_fit((DEFAULT_FOLDER_NAMES,))
            for i, (d, x) in enumerate(way):
                key = pl.key if i == last else self._key(d, pl)
                if any(self._same(d, key, p) for p in self._defaults) or ((is_dir or i < last) and may(
                        self.G.folded(x)) and any(self._fits(x, p) for p in DEFAULT_FOLDER_NAMES)):
                    return Answer(False, DEFAULT_SKIP, folder=d)
        rows = [(None, None, self.s.patterns)] + [(u, r, r.skip) for u, g in chain for r in g.rows]
        may = self._may_fit(tuple(patterns for _u, _r, patterns in rows))
        for i, (d, x) in enumerate(way):
            if x.startswith("."):
                return Answer(False, HIDDEN, folder=d)
            if (is_dir or i < last) and x in self._tool:
                return Answer(False, TOOL_FOLDER, folder=d)
            if (is_dir or i < last) and x in self._named:
                return Answer(False, DIR_NAME, folder=d, pattern=x)
            if not may(self.G.folded(x)):
                continue
            for u, r, patterns in rows:                  # a row's own folder is exempt from its own patterns
                for p in patterns if u is None or (d != u and _under(d, u)) else ():
                    if self._fits(x, p):
                        return Answer(False, PATTERN, row=r, folder=d, pattern=p)
        return None

    def _may_fit(self, lists):
        """fn(folded name): False when no pattern in `lists`, a tuple of tuples of them, fits it. True decides nothing:
        which pattern it is, and whether it counts there, is asked one by one, and so is one that can't be compiled."""
        may = self._fitting.get(lists)
        if may is None:
            try:
                may = _one_fits([self.G.folded(p) for patterns in lists for p in patterns])
            except re.error:
                def may(_name):
                    return True
            self._fitting[lists] = may
        return may

    def _fits(self, name, pattern):
        return _glob(self.G.folded(pattern))(self.G.folded(name)) is not None

    def _own_rules(self, pl, is_dir):
        """(lines 1 to 6 for `pl` as if it were no link, the outermost indexed row's folder)."""
        no = self._never(pl, is_dir)
        chain = self._chain(pl)
        i, other = self._decide(chain)
        row = chain[i][1].row if i is not None else None
        outer = next((d for d, g in reversed(chain) if g.index), None)
        if no is not None:
            no.row = row                                 # what the person wrote, beside the rule that beats it
            return no, outer
        if i is None:
            return Answer(False, NO_ROW), outer
        if not chain[i][1].index:
            return Answer(False, LEFT_OUT, row=row, other=other), outer
        no = self._names(pl, chain[i][0], is_dir, chain)
        if no is not None:
            no.other = row
            return no, outer
        return Answer(True, INDEXED, row=row, other=other), outer

    # -------------------------------------------------------------- question one

    def read(self, path, is_dir=None):
        """Is this file read? For a folder: is it entered? `path` is a path or a Place (child()). `is_dir` says what a
        place that isn't there was; without it, a file. Whether a file's kind is one hayfind reads is the reader's.
        A path that goes through a link lying in a left-out place is left out."""
        pl = self.place(path)
        return self._read_names(path, pl, pl.kind == "dir" if pl.kind is not None or is_dir is None else is_dir)[0]

    def _read_folder(self, pl):
        """read() of the folder `pl` itself, no matter by which way it was asked for, kept for the files in it."""
        if self.old:
            self._old_read(pl, True)
        else:
            self._keep(pl, self._sure(self._own_rules(pl, True)[0], pl, True))

    def _read(self, pl, path, folder):
        """read() of the Place `pl`, asked for as `path`."""
        a, outer = self._own_rules(pl, folder)
        if folder:
            self._keep(pl, self._sure(a, pl, True))
        if not a.yes:
            return self._sure(a, pl, folder)
        links = [] if pl.kind != "link" and (isinstance(path, Place) or pl.real == pl.path) else self._links(
            pl.real if isinstance(path, Place) else path)
        no = self._through([x for x in links if x[0].key != pl.key], pl, True)
        if no is not None and no.known:
            return no
        a = self._sure(a, pl, folder)
        if no is not None and a.known:                   # can't tell, unless the link's own target says no
            no.row, a = a.row, no
        if pl.kind != "link":
            return a
        to = self.follow(pl.real)
        if to.refused:
            return Answer(False, LINK_TARGET, row=a.row, target=Answer(False, DENIED, reason=to.refused))
        if to.kind == "dir":
            return Answer(False, LINK_FOLDER, row=a.row, folder=to.stored)
        t, t_outer = self._own_rules(to, False)
        if to.kind is None and t.rule not in (LEFT_OUT, DENIED, OWN_FOLDER, MARKER):
            away = self._away(to)
            return (Answer(None, CANT_TELL, row=a.row, folder=to.stored, reason=away) if away else
                    Answer(False, LINK_GONE, row=a.row, folder=to.stored))
        t = self._sure(t, to, False)
        if not t.known:
            return Answer(None, CANT_TELL, row=a.row, folder=to.stored, reason=t.reason, target=t)
        if not t.yes:
            return Answer(False, LINK_TARGET, row=a.row, folder=to.stored, target=t)
        if t_outer != outer:
            return Answer(False, LINK_OUTSIDE, row=a.row, folder=to.stored)
        return a

    def _through(self, links, end, own):
        """The no of a link in `links` (_links()) that lies in a left-out place, on the way to the Place `end`; else
        CANT_TELL when the disk doesn't say it of one, such as of its folder's marker file; else None."""
        if not self.disk:
            return self._led_no(end)
        unsure = None
        for pl, is_dir in links:
            no = self._never(pl, is_dir, own=own)
            if no is not None:
                return no
            why = self._unsure(pl, is_dir) if unsure is None else None
            if why:
                unsure = Answer(None, CANT_TELL, folder=pl.stored, reason=why)
            no = self._row_no(pl, end)
            if no is not None:
                return no
        return unsure

    # -------------------------------------------------------------- in an archive

    def within(self, path):
        """The Inside of the file at `path`, an archive that read() says yes to: what the names in it are asked."""
        pl = self.place(path)
        places = [pl] + ([self.follow(pl.real)] if pl.kind == "link" else [])
        rows, below = [(None, "", tuple(self.s.patterns))], {}
        for p in () if self.old else places:
            rows += [(r, "", tuple(r.skip)) for _u, g in self._chain(p) for r in g.rows if r.skip]
        for p in places:
            top = self._fold(p.stored) + "/"
            for row, at in self._out if self.old else self._rows:
                k = self._fold(at.stored)
                if k.startswith(top):
                    k = k[len(top):]
                    if row.skip:
                        rows.append((row, k + "/", tuple(row.skip)))
                    if row.index is not None and (k not in below or not row.index):
                        below[k] = row
        key = (tuple(dict.fromkeys(rows)), tuple(sorted((k, r.path) for k, r in below.items())))
        if key not in self._insides:
            self._insides[key] = Inside(self, key[0], below)
        return self._insides[key]

    def left_inside(self, path, doc_id):
        """The Answer that leaves out the document `doc_id` of a file in the archive at `path`, by its name or that of an
        archive between them; None when nothing does, and for any other document. The archive itself is read()'s, but
        for the document made of one: while hayfind doesn't look into archives, that goes too."""
        if not self.s.archives and (members.is_member(doc_id) or is_archive(path)):
            return Answer(False, ARCHIVES_OFF)
        ways = members.ways(doc_id)
        if not ways:
            return None
        if self._asked is None or self._asked[0] != path:
            self._asked = path, self.within(path)
        return next((a for a in map(self._asked[1], ways) if a is not None), None)

    # -------------------------------------------------------------- question two

    def left_out(self, path):
        """Is this place left out? For a conversation, the Notes and Reminders stores and a plug-in's files: names,
        patterns and default skips don't count, and a place without a row isn't left out. Asked of the place the path
        leads to, and of the place of every link on the way, the path's own name included."""
        own = self.place(path)
        end = own if own.kind in ("dir", "file", "other") else self.follow(path)
        if self.old:
            for pl in (end, own):
                no = self._old_out(pl)
                if no is not None:
                    return self._as_out(no)
            a = self._sure(Answer(False, NOT_LEFT_OUT), end, end.kind == "dir")
            return self._sure(a, own, False) if own.kind == "link" else a        # its own folder may hold a marker file
        for pl in (end, own) if own.kind != "link" else (end,):
            no, chain = self._never(pl, pl.kind == "dir", own=False), self._chain(pl)
            i, other = self._decide(chain)
            if no is None and i is not None and not chain[i][1].index:
                no = Answer(False, LEFT_OUT, row=chain[i][1].row, other=other)
            if no is not None:
                return self._as_out(no)
        if own.kind == "link" or own.real != own.path:
            no = self._through(self._links(path), end, False)
            if no is not None:
                return self._as_out(no) if no.known else no
        return self._sure(Answer(False, NOT_LEFT_OUT), end, end.kind == "dir")

    def _as_out(self, no):
        """read()'s no as left_out()'s yes."""
        return Answer(True, no.rule, row=no.row, other=no.other, folder=no.folder, reason=no.reason)

    # -------------------------------------------------------------- the person's own no

    def own_words(self, path, names=True):
        """What the rows say of the file `path`, and with `names` the skipped names and patterns, whatever else keeps
        hayfind out of it: read() and left_out() answer first with the guard's no and a marker file's, and those may
        lie in a place the person left out as well. LEFT_OUT, a name's rule, NO_ROW, INDEXED or CANT_TELL. `path`
        itself is looked at, not where a link leads. Nothing is said of an older profile (CANT_TELL)."""
        pl = self.place(path)
        if self.old:
            return Answer(None, CANT_TELL, folder=pl.stored)
        chain = self._chain(pl)
        i, other = self._decide(chain)
        if i is None:                                    # of a refused place not every row's folder was looked for
            a = Answer(None, CANT_TELL, folder=pl.stored, reason=pl.refused) if pl.refused else Answer(False, NO_ROW)
        elif not chain[i][1].index:
            return Answer(False, LEFT_OUT, row=chain[i][1].row, other=other)
        else:
            a = self._names(pl, chain[i][0], False, chain) if names else None
            if a is None:
                a = Answer(True, INDEXED, row=chain[i][1].row, other=other)
        if pl.kind == "link" or pl.real != pl.path:
            for link, _is_dir in self._links(pl.path):
                no = self._row_no(link, pl) if link.key != pl.key else None
                if no is not None:
                    return no
        return self._sure(a, pl, False)

    def _row_no(self, link, end):
        """The no of a row that leaves out the place where `link` lies, on the way to the Place `end`; else None. It
        doesn't count when an indexed row is written through that very link and holds `end`: the person brought back
        what it leads to."""
        chain = self._chain(link)
        i, other = self._decide(chain)
        if i is None or chain[i][1].index or any(link.key in keys and self._holds(top, end)
                                                 for top, keys in self._ways):
            return None
        return Answer(False, LEFT_OUT, row=chain[i][1].row, other=other)

    # -------------------------------------------------------------- an older profile: 0.1.6's rules

    def _old_out(self, pl, real=None):
        """The Answer when an exclude.paths entry or a marker file leaves `pl` out, as guard.excluded() says; else
        None. `real` is its path as 0.1.6 would resolve it."""
        G = self.G
        ups = {d for x in {pl.path, _nfc(real or pl.real)} for d in _ups(G.folded(x))}
        if not pl.refused and self._out:
            ups.update(pl.key if d == pl.stored else self._key(d) for d in _ups(pl.stored))
        first = min((self._out_at[x] for x in ups if x in self._out_at), default=None)
        if first is not None:
            return Answer(False, LEFT_OUT, row=self._out[first][0])
        if pl.refused:
            return None
        held = self._marked(pl.stored)
        return Answer(False, MARKER, folder=held) if held else None

    def _old_read(self, pl, is_dir):
        """(Answer, the names of the document, those it would have when the Answer is CANT_TELL) of an older profile.
        The earliest root that holds a file reads and names it. A root listed again in another spelling reads its files
        a second time, under a second name, as 0.1.6 does. A root that is a file reads nothing, itself included."""
        G, names, yes, no, maybe = self.G, [], None, None, None
        for i, (row, r) in enumerate(self._roots):
            if r.refused or r.kind in ("file", "other") or not _under(pl.raw, r.raw):
                continue
            before, real = [(b.path, _nfc(b.real)) for _x, b in self._roots[:i]], _nfc(r.real)
            if any(_under(r.path, a) or _under(real, b) for a, b in before):
                continue                                 # read whole by an earlier root
            rest = os.path.relpath(pl.raw, r.raw)
            here = Place(_nfc(os.path.normpath(os.path.join(r.path, rest))), pl.real, pl.raw, None, pl.refused)
            here.key, here.kind, here.error = pl.key, pl.kind, pl.error
            a = self._old_judge(here, r, rest, is_dir)
            if a is not None and a.known:
                a.row = row if a.row is None else a.row
                no = a if no is None else no
                continue
            if any(_under(os.path.join(r.path, rest), a) or _under(os.path.join(real, rest), b) for a, b in before):
                continue                                 # an earlier root's file
            if a is not None:
                a.row, maybe = row, a if maybe is None else maybe
            else:
                yes = Answer(True, INDEXED, row=row) if yes is None else yes
            name = _nfc(rest) if i == 0 else here.path
            if name not in names:
                names.append(name)
        a = next((x for x in (yes, maybe, no, self._never(pl, is_dir, own=False)) if x is not None),
                 Answer(False, NO_ROW))
        a = self._sure(a, pl, is_dir)
        if is_dir:
            self._keep(pl, a, names)
        return a, names

    def _old_judge(self, pl, r, rest, is_dir):
        """The Answer that keeps `pl`, `rest` below the root `r`, from being read; None when it is read."""
        G = self.G
        why = self._denied(pl, is_dir)
        if why:
            return Answer(False, DENIED, reason=why)
        if G._in_stores(pl.stored):
            return Answer(False, OWN_FOLDER)             # only the apple reader opens a store's copy
        loc = os.path.normpath(os.path.join(r.real, rest))
        a = self._old_out(pl, loc)
        if a is None:
            a = self._names(pl, r.stored, is_dir, ())
        if a is not None or pl.kind != "link":
            return a
        try:
            real = G._resolve(loc, self._seen, is_dir=False)
        except G.Refused as e:
            return Answer(False, LINK_TARGET, target=Answer(False, DENIED, reason=e.reason))
        if not _under(real, r.real):
            return Answer(False, LINK_OUTSIDE, folder=_nfc(real))
        to = self.follow(real)
        try:
            why = to.refused or G.refuse_deep(_nfc(real), _owner_check=False, on_disk=True, _seen=self._seen)
        except G.CantTell as e:
            return Answer(None, CANT_TELL, folder=to.stored, reason=os.strerror(e.error))
        if why:
            return Answer(False, LINK_TARGET, target=Answer(False, DENIED, reason=why))
        if to.kind == "dir":
            return Answer(False, LINK_FOLDER, folder=to.stored)
        a = self._old_out(to, real)
        if to.kind is None and a is None:
            away = self._away(to)
            return (Answer(None, CANT_TELL, folder=to.stored, reason=away) if away else
                    Answer(False, LINK_GONE, folder=to.stored))
        if a is None and G.link_target_skipped(real, _nfc(r.real), self._skip):
            a = self._names(to, r.stored, False, ())
            if a is None:
                a = Answer(False, TOOL_FOLDER, folder=os.path.dirname(to.stored))
        return Answer(False, LINK_TARGET, folder=to.stored, target=a) if a is not None else None

    # -------------------------------------------------------------- names

    def ids(self, path):
        """Every documents.path the file at `path` has under these rules: one, or none when it isn't read. Under an
        older profile a file of a folder listed in two spellings has two. Raises CantTell when read() can't tell."""
        pl = self.place(path)
        a, names = self._read_names(path, pl, pl.kind == "dir")
        return names() if a.yes else ()

    def _read_names(self, path, pl, folder):
        """(read(), what gives the names the document has, or would have when read() can't tell) of `path`, whose Place
        is `pl`."""
        if folder and self.disk:
            self._homes()
        if isinstance(path, Place) or pl.real == pl.path:
            kept = self._plain(pl)
            if kept is not None:
                return kept.answer, lambda: self._plain_names(kept, pl)
        if isinstance(path, Place):
            self._changed(pl)
            if self._swapped and self._moved_away(pl):
                path, pl = pl.path, self.place(pl.path)
        if self.old:
            a, names = self._old_read(pl, folder)
            return a, lambda: tuple(names)
        a = self._read(pl, path, folder)
        return a, lambda: (self.id(pl),) if not a.known or a.yes else ()

    def _moved_away(self, pl):
        """True when the folder a walk's Place lies in is reached through a link by now, so that it lies elsewhere."""
        up = os.path.dirname(pl.real)
        try:
            return self.disk and not pl.refused and self._resolved(up) != up
        except self.G.Refused:
            return True

    def _plain_names(self, kept, pl):
        name = os.path.basename(pl.stored)
        if self.old:
            return tuple(name if n == "." else os.path.join(n, name) for n in kept.names)
        return (os.path.join(kept.prefix, name),) if kept.answer.yes else ()

    def id(self, path):
        """The documents.path of the file at `path`, whether or not it is read: relative to the first folder of the
        naming list, else that folder's spelling and the rest, else the path as the disk stores it."""
        pl = self.place(path)
        kept = None if self.old else pl.kept or self._plain(pl)
        if kept is not None:
            return os.path.join(kept.prefix, os.path.basename(pl.stored))
        for i, (spelled, n) in enumerate(self._naming):
            if not self._holds(n, pl):
                continue
            rest = _nfc(self._rest(pl, n))
            if rest == ".":
                return "" if i == 0 else spelled
            parts = rest.split("/")
            if any(x.startswith(".") for x in parts) or any(x in self._skip for x in parts[:-1]):
                continue
            return rest if i == 0 else os.path.join(spelled, rest)
        return pl.stored

    def _prefix(self, pl):
        """What id() puts before the name of a plain file in the folder `pl`."""
        for i, (spelled, n) in enumerate(self._naming):
            if self._holds(n, pl):
                rest = _nfc(self._rest(pl, n))
                parts = [] if rest == "." else rest.split("/")
                if not any(x.startswith(".") or x in self._skip for x in parts):
                    return os.path.join("" if i == 0 else spelled, *parts)
        return pl.stored

    def _rest(self, pl, above):
        """The Place `pl` below the Place `above`, which holds it, whatever its own spelling."""
        for d in _ups(pl.stored):
            if self._same(d, pl.key if d == pl.stored else self._key(d, pl), above):
                return os.path.relpath(pl.stored, d)
        return os.path.relpath(pl.stored, above.stored)

    def _told(self, pl):
        """What two spellings of one place have in common: the path as stored or, where nothing is there, folded when
        its volume takes `Docs` and `docs` for one."""
        if pl.kind is not None or pl.refused or not self.disk:
            return pl.stored
        from hayfind.setup import _pathconf              # os.pathconf would hold every thread up on a dead drive
        try:
            up = next(d for d in _ups(os.path.dirname(pl.stored)) if self._key(d) is not None)
            return pl.stored if _pathconf(up, _CASE_SENSITIVE) else self._fold(pl.stored)
        except (OSError, ValueError, StopIteration):
            return pl.stored

    def names_below(self, folder):
        """The forms documents.path takes for the files at or below `folder`: each is a folder's name, which holds
        what equals it or starts with it and a "/"; "" stands for every relative name."""
        pl, out = self.follow(folder), []
        for i, (spelled, n) in enumerate(self._naming):
            if self._holds(n, pl):
                rest = _nfc(self._rest(pl, n))
                name = ("" if i == 0 else spelled) if rest == "." else rest if i == 0 else os.path.join(spelled, rest)
            elif self._holds(pl, n):
                name = "" if i == 0 else spelled
            else:
                continue
            if name not in out:
                out.append(name)
        return tuple(out) + (() if pl.stored in out else (pl.stored,))

    def where(self, name):
        """The path a documents.path of the files reader stands for: a relative one lies in the naming list's first
        folder. None when there is no such folder."""
        if name.startswith("/"):
            return name
        return os.path.join(self._naming[0][0], name) if self._naming else None

    def respelled(self, p, pl):
        """True when the disk spells the path `p` (where() of a documents.path; `pl` is its Place) in another letter
        case or Unicode form below the naming folder it lies in: the file or a folder on its way was renamed so."""
        top = max((n for n in (t[0] for t in self._naming) if _under(p, n)), key=len, default=None)
        now = _nfc(p if top is None else os.path.join(self.follow(top).stored, os.path.relpath(p, top)))
        return now != _nfc(pl.stored) and self.G.folded(now) == self.G.folded(pl.stored)

    def state(self):
        """What an answer about a file rests on beside the folder it lies in, as one SHA-256: the rules, where each
        place they name lies, and where the deny list's links lead, all as they were when this was made. While it's the
        same and the folder gets what it got, so does each name in it."""
        named = self._naming + (self._roots + self._out if self.old else self._rows)
        places = self._own + [pl for _x, pl in named] + ([] if self.old else self._defaults)
        return hashlib.sha256(json.dumps(
            [fingerprint(self.s), self.s.id_roots, sorted(self._linked),
             [(pl.path, pl.real, pl.stored, pl.kind, pl.refused) for pl in places]]
        ).encode("utf-8", "surrogatepass")).hexdigest()

    def look_again(self, path):
        """Forget whether `path` and each folder above it holds a marker file, so that the next question about it finds
        one put there since. (That each folder is still the one it was is looked up at every question anyway.)"""
        for top in {path, self.place(path).stored}:      # as asked, and as the disk stores it
            for d in _ups(top):
                if d in self._errors:                    # the guard's reason may be missing because of it
                    self._why.pop(d, None)
                for kept in (self._marks, self._kept, self._errors):
                    kept.pop(d, None)

    # -------------------------------------------------------------- settings, walks, what's wrong

    def patterns_at(self, path):
        """[(pattern, Row)] of the skip patterns that count at `path`; Row is None for one that counts everywhere."""
        if self.old:
            return []
        return [(p, None) for p in self.s.patterns] + [
            (p, r) for _d, g in self._chain(self.place(path)) for r in g.rows for p in r.skip]

    def starts(self):
        """[Start] where a walk begins: every indexed row no other one's walk reaches, and every one whose folder isn't
        there (its documents are kept). `missing` says that there is nothing to walk now, and `reason` why, when the
        disk doesn't say whether the folder is there: its documents are kept either way. A row that is refused, or
        whose folder a marker file leaves out, isn't one: problems() names it. An older profile: its roots in their
        order, without those an earlier one reads whole; one that is a file has nothing to walk."""
        out = []
        if self.old:
            for i, (row, r) in enumerate(self._roots):
                if not any(_under(r.path, b.path) or _under(_nfc(r.real), _nfc(b.real)) for _x, b in self._roots[:i]):
                    out.append(self._start(row, r))
            return out
        places = []
        for row, pl in self._rows:
            if not row.index or any(self._same(pl.stored, pl.key, q) for _x, q in places):
                continue
            a = self.read(self._itself(pl), is_dir=True)
            if not a.known or a.yes:
                places.append((row, pl))
        for row, pl in places:
            if not any(q is not pl and self._holds(q, pl) and self._reaches(q, pl) for _x, q in places):
                out.append(self._start(row, pl))
        return out

    def _start(self, row, pl):
        why = self._unsure(pl, True)
        return Start(row, pl.path, pl.real, pl.kind != "dir" or why is not None, why)

    def _itself(self, pl):
        """A followed Place as one asked for by where it is."""
        if pl.refused or not self.disk:
            return pl
        out = Place(pl.stored, pl.real, pl.raw, None)
        out.key, out.kind, out.error = pl.key, pl.kind, pl.error
        return out

    def _reaches(self, top, pl):
        """True when the walk of the folder `top` comes to the folder `pl` below it: every folder on the way is
        entered, is downloaded and can be listed, and lies on one volume."""
        rest = self._rest(pl, top)
        d = top.stored
        for x in rest.split("/"):
            d = os.path.join(d, x)
            a = self.read(d, is_dir=True)
            if not a.known or not a.yes:
                return False
        if not self.disk or top.key is None:
            return not self.disk
        return self.G.link_target_stop(os.path.join(top.stored, rest, "x"), top.stored, top.key[0]) is None

    def problems(self):
        """[Problem] of the rows of `locations`: an indexed one that is refused (DENIED, OWN_FOLDER, or FILE_ROW, whose
        `folder` is the one it's in) or left out by a marker file (MARKER, in `folder`); a left-out one the guard
        refuses to look at (DENIED), which counts by its path alone, so what a link there leads to, or another name of
        a file there, isn't left out by it; an exclude.paths entry in one of macOS's own spellings (DENIED too), which
        leaves its place out while that is there; a left-out file that has other names, which it leaves out as
        well (HARD_LINK); and any row whose place isn't there (MISSING) or can't be looked at now (CANT_TELL, by
        `reason`). An older profile's roots and exclusions likewise."""
        rows = self._roots + self._out if self.old else self._rows
        out = list(self._refused)
        for row, pl in rows:
            no = _system_spelling(row.path) or pl.refused
            why = None if no else self._unsure(pl, True)
            if no:
                out.append(Problem(row, DENIED, None, no))
            elif why:
                out.append(Problem(row, CANT_TELL, None, why))
            elif pl.kind is None and self.disk:
                out.append(Problem(row, MISSING, None, None))
            elif row.index and pl.kind != "dir" and self.disk:
                out.append(Problem(row, FILE_ROW, os.path.dirname(pl.stored), None))
            elif row.index and self._marked(pl.stored):
                out.append(Problem(row, MARKER, self._marked(pl.stored), None))
            elif row.index is False and pl.kind == "file" and getattr(_look(pl.real)[0], "st_nlink", 1) > 1:
                out.append(Problem(row, HARD_LINK, None, None))
        return out


# ------------------------------------------------------------------ the move, and the way back

def moved(s, keep=()):
    """An older profile's folders as rows: Moved(settings, inside, dropped). Every root gets an indexed row and every
    exclude.paths entry a left-out one; the whole list of roots names the documents from then on. Places are told by
    the disk. A root inside a place that is left out isn't read by 0.1.6, so it gets no row: `inside` names each such
    pair (root, exclusion), and a root in `keep` gets one. `dropped` holds roots that can't be rows, a file or a
    denied place, neither of which 0.1.6 reads; a place listed twice gets one row. An exclusion in one of macOS's own
    spellings gets its place's usual path or, when nothing is there and it leaves nothing out, is in `dropped`."""
    r = Rules(s)
    if not r.old:
        return Moved(s, (), ())
    rows, inside, dropped, seen, keep = [], [], [], [], {_norm(k) for k in keep}
    for row, pl in r._roots:
        if r._refuses(row, pl) is not None:
            dropped.append(row.path)
            continue
        if any(r._same(pl.stored, pl.key, q) for q in seen):
            continue
        out = next((e for e, q in r._out if r._holds(q, pl)), None)
        if out is None:                                  # typed through a link that lies in a left-out place
            a = r._old_out(pl)
            out = a.row if a is not None and a.rule == LEFT_OUT else None
        if out is not None:
            same = any(r._same(pl.stored, pl.key, q) for _e, q in r._out)
            if not same:
                inside.append((row.path, out.path))
            if same or row.path not in keep:
                continue
        seen.append(pl)
        rows.append(row._replace(source="locations"))
    for e in s.exclude:
        p = _usual(e) if _system_spelling(e) else e
        if _system_spelling(p):
            dropped.append(e)
        else:
            rows.append(Row(p, False, (), p, "locations"))
    return Moved(s._replace(rows=tuple(rows), roots=(), exclude=(), id_roots=s.roots), tuple(inside), tuple(dropped))


def store_places():
    """((kind, path), ...) of every place the Notes and Reminders readers copy from, for left_out() and difference()."""
    from hayfind import common
    from hayfind.readers import apple
    notes, reminders = [str(common.NOTES_DB)], str(apple.reminders_dir())
    if str(apple.notes_source()) not in notes:
        notes.append(str(apple.notes_source()))
    return tuple((APPS["apple_notes"][0], p) for p in notes) + ((APPS["apple_reminders"][0], reminders),)


def old_keys(s, forgotten=()):
    """Today's list for 0.1.6, which then reads nothing these rules leave out by a row: OldKeys(keys, only_old), two
    dicts of dotted profile keys. `keys` is what to write. `roots` is the naming list in its order and spelling, so ids
    stay, then every indexed folder none of it reads; `exclude.paths` every left-out row and each default skip inside a
    folder that is read. A folder of that list that isn't read any more is left out of `roots`: an exclusion for it
    would have 0.1.6 delete what is indexed inside it. Only the first one stays, with an exclusion, since the others'
    names hang on it, unless something indexed lies inside it, or conversations or a plug-in's documents that these
    rules don't leave out: 0.1.6 would delete those too, and a conversation whose transcript is gone can't be read
    again. When the first one goes, 0.1.6 gives the files that were named by it new names. A place indexed inside a
    left-out one, and patterns, can't be said.

    `forgotten` are the names (documents.path) of the files the person has forgotten. 0.1.6 knows such a file by its
    name, so each one it would read under a new name is an exclusion as well, or it would come back.

    0.1.6 applies an exclusion to every source: with a row for the whole home folder, ~/Library would take the Notes
    and Reminders 0.1.6 has indexed out of its index, and the conversations when their folder is kept there. So where
    one of APPS is on, its place isn't left out by these rules, or something inside it is brought back, and an
    exclusion holds it all the same, its switch is there too, false: 0.1.6 then keeps what it has and reads nothing new
    of that app. No switch is set for plug-ins.

    `only_old` holds the part of `keys` that no row says and that is set for 0.1.6 alone, for whoever comes forward
    again to take out: roots without an indexed row, exclusions without a left-out one, and the switches."""
    if s.rows is None:
        return OldKeys({"roots": list(s.roots), "exclude.paths": list(s.exclude)}, {})
    r = Rules(s._replace(marker=None))                   # 0.1.6 finds a marker file itself, and it may go again
    judge, out, ex, read = Rules(s), [], [], []
    for row, _pl in r._rows:
        if row.index is False and row.path not in ex:
            ex.append(row.path)
    own, mine = len(ex), [q for row, q in r._rows if row.index]
    for i, (path, pl) in enumerate(r._naming):
        a = r.read(r._itself(pl), is_dir=True)
        if a.rule == DENIED and out:
            continue                                     # 0.1.6 stops at a denied root
        if a.yes if a.known else any(r._holds(q, pl) for q in mine):
            read.append(pl)
        elif i or any(r._holds(pl, q) for q in mine) or path not in ex and _takes_others(r, judge, path, pl):
            continue
        elif path not in ex:
            ex.append(path)
        out.append(path)
    for row, pl in r._rows:
        if row.index and row.path not in out and not any(r._holds(q, pl) for q in read):
            out.append(row.path)
            read.append(pl)
    ex += [d.path for d in r._defaults if d.path not in ex and any(r._holds(q, d) for q in read)
           and r.read(r._itself(d), is_dir=True).rule == DEFAULT_SKIP]
    ex += _renamed(r, out, ex, forgotten)
    keys = {"roots": out, "exclude.paths": ex}
    only = {"roots": [p for p in out if not any(r._same(q.stored, q.key, r._follow(p)) for q in mine)],
            "exclude.paths": ex[own:]}
    older = _older(r, out, ex)
    for app in s.apps:
        kind = APPS[app][0]
        places = [p for k, p in store_places() if k == kind] or _reader_places(kind)
        if any(_is_out(older, p) for p in places) and not any(_is_out(judge, p, mine) for p in places):
            keys["sources." + app] = only["sources." + app] = False
    return OldKeys(keys, {k: v for k, v in only.items() if v != []})


def _reader_places(kind):
    """The places that the reader of `kind`, a conversation's or a plug-in's, reads."""
    from hayfind import common
    return [os.path.expanduser(str(p)) for p in common.ROOTS.get(kind, ())]


def _older(r, roots, exclude):
    """0.1.6's rules with these two lists."""
    return Rules(r.s._replace(rows=None, roots=_paths(roots, str), exclude=_paths(exclude, str)))


def _is_out(rules, path, inside=()):
    """True when `rules` leave `path` out for certain and hold none of the Places `inside` in it."""
    a = rules.left_out(path)
    return bool(a.known and a.yes) and not any(rules._holds(rules.follow(path), q) for q in inside)


def _takes_others(r, judge, path, pl):
    """True when an exclusion for the folder `path`, whose Place is `pl`, would have 0.1.6 delete conversations or a
    plug-in's documents that the Rules `judge` don't leave out. Notes and Reminders have their switches."""
    from hayfind import common
    older = _older(r, (path,), (path,))
    places = [p for kind in common.ROOTS if kind not in (FILE, APPS["apple_notes"][0], APPS["apple_reminders"][0])
              for p in _reader_places(kind)]
    return any(_is_out(older, p) and not _is_out(judge, p) for p in places) or (
        any(r._holds(r.follow(p), pl) for p in places) and not _is_out(judge, path))


def _renamed(r, roots, exclude, forgotten):
    """The paths of the files `forgotten` (names) that 0.1.6, with these keys, would read under a name not among
    them."""
    names = {_nfc(n) for n in forgotten}
    if not names:
        return []
    old, out = _older(r, roots, exclude), []
    for p in sorted({r.where(n) for n in names} - {None}):
        pl = old.place(p)
        a, told = old._read_names(p, pl, False)
        if (not a.known or a.yes) and not names.issuperset(told()) and p not in exclude:
            out.append(p)
    return out


def difference(old, new, items):
    """[Change] for every document that the Rules `old` and `new` read, name or leave out differently, in the order
    given. An item is a file's path, or (kind, path) for a document of another source: its kind and the place it comes
    from (a conversation's file, a store of store_places(), a plug-in's file). read() decides about a file, left_out()
    about everything else. A file that stays under one of its two names is a Change too: the other goes. Can't tell is
    an answer of its own here, and differs from yes and no. One document is one Change, however many of its names or
    spellings are asked; two names of one file on the disk (hard links) are two documents."""
    out, told = [], set()
    for item in items:
        kind, path = (FILE, item) if isinstance(item, (str, Place)) else item
        pl = new.place(path)
        if kind == FILE:
            q = old.place(path)
            (a, m), (b, n) = old._read_names(path, q, q.kind == "dir"), new._read_names(path, pl, pl.kind == "dir")
            m, n = m(), n()
        else:
            a, b, m, n = old.left_out(path), new.left_out(path), (), ()
        if (a._yes, m) == (b._yes, n) or (kind, new._told(pl)) in told:
            continue
        told.add((kind, new._told(pl)))
        out.append(Change(kind, path, a, b, m, n))
    return out
