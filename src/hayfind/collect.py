"""collect.py: the collector.

    hayfind collect [--all | --incremental] [--source S …] [--limit N]
                    [--verify-access] [--deadline HH:MM] [--allow-deletes] [--json]

One run:
  1. takes run/collect.lock (a second collector exits 0, "already running"), turns iCloud downloads off for
     this process (downloads_off) and runs check_root on every place a reader names whole (chats, Notes, Reminders);
     a folder of the files reader that check_root refuses is passed over by name, and the others are read;
  2. the access probe: for each source whose reader has a probe, a real read of one item (a file under each
     root, the newest transcript, the first 100 bytes of each Notes and Reminders store, what a plug-in reader's
     own probe reads). EPERM/EACCES: that source is `denied`, skipped whole, nothing in it deleted, and the run
     fails with a permission alert, though the other sources are still read (exit 6 when nothing else failed, so
     the index job goes on). A `missing` source is skipped the same way, and fails the run only when the
     user named it (a folder) or the index holds its documents (_required_reason), with an alert of the same
     kind that says what is missing and the fix, never that a permission may have dropped (except for a Notes
     or Reminders copy job_steps.sh couldn't make in raw mode, which gets the permission alert as before:
     _raw_copy); any other is optional, and the run stays ok. A folder the files probe left out while it read
     the others gets an alert (folder-denied when macOS doesn't let the job read it, else root-missing), and the run
     goes on. Which alert a source gets is _alert_reason's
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
  6. once after an update that finds more keys (redact.READINGS), puts the stored texts of all other documents through
     the secret scan where they lie, of sources that are off and of originals that are gone too (_marks_again,
     _clean_again); a run that has to end goes on there next time. So it does after a run of an earlier version
     (_other_version);
  7. bumps meta.index_gen when anything changed and writes a `runs` row with the STAT_KEYS counters (and by
     which READINGS it read, and, when the index job started the run, the job's run id: job_run).

A source the profile switches off (its `sources` switch false, sources.switch_state) is never read and nothing
of it is deleted, though no search finds it while it's off (sources.off_sources); the run names it under "off". The index's recorded zone is adopted before the run takes any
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
import contextlib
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
import time
import types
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
from hayfind import mentions as M          # noqa: E402
from hayfind import moving                 # noqa: E402
from hayfind import profile_store          # noqa: E402
from hayfind import redact as X           # noqa: E402
from hayfind import sources as S           # noqa: E402
from hayfind.records import KeyOnly        # noqa: E402
from hayfind import registry as R          # noqa: E402
from hayfind import removal               # noqa: E402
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
_TAKEN_OUT = re.compile(r"\[redacted\b|\[chunk withheld: secret scan\]")   # what the secret scan leaves (redact)
UNLISTED_ALERT_RUNS = 3
# The index job's run id, as job_steps.sh exports it to the collect it starts (_HAYFIND_JOB_RUN): job- and the
# job's YYYYMMDD-HHMMSS stamp, nothing else.
JOB_RUN = re.compile(r"job-[0-9]{8}-[0-9]{6}")


class AlreadyRunning(Exception):
    pass


class MakeWay(AlreadyRunning):
    """The lock was free, but this process mustn't use it: the profile isn't the one it loaded, or a command waits for
    the lock to take something out."""


class NoFolder(ValueError):
    """The folder a run was asked for (run(folder=…)) holds nothing the profile's folders read."""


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
    excluded: set = field(default_factory=set)        # prefixes guard's walks skipped for the user's exclusions
    left_out: set = field(default_factory=set)        # the same beside `locations`: their documents stay
    unlisted_links: set = field(default_factory=set)  # those of `unlisted` that are no folder of their own
    rules: object = None                              # the run's locations.Rules (guard.rules_of, the files reader)
    stores_out: set = field(default_factory=set)      # (source, store or "") of the Notes and Reminders left out
    walks: object = None                              # the files reader's walks for one folder alone (one_folder)
    link_targets: dict = field(default_factory=dict)  # doc_id -> where the file's link leads (the files reader)
    name_skips: collections.Counter = field(default_factory=collections.Counter)   # folders each name rule stopped
    names: object = None                              # what the walk finds for the list of names (readers.names.Gather)
    all_seen: bool = False                            # the reader went through all its items, whatever it does after
    mentions: object = None                           # whose files' names were taken already (mentions.Taker)
    again: set = field(default_factory=set)           # unchanged documents the reader made anew for the secret scan
    reread: set = field(default_factory=set)          # those, and all others read once more for their names alone
    no_more: bool = False                             # none of these (any more) in this run (_Left)

# ------------------------------------------------------------------ storing one document

def _stored(db, doc_id):
    """(how many places the secret scan took something out of, the content's hash, every text) the index holds of a
    document, a conversation's links and files among them."""
    kept = db.execute("SELECT content_hash, title, extra FROM documents WHERE doc_id=?", (doc_id,)).fetchone()
    texts = [t or "" for t in kept[1:]] + [t for (t,) in db.execute("SELECT text FROM chunks WHERE doc_id=? ORDER BY seq",
                                                                   (doc_id,))]
    if doc_id.startswith("convo:"):
        sid = doc_id.split(":", 1)[1]
        texts += [u for (u,) in db.execute("SELECT url_norm FROM links WHERE session_id=? ORDER BY 1", (sid,))]
        texts += [p for (p,) in db.execute("SELECT path FROM session_files WHERE session_id=? ORDER BY 1", (sid,))]
    return sum(len(_TAKEN_OUT.findall(t)) for t in texts), kept[0], texts


def replace_doc(db, doc):
    """One document in one savepoint: upsert documents (first_seen kept), doc_tags; delete its old chunks
    (the trigger cleans fts) and insert the new ones with fts(body=fts_text(text)); for a conversation,
    its links and session_files; its doc_producer rows name the producer its reader said made its text (none
    for text read as it is), and a producer first seen in this process is noted in the derived-text store
    (derived.record: the pdftotext and textutil versions the files reader read once per run). When the secret scan took
    out more than before, or the same content now gives another text (a newer rule), what stood there still lies in the
    index's file: the clean-up is due, as after a document that is gone from the disk (removal.LATER). (An edit that
    took a secret out with the rest: _still_held.) The caller commits. Returns (chunks added, chunks deleted)."""
    now = C.now_iso()
    born = doc.born
    if not born:
        born = C.day_start_iso(doc.date) if doc.date else now
        C.log_event("born-missing", doc=doc.doc_id)
    extra = json.dumps(doc.extra or {}, ensure_ascii=False, sort_keys=True)
    db.execute("SAVEPOINT replace_doc")
    try:
        exists = db.execute("SELECT 1 FROM documents WHERE doc_id=?", (doc.doc_id,)).fetchone()
        old = _stored(db, doc.doc_id) if exists else None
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
        new = _stored(db, doc.doc_id) if old else None
        if new and (new[0] > old[0] or new[1] == old[1] and new[2] != old[2]):
            C.meta_set(db, removal.LATER, "full")
        db.execute("RELEASE replace_doc")
    except BaseException:
        db.execute("ROLLBACK TO replace_doc")
        db.execute("RELEASE replace_doc")
        raise
    return len(doc.chunks), deleted

# ------------------------------------------------------------------ the access probe

def _read_status(path, n=4096, rules=None):
    try:
        G.safe_read_bytes(path, n, rules)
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
    excluded = set(getattr(ctx, "excluded", None) or ()) | set(getattr(ctx, "left_out", None) or ())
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
            C.log_event("probe-error", source=s, error=C.error_text(e)[:240])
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
    log path; one alone names a folder, the one macOS doesn't let the job read (FOLDER_DENIED), since the person has to
    know which. Its subject names the step ("collect …"), never the product: notify's subject prefix carries that.
    One that can't go out (no notify module, an error, a "not sent" answer) is noted in the event log and never
    stops a run."""
    C.log_event("alert", alert=kind, subject=subject)
    try:
        from hayfind import notify
    except ImportError as e:
        C.log_event("alert-failed", alert=kind, error=C.error_text(e)[:200])
        return
    try:
        res = notify.alert(kind, subject, body)
    except Exception as e:                               # an alert that can't go out never stops a run
        C.log_event("alert-failed", alert=kind, error=C.error_text(e)[:200])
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


def _as_stored(db, d):
    """Whether nothing of a document made anew is to be written: the index holds it just so, or doesn't hold it any more
    (forgotten meanwhile)."""
    now = [d.title or "", json.dumps(d.extra or {}, ensure_ascii=False, sort_keys=True)] + [c.text for c in d.chunks]
    if db.execute("SELECT 1 FROM documents WHERE doc_id=?", (d.doc_id,)).fetchone() is None:
        return True
    return _stored(db, d.doc_id)[1:] == (d.content_hash, now)


class _Left(object):
    """The unchanged files a run read once more (ctx.reread) whose text the secret scan couldn't finish. What the index
    holds of each stays as it is, without a mark that its names were taken, so a later run tries again; and this run
    goes on, where a new or changed document the scan can't finish ends it. `stop()`: the run is to end, so nothing is tried
    a second time; what was read by then still gets its first try, and is left only when that fails.
    After a run that left some, no run but `collect --all` reads an unchanged file once more
    for WAIT_S (SINCE says when that was), or a file that makes gitleaks hang would cost LOST_S in every run. Status says
    how many there are (overview.scan_left)."""
    SINCE, FILES = removal.SCAN_LEFT, removal.SCAN_LEFT_FILES                  # meta
    WAIT_S = 24 * 3600
    LIMIT_S = 120                                        # for one gitleaks run over unchanged files alone
    LOST_S = 900                                         # after so much time in such runs that failed, about, what fails
                                                         # is left without halves; the rest still gets its one try

    def __init__(self, ctx, staging, stop):
        self.ctx, self.staging, self.stop = ctx, staging, stop
        self.ids, self.lost = set(), 0.0

    @classmethod
    def waits(cls, db):
        """A time that is missing, damaged or still to come holds nothing up."""
        since = C.parse_ts(C.meta_get(db, cls.SINCE))
        return since is not None and 0 <= time.time() - since.timestamp() < cls.WAIT_S

    def scan(self, things, unchanged, scan):
        """scan(things), all of them at once (each has a doc_id). When the secret scan can't finish that, the new and
        changed ones go by themselves and raise as ever; those in `unchanged` go by halves, down to the file it can't
        finish, which is left."""
        if self.ctx.no_more:
            self._leave(t for t in things if t.doc_id in unchanged)
        old = [t for t in things if t.doc_id in unchanged and t.doc_id not in self.ids]
        new = [t for t in things if t.doc_id not in unchanged]
        if new:
            try:
                return scan([t for t in things if t.doc_id not in self.ids])
            except X.SecretScanError:
                if not old:
                    raise
            scan(new)
        parts, tried = [old] if old else [], bool(new)
        while parts:
            part = parts.pop()
            if self.ctx.no_more or tried and self.stop():
                self._leave(part)
                continue
            tried = True
            if not self._try(lambda: scan(part)):
                # Not even two plain words: it's gitleaks, not a file.
                self.ctx.no_more = not self._try(
                    lambda: X.scan_and_redact([("words", "plain words")], self.staging))
                if self.ctx.no_more or len(part) == 1 or self.lost > self.LOST_S:
                    self._leave(part)
                else:
                    n = len(part) // 2
                    parts += [part[n:], part[:n]]

    def _leave(self, things):
        self.ids.update(t.doc_id for t in things)

    def _try(self, scan):
        began = time.monotonic()
        try:
            with X.time_limit(self.LIMIT_S):
                scan()
            return True
        except X.SecretScanError:
            self.lost += time.monotonic() - began
            return False


def _still_held(db, docs, staging):
    """The ids of those of `docs`, scanned and about to be stored, whose text in the index until now holds something
    that today's scan takes out: a version stored it whose rules didn't find it, and the file is another one now, so
    the new text may not tell. Only a text the scan reads twice can (redact.read_twice), and only one the new document
    doesn't have as well, since the scan has just read that; the chunks beside it are read with it, for what is written
    across two. All of them when the scan can't finish, for which it gets _Left.LIMIT_S."""
    if C.meta_get(db, removal.LATER) == "full":          # due already
        return set()
    items, runs, of = [], [], {}
    for i, d in enumerate(docs):
        row = db.execute("SELECT n_chunks FROM documents WHERE doc_id=? AND content_hash IS NOT ?",
                         (d.doc_id, d.content_hash)).fetchone()
        if row is None:                                  # a new one, or the same content: replace_doc compares those
            continue
        was = _stored(db, d.doc_id)[2]
        chunks, others = was[2:2 + row[0]], [was[0]] + _strings(json.loads(was[1] or "{}")) + was[2 + row[0]:]
        now = {d.title or ""}.union(_strings(d.extra or {}), (c.text for c in d.chunks),
                                    (C.nfc(l.url_norm) for l in d.links), (C.nfc(f.path) for f in d.files))

        def look(texts):
            return [j for j, t in enumerate(texts) if t not in now and X.read_twice(t)]
        near = sorted({k for j in look(chunks) for k in (j - 1, j, j + 1) if 0 <= k < len(chunks)})
        run = [("c%d.%d" % (i, j), chunks[j]) for j in near]
        some = run + [("o%d.%d" % (i, j), others[j]) for j in look(others)]
        items += some
        of.update((k, d.doc_id) for k, _t in some)
        if run:
            runs.append([k for k, _t in run])
    if not items:
        return set()
    try:
        with X.time_limit(_Left.LIMIT_S):
            res = X.scan_and_redact(items, staging, runs=runs)
    except X.SecretScanError:
        return set(of.values())
    return {of[k] for k, (text, n, _rules) in res.items() if text is None or n}


READINGS = "scan_readings"                # meta: redact.READINGS as of the last _marks_again


def _marks_again(db, stop):
    """Once for each redact.READINGS: looks through what the index holds of every document, of all sources, for the
    texts the secret scan reads twice today, since an earlier version may have read them only as they're written. Each
    such document is noted (scan_again) until today's scan has read it: a file when its reader made it anew (_flush),
    every other where it lies (_clean_again). A file with a key before punctuation also loses the mark that its names were
    taken, so that the reader, which passes over an unchanged file with a mark, reads it once more
    (files._names_again). Nothing is noted when the run has to stop first (`stop()`)."""
    if C.meta_get(db, READINGS) == X.READINGS:
        return
    ids, marks, tried = set(), set(), 0
    has_mark = {d for (d,) in db.execute("SELECT doc_id FROM mention_marks")}
    for sql in ("SELECT doc_id, title FROM documents", "SELECT doc_id, extra FROM documents",
                "SELECT doc_id, text FROM chunks", "SELECT 'convo:' || session_id, url_norm FROM links",
                "SELECT 'convo:' || session_id, path FROM session_files"):
        extra = " extra " in sql
        for doc_id, text in db.execute(sql):
            tried += 1
            if not tried % 1000 and stop():
                return
            texts = list(_extra_strings(text).values()) if extra else [text or ""]
            if doc_id not in ids and any(X.read_twice(t) for t in texts):
                ids.add(doc_id)
            if doc_id in has_mark and doc_id not in marks and any(X.key_before_mark(t) for t in texts):
                marks.add(doc_id)
    for i in sorted(ids):                                # a link's conversation may be out of the index
        db.execute("INSERT OR IGNORE INTO scan_again(doc_id) SELECT doc_id FROM documents WHERE doc_id=?", (i,))
    db.executemany("DELETE FROM mention_marks WHERE doc_id=?", [(i,) for i in sorted(marks)])
    C.meta_set(db, READINGS, X.READINGS)
    db.commit()
    if ids:
        C.log_event("secret-scan-again", documents=len(ids), files=len(marks))


def _other_version(db):
    """An earlier version, used again for a while, may have stored texts by its own reading. Its runs don't say in their
    stats by which one (READINGS), so when the last collect run is one of them, _marks_again looks through everything
    once more in the next run over all sources."""
    row = db.execute("SELECT stats FROM runs WHERE kind LIKE 'collect%' ORDER BY rowid DESC LIMIT 1").fetchone()
    try:
        told = row is None or READINGS in dict(json.loads(row[0] or "{}"))
    except (TypeError, ValueError, RecursionError):
        told = False
    if not told:
        db.execute("DELETE FROM meta WHERE key=?", (READINGS,))
        db.commit()                                      # at once: this run's own row says it


def _strings(extra):
    return [v for v in extra.values() if isinstance(v, str)]


def _extra_strings(text):
    """{key: string} of a document's stored `extra`; {} for one that can't be read."""
    try:
        extra = json.loads(text or "{}")
    except (ValueError, RecursionError):
        return {}
    return {k: v for k, v in extra.items() if isinstance(v, str)} if isinstance(extra, dict) else {}


class _Held(object):
    """What the index holds of one document, for the secret scan to read once more where it lies. Its path isn't among it:
    that is what a result opens, and part of its id; a scan that finds something there refuses the document (redact_docs)."""

    def __init__(self, db, doc_id, row):
        self.doc_id = doc_id
        self.source, self.title, self.path, self.extra = row
        self.chunks = db.execute("SELECT chunk_id, seq, date, ts, text, text_hash, redactions FROM chunks WHERE doc_id=? "
                                 "ORDER BY seq", (doc_id,)).fetchall()
        self.sid = doc_id.split(":", 1)[1] if self.source == "convo" else None
        self.texts = {("title", ""): self.title or ""}   # {(what, its key or its text): text}
        self.texts.update({("extra", k): v for k, v in _extra_strings(self.extra).items()})
        for what, sql in (("link", "SELECT DISTINCT url_norm FROM links WHERE session_id=?"),
                          ("file", "SELECT DISTINCT path FROM session_files WHERE session_id=?")):
            if self.sid is not None:
                self.texts.update({(what, t): t for (t,) in db.execute(sql, (self.sid,))})

    def items(self, i):
        """([(key, text)], [run]) to scan: the texts that are read twice (redact.read_twice), a chunk with the ones beside
        it, for what is written across two. A run is chunks that follow one another."""
        items = [((i,) + k, t) for k, t in self.texts.items() if X.read_twice(t)]
        look = [j for j, c in enumerate(self.chunks) if X.read_twice(c[4])]
        runs = []
        for j in sorted({k for j in look for k in (j - 1, j, j + 1) if 0 <= k < len(self.chunks)}):
            if not runs or runs[-1][-1] != j - 1:
                runs.append([])
            runs[-1].append(j)
        items += [((i, "chunk", j), self.chunks[j][4]) for run in runs for j in run]
        return items, [[(i, "chunk", j) for j in run] for run in runs]


def _clean_again(db, staging, stats, stop):
    """The documents _marks_again noted that no reader has made anew since: their stored texts go through today's secret
    scan where they lie, whatever the source, whether it's on, and whether the original is still there. Only the texts it
    takes something out of are written (_put). A document it can't finish keeps its text, is counted (overview.scan_left)
    and tried again after _Left.WAIT_S. The run may end between two batches (`stop()`): the rest stays noted, and the next
    run goes on there."""
    now = time.time()                                    # a time still to come holds nothing up
    due = [d for (d,) in db.execute("SELECT doc_id FROM scan_again WHERE tried IS NULL OR tried > ? OR tried <= ? "
                                    "ORDER BY tried IS NOT NULL, doc_id", (now, now - _Left.WAIT_S))]
    due.reverse()
    ctx = types.SimpleNamespace(no_more=False)
    left = _Left(ctx, staging, stop)
    while due and not ctx.no_more and not stop():
        part, n, done = [], 0, []
        while due and len(part) < BATCH_DOCS and n < BATCH_CHUNKS:
            doc_id = due.pop()
            row = db.execute("SELECT source, title, path, extra FROM documents WHERE doc_id=?", (doc_id,)).fetchone()
            if row is not None:                          # forgotten meanwhile
                part.append(_Held(db, doc_id, row))
                n += len(part[-1].chunks)

        def scan(docs):
            items, runs, of = [], [], []
            for i, d in enumerate(docs):
                some, its = d.items(i)
                items += some
                runs += its
                of += [i] * len(its)
            res = X.scan_and_redact(items, staging, runs=runs) if items else {}
            found = [{} for _d in docs]
            for i, texts in zip(of, getattr(res, "found", ())):
                for t, rules in texts.items():
                    found[i].setdefault(t, []).extend(r for r in rules if r not in found[i].get(t, ()))
            texts = [{} for _d in docs]
            for k, v in res.items():
                texts[k[0]][k[1:]] = v
            done.extend(zip(docs, texts, found))
        left.scan(part, {d.doc_id for d in part}, scan)
        db.execute("BEGIN IMMEDIATE")
        for d, res, found in done:
            if not _put(db, d, res, found, stats):
                left.ids.add(d.doc_id)
        db.executemany("DELETE FROM scan_again WHERE doc_id=?", [(d.doc_id,) for d in part if d.doc_id not in left.ids])
        db.executemany("UPDATE scan_again SET tried=?, reader=0 WHERE doc_id=?",
                       [(now, d.doc_id) for d in part if d.doc_id in left.ids])
        db.commit()
    if left.ids:
        C.log_event("secret-scan-left", documents=len(left.ids))


def _put(db, d, res, found, stats):
    """Writes what the scan made of a document's stored texts (_Held; res: {its key: (text, n, rules)}, found: the texts of
    its findings) in the caller's transaction, each only where the index still holds the text that was scanned. What a
    finding can't be placed in is withheld, as when a document is stored (redact_docs). False when the scan couldn't read
    one of them: that one stays as it is."""
    if db.execute("SELECT 1 FROM documents WHERE doc_id=?", (d.doc_id,)).fetchone() is None:
        return True                                      # forgotten meanwhile
    known, keep, whole, count = X._known_texts(found), tuple(x for x in (d.path, d.title) if x), True, []
    doc = C.Doc(d.doc_id, d.source, d.title or "", None, None, d.path or "", "", "", [])

    def read(key, old):
        """(the text to store or None for withheld, how many places) of one text."""
        nonlocal whole
        new, n, rules = res.get(key, (old, 0, []))
        if new is None:
            if set(rules) <= {X.UNSCANNED, X.UNSLICEABLE}:
                whole = False
                return old, 0
            count.extend(rules)
            return None, max(n, 1)
        if key[0] != "title":                            # a finding of the chunks, repeated in a first line or here
            head = new.find("\n") + 1 or len(new) if key[0] == "chunk" else len(new)
            h, k, more = X._redact_known(new[:head], known, keep)
            new, n, rules = h + new[head:], n + k, rules + more
        count.extend(rules)
        return new, n
    changed, gone = False, []
    for j, (chunk_id, seq, date, ts, old, old_hash, had) in enumerate(d.chunks):
        new, n = read(("chunk", j), old)
        if new is None:
            new = X.withheld_line(doc)
            stats["chunks_withheld"] += 1
        if new == old or not db.execute("DELETE FROM chunks WHERE chunk_id=? AND text_hash=?",
                                        (chunk_id, old_hash)).rowcount:
            continue
        cur = db.execute("INSERT INTO chunks(doc_id, seq, date, ts, text, text_hash, redactions) VALUES (?,?,?,?,?,?,?)",
                         (d.doc_id, seq, date, ts, new, C.sha256_text(new), had + n))
        db.execute("INSERT INTO fts(rowid, body) VALUES (?, ?)", (cur.lastrowid, C.fts_text(new)))
        stats["chunks_deleted"] += 1
        stats["chunks_added"] += 1
        gone.append(old_hash)
        changed = True
    extra = {}
    for (what, key), old in d.texts.items():
        if what == "link" and _fetched(db, old):
            continue
        new, _n = read((what, key), old)
        if new == old:
            continue
        changed = True
        if what == "title":
            db.execute("UPDATE documents SET title=? WHERE doc_id=? AND title=?",
                       (X._withheld(doc).title if new is None else new, d.doc_id, old))
        elif what == "extra":
            extra[key] = new
        else:
            table, column = ("links", "url_norm") if what == "link" else ("session_files", "path")
            if new is not None:
                db.execute("UPDATE OR IGNORE %s SET %s=? WHERE session_id=? AND %s=?" % (table, column, column),
                           (C.nfc(new), d.sid, old))
            db.execute("DELETE FROM %s WHERE session_id=? AND %s=?" % (table, column), (d.sid, old))
            if what == "link":
                _unlinked(db, old)
    if extra:
        now = {k: extra.get(k, v) for k, v in json.loads(d.extra).items()}
        now = {k: v for k, v in now.items() if k not in extra or v is not None}
        db.execute("UPDATE documents SET extra=? WHERE doc_id=? AND extra=?",
                   (json.dumps(now, ensure_ascii=False, sort_keys=True), d.doc_id, d.extra))
    if changed:
        removal._note(db, "vector", gone)                # at the next gc, unless another chunk has the same text
        C.meta_set(db, removal.LATER, "full")            # the old text still lies in the index's file
        stats["docs_changed"] += 1
        stats["redactions"] += len(count)
        for r in count:
            stats["redactions." + r] += 1
    return whole


def _fetched(db, url):
    """Whether the index holds the text of a page with this address, or a file with it lies beside the index. Its link stays
    as it is then: the page is found by it (readers/pages.py)."""
    return db.execute("SELECT 1 FROM documents WHERE doc_id='page:' || ?1 UNION ALL "
                      "SELECT 1 FROM pages WHERE url_norm=?1 AND snapshot IS NOT NULL", (url,)).fetchone() is not None


def _unlinked(db, url):
    """The old address of a link that was written anew goes from the list of pages too, when nothing names it any more.
    What the person forgot stays, or the page would be fetched again."""
    if db.execute("SELECT 1 FROM links WHERE url_norm=?", (url,)).fetchone() is None and db.execute(
            "SELECT 1 FROM pages WHERE url_norm=? AND reason IS NOT 'forgotten'", (url,)).fetchone():
        removal._page_files(db, [url])
        db.execute("DELETE FROM pages WHERE url_norm=?", (url,))


def _flush(db, batch, staging, stats, seen, again, left):
    """Scans the batch for secrets and stores it. A document in `again` hasn't changed on the disk (ctx.again): it is
    written only where the scan gives another text now, and one the scan can't finish is `left` (_Left)."""
    if not batch:
        return
    if C.must_stop(now=True):                            # by rules that may be over: the next run reads it again
        batch[:] = []
        return
    kept = []

    def scan(docs):
        some, counters = X.redact_docs(docs, staging)
        kept.extend(some)
        stats.update(counters)
    left.scan(batch, again, scan)                        # SecretScanError: nothing from this batch is stored
    from hayfind import derived as D
    for d in batch:
        if d.doc_id in left.ids:
            D.take(d.doc_id, d.content_hash)
    held = _still_held(db, kept, staging)
    db.executemany("UPDATE scan_again SET tried=?, reader=1 WHERE doc_id=?",
                   [(time.time(), i) for i in sorted(left.ids)])
    # Today's scan has read these (_marks_again). One it refused isn't among them: its old text is still to be read.
    db.executemany("DELETE FROM scan_again WHERE doc_id=?", [(d.doc_id,) for d in kept if d.doc_id not in left.ids])
    for d in kept:
        if d.doc_id in again:
            if _as_stored(db, d):
                D.take(d.doc_id, d.content_hash)         # its producer stays the one recorded
                continue
            stats["docs_unchanged"] -= 1                 # the reader saw it as unchanged, and it's counted there
        added, deleted = replace_doc(db, d)
        if d.doc_id in held:                             # the text it had still lies in the index's file
            C.meta_set(db, removal.LATER, "full")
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
        mod = _Unforgotten(mod, ids, paths, stats, by_file=builtin and srcs == ["file"])
    if opts.get("one"):
        ctx.rules, ctx.walks = opts["one"]
    if builtin and "file" in srcs and not opts["limit"]:
        ctx.names, ctx.mentions = _names_wanted(), M.taker(db)
    try:
        return _scan_items(db, mod, srcs, opts, staging, stats, ctx, known, prefixes)
    finally:
        if ctx.db is not None:
            ctx.db.close()


class _Drives(object):
    """A plug-in's named places that are a drive's own top, as the files reader has its folders (files._Drives): once
    the drive was taken away and left an empty folder or none, the source counts as incomplete: nothing in it that isn't
    left out is deleted. The alert about folders that can't be listed names it.
    (Conversations need none of this: their probe calls a folder without any missing, and they aren't read.)"""
    META = "drives"                                      # {source: [what files._Drives holds of a folder]}

    def __init__(self, db, srcs):
        from hayfind.readers import files as file_reader
        self.drives, self.db, self.on, self.off, self.held = file_reader._Drives, db, [], [], self._all(db)
        for s in srcs:
            held, now = set(self.held.get(s) or ()), set()
            for p in C.ROOTS.get(s, []):
                real = os.path.realpath(str(p))
                h, dev, _away = self.drives.look(real, held)
                if h:
                    now.add(h)
                if dev:
                    self.on.append((s, real, dev))
                elif h:                                  # gone, empty, or it can't be told: a plug-in may not notice
                    self._keep(s, real)
            self.held[s] = sorted(now)

    @classmethod
    def _all(cls, db):
        try:
            held = json.loads(C.meta_get(db, cls.META) or "{}")
        except ValueError:
            return {}
        return held if isinstance(held, dict) else {}

    def _keep(self, source, place):
        self.off.append((source, place))
        C.log_event("unlisted", source=source, path=place, error="its drive isn't there")

    def after(self, ctx):
        """Once the scan is over: a drive may have gone during it."""
        for s, real, dev in self.on:
            if self.drives.drive(real) != dev:
                self._keep(s, real)
        ctx.incomplete.update(s for s, _place in self.off)
        ctx.unlisted.update(place for _s, place in self.off)
        held = {s: v for s, v in self.held.items() if v}
        if held != self._all(self.db):
            C.meta_set(self.db, self.META, json.dumps(held, sort_keys=True))
            self.db.commit()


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
    document, or an evicted one) whose path was, or the path of a document package it lies in
    (readers.names.PACKAGES), whenever it came there. With `by_file` (the files reader) also a file whose name, or that
    of a folder on its way, has only another letter case or Unicode form now, where this volume opens it by the old name
    too; the same goes for such a package. Each one left out is counted as forgotten_skipped. Since none reaches the
    run, a forgotten document is never stored again, and with nothing of it in the index nothing of it is deleted
    either."""

    def __init__(self, mod, ids, paths, stats, by_file=False):
        from hayfind.readers import names
        self.__name__ = mod.__name__
        self._mod, self._ids, self._paths, self._stats = mod, ids, paths, stats
        self._folded, self._rules = {}, None
        for p in paths if by_file else ():
            self._folded.setdefault(G.folded(p), []).append(p)
        self._packages = any(names.is_package(p) for p in paths)
        self._above = names.packages_above

    def _forgot(self, path):
        return any(p in self._paths or self._respelled(p)
                   for p in [path] + (self._above(path) if self._packages else []))

    def scan(self, ctx):
        for item in self._mod.scan(ctx):
            if isinstance(item, M.Taken):                # goes with its document, which was counted
                if item.doc_id not in self._ids and not self._forgot(item.doc_id.partition(":")[2]):
                    yield item
                continue
            path = getattr(item, "path", None)
            if getattr(item, "doc_id", None) in self._ids or (path and self._forgot(C.nfc(str(path)))):
                self._stats["forgotten_skipped"] += 1
                continue
            yield item

    def _respelled(self, path):
        """Whether `path` is a forgotten file whose name only has another spelling now: the old name leads to the very
        same entry on the disk. Two files whose names differ in letter case, on a volume that tells them apart, or two
        names of one file, aren't."""
        olds = self._folded.get(G.folded(path)) if self._folded else None
        if not olds:
            return False
        if self._rules is None:
            from hayfind.readers import files as file_reader
            self._rules = file_reader.new_rules()
        r = self._rules
        now, was = r.where(path), [r.where(p) for p in olds]
        if now is None:
            return False
        here = r.place(now)
        return here.kind is not None and any(p is not None and r.place(p).stored == here.stored for p in was)


def _readonly_index():
    """A read-only connection to the index for a plug-in reader's ctx.db; None when it can't be opened (the
    contract lets it be None: the reader then opens its own)."""
    try:
        return C.open_index(readonly=True)
    except Exception as e:                               # noqa: BLE001
        C.log_event("ctx-db-failed", error=C.error_text(e)[:240])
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
    taken = M.Batch()
    left = _Left(ctx, staging, lambda: C.must_stop(now=True) or C.deadline_passed(opts["deadline"]))
    ctx.no_more = waits = ctx.mentions is not None and not ctx.full and left.waits(db)

    def keep_taken():
        _flush(db, batch, staging, stats, seen, ctx.again, left)     # a document first, then the names out of it
        if taken and not C.must_stop(now=True):
            left.scan(taken, ctx.reread, lambda some: M.store(db, some, staging))
        taken.clear()
    for item in mod.scan(ctx):
        if isinstance(item, C.Doc):
            if item.source not in srcs:
                C.log_event("reader-wrong-source", reader=mod.__name__, source=item.source)
                continue
            batch.append(item)
            n_chunks += len(item.chunks)
            if len(batch) >= BATCH_DOCS or n_chunks >= BATCH_CHUNKS:
                _flush(db, batch, staging, stats, seen, ctx.again, left)
                n_chunks = 0
        elif isinstance(item, C.Seen):
            seen_only.append(item.doc_id)
        elif isinstance(item, C.EvictedDoc):
            stats["evicted_skipped"] += 1
            if item.doc_id in known:
                evicted.append(item.doc_id)
        elif isinstance(item, KeyOnly):
            keyonly.append(item)
        elif isinstance(item, M.Taken) and ctx.mentions is not None:
            taken.add(item)
            if taken.full():
                keep_taken()
                n_chunks = 0
        else:
            C.log_event("reader-unknown-item", reader=mod.__name__, item=type(item).__name__)
    keep_taken()
    finished = not C.deadline_passed(opts["deadline"]) or ctx.all_seen and not C.must_stop(now=True)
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
    db.commit()
    if ctx.mentions is not None:                         # of those only in iCloud, out of the text the index has
        from hayfind.readers import files as file_reader
        for t in M.from_index(db, file_reader.kind_of, ctx.mentions.marks):
            if C.deadline_passed(opts["deadline"]) or ctx.no_more:
                break
            ctx.reread.add(t.doc_id)
            taken.add(t)
            if taken.full():
                keep_taken()
        keep_taken()
    if left.ids:
        C.log_event("secret-scan-left", files=len(left.ids))
        C.meta_set(db, left.SINCE, C.now_iso())
        C.meta_set(db, left.FILES, str(len(left.ids)))
    elif ctx.mentions is not None and not waits and not opts.get("one") and not left.stop():
        db.execute("DELETE FROM meta WHERE key IN (?,?)", (left.SINCE, left.FILES))    # all were read, or there were none
    # A run that has to stop may have dropped a batch: how far the reader got isn't true then.
    for k, v in ({} if C.must_stop(now=True) else ctx.meta_out).items():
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


def _kept_by_rules(rules, path, seen=()):
    """The stats key under which a files document that wasn't seen stays, or None when its file is gone: its place is
    left out or never read (a removal takes it), or the disk doesn't say, or it is read under another name. One whose
    name the disk spells in another letter case or Unicode form now was renamed: it's gone, once the document under
    the new name is in `seen` (doc_ids)."""
    p = rules.where(C.nfc(path or ""))
    if p is None:
        return "docs_kept_left_out"
    a = rules.read(p)
    if not a.known:
        return "docs_kept_unlisted"
    if a.yes:
        pl = rules.place(p)
        names = rules.ids(p) if pl.kind is not None else ()
        if names and C.nfc(path) not in names and (
                not rules.respelled(p, pl) or not any("file:" + n in seen for n in names)):
            return "docs_kept_left_out"
        return None
    return None if a.gone else "docs_kept_left_out"


def _older_by_text(ctx):
    """The rules of an older profile without the disk, for what lies in a folder that isn't there or can't be listed;
    None beside `locations`, where the removal step asks about such a place itself (_left_out_step)."""
    r = ctx.rules
    return type(r)(r.s, disk=False) if r is not None and r.old and ctx.unlisted else None


def _said_out(text, path):
    """Whether the person's own words leave a files document out, by its path as written: a folder or a folder name (an
    older profile has no patterns for file names)."""
    from hayfind import locations as L
    p = text.where(C.nfc(path or ""))
    return p is not None and text.read(p).rule in (L.LEFT_OUT, L.DIR_NAME)


def _nothing_read(db, allow, stats, used):
    """What an older profile leaves out goes too when none of its folders can be read, so that the files reader didn't
    run; everything else stays. The number of documents changed."""
    from hayfind.readers import files as file_reader
    rows = db.execute("SELECT doc_id, path FROM documents WHERE source='file'").fetchall()
    ctx = CollectCtx(full=False, known=dict.fromkeys(d for d, _p in rows), stats=stats, staging=None)
    ctx.rules = file_reader.new_rules()
    ctx.unlisted = {""} | {"/" + p.split("/")[1] for _d, p in rows if (p or "").startswith("/")}
    return _deletes(db, "file", ctx, set(), allow, stats, None, used) if ctx.rules.old else 0


def _deletes(db, source, ctx, seen, allow, stats, within=None, used=None):
    """Step 5 of a run (the module's docstring) for one finished source; returns the number of documents changed. A
    reader whose spec says on_gone="missing" (conversations: their transcripts expire) keeps its gone documents, as
    missing; a document under a place the user excluded (ctx.excluded, what guard.walk skipped) is deleted whatever
    on_gone says, so an excluded conversation is no longer found, and so is a file the person left out while its folder
    can't be listed (a drive that is away). Both count against the one cap. Beside `locations`
    no run deletes what the person leaves out or what hayfind never reads: only documents whose file is gone from a
    folder that is still read (_kept_by_rules); what is left out goes by the rules, in _left_out_step. With ctx.walks
    (one folder's run) only that folder's documents count."""
    sp = S.spec(source)
    keep_missing = sp is not None and sp.on_gone == "missing"
    excluded = getattr(ctx, "excluded", None) or ()
    left_out = getattr(ctx, "left_out", None) or ()
    rules = ctx.rules if _by_root(source) and ctx.rules is not None and not ctx.rules.old else None
    text = _older_by_text(ctx) if _by_root(source) else None
    rows = db.execute("SELECT doc_id, path, state FROM documents WHERE source=?", (source,)).fetchall()
    total, gone, dropped, evict = len(rows), [], [], []
    out_of = tuple("rem:%s:" % name[5:13] for s, name in ctx.stores_out if s == source == "reminder" and name)
    for doc_id, path, state in rows:
        if doc_id in seen or doc_id not in ctx.known:
            continue
        if doc_id.startswith(out_of) or (source, "") in ctx.stores_out:
            stats["docs_kept_left_out"] += 1             # its store is left out: the removal step's
            continue
        rel = _rel_for_prefixes(source, path)
        if within is not None and not _under(source, rel, within):
            continue                                     # not in the one folder this run is about
        if _under(source, rel, excluded):
            dropped.append(doc_id)                       # the user excluded its place: deleted
            continue
        if _under(source, rel, ctx.unlisted):
            if text is not None and _said_out(text, path):
                dropped.append(doc_id)
                continue
            stats["docs_kept_unlisted"] += 1             # its folder couldn't be listed: kept untouched
            continue
        if _under(source, rel, ctx.evicted_dirs):
            if state != "evicted":
                evict.append(doc_id)
            continue
        if _under(source, rel, left_out):
            stats["docs_kept_left_out"] += 1             # removed on purpose only, never by a run that passes it
            continue
        if keep_missing and state == "missing":
            continue
        why = _kept_by_rules(rules, path, seen) if rules is not None else None
        if why:
            stats[why] += 1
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
        later = not dropped and (rules is not None or _only_gone(source, ctx, rows, gone))
        out = removal.remove(db, delete, later=later)
        stats["chunks_deleted"] += out.chunks
        changed += out.docs
        if used is not None:
            used[source] += len(delete)
        stats["docs_deleted"] += len(delete)
        extra = {"excluded": len(dropped)} if dropped else {}
        C.log_event("deleted", source=source, n=len(delete), missing=False, **extra)
    db.commit()
    return changed


def _only_gone(source, ctx, rows, gone):
    """Whether every document of `gone` is only gone from the disk or from its app (removal.only_gone). Beside
    `locations` a file's document that is left out isn't among them (_kept_by_rules)."""
    from hayfind.readers import files as file_reader
    rules, gone = ctx.rules if ctx.rules is not None else file_reader.new_rules(), set(gone)
    return all(removal.only_gone(rules, source, path) for d, path, _state in rows if d in gone)


def _keep_targets(db, ctx, seen):
    """Where each link leads, stored with the document read through it, unchanged ones too (schema.EXTRA)."""
    held = dict(schema.extra_rows(db, "link_targets"))
    gone = [(d,) for d in held if d in seen and d not in ctx.link_targets]
    new = [(d, t) for d, t in ctx.link_targets.items() if held.get(d) != t]
    db.executemany("DELETE FROM link_targets WHERE doc_id=?", gone)
    db.executemany("INSERT INTO link_targets(doc_id, target) SELECT doc_id, ? FROM documents WHERE doc_id=? "
                   "ON CONFLICT(doc_id) DO UPDATE SET target=excluded.target", [(t, d) for d, t in new])
    db.commit()


def _names_wanted():
    """What the files reader's walk fills for the list of names, or None while nothing belongs in it."""
    from hayfind.readers import names
    listed = names.Listed(C.PROFILE)
    return names.Gather(listed) if listed.any() else None


def _names_step(db, ctx, seen, whole, within, staging, stats):
    """The list of names, last: `ctx` and `seen` are the files reader's when it ran, `whole` says that it finished. What
    may not be listed goes whatever ran (readers.names.step)."""
    if C.must_stop(now=True):
        return
    from hayfind.readers import files as file_reader
    from hayfind.readers import names
    rules = ctx.rules if ctx is not None and ctx.rules is not None else file_reader.new_rules()
    names.step(db, rules, staging, stats, ctx, seen, whole, within, lambda: C.must_stop(now=True),
               names.Listed(C.PROFILE))


def _keep_folders(db, ctx, found):
    """What a whole run found of the profile's folders and name rules, for `status` and `config` (schema.EXTRA)."""
    now = C.now_iso()
    db.execute("DELETE FROM folder_states")
    db.executemany("INSERT OR REPLACE INTO folder_states(path, state, reason, seen) VALUES (?, ?, ?, ?)",
                   [(f.path, f.state, f.reason, now) for f in found])
    if ctx is not None:
        db.execute("DELETE FROM name_skips")
        db.executemany("INSERT INTO name_skips(rule, name, n) VALUES (?, ?, ?)",
                       [(rule, name, n) for (rule, name), n in sorted(ctx.name_skips.items())])
    db.commit()


def _keep_synced(db, ctx, found):
    """Which folders are in iCloud Drive (hayfind.syncs), in every whole run: one whose scan of the files was cut short
    or failed has asked the disk for the profile's folders all the same."""
    from hayfind import syncs
    from hayfind.readers import files as file_reader
    rules = ctx.rules if ctx is not None and ctx.rules is not None else file_reader.new_rules()
    syncs.keep(db, rules, found, bool(_job_run()))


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
    try:
        removal.sign(fd)
        C.heed_way(True, C.way_rest())
        if C.profile_changed() or C.must_stop(now=True):     # its rules are over, or somebody waits for the lock
            if C.must_stop() == "way":
                C.way_counted(True)
            raise MakeWay()
    except BaseException:
        _unlock(fd)
        raise
    return fd


def _unlock(fd):
    C.heed_way(False)
    os.close(fd)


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


def run(sources=None, full=False, limit=None, verify_access=False, deadline=None, allow_deletes=False, folder=None):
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
    (_required). `folder` (an absolute path) collects the files in that one folder alone, by the same rules and names:
    nothing outside it is read, updated or deleted, no other folder's streak or state is touched, and its runs row is
    of the kind "collect-folder", so that nothing takes it for a whole run. Raises NoFolder when the profile's folders
    hold nothing in it."""
    with S.held():
        return _run(sources, full, limit, verify_access, deadline, allow_deletes, folder)


def _run(sources, full, limit, verify_access, deadline, allow_deletes, folder=None):
    _adopt_index_zone()                                  # before this run takes any time stamp
    switches = S.switch_state()
    off = sorted(s for s, v in switches.items() if v == "off")
    sources = [s for s in _order(["file"] if folder else sources or S.run_order()) if switches.get(s) != "off"]
    refused = _refusals()
    SF.require(C.HOME)                                   # statefolder.Missing, the one wording, without it
    lock = _lock()
    now = datetime.now(C.ZONE)
    run_id = "collect-%s-%d-%s" % (now.strftime("%Y%m%d-%H%M%S"), os.getpid(), os.urandom(3).hex())
    started = C.now_iso()
    stats = collections.Counter()
    access, incomplete, ctxs, files_ctx = {}, set(), [], None
    ok, fault, changed = True, False, 0                  # fault: a reader failed (ok alone: a source was skipped)
    broken = _builtins_refused()
    if broken:                                           # a built-in that wouldn't load is a bug: the run fails
        ok, fault = False, True
        stats["errors"] += broken
    staging = C.P.staging / run_id
    db, found, within, listing, places = None, [], None, (None, (), False), False    # places: still to be stored
    used, passed, kept, settled = collections.Counter(), set(), False, False
    opts, readings = {"full": full, "limit": limit, "deadline": deadline}, None
    try:
        C.downloads_off()
        moving.finish()                                  # before anything is judged by the folders of the profile
        for s in sources:
            if _by_root(s):
                continue                                 # its probe names the folders that are refused, one by one
            for r in C.ROOTS.get(s, []):
                with contextlib.suppress(G.CantTell):    # the walk asks again, and then leaves its documents alone
                    G.check_root(str(r))
        _sweep_staging()
        SF.make(staging, C.HOME, exclusive=True)         # staging/ and this run's own folder (new), each 0700
        _private_dir(C.P.stores)                        # whatever made it first, it is 0700 before a reader runs
        db = C.open_index()
        _other_version(db)
        readings = X.READINGS                            # for this run's row
        settled = removal.unsettle(db)                   # what waiting() goes by, until this run ends well
        _from_016(db)
        kept = _profile_kept()
        stop = lambda: C.must_stop(now=True) or C.deadline_passed(deadline)
        if not limit and not folder:
            _marks_again(db, stop)
        if folder and sources:
            opts["one"], within, access = _one_folder(folder)
        else:
            access = access_probe(sources, verify_access, stats)
            found = _folders_found(access)
            places = "file" in access and S.is_builtin("file")
        bad = sorted(s for s, v in access.items() if v in BAD_ACCESS and _required(db, s, v))
        absent = sorted(s for s, v in access.items() if v in BAD_ACCESS and s not in bad)
        if absent:
            C.log_event("sources-absent", sources=absent)
        if bad and folder:
            ok = False                                   # whoever asked for the folder is told
        elif bad:
            ok = False
            if "file" in bad and _all_refused(stats):
                bad.remove("file")
                _alert("permission", "collect couldn't read file", "collect: %s, so nothing was read there and nothing "
                       "was deleted.\nThe folders are in the log: %s" % (ALL_REFUSED, _log_path()))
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
            closed = [f.path for f in found if f.state == "denied"]
            if closed:
                _alert("folder-denied", "collect can't read %d of its folders" % len(closed),
                       "\n".join(FOLDER_DENIED.replace("{PATH}", p) for p in closed))
            away = stats["roots_unreachable"] - len(closed)
            if away:
                _alert("root-missing", "collect couldn't reach %d of its folders" % away,
                       "collect: %d of your folders are missing or can't be listed (an unmounted volume, say), so "
                       "nothing in them was updated or deleted; the other folders were collected.\n"
                       "The folders are in the log: %s" % (away, _log_path()))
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
                            error=C.error_text(e)[:240])
                continue
            try:
                drives = None if builtin else _Drives(db, srcs)
                ctx, seen, finished, n = _scan_module(db, mod, srcs, opts, staging, stats)
                if drives is not None:
                    drives.after(ctx)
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
                            error=C.error_text(e)[:240])
                continue
            changed += n
            passed |= seen
            ctxs.append((srcs[0] if len(srcs) == 1 else "+".join(srcs), ctx))
            for s in srcs:
                if not finished or limit or s in ctx.incomplete:
                    incomplete.add(s)
                    continue
                if C.must_stop(now=True):
                    incomplete.add(s)
                    continue
                changed += _deletes(db, s, ctx, seen, allow_deletes, stats, within, used)
            if "file" in srcs and builtin:
                _keep_targets(db, ctx, seen)
                listing = (ctx, seen, "file" not in incomplete)
                if folder and any(n in ctx.unlisted for n in within):
                    ok, access["file"] = False, "denied"     # the folder itself couldn't be listed
                if finished and not limit and not folder:
                    files_ctx = ctx
        if access.get("file") in BAD_ACCESS and S.is_builtin("file") and not folder and not C.must_stop(now=True):
            changed += _nothing_read(db, allow_deletes, stats, used)
        if "file" in access and S.is_builtin("file") and not folder:
            _keep_folders(db, files_ctx, found)
        if folder:
            settled = settled and ok and not C.must_stop()
        else:
            n, settled = _left_out_step(db, files_ctx, kept, passed, used, allow_deletes, stats)
            changed += n
            if places:
                places = False
                _keep_synced(db, files_ctx, found)
        if not folder or listing[0] is not None:
            _names_step(db, *listing, within, staging, stats)
        if not limit and not folder:
            db.commit()
            _clean_again(db, staging, stats, stop)
        if ctxs and not folder:
            _unlisted_streak(db, ctxs)
    except BaseException as e:
        ok = settled = False
        if places and isinstance(e, Exception):
            with contextlib.suppress(Exception):         # the run's own error is the one to tell
                db.rollback()
                _keep_synced(db, None, found)
        raise
    finally:
        try:
            if db is not None:
                if db.in_transaction:                    # a removal that was cut off: whole, or not at all
                    db.rollback()
                changed += stats["docs_changed"]
                stats_out = dict(stats)
                for k in ("job_run", "failed", READINGS):          # this run's own keys, never a reader's or a probe's
                    stats_out.pop(k, None)
                for s, v in access.items():
                    stats_out["access." + s] = v
                if readings:
                    stats_out[READINGS] = readings
                stats_out["incomplete"] = sorted(incomplete)
                if off:
                    stats_out["off"] = off
                job_run = _job_run()
                if job_run:
                    stats_out["job_run"] = job_run
                if changed:
                    C.bump(db, "index_gen")
                if ok and not folder and not C.must_stop():
                    C.meta_set(db, "last_collect_ok", C.now_iso())
                db.execute("INSERT INTO runs(run_id, kind, started, ended, ok, stats) VALUES (?,?,?,?,?,?)",
                           (run_id, "collect-folder" if folder else "collect", started, C.now_iso(), int(ok),
                            json.dumps(stats_out, ensure_ascii=False, sort_keys=True)))
                db.commit()
                if sys.exc_info()[0] is None:
                    _clean_up(db, stats, settled, run_id)
                db.close()
        finally:
            shutil.rmtree(str(staging), ignore_errors=True)
            if C.must_stop() == "way":
                C.way_counted(True)
            elif not folder and C.must_stop() is None:
                C.way_counted(False)
            _unlock(lock)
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


def _one_folder(folder):
    """((rules, walks), the names its documents begin with, access) of a run over one folder (files.one_folder)."""
    from hayfind.readers import files as file_reader
    rules = file_reader.new_rules()
    try:
        walks, names = file_reader.one_folder(rules, folder)
    except file_reader.NoFolder:
        raise NoFolder(folder) from None
    except G.Changed as e:
        C.log_event("access", source="file", status="denied", error=e.strerror)
        return (rules, []), [], {"file": "denied"}
    return (rules, walks), names, {"file": root_status(folder)}


def _folders_found(access):
    """The state of each of the profile's folders as this run's probe just found it (readers/files.py FOUND)."""
    if "file" not in access or not S.is_builtin("file"):
        return []
    from hayfind.readers import files as file_reader
    return list(file_reader.FOUND)


def _profile_kept():
    """A profile changed by hand is kept, noted, and written once more for going back to 0.1.6 (docs/contracts.md 4.1).
    A run goes on without it, and the next one tries again; False then: nothing may be removed on a yes in this run."""
    try:
        profile_store.after_hand_edit()
        return True
    except (OSError, ValueError) as e:                   # its text may name a folder: the kind says enough
        C.log_event("profile-not-kept", error=type(e).__name__)
        return False


def _from_016(db):
    """What was forgotten in 0.1.6, after somebody went back to it and came again, gets its name of here before anything
    is read, or it would be indexed again (profile_store.forgotten_in_016). Raises when that can't be told now."""
    came = profile_store.forgotten_in_016()
    if came is not None:
        removal.rename_forgotten(db, came)


def _left_out_step(db, ctx, kept, seen, used, allow, stats):
    """After the readers: what the person leaves out leaves the index, and so do the entries of an app that is off once
    the person said so (removal.step). (How many documents went, whether the index holds no file that is left out.)"""
    if C.must_stop(now=True):
        return 0, False
    from hayfind.readers import files as file_reader
    apps = removal.apps_now(C.PROFILE)
    rules = ctx.rules if ctx is not None and ctx.rules is not None else file_reader.new_rules()
    yes = removal.said_yes(C.PROFILE, kept)
    out = removal.step(db, rules, yes, apps, seen, used, allow, lambda: C.must_stop(now=True))
    stats["docs_removed"] += out.docs
    stats["pages_removed"] += out.pages
    stats["chunks_deleted"] += out.chunks
    stats["docs_refused"] += out.refused
    stats["chats_kept_left_out"] += out.only_here
    stats["docs_kept_left_out"] = n = sum(out.held.values())
    removal.note_held(db, out, C.PROFILE)
    for source, held in sorted(out.held.items()):
        _alert("removal-cap-%s" % source, "collect held %d deletes (%s)" % (held, source),
               "collect: %d %s documents are left out by your folders, or by a .hayfind-ignore file, a browser's file "
               "or a changed link in them, over the cap for one run, so none were deleted and searches still find "
               "them.\n"
               "Check with `hayfind config check`, then run `hayfind collect --allow-deletes` once.\nLog: %s"
               % (held, source, _log_path()))
    removal.drop_store_copies(db, rules, apps)
    return out.docs + out.pages, out.clear and not rules.old


def _clean_up(db, stats, settled, run_id):
    """The index's clean-up when something was removed, and then the note that nothing is left to remove. A step that
    has to make way leaves it to the next run. What stays of what the person took out is told in the run's row, written
    before; what is only gone from the disk isn't, and doesn't keep the note away."""
    stopped = C.must_stop(now=True)
    if not stopped:
        removal.clean(db)
    if removal.owed(db) is not None:
        stats["clean_up_due"] = 1
        told = json.loads(db.execute("SELECT stats FROM runs WHERE run_id=?", (run_id,)).fetchone()[0])
        db.execute("UPDATE runs SET stats=? WHERE run_id=?", (json.dumps(dict(told, clean_up_due=1), ensure_ascii=False,
                                                                         sort_keys=True), run_id))
        db.commit()
    elif settled and not stopped:
        removal.settle(db, run_id)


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

# Why no file is read when check_root refuses every folder: no lost permission, so no advice about one.
ALL_REFUSED = "hayfind never reads the folders the profile lists, and no setting changes that"


def _all_refused(stats):
    """Whether the files probe, which answered denied, found every folder refused by the deny-list."""
    return bool(stats.get("roots_refused")) and not stats.get("roots_denied")


# The alert for a folder macOS doesn't let the job read while others are read: the one alert that names a path, since
# the fix is about that folder.
FOLDER_DENIED = ("hayfind: macOS doesn't let the index job read {PATH}. The other folders are read. What hayfind has "
                 "from {PATH} stays searchable but isn't updated. Give the job Full Disk Access, or run: hayfind "
                 "locations remove {PATH} --apply")

# Why a required source the probe found missing fails the run (_required_reason), as collect's alert and doctor's
# reader check say it: what is missing, and the fix. Neither names a path (only FOLDER_DENIED does).
MISSING_REQUIRED = {
    "root": ("none of your folders is there", "make the folder, or take it out of your folders"),
    "indexed": ("what it reads isn't there, though the index holds its documents",
                "bring it back, or switch the source off in the profile's sources (its documents are kept, but no "
                "search finds them while it's off)"),
    "unknown": ("what it reads isn't there, and the index can't be read to tell whether it holds its documents",
                "bring it back, or switch the source off in the profile's sources (its documents are kept, but no "
                "search finds them while it's off)"),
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

HELP_FOLDER = "only the files in this one folder, by the profile's rules"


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
    ap.add_argument("--folder", metavar="PATH", help=HELP_FOLDER)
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
    if a.folder is not None and (a.source or not a.folder):
        print("collect: --folder takes a folder, and no --source beside it", file=sys.stderr)
        return 2
    folder = C.config.one_slash(os.path.abspath(os.path.expanduser(a.folder))) if a.folder else None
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
                  allow_deletes=a.allow_deletes, folder=folder)
    except NoFolder:
        print(term_text("collect: %s isn't in a folder hayfind indexes. Nothing was read" % folder),
              file=sys.stderr)
        return 2
    except MakeWay:
        print("collect: your settings were just changed, so this run did nothing. The next one goes by the new ones.",
              file=sys.stderr)
        return 0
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
