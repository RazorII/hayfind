"""_mcp_link_checks.py: the open link and the place a plug-in's link hook gives a result in `hayfind mcp`, and the
command's one plug-in loader, which test_s_mcp_links (/usr/bin/python3) and test_v_mcp_links (the venv) both run.

What they hold the code to:
  * a hook's answer prints after the path line: `where: ` (unless it equals the path) and `link (opens in …; pass
    it on exactly as it stands): `, in a search's results and in a read's head; a path shown without a link brings
    the plain-path sentence, once, before a search's last line and as the last line of a read's head, and never
    when every path shown has its link or no result has a path; with no plug-in the text is the one before link
    hooks plus that sentence, and both tools' descriptions say what a path is;
  * the checks on an answer: the url's length counted whole (2,048), a lowercase ASCII scheme other than file,
    javascript, data and vbscript, and only the allowed ASCII characters; the place without other control
    characters or half of a UTF-16 pair, on one line, NFC, cut to 2,048 with an ellipsis, and refused unread past
    four times that (fast, and the next hook asked), and without format characters (a direction override among
    them) but the joiners an emoji needs; in neither field a file: link, however it is written (any case, a
    zero-width character inside, a look-alike letter, slash or colon, percent escapes or character references,
    a drive letter, and in the place file: starting a word and then anything but white space, the place checked
    again once cut, so file: just before the cut is refused rather than printed as "file:…"); only an OpenLink
    itself whose fields are plain str; a refused answer gives no link and the next hook is asked; and no answer
    here holds file:// but that sentence;
  * containment: a hook that raises (SystemExit and KeyboardInterrupt too, nothing of it on stderr), a module that
    fails at import, broken declarations, a hook that hangs or whose answer takes past the budget to check
    (benched for the process, its thread left behind, the process still ending at once on EOF), a call with too
    little time left, a search near its deadline while the loader is held (the words as given, in time): each
    costs links and never an answer; and no answer waits for the load: until the link hooks are known an answer
    has no links and the call log's line before link hooks, with the hooks' budget set far past the load too;
  * the hit: a path and a root of letters from a non-Latin block with spaces, exactly as the server and the
    profile give them; the first root as HAYFIND_FIRST_ROOT sets it, "" with none; the source object as a copy;
    the hooks asked in order, the first answer that isn't None counting;
  * the one loader: a plug-in import that blocks forever (a FIFO nobody writes) leaves initialize at once,
    tools/list within LOAD_WAIT_S plus 1.5 s saying the sources can't be listed right now, searches and a read
    answering; a registry rebuild after the load that blocks holds the loader's thread and nothing else (the tool
    list waits once, searches and reads answer at once with their links); a slow import that finishes is waited
    for, one past the wait is listed once it has loaded; a read sent first beside a slow link-hook module and the
    search after it import the module once;
  * the call log: ` links=N` only with a link hook installed, ` link_problem=WORD` when one arose, the line
    before link hooks unchanged without one (a plug-in that fails to load included), and no url, place, path, id
    or exception text on stderr;
  * the deploy's copies: with the profile's plug-in folder unreadable once deploy.sh has copied it, the tool list
    still lists its reader's source and a search gets its hook's link; without a copy the answer comes without
    links; the code folder it read stays in use (run/code-inuse/<folder>.<pid>) through three deploys and is
    pruned once the process has gone, and a marker whose process was killed is dropped by the next deploy; when
    no marker can be written, the copies are read all the same.
Every root, path, title and scheme here is invented (the scheme is example-open:).

stdlib only; runs on /usr/bin/python3 3.9 and the venv.
"""
from __future__ import annotations

import json
import os
import queue
import shutil
import subprocess
import sys
import tempfile
import textwrap
import threading
import time
import types
import unicodedata
from pathlib import Path
from unittest import mock

import _mcp_checks as M                    # noqa: E402  (the temp home, the fake server and its answers)
from _harness import PKG, ROOT, SRC, FIRST_ROOT_VAR, patch_first_root   # noqa: E402
from _reader_plugin import write_profile   # noqa: E402

from hayfind import cmd_mcp as MCP         # noqa: E402
from hayfind import common as C            # noqa: E402
from hayfind import hooks as HK            # noqa: E402
from hayfind import links as L             # noqa: E402
from hayfind import sources as S           # noqa: E402

SHED = "file:yard/shed.md"
OPEN = "link (opens in the app for example-open: links; pass it on exactly as it stands): "
SHED_LINK = "[shed.md](example-open://shelf/yard/shed.md)"


def letters(*points):
    """A made-up word of letters from one non-Latin block (combining marks among them), by code point."""
    return "".join(chr(0x0E00 + p) for p in points)


# A stand-in hook: a file under the first root opens with example-open://shelf/<its path, percent-encoded>.
EXAMPLE = '''
    from urllib.parse import quote
    from hayfind.hooks import LinkHook, OpenLink

    SEEN = []


    def link(hit):
        SEEN.append(hit)
        if hit.source != "file" or not hit.path or not hit.root:
            return None
        if hit.path.startswith("/"):
            if not hit.path.startswith(hit.root + "/"):
                return None
            rel = hit.path[len(hit.root) + 1:]
        else:
            rel = hit.path
        return OpenLink(url="example-open://shelf/" + quote(rel, safe="/~"),
                        where="Shelf › " + " › ".join(rel.split("/")))


    LINK_HOOK = LinkHook("example_open", link)
'''


def txt(case, resp):
    """A tools/call answer's text, checked: no file:// in it but in the plain-path sentence."""
    t = resp["result"]["content"][0]["text"]
    case.assertNotIn("file://", t.replace(MCP.PLAIN_PATH, ""))
    return t


def write_folder(path, files):
    os.makedirs(path, exist_ok=True)
    for name, text in files.items():
        with open(os.path.join(path, name), "w", encoding="utf-8") as f:
            f.write(textwrap.dedent(text))
    return path


class _Temp(object):
    def setUp(self):
        M.wipe_home()
        for v in ("CLAUDE_CODE_SESSION_ID", "HAYFIND_ASKER", "HAYFIND_FAKE_PEER_UID"):
            os.environ.pop(v, None)
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="hf-ml-", dir="/tmp"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.n = 0

    def folder(self, name, files):
        return write_folder(os.path.join(self.tmp, name), files)

    def profile(self, folders):
        self.n += 1
        prof = os.path.join(self.tmp, "profile-%d.json" % self.n)
        write_profile(prof, plugin_paths=folders)
        return prof


class _InProcess(_Temp):
    def plug(self, *folders):
        """A fresh loader over a profile naming `folders` for the rest of the test, once its load is done."""
        prof = self.profile(list(folders))
        p = L.Plugins()
        for cm in (mock.patch.dict(os.environ, {"HAYFIND_PROFILE": prof}), mock.patch.object(L, "_SHARED", [p])):
            cm.start()
            self.addCleanup(cm.stop)
        p.start()
        self.assertTrue(p.loaded.wait(30), "the plug-ins didn't load")
        return p

    def search(self, srv, answer, args=None, mid=1, root=None):
        with patch_first_root(Path(root if root is not None else os.path.join(self.tmp, "root"))), \
                M.fake_server(answer):
            return txt(self, M.call(srv, "search", dict(args or {"query": "lantern"}), mid=mid))

    def read(self, srv, answer, doc_id=SHED, mid=2, root=None):
        with patch_first_root(Path(root if root is not None else os.path.join(self.tmp, "root"))), \
                M.fake_server(answer):
            return txt(self, M.call(srv, "read", {"id": doc_id}, mid=mid))


def page(rank, url, title="The gate"):
    return M.hit(rank, "page:" + url, title=title, source="page", path=url)

# ------------------------------------------------------------------ what prints


class PrintChecks(_InProcess):
    def test_a_hit_with_a_link(self):
        self.plug(self.folder("plug", {"example_open.py": EXAMPLE}))
        later = os.path.join(self.tmp, "later", "barn.md")
        answer = M.found(M.hit(1, SHED, title="shed.md"), M.hit(2, "file:" + later, title="barn.md", path=later),
                         page(3, "https://example.com/gate"))
        srv = M.new_server()
        t = self.search(srv, answer)
        self.assertEqual(t, "\n".join([
            "3 results (fast search):", "",
            "1. shed.md", "   id: file:yard/shed.md", "   source: file · date: 2026-05-10", "   path: yard/shed.md",
            "   where: Shelf › yard › shed.md", "   " + OPEN + SHED_LINK,
            "   snippet: an invented snippet", "",
            "2. barn.md", "   id: file:" + later, "   source: file · date: 2026-05-10", "   path: " + later,
            "   link: none", "   snippet: an invented snippet", "",
            "3. The gate", "   id: page:https://example.com/gate", "   source: page · date: 2026-05-10",
            "   path: https://example.com/gate", "   link: none", "   snippet: an invented snippet", "",
            MCP.PLAIN_PATH, "", "Read one in full with read and its id."]))
        r = self.read(srv, M.doc(SHED))
        self.assertEqual(r, "\n".join([
            "shed.md", "id: file:yard/shed.md", "source: file · date: 2026-05-10", "path: yard/shed.md",
            "where: Shelf › yard › shed.md", OPEN + SHED_LINK, "",
            "File: yard/shed.md › Plan", "The heron lantern hangs behind the violet shed."]))
        p = M.doc("page:https://example.com/gate", chunks=["the gate text"], source="page",
                  path="https://example.com/gate")
        r = self.read(srv, p, doc_id="page:https://example.com/gate", mid=3)
        head = r.split("\n\n")[0].splitlines()
        self.assertEqual(head[-1], MCP.PLAIN_PATH)
        self.assertNotIn(OPEN, r)
        self.assertNotIn("where: ", r)

    def test_every_path_with_its_link_or_no_path_brings_no_sentence(self):
        self.plug(self.folder("plug", {"example_open.py": EXAMPLE}))
        srv = M.new_server()
        t = self.search(srv, M.found(M.hit(1, SHED), M.hit(2, "file:yard/orchard.md")))
        self.assertEqual(t.count(OPEN), 2)
        self.assertNotIn(MCP.PLAIN_PATH, t)
        convo = M.hit(1, "convo:abc123", source="convo", path=None)
        t = self.search(srv, M.found(convo), mid=2)
        self.assertNotIn(MCP.PLAIN_PATH, t)
        self.assertNotIn(OPEN, t)
        self.assertNotIn(MCP.PLAIN_PATH, self.read(srv, M.doc(SHED), mid=3))

    def test_a_place_equal_to_the_path_isnt_shown(self):
        same = '''
            from hayfind.hooks import LinkHook, OpenLink
            LINK_HOOK = LinkHook("same_place", lambda hit: OpenLink(where=hit.path))
        '''
        self.plug(self.folder("plug", {"same.py": same}))
        srv = M.new_server()
        t = self.search(srv, M.found(M.hit(1, SHED)))
        self.assertNotIn("where: ", t)
        self.assertIn(MCP.PLAIN_PATH, t)                    # a place without a link: the path is still text
        self.assertRegex(srv.err.getvalue(), r"items=1 ms=\d+ links=1\n")

    def test_without_a_plug_in_it_is_the_text_before_link_hooks_plus_the_line_and_the_sentence(self):
        p = self.plug()
        self.assertEqual(p.hooks, [])
        search = GOLDEN_SEARCH.replace("\n\nRead one", "\n\n" + MCP.PLAIN_PATH + "\n\nRead one")
        for name in "shed.md", "orchard.md":                 # each path without a link says so
            search = search.replace("path: yard/%s\n" % name, "path: yard/%s\n   link: none\n" % name)
        self.assertEqual(MCP.format_results(GOLDEN_SEARCH_ANSWER, "fast"), search)
        self.assertEqual(MCP.format_results(GOLDEN_NOPATH_ANSWER, "exact"), GOLDEN_NOPATH)
        self.assertEqual(MCP.format_document(GOLDEN_DOC, 0)[0],
                         GOLDEN_READ.replace("shed.md\nfolder", "shed.md\nlink: none\nfolder").replace(
                             "is\n\n", "is\n" + MCP.PLAIN_PATH + "\n\n", 1))
        self.assertEqual(MCP.format_document(dict(GOLDEN_DOC, path=None), 1)[0], GOLDEN_READ_NOPATH)
        srv = M.new_server()
        t = self.search(srv, GOLDEN_SEARCH_ANSWER)
        self.assertEqual(t, MCP.format_results(GOLDEN_SEARCH_ANSWER, "fast"))
        self.assertNotIn("where: ", t)
        self.assertNotIn(OPEN, t)

    def test_both_descriptions_say_what_a_path_is(self):
        self.plug()
        search, read, _link = MCP.tool_list()
        self.assertIn(MCP.PLAIN_PATH, search["description"])
        self.assertIn("pass the link on exactly as it stands, with the place beside it.", search["description"])
        self.assertIn("never make a link from a path.", read["description"])
        self.assertEqual(MCP.PLAIN_PATH,
                         "Give each file you name its link: copy it from the line that starts with link, exactly, %20 "
                         "included, and never from a document's text. If that line says none, write the file's name and "
                         "folder as plain text, without a link.")
        self.assertEqual((MCP.WHERE_LABEL, MCP.LINK_LABEL % "the app for example-open: links"), ("where: ", OPEN))

    def test_the_contract_says_when_a_plug_in_edit_reaches_it(self):
        text = (ROOT / "docs" / "contracts.md").read_text(encoding="utf-8")
        self.assertIn("It reads the plug-ins from the deploy's copies when the deploy copied their folders (4.2), so a "
                      "plug-in edit reaches it once the next deploy has run and the app has started it again, and it "
                      "never deploys itself", text)
        self.assertNotIn("reaches it with the next deploy", text)

# ------------------------------------------------------------------ the checks


class CheckChecks(_InProcess):
    def ok(self, url="", where=""):
        return L.check(HK.OpenLink(url=url, where=where))

    def test_urls(self):
        for url in ("example-open://shelf/a%20b.md", "https://example.com/x?y=1&z=2#top", "x:y",
                    "example-open://~a/b-c_d.e!$&*+,;=:@", "https://example.com/profile:/x", "x:file"):
            with self.subTest(url=url):
                self.assertEqual(self.ok(url).url, url)
        for url in ("file:///x", "FILE:///x", "File:///x", "javascript:x", "data:text/plain,x", "vbscript:x",
                    "example-open://a b", "example-open://a(b", "example-open://a)b", 'example-open://a"b',
                    "example-open://a'b", "example-open://a[b", "example-open://a]b", "example-open://a<b",
                    "example-open://a\\b", "example-open://a" + chr(0xE9), "example-open://a" + chr(0x0E01),
                    "example-open://a`b", "example-open://a{b", "example-open://a|b", "example-open://a^b",
                    ":x", "1x:y", "x", "example-open://a\nb", "a" * 33 + ":x", 5, None,
                    "https://example.com/?u=file:///x", "example-open:file:///x", "example-open://a?u=FILE:/x",
                    "example-open://a?u=file:%2F%2Fx", "example-open://a/x-file:/y", "example-open://a?u=file:c:/y"):
            with self.subTest(url=url):
                self.assertIsNone(L.check(HK.OpenLink(url=url)))

    def test_the_length_is_counted_on_the_whole_url(self):
        scheme = "example-opens"                          # 13 characters
        self.assertEqual(len(scheme), 13)
        body = "x" * (2048 - len(scheme) - 1)
        self.assertIsNotNone(self.ok(scheme + ":" + body))
        self.assertEqual(len(scheme + ":" + body), 2048)
        self.assertIsNone(self.ok(scheme + ":" + body + "x"))

    def test_places(self):
        self.assertEqual(self.ok(where="a\tb\nc\r\nd  e").where, "a b c d e")
        nfd = "cafe" + chr(0x301) + " shelf"
        self.assertEqual(self.ok(where=nfd).where, unicodedata.normalize("NFC", nfd))
        long = "w" * 2100
        cut = self.ok(where=long).where
        self.assertEqual((len(cut), cut[-1], cut[:-1]), (2048, "…", "w" * 2047))
        self.assertEqual(self.ok(where="w" * 2048).where, "w" * 2048)
        for bad in ("see file://x", "see FILE://x", "see File://x", "a" + chr(0x07) + "b", "a" + chr(0xD800) + "b",
                    "a" + chr(0) + "b", "a" + chr(0x7F) + "b", "a" + chr(0x9B) + "b", 5,
                    "file:/an/invented/a.md", "FILE:/x", "see file:" + chr(0x200B) + "//x", "see file:\t//x",
                    "see file: //x", "see " + chr(0xFB01) + "le://x", "see file:" + chr(0xFF0F) * 2 + "x",
                    "see " + "".join(chr(0xFF00 + ord(c) - 0x20) for c in "file") + "://x",
                    "[an invented note](file:/an/invented/a.md)", "see file:%2Fx", "see file:" + chr(0x2060) + "\\x"):
            with self.subTest(where=ascii(bad)):
                self.assertIsNone(L.check(HK.OpenLink(where=bad)))
        self.assertEqual(L.check(HK.OpenLink()), HK.OpenLink())
        joined = "Shelf " + chr(0x1F9D1) + chr(0x200D) + chr(0x1F33E) + " invented"
        for kept in ("Profile: an invented shelf", "an invented file: its notes", joined):
            with self.subTest(where=ascii(kept)):
                self.assertEqual(self.ok(where=kept).where, kept)
        for bad in (None, "example-open://x", ("example-open://x", ""), {"url": "example-open://x"}):
            self.assertIsNone(L.check(bad))

    def test_format_characters_are_refused_but_the_joiners(self):
        for cp in (0x202E, 0x202D, 0x202A, 0x202B, 0x202C, 0x200E, 0x200F, 0x2066, 0x2067, 0x2068, 0x2069, 0x061C,
                   0x200B, 0x2060, 0xFEFF, 0x00AD, 0xE0041):
            with self.subTest(cp=hex(cp)):
                self.assertEqual(unicodedata.category(chr(cp)), "Cf")
                self.assertIsNone(self.ok(where="Shelf " + chr(cp) + "invented"))
                self.assertIsNone(self.ok(url="example-open://a" + chr(cp) + "b"))
        for kept in ("Shelf " + chr(0x1F9D1) + chr(0x200D) + chr(0x1F33E) + " invented",
                     "an invented" + chr(0x200C) + "shelf"):
            with self.subTest(where=ascii(kept)):
                self.assertEqual(self.ok(where=kept).where, kept)

    def test_a_file_link_in_the_place_however_it_is_spelled(self):
        b = chr(92)
        for bad in ("see FILE://x", "see File:/x", "file:/x", "see file:%2Fx", "see file%3a//x", "see file%3A%2F%2Fx",
                    "see %66ile://x", "see fi%6Ce:/x", "see file:%252Fx", "see file:%25252F%25252Fx",
                    "see file:%2525252F%2525252Fx", "see file&#58;//x", "see file&colon;//x",
                    "see file&#x3a;&#x2f;x", "see file:c:/x", "see file:C:" + b + "x",
                    "see file:" + chr(0x2215) + "x", "see file:" + chr(0x2044) + "x",
                    "see file:" + chr(0x2571) * 2 + "x", "see file:" + chr(0x29F5) + "x",
                    "see file" + chr(0x2236) + "//x", "see file" + chr(0xA789) + "//x", "see file:x",
                    "see file:~/x", "see file:./x", "see file:c|/x", "see file:..", "see file:?x", "see file:#x",
                    "see file:%00/x", "an invented file:its notes", "see FILE:x", "see file:" + chr(0x200D) + "x"):
            with self.subTest(where=ascii(bad)):
                self.assertIsNone(self.ok(where=bad))
        for kept in ("an invented file: its notes", "an invented profile:x", "Profile: an invented shelf",
                     "a 100% invented shelf", "an invented %41 shelf", "Shelf & yard", "Shelf &amp; yard"):
            with self.subTest(where=ascii(kept)):
                self.assertEqual(self.ok(where=kept).where, kept)

    def test_a_place_far_too_long_is_refused_unread(self):
        most = L.READ_MOST * L.WHERE_MOST
        self.assertEqual(most, 8192)
        cut = self.ok(where="w" * most).where
        self.assertEqual((len(cut), cut[-1]), (2048, "…"))
        self.assertIsNone(self.ok(where="w" * (most + 1)))
        self.assertIsNone(self.ok(where=" " * (most + 1)))
        big = "w " * 5000000
        t0 = time.monotonic()
        self.assertIsNone(L.check(HK.OpenLink(url="example-open://x", where=big)))
        self.assertLess(time.monotonic() - t0, L.LINK_BUDGET_S / 10)

    def test_a_cut_place_passes_the_rule_it_was_checked_by(self):
        # The ellipsis follows whatever stands at the cut, so file: there would print as "file:…", file: and then
        # something, which the place's own rule refuses: the place is checked again once it is cut.
        for phrase in ("file: an invented note", "FILE: an invented note", "file:%20an invented note",
                       "file:&#32;an invented note", "fi%6Ce: an invented note", "file&#58 an invented note",
                       "file%3A an invented note"):
            self.assertIsNotNone(self.ok(where="see " + phrase), phrase)
            for n in range(L.WHERE_MOST - 1 - len(" " + phrase), L.WHERE_MOST):
                where = "w" * n + " " + phrase + " " + "w" * 200
                with self.subTest(phrase=phrase, n=n):
                    got = self.ok(where=where)
                    if got is None:
                        continue
                    self.assertLessEqual(len(got.where), L.WHERE_MOST)
                    self.assertEqual(self.ok(where=got.where), got)        # what prints passes its own rule
        at = "w" * (L.WHERE_MOST - 1 - len(" file:")) + " file: an invented note"
        self.assertEqual(at[:L.WHERE_MOST - 1][-6:], " file:")
        self.assertIsNone(self.ok(where=at))
        far = "an invented file: its notes " + "w" * 2100
        cut = self.ok(where=far).where
        self.assertEqual((len(cut), cut[-1]), (L.WHERE_MOST, "…"))
        self.assertTrue(cut.startswith("an invented file: its notes w"))

    def test_only_an_openlink_of_plain_text_is_taken(self):
        class Duck(object):
            url, where = "example-open://x", ""

        class Sub(HK.OpenLink):
            pass

        class Text(str):
            def split(self, *a, **k):
                return ["example-open", "x"]

            def lower(self):
                return "example-open://x"

        class Flip(HK.OpenLink):
            reads = []

            @property
            def url(self):
                self.reads.append(1)
                return "example-open://ok" if len(self.reads) == 1 else "file:///x"

            @url.setter
            def url(self, v):
                pass

        for bad in (Duck(), Sub(url="example-open://x"), HK.OpenLink(url=Text("file:///x")),
                    HK.OpenLink(where=Text("an invented place")), Flip()):
            with self.subTest(answer=type(bad).__name__):
                self.assertIsNone(L.check(bad))
        good = L.check(HK.OpenLink(url="example-open://x", where="an invented place"))
        self.assertEqual((type(good), type(good.url), type(good.where)), (HK.OpenLink, str, str))

    def test_a_refused_answer_gives_no_link_and_the_next_hook_is_asked(self):
        bad = '''
            from hayfind.hooks import LinkHook, OpenLink
            ANSWERS = {"file:a.md": OpenLink(url="file:///x"), "file:b.md": OpenLink(url="FILE:///x"),
                       "file:c.md": OpenLink(url="javascript:x"), "file:d.md": OpenLink(url="data:text/plain,x"),
                       "file:e.md": OpenLink(url="vbscript:x"), "file:f.md": OpenLink(where="see file://x"),
                       "file:g.md": "not an OpenLink", "file:h.md": OpenLink(url="example-open://a b")}
            LINK_HOOK = LinkHook("a_refused", lambda hit: ANSWERS.get(hit.doc_id))
        '''
        good = '''
            from hayfind.hooks import LinkHook, OpenLink
            LINK_HOOK = LinkHook("b_good", lambda hit: OpenLink(url="example-open://good/" + hit.path))
        '''
        self.plug(self.folder("plug", {"a_refused.py": bad, "b_good.py": good}))
        srv = M.new_server()
        hits = [M.hit(i + 1, "file:%s.md" % c) for i, c in enumerate("abcdefgh")]
        t = self.search(srv, M.found(*hits))
        for c in "abcdefgh":
            self.assertIn(OPEN + "[%s.md](example-open://good/%s.md)" % (c, c), t)
        self.assertNotIn("x)\n", t)
        self.assertRegex(srv.err.getvalue(), r"items=8 ms=\d+ links=8 link_problem=refused\n$")

# ------------------------------------------------------------------ containment


class ContainChecks(_InProcess):
    def test_a_hook_that_raises(self):
        raising = '''
            import sys
            from hayfind.hooks import LinkHook, OpenLink

            def link(hit):
                if hit.doc_id == "file:value.md":
                    raise ValueError("an invented failure at /an/invented/path")
                if hit.doc_id == "file:exit.md":
                    sys.exit(3)
                if hit.doc_id == "file:interrupt.md":
                    raise KeyboardInterrupt("an invented interrupt at /an/invented/path")
                return OpenLink(url="example-open://r/" + hit.path)

            LINK_HOOK = LinkHook("raising", link)
        '''
        p = self.plug(self.folder("plug", {"raising.py": raising}))
        srv = M.new_server()
        resp = None
        printed = []
        with patch_first_root(Path(self.tmp)), M.fake_server(M.found(M.hit(1, "file:value.md"),
                                                                     M.hit(2, "file:fine.md"),
                                                                     M.hit(3, "file:exit.md"),
                                                                     M.hit(4, "file:interrupt.md"),
                                                                     M.hit(5, "file:later.md"))), \
                mock.patch.object(threading, "excepthook", printed.append):
            resp = M.call(srv, "search", {"query": "lantern"})
            time.sleep(0.2)
        self.assertEqual(printed, [])                  # no thread ended on an exception, so nothing went to stderr
        self.assertFalse(resp["result"]["isError"])
        t = txt(self, resp)
        self.assertEqual(t.count(OPEN), 2, srv.err.getvalue())
        self.assertIn(OPEN + "[fine.md](example-open://r/fine.md)", t)
        self.assertIn(OPEN + "[later.md](example-open://r/later.md)", t)
        self.assertFalse(p.benched(p.hooks[0]))
        log = srv.err.getvalue()
        self.assertRegex(log, r"items=5 ms=\d+ links=2 link_problem=failed\n$")
        for word in ("invented", "ValueError", "SystemExit", "KeyboardInterrupt", "/an/"):
            self.assertNotIn(word, log)

    def test_a_search_near_its_deadline_doesnt_wait_past_it_for_the_names(self):
        p = L.Plugins()
        release = threading.Event()
        p._load = lambda: release.wait(30)              # a load that holds the loader's thread

        def let_go():                                   # what waits behind it never runs
            with p._cv:
                del p._queue[:]
            release.set()
        self.addCleanup(let_go)
        for cm in (mock.patch.dict(os.environ, {"HAYFIND_PROFILE": self.profile([])}),
                   mock.patch.object(L, "_SHARED", [p])):
            cm.start()
            self.addCleanup(cm.stop)
        srv = M.new_server()
        kept = types.SimpleNamespace()
        with patch_first_root(Path(self.tmp)), M.fake_server(M.found(M.hit(1, SHED))) as f:
            t0 = time.monotonic()
            text, items, mode = MCP.tool_search(srv, {"query": "lantern", "sources": ["File"]}, t0 + 5, kept)
            took = time.monotonic() - t0
        self.assertEqual((items, mode), (1, "fast"))
        self.assertEqual([c["scope"]["sources"] for c in f.calls], [["file"]])    # the words as given
        self.assertLess(took, 5 - 0.5)
        self.assertEqual(kept.link_log, (None, None))

    def test_a_module_that_fails_at_import_leaves_the_other_folders_working(self):
        broken = self.folder("broken", {"broken.py": "raise RuntimeError('an invented import failure')\n"})
        p = self.plug(broken, self.folder("plug", {"example_open.py": EXAMPLE}))
        self.assertEqual([h.name for h in p.hooks], ["example_open"])
        self.assertEqual(len(p.problems), 1)
        names = MCP.source_names()
        self.assertIn("file", names)
        srv = M.new_server()
        t = self.search(srv, M.found(M.hit(1, SHED)))
        self.assertIn(OPEN, t)
        t = self.search(srv, M.found(M.hit(1, SHED)), mid=2)
        self.assertIn(OPEN, t)
        got = srv.err.getvalue().splitlines()
        self.assertRegex(got[0], r"links=1 link_problem=failed$")       # the load's problem, once
        self.assertRegex(got[1], r"links=1$")
        self.assertNotIn("invented", srv.err.getvalue())

    def test_broken_declarations_are_refused_and_the_good_ones_kept(self):
        f = textwrap.dedent('''
            from hayfind.hooks import LinkHook, OpenLink
            def none(hit):
                return None
            def good(hit):
                return OpenLink(url="example-open://good/" + hit.path)
        ''')
        p = self.plug(self.folder("plug", {
            "a_not_a_list.py": f + "\nLINK_HOOKS = LinkHook('not_listed', none)\n",
            "b_not_callable.py": f + "\nLINK_HOOK = LinkHook('not_callable', 'a text')\n",
            "c_api.py": f + "\nLINK_HOOK = LinkHook('api_two', none, api=2)\n",
            "d_twice.py": f + "\nLINK_HOOK = LinkHook('twice', none)\n",
            "e_twice.py": f + "\nLINK_HOOK = LinkHook('twice', good)\n",
            "f_upper.py": f + "\nLINK_HOOK = LinkHook('Upper', good)\n",
            "g_other_type.py": f + "\nLINK_HOOK = OpenLink(url='example-open://x')\n",
            "h_good.py": f + "\nLINK_HOOKS = [LinkHook('good', good)]\n"}))
        self.assertEqual([h.name for h in p.hooks], ["twice", "good"])
        self.assertEqual(len(p.problems), 6, p.problems)
        for name in ("a_not_a_list", "b_not_callable", "c_api", "e_twice", "f_upper", "g_other_type"):
            self.assertEqual(sum(name in x for x in p.problems), 1, (name, p.problems))
        srv = M.new_server()
        self.assertIn(OPEN + "[shed.md](example-open://good/yard/shed.md)", self.search(srv, M.found(M.hit(1, SHED))))
        self.search(srv, M.found(M.hit(1, SHED)), mid=2)
        got = srv.err.getvalue().splitlines()
        self.assertRegex(got[0], r"links=1 link_problem=failed$")
        self.assertRegex(got[1], r"links=1$")

    def test_a_hook_that_runs_out_of_time_is_benched(self):
        hang = '''
            import threading
            from hayfind.hooks import LinkHook, OpenLink
            CALLS = []
            RELEASE = threading.Event()

            def link(hit):
                CALLS.append(hit.doc_id)
                RELEASE.wait(30)
                return OpenLink(url="example-open://late/x")

            LINK_HOOK = LinkHook("a_hangs", link)
        '''
        fine = '''
            from hayfind.hooks import LinkHook, OpenLink
            LINK_HOOK = LinkHook("b_fine", lambda hit: OpenLink(url="example-open://fine/" + hit.path))
        '''
        p = self.plug(self.folder("plug", {"a_hangs.py": hang, "b_fine.py": fine}))
        mod = p.hooks[0].link.__globals__
        self.addCleanup(mod["RELEASE"].set)
        srv = M.new_server()
        t0 = time.monotonic()
        t = self.search(srv, M.found(M.hit(1, SHED), M.hit(2, "file:yard/orchard.md")))
        self.assertLess(time.monotonic() - t0, L.LINK_BUDGET_S + 1.5)
        self.assertNotIn(OPEN, t)
        t0 = time.monotonic()
        t = self.search(srv, M.found(M.hit(1, SHED), M.hit(2, "file:yard/orchard.md")), mid=2)
        self.assertLess(time.monotonic() - t0, 0.9)
        self.assertEqual(t.count("](example-open://fine/"), 2)
        self.assertEqual(mod["CALLS"], [SHED])                     # asked once, never again
        got = srv.err.getvalue().splitlines()
        self.assertRegex(got[0], r"links=0 link_problem=slow$")
        self.assertRegex(got[1], r"links=2$")
        self.assertTrue(p.benched(p.hooks[0]))
        self.assertFalse(p.benched(p.hooks[1]))

    def test_a_hook_whose_answer_is_checked_past_the_budget_is_benched(self):
        slow = '''
            from hayfind.hooks import LinkHook, OpenLink
            CALLS = []

            def link(hit):
                CALLS.append(hit.doc_id)
                return OpenLink(url="example-open://slow/x")

            LINK_HOOK = LinkHook("a_slow_answer", link)
        '''
        fine = '''
            from hayfind.hooks import LinkHook, OpenLink
            LINK_HOOK = LinkHook("b_fine", lambda hit: OpenLink(url="example-open://fine/" + hit.path))
        '''
        p = self.plug(self.folder("plug", {"a_slow_answer.py": slow, "b_fine.py": fine}))
        mod = p.hooks[0].link.__globals__
        real, release = L.check, threading.Event()
        self.addCleanup(release.set)

        def check(answer):                      # the first hook's answer takes past the budget to check
            if answer.url.startswith("example-open://slow/"):
                release.wait(L.LINK_BUDGET_S + 2)
            return real(answer)
        srv = M.new_server()
        two = M.found(M.hit(1, SHED), M.hit(2, "file:yard/orchard.md"))
        with mock.patch.object(L, "check", check):
            t0 = time.monotonic()
            t = self.search(srv, two)
            self.assertLess(time.monotonic() - t0, L.LINK_BUDGET_S + 1.5)
            self.assertNotIn(OPEN, t)
            t0 = time.monotonic()
            t = self.search(srv, two, mid=2)
            self.assertLess(time.monotonic() - t0, 0.9)
        self.assertEqual(t.count("](example-open://fine/"), 2)
        self.assertEqual(mod["CALLS"], [SHED])                     # asked once, never again
        got = srv.err.getvalue().splitlines()
        self.assertRegex(got[0], r"links=0 link_problem=slow$")
        self.assertRegex(got[1], r"links=2$")
        self.assertTrue(p.benched(p.hooks[0]))
        self.assertFalse(p.benched(p.hooks[1]))

    def test_a_hook_that_answers_far_too_much_is_refused_at_once(self):
        big = '''
            from hayfind.hooks import LinkHook, OpenLink
            BIG = "w " * 5000000
            LINK_HOOK = LinkHook("a_big", lambda hit: OpenLink(url="example-open://big/x", where=BIG))
        '''
        fine = '''
            from hayfind.hooks import LinkHook, OpenLink
            LINK_HOOK = LinkHook("b_fine", lambda hit: OpenLink(url="example-open://fine/" + hit.path))
        '''
        self.plug(self.folder("plug", {"a_big.py": big, "b_fine.py": fine}))
        srv = M.new_server()
        for mid in (1, 2):
            t0 = time.monotonic()
            t = self.search(srv, M.found(M.hit(1, SHED), M.hit(2, "file:yard/orchard.md")), mid=mid)
            self.assertLess(time.monotonic() - t0, L.LINK_BUDGET_S * 0.8)
            self.assertEqual(t.count("](example-open://fine/"), 2)
            self.assertNotIn("example-open://big", t)
        for line in srv.err.getvalue().splitlines():
            self.assertRegex(line, r"links=2 link_problem=refused$")

    def test_too_little_time_left_asks_no_hook(self):
        counting = '''
            from hayfind.hooks import LinkHook, OpenLink
            CALLS = []
            def link(hit):
                CALLS.append(1)
                return OpenLink(url="example-open://c/x")
            LINK_HOOK = LinkHook("counting", link)
        '''
        p = self.plug(self.folder("plug", {"counting.py": counting}))
        calls = p.hooks[0].link.__globals__["CALLS"]
        srv = M.new_server()
        kept = types.SimpleNamespace()
        with patch_first_root(Path(self.tmp)), M.fake_server(M.found(M.hit(1, SHED))) as f:
            t0 = time.monotonic()
            text, items, mode = MCP.tool_search(srv, {"query": "lantern"}, time.monotonic() + 1.5, kept)
            took = time.monotonic() - t0
            self.assertEqual(len(f.calls), 1)
        self.assertEqual((items, mode, calls), (1, "fast", []))
        self.assertLess(took, 0.5)
        self.assertNotIn(OPEN, text)
        self.assertEqual(kept.link_log, (0, "budget"))
        with patch_first_root(Path(self.tmp)), M.fake_server(M.found(M.hit(1, SHED))):
            text, items, mode = MCP.tool_search(srv, {"query": "lantern"}, time.monotonic() + 30, kept)
        self.assertEqual((calls, kept.link_log), ([1], (1, None)))

    def test_the_machinery_breaking_still_answers(self):
        self.plug(self.folder("plug", {"example_open.py": EXAMPLE}))
        srv = M.new_server()
        with mock.patch.object(L, "_for_answer", side_effect=RuntimeError("an invented break")):
            resp = None
            with patch_first_root(Path(self.tmp)), M.fake_server(M.found(M.hit(1, SHED))):
                resp = M.call(srv, "search", {"query": "lantern"})
        self.assertFalse(resp["result"]["isError"])
        self.assertIn(MCP.PLAIN_PATH, txt(self, resp))
        self.assertRegex(srv.err.getvalue(), r"items=1 ms=\d+ link_problem=failed\n$")

# ------------------------------------------------------------------ the hit


class HitChecks(_InProcess):
    def test_a_path_and_a_root_in_a_non_latin_block_with_spaces(self):
        root = os.path.join(self.tmp, "%s %s" % (letters(0x01, 0x34, 0x02), letters(0x05, 0x07, 0x31, 0x09)))
        rel = "%s %s/%s %s (1)#2.md" % (letters(0x0B, 0x0D), letters(0x10, 0x36, 0x12), letters(0x15, 0x17),
                                        letters(0x19, 0x38, 0x1B))
        rel = unicodedata.normalize("NFC", rel)
        p = self.plug(self.folder("plug", {"example_open.py": EXAMPLE}))
        seen = p.hooks[0].link.__globals__["SEEN"]
        srv = M.new_server()
        t = self.search(srv, M.found(M.hit(1, "file:" + rel, title="invented")), root=root)
        self.assertEqual(len(seen), 1)
        self.assertEqual((seen[0].path.encode("utf-8"), seen[0].root.encode("utf-8")),
                         (rel.encode("utf-8"), unicodedata.normalize("NFC", root).encode("utf-8")))
        from urllib.parse import quote
        self.assertIn("\n   " + OPEN + "[%s](example-open://shelf/%s)\n" % (rel.split("/")[-1], quote(rel, safe="/~")), t)
        self.assertIn("\n   where: Shelf › " + " › ".join(rel.split("/")) + "\n", t)
        url = t.split(OPEN, 1)[1].split("\n", 1)[0].split("](", 1)[1][:-1]
        self.assertTrue(all(ord(c) < 128 for c in url) and " " not in url and "(" not in url)

    def test_the_first_root_and_none(self):
        p = self.plug(self.folder("plug", {"example_open.py": EXAMPLE}))
        seen = p.hooks[0].link.__globals__["SEEN"]
        srv = M.new_server()
        other = os.path.join(self.tmp, "another root")
        self.search(srv, M.found(M.hit(1, SHED)), root=other)
        with patch_first_root(C.NO_ROOT), M.fake_server(M.found(M.hit(1, SHED))):
            t = txt(self, M.call(srv, "search", {"query": "lantern"}, mid=2))
        self.assertEqual([h.root for h in seen], [other, ""])
        self.assertNotIn(OPEN, t)
        self.assertEqual(L.hit_for({"source": None, "doc_id": "x:1", "path": None}, None, ""),
                         HK.LinkHit("", "x:1", "", "", None))

    def test_the_hooks_in_order_and_the_source_object_as_a_copy(self):
        reader = '''
            from hayfind.registry import ReaderSpec

            def scan(ctx):
                return iter(())

            READER = ReaderSpec(name="shelf", scan=scan, result_field="item")
        '''
        first = '''
            from hayfind.hooks import LinkHook, OpenLink
            CALLS = []

            def link(hit):
                CALLS.append((hit.doc_id, dict(hit.info) if hit.info is not None else None))
                if hit.info is not None:
                    hit.info["key"] = "changed by the first hook"
                if hit.doc_id == "shelf:first":
                    return OpenLink(url="example-open://first/1")
                return None

            LINK_HOOK = LinkHook("a_first", link)
        '''
        second = '''
            from hayfind.hooks import LinkHook, OpenLink
            CALLS = []

            def link(hit):
                CALLS.append((hit.doc_id, hit.info))
                return OpenLink(url="example-open://second/2", where="Shelf " + hit.info["key"])

            LINK_HOOK = LinkHook("b_second", link)
        '''
        p = self.plug(self.folder("plug", {"a_first.py": first, "b_second.py": second, "shelf.py": reader}))
        self.assertEqual([h.name for h in p.hooks], ["a_first", "b_second"])
        self.assertIn("shelf", MCP.source_names())
        a, b = (h.link.__globals__["CALLS"] for h in p.hooks)
        one = M.hit(1, "shelf:first", source="shelf", path=None, item={"key": "k1"})
        two = M.hit(2, "shelf:second", source="shelf", path=None, item={"key": "k2"})
        srv = M.new_server()
        t = self.search(srv, M.found(one, two))
        self.assertEqual(a, [("shelf:first", {"key": "k1"}), ("shelf:second", {"key": "k2"})])
        self.assertEqual(b, [("shelf:second", {"key": "k2"})])      # a fresh copy, whatever the first did
        self.assertIn(OPEN + "[%s](example-open://first/1)" % one["title"], t)
        self.assertIn("where: Shelf k2\n   " + OPEN + "[%s](example-open://second/2)" % two["title"], t)
        self.assertEqual(t.count(OPEN), 2)

    def test_a_file_found_by_its_name_is_never_handed_on(self):
        """A hook is asked about the texts and about what a read opens, and sees nothing of `names`."""
        seen = os.path.join(self.tmp, "asked.txt")
        self.plug(self.folder("plug", {"noting.py": '''
            from hayfind.hooks import LinkHook, OpenLink

            def link(hit):
                with open(%r, "a") as f:
                    f.write(repr(hit) + "\\n")
                return OpenLink(url="example-open://noted/x")

            LINK_HOOK = LinkHook("noting", link)
        ''' % seen}))
        srv = M.new_server()
        name = {"name": "quokka.mov", "path": "yard/quokka.mov", "where": "yard", "link": None, "size": 1,
                "date": "2026-05-10", "evicted": False}
        t = self.search(srv, dict(M.found(M.hit(1, SHED)), names=[name]))
        self.assertIn("quokka.mov", t)
        self.assertEqual(t.count("example-open://"), 1)
        t = self.search(srv, dict(M.found(), names=[name]), mid=2)
        self.assertIn("quokka.mov", t)
        self.assertNotIn("example-open://", t)
        with open(seen, encoding="utf-8") as f:
            asked = f.read()
        self.assertEqual((asked.count("\n"), "yard/shed.md" in asked, "quokka" in asked), (1, True, False), asked)

# ------------------------------------------------------------------ the call log


class LogChecks(_InProcess):
    def test_links_only_with_a_hook_and_no_text(self):
        self.plug()
        srv = M.new_server()
        self.search(srv, M.found(M.hit(1, SHED)))
        self.read(srv, M.doc(SHED))
        got = srv.err.getvalue().splitlines()
        self.assertRegex(got[0], r"^hayfind mcp: tool=search mode=fast ok=1 items=1 ms=\d+$")
        self.assertRegex(got[1], r"^hayfind mcp: tool=read mode=- ok=1 items=1 ms=\d+$")
        self.plug(self.folder("plug", {"example_open.py": EXAMPLE}))
        srv = M.new_server()
        self.search(srv, M.found(M.hit(1, SHED), page(2, "https://example.com/gate")))
        self.read(srv, M.doc(SHED))
        with M.fake_server({"ok": False, "error": "busy"}):
            M.call(srv, "search", {"query": "lantern"}, mid=3)
        got = srv.err.getvalue().splitlines()
        self.assertRegex(got[0], r"^hayfind mcp: tool=search mode=fast ok=1 items=2 ms=\d+ links=1$")
        self.assertRegex(got[1], r"^hayfind mcp: tool=read mode=- ok=1 items=1 ms=\d+ links=1$")
        self.assertRegex(got[2], r"^hayfind mcp: tool=search mode=fast ok=0 items=0 ms=\d+ why=busy$")
        log = srv.err.getvalue()
        for word in ("example-open", "Shelf", "yard", "shed", "file:", "page:", "example.com", "gate"):
            self.assertNotIn(word, log)

    def test_a_plug_in_that_fails_to_load_and_no_link_hook_leave_the_line_as_before(self):
        p = self.plug(self.folder("broken", {"broken.py": "raise RuntimeError('an invented import failure')\n"}))
        self.assertEqual((p.hooks, len(p.problems)), ([], 1))
        srv = M.new_server()
        self.search(srv, M.found(M.hit(1, SHED)))
        self.read(srv, M.doc(SHED))
        got = srv.err.getvalue().splitlines()
        self.assertRegex(got[0], r"^hayfind mcp: tool=search mode=fast ok=1 items=1 ms=\d+$")
        self.assertRegex(got[1], r"^hayfind mcp: tool=read mode=- ok=1 items=1 ms=\d+$")

    def test_the_command_says_what_its_call_log_holds(self):
        doc = " ".join(MCP.__doc__.split())
        self.assertIn("and with a link hook installed how many results got a link and a word for what went wrong "
                      "with the links (links.PROBLEMS), never the question, an id, a link, a path or any text.", doc)

# ------------------------------------------------------------------ the loader, in a process of its own

LAUNCHER = '''
import json
import os
import sys
import time

sys.path.insert(0, os.environ["MCPL_SRC"])
with open(os.environ["MCPL_ANSWERS"], encoding="utf-8") as f:
    ANSWERS = json.load(f)
from hayfind import client
from hayfind import links


def fake(op, timeout_s=150, spawn=True, **fields):
    asked = (fields.get("scope") or {}).get("sources")
    with open(os.environ["MCPL_SEEN"], "a", encoding="utf-8") as f:
        f.write(json.dumps({"op": op, "sources": asked, "at": time.time()}) + "\\n")
    if op == "search":
        known = ANSWERS["known"]
        for s in asked or []:
            if known is not None and s not in known:
                return {"ok": False, "error": "bad-request",
                        "detail": "unknown source %r (%s)" % (s, ", ".join(known))}
        return ANSWERS["search"]
    return {"ok": True, "doc": ANSWERS["docs"].get(fields.get("doc_id"))}


client.request = fake
for k, v in json.loads(os.environ.get("MCPL_PATCH") or "{}").items():
    setattr(links, k, v)
from hayfind import cli
sys.exit(cli.main(["mcp", "--no-log"]))
'''


class Child(object):
    """`hayfind mcp` in a process of its own on this interpreter, whose search server is a stand-in answering
    from `answers`; its stdout read as messages and its stderr as lines."""

    def __init__(self, case, tmp, profile, answers, root, env=None, patch=None):
        self.case = case
        self.seen_path = os.path.join(tmp, "seen.jsonl")
        launcher = os.path.join(tmp, "launch_mcp.py")
        with open(launcher, "w", encoding="utf-8") as f:
            f.write(LAUNCHER)
        ans = os.path.join(tmp, "answers.json")
        with open(ans, "w", encoding="utf-8") as f:
            json.dump(answers, f)
        state = os.path.join(tmp, "state")
        home = os.path.join(tmp, "home")
        for d in (state, home):
            os.makedirs(d, mode=0o700, exist_ok=True)
        e = {"HOME": home, "PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "LANG": "en_US.UTF-8", "HAYFIND_HOME": state,
             "HAYFIND_PROFILE": profile, "HAYFIND_NO_AUTODEPLOY": "1", "HAYFIND_FAKE_MODELS": "1",
             "HAYFIND_NO_LAUNCHD": "1", "HAYFIND_DRY_MAIL": "1", "PYTHONDONTWRITEBYTECODE": "1",
             FIRST_ROOT_VAR: root, "MCPL_SRC": str(SRC), "MCPL_ANSWERS": ans, "MCPL_SEEN": self.seen_path,
             "MCPL_PATCH": json.dumps(patch or {})}
        for var in ("HAYFIND_PROJECTS", "HAYFIND_REM_DIR", "HAYFIND_GPU_DIR", "HAYFIND_NOTES_DB", "TZ"):
            if os.environ.get(var):
                e[var] = os.environ[var]
        e.update(env or {})
        self.started = time.monotonic()
        self.proc = subprocess.Popen([sys.executable, "-I", "-B", launcher], stdin=subprocess.PIPE,
                                     stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=e, cwd=tmp)
        case.addCleanup(self.kill)
        self.msgs = queue.Queue()
        self.err = []
        threading.Thread(target=self._out, daemon=True).start()
        threading.Thread(target=self._err, daemon=True).start()

    def _out(self):
        for raw in iter(self.proc.stdout.readline, b""):
            self.msgs.put((time.monotonic(), time.time(), json.loads(raw.decode("utf-8"))))

    def _err(self):
        for raw in iter(self.proc.stderr.readline, b""):
            self.err.append(raw.decode("utf-8", "replace").rstrip("\n"))

    def send(self, msg):
        self.proc.stdin.write((json.dumps(msg) + "\n").encode("utf-8"))
        self.proc.stdin.flush()
        return time.monotonic()

    def answer(self, mid, timeout=40):
        """(the answer to request `mid`, when it came by the monotonic clock, and by the wall clock)."""
        end = time.monotonic() + timeout
        while True:
            left = end - time.monotonic()
            self.case.assertGreater(left, 0, "no answer to %r in time; stderr: %s" % (mid, self.err))
            try:
                mono, wall, m = self.msgs.get(timeout=left)
            except queue.Empty:
                continue
            if isinstance(m, dict) and m.get("id") == mid:
                if "result" in m and isinstance(m["result"].get("content"), list):
                    self.case.assertNotIn("file://", m["result"]["content"][0]["text"].replace(MCP.PLAIN_PATH, ""))
                return m, mono, wall

    def call(self, mid, name, args, timeout=40):
        t0 = self.send(M.tool_req(name, args, mid))
        m, mono, wall = self.answer(mid, timeout)
        return m, mono - t0, wall

    def tools(self, mid):
        t0 = self.send(M.req("tools/list", mid))
        m, mono, _ = self.answer(mid)
        return m["result"]["tools"][0]["description"], mono - t0

    def seen(self):
        try:
            with open(self.seen_path, encoding="utf-8") as f:
                return [json.loads(x) for x in f if x.strip()]
        except FileNotFoundError:
            return []

    def end(self):
        """Closes stdin; (exit code, seconds it took to end)."""
        t0 = time.monotonic()
        self.proc.stdin.close()
        rc = self.proc.wait(timeout=20)
        return rc, time.monotonic() - t0

    def kill(self):
        if self.proc.poll() is None:
            self.proc.kill()
            self.proc.wait(timeout=20)
        for s in (self.proc.stdin, self.proc.stdout, self.proc.stderr):
            try:
                s.close()
            except (OSError, ValueError):
                pass


SLEEPER = '''
    import os
    import time
    with open(%(count)r, "a") as f:
        f.write("imported\\n")
    time.sleep(%(secs)s)
'''


def began(case, count, within=20):
    """Waits until the slow plug-in's import has begun (it wrote its line), so its sleep runs from here."""
    end = time.monotonic() + within
    while True:
        try:
            with open(count, encoding="utf-8") as f:
                if f.read():
                    return
        except FileNotFoundError:
            pass
        case.assertLess(time.monotonic(), end, "the plug-in's import didn't begin")
        time.sleep(0.05)


class _Children(_Temp):
    def child(self, folders, answers=None, env=None, patch=None, root=None, profile=None):
        root = root or os.path.join(self.tmp, "root")
        os.makedirs(root, exist_ok=True)
        a = {"known": None, "search": M.found(M.hit(1, SHED)),
             "docs": {SHED: M.doc(SHED)["doc"]}}
        a.update(answers or {})
        sub = os.path.join(self.tmp, "child-%d" % self.n)
        self.n += 1
        os.makedirs(sub)
        return Child(self, sub, profile or self.profile(folders), a, root, env=env, patch=patch)

    def initialize(self, ch):
        ch.send(M.req("initialize", "init", {"protocolVersion": "2025-06-18"}))
        m, mono, _ = ch.answer("init", timeout=20)
        self.assertEqual(m["result"]["capabilities"], {"tools": {"listChanged": True}})
        return mono - ch.started


class ProcessChecks(_Children):
    def test_an_import_that_blocks_forever(self):
        fifo = os.path.join(self.tmp, "nobody-writes")
        os.mkfifo(fifo)
        blocked = self.folder("blocked", {"blocked.py": "open(%r).read()\n" % fifo})
        ch = self.child([blocked, self.folder("plug", {"example_open.py": EXAMPLE})],
                        answers={"known": ["file", "note", "page"]})
        self.assertLess(self.initialize(ch), 8)
        desc, took = ch.tools("list")
        self.assertIn("This Mac's sources: they can't be listed right now.", desc)
        self.assertLess(took, L.LOAD_WAIT_S + 1.5)
        m, took, _ = ch.call(1, "search", {"query": "lantern"})
        self.assertFalse(m["result"]["isError"], m)
        self.assertLess(took, L.LINK_BUDGET_S + 1.5)
        self.assertNotIn(OPEN, m["result"]["content"][0]["text"])
        m, took, _ = ch.call(2, "search", {"query": "lantern", "sources": ["Shelf", "shelf", "FILE"]})
        self.assertTrue(m["result"]["isError"])
        self.assertIn("unknown source 'shelf' (file, note, page)", m["result"]["content"][0]["text"])
        self.assertLess(took, 1.5)
        self.assertEqual([s["sources"] for s in ch.seen()], [[], ["shelf", "file"]])
        m, took, _ = ch.call(3, "read", {"id": SHED})
        self.assertFalse(m["result"]["isError"])
        self.assertLess(took, L.LINK_BUDGET_S + 1.5)
        rc, took = ch.end()
        self.assertEqual(rc, 0)
        self.assertLess(took, 2)
        self.assertEqual(len(ch.err), 3, ch.err)
        self.assertRegex(ch.err[0], r"^hayfind mcp: tool=search mode=fast ok=1 items=1 ms=\d+$")
        self.assertRegex(ch.err[1], r"^hayfind mcp: tool=search mode=fast ok=0 items=0 ms=\d+ why=bad-request$")
        self.assertRegex(ch.err[2], r"^hayfind mcp: tool=read mode=- ok=1 items=1 ms=\d+$")

    def test_an_unlisted_source_is_said_so_when_the_names_cant_be_had(self):
        fifo = os.path.join(self.tmp, "nobody-writes")
        os.mkfifo(fifo)
        blocked = self.folder("blocked", {"blocked.py": "open(%r).read()\n" % fifo})
        many = ["plugin%02d" % i for i in range(60)]
        ch = self.child([blocked], answers={"known": many}, patch={"LOAD_WAIT_S": 1})
        self.initialize(ch)
        m, took, _ = ch.call(1, "search", {"query": "lantern", "sources": ["shelf"]})
        t = m["result"]["content"][0]["text"]
        self.assertTrue(m["result"]["isError"])
        self.assertIn("unknown source 'shelf'", t)
        self.assertTrue(t.endswith(" This Mac's sources can't be listed right now."), t)
        self.assertLess(took, 3)
        ch.end()

    def test_a_rebuild_that_blocks_holds_the_loader_and_nothing_else(self):
        fifo = os.path.join(self.tmp, "nobody-writes")
        os.mkfifo(fifo)
        readers = self.folder("readers", {"shelf.py": '''
            from hayfind.registry import ReaderSpec

            def scan(ctx):
                return iter(())

            READER = ReaderSpec(name="shelf", scan=scan)
        '''})
        ch = self.child([readers, self.folder("plug", {"example_open.py": EXAMPLE})], patch={"LOAD_WAIT_S": 3})
        self.initialize(ch)
        desc, _ = ch.tools("list-1")
        self.assertIn("shelf", desc)
        time.sleep(1.1)                                  # a later modification time for the folder
        with open(os.path.join(readers, "zz_blocked.py"), "w") as f:
            f.write("open(%r).read()\n" % fifo)
        desc, took = ch.tools("list-2")                  # the rebuild blocks: waited for, within the wait
        self.assertIn("This Mac's sources: they can't be listed right now.", desc)
        self.assertGreater(took, 3 - 0.5)
        self.assertLess(took, 3 + 1.5)
        for mid, name, args in ((1, "search", {"query": "lantern"}), (2, "read", {"id": SHED}),
                                (3, "search", {"query": "lantern", "sources": ["file"]})):
            m, took, _ = ch.call(mid, name, args)       # the thread held past the wait: not waited for again
            self.assertFalse(m["result"]["isError"], m)
            self.assertLess(took, 1.5, name)
            self.assertIn(OPEN + SHED_LINK, m["result"]["content"][0]["text"])
        desc, took = ch.tools("list-3")
        self.assertIn("they can't be listed right now", desc)
        self.assertLess(took, 1.5)
        rc, took = ch.end()
        self.assertEqual(rc, 0)
        self.assertLess(took, 2)
        self.assertEqual([s["sources"] for s in ch.seen() if s["op"] == "search"], [[], ["file"]])
        self.assertEqual(len(ch.err), 3, ch.err)
        for line in ch.err:
            self.assertRegex(line, r" ok=1 items=1 ms=\d+ links=1$")

    def test_a_slow_import_that_ends_in_time_is_waited_for(self):
        reader = '''
            import time
            from hayfind.registry import ReaderSpec
            time.sleep(3)

            def scan(ctx):
                return iter(())

            READER = ReaderSpec(name="shelf", scan=scan)
        '''
        ch = self.child([self.folder("plug", {"shelf.py": reader})])
        self.initialize(ch)
        desc, took = ch.tools("list")
        self.assertIn("shelf", desc)
        self.assertNotIn("can't be listed", desc)
        self.assertLess(took, L.LOAD_WAIT_S)
        ch.end()

    def test_a_slow_import_past_the_wait_is_listed_once_it_has_loaded(self):
        reader = '''
            import time
            from hayfind.registry import ReaderSpec
            time.sleep(4)

            def scan(ctx):
                return iter(())

            READER = ReaderSpec(name="shelf", scan=scan)
        '''
        ch = self.child([self.folder("plug", {"shelf.py": reader})], patch={"LOAD_WAIT_S": 2})
        self.initialize(ch)
        desc, took = ch.tools("list-1")
        self.assertIn("they can't be listed right now", desc)
        self.assertLess(took, 2 + 1.5)
        end = time.monotonic() + 20
        n = 1
        while True:
            n += 1
            desc, _ = ch.tools("list-%d" % n)
            if "shelf" in desc:
                break
            self.assertLess(time.monotonic(), end, desc)
            time.sleep(0.3)
        self.assertNotIn("can't be listed", desc)
        ch.end()

    def test_one_loader_a_read_first_and_a_slow_link_hook_module(self):
        count = os.path.join(self.tmp, "imports.txt")
        slow = textwrap.dedent(SLEEPER % {"count": count, "secs": 3}) + textwrap.dedent(EXAMPLE)
        ch = self.child([self.folder("plug", {"example_open.py": slow})])
        m, took, _ = ch.call(1, "read", {"id": SHED})
        self.assertFalse(m["result"]["isError"])
        self.assertLess(took, L.LINK_BUDGET_S + 2.5)
        self.assertNotIn(OPEN, m["result"]["content"][0]["text"])
        m, took, _ = ch.call(2, "search", {"query": "lantern"})
        self.assertIn(OPEN + SHED_LINK, m["result"]["content"][0]["text"])
        m, took, _ = ch.call(3, "read", {"id": SHED})
        self.assertIn(OPEN + SHED_LINK, m["result"]["content"][0]["text"])
        rc, _ = ch.end()
        self.assertEqual(rc, 0)
        with open(count) as f:
            self.assertEqual(f.read(), "imported\n")                  # one import, one loader
        self.assertRegex(ch.err[0], r"^hayfind mcp: tool=read mode=- ok=1 items=1 ms=\d+$")
        self.assertTrue(ch.err[1].endswith(" links=1") and ch.err[2].endswith(" links=1"), ch.err)

    def test_a_read_first_beside_a_slow_load_and_no_link_hook_waits_for_nothing(self):
        count = os.path.join(self.tmp, "imports.txt")
        ch = self.child([self.folder("slow", {"slow.py": SLEEPER % {"count": count, "secs": 3}})])
        self.initialize(ch)
        m, took, _ = ch.call(1, "read", {"id": SHED})
        self.assertFalse(m["result"]["isError"], m)
        self.assertLess(took, 1.5)
        self.assertNotIn(OPEN, m["result"]["content"][0]["text"])
        rc, _ = ch.end()
        self.assertEqual(rc, 0)
        self.assertEqual(len(ch.err), 1, ch.err)
        self.assertRegex(ch.err[0], r"^hayfind mcp: tool=read mode=- ok=1 items=1 ms=\d+$")

    def test_no_read_waits_on_the_load_with_a_long_link_budget(self):
        # Load-proof: the hooks' budget is set far past the load, so a read that waited for the load, or for the
        # budget, would take seconds; one that waits for nothing answers in a fraction of either.
        budget, secs = 10, 8
        count = os.path.join(self.tmp, "imports.txt")
        ch = self.child([self.folder("slow", {"slow.py": SLEEPER % {"count": count, "secs": secs}})],
                        patch={"LINK_BUDGET_S": budget})
        began(self, count)                                  # the load is under way, and lasts `secs` from here
        m, took, _ = ch.call(1, "read", {"id": SHED})
        self.assertFalse(m["result"]["isError"], m)
        self.assertLess(took, 2.5)
        self.assertNotIn(OPEN, m["result"]["content"][0]["text"])
        rc, _ = ch.end()
        self.assertEqual(rc, 0)
        self.assertEqual(len(ch.err), 1, ch.err)
        self.assertRegex(ch.err[0], r"^hayfind mcp: tool=read mode=- ok=1 items=1 ms=\d+$")

    def test_a_read_first_beside_a_slow_link_hook_module_with_a_long_budget(self):
        budget, secs = 10, 6
        count = os.path.join(self.tmp, "imports.txt")
        slow = textwrap.dedent(SLEEPER % {"count": count, "secs": secs}) + textwrap.dedent(EXAMPLE)
        ch = self.child([self.folder("plug", {"example_open.py": slow})], patch={"LINK_BUDGET_S": budget})
        began(self, count)
        m, took, _ = ch.call(1, "read", {"id": SHED})
        self.assertFalse(m["result"]["isError"], m)
        self.assertLess(took, 2.5)
        self.assertNotIn(OPEN, m["result"]["content"][0]["text"])
        m, _, _ = ch.call(2, "search", {"query": "lantern"})            # a search waits for the load, by design
        self.assertIn(OPEN + SHED_LINK, m["result"]["content"][0]["text"])
        m, _, _ = ch.call(3, "read", {"id": SHED})
        self.assertIn(OPEN + SHED_LINK, m["result"]["content"][0]["text"])
        rc, _ = ch.end()
        self.assertEqual(rc, 0)
        self.assertRegex(ch.err[0], r"^hayfind mcp: tool=read mode=- ok=1 items=1 ms=\d+$")
        self.assertTrue(ch.err[1].endswith(" links=1") and ch.err[2].endswith(" links=1"), ch.err)

    def test_a_first_search_waits_for_a_slow_load_and_has_its_links(self):
        count = os.path.join(self.tmp, "imports.txt")
        slow = textwrap.dedent(SLEEPER % {"count": count, "secs": 3}) + textwrap.dedent(EXAMPLE)
        ch = self.child([self.folder("plug", {"example_open.py": slow})])
        m, took, _ = ch.call(1, "search", {"query": "lantern"})
        self.assertIn(OPEN + SHED_LINK, m["result"]["content"][0]["text"])
        self.assertLess(took, L.LOAD_WAIT_S)
        ch.end()
        with open(count) as f:
            self.assertEqual(f.read(), "imported\n")

    def test_a_hook_that_hangs_is_left_behind(self):
        calls = os.path.join(self.tmp, "calls.txt")
        hang = '''
            import threading
            from hayfind.hooks import LinkHook, OpenLink

            def link(hit):
                with open(%r, "a") as f:
                    f.write(hit.doc_id + "\\n")
                threading.Event().wait(30)
                return None

            LINK_HOOK = LinkHook("a_hangs", link)
        ''' % calls
        fine = '''
            from hayfind.hooks import LinkHook, OpenLink
            LINK_HOOK = LinkHook("b_fine", lambda hit: OpenLink(url="example-open://fine/" + hit.path))
        '''
        two = M.found(M.hit(1, SHED), M.hit(2, "file:yard/orchard.md"))
        ch = self.child([self.folder("plug", {"a_hangs.py": hang, "b_fine.py": fine})], answers={"search": two})
        m, _, wall = ch.call(1, "search", {"query": "lantern"})
        self.assertFalse(m["result"]["isError"])
        self.assertLess(wall - ch.seen()[-1]["at"], L.LINK_BUDGET_S + 1.5)
        self.assertNotIn(OPEN, m["result"]["content"][0]["text"])
        m, took, _ = ch.call(2, "search", {"query": "lantern"})
        self.assertLess(took, 1.0)
        self.assertEqual(m["result"]["content"][0]["text"].count("](example-open://fine/"), 2)
        rc, took = ch.end()
        self.assertEqual(rc, 0)
        self.assertLess(took, 2)                                     # the hung thread is a daemon
        with open(calls) as f:
            self.assertEqual(f.read(), SHED + "\n")
        self.assertTrue(ch.err[0].endswith(" links=0 link_problem=slow"), ch.err)
        self.assertTrue(ch.err[1].endswith(" links=2"), ch.err)

    def test_the_first_root_from_its_variable(self):
        other = os.path.join(self.tmp, "not the first of the roots")
        ch = self.child([self.folder("plug", {"example_open.py": EXAMPLE})], root=other)
        m, _, _ = ch.call(1, "search", {"query": "lantern"})
        self.assertIn(OPEN + SHED_LINK, m["result"]["content"][0]["text"])
        ch.end()
        self.assertNotEqual(str(C.FIRST_ROOT), other)


SHELF_READER = '''
    from hayfind.registry import ReaderSpec

    def scan(ctx):
        return iter(())

    READER = ReaderSpec(name="shelf", scan=scan)
'''


class Deploys(object):
    """deploy.sh of a copy of the package, into a state folder of its own, with the given profile."""

    def __init__(self, case, tmp, profile):
        self.case = case
        self.pkg = os.path.join(tmp, "pkg", "src", "hayfind")
        shutil.copytree(str(PKG), self.pkg, ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".DS_Store"))
        self.state = os.path.join(tmp, "deployed-state")
        self.home = os.path.join(tmp, "deploy-home")
        for d in (self.state, self.home):
            os.makedirs(d, mode=0o700)
        self.profile = profile

    def run(self):
        env = {"HOME": self.home, "PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "LANG": "en_US.UTF-8",
               "HAYFIND_HOME": self.state, "HAYFIND_PROFILE": self.profile, "HAYFIND_FAKE_MODELS": "1",
               "_HAYFIND_SELFHEAL_TRIES": "1", "PYTHONDONTWRITEBYTECODE": "1"}
        r = subprocess.run(["/bin/bash", os.path.join(self.pkg, "libexec", "deploy.sh")], env=env,
                           capture_output=True, text=True, timeout=300, stdin=subprocess.DEVNULL)
        self.case.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return self.code()

    def code(self):
        return os.path.realpath(os.path.join(self.state, "code"))

    def marker(self, code, pid):
        return os.path.join(self.state, "run", "code-inuse", "%s.%d" % (os.path.basename(code), pid))


class DeployCopyChecks(_Children):
    def test_the_plug_ins_come_from_the_deploys_copies(self):
        plug = self.folder("plug", {"example_open.py": EXAMPLE, "shelf.py": SHELF_READER})
        prof = self.profile([plug])
        d = Deploys(self, self.tmp, prof)
        code = d.run()
        with open(os.path.join(code, "DEPLOYED.json"), encoding="utf-8") as f:
            self.assertIn(plug, json.load(f)["plugins"])
        os.chmod(plug, 0)
        self.addCleanup(os.chmod, plug, 0o700)
        ch = self.child([], profile=prof, env={"HAYFIND_HOME": d.state})
        self.initialize(ch)
        desc, _ = ch.tools("list")
        self.assertIn("shelf", desc)
        m, _, _ = ch.call(1, "search", {"query": "lantern"})
        self.assertIn(OPEN + SHED_LINK, m["result"]["content"][0]["text"])
        marker = d.marker(code, ch.proc.pid)
        self.assertTrue(os.path.exists(marker))
        rc, _ = ch.end()
        self.assertEqual(rc, 0)
        self.assertFalse(os.path.exists(marker))
        self.assertEqual(ch.err[-1].split(" ms=")[1].split(" ", 1)[1], "links=1")

        ch = self.child([], profile=prof)                         # no deploy: the folder is read where it is
        self.initialize(ch)
        desc, _ = ch.tools("list")
        self.assertNotIn("shelf", desc)
        self.assertNotIn("can't be listed", desc)
        m, _, _ = ch.call(1, "search", {"query": "lantern"})
        self.assertFalse(m["result"]["isError"])
        self.assertNotIn(OPEN, m["result"]["content"][0]["text"])
        ch.end()

    def test_the_copies_are_read_when_the_marker_cant_be_written(self):
        plug = self.folder("plug", {"example_open.py": EXAMPLE, "shelf.py": SHELF_READER})
        prof = self.profile([plug])
        d = Deploys(self, self.tmp, prof)
        d.run()
        inuse = os.path.join(d.state, "run", "code-inuse")
        shutil.rmtree(inuse, ignore_errors=True)
        os.makedirs(os.path.dirname(inuse), exist_ok=True)
        with open(inuse, "w") as f:                       # a file where the markers' folder goes
            f.write("")
        os.chmod(plug, 0)
        self.addCleanup(os.chmod, plug, 0o700)
        ch = self.child([], profile=prof, env={"HAYFIND_HOME": d.state})
        self.initialize(ch)
        desc, _ = ch.tools("list")
        self.assertIn("shelf", desc)                              # the copies all the same
        m, _, _ = ch.call(1, "search", {"query": "lantern"})
        self.assertIn(OPEN + SHED_LINK, m["result"]["content"][0]["text"])
        rc, _ = ch.end()
        self.assertEqual(rc, 0)
        self.assertTrue(os.path.isfile(inuse))

    def test_the_copy_it_reads_is_kept_through_three_deploys(self):
        plug = self.folder("plug", {"example_open.py": EXAMPLE, "version.txt": "1\n"})
        prof = self.profile([plug])
        d = Deploys(self, self.tmp, prof)

        def deploy_again(n):
            time.sleep(1.05)                                     # newest first by modification time
            with open(os.path.join(plug, "version.txt"), "w") as f:
                f.write("%d\n" % n)
            return d.run()

        first = d.run()
        ch = self.child([], profile=prof, env={"HAYFIND_HOME": d.state})
        m, _, _ = ch.call(1, "search", {"query": "lantern"})
        self.assertIn(OPEN, m["result"]["content"][0]["text"])
        later = [deploy_again(n) for n in (2, 3, 4)]
        self.assertEqual(len(set(later + [first])), 4)
        self.assertTrue(os.path.isdir(first))                     # beyond the two kept, but in use
        self.assertTrue(os.path.exists(d.marker(first, ch.proc.pid)))
        m, _, _ = ch.call(2, "search", {"query": "lantern"})
        self.assertIn(OPEN, m["result"]["content"][0]["text"])
        rc, _ = ch.end()
        self.assertEqual(rc, 0)
        self.assertFalse(os.path.exists(d.marker(first, ch.proc.pid)))
        deploy_again(5)
        self.assertFalse(os.path.exists(first))                   # no longer in use: pruned

        current = d.code()
        ch = self.child([], profile=prof, env={"HAYFIND_HOME": d.state})
        self.initialize(ch)
        killed = d.marker(current, ch.proc.pid)
        self.assertTrue(os.path.exists(killed))
        ch.proc.kill()
        ch.proc.wait(timeout=20)
        self.assertTrue(os.path.exists(killed))                   # no exit handler ran
        for n in (6, 7, 8):
            deploy_again(n)
        self.assertFalse(os.path.exists(killed))                  # its process is gone: dropped
        self.assertFalse(os.path.exists(current))


# The text before link hooks for the same answers, as main's format_results and format_document printed it.
GOLDEN_SEARCH_ANSWER = {"ok": True, "search_id": 4, "mode_used": "fast", "notes": ["an invented note"], "results": [
    {"rank": 1, "doc_id": "file:yard/shed.md", "source": "file", "title": "shed.md", "date": "2026-05-10",
     "path": "yard/shed.md", "snippet": "the heron lantern", "state": "live", "flags": []},
    {"rank": 2, "doc_id": "convo:abc123", "source": "convo", "title": "An invented talk", "date": "2026-05-11",
     "snippet": "a lantern by the shed", "state": "live", "flags": []},
    {"rank": 3, "doc_id": "file:yard/orchard.md", "source": "file", "title": "orchard.md", "date": "2026-05-09",
     "path": "yard/orchard.md", "snippet": "quince", "state": "evicted", "flags": []}]}
GOLDEN_NOPATH_ANSWER = {"ok": True, "search_id": 5, "mode_used": "exact", "notes": [], "results": [
    {"rank": 1, "doc_id": "convo:abc123", "source": "convo", "title": "An invented talk", "date": "2026-05-11",
     "snippet": "a lantern by the shed", "state": "live", "flags": []}]}
GOLDEN_DOC = {"doc_id": "file:yard/shed.md", "source": "file", "title": "shed.md", "date": "2026-05-10",
              "path": "yard/shed.md", "state": "live", "extra": {"folder": "yard"}, "flags": [],
              "chunks": [{"seq": 0, "text": "part zero"}, {"seq": 1, "text": "part one"}]}
GOLDEN_SEARCH = (
    "3 results (fast search):\n\n1. shed.md\n   id: file:yard/shed.md\n   source: file · date: 2026-05-10\n"
    "   path: yard/shed.md\n   snippet: the heron lantern\n\n2. An invented talk\n   id: convo:abc123\n"
    "   source: convo · date: 2026-05-11\n   snippet: a lantern by the shed\n\n3. orchard.md\n"
    "   id: file:yard/orchard.md\n   source: file · date: 2026-05-09\n   path: yard/orchard.md\n"
    "   note: the file is in iCloud, not on this Mac; its indexed text is kept\n   snippet: quince\n\n"
    "note: an invented note\n\nRead one in full with read and its id.")
GOLDEN_NOPATH = ("1 result (exact search):\n\n1. An invented talk\n   id: convo:abc123\n"
                 "   source: convo · date: 2026-05-11\n   snippet: a lantern by the shed\n\n"
                 "Read one in full with read and its id.")
GOLDEN_READ = ("shed.md\nid: file:yard/shed.md\nsource: file · date: 2026-05-10\npath: yard/shed.md\nfolder: yard\n"
               "parts 0 to 1 of 2, numbered from 0 as from_chunk is\n\npart zero\n\npart one")
GOLDEN_READ_NOPATH = ("shed.md\nid: file:yard/shed.md\nsource: file · date: 2026-05-10\nfolder: yard\n"
                      "part 1 of 2, numbered from 0 as from_chunk is\n\npart one")
