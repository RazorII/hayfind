"""test_v_search_in_log.py: replay says which folders a search kept to, and survives a scope row that is no scope.

    scripts/run-tests.sh test_v_search_in_log

Uses test_v_replay's stubbed models and its small index (no real model, state or network).
"""
from __future__ import annotations

import json
import unittest
from pathlib import Path
from unittest import mock

from _harness import require_temp_home   # noqa: E402

require_temp_home("test_v_search_in_log")

import test_v_replay as RP               # noqa: E402  (its stubs, temp tree and index)
from hayfind import common as C          # noqa: E402
from hayfind import searchlog            # noqa: E402
from hayfind import server               # noqa: E402
import numpy as np                       # noqa: E402

ROOT_THEN = "/Users/example/Then"


class ReplayLine(RP.Base):
    def logged(self, scope_text, query="zebra crossing guide"):
        sid = self.search(query, ["file:old.md"])
        db = searchlog.open_log()
        with db:
            db.execute("UPDATE searches SET scope=? WHERE search_id=?", (scope_text, sid))
        db.close()
        return sid

    def lines(self):
        rc, out = self.run_replay()
        self.assertEqual(rc, 0, out)
        return [x for x in out.splitlines() if "keeps to" in x], out

    def test_the_folders_are_said_as_history_says_them(self):
        s1 = self.logged(json.dumps({"sources": ["file"], "paths": ["Shared", "/x/Other Dir"],
                                     "first_root": ROOT_THEN}))
        with mock.patch.object(C, "FIRST_ROOT", Path("/Users/example/Now")):
            got, out = self.lines()
        self.assertEqual(got, ["replay: search %d keeps to --in %s/Shared --in '/x/Other Dir'" % (s1, ROOT_THEN)])

    def test_a_row_without_a_first_root_shows_the_folder_as_logged(self):
        s1 = self.logged(json.dumps({"sources": ["file"], "paths": ["Shared"]}))
        got, out = self.lines()
        self.assertEqual(got, ["replay: search %d keeps to --in Shared" % s1])

    def test_a_folder_and_a_missing_answer_with_control_characters_print_as_history_prints_them(self):
        evil = "Sh\x1b[31mared\u202e"
        s1 = self.logged(json.dumps({"sources": ["file"], "paths": [evil]}))
        s2 = self.search("zebra crossing other", ["file:gone\x1b]0;x\x07\u202e.md"])
        got, out = self.lines()
        for ch in out:
            self.assertFalse(ord(ch) < 32 and ch not in "\n\t" or ord(ch) == 127 or ch == "\u202e", repr(out))
        self.assertEqual(got, ["replay: search %d keeps to --in 'Sh[31mared\\u202e'" % s1])
        self.assertIn("replay: search %d dropped: its answer file:gone]0;x\\u202e.md is no longer indexed" % s2, out)

    def test_no_folder_no_line(self):
        self.logged(json.dumps({"sources": ["file"]}))
        self.assertEqual(self.lines()[0], [])

    def test_a_scope_row_that_is_no_scope_replays_as_for_no_folders(self):
        for text in ("null", "[]", "[1]", '{"paths": null}', '{"paths": "abc"}', '{"paths": ["a", 1]}'):
            RP.wipe_home()
            self.setUp()
            sid = self.logged(text)
            got, out = self.lines()
            want = ["replay: search %d keeps to --in a" % sid] if text == '{"paths": ["a", 1]}' else []
            self.assertEqual(got, want, text)


class ByMeaningLogsTheFoldersAsAsked(RP.Base):
    """op_search's own log row (not the exact one's) keeps the folders as asked, with no first root."""

    def test_the_log_row_keeps_the_folders_as_asked_and_no_first_root(self):
        srv = server.Server("bind", None, None, 600, 5, 0, 0)
        mx = mock.Mock(coverage=1.0, index_gen="3", vec_gen="1")
        mx.top.return_value = ([], [])
        srv.mx, srv.emb = mx, mock.Mock()
        srv.emb.encode_queries.return_value = np.zeros((1, 4), dtype=np.float32)
        asked = ["/Users/example/Then/Shared/"]
        with mock.patch.object(srv, "ensure_embedder", return_value=None), \
                mock.patch.object(srv, "ensure_matrix", return_value=None), \
                mock.patch.object(C, "FIRST_ROOT", Path(ROOT_THEN)):
            for mode in ("fast", "full"):
                r = srv.op_search({"query": "zebra crossing guide", "mode": mode, "initiator": "unknown",
                                   "scope": {"sources": ["file"], "paths": asked}}, forms=["Shared"])
                self.assertTrue(r["ok"], r)
                self.assertEqual(r["paths"], asked, mode)
                self.assertIsNotNone(r["search_id"], r)
                seen = mx.mask.call_args[0][0]
                self.assertEqual(seen.paths, ["Shared"], mode)               # the mask gets the forms
                db = searchlog.open_log(readonly=True)
                try:
                    text = db.execute("SELECT scope FROM searches WHERE search_id=?", (r["search_id"],)).fetchone()[0]
                finally:
                    db.close()
                self.assertEqual(json.loads(text)["paths"], asked, mode)
                self.assertNotIn("first_root", json.loads(text), mode)

    def test_folders_nobody_resolved_are_refused_not_masked(self):
        srv = server.Server("bind", None, None, 600, 5, 0, 0)
        mx = mock.Mock(coverage=1.0, index_gen="3", vec_gen="1")
        srv.mx, srv.emb = mx, mock.Mock()
        r = srv.op_search({"query": "zebra", "mode": "fast", "scope": {"paths": ["/Users/example/Then/Shared"]},
                           "forms": ["."]})
        self.assertEqual((r["ok"], r["error"]), (False, "refused"), r)
        mx.mask.assert_not_called()


if __name__ == "__main__":
    unittest.main()
