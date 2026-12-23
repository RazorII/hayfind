"""test_v_search_in_log.py: replay says which folders a search kept to, and survives a scope row that is no scope.

    scripts/run-tests.sh test_v_search_in_log

Uses test_v_replay's stubbed models and its small index (no real model, state or network).
"""
from __future__ import annotations

import contextlib
import json
import os
import shutil
import tempfile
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
    @contextlib.contextmanager
    def roots(self):
        """Today's profile: one root, Now (with a Shared folder); Then is a sibling that is no root."""
        base = Path(os.path.realpath(tempfile.mkdtemp(prefix="hf-replay-", dir="/tmp")))
        self.addCleanup(shutil.rmtree, str(base), True)
        now, then = base / "Now", base / "Then"
        (now / "Shared").mkdir(parents=True)
        then.mkdir()
        with mock.patch.object(C, "ROOT_PATHS", (now,)), mock.patch.object(C, "FIRST_ROOT", now):
            yield now, then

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
        with self.roots() as (now, _):
            (now / "Other Dir").mkdir()
            s1 = self.logged(json.dumps({"sources": ["file"], "paths": [str(now / "Shared"), str(now / "Other Dir")]}))
            got, out = self.lines()
        self.assertEqual(got, ["replay: search %d keeps to --in %s/Shared --in '%s/Other Dir'" % (s1, now, now)])

    def test_a_folder_and_a_missing_answer_with_control_characters_print_as_history_prints_them(self):
        with self.roots() as (now, _):
            evil = str(now / "Sh\x1b[31mared\u202e")
            os.mkdir(evil)
            s1 = self.logged(json.dumps({"sources": ["file"], "paths": [evil]}))
            s2 = self.search("zebra crossing other", ["file:gone\x1b]0;x\x07\u202e.md"])
            got, out = self.lines()
        for ch in out:
            self.assertFalse(ord(ch) < 32 and ch not in "\n\t" or ord(ch) == 127 or ch == "\u202e", repr(out))
        self.assertEqual(got, ["replay: search %d keeps to --in '%s/Sh[31mared\\u202e'" % (s1, now)])
        self.assertIn("replay: search %d dropped: its answer file:gone]0;x\\u202e.md is no longer indexed" % s2, out)

    def test_no_folder_no_line(self):
        self.logged(json.dumps({"sources": ["file"]}))
        self.assertEqual(self.lines()[0], [])

    def test_a_scope_row_that_is_no_object_still_reads_as_no_folders(self):
        for text in ("null", "[]", "[1]", '{"paths": null}'):
            RP.wipe_home()
            self.setUp()
            sid = self.logged(text)
            got, out = self.lines()
            self.assertEqual(got, [], text)
            self.assertNotIn("dropped", out, text)
            self.assertTrue([k for k in self.replays() if k[0] == sid], text)   # replayed, as for no folders

    def test_replay_drops_paths_that_are_no_list_of_strings(self):
        for text in ('{"paths": "abc"}', '{"paths": [1]}', '{"paths": ["/x", 1]}', '{"paths": {"a": 1}}'):
            RP.wipe_home()
            self.setUp()
            sid = self.logged(text)
            got, out = self.lines()
            self.assertEqual(got, [], text)
            self.assertIn("replay: search %d dropped: its --in folder " % sid, out, text)
            self.assertIn("can't be resolved today: ", out, text)
            self.assertEqual([k for k in self.replays() if k[0] == sid], [], text)   # never replayed with no folders

    def test_replay_reads_a_bad_list_in_a_row_as_none_keeping_its_strings(self):
        def candidates(scope):
            RP.wipe_home()
            self.setUp()
            sid = self.logged(json.dumps(scope))
            self.lines()
            got = {k[1]: v["n_cand"] for k, v in self.replays().items() if k[0] == sid}
            self.assertTrue(got, scope)
            return got
        none = candidates({})
        for field, text, some in (("sources", "file", "file"), ("ws", "Home", "Home"),
                                  ("exclude_sessions", "c", RP.SA)):
            for bad in (text, 5, True, {"a": 1}, [1]):
                self.assertEqual(candidates({field: bad}), none, (field, bad))
            self.assertEqual(candidates({field: [some, 3]}), candidates({field: [some]}), field)

    def test_replay_drops_a_logged_relative_folder(self):
        sid = self.logged(json.dumps({"sources": ["file"], "paths": ["Shared"]}))   # a pre-release build's row
        got, out = self.lines()
        self.assertEqual(got, [])
        self.assertIn("replay: search %d dropped: its --in folder Shared can't be resolved today: " % sid, out)
        self.assertEqual([k for k in self.replays() if k[0] == sid], [])

    def test_replay_drops_a_folder_that_does_not_normalise(self):
        sid = self.logged(json.dumps({"sources": ["file"], "paths": ["/x/a\u0000b"]}))
        got, out = self.lines()
        self.assertIn("replay: search %d dropped: its --in folder " % sid, out)
        self.assertEqual([k for k in self.replays() if k[0] == sid], [])

    def test_replay_resolves_against_todays_roots(self):
        with self.roots() as (now, then):
            (then / "Shared").mkdir()
            then_f, now_f = str(then / "Shared"), str(now / "Shared")
            s_then = self.logged(json.dumps({"sources": ["file"], "paths": [then_f]}))
            s_now = self.logged(json.dumps({"sources": ["file"], "paths": [now_f]}), query="zebra crossing other")
            got, out = self.lines()
            self.assertIn("replay: search %d dropped: its --in folder %s can't be resolved today: " % (s_then, then_f),
                          out)
            self.assertEqual(got, ["replay: search %d keeps to --in %s" % (s_now, now_f)])
            self.assertEqual([k for k in self.replays() if k[0] == s_then], [])
            self.assertTrue([k for k in self.replays() if k[0] == s_now])

    def test_the_mask_gets_todays_forms_not_the_folders_asked(self):
        with self.roots() as (now, _):
            db = C.open_index()
            db.execute("UPDATE documents SET path='Shared/old.md' WHERE doc_id='file:old.md'")
            db.execute("UPDATE documents SET path='Elsewhere/new.md' WHERE doc_id='file:new.md'")
            db.commit()
            db.close()
            seen = []
            real = RP.R.Table.mask

            def spy(t, scope, at):
                seen.append(list(scope.paths))
                return real(t, scope, at)
            self.logged(json.dumps({"sources": ["file"], "paths": [str(now / "Shared")]}))
            with mock.patch.object(RP.R.Table, "mask", spy):
                self.lines()
            self.assertEqual(seen, [["Shared"]])

    def test_replay_drops_a_search_whose_folder_is_refused_today(self):
        with self.roots() as (now, _):
            from hayfind import guard
            store = Path(guard.HOME_DIR) / ".ssh"             # the test's own home, never the real one
            if not store.exists():
                (store / "keys").mkdir(parents=True)
                self.addCleanup(shutil.rmtree, str(store), True)
            os.symlink(str(store / "keys") if (store / "keys").exists() else str(store), str(now / "Link"))
            link = str(now / "Link")
            sid = self.logged(json.dumps({"sources": ["file"], "paths": [link]}))
            got, out = self.lines()
        self.assertEqual(got, [])
        self.assertIn("replay: search %d dropped: its --in folder %s can't be resolved today: " % (sid, link), out)
        self.assertEqual([k for k in self.replays() if k[0] == sid], [])

    def test_each_distinct_folder_list_is_resolved_once(self):
        with self.roots() as (now, _):
            from hayfind import infolder
            for q in ("zebra crossing guide", "zebra crossing other", "zebra crossing third"):
                self.logged(json.dumps({"sources": ["file"], "paths": [str(now / "Shared")]}), query=q)
            calls = []
            real = infolder.resolve

            def counting(*a, **k):
                calls.append(a[0])
                return real(*a, **k)
            with mock.patch.object(infolder, "resolve", counting):
                self.lines()
        self.assertEqual(len(calls), 1, calls)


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
