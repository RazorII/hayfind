"""test_s_reader_iwork.py: Pages, Numbers and Keynote documents (readers/iwork.py): what comes out of them and what doesn't,
and an end within bounds for hostile files.

    scripts/run-tests.sh test_s_reader_iwork

The documents are made by _iwork_files.py from invented words.
"""
from __future__ import annotations

import functools
import io
import os
import random
import resource
import struct
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from unittest import mock

import _iwork_files as I
from _harness import SRC, require_temp_home, temp_tree
from _iwork_files import Doc, Money, Raw, Rich, Sheet, Slide, When, m, ref, refs, varint
_T = temp_tree("ls-iwork-")
require_temp_home("test_s_reader_iwork")

from _zip_parts import Part as ZipPart, write as write_zip  # noqa: E402

from hayfind.readers import child as R, iwork as W, tables_guard as G, unpack as U  # noqa: E402
from hayfind.readers.child import Part, Record, Table  # noqa: E402

UNREADABLE, LOCKED = Record(flags=("unreadable",)), Record(flags=("locked",))
BEDS = [["Plant", "Row", "Sown"], ["leek", 4, datetime(2026, 3, 14)], [], ["chard", 12.5, True]]
ROWS = [(1, ["Plant", "Row", "Sown"]), (2, ["leek", "4", "2026-03-14"]), (4, ["chard", "12.5", "TRUE"])]
OBJECT = "\ufffc"                                         # stands in a text where a table or a footnote's mark is
NOTE = "\x0e"


def lines_of(got):
    """All lines of a Record's texts and slides, a table's rows joined."""
    out = []
    for p in got.parts:
        for x in p.lines or ():
            out += [" | ".join(c) for _no, c in x.rows] if isinstance(x, Table) else [x]
    return out


class Case(unittest.TestCase):
    maxDiff = 4000

    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.dir, self.d = d.name, Doc()

    def path(self, name):
        return os.path.join(self.dir, name)

    def pages(self, body, **kw):
        body = self.d.text(body) if isinstance(body, str) else body
        return W.read(self.d.pages(self.path("a.pages"), body, **kw))

    def body(self, *a, **kw):
        """The lines of a Pages document with one text."""
        got = self.pages(self.d.text(*a, **kw))
        self.assertEqual((got.flags, got.left_out), ((), 0))
        return lines_of(got)

    def numbers(self, *sheets, **kw):
        return W.read(self.d.numbers(self.path("a.numbers"), sheets, **kw))

    def rows(self, rows, **kw):
        """The rows of a Numbers document with one table."""
        got = self.numbers(Sheet("Beds", [self.d.table("Plants", rows, **kw)]))
        self.assertEqual((got.flags, len(got.parts)), ((), 1))
        return got.parts[0].rows

    def cell(self, v):
        """What one cell says."""
        self.d = Doc()
        got = self.rows([["", v]])
        return got[0][1][1] if got else ""

    def keynote(self, *slides, **kw):
        return W.read(self.d.keynote(self.path("a.key"), slides, **kw))


def slide(no, label, lines, hidden=False):
    return Part("slide", no, label, hidden, None, lines, False)


class TestPages(Case):
    def test_a_letter(self):
        got = self.pages("Beds\nSow in March\n\n  The  leek \r\nLast\x05one")
        self.assertEqual(got, Record("", [Part("text", None, "", False, None, ["Beds", "Sow in March", "The leek", "Last", "one"],
                                               False)]))

    def test_a_table_and_a_box_stand_behind_their_paragraph(self):
        table = self.d.table("Plants", BEDS, pages=True)
        text = self.d.text("One %s\nTwo %s two\nThree" % (OBJECT, OBJECT), attached=[(4, table), (10, self.d.box("In a box"))])
        self.assertEqual(self.pages(text).parts[0].lines, ["One", Table("Plants", ROWS), "Two two", "In a box", "Three"])

    def test_places_count_as_apple_counts_them(self):
        """A letter beyond the first 65,536 counts as two."""
        leaf = chr(0x1F33F)
        text = "%s%s Name %s\nnext" % (leaf, leaf, OBJECT)
        self.assertEqual(self.body(text, marked=[(5, 9, I.PLACEHOLDER)], attached=[(10, self.d.box("box"))]),
                         [leaf + leaf, "box", "next"])

    def test_boxes_on_the_pages_from_the_top(self):
        a, b, c, e = (self.d.box(t, x=x, y=y) for t, x, y in (("low", 0, 90), ("right", 50, 10), ("left", 5, 10), ("two", 0, 0)))
        self.assertEqual(lines_of(self.pages("Body", floating=[(1, [e]), (0, [a, b, c])])),
                         ["Body", "left", "right", "low", "two"])

    def test_a_thing_only_the_order_of_all_things_names(self):
        self.assertEqual(lines_of(self.pages("Body", more=[self.d.box("a poster's text")])), ["Body", "a poster's text"])

    def test_groups_pictures_and_charts(self):
        inner = self.d.group(self.d.box("deep", y=5), self.d.picture(title="A pond", caption="in May", y=1), y=3)
        things = [self.d.group(inner, self.d.box("top"), y=0), self.d.picture(5021, title="Rain in Oslo", y=9),
                  self.d.picture(title="kept", caption="unseen", hide=("caption",), y=10),
                  self.d.picture(3007, title="unseen", caption="A film", hide=("title",), said="Described words", y=11)]
        self.assertEqual(lines_of(self.pages("", floating=[(0, things)])),
                         ["top", "A pond", "in May", "deep", "Rain in Oslo", "kept", "A film"])

    def test_a_text_that_flows_through_two_boxes(self):
        one, two = self.d.flowing("Begins here\nand ends there")
        self.assertEqual(lines_of(self.pages("Body", floating=[(0, [one]), (1, [two])])), ["Body", "Begins here", "and ends there"])

    def test_a_box_with_a_text_in_both_places(self):
        """Where a box names its text twice, the newer place counts."""
        new, old = self.d.text("The new words"), self.d.text("The old words")
        both = self.d.add(2011, self.d.shape_info(new, old=old))
        self.assertEqual(lines_of(self.pages("", floating=[(0, [both])])), ["The new words"])
        only = self.d.add(2011, self.d.shape_info(None, old=old))
        self.assertEqual(lines_of(self.pages("", floating=[(0, [only])])), ["The old words"])

    def test_footnotes(self):
        text = "Leeks%s like water\nChard%s" % (NOTE, NOTE)
        self.assertEqual(self.body(text, notes=[(5, " " + NOTE + " As in Oslo"), (23, NOTE + " Not always")]),
                         ["Leeks like water", "As in Oslo", "Chard", "Not always"])

    def test_nothing_twice(self):
        box = self.d.box("Once")
        text = self.d.text("%s and %s" % (OBJECT, OBJECT), attached=[(0, box), (6, box)])
        self.assertEqual(lines_of(self.pages(text, floating=[(0, [box, box])], more=[box])), ["and", "Once"])

    def test_two_boxes_with_the_same_words(self):
        self.assertEqual(lines_of(self.pages("Same", floating=[(0, [self.d.box("Same")])])), ["Same", "Same"])

    def test_a_tables_name_is_a_line_when_it_is_shown(self):
        for shown, more in ((True, ["Plants"]), (False, [])):
            for hide, said in (((), ["Over it", "Under it"]), (("title", "caption"), [])):
                self.d = Doc()
                t = self.d.table("Plants", [["leek"]], shown, pages=True, title="Over it", caption="Under it", hide=hide)
                self.assertEqual(self.pages("", floating=[(0, [t])]).parts[0].lines, said + more + [Table("Plants", [(1, ["leek"])])])

    def test_no_text_at_all(self):
        self.assertEqual(self.pages(""), Record("", []))
        self.d = Doc()
        self.assertEqual(self.pages(" \n %s" % OBJECT, floating=[(0, [self.d.box(" ")])]), Record("", []))


class TestHeadersAndFooters(Case):
    REST = (["Rest left", "", "Rest right"], ["Page \x0e"])

    def shown(self, *sections):
        found = [self.d.section(**s) for s in sections]
        got = lines_of(self.pages(self.d.text("One\x04Two\x04Three", sections=found)))
        self.assertEqual(got[:3], ["One", "Two", "Three"][:len(got)])
        return got[3:]

    def test_once_each_behind_the_rest(self):
        self.assertEqual(self.shown(dict(rest=self.REST)), ["Rest left", "Rest right", "Page"])

    def test_the_first_page_and_even_ones(self):
        """Theirs are in the file also when they aren't shown."""
        first, even = (["On the first"], ["Oslo"]), (["On even ones"], ["Oslo"])
        self.assertEqual(self.shown(dict(rest=self.REST, first=first, even=even)),
                         ["On the first", "Oslo", "On even ones", "Rest left", "Rest right", "Page"])
        for kw in ({"first_on": False}, {"blank_first": True}):
            self.d = Doc()
            self.assertEqual(self.shown(dict(rest=self.REST, first=first, **kw)), ["Rest left", "Rest right", "Page"])
        self.d = Doc()
        self.assertEqual(self.shown(dict(rest=self.REST, even=even, even_on=False)), ["Rest left", "Rest right", "Page"])

    def test_sections(self):
        """One with the same words, one that goes on with those before it, one with its own."""
        self.assertEqual(self.shown(dict(rest=(["A"], ["B"])), dict(rest=(["A"], ["C"])), dict(rest=(["D"], ["E"]), goes_on=True)),
                         ["A", "B", "C"])
        self.d = Doc()
        self.assertEqual(self.shown(dict(rest=(["A"], ["B"]), goes_on=True)), ["A", "B"])          # nothing before it

    def test_a_table_in_one(self):
        text = self.d.text("Beds " + OBJECT, attached=[(5, self.d.table("Plants", [["leek"]], pages=True))])
        self.assertEqual(self.shown(dict(rest=([text], ["Beds"]))), ["Beds", "leek"])

    def test_no_shape_of_a_pages_template(self):
        self.assertNotIn("Only the template has it", self.shown(dict(rest=self.REST)))


class TestWhatIsLeftOut(Case):
    def test_a_placeholder(self):
        """A template's text that asks to be replaced."""
        text = "Dear Lorem ipsum dolor,\nSit amet\nA line of my own"
        self.assertEqual(self.body(text, marked=[(5, 22, I.PLACEHOLDER), (24, 32, I.PLACEHOLDER)]), ["Dear ,", "A line of my own"])
        self.d = Doc()
        self.assertEqual(self.pages(self.d.text("Lorem\nipsum", marked=[(0, 11, I.PLACEHOLDER)])), Record("", []))

    def test_a_field_or_a_link_is_text(self):
        """No file says whether a sender's name was filled in, so what stands there is given."""
        self.assertEqual(self.body("From Ada Example, see here", marked=[(5, 16, I.FIELD), (18, 26, I.LINK)]),
                         ["From Ada Example, see here"])

    def test_deleted_text(self):
        """Kept in the file while changes are recorded. What was in it is out as well."""
        box = self.d.box("in the deleted part")
        self.assertEqual(self.body("Keep this drop %s this keep\nthat" % OBJECT, deleted=[(10, 21)], attached=[(15, box)]),
                         ["Keep this keep", "that"])
        self.d = Doc()
        self.assertEqual(self.body("One\nTwo\nThree", deleted=[(3, 7)], marked=[(5, 9, I.PLACEHOLDER)]), ["Onehree"])

    def test_comments_and_descriptions(self):
        box = self.d.box("A box", comment=self.d.add(3056, m((1, "A comment"))), said="A description")
        self.assertEqual(lines_of(self.pages("Body", floating=[(0, [box])])), ["Body", "A box"])

    def test_types_nobody_knows(self):
        """One that holds a text which isn't given says that something is missing, however far down it names it."""
        body = lambda: self.d.text("Body")
        for inside, flags in (
                (lambda: m((1, self.d.drawable()), (4, ref(self.d.text("Unseen")))), ("cut",)),
                (lambda: m((1, m((2, m((3, ref(self.d.box("Unseen"))))))), (9, "a name")), ("cut",)),
                (lambda: ref(self.d.table("Unseen", [["leek"]], pages=True)), ("cut",)),
                (lambda: m((1, self.d.drawable()), (4, ref(self.d.text(" \n")))), ()),
                (lambda: m((1, self.d.drawable()), (4, ref(text)), (5, "Box"), (6, b"\xff\xff")), ()),    # it is given
                (lambda: m((1, "Only a name")), ()), (lambda: b"\xff", ())):
            self.d = Doc()
            text = body()
            odd = self.d.add(9999, inside())
            got = self.pages(text, floating=[(0, [odd, 5555, self.d.box("A box")])])
            self.assertEqual((lines_of(got), got.flags), (["Body", "A box"], flags))

    def test_more_of_them_than_are_kept(self):
        odd = [self.d.add(9999, m((1, "Only a name"))) for _ in range(9)]
        self.d.pages(self.path("a.pages"), self.d.text("Body"), floating=[(0, odd)])
        for most, flags in ((100, ()), (8, ("cut",))):
            with mock.patch.object(W, "MAX_MESSAGES", most):
                self.assertEqual(W.read(self.path("a.pages")).flags, flags)
        self.d = Doc()                                    # a part for the program alone: nothing on a page is in it
        for _ in range(99):
            self.d.add(9999, m((1, "Only a name")), part="Metadata")
        with mock.patch.object(W, "MAX_MESSAGES", 50):
            self.assertEqual(self.pages("Body", floating=[(0, [5555])]).flags, ())

    def test_a_long_one_costs_its_length(self):
        odd = self.d.add(9999, m((1, b"\xff" * 50_000)))
        with mock.patch.object(W, "MAX_STEPS", 40_000):
            self.assertEqual(self.pages("Body", floating=[(0, [odd])]).flags, ("cut",))
            self.d = Doc()
            self.d.add(9999, m((1, b"\xff" * 50_000)))              # one that nothing names
            self.assertEqual(self.pages("Body").flags, ())

    def test_what_stands_in_deleted_text_and_in_the_list_of_all_things(self):
        """The list doesn't bring it back, nor what is in it."""
        for kind in ("deleted", "marked"):
            self.d = Doc()
            low = self.d.box("Further down")
            box = self.d.box(self.d.text("In the box%s" % OBJECT, attached=[(10, low)]))
            group = self.d.group(self.d.box("In the group"))
            gone = {"deleted": [(1, 4)]} if kind == "deleted" else {"marked": [(1, 4, I.PLACEHOLDER)]}
            text = "a%s%sbc" % (OBJECT, OBJECT)
            left = self.d.box("Another")
            got = self.pages(self.d.text(text, attached=[(1, box), (2, group)], **gone), more=[low, box, group, left])
            self.assertEqual((lines_of(got), got.flags), (["ac", "Another"], ()))

    def test_a_box_in_the_deleted_text_of_a_box_the_list_names_later(self):
        inner, other = self.d.box("In the deleted part"), self.d.box("In the rest")
        outer = self.d.box(self.d.text("Kept%s%s" % (OBJECT, OBJECT), attached=[(4, inner), (5, other)], deleted=[(4, 5)]))
        self.assertEqual(lines_of(self.pages("Body", more=[inner, outer])), ["Body", "Kept", "In the rest"])

    def test_other_parts(self):
        """No part but the messages is ever opened: the picture of the first page, media, what a program keeps for itself."""
        with mock.patch.object(U.Package, "open", autospec=True, side_effect=U.Package.open) as opened:
            self.pages("Body", change={"preview.jpg": b"x", "QuickLook/Preview.pdf": b"%PDF", "Data/a-1.jpg": b"x", "Index/a.xml": b"x",
                                       "Index/TemplateSlide-9.iwa": b"x", "Index/MasterSlide-9.iwa": b"x"})
        self.assertEqual([c[0][1] for c in opened.call_args_list], ["Index/Document.iwa"])


class TestNumbers(Case):
    def test_sheets_and_tables(self):
        got = self.numbers(Sheet("Orders", [self.d.table("Beds", BEDS, y=50), self.d.table("Tools", [["rake"]], y=1)]),
                           Sheet(" Tools ", [self.d.table("Tools", [["hoe"]])]), Sheet("Empty", []),
                           Sheet("", [self.d.table("Alone", [["twine"]])]))
        self.assertEqual(got, Record("", [
            Part("sheet", 1, "Orders \u2013 Tools", False, [(1, ["rake"])], None, False),
            Part("sheet", 1, "Orders \u2013 Beds", False, ROWS, None, False),
            Part("sheet", 2, "Tools", False, [(1, ["hoe"])], None, False), Part("sheet", 3, "Empty", False, [], None, False),
            Part("sheet", 4, "Alone", False, [(1, ["twine"])], None, False)]))

    def test_the_other_things_on_the_sheets(self):
        """In one text behind the tables. What is printed at a page's top isn't read."""
        got = self.numbers(Sheet("One", [self.d.box("A note", y=9), self.d.table("Beds", [["leek"]], title="Of May")]),
                           Sheet("Two", [self.d.box("Another")]))
        self.assertEqual([(p.kind, p.no, p.label, p.lines) for p in got.parts],
                         [("sheet", 1, "One \u2013 Beds", None), ("sheet", 2, "Two", None),
                          ("text", None, "", ["Of May", "A note", "Another"])])

    def test_cells(self):
        for v, said in ((4, "4"), (-2.5, "-2.5"), (0, "0"), (10 ** 21, "1e+21"), (0.1, "0.1"), (Money(12.5), "12.5"), (Money(-3), "-3"),
                        (True, "TRUE"), (False, "FALSE"), ("two\u2028lines", "two\nlines"), ("  ", ""), (I.Error, ""),
                        (timedelta(hours=54), "54:00"), (timedelta(seconds=-90), "-0:01:30"), (timedelta(seconds=.4), "0:00"),
                        (Raw(bytes((5, 0)) + b"\0" * 10), "")):
            self.assertEqual(self.cell(v), said, v)

    def test_a_kind_of_cell_nobody_knows(self):
        """The document says that something is missing."""
        got = self.numbers(Sheet("Beds", [self.d.table("Plants", [["leek", Raw(bytes((5, 12)) + b"\0" * 10), "chard"]])]))
        self.assertEqual((got.flags, got.parts[0].cut, got.parts[0].rows), (("cut",), True, [(1, ["leek", "", "chard"])]))

    def test_dates(self):
        day, noon = datetime(1899, 12, 1), datetime(2026, 3, 14, 12, 30)
        for v, said in ((day, "1899-12-01"), (noon, "2026-03-14 12:30"), (When(noon, "d MMM y"), "2026-03-14"),
                        (When(noon, "HH:mm"), "12:30"), (When(noon, "EEEE 'at' h a"), "2026-03-14 12:30"),
                        (When(day, "d MMM y 'hours'"), "1899-12-01"), (When(day, "dd.MM. HH:mm"), "1899-12-01 00:00"),
                        (When(noon, ""), "2026-03-14 12:30"), (datetime(2026, 1, 1, 23, 59, 59, 999_999), "2026-01-02")):
            self.assertEqual(self.cell(v), said, v)

    def test_numbers_and_dates_that_are_none(self):
        def made(kind, flag, *v):
            return Raw(bytes((5, kind)) + b"\0" * 6 + struct.pack("<L", flag) + struct.pack("<d", *v))
        for v in (float("nan"), float("inf"), 1e300, -1e300):
            for kind in (5, 7):
                self.assertEqual(self.cell(made(kind, 4 if kind == 5 else 2, v)), "")
        self.assertEqual(self.cell(made(2, 2, 7.5)), "7.5")                     # a number as eight bytes, not sixteen
        self.assertEqual(self.cell(made(2, 2, float("inf"))), "")
        self.assertEqual(self.cell(Raw(bytes((5, 2)) + b"\0" * 6 + struct.pack("<L", 1) + b"\xff" * 16)), "")
        self.assertEqual(self.cell(Raw(bytes((5, 3)) + b"\0" * 10)), "")        # a text without its number

    def test_a_cell_with_more_than_one_style(self):
        """Two cells may share its text. A list's lines stay lines."""
        text = self.d.text("two\nlines")
        self.assertEqual(self.rows([["a", Rich(text)], [Rich(text)]]), [(1, ["a", "two\nlines"]), (2, ["two\nlines"])])

    def test_rows_and_columns_that_are_far_apart(self):
        self.assertEqual(self.rows({0: ["a", "x"], 255: ["b"], 256: ["c"], 70_000: [""] * 20 + ["d"]}, wide=True),
                         [(1, ["a", "x"]), (256, ["b"]), (257, ["c"]), (70_001, [""] * 20 + ["d"])])

    def test_what_lies_outside_the_table(self):
        """A table made smaller keeps nothing a person sees of what was there."""
        self.assertEqual(self.rows([["a", "b", "c"], ["d"], ["e"]], says=(2, 2)), [(1, ["a", "b"]), (2, ["d"])])

    def test_lists_in_pieces(self):
        self.assertEqual(self.rows([["leek", "chard"], ["leek"]], segments=True), [(1, ["leek", "chard"]), (2, ["leek"])])

    def test_the_rows_of_an_older_program(self):
        """Its cells aren't read: the document says that something is missing."""
        got = self.numbers(Sheet("Beds", [self.d.table("Old", [["leek"]], old=True), self.d.table("New", [["chard"]])]))
        self.assertEqual((got.flags, [(p.label, p.rows, p.cut) for p in got.parts]),
                         (("cut",), [("Beds \u2013 Old", [], True), ("Beds \u2013 New", [(1, ["chard"])], False)]))

    def test_a_table_in_a_group(self):
        got = self.numbers(Sheet("Beds", [self.d.group(self.d.table("Plants", [["leek"]]), self.d.box("beside"))]))
        self.assertEqual([p.rows or p.lines for p in got.parts], [[(1, ["leek"])], ["beside"]])

    def test_the_record(self):
        got = self.numbers(Sheet("Orders", [self.d.table("Beds", BEDS)]), Sheet("Notes", [self.d.box("A note")]))
        out = io.BytesIO()
        R.write(out, got, "a.numbers")
        self.assertEqual(R.read_record(out.getvalue()), Record("", (
            Part("sheet", 1, "Orders \u2013 Beds", False, tuple((n, tuple(c)) for n, c in ROWS), None, False),
            Part("sheet", 2, "Notes", False, (), None, False), Part("text", None, "", False, None, ("A note",), False)), (), 0))


class TestKeynote(Case):
    def test_a_talk(self):
        table = self.d.table("Table 1", [["Bed", "Plant"], ["North", "leek"]])
        got = self.keynote(Slide("Opening", ["Forty chairs", "and a table"], notes=["Ask first", "Then sit"]),
                           Slide("Kept back", ["Later"], hidden=True), Slide(None, (), [self.d.box("low", y=9), table]), Slide(),
                           Slide("End"))
        self.assertEqual(got, Record("", [
            slide(1, "Opening", ["Opening", "Forty chairs", "and a table", "Notes: Ask first", "Then sit"]),
            slide(2, "Kept back", ["Kept back", "Later"], True),
            slide(3, "", [Table("Table 1", [(1, ["Bed", "Plant"]), (2, ["North", "leek"])]), "low"]),
            slide(5, "End", ["End"])]))

    def test_slides_under_slides(self):
        got = self.keynote(Slide("a", children=[Slide("b", children=[Slide("c")]), Slide("d")]), Slide("e"))
        self.assertEqual([(p.no, p.label) for p in got.parts], [(1, "a"), (2, "b"), (3, "c"), (4, "d"), (5, "e")])

    def test_an_older_file(self):
        self.assertEqual([(p.no, p.label) for p in self.keynote(Slide("a"), Slide("b"), old=True).parts], [(1, "a"), (2, "b")])

    def test_a_title_in_two_lines(self):
        table = self.d.table("Table 1", [["leek"]])
        self.assertEqual(self.keynote(Slide("Beds\u2028in \nMarch", (), [table])).parts,
                         [slide(1, "Beds in March", ["Beds in", "March", Table("Beds in March", [(1, ["leek"])])])])

    def test_notes_that_begin_with_a_table(self):
        s = Slide("a", notes=[OBJECT])
        doc = self.d
        real, table = doc.text, doc.table("In the notes", [["leek"]])
        with mock.patch.object(doc, "text", lambda t, **kw: real(t, attached=[(0, table)] if t == OBJECT and not kw else (), **kw)):
            got = self.keynote(s)
        self.assertEqual(got.parts, [slide(1, "a", ["a", "Notes:", Table("a", [(1, ["leek"])])])])

    def test_no_text_of_a_template(self):
        got = self.keynote(Slide("a"))
        self.assertIn(b"Double-tap to edit", self.d.parts()["Index/TemplateSlide-1000.iwa"])
        self.assertEqual(lines_of(got), ["a"])


class TestPasswords(Case):
    """Each table passes the check under every name that stands over it."""
    LIST = [["Site", "User", "Password"], ["shop.example", "ada", "tellingword"], ["mail.example", "ada", "tellingother"],
            ["bank.example", "ada", "tellingthird"]]
    CODES = [["Door", "4837"], ["Shed", "9921"], ["Gate", "7760"]]

    def record(self, got, name):
        out = io.BytesIO()
        R.write(out, got, name)
        return R.read_record(out.getvalue())

    def test_a_list_of_them_is_left_out(self):
        got = self.record(self.numbers(Sheet("Home", [self.d.table("Table 1", self.LIST)]), Sheet("Beds", [self.d.table("x", BEDS)])),
                          "a.numbers")
        self.assertNotIn("telling", repr(got))
        self.assertEqual((got.left_out, got.flags, [p.label for p in got.parts]), (1, (), ["Beds \u2013 x"]))
        for table in ({"pages": True}, {}):
            self.d = Doc()
            t = self.d.table("Table 1", self.LIST, **table)
            got = self.record(self.pages("Body", floating=[(0, [t])]) if table else self.keynote(Slide("a", (), [t])), "a")
            self.assertNotIn("telling", repr(got))
            self.assertEqual(got.left_out, 1)
            self.assertEqual(len(got.parts), 1)

    def test_every_name_over_a_table_counts(self):
        """The sheet's, the table's, its title and caption, a text box on the sheet, the line in front."""
        def rows(name="Table 1", **kw):
            return self.d.table(name, self.CODES, **kw)
        docs = (lambda: self.numbers(Sheet("Passwords", [rows()])), lambda: self.numbers(Sheet("Home", [rows("Passwords")])),
                lambda: self.numbers(Sheet("Home", [rows(title="Passwords")])),
                lambda: self.numbers(Sheet("Home", [rows(caption="Passwords")])),
                lambda: self.numbers(Sheet("Home", [rows(), self.d.box("Passwords", y=99)])),
                lambda: self.pages(self.d.text("Passwords\n%s" % OBJECT, attached=[(10, rows(pages=True))])),
                lambda: self.pages(self.d.text("Passwords %s" % OBJECT, attached=[(10, rows(pages=True))])),
                lambda: self.pages(self.d.text("Plan\n%s" % OBJECT, attached=[(5, rows(pages=True, caption="Passwords"))])),
                lambda: self.pages("", floating=[(0, [rows("Passwords", pages=True)])]),
                lambda: self.pages("", floating=[(0, [rows(pages=True, caption="Passwords")])]),
                lambda: self.keynote(Slide("Passwords", (), [rows()])),
                lambda: self.keynote(Slide("Home", ["Passwords"], [rows(y=9)])))
        for i, make in enumerate(docs):
            self.d = Doc()
            got = self.record(make(), "a")
            for code in ("4837", "9921", "7760"):
                self.assertNotIn(code, repr(got), i)
        self.d = Doc()
        got = self.record(self.numbers(Sheet("Home", [rows()])), "a.numbers")
        self.assertIn("4837", repr(got))                  # a door's number under no such name
        words = [["Netflix", "ann", "moonlit%dheron" % 4837], ["Bank", "ann", "tinfoil%dkettle" % 9152]]
        for name, left_out in (("Logins", 1), ("Home", 0)):                        # "Logins \u2013 Table 1" isn't "Logins"
            self.d = Doc()
            got = self.record(self.numbers(Sheet(name, [self.d.table("Table 1", words)])), "a.numbers")
            self.assertEqual(got.left_out, left_out)

    PAIRS = [["bank", "tellingone"], ["pond", "tellingtwo"]]
    SITES = [["Site", "Password"], ["shop", "tellingword"]]

    def told(self, made, left_out=None):
        """Whether anything of a list came out. So many tables are left out, or some."""
        got = self.record(made, "a")
        self.assertTrue(got.left_out if left_out is None else got.left_out == left_out, got)
        return "telling" in repr(got)

    def test_a_list_that_goes_on_in_the_next_table(self):
        """A table without headings of its own has those of the tables before it on its sheet or slide."""
        for first in (self.SITES, [["Password"]], [["Our things"], ["Site", "Pass", "Login"], ["a", "b", "c"]], [["Password", I.Error]]):
            for make in (lambda *t: self.numbers(Sheet("Home", t)), lambda *t: self.keynote(Slide("Home", (), t)),
                         lambda *t: self.pages("Body", floating=[(0, t)])):
                self.d = Doc()
                a, b = self.d.table("A", first, y=1), self.d.table("B", self.PAIRS, y=2)
                self.assertFalse(self.told(make(a, b)), first)
        self.d = Doc()
        a, b = self.d.table("A", self.SITES, pages=True), self.d.table("B", self.PAIRS, pages=True)
        self.assertFalse(self.told(self.pages(self.d.text("%s\nmore\n%s" % (OBJECT, OBJECT), attached=[(0, a), (7, b)]))))
        for make in (lambda *t: self.numbers(Sheet("Home", t)), lambda *t: self.keynote(Slide("Home", (), t))):
            self.d = Doc()                                # the first one's heading can't be read
            self.assertFalse(self.told(make(self.d.table("A", [["Site", I.Error], ["shop", "telling-41x"]], y=1), self.d.table("B", self.PAIRS, y=2))))

    def test_no_heading_for_a_table_with_its_own_or_on_another_sheet(self):
        beds = [["Plant", "Beds"], ["leek", 4], ["chard", 7]]
        a, b, c = self.d.table("A", self.SITES), self.d.table("B", beds, y=2), self.d.table("C", self.PAIRS)
        got = self.record(self.numbers(Sheet("Home", [a, b]), Sheet("Two", [c])), "a.numbers")
        self.assertEqual([p.label for p in got.parts], ["Home \u2013 A", "Home \u2013 B", "Two \u2013 C"])
        self.assertEqual(got.parts[1].rows, tuple((i, tuple(map(str, r))) for i, r in enumerate(beds, 1)))
        self.d = Doc()
        a, b = self.d.table("A", self.PAIRS, y=1), self.d.table("B", self.SITES, y=2)       # one behind it says nothing of it
        self.assertEqual([p.label for p in self.numbers(Sheet("Home", [a, b])).parts][:1], ["Home \u2013 A"])

    def test_a_heading_anywhere_on_a_slide(self):
        def t(y=9):
            return self.d.table("T", self.PAIRS, y=y)
        for make in (lambda: Slide("Home", (), [self.d.box("Passwords", y=1), self.d.box("As of March", y=2), t()]),
                     lambda: Slide("Home", (), [t(1), self.d.box("Passwords", y=5)]),
                     lambda: Slide("Passwords", ["As of March"], [t()]), lambda: Slide("Home", ["Passwords", "As of March"], [t()]),
                     lambda: Slide("Home", (), [t()], notes=["These are our passwords"]),
                     lambda: Slide("Home", (), [self.d.table("T", self.PAIRS, caption="Passwords", y=5), t()])):
            self.d = Doc()
            self.assertFalse(self.told(self.keynote(make())))

    def test_a_heading_near_a_table_in_a_text(self):
        def body(text):
            return self.pages(self.d.text(text + "\n" + OBJECT, attached=[(len(text) + 1, self.d.table("T", self.PAIRS, pages=True))]))
        for text, told in (("Passwords", False), ("Passwords\nAs of March", False), ("Passwords\nAs of March\nNot all", False),
                           ("Passwords\nAs\nof\nMarch", True), ("Passwords\n" + "As of March. " * 20, True),
                           ("Beds\nAs of March", True)):
            self.d = Doc()
            self.assertEqual(self.told(body(text), int(not told)), told, text)

    def test_a_heading_for_a_table_that_stands_on_a_page_by_itself(self):
        def t():
            return self.d.table("T", self.PAIRS, pages=True, y=50)
        for body, things, told in (("Body", lambda: [self.d.box("Passwords", y=60), t()], False),
                                   ("Passwords\nBody", lambda: [t()], False),
                                   ("Change your password every year.\nBody", lambda: [t()], True), ("Body", lambda: [t()], True)):
            self.d = Doc()
            self.assertEqual(self.told(self.pages(body, floating=[(0, things())]), int(not told)), told, body)
            self.d = Doc()
            self.assertEqual(self.told(self.pages(body, more=things()), int(not told)), told, body)

    def test_a_heading_that_cant_be_read(self):
        """It counts as a password's over something that looks like some. Over anything else the document says that something
        is missing, but for a formula's error, which nothing is known to stand behind."""
        broken = {"error": I.Error, "kind": Raw(bytes((5, 4)) + b"\0" * 10), "damaged": Raw(b"\5\3"),
                  "word": Raw(bytes((5, 3)) + b"\0" * 6 + b"\x08\0\0\0" + b"\x99\0\0\0")}
        words = [["shop", "ann", "telling-41x"], ["bank", "bob", "tellingZebra7"]]
        for what, cell in broken.items():
            for title in ([], [["Our things"]]):
                self.d = Doc()
                got = self.record(self.numbers(Sheet("Home", [self.d.table("T", title + [["Site", "User", cell]] + words)])), "a")
                self.assertNotIn("telling", repr(got), what)
                self.d = Doc()
                got = self.numbers(Sheet("Home", [self.d.table("T", title + [["Site", "User", cell], ["shop", "ann", "leek"]])]))
                self.assertEqual((got.flags, got.parts[0].rows[len(title):]),
                                 (() if what == "error" else ("cut",), [(len(title) + 1, ["Site", "User"]), (len(title) + 2, ["shop", "ann", "leek"])]))
        for most, told in ((2, False), (1, True)):        # so many are looked at
            self.d = Doc()
            with mock.patch.object(W, "MAX_UNREAD", most):
                got = self.numbers(Sheet("Home", [self.d.table("T", [["Site", I.Error, I.Error], ["shop", "leek", "telling-41x"]])]))
            self.assertEqual("telling" in repr(got), told)
        self.d = Doc()                                    # an error among the values says nothing of those under it
        got = self.numbers(Sheet("Home", [self.d.table("T", [["Site", "Code"], ["a", I.Error]] + [["b", "part-41x"]])]))
        self.assertIn("part-41x", repr(got))
        self.d = Doc()
        a, b = self.d.table("A", [["Site", I.Error], ["shop", "telling-41x"]], y=1), self.d.table("B", self.PAIRS, y=2)
        self.assertFalse(self.told(self.numbers(Sheet("Home", [a, b]))))

    def test_a_name_of_a_table_that_is_left_out_isnt_a_line(self):
        t = self.d.table("Passwords of tellingada", self.LIST, True, pages=True)
        got = self.pages("Body", floating=[(0, [t])])
        self.assertEqual((lines_of(got), got.left_out), (["Body"], 1))


class TestTheContainer(Case):
    WORDS = [Part("text", None, "", False, None, ["Beds", "Sow in March"], False)]

    def test_as_a_folder(self):
        """The same parts in a folder, or in an Index.zip in one."""
        whole = self.d.pages(self.path("b.pages"), self.d.text("Beds\nSow in March"))
        os.mkdir(self.path("c.pages"))
        self.assertEqual(W.read(I.unpacked(whole, self.path("c.pages"))).parts, self.WORDS)
        for i, form in enumerate(("file", "folder", "zip in folder")):
            path = self.d.write(self.path("%d.pages" % i), form)
            self.assertEqual(W.read(path).parts, self.WORDS, form)

    def test_a_link_or_a_second_name_in_a_folder(self):
        for i, form in enumerate(("folder", "zip in folder")):
            for how in (os.symlink, os.link):
                self.d = Doc()
                path = self.d.pages(self.path("%d%s.pages" % (i, how.__name__)), self.d.text("Beds"), form=form)
                part = os.path.join(path, "Index.zip" if i else "Index/Document.iwa")
                os.rename(part, self.path("elsewhere"))
                how(self.path("elsewhere"), part)
                self.assertEqual(W.read(path), UNREADABLE, (form, how))
                os.unlink(self.path("elsewhere"))

    def test_a_part_that_becomes_a_link(self):
        path = self.d.pages(self.path("b.pages"), self.d.text("Beds"), form="folder")
        folder = W._Folder(path)
        part = os.path.join(path, "Index/Document.iwa")
        os.rename(part, self.path("elsewhere"))
        os.symlink(self.path("elsewhere"), part)
        self.assertRaises(OSError, folder.open, "Index/Document.iwa")

    def test_a_folder_that_is_a_link_isnt_followed(self):
        path = self.d.pages(self.path("b.pages"), self.d.text("Beds"), form="folder")
        os.rename(os.path.join(path, "Index"), self.path("Index"))
        os.symlink(self.path("Index"), os.path.join(path, "Index"))
        self.assertEqual(W.read(path), UNREADABLE)

    def test_locked(self):
        """With a password there is one more part, and the others hold bytes nobody can read."""
        text = self.d.text("Beds")
        for i, form in enumerate(("file", "folder", "zip in folder")):
            path = self.d.pages(self.path("%d.pages" % i), text, form=form, change={
                ".iwpv2": b"\2\0" + bytes(100), ".iwph": b"a hint", "Index/Document.iwa": bytes(range(1, 200))})
            self.assertEqual(W.read(path), LOCKED, form)
        self.assertEqual(self.numbers(Sheet("a", []), change={".iwpv2": b""}), LOCKED)
        self.d = Doc()
        path = self.d.pages(self.path("b.pages"), self.d.text("Beds"), form="zip in folder")
        with open(os.path.join(path, ".iwpv2"), "wb"):
            pass
        self.assertEqual(W.read(path), LOCKED)

    def test_whether_a_file_is_a_document_at_all(self):
        """is_document, which stands between a private key named .key and the reader."""
        def said():
            with open(self.path("a"), "rb") as f:
                return W.is_document(f.fileno())
        main, more, words = I.iwa([(1, 1, b"")]), ZipPart("Metadata/Properties.plist", b"<plist/>"), b"quincewort " * 9
        self.d.keynote(self.path("a"), [Slide("Beds")], change={"Data/server.pem": words})
        self.assertTrue(said())
        with open(self.path("a"), "rb") as f:
            whole = f.read()
        for data in (b"PK\3\4" + words, b"PK\3\4" + bytes(26) + words, whole + words, words + whole, whole[:-9], whole[:400], b""):
            with open(self.path("a"), "wb") as f:
                f.write(data)
            self.assertFalse(said())
        for good, parts in (
                (True, [ZipPart("Index/Document.iwa", main, 0), more]), (True, [ZipPart("index/document.IWA", main), more]),
                (True, [ZipPart("Index/Document.iwa", main, 0), ZipPart("Index/Slide.iwa", main, 0)]),
                (True, [ZipPart("Index/Document.iwa", words, 0), more, ZipPart(".iwpv2", b"x")]),           # locked: its bytes say nothing
                (True, [ZipPart("Index/Document.iwa", words), more]),                 # packed: nothing is unpacked to look at it
                (False, [ZipPart("Index/Document.iwa", b"\1\5\0\0" + words, 0), more]), (False, [ZipPart("id_rsa", words)]), (False, [ZipPart("Index/Document.iwa", main, 0), ZipPart("key.pem", words)]),
                (False, [ZipPart("Index/Document.iwa", words, 0), more]), (False, [ZipPart("Index/Document.iwa", b"\0\0\0", 0), more]),
                (False, [ZipPart("Index/Document.iwa", b"\0\xff\0\0" + words, 0), more]), (False, [ZipPart("a/Index/Document.iwa", main, 0), more]),
                (False, [ZipPart("index.apxl", words), more]), (False, [])):
            write_zip(self.path("a"), parts)
            self.assertEqual(said(), good, [p.name for p in parts])

    def test_locked_as_a_zip_can_be(self):
        write_zip(self.path("a.pages"), [ZipPart("Index/Document.iwa", b"x", own={"flags": 1}, listed={"flags": 1})])
        self.assertEqual(W.read(self.path("a.pages")), LOCKED)

    def test_the_ending_of_another_program(self):
        a, b, c = (self.path("a" + e) for e in (".pages", ".numbers", ".key"))
        self.d.pages(a, self.d.text("Beds"))
        self.d = Doc()
        self.d.numbers(b, [Sheet("Beds", [])])
        self.d = Doc()
        self.d.keynote(c, [Slide("Beds")])
        for path in (a, b, c):
            for name in ("x.pages", "x.numbers", "x.key", "X.KEY"):
                fits = path.rpartition(".")[2] == name.lower().rpartition(".")[2]
                self.assertEqual(W.read(path, name) == UNREADABLE, not fits, (path, name))

    def test_what_is_no_document(self):
        for parts in ([ZipPart("index.xml.gz", b"x", 0)], [ZipPart("index.apxl", b"<a/>")], [ZipPart("word/document.xml", b"<a/>")], [],
                      [ZipPart("Index.zip", b"PK", 0)], [ZipPart("Index/Tables/Document.iwa", b"\0\0\0\0", 0)]):
            write_zip(self.path("a.pages"), parts)
            self.assertEqual(W.read(self.path("a.pages")), UNREADABLE)
        for data in (b"", b"PK\3\4", b"%PDF-1.4 " * 90, b"0\x82\x04\xa4"):
            with open(self.path("a.key"), "wb") as f:
                f.write(data)
            self.assertEqual(W.read(self.path("a.key")), UNREADABLE)
        os.mkdir(self.path("b.key"))
        self.assertEqual(W.read(self.path("b.key")), UNREADABLE)

    def test_nothing_is_unpacked_without_the_main_part(self):
        write_zip(self.path("a.pages"), [ZipPart("Index/Tables/Tile.iwa", I.iwa([(1, 10000, b"")]), 0)])
        with mock.patch.object(W, "_unsnapped", side_effect=AssertionError("a part was unpacked")):
            self.assertEqual(W.read(self.path("a.pages")), UNREADABLE)

    def test_a_first_message_that_isnt_apples(self):
        text = (50, 2001, m((3, "Beds")))
        for first in ([], [(2, 10000, m((4, ref(50)), (15, b"")))], [(1, 10001, m((4, ref(50)), (15, b"")))],
                      [(1, 10000, m((4, ref(50))))], [(1, 1, m((4, ref(50)), (15, b"")))], [(1, 10000, b"\x07")]):
            write_zip(self.path("a.pages"), [ZipPart("Index/Document.iwa", I.iwa(first + [text]), 0)])
            self.assertEqual(W.read(self.path("a.pages")), UNREADABLE, first)

    def test_an_error_from_the_disk_is_raised(self):
        self.pages("Beds")
        with mock.patch.object(U.Stream, "read", side_effect=OSError("gone")):
            self.assertRaises(OSError, W.read, self.path("a.pages"))


class TestDamage(Case):
    def test_a_part_on_the_way(self):
        """Nothing says what stood in it. In the main part, what comes before the damage is read."""
        box = self.d.box("A box")
        self.d.where.update((n, "Box") for n in range(box + 1) if n in self.d.held)
        self.pages("Body", floating=[(0, [box])])
        parts = self.d.parts()
        for part, end, want in (("Index/Box.iwa", -1, "Body"), ("Index/Document.iwa", None, "Body, A box")):
            data = b"".join(bytes(W._unsnapped(p, W._Work())) for p in W._pieces(io.BytesIO(parts[part])))
            data = I.pieces(data[:end] if end else data + b"\x80")
            write_zip(self.path("a.pages"), [ZipPart(n, data if n == part else x, 0) for n, x in parts.items()])
            got = W.read(self.path("a.pages"))
            self.assertEqual((", ".join(lines_of(got)), got.flags), (want, ("cut",)))

    def test_a_change_behind_a_message(self):
        """One head can stand in front of several: only the first is the message, whatever this module knows of it."""
        root, text = m((4, ref(50)), (15, b"")), m((3, "Beds"))
        head = m((1, 50), *[(2, m((1, k), (3, len(text)))) for k in (999, 2001)])
        data = b"".join((I.head(1, 10000, len(root)), root, varint(len(head)), head, text, text))
        write_zip(self.path("a.pages"), [ZipPart("Index/Document.iwa", I.pieces(data), 0)])
        self.assertEqual(W.read(self.path("a.pages")), Record("", []))
    def test_a_part_that_is_damaged(self):
        """It costs what stands in it."""
        for bad in (b"\1\0\0\0", b"\0\5\0\0ab", b"\0\0", I.pieces(b"\5abc"), I.pieces(b"x", lambda _d: b"\3\0")):
            self.d = Doc()
            sheet = Sheet("Beds", [self.d.table("Plants", BEDS)])
            tile = "Index/Tables/Tile-%d.iwa" % next(n for n, (k, _b) in self.d.held.items() if k == 6002)
            self.d.box("A box")
            got = self.numbers(sheet, change={tile: bad})
            self.assertEqual(got, UNREADABLE)             # nothing else is in it
            got = self.numbers(sheet, Sheet("Two", [self.d.box("A box")]), change={tile: bad})
            self.assertEqual((got.flags, [(p.label, p.cut) for p in got.parts], lines_of(got)),
                             (("cut",), [("Beds \u2013 Plants", True), ("Two", False), ("", False)], ["A box"]))

    def test_what_a_table_names_and_nothing_holds(self):
        """Its rows, or its list of texts."""
        for kind, rows in ((6002, []), (6005, [(1, ["4"])])):
            self.d = Doc()
            sheet = Sheet("Beds", [self.d.table("Plants", [["leek", 4][::-1]])])
            del self.d.held[next(n for n, (k, _b) in self.d.held.items() if k == kind)]
            got = self.numbers(sheet, Sheet("Two", [self.d.box("A box")]))
            self.assertEqual((got.flags, got.parts[0].rows, got.parts[0].cut), (("cut",), rows, True))

    def test_a_main_part_that_is_damaged(self):
        self.assertEqual(self.pages("Beds", change={"Index/Document.iwa": b"\1\0\0\0"}), UNREADABLE)

    def test_a_message_that_is_damaged(self):
        good, bad = self.d.box("A box"), self.d.box("Another")
        self.d.held[bad] = 2011, self.d.held[bad][1] + b"\xff"
        got = self.pages("Body", floating=[(0, [bad, good])])
        self.assertEqual((got.flags, lines_of(got)), (("cut",), ["Body", "A box"]))

    def test_the_first_message_of_a_number_counts(self):
        """What stands behind it under the same head says how it changed."""
        text = self.d.text("Beds")
        self.d.pages(self.path("a.pages"), text)
        parts, new = [], m((3, "Something else"))
        for n, (kind, data) in sorted(self.d.held.items()):
            more = [(kind, len(new))] if n == text else []
            parts.append(I.head(n, kind, len(data), *more) + data + (new if more else b""))
        parts.append(I.head(text, 2001, len(new)) + new)
        got = W.read(self.d.write(self.path("a.pages"), change={"Index/Document.iwa": I.pieces(b"".join(parts))}))
        self.assertEqual(lines_of(got), ["Beds"])

    def test_a_cell_or_a_row_that_is_damaged(self):
        for bad in (b"\5\3" + b"\0" * 6 + b"\x08\0\0\0\1", b"\4\3" + b"\0" * 10, b"\5"):
            self.d = Doc()
            got = self.numbers(Sheet("Beds", [self.d.table("Plants", [["a"], [Raw(bad)], ["c"]])]))
            self.assertEqual((got.flags, got.parts[0].rows, got.parts[0].cut), (("cut",), [(1, ["a"]), (3, ["c"])], True), bad)

    def test_what_isnt_text(self):
        self.assertRegex(lines_of(self.pages(self.d.add(2001, m((3, b"a\xff\xfe\xed\xa0\x80b")))))[0], "^a\ufffd+b$")

    def test_a_damaged_one_gives_no_error(self):
        """1,500 times a document that is cut short or has other bytes in it, below the ZIP's own checks as well."""
        dice, seen = random.Random(18), set()
        whole = {}
        for name in ("a.pages", "a.numbers", "a.key"):
            self.d = Doc()
            t = self.d.table("Plants", BEDS + [[Rich(self.d.text("a\nb")), Money(3), timedelta(1)]])
            if name == "a.pages":
                self.d.pages(self.path(name), self.d.text("One %s\nTwo" % OBJECT, attached=[(4, t)], marked=[(6, 8, I.PLACEHOLDER)],
                                                          notes=[(9, "note")], sections=[self.d.section((["h"], ["f"]))]))
            elif name == "a.numbers":
                self.d.numbers(self.path(name), [Sheet("Beds", [t, self.d.box("x")])])
            else:
                self.d.keynote(self.path(name), [Slide("a", ["b"], [t], ["c"])])
            whole[name] = self.d.parts(), W.read(self.path(name))
            self.assertEqual(whole[name][1].flags, ())
        for i in range(1500):
            name = sorted(whole)[i % 3]
            parts, _honest = whole[name]
            part = dice.choice([n for n in parts if n.endswith(".iwa")])
            raw = bytearray(b"".join(bytes(W._unsnapped(p, W._Work())) for p in W._pieces(io.BytesIO(parts[part]))))
            at = dice.randrange(len(raw))
            if i % 4:
                raw[at] = dice.randrange(256)
            else:
                del raw[at:]
            data = I.pieces(bytes(raw)) if i % 5 else parts[part][:at] + bytes((dice.randrange(256),)) + parts[part][at + 1:]
            write_zip(self.path(name), [ZipPart(n, data if n == part else x, 0) for n, x in parts.items()])
            got = W.read(self.path(name))
            seen.add(got.flags)
            out = io.BytesIO()
            R.write(out, got, name)
            R.read_record(out.getvalue())
        self.assertEqual(seen, {(), ("cut",), ("unreadable",)})


class TestSnappy(unittest.TestCase):
    @staticmethod
    def back(*pieces):
        return bytes(W._unsnapped(b"".join(pieces), W._Work()))

    def test_every_form(self):
        long, far = bytes(range(256)) * 3, bytes(range(200)) * 400
        for size, data, want in (
                (3, b"\x08abc", b"abc"), (768, b"\xf4\xff\x02" + long, long), (61, b"\xf0\x3c" + b"x" * 61, b"x" * 61),
                (len(far), b"\xf8" + (len(far) - 1).to_bytes(3, "little") + far, far),
                (len(far), b"\xfc" + (len(far) - 1).to_bytes(4, "little") + far, far),
                (8, b"\x0cabcd\x01\x04", b"abcdabcd"), (7, b"\x08abc\x0e\x03\0", b"abcabca"), (6, b"\x08abc\x0b\x03\0\0\0", b"abcabc"),
                (12, b"\0a\x1d\x01", b"a" * 12), (65, b"\0a\xfe\x01\0", b"a" * 65),
                (len(long) + 4, b"\xf4\xff\x02" + long + b"\x61\x00", long + long[:4])):
            self.assertEqual(self.back(varint(size), data), want)

    def test_broken_ones(self):
        for data in (b"", b"\x80", b"\3\x08ab", b"\3\x08abcd", b"\2\x08abc", b"\4\x08abc", b"\5\x08abc\x01", b"\7\x08abc\x01\0",
                     b"\7\x08abc\x01\x04", b"\6\x08abc\x0e\x03", b"\4\xfc\xff\xff\xff", b"\4\xf0", varint(W.MAX_PIECE + 1) + b"\0a",
                     b"\5\x08abc\x01\x08", varint(W.MAX_PIECE + 1) + b"\xf8" + W.MAX_PIECE.to_bytes(3, "little") + bytes(W.MAX_PIECE + 1)):
            with self.assertRaises(U.Refused, msg=data):
                self.back(data)

    def test_numbers(self):
        for n in (0, 1, 127, 128, 300, 1 << 32, (1 << 64) - 1):
            self.assertEqual(W._varint(varint(n), 0), (n, len(varint(n))))
        for data in (b"", b"\x80", b"\xff" * 11, b"\x80" * 11 + b"\1"):
            self.assertRaises(U.Refused, W._varint, data, 0)

    def test_fields(self):
        data = m((1, 5), (2, "ab"), (1, 300), (3, 1.0), (4, [1.0]), (200, "c"))
        want = {1: [5, 300], 2: [b"ab"], 3: [struct.pack("<d", 1)], 4: [struct.pack("<f", 1)]}
        self.assertEqual(W._fields(data, W._Work()), want)
        self.assertEqual(W._fields(data, W._Work(), frozenset((2, 200))), {2: [b"ab"], 200: [b"c"]})
        for bad in (b"\0\1", b"\x0b", b"\x0c", b"\x0a\5ab", b"\x09abc", b"\x0dab", b"\x08", b"\x0e"):
            self.assertRaises(U.Refused, W._fields, bad, W._Work())


class TestLimits(Case):
    """Each with a small number in the place of the real one."""

    def test_the_bytes_of_all_parts(self):
        self.d.table("Plants", BEDS)
        sheet = Sheet("Beds", [self.d.box("A box"), max(n for n, (k, _b) in self.d.held.items() if k == 6000)])
        self.assertEqual(self.numbers(sheet).flags, ())
        whole = sum(len(b) for _k, b in self.d.held.values())
        with mock.patch.object(W, "MAX_BYTES", whole):   # the heads take some, too
            got = W.read(self.path("a.numbers"))
        self.assertIn(got.flags, (("cut",), ("unreadable",)))
        with mock.patch.object(W, "MAX_BYTES", 10):
            self.assertEqual(W.read(self.path("a.numbers")), UNREADABLE)

    def test_steps(self):
        many = [self.d.box("Box %d" % i, y=i) for i in range(300)]
        self.d.where.update((n, "Boxes-%02d" % (n // 60)) for n in self.d.held)
        self.pages("Body", floating=[(0, many)])
        done = []
        for n in range(20, 20_000, 700):
            with mock.patch.object(W, "MAX_STEPS", n):
                got = W.read(self.path("a.pages"))
            done.append(len(lines_of(got)))
            self.assertEqual(got.flags, () if done[-1] == 301 else ("cut",) if done[-1] else ("unreadable",))
        self.assertEqual((done[0], done[-1], done), (0, 301, sorted(done)))
        self.assertIn(1, done)                           # what was read before the boxes were put in order
        self.assertTrue(any(0 < n < 301 for n in done), done)

    def test_rows_until_the_steps_are_spent(self):
        self.rows([["leek", i] for i in range(600)])
        with mock.patch.object(W, "MAX_STEPS", 9_000):
            got = W.read(self.path("a.numbers"))
        self.assertEqual((got.flags, got.parts[0].cut), (("cut",), True))
        self.assertTrue(0 < len(got.parts[0].rows) < 600)

    def test_what_a_table_costs(self):
        self.pages("Body", floating=[(0, [self.d.table("t", [], pages=True) for _ in range(30)] + [self.d.box("After", y=9)])])
        said = []
        for n in (30 * W.TABLE, 60 * W.TABLE):
            with mock.patch.object(W, "MAX_STEPS", n):
                said.append(lines_of(W.read(self.path("a.pages"))))
        self.assertEqual(said, [["Body"], ["Body", "After"]])

    def test_messages_fields_and_entries(self):
        def flags(limit, n):
            with mock.patch.object(W, limit, n):
                return W.read(self.path("a.numbers")).flags
        self.rows([["leek%d" % i for i in range(50)], [7]])
        self.assertEqual([flags("MAX_MESSAGES", 100), flags("MAX_MESSAGES", 4)], [(), ("unreadable",)])
        self.assertEqual([flags("MAX_ENTRIES", 50), flags("MAX_ENTRIES", 49)], [(), ("cut",)])
        self.assertEqual([flags("MAX_FIELDS", 52), flags("MAX_FIELDS", 51)], [(), ("cut",)])
        self.rows({i: ["leek"] for i in range(200)})
        self.assertEqual([flags("MAX_TILE", 200), flags("MAX_TILE", 199)], [(), ("cut",)])

    def test_a_text_with_too_many_fields(self):
        """Nobody could say what of it is a template's: it isn't given."""
        text = self.d.text("a b c d", marked=[(0, 1, I.PLACEHOLDER), (2, 3, I.FIELD)])
        self.pages(text, floating=[(0, [self.d.box("A box")])])
        with mock.patch.object(W, "MAX_MARKS", 3):
            got = W.read(self.path("a.pages"))
        self.assertEqual((lines_of(got), got.flags), (["A box"], ("cut",)))

    def test_the_text_a_record_holds(self):
        for limit in (5, 12, 40):
            self.d = Doc()
            with mock.patch.object(W, "Budget", functools.partial(R.Budget, limit)):
                got = self.pages("Beds in Oslo\nSow\n" * 3)
            self.assertEqual(got.flags, ("cut",))
            self.assertLessEqual(sum(map(len, lines_of(got))), limit)
            self.d = Doc()
            with mock.patch.object(W, "Budget", functools.partial(R.Budget, limit)):
                got = self.numbers(Sheet("Beds", [self.d.table("b", BEDS), self.d.table("c", BEDS)]))
            self.assertEqual(got.flags[:1], ("cut",))

    def test_parts(self):
        slides = [Slide("Slide %d" % i) for i in range(30)]
        with mock.patch.object(W, "MAX_PARTS", 10):
            got = self.keynote(*slides)
            self.assertEqual((got.flags, len(got.parts)), (("cut",), 11))
            self.d = Doc()
            got = self.numbers(*[Sheet("%d" % i, [self.d.table("t", [["a"]])]) for i in range(30)])
            self.assertEqual((got.flags, len(got.parts)), (("cut",), 11))

    def test_the_names_a_folder_holds(self):
        path = self.d.pages(self.path("b.pages"), self.d.text("Beds"), form="folder")
        for i in range(20):
            os.mkdir(os.path.join(path, "d%d" % i))
        with mock.patch.object(W, "MAX_NAMES", 15):
            self.assertEqual(W.read(path), UNREADABLE)
        self.assertEqual(lines_of(W.read(path)), ["Beds"])


class TestHostile(Case):
    def test_things_that_lead_to_themselves(self):
        a, b = self.d.group(), self.d.group()
        self.d.held[a] = 3008, m((1, self.d.drawable()), *refs(2, [b, a]))
        self.d.held[b] = 3008, m((1, self.d.drawable()), *refs(2, [a, self.d.box("In the ring")]))
        text = self.d.text("Body%s" % OBJECT, attached=[(4, a)])
        attached = next(n for n, (k, _d) in self.d.held.items() if k == 2003)
        self.d.held[attached] = 2003, m((1, ref(text)))
        self.assertEqual(lines_of(self.pages(text, floating=[(0, [a])])), ["Body", "In the ring"])

    def test_slides_in_a_ring(self):
        self.keynote(Slide("a", children=[Slide("b")]))
        nodes = [n for n, (k, _d) in self.d.held.items() if k == 4]
        for n in nodes:
            self.d.held[n] = 4, self.d.held[n][1] + m(*refs(1, nodes))
        got = W.read(self.d.write(self.path("a.key")))
        self.assertEqual(sorted(p.label for p in got.parts), ["a", "b"])

    def test_things_deep_in_things(self):
        thing = self.d.box("At the bottom")
        for _ in range(5_000):
            thing = self.d.group(thing)
        got = self.pages("Body", floating=[(0, [thing, self.d.box("Beside", y=1)])])
        self.assertEqual((lines_of(got), got.flags), (["Body", "Beside"], ("cut",)))

    def test_a_table_that_says_it_is_endless(self):
        got = self.numbers(Sheet("Beds", [self.d.table("Plants", {0: ["a"], 5: ["b"]}, says=(10 ** 9, 10 ** 9))]))
        self.assertEqual(got.parts[0].rows, [(1, ["a"]), (6, ["b"])])
        self.d = Doc()
        t = self.d.table("Plants", [["a"]], says=((1 << 64) - 1, 1))
        tiles = m((3, m((1, m((1, 1 << 62), (2, ref(next(n for n, (k, _d) in self.d.held.items() if k == 6002))))), (2, 1 << 62))))
        self.d.held[self.d.model] = 6001, m((4, tiles), (8, "Plants"))
        got = self.numbers(Sheet("Beds", [t]))
        self.assertEqual((got.flags, got.parts[0].rows), ((), []))              # a row no table has

    def test_the_same_table_or_tile_again_and_again(self):
        """Two tables may show the same rows, and both are given. A table named twice is one table, and a tile that stands
        twice in it is one tile. What they cost is counted each time."""
        t = self.d.table("Plants", [["leek"]])
        again = [self.d.add(6000, m((1, self.d.drawable()), (2, ref(self.d.model)))) for _ in range(20)]
        got = self.numbers(Sheet("Beds", [t] * 9 + again), Sheet("Two", again))
        self.assertEqual([(p.label, p.rows) for p in got.parts],
                         [("Beds \u2013 Plants", [(1, ["leek"])])] * 21 + [("Two", [])])
        with mock.patch.object(W, "MAX_STEPS", 3_000):
            got = W.read(self.path("a.numbers"))
        self.assertEqual(got.flags, ("cut",))
        self.assertLess(len(got.parts), 15)
        self.d = Doc()
        t = self.d.table("Plants", [[4]])
        tile = next(n for n, (k, _d) in self.d.held.items() if k == 6002)
        stores = m((3, m(*[(1, m((1, i), (2, ref(tile)))) for i in range(9)], (2, 256))))
        self.d.held[self.d.model] = 6001, m((4, stores), (8, "Plants"))
        self.assertEqual(len(self.numbers(Sheet("Beds", [t])).parts[0].rows), 1)

    def test_many_tables_under_many_lines(self):
        """The lines over the tables of a sheet are looked at once, not for each table."""
        lines = self.d.box("\n".join("Line %d" % i for i in range(300)))
        tables = [self.d.table("t%d" % i, [["leek", i]], y=9) for i in range(40)]
        with mock.patch.object(G, "_may_hold", side_effect=G._may_hold) as asked:
            got = self.numbers(Sheet("Beds", [lines] + tables))
        self.assertEqual((got.flags, len(got.parts)), ((), 41))
        self.assertLess(asked.call_count, 1_000)

    def test_a_cell_of_many_lines_in_many_cells(self):
        """Each line counts each time the cell is shown."""
        text = self.d.text("a" + "\n" * 1_000)
        self.d.numbers(self.path("a.numbers"), [Sheet("Beds", [self.d.table("t", [[Rich(text)]] * 90)])])
        with mock.patch.object(W, "MAX_STEPS", 30_000):
            got = W.read(self.path("a.numbers"))
        self.assertEqual((got.flags, got.parts[0].rows[0]), (("cut",), (1, ["a"])))
        self.assertLess(len(got.parts[0].rows), 30)

    def test_a_long_text_of_marks_in_many_cells(self):
        """It comes out short, and is counted by its length."""
        self.d.numbers(self.path("a.numbers"), [Sheet("Beds", [self.d.table("t", [["a" + OBJECT * 100_000]] * 30)])])
        with mock.patch.object(W, "MAX_STEPS", 200_000):
            got = W.read(self.path("a.numbers"))
        self.assertEqual((got.flags, got.parts[0].rows[0]), (("cut",), (1, ["a"])))
        self.assertLess(len(got.parts[0].rows), 12)

    def test_a_place_that_isnt_a_number(self):
        """It counts as the top."""
        boxes = [self.d.box("b%d" % i, y=y) for i, y in enumerate((3.0, float("nan"), float("inf"), -5.0, 2.0))]
        self.assertEqual(lines_of(self.pages("", floating=[(0, boxes)])), ["b3", "b1", "b2", "b4", "b0"])

    def test_places_outside_the_text(self):
        box = self.d.box("A box")
        text = self.d.text("Body", marked=[(1 << 40, 1 << 41, I.PLACEHOLDER)], attached=[(3, box)])
        data = self.d.held[text][1]
        self.d.held[text] = 2001, data + m((9, m((1, m((1, 1 << 50), (2, ref(self.d.add(2003, m((1, ref(self.d.box("Far"))))))))))))
        self.assertEqual(self.pages(text).flags, ())


ALONE = """
import resource, sys
sys.path.insert(0, sys.argv[1])
import hayfind.readers.iwork as W, hayfind.readers.tables_guard
from hayfind.readers.child import Table
before = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
got = W.read(sys.argv[2])
print((resource.getrusage(resource.RUSAGE_SELF).ru_maxrss - before) * (1 if sys.platform == "darwin" else 1024))
print(" ".join(got.flags), len(got.parts), sum(len(p.lines or p.rows or ()) for p in got.parts))
print(" ".join(m for m in sys.modules if m.startswith("hayfind")))
print(" ".join(m for m in sys.modules if "site-packages" in (getattr(sys.modules[m], "__file__", "") or "")))
print(resource.getrusage(resource.RUSAGE_SELF).ru_utime)
"""


class TestInAProcessOfItsOwn(Case):
    def alone(self, name):
        got = subprocess.run([sys.executable, "-I", "-S", "-B", "-c", ALONE, str(SRC), self.path(name)], check=True, env={},
                             timeout=200, stdout=subprocess.PIPE, universal_newlines=True,
                             preexec_fn=lambda: resource.setrlimit(resource.RLIMIT_CPU, (110, 110))).stdout.split("\n")
        self.used = int(got[0]) / 1e6, float(got[4])
        return int(got[0]) / 1e6, got[1], got[2:4]

    def test_it_starts_without_the_home_or_a_package(self):
        self.pages("Beds")
        _mb, said, (ours, others) = self.alone("a.pages")
        self.assertEqual(said, " 1 1")
        self.assertEqual(set(ours.split()), {"hayfind", "hayfind.cuts"} | {"hayfind.readers" + n for n in (
            "", ".charset", ".child", ".iwork", ".kinds", ".sheets", ".tables_guard", ".unpack", ".xml_parts")})
        self.assertEqual(others, "")

    def write(self, name, parts):
        write_zip(self.path(name), [ZipPart(n, x, 0) for n, x in parts])

    def test_a_piece_that_unpacks_to_a_million_bytes(self):
        """A hundred thousand times what it is packed to, in part after part."""
        size = W.MAX_PIECE
        packed = varint(size) + b"\0\0" + b"\xfe\1\0" * ((size - 1) // 64) + b"\x02\1\0" * ((size - 1) % 64)
        piece = b"\0" + len(packed).to_bytes(3, "little") + packed
        self.d.pages(self.path("a.pages"), self.d.text("Beds"))
        parts = self.d.parts()
        self.write("a.pages", list(parts.items()) + [("Index/%d.iwa" % i, piece * 100) for i in range(10)])
        mb, said, _ = self.alone("a.pages")
        self.assertEqual(said, "cut 1 1")
        self.assertLess(mb, 300)

    def test_many_small_things(self):
        """Messages, fields, marks, rows and cells that hold nothing, as many as fit."""
        def doc(**change):
            d = Doc()
            text = d.text("Beds")
            d.pages(self.path("a.pages"), text)
            for n, data in change.items():
                d.held[{"text": text, "root": 1}[n]] = d.held[{"text": text, "root": 1}[n]][0], data
            return d.parts()
        parts = doc()
        tiny = b"".join(I.head(n, 2003, 0) for n in range(1_000, 1_800_000))
        self.write("a.pages", list(parts.items()) + [("Index/x.iwa", I.pieces(tiny))])
        mb, said, _ = self.alone("a.pages")
        self.assertEqual(said, "cut 1 1")
        self.assertLess(mb, 420)
        for text in (m((3, "Beds")) + m((11, m((1, b"")) * 5_000_000)), m((3, "Beds\n" * 1_600_000)), m((3, "\n" * 8_000_000)),
                     m((3, "Beds")) + b"\x08\0" * 30_000_000, m((3, "Beds")) + b"".join(varint(n << 3) + b"\0" for n in range(30, 1_900_000))):
            self.write("a.pages", list(doc(text=text).items()))
            mb, said, _ = self.alone("a.pages")
            self.assertLess(mb, 420, text[:20])

    def test_many_cells(self):
        """As many as a record holds, and more columns than anybody has."""
        rows = {i: ["leek"] * 1_000 for i in range(1_100)}
        self.d.numbers(self.path("a.numbers"), [Sheet("Beds", [self.d.table("Plants", rows)])])
        mb, said, _ = self.alone("a.numbers")
        self.assertTrue(said.startswith("cut 1 "), said)
        self.assertLess(mb, 420)

    def test_zips_the_unpacker_refuses(self):
        self.d.pages(self.path("a.pages"), self.d.text("Beds"))
        parts = [ZipPart(n, x, 0) for n, x in self.d.parts().items()]
        write_zip(self.path("a.pages"), parts + [ZipPart("Index/x.iwa", b"x" * 99, 0, listed={"start": 0})])
        self.assertEqual(self.alone("a.pages")[1], "unreadable 0 0")


if __name__ == "__main__":
    unittest.main()
