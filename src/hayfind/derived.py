"""derived.py: the derived-text store, producers and the re-derive gate (docs/contracts.md 1.4 and 1.5).

    python -m hayfind.derived check | sample [--n N] [--kind K] | decide [--rank] [--kind K] | gate [--n N]
                              | apply [--limit N] [--minutes N] | forget | status [--json]

The store is one SQLite file in the state folder, derived.db (0600, never synced), beside index.db:

  derived_text      text records (1.1) the core keeps for files whose text isn't indexed straight from them;
                    primary key (source_sha256, unit, anchor, producer_key); `stale` once their producer was replaced
  producer_current  which producer is current for each kind of source (pdf, office, eml, image, audio, ...)
  seen_paths        path -> source_sha256, size, mtime_ns: a file is hashed again only when its size or mtime changes
  producers         every producer seen: its key, its kind and its JSON (the versions the readers recorded)
  rederive_queue    the documents a moved producer left behind, and how far each got
  rederive_sample   the side table: a sample's re-derived text, kept only until its verdict
  rederive_verdict  one verdict per kind and producer: release or skip, with the scores behind it

A producer is what made a text, as the text record says: {"tool", "tool_version", "route", "engines", "packs"}.
Its key is the SHA-256 of its canonical JSON: keys sorted, no spaces, strings NFC, not ASCII-escaped, UTF-8.
A producer that doesn't know its version writes null, and the key is still computed.

Where producers come from. A reader that converts a file hands its producer over with made_by(doc_id,
content_hash, kind, producer) as it yields the document, or failed(doc_id, content_hash, kind) when its converter
failed (the files reader: pdftotext with pdfinfo for PDFs, textutil for Word, RTF and OpenDocument files, each
version read once per run, never per file; a version that can't be read is read again, up to three times a run,
and a producer whose version can't be read isn't handed over; hayfind itself for mail). The collector's replace_doc
then calls record(): the document's doc_producer rows in index.db name that producer (none for text a reader read as
it is, a failed conversion, or an unnamed producer), and the first time a process sees a producer it is noted here
(note()).
check() reads the installed producers' versions itself, so a new version is seen even when no file changed.

When a kind's current producer moves (any change of tool, version, route, engine or pack), producer_current moves
with it, the kind's derived_text rows from other producers are marked stale (they stay searchable), and the queue
is filled with exactly the documents whose doc_producer row names one of the kind's other producers, plus the
kind's documents no row names whose indexed text has a body (made by a producer nobody recorded, as before rows
were kept; never a failed conversion). A version that already has a verdict gives its new queue that verdict.
Documents re-made since (a changed file, a full collect) leave the queue on their own (prune()).

hayfind's own rules. A producer whose text also depends on rules of hayfind's names their version as the engine
"<kind>_rules", a whole number (rules_of()). A document whose producer names an older version, or none, or that no
row names, was read by older rules, and its file won't change by itself. So such a document is made again once: the
sample is taken as ever, and unless more of its documents got worse than better, each counted alone (vote()), these
documents are released, also when the text is the same, through any number of versions of the tool (the documents of
the current rules follow the verdict). For a kind with rules the first producer queues the documents no row names, and
every check() adds those that aren't waiting in the queue and still have older rules' text.

The gate (1.5). sample() re-derives 30 queued documents of a kind (some the search log found first, then a stable
spread, walking on past any that can't be made now) with the producer installed now, through the secret scan, into
the side table; a failed conversion is tried again at the next sample. decide() scores old text against new:
conversion errors (a document with a text layer that failed in two sample runs), each producer's quality flags
(no_text_layer, garbled_text, underread), the share of garbled characters, and, with a ranker
(replay.sample_ranker, on the venv), the rank of every logged found document in the sample with its old and its
new text; without a ranker a kind whose sample holds a document a logged search with a query vector found waits.
Only "better, or the same with fewer flags" releases the full re-derive (what older rules of hayfind's read goes by
vote() alone, without ranks or conversion errors): apply() then makes each released document's text again and stores it through replace_doc, whose
savepoint drops the old chunks only as the new ones land; a document whose conversion fails there, or whose new text
lost much of the indexed one (lost_text()), keeps its indexed text. Otherwise the version is skipped for that kind, logged once, and, when the new text was worse, the owner is
told once (an alert with counts only).

Exit codes: 0 done (also when collect holds its lock: nothing is touched); 1 failed; 2 usage; 3 no state folder;
5 decide --rank couldn't have the GPU (deferred), or sample, gate and apply refused to start because the deny-lists
can't be put together (the guard's DenyListError, as collect refuses: one line, nothing read; the index job judges
gate's and apply's 5 a failure, only decide --rank's a deferral). check reads no original, so it isn't refused
(docs/contracts.md 4.5 refuses the steps that read originals): with the deny-lists broken it can't load the files
reader to read its producers' versions, logs producer-check-failed for it as for any re-deriver that won't load,
still prunes the queue and forgets orphaned text, and exits 0; the index job never runs it then, since collect's
refusal ends the run first.

stdlib only; runs on /usr/bin/python3 3.9 (decide --rank needs the venv's numpy).
"""
from __future__ import annotations

import argparse
import hashlib
import importlib
import json
import os
import re
import signal
import shutil
import sqlite3
import subprocess
import sys
import time
import unicodedata
import urllib.parse
import uuid
from collections import Counter
from datetime import datetime

from hayfind import common as C
from hayfind import members
from hayfind import statefolder as SF
from hayfind.readers import kinds

SCHEMA_VERSION = "1"
SAMPLE_N = 30                    # units a sample re-derives (1.5); here a unit is one document
GARBLED_EPS = 0.0005             # a garbled share this close counts as the same
APPLY_BATCH = 50                 # documents per secret scan and commit in the full re-derive
APPLY_TRIES = 3                  # runs a released document whose conversion fails is tried in before it is skipped
SAMPLE_TRIES = 2                 # runs a sampled document must fail to convert in before it counts as an error
SAMPLE_WALK = 3                  # a sample tries at most this many times n documents to make n (those it can read)
VERSION_TRIES = 3                # reads of a tool's version a run makes before it takes "unknown" for an answer
STATES = ("queued", "released", "skipped", "done")
UNITS = ("page", "turn", "image")
LANG_BASES = ("detected", "hinted", "forced", "requested", "unknown")
SHA_RE = re.compile(r"[0-9a-f]{64}\Z")
REFUSED = -1                     # a sampled document's tries when the secret scan refused it: sampled, without a vote
# The alert when what hayfind's own rules read again got worse, and the sentence the one for a
# new converter gains when the documents older rules read are made again all the same.
RULES_WORSE = ("derived: hayfind read a sample of %d %s documents again, and the new text was worse than the indexed "
               "one (%d got worse, %d better). The indexed text stays and is still searchable. You don't need to do "
               "anything: the next version of hayfind or of the converter tries again. Documents that change are still "
               "read the new way.")
OLDER_ANYWAY = "%d documents that an older hayfind read are read again all the same."
OWN_TOOL = "hayfind"             # the tool of a producer that is hayfind's own reading of a file's bytes, no converter
UNKNOWN = "unknown"              # the from_key of a document no doc_producer row names (made before they were kept)
KIND_RE = re.compile(r"[a-z][a-z0-9_]{0,23}\Z")

# kind -> the module that makes that kind's text: its rederive(doc_id, staging) makes one document again with the
# producer installed now, current_producers() names the producers it would use now ({kind: producer}), and
# documents_of(index, kind) lists every document of the kind it holds.
REDERIVERS = dict.fromkeys(["pdf", "office", "eml"] + sorted({k.kind for k in kinds.KINDS.values()} - {kinds.ARCHIVE}),
                           "hayfind.readers.files")

DDL = """
CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS derived_text(
  source_sha256 TEXT NOT NULL,
  unit          TEXT NOT NULL,
  anchor        TEXT NOT NULL,
  producer_key  TEXT NOT NULL,
  producer      TEXT NOT NULL,
  lang          TEXT NOT NULL DEFAULT '[]',
  lang_basis    TEXT NOT NULL DEFAULT 'unknown',
  speaker       TEXT,
  text          TEXT NOT NULL,
  quality       TEXT NOT NULL DEFAULT '{"flags": []}',
  made_at       TEXT NOT NULL,
  stale         INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY(source_sha256, unit, anchor, producer_key));
CREATE INDEX IF NOT EXISTS derived_text_producer ON derived_text(producer_key);
CREATE TABLE IF NOT EXISTS producer_current(source_kind TEXT PRIMARY KEY, producer_key TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS seen_paths(
  path          TEXT PRIMARY KEY,
  source_sha256 TEXT NOT NULL,
  size          INTEGER NOT NULL,
  mtime_ns      INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS seen_paths_sha ON seen_paths(source_sha256);
CREATE TABLE IF NOT EXISTS producers(
  producer_key TEXT PRIMARY KEY,
  source_kind  TEXT NOT NULL,
  producer     TEXT NOT NULL,
  first_seen   TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS rederive_queue(
  doc_id      TEXT NOT NULL,
  source_kind TEXT NOT NULL,
  from_key    TEXT NOT NULL,
  to_key      TEXT NOT NULL,
  state       TEXT NOT NULL DEFAULT 'queued' CHECK(state IN ('queued','released','skipped','done')),
  queued_at   TEXT NOT NULL,
  tries       INTEGER NOT NULL DEFAULT 0,
  content_hash TEXT,
  PRIMARY KEY(doc_id, to_key));
CREATE INDEX IF NOT EXISTS rederive_queue_kind ON rederive_queue(source_kind, state);
CREATE TABLE IF NOT EXISTS rederive_sample(
  source_kind TEXT NOT NULL,
  to_key      TEXT NOT NULL,
  doc_id      TEXT NOT NULL,
  chunks      TEXT NOT NULL,
  made_at     TEXT NOT NULL,
  tries       INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY(to_key, doc_id));
CREATE TABLE IF NOT EXISTS rederive_verdict(
  source_kind TEXT NOT NULL,
  to_key      TEXT NOT NULL,
  verdict     TEXT NOT NULL CHECK(verdict IN ('release','skip')),
  reason      TEXT NOT NULL,
  score       TEXT NOT NULL,
  at          TEXT NOT NULL,
  PRIMARY KEY(source_kind, to_key));
"""


class Unavailable(Exception):
    """A re-deriver's original is there but can't be read now (a cloud placeholder, a refused or failing read): the
    document stays queued for a later run."""

# ------------------------------------------------------------------ producers and their keys


def _nfc_tree(v):
    if isinstance(v, str):
        return unicodedata.normalize("NFC", v)
    if isinstance(v, dict):
        return {_nfc_tree(k): _nfc_tree(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [_nfc_tree(x) for x in v]
    return v


def normal_producer(producer):
    """The producer as it is keyed and stored: tool (a non-empty string), tool_version (a string or None), route,
    engines ({name: version}) and packs (a list), strings NFC; other keys kept as they are. ValueError otherwise."""
    if not isinstance(producer, dict):
        raise ValueError("a producer is an object, not %s" % type(producer).__name__)
    p = _nfc_tree(dict(producer))
    if not isinstance(p.get("tool"), str) or not p["tool"].strip():
        raise ValueError("a producer names its tool")
    if p.get("tool_version") is not None and not isinstance(p["tool_version"], str):
        raise ValueError("a producer's tool_version is a string or null")
    p.setdefault("tool_version", None)
    if not isinstance(p.get("route"), str) or not p["route"]:
        raise ValueError("a producer names its route")
    if not isinstance(p.get("engines", {}) if p.get("engines") is not None else {}, dict) \
            or not isinstance(p.get("packs", []) if p.get("packs") is not None else [], list):
        raise ValueError("a producer's engines are an object and its packs a list")
    p["engines"] = p.get("engines") or {}
    p["packs"] = p.get("packs") or []
    return p


def canonical(producer):
    """The producer's canonical JSON: keys sorted, no spaces, strings NFC, not ASCII-escaped."""
    return json.dumps(normal_producer(producer), sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def producer_key(producer):
    """SHA-256 (lowercase hex) of the producer's canonical JSON, UTF-8."""
    return hashlib.sha256(canonical(producer).encode("utf-8")).hexdigest()


def rules_of(kind, producer):
    """The version of hayfind's own rules a producer of `kind` names (its engine "<kind>_rules", a whole number); 0
    when it names none."""
    v = str(((producer or {}).get("engines") or {}).get("%s_rules" % kind) or "")
    return int(v) if re.match(r"[0-9]{1,9}\Z", v) else 0


def _check_kind(kind):
    if not isinstance(kind, str) or not KIND_RE.match(kind):
        raise ValueError("a source kind is a short lowercase name, not %r" % (kind,))
    return kind

# ------------------------------------------------------------------ versions, once per run

_RUN = {"run": None, "values": {}, "misses": {}}
VERSION_RE = re.compile(r"\bversion\s+v?(\d[0-9A-Za-z.+_-]*)", re.I)


def once_per_run(run, name, read):
    """read() the first time `name` is asked for in a run (run: anything naming the run, such as its staging
    folder), the remembered value after that; None as the run reads it on every call. A read that gives None (the
    tool didn't say) isn't remembered: it is read again, up to VERSION_TRIES times a run, and only then is None
    the run's answer, so one failed read doesn't speak for the whole run."""
    if run is None:
        return read()
    if _RUN.get("run") != run:
        _RUN["run"], _RUN["values"], _RUN["misses"] = run, {}, {}
    misses = _RUN.setdefault("misses", {})
    if name in _RUN["values"]:
        return _RUN["values"][name]
    value = read()
    if value is not None or misses.get(name, 0) + 1 >= VERSION_TRIES:
        _RUN["values"][name] = value
    else:
        misses[name] = misses.get(name, 0) + 1
    return value


def tool_version(path, args=("-v",), timeout=10):
    """A command-line tool's version from what it prints for its version flag (stdout and stderr: poppler's tools
    print "pdftotext version 26.11.0" for -v and take --version for a file name); None when it can't run or names
    no version."""
    try:
        r = subprocess.run([str(path)] + list(args), stdin=subprocess.DEVNULL, capture_output=True, timeout=timeout)
    except (OSError, ValueError, subprocess.SubprocessError):
        return None
    m = VERSION_RE.search((r.stdout + b"\n" + r.stderr).decode("utf-8", "replace"))
    return m.group(1) if m else None


def system_version(plist="/System/Library/CoreServices/SystemVersion.plist"):
    """The system's version and build ("27.2.1 (26B131)") from its SystemVersion.plist, read with plistlib: the
    version of a tool that ships with the system and prints none of its own (textutil). None when unreadable."""
    import plistlib
    try:
        with open(plist, "rb") as f:
            d = plistlib.load(f)
    except (OSError, ValueError):
        return None
    v, b = d.get("ProductVersion"), d.get("ProductBuildVersion")
    if isinstance(v, str) and v:
        return "%s (%s)" % (v, b) if isinstance(b, str) and b else v
    return None

# ------------------------------------------------------------------ a reader's producer, handed to the collector

_MADE = {}        # (doc_id, content_hash) -> (kind, producer, or None: the conversion failed)
_NOTED = set()    # (state folder, producer_key) this process tried to note, whether or not the store took it


def made_by(doc_id, content_hash, kind, producer):
    """A reader says which producer made the text of the document it is about to yield (doc_id and content_hash
    name it; the secret scan keeps both). record() takes it when the document is stored. producer None: the text
    was made, but by a producer this run can't name (its version couldn't be read), so nothing is handed over."""
    if producer is None:
        _MADE.pop((doc_id, content_hash), None)
        return
    _MADE[(doc_id, content_hash)] = (_check_kind(kind), normal_producer(producer))


def failed(doc_id, content_hash, kind):
    """A reader says its converter failed on this document (it is yielded with no text): no producer made it, so
    the collector records none, and the re-derive gate keeps the document's indexed text."""
    _MADE[(doc_id, content_hash)] = (_check_kind(kind), None)


def peek(doc_id, content_hash):
    """(kind, producer) a reader handed over for this document, left in place (producer None: the conversion
    failed); None if nothing was handed over."""
    return _MADE.get((doc_id, content_hash))


def take(doc_id, content_hash):
    """What peek() gives, removed."""
    return _MADE.pop((doc_id, content_hash), None)


def record(db, doc):
    """collect.replace_doc's step, inside its savepoint: the document's doc_producer rows name the producer that
    made its text now, or none for text a reader read as it is, a failed conversion or a producer the run couldn't
    name; an index without the table is left alone. The first time this process sees a producer it is noted in the
    store (note()), which may move the kind's current producer and queue the documents of the one it replaces; a
    store that can't be written is logged once per producer and process, and never stops the run. Returns the
    producer key, or None."""
    made = take(doc.doc_id, doc.content_hash)
    try:
        db.execute("DELETE FROM doc_producer WHERE doc_id=?", (doc.doc_id,))
    except sqlite3.OperationalError as e:
        if "no such table" in str(e):
            return None
        raise
    if made is None or made[1] is None:
        return None
    kind, producer = made
    key = producer_key(producer)
    db.execute("INSERT INTO doc_producer(doc_id, producer_key) VALUES (?, ?)", (doc.doc_id, key))
    from hayfind import mentions
    mentions.converted(db, doc.doc_id)                  # a text at last: the next run looks for the files it mentions
    if (str(C.HOME), key) not in _NOTED:
        _NOTED.add((str(C.HOME), key))                  # tried once: check() notes it at the next run if this fails
        try:
            note(kind, producer, index=db)
        except Exception as e:                          # noqa: BLE001  (the store never stops a collect)
            C.log_event("producer-note-failed", source_kind=kind, error=C.error_text(e)[:240])
    return key

# ------------------------------------------------------------------ the store


def path():
    return C.HOME / "derived.db"


def open_store(readonly=False):
    """derived.db with WAL and busy_timeout 30000, made (0600) at its current schema on first write. Never makes the
    state folder itself. FileNotFoundError: no state folder, or (read-only) no store yet."""
    p = path()
    if readonly:
        if not p.exists():
            raise FileNotFoundError("no derived-text store at %s" % p)
        con = sqlite3.connect("file:%s?mode=ro" % urllib.parse.quote(str(p)), uri=True, timeout=30)
        con.execute("PRAGMA busy_timeout=30000")
        return con
    SF.require(C.HOME)                                   # statefolder.Missing, the one wording, without it
    if not p.exists():
        os.close(os.open(str(p), os.O_CREAT | os.O_WRONLY, 0o600))
    con = sqlite3.connect(str(p), timeout=30)
    con.execute("PRAGMA busy_timeout=30000")
    con.execute("PRAGMA journal_mode=WAL")
    con.executescript(DDL)
    if "content_hash" not in {r[1] for r in con.execute("PRAGMA table_info(rederive_queue)")}:     # a 0.1.6 store
        try:
            con.execute("ALTER TABLE rederive_queue ADD COLUMN content_hash TEXT")
        except sqlite3.OperationalError as e:           # another process was first
            if "duplicate column" not in str(e):
                raise
    con.execute("INSERT OR IGNORE INTO meta(key, value) VALUES ('schema_version', ?)", (SCHEMA_VERSION,))
    con.commit()
    return con


def _store(con):
    return (con, False) if con is not None else (open_store(), True)


def note(kind, producer, index=None, con=None):
    """A producer seen making `kind`'s text: registered in `producers`, and made the kind's current one. The first
    producer of a kind just becomes current; when it names rules of hayfind's, it queues the documents older rules
    read (_queue_older()). A different one moves producer_current (move()). Returns "first", "same" or "moved".
    index: an open index connection to read doc_producer from (else one is opened read-only)."""
    _check_kind(kind)
    producer = normal_producer(producer)
    key = producer_key(producer)
    con, own = _store(con)
    try:
        with con:
            con.execute("INSERT OR IGNORE INTO producers(producer_key, source_kind, producer, first_seen) "
                        "VALUES (?, ?, ?, ?)", (key, kind, canonical(producer), C.now_iso()))
            row = con.execute("SELECT producer_key FROM producer_current WHERE source_kind=?", (kind,)).fetchone()
            if row is None:
                con.execute("INSERT INTO producer_current(source_kind, producer_key) VALUES (?, ?)", (kind, key))
                result, n = "first", _queue_older(con, kind, key, index)
            elif row[0] == key:
                result, n = "same", 0
            else:
                n = move(con, kind, key, index)
                result = "moved"
    finally:
        if own:
            con.close()
    if result != "same":
        C.log_event("producer-" + result, source_kind=kind, tool=producer["tool"],
                    version=producer.get("tool_version"), key=key[:12], queued=n)
    return result


def move(con, kind, new_key, index=None):
    """producer_current moves to new_key for `kind`, inside the caller's transaction: the kind's derived_text rows from
    its other producers are marked stale, its earlier queue and side table are dropped, and the queue gets exactly the
    documents whose doc_producer row names one of its other producers, plus the kind's documents no row names whose
    indexed text has a body (made by a producer nobody recorded: before rows were kept, as in an index migrated from
    version 1, or while the tool's version couldn't be read; from_key "unknown"). A failed conversion has no row and
    no body, so it isn't queued. A key that already has a verdict (a version that comes back) gives the documents it
    queues that verdict at once (_outcome): released or skipped, never left waiting for a sample it won't take.
    Returns how many were queued."""
    con.execute("INSERT INTO producer_current(source_kind, producer_key) VALUES (?, ?) "
                "ON CONFLICT(source_kind) DO UPDATE SET producer_key=excluded.producer_key", (kind, new_key))
    con.execute("DELETE FROM rederive_queue WHERE source_kind=?", (kind,))
    con.execute("DELETE FROM rederive_sample WHERE source_kind=?", (kind,))
    con.execute("UPDATE derived_text SET stale=1 WHERE producer_key IN (SELECT producer_key FROM producers WHERE "
                "source_kind=? AND producer_key!=?)", (kind, new_key))
    return _enqueue(con, kind, new_key, _others(con, kind, new_key, index), index)


def _others(con, kind, key, index):
    """[(doc_id, from_key)]: the kind's documents whose text another producer than `key` made (their doc_producer row
    names it), and those of _unattributed()."""
    old = [k for (k,) in con.execute("SELECT producer_key FROM producers WHERE source_kind=? AND producer_key!=?",
                                     (kind, key))]
    rows = []
    for i in range(0, len(old), 500):
        part = old[i:i + 500]
        rows += _index_rows(index, "SELECT doc_id, producer_key FROM doc_producer WHERE producer_key IN (%s)"
                            % ",".join("?" * len(part)), part)
    return rows + _unattributed(con, kind, index)


def _older(con, kind, key, from_keys):
    """Those of from_keys whose producer names an older version of hayfind's rules than `key`'s does, or none
    (UNKNOWN and a key the store doesn't hold among them). Empty when `key` names no rules."""
    made = {k: rules_of(kind, json.loads(p)) for k, p in con.execute(
        "SELECT producer_key, producer FROM producers WHERE source_kind=?", (kind,))}
    now = made.get(key, 0)
    return {k for k in from_keys if made.get(k, 0) < now}


def _enqueue(con, kind, key, rows, index=None):
    """Queue (doc_id, from_key) rows for `key`, inside the caller's transaction, in the state its verdict gives them
    (queued without one). A document that has a row for `key` keeps it, unless that is done: then it has another
    producer's text again (its folder was away when it was its turn, or an older hayfind read it since), and the row
    starts anew. So does a skipped one whose content changed since it was queued (an older hayfind indexed the change):
    what kept it out was said of another text. Returns how many were queued."""
    v = _verdict(con, kind, key)
    older = _older(con, kind, key, {k for _, k in rows})
    ids, has = [d for d, _ in rows], {}
    for i in range(0, len(ids), 500):
        part = ids[i:i + 500]
        has.update(_index_rows(index, "SELECT doc_id, content_hash FROM documents WHERE doc_id IN (%s)"
                               % ",".join("?" * len(part)), part))
    now, before = C.now_iso(), con.total_changes
    con.executemany("INSERT INTO rederive_queue(doc_id, source_kind, from_key, to_key, state, queued_at, "
                    "content_hash) VALUES (?, ?, ?, ?, ?, ?, ?) ON CONFLICT(doc_id, to_key) DO UPDATE SET "
                    "from_key=excluded.from_key, state=excluded.state, queued_at=excluded.queued_at, tries=0, "
                    "content_hash=excluded.content_hash WHERE state='done' OR (state='skipped' AND "
                    "content_hash != excluded.content_hash)",
                    [(d, kind, k, key, "queued" if v is None else _outcome(v, k in older), now, has.get(d))
                     for d, k in rows])
    return con.total_changes - before


def _outcome(v, older):
    """A queued document's state once its producer has a verdict (_verdict): for a document older rules of hayfind's
    read, released unless the sample stops those; for any other, released when the verdict releases; else skipped."""
    return "released" if (not v[2] if older else v[0] == "release") else "skipped"


def _queue_older(con, kind, key, index=None):
    """The kind's documents that older rules of hayfind's read and that aren't in the queue for `key` are put into it,
    inside the caller's transaction: at a kind's first producer, and at every check() (text stored while a version
    couldn't be read, or by a hayfind that knew no such rules). Nothing for a producer that names no rules. Returns
    how many."""
    row = con.execute("SELECT producer FROM producers WHERE producer_key=?", (key,)).fetchone()
    if row is None or not rules_of(kind, json.loads(row[0])):
        return 0
    rows = _others(con, kind, key, index)
    older = _older(con, kind, key, {k for _, k in rows})
    return _enqueue(con, kind, key, [(d, k) for d, k in rows if k in older], index)


def _index_rows(index, sql, args=()):
    """Rows of a query on the index: through `index` when given, else a read-only connection of its own; [] when
    there is no index or no such table yet."""
    own = index is None
    try:
        if own:
            index = C.open_index(readonly=True)
    except FileNotFoundError:
        return []
    try:
        return index.execute(sql, args).fetchall()
    except sqlite3.OperationalError as e:
        if "no such table" in str(e):
            return []
        raise
    finally:
        if own:
            index.close()


def _unattributed(con, kind, index):
    """[(doc_id, from_key)]: the kind's documents (its module's documents_of) whose producer the store doesn't know and
    whose indexed text has a body (a chunk holds more than its header line): text some producer made. No doc_producer
    row names them (from_key UNKNOWN), or theirs holds a key that isn't in `producers` (a store made anew beside an
    index that was there). A failed conversion is stored as its header alone, so it isn't one."""
    mod = REDERIVERS.get(kind)
    fn = getattr(importlib.import_module(mod), "documents_of", None) if mod else None
    if fn is None:
        return []
    own = index is None
    try:
        if own:
            index = C.open_index(readonly=True)
    except FileNotFoundError:
        return []
    try:
        docs = fn(index, kind)
        if not docs:
            return []
        known, by = {k for (k,) in con.execute("SELECT producer_key FROM producers")}, {}
        for i in range(0, len(docs), 500):
            part = docs[i:i + 500]
            by.update(index.execute("SELECT doc_id, producer_key FROM doc_producer WHERE doc_id IN (%s)"
                                    % ",".join("?" * len(part)), part).fetchall())
        rest = sorted(d for d in docs if by.get(d) not in known)
        body = set()
        for i in range(0, len(rest), 500):
            part = rest[i:i + 500]
            body.update(d for (d,) in index.execute("SELECT DISTINCT doc_id FROM chunks WHERE doc_id IN (%s) AND "
                                                    "instr(text, char(10)) > 0" % ",".join("?" * len(part)), part))
        return [(d, by.get(d, UNKNOWN)) for d in rest if d in body]
    except sqlite3.OperationalError as e:
        if "no such table" in str(e):
            return []
        raise
    finally:
        if own:
            index.close()


def current(con, kind):
    """(producer_key, producer) current for `kind`, or (None, None)."""
    row = con.execute("SELECT c.producer_key, p.producer FROM producer_current c LEFT JOIN producers p "
                      "ON p.producer_key = c.producer_key WHERE c.source_kind=?", (kind,)).fetchone()
    if row is None:
        return None, None
    return row[0], (json.loads(row[1]) if row[1] else None)


def prune(con, index=None):
    """Queue rows whose document no longer carries the producer it was queued for (made again since, or gone) are
    done; one queued as unknown is done once any producer is recorded for it, or once it is gone. Returns how many."""
    rows = con.execute("SELECT doc_id, from_key FROM rederive_queue WHERE state!='done'").fetchall()
    if not rows:
        return 0
    have, live = set(), set()
    ids = sorted({d for d, _ in rows})
    for i in range(0, len(ids), 500):
        part = ids[i:i + 500]
        ph = ",".join("?" * len(part))
        have.update(_index_rows(index, "SELECT doc_id, producer_key FROM doc_producer WHERE doc_id IN (%s)" % ph, part))
        live.update(d for (d,) in _index_rows(index, "SELECT doc_id FROM documents WHERE doc_id IN (%s)" % ph, part))
    named = {d for d, _ in have}
    done = [(d, k) for d, k in rows if ((d in named or d not in live) if k == UNKNOWN else (d, k) not in have)]
    with con:
        con.executemany("UPDATE rederive_queue SET state='done' WHERE doc_id=? AND from_key=? AND state!='done'", done)
        con.executemany("DELETE FROM rederive_sample WHERE doc_id=?", [(d,) for d, _ in done])
    return len(done)


def queued(con, kind, state="queued"):
    """The doc_ids queued for `kind`'s current producer in `state`, sorted."""
    key, _ = current(con, kind)
    return [d for (d,) in con.execute("SELECT doc_id FROM rederive_queue WHERE source_kind=? AND to_key=? AND state=? "
                                      "ORDER BY doc_id", (kind, key, state))]


def kinds(con):
    return [k for (k,) in con.execute("SELECT source_kind FROM producer_current ORDER BY source_kind")]

# ------------------------------------------------------------------ derived text, seen paths, forgetting


def put_text(con, rec):
    """One text record (1.1) into derived_text, inside the caller's transaction (a row with the same key is replaced).
    Its producer_key is computed; a record that names another is refused. Its producer is registered for its kind.
    Returns the producer key. ValueError for a record that doesn't fit the contract."""
    if not isinstance(rec, dict) or rec.get("contract", "text-record") != "text-record" \
            or rec.get("contract_version", 1) != 1:
        raise ValueError("not a version 1 text record")
    sha = rec.get("source_sha256")
    if not isinstance(sha, str) or not SHA_RE.match(sha):
        raise ValueError("source_sha256 is 64 lowercase hex characters")
    kind = _check_kind(rec.get("source_kind"))
    unit = rec.get("unit")
    if unit not in UNITS:
        raise ValueError("unit is one of %s" % ", ".join(UNITS))
    anchor = rec.get("anchor") or {}
    if not isinstance(anchor, dict):
        raise ValueError("anchor is an object")
    anchor = _anchor_json(anchor)
    producer = normal_producer(rec.get("producer"))
    key = producer_key(producer)
    if rec.get("producer_key") not in (None, key):
        raise ValueError("producer_key doesn't match the producer")
    lang = rec.get("lang") or []
    basis = rec.get("lang_basis") or "unknown"
    if not isinstance(lang, list) or basis not in LANG_BASES:
        raise ValueError("lang is a list and lang_basis one of %s" % ", ".join(LANG_BASES))
    text = rec.get("text")
    if not isinstance(text, str):
        raise ValueError("text is a string")
    quality = rec.get("quality") or {"flags": []}
    if not isinstance(quality, dict) or not isinstance(quality.get("flags", []), list):
        raise ValueError("quality is an object with a flags list")
    con.execute("INSERT OR IGNORE INTO producers(producer_key, source_kind, producer, first_seen) VALUES (?, ?, ?, ?)",
                (key, kind, canonical(producer), C.now_iso()))
    con.execute("INSERT OR REPLACE INTO derived_text(source_sha256, unit, anchor, producer_key, producer, lang, "
                "lang_basis, speaker, text, quality, made_at, stale) VALUES (?,?,?,?,?,?,?,?,?,?,?,0)",
                (sha, unit, anchor, key,
                 canonical(producer), json.dumps(_nfc_tree(lang), ensure_ascii=False), basis,
                 C.nfc(rec["speaker"]) if isinstance(rec.get("speaker"), str) else None, C.nfc(text),
                 json.dumps(_nfc_tree(quality), ensure_ascii=False, sort_keys=True),
                 rec.get("made_at") or C.now_iso()))
    return key


def _anchor_json(anchor):
    return json.dumps(_nfc_tree(anchor or {}), sort_keys=True, separators=(",", ":"))


def replace_text(con, source_sha256, records, complete=False):
    """A source's text made again: the new records go in first, then the source's rows from the same kinds' other
    producers that they replace are deleted, so old text goes only once its new text is there (1.5). They replace
    the rows at the same unit and anchor; with complete=True (the records are the whole source, every unit made
    again) every other producer's row of the source goes. Old rows the new records don't cover stay (stale), as
    after a partial re-make. One transaction. Returns how many old rows went."""
    with con:
        keys, spots = set(), set()
        for r in records:
            keys.add(put_text(con, r))
            spots.add((r.get("unit"), _anchor_json(r.get("anchor"))))
        if not keys:
            return 0
        ph = ",".join("?" * len(keys))
        kinds_ = [k for (k,) in con.execute("SELECT DISTINCT source_kind FROM producers WHERE producer_key IN (%s)"
                                            % ph, sorted(keys))]
        kph = ",".join("?" * len(kinds_))
        sql = ("DELETE FROM derived_text WHERE source_sha256=? AND producer_key NOT IN (%s) AND producer_key IN "
               "(SELECT producer_key FROM producers WHERE source_kind IN (%s))" % (ph, kph))
        args = [source_sha256] + sorted(keys) + kinds_
        if complete:
            return con.execute(sql, args).rowcount
        return sum(con.execute(sql + " AND unit=? AND anchor=?", args + [u, a]).rowcount for u, a in sorted(spots))


def unchanged(con, path_, size, mtime_ns):
    """The source_sha256 seen_paths holds for this path when its size and mtime are as recorded, else None (hash it
    again)."""
    row = con.execute("SELECT source_sha256, size, mtime_ns FROM seen_paths WHERE path=?", (C.nfc(str(path_)),)).fetchone()
    if row and row[1] == int(size) and row[2] == int(mtime_ns):
        return row[0]
    return None


def see(con, path_, source_sha256, size, mtime_ns):
    """A file seen at path_ with these bytes, inside the caller's transaction."""
    if not SHA_RE.match(str(source_sha256)):
        raise ValueError("source_sha256 is 64 lowercase hex characters")
    con.execute("INSERT INTO seen_paths(path, source_sha256, size, mtime_ns) VALUES (?, ?, ?, ?) ON CONFLICT(path) "
                "DO UPDATE SET source_sha256=excluded.source_sha256, size=excluded.size, mtime_ns=excluded.mtime_ns",
                (C.nfc(str(path_)), source_sha256, int(size), int(mtime_ns)))


def unsee(con, paths):
    """Paths that are gone, inside the caller's transaction; forget() then deletes text only they pointed to."""
    con.executemany("DELETE FROM seen_paths WHERE path=?", [(C.nfc(str(p)),) for p in paths])


def drop(con, paths, docs):
    """Everything kept of files (by path) and documents (by doc_id) that hayfind took out: for hayfind.removal. How many
    rows went."""
    with con:
        n = con.total_changes
        unsee(con, paths)
        for d in docs:
            con.execute("DELETE FROM rederive_queue WHERE doc_id=?", (d,))
            con.execute("DELETE FROM rederive_sample WHERE doc_id=?", (d,))
    forget(con)
    return con.total_changes - n


def forget(con=None):
    """1.4's forgetting: derived text whose source_sha256 no seen_paths row points to is deleted, so nothing derived
    outlives its source. Run at every collect. Returns how many rows went."""
    con, own = _store(con)
    try:
        with con:
            n = con.execute("DELETE FROM derived_text WHERE source_sha256 NOT IN "
                            "(SELECT source_sha256 FROM seen_paths)").rowcount
    finally:
        if own:
            con.close()
    if n:
        C.log_event("derived-forgotten", rows=n)
    return n

# ------------------------------------------------------------------ the gate: sample, score, decide


def say(text):
    """How the steps below print by default: one line to stdout through cli.term_text, so a tool's name or version
    string, a path or an error a step names reaches the terminal without a control character and with the
    characters that turn text around escaped."""
    from hayfind.cli import term_text
    print(term_text(text))


def check(con=None, index=None, out=say):
    """Read each installed producer's version now (once each) and note it, so a new version is seen even when no
    file changed; prune the queue; queue what older rules of hayfind's read and the queue doesn't hold (_queue_older);
    then forget orphaned text. Returns {kind: "first"|"same"|"moved"}."""
    con, own = _store(con)
    res = {}
    try:
        for mod in sorted(set(REDERIVERS.values())):
            try:
                producers = importlib.import_module(mod).current_producers()
            except (ImportError, AttributeError) as e:
                C.log_event("producer-check-failed", module=mod, error="%s: %s" % (type(e).__name__, str(e)[:200]))
                continue
            for kind, producer in sorted(producers.items()):
                res[kind] = note(kind, producer, index=index, con=con)
        prune(con, index)
        for kind in sorted(k for k, r in res.items() if r == "same"):
            with con:                                    # after prune(): what that marked done can be queued again
                n = _queue_older(con, kind, current(con, kind)[0], index)
            if n:
                C.log_event("rederive-older-rules", source_kind=kind, queued=n)
        forget(con)
    finally:
        if own:
            con.close()
    for kind, r in sorted(res.items()):
        out("derived: %s producer %s" % (kind, r))
    return res


def _rederiver(kind):
    mod = REDERIVERS.get(kind)
    if not mod:
        return None
    return getattr(importlib.import_module(mod), "rederive", None)


def _installed():
    """{kind: producer_key} of the producers installed now, as check() reads them (each re-deriver module's
    current_producers(): a converter that is missing, or whose version can't be read now, has none)."""
    out = {}
    for mod in sorted(set(REDERIVERS.values())):
        try:
            producers = importlib.import_module(mod).current_producers()
        except (ImportError, AttributeError):
            continue
        for kind, producer in producers.items():
            out[kind] = producer_key(producer)
    return out


def _found():
    """(doc_id -> how many logged searches found it, the doc_ids a logged search with a query vector found: the ones
    whose rank can be compared). Explicit marks only."""
    try:
        from hayfind import searchlog
        found = searchlog.found_searches(modes=("full", "fast"))
    except (OSError, sqlite3.Error):
        return {}, set()
    n, ranked = {}, set()
    for f in found:
        for d in f["answers"]:
            n[d] = n.get(d, 0) + 1
            if f.get("qvec"):
                ranked.add(d)
    return n, ranked


def pick(docs, found, n=SAMPLE_N):
    """The sample: up to half of it documents the search log found (so a rank can be compared), then a stable spread
    of the rest (by the hash of each doc_id), n in all."""
    docs = sorted(set(docs))
    spread = lambda d: hashlib.sha256(d.encode("utf-8")).hexdigest()     # noqa: E731
    first = sorted((d for d in docs if found.get(d)), key=lambda d: (-found[d], spread(d)))[:n // 2]
    rest = sorted((d for d in docs if d not in first), key=spread)
    return first + rest[:max(0, n - len(first))]


def _stamp():
    """The time a gate run's staging folder is named after, to the second."""
    return datetime.now(C.ZONE).strftime("%Y%m%d-%H%M%S")


class _Staging(object):
    """A folder of its own under staging/ for one gate run, taken under collect's lock (collect sweeps staging/ when
    it starts), removed afterwards. Its name is new every time: it names the run whose tool versions are read once."""

    def __enter__(self):
        from hayfind import collect as L
        self.lock = L._lock()
        try:
            self.dir = C.P.staging / ("rederive-%s-%d-%s" % (_stamp(), os.getpid(), uuid.uuid4().hex[:12]))
            SF.make(self.dir, C.HOME, exclusive=True)   # staging/ and this run's own folder (new), each 0700
        except BaseException:
            L._unlock(self.lock)
            raise
        return self.dir

    def __exit__(self, *a):
        from hayfind import collect as L
        if "hayfind.readers.in_archive" in sys.modules:
            sys.modules["hayfind.readers.in_archive"].let_go()
        shutil.rmtree(str(self.dir), ignore_errors=True)
        L._unlock(self.lock)


def _make_one(fn, kind, doc_id, staging):
    """One document made again with the producer installed now: ("made", Doc, producer_key); ("failed", Doc, None)
    when its converter failed (a Doc with some text all the same is a mail whose HTML body took too long);
    ("unnamed", Doc, None) when its text was made but the run can't name the producer (its version couldn't be read);
    ("gone", None, None) when its original is gone or the reader wouldn't read it any more; ("unavailable", None, why)
    when it is there but can't be read now. The caller take()s the hand-over."""
    try:
        doc = fn(doc_id, staging)
    except Unavailable as e:                             # the caller logs how many: there can be thousands
        return "unavailable", None, str(e)[:200]
    if doc is None:
        return "gone", None, None
    made = peek(doc.doc_id, doc.content_hash)
    if made is None:
        return "unnamed", doc, None
    if made[1] is None:
        return "failed", doc, None
    return "made", doc, producer_key(made[1])


def _walk(kind, key, order, staging, n):
    """Documents of `order` made again, in order, until n are made: one whose conversion fails, one the run can't
    name and one that can't be read now don't count, and the walk goes on to the next, up to SAMPLE_WALK * n tries
    or n failed conversions. One that can't be read now is no try either: on a Mac whose files are mostly in iCloud
    alone, the walk would else end at the same ones every time. A mail made without its HTML body, which took too
    long, says little about the new text: it is skipped, unless the walk makes nothing else (or such mail would be
    read again at every gate). {"made": [(doc_id, Doc)], "failed": [doc_id], "gone": [doc_id], "skipped": [doc_id]
    (can't be read or named now), "moved": bool}; moved: a document came back made by another producer than `key`
    (then nothing is made)."""
    fn = _rederiver(kind)
    if fn is None:
        raise RuntimeError("no re-deriver for %s" % kind)
    got = {"made": [], "failed": [], "gone": [], "skipped": [], "moved": False}
    tried, slow = 0, []
    for d in order:
        if len(got["made"]) >= n or len(got["failed"]) >= n or tried >= SAMPLE_WALK * n:
            break
        st, doc, pk = _make_one(fn, kind, d, staging)
        if st == "gone":
            got["gone"].append(d)
            continue
        if st == "unavailable":
            got["skipped"].append(d)
            continue
        tried += 1
        if st == "made" and pk == key:
            got["made"].append((d, doc))
            continue
        take(doc.doc_id, doc.content_hash)
        if st == "made":
            for _, m in got["made"]:
                take(m.doc_id, m.content_hash)
            return dict(got, made=[], moved=True)
        if st == "failed" and not _body([ch.text for ch in doc.chunks]).strip():
            got["failed"].append(d)
        elif st == "failed":
            slow.append((d, doc))
        else:
            got["skipped"].append(d)
    if got["made"]:
        got["skipped"] += [d for d, _ in slow]
    else:
        got["made"] = slow[:n]
    return got


def sample(kind=None, n=SAMPLE_N, con=None, out=say):
    """Re-derive n queued documents of each kind whose current producer has no verdict and no sample yet into the
    side table, through the secret scan, as collect would store them: documents the search log found first, then a
    stable spread, walking on past any that can't be made now (_walk). A document whose conversion fails goes into
    the side table as failed, and the next sample of that version tries it once more (the only thing a sample does
    once taken), so one failed run never decides alone; one that can't be read at that second try is dropped from
    the sample, so it never holds the decision up. One the secret scan refuses stays in the sample without a vote
    (REFUSED), so a kind it refuses whole is decided too, and not sampled again at every gate. Nothing is sampled for a
    kind whose installed producer isn't its current one (check() moves it first). Reads the originals
    (/usr/bin/python3), under collect's lock: while collect runs, nothing is done. Returns {kind: documents made}."""
    from hayfind import collect as L
    from hayfind import redact as X
    con, own = _store(con)
    res = {}
    try:
        prune(con)
        todo = []
        for k in ([kind] if kind else kinds(con)):
            key, _ = current(con, k)
            if key is None or _verdict(con, k, key):
                continue
            live = queued(con, k)
            if not live:
                continue
            if con.execute("SELECT 1 FROM rederive_sample WHERE to_key=? LIMIT 1", (key,)).fetchone():
                live_ = set(live)
                again = [d for (d,) in con.execute("SELECT doc_id FROM rederive_sample WHERE to_key=? AND "
                                                   "chunks='null' AND tries BETWEEN 0 AND ? ORDER BY doc_id",
                                                   (key, SAMPLE_TRIES - 1))
                         if d in live_]
                if again:
                    todo.append((k, key, again, len(again), True))
                continue
            todo.append((k, key, pick(live, _found()[0], len(live)), n, False))
        if not todo:
            return res
        installed = _installed()
        try:
            with _Staging() as staging:
                for k, key, order, want, again in todo:
                    if installed.get(k) != key:
                        out("derived: %s's installed producer isn't its current one; not sampled" % k)
                        C.log_event("rederive-sample-moved", source_kind=k, n=0)
                        continue
                    got = _walk(k, key, order, staging, want)
                    if got["moved"]:                 # the installed producer changed again: its own move comes first
                        out("derived: %s's producer changed again since it was queued; not sampled" % k)
                        C.log_event("rederive-sample-moved", source_kind=k, n=1)
                        continue
                    docs_ = [doc for _, doc in got["made"]]
                    try:
                        kept, _counters = X.redact_docs(docs_, str(staging)) if docs_ else ([], {})
                    finally:
                        for doc in docs_:
                            take(doc.doc_id, doc.content_hash)
                    by_id = {doc.doc_id: [ch.text for ch in doc.chunks] for doc in kept}
                    now = C.now_iso()
                    with con:
                        con.executemany("INSERT OR REPLACE INTO rederive_sample(source_kind, to_key, doc_id, chunks, "
                                        "made_at, tries) VALUES (?, ?, ?, ?, ?, 0)",
                                        [(k, key, d, json.dumps(by_id[d], ensure_ascii=False), now)
                                         for d, _ in got["made"] if d in by_id])
                        refused = [d for d, _ in got["made"] if d not in by_id]
                        con.executemany("INSERT OR REPLACE INTO rederive_sample(source_kind, to_key, doc_id, chunks, "
                                        "made_at, tries) VALUES (?, ?, ?, 'null', ?, ?)",
                                        [(k, key, d, now, REFUSED) for d in refused])
                        con.executemany("INSERT INTO rederive_sample(source_kind, to_key, doc_id, chunks, made_at, "
                                        "tries) VALUES (?, ?, ?, 'null', ?, 1) ON CONFLICT(to_key, doc_id) DO UPDATE "
                                        "SET chunks='null', tries=tries+1, made_at=excluded.made_at",
                                        [(k, key, d, now) for d in got["failed"]])
                        con.executemany("UPDATE rederive_queue SET state='done' WHERE doc_id=? AND to_key=?",
                                        [(d, key) for d in got["gone"]])
                        # gone, or (tried again) not readable now: its one failure stops holding the decision up
                        dropped = got["skipped"] if again else []
                        con.executemany("DELETE FROM rederive_sample WHERE doc_id=? AND to_key=?",
                                        [(d, key) for d in got["gone"] + dropped])
                    res[k] = len(by_id)
                    C.log_event("rederive-sampled", source_kind=k, n=len(by_id), failed=len(got["failed"]),
                                unreadable=len(got["skipped"]), gone=len(got["gone"]), refused=len(refused))
                    out("derived: %s: %d documents re-derived into the sample%s" % (
                        k, len(by_id), ", %d failed to convert" % len(got["failed"]) if got["failed"] else ""))
        except L.AlreadyRunning:
            out("derived: collect is running; nothing sampled")
        return res
    finally:
        if own:
            con.close()


def _verdict(con, kind, key):
    """(verdict, reason, stop) of a kind's producer, None without one. stop: whether the documents older rules of
    hayfind's read keep their text too (vote())."""
    row = con.execute("SELECT verdict, reason, score FROM rederive_verdict WHERE source_kind=? AND to_key=?",
                      (kind, key)).fetchone()
    return row and (row[0], row[1], bool(json.loads(row[2]).get("stop", row[1] == "worse")))


def _body(chunks):
    """A document's text without its chunks' header lines (every chunk starts with one)."""
    return "\n".join(t.split("\n", 1)[1] if "\n" in t else "" for t in chunks)


def lost_text(old, new, kind=None):
    """True when a document's new chunk texts hold under SAMPLE_UNDERREAD of the readable characters its old ones have,
    both as common.pdf_clean leaves them (so joined Thai or composed letters lose nothing), without spaces and what
    garbled_chars counts. A letter the old text has fewer of counts as its UTF-8 bytes from there on: read in a wrong
    charset it was up to that many characters, and the right text isn't the poorer one for being shorter.
    A mail's body, what follows its first empty line, is also measured alone: its From, To and Subject can be longer."""
    old, new = _body(old), _body(new)
    return _lost(old, new) or (kind in ("eml", "emlx") and _lost(old.partition("\n\n")[2], new.partition("\n\n")[2]))


def _lost(old, new):
    from hayfind import replay as RP
    old, new = Counter(C.pdf_clean(old)), Counter(C.pdf_clean(new))
    readable = lambda ch: not ch.isspace() and not RP.garbled_chars(ch)          # noqa: E731
    had = sum(n for ch, n in old.items() if readable(ch))
    kept = sum(min(n, old[ch]) + max(0, n - old[ch]) * len(ch.encode("utf-8")) for ch, n in new.items() if readable(ch))
    return kept < RP.SAMPLE_UNDERREAD * had


def _uncut(old, new):
    """`new` without a last character that is broken, when `old` was misread: the two share under half the letters
    beyond ASCII that either has. A text cut inside its last letter shows that only once it is read right, and is
    no worse for it."""
    from hayfind import replay as RP
    text = new.rstrip()
    if not text or not RP.garbled_chars(text[-1]):
        return new
    had, has = (Counter(ch for ch in x if ord(ch) > 127 and ch.isalpha()) for x in (old, text))
    most = max(sum(had.values()), sum(has.values()))
    return text[:-1] if sum((had & has).values()) * 2 < most else new


def vote(old, new, kind=None):
    """{"docs_better", "docs_worse", "stop"}: how many documents in both (doc_id -> chunk texts) got better and worse,
    each counted alone. Worse: it lost text (lost_text), is newly flagged garbled_text, or its garbled share rose by
    more than GARBLED_EPS, one broken character at the end of a text misread before aside (_uncut); better: the reverse
    of any. One that is flagged garbled_text before and after has no vote.
    stop: more got worse than better, and not one document alone, unless the sample holds no other."""
    from hayfind import replay as RP
    docs = set(old) & set(new)
    better = worse = 0
    for d in docs:
        o, n = (C.pdf_clean(_body(x[d])) for x in (old, new))
        o, n = RP.text_quality(o), RP.text_quality(_uncut(o, n))
        was, now = ("garbled_text" in q["flags"] for q in (o, n))
        if was and now:
            continue
        rose = n["garbled"] / float(n["chars"] or 1) - o["garbled"] / float(o["chars"] or 1)
        if now or rose > GARBLED_EPS or lost_text(old[d], new[d], kind):
            worse += 1
        elif was or rose < -GARBLED_EPS or lost_text(new[d], old[d], kind):
            better += 1
    return {"docs_better": better, "docs_worse": worse, "stop": worse > better and (worse > 1 or len(docs) == 1)}


def _has_text(chunks):
    """True when a document's chunks hold a text layer (replay.text_quality doesn't flag their body no_text_layer)."""
    from hayfind import replay as RP
    return "no_text_layer" not in RP.text_quality(_body(chunks))["flags"]


def score(old, new, ranker=None, index=None, own=False):
    """Old text against new for the documents in both: {"n", "flags_old", "flags_new", "garbled_old", "garbled_new",
    "chars_old", "chars_new", "rank", "flagged", "errors", "failed"} (rank: replay.rank_summary of the ranker's rows,
    or None without a ranker; errors and failed are decide()'s). old and new: doc_id -> the document's chunk texts,
    compared as common.pdf_clean leaves them, so a text that is only composed (NFC) isn't one that lost characters.
    own: hayfind's own reading of the bytes made them (OWN_TOOL), so only their garbled characters are flagged: a
    letter read in the wrong charset is up to three characters, so the right text is the shorter one."""
    from hayfind import replay as RP
    docs = sorted(set(old) & set(new))
    s = {"n": len(docs), "flags_old": 0, "flags_new": 0, "chars_old": 0, "chars_new": 0, "garbled_old": 0.0,
         "garbled_new": 0.0, "rank": None, "flagged": {}, "errors": 0, "failed": 0}
    g_old = g_new = 0
    for d in docs:
        qo, qn = RP.compare_texts(C.pdf_clean(_body(old[d])), C.pdf_clean(_body(new[d])))
        if own:
            for q in (qo, qn):
                q["flags"] = [f for f in q["flags"] if f == "garbled_text"]
        s["flags_old"] += len(qo["flags"])
        s["flags_new"] += len(qn["flags"])
        for f in qn["flags"]:
            s["flagged"][f] = s["flagged"].get(f, 0) + 1
        s["chars_old"] += qo["chars"]
        s["chars_new"] += qn["chars"]
        g_old += qo["garbled"]
        g_new += qn["garbled"]
    s["garbled_old"] = round(g_old / s["chars_old"], 6) if s["chars_old"] else 0.0
    s["garbled_new"] = round(g_new / s["chars_new"], 6) if s["chars_new"] else 0.0
    if ranker is not None and docs:
        rows = ranker(index, {d: new[d] for d in docs})
        s["rank"] = RP.rank_summary(rows or [])
    return s


def judge(s):
    """("release" | "skip", reason) for a score: worse on any signal (a conversion error, more flags, a higher
    garbled share, more found documents ranked lower than higher) skips; better on the garbled share or the ranks
    releases; the same with fewer flags releases; the same skips."""
    flags = "fewer" if s["flags_new"] < s["flags_old"] else "more" if s["flags_new"] > s["flags_old"] else "same"
    d = s["garbled_new"] - s["garbled_old"]
    garbled = "better" if d < -GARBLED_EPS else "worse" if d > GARBLED_EPS else "same"
    r = s.get("rank") or {}
    rank = None
    if r.get("n"):
        rank = "better" if r["better"] > r["worse"] else "worse" if r["worse"] > r["better"] else "same"
    if s.get("errors") or flags == "more" or garbled == "worse" or rank == "worse":
        return "skip", "worse"
    if garbled == "better" or rank == "better":
        return "release", "better"
    if flags == "fewer":
        return "release", "same, fewer flags"
    return "skip", "same"


def _wait(con, kind, key, why, out):
    """A kind's decision waits (no verdict, its sample kept): logged once per kind, producer and reason, through a
    mark in the store's meta table. Returns ("wait", why)."""
    with con:
        first = con.execute("INSERT OR IGNORE INTO meta(key, value) VALUES (?, ?)",
                            ("wait:%s:%s:%s" % (kind, key, why), C.now_iso())).rowcount
    if first:
        C.log_event("rederive-needs-ranks" if why == "ranks" else "rederive-convert-retry", source_kind=kind,
                    key=key[:12])
    out("derived: %s waits: %s" % (kind, "a logged search found a sampled document, so decide --rank compares its "
                                         "ranks" if why == "ranks" else "a sampled document failed to convert in one "
                                         "run so far, and the next sample tries it again"))
    return "wait", "ranks needed" if why == "ranks" else "conversion retry"


def decide(kind=None, ranker=None, con=None, out=say):
    """Score each kind's sample and decide: release the full re-derive (its queue rows become released) or skip the
    version for that kind (they become skipped, the verdict is logged once, and a worse one is told to the owner
    once). The side table is emptied either way.

    The documents that older rules of hayfind's read are judged one by one (vote()): they are released unless more of
    them got worse than better. No rank and no failed conversion counts against them (apply() keeps the text of the
    document it can't convert), so they wait for neither.

    The others differ by their tool alone and are judged as a whole (judge()). A conversion error is a sampled one
    whose indexed text has a text layer and that failed to convert in SAMPLE_TRIES sample runs; one that failed in
    fewer makes the kind wait for the next sample (_wait), as does, without a ranker, a sampled one a logged search
    with a query vector found (decide --rank compares its ranks). Their verdict is the kind's; where the sample has
    none, it is what the vote says, and one that stops the older ones stops these too.

    Returns {kind: (verdict, reason)}, or ("wait", why) for a kind that waits."""
    con, own = _store(con)
    res = {}
    try:
        prune(con)
        for k in ([kind] if kind else kinds(con)):
            key, producer = current(con, k)
            if key is None or _verdict(con, k, key):
                continue
            live = set(queued(con, k))
            rows = [(d, json.loads(c), t) for d, c, t in con.execute(
                "SELECT doc_id, chunks, tries FROM rederive_sample WHERE to_key=?", (key,)) if d in live]
            if not rows:
                continue
            old = {}
            for d, t in _index_rows(None, "SELECT doc_id, text FROM chunks WHERE doc_id IN (%s) ORDER BY doc_id, seq"
                                    % ",".join("?" * len(rows)), sorted(d for d, _, _ in rows)):
                old.setdefault(d, []).append(t)
            new = {d: c for d, c, _ in rows if c is not None}
            froms = dict(con.execute("SELECT doc_id, from_key FROM rederive_queue WHERE source_kind=? AND to_key=? "
                                     "AND state='queued'", (k, key)))
            older = _older(con, k, key, set(froms.values()))
            tool = {d for d, _, _ in rows if froms.get(d) not in older}
            errors = {d: t for d, c, t in rows if c is None and t != REFUSED and d in tool
                      and _has_text(old.get(d, []))}
            if any(t < SAMPLE_TRIES for t in errors.values()):
                res[k] = _wait(con, k, key, "conversion", out)
                continue
            if ranker is None and set(new) & tool & _found()[1] and _ranks_compared():
                res[k] = _wait(con, k, key, "ranks", out)
                continue
            both = {d: c for d, c in new.items() if d in old}
            by_tool = {d: c for d, c in both.items() if d in tool}
            by_rules = {d: c for d, c in both.items() if d not in tool}
            idx = C.open_index(readonly=True) if ranker is not None and tool else None
            try:
                s = score(old, by_tool if tool else both, ranker if tool else None, idx, _own(producer))
            finally:
                if idx is not None:
                    idx.close()
            s["errors"] = len(errors)
            s["failed"] = sum(1 for _, c, t in rows if c is None and t != REFUSED)
            s.update(vote(old, by_rules or both, k))
            stopped = s["stop"] and (by_rules or not tool)
            if stopped:
                verdict, reason = "skip", "worse"
            elif tool:
                verdict, reason = judge(s)
            else:
                verdict, reason = ("release", "better") if s["docs_better"] > s["docs_worse"] else ("skip", "same")
            with con:
                con.execute("INSERT INTO rederive_verdict(source_kind, to_key, verdict, reason, score, at) "
                            "VALUES (?, ?, ?, ?, ?, ?)", (k, key, verdict, reason, json.dumps(s, sort_keys=True),
                                                          C.now_iso()))
                released = 0
                for f in sorted(set(froms.values())):
                    state = _outcome((verdict, reason, s["stop"]), f in older)
                    n = con.execute("UPDATE rederive_queue SET state=? WHERE source_kind=? AND to_key=? AND from_key=? "
                                    "AND state='queued'", (state, k, key, f)).rowcount
                    released += n if state == "released" and verdict != "release" else 0
                con.execute("DELETE FROM rederive_sample WHERE to_key=?", (key,))
            res[k] = (verdict, reason)
            _told(k, key, producer, verdict, reason, s, out, released, len(by_rules) if stopped else 0)
    finally:
        if own:
            con.close()
    return res


def _told(kind, key, producer, verdict, reason, s, out, by_rules=0, voted=0):
    """The verdict in the event log (once: the verdict row is written once per kind and producer), and for a worse
    one an alert to the owner with counts only. by_rules: how many documents a skipped version releases all the same,
    because older rules of hayfind's read them. voted: how many sampled documents of older rules the version was
    stopped by, 0 when it wasn't by them."""
    tool = (producer or {}).get("tool")
    version = (producer or {}).get("tool_version")
    rank = s.get("rank") or {}
    C.log_event("rederive-" + ("released" if verdict == "release" else "skipped"), source_kind=kind, reason=reason,
                tool=tool, version=version, key=key[:12], n=s["n"], flags_old=s["flags_old"],
                flags_new=s["flags_new"], garbled_old=s["garbled_old"], garbled_new=s["garbled_new"],
                errors=s.get("errors", 0), rank=rank or None, older_rules=by_rules,
                docs_better=s.get("docs_better", 0), docs_worse=s.get("docs_worse", 0))
    errors = ", %d failed to convert" % s["errors"] if s.get("errors") else ""
    out("derived: %s %s (%s): %d sampled%s, flags %d -> %d, garbled %.4f -> %.4f%s" % (
        kind, "released" if verdict == "release" else "skipped", reason, s["n"], errors, s["flags_old"],
        s["flags_new"], s["garbled_old"], s["garbled_new"],
        ", ranks better %d, same %d, worse %d" % (rank["better"], rank["same"], rank["worse"]) if rank.get("n") else ""))
    if by_rules:
        out("derived: %s: %d read by older rules of hayfind released" % (kind, by_rules))
    if verdict == "skip" and reason == "worse":
        try:
            from hayfind import notify
            notify.alert("rederive-skipped-%s" % kind, "%s text from %s is worse; not re-derived" % (
                kind, " ".join(v for v in (tool or "the new producer", version) if v)),
                RULES_WORSE % (voted, kind, s["docs_worse"], s["docs_better"]) if voted else
                "derived: a sample of %d %s documents made again by the producer installed now scored worse than "
                "their indexed text (%sflags %d -> %d, garbled share %.4f -> %.4f%s), so the indexed text was kept "
                "and this version is skipped for %s. Documents that change are still converted by it.%s\nLog: %s" % (
                    s["n"], kind, "%d failed to convert twice; " % s["errors"] if s.get("errors") else "",
                    s["flags_old"], s["flags_new"], s["garbled_old"], s["garbled_new"],
                    "; found documents ranked better %d, same %d, worse %d" % (rank["better"], rank["same"],
                                                                             rank["worse"]) if rank.get("n") else "",
                    kind, " " + OLDER_ANYWAY % by_rules if by_rules else "",
                    C.P.logs / ("events-%s.jsonl" % datetime.now(C.ZONE).strftime("%Y-%m"))))
        except Exception as e:                          # an alert that can't go out never stops the gate
            C.log_event("alert-failed", alert="rederive-skipped-%s" % kind, error=C.error_text(e)[:200])


def _ranks_compared():
    """False when the profile runs no embedder (the exact tier): no `decide --rank` will come to compare ranks."""
    from hayfind import models
    return bool(models.MAIN)


def _own(producer):
    return (producer or {}).get("tool") == OWN_TOOL


def gate(kind=None, n=SAMPLE_N, ranker=None, out=say):
    """sample(), then decide()."""
    sample(kind, n, out=out)
    return decide(kind, ranker, out=out)

# ------------------------------------------------------------------ the full re-derive


def _lost_text(db, doc_id, doc, kind):
    """lost_text() of a document made again against its indexed text."""
    return lost_text([t for (t,) in db.execute("SELECT text FROM chunks WHERE doc_id=? ORDER BY seq", (doc_id,))],
                     [ch.text for ch in doc.chunks], kind)


def _lost_lines(db, doc_id, doc):
    """True when a mail made again without its HTML body, which took too long, has fewer lines than its indexed text:
    that one had the body. (Lines, not characters: a wrong charset gives more of those.)"""
    lines = lambda chunks: sum(1 for ln in _body(chunks).split("\n") if ln.strip())     # noqa: E731
    return lines([ch.text for ch in doc.chunks]) < lines(
        [t for (t,) in db.execute("SELECT text FROM chunks WHERE doc_id=? ORDER BY seq", (doc_id,))])


def _on_term(gone):
    """SIGTERM asks apply() to stop: it goes into `gone`, and the loop ends after the document in hand. The handler
    there was, or None off the main thread."""
    try:
        return signal.signal(signal.SIGTERM, lambda signum, frame: gone.append(signum))
    except ValueError:
        return None


def apply(limit=None, minutes=None, out=say):
    """The full re-derive of the released documents (the heavy window): each is made again with the current producer,
    goes through the secret scan and is stored with collect.replace_doc, whose savepoint deletes the old chunks only
    as the new ones go in; its queue row is then done. A document whose original is gone is done too (the next collect
    deletes it). A document whose conversion fails, or whose new text lost much of its indexed text (lost_text), is
    never stored: its chunks, full-text rows and producer row stay as they are. One that lost text is skipped at once,
    one that failed after APPLY_TRIES runs (both logged with counts only). One that can't be read now (in iCloud alone,
    say) stays released however often. A document that left the index since it was queued is never stored, and one the
    secret scan refuses is skipped. A kind whose installed producer isn't the released one (it moved again, or its
    version can't be read now) waits for a later run.

    Stops between documents: on a SIGTERM (the job's watcher), with `minutes` once they have passed since it started (common.step_deadline), however many
    documents there were; without them after `limit` documents, not counting those that are gone or can't be
    read now. The next document is always of the kind that had the least time in this run, so no kind waits for another
    to finish. Reads the originals and writes the index, under collect's lock (/usr/bin/python3). Returns {"done",
    "changed", "failed", "left"}."""
    from hayfind import collect as L
    from hayfind import redact as X
    deadline = C.step_deadline(minutes)
    res = {"done": 0, "changed": 0, "failed": 0, "left": 0}
    gone = []
    before = _on_term(gone)
    con = open_store()
    try:
        prune(con)
        todo = {k: queued(con, k, "released")[::-1] for k in kinds(con)}         # each popped from its end
        todo = {k: ds for k, ds in todo.items() if ds}
        if not todo:
            return res
        installed = _installed()
        failures = []                                    # [(doc_id, to_key)] not stored this run
        tried, unavailable, why, lost = 0, 0, None, 0
        try:
            with _Staging() as staging:
                db = C.open_index()
                L._other_scanner(db, whole=False)
                batch = []                               # [(doc_id, to_key, Doc or None)]

                def flush():
                    docs = [doc for _, _, doc in batch if doc is not None]
                    try:
                        kept, _counters = X.redact_docs(docs, str(staging)) if docs else ([], {})
                        for nd in kept:
                            L.replace_doc(db, nd)
                            members.made_again(db, nd.doc_id)
                    finally:
                        for doc in docs:
                            take(doc.doc_id, doc.content_hash)
                    if kept:
                        C.bump(db, "index_gen")          # in the same commit, so a reader's cache sees the change
                    db.commit()
                    stored = {nd.doc_id for nd in kept}
                    with con:                            # refused: not done, or check() would queue it every time
                        con.executemany("UPDATE rederive_queue SET state=? WHERE doc_id=? AND to_key=?",
                                        [("done" if doc is None or d in stored else "skipped", d, key)
                                         for d, key, doc in batch])
                    res["changed"] += len(kept)
                    res["done"] += len(batch)
                    del batch[:]
                keys = {k: current(con, k)[0] for k in todo}
                own = {k for k in todo if _own(current(con, k)[1])}
                spent = dict.fromkeys(todo, 0.0)         # seconds each kind had in this run
                for k in sorted(todo):
                    if installed.get(k) != keys[k]:
                        del todo[k]
                        out("derived: %s's installed producer isn't the released one; its re-derive waits" % k)
                        C.log_event("rederive-apply-held", source_kind=k)
                k = None
                try:
                    while todo:
                        now = time.monotonic()
                        if k is not None:
                            spent[k] += now - since
                            if not todo.get(k):
                                todo.pop(k, None)
                                if not todo:
                                    break
                        if gone or C.deadline_passed(deadline) or (limit and deadline is None and tried >= limit):
                            break
                        k, since = min(todo, key=lambda x: (spent[x], x)), now
                        key, d = keys[k], todo[k].pop()
                        if not db.execute("SELECT 1 FROM documents WHERE doc_id=?", (d,)).fetchone():
                            batch.append((d, key, None))   # forgotten, or deleted by a collect, since prune()
                            continue
                        st, doc, pk = _make_one(_rederiver(k), k, d, staging)
                        if st == "unavailable":          # can't be read now: stays released for a later run
                            unavailable, why = unavailable + 1, pk
                            continue
                        tried += st != "gone"
                        if st == "gone":
                            batch.append((d, key, None))
                        elif st == "made" and pk == key and not _lost_text(db, d, doc, k):
                            batch.append((d, key, doc))
                        elif st == "failed" and k in own and not (_lost_lines(db, d, doc)
                                                                  or _lost_text(db, d, doc, k)):
                            take(doc.doc_id, doc.content_hash)     # the index has no more of it: stored as it is
                            made_by(doc.doc_id, doc.content_hash, k, current(con, k)[1])
                            batch.append((d, key, doc))
                        else:
                            take(doc.doc_id, doc.content_hash)
                            if (st == "made" and pk != key) or st == "unnamed":
                                todo.pop(k)
                                out("derived: %s's producer changed again or can't be named; the re-derive waits" % k)
                                C.log_event("rederive-apply-held", source_kind=k)
                            elif st == "made":           # lost much of the indexed text, as it would again
                                lost += 1
                                with con:
                                    con.execute("UPDATE rederive_queue SET state='skipped' WHERE doc_id=? AND "
                                                "to_key=?", (d, key))
                            else:
                                failures.append((d, key))
                            continue
                        if len(batch) >= APPLY_BATCH:
                            flush()
                    flush()
                except X.SecretScanError as e:           # nothing of that batch was stored; they stay released
                    db.rollback()
                    del batch[:]
                    C.log_event("rederive-secret-scan-failed", error=str(e)[:200])
                    out("derived: the secret scan failed, nothing of the last batch was stored: %s" % e)
                finally:
                    db.close()
        except L.AlreadyRunning:
            out("derived: collect is running; nothing re-derived")
            return res
        if unavailable:
            C.log_event("rederive-unavailable", n=unavailable, error=why)
        res["failed"] = len(failures) + lost
        if lost:
            C.log_event("rederive-lost-text", n=lost)
            out("derived: %d kept their indexed text and are skipped: the new one lost much of it" % lost)
        if failures:
            given_up = 0
            with con:
                for d, key in failures:
                    con.execute("UPDATE rederive_queue SET tries=tries+1 WHERE doc_id=? AND to_key=?", (d, key))
                    given_up += con.execute("UPDATE rederive_queue SET state='skipped' WHERE doc_id=? AND to_key=? "
                                            "AND state='released' AND tries>=?", (d, key, APPLY_TRIES)).rowcount
            C.log_event("rederive-convert-failed", n=len(failures), given_up=given_up)
            out("derived: %d kept their indexed text: the conversion failed%s" % (
                len(failures), "; %d skipped after %d runs" % (given_up, APPLY_TRIES) if given_up else ""))
        res["left"] = sum(len(queued(con, k, "released")) for k in kinds(con))
    finally:
        con.close()
        if before is not None:
            signal.signal(signal.SIGTERM, before)
    C.log_event("rederive-applied", **res)
    out("derived: %d re-derived (%d changed), %d left" % (res["done"], res["changed"], res["left"]))
    return res

# ------------------------------------------------------------------ status and the command


def status():
    """{"kinds": {kind: {"current": {tool, tool_version, rules, key}, "queue": {state: n}, "verdict": [verdict,
    reason]}},
    "derived_text": {"rows", "stale"}, "seen_paths": n}; {} before the store exists."""
    try:
        con = open_store(readonly=True)
    except FileNotFoundError:
        return {}
    try:
        out = {"kinds": {}}
        for k in kinds(con):
            key, producer = current(con, k)
            q = dict(con.execute("SELECT state, COUNT(*) FROM rederive_queue WHERE source_kind=? AND to_key=? "
                                 "GROUP BY state", (k, key)).fetchall())
            v = _verdict(con, k, key)
            out["kinds"][k] = {"current": {"tool": (producer or {}).get("tool"),
                                           "tool_version": (producer or {}).get("tool_version"),
                                           "rules": rules_of(k, producer), "key": key[:12]},
                               "queue": q, "verdict": list(v[:2]) if v else None}
        r = con.execute("SELECT COUNT(*), COALESCE(SUM(stale), 0) FROM derived_text").fetchone()
        out["derived_text"] = {"rows": r[0], "stale": r[1]}
        out["seen_paths"] = con.execute("SELECT COUNT(*) FROM seen_paths").fetchone()[0]
        return out
    finally:
        con.close()


def main(argv=None):
    from hayfind.cli import json_text, term_text        # every line below that names what a user or a file gave
    ap = argparse.ArgumentParser(prog="derived", description="The derived-text store and the re-derive gate.")
    sub = ap.add_subparsers(dest="cmd")
    sub.add_parser("check", help="read the installed producers' versions and queue the documents of a moved one")
    for name, hlp in (("sample", "re-derive a sample of each kind's queue into the side table"),
                      ("gate", "sample, then decide without ranks (a kind whose sample a logged search found waits "
                               "for decide --rank)")):
        p = sub.add_parser(name, help=hlp)
        p.add_argument("--n", type=int, default=SAMPLE_N, help="documents per sample (default %d)" % SAMPLE_N)
        p.add_argument("--kind")
    p = sub.add_parser("decide", help="score the samples and release or skip each kind's version")
    p.add_argument("--kind")
    p.add_argument("--rank", action="store_true", help="also compare found documents' ranks (venv, GPU lock)")
    p.add_argument("--wait-gpu", type=float, default=20, help="minutes to wait for the GPU lock with --rank")
    p = sub.add_parser("apply", help="re-derive the released documents into the index")
    p.add_argument("--limit", type=int, help="documents at most; with --minutes the time decides instead")
    p.add_argument("--minutes", type=float, help="stop cleanly between documents once this many have passed")
    sub.add_parser("forget", help="delete derived text no seen path points to")
    p = sub.add_parser("status")
    p.add_argument("--json", action="store_true")
    try:
        a = ap.parse_args(argv)
    except SystemExit as e:
        return 0 if e.code in (0, None) else 2
    if not a.cmd:
        ap.print_help()
        return 2
    if getattr(a, "n", 1) is not None and getattr(a, "n", 1) < 1:
        print("derived: --n must be at least 1", file=sys.stderr)
        return 2
    if a.cmd != "status" and not C.HOME.is_dir():
        print(term_text("derived: %s" % SF.missing_text(C.HOME)), file=sys.stderr)
        return 3
    if a.cmd == "apply" and a.minutes is not None and not 0 <= a.minutes < float("inf"):     # nan is neither
        print("derived: --minutes must be 0 or more", file=sys.stderr)        # a usage error, before any refusal
        return 2
    if a.cmd in ("sample", "gate", "apply"):            # they read originals through the guard, as collect does
        from hayfind import collect as L
        if L.GUARD_ERROR is not None:                   # refused as collect refuses: one line, exit 5, nothing read
            print(term_text("derived: refused: %s; nothing was read (hayfind doctor's deny_lists check names the fix)"
                            % L._one_line(L.GUARD_ERROR).rstrip(".")), file=sys.stderr)
            return 5
    from hayfind import redact as X
    try:
        if a.cmd == "check":
            check()
        elif a.cmd == "sample":
            sample(a.kind, a.n)
        elif a.cmd == "gate":
            gate(a.kind, a.n)
        elif a.cmd == "decide":
            ranker = None
            if a.rank:
                from hayfind import replay as RP
                ranker = RP.sample_ranker(wait_gpu=a.wait_gpu)
            try:
                decide(a.kind, ranker)
            except Exception as e:
                code = getattr(e, "code", None)
                if code in (5, 75, 76):
                    print(term_text("derived: decide deferred (%s)" % getattr(e, "why", e)), file=sys.stderr)
                    return 5
                raise
        elif a.cmd == "apply":
            apply(a.limit, a.minutes)
        elif a.cmd == "forget":
            print("derived: %d rows forgotten" % forget())
        else:
            st = status()
            if a.json:
                print(json_text(json.dumps(st, ensure_ascii=False, sort_keys=True)))
            elif not st:
                print("derived: no store yet")
            else:
                for k, v in sorted(st["kinds"].items()):
                    print(term_text("%s: %s %s, queue %s%s" % (
                        k, v["current"]["tool"], v["current"]["tool_version"]
                        or ("rules %d" % v["current"]["rules"] if v["current"]["rules"] else "?"),
                        ", ".join("%s %d" % kv for kv in sorted(v["queue"].items())) or "empty",
                        "; %s (%s)" % tuple(v["verdict"]) if v["verdict"] else "")))
                print("derived text: %d rows, %d stale; %d seen paths" % (st["derived_text"]["rows"],
                                                                         st["derived_text"]["stale"], st["seen_paths"]))
    except ValueError as e:
        print(term_text("derived: %s" % e), file=sys.stderr)
        return 2
    except (OSError, sqlite3.Error, X.SecretScanError) as e:
        print(term_text("derived: %s" % C.error_text(e)), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    from hayfind.derived import main as _main            # the module the readers hand their producers to (_MADE)
    sys.exit(_main())
