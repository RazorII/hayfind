"""test_s_reader_old_slides.py: .ppt and .pps files (readers/legacy.py): presentations of PowerPoint 97 to 2003.

    scripts/run-tests.sh test_s_reader_old_slides

What a presentation gives is held against what slides.py gives of a .pptx with the same slides. Hostile and broken files
are read in a process of their own (_old_office.alone).
"""
from __future__ import annotations

import io
import os
import random
import struct
import tempfile
import unittest
from unittest import mock

import _decks as D
import _old_office as O
from _harness import SRC, require_temp_home, temp_tree
_T = temp_tree("ls-old-slides-")
require_temp_home("test_s_reader_old_slides")

from _decks import Slide  # noqa: E402
from _old_office import atom, box, group, said, shape, table  # noqa: E402

from hayfind.readers import child as R, kinds as K, legacy as L, runner, slides as S, sniff, tables_guard  # noqa: E402
from hayfind.readers.child import Part, Record, Table  # noqa: E402

UNREADABLE, LOCKED = Record(flags=("unreadable",)), Record(flags=("locked",))
GREEK, SHARP_S, FACE = "".join(map(chr, range(0x3B1, 0x3B6))), chr(0xDF), chr(0x1F600)
TALK = [Slide("Closing", ["The last word"]),
        Slide("Opening", ["Forty chairs", "Stra" + SHARP_S + "e " + GREEK], notes=["Ask the hall first", "Then the caterer"],
              boxes=[("ftr", ["Footer words"]), ("sldNum", ["7"]), ("dt", ["14 March"]), ("hdr", ["Header words"]),
                     ("subTitle", ["Under it"])]),
        Slide("Costs", table=[["Item", "Amount"], ["", ""], ["Tables", ["42", "or 43"]]]),
        Slide("Backup", ["Kept back"], hidden=True)]
FIELD = {"number": 0x0FD8, "date and time": 0x0FF7, "a fixed date": 0x0FF8, "a date in a form of its own": 0x1015}


def slide(no, label, lines, hidden=False, cut=False):
    return Part("slide", no, label, hidden, None, lines, cut)


def field(at, kind=0x0FD8):
    """The record that says which letter of the text before it stands for a field."""
    return atom(kind, struct.pack("<L", at))


class Case(unittest.TestCase):
    maxDiff = 3000

    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.dir, self.n = d.name, 0

    def path(self, ending=".ppt"):
        self.n += 1
        return os.path.join(self.dir, "%d%s" % (self.n, ending))

    def file(self, data, ending=".ppt"):
        return O.save(self.path(ending), data)

    def got(self, slides, **more):
        return L.read(O.ppt(self.path(), slides, **more))

    def one(self, *shapes, **more):
        """The Part of a presentation with one slide of these shapes."""
        got = self.got([Slide(raw=b"".join(shapes))], **more)
        self.assertEqual((got.flags, len(got.parts)), ((), 1))
        return got.parts[0]

    def unreadable(self, *a, **kw):
        self.assertEqual(self.got(*a, **kw), UNREADABLE)


class TestAsTheNewOnes(Case):
    """The same slides in a .ppt and in a .pptx: the same texts, numbers, titles and marks."""

    def test_a_talk(self):
        """Where each slide holds its texts, and where the document's list holds them; with an older save in the file."""
        order = [2, 3, 4, 1]
        want = S.read(D.pptx(self.path(".pptx"), TALK, order))
        self.assertEqual([(p.no, p.label, p.hidden) for p in want.parts],
                         [(1, "Opening", False), (2, "Costs", False), (3, "Backup", True), (4, "Closing", False)])
        for outline in (False, True):
            for before in ((), [Slide("Old words", ["gone"]), Slide("Older", ["gone too"], notes=["gone"])]):
                self.assertEqual(self.got(TALK, order=order, outline=outline, before=before), want)

    def test_the_endings(self):
        want = self.got(TALK)
        for name in ("talk.ppt", "talk.pps", "TALK.PPS"):
            self.assertEqual(L.read(O.ppt(self.path(".pps"), TALK), name), want)

    def test_a_slide_the_order_names_twice_or_that_isnt_there(self):
        deck = [Slide("One"), Slide("Two")]
        for order in ([2, 2, 1], [9, 2, 1], [1, 9, 9, 2]):
            self.assertEqual(self.got(deck, order=order), S.read(D.pptx(self.path(".pptx"), deck, order)))

    def test_a_slide_without_words_keeps_its_number(self):
        deck = [Slide(), Slide("Two"), Slide(boxes=[("sldNum", ["3"])]), Slide(None, ["Four"])]
        got = self.got(deck)
        self.assertEqual([(p.no, p.label, p.lines) for p in got.parts], [(2, "Two", ["Two"]), (4, "", ["Four"])])
        self.assertEqual(got, S.read(D.pptx(self.path(".pptx"), deck)))

    def test_the_title_of_the_file(self):
        self.assertEqual(self.got(TALK, title="Garden").title, S.read(D.pptx(self.path(".pptx"), TALK)).title)

    def test_a_newer_presentation_under_this_ending(self):
        path = D.pptx(self.path(".ppt"), TALK)
        self.assertEqual(L.read(path), S.read(path))
        self.assertEqual(L.read(path).parts[0].label, "Closing")
        self.assertIsNone(sniff.takes(K.KINDS[".ppt"], path))
        odp = D.odp(self.path(".pps"), [Slide("Plan", ["Forty chairs"])])
        self.assertEqual(L.read(odp).parts, S.read(odp).parts)


class TestTexts(Case):
    def test_paragraphs_and_line_breaks(self):
        self.assertEqual(self.one(shape(said(["one", "two\x0bmore", "", "  three  "]))).lines, ["one", "two more", "three"])

    def test_both_forms_of_a_text(self):
        for narrow in (True, False):
            text = atom(0x0F9F, struct.pack("<L", 4)) + O.text_atom("Stra" + SHARP_S + "e", narrow)
            self.assertEqual(self.one(shape(text)).lines, ["Stra" + SHARP_S + "e"])
        self.assertEqual(self.one(shape(said([GREEK + FACE]))).lines, [GREEK + FACE])

    def test_half_a_letter(self):
        """An odd number of bytes, and one half of a letter of two: the rest is there."""
        self.assertEqual(self.one(shape(atom(0x0FA0, "abc".encode("utf-16-le") + b"\x41"))).lines, ["abc"])
        got = self.one(shape(atom(0x0FA0, "ab\ud83d".encode("utf-16-le", "surrogatepass")))).lines[0]
        self.assertTrue(got.startswith("ab"))
        got.encode("utf-8")

    def test_a_fields_letter_is_left_out(self):
        """Its place counts halves, so that a letter of two before it counts twice."""
        for what, kind in FIELD.items():
            with self.subTest(what):
                self.assertEqual(self.one(shape(said(["Page * of"], more=field(5, kind)))).lines, ["Page of"])
                self.assertEqual(self.one(shape(said([FACE + "a * b *"], more=field(4, kind)))).lines, [FACE + "a b *"])
        self.assertEqual(self.one(shape(said(["a*b*c"], more=field(1) + field(3) + field(99)))).lines, ["abc"])

    def test_two_texts_in_one_box(self):
        self.assertEqual(self.one(shape(said(["one"]) + said(["two"]))).lines, ["one", "two"])
        self.assertEqual(self.one(shape(O.text_atom("bare") + O.text_atom("again"))).lines, ["bare", "again"])

    def test_the_titles(self):
        """By the kind of placeholder, and by the kind of text when the shape says nothing."""
        for place in ("title", "ctrTitle", "vertTitle"):
            self.assertEqual(self.one(shape(said(["Plan"], 4), place)).label, "Plan", place)
        for kind in (0, 6):
            self.assertEqual(self.one(shape(said(["Plan"], kind))).label, "Plan", kind)
        for kind in (1, 2, 4, 5, 7, 8):
            self.assertEqual(self.one(shape(said(["Plan"], kind), "body")).label, "", kind)
        self.assertEqual(self.one(shape(said(["Two"], 0)), shape(said(["halves"], 0))).label, "Two halves")

    def test_what_a_slide_takes_from_its_master_is_left_out(self):
        for place in ("dt", "sldNum", "ftr", "hdr", "sldImg", 5):
            self.assertEqual(self.one(shape(said(["Kept"])), shape(said(["Left out"]), place)).lines, ["Kept"], place)

    def test_a_newer_programs_mark_for_a_footer(self):
        """PowerPoint 2007 says it in a record of its own, before or after the older one."""
        new, old = atom(0x0420, b"\x09\0"), atom(0x0BC3, struct.pack("<lBBH", 0, 14, 0, 0))
        for data in (new, new + old, old + new):
            self.assertEqual(self.one(shape(said(["Kept"])), shape(said(["Left out"]), data=data)).lines, ["Kept"])
        self.assertEqual(self.one(shape(said(["Kept"]), data=atom(0x0420, b"\x01\0"))).lines, ["Kept"])

    def test_the_masters_words_are_not_the_slides(self):
        """The writer puts a master with words into every file."""
        with open(O.ppt(self.path(), TALK), "rb") as f:
            self.assertIn(b"Click to edit the master", f.read())
        self.assertNotIn("master", repr(self.got(TALK)))

    def test_groups_in_groups(self):
        inner = shape(said(["deep"]))
        for _ in range(3):
            inner = group(inner, shape(said(["beside"])))
        self.assertEqual(self.one(inner).lines, ["deep", "beside", "beside", "beside"])

    def test_a_shape_that_was_deleted(self):
        self.assertEqual(self.one(shape(said(["Kept"])), shape(said(["Deleted"]), flags=0x0A08)).lines, ["Kept"])

    def test_word_art(self):
        """Its words are a property of the shape; a text box in the same shape is what shows."""
        self.assertEqual(self.one(shape(b"", art="Grand\r\nopening " + GREEK)).lines, ["Grand", "opening " + GREEK])
        self.assertEqual(self.one(shape(said(["Box"]), art="Art")).lines, ["Box"])
        self.assertEqual(self.one(shape(said(["Kept"])), shape(b"", art="Deleted", flags=0x0A08)).lines, ["Kept"])

    def test_notes(self):
        got = self.got([Slide("Plan", notes=["First", "Second"]), Slide("Next")])
        self.assertEqual(got.parts, [slide(1, "Plan", ["Plan", "Notes: First", "Second"]), slide(2, "Next", ["Next"])])

    def test_a_text_in_the_list_that_no_shape_asks_for(self):
        """It is the slide's all the same, and none is said twice."""
        def turn(items):
            return [(n, raw.replace(atom(0x0F9E, struct.pack("<L", 1)), atom(0x0F9E, struct.pack("<L", 7)))) for n, raw in items]
        got = self.got([Slide("Plan", ["Forty chairs"])], outline=True, turn=turn)
        self.assertEqual(got.parts, [slide(1, "Plan", ["Plan", "Forty chairs"])])
        got = self.got([Slide("Plan", ["Forty chairs"])], outline=True)
        self.assertEqual(got.parts, [slide(1, "Plan", ["Plan", "Forty chairs"])])

    def test_a_footer_asked_for_from_the_list(self):
        """Left out, and not taken for a text nobody asked for."""
        def turn(items):
            return [(n, raw.replace(struct.pack("<lBBH", 0, 14, 0, 0), struct.pack("<lBBH", 0, 9, 0, 0))) for n, raw in items]
        got = self.got([Slide("Plan", ["Footer"])], outline=True, turn=turn)
        self.assertEqual(got.parts, [slide(1, "Plan", ["Plan"])])


class TestTables(Case):
    def rows(self, rows, **kw):
        lines = self.one(table(rows, **kw)).lines
        self.assertEqual(len(lines), 1)
        return [(no, list(cells)) for no, cells in lines[0].rows]

    def test_rows_and_columns_come_from_the_places(self):
        grid = [["Item", "Amount"], ["Tables", "42"], ["Chairs", "7"]]
        want = [(1, grid[0]), (2, grid[1]), (3, grid[2])]
        self.assertEqual(self.rows(grid), want)
        self.assertEqual(self.rows(grid, order=lambda cells: cells[::-1]), want)

    def test_a_cell_over_two_columns(self):
        """The one beside it stays in its own column."""
        self.assertEqual(self.rows([["a", "b", "c"], ["over two", None, "z"], [None, "y"]]),
                         [(1, ["a", "b", "c"]), (2, ["over two", "", "z"]), (3, ["", "y"])])

    def test_a_line_break_in_a_cell(self):
        self.assertEqual(self.rows([["one\x0btwo", ["three", "four"]]]), [(1, ["one\ntwo", "three\nfour"])])

    def test_a_table_carries_the_slides_title(self):
        got = self.got([Slide("Costs", table=[["Item"], ["Tables"]])]).parts[0]
        self.assertEqual((got.lines[0], got.lines[1].label), ("Costs", "Costs"))

    def test_every_table_goes_through_the_check_for_passwords(self):
        asked = []

        def clean(_name, tables):
            asked.extend(tables)
            return [None if "Password" in t.rows[0][1] else t for t in tables]
        got = self.got([Slide("Doors", ["Kept"], [["User", "Password"], ["ann", "telling41"]]), Slide("Costs", table=[["Item"], ["x"]])])
        self.assertNotIn("telling", repr([line for p in got.parts for line in p.lines if isinstance(line, str)]))
        out = io.BytesIO()
        with mock.patch.object(tables_guard, "clean", clean):
            R.write(out, got, "talk.ppt")
        done = R.read_record(out.getvalue())
        self.assertEqual(([t.label for t in asked], done.left_out), (["Doors", "Costs"], 1))
        self.assertNotIn("telling", repr(done))
        self.assertIn("Kept", repr(done))

    def test_a_heading_anywhere_on_the_slide(self):
        for i, s in enumerate(D.lists_of_passwords(table)):
            out = io.BytesIO()
            R.write(out, self.got([s._replace(raw=s.raw or b"")]), "talk.ppt")
            self.assertNotIn("telling", repr(R.read_record(out.getvalue())), i)

    def test_a_table_put_together_as_none_is(self):
        """Its words couldn't be checked as a table: the file is refused."""
        cell = shape(said(["telling"]), at=(0, 0))
        for inner in (shape(said(["telling"])), group(cell), table([["telling"]])):
            self.unreadable([Slide(raw=group(cell, inner, table=True))])


class TestLimits(Case):
    def budget(self, text, values=1000):
        return mock.patch.object(L, "Budget", lambda: R.Budget(text, values))

    def test_it_ends_where_the_new_kinds_does(self):
        deck = [Slide("abcd", ["efgh"], notes=["ijkl"]), Slide("mnop"), Slide(table=[["User", "Password"], ["ann", "telling"]]), Slide("qrst")]
        new, old = D.pptx(self.path(".pptx"), deck), O.ppt(self.path(), deck)
        for text, values in [(n, 1000) for n in range(1, 60)] + [(1000, n) for n in range(1, 14)]:
            with self.budget(text, values), mock.patch.object(S, "Budget", lambda: R.Budget(text, values)):
                self.assertEqual(L.read(old), S.read(new), (text, values))

    def test_a_full_slide_is_read_no_further(self):
        seen = []
        real = L._Shape
        with self.budget(10), mock.patch.object(L, "_Shape", lambda *a: seen.append(1) or real(*a)):
            self.assertTrue(self.got([Slide(raw=b"".join([shape(said(["twelve words"]))] * 50))]).parts[0].cut)
        self.assertLess(len(seen), 5)

    def test_a_wide_row(self):
        for n, cut in ((R.MAX_CELLS, False), (R.MAX_CELLS + 1, True)):
            got = self.one(table([["a"] * n]))
            self.assertEqual((got.cut, len(got.lines[0].rows[0][1])), (cut, R.MAX_CELLS))

    def test_a_long_paragraph(self):
        with mock.patch.object(S, "MAX_TEXT", 10):
            got = self.one(shape(said(["aa aa aa aa", "b" * 10])))
        self.assertEqual((got.lines, got.cut), (["aa aa aa", "b" * 10], True))

    def test_the_list_of_slides(self):
        with mock.patch.object(S, "MAX_LISTED", 2):
            for n, flags in ((2, ()), (3, ("cut",))):
                got = self.got([Slide("s%d" % i) for i in range(n)])
                self.assertEqual((got.flags, len(got.parts)), (flags, 2))

    def test_more_slides_than_are_kept(self):
        with mock.patch.object(S, "MAX_PARTS", 3), mock.patch.object(R, "MAX_PARTS", 3), \
                mock.patch.object(tables_guard, "clean", lambda name, tables: tables):
            for n, flags in ((3, ()), (4, ("cut",))):
                out = io.BytesIO()
                R.write(out, self.got([Slide("s%d" % i) for i in range(n)]), "talk.ppt")
                done = R.read_record(out.getvalue())
                self.assertEqual((done.flags, len(done.parts)), (flags, 3))

    def test_groups_as_deep_as_it_goes(self):
        with mock.patch.object(L, "MAX_DEPTH", 6):
            for deep, fine in ((4, True), (12, False)):
                inner = shape(said(["deep"]))
                for _ in range(deep):
                    inner = group(inner)
                self.assertEqual(self.got([Slide(raw=inner)]).flags, () if fine else ("unreadable",))

    def test_the_time_ends_it(self):
        with mock.patch.object(L, "SECONDS", 0), mock.patch.object(L._Deck, "read", lambda *a: all(iter(lambda: True, 0))):
            self.assertEqual(self.got(TALK), UNREADABLE)


class TestLocked(Case):
    def test_a_password(self):
        """Said by the token of the last save, by the save itself, by a stream; a newer program packs all of it."""
        data, last = O.stream([(TALK, None, False)])
        self.assertEqual(self.got(TALK, change={"Current User": O.user(last, 0xF3D1C4DF)}), LOCKED)
        self.assertEqual(self.got(TALK, change={"EncryptedSummary": bytes(99)}), LOCKED)
        for edit, flags in ((struct.pack("<L", 7), ("locked",)), (bytes(4), ())):
            data, last = O.stream([(TALK, None, False)], edit=edit)
            got = self.got(TALK, change={"Current User": O.user(last), "PowerPoint Document": data})
            self.assertEqual(got.flags, flags)
        packed = self.file(O.container({"EncryptedPackage": bytes(5000), "EncryptionInfo": bytes(100)}))
        for ending in (".ppt", ".pps"):
            self.assertEqual(sniff.takes(K.KINDS[ending], packed), "locked")


class TestSaves(Case):
    def test_only_the_last_save_counts(self):
        """Slides that were deleted or written anew are still in the file, and aren't read."""
        old = [Slide("Dismissed", ["Old words"], notes=["Old notes"]), Slide("Taken out", ["Old words"])]
        path = O.ppt(self.path(), [Slide("Now", ["New words"])], before=old)
        with open(path, "rb") as f:
            self.assertIn(b"Taken out", f.read())
        self.assertEqual(L.read(path).parts, [slide(1, "Now", ["Now", "New words"])])

    def test_a_save_of_one_slide(self):
        """It names only what it wrote; the rest is where an older save says."""
        data, last = O.stream([([Slide("One"), Slide("Two")], None, False)])
        new, places = O.slide_record(Slide("Two, again"), 2)[0], len(data)
        data += new
        table_at = len(data)
        data += atom(0x1772, struct.pack("<LL", 102 | 1 << 20, places))
        edit = len(data)
        data += atom(0x0FF5, struct.pack("<LHBBLLLLHH", 256, 0, 0, 3, last, table_at, 1, 400, 1, 0))
        got = self.got([], change={"Current User": O.user(edit), "PowerPoint Document": data})
        self.assertEqual([p.label for p in got.parts], ["One", "Two, again"])

    def test_saves_in_a_circle(self):
        data, last = O.stream([(TALK, None, False)])
        data = data[:last + 16] + struct.pack("<L", last) + data[last + 20:]
        got = self.got(TALK, change={"Current User": O.user(last), "PowerPoint Document": data})
        self.assertEqual(got, self.got(TALK))

    def test_without_the_stream_that_names_the_last_save(self):
        old = [Slide("Dismissed", ["Old words"])]
        for user in (None, b"", b"\0" * 30):
            self.assertEqual(self.got(TALK, before=old, change={"Current User": user}), self.got(TALK))

    def test_a_file_for_two_versions_at_once(self):
        """The newer one's streams are in a folder of their own."""
        streams = O.ppt_streams(TALK)
        both = {"PP97_DUALSTORAGE/" + k: v for k, v in streams.items()}
        both.update({"PowerPoint Document": b"\0" * 5000, "Current User": b"\0" * 99})
        self.assertEqual(L.read(self.file(O.container(both))), self.got(TALK))


class TestDamage(Case):
    def changed(self, call, **more):
        data, last = O.stream([(TALK, None, False)])
        data = bytearray(data)
        call(data, last)
        return self.got(TALK, change={"PowerPoint Document": bytes(data), "Current User": O.user(last)}, **more)

    def test_a_length_that_lies(self):
        """One record's, wherever it stands: nothing of the file is kept."""
        data, _last = O.stream([(TALK, None, False)])
        begins = lambda kind, held=0xF, after=0: data.index(struct.pack("<HH", held, kind), after)
        spots = {"a slide": begins(0x03EE), "a text": begins(0x0FA8, 0, begins(0x03EE)), "the document": begins(0x03E8), "the notes": begins(0x03F0)}
        for what, at in spots.items():
            for n in (0x7FFFFFFF, 0xFFFFFFFF):
                self.assertEqual(self.changed(lambda d, _last: struct.pack_into("<L", d, at + 4, n)), UNREADABLE, (what, n))

    def test_places_that_lie(self):
        """Of the last save, of its table, and of the document."""
        data, last = O.stream([(TALK, None, False)])
        for at in (1, len(data) - 3, len(data), 0xFFFFFFFF):
            self.assertEqual(self.got(TALK, change={"Current User": O.user(at)}), UNREADABLE, at)
            self.assertEqual(self.changed(lambda d, last: struct.pack_into("<L", d, last + 20, at)), UNREADABLE, at)
        self.assertEqual(self.changed(lambda d, last: struct.pack_into("<L", d, last + 24, 999)), UNREADABLE)

    def test_a_slide_that_is_somewhere_else(self):
        """Behind the end, or at another record: left out, as one the list names and nobody has; two at one place are one."""
        data, last = O.stream([(TALK, None, False)])
        places, = struct.unpack_from("<L", data, last + 20)
        spot = data.index(struct.pack("<L", 102 | 1 << 20), places) + 4
        for at in (len(data) + 9, 0xFFFFFFF0, last):
            got = self.changed(lambda d, _last: struct.pack_into("<L", d, spot, at))
            self.assertEqual([p.no for p in got.parts], [1, 3, 4], at)
        first, = struct.unpack_from("<L", data, spot - 8)
        self.assertEqual([p.no for p in self.changed(lambda d, _last: struct.pack_into("<L", d, spot, first)).parts], [1, 3, 4])

    def test_a_table_of_places_that_is_too_short(self):
        self.assertEqual(self.changed(lambda d, last: struct.pack_into(
            "<L", d, struct.unpack_from("<L", d, last + 20)[0] + 8, 1 | 0xFFF << 20)), UNREADABLE)

    def test_properties_that_lie(self):
        art = shape(b"", art="words")
        for n in (5, 0xFFF):                             # as many as end in the next slide, or nowhere
            lies = art.replace(struct.pack("<HHL", 2 << 4 | 3, 0xF00B, 24), struct.pack("<HHL", n << 4 | 3, 0xF00B, 24))
            self.assertNotEqual(lies, art)
            self.unreadable([Slide(raw=lies)] + TALK)

    def test_every_error_a_library_can_raise(self):
        from hayfind._vendor.olefile import olefile
        path = O.ppt(self.path(), TALK)
        for error in (olefile.OleFileError("x"), struct.error("x"), AssertionError(), IndexError("x"), KeyError(3), TypeError("x"),
                      ValueError("x"), UnicodeDecodeError("utf-8", b"x", 0, 1, "x"), AttributeError("x"), RecursionError(), MemoryError(),
                      OSError("x")):
            with self.subTest(repr(error)):
                for what in ("openstream", "exists"):
                    with mock.patch.object(olefile.OleFileIO, what, side_effect=error):
                        self.assertEqual(L.read(path), UNREADABLE)
                with mock.patch.object(L._Deck, "read", side_effect=error):
                    self.assertEqual(L.read(path), UNREADABLE)

    def test_an_error_from_the_disk_is_raised(self):
        from hayfind._vendor.olefile import olefile
        path = O.ppt(self.path(), TALK)
        with mock.patch.object(olefile.OleFileIO, "openstream", side_effect=OSError(5, "gone")):
            self.assertRaises(OSError, L.read, path)
        self.assertRaises(OSError, L.read, path + ".gone.ppt")

    def test_other_files_under_this_ending(self):
        for data in (b"", O.OLE, O.OLE + bytes(2000), b"%PDF-1.4 words", b"plain words", b"<html>words", bytes(range(256)) * 9,
                     O.container({"WordDocument": bytes(5000)}), O.container({"PowerPoint Document": b""}),
                     O.container({"PowerPoint Document": bytes(5000)}), O.container({"PowerPoint Document": bytes(range(256)) * 20}),
                     O.container({"Workbook": O.workbook([O.Sheet("One", [["a"]])])}), O.container({"PP40": bytes(5000)})):
            self.assertEqual(L.read(self.file(data)), UNREADABLE, data[:30])


class TestInAProcessOfItsOwn(Case):
    def test_it_starts_without_the_home_or_a_package(self):
        got = O.alone(SRC, [(O.ppt(self.path(), TALK), "a.ppt")])
        self.assertEqual(got.files[0][:2], ("", 4))
        self.assertEqual({m for m in got.ours if "xlrd" in m}, set())
        self.assertEqual(got.others, [])

    def test_hostile_ones(self):
        one = lambda *shapes, **more: O.ppt_streams([Slide(raw=b"".join(shapes))], **more)
        deep = shape(said(["deep"]))
        for _ in range(5000):
            deep = box(0xF003, deep)
        cells = b"".join(shape(said(["x"]), at=(i, i)) for i in range(20000))
        data, last = O.stream([(TALK, None, False)])
        rest, here, before = [data], len(data), last
        for _ in range(100_000):                         # a save that names nothing, time after time
            rest.append(atom(0x1772) + atom(0x0FF5, struct.pack("<LHBBLLLLHH", 256, 0, 0, 3, before, here, 1, 400, 1, 0)))
            before, here = here + 8, here + len(rest[-1])
        wide = atom(0x1772, b"".join(struct.pack("<L", 1 | 0xFFF << 20) + bytes(4 * 0xFFF) for _ in range(200)))
        files = {
            "a million small records": one(*[atom(0x0F9F) * 1_000_000]),
            "a million shapes": one(*[box(0xF004)] * 1_000_000), "groups without an end": one(deep),
            "a table with every cell in a row and a column of its own": one(group(cells, table=True)),
            "a million texts": one(shape(O.text_atom("a") * 700_000)), "a million fields": one(shape(said(["a" * 1000], more=field(1) * 700_000))),
            "a million paragraphs": one(shape(said(["a"] * 2_000_000))), "a paragraph of 10 MB": one(shape(said(["a" * 10_000_000]))),
            "a slide named a hundred thousand times": O.ppt_streams([Slide("One")], order=[1] * 100_000),
            "a hundred thousand saves": {"PowerPoint Document": b"".join(rest), "Current User": O.user(before)},
            "a table of places over and over": {"PowerPoint Document": data + wide + atom(0x0FF5, struct.pack(
                "<LHBBLLLLHH", 256, 0, 0, 3, last, len(data), 1, 400, 1, 0)), "Current User": O.user(len(data) + len(wide))},
            "asked for a million times": one(*[shape(atom(0x0F9E, bytes(4)) * 1_000_000)]),
        }
        got = O.alone(SRC, [(self.file(O.container(s, big=True)), "a.ppt") for s in files.values()], seconds=5)
        for what, r in zip(files, got.files):
            with self.subTest(what):
                self.assertIn(r.flags, ("", "cut", "unreadable"))
                self.assertLess(r.seconds, 20)
        self.assertLess(got.mb, runner.MAX_MEMORY / 1e6)        # where runner.py would end it
        flags = {what: r.flags for what, r in zip(files, got.files)}
        self.assertEqual(flags["groups without an end"], "unreadable")
        self.assertEqual(flags["a hundred thousand saves"], "")
        self.assertEqual(flags["a paragraph of 10 MB"], "cut")

    def test_a_stream_that_lies(self):
        """Circles in the container's tables, and a size of four billion."""
        whole = O.container(O.ppt_streams(TALK * 20))
        tables, folders = ((struct.unpack_from("<L", whole, at)[0] + 1) * 512 for at in (76, 48))
        files = []
        for entry in range(1, 3):
            spot = folders + 128 * entry
            first, size = struct.unpack_from("<LL", whole, spot + 116)
            changes = [[(spot + 120, 0xFFFFFFFF)], [(spot + 120, 0x7FFFFFFF)]]
            if size >= 4096:
                changes += [[(tables + 4 * first, first)], [(tables + 4 * (first + 3), first), (spot + 120, 0x7FFFFFFF)]]
            for spots in changes:
                data = bytearray(whole)
                for at, value in spots:
                    struct.pack_into("<L", data, at, value)
                files.append((self.file(bytes(data)), "a.ppt"))
        self.assertEqual(len(files), 6)
        got = O.alone(SRC, files)
        for r in got.files:
            self.assertIn(r.flags, ("", "unreadable"))
            self.assertLess(r.seconds, 5)
        self.assertIn("unreadable", [r.flags for r in got.files])
        self.assertLess(got.mb, 150)

    def test_three_thousand_broken_ones_of_each(self):
        """Cut short, with other bytes or with zeros: each ends with an answer."""
        dice = random.Random(18)
        art = shape(b"", art="Grand opening") + group(shape(said(["deep"])), table([["a", "b"], ["c", None]]))
        for outline in (False, True):
            whole = O.container(O.ppt_streams(TALK + [Slide(raw=art)], outline=outline, title="Garden", before=[Slide("Old")]))
            files = [(self.file(O.broken(whole, dice, i)), "a.ppt") for i in range(3000)]
            got = O.alone(SRC, files)
            flags = [r.flags for r in got.files]
            self.assertEqual(len(flags), 3000)
            self.assertEqual(set(flags) - {"", "cut", "unreadable", "locked"}, set())
            self.assertLess(max(r.seconds for r in got.files), 10)
            self.assertLess(got.mb, 150)
            self.assertGreater(flags.count("unreadable"), 300)
            self.assertGreater(flags.count(""), 300)
            for path, _name in files:
                os.unlink(path)


if __name__ == "__main__":
    unittest.main()
