"""_input_hardening_checks.py: what a document, a page or a link can't do to the reader that meets it, which
test_s_input_hardening (/usr/bin/python3) and test_v_input_hardening (the venv) both run, each on its own
interpreter.

What they hold the code to:
  * HTML conversion has a time limit: the files reader's (.html, and an .eml's HTML body) and the page fetcher's
    each stop after their HTML_SECONDS, however the HTML is shaped; a file past it is stored as a header-only
    document, counted in errors and logged, and a page past it is an ERROR "timed out"; a page whose HTML the
    parser gives up on keeps the text read so far;
  * curl is started with -q first (it never reads a .curlrc) and -g (no URL globbing), in both of the core's argv
    lists;
  * the deny-list's paths match in any letter case, as the disk does, and so does Safari's folder;
  * a symlinked file whose target sits in a skipped folder (the built-in ones, the profile's exclude.dir_names), in
    a hidden folder or is a hidden file, relative to its root, is never yielded by the walk;
  * text output never carries a control character from a document or a stored query to the terminal (tab and
    newline kept), while --json stays as it was.
Every document, path, page and query here is invented.

stdlib only; runs on /usr/bin/python3 3.9 and the venv.
"""
from __future__ import annotations

import atexit
import collections
import contextlib
import io
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from _harness import SWEEP_DIR, require_temp_home  # noqa: E402
if SWEEP_DIR.is_dir() and str(SWEEP_DIR) not in sys.path:
    sys.path.insert(1, str(SWEEP_DIR))

if not os.environ.get("HAYFIND_HOME"):
    _T = os.path.realpath(tempfile.mkdtemp(prefix="hf-ih-", dir="/tmp"))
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
require_temp_home("_input_hardening_checks")
os.makedirs(os.environ["HAYFIND_HOME"], mode=0o700, exist_ok=True)

from hayfind import cli                    # noqa: E402
from hayfind import client                 # noqa: E402
from hayfind import common as C            # noqa: E402
from hayfind import fetch as L             # noqa: E402
from hayfind import guard as G             # noqa: E402
from hayfind.readers import child, fetched, markup, page as page_reader  # noqa: E402
from hayfind.readers import files as F     # noqa: E402
import _reader_process as RP               # noqa: E402

ESC, BEL, CSI8, OSC8 = chr(27), chr(7), chr(0x9b), chr(0x9d)
TAB = chr(9)
# Every character text output must not pass on: C0 but tab and newline, DEL, C1.
CONTROLS = [chr(c) for c in list(range(0, 9)) + list(range(11, 32)) + list(range(127, 160))]
OSC_TITLE = ESC + "]0;window title" + BEL
OSC_LINK = ESC + "]8;;https://example.org/elsewhere" + ESC + chr(92) + "click here" + ESC + "]8;;" + ESC + chr(92)
ITERM = ESC + "]1337;SetMark" + BEL
CRAFTED = "<a" * 85000            # about 20 s for 3.9.6's parser without a limit; linear on 3.13 and later


def mkdtemp(prefix):
    d = os.path.realpath(tempfile.mkdtemp(prefix=prefix, dir="/tmp"))
    return d


def case_insensitive(folder):
    probe = os.path.join(folder, "CaseProbe")
    with open(probe, "w") as fh:
        fh.write("x")
    try:
        return os.path.exists(os.path.join(folder, "caseprobe"))
    finally:
        os.unlink(probe)


def no_controls(test, text):
    bad = sorted({"%02x" % ord(ch) for ch in text if ch in CONTROLS})
    test.assertEqual(bad, [], "control characters reached the text output")

# ====================================================================== the HTML time limit

class HtmlTimeLimitChecks(object):
    def setUp(self):
        self.dir = mkdtemp("hf-ih-html-")
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.events = []
        for target, name, value in ((C, "ROOTS", dict(C.ROOTS, file=[Path(self.dir)])),
                                    (C, "log_event", lambda kind, **f: self.events.append(dict(f, kind=kind)))):
            p = mock.patch.object(target, name, value)
            p.start()
            self.addCleanup(p.stop)

    def page(self, n):
        return "<html><head><title>Plain page</title></head><body>%s</body></html>" % "".join(
            "<p>paragraph %d</p>" % i for i in range(n))

    def converted(self, page, limit):
        path = os.path.join(self.dir, "a.html")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(page)
        with mock.patch.object(markup, "HTML_SECONDS", limit):
            t = time.process_time()
            got = page_reader.text(path)
        return got, time.process_time() - t

    def test_the_files_converter_stops_at_its_limit(self):
        got, took = self.converted(self.page(200_000), 0.05)
        self.assertEqual(got, child.Text(late=True))
        self.assertLess(took, 2)
        got, _ = self.converted(self.page(3), 10)
        self.assertEqual((got.text.split(), got.title, got.late),
                         (["paragraph", "0", "paragraph", "1", "paragraph", "2"], "Plain page", False))

    def test_crafted_html_is_cut_in_time_by_the_files_converter(self):
        _, took = self.converted(CRAFTED, 2)
        self.assertLess(took, 8, "the HTML conversion ran %.1f s past a 2 s limit" % took)

    def read(self, name, data, limit=0.05):
        """The Doc of a file, whose reader's process has `limit` seconds for HTML."""
        path = os.path.join(self.dir, name)
        with open(path, "wb") as fh:
            fh.write(data)
        ctx = C.ScanCtx(full=True, known={}, stats=collections.Counter(), staging=Path(self.dir) / "staging")
        RP.short_html(self, limit)
        return F.read_doc(path, name, os.stat(path), ctx), ctx

    def test_an_html_file_past_the_limit_is_stored_header_only(self):
        doc, ctx = self.read("long page.html", self.page(60_000).encode())
        self.assertEqual([c.text for c in doc.chunks], ["File: long page.html"])
        self.assertEqual(doc.title, "long page.html")
        self.assertEqual(ctx.stats["errors"], 1)
        self.assertEqual([(e["kind"], e["path"]) for e in self.events], [("convert-failed", "long page.html")])
        doc, ctx = self.read("short page.html", self.page(1).encode(), limit=10)
        self.assertIn("paragraph 0", doc.chunks[0].text)
        self.assertEqual((ctx.stats["errors"], self.events[1:]), (0, []))

    def test_an_email_whose_html_body_is_past_the_limit_keeps_its_headers(self):
        mail = ("From: Alex <alex@example.org>\r\nTo: Sam <sam@example.org>\r\nSubject: Long letter\r\n"
                "Date: Mon, 02 Nov 2026 09:00:00 +0000\r\nMIME-Version: 1.0\r\n"
                "Content-Type: text/html; charset=utf-8\r\n\r\n" + self.page(60_000) + "\r\n").encode()
        doc, ctx = self.read("letter.eml", mail)
        self.assertEqual([c.text for c in doc.chunks],
                         ["File: letter.eml › Long letter\nFrom: Alex <alex@example.org>\nTo: Sam <sam@example.org>\n"
                          "Date: Mon, 02 Nov 2026 09:00:00 +0000\nSubject: Long letter"])
        self.assertEqual(doc.title, "Long letter")
        self.assertEqual({k: v for k, v in doc.extra.items() if k.startswith("eml_")},
                         {"eml_from": "Alex <alex@example.org>", "eml_to": "Sam <sam@example.org>",
                          "eml_subject": "Long letter"})
        self.assertEqual(ctx.stats["errors"], 1)
        self.assertEqual([(e["kind"], e["path"]) for e in self.events], [("convert-failed", "letter.eml")])
        doc, ctx = self.read("short letter.eml", mail.replace(self.page(60_000).encode(), self.page(1).encode()),
                             limit=10)
        self.assertIn("paragraph 0", doc.chunks[0].text)
        self.assertEqual((ctx.stats["errors"], self.events[1:]), (0, []))

    def fetched(self, page, limit):
        path = os.path.join(self.dir, "a.page")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(page)
        with mock.patch.object(fetched, "HTML_SECONDS", limit):
            t = time.process_time()
            got = fetched.text(path, "text/html; charset=utf-8")
        return got, time.process_time() - t

    def test_the_fetcher_converter_stops_at_its_limit(self):
        got, took = self.fetched(self.page(200_000), 0.05)
        self.assertEqual(got, child.Text(late=True))
        self.assertLess(took, 2)
        got, _ = self.fetched(self.page(3), 10)
        self.assertEqual((got.title, got.text, got.late),
                         ("Plain page", "paragraph 0\n\nparagraph 1\n\nparagraph 2", False))

    def test_crafted_html_is_cut_in_time_by_the_fetcher_converter(self):
        _, took = self.fetched(CRAFTED, 2)
        self.assertLess(took, 8, "the page's HTML conversion ran %.1f s past a 2 s limit" % took)

    def test_a_page_the_parser_gives_up_on_keeps_what_was_read(self):
        page = "<p>kept words</p><![foo[ bar ]]>"     # 3.9.6's parser raises on this marked section
        self.assertEqual(fetched.html_to_text(page)[1], "kept words")
        self.assertEqual(self.converted(page, 10)[0].text, "kept words")

    def test_a_page_past_the_limit_is_an_error_that_timed_out(self):
        net = RecordingCurl(200, b"<html><body><p>words</p></body></html>")
        pages = Path(self.dir) / "pages"
        run = SimpleNamespace(budget=RUN.budget, cut_by_deadline=RUN.cut_by_deadline, run_id="1",
                              incoming=pages / ".incoming" / "1")
        with mock.patch.object(L, "RUNNER", net), mock.patch.object(L, "_resolve", public), \
                mock.patch.object(C, "P", SimpleNamespace(pages=pages)), \
                mock.patch.object(L.RUN, "text", lambda *a: child.Text(late=True)):
            res = L.plain_get(run, "https://example.org/a")
        self.assertEqual((res["status"], res["message"]), ("ERROR", "timed out"))

# ====================================================================== curl's argv

def public(host, port):
    return ["203.0.113.34"]                    # an RFC 5737 documentation address


RUN = SimpleNamespace(budget=lambda seconds: (seconds, False), cut_by_deadline=lambda cut: False)


class RecordingCurl(object):
    """Stands in for fetch.RUNNER: records every argv and answers one HTTP response; nothing is run."""

    def __init__(self, code, body, ctype="text/html; charset=utf-8"):
        self.calls, self.code, self.body, self.ctype = [], code, body, ctype

    def run(self, argv, timeout):
        self.calls.append([str(a) for a in argv])
        head = ("HTTP/1.1 %d X\r\nContent-Type: %s\r\n\r\n" % (self.code, self.ctype)).encode()
        return 0, head + self.body + L._CODE_MARK.encode() + str(self.code).encode(), b""


class CurlArgvChecks(object):
    def check(self, argv):
        self.assertEqual(argv[0], L.CURL)
        self.assertEqual(argv[1], "-q", "-q must come first, or curl reads the user's .curlrc")
        self.assertTrue("-g" in argv or "--globoff" in argv, "URL globbing is on")
        self.assertEqual(argv[-1].split("/")[2], "example.org")

    def test_curl_get_never_reads_a_curlrc_and_never_globs(self):
        net = RecordingCurl(404, b"")
        with mock.patch.object(L, "RUNNER", net):
            L.curl_get("https://example.org/api[1-200]")
        self.assertEqual(len(net.calls), 1)
        self.check(net.calls[0])

    def test_the_plain_fetcher_never_reads_a_curlrc_and_never_globs(self):
        net = RecordingCurl(404, b"")
        with mock.patch.object(L, "RUNNER", net), mock.patch.object(L, "_resolve", public):
            res = L.plain_get(RUN, "https://example.org/p[1-200]")
        self.assertEqual(res["status"], "ERROR")
        self.assertEqual(len(net.calls), 1)
        self.check(net.calls[0])

# ====================================================================== the deny-list in any case

class DenyCaseChecks(object):
    def test_deny_list_paths_match_in_any_case(self):
        home = os.path.expanduser("~")
        for rel, is_dir in ((".ssh/config", False), (".SSH/config", False), (".Ssh", True),
                            (".Docker/config.json", False), (".ZSH_HISTORY", False), (".NPMRC", False),
                            (".KUBE/config", False), (".Netrc", False), ("LIBRARY/Accounts", True),
                            ("library/accounts/Accounts4.sqlite", False), (".Config/GH/hosts.yml", False),
                            (".CLAUDE/Sessions/notes.md", False)):
            with self.subTest(path=rel):
                self.assertEqual(G.refuse(os.path.join(home, rel), is_dir), "credential store (deny-list)")

    def test_safaris_folder_matches_in_any_case(self):
        home = os.path.expanduser("~")
        for rel in ("Library/Safari/LastSession.plist", "LIBRARY/safari/LastSession.plist"):
            with self.subTest(path=rel):
                self.assertIsNotNone(G.refuse(os.path.join(home, rel), is_dir=False))
        self.assertIsNone(G.refuse(os.path.join(home, "Library/Safari/Bookmarks.plist"), is_dir=False))

    def test_names_that_only_start_like_a_deny_list_path_pass(self):
        home = os.path.expanduser("~")
        for rel in ("Documents/ssh notes.md", ".SSH-notes/a.md", "LIBRARY/Accounts book/a.md"):
            with self.subTest(path=rel):
                self.assertIsNone(G.refuse(os.path.join(home, rel), is_dir=False))

    def test_a_link_spelled_in_another_case_never_reaches_a_deny_listed_folder(self):
        h = mkdtemp("hf-ih-deny-")
        self.addCleanup(shutil.rmtree, h, True)
        if not case_insensitive(h):
            self.skipTest("the temp volume is case-sensitive")
        os.makedirs(os.path.join(h, "Library", "Accounts"))
        os.makedirs(os.path.join(h, "docs"))
        with open(os.path.join(h, "Library", "Accounts", "notes.md"), "w") as fh:
            fh.write("an invented note\n")
        with open(os.path.join(h, "docs", "plain.md"), "w") as fh:
            fh.write("an invented document\n")
        os.symlink("../LIBRARY/Accounts/notes.md", os.path.join(h, "docs", "linked.md"))
        ctx = C.ScanCtx(full=True, known={}, stats=collections.Counter(), staging=Path(h))
        with mock.patch.object(G, "CRED_PATHS", G.deny_paths(h) + list(G.CRED_PATHS)), \
                mock.patch.object(C, "log_event", lambda kind, **f: None):
            got = sorted(os.path.relpath(p, h) for p, _ in G.walk(h, ctx))
        self.assertEqual(got, ["docs/plain.md"])

    def invented_home(self):
        h = mkdtemp("hf-ih-home-")
        self.addCleanup(shutil.rmtree, h, True)
        os.makedirs(os.path.join(h, "Library", "Accounts"))
        os.makedirs(os.path.join(h, "docs"))
        with open(os.path.join(h, "Library", "Accounts", "notes.md"), "w") as fh:
            fh.write("an invented note\n")
        with open(os.path.join(h, "docs", "plain.md"), "w") as fh:
            fh.write("an invented document\n")
        return h

    def walk_home(self, h, root):
        ctx = C.ScanCtx(full=True, known={}, stats=collections.Counter(), staging=Path(h))
        with mock.patch.object(G, "CRED_PATHS", G.deny_paths(h) + list(G.CRED_PATHS)), \
                mock.patch.object(C, "log_event", lambda kind, **f: None):
            return sorted(os.path.relpath(p, root) for p, _ in G.walk(root, ctx))

    def test_deny_list_paths_spelled_through_the_data_volume_match(self):
        home = os.path.expanduser("~")
        for dv in ("/System/Volumes/Data", "/system/VOLUMES/data"):
            for rel, is_dir in ((".ssh/config", False), (".SSH", True), ("Library/Accounts", True),
                                ("library/accounts/Accounts4.sqlite", False), (".netrc", False)):
                with self.subTest(path=dv + "~/" + rel):
                    self.assertEqual(G.refuse(dv + os.path.join(home, rel), is_dir), "credential store (deny-list)")
            self.assertIsNotNone(G.refuse(dv + os.path.join(home, "Library/Safari/LastSession.plist"), is_dir=False))
        self.assertIsNone(G.refuse("/System/Volumes/Data" + os.path.join(home, "Library/Safari/Bookmarks.plist"),
                                   is_dir=False))
        self.assertIsNone(G.refuse("/System/Volumes/Database" + os.path.join(home, "Library/Accounts"), is_dir=True))

    def test_a_root_spelled_through_the_data_volume_never_reaches_a_deny_listed_folder(self):
        h = self.invented_home()
        dv = "/System/Volumes/Data" + h
        try:
            same = os.stat(dv).st_ino == os.stat(h).st_ino and os.stat(dv).st_dev == os.stat(h).st_dev
        except OSError:
            same = False
        if not same:
            self.skipTest("no data volume spelling of the temp folder here")
        self.assertEqual(self.walk_home(h, dv), ["docs/plain.md"])

    def test_a_root_reached_through_a_link_never_reaches_a_deny_listed_folder(self):
        h = self.invented_home()
        outer = mkdtemp("hf-ih-alias-")
        self.addCleanup(shutil.rmtree, outer, True)
        alias = os.path.join(outer, "home alias")
        os.symlink(h, alias)
        self.assertEqual(self.walk_home(h, alias), ["docs/plain.md"])
        self.assertEqual(self.walk_home(h, h), ["docs/plain.md"])

# ====================================================================== a symlinked file's target

class LinkTargetChecks(object):
    def setUp(self):
        self.root = mkdtemp("hf-ih-link-")
        self.addCleanup(shutil.rmtree, self.root, True)
        self.ci = case_insensitive(self.root)
        for rel in ("ok/real.md", "node_modules/pkg/readme.md", ".hidden/diary.md", ".dot.md", "own_skip/x.md"):
            self.write(rel)
        os.makedirs(os.path.join(self.root, "docs"))
        for name, target in (("a.md", "../node_modules/pkg/readme.md"), ("b.md", "../.hidden/diary.md"),
                             ("c.md", "../NODE_MODULES/pkg/readme.md"), ("d.md", "../ok/real.md"),
                             ("e.md", "../.dot.md"), ("f.md", "../own_skip/x.md"), ("g.md", "../OWN_SKIP/x.md")):
            os.symlink(target, os.path.join(self.root, "docs", name))

    def write(self, rel):
        p = os.path.join(self.root, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w") as fh:
            fh.write("invented text of %s\n" % rel)

    def walk(self, root, **kw):
        ctx = C.ScanCtx(full=True, known={}, stats=collections.Counter(), staging=Path(root))
        with mock.patch.object(C, "log_event", lambda kind, **f: None):
            return sorted(os.path.relpath(p, root) for p, _ in G.walk(root, ctx, **kw))

    def test_a_link_never_reaches_a_skipped_or_hidden_place(self):
        got = self.walk(self.root, skip_dirs=set(F.BUILTIN_SKIP_DIRS) | {"own_skip"})
        self.assertEqual(got, ["docs/d.md", "ok/real.md"])

    def test_a_link_into_a_hidden_place_is_read_when_the_walk_reads_hidden_ones(self):
        got = self.walk(self.root, skip_dirs=set(F.BUILTIN_SKIP_DIRS) | {"own_skip"}, hidden=True)
        self.assertEqual(got, [".dot.md", ".hidden/diary.md", "docs/b.md", "docs/d.md", "docs/e.md", "ok/real.md"])

    def test_the_files_readers_skip_folders_hold_for_links(self):
        got = self.walk(self.root, skip_dirs=F.SKIP_DIRS)
        self.assertNotIn("docs/a.md", got)
        if self.ci:
            self.assertNotIn("docs/c.md", got)
        self.assertIn("docs/d.md", got)

    def test_only_the_part_below_the_root_counts(self):
        outer = mkdtemp("hf-ih-outer-")
        self.addCleanup(shutil.rmtree, outer, True)
        root = os.path.join(outer, ".inner", "node_modules", "root")
        os.makedirs(os.path.join(root, "x"))
        with open(os.path.join(root, "x", "y.md"), "w") as fh:
            fh.write("an invented document\n")
        os.symlink("x/y.md", os.path.join(root, "l.md"))
        self.assertEqual(self.walk(root, skip_dirs=F.SKIP_DIRS), ["l.md", "x/y.md"])

    def test_rederive_never_remakes_a_link_the_walk_skips(self):
        os.symlink("node_modules", os.path.join(self.root, "nm"))
        os.symlink("../nm/pkg/readme.md", os.path.join(self.root, "docs", "through_a_folder_link.md"))
        staging = mkdtemp("hf-ih-staging-")
        self.addCleanup(shutil.rmtree, staging, True)
        walked = self.walk(self.root, skip_dirs=F.SKIP_DIRS, want=F._want)
        got = {}
        with mock.patch.object(C, "FIRST_ROOT", Path(self.root)), \
                mock.patch.object(C, "ROOT_PATHS", (Path(self.root),)), \
                mock.patch.object(C, "ROOTS", dict(C.ROOTS, file=[Path(self.root)])), \
                mock.patch.object(C, "log_event", lambda kind, **f: None):
            for name in sorted(os.listdir(os.path.join(self.root, "docs"))):
                got[name] = F.rederive("file:docs/" + name, staging)
        self.assertEqual(len(got), 8)
        for name in ("a.md", "b.md", "e.md", "through_a_folder_link.md"):
            with self.subTest(link=name):
                self.assertNotIn("docs/" + name, walked)
                self.assertIsNone(got[name], "rederive made a document the walk never reads")
        for name, doc in got.items():                    # every link: remade exactly when the walk reads it
            with self.subTest(link=name):
                self.assertEqual(doc is not None, "docs/" + name in walked)
        self.assertIn("docs/d.md", walked)
        with open(os.path.join(self.root, "ok", "real.md"), "rb") as fh:
            self.assertEqual((got["d.md"].path, got["d.md"].content_hash), ("docs/d.md", C.sha256_bytes(fh.read())))

# ====================================================================== text output

class TerminalTextChecks(object):
    def setUp(self):
        idx = C.P.index_db
        if not idx.exists():
            idx.parent.mkdir(parents=True, exist_ok=True)
            idx.write_bytes(b"")                     # the commands only check that an index exists
            self.addCleanup(lambda: idx.unlink() if idx.exists() else None)

    def cli(self, answer, *args):
        calls = []

        def fake_request(op, **kw):
            calls.append(op)
            return answer
        handlers = {}
        a = cli.parser(handlers).parse_args(list(args))
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(client, "request", fake_request), contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(err):
            rc = handlers[args[0]](a)
        self.assertEqual(calls, [args[0]])
        return rc, out.getvalue(), err.getvalue()

    def search_answer(self):
        return {"ok": True, "search_id": 7, "mode_used": "exact", "notes": [], "timings": {"total_ms": 12},
                "results": [{"rank": 1, "source": "file", "date": "2026-11-02", "doc_id": "file:notes/a.md",
                             "path": "notes/a.md", "title": "Plain title " + OSC_TITLE,
                             "snippet": "a snippet " + CSI8 + "31m in red " + OSC_LINK + ITERM},
                            {"rank": 2, "source": "page", "date": "2026-11-01", "doc_id": "page:https://example.org/b",
                             "path": "https://example.org/b", "title": "Page " + ESC + "[2J",
                             "page": {"url": "https://example.org/b" + OSC8 + "x", "fetched_at": "2026-11-01"},
                             "snippet": "page words"}]}

    def test_search_text_output_carries_no_control_characters(self):
        rc, out, _ = self.cli(self.search_answer(), "search", "tea" + ESC + "[31m", "--exact")
        self.assertEqual(rc, 0)
        no_controls(self, out)
        for words in ("Plain title", "a snippet", "in red", "click here", "page words", "1.", "2."):
            self.assertIn(words, out)

    def test_search_json_output_is_as_before(self):
        rc, out, _ = self.cli(self.search_answer(), "search", "tea", "--exact", "--json")
        self.assertEqual(rc, 0)
        self.assertIn(chr(92) + "u001b", out)          # json escapes C0 itself
        self.assertEqual(json.loads(out)["results"][0]["title"], "Plain title " + OSC_TITLE)

    def show_answer(self, chunks=True):
        doc = {"source": "file", "date": "2026-11-02", "title": "A title " + OSC_TITLE, "state": "live",
               "doc_id": "file:notes/a" + ESC + "[2J.md", "path": "notes/a" + ESC + "[2J.md",
               "extra": {"folder": "notes" + ESC + "[1m"}, "tags": [["ws", "Garden" + ESC + "[0m"]],
               "flags": ["flag" + BEL], "n_chunks": 1,
               "chunks": [{"seq": 0, "date": "2026-11-02",
                           "text": "line one\n" + TAB + "indented " + OSC_LINK + " and " + ITERM + chr(127) + " end",
                           "redactions": 0}] if chunks else []}
        return {"ok": True, "doc": doc}

    def test_show_text_output_carries_no_control_characters_but_tab_and_newline(self):
        rc, out, _ = self.cli(self.show_answer(), "show", "file:notes/a.md")
        self.assertEqual(rc, 0)
        no_controls(self, out)
        self.assertIn("line one\n" + TAB + "indented ", out)
        for words in ("A title", "notes/a", "click here", " end", "Garden", "flag"):
            self.assertIn(words, out)

    def test_show_json_output_is_as_before(self):
        rc, out, _ = self.cli(self.show_answer(), "show", "file:notes/a.md", "--json")
        self.assertEqual(rc, 0)
        self.assertEqual(json.loads(out)["title"], "A title " + OSC_TITLE)

    def test_a_missing_chunk_message_carries_no_control_characters(self):
        rc, out, err = self.cli(self.show_answer(chunks=False), "show", "file:notes/a.md", "--chunk", "5")
        self.assertNotEqual(rc, 0)
        no_controls(self, out + err)
        self.assertIn("has no chunk 5", err)

    def test_history_text_output_carries_no_control_characters(self):
        answer = {"ok": True, "owner_initiator": "owner",
                  "searches": [{"search_id": 4, "ts": "2026-11-02T09:00:00+00:00", "mode": "fast",
                                "mode_used": "fast", "initiator": "claude", "asker": "a tool" + ESC + "[31m",
                                "outcomes": [], "query": "where is the kettle " + OSC_TITLE + OSC_LINK}]}
        rc, out, _ = self.cli(answer, "history")
        self.assertEqual(rc, 0)
        no_controls(self, out)
        self.assertIn("where is the kettle", out)
        rc, out, _ = self.cli(answer, "history", "--json")
        self.assertEqual(json.loads(out)["searches"][0]["query"], "where is the kettle " + OSC_TITLE + OSC_LINK)

    def test_mark_text_output_carries_no_control_characters(self):
        answer = {"ok": True, "search_id": 4, "outcome": "used", "doc_ids": ["file:notes/a" + ESC + "[2J.md"],
                  "ranks": [1]}
        rc, out, _ = self.cli(answer, "mark", "4", "used", "1")
        self.assertEqual(rc, 0)
        no_controls(self, out)
        self.assertIn("search 4 marked used: file:notes/a", out)

    def forget_answer(self):
        return {"ok": True, "doc_id": "file:notes/a" + OSC_TITLE + ".md", "source": "file", "path": "notes/a.md",
                "skipped_by": "path", "chunks_deleted": 2}

    def test_forget_text_output_carries_no_control_characters(self):
        rc, out, _ = self.cli(self.forget_answer(), "forget", "file:notes/a.md")
        self.assertEqual(rc, 0)
        no_controls(self, out)
        self.assertIn("forgot file:notes/a", out)
        self.assertIn("(2 chunks)", out)
        rc, out, _ = self.cli(self.forget_answer(), "forget", "file:notes/a.md", "--json")
        self.assertEqual(json.loads(out)["doc_id"], "file:notes/a" + OSC_TITLE + ".md")

    def test_an_error_message_carries_no_control_characters(self):
        answer = {"ok": False, "error": "bad-request", "detail": "query " + ESC + "[2J" + OSC_LINK}
        rc, out, err = self.cli(answer, "search", "tea", "--exact")
        self.assertNotEqual(rc, 0)
        no_controls(self, out + err)
        self.assertIn("query ", err)
        self.assertIn("click here", err)
        e = io.StringIO()
        with contextlib.redirect_stderr(e):
            self.assertEqual(cli.die(5, "refused:" + TAB + "x" + ESC + "]0;t" + BEL + "\nsecond line"), 5)
        no_controls(self, e.getvalue())
        self.assertEqual(e.getvalue(), "hayfind: refused:" + TAB + "x]0;t\nsecond line\n")

    PAGE_URL = "https://example.org/a" + OSC_TITLE + "?b=1"
    PAGE_REASON = "HTTP 500 " + ESC + "[31m" + OSC_LINK

    def test_pages_list_text_output_carries_no_control_characters(self):
        rows = [("https://example.org/a?b=1", self.PAGE_URL, "error", self.PAGE_REASON, None, None, "convo", None,
                 500, 1, None, "2026-11-02T09:00:00+00:00")]

        def open_index(readonly=False):
            db = sqlite3.connect(":memory:")
            db.execute("CREATE TABLE pages(%s)" % ", ".join(L.COLS))
            db.executemany("INSERT INTO pages VALUES (%s)" % ",".join("?" * len(L.COLS)), rows)
            return db
        for args in ((), ("--json",)):
            out, err = io.StringIO(), io.StringIO()
            with mock.patch.object(C, "open_index", open_index), contextlib.redirect_stdout(out), \
                    contextlib.redirect_stderr(err):
                rc = L.main(["list"] + list(args))
            self.assertEqual(rc, 0, err.getvalue())
            if args:
                self.assertEqual((json.loads(out.getvalue())["url"], json.loads(out.getvalue())["reason"]),
                                 (self.PAGE_URL, self.PAGE_REASON))
            else:
                no_controls(self, out.getvalue())
                self.assertIn("error", out.getvalue())
                self.assertIn("https://example.org/a", out.getvalue())
                self.assertIn("HTTP 500 ", out.getvalue())

    def test_the_refetch_status_line_carries_no_control_characters(self):
        row = {"url_norm": "https://example.org/a?b=1", "url": self.PAGE_URL, "status": "error",
               "reason": self.PAGE_REASON, "snapshot": None}
        run = SimpleNamespace(engine_errors=0, incoming=Path(mkdtemp("hf-ih-incoming-")), stats=collections.Counter())
        noop = lambda *a, **k: None                     # noqa: E731
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(L, "_forgotten", lambda db, t: False), mock.patch.object(L, "_row", lambda db, t: row), \
                mock.patch.object(L, "Run", lambda *a, **k: run), mock.patch.object(L, "_start_run", noop), \
                mock.patch.object(L, "_sweep_incoming", noop), mock.patch.object(L, "rebuild_from_manifest", noop), \
                mock.patch.object(L, "sync_queue", noop), mock.patch.object(L, "fetch", noop), \
                mock.patch.object(L, "_end_run", lambda db, r, ok: collections.Counter()), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = L._cmd(SimpleNamespace(cmd="refetch"), None, None, "https://example.org/a?b=1")
        self.assertEqual(rc, 0, err.getvalue())
        no_controls(self, out.getvalue())
        self.assertIn("error  https://example.org/a", out.getvalue())
        self.assertIn("HTTP 500 ", out.getvalue())

