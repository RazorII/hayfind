"""settled.py: "the index holds no file that is left out", noted by a collect so that nobody has to ask the rules about
every document again.

profile_store.waiting() needs seconds for that in a big index. A collect that asked the rules about everything, removed
what they leave out and cleaned up after it notes it in the index (put()): the hash of the rules it went by
(profile_store.rules_now(), with where the profile's folders lead), its own run and how many files the index held. Any
collect takes the note away when it starts (take()), so one that is stopped leaves none.

holds() believes the note only while all of that is the same and nothing on the disk can have changed the answer behind
the profile's back: a .hayfind-ignore file or a browser's file put in since, a file or folder that is a link now, or
one that is the same file as something left out. Those take a few looks at each file and folder and no rule. Whatever
it isn't sure of is no, and then every document is asked about.

stdlib only, and no hayfind.common, which stops the program on a profile it can't use.
"""
from __future__ import annotations

import errno
import json
import os
import stat

from hayfind import members

KEY = "nothing_left_out"                   # meta
HELD = "held_back"                         # meta: what a run left in the index because of the cap (removal.note_held)
ASK = ("SELECT 'note', value, NULL FROM meta WHERE key='%s' UNION ALL "
       "SELECT 'run', run_id, NULL FROM (SELECT run_id FROM runs WHERE kind LIKE 'collect%%' ORDER BY rowid DESC "
       "LIMIT 1) "
       "UNION ALL SELECT 'file', COALESCE(path, substr(doc_id, 6)), doc_id FROM documents WHERE source='file'" % KEY)
LINKS = "SELECT doc_id, target FROM link_targets"


def put(db, run_id, rules):
    n = db.execute("SELECT count(*) FROM documents WHERE source='file'").fetchone()[0]
    db.execute("INSERT INTO meta(key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
               (KEY, json.dumps({"rules": rules, "run": run_id, "files": n})))
    db.commit()


def take(db, rules):
    """Takes the note away. True when there was one for `rules` (the hash of those in force) and no other run came after
    it: a note for other rules doesn't know what these leave out."""
    row = db.execute("SELECT value FROM meta WHERE key=?", (KEY,)).fetchone()
    if row is None:
        return False
    last = db.execute("SELECT run_id FROM runs WHERE kind LIKE 'collect%' ORDER BY rowid DESC LIMIT 1").fetchone()
    db.execute("DELETE FROM meta WHERE key=?", (KEY,))
    db.commit()
    note = _note(row[0])
    return note is not None and last is not None and note.get("run") == last[0] and note.get("rules") == rules


def held(text, rules):
    """{why: {source: how many}} of the documents the last run held back, from HELD's value `text`, or {} when there are
    none or it's for other rules than `rules`."""
    note = _note(text)
    signs = note.get("signs") if note is not None and note.get("rules") == rules else None
    return signs if isinstance(signs, dict) and all(isinstance(n, dict) for n in signs.values()) else {}


def _note(text):
    try:
        d = json.loads(text)
    except (TypeError, ValueError):
        return None
    return d if isinstance(d, dict) else None


def holds(rows, links, rules_now, s, where):
    """Whether the note in `rows` (ASK's) holds: `links` are LINKS' rows, `rules_now` the hash of the rules in force,
    `s` their locations.Settings, and `where` gives a file's path for its name in the index."""
    note = _note(next((v for k, v, _d in rows if k == "note"), None))
    run = next((v for k, v, _d in rows if k == "run"), None)
    files = [(v, members.archive_of(d)) for k, v, d in rows if k == "file"]
    if note is None or run is None or note.get("run") != run or note.get("files") != len(files) or (
            note.get("rules") != rules_now):
        return False
    try:
        return _same_disk(set(files), dict(links), s, where)       # the files in an archive have its place
    except (OSError, ValueError, TypeError):
        return False


def _same_disk(files, links, s, where):
    from hayfind import denylist
    signs = sorted(denylist.BROWSER_PROFILE_MARKERS) + ([s.marker] if s.marker else [])
    out = set()                                          # what is left out by its place, by inode
    for r in s.rows or ():
        if not r.index:
            st = _look(os.path.realpath(r.path))
            if st is not None:
                out.add((st.st_dev, st.st_ino))
    folders = set()
    for name, doc in files:
        p = where(name)
        if p is None:
            return False
        for q in (p, links.get(doc)):
            if q is None:
                continue
            st = _look(q)
            if st is not None and stat.S_ISLNK(st.st_mode) and (q != p or doc not in links or (
                    os.path.realpath(q) != links[doc])):
                return False
            if st is not None and (st.st_dev, st.st_ino) in out:
                return False
            folders.add(os.path.dirname(q))
    asked = set()
    for d in folders:
        while d not in asked:
            asked.add(d)
            st = _look(d)
            if st is not None and (not stat.S_ISDIR(st.st_mode) or (st.st_dev, st.st_ino) in out or (
                    any(_look(os.path.join(d, n)) is not None for n in signs))):
                return False
            d = os.path.dirname(d)
    return True


def _look(p):
    """lstat; None when nothing is there. Any other answer is an OSError: then nobody can tell."""
    try:
        return os.lstat(p)
    except OSError as e:
        if e.errno in (errno.ENOENT, errno.ENOTDIR):
            return None
        raise
