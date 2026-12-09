"""collect.py: the collector.

    hayfind collect [--all | --incremental] [--source S …] [--limit N]
                    [--verify-access] [--deadline HH:MM] [--allow-deletes] [--json]

One run:
  1. takes run/collect.lock (a second collector exits 0, "already running"), turns iCloud downloads off for
     this process (downloads_off) and runs check_root on every root it will read;
  2. the access probe: for each source whose reader has a probe, a real read of one item (a file under each
     root, the newest transcript, the first 100 bytes of each Notes and Reminders store, what a plug-in reader's
     own probe reads). EPERM/EACCES: that source is `denied`, skipped whole, nothing in it deleted, and the run
     fails with a permission alert, though the other sources are still read (exit 6 when nothing else failed, so
     the index job goes on). A `missing` source is skipped the same way, and fails the run only when the
     user named it (a root) or the index holds its documents (_required_reason), with an alert of the same
     kind that says what is missing and the fix, never that a permission may have dropped (except for a Notes
     or Reminders copy job_steps.sh couldn't make in raw mode, which gets the permission alert as before:
     _raw_copy); any other is optional, and the run stays ok. A files root the probe left out while it read
     the others gets the root-missing alert, and the run goes on. Which alert a source gets is _alert_reason's
     rule, which doctor's reader check reads too. --verify-access also forces fresh copies of the Notes and
     Reminders stores;
  3. runs each installed reader of the registry (sources.registry(): the built-ins, the entry points, the
     profile's plugin_paths) in run order, importing its module again by name as the run reaches it.
     Changed Docs go through the secret scan about 200 at a time (redact.redact_docs), then
     replace_doc. After --deadline, readers stop between documents and the run ends cleanly, marked
     incomplete;
  4. updates last_seen for every Seen, and sets state='evicted' for every EvictedDoc;
  5. deletes, guarded three ways, only for a source whose scan finished, wasn't denied, wasn't sampled with
     --limit and didn't reach the deadline: documents under an unlisted folder are kept untouched, those
     under an evicted folder are kept as evicted, and if the rest would exceed max(20, 5 %) of the source's
     documents none are made (deletes_refused_cap, an alert; --allow-deletes lets them through once). A
     conversation that is gone is not deleted: its transcript expired, so it is set state='missing' and stays
     searchable. A document under a place the user excluded (the walk's ctx.excluded) is deleted, whatever its
     reader's on_gone says, under the same cap;
  6. bumps meta.index_gen when anything changed and writes a `runs` row with the STAT_KEYS counters (and, when the
     index job started the run, the job's run id: job_run).

A source the profile switches off (its `sources` switch false, sources.switch_state) is never read and nothing
of it is deleted; the run names it under "off". The index's recorded zone is adopted before the run takes any
time stamp. An index this code can't write (an older schema: run `hayfind migrate`) is refused in one line,
exit 5. So is a run whose deny-lists can't be put together (a plug-in folder in the profile's plugin_paths that
can't be listed, or a plug-in whose DENYLIST_EXTRA can't be read or could never match: denylist.DenyListError,
caught where the guard is imported): nothing is read, and `hayfind doctor` fails its deny_lists check for it.

Readers get a CollectCtx: ScanCtx plus `sources` (which of the module's sources to produce), `known_hash`
(doc_id → content_hash), `meta`/`meta_out` (the keys under the reader's meta_prefix), `incomplete` (sources
whose scan couldn't finish, e.g. a store that wouldn't copy), `db` (a read-only index connection for a plug-in
reader, None for the built-ins, which open their own) and `stores` (the folder it keeps lasting copies in).
Readers that only know ScanCtx still work. A plug-in reader that fails fails its own sources only.

Exit codes: 0 done (also "already running", and a clean deadline stop); 1 the run failed (a reader that
wouldn't load or failed its scan, a secret-scan failure); 2 usage; 3 ~/.hayfind missing (`hayfind setup`);
5 a root was refused, the index can't be written by this code (schema.SchemaError), or the deny-lists can't be
put together (the guard's DenyListError). Exit 6: the run failed only because it skipped sources it couldn't read
(denied, or missing where that fails the run: _required) and read the rest; the index job goes on after it.

stdlib only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import argparse
import collections
import errno
import fcntl
import importlib
import json
import os
import re
import shutil
import sqlite3
import stat
import sys
import urllib.parse
from dataclasses import dataclass, field
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))

from hayfind import common as C            # noqa: E402
from hayfind import denylist               # noqa: E402
try:
    from hayfind import guard as G         # noqa: E402
    GUARD_ERROR = None
except denylist.DenyListError as _e:      # the deny-lists can't be put together: main() refuses, in one line
    GUARD_ERROR, G = _e, None
from hayfind import redact as X           # noqa: E402
from hayfind import sources as S           # noqa: E402
from hayfind.records import KeyOnly        # noqa: E402
from hayfind import registry as R          # noqa: E402
from hayfind import schema                 # noqa: E402
from hayfind import statefolder as SF      # noqa: E402
if GUARD_ERROR is not None:                # any use of the guard here raises what its import gave
    G = S._GuardUnavailable(GUARD_ERROR)

# The five built-in readers as they were wired before the reader registry: their specs reproduce these
# (tests/test_s_reader_specs.py), and nothing here reads them any more. Which readers run, in what order,
# under which names, and which of them the access probe reads all come from sources.registry(): run order is
# `after`, then `order`, then name (convo first: its links feed pages), the probed sources are the readers
# with a probe, and every name and alias of an installed reader is taken (the command line's "chat" too).
READERS = {"convo": "hayfind.readers.convo", "file": "hayfind.readers.files",
           "note": "hayfind.readers.apple", "reminder": "hayfind.readers.apple", "page": "hayfind.readers.pages"}
ORDER = ("convo", "file", "note", "reminder", "page")   # convo first: its links feed pages
PROTECTED = ("convo", "file", "note", "reminder")       # the sources the access probe reads
ALIASES = {"convo": "convo", "conversations": "convo", "conversation": "convo", "chats": "convo",
           "page": "page", "pages": "page", "file": "file", "files": "file",
           "note": "note", "notes": "note", "reminder": "reminder", "reminders": "reminder"}
BATCH_DOCS, BATCH_CHUNKS = 200, 5000
BAD_ACCESS = ("denied", "missing")
UNLISTED_ALERT_RUNS = 3
# The index job's run id, as job_steps.sh exports it to the collect it starts (_HAYFIND_JOB_RUN): job- and the
# job's YYYYMMDD-HHMMSS stamp, nothing else.
JOB_RUN = re.compile(r"job-[0-9]{8}-[0-9]{6}")


class AlreadyRunning(Exception):
    pass


# The readers' specs come from the modules as they are installed: the registry is built here, before a run
# looks each reader's module up again by name (a failure shows again, in full, when a run asks for it).
try:
    S.registry()
except Exception:                                        # noqa: BLE001
    pass


@dataclass
class CollectCtx(C.ScanCtx):
    sources: list = field(default_factory=list)       # which of the reader's SOURCES this call should produce
    known_hash: dict = field(default_factory=dict)    # doc_id → content_hash (files_reader' KeyOnly test)
    meta: dict = field(default_factory=dict)          # index.db meta rows a reader may consult (its meta_prefix)
    meta_out: dict = field(default_factory=dict)      # meta rows the reader wants written once its docs are in
    incomplete: set = field(default_factory=set)      # sources whose scan couldn't finish: no deletes
    excluded: set = field(default_factory=set)        # prefixes guard.walk skipped for the user's exclusions

# ------------------------------------------------------------------ storing one document

def replace_doc(db, doc):
    """One document in one savepoint: upsert documents (first_seen kept), doc_tags; delete its old chunks
    (the trigger cleans fts) and insert the new ones with fts(body=fts_text(text)); for a conversation,
    its links and session_files; its doc_producer rows name the producer its reader said made its text (none
    for text read as it is), and a producer first seen in this process is noted in the derived-text store
    (derived.record: the pdftotext and textutil versions the files reader read once per run). The caller
    commits. Returns (chunks added, chunks deleted)."""
    now = C.now_iso()
    born = doc.born
    if not born:
        born = C.day_start_iso(doc.date) if doc.date else now
        C.log_event("born-missing", doc=doc.doc_id)
    extra = json.dumps(doc.extra or {}, ensure_ascii=False, sort_keys=True)
    db.execute("SAVEPOINT replace_doc")
    try:
        exists = db.execute("SELECT 1 FROM documents WHERE doc_id=?", (doc.doc_id,)).fetchone()
        deleted = db.execute("DELETE FROM chunks WHERE doc_id=?", (doc.doc_id,)).rowcount
        db.execute("DELETE FROM doc_tags WHERE doc_id=?", (doc.doc_id,))
        vals = (doc.source, doc.title or "", doc.date, born, doc.date_last, doc.path, doc.content_hash,
                doc.source_key, now, len(doc.chunks), extra)
        if exists:
            db.execute("UPDATE documents SET source=?, title=?, date=?, born=?, date_last=?, path=?, content_hash=?,"
                       " source_key=?, state='live', last_seen=?, n_chunks=?, extra=? WHERE doc_id=?",
                       vals + (doc.doc_id,))
        else:
            db.execute("INSERT INTO documents(source, title, date, born, date_last, path, content_hash, source_key,"
                       " last_seen, n_chunks, extra, doc_id, state, first_seen)"
                       " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,'live',?)", vals + (doc.doc_id, now))
        for ch in doc.chunks:
            cur = db.execute("INSERT INTO chunks(doc_id, seq, date, ts, text, text_hash, redactions)"
                             " VALUES (?,?,?,?,?,?,?)",
                             (doc.doc_id, ch.seq, ch.date, getattr(ch, "ts", None), ch.text,
                              C.sha256_text(ch.text), getattr(ch, "redactions", 0) or 0))
            db.execute("INSERT INTO fts(rowid, body) VALUES (?, ?)", (cur.lastrowid, C.fts_text(ch.text)))
        tags = {("ws", C.nfc(t)) for t in doc.ws} | {("session", C.nfc(s)) for s in doc.sessions}
        db.executemany("INSERT OR IGNORE INTO doc_tags(doc_id, kind, value) VALUES (?,?,?)",
                       [(doc.doc_id, k, v) for k, v in sorted(tags)])
        if doc.source == "convo":
            sid = doc.doc_id.split(":", 1)[1]
            db.execute("DELETE FROM links WHERE session_id=?", (sid,))
            db.executemany("INSERT OR IGNORE INTO links(url_norm, session_id, kind, first_ts) VALUES (?,?,?,?)",
                           [(C.nfc(l.url_norm), sid, l.kind, l.ts) for l in doc.links])
            db.execute("DELETE FROM session_files WHERE session_id=?", (sid,))
            db.executemany("INSERT OR IGNORE INTO session_files(session_id, path, op, first_ts, n) VALUES (?,?,?,?,?)",
                           [(sid, C.nfc(f.path), f.op, f.ts, int(getattr(f, "n", 1) or 1)) for f in doc.files])
        from hayfind import derived as D
        D.record(db, doc)
        db.execute("RELEASE replace_doc")
    except BaseException:
        db.execute("ROLLBACK TO replace_doc")
        db.execute("RELEASE replace_doc")
        raise
    return len(doc.chunks), deleted

# ------------------------------------------------------------------ the access probe

def _read_status(path, n=4096):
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


def root_status(root):
    """"ok" | "missing" | "denied" | "evicted" for a root folder, from one stat. Never os.path.isdir: it says
    False for a folder TCC won't let us stat, which would call a lost permission "missing"."""
    try:
        st = os.stat(str(root))
    except FileNotFoundError:
        return "missing"
    except OSError as e:
        if e.errno in (errno.EPERM, errno.EACCES):
            return "denied"
        if e.errno == errno.EDEADLK:
            return "evicted"
        raise
    return "ok" if stat.S_ISDIR(st.st_mode) else "missing"


def _listing(root, **kw):
    """(status, [(path, stat)], excluded) for a root, listed through guard.walk: denied when the root itself
    couldn't be listed (the walk records "" as unlisted), missing when it isn't there; `excluded` holds the
    places the walk skipped for the user's exclusions."""
    status = root_status(root)
    if status != "ok":
        return status, [], set()
    ctx = C.ScanCtx(full=False, known={}, stats=collections.Counter(), staging=C.P.staging)
    found = list(G.walk(str(root), ctx, **kw))
    excluded = set(getattr(ctx, "excluded", None) or ())
    if "" in ctx.unlisted:
        return "denied", [], excluded
    if "" in ctx.evicted_dirs:
        return "evicted", [], excluded
    return "ok", found, excluded


def _first_readable(candidates):
    """The status of the first candidate that isn't evicted (a real read), else evicted/missing."""
    status = "missing"
    for p in candidates:
        s = _read_status(p)
        if s in ("ok", "denied"):
            return s
        if s == "evicted":
            status = "evicted"
    return status


def _probe_files():
    """The files reader's probe: a real read under every root it walks (readers/files.py)."""
    from hayfind.readers import files as file_reader
    return file_reader.probe("file")


def _probe_convo():
    """The newest top-level transcript, read. A projects folder that lists but holds none is "missing", unless
    the user's exclusions took them (the walk skipped a place): then it is "ok", there is nothing to read."""
    status, found, excluded = _listing(C.PROJECTS, skip_dirs=C.SKIP_PROJECTS, max_depth=2,
                                       want=lambda n: n.endswith(".jsonl"))
    if status != "ok":
        return status
    root = str(C.PROJECTS)
    top = [(st.st_mtime_ns, p) for p, st in found
           if os.path.relpath(p, root).count("/") == 1 and not C.is_dataless(st)]
    if not top:
        return "evicted" if found else ("ok" if excluded else "missing")
    return _first_readable([p for _, p in sorted(top, reverse=True)])


def access_probe(sources, fresh_stores=False, stats=None):
    """source → "ok" | "denied" | "evicted" | "missing" for every source asked for whose reader has a probe:
    its spec's probe(source, fresh=…, stats=…) (the contract's call), a real read of one item, never just a
    stat (an incremental run only stats unchanged files). The built-in readers' probes are the _probe_*
    functions above and the Notes and Reminders reader's own. fresh_stores asks for a fresh read: that reader
    then copies every store anew (counted stores_copied in stats). A plug-in's probe that fails any other way,
    or answers something else, makes its source "denied": skipped, nothing of it deleted, the other readers
    run."""
    stats = stats if stats is not None else collections.Counter()
    out = {}
    for s in sources:
        spec = S.spec(s)
        if spec is None or spec.probe is None:
            continue
        builtin = S.is_builtin(s)
        try:
            st = spec.probe(s, fresh=fresh_stores, stats=stats)
        except G.Refused as e:
            st = "denied"
            C.log_event("probe-refused", source=s, reason=e.reason)
        except OSError as e:
            st = "denied"
            C.log_event("probe-error", source=s, errno=e.errno, error=str(e)[:200])
        except (Exception, SystemExit) as e:             # a plug-in's own failure (never ^C)
            if builtin:
                raise
            st = "denied"
            C.log_event("probe-error", source=s, error="%s: %s" % (type(e).__name__, str(e)[:200]))
        if not builtin and st not in R.PROBE_RESULTS:
            C.log_event("probe-bad-result", source=s, result=repr(st)[:80])
            st = "denied"
        out[s] = st
        C.log_event("access", source=s, status=st)
    return out

# ------------------------------------------------------------------ alerts

def _alert(kind, subject, body):
    """Through notify.alert, which sends it the way the profile's notify.backend says (24-hour debounce,
    HAYFIND_DRY_MAIL honoured). An alert never carries private text: only the step, the source, counts and the
    log path. Its subject names the step ("collect …"), never the product: notify's subject prefix carries that.
    One that can't go out (no notify module, an error, a "not sent" answer) is noted in the event log and never
    stops a run."""
    C.log_event("alert", alert=kind, subject=subject)
    try:
        from hayfind import notify
    except ImportError as e:
        C.log_event("alert-failed", alert=kind, error=repr(e)[:200])
        return
    try:
        res = notify.alert(kind, subject, body)
    except Exception as e:                               # an alert that can't go out never stops a run
        C.log_event("alert-failed", alert=kind, error=repr(e)[:200])
        return
    if str(res).startswith("not sent"):
        C.log_event("alert-failed", alert=kind, error=str(res)[:200])


def _missing_alert(db, gone):
    """(subject, body) of the alert for required sources the probe found missing: each with what is missing and the
    fix (MISSING_REQUIRED), never that a permission may have dropped, which is the alert for a denied source (and for
    a missing copy in raw mode, _raw_copy; _alert_reason decides which). Its own subject, so a later lost permission
    isn't held back by this one's debounce."""
    lines = []
    for s in gone:
        what, fix = MISSING_REQUIRED[_required_reason(db, s, "missing") or "unknown"]
        lines.append("%s: %s: %s." % (s, what, fix))
    return ("collect couldn't find %s" % ", ".join(gone),
            "collect: the access probe got %s, so %s was skipped and nothing in it was deleted.\n%s\n"
            "Every collect fails until it is fixed.\nLog: %s"
            % (", ".join("%s=missing" % s for s in gone), ", ".join(gone), "\n".join(lines), _log_path()))


def _log_path():
    return str(C.P.logs / ("events-%s.jsonl" % datetime.now(C.ZONE).strftime("%Y-%m")))

# ------------------------------------------------------------------ one reader module

def _under_any(rel, prefixes):
    return any(p == "" or rel == p or rel.startswith(p + "/") for p in prefixes)


def _by_root(source):
    """True for the built-in files reader, whose later roots name their documents, and record their folders, by
    absolute path (readers/files.py): its absolute paths are compared as they are, in their own namespace."""
    return source == "file" and S.is_builtin(source)


def _rel_for_prefixes(source, path):
    """A document's path, for the excluded/unlisted/evicted folder tests, which compare it with the prefixes its
    reader recorded relative to the folder it walked (guard.walk): an absolute path under one of the reader's
    named places is made relative to it first; a relative path, or a page's URL, is compared as it is; the files
    reader's absolute paths (a later root's) stay absolute. None for a document with no path: they don't
    apply."""
    if not path:
        return None
    p = C.nfc(path)
    if _by_root(source) and os.path.isabs(p):
        return os.path.normpath(p)
    return S.relative_to_places(source, p)


def _under(source, rel, prefixes):
    """Whether a document's path (_rel_for_prefixes) lies under one of the prefixes. For the files reader an
    absolute path is a later root's, so the first root's "" (its whole folder) never covers it."""
    if rel is None or not prefixes:
        return False
    if _by_root(source) and os.path.isabs(rel):
        prefixes = [p for p in prefixes if p]
    return _under_any(rel, prefixes)


def _flush(db, batch, staging, stats, seen):
    if not batch:
        return
    kept, counters = X.redact_docs(batch, staging)       # SecretScanError: nothing from this batch is stored
    stats.update(counters)
    for d in kept:
        added, deleted = replace_doc(db, d)
        stats["chunks_added"] += added
        stats["chunks_deleted"] += deleted
        stats["docs_changed"] += 1
        seen.add(d.doc_id)
    _record_sources(db, sorted(set(d.source for d in kept)))
    db.commit()
    del batch[:]


def _record_sources(db, names):
    """The index's sources table (when it has one) keeps every reader that has written, with the hash of its
    spec as it last wrote, so its documents stay searchable and `status` can name them once it is gone."""
    if not names or not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='sources'").fetchone():
        return
    now = C.now_iso()
    for name in names:
        sp = S.spec(name)
        db.execute("INSERT INTO sources(name, first_seen, spec_hash) VALUES (?, ?, ?) "
                   "ON CONFLICT(name) DO UPDATE SET spec_hash=excluded.spec_hash",
                   (name, now, R.spec_hash(sp) if sp is not None else None))


def _meta_prefixes(srcs):
    """The meta-key prefixes these sources' readers own (their specs' meta_prefix)."""
    out = []
    for s in srcs:
        sp = S.spec(s)
        if sp is not None and sp.meta_prefix and sp.meta_prefix not in out:
            out.append(sp.meta_prefix)
    return out


def _scan_module(db, mod, srcs, opts, staging, stats):
    """Run one reader (mod: anything with a scan(ctx) and a __name__) over its requested sources. Returns
    (ctx, seen doc_ids, finished before the deadline, documents whose state changed). The reader sees, and
    may write back, only the meta rows under its spec's meta_prefix. What the owner forgot (the forgotten
    table) never gets past it: see _Unforgotten."""
    ph = ",".join("?" * len(srcs))
    known, known_hash = {}, {}
    for doc_id, key, h in db.execute("SELECT doc_id, source_key, content_hash FROM documents WHERE source IN (%s)"
                                     % ph, srcs):
        known[doc_id], known_hash[doc_id] = key, h
    prefixes = _meta_prefixes(srcs)
    meta = {}
    for p in prefixes:
        meta.update(db.execute("SELECT key, value FROM meta WHERE substr(key, 1, ?) = ?", (len(p), p)))
    ctx = CollectCtx(full=opts["full"], known=known, stats=stats, staging=staging, limit=opts["limit"],
                     since_run=C.meta_get(db, "last_collect_ok"), deadline=opts["deadline"],
                     sources=list(srcs), known_hash=known_hash, meta=meta)
    builtin = S.is_builtin(srcs[0])
    ctx.db = None if builtin else _readonly_index()      # the built-in readers open their own
    ctx.stores = _stores_for(srcs[0], builtin)
    ids, paths = _forgotten(db)
    if ids or paths:
        mod = _Unforgotten(mod, ids, paths, stats)
    try:
        return _scan_items(db, mod, srcs, opts, staging, stats, ctx, known, prefixes)
    finally:
        if ctx.db is not None:
            ctx.db.close()


def _forgotten(db):
    """(doc ids, NFC paths) the owner removed with `forget`. A path is recorded only when it named that one
    document; a document with no path, or one of several sharing a path (a plug-in reader's rows of one file),
    is recorded by its doc id alone (path NULL)."""
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='forgotten'").fetchone():
        return frozenset(), frozenset()
    rows = db.execute("SELECT path, doc_id FROM forgotten").fetchall()
    return frozenset(d for _, d in rows if d), frozenset(C.nfc(p) for p, _ in rows if p)


class _Unforgotten(object):
    """A reader whose scan leaves out every item the owner forgot: one whose doc id was forgotten, or (a
    document, or an evicted one) whose path was. Each one left out is counted as forgotten_skipped. Since none
    reaches the run, a forgotten document is never stored again, and with nothing of it in the index nothing
    of it is deleted either."""

    def __init__(self, mod, ids, paths, stats):
        self.__name__ = mod.__name__
        self._mod, self._ids, self._paths, self._stats = mod, ids, paths, stats

    def scan(self, ctx):
        for item in self._mod.scan(ctx):
            path = getattr(item, "path", None)
            if getattr(item, "doc_id", None) in self._ids or (path and C.nfc(str(path)) in self._paths):
                self._stats["forgotten_skipped"] += 1
                continue
            yield item


def _readonly_index():
    """A read-only connection to the index for a plug-in reader's ctx.db; None when it can't be opened (the
    contract lets it be None: the reader then opens its own)."""
    try:
        return C.open_index(readonly=True)
    except Exception as e:                               # noqa: BLE001
        C.log_event("ctx-db-failed", error="%s: %s" % (type(e).__name__, str(e)[:200]))
        return None


def _stores_for(name, builtin):
    """ctx.stores: the lasting folder a reader keeps copies in between runs. The built-in readers keep theirs in
    stores/ itself, as they always have; a plug-in gets stores/readers/<its name>/, made on first use, which only
    its own module may open through the guard. stores/, stores/readers/ and its folder are made 0700 one at a time
    and tightened to 0700 when found wider (statefolder.make)."""
    if builtin:
        return C.P.stores
    d = C.P.stores / "readers" / name
    try:
        SF.make(d, C.HOME)
    except OSError as e:
        C.log_event("stores-mkdir-failed", reader=name, errno=e.errno)
    return d


def _private_dir(path):
    """`path` chmod'ed to 0700 when it is a folder that lets anyone else in; a missing one is left missing
    (statefolder.make makes them). A link is left as it is (chmod would follow it). Raises OSError."""
    try:
        st = os.lstat(str(path))
    except FileNotFoundError:
        return
    if stat.S_ISDIR(st.st_mode) and stat.S_IMODE(st.st_mode) & 0o077:
        os.chmod(str(path), 0o700)


def _scan_items(db, mod, srcs, opts, staging, stats, ctx, known, prefixes):
    """_scan_module's loop over what the reader yields, and the writes after it."""
    seen, batch, seen_only, evicted, keyonly = set(), [], [], [], []
    n_chunks = 0
    for item in mod.scan(ctx):
        if isinstance(item, C.Doc):
            if item.source not in srcs:
                C.log_event("reader-wrong-source", reader=mod.__name__, source=item.source)
                continue
            batch.append(item)
            n_chunks += len(item.chunks)
            if len(batch) >= BATCH_DOCS or n_chunks >= BATCH_CHUNKS:
                _flush(db, batch, staging, stats, seen)
                n_chunks = 0
        elif isinstance(item, C.Seen):
            seen_only.append(item.doc_id)
        elif isinstance(item, C.EvictedDoc):
            stats["evicted_skipped"] += 1
            if item.doc_id in known:
                evicted.append(item.doc_id)
        elif isinstance(item, KeyOnly):
            keyonly.append(item)
        else:
            C.log_event("reader-unknown-item", reader=mod.__name__, item=type(item).__name__)
    _flush(db, batch, staging, stats, seen)
    finished = not C.deadline_passed(opts["deadline"])
    now = C.now_iso()
    changed = 0
    for ids in _batched(seen_only):
        db.executemany("UPDATE documents SET last_seen=? WHERE doc_id=?", [(now, d) for d in ids])
        changed += _rowcount(db, "UPDATE documents SET state='live' WHERE state!='live' AND doc_id IN (%s)", ids)
    seen.update(seen_only)
    stats["docs_unchanged"] += len(seen_only) + len(keyonly)
    for k in keyonly:
        db.execute("UPDATE documents SET source_key=?, date=COALESCE(?, date), date_last=COALESCE(?, date_last),"
                   " last_seen=?, state='live' WHERE doc_id=?", (k.source_key, k.date, k.date_last, now, k.doc_id))
        seen.add(k.doc_id)
    for ids in _batched(evicted):
        changed += _rowcount(db, "UPDATE documents SET state='evicted' WHERE state!='evicted' AND doc_id IN (%s)", ids)
    seen.update(evicted)
    for k, v in ctx.meta_out.items():
        if any(str(k).startswith(p) for p in prefixes):
            C.meta_set(db, k, v)
        else:
            C.log_event("reader-meta-refused", reader=mod.__name__, key=str(k)[:80])
    db.commit()
    return ctx, seen, finished, changed


def _batched(seq, n=500):
    seq = list(seq)
    for i in range(0, len(seq), n):
        yield seq[i:i + n]


def _rowcount(db, sql, ids):
    return db.execute(sql % ",".join("?" * len(ids)), ids).rowcount


def _deletes(db, source, ctx, seen, allow, stats):
    """Step 5 of a run (the module's docstring) for one finished source; returns the number of documents changed. A reader whose spec
    says on_gone="missing" (conversations: their transcripts expire) keeps its gone documents, as missing; a
    document under a place the user excluded (ctx.excluded, what guard.walk skipped) is deleted whatever on_gone
    says, so an excluded conversation is no longer found. Both count against the one cap."""
    sp = S.spec(source)
    keep_missing = sp is not None and sp.on_gone == "missing"
    excluded = getattr(ctx, "excluded", None) or ()
    rows = db.execute("SELECT doc_id, path, state FROM documents WHERE source=?", (source,)).fetchall()
    total, gone, dropped, evict = len(rows), [], [], []
    for doc_id, path, state in rows:
        if doc_id in seen or doc_id not in ctx.known:
            continue
        rel = _rel_for_prefixes(source, path)
        if _under(source, rel, excluded):
            dropped.append(doc_id)                       # the user excluded its place: deleted
            continue
        if _under(source, rel, ctx.unlisted):
            stats["docs_kept_unlisted"] += 1             # its folder couldn't be listed: kept untouched
            continue
        if _under(source, rel, ctx.evicted_dirs):
            if state != "evicted":
                evict.append(doc_id)
            continue
        if keep_missing and state == "missing":
            continue
        gone.append(doc_id)
    changed = 0
    for ids in _batched(evict):
        changed += _rowcount(db, "UPDATE documents SET state='evicted' WHERE doc_id IN (%s)", ids)
    cap = max(C.DELETE_CAP[0], int(total * C.DELETE_CAP[1]))
    n = len(gone) + len(dropped)
    if n and n > cap and not allow:
        stats["deletes_refused_cap"] += n
        C.log_event("deletes-refused-cap", source=source, held=n, total=total, cap=cap)
        _alert("delete-cap-%s" % source, "collect held %d deletes (%s)" % (n, source),
               "collect: %d of %d %s documents look gone, over the cap of %d, so none were deleted.\n"
               "Check, then run `hayfind collect --source %s --allow-deletes` once.\nLog: %s"
               % (n, total, source, cap, source, _log_path()))
        db.commit()
        return changed
    if gone and keep_missing:
        for ids in _batched(gone):
            changed += _rowcount(db, "UPDATE documents SET state='missing' WHERE doc_id IN (%s)", ids)
        stats["docs_missing"] += len(gone)
        C.log_event("deleted", source=source, n=len(gone), missing=True)
    delete = dropped + ([] if keep_missing else gone)
    if delete:
        for ids in _batched(delete):
            stats["chunks_deleted"] += _rowcount(db, "DELETE FROM chunks WHERE doc_id IN (%s)", ids)
            changed += _rowcount(db, "DELETE FROM documents WHERE doc_id IN (%s)", ids)
        stats["docs_deleted"] += len(delete)
        extra = {"excluded": len(dropped)} if dropped else {}
        C.log_event("deleted", source=source, n=len(delete), missing=False, **extra)
    db.commit()
    return changed


# ------------------------------------------------------------------ the run

def _order(sources):
    """Source names or aliases -> installed readers' names, in run order, each once; ValueError for a word
    no installed reader answers to."""
    run = S.run_order(include_off=True)                 # a switched-off source is known; _run leaves it out
    out = []
    for s in sources:
        try:
            s = S.resolve(s)
        except KeyError:
            raise ValueError("unknown source %r (one of %s)" % (s, ", ".join(run))) from None
        if s not in out:
            out.append(s)
    return [s for s in run if s in out]


def _modules(sources):
    """[(module name, scan name, [its sources])] in run order, one entry per scan function: the readers that
    share one (a module serving two sources) are scanned together. The module is imported again by name when
    the run reaches it, so a built-in reader whose module can no longer be imported then fails its own sources
    only (one that fails while the registry is built is refused there, never reaches this, and fails the run);
    the scan name is the module attribute to call (None: call the spec's scan itself). A scan that
    names no module (a functools.partial, say) has module name None and is called as it is."""
    out = []
    for s in sources:
        sp = S.spec(s)
        name = S.module_of(s)
        attr = getattr(sp.scan, "__name__", None) if name else None
        if not isinstance(attr, str) or getattr(sp.scan, "__qualname__", None) != attr or attr.startswith("<"):
            attr = None                                  # not a module-level function: call it as it is
        for m in out:
            if m[0] == name and (m[1] == attr if attr else S.spec(m[2][0]).scan is sp.scan):
                m[2].append(s)
                break
        else:
            out.append((name, attr, [s]))
    return out


class _Reader(object):
    """What _scan_module calls: a reader module's scan, looked up when the run reaches it."""

    def __init__(self, name, scan):
        self.__name__ = name
        self.scan = scan


def _load_reader(name, attr, srcs):
    """The scan to call for these sources: the module imported again by name (ImportError when it is gone),
    then its attribute `attr`, else the spec's own scan. No module name: the spec's scan, as it is."""
    if not name:
        return _Reader("reader:%s" % srcs[0], S.spec(srcs[0]).scan)
    mod = importlib.import_module(name)
    fn = getattr(mod, attr, None) if attr else None
    return _Reader(name, fn if fn is not None else S.spec(srcs[0]).scan)


def _lock():
    SF.make(C.P.run, C.HOME)                             # never the state folder itself (statefolder.Missing)
    fd = os.open(str(C.P.collect_lock), os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError as e:
        os.close(fd)
        if e.errno in (errno.EWOULDBLOCK, errno.EAGAIN):
            raise AlreadyRunning()
        raise
    return fd


def _sweep_staging():
    """Whatever a crashed run left in staging/ (we hold collect.lock, so nothing else is using it)."""
    if not C.P.staging.is_dir():
        return
    for e in os.scandir(str(C.P.staging)):
        if e.is_dir(follow_symlinks=False):
            shutil.rmtree(e.path, ignore_errors=True)
        else:
            try:
                os.unlink(e.path)
            except OSError:
                pass


def _unlisted_streak(db, ctxs):
    """A folder unlisted three runs in a row raises an alert (its name stays in the log, not the mail).
    "Runs" counts only runs that scanned that source: the counters of sources this run didn't scan are kept,
    because the hourly job follows every full collect with `collect --source page`, which would otherwise wipe
    the streak each hour so it never reached three."""
    try:
        old = json.loads(C.meta_get(db, "unlisted_streak", "{}") or "{}")
    except ValueError:
        old = {}
    scanned = set()
    for label, _ in ctxs:
        scanned.update(label.split("+"))
    now = {k: v for k, v in old.items() if not scanned.intersection(k.split(":", 1)[0].split("+"))}
    counted = set()
    for source, ctx in ctxs:
        links = getattr(ctx, "unlisted_links", None) or ()
        for p in ctx.unlisted:
            if p in links:
                continue                                 # a link the walk stopped: no folder of its own
            k = "%s:%s" % (source, p)
            now[k] = int(old.get(k, 0)) + 1
            counted.add(k)
    C.meta_set(db, "unlisted_streak", json.dumps(now, ensure_ascii=False, sort_keys=True))
    db.commit()
    long_ = sorted(k for k in counted if now[k] >= UNLISTED_ALERT_RUNS)
    if long_:
        C.log_event("unlisted-streak", folders=long_)
        _alert("unlisted", "collect can't list %d folder(s)" % len(long_),
               "collect: %d folder(s) couldn't be listed %d runs in a row (permission or I/O), so nothing under "
               "them is updated or deleted.\nThe folders are in the log: %s"
               % (len(long_), UNLISTED_ALERT_RUNS, _log_path()))


def run(sources=None, full=False, limit=None, verify_access=False, deadline=None, allow_deletes=False):
    """One collect run (the module's docstring). Returns the stats dict (STAT_KEYS["collect"] counters, the
    access.<source> results, plus ok, run_id and incomplete, readers_refused when the registry refused a reader,
    and failed when the run is not ok: "skipped" when its only failures were sources it skipped (denied, or
    missing where that fails the run), "reader" when a reader failed besides; main exits 6 for "skipped" and 1
    for "reader"). The runs row names the index job's run (job_run) only when _HAYFIND_JOB_RUN holds one
    (_job_run). Raises AlreadyRunning, FileNotFoundError (no ~/.hayfind), guard.Refused (a root inside a
    credential store) and SecretScanError (gitleaks couldn't run: nothing from that batch was stored); the
    runs row is written either way. The sources default to every installed reader; a source whose reader is
    gone is never scanned, so nothing of it is deleted. One registry serves the whole run (sources.held()).
    A plug-in reader that fails (its probe, its import, its scan) fails its own sources only: they are marked
    incomplete, nothing of them is deleted, errors is counted and the run is not ok, and the other readers
    run. A built-in reader that fails while the registry is built is refused there (sources._discover): it
    never runs, nothing of its sources is deleted, errors is counted and the run is not ok, and the other
    readers run; searches go on and `status` names it. A source the profile switches off is never scanned (the
    stats name it under "off"); a source whose probe finds it missing fails the run only when it is required
    (_required)."""
    with S.held():
        return _run(sources, full, limit, verify_access, deadline, allow_deletes)


def _run(sources, full, limit, verify_access, deadline, allow_deletes):
    _adopt_index_zone()                                  # before this run takes any time stamp
    switches = S.switch_state()
    off = sorted(s for s, v in switches.items() if v == "off")
    sources = [s for s in _order(sources or S.run_order()) if switches.get(s) != "off"]
    refused = _refusals()
    SF.require(C.HOME)                                   # statefolder.Missing, the one wording, without it
    lock = _lock()
    now = datetime.now(C.ZONE)
    run_id = "collect-%s-%d-%s" % (now.strftime("%Y%m%d-%H%M%S"), os.getpid(), os.urandom(3).hex())
    started = C.now_iso()
    stats = collections.Counter()
    access, incomplete, ctxs = {}, set(), []
    ok, fault, changed = True, False, 0                  # fault: a reader failed (ok alone: a source was skipped)
    broken = _builtins_refused()
    if broken:                                           # a built-in that wouldn't load is a bug: the run fails
        ok, fault = False, True
        stats["errors"] += broken
    staging = C.P.staging / run_id
    db = None
    opts = {"full": full, "limit": limit, "deadline": deadline}
    try:
        C.downloads_off()
        for s in sources:
            for r in C.ROOTS.get(s, []):
                G.check_root(str(r))
        _sweep_staging()
        SF.make(staging, C.HOME, exclusive=True)         # staging/ and this run's own folder (new), each 0700
        _private_dir(C.P.stores)                        # whatever made it first, it is 0700 before a reader runs
        db = C.open_index()
        access = access_probe(sources, verify_access, stats)
        bad = sorted(s for s, v in access.items() if v in BAD_ACCESS and _required(db, s, v))
        absent = sorted(s for s, v in access.items() if v in BAD_ACCESS and s not in bad)
        if absent:
            C.log_event("sources-absent", sources=absent)
        if bad:
            ok = False
            denied = [s for s in bad if _alert_reason(db, s, access[s]) == "denied"]
            if denied:
                _alert("permission", "collect couldn't read %s" % ", ".join(denied),
                       "collect: the access probe got %s, so %s was skipped and nothing in it was deleted.\n"
                       "%s.\nLog: %s" % (", ".join("%s=%s" % (s, access[s]) for s in denied), ", ".join(denied),
                                          PERMISSION_DROPPED, _log_path()))
            gone = [s for s in bad if s not in denied]
            if gone:
                _alert("permission", *_missing_alert(db, gone))
        if _alert_reason(db, "file", access.get("file"), stats) == "roots":
            _alert("root-missing", "collect couldn't reach %d of its roots" % stats["roots_unreachable"],
                   "collect: %d of the folders the profile lists under roots are missing or can't be listed (an "
                   "unmounted volume, say), so nothing under them was updated or deleted; the other roots were "
                   "collected.\nThe folders are in the log: %s" % (stats["roots_unreachable"], _log_path()))
        for name, attr, srcs in _modules(sources):
            srcs = [s for s in srcs if access.get(s, "ok") not in BAD_ACCESS]
            if not srcs:
                continue
            if C.deadline_passed(deadline):
                incomplete.update(srcs)
                continue
            builtin = S.is_builtin(srcs[0])
            try:
                mod = _load_reader(name, attr, srcs)
            except (Exception, SystemExit) as e:         # ImportError for a built-in; anything for a plug-in
                if builtin and not isinstance(e, ImportError):
                    raise
                ok, fault = False, True
                stats["errors"] += 1
                incomplete.update(srcs)
                C.log_event("reader-missing", reader=name or srcs[0], origin=S.registry().origin(srcs[0]),
                            error="%s: %s" % (type(e).__name__, str(e)[:200]))
                continue
            try:
                ctx, seen, finished, n = _scan_module(db, mod, srcs, opts, staging, stats)
            except X.SecretScanError:
                raise
            except (Exception, SystemExit) as e:         # a plug-in's own failure (never ^C): its sources only
                if builtin:
                    raise
                db.rollback()                            # what it had stored since its last batch, if anything
                ok, fault = False, True
                stats["errors"] += 1
                incomplete.update(srcs)
                C.log_event("reader-failed", reader=mod.__name__, origin=S.registry().origin(srcs[0]),
                            error="%s: %s" % (type(e).__name__, str(e)[:200]))
                continue
            changed += n
            ctxs.append((srcs[0] if len(srcs) == 1 else "+".join(srcs), ctx))
            for s in srcs:
                if not finished or limit or s in ctx.incomplete:
                    incomplete.add(s)
                    continue
                changed += _deletes(db, s, ctx, seen, allow_deletes, stats)
        if ctxs:
            _unlisted_streak(db, ctxs)
    except BaseException:
        ok = False
        raise
    finally:
        try:
            if db is not None:
                changed += stats["docs_changed"]
                stats_out = dict(stats)
                for k in ("job_run", "failed"):          # this run's own keys, never a reader's or a probe's
                    stats_out.pop(k, None)
                for s, v in access.items():
                    stats_out["access." + s] = v
                stats_out["incomplete"] = sorted(incomplete)
                if off:
                    stats_out["off"] = off
                job_run = _job_run()
                if job_run:
                    stats_out["job_run"] = job_run
                if changed:
                    C.bump(db, "index_gen")
                if ok:
                    C.meta_set(db, "last_collect_ok", C.now_iso())
                db.execute("INSERT INTO runs(run_id, kind, started, ended, ok, stats) VALUES (?,?,?,?,?,?)",
                           (run_id, "collect", started, C.now_iso(), int(ok),
                            json.dumps(stats_out, ensure_ascii=False, sort_keys=True)))
                db.commit()
                db.close()
        finally:
            shutil.rmtree(str(staging), ignore_errors=True)
            os.close(lock)
    out = dict(stats)
    for k in ("job_run", "failed"):                      # job_run from the job alone, failed from ok and fault
        out.pop(k, None)
    for s, v in access.items():
        out["access." + s] = v
    out.update({"ok": ok, "run_id": run_id, "incomplete": sorted(incomplete)})
    job_run = _job_run()
    if job_run:
        out["job_run"] = job_run
    if not ok:
        out["failed"] = "reader" if fault else "skipped"
    if off:
        out["off"] = off
    if refused:
        out["readers_refused"] = refused
    C.log_event("collect", run_id=run_id, ok=ok, changed=out.get("docs_changed", 0),
                deleted=out.get("docs_deleted", 0), incomplete=out["incomplete"])
    return out


def _job_run():
    """The index job's run id when the job started this run (_HAYFIND_JOB_RUN, matching JOB_RUN), else None."""
    v = os.environ.get("_HAYFIND_JOB_RUN", "")
    return v if JOB_RUN.fullmatch(v) else None


def _adopt_index_zone():
    """An existing index's recorded zone, adopted before the run takes its first time stamp (run_id, started,
    the event log), so a runs row is all in the index's zone even when the profile or the system names another
    (docs/contracts.md 4.6). The meta row is read here, read-only first; Apple's SQLite (/usr/bin/python3) can't
    open a WAL index read-only while its -shm is missing (after a venv writer's last close, or a .backup copy put
    back), and then a plain open reads it (a SELECT only; it recreates the -shm, as searchlog.open_log does). An
    index with no zone, one that can't be read, or a zone this Mac doesn't know leaves the zone to the writer's
    open, which adopts it or refuses."""
    name = _index_zone_name(C.P.index_db)
    if name and name != C.ZONE_NAME:
        try:
            C.set_zone(name)
        except ValueError:                               # the writer's open logs it and refuses
            pass


def _index_zone_name(path):
    """The `timezone` meta row of the index at `path`, else None (no index, no row, or no way to read it)."""
    if not path.exists():
        return None
    ro = "file:%s?mode=ro" % urllib.parse.quote(str(path))
    for target, kw in ((ro, {"uri": True}), (str(path), {})):
        try:
            db = sqlite3.connect(target, timeout=30, **kw)
        except sqlite3.Error:
            continue
        try:
            row = db.execute("SELECT value FROM meta WHERE key='timezone'").fetchone()
            return row[0] if row and isinstance(row[0], str) else None
        except sqlite3.Error:
            continue
        finally:
            db.close()
    return None


def _required(db, source, status):
    """Whether a source the probe found absent ("missing") fails the run: a denied one always does (a lost
    permission); a missing one does only when the user named it (the files reader: exactly when the profile
    names a root, so taking every root out of the profile skips it, its documents kept) or the index already
    holds its documents (something that was there has gone). Any other missing source is optional: nothing of
    it is read or deleted, its access shows "missing", the run stays ok and no alert goes out (a Mac without
    that app or folder is no fault). The rule is _required_reason's, which _alert_reason, and with it doctor's
    reader check, reads too."""
    return _required_reason(db, source, status) is not None


def _alert_reason(db, source, status, stats=None):
    """Which alert a run sends the owner about one probed source, or None when it sends none: the one rule collect's
    alerts and doctor's reader check both read, so doctor warns exactly when a collect would alert. For a source the
    probe found absent (denied or missing) it is _required_reason's answer, except that a missing copy the index job
    makes in raw mode (_raw_copy) is "denied": "denied" is the permission alert (PERMISSION_DROPPED), "root",
    "indexed" and "unknown" the missing-source alert (MISSING_REQUIRED). For the files reader whose probe read its
    roots but left some out, missing or unlisted (counted roots_unreachable in `stats`), it is "roots": the run goes
    on, their documents kept, and the root-missing alert names how many (the folders are in the event log)."""
    if status in BAD_ACCESS:
        why = _required_reason(db, source, status)
        if why is not None and status == "missing" and _raw_copy(source):
            return "denied"
        return why
    if source == "file" and (stats or {}).get("roots_unreachable"):
        return "roots"
    return None


# What the permission alert says may have happened (a denied source, or a raw-mode copy that isn't there), as
# collect's alert and doctor's reader check say it.
PERMISSION_DROPPED = "Full Disk Access may have dropped for /usr/bin/python3 or /bin/bash"

# Why a required source the probe found missing fails the run (_required_reason), as collect's alert and doctor's
# reader check say it: what is missing, and the fix. Neither names a path, so neither carries private text.
MISSING_REQUIRED = {
    "root": ("no folder the profile lists under roots is there", "make the folder, or take it out of roots"),
    "indexed": ("what it reads isn't there, though the index holds its documents",
                "bring it back, or switch the source off in the profile's sources (its documents stay searchable)"),
    "unknown": ("what it reads isn't there, and the index can't be read to tell whether it holds its documents",
                "bring it back, or switch the source off in the profile's sources (its documents stay searchable)"),
}


def _required_reason(db, source, status):
    """Why a source the probe found absent fails the run, or None when it doesn't (_required's rule): "denied" for
    any answer but missing (a lost permission); for a missing one "root" when the user named it (the files reader,
    whenever the profile names a root), "indexed" when the index already holds its documents, "unknown" when the
    index can't be read to tell (treated as required); None for any other missing source, which is optional. db
    None: there is no index yet, so it holds no documents."""
    if status != "missing":
        return "denied"
    if source == "file" and S.is_builtin(source):
        from hayfind.readers import files as file_reader
        return "root" if file_reader.configured() else None   # no root named: nothing to read, its documents kept
    if db is None:
        return None
    try:
        held = db.execute("SELECT 1 FROM documents WHERE source=? LIMIT 1", (source,)).fetchone() is not None
    except Exception:                                    # noqa: BLE001 (can't tell: treat it as required)
        return "unknown"
    return "indexed" if held else None


def _raw_copy(source):
    """Whether a source is read from the copies job_steps.sh makes with /bin/cp (HAYFIND_APPLE_RAW=1: the built-in
    note and reminder readers). There a probe that finds nothing means bash made no copy, which a lost Full Disk
    Access explains as well as a gone store, so a required one gets the alert for a denied source, as before."""
    if source not in ("note", "reminder") or not S.is_builtin(source):
        return False
    from hayfind.readers import apple
    return apple._raw_mode()


def _refusals():
    """The readers the registry refused (a name or alias already taken, a bad spec, an unknown api, an import
    that failed), each logged with both readers and origins and, once a day, an alert that names none."""
    errs = list(S.registry().refused)
    for e in errs:
        C.log_event("reader-refused", code=e.code, reader=e.reader, origin=e.origin, other=e.other,
                    other_origin=e.other_origin, error=str(e)[:300])
    if errs:
        _alert("reader-refused", "collect refused %d reader(s)" % len(errs),
               "collect: %d reader(s) could not be registered (a name or alias another reader has, a bad spec, an "
               "unknown api or an import that failed), so their sources were not read and nothing of them was "
               "deleted. `status` names them.\nLog: %s" % (len(errs), _log_path()))
    return [str(e) for e in errs]


def _builtins_refused():
    """How many of the refusals are the package's own readers (origin builtin:): each is a bug, not a plug-in's
    problem, so a run with one is not ok."""
    return sum(1 for e in S.registry().refused if str(e.origin or "").startswith("builtin:"))

# ------------------------------------------------------------------ the command

def _parse_sources(values):
    out = []
    for v in values:
        out += [x for x in str(v).split(",") if x.strip()]
    return _order(out) if out else S.run_order()


def main(argv=None):
    from hayfind.cli import json_text, term_text        # every line below that names what a user or a file gave
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] == "collect":
        argv = argv[1:]
    ap = argparse.ArgumentParser(prog="collect", description="Index the named sources into index.db.")
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--all", action="store_true", help="re-read every document (a full rebuild)")
    mode.add_argument("--incremental", action="store_true", help="only what changed (the default)")
    try:
        readers = ", ".join(S.run_order())
    except (ValueError, R.RegistryError) as e:          # config.ProfileError is a ValueError
        print(term_text("collect: %s" % e), file=sys.stderr)
        return 2
    ap.add_argument("--source", action="append", default=[], help=readers)
    ap.add_argument("--limit", type=int, help="a sample: at most N new documents per source; nothing deleted")
    ap.add_argument("--verify-access", action="store_true", help="force fresh Notes and Reminders store copies")
    ap.add_argument("--deadline", help="HH:MM (the index's zone): stop cleanly between documents after it")
    ap.add_argument("--allow-deletes", action="store_true", help="let deletes over the cap through, once")
    ap.add_argument("--json", action="store_true")
    try:
        a = ap.parse_args(argv)
    except SystemExit as e:
        return 0 if e.code in (0, None) else 2
    try:
        sources = _parse_sources(a.source)
        deadline = C.parse_deadline(a.deadline)
    except ValueError as e:
        print(term_text("collect: %s" % e), file=sys.stderr)
        return 2
    if a.limit is not None and a.limit < 1:
        print("collect: --limit must be at least 1", file=sys.stderr)
        return 2
    if not C.HOME.is_dir():
        print(term_text("collect: %s" % SF.missing_text(C.HOME)), file=sys.stderr)
        return 3
    if GUARD_ERROR is not None:
        print(term_text("collect: refused: %s. Nothing was read: restore the folder (or fix the plug-in), or take it "
                        "out of the profile's plugin_paths" % _one_line(GUARD_ERROR).rstrip(".")), file=sys.stderr)
        return 5
    try:
        res = run(sources, full=a.all, limit=a.limit, verify_access=a.verify_access, deadline=deadline,
                  allow_deletes=a.allow_deletes)
    except AlreadyRunning:
        print("collect: already running", file=sys.stderr)
        return 0
    except G.Refused as e:
        print(term_text("collect: refused: %s" % e), file=sys.stderr)
        return 5
    except schema.SchemaError as e:
        print(term_text("collect: refused: %s" % _one_line(e)), file=sys.stderr)
        return 5
    except X.SecretScanError as e:
        print(term_text("collect: secret scan failed, nothing from that batch was stored: %s" % e), file=sys.stderr)
        return 1
    if a.json:
        print(json_text(json.dumps(res, ensure_ascii=False, sort_keys=True)))
    else:
        keys = [k for k in C.STAT_KEYS["collect"] if res.get(k)]
        print(term_text("collect %s: %s" % ("ok" if res["ok"] else "FAILED",
                                            ", ".join("%s %s" % (k, res[k]) for k in keys) or "nothing changed")))
        acc = ["%s=%s" % (k[7:], v) for k, v in sorted(res.items()) if k.startswith("access.")]
        if acc:
            print(term_text("access: " + ", ".join(acc)))
        if res["incomplete"]:
            print(term_text("incomplete (nothing deleted): " + ", ".join(res["incomplete"])))
        if res.get("off"):
            print(term_text("off (the profile's sources switches; not read): " + ", ".join(res["off"])))
    return 0 if res["ok"] else 6 if res.get("failed") == "skipped" else 1


def _one_line(e):
    return " ".join(str(e).split())


if __name__ == "__main__":
    sys.exit(main())
