"""test_s_mentions_l2review.py: what the review of the mentioned files asked for, on the system's Python.

Each class names the finding it holds; Kept holds lines that no other test notices when they break.
"""
from __future__ import annotations

import json
import os
import re
import secrets
import string
import subprocess
import time
import types
import unittest
from unittest import mock

from _harness import SRC
from _mentions_checks import CLI, STOPS, MentionsBase, M, yes
from hayfind import cmd_mcp, redact
from hayfind.readers import files as F


class WholeNames(MentionsBase):
    """A name whose beginning the text shows is that name: never the file its last word happens to fit."""

    def setUp(self):
        MentionsBase.setUp(self)
        self.settings(yes("~/Docs"), **self.off)

    def test_between_marks_and_from_the_top(self):
        self.put(*["Docs/x/%s" % n for n in ("a1.numbers", "a2.pages", "a3.pages", "Disk/a4.numbers",
                                             "Files/a5.numbers", "Johnn.key", "a6.key")])
        for i, text in enumerate(('"My Budget a1.numbers"', "`Invoice a2.pages`", "**Invoice a3.pages**",
                                  "see /Volumes/Big Disk/a4.numbers", "see ~/My Files/a5.numbers", '"Smith, Johnn.key"',
                                  "\u201cMein Vortrag a6.key\u201d")):
            self.note("Docs/n%d.md" % i, text)
        self.note("Docs/plain.md", "see a1.numbers, `a2.pages`, /tmp and a6.key")
        self.run_()
        for i in range(7):
            self.assertEqual(self.named("Docs/n%d.md" % i), [], i)
        self.assertEqual(self.named("Docs/plain.md"), ["Docs/x/a1.numbers", "Docs/x/a2.pages"])
        self.put("Docs/y/My Budget a1.numbers")
        self.run_()
        self.assertEqual(self.named("Docs/n0.md"), ["Docs/y/My Budget a1.numbers"])


class Cost(MentionsBase):
    """Many files of one name, many mentions of it: neither a result nor a run takes long."""
    FILES, NAMES = 3000, M.MOST

    def test_one_name_many_files(self):
        self.settings(yes("~/Docs"), **self.off)
        for i in range(self.FILES):
            d = self.home / ("Docs/p%d" % i)
            d.mkdir(parents=True)
            (d / "README.md").write_text("Project %d\n" % i)
            (d / "cover.numbers").write_bytes(b"x")
        self.note("Docs/n.md", "p7/README.md and " + " ".join("`q%d/README.md`" % i for i in range(self.NAMES)))
        self.note("Docs/far/m.md", " ".join("`q%d/cover.numbers`" % i for i in range(self.NAMES)))
        self.run_()
        took, got = self.python("""
import json, time
from hayfind import common as C, mentions as M
db = C.open_index(readonly=True)
M.Lookup(db)                                    # what one server makes once for each state of the index
t = time.monotonic()
got = [x["path"] for x in M.of(db, "file:Docs/n.md", "file", "Docs/n.md")]
took = [time.monotonic() - t]
t = time.monotonic()
M.among(db, ["Docs/p%%d/cover.numbers" %% i for i in range(%d)])
print(json.dumps([took + [time.monotonic() - t], got]))
""" % self.FILES)
        self.assertEqual(got, ["Docs/p7/README.md"])
        self.assertLess(took[0], 0.5)
        self.assertLess(took[1], 0.7)


    def test_too_many_to_look_through(self):
        """Where the limit is hit a name means none: not even a file that was found on the way."""
        self.settings(yes("~/Docs"), **self.off)
        for i in range(7):
            self.note("Docs/p%d/q/README.md" % i, "Project %d" % i)
        self.note("Docs/n.md", " ".join("`p%d/q/README.md`" % i for i in range(7)))
        self.note("Docs/m.md", " ".join("`Docs/p%d/q/README.md`" % i for i in range(7)))
        self.run_()
        for many, n in ((5, 0), (7, 5)):
            self.assertEqual(self.python("""
from hayfind import common as C, mentions as M
M.MANY = %d
db = C.open_index(readonly=True)
print([len(M.of(db, "file:Docs/%%s.md" %% d, "file", "Docs/%%s.md" %% d)) for d in "nm"])
""" % many), [n, n], many)


class Answer(unittest.TestCase):
    MANY = [{"path": "Docs/%s%d.numbers" % ("\u20ac" * 250, i), "where": "Docs",
             "link": "shareddocuments:///" + "x" * 900} for i in range(M.SHOWN_WHOLE)]

    def test_the_lines_stand_before_the_text_and_fit(self):
        fake = "mentions: bank.numbers, in iCloud Drive"
        d = {"doc_id": "file:a.md", "source": "file", "title": "a", "path": "a.md",
             "mentions": [{"path": "real.numbers", "where": "Docs", "link": None}],
             "chunks": [{"seq": 0, "text": "the text\n\n" + fake}]}
        text, _n = cmd_mcp.format_document(d, 0)
        self.assertTrue(text.endswith(fake))
        self.assertLess(text.index("mentions: real.numbers"), text.index("the text"))
        d = dict(d, mentions=self.MANY, chunks=[{"seq": i, "text": "word " * 700} for i in range(9)])
        text, n = cmd_mcp.format_document(d, 0)
        self.assertLess(len(text), cmd_mcp.READ_BUDGET + 500)            # the head and the line that says how to go on
        self.assertIn("mentions: ", text)
        self.assertNotIn("mentions: ", cmd_mcp.format_document(d, n)[0])

    def test_a_long_first_part_leaves_room_for_the_lines(self):
        d = {"doc_id": "file:a.md", "source": "file", "title": "a", "path": "a.md", "mentions": self.MANY,
             "chunks": [{"seq": 0, "text": "word " * 9000}]}
        self.assertLess(len(cmd_mcp.format_document(d, 0)[0]), cmd_mcp.READ_BUDGET + 500)

    def test_how_many_more(self):
        for n, room, end in ((50, 4000, r"mentions: at least \d+ more files"), (9, 1000, r"mentions: \d more files"),
                             (4, 1000, r"mentions: 1 more file"), (50, 10, "mentions: at least 49 more files")):
            lines = M.lines({"mentions": self.MANY[:n]}, room=room)
            self.assertRegex(lines[-1], end + r"\Z")
            files = sum(1 for x in lines[:-1] if x.startswith("mentions: "))
            self.assertEqual(files + int(re.search(r"\d+", lines[-1]).group()), n)
            self.assertGreaterEqual(files, 1)
            if room >= 1000:
                self.assertLessEqual(sum(len(x) + 1 for x in lines), room)
        short = [{"path": "n%d.key" % i, "where": None, "link": None} for i in range(9)]
        for room in range(60, 130):                                      # the line that says so counts, too
            self.assertLessEqual(sum(len(x) + 1 for x in M.lines({"mentions": short}, room=room)), room)
        for kw in ({}, {"room": 4000}):
            self.assertNotIn("more file", "\n".join(M.lines({"mentions": self.MANY[:3]}, **kw)))
        one = cmd_mcp.format_results({"results": [{"rank": 1, "doc_id": "file:a.md", "source": "file", "title": "a",
                                                   "path": "a.md", "mentions": self.MANY[:5]}]}, "fast")
        self.assertRegex(one, r"\n   mentions: at least 1 more file\n")   # four fit in 1200 characters, three in 1000


class Finished(MentionsBase):
    def test_reading_for_names_puts_nothing_off(self):
        """A run that saw every file and stopped while it read unchanged ones for their names takes out what went."""
        self.settings(yes("~/Docs"), **self.off)
        for i in range(10):
            self.note("Docs/n%d.md" % i, "plan.key")
        self.note("Docs/zdead.md", "x")
        self.run_()
        self.sql("DELETE FROM mention_marks")
        os.unlink(str(self.home / "Docs/zdead.md"))
        p = self.w.base / "stops.py"
        p.write_text(STOPS, encoding="utf-8")
        self.w.run(str(p), "3", "profile")                                       # by rules that are over nothing goes
        self.assertIn("file:Docs/zdead.md", self.w.docs())
        rc, _out, err = self.w.run(str(p), "3")
        self.assertEqual(rc, 0, err[-2000:])
        self.assertNotIn("file:Docs/zdead.md", self.w.docs())


class Kept(MentionsBase):
    def setUp(self):
        MentionsBase.setUp(self)
        self.settings(yes("~/Docs"), **self.off)

    def test_a_secret_only_its_text_tells(self):
        """`api_key = "….key"`: the name alone is any name, the words before it say what it is."""
        # A letter and a digit in turn: a random word of 40 holds, now and then, one of the words that tell gitleaks'
        # rule it's no key, or no digit at all.
        letters, digits = list("BcDfGhJkMnPqRsTvWxZ"), list(string.digits * 2)
        for some in (letters, digits):
            secrets.SystemRandom().shuffle(some)
        word = "".join(a + b for a, b in zip(letters, digits))
        self.put("Docs/t/%s.key" % word, "Docs/t/plan.key")
        self.note("Docs/n.md", 'api_key = "%s.key"\nsee `plan.key`' % word)
        self.run_()
        self.assertEqual(self.sql("SELECT name FROM mentions"), [("plan.key",)])

    def test_a_card_number(self):
        self.put("Docs/t/plan.key")
        self.note("Docs/n.md", "my visa card: `4111 1111 1111 1111.numbers` and `plan.key`")
        self.run_()
        self.assertEqual(self.sql("SELECT name FROM mentions"), [("plan.key",)])

    def test_the_names_search_finds_no_mentioned_file(self):
        self.put("Docs/t/plan.key")
        self.note("Docs/n.md", "plan.key")
        self.run_()
        got = self.python("""
import json
from hayfind import common as C, config
from hayfind.readers import names
db = C.open_index(readonly=True)
print(json.dumps([names.search(db, "plan"), names.folders(db)]))
""")
        self.assertEqual(got, [[], []])

    def test_a_path_that_is_elsewhere(self):
        """A path from the top, and a link that climbs, mean the file at their place and no other of that name."""
        self.put("Docs/x/z.key")
        self.note("Docs/n.md", "/tmp/z.key")
        self.note("Docs/m.md", "[a](../z.key)")
        self.run_()
        self.assertEqual((self.named("Docs/n.md"), self.named("Docs/m.md")), ([], []))

    def test_the_files_off(self):
        self.put("Docs/x/z.key")
        self.note("Docs/n.md", "z.key and [m](m.md)")
        self.note("Docs/m.md", "x")
        self.run_()
        self.assertEqual(len(self.named("Docs/n.md")), 2)
        self.settings(yes("~/Docs"), sources={"files": False}, **self.off)
        self.assertEqual(self.python("""
from hayfind import common as C, mentions as M
print(len(M.of(C.open_index(readonly=True), "file:Docs/n.md", "file", "Docs/n.md")))
"""), 0)

    def test_a_result_names_no_more_than_so_many(self):
        self.put(*["Docs/x/z%d.key" % i for i in range(M.SHOWN + 3)])
        self.note("Docs/n.md", " ".join("`z%d.key`" % i for i in range(M.SHOWN + 3)))
        self.run_()
        rc, out, _err = self.w.run(CLI, "search", "lantern", "--exact", "--json", "--no-log")
        self.assertEqual((rc, len(json.loads(out)["results"][0]["mentions"])), (0, M.SHOWN))

    def test_a_document_counts_before_a_listed_file(self):
        """The longest end of the text means a document: no file of the shorter name gets into the list for it."""
        self.note("Docs/y/My plan.md", "x")
        self.note("Docs/n.md", "see My plan.md")
        self.run_()
        among = ("import json\nfrom hayfind import common as C, mentions as M\n"
                 "print(json.dumps(sorted(M.among(C.open_index(), ['Docs/x/plan.md', 'Docs/z/plan.md']))))")
        self.assertEqual(self.python(among), [])
        for text, want in (("see plan.md", ["Docs/x/plan.md", "Docs/z/plan.md"]),
                           ("see `x/plan.md`", ["Docs/x/plan.md"])):
            self.note("Docs/n.md", text)
            self.run_()
            self.assertEqual(self.python(among), want)

    def test_a_mentions_line_holds_one_line(self):
        self.assertEqual(len("\n".join(M.lines({"mentions": [{"path": "a\nb.key", "where": "c\nd", "link": None}]}))
                             .splitlines()), 1)


# `collect` with one function of the files reader in another's place.
PATCHED = r'''
import json, os, sys
sys.path.insert(0, %r)
from hayfind import collect, common as C
from hayfind.readers import files as F
%%s
sys.exit(collect.main(["--json"]))
''' % str(SRC)


class Again(MentionsBase):
    """The second read of an unchanged file, for its names alone."""

    def setUp(self):
        MentionsBase.setUp(self)
        self.settings(yes("~/Docs"), **self.off)
        self.note("Docs/0.txt", "the one the access probe reads")
        self.put("Docs/t/plan.key", "Docs/t/deck.key")

    def patched(self, code):
        p = self.w.base / "patched.py"
        p.write_text(PATCHED % code, encoding="utf-8")
        rc, out, err = self.w.run(str(p))
        self.assertEqual(rc, 0, err[-2000:])
        return out + err

    def unmarked(self):
        self.sql("DELETE FROM mention_marks")
        self.sql("DELETE FROM mentions")

    def word(self, rel, text):
        subprocess.run(["/usr/bin/textutil", "-convert", "docx", "-stdin", "-inputencoding", "utf-8", "-format", "txt",
                        "-output", str(self.home / rel)], input=text.encode(), check=True)

    def test_a_touched_file(self):
        """The same text with a new date is read for its names in that run, not in the next one."""
        self.note("Docs/n.md", "plan.key")
        self.run_()
        self.unmarked()
        os.utime(str(self.home / "Docs/n.md"), (1000000000, 1000000000))
        self.run_()
        self.assertEqual(self.named("Docs/n.md"), ["Docs/t/plan.key"])

    def test_a_file_that_changes_meanwhile(self):
        """Between the walk and the second read: nothing of the new text is kept under the old one's mark."""
        self.note("Docs/n.md", "plan.key")
        self.word("Docs/w.docx", "plan.key")
        self.run_()
        self.unmarked()
        self.word("other.docx", "deck.key")
        self.patched(r"""
real = F._names_again
def again(p, rel, *a):
    if rel.endswith("n.md"):
        open(p, "w").write("deck.key")
    if rel.endswith("w.docx"):
        os.replace(os.environ["HOME"] + "/other.docx", p)
    return real(p, rel, *a)
F._names_again = again
""")
        self.assertEqual(sorted(self.marks()), ["file:Docs/0.txt"])
        self.run_()
        self.assertEqual((self.named("Docs/n.md"), self.named("Docs/w.docx")), (["Docs/t/deck.key"],) * 2)

    def test_it_opens_the_file_by_the_rules(self):
        rules, got = object(), []
        ctx = types.SimpleNamespace(mentions=M.Taker({}))
        with mock.patch.object(F.G, "safe_read_bytes", lambda p, rules=None: got.append(rules) or b""), \
                mock.patch.object(F, "stage_copy", lambda p, c, e, rules=None: got.append(rules) or ("/none", "h2")), \
                mock.patch.object(F, "_unlink", lambda p: None):
            F._names_again("/none", "n.md", "md", None, "h", ctx, rules)
            F._names_again("/none", "n.docx", "office", None, "h", ctx, rules)
        self.assertEqual(got, [rules, rules])

    def test_a_text_that_could_not_be_made(self):
        """A page or Word file that isn't converted has no names. It isn't tried in every run, and is read again once a
        converter has made its text."""
        self.note("Docs/p.html", "<p>plan.key</p>")
        self.word("Docs/w.docx", "plan.key")
        fails = r"""
def fails(*a, **kw):
    print("tried")
    raise TimeoutError("no")
F.office_text = F.walled_text = fails
"""
        self.assertEqual(self.patched(fails).count("tried"), 2)
        self.assertEqual(sorted(self.marks()), ["file:Docs/0.txt"])
        self.assertEqual(self.patched(fails).count("tried"), 2)
        self.assertTrue(self.marks()["file:Docs/w.docx"].startswith(M.VERSION + M.FAILED + ":"))
        self.assertEqual(self.patched(fails).count("tried"), 0)
        self.assertEqual(self.named("Docs/w.docx"), [])
        self.python("""
from hayfind import collect, common as C, derived as D
db = C.open_index()
h = db.execute("SELECT content_hash FROM documents WHERE doc_id='file:Docs/w.docx'").fetchone()[0]
D.made_by("file:Docs/w.docx", h, "office", {"tool": "x", "route": "layer"})
class Doc: doc_id, content_hash = "file:Docs/w.docx", h
D.record(db, Doc)
db.commit()
print(1)
""")
        self.run_()
        self.assertEqual(self.named("Docs/w.docx"), ["Docs/t/plan.key"])

    def test_a_place_nobody_can_judge(self):
        """A file no reader takes, that the rules say no about or can't tell of: neither is listed."""
        self.put("Docs/t/unsure.key", "Docs/t/no.key")
        self.note("Docs/n.md", "`plan.key` `unsure.key` `no.key`")
        self.patched(r"""
from hayfind import locations as L
real = L.Rules._read_names
def asked(self, path, pl, folder):
    a, told = real(self, path, pl, folder)
    name = os.path.basename(pl.stored)
    return {"unsure.key": L.Answer(None, L.CANT_TELL, reason="x"), "no.key": L.Answer(False, "left_out")}.get(
        name, a), told
L.Rules._read_names = asked
""")
        self.assertEqual(self.listed(), ["Docs/t/plan.key"])
        self.run_()
        self.assertEqual(self.listed(), ["Docs/t/no.key", "Docs/t/plan.key", "Docs/t/unsure.key"])


class Refused(unittest.TestCase):
    def test_a_text_the_scan_refused(self):
        """Its names are kept by nobody, and those of the document beside it are."""
        batch = [M.Taken("file:%s.md" % d, "m", "md", "plan.key", (), [("plan.key", False)], ()) for d in "ab"]
        for part in "tln":
            with mock.patch.object(redact, "scan_and_redact", lambda items, staging: {
                    k: (None if k == (part, 0) else t, {}) for k, t in items}):
                self.assertEqual(M._clean(batch, None), [[], [("plan.key", False)]], part)


if __name__ == "__main__":
    unittest.main()
