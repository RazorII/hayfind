"""_error_text_checks.py: what an error may say in a log (the server's, the job's, the event log) and in the search
server's answer, which test_s_error_text (/usr/bin/python3) and test_v_error_text (the venv) both run.

sqlite repeats values in some of its errors: a title or a whole chunk that isn't UTF-8, or a piece of the query. A log
is what people paste when they ask for help, so none of that may get there (common.error_text, common.print_error).
And client.request tells an answer it can't read from a server that doesn't answer (client.AnswerError). Every text
here is invented.

stdlib only; runs on /usr/bin/python3 3.9 and the venv.
"""
from __future__ import annotations

import collections
import contextlib
import io
import os
import socket
import sqlite3
import tempfile
import threading
from types import SimpleNamespace
from unittest import mock

from _harness import require_temp_home      # noqa: E402

require_temp_home("the server's error checks")

from hayfind import client                  # noqa: E402
from hayfind import common as C             # noqa: E402
from hayfind import server as V             # noqa: E402


def failing(sql, *args):
    """The error sqlite itself gives for `sql`, over a full-text table and a title that isn't text."""
    db = sqlite3.connect(":memory:")
    try:
        db.execute("CREATE VIRTUAL TABLE f USING fts5(t)")
        db.execute("INSERT INTO f VALUES ('a')")
        db.execute("CREATE TABLE d(title TEXT)")
        db.execute("INSERT INTO d VALUES (CAST(? AS TEXT))", (b"periwinkle ledger " + bytes([255]),))
        db.execute(sql, args).fetchall()
    except sqlite3.Error as e:
        return e
    finally:
        db.close()
    raise AssertionError("sqlite took %s" % sql)


MATCH = "SELECT * FROM f WHERE f MATCH ?"
REPEATS = (("SELECT title FROM d",), (MATCH, "periwinkle:x"), (MATCH, "NEAR(a, periwinkle)"),
           (MATCH, "*periwinkle"), ("SELECT json_extract('{}', ?)", "periwinkle"),
           ("SELECT 'a' periwinkle periwinkle",))


class ErrorTextChecks(object):
    def test_an_error_of_sqlites_is_cut_before_the_value(self):
        for args in REPEATS:
            e = failing(*args)
            with self.subTest(e=str(e)[:40]):
                self.assertIn("periwinkle", str(e), "sqlite doesn't repeat it any more")
                said = C.error_text(e)
                self.assertTrue(said.startswith("OperationalError"), said)
                self.assertNotIn("periwinkle", said)
        self.assertEqual(C.error_text(failing("SELECT title FROM d")),
                         "OperationalError: Could not decode to UTF-8 column 'title'")
        self.assertEqual(C.error_text(sqlite3.OperationalError("malformed MATCH expression: [periwinkle]")),
                         "OperationalError: malformed MATCH expression: ")
        # what an older sqlite (macOS 15's) says for a JSON path
        self.assertEqual(C.error_text(sqlite3.OperationalError("JSON path error near 'periwinkle'")),
                         "OperationalError: JSON path error")

    def test_any_other_error_is_whole(self):
        for e, want in ((OSError(28, "No space left on device"), "OSError: [Errno 28] No space left on device"),
                        (sqlite3.DatabaseError("database disk image is malformed"),
                         "DatabaseError: database disk image is malformed"),
                        (sqlite3.OperationalError("no such table: fts"), "OperationalError: no such table: fts"),
                        (KeyError("rowid"), "KeyError: 'rowid'")):
            with self.subTest(want=want):
                self.assertEqual(C.error_text(e), want)

    def test_a_failed_request_leaves_the_value_nowhere(self):
        events, err = [], io.StringIO()

        def read_title():
            try:
                raise failing("SELECT title FROM d")
            except sqlite3.Error as e:
                raise RuntimeError("the search failed") from e

        for chained in (True, False):
            with self.subTest(chained=chained), contextlib.redirect_stderr(err), \
                    mock.patch.object(C, "log_event", lambda kind, **kw: events.append((kind, kw))):
                try:
                    read_title()
                except RuntimeError as e:
                    got = V.Server._internal("search", e if chained else e.__cause__)
            self.assertEqual((got["ok"], got["error"]), (False, "internal"))
            self.assertNotIn("periwinkle", repr(got) + repr(events) + err.getvalue())
        self.assertEqual(got["detail"], "OperationalError: Could not decode to UTF-8 column 'title'")
        self.assertEqual([kind for kind, _ in events], ["server_error"] * 2)
        log = err.getvalue()
        for want in ("in read_title", "RuntimeError: the search failed", "Could not decode to UTF-8 column 'title'\n"):
            self.assertIn(want, log)
        self.assertLess(log.index("Could not decode"), log.index("RuntimeError"), "the cause comes first")

    def test_errors_that_name_each_other_end(self):
        a, b = ValueError("one"), ValueError("two")
        a.__context__, b.__context__ = b, a
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            C.print_error(a)
        self.assertEqual(err.getvalue().count("Traceback"), 2)


class LogChecks(object):
    """The commands the job runs, and the event log: a value that isn't UTF-8 makes sqlite repeat it."""

    @contextlib.contextmanager
    def logs(self):
        """What was printed on stderr and noted in the event log meanwhile, which must not name the value."""
        events, err = [], io.StringIO()
        with contextlib.redirect_stderr(err), \
                mock.patch.object(C, "log_event", lambda kind, **kw: events.append((kind, kw))):
            got = SimpleNamespace(events=events, err=err)
            yield got
        self.assertNotIn("periwinkle", err.getvalue() + repr(events))
        self.assertIn("Could not decode to UTF-8 column 'title'", err.getvalue() + repr(events))

    def fails(self, *a, **kw):
        raise failing("SELECT title FROM d")

    def test_a_command_the_job_runs(self):
        from hayfind import cli, derived, removal, replay
        for name in ("collect", "fetch", "report"):
            with self.subTest(name=name), self.logs() as got, \
                    mock.patch("hayfind.%s.main" % name, self.fails):
                self.assertEqual(cli.passthrough("hayfind." + name, []), 1)
                self.assertIn("in passthrough", got.err.getvalue(), "the traceback stays")
        with self.logs() as got, mock.patch.object(replay, "run", self.fails):
            self.assertEqual(replay.main(["run"]), 1)
            self.assertIn("in main", got.err.getvalue())
        with self.logs() as got, mock.patch.object(removal, "tidy", self.fails):
            self.assertEqual(removal.main(["tidy"]), 1)
            self.assertIn("in main", got.err.getvalue())
        with self.logs(), mock.patch.object(derived, "status", self.fails):
            self.assertEqual(derived.main(["status"]), 1)

    def test_the_embed_steps_bookkeeping(self):
        from hayfind import embed
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        r = SimpleNamespace(key="k", vdb=db, ix=None, emb=None, reason=None, perf={"chunks": 0})
        with self.logs() as got, mock.patch.object(embed, "state_set", self.fails), \
                mock.patch.object(embed.M, "mps_flush", lambda: None):
            embed._cleanup(r, mock.Mock(), 0)
            self.assertIn("in _cleanup", got.err.getvalue())

    def test_a_plug_in_and_an_alert(self):
        from hayfind import collect, fetch, notify
        route = SimpleNamespace(name="r", fetch=self.fails)
        said = []
        run = SimpleNamespace(route_take=lambda r: True, engine_error=said.append)
        with self.logs() as got:
            with mock.patch.object(fetch, "pieces", lambda: SimpleNamespace(route=lambda kind: route)):
                fetch.run_route(run, {}, "r", None)
            self.assertEqual(said, ["route r: OperationalError: Could not decode to UTF-8 column 'title'"])
            with mock.patch.object(notify, "alert", self.fails):
                collect._alert("k", "s", "b")
            with mock.patch.object(C, "open_index", self.fails):
                self.assertIsNone(collect._readonly_index())
            with mock.patch.object(collect.S, "spec", lambda s: SimpleNamespace(probe=self.fails)), \
                    mock.patch.object(collect.S, "is_builtin", lambda s: False):
                self.assertEqual(collect.access_probe(["plug"]), {"plug": "denied"})
            self.assertEqual([k for k, _ in got.events], ["alert", "alert-failed", "ctx-db-failed", "probe-error",
                                                          "access"])

    def test_the_index_clean_up_and_a_producers_note(self):
        from hayfind import derived, removal
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.execute("CREATE TABLE to_clean(what TEXT)")
        db.execute("CREATE TABLE doc_producer(doc_id TEXT, producer_key TEXT)")
        with self.logs() as got, mock.patch.object(removal, "due", lambda db: "full"), \
                mock.patch.object(removal, "owed", lambda db: "full"), \
                mock.patch.object(removal, "_clean_files", lambda db: None), \
                mock.patch.object(removal, "_room", lambda size: True), \
                mock.patch.object(removal, "_whole", self.fails):
            self.assertEqual(removal.clean(db), "busy")
            self.assertEqual([k for k, _ in got.events], ["clean-up-waits"])
        with self.logs() as got, mock.patch.object(derived, "take", lambda *a: ("pdf", {"tool": "t"})), \
                mock.patch.object(derived, "producer_key", lambda p: "a key of this test's"), \
                mock.patch.object(derived, "note", self.fails):
            derived.record(db, SimpleNamespace(doc_id="d", content_hash="h"))
            self.assertEqual([k for k, _ in got.events], ["producer-note-failed"])

    def test_a_note_and_a_reminder_that_arent_utf8(self):
        from hayfind.readers import apple
        folder = tempfile.mkdtemp(dir=str(C.HOME.parent))
        path = os.path.join(folder, "Data-12345678.sqlite")
        db = sqlite3.connect(path)
        bad = b"periwinkle ledger " + bytes([255])
        db.execute("CREATE TABLE ZICCLOUDSYNCINGOBJECT(Z_PK INTEGER, ZTITLE2 TEXT)")
        db.execute("INSERT INTO ZICCLOUDSYNCINGOBJECT VALUES (1, CAST(? AS TEXT))", (bad,))
        db.execute("CREATE TABLE ZREMCDREMINDER(Z_PK INTEGER, ZTITLE TEXT)")
        db.execute("INSERT INTO ZREMCDREMINDER VALUES (1, CAST(? AS TEXT))", (bad,))
        db.commit()
        db.close()
        ctx = SimpleNamespace(known={}, stats=collections.Counter(), unlisted=(), deadline=None, limit=None, evicted_dirs=set(),
                              incomplete=set())
        events = []
        with mock.patch.object(C, "log_event", lambda kind, **kw: events.append((kind, kw))), \
                mock.patch.object(apple, "_notes_excluded", lambda *a: False), \
                mock.patch.object(apple, "notes_source", lambda: path), \
                mock.patch.object(apple, "copy_store", lambda *a, **kw: path), \
                mock.patch.object(apple, "_incomplete", lambda *a: None), \
                mock.patch.object(apple, "_rem_stores", lambda ctx: [(path, os.stat(path))]), \
                mock.patch.object(apple.G, "rules_of", lambda ctx: None):
            self.assertEqual(list(apple._notes(ctx)) + list(apple._reminders(ctx)), [])
        self.assertEqual([(k, kw["source"]) for k, kw in events],
                         [("store-read-failed", "note"), ("store-read-failed", "reminder")])
        for _, kw in events:
            self.assertRegex(kw["error"], "^Could not decode to UTF-8 column '[^']*'$")


class AnswerChecks(object):
    def ask(self, line):
        """client.request with a server that answers `line`."""
        ours, theirs = socket.socketpair()
        self.addCleanup(theirs.close)

        def serve():
            theirs.recv(65536)
            theirs.sendall(line + b"\n")

        t = threading.Thread(target=serve)
        t.start()
        self.addCleanup(t.join)
        with mock.patch.object(client, "ensure_server", lambda timeout_s, spawn: ours):
            return client.request("search", timeout_s=10, spawn=False, query="a")

    def test_an_answer_that_isnt_a_json_object_has_an_error_of_its_own(self):
        for line in (b"<html>periwinkle</html>", b"", b"[]", b"null", b"7", b'"periwinkle"', b"\xff",
                     b"[" * 200000):
            with self.subTest(line=line[:20]):
                with self.assertRaises(client.AnswerError) as got:
                    self.ask(line)
                self.assertIsInstance(got.exception, client.ServerError)
                self.assertNotIn("periwinkle", str(got.exception))
        self.assertEqual(self.ask(b'{"ok": true}')["ok"], True)
        with self.assertRaises(client.ProtocolError):
            self.ask(b'{"ok": false, "error": "protocol"}')
