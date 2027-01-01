"""_mentions_checks.py: the files a document mentions (hayfind.mentions). test_s_mentions.py runs these on the system's
Python, test_v_mentions.py on the venv's.

- Which names a text holds, and which file one means: one fits, or none is listed.
- A run takes the names out of new, changed and unchanged documents; those an earlier version read are read once more
  and nothing else of them is written. No mentioned file is opened.
- What is left out, forgotten, gone or from an app that is off is listed by nothing, whether finding files by name is on
  or off; while it's off the list of names holds the mentioned files alone.
- A secret in a mention is in no table, no answer and no log.

Invented files under a temp HOME; every program is a child process on this interpreter. stdlib only.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import unittest
import zipfile

from _collection_controls import CLI
import _reader_process as RP
from _names_checks import NamesBase, token
from _removal_checks import OLD_WHEEL, no, yes
from _harness import SRC
from hayfind import client, cmd_mcp, mentions as M, schema, server

FILLER = "The lantern hangs in the shed behind the orchard wall, and nobody has moved it since spring.\n"

# `collect` that is told to stop after so many files were read for their names.
STOPS = r'''
import sys
sys.path.insert(0, %r)
from hayfind import collect, common as C
from hayfind.readers import files as F
left, real, over = [int(sys.argv[1])], F._names_again, C.deadline_passed
def again(*a):
    left[0] -= 1
    if left[0] == 0 and sys.argv[2:]:                      # the profile is another one now, say
        C._WAY.stop = sys.argv[2]
    return real(*a)
F._names_again = again
C.deadline_passed = lambda d: left[0] <= 0 or over(d)
sys.exit(collect.main(["--json"]))
''' % str(SRC)


class Words(unittest.TestCase):
    def names(self, text, kind="md", links=()):
        return [n for n, _w in M.names_in(kind, text, links)]

    def test_what_is_a_name(self):
        for text, want in (
                ("see budget.numbers.", ["see budget.numbers"]),
                ("(plan.docx)", ["(plan.docx"]),
                ('open "My Budget 2026.numbers" now', ["My Budget 2026.numbers"]),
                ("`a/b/c.py`", ["a/b/c.py"]),
                ("e.g. this, i.e. that, 3.5 kg, v1.2 and U.S. law", []),
                ("https://example.com/a/plan.pdf and www.example.com", []),
                ("write to ann@example.com", []),
                ("icon@%dx.png" % 2, ["icon@%dx.png" % 2]),
                ("archive.tar.gz", ["archive.tar.gz"]),
                ("ends here.Then goes on", ["ends here.Then"]),
                ("no ending: Makefile", []),
                ("my\\_file.pdf", ["my_file.pdf"]),
                ("mail [redacted: github-pat].pdf", [])):
            self.assertEqual(self.names(text), want, text)

    def test_a_name_whose_beginning_shows(self):
        for text, want in (
                ('"My Budget 2026.numbers"', "My Budget 2026.numbers"),
                ("\u201eMein Plan.key\u201c and \u00bbNoch einer.key\u00ab", "Mein Plan.key|Noch einer.key"),
                ("the 'Big Plan.key' and \u2018Old Plan.key\u2019", "Big Plan.key|Old Plan.key"),
                ("**Big Plan.key** *Old Plan.key*", "Big Plan.key|Old Plan.key"),
                ("`Big\nPlan.key`", "Big Plan.key"),
                ("see /Volumes/Big Disk/a.key", "/Volumes/Big Disk/a.key"),
                ("~/A/one two three four five six seven eight.key", "~/A/one two three four five six seven eight.key"),
                ("see /" + "one folder/" * 40 + "a.key", "/" + "one folder/" * 40 + "a.key"),
                ("/a/b.key ~/c/d.jpg", "/a/b.key|~/c/d.jpg"),
                ("[My Plan.key](https://x.example/1)", "My Plan.key"),
                ("[**My Plan.key**](a%20b.pdf)", "a b.pdf|My Plan.key"),
                ("[see [1] My Plan.key](x)", "see [1] My Plan.key")):
            self.assertEqual(M.names_in("md", text), [(n, True) for n in want.split("|")], text)
        for text, want in (("the cat's Plan.key's", "the cat's Plan.key"), ('"a" Big Plan.key "b"', "Big Plan.key"),
                           ("/a/b.key and c.jpg", "and c.jpg"),
                           ('5" wide\n\nsee Big Plan.key" b', "see Big Plan.key")):
            self.assertIn((want, False), M.names_in("md", text), text)
        for text in ('"/a/[redacted: github-pat] b/c.key"', "/a/[redacted: github-pat] b/c.key",
                     "[a [redacted: github-pat] c.key](x)", "[write to ann@example.com](x)"):
            self.assertEqual(M.names_in("md", text), [], text)

    def test_the_words_an_html_link_shows(self):
        from hayfind.readers import markup
        links, shown = [], []
        text, _t = markup.html_text('<p>See <a href="https://x.example/1">My <b>Plan.key</b></a> and Old.key</p>'
                               '<a name="x">Top Plan.pages</a>', links, shown)
        self.assertEqual(text, markup.html_text('<p>See My Plan.key and Old.key</p>Top Plan.pages')[0])
        self.assertEqual(M.names_in("html", text, links, shown),
                         [("My Plan.key", True), ("and Old.key", False), ("Top Plan.pages", False)])

    def test_links(self):
        text = ("[a](Taxes/budget.numbers) [b](<My Plan.docx> \"t\") [c](a%20b.pdf#page=2) [d](https://x.example/c.pdf) "
                "[e](file:///Users/example/d.pdf) [f](//host/e.pdf) [g](mailto:a@b.example) [h](x(1).pdf)")
        self.assertEqual([n for n in M.names_in("md", text) if n[1]],
                         [(n, True) for n in ("Taxes/budget.numbers", "My Plan.docx", "a b.pdf",
                                              "/Users/example/d.pdf", "x(1).pdf")])
        self.assertEqual(M.names_in("md", "[[Garden]] ![[pic.png|200]] [[Old/Shed#Roof]]"),
                         [("Garden.md", True), ("pic.png", True), ("Old/Shed.md", True)])
        self.assertEqual(self.names("", "html", ["a/b.pdf", "https://x.example/c.pdf", "file://localhost/x/d.pdf",
                                                 "file://other/x/e.pdf", "#top", "javascript:x.pdf"]),
                         ["a/b.pdf", "/x/d.pdf"])

    def test_no_more_than_so_many(self):
        text = " , ".join("`n%d.pdf`" % i for i in range(M.MOST + 50))
        got = self.names(text)
        self.assertEqual((len(got), got[0], got[-1]), (M.MOST, "n0.pdf", "n%d.pdf" % (M.MOST - 1)))

    def test_no_text_takes_long(self):
        n = 200000
        for text in ("a." * n, "](" * n, "[[" * n, "](<" * n, "a" * n + ".pdf", "://" * n, "x.pdf " * n, "\\" * n,
                     "](a(b" * n, "[redacted: " * (n // 4), "a b " * n + "c.pdf", "](a " * n, "](" + "(b)" * n,
                     "'a.pdf' " * (n // 4), "[a.pdf](x)" * (n // 8), "]](x)" * (n // 8), "/a/" * n + "b.pdf",
                     "/a b.pdf " * (n // 8), "\"a\n.pdf " * (n // 8), "'a " * n + "b.pdf'",
                     "[" * n + "](x)" * (n // 8)):
            t = time.process_time()                                              # a busy Mac isn't a slow pattern
            M.names_in("md", text)
            self.assertLess(time.process_time() - t, 12, text[:12])

    def test_the_text_out_of_the_index(self):
        from hayfind import common as C
        words = " ".join("w%d" % i for i in range(3000))
        self.assertEqual(M.index_text(["File: a.txt\n" + p for p in C.windows(words)]), words)
        self.assertNotIn("a.txt", M.index_text(["File: a.txt\n" + p for p in C.windows(words)]))


class Lines(unittest.TestCase):
    ONE = {"path": "Taxes/budget.numbers", "where": "iCloud Drive › Taxes", "link": None, "mac_link": None}

    def test_a_line(self):
        self.assertEqual(M.lines({"mentions": [self.ONE]}), ["mentions: budget.numbers, in iCloud Drive › Taxes"])
        bad = {"path": "a/x\nmentions: y.pdf", "where": "A\u2028B", "link": "https://example.com"}
        self.assertEqual(M.lines({"mentions": [bad, 3, {"path": 3}]}), [
            "mentions: x\\u000amentions: y.pdf, in A\\u2028B"])
        ios = "shareddocuments:///private/var/mobile/Library/Mobile%20Documents/com~apple~CloudDocs/Taxes/a.numbers"
        mac = "file:///Users/example/Taxes/a.numbers"
        says = "  link (opens %s; pass it on exactly as it stands): [a.numbers](%s)"
        here, there = says % ("on this Mac", mac), says % ("in the Files app on an iPhone or iPad", ios)
        for device, want in (("iphone", [there]), ("mac", [here]), ("both", [here, there])):
            self.assertEqual(M.lines({"mentions": [dict(self.ONE, link=ios, mac_link=mac)]}, device=device)[1:], want)
        self.assertEqual(M.lines({"mentions": [dict(self.ONE, link=mac, mac_link=ios)]})[1:], [])
        self.assertEqual(M.lines({}), [])

    def test_every_front_end(self):
        r = {"rank": 1, "doc_id": "file:a.md", "source": "file", "title": "a", "path": "a.md", "mentions": [self.ONE]}
        line = "mentions: budget.numbers, in iCloud Drive › Taxes"
        self.assertIn("   " + line, client.format_results({"results": [r]}))
        self.assertIn("   " + line, cmd_mcp.format_results({"results": [r]}, "fast"))
        text, _n = cmd_mcp.format_document(dict(r, chunks=[{"seq": 0, "text": "the text"}]), 0)
        self.assertLess(text.index(line), text.index("the text"))

    def test_nobody_but_the_owner(self):
        r = {"doc_id": "file:a.md", "mentions": [self.ONE]}
        self.assertNotIn("mentions", server._for_others("search", {"ok": True, "results": [r]})["results"][0])
        self.assertNotIn("mentions", server._for_others("show", {"ok": True, "doc": r})["doc"])


class MentionsBase(NamesBase):
    off = {"names": {"search": False}}

    def note(self, rel, text):
        p = self.home / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(FILLER + text + "\n", encoding="utf-8")

    def show(self, rel):
        rc, out, err = self.w.run(CLI, "show", "file:" + rel, "--json")
        self.assertEqual(rc, 0, err[-2000:])
        return json.loads(out)

    def stop_server(self):
        """Stops it and waits until it has left, or the next command could still reach it and get no answer."""
        try:
            pid = int(json.loads((self.w.state / "run/server.json").read_text())["pid"])
        except (OSError, ValueError, KeyError):
            return
        self.w.stop_server()
        for _ in range(300):
            try:
                os.kill(pid, 0)
            except OSError:
                return
            time.sleep(0.05)
        self.fail("the server didn't stop")

    def named(self, rel):
        """The paths `show` lists, and a search and the plain text no other."""
        self.stop_server()
        got = [m["path"] for m in self.show(rel)["mentions"]]
        rc, out, err = self.w.run(CLI, "search", "lantern", "--exact", "--json", "--no-log", "-k", "50")
        self.assertIn(rc, (0, 1), err[-2000:])
        mine = [r for r in json.loads(out)["results"] if r["doc_id"] == "file:" + rel]
        if mine:
            self.assertEqual([m["path"] for m in mine[0]["mentions"]], got[:M.SHOWN])
        rc, out, _err = self.w.run(CLI, "show", "file:" + rel)
        self.assertEqual(out.count("\nmentions: "), len(got))
        return got

    def marks(self):
        return dict(self.sql("SELECT doc_id, mark FROM mention_marks"))


class Which(MentionsBase):
    def setUp(self):
        MentionsBase.setUp(self)
        self.settings(yes("~/Docs"), **self.off)

    def test_one_fits_or_none(self):
        self.note("Docs/a/note.md", "see budget.sketch and Taxes/budget.sketch and plan.md, also ../b/up.sketch.")
        self.put("Docs/Taxes/budget.sketch", "Docs/b/up.sketch")
        self.note("Docs/b/plan.md", "nothing")
        said = self.run_()
        self.assertFalse([x for x in said if "budget" in x[1] or "up.sketch" in x[1]], "a mentioned file was opened")
        want = ["Docs/Taxes/budget.sketch", "Docs/b/plan.md", "Docs/b/up.sketch"]
        self.assertEqual(self.named("Docs/a/note.md"), want)
        self.put("Docs/c/budget.sketch")                                         # a second one that fits the bare name
        self.run_()
        self.assertEqual(self.named("Docs/a/note.md"), want)                     # still by its longer name
        self.note("Docs/a/other.md", "see budget.sketch")
        self.run_()
        self.assertEqual(self.named("Docs/a/other.md"), [])
        os.unlink(str(self.home / "Docs/c/budget.sketch"))
        self.run_()
        self.assertEqual(self.named("Docs/a/other.md"), want[:1])
        self.put("Docs/c/budget.sketch", "Docs/a/budget.sketch")                 # its own folder's counts first
        self.run_()
        self.assertEqual(self.named("Docs/a/other.md"), ["Docs/a/budget.sketch"])

    def test_a_path_alone(self):
        """What `link` asks: a whole path or nothing (by_end False), out of the index and the list alike."""
        self.put("Docs/t/plan.smmx")
        self.note("Docs/t/n.md", "plan.smmx")
        self.run_()
        whole = str(self.home / "Docs/t/plan.smmx")
        out = self.python("""
from hayfind import common as C, mentions as M
db = C.open_index(readonly=True)
look = M.Lookup(db)
import json
print(json.dumps([f and look.place(f) for f in [look.one(p, by_end=e) for p, e in %r]]))
""" % [(whole, False), ("t/plan.smmx", False), ("t/plan.smmx", True), (str(self.home / "Docs/t/n.md"), False),
       (str(self.home / "Docs/t/no.md"), False), (whole + "/..", False)])
        at = {"path": "Docs/t/plan.smmx", "where": "Docs \u203a t", "link": None, "mac_link": None}
        self.assertEqual(out, [at, None, at, dict(at, path="Docs/t/n.md", mac_link="file://%s/Docs/t/n.md" % self.home),
                               None, None])

    def test_spaces_case_and_form(self):
        self.put("Docs/My Budget 2026.numbers", "Docs/x/Caf\u00e9.key", "Docs/2026.numbers")
        self.note("Docs/n.md", "It is in My Budget 2026.numbers, and CAFE\u0301.KEY too.")
        self.run_()
        self.assertEqual(self.named("Docs/n.md"), ["Docs/My Budget 2026.numbers", "Docs/x/Caf\u00e9.key"])

    def test_the_place_and_the_kinds(self):
        self.wall = RP.open_wall(self)
        self.put("Docs/t/plan.smmx", "Docs/t/deck.key", "Docs/t/photo.jpg")
        self.note("Docs/p.html", '<a href="t/plan.smmx?x=1#y">here</a> <a href="https://example.com/t/deck.key">x</a>')
        self.note("Docs/p.txt", "%s/Docs/t/deck.key ~/Docs/t/photo.jpg" % self.home)
        self.run_()
        self.assertEqual(self.named("Docs/p.html"), ["Docs/t/plan.smmx"])
        self.assertEqual(self.named("Docs/p.txt"), ["Docs/t/deck.key", "Docs/t/photo.jpg"])
        self.assertEqual(self.show("Docs/p.html")["mentions"], [
            {"path": "Docs/t/plan.smmx", "where": "Docs › t", "link": None, "mac_link": None}])
        self.assertEqual([m["mac_link"] for m in self.show("Docs/p.txt")["mentions"]],
                         ["file://%s/Docs/t/%s" % (self.home, x) for x in ("deck.key", "photo.jpg")])

    def test_a_file_only_in_icloud_has_no_link_on_this_mac(self):
        self.put("Docs/t/far.key", "Docs/t/deck.key")
        self.note("Docs/n.md", "See far.key and deck.key.")
        self.run_(cloud=("Docs/t/far.key",))
        self.assertEqual([(m["path"], m["mac_link"]) for m in self.show("Docs/n.md")["mentions"]],
                         [("Docs/t/far.key", None), ("Docs/t/deck.key", "file://%s/Docs/t/deck.key" % self.home)])

    def test_a_short_block_counts_and_nothing_behind_the_limit(self):
        from hayfind.readers import files as F
        self.put("Docs/t/plan.smmx", "Docs/t/deck.key")
        (self.home / "Docs/s.md").write_text("# A\nplan.smmx\n# B\n" + FILLER)
        long = FILLER + ("%s\n" % ("word " * 200)) * (F.MAX_CHARS // 1000)
        text = long[:F.MAX_CHARS - 20] + "\nplan.smmx\n" + "x " * 20 + "\ndeck.key\n"
        subprocess.run(["/usr/bin/textutil", "-convert", "docx", "-stdin", "-inputencoding", "utf-8", "-format", "txt",
                        "-output", str(self.home / "Docs/l.docx")], input=text.encode(), check=True)
        self.run_()
        for again in (False, True):
            self.assertEqual(self.named("Docs/s.md"), ["Docs/t/plan.smmx"])
            self.assertEqual(self.sql("SELECT name FROM mentions WHERE doc_id='file:Docs/l.docx'"), [("plan.smmx",)])
            if not again:
                self.sql("DELETE FROM mention_marks")
                self.sql("DELETE FROM mentions")
                self.run_()


class Taking(MentionsBase):
    def setUp(self):
        MentionsBase.setUp(self)
        self.put("Docs/t/plan.smmx", "Docs/t/deck.key")
        self.settings(yes("~/Docs"), **self.off)

    def test_a_changed_note(self):
        self.note("Docs/n.md", "plan.smmx")
        self.run_()
        self.assertEqual(self.named("Docs/n.md"), ["Docs/t/plan.smmx"])
        self.note("Docs/n.md", "now deck.key alone")
        self.run_()
        self.assertEqual(self.named("Docs/n.md"), ["Docs/t/deck.key"])
        self.assertEqual(self.listed(), ["Docs/t/deck.key"])
        self.sql("UPDATE documents SET content_hash='another' WHERE doc_id='file:Docs/n.md'")
        self.assertEqual(self.named("Docs/n.md"), [])                            # as 0.1.6 leaves it after a change

    def test_a_run_cut_short_goes_on(self):
        self.note("Docs/0.txt", "the one the access probe reads")
        for i in range(10):
            self.note("Docs/n%d.md" % i, "plan.smmx")
        self.run_()
        self.sql("DELETE FROM mention_marks WHERE doc_id!='file:Docs/0.txt'")
        self.sql("DELETE FROM mentions")
        before = self.sql("SELECT * FROM chunks")
        p = self.w.base / "stops.py"
        p.write_text(STOPS, encoding="utf-8")
        rc, _out, err = self.w.run(str(p), "3")
        self.assertEqual(rc, 0, err[-2000:])
        self.assertEqual(len(self.marks()), 4)
        done = set(self.marks())
        said = [x for _e, x in self.run_()]
        self.assertEqual(sorted("file:Docs/n%d.md" % i for i in range(10)
                                if str(self.home / ("Docs/n%d.md" % i)) in said), sorted(set(self.marks()) - done))
        self.assertEqual((len(self.marks()), self.sql("SELECT * FROM chunks")), (11, before))
        self.assertFalse([x for _e, x in self.run_() if x.startswith(str(self.home / "Docs/n"))])

    def test_only_in_icloud(self):
        self.note("Docs/n.md", "plan.smmx and far.pdf")
        self.put("Docs/t/far.pdf")
        said = self.run_(cloud=["Docs/t/far.pdf"])
        self.assertFalse([x for _e, x in said if x.endswith("far.pdf")])
        self.assertEqual(self.named("Docs/n.md"), ["Docs/t/plan.smmx", "Docs/t/far.pdf"])
        os.unlink(str(self.home / "Docs/t/far.pdf"))
        self.run_()
        self.sql("DELETE FROM mention_marks")
        said = self.run_(cloud=["Docs/n.md"])
        self.assertFalse([x for _e, x in said if x.endswith("n.md")])
        self.assertEqual(self.named("Docs/n.md"), ["Docs/t/plan.smmx"])
        self.assertTrue(self.marks()["file:Docs/n.md"].startswith(M.VERSION + "i:"))
        self.run_()                                                              # here again: read once
        self.assertTrue(self.marks()["file:Docs/n.md"].startswith(M.VERSION + ":"))

    def test_a_secret(self):
        t = token()
        self.put("Docs/t/%s.sketch" % t, "Docs/%s/ledger.sketch" % t)
        self.note("Docs/n.md", "See %s.sketch and [x](t/%s.sketch) and ledger.sketch and plan.smmx."
                  % (t, t.replace("p_", "p%5F")))
        self.run_()
        got = self.named("Docs/n.md")
        self.assertEqual((len(got), got[1]), (2, "Docs/t/plan.smmx"))
        self.assertIn("[redacted: ", got[0])
        self.assertEqual({k: v for k, v in self.show("Docs/n.md")["mentions"][0].items() if k != "path"},
                         {"where": None, "link": None, "mac_link": None})
        self.nowhere(t, t[4:])
        # One the scan can't read in the text, for the backslash in it: the name without it is read by itself.
        self.note("Docs/n.md", "See `t/%s.sketch` and plan.smmx." % t.replace("p_", "p\\_"))
        self.run_()
        self.assertEqual(self.named("Docs/n.md"), ["Docs/t/plan.smmx"])
        self.assertEqual(self.sql("SELECT name FROM mentions WHERE name LIKE '%.sketch'"), [])
        self.nowhere(t)

    def test_a_document_that_goes(self):
        self.note("Docs/n.md", "plan.smmx")
        self.run_()
        self.forget("file:Docs/n.md")
        self.assertEqual((self.sql("SELECT * FROM mentions"), self.marks()), ([], {}))
        self.run_()
        self.assertEqual(self.listed(), [])


class Hidden(MentionsBase):
    """What no search may show, no mention shows."""

    def setUp(self):
        MentionsBase.setUp(self)
        self.put("Docs/in/plan.smmx", "Docs/Private/deck.key")
        self.note("Docs/n.md", "plan.smmx, deck.key and other.md, too")
        self.note("Docs/Private/other.md", "x")
        self.settings(yes("~/Docs"), **self.off)
        self.run_()
        self.all = ["Docs/in/plan.smmx", "Docs/Private/deck.key", "Docs/Private/other.md"]

    def test_all_three_first(self):
        self.assertEqual(self.named("Docs/n.md"), self.all)

    def test_left_out(self):
        self.leave_out(yes("~/Docs"), no("~/Docs/Private"))
        self.assertEqual(self.named("Docs/n.md"), self.all[:1])
        self.run_()
        self.assertEqual(self.named("Docs/n.md"), self.all[:1])
        self.assertEqual(self.listed(), self.all[:1])

    def test_forgotten_and_gone(self):
        row = self.sql("SELECT * FROM names WHERE name='deck.key'")[0]
        self.forget("Docs/Private/deck.key")
        self.sql("INSERT INTO names VALUES (%s)" % ", ".join("NULL" if v is None else repr(v) for v in row))
        self.forget("file:Docs/Private/other.md")
        self.assertEqual(self.named("Docs/n.md"), self.all[:1])
        os.unlink(str(self.home / self.all[0]))
        self.run_()
        self.assertEqual(self.named("Docs/n.md"), [])

    def test_the_files_off(self):
        self.settings(yes("~/Docs"), sources={"files": False}, **self.off)
        self.w.stop_server()
        rc, out, err = self.w.run(CLI, "show", "file:Docs/n.md", "--json")
        self.assertNotEqual(rc, 0)
        self.other()
        self.assertEqual(self.sql("SELECT * FROM names"), [])


class Switch(MentionsBase):
    def test_on_off_on(self):
        self.put("Docs/plan.smmx", "Docs/deck.key")
        self.note("Docs/n.md", "plan.smmx")
        self.settings(yes("~/Docs"))
        self.run_()
        self.assertEqual((self.listed(), self.finds("deck")), (["Docs/deck.key", "Docs/plan.smmx"], ["deck.key"]))
        self.settings(yes("~/Docs"), **self.off)
        self.assertEqual(self.finds("plan"), [])
        self.assertEqual(self.named("Docs/n.md"), ["Docs/plan.smmx"])
        self.assertEqual(self.calls(("by_path", ["Docs/deck.key"], {})), [None])     # before a run took it out
        self.other()                                                             # a run that reads no file
        self.assertEqual((self.listed(), self.finds("plan")), (["Docs/plan.smmx"], []))
        self.assertEqual(self.calls(("by_path", ["Docs/deck.key"], {}), ("folders", [], {})), [None, []])
        self.assertEqual(self.calls(("by_path", ["Docs/plan.smmx"], {}))[0]["name"], "plan.smmx")
        self.assertEqual(self.named("Docs/n.md"), ["Docs/plan.smmx"])
        self.settings(yes("~/Docs"))
        self.run_()
        self.assertEqual(self.listed(), ["Docs/deck.key", "Docs/plan.smmx"])

    def test_an_index_without_the_tables(self):
        self.note("Docs/n.md", "plan.smmx")
        self.settings(yes("~/Docs"), **self.off)
        self.run_()
        self.sql("DROP TABLE mentions")
        self.assertEqual(self.named("Docs/n.md"), [])


@unittest.skipUnless(OLD_WHEEL, "HAYFIND_TEST_OLD_WHEEL names no 0.1.6 wheel")
class AfterTheUpgrade(MentionsBase):
    def test_unchanged_files_are_read_once_and_nothing_else_is_written(self):
        old = self.w.base / "old"
        with zipfile.ZipFile(OLD_WHEEL) as z:
            z.extractall(str(old))
        self.put("Docs/t/plan.smmx", "Docs/t/deck.key")
        self.note("Docs/n.md", "plan.smmx")
        self.note("Docs/w.txt", "deck.key is the one")
        self.note("Docs/0.txt", "the one the access probe reads")
        subprocess.run(["/usr/bin/textutil", "-convert", "docx", str(self.home / "Docs/w.txt")], check=True)
        self.w.profile({"contract_version": 1, "roots": [str(self.home)]})
        p = self.w.base / "old.py"
        p.write_text("import sys\nsys.path.insert(0, %r)\nfrom hayfind import collect\nsys.exit(collect.main(['--json']))"
                     % str(old), encoding="utf-8")
        rc, _out, err = self.w.run(str(p))
        self.assertEqual(rc, 0, err[-2000:])
        rows = "SELECT chunk_id, doc_id, text FROM chunks ORDER BY 1"
        before, docs = self.sql(rows), self.sql("SELECT doc_id, content_hash, source_key FROM documents ORDER BY 1")
        self.assertEqual(len(docs), 4)
        self.run_()
        self.assertEqual((self.sql(rows), self.sql("SELECT doc_id, content_hash, source_key FROM documents ORDER BY 1")),
                         (before, docs))
        self.assertEqual((self.res.get("docs_changed", 0), self.res.get("chunks_added", 0)), (0, 0))
        self.assertEqual(self.named("Docs/n.md"), ["Docs/t/plan.smmx"])
        self.assertEqual(self.named("Docs/w.docx"), ["Docs/t/deck.key"])
        said = self.run_()
        self.assertFalse([x for e, x in said if "Docs/n.md" in x or "Docs/w." in x or "textutil" in x])
