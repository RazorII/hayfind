"""asked_link.py: what the search server tells an app that names a file or folder by its full path: the links that open
it and where it is, in words, or one refusal (the op `link`; docs/contracts.md 3.2).

An app hands in any path or name it likes, so the answer may tell nothing about a file hayfind hasn't seen:

  * Nothing is asked of the disk about the path. It is brought into one form as text (`~`, letter case and Unicode form,
    `//`, /System/Volumes/Data) and looked up in the index and in the list of names (readers.names).
  * REFUSED is the answer to every path that gets none: a file that isn't there, one hayfind hasn't seen, one that is
    left out, denied or forgotten, one of an app that's off, a path with `..` in it. It says nothing of why. look() does
    the same steps for each of them and decides at the end.
  * What the index holds isn't enough: the rules in force now have to say yes too (locations.Rules without the disk), or
    a file somebody has just left out would be told until the clean-up has removed it.

A file in an archive has the archive's links, and `inside` says which it is. It's asked for by its name alone, or by the
archive's path with its name in there behind it. A file on the disk goes before it, and one name two of them have is
refused like any other.

A folder in iCloud Drive has a link for an iPhone when something hayfind may name now is in it, and hayfind reads that
folder itself: one above all the indexed ones is refused. No folder has a link for this Mac: a click on one that is a
program would start it.

stdlib only. The guard is loaded with the first request, never at the server's start.
"""
from __future__ import annotations

import bisect
import itertools
import json
import os
import unicodedata
from array import array

from hayfind import common as C
from hayfind import file_links as FL
from hayfind import members
from hayfind import mentions
from hayfind.denylist import folded

LONGEST = 4096                 # characters of a path
MOST_ASKED = 100               # files of one folder asked about, till one may be named
MAC_ONLY = "[Mac only]"
SAME_NAME = 4                  # files of one name that are asked about, always so many; a name more files have means none

REFUSED = {"ok": False, "error": "refused"}
BAD = {"ok": False, "error": "bad-request",
       "detail": "link takes a file's name, or a file's or folder's full path, starting with / or ~"}


def refused():
    return dict(REFUSED)


def well_formed(path):
    """Whether `path` is a full path or a name at all; else the answer is BAD, which only says how one is written."""
    return isinstance(path, str) and len(path) <= LONGEST and (path.startswith(("/", "~/")) or path == "~" or _named(
        path)) and not any(unicodedata.category(c) in ("Cc", "Cs") for c in path)


def _named(path):
    """Whether `path` is a file's name alone. One that starts with ~ is another person's home folder to a shell."""
    return bool(path.strip()) and "/" not in path and not path.startswith("~")


def _one_form(path):
    """The absolute path `path` names, in NFC, without `//`, a `.` and the data volume's prefix; None for one with `..`
    in it. By its text alone."""
    from hayfind import config, guard
    path = C.nfc(config.expand(path))
    parts = [x for x in path.split("/") if x not in ("", ".")]
    if not path.startswith("/") or ".." in parts:
        return None
    return guard._without_data_volume("/" + "/".join(parts))

# ------------------------------------------------------------------ the folders that hold something


_held = (None, None)           # (mentions._files' hashes they were made with, (hashes, refs)): one server's


def _folders(db, files):
    """Two arrays, as mentions._files gives them: the sorted hashes of the folded path of every folder that holds a file
    of the index or of the list of names, at any depth, and for each a row that lies in it. Made again when `files` (a
    mentions.Lookup) has other arrays, which it has once the index moved on."""
    global _held
    from hayfind.readers import names
    if not files.on:
        return (), ()
    kept = _held
    if kept[0] is files._hashes:
        return kept[1]
    seen, rows, whole = set(), [], files.paths.whole

    def add(folder, ref):
        while folder and folder not in seen:
            seen.add(folder)
            rows.append((hash(folded(folder)), ref))
            folder = os.path.dirname(folder) if folder != "/" else ""
    for i, p in db.execute("SELECT rowid, path FROM documents WHERE " + mentions._FILE):
        add(os.path.dirname(whole(p)), i)
    for i, f in names.places(db):
        add(whole(f).rstrip("/") or "/", -1 - i)
    rows.sort()
    got = array("q", [h for h, _i in rows]), array("q", [i for _h, i in rows])
    _held = (files._hashes, got)
    return got


def _spelled(db, asked, held, whole):
    """The folder at the folded path of `asked`, as the index spells it, or None. Of two that differ only in letter case
    the one spelled as asked."""
    from hayfind.readers import names
    hashes, refs = held
    want, n, out = folded(asked), asked.count("/") + 1, set()
    h = hash(want)
    for i in range(bisect.bisect_left(hashes, h), len(hashes)):
        if hashes[i] != h:
            break
        if refs[i] >= 0:
            r = db.execute("SELECT path FROM documents WHERE rowid=? AND source='file'", (refs[i],)).fetchone()
            path = r[0] if r else None
        else:
            path = names.place_of(db, -1 - refs[i])
        folder = "/".join(whole(path).split("/")[:n]) if path else ""
        if folded(folder) == want:
            out.add(folder)
    return asked if asked in out else out.pop() if len(out) == 1 else None


def _inside(db, folder, paths, listed):
    """The files at any depth of `folder`, each a mentions.File, those of the index first. A file under the first folder
    is stored without that folder's path."""
    from hayfind.readers import names
    first, below = paths.first.rstrip("/"), folder.rstrip("/") + "/"
    forms = [below]
    if first and below.startswith(first + "/"):
        forms.append(below[len(first) + 1:])
    elif first and first.startswith(below):
        forms.append("")
    for form in forms:
        low = "file:" + form
        for d, p in db.execute("SELECT doc_id, path FROM documents WHERE doc_id >= ? AND doc_id < ? AND %s" % mentions._FILE,
                               (low, low[:-1] + chr(ord(low[-1]) + 1))):
            if p and (form or not p.startswith("/")):
                yield mentions.File(p, d, None)
    for form in forms:
        for some in names.below(db, form):
            listed.ask(db, [n.path for n in some])
            for n in some:
                yield mentions.File(n.path, None, n)

# ------------------------------------------------------------------ the files in archives


_packed = (None, None)         # as _held: the hashes of the names alone of the files in archives, and their rows


def _in_archives(db, files, asked, most):
    """[File] in archives that are called `asked`, or are at the whole path `asked` when it is one: `most` at most, and
    [None, None] where too many have the name (mentions._find)."""
    global _packed
    if not files.on:
        return []
    if _packed[0] is not files._hashes:
        rows = sorted((hash(folded(d.rpartition("/")[2])), i) for i, d in _all_packed(db))
        _packed = (files._hashes, (array("q", [h for h, _i in rows]), array("q", [i for _h, i in rows])))
    hashes, refs = _packed[1]
    want, out = folded(asked), []
    h = hash(want.rpartition("/")[2])
    low = bisect.bisect_left(hashes, h)
    for n, i in enumerate(range(low, bisect.bisect_right(hashes, h))):
        if n >= mentions.MANY:
            return [None, None]
        r = db.execute("SELECT doc_id, path FROM documents WHERE rowid=? AND source='file'", (refs[i],)).fetchone()
        if r is None or not r[1] or not members.is_member(r[0]):
            continue
        name = members.shown(r[0], files.paths.whole(r[1])) if "/" in asked else members.inner(r[0]).rpartition("/")[2]
        if folded(name) == want:
            out.append(mentions.File(r[1], r[0], None))
            if len(out) == most:
                break
    return out


def _all_packed(db):
    for i, d in db.execute("SELECT rowid, doc_id FROM documents WHERE source='file' AND instr(doc_id, ?) > 0",
                           (members.SEP,)):
        yield i, members.inner(d)


# ------------------------------------------------------------------ may it be named now


class _May(object):
    """Whether a file or folder may be named to the asker now: by the apps that are off, by what was forgotten and by
    the rules. None of it asks the disk about the path. A folder of the profile's can be a link (~/Dropbox): the last run
    of the index job stored where each leads, and the rules have to say yes to every path of a place they know. While a
    folder is left out that no run has looked at, nothing may be named. `forgotten`: a names._Forgotten of this index
    that a search has made already."""

    def __init__(self, db, off, whole, forgotten=None):
        from hayfind.readers import names
        self.db, self.off, self.whole = db, off, whole
        self.rules = FL.rules(db)
        self.forgotten = forgotten or names._Forgotten(db)
        self._listed = None
        self.links = db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='link_targets'").fetchone()

    @property
    def listed(self):
        """names.Listed(), made when it's asked for: it loads the profile."""
        from hayfind.readers import names
        self._listed = self._listed or names.Listed()
        return self._listed

    def path(self, path, stored=None, folder=False):
        """By the rules and what was forgotten. `stored`: the path as documents.path has it."""
        paths = self.rules.spellings(path)
        yes = [not self.forgotten(paths + ([stored] if stored else []))]
        yes.append(FL.reads(self.rules, path, folder))
        return all(yes)

    def ends(self, f):
        """The path of a mentions.File, and what it leads to when it is read through a link. Of one whose name or folder
        held a secret the folder is asked about."""
        path = f.path or f.name and os.path.join(f.name.where, f.name.name) or "/"
        yes = [self.path(self.whole(path), path, f.name is not None and f.name.kind == "package")]
        to = self.links and self.db.execute("SELECT target FROM link_targets WHERE doc_id=?",
                                            (members.archive_of(f.doc_id or "file:" + path),)).fetchone()
        yes.append(not to or self.path(to[0]))
        return all(yes)

    def inside(self, path, doc_id):
        """Whether the rules let a file in an archive be named by its name in there; True for any other."""
        from hayfind.locations import CantTell
        try:
            return self.rules.left_inside(self.whole(path), doc_id) is None
        except (OSError, ValueError, RecursionError, self.rules.G.Refused, CantTell):
            return False

    def file(self, f, asked=False):
        """A mentions.File. A file that is gone is none, and one read through a link has to be allowed at both ends.
        Each question is asked whatever the one before it answered."""
        from hayfind import sources as S
        path, listed = f.path or "/", self.listed        # None: its name or folder held a secret
        doc = f.doc_id or "file:" + path
        yes = [f.path is not None, self.ends(f), self.inside(path, doc)]
        state = self.db.execute("SELECT state FROM documents WHERE doc_id=?", (doc,)).fetchone()
        seen = not S.hidden(self.db, doc, self.off)      # of a document; a name is there while the files are on
        yes.append(f.name is not None or seen and state is not None and state[0] != "missing")
        if asked:
            listed.ask(self.db, [path])
        yes.append(f.name is None or listed(path))
        return all(yes)

# ------------------------------------------------------------------ the answer


def look(db, path, off):
    """The answer to a well formed `path`, or to a file's name alone, which is answered when only one file has it:
    {"ok", "link", "mac_link", "where", "note", "file"}, and "inside" for a file in an archive, or REFUSED. `off`: the
    apps that are off (sources.off_sources). `file` is what a plug-in's link hook is asked with, None for a folder."""
    files = mentions.Lookup(db)
    whole = files.paths.whole
    if _named(path):
        return _look_for_name(db, path, _May(db, off, whole), files)
    form = _one_form(path)
    asked = form or "/"                                  # `..` goes the way of every other path, and "/" has no link
    f = files.one(asked, by_end=False)
    may = _May(db, off, whole)
    packed = _pick(_in_archives(db, files, whole(files.paths.id(asked)), SAME_NAME + 1), may)
    held = _folders(db, files)
    # the index has one of a folder's paths, or its files stand under more than one
    folders = [x for x in [_spelled(db, p, held, whole) for p in may.rules.spellings(asked)] if x is not None]
    folder = folders[0] if folders else None
    # what isn't there is asked about as well: the way through here says nothing of what was found
    file_ok = may.file(f or mentions.File(asked, None, None), asked=True)
    folder_ok = may.path(folder or asked, folder=True)
    if form and f is not None:
        if file_ok:
            return _told_file(db, files, f)
    elif form and packed:
        return _told_file(db, files, packed)
    elif form and folder is not None and folder_ok:
        inside = itertools.chain.from_iterable(_inside(db, x, files.paths, may.listed) for x in dict.fromkeys(folders))
        if any(may.file(x) for x in itertools.islice(inside, MOST_ASKED)):
            place = FL.of(folder, FL.synced(db))
            return _told(db, place["where"], place["link"], folder)
    return refused()


def _look_for_name(db, name, may, files):
    """The answer for a name alone. Only files that may be named count, so another one of that name shows in nothing:
    neither in a refusal nor in how many files are asked about. One in an archive counts when none on the disk does."""
    loose = _pick(files.called(name, SAME_NAME + 1), may)
    packed = _pick(_in_archives(db, files, C.nfc(name), SAME_NAME + 1), may)
    f = packed if loose is None else loose
    return _told_file(db, files, f) if f else refused()


def _pick(held, may):
    """Of the files of one name the one that may be named: None when there is none, False when there are more, or more
    than are asked about."""
    asked = (held + [None] * SAME_NAME)[:SAME_NAME]
    yes = [f for f in asked if may.file(f or mentions.File("/", None, None), asked=True) and f is not None]
    return False if len(held) > SAME_NAME or len(yes) > 1 else yes[0] if yes else None


def _told_file(db, files, f):
    place = files.place(f)
    out = _told(db, place["where"], place["link"], files.paths.whole(f.path), f, place["mac_link"])
    if out["ok"] and members.is_member(f.doc_id or ""):
        out[FL.INSIDE] = members.inner(f.doc_id)
    return out


def _told(db, where, link, path, f=None, mac=None):
    """The answer for a place and the links file_links gave. The note says that the file isn't in iCloud Drive, so an
    iPhone has no link, whether or not this Mac has one; one there whose link would be too long has none and no note."""
    if not where:
        return refused()
    note = None
    if link is None:
        cloud = (where + FL.SEP).startswith(FL.IN_CLOUD + FL.SEP)
        note = None if cloud and not FL._stays(os.path.basename(path)) else MAC_ONLY
    out = {"ok": True, "link": link, "mac_link": mac, "where": where, "note": note, "file": None}
    if f is not None:
        out["file"] = _for_hooks(db, path, f)
    return out


def _for_hooks(db, path, f):
    """The file as a search's result names it, for links.for_answer."""
    from hayfind import results as RS
    doc = f.doc_id or "file:" + f.path
    out = {"source": "file", "doc_id": doc, "path": f.path, "full_path": path}
    row = db.execute("SELECT extra FROM documents WHERE doc_id=?", (doc,)).fetchone()
    try:
        extra = json.loads((row and row[0]) or "{}")
    except ValueError:
        extra = {}
    field, obj = RS.source_object(db, doc, "file", extra)
    if field and field not in out:
        out[field] = obj
    return out
