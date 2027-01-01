"""apple.py: the Apple Notes and Apple Reminders reader.

Both are read from sqlite backup copies in ~/.hayfind/stores/, never from the live databases, the way the
model benchmark's source readers do: a copy is made when the source or its -wal file changed (and always
under `collect --verify-access`), with sqlite3's backup API, which is safe beside the app's live WAL. The
copy is switched to a rollback journal so reading it never leaves a -wal beside it.

  Notes      NoteStore.sqlite → one document per note: the body is protobuf field 2 → 3 → 2 inside the
             gzipped ZDATA. Locked, deleted, "Recently Deleted" and empty shells are skipped.
             note:<ZIDENTIFIER> (Z_PK if the column is missing), header `Note: <title> · <folder> · <date>`.
  Reminders  every Data-*.sqlite holding ZREMCDREMINDER → one chunk per reminder, with its completion date
             when the column exists. rem:<store8>:<ZCKIDENTIFIER or Z_PK>.

The /bin/cp fallback: if sqlite can't open a store directly, `/bin/cp -p` copies the database and
its -wal and -shm into stores/raw/ and the backup is taken from there. When job_steps.sh has already made
those copies itself (bash keeps its own grant), it sets HAYFIND_APPLE_RAW=1 and this module reads
stores/raw/ instead of the Group Containers.

Only this module may open files under stores/ (guard's stores-owner rule checks the caller), so the
access probe for these two sources lives here too (probe()).

stdlib only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import datetime as dt
import errno
import gzip
import json
import os
import sqlite3
import subprocess
import urllib.parse
import zlib
from pathlib import Path

from hayfind import common as C
from hayfind import cuts
from hayfind import guard as G
from hayfind import statefolder as SF

APPLE_EPOCH = dt.datetime(2001, 1, 1, tzinfo=dt.timezone.utc)
STATE = "copied.json"                    # stores/copied.json: name → the source key it was copied at

# ------------------------------------------------------------------ store copies

def _raw_mode():
    return os.environ.get("HAYFIND_APPLE_RAW") == "1"


def _raw_dir():
    return C.P.stores / "raw"


def notes_source():
    return _raw_dir() / C.NOTES_DB.name if _raw_mode() else C.NOTES_DB


def reminders_dir():
    return _raw_dir() if _raw_mode() else C.REM_DIR


def _store_key(src):
    """The database's and its -wal's mtime and size. An empty -wal counts as none: a read-only open (ours
    included, on newer SQLite) leaves one behind, and its mtime says nothing about the content."""
    parts = []
    for suf in ("", "-wal"):
        try:
            st = os.stat(str(src) + suf)
        except FileNotFoundError:
            st = None
        parts.append("%d:%d" % (st.st_mtime_ns, st.st_size) if st is not None and (st.st_size or not suf) else "-")
    return "|".join(parts)


def _load_state():
    try:
        with open(str(C.P.stores / STATE), encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _save_state(state):
    p = C.P.stores / STATE
    tmp = p.with_name(STATE + ".tmp")
    fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(state, f, sort_keys=True)
    os.replace(str(tmp), str(p))


def _unlink_db(p):
    for suf in ("", "-journal", "-wal", "-shm"):
        try:
            os.unlink(str(p) + suf)
        except FileNotFoundError:
            pass


def _is_raw_copy(src):
    try:
        return Path(os.path.realpath(str(src))).parent == Path(os.path.realpath(str(_raw_dir())))
    except OSError:
        return False


def _backup(src, dst):
    """sqlite3 backup of src into a fresh dst (0600, rollback journal). The live store is opened read-only.
    A copy under stores/raw/ is our own, so it is opened read-write: Apple's SQLite refuses a read-only open
    of a WAL database whose -shm is missing ("unable to open database file"), which a raw copy can lack
    (found 2026-11-02 by test_v_e2e with a store written by a SQLite that doesn't keep -shm on close)."""
    _unlink_db(dst)
    os.close(os.open(str(dst), os.O_CREAT | os.O_WRONLY | os.O_EXCL, 0o600))
    if _is_raw_copy(src):
        s = sqlite3.connect(str(src), timeout=30)
    else:
        s = sqlite3.connect("file:%s?mode=ro" % urllib.parse.quote(str(src)), uri=True, timeout=30)
    try:
        d = sqlite3.connect(str(dst))
        try:
            s.backup(d)
            d.execute("PRAGMA journal_mode=DELETE")
            d.commit()
        finally:
            d.close()
    finally:
        s.close()


def _cp_raw(src):
    """Copy the database and its -wal and -shm files into stores/raw/ with /bin/cp -p."""
    raw = _raw_dir()
    SF.make(raw, C.HOME)                             # stores/ and stores/raw/, each 0700
    dst = raw / Path(src).name
    _unlink_db(dst)                                  # a stale -wal must never meet a fresh database
    for suf in ("", "-wal", "-shm"):
        s = str(src) + suf
        if suf and not os.path.exists(s):
            continue
        r = subprocess.run(["/bin/cp", "-p", s, str(dst) + suf], stdin=subprocess.DEVNULL,
                           capture_output=True, timeout=300)
        if r.returncode != 0:
            raise OSError(errno.EPERM, "/bin/cp couldn't copy %s: %s"
                          % (Path(s).name, r.stderr.decode("utf-8", "replace").strip()[:200]))
    return dst


def copy_store(src, name, force=False, stats=None):
    """A fresh backup copy of the store at `src` as stores/<name>, made only when the source (or its -wal)
    changed since the last copy, or when forced. Returns the copy's path. Raises on failure."""
    src = Path(src)
    G.check_root(str(src))                           # never a credential store, whatever the config says
    stores = C.P.stores
    SF.make(stores, C.HOME)                          # never the state folder itself (statefolder.Missing)
    dst = stores / name
    key = _store_key(src)
    state = _load_state()
    if not force and dst.exists() and state.get(name) == key:
        return dst
    tmp = stores / (name + ".tmp")
    try:
        try:
            _backup(src, tmp)
        except (sqlite3.Error, OSError) as e:
            if _raw_mode():
                raise
            C.log_event("store-copy-fallback", store=name, error=C.log_words(e))
            _backup(_cp_raw(src), tmp)
            _unlink_db(_raw_dir() / src.name)        # the raw copy was only a stepping stone
        _unlink_db(dst)
        os.replace(str(tmp), str(dst))
    except BaseException:
        _unlink_db(tmp)
        raise
    state[name] = key
    _save_state(state)
    if stats is not None:
        stats["stores_copied"] += 1
    return dst

# ------------------------------------------------------------------ the access probe (step 2 of a collect run)

def _read_status(path, n=100):
    try:
        G.safe_read_bytes(path, n)
        return "ok"
    except G.Evicted:
        return "evicted"
    except FileNotFoundError:
        return "missing"
    except PermissionError:
        return "denied"
    except OSError as e:
        if e.errno in (errno.EPERM, errno.EACCES):
            return "denied"
        raise


def flat(rules, held=None):
    """`rules` for raw mode, where this program may not look into the apps' folders: a place's path decides, with where
    the profile's folders lead, as `rules` find it now or, where the disk doesn't say, `held` has it
    (locations.Rules.leads())."""
    from hayfind import locations
    return locations.by_text(rules.s, rules.leads(held))


def _left_out(place, rules):
    """True when the person leaves out `place`, a store in the app's own folder. Raises guard.Changed (an OSError) when
    the disk doesn't say. In raw mode this program may not look into the app's folder at all, only /bin/cp may, so a
    marker file in there can't be seen: the place's path then decides (flat())."""
    return G.excluded(place, flat(rules if rules is not None else C.rules()) if _raw_mode() else rules)


def _notes_excluded(rules=None):
    """True when the person leaves out the Notes store: it is then neither read nor copied, probes ok (there is
    nothing to read) and yields no note. For a profile from before 0.1.7 its notes leave the index through the
    collector's delete guards; beside `locations` they stay until they are removed on purpose."""
    rules = rules if rules is not None else C.rules()
    return _left_out(C.NOTES_DB, rules) or (_raw_mode() and G.excluded(notes_source(), rules))


def _rem_stores(ctx):
    """[(path, stat)] of every Data-*.sqlite in the Reminders Stores folder, through guard.walk (which skips
    what the person leaves out and records it). In raw mode the copies are listed, so the app's own folder is asked
    about first."""
    root = str(reminders_dir())
    if _raw_mode() and _left_out(C.REM_DIR, G.rules_of(ctx)):
        G._note_excluded(ctx, "", G.rules_of(ctx))
        return []
    out = []
    for p, st in G.walk(root, ctx, max_depth=1, want=lambda n: n.startswith("Data-") and n.endswith(".sqlite")):
        name = os.path.basename(p)
        if _raw_mode() and _left_out(os.path.join(str(C.REM_DIR), name), None):  # the copy of one left out by itself
            G._note_excluded(ctx, name, G.rules_of(ctx))
        else:
            out.append((p, st))
    return out


def probe(source, fresh=False, stats=None):
    """"ok" | "denied" | "evicted" | "missing" for note or reminder: a real read of the first 100 bytes of
    each store; with fresh, also a forced backup copy of each (counted stores_copied)."""
    import collections
    stats = stats if stats is not None else collections.Counter()
    if source == "note":
        try:
            if _notes_excluded():
                return "ok"                          # left out: nothing to read, so nothing is read
        except G.Changed as e:
            C.log_event("probe-refused", source="note", reason=e.strerror)
            return "denied"
        src = notes_source()
        status = _read_status(src)
        if status == "ok" and fresh:
            try:
                copy_store(src, "NoteStore.sqlite", force=True, stats=stats)
            except (sqlite3.Error, OSError) as e:
                C.log_event("probe-copy-failed", source="note", error=C.log_words(e))
                status = "denied"
        return status
    if source == "reminder":
        root = reminders_dir()
        try:
            os.stat(str(root))                       # not os.path.isdir: a refused stat must read "denied"
        except FileNotFoundError:
            return "missing"
        except OSError as e:
            if e.errno in (errno.EPERM, errno.EACCES):
                return "denied"
            raise
        ctx = C.ScanCtx(full=False, known={}, stats=collections.Counter(), staging=C.P.staging)
        found = _rem_stores(ctx)
        if "" in ctx.unlisted:
            return "denied"
        if not found:
            if getattr(ctx, "excluded", None) or getattr(ctx, "left_out", None):
                return "ok"                          # every store left out: nothing to read
            return "missing"
        status = "ok"
        for p, _ in found:
            s = _read_status(p)
            if s == "ok" and fresh:
                try:
                    copy_store(p, os.path.basename(p), force=True, stats=stats)
                except (sqlite3.Error, OSError) as e:
                    C.log_event("probe-copy-failed", source="reminder", error=C.log_words(e))
                    s = "denied"
            if s != "ok":
                status = s if status == "ok" or s == "denied" else status
        return status
    raise ValueError("apple.probe: %r isn't note or reminder" % source)

# ------------------------------------------------------------------ helpers

def apple_dt(x):
    """A Core Data timestamp (seconds since 2001-01-01 UTC) → aware datetime in the index's zone, or None."""
    if x is None or x == "":
        return None
    try:
        return (APPLE_EPOCH + dt.timedelta(seconds=float(x))).astimezone(C.ZONE)
    except (TypeError, ValueError, OverflowError):
        return None


def _date(x):
    d = apple_dt(x)
    return d.strftime("%Y-%m-%d") if d else None


def _iso(x):
    d = apple_dt(x)
    return d.isoformat(timespec="seconds") if d else None


def _cols(db, table):
    return {r[1] for r in db.execute("PRAGMA table_info(%s)" % table)}


def _has_table(db, name):
    return db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone() is not None


def _sel(cols, name, alias="o"):
    return "%s.%s" % (alias, name) if name in cols else "NULL"

# ------------------------------------------------------------------ protobuf, just enough for a note body

def _varint(b, i):
    n = shift = 0
    while True:
        c = b[i]
        i += 1
        n |= (c & 0x7F) << shift
        if not c & 0x80:
            return n, i
        shift += 7


def pb_fields(b):
    """extra_sources.pb_fields: (field number, wire type, value) for each field of a protobuf message."""
    i = 0
    while i < len(b):
        key, i = _varint(b, i)
        num, wt = key >> 3, key & 7
        if wt == 0:
            v, i = _varint(b, i)
        elif wt == 1:
            v, i = b[i:i + 8], i + 8
        elif wt == 2:
            n, i = _varint(b, i)
            v, i = b[i:i + n], i + n
        elif wt == 5:
            v, i = b[i:i + 4], i + 4
        else:
            raise ValueError("wire type %d" % wt)
        yield num, wt, v


def pb_get(b, *path):
    for num in path:
        b = next((v for n, wt, v in pb_fields(b) if n == num and wt == 2), None)
        if b is None:
            return None
    return b


def note_text(zdata):
    """extra_sources.note_text: NoteStoreProto.document.note.note_text, U+FFFC (an attachment) blanked."""
    raw = gzip.decompress(zdata) if zdata[:2] == b"\x1f\x8b" else zdata
    t = pb_get(raw, 2, 3, 2)
    return t.decode("utf-8", "replace").replace("￼", " ").strip() if t else ""

# ------------------------------------------------------------------ notes

def _store_out(ctx, source, name):
    """Tells the collect that a store ("" for the whole app) is left out, so what isn't yielded of it isn't gone."""
    held = getattr(ctx, "stores_out", None)
    if held is None:
        _incomplete(ctx, source)
    else:
        held.add((source, name))


def _notes(ctx):
    try:
        if _notes_excluded(G.rules_of(ctx)):
            C.log_event("store-excluded", source="note")
            if not G.rules_of(ctx).old:              # the collect's removal step takes its notes, not "it's gone"
                _store_out(ctx, "note", "")
            return                                   # an older profile's go through the delete guards
    except G.Changed as e:
        C.log_event("store-copy-failed", source="note", error=e.strerror)
        _incomplete(ctx, "note")
        return
    known = [d for d in ctx.known if d.startswith("note:")]
    try:
        dst = copy_store(notes_source(), "NoteStore.sqlite", stats=ctx.stats)
    except (sqlite3.Error, OSError, G.Refused) as e:
        ctx.stats["errors"] += 1
        C.log_event("store-copy-failed", source="note", error=C.log_words(e))
        _incomplete(ctx, "note")
        return
    db = sqlite3.connect(str(dst))
    try:
        cols = _cols(db, "ZICCLOUDSYNCINGOBJECT")
        folders = {}
        if "ZTITLE2" in cols:
            folders = {pk: t for pk, t in db.execute(
                "SELECT Z_PK, ZTITLE2 FROM ZICCLOUDSYNCINGOBJECT WHERE ZTITLE2 IS NOT NULL")}
        q = ("SELECT o.Z_PK, %s, %s, %s, %s, %s, %s, %s, %s, d.ZDATA FROM ZICCLOUDSYNCINGOBJECT o "
             "JOIN ZICNOTEDATA d ON d.Z_PK = o.ZNOTEDATA"
             % tuple(_sel(cols, c) for c in ("ZIDENTIFIER", "ZTITLE1", "ZFOLDER", "ZMODIFICATIONDATE1",
                                             "ZCREATIONDATE3", "ZCREATIONDATE1", "ZISPASSWORDPROTECTED",
                                             "ZMARKEDFORDELETION")))
        rows = db.execute(q).fetchall()
    except sqlite3.Error as e:
        ctx.stats["errors"] += 1
        C.log_event("store-read-failed", source="note", error=C.error_words(e)[:300])
        _incomplete(ctx, "note")
        return
    finally:
        db.close()
    if not rows and known:                           # an empty copy where the index holds notes: not trusted
        C.log_event("store-empty", source="note", known=len(known))
        _incomplete(ctx, "note")
        return
    made = 0
    for pk, ident, title, folder, mod, cr3, cr1, locked, deleted, zdata in rows:
        if C.deadline_passed(ctx.deadline) or (ctx.limit and made >= ctx.limit):
            return
        fname = folders.get(folder)
        if locked or deleted or fname == "Recently Deleted":
            continue
        doc_id = "note:%s" % C.nfc(str(ident or pk))
        try:
            body = C.nfc(note_text(zdata)) if zdata else ""
        except (ValueError, IndexError, OSError, EOFError, zlib.error) as e:   # BadGzipFile is an OSError
            ctx.stats["errors"] += 1
            C.log_event("note-unreadable", doc=doc_id, error=str(e)[:200])
            if doc_id in ctx.known:
                yield C.Seen(doc_id)
            continue
        if not (title or body):
            continue                                     # the empty shells the registry describes
        key = "%s|%s" % (mod, fname or "")               # a move to another folder changes the header
        if not ctx.full and ctx.known.get(doc_id) == key:
            yield C.Seen(doc_id)
            continue
        title = C.nfc(title or cuts.text(body.splitlines()[0], 80))
        date = _date(mod or cr3 or cr1)
        head = "Note: %s · %s · %s" % (title, C.nfc(fname or "?"), date or "")
        made += 1
        yield C.Doc(doc_id=doc_id, source="note", title=title, date=date, date_last=date, path="",
                    content_hash=C.sha256_text(body), source_key=key,
                    chunks=[C.ChunkIn(i, "%s\n%s" % (head, piece), date) for i, piece in enumerate(C.windows(body))],
                    extra={"folder": C.nfc(fname or "")},
                    born=_iso(cr3) or _iso(cr1) or _iso(mod) or C.now_iso())

# ------------------------------------------------------------------ reminders

def _reminders(ctx):
    stores = _rem_stores(ctx)
    for name in getattr(ctx, "left_out", None) or ():
        _store_out(ctx, "reminder", name)
    if ctx.unlisted:
        _incomplete(ctx, "reminder")                 # a store that isn't read: its reminders are no gone ones
    for p, st in stores:
        if C.deadline_passed(ctx.deadline):
            return
        name = os.path.basename(p)
        store8 = name[5:13]
        prefix = "rem:%s:" % store8
        known = [d for d in ctx.known if d.startswith(prefix)]
        if C.is_dataless(st):
            _incomplete(ctx, "reminder")
            continue
        try:
            dst = copy_store(p, name, stats=ctx.stats)
        except (sqlite3.Error, OSError, G.Refused) as e:
            ctx.stats["errors"] += 1
            C.log_event("store-copy-failed", source="reminder", store=name, error=C.log_words(e))
            _incomplete(ctx, "reminder")
            continue
        db = sqlite3.connect(str(dst))
        try:
            if not _has_table(db, "ZREMCDREMINDER"):
                continue
            cols = _cols(db, "ZREMCDREMINDER")
            lists = {}
            if _has_table(db, "ZREMCDBASELIST") and "ZNAME" in _cols(db, "ZREMCDBASELIST"):
                lists = {pk: n for pk, n in db.execute("SELECT Z_PK, ZNAME FROM ZREMCDBASELIST")}
            q = ("SELECT o.Z_PK, %s FROM ZREMCDREMINDER o"
                 % ", ".join(_sel(cols, c) for c in ("ZCKIDENTIFIER", "ZTITLE", "ZNOTES", "ZCOMPLETED",
                                                     "ZCREATIONDATE", "ZLASTMODIFIEDDATE", "ZDUEDATE",
                                                     "ZCOMPLETIONDATE", "ZLIST", "ZMARKEDFORDELETION")))
            rows = db.execute(q).fetchall()
        except sqlite3.Error as e:
            ctx.stats["errors"] += 1
            C.log_event("store-read-failed", source="reminder", store=name, error=C.error_words(e)[:300])
            _incomplete(ctx, "reminder")
            continue
        finally:
            db.close()
        live = [r for r in rows if not r[10] and (r[2] or r[3])]
        if not live and known:
            C.log_event("store-empty", source="reminder", store=name, known=len(known))
            _incomplete(ctx, "reminder")
            continue
        made = 0
        for pk, ckid, title, notes, done, cr, mod, due, completed_at, lst, _deleted in live:
            if C.deadline_passed(ctx.deadline) or (ctx.limit and made >= ctx.limit):
                return
            doc_id = "rem:%s:%s" % (store8, C.nfc(str(ckid or pk)))
            key = "%s:%s" % (mod, done)
            if not ctx.full and ctx.known.get(doc_id) == key:
                yield C.Seen(doc_id)
                continue
            lname = C.nfc(lists.get(lst) or "?")
            created = _date(cr)
            meta = ["list %s" % lname, "done" if done else "open", "created %s" % (created or "")]
            if _date(due):
                meta.append("due %s" % _date(due))
            if _date(completed_at):
                meta.append("done %s" % _date(completed_at))
            t = (title or "").strip()
            n = (notes or "").strip()
            text = C.nfc(t + ("\n" + n if n else ""))
            made += 1
            yield C.Doc(doc_id=doc_id, source="reminder", title=C.nfc(t or cuts.text(n.splitlines()[0], 200)),
                        date=created, date_last=_date(mod) or created, path="",
                        content_hash=C.sha256_text(text), source_key=key,
                        chunks=[C.ChunkIn(0, "Reminder · %s\n%s" % (" · ".join(meta), text), created)],
                        extra={"list": lname, "open": not done, "due": _date(due), "done": _date(completed_at),
                               "store": name},
                        born=_iso(cr) or _iso(mod) or C.now_iso())
    if "" in ctx.unlisted or "" in ctx.evicted_dirs:  # the Stores folder itself couldn't be listed
        _incomplete(ctx, "reminder")


def _incomplete(ctx, source):
    inc = getattr(ctx, "incomplete", None)
    if inc is not None:
        inc.add(source)


def scan(ctx):
    want = getattr(ctx, "sources", None) or [spec.name for spec in READERS]
    if "note" in want:
        yield from _notes(ctx)
    if "reminder" in want:
        yield from _reminders(ctx)


# ------------------------------------------------------------------ the readers' specs

from hayfind.registry import ReaderSpec  # noqa: E402

READERS = [
    ReaderSpec(name="note", scan=scan, aliases=("notes",), label="Note", header_prefix="Note: ",
               extra_keys=("folder",), result_field="note", result_from_extra=("folder",), order=30, probe=probe,
               permissions=("full_disk_access",), named_places=(str(C.NOTES_DB), str(C.P.stores)),
               stat_keys=("stores_copied",)),
    ReaderSpec(name="reminder", scan=scan, aliases=("reminders",), label="Reminder", header_prefix="Reminder · ",
               extra_keys=("list", "open", "due", "done", "store"), result_field="reminder",
               result_from_extra=("list", "open", "due", "done"), order=40, probe=probe,
               permissions=("full_disk_access",), named_places=(str(C.REM_DIR), str(C.P.stores)),
               stat_keys=("stores_copied",)),
]
