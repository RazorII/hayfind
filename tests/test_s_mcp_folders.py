"""test_s_mcp_folders.py: the search tool's `folders` (hayfind mcp): read, made absolute and normalised, sent as the
scope's `paths`, and the answers to a server that echoes them, one that doesn't, and one that refuses a folder.
The socket is stubbed; nothing here starts a server.

    scripts/run-tests.sh test_s_mcp_folders
"""
from __future__ import annotations

import os
import tempfile
import unicodedata
import unittest
from unittest import mock

from _harness import SRC as _SRC            # noqa: E402,F401  (puts the package on sys.path)
import _mcp_checks as M                     # noqa: E402


def echo(op, fields):
    ans = M.found(M.hit(1, M.SHED))
    if fields["scope"]["paths"]:
        ans["paths"] = fields["scope"]["paths"]
    return ans


MISSING = ("documents may be missing: a root of the profile didn't answer; if it links into a searched folder, its "
           "documents are not in these results: /x/LB")


class TestMcpFolders(M._Base, unittest.TestCase):
    def search(self, folders, fn=echo):
        srv = M.new_server()
        with M.fake_server(fn=fn) as f:
            r = M.call(srv, "search", {"query": "x", "folders": folders})
        return r, f

    def test_folders_go_to_the_scope_normalised(self):
        with tempfile.TemporaryDirectory() as home, mock.patch.dict(os.environ, {"HOME": home}):
            nfd = unicodedata.normalize("NFD", "/a/café")
            r, f = self.search(["~/x/", nfd, "/a/./b//", "//x", "~\n"])
        self.assertFalse(r["result"]["isError"], r)
        self.assertEqual(f.calls[0]["scope"]["paths"],
                         [os.path.join(home, "x"), "/a/café", "/a/b", "/x", home])

    def test_spaces_are_part_of_the_name_as_on_the_command_line(self):
        r, f = self.search(["/a/Plan ", "\t/a/b\r\n"])
        self.assertFalse(r["result"]["isError"], r)
        self.assertEqual(f.calls[0]["scope"]["paths"], ["/a/Plan ", "/a/b"])

    def test_the_note_about_an_unread_root_is_shown_with_results_and_without(self):
        for hits in ((M.hit(1, M.SHED),), ()):
            def answer(op, fields, hits=hits):
                ans = M.found(*hits, notes=[MISSING, "exact: another note"])
                ans["paths"] = fields["scope"]["paths"]
                return ans
            r, _ = self.search(["/a"], answer)
            self.assertIn(MISSING, M.text_of(r), hits)
            self.assertEqual("another note" in M.text_of(r), bool(hits), hits)

    def test_a_relative_folder_is_bad_input(self):
        for bad in ("x", "./x", "~other/x", "", "   ", "a" * 1025, "/a/\ud800"):
            with self.subTest(bad=bad):
                r, f = self.search([bad])
                self.assertTrue(r["result"]["isError"])
                self.assertEqual(f.calls, [])
        r, _ = self.search(["x"])
        self.assertIn("absolute paths or start with ~, such as ~/Documents/project.", M.text_of(r))
        r, f = self.search(5)
        self.assertTrue(r["result"]["isError"])
        self.assertEqual(f.calls, [])

    def test_nine_folders_are_bad_input(self):
        r, f = self.search(["/a%d" % i for i in range(9)])
        self.assertTrue(r["result"]["isError"])
        self.assertEqual(f.calls, [])
        r, f = self.search(["/a%d" % i for i in range(8)])
        self.assertFalse(r["result"]["isError"])
        r, f = self.search(["/a%d" % i for i in range(8)] + ["/a0/"])     # nine sent, eight after dedupe
        self.assertTrue(r["result"]["isError"])
        self.assertEqual(f.calls, [])
        with mock.patch.object(M.MCP.os.path, "normpath", side_effect=AssertionError("normalised")):
            r, f = self.search(["x"] * 100000)                              # refused by its count, unread
        self.assertIn("at most 8 folders", M.text_of(r))

    def test_the_expanded_folder_is_checked_too(self):
        # ~ expands from this process's HOME: a surrogate or an over-long HOME is caught after the expansion.
        for home in ("/tmp/x\udcff", "/" + "h" * 1030):
            with self.subTest(home=home[:12]), mock.patch.dict(os.environ, {"HOME": home}):
                r, f = self.search(["~/plan"])
                self.assertTrue(r["result"]["isError"])
                self.assertEqual(f.calls, [])

    def test_a_string_is_a_list_of_one(self):
        r, f = self.search("/Users/example/plan")
        self.assertFalse(r["result"]["isError"], r)
        self.assertEqual(f.calls[0]["scope"]["paths"], ["/Users/example/plan"])

    def test_duplicates_are_dropped_in_order(self):
        r, f = self.search(["/b", "/a", "/b/", "/a/."])
        self.assertEqual(f.calls[0]["scope"]["paths"], ["/b", "/a"])
        self.assertFalse(r["result"]["isError"], r)

    def test_an_answer_without_the_echo_is_a_server_error_naming_deploy(self):
        r, f = self.search(["/a"], fn=lambda op, fields: M.found(M.hit(1, M.SHED)))
        self.assertTrue(r["result"]["isError"])
        self.assertEqual(M.text_of(r), "hayfind's search server is on older code that ignores folders. Run "
                                       "`hayfind deploy` in Terminal, then ask again.")
        self.assertEqual(len(f.calls), 1)

    def test_an_answer_with_the_echo_is_shown(self):
        r, _ = self.search(["/a"])
        self.assertFalse(r["result"]["isError"], r)
        self.assertIn("Invented title", M.text_of(r))

    def test_refused_becomes_a_sentence(self):
        for detail in ("--in /x is refused: under no root", "--in /x is refused: under no root."):
            with self.subTest(detail=detail):
                r, _ = self.search(["/x"], fn=lambda op, fields: {"ok": False, "error": "refused", "detail": detail})
                self.assertTrue(r["result"]["isError"])
                self.assertEqual(M.text_of(r), "hayfind won't search that folder: --in /x is refused: under no "
                                               "root.")

    def test_the_tool_list_has_folders(self):
        tool = [t for t in M.MCP.tool_list() if t["name"] == "search"][0]
        self.assertEqual(tool["inputSchema"]["properties"]["folders"]["items"],
                         {"type": "string", "minLength": 1, "maxLength": 1024})
        self.assertEqual(tool["inputSchema"]["properties"]["folders"]["maxItems"], 8)
        self.assertIs(tool["inputSchema"]["additionalProperties"], False)
        self.assertIn("folders", tool["description"])

    def test_no_folders_sends_no_paths_or_an_empty_list(self):
        """An empty list: the scope's `paths` field, as it always was (Scope's default)."""
        srv = M.new_server()
        with M.fake_server() as f:
            M.call(srv, "search", {"query": "x"})
            M.call(srv, "search", {"query": "x", "folders": []})
        for c in f.calls:
            self.assertEqual(c["scope"]["paths"], [])


if __name__ == "__main__":
    unittest.main()
