"""_migrate_checks.py: the checks test_s_migrate (system Python) and test_v_migrate (the venv) both run on
schema version 2 and `migrate`, each on its own interpreter's SQLite.

Every index here is invented: build_v1() makes a fake version 1 index from schema.SCHEMA_V1, with rowid gaps in
documents, chunks deleted after their insert (so sqlite_sequence is ahead of the largest chunk id), fts rows,
tags, links, pages, session files, runs and meta keys. Accepted when, after a migration, every table holds the
same rows (rowids and sqlite_sequence included) and meta only gains timezone and its new version; the foreign
key cascades still fire; a second run changes nothing; a run that fails at any step, or is refused, leaves
version 1 as it was; and open_index refuses to write a version 1 index with a message naming `hayfind migrate`.

stdlib only; runs on /usr/bin/python3 3.9 and the venv.
"""
from __future__ import annotations

import contextlib
import fcntl
import hashlib
import io
import json
import os
import re
import shutil
import signal
import sqlite3
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

from _harness import DOCS, HERE, SWEEP_DIR, require_temp_home, ZONE_ATTR, zone  # noqa: E402
if SWEEP_DIR.is_dir() and str(SWEEP_DIR) not in sys.path:
    sys.path.insert(1, str(SWEEP_DIR))

if not os.environ.get("HAYFIND_HOME"):
    _T = os.path.realpath(tempfile.mkdtemp(prefix="hf-mg-", dir="/tmp"))
    for _var, _sub in (("HAYFIND_HOME", "home"), ("HAYFIND_PROJECTS", "projects"), ("HAYFIND_REM_DIR", "rem"),
                       ("HAYFIND_GPU_DIR", "gpu")):         # migrating reads no file outside the state folder
        os.makedirs(os.path.join(_T, _sub), mode=0o700)
        os.environ[_var] = os.path.join(_T, _sub)
    os.environ["HAYFIND_NOTES_DB"] = os.path.join(_T, "notes", "NoteStore.sqlite")
os.environ.setdefault("HAYFIND_FAKE_MODELS", "1")
os.environ.setdefault("HAYFIND_DRY_MAIL", "1")
os.environ["HAYFIND_NO_AUTODEPLOY"] = "1"
os.environ["HAYFIND_NO_LAUNCHD"] = "1"
require_temp_home("_migrate_checks")

from hayfind import cli                # noqa: E402
from hayfind import cmd_migrate        # noqa: E402
from hayfind import common as C        # noqa: E402
from hayfind import schema             # noqa: E402

OFF = "+03:00"                          # the invented indexes' offset (any zone works; this one has no DST)
ZONE = "Etc/GMT-3"                      # a fixed zone with that offset (the Etc names count the other way)
PLACE = "Africa/Nairobi"                # a place with that offset all year
CREATED = "2026-03-01T09:00:00" + OFF
GOLDEN = HERE / "golden" / "source_tables.json"
SCHEMA_V2_SQL = DOCS / "schema-v2.sql"


def ts(day, hour=10):
    return "2026-03-%02dT%02d:00:00%s" % (day, hour, OFF)


def build_v1(path, created=CREATED, documents=True, extra_column=False, analyze=False):
    """A fake version 1 index at `path`, in WAL mode like open_index makes it, ANALYZEd when `analyze` (the
    engine never runs ANALYZE, but someone may by hand). Returns the path."""
    db = sqlite3.connect(str(path))
    try:
        db.execute("PRAGMA journal_mode=WAL")
        db.executescript("BEGIN;" + schema.SCHEMA_V1 + "COMMIT;")
        if extra_column:
            db.execute("ALTER TABLE documents ADD COLUMN surprise TEXT")
        db.execute("PRAGMA foreign_keys=ON")
        meta = [("schema_version", "1"), ("index_gen", "7"), ("created", created), ("last_collect_ok", ts(9)),
                ("reader_state:alpha", "k1")]
        db.executemany("INSERT INTO meta(key, value) VALUES (?, ?)", meta)
        if documents:
            _fill(db)
        db.commit()
        if analyze:
            db.execute("ANALYZE")
            db.commit()
    finally:
        db.close()
    return path


def _fill(db):
    rows = [("file:notes/a.md", "file", "notes/a.md", 2), ("file:notes/b.md", "file", "notes/b.md", 3),
            ("convo:s-one", "convo", "", 4), ("convo:s-two", "convo", "", 5), ("page:https://example.org/x", "page", "", 6),
            ("note:n1", "note", "", 7), ("purchase:shop:1", "purchase", "", 8), ("file:notes/gone.md", "file", "x", 9),
            ("reminder:r1", "reminder", "", 10)]
    for i, (doc_id, source, path, day) in enumerate(rows):
        db.execute("INSERT INTO documents(doc_id, source, title, date, born, date_last, path, content_hash,"
                   " source_key, state, first_seen, last_seen, n_chunks, extra) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                   (doc_id, source, "Invented title %d" % i, "2026-03-%02d" % day, ts(day), "2026-03-%02d" % day,
                    path, "h%d" % i, "k%d" % i, "evicted" if i == 3 else "live", ts(day, 11), ts(day, 12), 2,
                    json.dumps({"n": i})))
        for seq in range(3):
            text = "Header %d\nalpha beta gamma %d %d" % (i, i, seq)
            cur = db.execute("INSERT INTO chunks(doc_id, seq, date, ts, text, text_hash, redactions)"
                             " VALUES (?,?,?,?,?,?,?)", (doc_id, seq, "2026-03-%02d" % day, ts(day), text,
                                                         hashlib.sha256(text.encode()).hexdigest(), seq % 2))
            db.execute("INSERT INTO fts(rowid, body) VALUES (?, ?)", (cur.lastrowid, text))
        db.execute("INSERT INTO doc_tags(doc_id, kind, value) VALUES (?, 'ws', ?)", (doc_id, "Shelf %d" % (i % 2)))
        if source == "convo":
            db.execute("INSERT INTO doc_tags(doc_id, kind, value) VALUES (?, 'session', ?)", (doc_id, doc_id[6:]))
    db.execute("DELETE FROM chunks WHERE doc_id='file:notes/b.md' AND seq=2")       # a gap inside the chunk ids
    db.execute("DELETE FROM documents WHERE doc_id='file:notes/gone.md'")           # a rowid gap, cascades
    db.execute("DELETE FROM documents WHERE doc_id='reminder:r1'")                  # the last rowid: seq ahead
    db.execute("UPDATE documents SET n_chunks=2 WHERE doc_id='file:notes/b.md'")
    db.execute("INSERT INTO links VALUES ('https://example.org/x', 's-one', 'pasted', ?)", (ts(4),))
    db.execute("INSERT INTO pages(url_norm, url, status, fetched_at, attempts) VALUES (?, ?, 'ok', ?, 1)",
               ("https://example.org/x", "https://example.org/x", ts(6)))
    db.execute("INSERT INTO session_files VALUES ('s-one', 'notes/a.md', 'read', ?, 2)", (ts(4),))
    db.execute("INSERT INTO runs VALUES ('r1', 'collect', ?, ?, 1, '{}')", (ts(9), ts(9, 11)))


def dump(path):
    """{table: (rows, sha256)} for every table, sqlite_master's own sqlite_sequence and fts's shadow tables
    included, each row with its rowid where the table has one."""
    db = sqlite3.connect(str(path))
    try:
        out = {}
        for (name,) in db.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name").fetchall():
            try:
                rows = db.execute('SELECT rowid, * FROM "%s"' % name).fetchall()
            except sqlite3.OperationalError:                   # WITHOUT ROWID (fts5's _idx)
                rows = db.execute('SELECT * FROM "%s"' % name).fetchall()
            text = sorted(repr(r) for r in rows)
            out[name] = (len(text), hashlib.sha256("\n".join(text).encode("utf-8")).hexdigest())
        return out
    finally:
        db.close()


def meta(path):
    db = sqlite3.connect(str(path))
    try:
        return dict(db.execute("SELECT key, value FROM meta").fetchall())
    finally:
        db.close()


def shape(path_or_db):
    """{(type, name): normalised sql} plus per-table columns, indexes and foreign keys."""
    db = sqlite3.connect(str(path_or_db)) if not isinstance(path_or_db, sqlite3.Connection) else path_or_db
    try:
        objs = {}
        for typ, name, sql in db.execute("SELECT type, name, sql FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'"):
            objs[(typ, name)] = re.sub(r'^CREATE TABLE "(\w+)"', r"CREATE TABLE \1", sql or "")
        cols = {}
        for (typ, name), _sql in objs.items():
            if typ == "table":
                cols[name] = (db.execute("PRAGMA table_info(%s)" % name).fetchall(),
                              sorted(r[1:] for r in db.execute("PRAGMA index_list(%s)" % name).fetchall()),
                              db.execute("PRAGMA foreign_key_list(%s)" % name).fetchall())
        return objs, cols
    finally:
        if not isinstance(path_or_db, sqlite3.Connection):
            db.close()


class Failing(sqlite3.Connection):
    """A connection that raises when a statement matches `fail_on` (set on the instance)."""
    fail_on = None

    def execute(self, sql, *args):
        if self.fail_on and re.match(self.fail_on, sql.strip()):
            raise sqlite3.OperationalError("injected failure at %s" % self.fail_on)
        return sqlite3.Connection.execute(self, sql, *args)


@contextlib.contextmanager
def state_home():
    """A fresh state folder with common's paths pointed into it, and a profile naming ZONE."""
    d = Path(os.path.realpath(tempfile.mkdtemp(prefix="hf-mg-", dir="/tmp")))
    home = d / "state"
    home.mkdir(mode=0o700)
    run = home / "run"
    patches = [mock.patch.object(C, "HOME", home)]
    for name, value in (("index_db", home / "index.db"), ("log_db", home / "log.db"), ("vec_dir", home / "vec"),
                        ("logs", home / "logs"), ("run", run), ("job_lock", run / "job.lock"),
                        ("collect_lock", run / "collect.lock")):
        patches.append(mock.patch.object(C.P, name, value))
    profile = d / "profile.json"
    profile.write_text(json.dumps({"contract": "profile", "contract_version": 1, "timezone": ZONE}))
    patches.append(mock.patch.dict(os.environ, {"HAYFIND_PROFILE": str(profile)}))
    for p in patches:
        p.start()
    try:
        yield home
    finally:
        for p in reversed(patches):
            p.stop()
        shutil.rmtree(str(d), ignore_errors=True)


def run_cli(*args):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        rc = cli.main(["migrate"] + list(args))
    return rc, out.getvalue(), err.getvalue()


def backups(home):
    return sorted(p.name for p in home.iterdir() if p.name.startswith(cmd_migrate.BACKUP_PREFIX))


class MigrateChecks(object):
    """The checks, on whatever Python runs them."""

    def setUp(self):
        self.tmp = Path(os.path.realpath(tempfile.mkdtemp(prefix="hf-mg-", dir="/tmp")))
        self.addCleanup(shutil.rmtree, str(self.tmp), True)

    def fresh_v1(self, name="index.db", **kw):
        return build_v1(self.tmp / name, **kw)

    def migrate(self, path, zone=ZONE, factory=None, now=None):
        db = sqlite3.connect(str(path), factory=factory) if factory else sqlite3.connect(str(path))
        try:
            db.execute("PRAGMA foreign_keys=ON")
            out = schema.migrate_v1(db, zone, now=now)
            self.assertEqual(db.execute("PRAGMA foreign_keys").fetchone()[0], 1, "foreign keys turned back on")
            self.assertFalse(db.in_transaction)
            return out
        finally:
            db.close()

    def assert_v1_untouched(self, path, before):
        self.assertEqual(dump(path), before)
        self.assertEqual(meta(path)["schema_version"], "1")
        self.assertNotIn("timezone", meta(path))
        db = sqlite3.connect(str(path))
        try:
            self.assertRegex(db.execute("SELECT sql FROM sqlite_master WHERE name='documents'").fetchone()[0],
                             r"CHECK\(source IN")
            self.assertIsNone(db.execute("SELECT 1 FROM sqlite_master WHERE name=?",
                                         (schema.NEW_DOCUMENTS,)).fetchone())
            self.assertEqual(db.execute("PRAGMA integrity_check").fetchone()[0], "ok")
        finally:
            db.close()

    # ---------------------------------------------------------------- the schema itself

    def test_schema_is_the_frozen_ddl(self):
        if not SCHEMA_V2_SQL.is_file():
            self.skipTest("docs/ is not deployed: the frozen DDL is checked in a work tree")
        a, b = sqlite3.connect(":memory:"), sqlite3.connect(":memory:")
        try:
            a.executescript(schema.SCHEMA)
            b.executescript(SCHEMA_V2_SQL.read_text(encoding="utf-8"))
            self.assertEqual(shape(a), shape(b))
        finally:
            a.close()
            b.close()
        self.assertEqual(len(schema.statements(schema.SCHEMA)),
                         len(schema.statements(SCHEMA_V2_SQL.read_text(encoding="utf-8"))))

    def test_seed_names_are_the_six_the_version_1_check_allowed(self):
        with open(str(GOLDEN), encoding="utf-8") as f:
            golden = json.load(f)["tables"]["SOURCES"]["value"]["__tuple__"]
        check = re.search(r"CHECK\(source IN \(([^)]*)\)\)", schema.SCHEMA_V1).group(1)
        self.assertEqual(list(schema.seed_names()), golden)
        self.assertEqual(sorted(schema.seed_names()), sorted(x.strip().strip("'") for x in check.split(",")))
        self.assertEqual(len(set(schema.seed_names())), 6)

    def test_a_new_index_is_version_2_with_its_zone(self):
        with state_home():
            db = C.open_index()
            try:
                m = dict(db.execute("SELECT key, value FROM meta").fetchall())
                self.assertEqual(m["schema_version"], schema.SCHEMA_VERSION)
                self.assertEqual(schema.version(db), 2)
                self.assertIsNone(schema.zone_problem(m["created"], m["timezone"]))
                self.assertEqual(m["timezone"], schema.zone_name(zone(), datetime.now(timezone.utc)))
                db.execute("INSERT INTO documents(doc_id, source, born, content_hash, source_key, first_seen,"
                           " last_seen) VALUES ('x:1', 'brand_new_reader', 'b', 'h', 'k', 'f', 'l')")
                db.commit()                        # no source CHECK: the registry is the check
                self.assertEqual(db.execute("SELECT count(*) FROM sources").fetchone()[0], 0)
            finally:
                db.close()
            again = C.open_index()                  # a second writer finds it current
            again.close()

    def test_zone_names(self):
        at = datetime(2026, 3, 1, tzinfo=timezone.utc)
        self.assertEqual(schema.zone_name(timezone.utc, at), "UTC")
        self.assertEqual(schema.zone_name(datetime.fromisoformat(CREATED).tzinfo, at), ZONE)
        self.assertEqual(schema.zone_name(schema.zone_info(PLACE), at), PLACE)
        self.assertIsNone(schema.zone_name(datetime.fromisoformat("2026-03-01T09:00:00+05:30").tzinfo, at))
        self.assertIsNone(schema.zone_name(None, at))

    def test_no_new_index_without_a_zone_to_record(self):
        half = datetime.fromisoformat("2026-03-01T09:00:00+05:30").tzinfo
        for tz in (None, half):                     # not set yet, or a fixed offset no IANA name has
            with self.subTest(tz=tz), state_home() as home, mock.patch.object(C, ZONE_ATTR, tz):
                with self.assertRaises(schema.SchemaError) as cm:
                    C.open_index()
                self.assertEqual(cm.exception.code, "no_zone")
                db = sqlite3.connect(str(home / "index.db"))
                try:
                    self.assertEqual(schema.version(db), 0)           # nothing written: a later open creates it
                finally:
                    db.close()
                with mock.patch.object(C, ZONE_ATTR, timezone.utc):
                    C.open_index().close()
                self.assertEqual(meta(home / "index.db")["timezone"], "UTC")

    # ---------------------------------------------------------------- open_index and version 1

    def test_open_index_refuses_to_write_version_1(self):
        with state_home() as home:
            build_v1(home / "index.db")
            before = dump(home / "index.db")
            with self.assertRaises(schema.SchemaError) as cm:
                C.open_index()
            self.assertEqual(cm.exception.code, "needs_migrate")
            self.assertIn("hayfind migrate", str(cm.exception))
            self.assertIsInstance(cm.exception, RuntimeError)
            ro = C.open_index(readonly=True)             # reading an old index stays allowed
            try:
                self.assertEqual(schema.meta_get(ro, "schema_version"), "1")
            finally:
                ro.close()
            self.assert_v1_untouched(home / "index.db", before)

    def test_open_index_refuses_newer_and_unknown(self):
        with state_home() as home:
            db = C.open_index()
            db.execute("UPDATE meta SET value='3' WHERE key='schema_version'")
            db.commit()
            db.close()
            with self.assertRaises(schema.SchemaError) as cm:
                C.open_index()
            self.assertEqual(cm.exception.code, "newer")
            os.unlink(str(home / "index.db"))
            for side in ("-wal", "-shm"):
                if os.path.exists(str(home / "index.db") + side):
                    os.unlink(str(home / "index.db") + side)
            other = sqlite3.connect(str(home / "index.db"))
            other.execute("CREATE TABLE something(x)")
            other.commit()
            other.close()
            with self.assertRaises(schema.SchemaError) as cm:
                C.open_index()
            self.assertEqual(cm.exception.code, "unknown")

    # ---------------------------------------------------------------- the migration

    def test_migration_keeps_every_row(self):
        path = self.fresh_v1()
        before = dump(path)
        meta_before = meta(path)
        self.assertGreater(before["sqlite_sequence"][0], 0)
        out = self.migrate(path)
        self.assertTrue(out["changed"])
        self.assertEqual((out["from"], out["to"], out["documents"], out["sources"]), (1, 2, 7, 6))
        after = dump(path)
        for table, value in before.items():
            if table != "meta":
                self.assertEqual(after[table], value, table)
        self.assertEqual(set(after) - set(before), {"sources", "doc_producer", "forgotten"})
        self.assertEqual(after["doc_producer"][0], 0)
        self.assertEqual(after["forgotten"][0], 0)
        want_meta = dict(meta_before, schema_version="2", timezone=ZONE)
        self.assertEqual(meta(path), want_meta)
        db = sqlite3.connect(str(path))
        try:
            got = dict((n, (f, h)) for n, f, h in db.execute("SELECT name, first_seen, spec_hash FROM sources"))
            first = dict(db.execute("SELECT source, MIN(first_seen) FROM documents GROUP BY source").fetchall())
            self.assertEqual(sorted(got), sorted(schema.seed_names()))
            for name, (f, h) in got.items():
                self.assertEqual(f, first.get(name, CREATED), name)       # reminder has no documents left
                self.assertIsNone(h)
            rows = db.execute("SELECT rowid, doc_id FROM documents ORDER BY rowid").fetchall()
            self.assertEqual([r[0] for r in rows], [1, 2, 3, 4, 5, 6, 7])
        finally:
            db.close()

    def test_an_analyzed_index_keeps_its_statistics(self):
        path = self.fresh_v1(analyze=True)
        before = dump(path)
        db = sqlite3.connect(str(path))
        try:
            stats = db.execute("SELECT rowid, idx, stat FROM sqlite_stat1 WHERE tbl='documents' ORDER BY rowid").fetchall()
        finally:
            db.close()
        self.assertGreaterEqual(len(stats), 3, stats)                    # both indexes and the doc_id autoindex
        self.migrate(path)
        after = dump(path)
        for table, value in before.items():
            if table != "meta":
                self.assertEqual(after[table], value, table)              # sqlite_stat1 included, rowids too
        db = sqlite3.connect(str(path))
        try:
            self.assertEqual(db.execute("SELECT rowid, idx, stat FROM sqlite_stat1 WHERE tbl='documents' ORDER BY "
                                        "rowid").fetchall(), stats)
            names = {r[1] for r in db.execute("PRAGMA index_list(documents)")}
            self.assertEqual({r[1] for r in stats if r[1]} - names, set())   # every row names an index there is
        finally:
            db.close()
        self.assertEqual(self.migrate(path)["changed"], False)

    def test_rowid_gaps_survive(self):
        path = self.fresh_v1()
        db = sqlite3.connect(str(path))
        db.execute("PRAGMA foreign_keys=ON")                            # (off, its chunks would dangle: refused)
        db.execute("DELETE FROM documents WHERE doc_id='convo:s-one'")     # a gap in the middle
        db.commit()
        ids = db.execute("SELECT rowid, doc_id FROM documents ORDER BY rowid").fetchall()
        db.close()
        self.migrate(path)
        db = sqlite3.connect(str(path))
        try:
            self.assertEqual(db.execute("SELECT rowid, doc_id FROM documents ORDER BY rowid").fetchall(), ids)
            self.assertNotIn(3, [r[0] for r in ids])            # the gap is still there, not closed up
        finally:
            db.close()

    def test_the_schema_is_a_new_indexs(self):
        path = self.fresh_v1()
        self.migrate(path)
        fresh = sqlite3.connect(":memory:")
        try:
            fresh.executescript(schema.SCHEMA)
            self.assertEqual(shape(path), shape(fresh))
        finally:
            fresh.close()

    def test_cascades_still_fire(self):
        path = self.fresh_v1()
        self.migrate(path)
        db = sqlite3.connect(str(path))
        try:
            db.execute("PRAGMA foreign_keys=ON")
            for table in ("chunks", "doc_tags", "doc_producer"):
                self.assertEqual([r[2] for r in db.execute("PRAGMA foreign_key_list(%s)" % table)], ["documents"])
            doc = "file:notes/a.md"
            db.execute("INSERT INTO doc_producer VALUES (?, 'p1')", (doc,))
            ids = [r[0] for r in db.execute("SELECT chunk_id FROM chunks WHERE doc_id=?", (doc,))]
            self.assertEqual(len(ids), 3)
            db.execute("DELETE FROM documents WHERE doc_id=?", (doc,))
            for table in ("chunks", "doc_tags", "doc_producer"):
                self.assertEqual(db.execute("SELECT count(*) FROM %s WHERE doc_id=?" % table, (doc,)).fetchone()[0],
                                 0, table)
            self.assertEqual(db.execute("SELECT count(*) FROM fts WHERE rowid IN (%s)" % ",".join(map(str, ids)))
                             .fetchone()[0], 0)
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute("INSERT INTO chunks(doc_id, seq, text, text_hash) VALUES ('nowhere', 0, 'x', 'h')")
            db.rollback()
        finally:
            db.close()

    def test_a_second_run_changes_nothing(self):
        path = self.fresh_v1()
        self.migrate(path)
        after, m = dump(path), meta(path)
        out = self.migrate(path)
        self.assertEqual(out, {"from": 2, "to": 2, "changed": False})
        self.assertEqual(dump(path), after)
        self.assertEqual(meta(path), m)

    def test_an_empty_version_1_index(self):
        path = self.fresh_v1(documents=False)
        out = self.migrate(path)
        self.assertEqual((out["documents"], out["sources"]), (0, 6))
        db = sqlite3.connect(str(path))
        try:
            self.assertEqual({r[0] for r in db.execute("SELECT first_seen FROM sources")}, {CREATED})
        finally:
            db.close()

    def test_a_failure_at_any_step_leaves_version_1(self):
        steps = (r"CREATE TABLE documents_v2", r"INSERT INTO documents_v2", r"SELECT rowid, tbl, idx, stat FROM "
                 r"sqlite_stat1", r"DROP TABLE documents", r"ALTER TABLE documents_v2 RENAME",
                 r"CREATE INDEX IF NOT EXISTS documents_source", r"DELETE FROM sqlite_stat1",
                 r"INSERT INTO sqlite_stat1", r"CREATE TABLE IF NOT EXISTS forgotten", r"PRAGMA foreign_key_check",
                 r"PRAGMA integrity_check", r"INSERT OR IGNORE INTO sources", r"INSERT INTO meta",
                 r"UPDATE meta SET value", r"COMMIT")
        for i, step in enumerate(steps):
            with self.subTest(step=step):
                path = self.fresh_v1("i%d.db" % i, analyze=True)          # so the statistics steps run too
                before = dump(path)

                class AtStep(Failing):
                    fail_on = step
                with self.assertRaises(sqlite3.OperationalError):
                    self.migrate(path, factory=AtStep)
                self.assert_v1_untouched(path, before)
                self.assertTrue(self.migrate(path)["changed"])        # and it still migrates afterwards

    def test_a_dangling_row_is_refused(self):
        path = self.fresh_v1()
        db = sqlite3.connect(str(path))
        db.execute("PRAGMA foreign_keys=OFF")
        db.execute("INSERT INTO doc_tags VALUES ('nowhere', 'ws', 'x')")
        db.commit()
        db.close()
        before = dump(path)
        with self.assertRaises(schema.SchemaError) as cm:
            self.migrate(path)
        self.assertEqual(cm.exception.code, "failed")
        self.assertIn("foreign_key_check", str(cm.exception))
        self.assert_v1_untouched(path, before)

    def test_a_write_after_the_backup_is_refused(self):
        path = self.fresh_v1()
        db = sqlite3.connect(str(path))
        try:
            dv = db.execute("PRAGMA data_version").fetchone()[0]
            other = sqlite3.connect(str(path))
            other.execute("UPDATE meta SET value='8' WHERE key='index_gen'")
            other.commit()
            other.close()
            before = dump(path)
            with self.assertRaises(schema.SchemaError) as cm:
                schema.migrate_v1(db, ZONE, data_version=dv)
            self.assertEqual(cm.exception.code, "changed")
        finally:
            db.close()
        self.assert_v1_untouched(path, before)

    def test_zones(self):
        path = self.fresh_v1()
        before = dump(path)
        winter = datetime(2027, 1, 15, tzinfo=timezone.utc)
        for zone, code in (("Etc/GMT-5", "zone_mismatch"), ("No/Such_Zone", "bad_zone"), ("UTC", "zone_mismatch")):
            with self.subTest(zone=zone):
                with self.assertRaises(schema.SchemaError) as cm:
                    self.migrate(path, zone=zone)
                self.assertEqual(cm.exception.code, code)
                self.assert_v1_untouched(path, before)
        # A zone with daylight saving matches in summer only: refused, because new rows would differ.
        summer = self.fresh_v1("summer.db", created="2026-07-01T09:00:00-04:00")
        self.assertIsNone(schema.zone_problem("2026-07-01T09:00:00-04:00", "America/New_York",
                                              now=datetime(2026, 7, 2, tzinfo=timezone.utc)))
        with self.assertRaises(schema.SchemaError) as cm:
            self.migrate(summer, zone="America/New_York", now=winter)
        self.assertEqual(cm.exception.code, "zone_mismatch")
        # Offsets, not names: a place with the index's offset is recorded under its own name.
        self.migrate(path, zone=PLACE, now=winter)
        self.assertEqual(meta(path)["timezone"], PLACE)
        bare = self.fresh_v1("bare.db", created="2026-03-01T09:00:00")
        with self.assertRaises(schema.SchemaError) as cm:
            self.migrate(bare)
        self.assertEqual(cm.exception.code, "no_offset")

    def test_a_shape_that_isnt_version_1_is_refused(self):
        path = self.fresh_v1(extra_column=True)
        before = dump(path)
        with self.assertRaises(schema.SchemaError) as cm:
            self.migrate(path)
        self.assertEqual(cm.exception.code, "not_v1")
        self.assertEqual(dump(path), before)

    # ---------------------------------------------------------------- the command

    def test_the_command_is_registered(self):
        self.assertIn("hayfind.cmd_migrate", cli.COMMAND_MODULES)
        handlers = {}
        args = cli.parser(handlers).parse_args(["migrate", "--check"])
        self.assertIs(handlers["migrate"], cmd_migrate.cmd_migrate)
        self.assertTrue(args.check)

    def test_the_cli_golden_sees_an_appended_module_change_a_command(self):
        """The golden check (test_s_cli_golden's) lets an appended command module add commands, as this one
        does, but not change an existing command's parser: run on a command line whose appended module also
        adds a flag to gc, it fails on gc and only there, and passes on the real command line."""
        import types
        import unittest
        import test_s_cli_golden as CG

        def run_checks():
            class Probe(CG.GoldenChecks, unittest.TestCase):
                pass
            result = unittest.TestResult()
            unittest.defaultTestLoader.loadTestsFromTestCase(Probe).run(result)
            return result

        real = run_checks()
        self.assertEqual((real.failures, real.errors), ([], []))
        self.assertGreaterEqual(real.testsRun, 5)
        sneaky = types.ModuleType("hayfind_probe_cmd")

        def register(sub):
            sub.choices["gc"].add_argument("--surprise", action="store_true")
            sub.add_parser("probe-only")
            return {}
        sneaky.register = register
        with mock.patch.dict(sys.modules, {"hayfind_probe_cmd": sneaky}), \
                mock.patch.object(cli, "COMMAND_MODULES", cli.COMMAND_MODULES + ("hayfind_probe_cmd",)):
            caught = run_checks()
        self.assertEqual(caught.errors, [])
        failed = sorted(set(str(t) for t, _tb in caught.failures))
        self.assertTrue(failed)
        self.assertTrue(all("parser='gc'" in f for f in failed), failed)
        self.assertTrue(any("test_every_parsers_actions" in f for f in failed), failed)

    def test_migrate_never_deploys_first(self):
        """Run from a checkout against a state folder with deployed code and HAYFIND_NO_AUTODEPLOY unset (a
        cut-over migrates before it deploys), `migrate` and `migrate --check` run no deploy.sh, and --check
        leaves the state folder as it was. The control: another command does deploy under the same setup."""
        def files(home):                           # -shm is SQLite's shared-memory index, rewritten by any reader
            return {str(p.relative_to(home)): hashlib.sha256(p.read_bytes()).hexdigest()
                    for p in sorted(home.rglob("*")) if p.is_file() and not p.name.endswith("-shm")}
        for args in (["--check"], []):
            with self.subTest(args=args), state_home() as home:
                build_v1(home / "index.db")
                (home / "code").mkdir()
                before = files(home)
                calls = []

                def fake_run(argv, *a, **kw):
                    calls.append([str(x) for x in argv])
                    return subprocess.CompletedProcess(argv, 0, "", "")
                env = dict((k, v) for k, v in os.environ.items() if k != "HAYFIND_NO_AUTODEPLOY")
                with mock.patch.dict(os.environ, env, clear=True), mock.patch.object(C.P, "code", home / "code"), \
                        mock.patch.object(cli, "running_from_deploy", lambda: False), \
                        mock.patch.object(cli.subprocess, "run", fake_run):
                    rc, out, err = run_cli(*args)
                    self.assertEqual(rc, 0, err)
                    self.assertEqual([c for c in calls if c[-1].endswith("deploy.sh")], [])
                    if args:
                        self.assertEqual(files(home), before)
                    cli.maybe_autodeploy("gc")                     # the control: the setup does reach a deploy
                    self.assertEqual(len([c for c in calls if c[-1].endswith("deploy.sh")]), 1)
                if not args:
                    self.assertEqual(meta(home / "index.db")["schema_version"], "2")

    def test_migrate_command(self):
        with state_home() as home:
            index = build_v1(home / "index.db")
            (home / "vec" / "k-1").mkdir(parents=True)
            (home / "vec" / "k-1" / "vec.db").write_bytes(b"not touched " * 50)
            (home / "log.db").write_bytes(b"search log stand-in " * 50)
            outside = {p: p.read_bytes() for p in (home / "log.db", home / "vec" / "k-1" / "vec.db")}
            writer = sqlite3.connect(str(index))                 # committed rows still in the WAL at backup time
            writer.execute("INSERT INTO runs VALUES ('r2', 'pages', ?, NULL, 1, NULL)", (ts(12),))
            writer.commit()
            before = dump(index)
            try:
                rc, out, err = run_cli("--check")
                self.assertEqual(rc, 0, err)
                self.assertIn("check only", out)
                self.assertEqual(backups(home), [])
                self.assertEqual(meta(index)["schema_version"], "1")
                rc, out, err = run_cli()
                self.assertEqual(rc, 0, err)
            finally:
                writer.close()
            names = backups(home)
            self.assertEqual(len(names), 1, names)
            backup = home / names[0]
            self.assertRegex(names[0], r"^index-v1-backup-\d{8}-\d{6}Z\.db$")
            self.assertIn(str(backup), out)
            self.assertEqual(oct(os.stat(str(backup)).st_mode & 0o777), "0o600")
            self.assertFalse([p for p in home.iterdir() if p.name.startswith(names[0]) and p.name != names[0]])
            self.assertEqual(cmd_migrate.partial_backups(home), [])     # the temporary name is gone again
            self.assertEqual(dump(backup), before)                # the backup is version 1, every row
            self.assertEqual(meta(backup)["schema_version"], "1")
            self.assertEqual(meta(index)["schema_version"], "2")
            self.assertEqual(meta(index)["timezone"], ZONE)
            after = dump(index)
            for table, value in before.items():
                if table != "meta":
                    self.assertEqual(after[table], value, table)
            self.assertEqual({p: p.read_bytes() for p in outside}, outside)
            db = C.open_index()                                  # a writer opens it now
            db.close()
            rc, out, err = run_cli()
            self.assertEqual(rc, 0, err)
            self.assertIn("nothing to do", out)
            self.assertEqual(backups(home), names)
            now = dump(index)                                    # the writer added the later tables, empty (EXTRA)
            for k in [k for k in now if k.startswith("names_fts_")]:     # SQLite's own, of the word index `names_fts`
                del now[k]
            self.assertEqual({k: now.pop(k)[0] for k in set(now) - set(after)}, {k: 0 for k in schema.EXTRA})
            self.assertEqual(now, after)

    def test_migrate_command_refusals(self):
        with state_home() as home:
            rc, _out, err = run_cli()
            self.assertEqual(rc, cli.EXIT_NO_INDEX, err)
            index = build_v1(home / "index.db")
            before = dump(index)
            other = home.parent / "other.json"
            other.write_text(json.dumps({"contract": "profile", "contract_version": 1, "timezone": "Etc/GMT-5"}))
            with mock.patch.dict(os.environ, {"HAYFIND_PROFILE": str(other)}):
                rc, _out, err = run_cli()
            self.assertEqual(rc, cli.EXIT_REFUSED)
            self.assertIn("UTC" + OFF, err)
            with mock.patch.dict(os.environ, {"HAYFIND_PROFILE": str(home.parent / "missing.json")}):
                rc, _out, err = run_cli()
            self.assertEqual(rc, cli.EXIT_REFUSED)
            self.assertIn("profile", err)
            C.P.run.mkdir(mode=0o700, parents=True, exist_ok=True)
            for lock in (C.P.job_lock, C.P.collect_lock):
                with self.subTest(lock=lock.name):
                    fd = os.open(str(lock), os.O_RDWR | os.O_CREAT, 0o600)
                    try:
                        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                        rc, _out, err = run_cli()
                    finally:
                        os.close(fd)
                    self.assertEqual(rc, cli.EXIT_REFUSED)
                    self.assertIn(lock.name, err)
            with mock.patch.object(cmd_migrate, "_free_bytes", lambda folder: 0):
                rc, _out, err = run_cli()
            self.assertEqual(rc, cli.EXIT_REFUSED)
            self.assertIn("free space", err)
            self.assertEqual(backups(home), [])
            self.assert_v1_untouched(index, before)

    def test_the_system_zone_when_the_profile_names_none(self):
        with state_home() as home:
            index = build_v1(home / "index.db")
            bare = home.parent / "bare.json"
            bare.write_text(json.dumps({"contract": "profile", "contract_version": 1}))
            with mock.patch.dict(os.environ, {"HAYFIND_PROFILE": str(bare), "TZ": "Etc/GMT-5"}):
                rc, _out, err = run_cli("--check")
                self.assertEqual(rc, cli.EXIT_REFUSED)
                self.assertIn("Etc/GMT-5", err)
            with mock.patch.dict(os.environ, {"HAYFIND_PROFILE": str(bare), "TZ": PLACE}):
                rc, _out, err = run_cli()
            self.assertEqual(rc, 0, err)
            self.assertEqual(meta(index)["timezone"], PLACE)

    def test_a_failed_command_keeps_the_backup_and_version_1(self):
        with state_home() as home:
            index = build_v1(home / "index.db")
            before = dump(index)

            def boom():
                raise sqlite3.OperationalError("injected after the documents swap")
            with mock.patch.object(schema, "seed_names", boom):
                rc, out, err = run_cli()
            self.assertEqual(rc, cli.EXIT_REFUSED)
            self.assertIn("rolled back", err)
            self.assert_v1_untouched(index, before)
            names = backups(home)
            self.assertEqual(len(names), 1)
            self.assertEqual(dump(home / names[0]), before)
            with self.assertRaises(schema.SchemaError):
                C.open_index()

    def test_backup_names_never_collide(self):
        path = self.fresh_v1()
        taken = self.tmp / (cmd_migrate.BACKUP_PREFIX + "s1.db")
        taken.write_bytes(b"someone else's file")
        db = sqlite3.connect(str(path))
        try:
            first = cmd_migrate.backup_index(db, path, stamp="s1")
            second = cmd_migrate.backup_index(db, path, stamp="s1")
        finally:
            db.close()
        self.assertEqual(taken.read_bytes(), b"someone else's file")
        self.assertEqual((first.name, second.name), (cmd_migrate.BACKUP_PREFIX + "s1-2.db",
                                                     cmd_migrate.BACKUP_PREFIX + "s1-3.db"))
        self.assertEqual(backups(self.tmp), sorted([taken.name, first.name, second.name]))    # no -shm, -wal
        self.assertEqual(oct(os.stat(str(first)).st_mode & 0o777), "0o600")
        self.assertEqual(os.stat(str(first)).st_nlink, 1)                # its temporary name is gone
        self.assertEqual(cmd_migrate.partial_backups(self.tmp), [])
        self.assertEqual(dump(first), dump(path))

    def test_a_failed_backup_leaves_no_file_behind(self):
        path = self.fresh_v1()
        db = sqlite3.connect(str(path))
        try:
            with mock.patch.object(cmd_migrate, "_fsync", mock.Mock(side_effect=OSError(5, "injected"))):
                with self.assertRaises(OSError):
                    cmd_migrate.backup_index(db, path, stamp="s1")
        finally:
            db.close()
        self.assertEqual(backups(self.tmp), [])
        self.assertEqual(cmd_migrate.partial_backups(self.tmp), [])

    def test_a_backup_killed_part_way_never_has_a_backups_name(self):
        """SIGKILL inside the copy, in a child process: no file under a backup name, only a temporary one,
        which the next migrate removes before it makes its own backup."""
        with state_home() as home:
            index = build_v1(home / "index.db")
            before = dump(index)
            code = ("import os, signal, sys\n"
                    "from pathlib import Path\n"
                    "sys.path[:0] = sys.argv[2:4]\n"
                    "import _migrate_checks\n"
                    "from hayfind import cmd_migrate\n"
                    "class Killed(object):\n"
                    "    def backup(self, dst, *a, **k):\n"
                    "        dst.execute('CREATE TABLE half_done(x)')\n"
                    "        dst.commit()\n"
                    "        os.kill(os.getpid(), signal.SIGKILL)\n"
                    "cmd_migrate.backup_index(Killed(), Path(sys.argv[1]))\n")
            tree = HERE.parent
            r = subprocess.run([sys.executable, "-I", "-B", "-c", code, str(index), str(tree / "src"),
                                str(tree / "tests")], env=dict(os.environ), capture_output=True, text=True)
            self.assertEqual(r.returncode, -signal.SIGKILL, r.stderr[-500:])
            self.assertEqual(backups(home), [])
            left = cmd_migrate.partial_backups(home)
            self.assertTrue(left, sorted(p.name for p in home.iterdir()))
            rc, out, err = run_cli()
            self.assertEqual(rc, 0, err)
            for p in left:
                self.assertIn("removed an unfinished backup an earlier run left: %s" % p.name, out)
            self.assertEqual(cmd_migrate.partial_backups(home), [])
            names = backups(home)
            self.assertEqual(len(names), 1, names)
            self.assertEqual(dump(home / names[0]), before)
            self.assertEqual(meta(index)["schema_version"], "2")
