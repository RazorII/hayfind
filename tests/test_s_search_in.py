"""test_s_search_in.py: `hayfind search --in FOLDER`, on the standard library alone.

    scripts/run-tests.sh test_s_search_in

--in keeps the documents whose path is the folder or lies below it, as a mask before ranking (like --ws). Here: the
scope (an old logged one without `paths` still loads), the rule in SQL (exact.scope_sql), the folder the command
line sends (absolute, normalised as text) and the server resolves (in-process: bad-request, refused, the echo, respelling), the
exact search end to end over two roots, and the history line. The vector mask and replay's are in test_v_search_in.

Standard library only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import argparse
import contextlib
import io
import json
import os
import shutil
import signal
import sqlite3
import subprocess
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from _harness import LIBEXEC, require_temp_home   # noqa: E402

require_temp_home("test_s_search_in")

from hayfind import common as C             # noqa: E402
from hayfind import client, cmd_history, cmd_search, exact, infolder, server   # noqa: E402
from hayfind import cli          # noqa: E402
from hayfind import searchlog    # noqa: E402,F401
from hayfind import guard        # noqa: E402
import _query_api_checks as Q    # noqa: E402  (its in-process server, invented index and owner uids)

PY = "/usr/bin/python3"


class TestScope(unittest.TestCase):
    def test_an_old_scope_without_paths_loads_empty(self):
        old = json.dumps({"sources": ["file"], "ws": [], "since": None, "until": None, "exclude_sessions": []})
        self.assertEqual(C.Scope.from_json(old).paths, [])
        self.assertEqual(C.Scope.from_json({}).paths, [])
        self.assertEqual(C.Scope().paths, [])

    def test_paths_round_trip(self):
        s = C.Scope(paths=["Notes/a", "/x/Shared"])
        self.assertEqual(C.Scope.from_json(s.to_json()).paths, ["Notes/a", "/x/Shared"])
        self.assertIn('"paths"', s.to_json())


DOCS = [("file:a.md", "file", "Shared/a.md"), ("file:b.md", "file", "Shared-private/b.md"),
        ("file:c.md", "file", "a_b/c.md"), ("file:d.md", "file", "axb/d.md"),
        ("file:e.md", "file", "50%/e.md"), ("file:f.md", "file", "5000/f.md"),
        ("file:g.md", "file", "back\\slash/g.md"), ("file:h.md", "file", "backXslash/h.md"),
        ("file:/x/Shared/i.md", "file", "/x/Shared/i.md"), ("file:/x/Shared-private/j.md", "file", "/x/Shared-private/j.md"),
        ("file:/x/Shared", "file", "/x/Shared"),
        ("file:k.md", "file", "Året/k.md"), ("file:l.md", "file", "Møter/l.md"),
        ("note:1", "note", ""), ("note:2", "note", None), ("convo:1", "convo", "Shared/a.md")]


def kept(scope):
    db = sqlite3.connect(":memory:")
    db.execute("CREATE TABLE documents (doc_id TEXT, source TEXT, path TEXT)")
    db.executemany("INSERT INTO documents VALUES (?,?,?)", DOCS)
    where, args = exact.scope_sql(scope, known=("note",))
    sql = "SELECT d.doc_id FROM documents d" + (" WHERE " + " AND ".join(where) if where else "")
    return sorted(r[0] for r in db.execute(sql, args))


def under(*folders):
    return kept(C.Scope(sources=["file", "note", "convo"], paths=list(folders)))


class TestScopeSql(unittest.TestCase):
    def test_no_folder_keeps_every_document(self):
        self.assertEqual(len(kept(C.Scope(sources=["file", "note", "convo"]))), len(DOCS))

    def test_a_first_root_folder(self):
        self.assertEqual(under("Shared"), ["file:a.md"])

    def test_a_later_root_folder_and_the_folder_itself(self):
        self.assertEqual(under("/x/Shared"), ["file:/x/Shared", "file:/x/Shared/i.md"])

    def test_a_sibling_with_the_same_prefix_is_not_below(self):
        self.assertNotIn("file:b.md", under("Shared"))
        self.assertNotIn("file:/x/Shared-private/j.md", under("/x/Shared"))

    def test_percent_and_underscore_match_themselves(self):
        self.assertEqual(under("a_b"), ["file:c.md"])
        self.assertEqual(under("50%"), ["file:e.md"])

    def test_a_backslash_matches_itself(self):
        self.assertEqual(under("back\\slash"), ["file:g.md"])

    def test_the_whole_first_root(self):
        got = under(".")
        self.assertIn("file:a.md", got)
        self.assertNotIn("file:/x/Shared/i.md", got)
        self.assertNotIn("note:1", got)
        self.assertNotIn("convo:1", got)

    def test_documents_without_a_path_and_other_sources_are_left_out(self):
        got = under("Shared", "/x/Shared")
        self.assertFalse([d for d in got if d.startswith(("note:", "convo:"))])

    def test_two_folders_give_the_union(self):
        self.assertEqual(under("Shared", "axb"), ["file:a.md", "file:d.md"])

    def test_aring_and_oslash_folders(self):
        self.assertEqual(under("Året"), ["file:k.md"])
        self.assertEqual(under("Møter"), ["file:l.md"])


class TestBuildScope(unittest.TestCase):
    """What the command line sends for --in: absolute, NFC, textually normalised, no repeats; no disk, no guard."""

    def paths(self, *folders):
        handlers = {}
        args = ["search", "quokka"]
        for f in folders:
            args += ["--in", f]
        a = cli.parser(handlers).parse_args(args)
        return cmd_search.build_scope(a)[0].paths

    def test_a_folder_it_cant_send_is_named_as_the_option(self):
        for bad, why in (("/x/a\x00b", "without a NUL"), ("/x/\udc80", "written as UTF-8"),
                         ("/" + "a" * 1024, "at most 1024 characters")):
            with self.assertRaises(ValueError) as cm:
                self.paths(bad)
            self.assertIn("--in takes folders", str(cm.exception))
            self.assertIn(why, str(cm.exception))
            self.assertNotIn("scope.paths", str(cm.exception))

    def test_a_folder_is_made_absolute_and_normalised_as_text(self):
        self.assertEqual(self.paths("/x/Shared/"), ["/x/Shared"])
        self.assertEqual(self.paths("/x/a/../Shared//deep/."), ["/x/Shared/deep"])
        self.assertEqual(self.paths("rel/dir"), [os.path.abspath("rel/dir")])

    def test_tilde_is_expanded_here_never_by_the_server(self):
        with mock.patch.dict(os.environ, {"HOME": "/Users/example"}):
            self.assertEqual(self.paths("~/one/Shared"), ["/Users/example/one/Shared"])

    def test_nfd_is_sent_nfc_and_repeats_are_dropped_in_order(self):
        import unicodedata as U
        self.assertEqual(self.paths("/x/" + U.normalize("NFD", "Året"), "/y", "/x/Året/", "/y"),
                         ["/x/" + U.normalize("NFC", "Året"), "/y"])

    def test_an_empty_or_blank_folder_is_a_usage_error(self):
        for bad in ("", "   "):
            with self.assertRaises(ValueError) as cm:
                self.paths(bad)
            self.assertEqual(str(cm.exception), "--in takes a folder")

    def test_nothing_is_stat_ed(self):
        seen = []
        real = os.stat
        with mock.patch("os.stat", lambda p, *a, **k: seen.append(str(p)) or real(p, *a, **k)):
            self.paths("/Users/example/nowhere/deep")
        self.assertEqual([x for x in seen if "nowhere" in x], [])


class TestOlderServer(unittest.TestCase):
    """A server on older code drops scope.paths and answers over every folder: the command line must not take that
    answer for an --in search."""

    def setUp(self):
        self.base = Path(os.path.realpath(tempfile.mkdtemp(prefix="hf-in-old-", dir="/tmp")))
        self.addCleanup(shutil.rmtree, str(self.base), True)
        (self.base / "one" / "Shared").mkdir(parents=True)
        idx = C.P.index_db
        if not idx.exists():
            idx.parent.mkdir(parents=True, exist_ok=True)
            idx.write_bytes(b"")
            self.addCleanup(lambda: idx.unlink() if idx.exists() else None)
        for p in (mock.patch.object(C, "ROOT_PATHS", (self.base / "one",)), mock.patch.object(C, "FIRST_ROOT", self.base / "one")):
            p.start()
            self.addCleanup(p.stop)

    def search(self, answer, *args):
        handlers = {}
        a = cli.parser(handlers).parse_args(["search", "quokka", "--no-log"] + list(args))
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(client, "request", lambda op, **kw: dict(answer)), \
                mock.patch.object(client, "format_results", lambda resp, j: "shown"), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = handlers["search"](a)
        return rc, out.getvalue(), err.getvalue()

    OLD = {"ok": True, "results": [{"doc_id": "file:x"}], "notes": [], "mode_used": "fast"}

    def test_an_answer_without_the_folders_is_refused(self):
        rc, out, err = self.search(self.OLD, "--in", str(self.base / "one" / "Shared"))
        self.assertEqual(rc, cmd_search.EXIT_SERVER, err)
        self.assertIn("doesn't apply --in", err)
        self.assertNotIn("shown", out)

    def search_twice(self, answers, *args):
        asked, gone = [], []
        handlers = {}
        a = cli.parser(handlers).parse_args(["search", "quokka", "--no-log"] + list(args))
        out, err = io.StringIO(), io.StringIO()

        def request(op, **kw):
            asked.append(op)
            return dict(answers[len(asked) - 1])
        with mock.patch.object(client, "request", request), \
                mock.patch.object(client, "wait_server_gone", lambda *x, **k: gone.append(1) or True), \
                mock.patch.object(client, "format_results", lambda resp, j: "shown %s" % resp["results"][0]["doc_id"]), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = handlers["search"](a)
        return rc, out.getvalue(), err.getvalue(), asked, gone

    def test_a_server_that_answers_on_old_code_once_is_asked_again(self):
        new = dict(self.OLD, results=[{"doc_id": "file:new"}], paths=[str(self.base / "one" / "Shared")])
        rc, out, err, asked, gone = self.search_twice([self.OLD, new], "--in", str(self.base / "one" / "Shared"))
        self.assertEqual(rc, cmd_search.EXIT_OK, err)
        self.assertIn("shown file:new", out)
        self.assertEqual((len(asked), len(gone)), (2, 1))

    def test_a_server_that_still_ignores_the_folders_is_refused_after_one_more_ask(self):
        rc, out, err, asked, gone = self.search_twice([self.OLD, self.OLD], "--in", str(self.base / "one" / "Shared"))
        self.assertEqual(rc, cmd_search.EXIT_SERVER, err)
        self.assertIn("the running server doesn't apply --in: rerun; if it repeats, run `hayfind deploy`", err)
        self.assertNotIn("shown", out)
        self.assertEqual(len(asked), 2)

    def test_after_the_wait_an_error_answer_keeps_its_own_exit_code(self):
        folder = str(self.base / "one" / "Shared")
        for second, code in (({"ok": False, "error": "refused", "detail": "--in /x is refused: not a root"},
                              cmd_search.EXIT_REFUSED),
                             ({"ok": False, "error": "bad-request", "detail": "scope.paths takes absolute folders"},
                              cmd_search.EXIT_USAGE),
                             ({"ok": False, "error": "internal", "detail": "boom"}, cmd_search.EXIT_SERVER)):
            rc, out, err, asked, gone = self.search_twice([self.OLD, second], "--in", folder)
            self.assertEqual(rc, code, (second, err))
            self.assertIn(second["detail"], err)
            self.assertEqual(len(asked), 2)

    def test_an_answer_with_other_folders_is_refused_too(self):
        rc, out, err = self.search(dict(self.OLD, paths=[]), "--in", str(self.base / "one" / "Shared"))
        self.assertEqual(rc, cmd_search.EXIT_SERVER, err)

    def test_an_answer_confirming_the_folders_is_shown(self):
        rc, out, err = self.search(dict(self.OLD, paths=[str(self.base / "one" / "Shared")]), "--in", str(self.base / "one" / "Shared"))
        self.assertEqual((rc, out.strip()), (cmd_search.EXIT_OK, "shown"), err)

    def test_without_in_the_confirmation_is_not_needed(self):
        rc, out, err = self.search(self.OLD)
        self.assertEqual((rc, out.strip()), (cmd_search.EXIT_OK, "shown"), err)


class TestServerChecksPaths(unittest.TestCase):
    def setUp(self):
        self.srv = server.Server("bind", None, None, 600, 5, 0, 0)

    def check(self, paths):
        req = {"v": 1, "op": "search", "query": "q", "scope": {"paths": paths}}
        return self.srv._check_scope(req), req

    def test_a_string_is_refused(self):
        err, _ = self.check("a.b")
        self.assertEqual((err["ok"], err["error"]), (False, "bad-request"))
        self.assertIn("scope.paths is a list of folders", err["detail"])

    def test_an_empty_or_non_string_folder_is_refused(self):
        for bad in ([""], ["Shared", ""], [1], [None], {"a": 1}):
            err, _ = self.check(bad)
            self.assertEqual(err and err["error"], "bad-request", bad)

    def test_the_folders_are_made_nfc(self):
        import unicodedata as U
        err, req = self.check(["/x/" + U.normalize("NFD", "Året"), "/x/Møter"])
        self.assertIsNone(err)
        self.assertEqual(req["scope"]["paths"], ["/x/" + U.normalize("NFC", "Året"), "/x/Møter"])

    def test_a_folder_over_1024_characters_is_refused(self):
        err, _ = self.check(["/" + "a" * 1024])
        self.assertEqual(err and err["error"], "bad-request")
        self.assertIn("1024", err["detail"])
        err, _ = self.check(["/" + "a" * 1023])
        self.assertIsNone(err)

    def test_a_folder_that_nfc_makes_longer_than_1024_is_refused(self):
        import unicodedata as U
        grows = "/" + "\u0958" * 1023                   # 1024 as sent; NFC splits each letter in two
        self.assertGreater(len(U.normalize("NFC", grows)), 1024)
        err, _ = self.check([grows])
        self.assertEqual(err and err["error"], "bad-request")
        self.assertIn("1024", err["detail"])

    def test_more_than_8192_characters_in_all_are_refused(self):
        err, _ = self.check(["/%d" % i + "a" * 1000 for i in range(9)])
        self.assertEqual(err and err["error"], "bad-request")
        self.assertIn("8192", err["detail"])
        err, _ = self.check(["/%d" % i + "a" * 1000 for i in range(8)])
        self.assertIsNone(err)

    def test_a_folder_named_with_spaces_only_below_the_root_is_accepted(self):
        err, req = self.check(["/  "])
        self.assertIsNone(err)
        self.assertEqual(req["scope"]["paths"], ["/  "])

    def test_the_folders_are_kept_as_sent_not_normalised(self):
        err, req = self.check(["/x/Shared/", "/x/a/../b"])
        self.assertIsNone(err)
        self.assertEqual(req["scope"]["paths"], ["/x/Shared/", "/x/a/../b"])

    def test_a_scope_sent_as_a_json_string_is_checked_too(self):
        import unicodedata as U
        req = {"op": "search", "scope": json.dumps({"paths": [""]})}
        self.assertEqual(self.srv._check_scope(req)["error"], "bad-request")
        req = {"op": "search", "scope": json.dumps({"paths": ["/x/" + U.normalize("NFD", "Året")]})}
        self.assertIsNone(self.srv._check_scope(req))
        self.assertEqual(req["scope"], {"paths": ["/x/" + U.normalize("NFC", "Året")]})
        for bad in ("[1]", "3", "not json", '"x"', "null"):
            self.assertEqual(self.srv._check_scope({"scope": bad})["error"], "bad-request", bad)
        self.assertEqual(self.srv._check_scope({"scope": b'{"paths": [""]}'})["error"], "bad-request")

    def test_a_scope_without_paths_or_with_none_passes(self):
        for scope in ({}, {"paths": []}, {"paths": None}, None):
            self.assertIsNone(self.srv._check_scope({"scope": scope}))
        self.assertIsNone(self.srv._check_scope({}))

    def test_a_scope_that_is_no_object_is_refused_never_read_as_every_source(self):
        for bad in ([1], ["file"], 5, True, False, 0, [], 1.5):
            err = self.srv._check_scope({"scope": bad})
            self.assertEqual(err and err["error"], "bad-request", bad)
            self.assertIn("scope is a JSON object", err["detail"], bad)

    def test_the_search_ops_answer_bad_request_for_such_a_scope(self):
        for bad in ([1], ["file"], 5, True, []):
            for mode in ("exact", "full", "fast"):
                r = self.srv._search({"v": 1, "op": "search", "query": "q", "mode": mode, "scope": bad})
                self.assertEqual((r["ok"], r.get("error")), (False, "bad-request"), (bad, mode))


LIST_DETAILS = {"sources": "scope.sources is a list of names", "ws": "scope.ws is a list of tags",
                "tags": "scope.tags is a list of tags", "exclude_sessions": "scope.exclude_sessions is a list of sessions"}
NO_LISTS = ("Home", "", 5, 0, 1.5, True, False, {}, {"a": 1}, [1], ["file", None], [["file"]])


class TestServerChecksLists(unittest.TestCase):
    """sources, ws (or tags) and exclude_sessions are lists of strings: never a string read letter by letter."""

    def setUp(self):
        self.srv = server.Server("bind", None, None, 600, 5, 0, 0)

    def test_what_is_no_list_of_strings_is_refused(self):
        for field, detail in LIST_DETAILS.items():
            for bad in NO_LISTS:
                for scope in ({field: bad}, json.dumps({field: bad})):
                    err = self.srv._check_scope({"scope": scope})
                    self.assertEqual(err, {"ok": False, "error": "bad-request", "detail": detail}, (field, bad))

    def test_null_empty_and_missing_mean_none(self):
        for field in LIST_DETAILS:
            for scope in ({field: None}, {field: []}, {}):
                self.assertIsNone(self.srv._check_scope({"scope": scope}), scope)
                self.assertIsNone(self.srv._check_scope({"scope": json.dumps(scope)}), scope)

    def test_a_ws_string_beside_the_same_tags_is_refused(self):
        err = self.srv._check_scope({"scope": {"tags": ["garden"], "ws": "garden"}})
        self.assertEqual(err and err["detail"], LIST_DETAILS["ws"])

    def test_the_search_ops_answer_bad_request(self):
        for field in ("sources", "ws", "exclude_sessions"):
            for mode in ("exact", "full", "fast"):
                r = self.srv._search({"v": 1, "op": "search", "query": "q", "mode": mode, "scope": {field: "abc"}})
                self.assertEqual(r, {"ok": False, "error": "bad-request", "detail": LIST_DETAILS[field]},
                                 (field, mode))


class TestServerReadsTheIndexPaths(unittest.TestCase):
    """The server spells the folders from the paths the index holds: an index with no tables yet holds none, but
    any other failure to read them (a lock held past the timeout, an I/O error) is an error, never a search whose
    folders keep the spelling as typed and silently find nothing."""

    def setUp(self):
        self.base = Path(os.path.realpath(tempfile.mkdtemp(prefix="hf-in-idx-", dir="/tmp")))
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
        self.srv = server.Server("bind", None, None, 600, 5, 0, 0)
        self.req = {"scope": {"paths": [str(self.base / "one" / "Shared")]}}

    def failing_index(self, message):
        class DB:
            def execute(self, *a, **k):
                raise sqlite3.OperationalError(message)

            def close(self):
                pass
        return mock.patch.object(C, "open_index", lambda *a, **k: DB())

    def test_an_index_with_no_tables_holds_no_paths(self):
        with self.failing_index("no such table: documents"):
            forms, refused = self.srv._resolve_folders(self.req)
        self.assertEqual((forms, refused), (["Shared"], None))

    def test_a_locked_or_failing_index_is_an_error_not_a_search_by_the_typed_spelling(self):
        for message in ("database is locked", "disk I/O error"):
            with self.failing_index(message), self.assertRaises(sqlite3.OperationalError):
                self.srv._resolve_folders(self.req)


class TestTheCommandLineNeverJudgesTheFolder(unittest.TestCase):
    """The command line only sends the folders: no guard call (by name or on the disk) ever names an --in folder
    or anything below it there; the server judges them."""

    def test_no_guard_call_names_the_folder(self):
        base = Path(os.path.realpath(tempfile.mkdtemp(prefix="hf-in-cli-", dir="/tmp")))
        self.addCleanup(shutil.rmtree, str(base), True)
        folder = base / "one" / "Shared"
        folder.mkdir(parents=True)
        idx = C.P.index_db
        if not idx.exists():
            idx.parent.mkdir(parents=True, exist_ok=True)
            idx.write_bytes(b"")
            self.addCleanup(lambda: idx.unlink() if idx.exists() else None)
        seen = []

        def spy(name):
            real = getattr(guard, name)

            def call(p, *a, **k):
                seen.append((name, str(p)))
                return real(p, *a, **k)
            return mock.patch.object(guard, name, call)
        handlers = {}
        a = cli.parser(handlers).parse_args(["search", "quokka", "--no-log", "--exact", "--in", str(folder)])
        answer = {"ok": True, "results": [], "notes": [], "mode_used": "exact", "paths": [str(folder)]}
        with spy("refuse"), spy("refuse_deep"), spy("_resolve"), spy("_listing"), spy("_kept_listing"), \
                spy("_profile_marker"), mock.patch.object(client, "request", lambda op, **kw: dict(answer)), \
                mock.patch.object(client, "format_results", lambda resp, j: ""), \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            rc = handlers["search"](a)
        self.assertEqual(rc, cmd_search.EXIT_NONE)
        named = [(n, p) for n, p in seen if p == str(folder) or p.startswith(str(folder) + "/")]
        self.assertEqual(named, [])


class TestHistoryLine(unittest.TestCase):
    def test_the_folders_are_shown(self):
        row = {"search_id": 1, "ts": "2026-01-02T03:04:05+00:00", "mode": "full", "initiator": "owner",
               "query": "quokka", "scope": {"sources": ["file"], "paths": [str(C.FIRST_ROOT) + "/Shared", "/x/Other"]}}
        text = cmd_history.format_history([row])
        first = str(C.FIRST_ROOT)
        self.assertIn("--in %s/Shared" % first, text)
        self.assertIn("--in /x/Other", text)
        row["scope"] = {"sources": ["file"]}
        self.assertNotIn("--in", cmd_history.format_history([row]))


FILES = {"one/Shared/a.md": "quokka lantern in shared", "one/Shared-private/b.md": "quokka lantern in private",
         "one/a_b/c.md": "quokka lantern underscore", "one/axb/d.md": "quokka lantern other letter",
         "one/50%/e.md": "quokka lantern percent", "one/5000/f.md": "quokka lantern digits",
         "one/back\\slash/g.md": "quokka lantern backslash", "one/backXslash/h.md": "quokka lantern xslash",
         "two/Shared/i.md": "quokka lantern later root", "two/Shared-private/j.md": "quokka lantern later private",
         "one/Året/k.md": "quokka lantern aring", "one/Møter/l.md": "quokka lantern oslash"}


class TestEndToEnd(unittest.TestCase):
    """Exact searches through the command line and the server, two roots, collected once."""

    @classmethod
    def setUpClass(cls):
        cls.base = Path(os.path.realpath(tempfile.mkdtemp(prefix="hf-in-e2e-", dir="/tmp")))
        cls.home, cls.state, cls.gpu, cls.projects = (cls.base / n for n in ("h", "s", "g", "p"))
        for d in (cls.home, cls.state, cls.gpu, cls.projects):
            d.mkdir()
        for rel, text in FILES.items():
            p = cls.base / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text("# Notes on lanterns\n\nThe quokka lantern recipe, %s, uses beeswax and a cotton wick, and "
                         "the wick is trimmed every sunday morning before the lantern is lit.\n" % text, encoding="utf-8")
        cls.one, cls.two = cls.base / "one", cls.base / "two"
        cls.profile = cls.base / "p.json"
        cls.profile.write_text(json.dumps({"contract": "profile", "contract_version": 1, "tier": "exact",
                                           "roots": [str(cls.one), str(cls.two)]}), encoding="utf-8")
        r = cls.cli("collect", "--source", "file", "--json")
        assert r.returncode == 0, r.stdout[-1500:] + r.stderr[-1500:]

    @classmethod
    def tearDownClass(cls):
        try:
            pid = int(json.loads((cls.state / "run" / "server.json").read_text())["pid"])
            os.kill(pid, signal.SIGTERM)
            t0 = time.monotonic()
            while time.monotonic() - t0 < 15:
                os.kill(pid, 0)
                time.sleep(0.1)
            os.kill(pid, signal.SIGKILL)
        except (OSError, ValueError, KeyError, TypeError):
            pass
        shutil.rmtree(str(cls.base), True)

    @classmethod
    def cli(cls, *args):
        env = {k: os.environ[k] for k in ("PATH", "LANG", "TMPDIR") if k in os.environ}
        env.update(HOME=str(cls.home), HAYFIND_HOME=str(cls.state), HAYFIND_PROFILE=str(cls.profile),
                   HAYFIND_PROJECTS=str(cls.projects), HAYFIND_GPU_DIR=str(cls.gpu),
                   HAYFIND_VENV_PYTHON=str(cls.base / "no-venv" / "bin" / "python"), HAYFIND_FAKE_MODELS="1",
                   HAYFIND_NO_AUTODEPLOY="1", HAYFIND_NO_LAUNCHD="1", HAYFIND_DRY_MAIL="1",
                   PYTHONDONTWRITEBYTECODE="1", HAYFIND_FAKE_MEMSIZE_GB="16")
        return subprocess.run([PY, "-I", "-B", str(LIBEXEC / "hayfind")] + list(args), env=env,
                              capture_output=True, text=True, timeout=180)

    def found(self, *folders, mode="--exact"):
        args = ["search", "quokka", "lantern", "-k", "50", "--json", "--no-log", mode]
        for f in folders:
            args += ["--in", f]
        r = self.cli(*args)
        self.assertEqual(r.returncode, 0, r.stdout[-800:] + r.stderr[-800:])
        out = set()
        for x in json.loads(r.stdout)["results"]:
            out.add(x["doc_id"].split(":", 1)[1])
        return out

    def test_no_folder_finds_everything(self):
        self.assertEqual(len(self.found()), len(FILES))

    def test_a_first_root_folder(self):
        self.assertEqual(self.found(str(self.one / "Shared")), {"Shared/a.md"})

    def test_a_later_root_folder(self):
        self.assertEqual(self.found(str(self.two / "Shared")), {str(self.two / "Shared" / "i.md")})

    def test_siblings_are_not_below(self):
        self.assertNotIn("Shared-private/b.md", self.found(str(self.one / "Shared")))
        self.assertEqual(self.found(str(self.two / "Shared-private")), {str(self.two / "Shared-private" / "j.md")})

    def test_percent_and_underscore(self):
        self.assertEqual(self.found(str(self.one / "a_b")), {"a_b/c.md"})
        self.assertEqual(self.found(str(self.one / "50%")), {"50%/e.md"})

    def test_a_backslash(self):
        self.assertEqual(self.found(str(self.one / "back\\slash")), {"back\\slash/g.md"})

    def test_two_folders_and_a_trailing_slash(self):
        got = self.found(str(self.one / "Shared") + "/", str(self.two / "Shared"))
        self.assertEqual(got, {"Shared/a.md", str(self.two / "Shared" / "i.md")})

    def test_the_mask_comes_before_ranking_in_every_mode(self):
        # k=1 on the narrow folder still finds its document, whatever the rest of the index holds.
        r = self.cli("search", "quokka", "lantern", "-k", "1", "--json", "--no-log", "--exact",
                     "--in", str(self.one / "axb"))
        self.assertEqual(json.loads(r.stdout)["results"][0]["doc_id"], "file:axb/d.md")

    def test_aring_and_oslash_folders_and_an_nfd_typed_one(self):
        import unicodedata as U
        self.assertEqual(self.found(str(self.one / "Møter")), {"Møter/l.md"})
        self.assertEqual(self.found(str(self.one / "Året")), {"Året/k.md"})
        self.assertEqual(self.found(str(self.one / U.normalize("NFD", "Året"))), {"Året/k.md"})
        self.assertEqual(self.found(str(self.one / U.normalize("NFD", "Møter"))), {"Møter/l.md"})

    def test_a_folder_holding_a_root_is_accepted(self):
        self.assertEqual(len(self.found(str(self.base))), len(FILES))

    def test_a_missing_folder_under_a_root_is_noted_on_stderr(self):
        gone = str(self.one / "Shared" / "deleted-since")
        for extra in ([], ["--json"]):
            r = self.cli("search", "quokka", "--exact", "--no-log", "--in", gone, *extra)
            self.assertEqual(r.returncode, cmd_search.EXIT_NONE, r.stderr)     # nothing found: the usual exit
            self.assertEqual(r.stderr.count("note: --in %s: no such folder now; searching what the index holds "
                                            "under it" % gone), 1, r.stderr)
            if extra:
                self.assertEqual(json.loads(r.stdout)["results"], [])     # stdout is clean JSON
        r = self.cli("search", "quokka", "--exact", "--no-log", "--json", "--in", str(self.one / "Shared"),
                     "--in", str(self.two / "Shared"))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("no such folder", r.stderr)
        json.loads(r.stdout)

    def test_the_missing_folder_note_prints_the_folder_through_term_text(self):
        # A folder under a root is accepted though it isn't there; its name never drives the terminal.
        gone = str(self.one / "Shared" / "x\x1b]0;t\x07‮")
        r = self.cli("search", "quokka", "--exact", "--no-log", "--in", gone)
        self.assertEqual(r.returncode, cmd_search.EXIT_NONE, r.stderr)
        self.assertIn("no such folder now", r.stderr)
        self.assertNotIn("\x1b", r.stderr)
        self.assertNotIn("\x07", r.stderr)
        self.assertNotIn("‮", r.stderr)
        self.assertIn("\\u202e", r.stderr)

    def test_a_folder_under_no_root_is_refused_exit_5(self):
        (self.base / "elsewhere").mkdir(exist_ok=True)
        r = self.cli("search", "quokka", "--exact", "--no-log", "--in", str(self.base / "elsewhere"))
        self.assertEqual(r.returncode, 5, r.stderr)
        self.assertIn("not a root", r.stderr)

    def test_tilde_is_expanded(self):
        r = self.cli("search", "quokka", "--exact", "--no-log", "--in", "~/nowhere")
        self.assertEqual(r.returncode, 5)               # the home is under no root
        self.assertIn(str(self.home / "nowhere"), r.stderr)


FOLDER_WORDS = "heron lantern"


class InProcess(unittest.TestCase):
    """The server in this process (dispatch, as a peer's request arrives), over the invented index of
    _query_api_checks and a root of its own; `mode` fast and full run as exact on a profile with no embedder."""

    OWNER = Q.OWNER

    def setUp(self):
        Q.wipe_home()
        Q.build_index()
        self.base = Path(os.path.realpath(tempfile.mkdtemp(prefix="hf-in-ip-", dir="/tmp")))
        self.addCleanup(shutil.rmtree, str(self.base), True)
        self.one = self.base / "one"
        (self.one / "Shared Notes").mkdir(parents=True)
        for p in (mock.patch.object(C, "ROOT_PATHS", (self.one,)), mock.patch.object(C, "FIRST_ROOT", self.one),
                  mock.patch.object(server, "exact_only_profile", lambda: True)):
            p.start()
            self.addCleanup(p.stop)
        db = C.open_index()
        Q.add_doc(db, "file:Shared Notes/a.md", "file", "a.md", ["File: Shared Notes/a.md › \nthe heron lantern recipe"],
                  path="Shared Notes/a.md", extra={"ext": "md"})
        Q.add_doc(db, "file:Shared Notes Private/b.md", "file", "b.md",
                  ["File: Shared Notes Private/b.md › \nthe heron lantern private recipe"],
                  path="Shared Notes Private/b.md", extra={"ext": "md"})
        db.commit()
        db.close()
        self.srv = server.Server("bind", None, None, 600, 5, 0, 0)

    def ask(self, folders, mode="exact", peer=None, **extra):
        req = {"v": 1, "op": "search", "query": FOLDER_WORDS, "mode": mode, "k": 10, "asker": "test",
               "initiator": "unknown", "scope": {"sources": ["file"], "paths": folders}}
        req.update(extra)
        return json.loads(json.dumps(self.srv.dispatch(json.loads(json.dumps(req)),
                                                       self.OWNER if peer is None else peer)))

    def ids(self, r):
        self.assertTrue(r["ok"], r)
        return sorted(x["doc_id"] for x in r["results"])

    def test_a_relative_folder_is_bad_request(self):
        for mode in ("exact", "fast", "full"):
            for bad in ("Shared Notes", ".", "./x", "a/../b"):
                r = self.ask([bad], mode)
                self.assertEqual((r["ok"], r["error"]), (False, "bad-request"), (mode, bad, r))
                self.assertEqual(r["detail"], "scope.paths takes absolute folders")

    def test_a_tilde_folder_is_bad_request(self):
        for mode in ("exact", "fast", "full"):
            r = self.ask(["~/Shared Notes"], mode)
            self.assertEqual((r["ok"], r["error"]), (False, "bad-request"), (mode, r))
            r = self.ask([str(self.one / "Shared Notes"), "~"], mode)
            self.assertEqual(r["error"], "bad-request", r)

    def test_65_folders_are_bad_request(self):
        many = ["/x/f%d" % i for i in range(65)]
        for mode in ("exact", "fast", "full"):
            r = self.ask(many, mode)
            self.assertEqual((r["ok"], r["error"]), (False, "bad-request"), (mode, r))
            self.assertIn("64", r["detail"])
        self.assertIsNone(self.srv._check_scope({"scope": {"paths": many[:64]}}))
        self.assertEqual(self.srv._check_scope({"scope": {"paths": many}})["error"], "bad-request")
        # 65 is refused before anything is resolved
        with mock.patch("hayfind.infolder.resolve", side_effect=AssertionError("resolved")):
            self.assertEqual(self.ask(many)["error"], "bad-request")

    def test_64_folders_are_judged_not_bad_request(self):
        r = self.ask([str(self.one / "Shared Notes")] + [str(self.one / ("f%d" % i)) for i in range(63)])
        self.assertTrue(r["ok"], r)
        self.assertEqual(self.ids(r), ["file:Shared Notes/a.md"])

    def test_the_answer_echoes_the_folders_as_sent(self):
        sent = [str(self.one / "Shared Notes") + "/", str(self.one / "x" / ".." / "Shared Notes")]   # not normalised
        for mode in ("exact", "fast", "full"):
            r = self.ask(sent, mode)
            self.assertTrue(r["ok"], r)
            self.assertEqual(r["paths"], sent, mode)
            self.assertEqual(self.ids(r), ["file:Shared Notes/a.md"], mode)
        self.assertEqual(self.ask([], "exact")["paths"], [])
        self.assertEqual(self.ids(self.ask([])), ["file:Shared Notes Private/b.md", "file:Shared Notes/a.md"])

    def test_the_answer_echoes_the_folders_as_sent_on_the_fallback_path(self):
        sent = [str(self.one / "Shared Notes") + "/"]
        with mock.patch.object(server, "exact_only_profile", lambda: False), \
                mock.patch.object(self.srv, "venv_handover", lambda: None), \
                mock.patch.object(self.srv, "no_vectors_why", lambda: "no vectors here"):
            r = self.ask(sent, "full", fallback_exact=True)
        self.assertEqual((r["ok"], r["mode_used"], r["paths"]), (True, "exact", sent), r)
        self.assertEqual(self.ids(r), ["file:Shared Notes/a.md"])

    def test_a_folder_under_no_root_is_refused_and_only_the_owner_is_told_the_roots(self):
        out = str(self.base / "elsewhere")
        for peer in (self.OWNER, Q.OTHER):
            for mode in ("exact", "fast", "full"):
                r = self.ask([out], mode, peer=peer)
                self.assertEqual((r["ok"], r["error"]), (False, "refused"), (peer, mode, r))
                self.assertIn("is not a root, not inside one and holds none", r["detail"])
                (self.assertIn if peer == self.OWNER else self.assertNotIn)(str(self.one), r["detail"])

    def make_store(self):
        store = Path(guard.HOME_DIR) / ".ssh"
        if not store.exists():
            store.mkdir()
            self.addCleanup(shutil.rmtree, str(store), True)
        d = store / "keys"
        if not d.exists():
            d.mkdir()
            self.addCleanup(shutil.rmtree, str(d), True)
        return d

    def test_a_link_into_a_store_is_refused_with_the_fixed_sentence_for_owner_and_others(self):
        if not is_temp_home():
            self.skipTest("the guard's home is not a temp folder")
        store = self.make_store()
        (self.one / "Link").symlink_to(store)
        folder = str(self.one / "Link")
        want = "--in %s is refused: it leads into a place the guard refuses" % folder
        for peer in (self.OWNER, Q.OTHER):
            for mode in ("exact", "fast", "full"):
                r = self.ask([folder], mode, peer=peer)
                self.assertEqual((r["ok"], r["error"], r["detail"]), (False, "refused", want), (peer, mode, r))
                self.assertNotIn(str(store), json.dumps(r))
                self.assertNotIn(".ssh", json.dumps(r))
        # the non-owner's answer is what _for_others leaves of it
        resp = {"ok": False, "error": "refused", "detail": want}
        self.assertEqual(server._for_others("search", dict(resp)), resp)

    def test_other_clients_are_answered_while_a_root_does_not_answer(self):
        dead, real, release = self.base / "dead", guard._resolve, threading.Event()

        def held(path, _seen=None, is_dir=False):
            if str(path).startswith(str(dead)):
                release.wait(30)                         # 30 s at most: a server that waits fails, never hangs
            return real(path, _seen, is_dir)

        def come_back():
            release.set()
            for t in threading.enumerate():
                if t.name == "hayfind-disk":
                    t.join(10)
        self.addCleanup(infolder._REAL_ROOTS.clear)
        self.addCleanup(getattr(infolder, "_WAITING", {}).clear)
        self.addCleanup(come_back)
        with mock.patch.object(C, "ROOT_PATHS", (self.one, dead)), mock.patch.object(guard, "_resolve", held), \
                mock.patch.object(infolder, "DISK_WAIT_S", 0.5):
            t0 = time.monotonic()
            r = self.ask([str(dead / "x")])
            self.assertEqual((r["ok"], r["error"]), (False, "refused"), r)
            self.assertEqual(self.ids(self.ask([str(self.one / "Shared Notes")])), ["file:Shared Notes/a.md"])
            self.assertEqual(len(self.ids(self.ask([]))), 2)
            self.assertLess(time.monotonic() - t0, 15)

    def test_a_root_never_read_that_does_not_answer_is_noted_in_the_answer_and_on_the_command_line(self):
        dead, real, release = self.base / "LB", guard._resolve, threading.Event()
        want = ("documents may be missing: a root of the profile didn't answer; if it links into a searched folder, "
                "its documents are not in these results: %s" % dead)

        def held(path, _seen=None, is_dir=False):
            if str(path).startswith(str(dead)):
                release.wait(30)
            return real(path, _seen, is_dir)

        def come_back():
            release.set()
            for t in threading.enumerate():
                if t.name == "hayfind-disk":
                    t.join(10)
        for d in (infolder._REAL_ROOTS, infolder._LAST, infolder._WAITING):
            d.clear()
            self.addCleanup(d.clear)
        self.addCleanup(come_back)

        def request(op, **fields):
            return self.srv.dispatch(json.loads(json.dumps(dict(fields, v=1, op=op))), self.OWNER)
        folder = str(self.one / "Shared Notes")
        with mock.patch.object(C, "ROOT_PATHS", (self.one, dead)), mock.patch.object(guard, "_resolve", held), \
                mock.patch.object(infolder, "DISK_WAIT_S", 0.5):
            for mode in ("exact", "fast", "full"):
                r = self.ask([folder], mode)
                self.assertEqual(self.ids(r), ["file:Shared Notes/a.md"], mode)
                self.assertEqual(r["notes"].count(want), 1, mode)
                row = self.srv.dispatch({"v": 1, "op": "history", "limit": 1}, self.OWNER)["searches"][0]
                self.assertEqual((row["search_id"], row["notes"].count(want)), (r["search_id"], 1), mode)
            self.assertNotIn(want, self.ask([])["notes"])
            handlers, out = {}, io.StringIO()
            a = cli.parser(handlers).parse_args(["search", "quokkaless", "--exact", "--no-log", "--in", folder])
            with mock.patch.object(client, "request", request), contextlib.redirect_stdout(out), \
                    contextlib.redirect_stderr(io.StringIO()):
                rc = handlers["search"](a)
        self.assertEqual(rc, cmd_search.EXIT_NONE, out.getvalue())
        self.assertIn("note: %s" % want, out.getvalue())

    def test_a_respelled_folder_finds_its_documents_in_every_mode(self):
        typed = str(self.one / "SHARED notes")
        for fold, want in ((True, ["file:Shared Notes/a.md"]), (False, [])):
            with mock.patch("hayfind.setup.ignores_case", return_value=fold):
                for mode in ("exact", "fast", "full"):
                    r = self.ask([typed], mode)
                    self.assertEqual(self.ids(r), want, (fold, mode))
                    self.assertEqual(r["paths"], [typed])
        with mock.patch("hayfind.setup.ignores_case", return_value=True):          # by meaning, through the mask
            seen = []
            mx = mock.Mock(coverage=1.0, index_gen="3", vec_gen="1")
            mx.top.return_value = ([], [])
            mx.mask.side_effect = lambda sc: seen.append(list(sc.paths))
            self.srv.mx, self.srv.emb = mx, mock.Mock()
            self.srv.emb.encode_queries.return_value = [[0.0]]
            with mock.patch.object(server, "exact_only_profile", lambda: False), \
                    mock.patch.object(self.srv, "ensure_embedder", return_value=None), \
                    mock.patch.object(self.srv, "ensure_matrix", return_value=None), \
                    mock.patch.object(self.srv, "venv_handover", return_value=None), \
                    mock.patch.object(self.srv, "no_vectors_why", return_value=None), \
                    mock.patch.object(server, "M"):
                try:
                    self.ask([typed], "fast", log=False)
                except Exception:                                             # noqa: BLE001: past the mask is no concern
                    pass
        self.assertEqual(seen, [["Shared Notes"]])

    def test_a_client_cannot_hand_the_masks_forms(self):
        folder = str(self.one / "Shared Notes")
        for field in ("forms", "_forms"):
            r = self.ask([folder], "exact", **{field: [".", "Shared Notes Private"]})
            self.assertEqual(self.ids(r), ["file:Shared Notes/a.md"], field)
            r = self.ask([folder], "fast", **{field: ["."]})
            self.assertEqual(self.ids(r), ["file:Shared Notes/a.md"], field)
        # what reaches the two ops is the resolver's, whatever the request says
        got = []
        real = server.Server.op_search_exact

        def spy(this, req, **kw):
            got.append(kw.get("forms"))
            return real(this, req, **kw)
        with mock.patch.object(server.Server, "op_search_exact", spy):
            self.ask([folder], "exact", forms=["."], _forms=["."])
        self.assertEqual(got, [["Shared Notes"]])

    def test_the_ops_refuse_folders_nobody_resolved(self):
        req = {"query": FOLDER_WORDS, "scope": {"sources": ["file"], "paths": [str(self.one / "Shared Notes")]}}
        for forms in (None, []):
            for op in (self.srv.op_search_exact, self.srv.op_search):
                r = op(dict(req), forms=forms)
                self.assertEqual((r["ok"], r["error"]), (False, "refused"), (op, forms, r))
        r = self.srv.op_search_exact(dict(req, forms=["."], _forms=["."]))        # a request field is no forms
        self.assertEqual(r["error"], "refused")

    def test_the_log_row_keeps_the_folders_as_asked_and_no_first_root(self):
        sent = [str(self.one / "Shared Notes") + "/", str(self.one / "x" / ".." / "Shared Notes")]
        r = self.ask(sent, "exact", log=True)
        self.assertTrue(r["ok"], r)
        db = searchlog.open_log(readonly=True)
        try:
            text = db.execute("SELECT scope FROM searches WHERE search_id=?", (r["search_id"],)).fetchone()[0]
        finally:
            db.close()
        logged = json.loads(text)
        self.assertEqual(logged["paths"], sent)
        self.assertNotIn("first_root", logged)
        self.assertEqual(text, C.Scope(sources=["file"], paths=sent).to_json())
        self.assertFalse(hasattr(server, "logged_scope"))


def is_temp_home():
    from _harness import is_temp
    return is_temp(guard.HOME_DIR)


class TestNoSuchFolderNote(unittest.TestCase):
    """The note is said after the final ok answer only, for each folder sent that isn't a folder now."""

    def setUp(self):
        self.base = Path(os.path.realpath(tempfile.mkdtemp(prefix="hf-in-note-", dir="/tmp")))
        self.addCleanup(shutil.rmtree, str(self.base), True)
        (self.base / "there").mkdir()
        idx = C.P.index_db
        if not idx.exists():
            idx.parent.mkdir(parents=True, exist_ok=True)
            idx.write_bytes(b"")
            self.addCleanup(lambda: idx.unlink() if idx.exists() else None)

    def run_search(self, answers, *folders):
        handlers = {}
        args = ["search", "quokka", "--no-log"]
        for f in folders:
            args += ["--in", str(f)]
        a = cli.parser(handlers).parse_args(args)
        out, err, asked = io.StringIO(), io.StringIO(), []

        def request(op, **kw):
            asked.append(kw)
            return dict(answers[min(len(asked), len(answers)) - 1])
        with mock.patch.object(client, "request", request), \
                mock.patch.object(client, "wait_server_gone", lambda *x, **k: True), \
                mock.patch.object(client, "format_results", lambda resp, j: "shown"), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                rc = handlers["search"](a)
            except SystemExit as e:
                rc = e.code
        return rc, out.getvalue(), err.getvalue(), asked

    def test_the_no_such_folder_note_comes_after_an_ok_answer_only(self):
        gone, there = self.base / "gone", self.base / "there"
        ok = {"ok": True, "results": [{"doc_id": "file:x"}], "notes": [], "mode_used": "exact", "paths": [str(gone), str(there)]}
        rc, out, err, asked = self.run_search([ok], gone, there)
        self.assertEqual(rc, cmd_search.EXIT_OK, err)
        self.assertEqual(err.count("note: --in "), 1, err)
        self.assertIn("note: --in %s: no such folder now; searching what the index holds under it" % gone, err)
        self.assertLess(err.index("note:"), len(err))
        # a refusal: exit 5 with the detail, and no note
        refused = {"ok": False, "error": "refused", "detail": "--in %s is not a root, not inside one and holds none (roots: r)" % gone}
        rc, out, err, asked = self.run_search([refused], gone, there)
        self.assertEqual(rc, cmd_search.EXIT_REFUSED, err)
        self.assertIn("is not a root, not inside one and holds none", err)
        self.assertNotIn("no such folder", err)
        self.assertNotIn("shown", out)
        # an older server's answer, then the right one: one note, after the second
        old = {"ok": True, "results": [{"doc_id": "file:x"}], "notes": [], "mode_used": "exact"}
        rc, out, err, asked = self.run_search([old, ok], gone, there)
        self.assertEqual((rc, len(asked), err.count("note: --in ")), (cmd_search.EXIT_OK, 2, 1), err)
        self.assertGreater(err.index("note: --in"), err.index("older code"))
        # an older server that never answers right: exit 4, no note
        rc, out, err, asked = self.run_search([old, old], gone, there)
        self.assertEqual(rc, cmd_search.EXIT_SERVER, err)
        self.assertNotIn("no such folder", err)

    def test_the_request_carries_the_normalised_absolute_folders(self):
        folder = self.base / "there" / ".." / "there"
        ok = {"ok": True, "results": [], "notes": [], "mode_used": "exact", "paths": [str(self.base / "there")]}
        rc, out, err, asked = self.run_search([ok], str(folder) + "/", folder)
        self.assertEqual(asked[0]["scope"]["paths"], [str(self.base / "there")])


class TestScopeFromJsonStrictness(unittest.TestCase):
    """A request's scope is read strictly; a logged row (row=True) leniently."""

    ODD = ([1], 5, "[1]", {"paths": "abc"}, {"paths": [1]}, {"paths": ["a", 1]}, '{"paths": "abc"}', b"[1]", "5")

    def test_a_request_that_is_no_scope_raises(self):
        for odd in self.ODD:
            with self.assertRaises(ValueError, msg=repr(odd)):
                C.Scope.from_json(odd)

    def test_null_and_empty_are_no_scope(self):
        for ok in (None, "null", {}, "{}", {"paths": None}, {"paths": []}):
            self.assertEqual(C.Scope.from_json(ok).paths, [], ok)

    def test_a_row_keeps_the_lenient_reading(self):
        want = {"[1]": [], "5": [], '{"paths": "abc"}': [], '{"paths": ["a", 1]}': ["a"], "null": []}
        for text, paths in want.items():
            self.assertEqual(C.Scope.from_json(text, row=True).paths, paths, text)
        self.assertEqual(C.Scope.from_json([1], row=True).paths, [])

    def test_a_request_whose_lists_are_no_lists_of_strings_raises(self):
        for field in ("sources", "ws", "exclude_sessions"):
            for bad in NO_LISTS:
                for scope in ({field: bad}, json.dumps({field: bad})):
                    with self.assertRaisesRegex(ValueError, "scope.%s is a list of " % field, msg=repr(scope)):
                        C.Scope.from_json(scope)

    def test_a_request_with_a_null_empty_or_missing_list_has_none(self):
        for field in ("sources", "ws", "exclude_sessions"):
            for scope in ({field: None}, {field: []}, {}):
                self.assertEqual(C.Scope.from_json(scope), C.Scope(), scope)

    def test_a_row_keeps_only_the_strings_of_its_lists(self):
        for bad in NO_LISTS + (None, []):
            kept = [v for v in bad if isinstance(v, str)] if isinstance(bad, list) else []
            for field in ("sources", "ws", "exclude_sessions"):
                got = getattr(C.Scope.from_json(json.dumps({field: bad}), row=True), field)
                self.assertEqual(got, kept or getattr(C.Scope(), field), (field, bad))


if __name__ == "__main__":
    unittest.main()
