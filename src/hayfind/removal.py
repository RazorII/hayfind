"""removal.py: taking a document out of hayfind, everywhere.

remove() is the only code that deletes a document. It takes what the index keeps of it out of every table, in the
caller's transaction, and notes in `to_clean` what lies in other files. A table that holds something of a document
belongs in BY_DOC (rows named by doc_id) or gets a function in HANDLERS.

What the person leaves out goes by the rules (hayfind.locations), never by a list somebody was shown: step() asks the
rules about every document a collect hasn't just read, and apply_now() does the same at once, for `locations` and
`apps`. What stays although it's left out:
  - a conversation whose transcript is gone, since nothing can bring it back;
  - what only something on the disk leaves out (a marker file, a browser's files in its folder, a changed link), or
    rules nobody said yes to (profile_store.accepted), when it's more than a run may delete (common.DELETE_CAP);
  - anything the disk doesn't say it of, and what the guard refuses only because it can't look.
What a row, a skipped name or a pattern of the person's leaves out goes by that, whatever else is true of the place. An
app that is off keeps its documents. They go once the person said so (app_delete), and what the guard refuses for sure
goes always.

SQLite leaves deleted text in the file, so clean() rewrites the index when something was removed: `rebuild` for the
full-text index, VACUUM, then a truncating checkpoint, whose answer says whether a reader was in the way. A collect
does it at its end, `removal tidy` while the schedule is off, and what can't be done now stays due. What is only gone
from the disk waits until the last one is 24 hours old, or every run on a Mac in use would write the whole index anew;
a clean-up that is due for something else takes it along. The list of names overwrites what it lets go of itself
(readers/names.py), so that a deleted picture costs only the checkpoint (log_due).

stdlib only; runs on /usr/bin/python3 (3.9).
"""
from __future__ import annotations

import collections
import contextlib
import errno
import fcntl
import json
import os
import re
import shutil
import sqlite3
import stat
import sys
import time

from hayfind import common as C
from hayfind import locations
from hayfind import members
from hayfind import profile_store
from hayfind import settled
from hayfind import sources as S
from hayfind import statefolder as SF

# Tables whose rows go by doc_id; missing ones pass.
BY_DOC = ["chunks", "doc_tags", "doc_producer", "link_targets", "mentions", "mention_marks", "scan_again",
          "members"]
DUE = "clean_due"                          # meta: "full", "files" (only other files are left) or "checkpoint"
LATER = "clean_later"                      # meta: the same for what is only gone from the disk: "full" or "checkpoint"
CLEANED = "clean_done"                     # meta: when the index was last written anew
LATER_S = 24 * 3600
SCAN_LEFT = "scan_left"                    # meta: when a run last left unchanged files unscanned (collect._Left),
SCAN_LEFT_FILES = "scan_left_files"        # and how many
SCAN_ASIDE = "scan_aside"                  # meta: the documents it couldn't scan though each was alone (collect._Aside)
FINISHED = "finished_for"                  # meta: the yes whose removal `removal tidy` has finished (_finish)
SNAPSHOT_NAME = re.compile(r"[A-Za-z0-9._-]+\.md")
ROOM_SPARE = 64 * 1024 * 1024


# ------------------------------------------------------------------ one document, everywhere

class Gone(object):
    """What one call of remove() took out. `members`: how many of the documents are files in an archive."""

    def __init__(self):
        self.docs, self.members, self.chunks, self.pages, self.snapshots = 0, 0, 0, 0, []


def _names():
    from hayfind.readers import names                    # late: it reads this module's DUE
    return names


def _tables(db):
    return {n for (n,) in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}


def _batched(seq, n=500):
    seq = list(seq)
    for i in range(0, len(seq), n):
        yield seq[i:i + n]


def _each(db, sql, ids):
    """`sql` with one %s for the ids, run for all of them; how many rows it changed."""
    return sum(db.execute(sql % ",".join("?" * len(part)), part).rowcount for part in _batched(ids))


aside_key = C.mark_of                      # what stands for a document, a source or a text in the rows of SCAN_ASIDE


def aside(db):
    """The rows of SCAN_ASIDE (collect._Aside), none when that is damaged: each document is tried again then."""
    try:
        rows = json.loads(C.meta_get(db, SCAN_ASIDE) or "{}")
        return {k: r for k, r in rows.items() if len(r) == 5 and r[1] > 0}
    except (AttributeError, TypeError, ValueError, RecursionError):
        return {}


def put_aside(db, rows):
    if rows:
        C.meta_set(db, SCAN_ASIDE, json.dumps(rows, sort_keys=True))
    else:
        db.execute("DELETE FROM meta WHERE key=?", (SCAN_ASIDE,))


def drop_aside(db, docs=(), on=None):
    """The rows of these documents go, and with `on` those of every source but these. The caller commits."""
    rows = aside(db)
    if rows:
        docs, on = {aside_key(d) for d in docs}, None if on is None else {aside_key(s) for s in on}
        left = {k: r for k, r in rows.items() if k not in docs and (on is None or r[3] in on)}
        if len(left) < len(rows):
            put_aside(db, left)


def _note(db, what, values):
    db.executemany("INSERT OR IGNORE INTO to_clean(what, value) VALUES (?, ?)", [(what, v) for v in values])


def _conversations(db, docs, gone, pages_too):
    """A conversation's links and files. A page nothing links to any more is taken off the list of pages, or it would
    still be fetched; one that was fetched stays, unless `pages_too`."""
    sids = {d.split(":", 1)[-1] for d, (source, _p) in docs.items() if source == "convo"}
    if not sids:
        return
    alone = only_linked(db, sids)
    for table in ("links", "session_files"):
        _each(db, "DELETE FROM " + table + " WHERE session_id IN (%s)", sids)
    _each(db, "DELETE FROM doc_tags WHERE kind='session' AND value IN (%s)", sids)
    drop = []
    for u, has_text in alone.items():
        if has_text and not pages_too:
            continue
        drop.append(u)
        if has_text:
            docs["page:" + u] = ("page", None)
            gone.pages += 1
    _page_files(db, drop)
    _each(db, "DELETE FROM pages WHERE url_norm IN (%s)", drop)


def only_linked(db, sids):
    """{url_norm: whether its text is in the index} of the pages only these conversations link to. A page the person
    forgot isn't among them: its row keeps it from being fetched again."""
    has = {d[len("convo:"):] if d.startswith("convo:") else d for (d,) in db.execute("SELECT doc_id FROM documents")}
    mine, others = set(), set()
    for u, sid in db.execute("SELECT DISTINCT url_norm, session_id FROM links"):
        if sid in sids:
            mine.add(u)
        elif sid in has:                                 # a session that is out of the index holds no page
            others.add(u)
    out = {}
    for part in _batched(mine - others):
        marks = ",".join("?" * len(part))
        texts = {d[len("page:"):] for (d,) in db.execute(
            "SELECT doc_id FROM documents WHERE doc_id IN (%s)" % marks, ["page:" + u for u in part])}
        rows = {u: (snap, why) for u, snap, why in db.execute(
            "SELECT url_norm, snapshot, reason FROM pages WHERE url_norm IN (%s)" % marks, part)}
        for u in part:
            snap, why = rows.get(u, (None, None))
            if why != "forgotten" and (u in rows or u in texts):
                out[u] = u in texts or bool(snap)
    return out


def _page_files(db, urls):
    """Notes the manifest's lines of these pages, and the snapshots only they name."""
    if not urls:
        return
    named = _snapshots_of(set(urls))
    for part in _batched(urls):
        named.update(s for (s,) in db.execute("SELECT snapshot FROM pages WHERE snapshot IS NOT NULL AND url_norm IN "
                                              "(%s)" % ",".join("?" * len(part)), part))
    _note(db, "page", urls)
    _note(db, "snapshot", [s for s in named if SNAPSHOT_NAME.fullmatch(s)])


def _manifest_lines():
    """(the line as it is, its url_norm or None, its snapshot or None) of the fetch manifest; [] without one."""
    try:
        fh = open(str(C.P.manifest), "rb")
    except FileNotFoundError:
        return
    with fh:
        for line in fh:
            try:
                d = json.loads(line.decode("utf-8", "replace"))
            except (ValueError, RecursionError):
                d = None
            d = d if isinstance(d, dict) else {}
            u, s = d.get("url_norm"), d.get("snapshot")
            yield line, C.nfc(str(u)) if u else None, s if isinstance(s, str) else None


def _snapshots_of(urls):
    try:
        return {s for _l, u, s in _manifest_lines() if s and u in urls}
    except OSError:
        return set()


def _files(db, docs, gone, pages_too):
    """What the derived-text store keeps of a document: by its file's path, and by its doc_id."""
    if not (C.HOME / "derived.db").exists():
        return
    first = None if C.FIRST_ROOT is None or str(C.FIRST_ROOT) == str(getattr(C, "NO_ROOT", "")) else str(C.FIRST_ROOT)
    paths = [p if p.startswith("/") else os.path.join(first, p) for source, p in docs.values()
             if source == "file" and p and (first or p.startswith("/"))]
    _note(db, "path", [C.nfc(p) for p in paths])
    _note(db, "doc", docs)


HANDLERS = [_conversations, _files]        # each (db, {doc_id: (source, path)}, Gone, pages_too); one may add documents


def _members(db, docs, vectors, listed):
    """An archive takes the documents of the files in it along. One that stays, and loses some of them, keeps no name of a
    file inside: which are to go isn't told by an id, whose names no secret scan has read. Its key says that it isn't
    finished, so the next run lists it again. `listed`: the archives whose entries were written without those."""
    for a in [d for d, (source, _p) in docs.items() if source == "file" and not members.is_member(d)]:
        docs.update({d: ("file", path) for d, path in db.execute(
            "SELECT doc_id, path FROM documents WHERE doc_id >= ? AND doc_id < ?", members.span(a))})
    for a in members.by_archive(docs):
        row = None if a in docs or a in listed else db.execute("SELECT source_key, extra FROM documents WHERE doc_id=?",
                                                               (a,)).fetchone()
        extra = json.loads(row[1] or "{}") if row is not None else {}
        if "members" not in extra:                       # no name in it
            continue
        chunks = db.execute("SELECT date, ts, text, text_hash, redactions FROM chunks WHERE doc_id=? ORDER BY seq",
                            (a,)).fetchall()
        if vectors:
            _note(db, "vector", [h for _d, _t, _x, h, _r in chunks])
        db.execute("DELETE FROM chunks WHERE doc_id=?", (a,))
        for date, ts, text, _h, redactions in chunks[:1]:
            text = text.partition("\n")[0]
            n = db.execute("INSERT INTO chunks(doc_id, seq, date, ts, text, text_hash, redactions) VALUES (?,0,?,?,?,?,?)",
                           (a, date, ts, text, C.sha256_text(text), redactions)).lastrowid
            db.execute("INSERT INTO fts(rowid, body) VALUES (?, ?)", (n, C.fts_text(text)))
        del extra["members"]
        key = row[0] if row[0].startswith(members.PART) else members.PART + row[0]
        db.execute("UPDATE documents SET source_key=?, content_hash=?, n_chunks=?, extra=? WHERE doc_id=?",
                   (key, C.sha256_text(key), len(chunks[:1]), json.dumps(extra, ensure_ascii=False, sort_keys=True), a))


def remove(db, doc_ids, pages_too=False, vectors=False, later=False, listed=()):
    """Takes these documents out of the index, inside the caller's transaction: Gone. `pages_too` takes the web pages
    only these conversations link to as well. `vectors` has the next gc take the vectors of their text at once; without
    it they go after 30 days, so a folder that comes back sooner isn't embedded again. `later`: they are only gone from
    the disk (only_gone), so the clean-up may wait (due). The caller bumps index_gen and commits."""
    gone, docs = Gone(), {}
    for part in _batched(doc_ids):
        for d, source, path in db.execute("SELECT doc_id, source, path FROM documents WHERE doc_id IN (%s)"
                                          % ",".join("?" * len(part)), part):
            docs[d] = (source, path)
    if not docs:
        return gone
    _members(db, docs, vectors, listed)
    for fn in HANDLERS:
        fn(db, docs, gone, pages_too)
    ids = list(docs)
    if vectors:
        for part in _batched(ids):
            _note(db, "vector", [h for (h,) in db.execute(
                "SELECT DISTINCT text_hash FROM chunks WHERE text_hash IS NOT NULL AND doc_id IN (%s)"
                % ",".join("?" * len(part)), part)])
    have = _tables(db)
    for table in BY_DOC:
        if table in have:
            n = _each(db, "DELETE FROM " + table + " WHERE doc_id IN (%s)", ids)
            if table == "chunks":
                gone.chunks = n
    gone.docs = _each(db, "DELETE FROM documents WHERE doc_id IN (%s)", ids)
    gone.members = sum(map(members.is_member, ids))
    drop_aside(db, ids)
    C.meta_set(db, LATER if later else DUE, "full")
    return gone


def only_gone(rules, source, path):
    """Whether a document whose reader doesn't find it any more is only gone from the disk or from its app: under
    `rules` neither the person nor the guard keeps hayfind from its place. False when that can't be told."""
    if not path or "://" in path or (source in ("note", "reminder") and S.is_builtin(source)):
        return True
    try:
        if source == "file" and S.is_builtin(source):
            p = rules.where(C.nfc(path))
            a = None if p is None else rules.read(p)
            return a is not None and a.known and (a.yes or a.gone)
        if not path.startswith("/"):
            places = [str(p) for p in C.ROOTS.get(source, [])]
            if len(places) != 1:
                return True
            path = os.path.join(places[0], path)
        a = rules.left_out(path)
        return a.known and not a.yes and not rules.place(path).refused
    except (OSError, ValueError, locations.CantTell, rules.G.Refused):
        return False


def forget_page(db, url_norm):
    """Before remove() of a page the person forgets: its pages row becomes skipped (reason "forgotten"), without a
    snapshot and a next try, so no fetch asks for it and the page reader passes it. What the manifest and pages/snap/
    hold of it is noted."""
    _page_files(db, [url_norm])
    C.meta_set(db, DUE, "full")
    db.execute("UPDATE pages SET status='skipped', reason='forgotten', snapshot=NULL, next_try=NULL "
               "WHERE url_norm=?", (url_norm,))


# ------------------------------------------------------------------ what lies in other files

def _pending(db, what):
    return {v for (v,) in db.execute("SELECT value FROM to_clean WHERE what=?", (what,))}


def _done(db, what, values):
    db.executemany("DELETE FROM to_clean WHERE what=? AND value=?", [(what, v) for v in values])
    db.commit()


def pages_to_clean(db):
    """The pages whose lines are still to be taken out of the manifest: rebuild_from_manifest() passes them."""
    return _pending(db, "page")


def clean_pages(db):
    """Under the page lock: takes the noted pages' lines out of the manifest and deletes their snapshots, unless a
    page came back meanwhile (a conversation links to it again) or another page names the snapshot. The number of
    snapshots deleted."""
    urls, snaps = _pending(db, "page"), _pending(db, "snapshot")
    if not urls and not snaps:
        return 0
    back = set()
    for part in _batched(urls):
        back.update(u for (u,) in db.execute("SELECT url_norm FROM pages WHERE COALESCE(reason, '')!='forgotten' AND "
                                             "url_norm IN (%s)" % ",".join("?" * len(part)), part))
    kept = {s for (s,) in db.execute("SELECT snapshot FROM pages WHERE snapshot IS NOT NULL")}
    lines, dropped = [], 0
    for line, u, s in _manifest_lines():
        if u is not None and u in urls and u not in back:
            dropped += 1
            continue
        lines.append(line)
        if s:
            kept.add(s)
    if dropped:
        profile_store._put(os.path.realpath(str(C.P.manifest)), b"".join(lines))
    n = 0
    for name in sorted(snaps - kept):
        if SNAPSHOT_NAME.fullmatch(name) and _unlink(C.P.snap / name):
            n += 1
    _done(db, "page", urls)
    _done(db, "snapshot", snaps)
    return n


def _unlink(p):
    """Deletes a regular file; True when it was there."""
    try:
        if not stat.S_ISREG(os.lstat(str(p)).st_mode):
            return False
        os.unlink(str(p))
        return True
    except FileNotFoundError:
        return False


def _clean_derived(db):
    """What the derived-text store keeps of documents that are gone: text nothing else has, queue and sample rows."""
    paths, docs = _pending(db, "path"), _pending(db, "doc")
    if not paths and not docs:
        return
    if (C.HOME / "derived.db").exists():
        from hayfind import derived
        first = str(C.FIRST_ROOT)
        have = {C.nfc(p if p.startswith("/") else os.path.join(first, p)) for (p,) in db.execute(
            "SELECT path FROM documents WHERE source='file' AND path IS NOT NULL")}
        ids = {d for (d,) in db.execute("SELECT doc_id FROM documents")} if docs else set()
        con = derived.open_store()
        try:
            derived.drop(con, sorted(paths - have), sorted(docs - ids))
            if not _rewrite(con):                        # also when an earlier try dropped it and got no further
                raise Later("busy")
        finally:
            con.close()
    _done(db, "path", paths)
    _done(db, "doc", docs)


def rename_forgotten(db, came):
    """What was forgotten in 0.1.6 is in `forgotten` under the names of there: each gets its name of here, once
    (`came`: profile_store.From016). Commits."""
    mark = json.dumps(came.mark)
    if C.meta_get(db, "forgotten_from_016") == mark:
        return
    rows = []
    for part in _batched(came.names):
        rows += db.execute("SELECT path, at FROM forgotten WHERE path IN (%s)" % ",".join("?" * len(part)),
                           part).fetchall()
    db.executemany("DELETE FROM forgotten WHERE path=?", [(p,) for p, _at in rows])
    db.executemany("INSERT INTO forgotten(path, doc_id, at) VALUES (?, ?, ?) ON CONFLICT(path) DO NOTHING",
                   [(came.names[p], "file:" + came.names[p], at) for p, at in rows])
    C.meta_set(db, "forgotten_from_016", mark)
    db.commit()


def forgotten_archives(db):
    """An older version notes a file it forgets in an archive by the archive's path: it doesn't know that others have
    the path too. The archive stays forgotten, since it keeps only the last of several such files, and the name of that
    one goes from the note. Commits."""
    if db.execute("UPDATE forgotten SET doc_id=substr(doc_id, 1, instr(doc_id, '//') - 1) WHERE path IS NOT NULL AND "
                  "doc_id LIKE 'file:_%//%'").rowcount:
        C.meta_set(db, DUE, "full")
    db.commit()                                          # also when it was none: the statement began a transaction


# ------------------------------------------------------------------ nothing left to remove

def unsettle(db):
    """At the start of a collect: takes the note of the last one away, that nothing which is left out is in the index
    (settled.py). Whether there was one that still held."""
    return settled.take(db, profile_store.rules_now(C.PROFILE))


def settle(db, run_id):
    """At the end of a collect that left nothing over: notes it."""
    settled.put(db, run_id, profile_store.rules_now(C.PROFILE))


class Later(Exception):
    """Something is in the way of the clean-up now; it stays due."""


def _clean_files(db):
    """Everything noted outside the index but the vectors, which gc takes (the job's Python can't open their table).
    Raises Later, OSError or sqlite3.Error when something is left for the next run."""
    if _pending(db, "page") or _pending(db, "snapshot"):
        fd = try_lock(C.P.run / "pages.lock")
        if fd is None:
            raise Later("pages")
        try:
            clean_pages(db)
        finally:
            release(fd)
    _clean_derived(db)


# ------------------------------------------------------------------ the clean-up

def _room(size):
    """Whether the volume has room to write a database of `size` bytes twice, which VACUUM may need."""
    return shutil.disk_usage(str(C.HOME)).free >= 2 * size + ROOM_SPARE


def _size(db):
    return db.execute("PRAGMA page_count").fetchone()[0] * db.execute("PRAGMA page_size").fetchone()[0]


def _checkpoint(db):
    """True once the log file is written back and empty. Its row says `busy` when a reader is in the way; nothing is
    raised then."""
    db.execute("PRAGMA busy_timeout=2000")
    try:
        return db.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()[0] == 0
    except sqlite3.OperationalError:
        return False
    finally:
        db.execute("PRAGMA busy_timeout=30000")


def _whole(db, sql):
    """Runs a statement that writes a whole index anew. False when this step has to stop meanwhile: SQLite then ends it
    and leaves everything as it was."""
    db.set_progress_handler(lambda: 1 if C.must_stop() else 0, 100)
    try:
        db.execute(sql)
        return True
    except sqlite3.OperationalError:
        if C.must_stop() is None:
            raise
        if db.in_transaction:
            db.rollback()
        return False
    finally:
        db.set_progress_handler(None, 0)


def _rewrite(db):
    return _room(_size(db)) and _whole(db, "VACUUM") and _checkpoint(db)


def owed(db):
    """What the clean-up still has to do of what the person took out or the guard refuses, or None. An index that holds
    what the person forgot before there was one gets it once."""
    v = C.meta_get(db, DUE)
    if v is None and C.meta_get(db, CLEANED) is None and db.execute("SELECT 1 FROM forgotten LIMIT 1").fetchone():
        return "full"
    if v is None and C.meta_get(db, LATER) is None and _noted(db):
        return "full"
    return v


def due(db):
    """What the clean-up has to do now, or None: what is owed, or else what is only gone from the disk, when the index
    was last written anew 24 hours ago or more. A time that is missing, damaged or still to come doesn't hold it up."""
    v = owed(db) or C.meta_get(db, LATER)
    if v != "full" or owed(db) is not None:
        return v
    last = C.parse_ts(C.meta_get(db, CLEANED))
    return None if last is not None and 0 <= time.time() - last.timestamp() < LATER_S else v


def _noted(db):
    return db.execute("SELECT 1 FROM to_clean WHERE what!='vector' LIMIT 1").fetchone() is not None


def log_due(db):
    """Something went whose place in the index is overwritten already (readers.names): the next clean-up only has to
    empty the log file. What is owed already, whatever it is, does that as well and stays; what is only gone from the
    disk keeps its 24 hours. In the caller's transaction."""
    if C.meta_get(db, DUE) is None:
        C.meta_set(db, DUE, owed(db) or "checkpoint")


def clean(db):
    """The clean-up when it's due, for a collect at its end, under its lock and outside a transaction. None when nothing
    was due, "done", or why it stays due: "files" (another file couldn't be cleaned), "room", "reader" (a search is
    reading), "stopped" (this step has to end), "busy", "damaged" (the list of names is, readers.names.usable, and
    SQLite can't write an index with a damaged page anew). One that writes the index anew does all there is, and the 24
    hours start again (due). When only what is gone from the disk was due, another file that couldn't be cleaned waits
    as long.

    The full-text index is made anew ('rebuild'), once for each clean-up. 'optimize' leaves removed words behind: it
    merges into one segment, but FTS5 drops the marks of what was deleted, and the words with them, only in a merge
    into the last level, and a removal of some hundred documents can leave one segment below an empty last level, which
    neither another 'optimize' nor a 'merge' touches again. FTS5's secure-delete would raise the table's version, which
    SQLite before 3.42 can't read, and makes the removal itself slow."""
    what = due(db)
    if what is None:
        return None
    t = time.monotonic()
    out, mark = "done", LATER if owed(db) is None else DUE
    try:
        # beside "checkpoint", what LATER stands for came after the index was written anew: its turn is still to come
        noted = _noted(db) and not (what == "checkpoint" and C.meta_get(db, LATER) == "full")
        if noted and what == "checkpoint":               # those rows name files and addresses: a new VACUUM, after them
            C.meta_set(db, DUE, "files")
            db.commit()
        try:
            if noted:
                _clean_files(db)
        except (Later, OSError, sqlite3.Error) as e:
            if db.in_transaction:
                db.rollback()
            C.log_event("clean-up-waits", part="files", error=str(e) if isinstance(e, Later) else type(e).__name__)
            out = "files"
        if out == "done" and (what == "files" or noted):
            what = "full"                                # the notes of it were in the index until now
        if what == "full":
            if not _names().usable(db):
                C.log_event("clean-up-waits", part="index", error="damaged")
                return "damaged"
            if not _room(_size(db)):
                C.log_event("clean-up-waits", part="index", error="room")
                return "room"
            if not _whole(db, "INSERT INTO fts(fts) VALUES ('rebuild')"):
                C.log_event("clean-up-waits", part="index", error="stopped")
                return "stopped"
            db.commit()
            if not _whole(db, "VACUUM"):
                C.log_event("clean-up-waits", part="index", error="stopped")
                return "stopped"
            db.execute("DELETE FROM meta WHERE key=?", (LATER,))
            C.meta_set(db, mark, "checkpoint" if out == "done" else "files" if mark == DUE else "full")
            C.meta_set(db, CLEANED, C.now_iso())
            db.commit()
        if not _checkpoint(db):
            C.log_event("clean-up-waits", part="index", error="reader")
            return "reader"
        if out == "done":
            db.execute("DELETE FROM meta WHERE key=?", (mark,))
            if C.meta_get(db, CLEANED) is None:
                C.meta_set(db, CLEANED, C.now_iso())
        elif mark == DUE:
            C.meta_set(db, DUE, "files")
        db.commit()
    except sqlite3.OperationalError as e:                # another writer, or a disk that filled up meanwhile
        if db.in_transaction:
            db.rollback()
        C.log_event("clean-up-waits", part="index", error=C.error_words(e)[:100])
        return "busy"
    if out == "done":
        C.log_event("cleaned", seconds=round(time.monotonic() - t, 1))
    return out


# ------------------------------------------------------------------ an app's entries

def _off(env):
    """(the stamp of the profile's file, the sources that are off in it), or (None, None) when that can't be told."""
    stamp = profile_store.stamp(env=env)
    seen = profile_store.read(env=env)
    if stamp is None or seen.profile is None or profile_store.stamp(env=env) != stamp:
        return None, None
    return stamp, set(S.off_sources(seen.profile))       # one whose plug-in is gone, too


def app_delete(source, env=None):
    """The person said yes to deleting what the index holds of an app that is off (a source's name). Call it once the
    switch is off in the profile; else it's a ValueError. The yes is for this one time of being off: it belongs to the
    profile's file as it is now. hayfind's own changes to the profile carry it on (profile_store.carry_apps) unless they
    switch something on; any other change of the file ends it, since the app may have been on in between, whether or not
    a collect ran then. So a removal that was cut off is finished by the next run, and an old yes never counts."""
    with profile_store._state_locked(env):               # no command of hayfind's changes the profile meanwhile
        stamp, off = _off(env)
        if off is None or source not in off:
            raise ValueError("%s isn't switched off" % source)
        profile_store.put_apps(dict(profile_store.apps_said(env), **{source: {"at": C.now_iso(), "profile": stamp}}),
                               env)


def app_keep(source, env=None):
    """Takes that yes back: for whoever switches the app on, or answers no."""
    if source in profile_store.apps_said(env):
        with profile_store._state_locked(env):
            profile_store.put_apps({k: v for k, v in profile_store.apps_said(env).items() if k != source}, env)


def apps_to_delete(profile=None, env=None):
    """The sources whose entries go: the person said yes, the profile's file is still the one of that yes, and the app
    is off in it and in `profile` (None: only in it)."""
    said = profile_store.apps_said(env)
    if not said:
        return set()
    stamp, off = _off(env)
    if off is None:
        return set()
    if profile is not None:
        off = off & S.off_sources(profile)
    return {s for s, yes in said.items() if s in off and yes["profile"] == stamp}


def apps_now(profile):
    """apps_to_delete() for a step that is about to delete. A yes that doesn't count any more is taken away here."""
    good = apps_to_delete(profile)
    if set(profile_store.apps_said()) - good:
        with contextlib.suppress(OSError, ValueError), profile_store._state_locked(None):      # it counts for nothing
            stamp, off = _off(None)                                                            # as it stands, too
            if off is not None:
                profile_store.put_apps({s: y for s, y in profile_store.apps_said().items()
                                        if s in off and y["profile"] == stamp})
    return good


# ------------------------------------------------------------------ what the rules say of a document

REFUSED, RULE, DISK, ONLY_HERE, UNSURE, OTHER_NAME = "refused", "rule", "disk", "only_here", "unsure", "other_name"
MARKER, BROWSER, LINK = "marker", "browser", "link"      # Judge.sign: what on the disk a DISK is for
_BY_NAME = (locations.HIDDEN, locations.DEFAULT_SKIP, locations.TOOL_FOLDER, locations.DIR_NAME, locations.PATTERN)


def no_downloads():
    """Before the first look at a folder: the rules look for a marker file inside each one, and macOS would fetch the
    list of a folder that is only in iCloud for that. From here on such a look fails, for this process and what it
    starts, and what the disk doesn't say keeps the document. A collect does the same (collect.run)."""
    C.downloads_off()


def rules_of(profile):
    """The files reader's rules for a config.Profile that isn't the one this process started with."""
    return locations.Rules(locations.settings(profile.get))


def _plain(path):
    """A path to compare as it is written: in the usual spelling, letter case aside."""
    from hayfind import guard as G                       # not at the top: a deny-list that can't be read refuses there
    return G._without_data_volume(C.nfc(locations._usual(path) if locations._system_spelling(path) else path)).casefold()


class Judge(object):
    """What the rules say of documents: ask() gives one of REFUSED, RULE, DISK, ONLY_HERE, UNSURE, OTHER_NAME, or None
    for one that stays. After a DISK `sign` is MARKER, BROWSER or LINK."""

    def __init__(self, db, rules):
        self.db, self.rules = db, rules
        self.targets = dict(db.execute("SELECT doc_id, target FROM link_targets")) \
            if "link_targets" in _tables(db) else {}
        self.kinds = {"file": self._any_file} if S.is_builtin("file") else {}
        self._archives = {}                              # id -> (what holds for the archive itself, its sign)
        for name, fn in (("convo", self._convo), ("note", self._note), ("reminder", self._reminder)):
            if S.is_builtin(name):
                self.kinds[name] = fn
        from hayfind import file_links
        from hayfind.readers import apple
        self._stores, self._rows = {}, None
        self._flat = apple.flat(rules, file_links.leads(db)) if apple._raw_mode() else None
        self.gone = 0                                    # files that go and whose original is gone
        self.sign = None

    def ask(self, doc_id, source, path, extra):
        self.sign = None
        if source == "page":                             # a web page lies in no folder
            return None
        try:
            return self.kinds.get(source, self._plug_in)(doc_id, source, path, extra)
        except (OSError, ValueError, locations.CantTell, self.rules.G.Refused):
            return UNSURE

    def name(self, p, a, is_dir=False):
        """ask() for an entry of the list of names, whose place `p` the Answer `a` of read() leaves out. After an UNSURE
        `sign` is None, or MISSING when only the folder of the row that indexes it isn't there now."""
        self.sign = None
        try:
            if a.rule in (locations.NO_ROW, locations.LEFT_OUT) and self._row_reads(p):
                self.sign = locations.MISSING
                return UNSURE
            return self._why(p, a, is_dir=is_dir)
        except (OSError, ValueError, locations.CantTell, self.rules.G.Refused):
            return UNSURE

    def _why(self, p, a, doc_id=None, names=True, is_dir=False):
        """REFUSED, RULE, DISK or UNSURE for the Answer `a` that leaves out `p`. `names`: read()'s, for a file; else
        left_out()'s, where names don't count. The guard's sure no comes first, then the person's own words about the
        place or where its link leads, then what lies on the disk."""
        r, L = self.rules, locations
        t = a.target if a.rule == L.LINK_TARGET and a.target is not None else a
        if t.rule == L.OWN_FOLDER:
            return REFUSED
        real = None
        if t.rule == L.DENIED:
            sure, real = self._refused(p, is_dir)
            if sure:
                return REFUSED
        if t.rule in (L.DENIED, L.MARKER) or a.rule in (L.LINK_FOLDER, L.LINK_OUTSIDE):
            said = r.own_words(p, names)
            if said.known and not said.yes and (names or said.rule == L.LEFT_OUT):
                if names and said.rule in (L.NO_ROW, L.LEFT_OUT) and self._row_reads(p):
                    return UNSURE                        # its folder isn't one now, so its row doesn't count today
                return self._by_rule(p, said)
            to = r.follow(p)
            if to.stored != r.place(p).stored:
                said = r.own_words(to, names)
                if said.known and not said.yes and (said.rule == L.LEFT_OUT or (
                        said.rule in _BY_NAME and self.targets.get(doc_id) == to.stored)):
                    return RULE
            if t.rule != L.DENIED:
                return self._on_disk(MARKER if t.rule == L.MARKER else LINK)
            if real is not None and r.G._profile_above(os.path.dirname(real)):
                return self._on_disk(BROWSER)
            return UNSURE                                # a guess of the guard's: right for reading, not for deleting
        if a.rule == L.LINK_TARGET:                      # what a new target isn't in, the person may not know of
            return RULE if t.rule == L.LEFT_OUT or self.targets.get(doc_id) == a.folder else self._on_disk(LINK)
        return self._by_rule(p, a)

    def _by_rule(self, p, a):
        """RULE, or DISK for a name that `p` doesn't have itself: then a folder on its way is a link now, and leads to
        a place with such a name."""
        fold = self.rules.G.folded
        if a.rule in _BY_NAME and fold(os.path.basename(a.folder)) not in fold(p).split("/"):
            return self._on_disk(LINK)
        return RULE

    def _on_disk(self, sign):
        self.sign = sign
        return DISK

    def _refused(self, p, is_dir=False):
        """(whether the guard refuses `p`, or the place it leads to, for sure; that place, None when it can't be
        followed)."""
        r = self.rules
        if any(r.G.refused_for_sure(q, is_dir, r._seen) for q in {p, r.place(p).stored}):
            return True, None
        try:
            real = r.G._resolve(p, r._seen, is_dir=None)
        except r.G.Refused as e:
            return e.sure, None
        return r.G.refused_for_sure(real, is_dir, r._seen), real

    def _any_file(self, doc_id, source, path, extra):
        """A file, or one in an archive: what holds for the archive holds for it, and then its name inside counts."""
        if not members.is_member(doc_id):
            why = self._file(doc_id, source, path, extra)
            return why if why is not None or self.rules.s.archives else self.inside(doc_id, path)
        a = members.archive_of(doc_id)
        if a not in self._archives:
            why = self._file(a, source, path, extra)
            self._archives[a] = why, self.sign
        why, self.sign = self._archives[a]
        return why if why is not None else self.inside(doc_id, path)

    def inside(self, doc_id, path):
        """ask() for the names of a file in an archive alone, which stays by its own place, and for whether archives are
        looked into at all, which is asked of the archive's document too."""
        self.sign, r = None, self.rules
        try:
            p = r.where(C.nfc(path))
            a = r.left_inside(p, doc_id) if p is not None else None
        except (OSError, ValueError, r.G.Refused):
            return UNSURE
        if a is None or r.old and a.rule not in (locations.DENIED, locations.ARCHIVES_OFF):   # its reader takes them out
            return None
        return REFUSED if a.rule == locations.DENIED else RULE

    def _file(self, doc_id, _source, path, _extra):
        r = self.rules
        p = r.where(C.nfc(path or doc_id[len("file:"):]))
        if p is None:
            return UNSURE
        a = r.read(p)
        if r.old:                                        # an older profile: 0.1.6's way (collect._deletes), which
            why = self._why(p, a, doc_id) if a.known and not a.yes else None     # leaves a refused root's documents
            return why if why == REFUSED or (why == DISK and self.sign == BROWSER) else None
        if not a.known:
            return UNSURE
        if a.gone:
            return None
        if not a.yes:
            if a.rule in (locations.NO_ROW, locations.LEFT_OUT) and self._row_reads(p):
                return UNSURE                            # its folder isn't one now, so its row doesn't count today
            why = self._why(p, a, doc_id)
            self.gone += why != UNSURE and r.place(p).kind is None
            return why
        t = self.targets.get(doc_id)
        if t is not None:                                # what was read through a link, wherever that leads now
            b = r.read(t)
            if b.known and not b.yes and not b.gone:
                return self._why(t, b)
        pl = r.place(p)
        names = r.ids(p) if pl.kind is not None else ()
        if names and C.nfc(path) not in names and not r.respelled(p, pl):
            for n in names:
                if self.db.execute("SELECT 1 FROM documents WHERE doc_id=?", ("file:" + n,)).fetchone():
                    return RULE                          # the same file is in the index under the name it has now
            return OTHER_NAME
        return None

    def _row_reads(self, p):
        """Whether the innermost row that holds `p`, as they are written, is an indexed one."""
        if self._rows is None:
            self._rows = []
            for row in self.rules.s.rows or ():
                for q in {row.path, os.path.realpath(row.path)}:
                    self._rows.append((_plain(q), row.index))
            self._rows.sort(key=lambda x: len(x[0]), reverse=True)
        p = _plain(p) + "/"
        return next((index for q, index in self._rows if p.startswith(q.rstrip("/") + "/")), False)

    def _place(self, path, rules=None):
        a = (rules or self.rules).left_out(path)
        if not a.known:
            return UNSURE
        return self._why(path, a, names=False) if a.yes else None

    def _convo(self, _doc_id, _source, path, _extra):
        if not path:
            return None
        p = path if path.startswith("/") else os.path.join(str(C.PROJECTS), path)
        why = self._place(p)
        if why in (None, UNSURE):
            return why
        try:
            os.lstat(p)
        except FileNotFoundError:
            return ONLY_HERE
        return why

    def _store(self, path):
        if path not in self._stores:
            why = self._place(path, self._flat)
            self._stores[path] = RULE if why == REFUSED else why    # the guard lets hayfind's own reader in there
        return self._stores[path]

    def _note(self, *_a):
        return self._store(str(C.NOTES_DB))

    def _reminder(self, _doc_id, _source, _path, extra):
        name = extra.get("store")
        whole = self._store(str(C.REM_DIR))
        if whole not in (None, UNSURE) or not isinstance(name, str) or "/" in name:
            return whole
        return self._store(os.path.join(str(C.REM_DIR), name))

    def _plug_in(self, _doc_id, source, path, _extra):
        if not path or "://" in path:
            return None
        if not path.startswith("/"):
            places = [str(p) for p in C.ROOTS.get(source, [])]
            if len(places) != 1:
                return None
            path = os.path.join(places[0], path)
        return self._place(path)


def _documents(db):
    """(doc_id, source, path, extra) of every document; extra is only read for a reminder."""
    for d, source, path, extra in db.execute("SELECT doc_id, source, path, CASE source WHEN 'reminder' THEN extra END "
                                             "FROM documents").fetchall():
        try:
            e = json.loads(extra) if extra else {}
        except ValueError:
            e = {}
        yield d, source, path, e if isinstance(e, dict) else {}


def _by_these(db, rules, ids):
    """Those archives of the files in `ids` whose entries were written by `rules`, and so without a name that these leave
    out."""
    out = set()
    for a in members.by_archive(ids):
        for path, key in db.execute("SELECT path, source_key FROM documents WHERE doc_id=? AND source='file'", (a,)):
            p = rules.where(C.nfc(path))
            if p is not None and not key.startswith(members.PART) and "/" in key:
                from hayfind.readers import in_archive
                if key.rpartition("/")[2] == in_archive.rules_mark(rules.within(p)):
                    out.add(a)
    return out


GOES = (RULE, REFUSED, DISK)
Count = collections.namedtuple("Count", "docs only_here kept_chats pages held refused unsure signs")


def count(profile, apps=(), only=None):
    """How many files and entries would go under the rules of `profile` (a config.Profile, saved or not), without removing
    anything, or None without an index that can be read. Count: `docs` {source: how many go}, `only_here` how many of
    those exist nowhere else any more, `kept_chats` conversations that are left out and stay because their transcript is
    gone, `pages` web pages that go because only these conversations link to them, `held` how many only something on the disk leaves out
    (over the cap they stay) and `signs` {MARKER, BROWSER or LINK: how many of those}, `refused` how many of `docs`
    hayfind never reads, `unsure` how many the disk doesn't say it of now. `apps` are the sources whose entries the
    person is asked about; `only` the sources to count. Downloads nothing from iCloud (no_downloads)."""
    if not C.P.index_db.exists():
        return None
    no_downloads()
    try:
        db = C.open_index(readonly=True)
    except (OSError, sqlite3.Error):
        return None
    try:
        judge, units = Judge(db, rules_of(profile)), set()
        docs, n, sids, here, signs = collections.Counter(), collections.Counter(), set(), 0, collections.Counter()
        for d, source, path, extra in _documents(db):
            if only is not None and source not in only:
                continue
            if source in apps:
                why = RULE
                if source == "convo" and path and not os.path.lexists(os.path.join(str(C.PROJECTS), path)):
                    here += 1
            else:
                why = judge.ask(d, source, path, extra)
            unit = members.archive_of(d)                 # an archive and what is in it count as one file
            if (unit, why) in units or why in GOES and unit in units:
                continue
            units.update(((unit, why), unit) if why in GOES else ((unit, why),))
            n[why] += 1
            if why == DISK:
                signs[judge.sign] += 1
            if why in GOES:
                docs[source] += 1
                if source == "convo":
                    sids.add(d[len("convo:"):])
        pages = sum(1 for has in only_linked(db, sids).values() if has) if sids else 0
        return Count(dict(docs), here + judge.gone, n[ONLY_HERE], pages, n[DISK], n[REFUSED], n[UNSURE],
                     dict(signs))
    finally:
        db.close()


# ------------------------------------------------------------------ the step

class Result(object):
    """What step() did. `held` stay for the cap, by source, and `signs` {why: {source: how many}} says for what: MARKER,
    BROWSER, LINK, or RULE where nobody said yes; `unsure` how many the disk doesn't say it of; `only_here`
    conversations that stay because their transcript is gone. clear: the index holds no file the rules leave out, and
    the disk said so of each. stopped: it had to end before it deleted anything. `members`: of `docs`, those in an
    archive; commands say these apart."""

    def __init__(self):
        self.docs, self.members, self.chunks, self.pages, self.refused = 0, 0, 0, 0, 0
        self.held, self.unsure, self.only_here = collections.Counter(), 0, 0
        self.signs = {}
        self.clear, self.stopped = True, False


def said_yes(profile, kept=True):
    """Whether the person said yes to the rules of `profile` after seeing what goes. `kept` is False when a change
    made by hand couldn't be noted, and then no yes counts (profile_store.after_hand_edit)."""
    try:
        return kept and profile_store.accepted() == profile_store.rules_now(profile)
    except (OSError, ValueError):
        return False


def step(db, rules, yes, apps=(), seen=(), used=None, allow=False, stop=None, agreed=False):
    """Takes out what `rules` leave out, by the rules and never by a list: Result. `yes`: the person said yes to these
    rules, so as many go as have to; without it, and for what only something on the disk leaves out, a run deletes at
    most C.DELETE_CAP of a source, together with the `used` ones it already deleted. An archive and the files in it count
    as one. What the guard refuses for sure goes always. `agreed`: only what the person said yes to goes, with `yes`
    what the rules leave out and the guard surely refuses, and the `apps`; the rest stays, whatever the cap. `apps`:
    sources that go whole (apps_to_delete). `seen` are the documents this run has just read by the same rules. `stop()`
    is asked before anything is deleted. Commits."""
    out, judge = Result(), Judge(db, rules)
    free, capped, total = [], collections.defaultdict(list), collections.Counter()
    for d, source, path, extra in _documents(db):
        inside = members.is_member(d)
        total[source] += not inside
        if source in apps:
            free.append(d)
            continue
        if members.archive_of(d) not in seen:
            why = judge.ask(d, source, path, extra)
        elif inside or source == "file" and not rules.s.archives:    # the archive stays: what the rules say of the rest
            why = judge.inside(d, path)
        else:
            why = None
        if why == REFUSED and agreed and not yes:
            out.clear = False
        elif why == REFUSED or (why == RULE and yes):
            free.append(d)
            out.refused += why == REFUSED
        elif why in (RULE, DISK):
            capped[source].append((d, judge.sign or RULE))
        elif why == ONLY_HERE:
            out.only_here += 1
        elif why == OTHER_NAME:
            out.clear = False
        elif why == UNSURE:
            out.unsure += 1
            out.clear = out.clear and source != "file"
    for source, ids in capped.items():
        before = (used or {}).get(source, 0)
        cap = max(C.DELETE_CAP[0], int((total[source] + before) * C.DELETE_CAP[1]))
        files = {members.archive_of(d): sign for d, sign in reversed(ids)}
        if agreed or (before + len(files) > cap and not allow):
            out.held[source], out.clear = len(files), False
            for sign, n in collections.Counter(files.values()).items():
                out.signs.setdefault(sign, {})[source] = n
            C.log_event("removal-held", source=source, held=len(files), total=total[source], cap=cap)
        else:
            free += [d for d, _sign in ids]
    if not free:
        return out
    if stop is not None and stop():                      # the next run asks again
        out.clear, out.stopped = False, True
        return out
    gone = remove(db, free, pages_too=True, listed=_by_these(db, rules, free))
    out.docs, out.chunks, out.pages = gone.docs - gone.pages, gone.chunks, gone.pages
    out.members = gone.members
    db.commit()
    C.log_event("removed", n=out.docs, pages=out.pages, refused=out.refused)
    return out


def note_held(db, out, profile):
    """After a step() that asked about every document: what it held, for the rules of `profile`, so that status can say
    why it stays. Commits."""
    if out.stopped:
        return
    if out.signs:
        C.meta_set(db, settled.HELD, json.dumps({"rules": profile_store.rules_now(profile), "signs": out.signs},
                                                sort_keys=True))
    else:
        db.execute("DELETE FROM meta WHERE key=?", (settled.HELD,))
    db.commit()


def drop_store_copies(db, rules, apps=()):
    """Deletes hayfind's own copies of the Notes and Reminders stores whose entries went for good: the store is left
    out, or the person had the app's entries deleted. An app that is only off keeps its copy."""
    from hayfind.readers import apple
    judge = Judge(db, rules)
    out = []
    held = {d.split(":")[1] if s == "reminder" else s for s, d in db.execute(
        "SELECT source, doc_id FROM documents WHERE source IN ('note', 'reminder')")}
    for folder in (C.P.stores, C.P.stores / "raw"):
        try:
            names = sorted(os.listdir(str(folder)))
        except OSError:
            continue
        for n in names:
            m = re.fullmatch(r"(.+\.sqlite)(\.tmp)?(-wal|-shm|-journal)?", n)     # .tmp: a copy that was cut off
            if m is None:
                continue
            source = "note" if m.group(1) in ("NoteStore.sqlite", C.NOTES_DB.name) else "reminder"
            if (source if source == "note" else n[5:13]) in held:
                continue
            gone = source in apps
            if not gone:
                try:
                    why = judge._note() if source == "note" else judge._reminder(None, None, None,
                                                                                 {"store": m.group(1)})
                except (OSError, ValueError, locations.CantTell):
                    continue
                gone = why in (RULE, DISK)
            if gone:
                out.append(folder / (m.group(1) + (m.group(2) or "")))
    for p in sorted(set(out)):
        apple._unlink_db(p)
    return len(set(out))


# ------------------------------------------------------------------ copies in staging/

def sweep_staging(whole=False):
    """Deletes what a run that was killed left in staging/, copies of the person's files and texts. For whoever holds
    the collect lock: a run that lives has it, so nothing of one is there. The folder of a guided setup stays
    (made.py), but for a run (`whole`), as does a staging/ that is a link: a run takes the link away and makes a folder in
    its place, and nothing in the folder it leads to is touched."""
    try:
        mode = os.lstat(str(C.P.staging)).st_mode
    except FileNotFoundError:
        return
    if stat.S_ISLNK(mode) and whole:
        os.unlink(str(C.P.staging))                      # when that fails, the run does: its copies go nowhere else
        C.log_event("staging-link")
    if not stat.S_ISDIR(mode):
        return
    for e in os.scandir(str(C.P.staging)):
        if whole or not e.name.startswith("setup-"):
            take_away(e.path)


def take_away(path):
    """Deletes a file or a folder of staging/, also where a folder or a file in it can't be written. What stays all the
    same is logged, and the next run tries again. A link goes, not what it leads to."""
    def delete():
        if os.path.isdir(path) and not os.path.islink(path):
            shutil.rmtree(path, ignore_errors=True)
        else:
            with contextlib.suppress(OSError):
                os.unlink(path)
        return not os.path.lexists(path)

    def free(p):
        with contextlib.suppress(OSError):
            st = os.lstat(p)
            folder = stat.S_ISDIR(st.st_mode)
            if not folder and (stat.S_ISLNK(st.st_mode) or st.st_nlink > 1):
                return                                   # what it leads to, or is as well, isn't ours
            os.chflags(p, 0)
            os.chmod(p, 0o700)
            if folder:
                for name in os.listdir(p):
                    free(os.path.join(p, name))
    if not delete():
        free(path)
        if not delete():
            C.log_event("staging-left", name=os.path.basename(path))


# ------------------------------------------------------------------ making the others stop

def try_lock(path):
    """An fd that holds the lock at `path`, or None while another process has it."""
    SF.make(C.P.run, C.HOME)                             # never the state folder itself (statefolder.Missing)
    fd = os.open(str(path), os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return fd
    except OSError as e:
        os.close(fd)
        if e.errno in (errno.EWOULDBLOCK, errno.EAGAIN):
            return None
        raise


def release(fd):
    fcntl.flock(fd, fcntl.LOCK_UN)
    os.close(fd)


def sign(fd):
    """Whoever takes the collect or the page lock writes its pid into it: a run from before 0.1.7 doesn't, and can't be
    asked to stop. When it can't be written (a full disk) the lock is held all the same; whoever waits then only says
    something else (_can_be_asked)."""
    try:
        os.ftruncate(fd, 0)
        os.pwrite(fd, b"%d\n" % os.getpid(), 0)
    except OSError as e:
        C.log_event("lock-unsigned", error=type(e).__name__)


def _can_be_asked(path):
    try:
        with open(str(path)) as f:
            pid = int(f.read(20))
        os.kill(pid, 0)
        return True
    except PermissionError:
        return True
    except (OSError, ValueError):
        return False


@contextlib.contextmanager
def make_way(wait=None, say=None, pages=True, tick=0.05):
    """Asks the collect, re-read or page fetch that is running to stop, waits until its lock is free, and holds the
    collect lock (and with `pages` the page lock) inside the block. Gives the locks it didn't get: none, unless `wait`
    seconds (None: no limit) weren't enough. `say` is called once when it has to wait, with "busy", or "old" for a run
    from before 0.1.7, which can't be asked. The second lock is only taken with the first in hand, so two that wait
    never hold what the other one needs (the order: common.py, at WAY_FILE)."""
    if not C.HOME.is_dir():
        yield [C.P.collect_lock]
        return
    want = [C.P.collect_lock] + ([C.P.run / "pages.lock"] if pages else [])
    held, way = {}, None
    end = None if wait is None else time.monotonic() + wait
    try:
        while True:
            for p in want[len(held):]:
                fd = try_lock(p)
                if fd is None:
                    break
                held[p] = fd                             # before anything that may fail
                sign(fd)
            left = want[len(held):]
            if not left:
                break
            if way is None:
                way = try_lock(C.P.run / C.WAY_FILE)
            if say is not None:
                say("busy" if _can_be_asked(left[0]) else "old")
                say = None
            if end is not None and time.monotonic() >= end:
                break
            time.sleep(tick)
        if way is not None:
            release(way)
            way = None
        if C.P.collect_lock in held:
            _finish_move()
            with contextlib.suppress(OSError):           # no reason to leave what goes in the index
                sweep_staging()
        yield left
    finally:
        for fd in list(held.values()) + ([way] if way is not None else []):
            release(fd)


def _finish_move():
    """Whoever takes the collect lock first ends a folder's move that was cut off: until then the index has names the
    rules don't know. Raises moving.Unfinished when it can't."""
    from hayfind import moving
    moving.finish()


Applied = collections.namedtuple("Applied", "done docs pages held only_here unsure in_archives", defaults=(0,))


def apply_now(wait=None, say=None):
    """For a command that has just written the profile: has whatever runs stop, and takes out what the profile's rules
    leave out, and the entries of apps the person had deleted, so that no search finds them once this returns.
    Applied: `docs` without the files in archives, of which `in_archives` has the number; `done` is False when it
    couldn't get the lock in `wait` seconds or the profile can't be used, and then the next collect does it. The files
    are cleaned by a collect as well (clean()). From here on this process downloads nothing from iCloud
    (no_downloads)."""
    from hayfind import syncs
    no_downloads()
    with make_way(wait, say) as left:
        if left:
            return Applied(False, 0, 0, {}, 0, 0)
        if not C.P.index_db.exists():
            return Applied(True, 0, 0, {}, 0, 0)
        kept = True
        try:
            profile_store.after_hand_edit()
        except (OSError, ValueError):
            kept = False
        seen = profile_store.read()
        if seen.error is not None:
            return Applied(False, 0, 0, {}, 0, 0)
        db = C.open_index()
        try:
            apps, rules = apps_now(seen.profile), rules_of(seen.profile)
            syncs.leads(db, rules)
            r = step(db, rules, said_yes(seen.profile, kept), apps)
            if r.docs or r.pages:
                C.bump(db, "index_gen")
            note_held(db, r, seen.profile)
            _names().step(db, rules_of(seen.profile), listed=_names().Listed(seen.profile))
            return Applied(True, r.docs - r.members, r.pages, dict(r.held), r.only_here, r.unsure, r.members)
        finally:
            db.close()


# ------------------------------------------------------------------ the job's own step

def _paused():
    from hayfind import scheduler
    return scheduler.pause_until({"state_home": str(C.HOME)}) is not None


def _finish(db):
    """Takes out what the person said yes to and a command that was cut off left in the index: the rules that are in
    force and were agreed to, and the apps whose entries were to be deleted. How many documents. Once for each yes, and
    again while the disk didn't answer for some document or name. It reads no document, waits for the end of a pause,
    and leaves whatever nobody said yes to to a collect."""
    if _paused():
        return 0
    kept = True
    try:
        profile_store.after_hand_edit()
    except (OSError, ValueError):
        kept = False
    seen = profile_store.read()
    if seen.profile is None:
        return 0
    yes, apps = said_yes(seen.profile, kept), apps_now(seen.profile)
    if not yes and not apps:
        return 0
    mark = json.dumps([profile_store.yes_mark() if yes else None, {s: profile_store.apps_said().get(s) for s in apps}],
                      sort_keys=True)
    if C.meta_get(db, FINISHED) == mark:
        return 0
    def stop():
        return C.must_stop(now=True) or _paused()
    r, told = step(db, rules_of(seen.profile), yes, apps, stop=stop, agreed=True), True
    if r.docs or r.pages:
        C.bump(db, "index_gen")
        db.commit()
    if not r.stopped and (yes or "file" in apps):
        told = _names().step(db, rules_of(seen.profile), stop=stop, listed=_names().Listed(seen.profile), agreed=True)
    if not r.stopped and not r.unsure and told:
        C.meta_set(db, FINISHED, mark)
    db.commit()
    if yes:
        note_held(db, r, seen.profile)
    return r.docs + r.pages


def tidy():
    """For a tick on which nothing is indexed because the schedule is off: what a command that was cut off left to take
    out (_finish), and the clean-up when one is due, unless somebody holds the collect lock. An exit code."""
    if not C.P.index_db.exists():
        return 0
    no_downloads()
    fd = try_lock(C.P.collect_lock)
    if fd is None:
        return 0
    try:
        sign(fd)
        C.heed_way(True)
        _finish_move()
        with contextlib.suppress(OSError):
            sweep_staging()
        db = C.open_index()
        try:
            n = _finish(db)
            if n:
                print("removal: %d documents taken out" % n)
            if due(db) is not None and not C.must_stop(now=True):
                print("removal: clean-up %s" % clean(db))
        finally:
            db.close()
    finally:
        C.heed_way(False)
        release(fd)
    return 0


def vectors_due():
    """Whether vectors of a text the person forgot wait for `hayfind gc`, which needs the venv."""
    from hayfind.cli import venv_python
    if not C.P.index_db.exists() or not venv_python().exists():
        return False
    db = C.open_index(readonly=True)
    try:
        return "to_clean" in _tables(db) and db.execute(
            "SELECT 1 FROM to_clean WHERE what='vector' LIMIT 1").fetchone() is not None
    finally:
        db.close()


def may_copy(paths):
    """For the job's own copies of the Notes and Reminders stores (state/apple-raw): one line for each path, "yes" or
    "no". No for a store the person leaves out, and for an app that is off. This program may not look into the apps'
    folders there, so a store's path decides, not a marker file, with where the last run found the profile's folders to
    lead. An exit code: not 0 when it can't tell, and then nothing is to be copied."""
    from hayfind import file_links
    state = S.switch_state()
    try:
        leads = {}
        if C.P.index_db.exists():
            with contextlib.closing(C.open_index(readonly=True)) as db:
                leads = file_links.leads(db)
        rules, out = locations.by_text(C.rules(disk=False).s, leads), []
        for p in paths:
            source = "note" if os.path.basename(p) == C.NOTES_DB.name else "reminder"
            a = rules.left_out(p)
            out.append("no" if state.get(source) != "on" or a.yes else "yes")
    except (OSError, ValueError, sqlite3.Error, locations.CantTell) as e:
        print("removal: can't tell which stores are left out: %s" % type(e).__name__, file=sys.stderr)
        return 1
    print("\n".join(out))
    return 0


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv == ["tidy"]:
        try:
            return tidy()
        except Exception as e:                           # noqa: BLE001
            C.print_error(e)                             # the job logs it: without a path that sqlite repeats
            return 1
    if argv == ["vectors-due"]:
        return 0 if vectors_due() else 1
    if argv[:1] == ["may-copy"]:
        return may_copy(argv[1:])
    print("usage: removal tidy | vectors-due | may-copy STORE...", file=sys.stderr)
    return 2


if __name__ == "__main__":
    os.chdir(os.path.expanduser("~"))
    sys.exit(main())
