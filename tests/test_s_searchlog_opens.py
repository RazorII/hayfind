"""test_s_searchlog_opens.py: a read of a result a search showed is kept with that search in the owner's search log,
on /usr/bin/python3 and the SQLite it links.

    scripts/run-tests.sh test_s_searchlog_opens

What it holds the code to:
  * the log's version is "2" and holds an `opens` table: a search's id, a document's id and the time, one row per
    search and document, and nothing else; open_log() brings a version 1 log to version 2 at its first writable
    open, keeping every row, and refuses a log newer than the code ("3", "10"), leaving it as it is;
  * a `show` the owner asks, of a document that a logged full or fast search of the same asker and session (both
    may be none) showed at most REWORD_WINDOW_S (900 s) before it, adds one row to the newest such search; read
    again, it is still one row;
  * nothing is added for another asker, another session, a document no search showed, a search 901 s before or
    one dated after the read, an exact search, `log` false, a show that names no asker, or anyone but the owner, and
    no log is made where there is none;
  * a show answers the same whether a read is kept or not, and a log that can't be opened or written never fails it;
    a busy log drops the read within seconds rather than hold the server;
  * `hayfind show` sends the asker and the session its search sends; the MCP read tool sends the asker it was
    started with, no session, and `log` as its search does.
Every question, document and name here is invented.

stdlib only; runs on /usr/bin/python3 3.9 and the venv.
"""
from __future__ import annotations

import atexit
import contextlib
import io
import json
import os
import shutil
import sqlite3
import tempfile
import time
import unittest
from datetime import timedelta
from unittest import mock

from _harness import SRC as _SRC, require_temp_home  # noqa: E402,F401  (puts the package on sys.path)

if not os.environ.get("HAYFIND_HOME"):
    _T = os.path.realpath(tempfile.mkdtemp(prefix="hf-op-", dir="/tmp"))
    atexit.register(shutil.rmtree, _T, True)
    for _var, _sub in (("HAYFIND_HOME", "home"), ("HAYFIND_PROJECTS", "projects"), ("HAYFIND_REM_DIR", "rem"),
                       ("HAYFIND_GPU_DIR", "gpu")):
        os.makedirs(os.path.join(_T, _sub), mode=0o700)
        os.environ[_var] = os.path.join(_T, _sub)
    os.environ["HAYFIND_NOTES_DB"] = os.path.join(_T, "notes", "NoteStore.sqlite")
os.environ.setdefault("HAYFIND_FAKE_MODELS", "1")
os.environ.setdefault("HAYFIND_DRY_MAIL", "1")
os.environ["HAYFIND_NO_AUTODEPLOY"] = "1"
os.environ["HAYFIND_NO_LAUNCHD"] = "1"
os.environ.pop("HAYFIND_FAKE_PEER_UID", None)
require_temp_home("test_s_searchlog_opens")
os.makedirs(os.environ["HAYFIND_HOME"], mode=0o700, exist_ok=True)

from hayfind import cli                    # noqa: E402
from hayfind import client                 # noqa: E402
from hayfind import cmd_mcp as MCP         # noqa: E402
from hayfind import cmd_search as CS       # noqa: E402
from hayfind import common as C            # noqa: E402
from hayfind import searchlog              # noqa: E402
from hayfind import server                 # noqa: E402
from _inproc_server import inproc_server   # noqa: E402

OWNER = os.geteuid()
OTHER = OWNER + 4242
SHED = "file:yard/shed.md"
BARN = "file:yard/barn.md"
POND = "file:yard/pond.md"
ONE = "8c980e27-6f03-4857-8625-9a23a79b5316"
TWO = "3cd4d4d0-1004-40e5-89b6-fa0d99707c33"
WINDOW = C.REWORD_WINDOW_S

# The search log's schema as version 1 (hayfind 0.1.4) wrote it, verbatim.
SCHEMA_V1 = """
CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT NOT NULL);

CREATE TABLE IF NOT EXISTS searches(
  search_id   INTEGER PRIMARY KEY,
  ts          TEXT NOT NULL,
  asker       TEXT NOT NULL,
  initiator   TEXT NOT NULL,
  session_id  TEXT,
  query       TEXT NOT NULL,
  mode        TEXT NOT NULL CHECK(mode IN ('full','fast','exact')),
  mode_used   TEXT NOT NULL,
  scope       TEXT NOT NULL,
  k           INTEGER NOT NULL,
  index_gen   TEXT, vec_gen TEXT, embed_model TEXT, rerank_model TEXT,
  qvec        BLOB,
  vec_top     TEXT NOT NULL,
  rr_top      TEXT,
  shown       TEXT NOT NULL,
  timings     TEXT,
  notes       TEXT,
  prev_search_id INTEGER,
  prev_sim    REAL);
CREATE INDEX IF NOT EXISTS searches_session ON searches(session_id, ts);
CREATE INDEX IF NOT EXISTS searches_asker ON searches(asker, ts);

CREATE TABLE IF NOT EXISTS outcomes(
  id        INTEGER PRIMARY KEY,
  search_id INTEGER NOT NULL REFERENCES searches(search_id),
  ts        TEXT NOT NULL,
  outcome   TEXT NOT NULL CHECK(outcome IN ('used','reworded','kept_prompting','not_it')),
  doc_ids   TEXT,
  ranks     TEXT,
  inferred  INTEGER NOT NULL DEFAULT 0,
  by        TEXT, note TEXT);
CREATE INDEX IF NOT EXISTS outcomes_search ON outcomes(search_id);

CREATE TABLE IF NOT EXISTS replays(
  search_id INTEGER NOT NULL, method TEXT NOT NULL,
  answer    TEXT NOT NULL,
  rank      INTEGER,
  rr        REAL NOT NULL,
  n_cand    INTEGER NOT NULL,
  run_at    TEXT NOT NULL, index_gen TEXT, models TEXT,
  PRIMARY KEY(search_id, method));

CREATE TABLE IF NOT EXISTS reports(report_id INTEGER PRIMARY KEY, at TEXT NOT NULL, n_found INTEGER NOT NULL,
                                   body TEXT NOT NULL, mailed INTEGER NOT NULL DEFAULT 0);
"""


def wipe_home():
    for p in C.HOME.iterdir():
        if p.is_dir() and not p.is_symlink():
            shutil.rmtree(str(p))
        else:
            p.unlink()


def add_doc(db, doc_id, title, text, path):
    now = C.now_iso()
    db.execute("INSERT INTO documents(doc_id, source, title, date, born, date_last, path, content_hash, source_key, "
               "state, first_seen, last_seen, n_chunks, extra) VALUES (?,'file',?,'2026-05-10',?,'2026-05-10',?,?,"
               "'k','live',?,?,1,'{}')", (doc_id, title, "2026-05-10T10:00:00+00:00", path, C.sha256_text(doc_id),
                                         now, now))
    cur = db.execute("INSERT INTO chunks(doc_id, seq, date, ts, text, text_hash) VALUES (?,0,'2026-05-10',NULL,?,?)",
                     (doc_id, text, C.sha256_text(text)))
    db.execute("INSERT INTO fts(rowid, body) VALUES (?, ?)", (cur.lastrowid, C.fts_text(text)))


def build_index():
    db = C.open_index()
    add_doc(db, SHED, "shed.md", "File: yard/shed.md\nThe heron lantern hangs behind the violet shed.", "yard/shed.md")
    add_doc(db, BARN, "barn.md", "File: yard/barn.md\nThe quince crates wait in the red barn.", "yard/barn.md")
    add_doc(db, POND, "pond.md", "File: yard/pond.md\nThe pond freezes in the second week.", "yard/pond.md")
    C.meta_set(db, "index_gen", "3")
    db.commit()
    db.close()


def ago(seconds, now=None):
    """The log's form of the time `seconds` before `now` (default: now)."""
    t = C.parse_ts(now or C.now_iso())
    return (t - timedelta(seconds=seconds)).isoformat(timespec="seconds")


_N = [0]


def log(shown, asker="cli", session=None, mode="full", ts=None):
    """One logged search (the server's row form), its id."""
    _N[0] += 1
    return searchlog.record_search({
        "ts": ts or ago(30), "asker": asker, "initiator": searchlog.OWNER_INITIATOR, "session_id": session,
        "query": "invented question number %d" % _N[0], "mode": mode,
        "mode_used": "exact" if mode == "exact" else mode, "scope": C.Scope(), "k": 8, "qvec": None,
        "vec_top": [[d, 0, 0.5] for d in shown], "rr_top": None, "shown": list(shown),
        "timings": {"total_ms": 5}, "notes": []})


def opens():
    """Every opens row as (search_id, doc_id), in order; [] when the log has no such table."""
    if not C.P.log_db.exists():
        return []
    db = sqlite3.connect(str(C.P.log_db))
    try:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='opens'").fetchone():
            return []
        return [tuple(r) for r in db.execute("SELECT search_id, doc_id FROM opens ORDER BY search_id, doc_id")]
    finally:
        db.close()


def log_meta(key):
    db = sqlite3.connect(str(C.P.log_db))
    try:
        r = db.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
        return r[0] if r else None
    finally:
        db.close()


def events(kind):
    out = []
    if C.P.logs.is_dir():
        for f in sorted(C.P.logs.glob("events-*.jsonl")):
            for line in f.read_text().splitlines():
                e = json.loads(line)
                if e.get("kind") == kind:
                    out.append(e)
    return out


def make_v1_log(rows=()):
    """A log.db as version 1 made it, holding `rows` (searches rows, the v1 columns)."""
    db = sqlite3.connect(str(C.P.log_db))
    try:
        db.execute("PRAGMA journal_mode=WAL")
        db.executescript("BEGIN IMMEDIATE;" + SCHEMA_V1 +
                         "INSERT OR IGNORE INTO meta(key, value) VALUES ('schema_version', '1');COMMIT;")
        with db:
            for r in rows:
                db.execute("INSERT INTO searches(ts, asker, initiator, session_id, query, mode, mode_used, scope, k, "
                           "vec_top, shown) VALUES (?, ?, ?, ?, ?, ?, ?, '{}', 8, ?, ?)",
                           (r["ts"], r["asker"], searchlog.OWNER_INITIATOR, r.get("session"), r["query"], r["mode"],
                            r["mode"], json.dumps([[d, 0, 0.5] for d in r["shown"]]), json.dumps(r["shown"])))
    finally:
        db.close()


def dump(path):
    """Every table's rows (SQLite's own aside), by name: a log compared before and after."""
    db = sqlite3.connect(str(path))
    try:
        out = {}
        for (name,) in db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' "
                                  "ORDER BY name").fetchall():
            out[name] = sorted(tuple(r) for r in db.execute("SELECT * FROM %s" % name))
        return out
    finally:
        db.close()


class _Base(unittest.TestCase):
    def setUp(self):
        os.makedirs(str(C.HOME), mode=0o700, exist_ok=True)
        wipe_home()
        for v in ("CLAUDE_CODE_SESSION_ID", "HAYFIND_ASKER", "HAYFIND_FAKE_PEER_UID"):
            os.environ.pop(v, None)
        build_index()
        self.srv = server.Server("bind", None, None, 600, 5, 0, 0)

    def ask(self, req, peer=OWNER):
        """One request through dispatch, as JSON both ways (what the socket carries)."""
        return json.loads(json.dumps(self.srv.dispatch(json.loads(json.dumps(req)), peer), ensure_ascii=False))

    def show(self, doc_id, asker="cli", session=None, peer=OWNER, **kw):
        req = {"v": 1, "op": "show", "doc_id": doc_id, "asker": asker, "session_id": session}
        req.update(kw)
        r = self.ask(req, peer)
        self.assertTrue(r.get("ok"), r)
        self.assertEqual((r.get("doc") or {}).get("doc_id"), doc_id, r)
        return r


class TestTheLogTable(_Base):
    def test_the_log_is_version_2_with_an_opens_table_and_nothing_else_of_a_read(self):
        self.assertEqual(searchlog.SCHEMA_VERSION, "2")
        db = searchlog.open_log()
        try:
            cols = [(r[1], r[2], r[3], r[5]) for r in db.execute("PRAGMA table_info(opens)")]
            fks = [(r[2], r[3], r[4]) for r in db.execute("PRAGMA foreign_key_list(opens)")]
            version = db.execute("SELECT value FROM meta WHERE key='schema_version'").fetchone()
        finally:
            db.close()
        self.assertEqual(cols, [("search_id", "INTEGER", 1, 1), ("doc_id", "TEXT", 1, 2), ("ts", "TEXT", 1, 0)])
        self.assertEqual(fks, [("searches", "search_id", "search_id")])
        self.assertEqual(version, ("2",))

    def test_a_v1_log_opens_as_v2_and_keeps_its_rows(self):
        make_v1_log([{"ts": ago(60), "asker": "cli", "query": "an old invented question", "mode": "full",
                      "shown": [SHED]}])
        db = sqlite3.connect(str(C.P.log_db))
        with db:
            db.execute("INSERT INTO outcomes(search_id, ts, outcome, doc_ids, ranks, inferred, by) "
                       "VALUES (1, ?, 'used', ?, '[1]', 0, 'cli')", (ago(50), json.dumps([SHED])))
        db.close()
        before = dump(C.P.log_db)
        self.assertNotIn("opens", before)
        searchlog.open_log().close()
        after = dump(C.P.log_db)
        self.assertEqual(log_meta("schema_version"), "2")
        self.assertEqual(after.pop("opens"), [])
        self.assertEqual(after.pop("meta"), [("schema_version", "2")])
        before.pop("meta")
        self.assertEqual(after, before, "a v1 log keeps every row")
        searchlog.open_log().close()                              # a second open finds it at "2" and leaves it
        self.assertEqual(log_meta("schema_version"), "2")

    def test_a_read_through_a_v1_log_makes_it_v2_and_is_kept(self):
        make_v1_log([{"ts": ago(60), "asker": "cli", "query": "an old invented question", "mode": "full",
                      "shown": [SHED, BARN]}])
        self.show(BARN)
        self.assertEqual(log_meta("schema_version"), "2")
        self.assertEqual(opens(), [(1, BARN)])

    def test_v2_code_refuses_a_3_and_leaves_it(self):
        searchlog.open_log().close()
        db = sqlite3.connect(str(C.P.log_db))
        with db:
            db.execute("UPDATE meta SET value='3' WHERE key='schema_version'")
        db.close()
        before = dump(C.P.log_db)
        with self.assertRaises(RuntimeError) as cm:
            searchlog.open_log()
        self.assertIn("newer than this code", str(cm.exception))
        self.assertEqual(dump(C.P.log_db), before)

    def test_a_version_of_two_digits_is_newer_too_and_left(self):
        for newer in ("10", "12"):
            with self.subTest(version=newer):
                wipe_home()
                searchlog.open_log().close()
                db = sqlite3.connect(str(C.P.log_db))
                with db:
                    db.execute("UPDATE meta SET value=? WHERE key='schema_version'", (newer,))
                db.close()
                before = dump(C.P.log_db)
                with self.assertRaises(RuntimeError) as cm:
                    searchlog.open_log()
                self.assertIn("newer than this code", str(cm.exception))
                self.assertEqual(dump(C.P.log_db), before)
                self.assertEqual(log_meta("schema_version"), newer)


class TestReadsKept(_Base):
    def test_a_read_of_a_shown_document_is_kept_with_its_search(self):
        sid = log([SHED, BARN])
        before = C.parse_ts(C.now_iso())
        self.show(SHED)
        self.assertEqual(opens(), [(sid, SHED)])
        db = sqlite3.connect(str(C.P.log_db))
        try:
            (ts,) = db.execute("SELECT ts FROM opens").fetchone()
        finally:
            db.close()
        t = C.parse_ts(ts)
        self.assertIsNotNone(t, ts)
        self.assertTrue(before <= t <= C.parse_ts(C.now_iso()), ts)

    def test_the_same_document_read_twice_is_one_row(self):
        sid = log([SHED, BARN])
        n = len(events("server_log_failed"))
        self.show(SHED)
        self.show(SHED)
        self.show(SHED, chunk=0)
        self.assertEqual(opens(), [(sid, SHED)])
        self.show(BARN)
        self.assertEqual(opens(), [(sid, BARN), (sid, SHED)])
        self.assertEqual(len(events("server_log_failed")), n, "a second read is no failure of the log")

    def test_a_session_search_and_its_read(self):
        sid = log([SHED], asker="claude-session", session=ONE)
        self.show(SHED, asker="claude-session", session=TWO)
        self.show(SHED, asker="claude-session", session=None)
        self.assertEqual(opens(), [])
        self.show(SHED, asker="claude-session", session=ONE)
        self.assertEqual(opens(), [(sid, SHED)])

    def test_a_fast_search_counts_as_a_full_one_does(self):
        sid = log([SHED], mode="fast")
        self.show(SHED)
        self.assertEqual(opens(), [(sid, SHED)])

    def test_the_newest_search_that_showed_it_gets_the_read(self):
        old = log([SHED, BARN], ts=ago(300))
        new = log([SHED], ts=ago(200))
        log([BARN, POND], ts=ago(100))                           # newer, but it didn't show the shed
        self.show(SHED)
        self.assertEqual(opens(), [(new, SHED)])
        self.show(BARN)                                          # the newest that showed the barn: the last one
        self.assertEqual(len(opens()), 2)
        self.assertNotIn((old, BARN), opens())
        self.assertNotIn((old, SHED), opens())

    def test_an_apps_read_ties_to_the_newest_search_of_that_app(self):
        log([SHED], asker="claude-desktop", ts=ago(400))
        mine = log([SHED], asker="claude-desktop", ts=ago(300))
        log([SHED], asker="osaurus", ts=ago(100))                 # another app's newer search
        log([SHED], asker="claude-desktop", session=ONE, ts=ago(50))  # a session's, not the app's
        self.show(SHED, asker="claude-desktop", session=None)
        self.assertEqual(opens(), [(mine, SHED)])

    def test_within_the_window_and_not_one_second_after(self):
        for _ in range(5):                                        # the searches and reads all in one second
            wipe_home()
            build_index()
            now = C.now_iso()
            at_edge = log([SHED], ts=ago(WINDOW, now))
            log([BARN], ts=ago(WINDOW + 1, now))
            self.show(SHED)
            self.show(BARN)
            if C.now_iso() == now:
                break
        else:
            self.fail("the clock moved on during every try")
        self.assertEqual(opens(), [(at_edge, SHED)])

    def test_a_search_901_seconds_before_gets_nothing(self):
        log([SHED], ts=ago(WINDOW + 1))
        self.show(SHED)
        self.assertEqual(opens(), [])

    def test_a_search_dated_after_the_read_gets_nothing(self):
        log([SHED], ts=ago(-5))
        self.show(SHED)
        self.assertEqual(opens(), [])

    def test_nothing_is_kept_without_a_matching_search(self):
        cases = (
            ("another asker", dict(shown=[SHED], asker="cli"), dict(asker="claude-session")),
            ("another session", dict(shown=[SHED], asker="claude-session", session=ONE),
             dict(asker="claude-session", session=TWO)),
            ("a search with a session, a read without", dict(shown=[SHED], session=ONE), dict()),
            ("a search without a session, a read with one", dict(shown=[SHED]), dict(session=ONE)),
            ("a document the search didn't show", dict(shown=[BARN, POND]), dict()),
            ("a fast search that didn't show it", dict(shown=[BARN], mode="fast"), dict()),
            ("an exact search", dict(shown=[SHED], mode="exact"), dict()),
        )
        for what, search, read in cases:
            with self.subTest(what=what):
                wipe_home()
                build_index()
                log(**search)
                self.show(SHED, **read)
                self.assertEqual(opens(), [])

    def test_log_false_keeps_nothing(self):
        log([SHED])
        self.show(SHED, log=False)
        self.assertEqual(opens(), [])
        self.show(SHED, log=True)
        self.assertEqual(len(opens()), 1)

    def test_a_read_by_anyone_but_the_owner_is_never_kept(self):
        log([SHED])
        self.show(SHED, peer=OTHER)
        self.show(SHED, peer=None)
        self.assertEqual(opens(), [])

    def test_a_show_that_names_no_asker_keeps_nothing(self):
        """A front end that sends none of the new fields (one started before them and still running) is answered as
        before and keeps no read, even beside a search of the command line's asker that showed the document."""
        sid = log([SHED])
        for req in ({"v": 1, "op": "show", "doc_id": SHED},
                    {"v": 1, "op": "show", "doc_id": SHED, "chunk": None},
                    {"v": 1, "op": "show", "doc_id": SHED, "session_id": None, "log": True}):
            with self.subTest(req=req):
                r = self.ask(req)
                self.assertTrue(r.get("ok"), r)
                self.assertEqual((r.get("doc") or {}).get("doc_id"), SHED, r)
                self.assertEqual(opens(), [])
        self.show(SHED, asker="cli")
        self.assertEqual(opens(), [(sid, SHED)])

    def test_no_log_is_made_where_there_is_none(self):
        self.show(SHED)
        self.assertFalse(C.P.log_db.exists())

    def test_the_answer_is_the_same_whether_a_read_is_kept_or_not(self):
        plain = self.show(SHED, log=False)
        log([SHED])
        kept = self.show(SHED)
        self.assertEqual(len(opens()), 1)
        self.assertEqual(kept, plain)
        self.assertEqual(self.show(SHED, peer=OTHER), self.ask({"v": 1, "op": "show", "doc_id": SHED}, OTHER))


class TestBrokenLog(_Base):
    def test_a_log_that_cant_be_opened_or_written_never_fails_the_read(self):
        def garbage():
            C.P.log_db.write_bytes(b"not a database at all; " * 64)

        def too_new():
            log([SHED])
            db = sqlite3.connect(str(C.P.log_db))
            with db:
                db.execute("UPDATE meta SET value='3' WHERE key='schema_version'")
            db.close()

        def a_folder():
            os.mkdir(str(C.P.log_db), 0o700)

        def no_table():
            log([SHED])
            db = sqlite3.connect(str(C.P.log_db))
            with db:
                db.execute("DROP TABLE opens")
                db.execute("CREATE VIEW opens AS SELECT 1 AS search_id, 'x' AS doc_id, 'y' AS ts")
            db.close()

        for name, make in (("garbage", garbage), ("version 3", too_new), ("a folder", a_folder),
                           ("opens a view", no_table)):
            with self.subTest(log=name):
                wipe_home()
                build_index()
                make()
                plain = self.ask({"v": 1, "op": "show", "doc_id": SHED, "log": False})
                n = len(events("server_log_failed"))
                with contextlib.redirect_stderr(io.StringIO()):
                    r = self.show(SHED)
                self.assertEqual(r, plain)
                self.assertEqual(len(events("server_log_failed")), n + 1)
                if name == "version 3":
                    self.assertEqual(log_meta("schema_version"), "3")


    def test_a_busy_log_drops_the_read_rather_than_hold_the_server(self):
        log([SHED])
        plain = self.ask({"v": 1, "op": "show", "doc_id": SHED, "log": False})
        n = len(events("server_log_failed"))
        hold = sqlite3.connect(str(C.P.log_db), timeout=0)
        try:
            hold.execute("BEGIN IMMEDIATE")                       # another writer holds the log
            t0 = time.monotonic()
            with contextlib.redirect_stderr(io.StringIO()):
                r = self.show(SHED)
            took = time.monotonic() - t0
        finally:
            hold.rollback()
            hold.close()
        self.assertEqual(r, plain)
        self.assertLess(took, 10, "a read waited %.1f s on a busy log" % took)
        self.assertEqual(len(events("server_log_failed")), n + 1)
        self.assertEqual(opens(), [])

    def test_a_busy_version_1_log_drops_the_read_rather_than_hold_the_server(self):
        """A log still at version 1 (before its first writable open after the upgrade) that another writer holds:
        the read gives up within about a second as for a version 2 log, before the log moves to version 2, and
        once the log is free the next read moves it and is kept."""
        make_v1_log([{"ts": ago(60), "asker": "cli", "query": "an old invented question", "mode": "full",
                      "shown": [SHED]}])
        plain = self.ask({"v": 1, "op": "show", "doc_id": SHED, "log": False})
        n = len(events("server_log_failed"))
        hold = sqlite3.connect(str(C.P.log_db), timeout=0)
        try:
            hold.execute("BEGIN IMMEDIATE")                       # another writer holds the log
            t0 = time.monotonic()
            with contextlib.redirect_stderr(io.StringIO()):
                r = self.show(SHED)
            took = time.monotonic() - t0
        finally:
            hold.rollback()
            hold.close()
        self.assertEqual(r, plain)
        self.assertLess(took, 10, "a read waited %.1f s on a busy version 1 log" % took)
        self.assertEqual(len(events("server_log_failed")), n + 1)
        self.assertEqual(log_meta("schema_version"), "1")
        self.assertEqual(opens(), [])
        self.show(SHED)
        self.assertEqual(log_meta("schema_version"), "2")
        self.assertEqual(opens(), [(1, SHED)])


class TestFrontEnds(_Base):
    def requests_of(self, argv, env):
        """The requests `hayfind <argv>` makes, through a server in this process, with `env` set."""
        seen = []
        real = client.request

        def spy(op, timeout_s=150, spawn=True, **fields):
            seen.append(dict(fields, op=op))
            return real(op, timeout_s=timeout_s, spawn=spawn, **fields)

        out, err = io.StringIO(), io.StringIO()
        with inproc_server(), mock.patch.object(client, "request", spy), \
                mock.patch.dict(os.environ, env, clear=False), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                rc = cli.main(list(argv))
            except SystemExit as e:
                rc = e.code if isinstance(e.code, int) else 2
        return rc, seen, err.getvalue()

    def test_hayfind_show_sends_the_asker_and_session_its_search_sends(self):
        for env in ({"CLAUDE_CODE_SESSION_ID": "", "HAYFIND_ASKER": ""},
                    {"CLAUDE_CODE_SESSION_ID": ONE, "HAYFIND_ASKER": ""},
                    {"CLAUDE_CODE_SESSION_ID": "", "HAYFIND_ASKER": "helper-x"},
                    {"CLAUDE_CODE_SESSION_ID": TWO, "HAYFIND_ASKER": "helper-y"}):
            with self.subTest(env=env):
                rc, sreq, err = self.requests_of(["search", "--exact", "heron lantern", "--no-log"], env)
                self.assertEqual(rc, 0, err)
                rc, req, err = self.requests_of(["show", SHED], env)
                self.assertEqual(rc, 0, err)
                (search,), (show,) = sreq, req
                self.assertEqual((show["op"], show["doc_id"]), ("show", SHED))
                self.assertEqual((show["asker"], show["session_id"]), (search["asker"], search["session_id"]))
                self.assertNotIn("log", show)

    def test_hayfind_show_keeps_the_read_of_a_session_search(self):
        sid = log([SHED, BARN], asker="claude-session", session=ONE)
        rc, req, err = self.requests_of(["show", BARN], {"CLAUDE_CODE_SESSION_ID": ONE, "HAYFIND_ASKER": ""})
        self.assertEqual(rc, 0, err)
        self.assertEqual(opens(), [(sid, BARN)])
        rc, req, err = self.requests_of(["show", SHED], {"CLAUDE_CODE_SESSION_ID": "", "HAYFIND_ASKER": ""})
        self.assertEqual(rc, 0, err)
        self.assertEqual(opens(), [(sid, BARN)])                  # the terminal's own read: no session search

    def mcp_read(self, srv, doc_id):
        return srv.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                           "params": {"name": "read", "arguments": {"id": doc_id}}})

    def test_the_mcp_read_sends_its_asker_no_session_and_log_as_its_search(self):
        seen = []

        def fake(op, timeout_s=150, spawn=True, **fields):
            seen.append(dict(fields, op=op))
            if op == "search":
                return {"ok": True, "search_id": 7, "mode_used": "fast", "notes": [],
                        "results": [{"rank": 1, "doc_id": SHED, "source": "file", "title": "shed.md",
                                     "date": "2026-05-10", "path": "yard/shed.md", "snippet": "the heron lantern",
                                     "state": "live", "flags": []}]}
            return {"ok": True, "doc": {"doc_id": SHED, "source": "file", "title": "shed.md", "date": "2026-05-10",
                                        "date_last": "2026-05-10", "path": "yard/shed.md", "state": "live",
                                        "extra": {}, "n_chunks": 1, "tags": [], "flags": [],
                                        "chunks": [{"seq": 0, "date": "2026-05-10", "text": "The heron lantern.",
                                                    "redactions": 0}]}}

        cases = ((True, None, True), (False, None, False), (True, "no owner", False))
        for log_on, no_owner, want in cases:
            with self.subTest(log=log_on, no_owner=no_owner):
                del seen[:]
                srv = MCP.Server(asker="claude-desktop", log=log_on, err=io.StringIO())
                patches = [mock.patch.object(client, "request", fake)]
                if no_owner:
                    patches.append(mock.patch.object(CS, "owner_initiator", lambda: None))
                with contextlib.ExitStack() as stack:
                    for p in patches:
                        stack.enter_context(p)
                    r = srv.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                    "params": {"name": "search", "arguments": {"query": "heron lantern"}}})
                    self.assertFalse(r["result"].get("isError"), r)
                    r = self.mcp_read(srv, SHED)
                    self.assertFalse(r["result"].get("isError"), r)
                search, show = seen
                self.assertEqual((show["op"], show["doc_id"]), ("show", SHED))
                self.assertEqual((show["asker"], show["session_id"], show["log"]),
                                 (search["asker"], search["session_id"], search["log"]))
                self.assertEqual((show["asker"], show["session_id"], show["log"]), ("claude-desktop", None, want))

    def test_the_mcp_read_is_kept_with_the_apps_search(self):
        sid = log([SHED], asker="claude-desktop")
        with inproc_server():
            r = self.mcp_read(MCP.Server(asker="claude-desktop", log=False, err=io.StringIO()), SHED)
            self.assertFalse(r["result"].get("isError"), r)
            self.assertEqual(opens(), [])                         # --no-log keeps nothing
            r = self.mcp_read(MCP.Server(asker="claude-desktop", log=True, err=io.StringIO()), SHED)
            self.assertFalse(r["result"].get("isError"), r)
        self.assertEqual(opens(), [(sid, SHED)])


if __name__ == "__main__":
    unittest.main()
