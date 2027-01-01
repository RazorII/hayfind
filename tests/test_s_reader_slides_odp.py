"""test_s_reader_slides_odp.py: presentations of the kind .odp (readers/slides.py).

    scripts/run-tests.sh test_s_reader_slides_odp
"""
from __future__ import annotations

import io
import os
import random
import resource
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

import _decks as D
from _decks import Slide
from _harness import SRC, require_temp_home, temp_tree
_T = temp_tree("ls-slides-odp-")
require_temp_home("test_s_reader_slides_odp")

from hayfind.readers import child as R, kinds, slides as S, tables_guard, unpack as U  # noqa: E402
from hayfind.readers.child import Part, Record, Table  # noqa: E402

UNREADABLE = Record(flags=("unreadable",))
TALK = [Slide("Opening", ["Forty chairs"], notes=["Ask the hall first", "Then the caterer"], boxes=[
            ("footer", ["Footer words"]), ("page-number", ["7"]), ("date-time", ["14 March"]), ("header", ["Head"])]),
        Slide("Costs", table=[["Item", "Amount"], ["", ""], ["Tables", "42"]]),
        Slide("Backup", ["Kept back"], hidden=True),
        Slide("Closing", ["The last word"])]


def slide(no, label, lines, hidden=False, cut=False):
    return Part("slide", no, label, hidden, None, lines, cut)


class Case(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.path = os.path.join(d.name, "talk.odp")

    def got(self, slides, **kw):
        return S.read(D.odp(self.path, slides, **kw))

    def one(self, raw):
        """The Part of a presentation with one slide of this XML."""
        got = self.got([Slide(raw=raw)])
        self.assertEqual((got.flags, len(got.parts)), ((), 1))
        return got.parts[0]

    def content(self, *a):
        return self.got([], change={"content.xml": D.odp_content(*a)})


class TestSlides(Case):
    def test_a_talk(self):
        self.assertEqual(self.got(TALK), Record("", [
            slide(1, "Opening", ["Opening", "Forty chairs", "Notes: Ask the hall first", "Then the caterer"]),
            slide(2, "Costs", ["Costs", Table("Costs", [(1, ["Item", "Amount"]), (3, ["Tables", "42"])])]),
            slide(3, "Backup", ["Backup", "Kept back"], True), slide(4, "Closing", ["Closing", "The last word"])]))

    def test_the_same_as_the_other_kind(self):
        deck = [s._replace(boxes=()) for s in TALK] + [Slide(), Slide(None, ["b"])]
        self.assertEqual(self.got(deck), S.read(D.pptx(self.path, deck)))

    def test_its_text_and_not_its_name_says_what_it_is(self):
        self.path = self.path[:-3] + "pptx"
        self.assertEqual(len(self.got(TALK).parts), 4)

    def test_titles(self):
        title = '<draw:g><draw:rect presentation:class="title"><text:p>One</text:p></draw:rect></draw:g>'
        got = self.one(title + D.odp_box("title", ["two", ""]) + D.odp_box("subtitle", ["Under"]))
        self.assertEqual(got, slide(1, "One two", ["One", "two", "Under"]))
        got = self.got([Slide("a", notes=["b"], raw="<presentation:notes>%s</presentation:notes>" % D.odp_box(
            "title", ["no title"]))])
        self.assertEqual(got.parts, [slide(1, "a", ["a", "Notes: no title", "b"])])

    def test_a_paragraph(self):
        for xml, line in (
                ('Forty<text:s text:c="3"/>chairs<text:tab/>and<text:line-break/>tables', "Forty chairs and tables"),
                ('Page <text:page-number>7</text:page-number>of', "Page of"),
                ('<text:date>14 March</text:date><text:time>9:00</text:time>Due', "Due"),
                ('<presentation:footer/><presentation:date-time>x</presentation:date-time>Kept', "Kept"),
                ('a<office:annotation><dc:creator>Someone</dc:creator><text:p>A comment</text:p></office:annotation>b',
                 "ab"),
                ('see <text:a>this</text:a>', "see this"),
                ('a<draw:frame><svg:title>x</svg:title><svg:desc>A photo</svg:desc></draw:frame>b', "ab"),
                ('a<draw:object><text:p>put in</text:p></draw:object>b', "ab")):
            self.assertEqual(self.one("<text:p>%s</text:p><text:h>Head</text:h>" % xml).lines, [line, "Head"])

    def test_a_cell_keeps_its_lines_for_the_check(self):
        got = self.one(D.odp_table([[["Code", " "], "<text:p>4<text:line-break/>2</text:p>"], [["a", "b"]]]))
        self.assertEqual(got.lines, [Table("", [(1, ["Code", "4\n2"]), (2, ["a\nb"])])])

    def test_only_the_parts_it_needs_are_opened(self):
        opened, really = [], U.Package.open

        def spy(package, part):
            opened.append(part)
            return really(package, part)
        with mock.patch.object(U.Package, "open", spy):
            self.got(TALK, change={"Basic/Standard/Module1.xml": "<a/>", "styles.xml": "<a/>", "Object 1": "a"})
        self.assertEqual(opened, ["META-INF/manifest.xml", "content.xml"])


class TestTables(Case):
    def cell(self, text="", n="", kind="table-cell"):
        return "<table:%s%s>%s</table:%s>" % (
            kind, ' table:number-columns-repeated="%s"' % n if n else "", D.odp_para(text) if text else "", kind)

    def row(self, *cells, n=""):
        return "<table:table-row%s>%s</table:table-row>" % (
            ' table:number-rows-repeated="%s"' % n if n else "", "".join(cells))

    def rows(self, *rows):
        got = self.one(D.odp_box(None, ["x"]) + D.odp_table(rows))
        self.assertFalse(got.cut)
        return got.lines[1].rows

    def test_what_stands_there_more_than_once(self):
        c, r = self.cell, self.row
        self.assertEqual(self.rows(r(c("a", 2), c("", 3), c("b")), r(c("", 9), n=4), r(c("c"), n=2), r(c("d"))), [
            (1, ["a", "a", "", "", "", "b"]), (6, ["c"]), (7, ["c"]), (8, ["d"])])
        self.assertEqual(self.rows(r(c("a"), c("b", kind="covered-table-cell"), c("", 10 ** 7)), r(n="9" * 5000),
                                   r(c("c")))[0], (1, ["a", "b"]))
        for n in ("0", "-1", "two", "\u0665", " 2"):
            self.assertEqual(self.rows(r(c("a", n), n=n)), [(1, ["a"])])
        self.assertEqual([S._times(n) for n in ("7", "9" * 5000)], [7, 10 ** 9])

    def test_a_table_said_to_be_endless(self):
        """A few hundred bytes for a million rows of ten million cells: it ends soon, at the limits, and is cut."""
        c, r, many, rows_too = self.cell, self.row, 10 ** 7, 10 ** 6   # no more, should a limit ever be gone
        for rows, cells, count in (([r(c("ab"), n=rows_too)], 1, 500_000),
                                   ([r(c("ab", many), n=rows_too)], R.MAX_CELLS, 62),
                                   ([r(c("", many), c("a")), r(c("b"))], 1, 1),
                                   ([r(c("a", 5), c("", many), c("b", many)), r(c("b"))], 5, 2)):
            start = time.process_time()
            got = self.got([Slide(raw=D.odp_table(rows))]).parts[0]
            self.assertLess(time.process_time() - start, 10)
            self.assertTrue(got.cut)
            self.assertEqual((len(got.lines[0].rows[0][1]), len(got.lines[0].rows)), (cells, count))
        wide = self.got([Slide(raw=D.odp_table([r(c("a", 9), n=rows_too)]))]).parts[0]
        self.assertLessEqual(sum(1 + len(x) for _no, x in wide.lines[0].rows), R.MAX_VALUES)

    def test_a_tables_text_is_never_a_line(self):
        cell, words = "<table:table-cell>%s</table:table-cell>", "<text:p>telling</text:p>"
        for inner in (words, "<table:table-row>%s</table:table-row>" % words, cell % words,
                      "<table:table-row><table:table-row/></table:table-row>",
                      "<table:table/>", self.row(cell % "<table:table/>"), self.row(cell % (cell % words)),
                      self.row(cell % D.odp_table([["b"]]))):
            self.assertEqual(self.got([Slide("a", raw="<table:table>%s</table:table>" % inner)]), UNREADABLE)
        for raw in ("<table:table-row/>", cell % words, "<draw:page/>"):
            self.assertEqual(self.got([Slide("a", raw=raw)]), UNREADABLE)

    def test_a_heading_anywhere_on_the_slide(self):
        for i, s in enumerate(D.lists_of_passwords(D.odp_table)):
            out = io.BytesIO()
            R.write(out, self.got([s]), "talk.odp")
            self.assertNotIn("telling", repr(R.read_record(out.getvalue())), i)

    def test_the_check_has_to_be_there(self):
        for on in (False, True):
            with mock.patch.object(tables_guard, "READY", on):
                self.assertEqual(kinds.kind_of("talk.odp") is not None, on)


class TestLimits(Case):
    def test_the_text_ends_with_the_budget(self):
        deck = [Slide("abcd", ["efgh"], notes=["ijkl"]), Slide("mnop"), Slide(), Slide("qrst")]
        whole = [slide(1, "abcd", ["abcd", "efgh", "Notes: ijkl"]), slide(2, "mnop", ["mnop"]),
                 slide(4, "qrst", ["qrst"])]
        for text, want in ((28, whole), (27, whole[:2] + [slide(4, "qrs", ["qrs"], cut=True)]),
                           (12, [whole[0], slide(2, "", [], cut=True)]),
                           (6, [slide(1, "abcd", ["abcd", "ef"], cut=True)])):
            with mock.patch.object(S, "Budget", lambda: R.Budget(text, 1000)):
                self.assertEqual(self.got(deck).parts, want, text)

    def test_a_slide_isnt_read_on_behind_the_end(self):
        asked = []

        class Counted(R.Budget):
            def line(self, s):
                asked.append(s)
                return R.Budget.line(self, s)
        with mock.patch.object(S, "Budget", lambda: Counted(3)):
            self.assertEqual(self.got([Slide(None, ["ab"] * 1000, notes=["n"]), Slide("c")]).parts,
                             [slide(1, "", ["ab", "a"], cut=True)])
        self.assertEqual(asked, ["ab", "ab"])

    def test_too_many_slides(self):
        with mock.patch.object(S, "MAX_PARTS", 2):
            for n in (2, 3, 5):
                self.assertEqual(len(self.got([Slide("s%d" % i) for i in range(n)] + [Slide()]).parts), min(n, 3))

    def test_styles_that_hide(self):
        page = ('<office:presentation><draw:page draw:style-name="%s"><text:p>x</text:p></draw:page>'
                '</office:presentation>')
        many = "".join(D.HIDING.replace("dp2", "dp%d" % i) for i in range(S.MAX_HIDING))
        self.assertEqual(self.content(page % "dp9999", many).parts, [slide(1, "", ["x"], True)])
        self.assertEqual(self.content(page % "dp1", D.HIDING.replace("hidden", "visible") + D.HIDING).parts,
                         [slide(1, "", ["x"])])
        self.assertEqual(self.content(page % "dp1", many + D.HIDING.replace("dp2", "more")), UNREADABLE)
        self.assertEqual(self.content(page % "dp1", D.HIDING.replace("dp2", "d" * 501)), UNREADABLE)


class TestWhatIsntAPresentation(Case):
    def test_locked(self):
        manifest = D.odp_manifest('<manifest:encryption-data manifest:checksum="x"/>')
        for content in (os.urandom(200), None):          # a part locked by itself, and a whole package that is
            self.assertEqual(self.got(TALK, change={"META-INF/manifest.xml": manifest, "content.xml": content}),
                             Record(flags=("locked",)))

    def test_other_files(self):
        for body in ("", "<office:spreadsheet><table:table/></office:spreadsheet>", "<office:text/>",
                     "<draw:page><text:p>x</text:p></draw:page>"):
            self.assertEqual(self.content(body), UNREADABLE)
        for data in (None, "", "<a/>", "<!DOCTYPE a><a/>", D.odp_content("<office:presentation/>")[:-9]):
            self.assertEqual(self.got(TALK, change={"content.xml": data}), UNREADABLE)
        self.assertEqual(self.got(TALK, change={"META-INF/manifest.xml": "<"}), UNREADABLE)
        self.assertEqual(self.got(TALK, change={"META-INF/manifest.xml": None}).flags, ())
        self.assertEqual(self.got([]), Record("", []))

    def test_a_damaged_one_is_unreadable_and_nothing_else(self):
        """3,000 times a talk that is cut short, has other bytes in it or zeros: no text that wasn't there, no error."""
        D.odp(self.path, TALK)
        with open(self.path, "rb") as f:
            whole = f.read()
        honest, dice, bad = S.read(self.path), random.Random(18), 0
        for i in range(3000):
            data, at = bytearray(whole), dice.randrange(len(whole))
            if i % 3 == 0:
                del data[at:]
            elif i % 3 == 1:
                data[at] ^= 1 << dice.randrange(8)
            else:
                n = min(dice.randint(1, 64), len(data) - at)
                data[at:at + n] = bytes(n)
            with open(self.path, "wb") as f:
                f.write(data)
            got = S.read(self.path)
            if got.flags:
                self.assertIn(got, (UNREADABLE, Record(flags=("locked",))))
                bad += 1
            else:
                self.assertEqual(got, honest)            # a byte nobody reads, such as a date
        self.assertGreater(bad, 2500)


ALONE = """
import resource, sys
sys.path.insert(0, sys.argv[1])
import hayfind.readers.slides as S
before = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
got = S.read(sys.argv[2])
print((resource.getrusage(resource.RUSAGE_SELF).ru_maxrss - before) * (1 if sys.platform == "darwin" else 1024))
print(" ".join(got.flags), len(got.parts))
"""


class TestMemory(Case):
    def test_many_things_that_hold_nothing(self):
        cells = "<table:table-row>%s</table:table-row>" % ("<table:table-cell/>" * 600_000)
        more = cells.replace("<table:table-cell/>", '<table:table-cell table:number-columns-repeated="20000000"/>', 1)
        for raw in ("<table:table/>" * 600_000, "<text:p/>" * 600_000, "<table:table>%s</table:table>" % more,
                    "</draw:page><draw:page>" * 300_000):
            D.odp(self.path, [Slide("a", raw=raw)])
            got = subprocess.run([sys.executable, "-I", "-S", "-B", "-c", ALONE, str(SRC), self.path], check=True,
                                 env={}, timeout=100, stdout=subprocess.PIPE, universal_newlines=True, preexec_fn=(
                                     lambda: resource.setrlimit(resource.RLIMIT_CPU, (90, 90)))).stdout.split("\n")
            self.assertEqual(got[1], " 1", raw[:30])
            self.assertLess(int(got[0]) / 1e6, 30, raw[:30])


if __name__ == "__main__":
    unittest.main()
