"""A folder that was renamed or moved (`hayfind locations move OLD NEW`): what hayfind stored under its old path is
carried over to the new one, so that its marks, and what the person told hayfind to forget, go along.

documents.path, and the document's id made from it, name a file from the first folder of the naming list on, or by its
whole path (locations.Rules.id). When the first folder itself moves, the names of its documents stay as they are; in
any other folder the path is part of the name, and it changes. What changes: Names.

The steps of a move, all while no collect, page fetch or `forget` can run:
  journal   settings/move.json says what moves where, before anything else is written
  profile   the rows, the naming list and order.first get the new path, in one write
  index     one transaction over index.db: documents, what was forgotten, the list of file names and the rest
  marks     log.db: outcomes, opened documents and what searches showed
  others    derived.db, the numbers of facts.py, the file for going back to 0.1.6, and settings/moves.json
  end       the journal goes
A process that is stopped leaves the journal, and whoever takes the collect lock next finishes the move before it does
anything else (finish(), from removal.make_way, removal.tidy and collect._run): with the new path in the profile and
the old one in the index, a collect would take every one of the folder's documents for left out. Each step can be done
twice. Stopped before the profile was written, nothing has happened, and the journal is dropped: the profile's digest
of before, in the journal, tells (_written). One that doesn't fit this profile and its index is put aside (_aside)."""
import collections
import contextlib
import json
import os
import re
import shutil
import sqlite3
import sys
import uuid

from hayfind import common as C
from hayfind import config, denylist, members, profile_store

JOURNAL, MOVES, ASIDE = "move.json", "moves.json", "move-set-aside.json"               # in settings/
MARK = "moved"                                           # meta: the journal whose names the index has
PAST = "moved_folders"                                   # meta: moves an entry forgotten without its path came through
WHO = "hayfind locations move"
_DATA = "/System/Volumes/Data"


class Unfinished(OSError):
    """A move that was begun can't be finished now. Nothing may be collected, forgotten or taken out before it is."""


class Unfit(Unfinished):
    """The journal isn't one hayfind writes."""


# ------------------------------------------------------------------ the names

def _parts(p):
    p = C.nfc(p)
    if p.startswith(_DATA + "/"):
        p = p[len(_DATA):]
    return [x for x in p.split("/") if x]


def _below(p, base, fold):
    """The parts of `p` after `base` when it's that path or lies below it, else None."""
    a, b = _parts(p), _parts(base)
    if len(a) < len(b):
        return None
    same = denylist.folded if fold else C.nfc
    return a[len(b):] if all(same(x) == same(y) for x, y in zip(a, b)) else None


class Names(object):
    """What the journal `j` makes of a documents.path and of a whole path. It asks no disk, so that it says the same
    whenever a move is finished. A name it doesn't concern comes back as it is, and so does one it made. Letter case
    counts by each volume's own rule: j["old_fold"] where the folder was, j["fold"] where it is."""

    def __init__(self, j):
        self.j, self.fold, self.skip = j, j["fold"], set(j["skip"])
        # folders with nothing of the move in them; a name that could be the moved folder itself is always looked at
        self._out, self._own = set(), {denylist.folded(os.path.basename(p.rstrip("/"))) for p in j["old"] + [
            j["new"]] + [x for x, _stored in j["before"] + j["after"]]}

    def path(self, p):
        """The whole path `p` as it is after the move."""
        for old in self.j["old"]:
            rest = _below(p, old, self.j["old_fold"])
            if rest is not None:
                return "/".join([self.j["new"].rstrip("/")] + rest)
        return p

    def whole(self, name):
        """The whole path of a documents.path that the move gave a new place, else None. One that was read at the new
        place already, by another row, counts too: the folder may have got another name for it."""
        folder, last = os.path.split(name)
        if folder in self._out and denylist.folded(last) not in self._own:
            return None
        to = self._whole(name)
        if to is None and folder not in self._out and self._whole(os.path.join(folder, "\0")) is None:
            self._out.add(folder)
        return to

    def _whole(self, name):
        before = self.j["before"]
        ways = [name] if name.startswith("/") else [os.path.join(before[0][1], name)] if before else []
        for spelled, stored in before + self.j["after"] if name.startswith("/") else ():
            rest = _below(name, spelled, self.j["old_fold"])
            if rest is not None:
                ways.append("/".join([stored.rstrip("/")] + rest))
        for p in ways:
            to = self.path(p)
            if to != p:
                return to
        return next((p for p in ways if _below(p, self.j["new"], self.fold) is not None), None)

    def old_place(self, name):
        """The whole path a document of the first folder had, which is named without it. None for any other."""
        before = self.j["before"]
        if name.startswith("/") or not before:
            return None
        p = os.path.join(before[0][1], name)
        return C.nfc(p) if self.path(p) != p else None

    def __call__(self, name):
        to = self.whole(name)
        return name if to is None else self._named(to)

    def _named(self, p):
        """As locations.Rules.id names a file at the whole path `p`, by the naming list after the move."""
        for i, (spelled, stored) in enumerate(self.j["after"]):
            rest = _below(p, stored, self.fold)
            if rest is None or any(x.startswith(".") for x in rest) or any(denylist.folded(x) in self.skip
                                                                          for x in rest[:-1]):
                continue
            if not i:
                return "/".join(rest)
            return C.nfc("/".join([spelled.rstrip("/")] + rest))
        return C.nfc(p)

    def doc(self, doc_id):
        """The id of a document after the move, a file in an archive going with it; any other text comes back as it is."""
        whole = members.archive_of(doc_id)
        return "file:" + self(whole[len("file:"):]) + doc_id[len(whole):] if doc_id.startswith("file:") else doc_id


def back(j):
    """The journal of the way back."""
    return dict(j, old=[j["new"]], new=j["old"][0], before=j["after"], after=j["before"], gone=j["come"],
                come=j["gone"], fold=j["old_fold"], old_fold=j["fold"])


def now_called(j, name):
    """What a path or a document's id of before the move `j` is called after it: [names], none when it stays."""
    name = C.nfc(name.strip())
    whole = members.archive_of(name)
    p = whole[len("file:"):] if name.startswith("file:") else os.path.expanduser(name)
    to = Names(j)
    return [x + name[len(whole):] for x in collections.OrderedDict.fromkeys((to(p), to.path(p))) if x != p]


def _shut(to, forgotten):
    """A function that says of a documents.path in the moved folder, by its old or its new name, whether the person had
    hayfind forget it there: by its own path, or by that of a package it lies in."""
    same = denylist.folded if to.fold else C.nfc
    paths = {same(q) for q in (to.whole(p) for p in forgotten) if q is not None}

    def shut(name):
        q = to.whole(name) if paths else None
        q = None if q is None else same(q)
        while q and q not in paths:
            q = q.rpartition("/")[0]
        return bool(q)
    return shut


Held = collections.namedtuple("Held", "places again more known shut inside")


def holds(j):
    """What the index has of the moved folder, as Held. places: the whole paths of its documents after the move, without
    the `shut` ones, which go because the person had hayfind forget something at that place. again: whether any gets
    another name. more: whether anything else is stored under a name that changes. known: whether there is anything at
    all. inside: {a place: how many files of the archive there are documents of their own}. Reads the index only."""
    if not C.P.index_db.exists():
        return Held([], False, False, False, 0, {})
    from hayfind.readers import names as N
    to = Names(j)
    with contextlib.closing(C.open_index(readonly=True)) as db:
        names = [p for (p,) in db.execute("SELECT DISTINCT path FROM documents WHERE source='file'") if p]
        was, apart = set(), set()                        # `apart`: archives with a file in them that was forgotten
        for p, d in db.execute("SELECT path, doc_id FROM forgotten"):
            if p:
                was.add(p)
            elif members.is_member(d or ""):
                apart.add(members.archive_of(d)[len("file:"):])
        inside, listed = {}, []
        with contextlib.suppress(sqlite3.Error):         # an index no run has opened yet has no such table
            inside = dict(db.execute("SELECT d.path, count(*) FROM members m JOIN documents d ON d.doc_id=m.archive "
                                     "GROUP BY m.archive"))
        with contextlib.suppress(sqlite3.Error):         # a list nobody can read is made again by the next run
            listed = [N._told(x) for x in (N.Row(*r) for r in (db.execute("SELECT %s FROM names n" % N._COLS)
                                                              if N._there(db) else ())) if x.withheld != N.KEY_ONLY]
    shut = _shut(to, was)
    mine = [p for p in names if to.whole(p) is not None]
    stay = [p for p in mine if not shut(p)]
    news = [p for p in was if to.whole(p) is not None]
    places = collections.OrderedDict.fromkeys(to.whole(p) for p in stay)       # once for a file read at both places
    return Held(list(places), any(to(p) != p for p in stay),
                any(to(p) != p and to(p) not in was for p in news) or any(to(p) != p for p in listed) or any(
                    shut(p) or to(p) != p for p in mine) or any(to(p) != p for p in apart),
                bool(mine or news) or any(to.whole(p) is not None for p in list(apart) + list(listed)),
                len(mine) - len(stay), {to.whole(p): inside[p] for p in stay if p in inside})


def journal(old, new, before, after, fold, old_fold, skip, was, now, rows=(), drives=()):
    """What a move writes down first. `old`: the whole paths the folder had, `new` the one it has. `before` and `after`:
    [[as the profile spells it, as the disk does], ...] of the naming list. `fold` and `old_fold`: whether letter case
    makes no other name on the volume of `new` and of `old`. `was` and `now`: the profile's folders. `rows`: the rows'
    paths [before, after]. `drives`: what files._Drives holds of those that are a drive's own top now. "stamp" is the
    digest of the profile before the move, None when it isn't written: carry()."""
    return {"v": 1, "id": uuid.uuid4().hex, "at": C.now_iso(), "old": list(old), "new": new, "before": before,
            "after": after, "fold": bool(fold), "old_fold": bool(old_fold), "stamp": None,
            "rows": [list(x) for x in rows], "skip": sorted(denylist.folded(x) for x in skip),
            "drives": sorted(set(drives)), "gone": sorted(set(was) - set(now)), "come": sorted(set(now) - set(was))}


def folders_of(data):
    """The paths the profile's object names its folders by, as they're spelled there, in either form of the list."""
    rows = [r.get("path") for r in data.get("locations") or () if isinstance(r, dict)]
    out = data.get("exclude")
    return [p for p in rows + list(data.get("id_roots") or ()) + list(data.get("roots") or ()) + list(
        (out.get("paths") if isinstance(out, dict) else None) or ()) if isinstance(p, str)]


# ------------------------------------------------------------------ the journal

def _file(name):
    return os.path.join(profile_store.folder(None, None, make=False), name)


def pending():
    """The journal of a move that isn't finished, or None. Unfinished when there is one that can't be read now or that a
    newer version wrote: then nobody knows what the index's names stand for. Unfit when it isn't a journal at all."""
    try:
        blob = profile_store._bytes(_file(JOURNAL))
    except OSError as e:
        raise Unfinished(_text(type(e).__name__)) from None
    if blob is None:
        return None
    try:
        j = json.loads(blob.decode("utf-8"))
    except (ValueError, RecursionError):
        j = None
    if isinstance(j, dict) and type(j.get("v")) is int and j["v"] > 1:
        raise Unfinished(_text("another version of hayfind wrote it"))
    if not sound(j):
        raise Unfit(_text("the note about it can't be used"))
    return j


def sound(j):
    """Whether `j` has the shape of a journal: every path a whole one, and neither folder above the home folder, or a
    move would be about nearly everything."""
    def texts(v):
        return isinstance(v, list) and all(isinstance(x, str) for x in v)

    def pairs(v):
        return isinstance(v, list) and all(texts(x) and len(x) == 2 and whole(x[0]) and whole(x[1]) for x in v)

    def whole(p):
        return p.startswith("/") and "\0" not in p and not {".", ".."} & set(p.split("/")) and len(_parts(p)) > 0
    try:
        homes = [config.expand("~"), os.path.realpath(config.expand("~"))]
        return (isinstance(j, dict) and type(j["v"]) is int and j["v"] == 1
                and bool(re.fullmatch("[0-9a-f]{32}", j["id"])) and C.parse_ts(j["at"]) is not None
                and texts(j["old"]) and bool(j["old"]) and all(map(whole, j["old"]))
                and whole(j["new"]) and pairs(j["before"]) and pairs(j["after"]) and pairs(j["rows"])
                and all(texts(j[k]) for k in ("skip", "drives", "gone", "come"))
                and all(isinstance(j[k], bool) for k in ("fold", "old_fold"))
                and (j["stamp"] is None or isinstance(j["stamp"], str))
                and not any(_below(h, p, True) is not None for h in homes for p in j["old"])
                and not any(_below(h, j["new"], True) for h in homes))
    except (KeyError, TypeError, ValueError, AttributeError, OverflowError):
        return False


def _fits(j):
    """Whether the journal is about this profile and its index: the profile is still the one it was written for or has
    a folder the move changed, or one in or above either place, or the index has something of the folder. A journal of
    another state folder would rename what it knows nothing of."""
    seen = profile_store.read()
    if seen.error is not None:
        raise Unfinished(_text("the profile can't be used"))
    if j["stamp"] is not None and (seen.digest or "") == j["stamp"]:
        return True
    have = folders_of(seen.data or {})
    if set(have) & (set(j["gone"]) | set(j["come"])):
        return True
    near = [config.expand(p) for p in have]
    if any(_below(a, b, True) is not None for p in near for q in j["old"] + [j["new"]] for a, b in ((p, q), (q, p))):
        return True
    try:
        return _marked(j) or holds(j).known
    except (OSError, sqlite3.Error) as e:
        raise e if isinstance(e, Unfinished) else Unfinished(_text(type(e).__name__)) from None


def _aside():
    """A journal that doesn't fit is followed by nobody, and it doesn't stop the runs either."""
    os.replace(_file(JOURNAL), _file(ASIDE))
    C.log_event("move-set-aside")
    _say("hayfind found a note about a moved folder that it can't use, and put it aside (settings/%s in hayfind's "
         "folder). If you told hayfind about a moved folder just before, tell it once more: hayfind locations move OLD "
         "NEW" % ASIDE)


_SAID = []


def _say(text):
    """For the person. A search server has nobody at its stderr, so what it says goes along with its answer: said()."""
    _SAID[:] = _SAID[-3:] + [text]
    print(text, file=sys.stderr, flush=True)


def said():
    """The sentences since the last call."""
    out, _SAID[:] = list(_SAID), []
    return out


def _text(why):
    return ("hayfind couldn't finish carrying over a folder that was moved (%s). Nothing was deleted, and nothing is "
            "indexed or taken out until it can. The next index run tries again." % why)


def _drop():
    with contextlib.suppress(FileNotFoundError):
        os.unlink(_file(JOURNAL))


def _step(_name):
    """Called when the step of that name is done; the tests stop here."""


# ------------------------------------------------------------------ a move, and its end after a stop

def carry(j, write):
    """The whole move. `write` writes the profile, or is None when it has nothing of the folder. The caller holds the
    collect and the page lock (removal.make_way), and lets no Ctrl-C through. What `write` gave."""
    if write is not None:
        j = dict(j, stamp=profile_store.read().digest or "")
    profile_store.folder(None)
    profile_store._put(_file(JOURNAL), profile_store._text(j))
    _step("journal")
    try:
        got = write() if write is not None else None
    except BaseException:
        with contextlib.suppress(Unfinished):            # the next run looks again; what went wrong is said here
            if not _written(j):
                _drop()                                  # refused: nothing has happened
        raise
    _step("profile")
    _go_on(j)
    return got


def finish():
    """For whoever has just taken the collect lock: ends a move another process was stopped in. Whether there was one.
    Raises Unfinished when it can't, and then the caller must leave the index alone."""
    if not os.path.lexists(_file(JOURNAL)):
        return False
    try:
        j = pending()
    except Unfit:
        _aside()
        return False
    if j is None:
        return False
    if not _fits(j):
        _aside()
        return False
    if _written(j):
        _go_on(j)
        return True
    if _marked(j):                                       # somebody put the old path back into the profile by hand
        _go_on(back(j), last=False)
    _drop()
    return True


def _written(j):
    """Whether the profile is the one of after the move. One that can't be read now says nothing: Unfinished. The very
    file of before hasn't been written, whatever form its list has; in any other the folder's paths tell."""
    if j["stamp"] is None:                               # it had nothing to write
        return True
    seen = profile_store.read()
    if seen.error is not None:
        raise Unfinished(_text("the profile can't be used"))
    if (seen.digest or "") == j["stamp"]:
        return False
    have = set(folders_of(seen.data or {}))
    gone, come = have & set(j["gone"]), have & set(j["come"])
    return bool(come) or not gone


def _marked(j):
    if not C.P.index_db.exists():
        return False
    try:
        with contextlib.closing(C.open_index()) as db:
            return C.meta_get(db, MARK) == j["id"]
    except (OSError, sqlite3.Error) as e:
        raise Unfinished(_text(type(e).__name__)) from None


def _go_on(j, last=True):
    lost = False
    try:
        if C.P.index_db.exists():
            _index(j)
        _step("index")
        lost = C.P.log_db.exists() and not _marks_kept(j)
        _step("marks")
        _others(j, last)
        _step("others")
    except (OSError, sqlite3.Error, ValueError, RuntimeError) as e:
        if isinstance(e, Unfinished):
            raise
        raise Unfinished(_text(type(e).__name__)) from e
    _drop()
    _step("end")
    if lost:
        _say("hayfind carried the moved folder over, but its log can't be written, so the marks the documents in that "
             "folder had there (what was useful, what was opened) are lost for search. Nothing else is.")


def _marks_kept(j):
    """_marks(), whose failure stops no run and no `forget`: the marks only help the order of results. Only a log
    another program is writing right now is worth another try. Whether they came along."""
    try:
        _marks(j)
        return True
    except (OSError, sqlite3.Error, ValueError, TypeError, RuntimeError) as e:
        if isinstance(e, sqlite3.OperationalError) and re.search(r"locked|busy", str(e)):
            raise
        C.log_event("move-marks-lost", error=type(e).__name__)
        return False


# ------------------------------------------------------------------ the index

def _allowed(names):
    """Those of the new `names` the secret scan and the card rule find nothing in: a collect refuses a document with a
    finding in its path, which is its id."""
    if not names:
        return set()
    from hayfind import statefolder
    from hayfind.readers import names as N
    staging = C.P.staging / ("move-" + uuid.uuid4().hex)
    statefolder.make(staging, C.HOME, exclusive=True)
    try:
        return {p for p, (_folder, _name, held) in N._cleaned(sorted(names), staging).items() if held == N.CLEAN}
    finally:
        shutil.rmtree(str(staging), ignore_errors=True)


def allowed(j):
    """Whether documents may have the folder's new name in theirs: with a finding in it every one would be refused."""
    return bool(_allowed({Names(j)._named(j["new"].rstrip("/") + "/a.txt")}))


def _index(j):
    from hayfind import removal, syncs
    from hayfind.readers import files
    from hayfind.readers import names as N
    to = Names(j)
    db = C.open_index()
    try:
        removal.unsettle(db)
        docs = [(d, p) for d, p in db.execute("SELECT doc_id, path FROM documents WHERE source='file'") if p]
        there = {d for d, _p in docs}
        go = [(d, p, to(p)) for d, p in docs if to(p) != p]
        clean = _allowed({q for _d, _p, q in go})
        listed = []
        try:
            for r in db.execute("SELECT %s FROM names n" % N._COLS).fetchall() if N._there(db) else ():
                r = N.Row(*r)
                told = None if r.withheld == N.KEY_ONLY else N._told(r)
                if told and to(told) != told:
                    listed.append(r.name_id)
        except sqlite3.Error as e:
            if not N._broken(e):
                raise
            N._anew(db, e)                               # a list nobody can read is made again by the next run
            listed = []
        if db.in_transaction:
            db.commit()
        if listed:
            N._overwrite(db)
        led = _leads(db, j)
        db.execute("BEGIN IMMEDIATE")
        try:
            db.execute("PRAGMA defer_foreign_keys=ON")
            # already read at the new place, or a name no document may have
            out, taken = [], set()
            for d, _p, q in go:
                new = to.doc(d)
                if new in there or q not in clean or new in taken:
                    out.append(d)
                taken.add(new)
            if out:
                removal.remove(db, out)
            skip = set(out)                              # an archive took the files in it along
            for d, p, q in go:
                if d not in skip and members.archive_of(d) not in skip:
                    _rename(db, d, q)
            _forgotten(db, j, to)
            _paths(db, to)
            syncs.store_leads(db, led)
            if listed:
                N._drop(db, listed)                      # the next run lists them where they are
            if j["drives"]:                              # as if a run had seen them there already
                held = files._Drives.held(C.meta_get(db, files._Drives.META))
                C.meta_set(db, files._Drives.META, json.dumps(sorted(held | set(j["drives"]))))
            db.execute("DELETE FROM meta WHERE key=?", (N.ASKED,))
            C.meta_set(db, MARK, j["id"])
            C.bump(db, "index_gen")
            db.commit()
        except BaseException:
            db.rollback()
            raise
    finally:
        db.close()


def _rename(db, old, name):
    """One document gets its new id. It is read again by the next run (no file has an empty key), since the first line
    of each piece of its text names its folder; one that is only in iCloud keeps its text until it's here again."""
    whole = members.archive_of(old)
    new = "file:" + name + old[len(whole):]
    try:
        extra = json.loads(db.execute("SELECT extra FROM documents WHERE doc_id=?", (old,)).fetchone()[0] or "{}")
    except (TypeError, ValueError, RecursionError):
        extra = None
    extra = extra if isinstance(extra, dict) else {}     # the file is read again anyway
    if "folder" in extra:
        extra["folder"] = os.path.dirname(name)
    # a hash of its own: a run that finds the old one would take the text as read, and equal ones are shown as copies
    db.execute("UPDATE documents SET doc_id=?, path=?, source_key='', content_hash=?, extra=? WHERE doc_id=?",
               (new, name, C.sha256_bytes(("moved:" + new).encode("utf-8", "surrogatepass")),
                json.dumps(extra, ensure_ascii=False), old))
    for table in ("chunks", "doc_tags", "doc_producer", "link_targets", "mentions", "mention_marks", "scan_again",
                  "members"):
        if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone():
            db.execute("UPDATE %s SET doc_id=? WHERE doc_id=?" % table, (new, old))
            if table == "members" and new != "file:" + name:
                db.execute("UPDATE members SET archive=? WHERE doc_id=?", ("file:" + name, new))
    db.execute("DELETE FROM doc_tags WHERE doc_id=? AND kind='ws'", (new,))
    db.executemany("INSERT OR IGNORE INTO doc_tags(doc_id, kind, value) VALUES (?, 'ws', ?)",
                   [(new, w) for w in ([] if name.startswith("/") else C.ws_tags_for(name))])


def _forgotten(db, j, to):
    """What the person forgot stays forgotten at the new place too, and every document of the folder it's about goes,
    one that was read there before the move as well. The entry of the old place stays beside it: a folder that is renamed
    back without a word to hayfind would else bring back what the person had it forget."""
    from hayfind import removal
    was, hidden = [], False
    had = db.execute("SELECT path, doc_id, at FROM forgotten").fetchall()
    apart = {d for p, d, _at in had if p is None and members.is_member(d or "")}
    for path, doc_id, at in had:
        if path is None and doc_id in apart:
            a, _sep, rest = doc_id[len("file:"):].partition(members.SEP)
            for name in {to(a), to.old_place(a)} - {a, None}:
                new = "file:" + name + members.SEP + rest
                if new not in apart:
                    apart.add(new)
                    db.execute("INSERT INTO forgotten(path, doc_id, at) VALUES (NULL, ?, ?)", (new, at))
        hidden = hidden or bool(path is None and doc_id and doc_id.startswith("name:"))
        if path is None or doc_id and not doc_id.startswith("file:") or to.whole(path) is None:
            continue
        was.append(path)
        for name in {to(path), to.old_place(path)} - {path, None}:
            db.execute("INSERT INTO forgotten(path, doc_id, at) VALUES (?, ?, ?) ON CONFLICT(path) DO NOTHING",
                       (name, "file:" + name if doc_id else None, at))
    if was or apart:
        shut = _shut(to, was)
        docs = db.execute("SELECT doc_id, path FROM documents WHERE source='file'").fetchall()
        gone = [d for d, p in docs if p and shut(p) or apart and members.is_member(d) and (
            any(members.forgotten_id(x) in apart for x in members.around(d)))]
        if gone:
            removal.remove(db, gone, vectors=True)
    if hidden:                                           # those have a hash of the old path and nothing else
        remember(db, j)


def _past(db):
    try:
        past = json.loads(C.meta_get(db, PAST) or "[]")
    except ValueError:
        past = []
    return [x for x in past if sound(x)] if isinstance(past, list) else []


def remember(db, j):
    """Notes the move for the entries that were forgotten by a hash of their path (earlier()). The same moves twice in a
    row, a folder that goes to and fro, say nothing new, so they stand there once."""
    past = [x for x in _past(db) if x["id"] != j["id"]] + [j]
    same = [json.dumps([x[k] for k in ("old", "new", "before", "after")]) for x in past]
    for n in range(1, len(past) // 2 + 1):
        if same[-n:] == same[-2 * n:-n]:
            past = past[:-n]
            break
    C.meta_set(db, PAST, json.dumps(past, ensure_ascii=False))


def earlier(db):
    """[Names back to an earlier path], the last move first: what an entry's path was when it was forgotten by a hash of
    it (readers/names.py)."""
    return [Names(back(j)) for j in reversed(_past(db))]


def _ends(j):
    """[(folder, how its volume folds names)] of every path the moved folder has or had, on the way back too."""
    return [(p, j["old_fold"]) for p in j["old"] + [old for old, _new in j["rows"]]] + [
        (p, j["fold"]) for p in [j["new"]] + [new for _old, new in j["rows"]]]


def _in_it(p, ends):
    return any(_below(p, top, fold) is not None for top, fold in ends)


def _synced(db, j):
    """What is in iCloud Drive (hayfind.syncs) isn't carried along: a run has to look at the new place. Until then it
    stands there as a folder nothing is known of, so that no fact about a folder above it makes a link."""
    ends = _ends(j)
    for (p,) in db.execute("SELECT path FROM synced").fetchall():
        if _in_it(p, ends):
            db.execute("DELETE FROM synced WHERE path=?", (p,))
    db.execute("INSERT OR REPLACE INTO synced(path, place) VALUES (?, NULL)", (C.nfc(j["new"].rstrip("/")),))


def _leads(db, j):
    """Where the profile's folders lead now (syncs.leads), for the index: nothing of the moved folder is taken from
    before. Asks the disk. When a drive doesn't answer, what was known of the other folders stays and the moved one is as
    new: no file is named beside the results until a run has looked."""
    from hayfind import file_links, infolder, locations, removal
    ends = _ends(j)
    marks = {locations.mark(p) for p, _fold in ends}
    held = {p: to for p, to in file_links.leads(db).items() if p not in marks and not (
        to and (_in_it(p, ends) or _in_it(to, ends)))}
    seen = profile_store.read()
    if seen.error is not None:
        return held
    try:
        return infolder.in_time("where the folders lead", lambda: removal.rules_of(seen.profile).leads(held))
    except (C.NoAnswer, OSError, ValueError) as e:
        C.log_event("leads_wait", what=type(e).__name__)
        return held


def _paths(db, to):
    """The other tables with whole paths."""
    have = {n for (n,) in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if "link_targets" in have:
        db.executemany("UPDATE link_targets SET target=? WHERE doc_id=?", [
            (to.path(t), d) for d, t in db.execute("SELECT doc_id, target FROM link_targets").fetchall()
            if to.path(t) != t])
    if "folder_states" in have:
        for (p,) in db.execute("SELECT path FROM folder_states").fetchall():
            if to.path(p) != p:
                db.execute("UPDATE OR REPLACE folder_states SET path=? WHERE path=?", (to.path(p), p))
    if "synced" in have:
        _synced(db, to.j)
    if "to_clean" in have:                               # what other files still hold of a removed document
        for what, v in db.execute("SELECT what, value FROM to_clean WHERE what IN ('path', 'doc')").fetchall():
            new = to.doc(v) if what == "doc" else to.path(v)
            if new != v:                                 # the old name stands in files the move doesn't reach
                db.execute("INSERT OR IGNORE INTO to_clean(what, value) VALUES (?, ?)", (what, new))
    try:
        streak = json.loads(C.meta_get(db, "unlisted_streak") or "{}")
    except ValueError:
        streak = {}
    streak = streak if isinstance(streak, dict) else {}
    left = {k: v for k, v in streak.items() if to.path(k.split(":", 1)[-1]) == k.split(":", 1)[-1]}
    if left != streak:
        C.meta_set(db, "unlisted_streak", json.dumps(left, ensure_ascii=False, sort_keys=True))


# ------------------------------------------------------------------ the marks and the other files

def _swap(x, to):
    """The JSON value `x` with the ids of the documents that moved."""
    if isinstance(x, str):
        return to.doc(x)
    if isinstance(x, list):
        return [_swap(y, to) for y in x]
    return {k: _swap(v, to) for k, v in x.items()} if isinstance(x, dict) else x


def _marks(j):
    from hayfind import searchlog
    to = Names(j)
    db = searchlog.open_log()
    try:
        db.execute("BEGIN IMMEDIATE")
        try:
            for table, key, cols in (("outcomes", "id", ("doc_ids",)),
                                     ("searches", "search_id", ("shown", "vec_top", "rr_top")),
                                     ("replays", "rowid", ("answer",))):
                for col in cols:
                    for i, v in db.execute("SELECT %s, %s FROM %s WHERE instr(%s, 'file:')" % (key, col, table, col)
                                           ).fetchall():
                        with contextlib.suppress(ValueError):
                            old = json.loads(v)
                            new = _swap(old, to)
                            if new != old:
                                db.execute("UPDATE %s SET %s=? WHERE %s=?" % (table, col, key),
                                           (json.dumps(new, ensure_ascii=False), i))
            for i, v in db.execute("SELECT search_id, scope FROM searches WHERE instr(scope, '\"paths\"')").fetchall():
                with contextlib.suppress(ValueError):
                    scope = json.loads(v)
                    if isinstance(scope, dict) and isinstance(scope.get("paths"), list):
                        paths = [to(p) if isinstance(p, str) and p != C.IN_FIRST_ROOT else p for p in
                                 scope["paths"]]
                        paths = [p or C.IN_FIRST_ROOT for p in paths]
                        if paths != scope["paths"]:
                            db.execute("UPDATE searches SET scope=? WHERE search_id=?",
                                       (json.dumps(dict(scope, paths=paths), ensure_ascii=False), i))
            for i, d, ts in db.execute("SELECT search_id, doc_id, ts FROM opens WHERE doc_id LIKE 'file:%'").fetchall():
                if to.doc(d) != d:
                    db.execute("INSERT OR IGNORE INTO opens(search_id, doc_id, ts) VALUES (?, ?, ?)",
                               (i, to.doc(d), ts))
                    db.execute("DELETE FROM opens WHERE search_id=? AND doc_id=?", (i, d))
            db.commit()
        except BaseException:
            db.rollback()
            raise
    finally:
        db.close()


def _others(j, last):
    """What is only saved work or made again: a failure here stops nothing."""
    to = Names(j)
    with contextlib.suppress(OSError, sqlite3.Error, RuntimeError):
        _derived(to)
    with contextlib.suppress(OSError, ValueError, KeyError, RuntimeError):
        from hayfind import facts
        for old, new in [[j["old"][0], j["new"]]] + j["rows"]:
            facts.moved(old, new)                        # a row may be spelled through a link to the folder
    from hayfind import infolder
    try:                                                 # what was forgotten has its new names in it
        infolder.in_time("the settings for 0.1.6", profile_store.renew_old_form)
    except (C.NoAnswer, OSError, ValueError) as e:       # a drive doesn't answer: the next collect makes it
        C.log_event("old_form_waits", what=type(e).__name__)
    if last:
        try:
            past = json.loads(profile_store._bytes(_file(MOVES)) or b"[]")
        except ValueError:
            past = []
        past = [x for x in past if isinstance(x, dict) and x.get("id") != j["id"]] if isinstance(past, list) else []
        past.append({"id": j["id"], "at": j["at"], "old": j["old"][0], "new": j["new"],
                     "profile": j["stamp"] is not None})
        profile_store._put(_file(MOVES), profile_store._text(past[-profile_store.KEEP:]))


def last_move():
    """{old, new, at} of the last move that changed the profile, or None."""
    try:
        past = json.loads(profile_store._bytes(_file(MOVES)) or b"[]")
        return next((x for x in reversed(past) if x["profile"]), None)
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _derived(to):
    from hayfind import derived as D
    if not D.path().exists():
        return
    db = D.open_store()
    try:
        for (p,) in db.execute("SELECT path FROM seen_paths").fetchall():
            if to.path(p) != p:
                db.execute("UPDATE OR REPLACE seen_paths SET path=? WHERE path=?", (to.path(p), p))
        for table in ("rederive_queue", "rederive_sample"):
            for (d,) in db.execute("SELECT DISTINCT doc_id FROM %s WHERE doc_id LIKE 'file:%%'" % table).fetchall():
                if to.doc(d) != d:
                    db.execute("UPDATE OR REPLACE %s SET doc_id=? WHERE doc_id=?" % table, (to.doc(d), d))
        db.commit()
    finally:
        db.close()
