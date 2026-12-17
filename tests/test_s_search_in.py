"""test_s_search_in.py: `hayfind search --in FOLDER`, on the standard library alone.

    scripts/run-tests.sh test_s_search_in

--in keeps the documents whose path is the folder or lies below it, as a mask before ranking (like --ws). Here: the
scope (an old logged one without `paths` still loads), the rule in SQL (exact.scope_sql), the folder the command
line resolves (~, a trailing slash, symlinks, a folder under no root refused, a folder holding a root accepted), the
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
import time
import unittest
from pathlib import Path
from unittest import mock

from _harness import LIBEXEC, require_temp_home   # noqa: E402

require_temp_home("test_s_search_in")

from hayfind import common as C             # noqa: E402
from hayfind import client, cmd_history, cmd_search, exact, server   # noqa: E402
from hayfind import cli          # noqa: E402
from hayfind import searchlog    # noqa: E402,F401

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


class TestResolve(unittest.TestCase):
    def setUp(self):
        self.base = Path(os.path.realpath(tempfile.mkdtemp(prefix="hf-in-", dir="/tmp")))
        self.addCleanup(shutil.rmtree, str(self.base), True)
        self.r1, self.r2, self.home = self.base / "one", self.base / "two", self.base / "home"
        for d in (self.r1 / "Shared" / "deep", self.r2 / "Other", self.home / "two-link-target"):
            d.mkdir(parents=True)
        (self.base / "elsewhere").mkdir()
        (self.base / "link").symlink_to(self.r2)
        for p in (mock.patch.object(C, "ROOT_PATHS", (self.r1, self.r2)), mock.patch.object(C, "FIRST_ROOT", self.r1),
                  mock.patch.dict(os.environ, {"HOME": str(self.base)})):
            p.start()
            self.addCleanup(p.stop)

    def one(self, name):
        return cmd_search.resolve_in([name])

    def test_forms_of_each_root(self):
        self.assertEqual(self.one(str(self.r1 / "Shared")), ["Shared"])
        self.assertEqual(self.one(str(self.r1 / "Shared" / "deep")), ["Shared/deep"])
        self.assertEqual(self.one(str(self.r2 / "Other")), [str(self.r2 / "Other")])

    def test_a_root_itself(self):
        self.assertEqual(self.one(str(self.r1)), ["."])
        self.assertEqual(self.one(str(self.r2)), [str(self.r2)])

    def test_a_trailing_slash_and_dots_and_tilde(self):
        self.assertEqual(self.one(str(self.r1 / "Shared") + "/"), ["Shared"])
        self.assertEqual(self.one(str(self.r1 / "Shared" / ".." / "Shared")), ["Shared"])
        self.assertEqual(self.one("~/one/Shared"), ["Shared"])

    def test_a_link_to_a_root_resolves(self):
        self.assertEqual(self.one(str(self.base / "link" / "Other")), [str(self.r2 / "Other")])

    def test_the_name_as_the_volume_holds_it(self):
        # Shared typed in another letter case names the same folder on a case-insensitive volume.
        if not (self.r1 / "SHARED").exists():
            self.skipTest("a case-sensitive volume")
        self.assertEqual(self.one(str(self.r1 / "SHARED")), ["Shared"])

    def test_a_folder_holding_roots_is_accepted(self):
        self.assertEqual(self.one(str(self.base)), [".", str(self.r2)])

    def test_a_folder_under_no_root_is_refused(self):
        with self.assertRaises(C.FolderRefused) as cm:
            self.one(str(self.base / "elsewhere"))
        self.assertIn("not a root", str(cm.exception))
        self.assertTrue(issubclass(C.FolderRefused, ValueError))

    def test_two_folders_join(self):
        self.assertEqual(cmd_search.resolve_in([str(self.r1 / "Shared"), str(self.r2 / "Other")]),
                         ["Shared", str(self.r2 / "Other")])

    def test_a_folder_link_inside_a_root_gives_both_readings(self):
        # The files walk skips folder links and stores the documents under the real folder; a document that was
        # reached by the link's name (an older walk) is under the link's: both are asked for.
        (self.r1 / "Real" / "sub").mkdir(parents=True)
        (self.r1 / "Link").symlink_to(self.r1 / "Real")
        self.assertEqual(self.one(str(self.r1 / "Link")), ["Link", "Real"])
        self.assertEqual(self.one(str(self.r1 / "Link" / "sub")), ["Link/sub", "Real/sub"])
        self.assertEqual(self.one(str(self.r1 / "Real")), ["Real"])

    def test_a_later_root_that_is_the_filesystem_root_has_no_double_slash(self):
        with mock.patch.object(C, "ROOT_PATHS", (self.r1, Path("/"))):
            self.assertEqual(self.one("/usr/bin"), ["/usr/bin"])
            self.assertEqual(self.one("/"), [".", "/"])

    def test_an_nfd_typed_folder_is_stored_nfc(self):
        import unicodedata as U
        for name in ("Året", "Møter", "Café ø"):
            (self.r1 / name).mkdir()
            nfd = U.normalize("NFD", name)
            self.assertEqual(self.one(str(self.r1 / nfd)), [U.normalize("NFC", name)], name)
            self.assertEqual(self.one(str(self.r1 / name)), [U.normalize("NFC", name)], name)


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
        new = dict(self.OLD, results=[{"doc_id": "file:new"}], paths=["Shared"])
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

    def test_an_answer_with_other_folders_is_refused_too(self):
        rc, out, err = self.search(dict(self.OLD, paths=[]), "--in", str(self.base / "one" / "Shared"))
        self.assertEqual(rc, cmd_search.EXIT_SERVER, err)

    def test_an_answer_confirming_the_folders_is_shown(self):
        rc, out, err = self.search(dict(self.OLD, paths=["Shared"]), "--in", str(self.base / "one" / "Shared"))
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
        err, req = self.check([U.normalize("NFD", "Året"), "/x/Møter"])
        self.assertIsNone(err)
        self.assertEqual(req["scope"]["paths"], [U.normalize("NFC", "Året"), "/x/Møter"])

    def test_a_folder_named_with_spaces_only_is_accepted(self):
        err, req = self.check(["  "])
        self.assertIsNone(err)
        self.assertEqual(req["scope"]["paths"], ["  "])

    def test_a_scope_sent_as_a_json_string_is_checked_too(self):
        import unicodedata as U
        req = {"op": "search", "scope": json.dumps({"paths": [""]})}
        self.assertEqual(self.srv._check_scope(req)["error"], "bad-request")
        req = {"op": "search", "scope": json.dumps({"paths": [U.normalize("NFD", "Året")]})}
        self.assertIsNone(self.srv._check_scope(req))
        self.assertEqual(req["scope"], {"paths": [U.normalize("NFC", "Året")]})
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


class TestHistoryLine(unittest.TestCase):
    def test_the_folders_are_shown(self):
        row = {"search_id": 1, "ts": "2026-01-02T03:04:05+00:00", "mode": "full", "initiator": "owner",
               "query": "quokka", "scope": {"sources": ["file"], "paths": ["Shared", "/x/Other"], "first_root": str(C.FIRST_ROOT)}}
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

    def test_a_folder_under_no_root_exits_5(self):
        (self.base / "elsewhere").mkdir(exist_ok=True)
        r = self.cli("search", "quokka", "--exact", "--no-log", "--in", str(self.base / "elsewhere"))
        self.assertEqual(r.returncode, 5, r.stderr)
        self.assertIn("not a root", r.stderr)

    def test_tilde_is_expanded(self):
        r = self.cli("search", "quokka", "--exact", "--no-log", "--in", "~/nowhere")
        self.assertEqual(r.returncode, 5)               # the home is under no root
        self.assertIn(str(self.home / "nowhere"), r.stderr)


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


if __name__ == "__main__":
    unittest.main()
