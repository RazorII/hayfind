"""schema.py: the index.db schema, its version and its meta table.

stdlib only; runs on /usr/bin/python3 3.9 and the venv. common.open_index opens the database and calls on_open(),
which creates a new index at the current version, passes a current one, and refuses to write an older or a newer
one (SchemaError). An index written by version 1 code is moved to version 2 by `hayfind migrate` (cmd_migrate.py
backs it up first, then calls migrate_v1() here). Reading an older index stays allowed.

Version 2 is docs/schema-v2.sql, the frozen DDL; SCHEMA below holds the same statements (a test compares them).
It differs from version 1 (SCHEMA_V1, kept as written) in four ways: documents.source has no CHECK, because the
reader registry is the check; `sources` records every reader that has written; `doc_producer` records which
producer made a document's text; `forgotten` records the documents the owner removed. The meta rows are
schema_version, index_gen, created (ISO 8601 with the index's UTC offset) and timezone (the index's IANA zone:
every row is written in it, so a change of zone is a migration of its own).
"""
from __future__ import annotations

import re
import sqlite3
from datetime import datetime, timezone

# ------------------------------------------------------------------ index.db

SCHEMA_VERSION = "2"                  # the meta value this code writes; versions are compared as integers
VERSION = int(SCHEMA_VERSION)

# Version 1, as the code before version 2 created it. Kept to read an old index's shape (and for the tests'
# fake version 1 indexes); never created by this code.
SCHEMA_V1 = """
CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT NOT NULL);

CREATE TABLE IF NOT EXISTS documents(
  doc_id       TEXT PRIMARY KEY,
  source       TEXT NOT NULL CHECK(source IN ('convo','page','file','purchase','note','reminder')),
  title        TEXT NOT NULL DEFAULT '',
  date         TEXT,
  born         TEXT NOT NULL,
  date_last    TEXT,
  path         TEXT,
  content_hash TEXT NOT NULL,
  source_key   TEXT NOT NULL,
  state        TEXT NOT NULL DEFAULT 'live' CHECK(state IN ('live','evicted','missing')),
  first_seen   TEXT NOT NULL,
  last_seen    TEXT NOT NULL,
  n_chunks     INTEGER NOT NULL DEFAULT 0,
  extra        TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS documents_hash   ON documents(content_hash);
CREATE INDEX IF NOT EXISTS documents_source ON documents(source, date);

CREATE TABLE IF NOT EXISTS doc_tags(
  doc_id TEXT NOT NULL REFERENCES documents(doc_id) ON DELETE CASCADE,
  kind   TEXT NOT NULL CHECK(kind IN ('ws','session')),
  value  TEXT NOT NULL,
  PRIMARY KEY(doc_id, kind, value));
CREATE INDEX IF NOT EXISTS doc_tags_value ON doc_tags(kind, value);

CREATE TABLE IF NOT EXISTS chunks(
  chunk_id   INTEGER PRIMARY KEY AUTOINCREMENT,
  doc_id     TEXT NOT NULL REFERENCES documents(doc_id) ON DELETE CASCADE,
  seq        INTEGER NOT NULL,
  date       TEXT,
  ts         TEXT,
  text       TEXT NOT NULL,
  text_hash  TEXT NOT NULL,
  redactions INTEGER NOT NULL DEFAULT 0,
  UNIQUE(doc_id, seq));
CREATE INDEX IF NOT EXISTS chunks_hash ON chunks(text_hash);

CREATE VIRTUAL TABLE IF NOT EXISTS fts USING fts5(body, tokenize='unicode61 remove_diacritics 2');
CREATE TRIGGER IF NOT EXISTS chunks_ad AFTER DELETE ON chunks BEGIN
  DELETE FROM fts WHERE rowid = old.chunk_id;
END;

CREATE TABLE IF NOT EXISTS links(
  url_norm   TEXT NOT NULL,
  session_id TEXT NOT NULL,
  kind       TEXT NOT NULL CHECK(kind IN ('pasted','fetched','cited')),
  first_ts   TEXT,
  PRIMARY KEY(url_norm, session_id, kind));

CREATE TABLE IF NOT EXISTS pages(
  url_norm     TEXT PRIMARY KEY,
  url          TEXT NOT NULL,
  status       TEXT NOT NULL CHECK(status IN ('pending','ok','thin','dead','blocked','routed','skipped','error')),
  reason       TEXT,
  snapshot     TEXT,
  fetched_at   TEXT,
  origin       TEXT,
  wayback_ts   TEXT,
  http_status  INTEGER,
  attempts     INTEGER NOT NULL DEFAULT 0,
  next_try     TEXT,
  first_linked TEXT);

CREATE TABLE IF NOT EXISTS session_files(
  session_id TEXT NOT NULL,
  path       TEXT NOT NULL,
  op         TEXT NOT NULL CHECK(op IN ('read','edit','write')),
  first_ts   TEXT,
  n          INTEGER NOT NULL DEFAULT 1,
  PRIMARY KEY(session_id, path, op));

CREATE TABLE IF NOT EXISTS runs(run_id TEXT PRIMARY KEY, kind TEXT NOT NULL, started TEXT NOT NULL, ended TEXT,
                                ok INTEGER, stats TEXT);
"""

# Version 2: the statements of docs/schema-v2.sql, in its order and with its text.
SCHEMA = """
CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT NOT NULL);

CREATE TABLE IF NOT EXISTS documents(
  doc_id       TEXT PRIMARY KEY,
  source       TEXT NOT NULL,
  title        TEXT NOT NULL DEFAULT '',
  date         TEXT,
  born         TEXT NOT NULL,
  date_last    TEXT,
  path         TEXT,
  content_hash TEXT NOT NULL,
  source_key   TEXT NOT NULL,
  state        TEXT NOT NULL DEFAULT 'live' CHECK(state IN ('live','evicted','missing')),
  first_seen   TEXT NOT NULL,
  last_seen    TEXT NOT NULL,
  n_chunks     INTEGER NOT NULL DEFAULT 0,
  extra        TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS documents_hash   ON documents(content_hash);
CREATE INDEX IF NOT EXISTS documents_source ON documents(source, date);

CREATE TABLE IF NOT EXISTS doc_tags(
  doc_id TEXT NOT NULL REFERENCES documents(doc_id) ON DELETE CASCADE,
  kind   TEXT NOT NULL CHECK(kind IN ('ws','session')),
  value  TEXT NOT NULL,
  PRIMARY KEY(doc_id, kind, value));
CREATE INDEX IF NOT EXISTS doc_tags_value ON doc_tags(kind, value);

CREATE TABLE IF NOT EXISTS chunks(
  chunk_id   INTEGER PRIMARY KEY AUTOINCREMENT,
  doc_id     TEXT NOT NULL REFERENCES documents(doc_id) ON DELETE CASCADE,
  seq        INTEGER NOT NULL,
  date       TEXT,
  ts         TEXT,
  text       TEXT NOT NULL,
  text_hash  TEXT NOT NULL,
  redactions INTEGER NOT NULL DEFAULT 0,
  UNIQUE(doc_id, seq));
CREATE INDEX IF NOT EXISTS chunks_hash ON chunks(text_hash);

CREATE VIRTUAL TABLE IF NOT EXISTS fts USING fts5(body, tokenize='unicode61 remove_diacritics 2');
CREATE TRIGGER IF NOT EXISTS chunks_ad AFTER DELETE ON chunks BEGIN
  DELETE FROM fts WHERE rowid = old.chunk_id;
END;

CREATE TABLE IF NOT EXISTS links(
  url_norm   TEXT NOT NULL,
  session_id TEXT NOT NULL,
  kind       TEXT NOT NULL CHECK(kind IN ('pasted','fetched','cited')),
  first_ts   TEXT,
  PRIMARY KEY(url_norm, session_id, kind));

CREATE TABLE IF NOT EXISTS pages(
  url_norm     TEXT PRIMARY KEY,
  url          TEXT NOT NULL,
  status       TEXT NOT NULL CHECK(status IN ('pending','ok','thin','dead','blocked','routed','skipped','error')),
  reason       TEXT,
  snapshot     TEXT,
  fetched_at   TEXT,
  origin       TEXT,
  wayback_ts   TEXT,
  http_status  INTEGER,
  attempts     INTEGER NOT NULL DEFAULT 0,
  next_try     TEXT,
  first_linked TEXT);

CREATE TABLE IF NOT EXISTS session_files(
  session_id TEXT NOT NULL,
  path       TEXT NOT NULL,
  op         TEXT NOT NULL CHECK(op IN ('read','edit','write')),
  first_ts   TEXT,
  n          INTEGER NOT NULL DEFAULT 1,
  PRIMARY KEY(session_id, path, op));

CREATE TABLE IF NOT EXISTS runs(run_id TEXT PRIMARY KEY, kind TEXT NOT NULL, started TEXT NOT NULL, ended TEXT,
                                ok INTEGER, stats TEXT);

CREATE TABLE IF NOT EXISTS sources(
  name       TEXT PRIMARY KEY,
  first_seen TEXT NOT NULL,
  spec_hash  TEXT);

CREATE TABLE IF NOT EXISTS doc_producer(
  doc_id       TEXT NOT NULL REFERENCES documents(doc_id) ON DELETE CASCADE,
  producer_key TEXT NOT NULL,
  PRIMARY KEY(doc_id, producer_key));
CREATE INDEX IF NOT EXISTS doc_producer_key ON doc_producer(producer_key);

CREATE TABLE IF NOT EXISTS forgotten(
  path   TEXT PRIMARY KEY,
  doc_id TEXT,
  at     TEXT NOT NULL);
"""

# The name the new documents table is built under during a migration, before the old one is dropped.
NEW_DOCUMENTS = "documents_v2"


class SchemaError(RuntimeError):
    """The index can't be written, or migrated, as it stands. `code` says why: unknown (no version this code
    can read), needs_migrate (an older version: run `hayfind migrate`), newer (a newer version: deploy newer
    code), not_v1 (a version 1 index whose shape isn't version 1's), no_offset (its created time has no UTC
    offset), bad_zone (a zone name this Mac doesn't know), zone_mismatch, no_zone (the zone this code writes
    rows in has no IANA name to record, so no new index is made), busy (an open transaction, or foreign keys
    that won't turn off), changed (another writer committed since the backup), failed (a copy count, the
    foreign key check or the integrity check failed). Nothing is changed when it's raised."""

    def __init__(self, code, message):
        RuntimeError.__init__(self, message)
        self.code = code


def statements(script):
    """The complete SQL statements of a script, in order, each without its comment lines (a trigger's body
    stays whole). executescript() commits first, so a migration runs these one by one inside its own BEGIN."""
    out, buf = [], []
    for line in script.splitlines():
        if not buf and (not line.strip() or line.lstrip().startswith("--")):
            continue
        buf.append(line)
        text = "\n".join(buf)
        if sqlite3.complete_statement(text):
            out.append(text.strip())
            buf = []
    if "\n".join(buf).strip():
        raise ValueError("the script ends inside a statement")
    return out


_OBJ = re.compile(r"CREATE\s+(?:VIRTUAL\s+)?(TABLE|INDEX|TRIGGER)\s+IF\s+NOT\s+EXISTS\s+(\w+)(?:\s+ON\s+(\w+))?")


def objects(script):
    """{name: (kind, table, statement)} for every CREATE … IF NOT EXISTS in a script; `table` is an index's
    table, else None."""
    out = {}
    for s in statements(script):
        m = _OBJ.match(s)
        if m:
            out[m.group(2)] = (m.group(1).lower(), m.group(3), s)
    return out


def _columns(db, table):
    return [tuple(r) for r in db.execute("PRAGMA table_info(%s)" % table)]


def _shape(script):
    """{table: PRAGMA table_info rows} of a script's tables, built in memory."""
    mem = sqlite3.connect(":memory:")
    try:
        mem.executescript(script)
        names = [r[0] for r in mem.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE "
                                           "'sqlite_%' AND name NOT LIKE 'fts_%'")]
        return {n: _columns(mem, n) for n in names}
    finally:
        mem.close()


def db_path(db):
    """The file a connection's main database lives in ("" for an in-memory one)."""
    for _seq, name, path in db.execute("PRAGMA database_list"):
        if name == "main":
            return path or ""
    return ""


def version(db):
    """The schema version as an integer: 0 for a database with no tables yet (a new index), None for one that
    has tables but no version this code can read."""
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='meta'").fetchone():
        return None if db.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchone() else 0
    v = meta_get(db, "schema_version")
    try:
        return int(v)
    except (TypeError, ValueError):
        return None

# ------------------------------------------------------------------ the index's zone


def offset_text(td):
    """+HH:MM for a UTC offset."""
    secs = int(td.total_seconds())
    sign = "-" if secs < 0 else "+"
    secs = abs(secs)
    return "%s%02d:%02d" % (sign, secs // 3600, secs % 3600 // 60)


def created_at(value):
    """The aware datetime of a meta `created` value. SchemaError no_offset when it carries no UTC offset."""
    s = (value or "").strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    try:
        d = datetime.fromisoformat(s)
    except ValueError:
        d = None
    if d is None or d.tzinfo is None or d.utcoffset() is None:
        raise SchemaError("no_offset", "the index's created time %r carries no UTC offset, so the zone its rows "
                                       "were written in can't be told" % (value,))
    return d


def zone_info(name):
    """A tzinfo for an IANA zone name. SchemaError bad_zone for a name this Mac doesn't know."""
    try:
        import zoneinfo
        return zoneinfo.ZoneInfo(name)
    except Exception:                                            # noqa: BLE001 (ValueError, KeyError, OSError …)
        raise SchemaError("bad_zone", "%r is not a time zone this Mac knows (an IANA name)" % (name,)) from None


def zone_problem(created, zone, now=None):
    """None when `zone` gives the UTC offset `created` carries, both at that time and now; else why not.
    Offsets are compared, not names: a fixed-offset name (Etc/GMT-N) and a place name with that offset both
    pass. Version 1 code wrote every row with one fixed offset, so a zone whose offset differs at either
    moment would put new rows in another offset than the old ones."""
    c = created_at(created)
    tz = zone_info(zone)
    want = c.utcoffset()
    now = now or datetime.now(timezone.utc)
    for when, at in (("when the index was created", c), ("now", now)):
        got = at.astimezone(tz).utcoffset()
        if got != want:
            return ("%s is UTC%s %s, but the index's rows carry UTC%s; name a zone with that offset as the "
                    "profile's timezone" % (zone, offset_text(got), when, offset_text(want)))
    return None


def zone_name(tz, at):
    """The IANA name for the zone common writes rows in: its key for a named zone, Etc/GMT-N or UTC for a
    whole-hour fixed offset (the Etc names count the other way), None when there is no such name (or no zone)."""
    if tz is None:
        return None
    key = getattr(tz, "key", None)
    if key:
        return key
    off = tz.utcoffset(at)
    if off is None:
        return None
    secs = int(off.total_seconds())
    if secs == 0:
        return "UTC"
    if secs % 3600 == 0 and -12 <= secs // 3600 <= 14:
        return "Etc/GMT%+d" % (-(secs // 3600))
    return None

# ------------------------------------------------------------------ opening for writing


def _lit(s):
    return "'%s'" % str(s).replace("'", "''")


def _create(db):
    """A new index at the current version. Its zone is the one common writes rows in, so `created` and
    `timezone` agree. Every new index records its timezone: with no zone set yet, or one with no IANA name
    (a fixed offset that isn't a whole hour), none is made (SchemaError no_zone) and nothing is written."""
    tz = _C.ZONE
    zone = zone_name(tz, datetime.now(timezone.utc))
    if not zone:
        raise SchemaError("no_zone", "the zone this code writes rows in (%r) has no IANA name to record as the "
                                     "index's timezone, so no index was made" % (tz,))
    now = now_iso()
    rows = [("schema_version", SCHEMA_VERSION), ("index_gen", "0"), ("created", now), ("timezone", zone)]
    db.commit()
    db.executescript("BEGIN IMMEDIATE;" + SCHEMA + "".join(
        "\nINSERT OR IGNORE INTO meta(key, value) VALUES (%s, %s);" % (_lit(k), _lit(v)) for k, v in rows)
        + "\nCOMMIT;")


def _migrate(db):
    """A writer's check on open (the name common re-exports): a database with no tables gets the current
    schema, a current one passes, and any other is refused with SchemaError before anything is written. An
    older index is moved forward only by `hayfind migrate`, never on open."""
    v = version(db)
    if v == VERSION:
        return
    if v == 0:
        _create(db)
        return
    where = db_path(db) or "index.db"
    if v is None:
        raise SchemaError("unknown", "%s has no schema version this code can read: it isn't an index this code "
                                     "made" % where)
    if v < VERSION:
        raise SchemaError("needs_migrate", "%s is schema version %d, and this code writes version %d: run "
                                           "`hayfind migrate` (it backs the index up first)" % (where, v, VERSION))
    raise SchemaError("newer", "index.db schema %s is newer than this code (%s): run deploy" % (v, SCHEMA_VERSION))


# Tables version 2 has gained since: made on open by a writer when they are missing, so the version stays and 0.1.6 can
# still open the index. A reader of an index no writer has opened yet takes a missing one as empty (extra_rows).
# link_targets: where the link a file's document was read through leads, as the disk stores the path. name_skips: how
# many folders each name rule stopped in the last whole collect (`name` as the rule has it, never a folder's own).
# folder_states: each folder the profile asks for as that collect found it (readers/files.py rows_found).
# synced: where in iCloud Drive each of those folders lies, null for one that isn't there (hayfind.syncs).
# to_clean: what a removal still has to take out of files other than the index (hayfind.removal), `what` it is and its
# name there. A row goes once that is done.
# mentions: the files a document's text names, as it writes them; `whole` 1 for a link's target, 0 for the end of
# running text (hayfind.mentions). mention_marks: from which text of the document they were taken.
# scan_again: the documents whose stored text is still to go through today's secret scan (collect._marks_again and
# _other_scanner), `tried` when that failed last (seconds since 1970),
# `reader` 1 when it was the reader's own try. A row goes once that is done.
# places: where in its file a piece is (hayfind.places). By the piece's id, never by its text's hash: two files may hold
# the same text on other pages. An older version deletes and adds pieces without a word about it: the row goes with its
# piece (every version opens the index with foreign keys on), and no id is given twice (chunks counts on, AUTOINCREMENT).
# members: the documents that are files in an archive (hayfind.members), each with the archive's id, its name inside, and
# what it took of the archive's limits: rows with a piece of their own, and characters.
EXTRA = {
    "link_targets": """CREATE TABLE IF NOT EXISTS link_targets(
  doc_id TEXT PRIMARY KEY REFERENCES documents(doc_id) ON DELETE CASCADE,
  target TEXT NOT NULL)""",
    "name_skips": """CREATE TABLE IF NOT EXISTS name_skips(
  rule TEXT NOT NULL,
  name TEXT NOT NULL,
  n    INTEGER NOT NULL,
  PRIMARY KEY(rule, name))""",
    "folder_states": """CREATE TABLE IF NOT EXISTS folder_states(
  path   TEXT PRIMARY KEY,
  state  TEXT NOT NULL,
  reason TEXT,
  seen   TEXT NOT NULL)""",
    "synced": """CREATE TABLE IF NOT EXISTS synced(
  path  TEXT PRIMARY KEY,
  place TEXT)""",
    "to_clean": """CREATE TABLE IF NOT EXISTS to_clean(
  what  TEXT NOT NULL,
  value TEXT NOT NULL,
  PRIMARY KEY(what, value))""",
    "mentions": """CREATE TABLE IF NOT EXISTS mentions(
  doc_id TEXT NOT NULL REFERENCES documents(doc_id) ON DELETE CASCADE,
  name   TEXT NOT NULL,
  whole  INTEGER NOT NULL,
  PRIMARY KEY(doc_id, name, whole))""",
    "mention_marks": """CREATE TABLE IF NOT EXISTS mention_marks(
  doc_id TEXT PRIMARY KEY REFERENCES documents(doc_id) ON DELETE CASCADE,
  mark   TEXT NOT NULL)""",
    "scan_again": """CREATE TABLE IF NOT EXISTS scan_again(
  doc_id TEXT PRIMARY KEY REFERENCES documents(doc_id) ON DELETE CASCADE,
  tried  REAL,
  reader INTEGER NOT NULL DEFAULT 0)""",
    "places": """CREATE TABLE IF NOT EXISTS places(
  chunk_id INTEGER PRIMARY KEY REFERENCES chunks(chunk_id) ON DELETE CASCADE,
  kind     TEXT NOT NULL,
  first    INTEGER,
  last     INTEGER,
  name     TEXT,
  hidden   INTEGER NOT NULL DEFAULT 0)""",
    "members": """CREATE TABLE IF NOT EXISTS members(
  doc_id  TEXT PRIMARY KEY REFERENCES documents(doc_id) ON DELETE CASCADE,
  archive TEXT NOT NULL,
  name    TEXT NOT NULL,
  rows    INTEGER NOT NULL,
  chars   INTEGER NOT NULL,
  cut     INTEGER NOT NULL)""",
    "names": """CREATE TABLE IF NOT EXISTS names(
  name_id  INTEGER PRIMARY KEY,
  key      TEXT NOT NULL UNIQUE,
  folder   TEXT NOT NULL,
  name     TEXT NOT NULL,
  kind     TEXT NOT NULL,
  type     TEXT,
  size     INTEGER,
  date     TEXT,
  evicted  INTEGER NOT NULL,
  withheld INTEGER NOT NULL)""",
    "names_fts": """CREATE VIRTUAL TABLE IF NOT EXISTS names_fts USING fts5(name, folder, type,
  tokenize='unicode61 remove_diacritics 2')""",
}


def _extra(db):
    have = {n for (n,) in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    for name, sql in EXTRA.items():
        if name not in have:
            db.execute(sql)


def extra_rows(db, name):
    """Every row of one EXTRA table, in its key's order; [] when the table isn't there yet."""
    if name not in EXTRA:
        raise KeyError(name)
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone():
        return []
    return db.execute("SELECT * FROM %s ORDER BY 1, 2" % name).fetchall()


def on_open(db, readonly):
    """Called by common.open_index on every connection it opens: a writer creates a new index, gives it the EXTRA
    tables it misses, and is refused an older or a newer one (SchemaError). A reader is never refused here."""
    if not readonly:
        _migrate(db)
        _extra(db)

# ------------------------------------------------------------------ version 1 to 2


_V1_SOURCES = re.compile(r"\bsource\s+TEXT NOT NULL CHECK\(source IN \(([^)]*)\)\)")


def seed_names():
    """The sources a version 1 index can hold documents from: its CHECK's list, read from SCHEMA_V1 in that
    list's order (a plug-in reader's own source among them, when the code before version 2 had it built in)."""
    m = _V1_SOURCES.search(SCHEMA_V1)
    if m is None:
        raise RuntimeError("SCHEMA_V1 has no CHECK on documents.source")
    return tuple(x.strip().strip("'") for x in m.group(1).split(","))


def plan(db, zone, now=None):
    """What migrate_v1 would do, read only. {"from", "to", "changed"} and, for a version 1 index, "documents",
    "created", "offset" and "zone". SchemaError when it would refuse."""
    v = version(db)
    if v == VERSION:
        return {"from": v, "to": VERSION, "changed": False}
    where = db_path(db) or "index.db"
    if v is None or v == 0:
        raise SchemaError("unknown", "%s has no schema version this code can read" % where)
    if v > VERSION:
        raise SchemaError("newer", "%s is schema version %d, newer than this code (%d)" % (where, v, VERSION))
    if v != 1:
        raise SchemaError("not_v1", "%s is schema version %d; only version 1 can be migrated" % (where, v))
    want = _shape(SCHEMA_V1)
    have = {t: _columns(db, t) for t in want}
    missing = sorted(t for t in want if not have[t])
    if missing:
        raise SchemaError("not_v1", "%s says version 1 but lacks its tables %s" % (where, ", ".join(missing)))
    odd = sorted(t for t in want if have[t] != want[t])
    if odd:
        raise SchemaError("not_v1", "%s says version 1 but its tables %s have other columns"
                          % (where, ", ".join(odd)))
    if db.execute("SELECT 1 FROM sqlite_master WHERE name=?", (NEW_DOCUMENTS,)).fetchone():
        raise SchemaError("not_v1", "%s already holds a table named %s" % (where, NEW_DOCUMENTS))
    created = meta_get(db, "created")
    why = zone_problem(created, zone, now)
    if why:
        raise SchemaError("zone_mismatch", why)
    return {"from": 1, "to": VERSION, "changed": True, "created": created, "zone": zone,
            "offset": offset_text(created_at(created).utcoffset()),
            "documents": db.execute("SELECT count(*) FROM documents").fetchone()[0]}


def migrate_v1(db, zone, data_version=None, now=None):
    """Move a version 1 index to version 2 in one transaction, on a connection with no transaction open. The
    caller backs the index up first (cmd_migrate) and may pass the PRAGMA data_version it read before the
    backup: a writer that committed since then fails the run (changed). In order:
      foreign keys off before BEGIN (otherwise dropping the old table would delete every chunk and tag);
      a new documents table built as NEW_DOCUMENTS from SCHEMA, filled with explicit rowids, the old one
      dropped and the new one renamed (never the old one renamed first: wherever PRAGMA legacy_alter_table
      is off, as in the venv's SQLite, that repoints the foreign keys of chunks and doc_tags at the old
      table; the system Python's SQLite has it on and doesn't, so the order is what makes both safe);
      the documents indexes created from SCHEMA, and the planner statistics an ANALYZE left for documents
      (sqlite_stat1, and stat3/stat4 where they exist) put back with their rowids, since DROP TABLE deletes
      them; then the version 2 tables, created from SCHEMA;
      foreign_key_check (no rows) and integrity_check (ok);
      `sources` seeded with seed_names(), each first seen at its earliest document's first_seen, else at the
      index's created time; meta timezone set to `zone` once its offsets match created's (zone_problem);
      schema_version set to 2 with an UPDATE of the version 1 row.
    Any failure rolls back, leaving version 1 as it was. Returns plan()'s dict plus "sources"; a version 2
    index is left alone ({"changed": False}). Document ids, chunks and fts are not touched, and nothing
    outside this database is opened."""
    if db.in_transaction:
        raise SchemaError("busy", "the connection has a transaction open")
    saved_level = db.isolation_level
    fk = db.execute("PRAGMA foreign_keys").fetchone()[0]
    db.isolation_level = None
    try:
        db.execute("PRAGMA foreign_keys=OFF")
        if db.execute("PRAGMA foreign_keys").fetchone()[0] != 0:
            raise SchemaError("busy", "foreign keys won't turn off on this connection")
        db.execute("BEGIN IMMEDIATE")
        try:
            if data_version is not None and db.execute("PRAGMA data_version").fetchone()[0] != data_version:
                raise SchemaError("changed", "another writer changed the index after it was backed up: run "
                                             "the migration again")
            info = plan(db, zone, now)
            if not info["changed"]:
                db.execute("ROLLBACK")
                return info
            out = _v1_to_v2(db, zone, info)
            db.execute("COMMIT")
            return out
        except BaseException:
            if db.in_transaction:
                db.execute("ROLLBACK")
            raise
    finally:
        db.execute("PRAGMA foreign_keys=%s" % ("ON" if fk else "OFF"))
        db.isolation_level = saved_level


def _v1_to_v2(db, zone, info):
    """migrate_v1's changes, inside its transaction."""
    new = objects(SCHEMA)
    kind, _table, ddl = new["documents"]
    head = "CREATE TABLE IF NOT EXISTS documents("
    if kind != "table" or not ddl.startswith(head):
        raise SchemaError("failed", "SCHEMA's documents table doesn't start as expected")
    cols = [c[1] for c in _columns(db, "documents")]
    names = ", ".join(cols)
    db.execute("CREATE TABLE %s(%s" % (NEW_DOCUMENTS, ddl[len(head):]))
    copied = db.execute("INSERT INTO %s(rowid, %s) SELECT rowid, %s FROM documents ORDER BY rowid"
                        % (NEW_DOCUMENTS, names, names)).rowcount
    if copied != info["documents"]:
        raise SchemaError("failed", "copied %d documents of %d" % (copied, info["documents"]))
    stats = _stats_of(db, "documents")
    db.execute("DROP TABLE documents")
    db.execute("ALTER TABLE %s RENAME TO documents" % NEW_DOCUMENTS)
    for name in sorted(n for n, (k, t, _s) in new.items() if k == "index" and t == "documents"):
        db.execute(new[name][2])
    _restore_stats(db, "documents", stats)
    for s in statements(SCHEMA):
        db.execute(s)                                    # the version 2 tables; the rest already exist
    bad = db.execute("PRAGMA foreign_key_check").fetchall()
    if bad:
        raise SchemaError("failed", "foreign_key_check found %d rows pointing nowhere (first in %s)"
                          % (len(bad), bad[0][0]))
    ic = [r[0] for r in db.execute("PRAGMA integrity_check")]
    if ic != ["ok"]:
        raise SchemaError("failed", "integrity_check: %s" % "; ".join(str(x) for x in ic[:3]))
    first = dict(db.execute("SELECT source, MIN(first_seen) FROM documents GROUP BY source").fetchall())
    seeded = 0
    for name in seed_names():
        seeded += db.execute("INSERT OR IGNORE INTO sources(name, first_seen, spec_hash) VALUES (?, ?, NULL)",
                             (name, first.get(name) or info["created"])).rowcount
    meta_set(db, "timezone", zone)                       # plan() compared its offsets in this transaction
    n = db.execute("UPDATE meta SET value=? WHERE key='schema_version' AND value='1'", (SCHEMA_VERSION,)).rowcount
    if n != 1:
        raise SchemaError("failed", "the schema_version row didn't move from 1 to %s" % SCHEMA_VERSION)
    return dict(info, sources=seeded)


STAT_TABLES = ("sqlite_stat1", "sqlite_stat3", "sqlite_stat4")


def _stats_of(db, table):
    """{stat table: (its columns, its rows for `table`, each with its rowid first)} for the planner statistics
    tables an ANALYZE made in this database (none on an index never analyzed)."""
    out = {}
    for (name,) in db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name IN (%s) ORDER BY name"
                              % ", ".join(_lit(t) for t in STAT_TABLES)).fetchall():
        cols = [c[1] for c in _columns(db, name)]
        rows = db.execute("SELECT rowid, %s FROM %s WHERE tbl=? ORDER BY rowid" % (", ".join(cols), name),
                          (table,)).fetchall()
        out[name] = (cols, rows)
    return out


def _restore_stats(db, table, saved):
    """Puts back what _stats_of read, with the same rowids, after `table` was dropped and made again. Both
    SQLite builds here delete a dropped table's rows; one that left them behind would see them replaced, not
    doubled."""
    for name, (cols, rows) in sorted(saved.items()):
        if not rows:
            continue
        db.execute("DELETE FROM %s WHERE tbl=?" % name, (table,))
        for row in rows:
            db.execute("INSERT INTO %s(rowid, %s) VALUES (%s)" % (name, ", ".join(cols), ", ".join("?" * len(row))),
                       row)

# ------------------------------------------------------------------ meta


def meta_get(db, key, default=None):
    r = db.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
    return r[0] if r else default


def meta_set(db, key, value):
    """Inside the caller's transaction."""
    db.execute("INSERT INTO meta(key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
               (key, str(value)))


def bump(db, key):
    """+1 on an integer meta value (index_gen …), inside the caller's transaction; returns the new value."""
    cur = meta_get(db, key, "0")
    try:
        n = int(cur) + 1
    except ValueError:
        n = 1
    meta_set(db, key, n)
    return n

# Names this module reads from common.py. Here, not at the top: common re-exports this module's names at its
# end, so both import orders work. common.ZONE is read at call time (a later change may set it).
from hayfind.common import now_iso  # noqa: E402
from hayfind import common as _C  # noqa: E402
