-- hayfind index.db, schema version 2 (frozen DDL).
--
-- Version 2 differs from version 1 in four ways:
--   * documents.source has no CHECK: the reader registry is the check (docs/contracts.md 2.1);
--   * sources records every reader that has ever written, so documents from a reader that is no longer
--     installed stay searchable and `status` can name them;
--   * doc_producer records which producer (tool and version) made a document's text, so a producer
--     change re-queues exactly its documents;
--   * forgotten records documents the owner removed with `forget`; collect skips their paths from then on.
--
-- meta rows: schema_version ('2'), index_gen, created (ISO 8601 with the index's offset) and timezone (the
-- index's IANA zone; docs/contracts.md 4.6). `migrate` turns a version 1 index into this one: it copies
-- documents into a new table with explicit rowids, drops the old one and renames the new one, so the
-- foreign keys of chunks and doc_tags keep pointing at `documents`.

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

-- New in version 2.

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
