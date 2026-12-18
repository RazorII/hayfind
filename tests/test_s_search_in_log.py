"""test_s_search_in_log.py: what `search --in` leaves in the search log and how it is read back, on the standard library.

    scripts/run-tests.sh test_s_search_in_log

The command line's note and exit when an older server ignores --in, the first root recorded with the search (so
history joins a relative folder to the root of that day, not today's), the one formatter history and replay
share, and the readers of a scope row that holds something other than an object. Replay's own line is in
test_v_search_in_log.

Standard library only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from _harness import require_temp_home   # noqa: E402

require_temp_home("test_s_search_in_log")

from hayfind import common as C             # noqa: E402
from hayfind import client, cmd_history, cmd_search, server, searchlog   # noqa: E402
from hayfind import cli                     # noqa: E402

ROOT_THEN = "/Users/example/Then"
ROOT_NOW = "/Users/example/Now"


class TestOlderServerWait(unittest.TestCase):
    OLD = {"ok": True, "results": [{"doc_id": "file:x"}], "notes": [], "mode_used": "fast"}

    def setUp(self):
        self.base = Path(os.path.realpath(tempfile.mkdtemp(prefix="hf-inlog-", dir="/tmp")))
        self.addCleanup(shutil.rmtree, str(self.base), True)
        (self.base / "one" / "Shared").mkdir(parents=True)
        idx = C.P.index_db
        if not idx.exists():
            idx.parent.mkdir(parents=True, exist_ok=True)
            idx.write_bytes(b"")
            self.addCleanup(lambda: idx.unlink() if idx.exists() else None)
        for p in (mock.patch.object(C, "ROOT_PATHS", (self.base / "one",)),
                  mock.patch.object(C, "FIRST_ROOT", self.base / "one")):
            p.start()
            self.addCleanup(p.stop)

    def search(self, answers, gone_returns):
        asked, waited = [], []
        handlers = {}
        a = cli.parser(handlers).parse_args(["search", "quokka", "--no-log", "--in", str(self.base / "one" / "Shared")])
        out, err = io.StringIO(), io.StringIO()

        def request(op, **kw):
            asked.append(op)
            return dict(answers[len(asked) - 1])

        def gone(*x, **k):
            waited.append((x, k, err.getvalue()))
            return gone_returns
        with mock.patch.object(client, "request", request), mock.patch.object(client, "wait_server_gone", gone), \
                mock.patch.object(client, "format_results", lambda resp, j: "shown"), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = handlers["search"](a)
        return rc, out.getvalue(), err.getvalue(), asked, waited

    def test_a_server_that_does_not_leave_is_refused_at_once(self):
        rc, out, err, asked, waited = self.search([self.OLD, self.OLD], False)
        self.assertEqual(rc, cmd_search.EXIT_SERVER, err)
        self.assertEqual(len(asked), 1)                      # not asked a second time
        self.assertEqual(len(waited), 1)
        self.assertIn("the running server doesn't apply --in: rerun; if it repeats, run `hayfind deploy`", err)

    def test_the_wait_is_announced_before_it_starts(self):
        rc, out, err, asked, waited = self.search([self.OLD, self.OLD], False)
        (args, kw, said_before), = waited
        timeout = (list(args) + list(kw.values()))[0]
        self.assertEqual(timeout, client.RETRY_WAIT_S)
        self.assertEqual(said_before.count("older code"), 1, said_before)
        self.assertIn("ignores --in", said_before)
        self.assertIn("waiting up to %d s" % timeout, said_before)

    def test_a_server_that_leaves_is_asked_again(self):
        new = dict(self.OLD, results=[{"doc_id": "file:new"}], paths=[str(self.base / "one" / "Shared")])
        new["paths"] = ["Shared"]
        rc, out, err, asked, waited = self.search([self.OLD, new], True)
        self.assertEqual((rc, len(asked)), (cmd_search.EXIT_OK, 2), err)
        self.assertEqual(err.count("older code"), 1)


class TestFirstRootRecorded(unittest.TestCase):
    def logged(self, paths, first):
        with mock.patch.object(C, "FIRST_ROOT", Path(first)):
            return json.loads(server.logged_scope(C.Scope(sources=["file"], paths=paths)))

    def test_a_relative_folder_records_the_first_root(self):
        self.assertEqual(self.logged(["Shared"], ROOT_THEN)["first_root"], ROOT_THEN)
        self.assertEqual(self.logged([C.IN_FIRST_ROOT], ROOT_THEN)["first_root"], ROOT_THEN)
        self.assertEqual(self.logged(["/x/Other", "Shared"], ROOT_THEN)["first_root"], ROOT_THEN)

    def test_absolute_folders_or_none_record_nothing(self):
        self.assertNotIn("first_root", self.logged(["/x/Other"], ROOT_THEN))
        self.assertNotIn("first_root", self.logged([], ROOT_THEN))

    def test_no_root_is_never_recorded(self):
        self.assertNotIn("first_root", self.logged(["Shared"], str(C.NO_ROOT)))

    def test_the_scope_still_loads_without_the_extra_key(self):
        text = json.dumps({"sources": ["file"], "paths": ["Shared"], "first_root": ROOT_THEN})
        s = C.Scope.from_json(text, row=True)
        self.assertEqual((s.paths, s.sources), (["Shared"], ["file"]))
        self.assertFalse(hasattr(s, "first_root"))

    def test_the_exact_search_logs_it_and_recent_returns_it(self):
        db = C.open_index()
        db.close()
        srv = server.Server("bind", None, None, 600, 5, 0, 0)
        with mock.patch.object(C, "FIRST_ROOT", Path(ROOT_THEN)):
            r = srv.op_search_exact({"query": "quokka", "scope": {"sources": ["file"], "paths": ["Shared"]},
                                     "initiator": "unknown"})
        self.assertTrue(r["ok"], r)
        row = [s for s in searchlog.recent(50) if s["search_id"] == r["search_id"]][0]
        self.assertEqual(row["scope"], {"paths": ["Shared"], "first_root": ROOT_THEN})


class TestHistoryJoin(unittest.TestCase):
    def line(self, scope):
        row = {"search_id": 1, "ts": "2026-01-02T03:04:05+00:00", "mode": "full", "initiator": "owner",
               "query": "quokka", "scope": scope}
        return cmd_history.format_history([row])

    def test_a_relative_folder_joins_the_root_of_that_search(self):
        with mock.patch.object(C, "FIRST_ROOT", Path(ROOT_NOW)):
            text = self.line({"paths": ["Shared", C.IN_FIRST_ROOT, "/x/Other"], "first_root": ROOT_THEN})
        self.assertIn("--in %s/Shared" % ROOT_THEN, text)
        self.assertIn("--in %s " % ROOT_THEN, text + " ")
        self.assertIn("--in /x/Other", text)
        self.assertNotIn(ROOT_NOW, text)

    def test_a_row_without_a_first_root_shows_the_folder_as_logged(self):
        with mock.patch.object(C, "FIRST_ROOT", Path(ROOT_NOW)):
            for scope in ({"paths": ["Shared"]}, {"paths": ["Shared"], "first_root": None}):
                text = self.line(scope)
                self.assertTrue(text.endswith("--in Shared"), text)
                self.assertNotIn(ROOT_NOW, text)

    def test_the_formatter_quotes_for_the_shell(self):
        self.assertEqual(C.in_folder_text("My Docs", ROOT_THEN), "'%s/My Docs'" % ROOT_THEN)
        self.assertEqual(C.in_folder_text("/x/a b"), "'/x/a b'")
        self.assertEqual(C.in_folder_text(C.IN_FIRST_ROOT, ROOT_THEN + "/"), ROOT_THEN)


ODD = ["null", "[]", "[1]", '{"paths": null}', '{"paths": "abc"}', '{"paths": ["a", 1]}']


class TestOddScopeRows(unittest.TestCase):
    """A scope column holding JSON that is not a scope: the readers treat it as no folders and don't raise."""

    def setUp(self):
        db = searchlog.open_log()
        self.addCleanup(db.close)
        self.db = db

    def put(self, scope_text):
        sid = searchlog.record_search({"asker": "cli", "initiator": "unknown", "query": "odd %s" % scope_text, "mode": "full", "scope": "{}", "k": 8}, db=self.db)
        with self.db:
            self.db.execute("UPDATE searches SET scope=? WHERE search_id=?", (scope_text, sid))
            self.db.execute("INSERT INTO outcomes(search_id, ts, outcome, doc_ids, inferred, by) "
                            "VALUES (?, ?, 'used', ?, 0, 'test')", (sid, C.now_iso(), json.dumps(["file:x"])))
        return sid

    def test_recent_gives_folders_only_from_a_string_list(self):
        want = {"null": [], "[]": [], "[1]": [], '{"paths": null}': [], '{"paths": "abc"}': [],
                '{"paths": ["a", 1]}': ["a"]}
        for text in ODD:
            sid = self.put(text)
            row = [s for s in searchlog.recent(1000, db=self.db) if s["search_id"] == sid][0]
            self.assertEqual(row["scope"], {"paths": want[text], "first_root": None}, text)

    def test_history_shows_no_folder_for_a_row_without_paths(self):
        for text in ODD:
            if text == '{"paths": ["a", 1]}':
                continue
            sid = self.put(text)
            row = [s for s in searchlog.recent(1000, db=self.db) if s["search_id"] == sid][0]
            self.assertNotIn("--in", cmd_history.format_history([row]), text)

    def test_found_searches_and_from_json_do_not_raise(self):
        want = {"null": [], "[]": [], "[1]": [], '{"paths": null}': [], '{"paths": "abc"}': [],
                '{"paths": ["a", 1]}': ["a"]}
        for text in ODD:
            sid = self.put(text)
            f = [x for x in searchlog.found_searches(db=self.db) if x["search_id"] == sid][0]
            self.assertIsInstance(f["scope"], dict, text)
            self.assertEqual(C.Scope.from_json(f["scope"], row=True).paths, want[text], text)
            self.assertEqual(C.Scope.from_json(text, row=True).paths, want[text], text)


if __name__ == "__main__":
    unittest.main()
