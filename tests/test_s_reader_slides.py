"""test_s_reader_slides.py: presentations (readers/slides.py): what a slide gives, and an end within bounds for hostile
files.

    scripts/run-tests.sh test_s_reader_slides
"""
from __future__ import annotations

import io
import os
import random
import resource
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import _decks as D
from _decks import Slide
from _harness import SRC, require_temp_home, temp_tree
_T = temp_tree("ls-slides-")
require_temp_home("test_s_reader_slides")

from _zip_parts import Part as ZipPart, write as write_zip  # noqa: E402

from hayfind.readers import child as R, kinds, slides as S, tables_guard, unpack as U  # noqa: E402
from hayfind.readers.child import Part, Record, Table  # noqa: E402

UNREADABLE = Record(flags=("unreadable",))
TALK = [Slide("Closing", ["The last word"]),
        Slide("Opening", ["Forty chairs"], notes=["Ask the hall first", "Then the caterer"],
              boxes=[("ftr", ["Footer words"]), ("sldNum", ["7"]), ("dt", ["14 March"]), ("hdr", ["Header words"])]),
        Slide("Costs", table=[["Item", "Amount"], ["", ""], ["Tables", "42"]]),
        Slide("Backup", ["Kept back"], hidden=True)]


def slide(no, label, lines, hidden=False, cut=False):
    return Part("slide", no, label, hidden, None, lines, cut)


def same(_name, tables):
    return list(tables)


def record(got, clean=same):
    """What the main process gets of a reader's Record."""
    out = io.BytesIO()
    with mock.patch.object(tables_guard, "clean", clean):
        R.write(out, got, "talk.pptx")
    return R.read_record(out.getvalue())


class Case(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.path = os.path.join(d.name, "talk.pptx")

    def got(self, *a, **kw):
        return S.read(D.pptx(self.path, *a, **kw))

    def one(self, raw, **kw):
        """The Part of a presentation with one slide of this XML."""
        got = self.got([Slide(raw=raw)], **kw)
        self.assertEqual(got.flags, ())
        self.assertEqual(len(got.parts), 1)
        return got.parts[0]

    def unreadable(self, *a, **kw):
        self.assertEqual(self.got(*a, **kw), UNREADABLE)


class TestSlides(Case):
    def test_a_talk(self):
        """In the presentation's order, not the names'; notes with their own slide; the hidden one marked."""
        want = [slide(1, "Opening", ["Opening", "Forty chairs", "Notes: Ask the hall first", "Then the caterer"]),
                slide(2, "Costs", ["Costs", Table("Costs", [(1, ["Item", "Amount"]), (3, ["Tables", "42"])])]),
                slide(3, "Backup", ["Backup", "Kept back"], True), slide(4, "Closing", ["Closing", "The last word"])]
        for strict in (False, True):
            self.assertEqual(self.got(TALK, [2, 3, 4, 1], strict=strict), Record("", want))

    def test_the_record_of_a_talk(self):
        got = record(self.got(TALK, [2, 3, 4, 1]))
        self.assertEqual(got.parts[1], slide(2, "Costs", ("Costs", "Item | Amount", "Tables | 42")))
        self.assertEqual([(p.no, p.label, p.hidden) for p in got.parts],
                         [(1, "Opening", False), (2, "Costs", False), (3, "Backup", True), (4, "Closing", False)])
        self.assertEqual((got.flags, got.left_out), ((), 0))

    def test_hidden(self):
        for said, hidden in (("0", True), ("false", True), ("1", False), ("true", False)):
            page = D.page("sld", D.box(None, ["x"]), ' show="%s"' % said)
            got = self.got([Slide()], change={"ppt/slides/slide1.xml": page})
            self.assertEqual(got.parts, [slide(1, "", ["x"], hidden)], said)

    def test_titles(self):
        for raw, label, lines in (
                (D.box("title", []) + D.box(None, ["a"]), "", ["a"]),
                (D.box("title", ["One", "two"]) + D.box("ctrTitle", ["six"]), "One two six", ["One", "two", "six"]),
                (D.box("subTitle", ["Under"]) + D.box(None, ["a"]), "", ["Under", "a"]),
                (D.box("title", ["<a:r><a:t>Up</a:t></a:r><a:br/><a:r><a:t>on</a:t></a:r>"]), "Up on", ["Up on"])):
            self.assertEqual(self.one(raw), slide(1, label, lines))

    def test_an_empty_slide_keeps_its_number(self):
        got = self.got([Slide("a"), Slide(), Slide("", [" "]), Slide("b")])
        self.assertEqual(got.parts, [slide(1, "a", ["a"]), slide(4, "b", ["b"])])
        self.assertEqual(self.got([Slide()]), Record("", []))

    def test_groups(self):
        inner = D.group(D.box(None, ["deep"]) + D.group(D.table([["in", "a group"]])) + D.box("ftr", ["Footer words"]))
        self.assertEqual(self.one(D.group(inner) + D.box(None, ["after"])),
                         slide(1, "", ["deep", Table("", [(1, ["in", "a group"])]), "after"]))

    def test_a_paragraph(self):
        for xml, line in (("<a:r><a:t>For</a:t></a:r><a:r><a:t>ty  chairs </a:t></a:r>", "Forty chairs"),
                          ('<a:r><a:t>Page</a:t></a:r><a:fld type="slidenum"><a:rPr/><a:t> 7</a:t></a:fld>', "Page"),
                          ('<a:fld type="datetime1"><a:t>14 March</a:t></a:fld><a:r><a:t>Due</a:t></a:r>', "Due"),
                          ('<a:fld type="made-up"><a:t>Kept</a:t></a:fld>', "Kept"),
                          ("<a:r><a:t>\u03ba\u03b1\u03c1\u03ad\u03ba\u03bb\u03b1 &amp; \u0141opata</a:t></a:r>",
                           "\u03ba\u03b1\u03c1\u03ad\u03ba\u03bb\u03b1 & \u0141opata")):
            self.assertEqual(self.one(D.box(None, [xml])).lines, [line])

    def test_a_cell_keeps_its_lines_for_the_check(self):
        got = self.one(D.table([[["Code", " "], "<a:r><a:t>4</a:t></a:r><a:br/><a:r><a:t>2</a:t></a:r>"], ["", "b"]]))
        self.assertEqual(got.lines, [Table("", [(1, ["Code", "4\n2"]), (2, ["", "b"])])])
        self.assertEqual(record(Record("", [got])).parts[0].lines, ("Code | 4 2", "| b"))

    def test_one_version_of_a_thing(self):
        """An equation comes with a picture of itself for older programs, and both have the words around it."""
        raw = ('<mc:AlternateContent><mc:Choice Requires="a14">%s</mc:Choice><mc:Fallback>%s</mc:Fallback>'
               '</mc:AlternateContent>' % (D.box(None, ["around it"]), D.box(None, ["around it"])))
        self.assertEqual(self.one(raw).lines, ["around it"])

    def test_what_is_left_out(self):
        smart = ('<p:graphicFrame><p:nvGraphicFramePr><p:cNvPr id="4" name="A drawing" descr="Said about it"/>'
                 '</p:nvGraphicFramePr><a:graphic><a:graphicData><dgm:relIds xmlns:dgm="u" r:dm="rId9"/>'
                 '</a:graphicData></a:graphic></p:graphicFrame>')
        picture = '<p:pic><p:nvPicPr><p:cNvPr id="5" name="photo.jpg" descr="A photo"/></p:nvPicPr></p:pic>'
        got = self.got([Slide(raw=smart + picture + D.box(None, ["x"]))], change={
            "ppt/vbaProject.bin": b"Sub Macro()", "ppt/diagrams/data1.xml": D.page("sld", D.box(None, ["no"])),
            "ppt/comments/comment1.xml": "<a>no</a>"})
        self.assertEqual(got, Record("", [slide(1, "", ["x"])]))

    def test_only_the_parts_it_needs_are_opened(self):
        opened, really = [], U.Package.open

        def spy(package, part):
            opened.append(part)
            return really(package, part)
        with mock.patch.object(U.Package, "open", spy):
            self.got([Slide("a", notes=["b"])], change={"ppt/vbaProject.bin": b"Sub Macro()",
                                                        "ppt/slides/slide2.xml": D.page("sld", D.box(None, ["no"]))})
        self.assertEqual(opened, ["_rels/.rels", "ppt/_rels/presentation.xml.rels", "ppt/presentation.xml",
                                  "ppt/slides/slide1.xml", "ppt/slides/_rels/slide1.xml.rels",
                                  "ppt/notesSlides/notesSlide1.xml"])

    def test_notes_that_start_with_a_table(self):
        got = self.got([Slide("a", notes=["x"])], change={
            "ppt/notesSlides/notesSlide1.xml": D.page("notes", D.box("title", ["no title"]) + D.table([["b"]]))})
        self.assertEqual(got.parts, [slide(1, "a", ["a", "Notes: no title", Table("a", [(1, ["b"])])])])
        got = self.got([Slide("a", notes=["x"])], change={"ppt/notesSlides/notesSlide1.xml": D.page(
            "notes", D.table([["b"]]))})
        self.assertEqual(record(got).parts[0].lines, ("a", "Notes:", "b"))


class TestTheCheckForPasswords(Case):
    """No table's text leaves without tables_guard, and none is read before that check is there."""

    def test_every_table_goes_through_it(self):
        asked = []

        def clean(_name, tables):
            asked.extend(tables)
            return [None if "Password" in t.rows[0][1] else t._replace(rows=[(1, ["seen"])]) for t in tables]
        got = self.got([Slide("Doors", ["Kept"], [["User", "Password"], ["ann", "telling41"]]),
                        Slide("Costs", raw=D.group(D.table([["Item"], ["telling42"]])), notes=["x"])],
                       change={"ppt/notesSlides/notesSlide1.xml": D.page("notes", D.table([["telling43"]]))})
        done = record(got, clean)
        self.assertEqual([t.label for t in asked], ["Doors", "Costs", "Costs"])
        self.assertEqual([p.lines for p in done.parts], [("Doors", "Kept"), ("Costs", "seen", "Notes:", "seen")])
        self.assertEqual(done.left_out, 1)
        self.assertNotIn("telling", repr(done))

    def test_a_heading_anywhere_on_the_slide(self):
        """In a text, in the notes, or in a table before it. A table that has headings of its own needs none."""
        for i, s in enumerate(D.lists_of_passwords(D.table)):
            got = record(self.got([s]), tables_guard.clean)
            self.assertNotIn("telling", repr(got), i)
            self.assertGreater(got.left_out, 0)
        beds = [["Plant", "Beds"], ["leek", "4"], ["chard", "7"]]
        got = record(self.got([Slide("Home", raw=D.table([["Site", "Password"], ["shop", "tellingword"]]) + D.table(beds)),
                               Slide("Two", table=[["bank", "moonlit"], ["pond", "heron"]])]), tables_guard.clean)
        self.assertEqual([p.lines[-3:] for p in got.parts], [("Plant | Beds", "leek | 4", "chard | 7"), ("Two", "bank | moonlit", "pond | heron")])
        self.assertEqual(got.left_out, 0)

    def test_the_stand_in_stops_a_presentation_with_a_table(self):
        out, ready = io.BytesIO(), tables_guard.READY
        with mock.patch.object(tables_guard, "clean", side_effect=NotImplementedError):
            with self.assertRaises(NotImplementedError):
                R.write(out, self.got(TALK), "talk.pptx")
        self.assertEqual(out.getvalue(), b"")
        for on in (False, True):
            with mock.patch.object(tables_guard, "READY", on):
                for e in (".pptx", ".pptm", ".ppsx"):
                    self.assertEqual(kinds.kind_of("talk" + e) is not None, on)
        self.assertEqual(tables_guard.READY, ready)

    def test_a_tables_text_is_never_a_line(self):
        """Where a table is put together as none ever is, its words can't be checked: the file is refused."""
        cell = "<a:tc><a:txBody>%s</a:txBody></a:tc>"
        words = D.para("telling")
        for inner in (words, "<a:tbl/>", "<a:tr>%s</a:tr>" % (cell % "<a:tbl/>"), "<a:tr>%s</a:tr>" % words,
                      cell % words, "<a:tr><a:tr/></a:tr>", "<a:tr>%s</a:tr>" % (cell % (cell % words)),
                      "<a:tr>%s</a:tr>" % (cell % "<a:tbl><a:tr>%s</a:tr></a:tbl>" % (cell % words))):
            self.unreadable([Slide("a", raw="<a:tbl>%s</a:tbl>" % inner)])
        for raw in ("<a:tr/>", cell % words, D.box(None, ["a"]).replace("<a:bodyPr/>", D.box(None, ["b"]))):
            self.unreadable([Slide("a", raw=raw)])


class TestLimits(Case):
    def budget(self, text, values=1000):
        return mock.patch.object(S, "Budget", lambda: R.Budget(text, values))

    def test_the_text_ends_with_the_budget(self):
        deck = [Slide("abcd", ["efgh"], notes=["ijkl"]), Slide("mnop"), Slide(), Slide("qrst")]
        whole = [slide(1, "abcd", ["abcd", "efgh", "Notes: ijkl"]), slide(2, "mnop", ["mnop"]),
                 slide(4, "qrst", ["qrst"])]
        for text, want in ((1000, whole), (28, whole),   # a title counts twice, as a line and then as the label
                           (27, whole[:2] + [slide(4, "qrs", ["qrs"], cut=True)]),
                           (24, whole[:2] + [slide(4, "", [], cut=True)]),
                           (12, [whole[0], slide(2, "", [], cut=True)]),
                           (9, [slide(1, "abcd", ["abcd", "efgh", "Notes: i"], cut=True)]),
                           (6, [slide(1, "abcd", ["abcd", "ef"], cut=True)])):
            with self.budget(text):
                self.assertEqual(self.got(deck).parts, want, text)

    def test_the_slides_behind_the_end_arent_read(self):
        change = {"ppt/slides/slide2.xml": "<broken"}
        with self.budget(3):
            self.assertEqual(self.got([Slide(None, ["abcd"]), Slide("b")], change=change).parts,
                             [slide(1, "", ["abc"], cut=True)])

    def test_a_slide_isnt_read_on_behind_the_end(self):
        asked = []

        class Counted(R.Budget):
            def line(self, s):
                asked.append(s)
                return R.Budget.line(self, s)
        with mock.patch.object(S, "Budget", lambda: Counted(3)):
            self.assertEqual(self.got([Slide(None, ["ab"] * 1000, notes=["n"])]).parts,
                             [slide(1, "", ["ab", "a"], cut=True)])
        self.assertEqual(asked, ["ab", "ab"])

    def test_a_table_ends_with_the_budget(self):
        rows = [["User", "Password"], ["ann", "telling"], ["bob", "word"]]
        with self.budget(18):
            self.assertEqual(self.got([Slide(table=rows)]).parts, [
                slide(1, "", [Table("", [(1, ["User", "Password"]), (2, ["ann", "tel"])])], cut=True)])
        with self.budget(1000, 3):
            self.assertEqual(self.got([Slide(table=rows)]).parts, [
                slide(1, "", [Table("", [(1, ["User", "Password"])])], cut=True)])

    def test_a_wide_row(self):
        for cells, cut in ((["a"] * R.MAX_CELLS, False), (["a"] * (R.MAX_CELLS + 1), True),
                           ([""] * R.MAX_CELLS * 2, False), (["a"] + [""] * R.MAX_CELLS * 2, False),
                           (["a"] + [""] * R.MAX_CELLS * 2 + ["b"], True)):
            got = self.got([Slide("t", table=[cells])]).parts[0]
            self.assertEqual(got.cut, cut)
            self.assertTrue(all(len(t.rows[0][1]) <= R.MAX_CELLS for t in got.lines[1:]))

    def test_a_long_paragraph(self):
        with mock.patch.object(S, "MAX_TEXT", 10):
            for raw in (D.box(None, ["xx xx xx xx xx"]), D.box(None, ["<a:r><a:t>xx </a:t></a:r>" * 4])):
                got = self.got([Slide(raw=raw)]).parts[0]
                self.assertEqual((got.lines, got.cut), (["xx xx xx"], True))
            for raw in ("<a:r><a:t>xx abcd</a:t></a:r><a:r><a:t>efgh</a:t></a:r>",
                        "<a:r><a:t>xx ab</a:t></a:r><a:r><a:t>cdefgh</a:t></a:r>",
                        "<a:r><a:t>xx abcdefg</a:t></a:r><a:r><a:t>hi</a:t></a:r>" + "<a:r><a:t>kl</a:t></a:r>"):
                got = self.got([Slide(raw=D.box(None, [raw]))]).parts[0]      # a word in pieces: whole or not there
                self.assertEqual((got.lines, got.cut), (["xx"], True))
            got = self.got([Slide(table=[["xxxxxx", "yy yyyyyy"], ["zzzzzz"]])]).parts[0]
            self.assertEqual((got.lines, got.cut),
                             ([Table("", [(1, ["xxxxxx", "yy"]), (2, ["zzzzzz"])])], True))

    def test_too_many_slides(self):
        with mock.patch.object(S, "MAX_PARTS", 2), mock.patch.object(R, "MAX_PARTS", 2):
            for n, flags in ((2, ()), (3, ("cut",)), (5, ("cut",))):
                got = self.got([Slide("s%d" % i) for i in range(n)])
                self.assertEqual(len(got.parts), min(n, 3))
                self.assertEqual((len(record(got).parts), record(got).flags), (2, flags))
            self.assertEqual(record(self.got([Slide("a"), Slide("b"), Slide()])).flags, ())


class TestTheList(Case):
    def test_a_slide_named_again_counts_and_gives_nothing(self):
        self.assertEqual(self.got([Slide("a"), Slide("b"), Slide("c")], [2, 2, 1, 2, 9, 3]).parts,
                         [slide(1, "b", ["b"]), slide(3, "a", ["a"]), slide(6, "c", ["c"])])

    def test_twenty_thousand_entries_for_two_slides(self):
        opened, really = [], U.Package.open

        def spy(package, part):
            opened.append(part)
            return really(package, part)
        order = [1, 2] * (S.MAX_LISTED // 2)
        with mock.patch.object(U.Package, "open", spy):
            got = self.got([Slide("a"), Slide("b")], order)
        self.assertEqual(got, Record("", [slide(1, "a", ["a"]), slide(2, "b", ["b"])]))
        self.assertEqual(len(opened), 5)
        self.assertEqual(self.got([Slide("a"), Slide("b")], order + [1]).flags, ("cut",))

    def test_what_isnt_in_the_file(self):
        names = [("rId1", "slide", "../../../../etc/hosts"), ("rId2", "slide", "slides/slide2.xml"),
                 ("rId3", "slide", "slides/missing.xml"), ("rId4", "slideMaster", "slides/slide1.xml")]
        got = self.got([Slide("a"), Slide("b")], [1, 2, 3, 4], change={
            "ppt/_rels/presentation.xml.rels": D.relations(names)})
        self.assertEqual(got, Record("", [slide(2, "b", ["b"])]))

    def test_notes_that_two_slides_name(self):
        same_notes = D.relations([("rId1", "notesSlide", "../notesSlides/notesSlide1.xml")])
        got = self.got([Slide("a"), Slide("b", notes=["n"])], change={"ppt/slides/_rels/slide1.xml.rels": same_notes})
        self.assertEqual([p.lines for p in got.parts], [["a", "Notes: n"], ["b"]])


class TestWhatIsntAPresentation(Case):
    def test_other_files(self):
        for data in (b"", b"PK\3\4", b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\0" * 2000, b"plain words"):
            with open(self.path, "wb") as f:
                f.write(data)
            self.assertEqual(S.read(self.path), UNREADABLE)
        write_zip(self.path, [ZipPart("a.txt", b"words")])
        self.assertEqual(S.read(self.path), UNREADABLE)
        self.assertRaises(OSError, S.read, self.path + ".gone")

    def test_a_part_that_is_something_else(self):
        for name in ("ppt/presentation.xml", "ppt/slides/slide1.xml", "ppt/notesSlides/notesSlide2.xml"):
            for data in ("<a/>", "", "<p:sld/>", "<!DOCTYPE a><a/>", D.page("other", D.box(None, ["x"]))):
                self.unreadable([Slide("a", notes=["b"]), Slide("c")], change={name: data})

    def test_no_text_of_a_file_with_one_bad_part(self):
        whole = D.page("sld", D.box(None, ["x"]))
        for data in (whole + "<", whole.replace("<p:sld", "<!DOCTYPE a><p:sld")):
            self.unreadable([Slide("a"), Slide("b")], change={"ppt/slides/slide2.xml": data})

    def test_locked(self):
        write_zip(self.path, [ZipPart("ppt/presentation.xml", b"x", own={"flags": 1}, listed={"flags": 1})])
        self.assertEqual(S.read(self.path), Record(flags=("locked",)))

    def test_an_error_from_the_disk_is_raised(self):
        D.pptx(self.path, TALK)
        with mock.patch.object(U.Stream, "read", side_effect=OSError("gone")):
            self.assertRaises(OSError, S.read, self.path)

    def test_a_damaged_one_is_unreadable_and_nothing_else(self):
        """3,000 times a talk that is cut short, has other bytes in it or zeros: no text that wasn't there, no error."""
        D.pptx(self.path, TALK, [2, 3, 4, 1])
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
print(" ".join(got.flags), len(got.parts), sum(len(p.lines) for p in got.parts))
print(" ".join(m for m in sys.modules if m.startswith("hayfind")))
print(" ".join(m for m in sys.modules if "site-packages" in (getattr(sys.modules[m], "__file__", "") or "")))
"""


class TestInAProcessOfItsOwn(Case):
    def alone(self):
        got = subprocess.run([sys.executable, "-I", "-S", "-B", "-c", ALONE, str(SRC), self.path], check=True, env={},
                             timeout=100, stdout=subprocess.PIPE, universal_newlines=True,
                             preexec_fn=lambda: resource.setrlimit(resource.RLIMIT_CPU, (90, 90))).stdout.split("\n")
        return int(got[0]) / 1e6, got[1], got[2:4]

    def test_it_starts_without_the_home_or_a_package(self):
        D.pptx(self.path, TALK)
        _mb, said, (ours, others) = self.alone()
        self.assertEqual(said, " 4 10")
        self.assertEqual(set(ours.split()), {"hayfind", "hayfind.cuts"} | {"hayfind.readers" + m for m in (
            "", ".child", ".slides", ".unpack", ".xml_parts")})
        self.assertEqual(others, "")

    def test_what_the_unpacker_refuses(self):
        """Each packs sixty million spaces, or shares its bytes with another part."""
        files = D.pptx_parts([Slide("telling")])
        big = files.pop("ppt/slides/slide1.xml").replace("</p:sld>", " " * 60_000_000 + "</p:sld>").encode()
        rest = [ZipPart(n, x.encode()) for n, x in files.items()]
        for method in (12, 14, 8):
            write_zip(self.path, rest + [ZipPart("ppt/slides/slide1.xml", big, method)])
            mb, said, _ = self.alone()
            self.assertEqual(said, "unreadable 0 0", method)
            self.assertLess(mb, 100)
        write_zip(self.path, rest + [ZipPart("ppt/slides/slide1.xml", b"<a/>", listed={"start": 0})])
        self.assertEqual(self.alone()[1], "unreadable 0 0")

    def test_many_things_that_hold_nothing(self):
        """What is empty costs no text, so only the reader itself can keep it from filling the memory."""
        for unit in ("<a:tbl/>", "<a:p/>", "<a:tbl><a:tr/></a:tbl>", "<p:sp/>"):
            D.pptx(self.path, [Slide("a", raw=(unit + "<!--%d-->" % 7) * 600_000)])
            mb, said, _ = self.alone()
            self.assertEqual(said, " 1 1", unit)
            self.assertLess(mb, 30, unit)
        D.pptx(self.path, [Slide("a", raw="<a:tbl><a:tr>%s</a:tr></a:tbl>" % ("<a:tc/>" * 1_000_000))])
        mb, said, _ = self.alone()
        self.assertEqual(said, " 1 1")
        self.assertLess(mb, 30)


if __name__ == "__main__":
    unittest.main()
