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


if __name__ == "__main__":
    unittest.main()
