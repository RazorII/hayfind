"""test_s_reader_old_sheets.py: .xls files (readers/legacy.py): workbooks of Excel 5 to 2003, and what else has this ending.

    scripts/run-tests.sh test_s_reader_old_sheets

What a workbook gives is held against what sheets.py gives of an .xlsx with the same cells. Hostile and broken files are
read in a process of their own (_old_office.alone).
"""
from __future__ import annotations

import gc
import io
import os
import random
import struct
import tempfile
import unittest
from unittest import mock

import _old_office as O
from _harness import SRC, require_temp_home, temp_tree
_T = temp_tree("ls-old-sheets-")
require_temp_home("test_s_reader_old_sheets")

import _decks as D  # noqa: E402
import _sheet_files as SF  # noqa: E402
from _old_office import Error, Formula, Raw, Sheet, Styled, rec, workbook  # noqa: E402

from hayfind.readers import child, formats, kinds as K, legacy as L, runner, sheets, sniff, tables_guard  # noqa: E402
from hayfind.readers.child import Record  # noqa: E402

CLEAN, LABELLED = tables_guard.clean, tables_guard.labelled
UNREADABLE, LOCKED = Record(flags=("unreadable",)), Record(flags=("locked",))
ROWS = [["Item", "Amount"], ["Tables", 42], ["Chairs", 7.5]]


def letters(first, n):
    """n letters of whatever script stands there."""
    return "".join(map(chr, range(first, first + n)))


class Case(unittest.TestCase):
    maxDiff = 3000

    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.dir, self.n = d.name, 0
        for what, instead in (("clean", lambda name, tables: tables), ("labelled", lambda name, label, cells: False)):
            p = mock.patch.object(tables_guard, what, instead)     # test_s_tables_guard.py's
            p.start()
            self.addCleanup(p.stop)

    def guarded(self):
        """With the check for passwords as it is."""
        both = mock.patch.multiple(tables_guard, clean=CLEAN, labelled=LABELLED)
        both.start()
        self.addCleanup(both.stop)

    def path(self, ending=".xls"):
        self.n += 1
        return os.path.join(self.dir, "%d%s" % (self.n, ending))

    def file(self, data, ending=".xls"):
        return O.save(self.path(ending), data)

    def by(self, reader, path):
        """The Record as the main process gets it."""
        out = io.BytesIO()
        child.write(out, reader.read(path), "")
        return child.read_record(out.getvalue())

    def xls(self, sheets_, **more):
        return self.by(L, O.xls(self.path(), sheets_, **more))

    def of(self, data):
        """The Record of an .xls with these bytes."""
        return self.by(L, self.file(data if isinstance(data, bytes) else data.encode("utf-8")))

    def rows(self, record, n=0):
        return [(no, list(cells)) for no, cells in record.parts[n].rows]

    def page(self, html):
        """The rows of a web page."""
        got = self.of(html)
        self.assertEqual((got.flags, len(got.parts), got.parts[0].kind, got.parts[0].no, got.parts[0].label),
                         ((), 1, "row", None, ""))
        return [list(cells) for _no, cells in got.parts[0].rows]


class TestAsTheNewOnes(Case):
    """The same cells in an .xls and in an .xlsx: the same rows, numbers, names and places."""

    def same(self, sheets_, formats=(), from_1904=False, **more):
        new = self.path(".xlsx")
        SF.xlsx(new, O.as_xlsx(sheets_), formats=formats, from_1904=from_1904)
        want = self.by(sheets, new)
        self.assertEqual(want.flags, ())
        got = self.xls(sheets_, formats=formats, from_1904=from_1904, **more)
        self.assertEqual((got.flags, got.parts), ((), want.parts))
        return got

    def test_cells_of_every_kind(self):
        got = self.same([Sheet("One", [
            ["text", 12, -3, 2.5, 1e20, True, False, Error("#DIV/0!"), Error("#N/A"), "", None, "last"],
            [Formula("said"), Formula(3.5), Formula(True), Formula(Error("#REF!")), Formula("")],
            [" spaces  inside ", "two\nlines", "x" * 5000]])])
        self.assertEqual(self.rows(got)[0], (1, ["text", "12", "-3", "2.5", "1e+20", "TRUE", "FALSE", "#DIV/0!", "#N/A", "", "", "last"]))
        self.assertEqual(self.rows(got)[1], (2, ["said", "3.5", "TRUE", "#REF!"]))

    def test_every_error(self):
        got = self.xls([Sheet("One", [[Error(e) for e in O.ERRORS]])])
        self.assertEqual(self.rows(got), [(1, list(O.ERRORS))])
        got = self.xls([Sheet("One", [[Raw(rec(0x0205, struct.pack("<HHHBB", 0, 0, 15, 99, 1)))]])])
        self.assertEqual(self.rows(got), [(1, ["#ERROR!"])])

    def test_dates_by_their_format_in_both_calendars(self):
        cells = [Styled(v, s) for v in (46023, 46023.75, 0.75, 1.3125) for s in range(1, 9)] + [46023]
        formats = (14, 22, "yyyy-mm-dd", "d mmm yyyy hh:mm", "[h]:mm", "0.00", '0 "days"', 2)
        old = self.same([Sheet("One", [cells])], formats)
        new = self.same([Sheet("One", [cells])], formats, from_1904=True)
        self.assertEqual(self.rows(old)[0][1][:3], ["2026-01-01", "2026-01-01 00:00", "2026-01-01"])
        self.assertEqual(self.rows(new)[0][1][:3], ["2030-01-02", "2030-01-02 00:00", "2030-01-02"])
        self.assertEqual(self.rows(old)[0][1][-1], "46023")

    def test_the_built_in_formats_for_thai(self):
        formats = (*range(59, 63), *range(67, 82))
        got = self.same([Sheet("One", [[Styled(46023.3125, s) for s in range(1, len(formats) + 1)]])], formats)
        day, time = "2026-01-01", "07:30"
        self.assertEqual(self.rows(got)[0][1], ["46023.3125"] * 8 + [day] * 4 + [
            time, time, day + " " + time, time, "1104559:30", time, day])

    def test_what_a_formula_gave_in_letters_of_two_bytes(self):
        """In Excel 95 its length is counted in bytes, and one of them can stand at a record's end."""
        for page, first in ((932, 0x3042), (949, 0xAC00), (1252, 0xE0)):
            for text in (letters(first, 5), "a" + letters(first, 5), "a" + letters(first, 1) * 5000):
                got = self.xls([Sheet("One", [[Formula(text), "x"], ["y"]])], page=page)
                self.assertEqual((got.flags, self.rows(got)), ((), [(1, [text, "x"]), (2, ["y"])]), page)

    def test_a_cell_whose_format_isnt_there(self):
        cell_ = Raw(rec(0x0203, struct.pack("<HHHd", 0, 0, 900, 46023)))
        self.assertEqual(self.rows(self.xls([Sheet("One", [[cell_]])])), [(1, ["46023"])])

    def test_rows_columns_and_blanks_keep_their_places(self):
        got = self.same([Sheet("One", [(3, [None, "b", None, "d"]), (4, [None, Styled(None, 0)]), (900, ["a"]), (65536, ["end"])])])
        self.assertEqual(self.rows(got), [(3, ["", "b", "", "d"]), (900, ["a"]), (65536, ["end"])])

    def test_merged_cells(self):
        """The text stands in the first of them, the others are empty."""
        merged = Raw(rec(0x00BE, struct.pack("<HHHHHH", 0, 1, 15, 15, 15, 3)) + rec(0x00E5, struct.pack("<HHHHH", 1, 0, 1, 0, 3)))
        got = self.xls([Sheet("One", [["Costs of the year", merged], ["a", "b", "c", "d"]])])
        self.assertEqual(self.rows(got), [(1, ["Costs of the year"]), (2, ["a", "b", "c", "d"])])

    def test_every_sheet_with_its_number_name_and_whether_it_is_hidden(self):
        got = self.same([Sheet("Shown", ROWS), Sheet("Chart", [], kind="chartsheet"), Sheet("Put away", [["x"]], "hidden"),
                         Sheet("Deep", [["y"]], "veryHidden"), Sheet("Empty", [])])
        self.assertEqual([(p.no, p.label, p.hidden) for p in got.parts if p.rows],
                         [(1, "Shown", False), (3, "Put away", True), (4, "Deep", True)])

    def test_letters_of_every_script(self):
        """In a sheet's name and in cells: both forms of a string, and letters of two halves."""
        starts = list(range(0xA1, 0xD600, 0x155)) + [0xF900, 0x1F331, 0x20000]
        names = [Sheet(letters(a, 31 if a < 0x10000 else 15), [[letters(a, 340)], [letters(a, 9) + "x", "x" + letters(a, 9)]])
                 for a in starts[1:]]
        self.same(names)

    def test_a_string_over_the_end_of_a_record(self):
        for n in (8200, 8215, 8216, 8217, 8218, 8219, 8224, 16441, 30000):
            for c in ("a", chr(0x3B1), chr(0x1F331)):
                self.same([Sheet("One", [["b", c * (n // len(c.encode("utf-16-le")) * 2 or 1), "after"]])])

    def test_a_workbook_of_excel_95(self):
        """Its texts are in the code page it names."""
        self.assertEqual(self.same([Sheet("Bl" + chr(0xE4) + "tter", [["Stra" + chr(0xDF) + "e", 3, Styled(46023, 1)]])], (14,),
                                   page=1252).parts[0].label, "Bl" + chr(0xE4) + "tter")
        self.same([Sheet(letters(0x410, 9), [[letters(0x430, 20), 2.5, True, Error("#N/A")]])], page=1251)

    def test_the_title(self):
        for title, page, kind in (("Garden", 1252, 30), ("Gr" + chr(0xFC) + "n", 1252, 30), (letters(0x3B1, 5), 65001, 30),
                                  (letters(0x3B1, 5), 1252, 31), (letters(0x430, 5), 1251, 30)):
            streams = {"Workbook": workbook([Sheet("One", ROWS)]), "\x05SummaryInformation": O.summary(title, page, kind)}
            self.assertEqual(self.of(O.container(streams)).title, title)

    def test_a_title_that_cant_be_read_costs_nothing_else(self):
        whole = O.summary("Garden")
        for bad in (whole[:50], whole[:-14], b"x", whole[:44] + b"\xff" * 4 + whole[48:], whole.replace(b"\x1e\0\0\0", b"\x03\0\0\0"),
                    whole[:52] + b"\xff\xff\xff\x7f" + whole[56:]):
            got = self.of(O.container({"Workbook": workbook([Sheet("One", ROWS)]), "\x05SummaryInformation": bad}))
            self.assertEqual((got.flags, len(got.parts)), ((), 1))
            self.assertNotIn("\0", got.title)


class TestTheLimits(Case):
    def budget(self, text, values):
        """Both readers with less room."""
        for reader in (L, sheets):
            p = mock.patch.object(reader, "Budget", lambda t=text, v=values: child.Budget(t, v))
            p.start()
            self.addCleanup(p.stop)

    def both(self, sheets_):
        new = self.path(".xlsx")
        SF.xlsx(new, O.as_xlsx(sheets_))
        return self.by(sheets, new), self.xls(sheets_)

    def test_a_sheet_ends_where_the_new_kinds_does(self):
        for text, values in ((100, 1000), (1000, 7), (1000, 6), (31, 1000), (301, 1000), (302, 1000), (1000, 91), (1000, 92)):
            with self.subTest(text=text, values=values):
                self.budget(text, values)
                want, got = self.both([Sheet("One", [["word%d" % i, "more"] for i in range(30)]), Sheet("Two", [["behind"]])])
                self.assertEqual((got.flags, got.parts), (want.flags, want.parts))
                self.assertEqual(got.flags, () if values >= 92 and text >= 302 else ("cut",))

    def test_more_sheets_than_a_record_has(self):
        with mock.patch.object(L, "MAX_PARTS", 3):
            got = self.xls([Sheet("S%d" % i, [["x"]]) for i in range(5)])
        self.assertEqual((got.flags, [p.label for p in got.parts]), (("cut",), ["S0", "S1", "S2"]))

    def test_a_cell_written_again_counts_once(self):
        self.budget(1000, 3)
        got = self.xls([Sheet("One", [["a", "b"], Raw(rec(0x0203, struct.pack("<HHHd", 0, 0, 15, 5)) * 50)])])
        self.assertEqual((self.rows(got), got.parts[0].cut), ([(1, ["5", "b"])], False))

    def test_a_cell_outside_of_any_sheet(self):
        got = self.xls([Sheet("One", [["a"], Raw(rec(0x0203, struct.pack("<HHHd", 1, 300, 15, 5))), ["c"]])])
        self.assertEqual((self.rows(got), got.parts[0].cut), ([(1, ["a"])], True))

    def test_a_full_sheet_is_read_no_further(self):
        """What the reader holds of a sheet is as much as there is room for, and not the sheet."""
        b = L._workbook(workbook([Sheet("One", [[i] for i in range(500)])]))
        b.cells, b.room = {}, child.Budget(1000, 5)
        self.assertRaises(L._Full, b.get_sheet, 0)
        self.assertLess(len(b.cells), 8)

    def test_the_time(self):
        """After a first workbook, and with that one cleared away: Python can lose the stop while it loads xlrd, which
        takes longer than this limit, and while it clears away an old file."""
        self.assertEqual(self.xls([Sheet("One", ROWS)]).flags, ())
        gc.collect()
        with mock.patch.object(L, "SECONDS", 0.01):
            self.assertEqual(self.xls([Sheet("One", [[i] for i in range(60000)])]), UNREADABLE)


class TestLocked(Case):
    def test_a_password(self):
        """Marked by a record at the start; a newer program puts all of it into a stream of that name."""
        lock = rec(0x2F, struct.pack("<HH", 0, 0) + bytes(6))
        self.assertEqual(self.xls([Sheet("One", ROWS)], before=lock), LOCKED)
        self.assertEqual(self.xls([Sheet("One", ROWS)], before=lock, page=1252), LOCKED)
        self.assertEqual(self.xls([Sheet("One", ROWS)], before=rec(0x2F, struct.pack("<H", 1) + bytes(52))), LOCKED)
        packed = self.file(O.container({"EncryptedPackage": bytes(5000), "EncryptionInfo": bytes(100)}))
        self.assertEqual(sniff.takes(K.KINDS[".xls"], packed), "locked")

    def test_a_protected_sheet_isnt_locked(self):
        got = self.xls([Sheet("One", [Raw(rec(0x12, b"\1\0") + rec(0x13, b"\1\2"))] + ROWS)], before=rec(0x12, b"\1\0"))
        self.assertEqual((got.flags, len(self.rows(got))), ((), 3))


class TestDamage(Case):
    THREE = [Sheet("One", ROWS), Sheet("Two", ROWS), Sheet("Three", ROWS)]

    def test_what_came_before_the_damage_stays(self):
        torn = Raw(rec(0x0203, b"\0\0"))
        got = self.xls([Sheet("One", ROWS), Sheet("Two", [["a"], torn, ["c"]]), Sheet("Three", ROWS)])
        self.assertEqual([(p.label, len(p.rows), p.cut) for p in got.parts], [("One", 3, False), ("Two", 1, True), ("Three", 3, False)])
        self.assertEqual(got.flags, ("cut",))

    def test_nothing_before_the_damage(self):
        self.assertEqual(self.xls([Sheet("One", ROWS)], places={1: 10_000_000}), UNREADABLE)

    def test_a_sheet_that_begins_elsewhere(self):
        """Behind the end, inside of another record, at the globals, and at another sheet."""
        for at in (10_000_000, 0x7FFFFFFF, 33, 0):
            got = self.xls(self.THREE, places={2: at})
            self.assertEqual([(p.label, len(p.rows), p.cut) for p in got.parts if p.rows], [("One", 3, False), ("Three", 3, False)], at)
            self.assertTrue(got.parts[1].cut, at)

    def test_a_sheet_the_list_names_twice(self):
        data = workbook(self.THREE)
        first, = struct.unpack_from("<L", data, data.index(rec(0x85)[:2] + b"\x0b\0") + 4)
        got = self.xls(self.THREE, places={2: first})
        self.assertEqual([(p.no, p.label) for p in got.parts], [(1, "One"), (3, "Three")])

    def test_every_error_a_library_can_raise(self):
        """In the globals the file can't be read; in a sheet, that sheet can't."""
        from hayfind._vendor.olefile import olefile
        from hayfind._vendor.xlrd import biffh, book, sheet
        path = O.xls(self.path(), self.THREE)
        real = sheet.Sheet.read

        def second(error):
            return lambda s, bk: real(s, bk) if s.name != "Two" else (_ for _ in ()).throw(error)
        for error in (biffh.XLRDError("x"), struct.error("x"), AssertionError(), IndexError("x"), KeyError(3), TypeError("x"),
                      ValueError("x"), UnicodeDecodeError("utf-8", b"x", 0, 1, "x"), AttributeError("x"), OverflowError("x"),
                      ZeroDivisionError(), RecursionError(), NotImplementedError(), MemoryError(), EOFError(), OSError("x")):
            with self.subTest(repr(error)):
                with mock.patch.object(book.Book, "parse_globals", side_effect=error):
                    self.assertEqual(L.read(path), UNREADABLE)
                with mock.patch.object(olefile.OleFileIO, "openstream", side_effect=error):
                    self.assertEqual(L.read(path), UNREADABLE)
                with mock.patch.object(sheet.Sheet, "read", second(error)):
                    self.assertEqual([(p.label, len(p.rows), p.cut) for p in L.read(path).parts],
                                     [("One", 3, False), ("Two", 0, True), ("Three", 3, False)])

    def test_an_error_from_the_disk_is_raised(self):
        path = O.xls(self.path(), self.THREE)
        from hayfind._vendor.olefile import olefile
        with mock.patch.object(olefile.OleFileIO, "openstream", side_effect=OSError(5, "gone")):
            self.assertRaises(OSError, L.read, path)
        self.assertRaises(OSError, L.read, path + ".gone.xls")

    def test_records_nobody_reads_cost_nothing(self):
        """Names, links, notes and pictures that are wrong: the cells are there."""
        bad = b"".join(rec(k, b"\xff" * 7) for k in (0x18, 0x17, 0x23, 0x1AE, 0x5C, 0x8C, 0x31, 0x293, 0x92))
        worse = Raw(b"".join(rec(k, b"\xff" * 7) for k in (0x1B8, 0x800, 0x5D, 0x1B6, 0x1C, 0xEC, 0x872)))
        got = self.xls([Sheet("One", [worse] + ROWS)], before=bad)
        self.assertEqual((got.flags, len(self.rows(got)), got.parts[0].cut), ((), 3, False))

    def test_other_files_under_this_ending(self):
        old = b"\x09\0\4\0\2\0\x10\0" + rec(0x0A)         # Excel 2 wrote it without a container
        for data in (O.container({"WordDocument": bytes(5000)}), O.container({"Workbook": b""}), O.container({"Workbook": O.OLE + bytes(600)}),
                     O.container({"Workbook": O.container({"Workbook": workbook([Sheet("One", ROWS)])})}),
                     O.container({"Workbook": rec(0x0809, struct.pack("<HHHH", 0x0400, 5, 0, 0)) + rec(0x0A)}),
                     O.OLE, O.OLE + bytes(2000), old, b"%PDF-1.4 words", b"\x89PNG\r\n\x1a\n" + bytes(99), bytes(range(256)) * 9,
                     '<?xml version="1.0"?><?mso-application progid="Excel.Sheet"?><Workbook xmlns="urn:x"><Cell>x</Cell></Workbook>',
                     "MIME-Version: 1.0\r\nContent-Type: multipart/related\r\n\r\nwords", a_talk(self)):
            self.assertEqual(self.of(data), UNREADABLE, data[:40])


def a_talk(case):
    """A presentation's bytes: a ZIP that isn't a workbook."""
    with open(D.pptx(case.path(".pptx"), [D.Slide("Plan")]), "rb") as f:
        return f.read()


class TestAWebPage(Case):
    def test_a_table(self):
        got = self.page("<html><head><title>x</title><style>td{}</style></head><body><h1>Orders</h1><p>of <b>May</b></p>"
                        "<table border=1><tr><th>Item<th>Amount</tr><tr><td>Tables</td><td>42 <i>or</i> 43</td></tr></table>after</body></html>")
        self.assertEqual(got, [["Orders"], ["of May"], ["Item", "Amount"], ["Tables", "42 or 43"], ["after"]])

    def test_the_title_and_the_place_of_a_row(self):
        got = self.of("<title> The\norders </title><table><tr><td>a<tr><td><tr><td>c</table>")
        self.assertEqual((got.title, self.rows(got)), ("The orders", [(1, ["a"]), (3, ["c"])]))

    def test_cells_that_are_wide_or_high(self):
        self.assertEqual(self.page("<table><tr><td rowspan=3>a<td colspan=2>b<td>c<tr><td>d<td>e<td>f<tr><td colspan=3>g<tr><td>h</table>"),
                         [["a", "b", "", "c"], ["", "d", "e", "f"], ["", "g"], ["h"]])
        self.assertEqual(self.page("<table><tr><td rowspan=x colspan=0>a<td rowspan=-4>b<tr><td>c</table>"), [["a", "b"], ["c"]])
        self.assertEqual(self.page("<table><tr><td colspan=0><td>b</table>"), [["", "b"]])
        for two in ("2 ", "2px", " 2", "+2", "02", "2.9"):
            self.assertEqual(self.page("<table><tr><td colspan='%s'>a<td>b<tr><td rowspan='%s'>c<td>d<tr><td>e</table>" % (two, two)),
                             [["a", "", "b"], ["c", "d"], ["", "e"]], two)

    def test_the_parts_of_a_table(self):
        """The head first and the foot last, wherever they are written, and no cell goes on into the next part."""
        self.assertEqual(self.page("<table><tfoot><tr><td>z<tbody><tr><td rowspan=0>a<td>b<tr><td>c<tbody><tr><td rowspan=5>d<td>e"
                                   "<thead><tr><th>x<th rowspan=3>y</thead><tr><td>f</table>"),
                         [["x", "y"], ["a", "b"], ["", "c"], ["d", "e"], ["f"], ["z"]])
        self.assertEqual(self.page("<table><tbody><tr><td>a</tbody><thead><tr><td>x<thead><tr><td>b</table><thead><tr><td>c"),
                         [["x"], ["a"], ["b"], ["c"]])

    def test_a_cells_lines(self):
        self.assertEqual(self.page("<table><tr><td>one<br>two<p>three</p>\n<td>&lt;b&gt; &amp; &#945;</table>"),
                         [["one\ntwo\nthree", "<b> & " + chr(0x3B1)]])
        self.assertEqual(self.page("<p>a<p>b</p>c<table><tr><td>d<div>e</div>f</table>"), [["a"], ["b"], ["c"], ["d\ne\nf"]])

    def test_a_table_in_a_cell(self):
        """It is that cell's text, and the row goes on after it."""
        got = self.page("<table><tr><td>a<td>b<table><caption>k</caption><tr><td>c<td>d<tr><tr><td><td>x</table>e<td>f<tr><td>g</table>")
        self.assertEqual(got, [["a", "b\nk\nc d\nx\ne", "f"], ["g"]])
        self.assertEqual(self.page("<table><tr><td>a<td><table><tr><td></table><td>c</table>"), [["a", "", "c"]])
        self.assertEqual(self.page("<table><tr><td>a<td><table><tr><td colspan=0>b<td>c</table></table>"), [["a", "b c"]])
        self.assertEqual(self.page("<table><tr><td>a<td>1<table><tr><td>2<table><tr><td>3<td>4</table>5<td>6</table></table>"), [["a", "1\n2\n3 4\n5 6"]])

    def test_a_row_that_holds_only_a_table(self):
        """It gives that table's rows, from its cell's column on. Beside other words the table is one text."""
        inner = "<table><tr><td>a<td>b<tr><td>c<td>d</table>"
        self.assertEqual(self.page("<table><tr><td>k<tr><td>%s<tr><td>z</table>" % inner), [["k"], ["a", "b"], ["c", "d"], ["z"]])
        self.assertEqual(self.page("<table><tr><td>k<td>l<tr><td><td>1%s2<td>&nbsp;<tr><td>%s<td>z</table>" % (inner, inner)),
                         [["k", "l"], ["", "1"], ["", "a", "b"], ["", "c", "d"], ["", "2"], ["a b\nc d", "z"]])
        self.assertEqual(self.page("<table><tr><td rowspan=2>k<td>l<tr><td><table><tr><td><td>%s</table></table>" % inner),
                         [["k", "l"], ["", "", "a", "b"], ["", "", "c", "d"]])
        self.assertEqual(self.page("<table><tr><td>k<td><table><tr><td>l<tr><td>%s</table></table>" % inner), [["k", "l\na b\nc d"]])
        long = "<table><tr><th>Item<th>Room%s</table>" % "".join("<tr><td>chair%d<td>room%d" % (i, i) for i in range(300))
        for page in ("<table><tr><td>Report<tr><td>%s</table>", "<table><tr><td>Report</table><table><tr><td>%s</table>"):
            got = formats.pieces(self.of(page % long))
            self.assertEqual(len(got), 301)
            self.assertTrue(all("Item" in x.text for x in got[1:]), got[5].text)
        self.assertEqual(self.page("<table><tr><td colspan=%d>k<td><table><tr><td>a<td>b</table></table>" % (child.MAX_CELLS - 1))[0][-1], "a b")
        got = self.of("<table><tr><td colspan=%d><td><table><tr><td>a<td>b</table></table>" % (child.MAX_CELLS - 1))
        self.assertEqual((got.parts[0].rows[0][1][-1], got.parts[0].cut), ("a", True))

    def test_a_table_that_is_only_a_frame(self):
        """Nothing else in it holds anything: then the rows are those of the table inside."""
        inner = "<table><tr><td>a<td>b<tr><td>c<td>d</table>"
        for page in ("<table><tr><td>%s</table>", "<table><tr><td><tr><td> %s <td>&nbsp;<tr><td></table>",
                     "<table><thead><tr><td></thead><tr><td><div><table><tr><td>%s</table></div></table>"):
            self.assertEqual(self.page(page % inner), [["a", "b"], ["c", "d"]], page)
        self.assertEqual(self.page("<table><caption>k</caption><tr><td>x%s y</table>" % inner), [["k"], ["x"], ["a", "b"], ["c", "d"], ["y"]])

    def test_a_table_that_begins_between_two_cells(self):
        """There a browser ends the one before it."""
        self.assertEqual(self.page("<table><tr><td>a</td><table><tr><td>b<td>c</table>"), [["a"], ["b", "c"]])
        self.assertEqual(self.page("<table><tr><td>a</td>x<tr>y<td>b</table>"), [["x"], ["y"], ["a"], ["b"]])

    def test_the_sheets_name(self):
        sheet = "<x:ExcelWorksheet>\n <x:Name>%s</x:Name><x:WorksheetOptions><x:Name>no</x:Name></x:WorksheetOptions></x:ExcelWorksheet>"
        named = "<x:ExcelWorkbook><x:ExcelWorksheets>%s</x:ExcelWorksheets></x:ExcelWorkbook><x:ExcelName><x:Name>no</x:Name></x:ExcelName>"
        for where in ("<xml>%s</xml>", "<!--[if gte mso 9]><xml>%s</xml><![endif]-->"):
            for names, want in ((["May &amp; June"], "May & June"), (["One", "", "Two", "One"], "One, Two"),
                                (["Orders", "Logins"], "Logins"), (["Logins", "Garden PIN", "Passwords", "Codes"], "Passwords")):
                page = "<html><head>%s</head><table><tr><td>a</table>" % (where % (named % "".join(sheet % n for n in names)))
                part, = self.of(page).parts
                self.assertEqual((part.kind, part.no, part.label, part.rows), ("sheet", 1, want, ((1, ("a",)),)))
        self.assertEqual(self.of("<xml>%s</xml>" % (named % (sheet % "One"))), Record())

    def test_what_nobody_sees(self):
        self.assertEqual(self.page("<!-- no --><script>no</script><xml><x:Name>no</x:Name></xml><style>no</style><table><tr><td>a</table>"), [["a"]])
        self.assertEqual(self.page("<html><xml><x:Name>no<body><table><tr><td>a</table>"), [["a"]])

    def test_what_isnt_closed(self):
        self.assertEqual(self.page("<table><td>a<td>b<tr><td>c"), [["a", "b"], ["c"]])
        self.assertEqual(self.page("<td>a<td>b</table></table></tr><tr><td>c"), [["a", "b"], ["c"]])

    def test_its_character_set(self):
        word = letters(0x410, 6)
        for raw in (("<meta charset=windows-1251><table><tr><td>%s" % word).encode("cp1251"),
                    ('<meta http-equiv="Content-Type" content="text/html; charset=koi8-r"><table><tr><td>%s' % word).encode("koi8-r"),
                    ("<table><tr><td>" + word).encode("utf-8"), ("\ufeff<table><tr><td>" + word).encode("utf-8"),
                    ("\ufeff<table><tr><td>" + word).encode("utf-16-le"), ("<table><tr><td>words " + word).encode("utf-16-le"),
                    ("<meta charset=utf-16><table><tr><td>" + word).encode("utf-8"),
                    ('<?xml version="1.0" encoding="windows-1251"?><html><table><tr><td>' + word).encode("cp1251")):
            self.assertEqual(self.page(raw)[0][0].replace("words ", ""), word, raw[:60])

    def test_more_than_is_read(self):
        with mock.patch.object(sheets, "MAX_CSV", 73):
            got = self.of("<table>" + "<tr><td>word</td></tr>" * 9)
        self.assertEqual((got.parts[0].cut, len(got.parts[0].rows)), (True, 3))
        page = "<table><tr><td>one<td>-----BEGIN<br>" + "abcd1234" * 3 + "<br>" + "efgh5678" * 3 + " and"
        for n in range(page.index("-----") + 10, len(page) - 4):      # a key's lines, or a word: whole or not there
            with mock.patch.object(sheets, "MAX_CSV", n):
                got = self.of(page + "<td>more</table>")
            self.assertEqual(got.parts[0].rows, ((1, ("one",)),), n)

    def test_the_limit(self):
        for page in ("<tr><td>a<td>b", "<tr><td>a<td><table><tr><td>b<td>c</table>", "<tr><td>a", "<caption>a</caption>"):
            for n, whole in ((9, False), (1, True)):
                with mock.patch.object(L, "Budget", lambda *a: child.Budget(*(a or (1000, 5)))):
                    got = self.of("<table>" + page * n + "</table>")
                self.assertEqual(got.parts[0].cut, not whole, page)
                self.assertTrue(0 < len(got.parts[0].rows) < 5, page)
        with mock.patch.object(L, "Budget", lambda *a: child.Budget(*(a or (1000, 5)))):       # it stops before the end
            got = self.of("<table>" + "<tr><td>a" * 9 + "<table><tr><td>" * (L.MAX_DEPTH + 1))
        self.assertEqual((got.flags, got.parts[0].cut), (("cut",), True))

    def test_a_head_that_is_not_read(self):
        """A table loses its rows where the page is cut and a <thead> is still to come."""
        body, late = "<tr><td>attic<td>moonlit", "<THEAD><tr><td>Place<td>Password</thead>"
        limit = lambda *a: child.Budget(*(a or (1000, 60)))
        for before in ("", "<table><tr><td>k</table>", "<table><thead><tr><td>k</thead><tr><td>l</table>"):
            for start, end in (("<table>", ""), ("<table><thead>", ""), ("<table><thead></thead>", ""), ("<table><thead><tr></thead>", ""),
                               ("<table><tr><td>x<td><table>", "</table>"), ("<table><tr><td>x<td><table><thead><tr><td>y</thead>", "</table>"),
                               ("<table><thead><tr><td>x</thead><tr><td>x<td><table>", "</table>")):
                page = before + start + body * 90 + "%s" + end + "</table>"
                in_it = start.endswith("<thead>")         # the rows are its head's, which never ends
                for rest, gone in ((late, True), ("", in_it)):
                    with mock.patch.object(L, "Budget", limit):
                        a = L.read(self.file((page % rest).encode()))
                    with mock.patch.object(L._Page, "_open_row", self.late(40)):
                        b = L.read(self.file((page % rest).encode()))
                    for enc in ("utf-8", "utf-16-le"):
                        raw = ("\ufeff" + page % (" " * 3_000_000 + rest)).encode(enc)
                        with mock.patch.object(sheets, "MAX_CSV", raw.index((" " * 9).encode(enc))):
                            c = L.read(self.file(raw))
                        for got in (a, b, c):
                            text = repr(got.parts)
                            self.assertEqual("moonlit" in text, not gone, (before, start, rest, enc))
                            self.assertEqual("'k'" in text, bool(before))
                            self.assertEqual(got.parts[0].cut if got.parts else got.flags == ("unreadable",), True)
        # the cut is in the head itself, wherever in it
        for start, end in (("<table>", ""), ("<table><thead></thead>", ""), ("<table><tr><td>x<td><table>", "</table>"),
                           ("<table><thead><tr><td>x</thead><tr><td>x<td><table>", "</table>")):
            page = "<table><tr><td>k</table>" + start + "<tbody>" + body + late + end + "</table>"
            text = len("k" + "attic" + "moonlit") + start.count("<td>x")
            seen = set()
            for room in range(-3, 25):
                with mock.patch.object(L, "Budget", lambda *a: child.Budget(*(a or (text + room, 60)))):
                    got = repr(L.read(self.file(page.encode())).parts)
                seen.add("moonlit" in got)
                self.assertFalse("moonlit" in got and ("Password" not in got or room in (1, 3)), (start, room))
                self.assertIn("'k'", got)
            self.assertEqual(seen, {False, True})
        for page in ("<table>" + body + "<thead><tr><td>Place<td>Pass", "<table><tr><td>x<td><table>" + body + "<thead><tr><td>Place<td>Pass",
                     "<table>" + body + "<thead><tr><td>Place<td><table><thead><tr><td>y</thead><tr><td>Pass"):
            for n in range(page.rindex("moonlit") + 7, len(page)):
                with mock.patch.object(sheets, "MAX_CSV", n):
                    self.assertNotIn("moonlit", repr(L.read(self.file((page + "word</thead></table>").encode())).parts), n)
        # nothing more is lost: the head is read, or the table is at its end
        for page in ("<table><thead><tr><td>x</thead>" + body * 90 + "</table><table>" + late + "</table>", "<table>" + body + "</table>" + "<p>" + "a<p>" * 90 + late):
            with mock.patch.object(L, "Budget", limit):
                got = L.read(self.file(page.encode()))
            self.assertTrue(got.parts[0].cut)
            self.assertIn("moonlit", repr(got.parts))
        for n in range(8):                               # where the limit goes through the tag itself
            page = "<table>" + body + "<thead><tr><td>Password</table>"
            with mock.patch.object(sheets, "MAX_CSV", page.index("<thead") + n):
                self.assertNotIn("moonlit", repr(L.read(self.file(page.encode()))), n)
                far = page.index("<thead") - 24 + (1 << 20) - n      # or the end of a piece that is looked at
                with mock.patch.object(sheets, "MAX_CSV", page.index("<thead")):
                    self.assertNotIn("moonlit", repr(L.read(self.file(page.replace("<thead", " " * (far - page.index("<thead")) + "<thead").encode()))), n)

    @staticmethod
    def late(n):
        """_open_row of a page whose time is up in row n."""
        was, left = L._Page._open_row, [n]

        def open_row(page):
            left[0] -= 1
            if not left[0]:
                raise RuntimeError("late")
            was(page)
        return open_row

    def test_the_time(self):
        """A page has a limit of its own, and keeps the rows read by then."""
        with mock.patch.object(L, "HTML_SECONDS", 0.1):
            got = self.of("<table>" + "<tr><td>word" * 150_000)
        self.assertEqual(got.flags, ("cut",))
        self.assertTrue(0 < len(got.parts[0].rows) < 150_000)

    def test_without_a_word(self):
        self.assertEqual(self.of("<html><body></body></html>"), Record())

    def test_a_declaration_the_standard_parser_stumbles_over(self):
        for bad in ("<![x[", "<!x[", "<![if gte mso 9]>", "<!DOCTYPE a [<!x>]>", "<!DOCTYPE a [<!ENTITY", "<![CDATA["):
            got = self.of("<html><table><tr><td>a</td></tr></table>%s<table><tr><td>b" % bad)
            self.assertEqual((got.flags, self.rows(got)[0]), (("cut",) if bad == "<![x[" else (), (1, ["a"])), bad)


class TestOtherKinds(Case):
    def test_tabs_and_commas(self):
        for sep in ("\t", ",", ";"):
            got = self.of("\r\n".join(sep.join(map(str, r)) for r in ROWS))
            self.assertEqual((got.parts[0].kind, self.rows(got)), ("row", [(1, ["Item", "Amount"]), (2, ["Tables", "42"]), (3, ["Chairs", "7.5"])]))
        got = self.of(("\ufeffa\tb\n" + letters(0x3B1, 3) + "\t2").encode("utf-16-le"))
        self.assertEqual(self.rows(got), [(1, ["a", "b"]), (2, [letters(0x3B1, 3), "2"])])

    def test_an_empty_file(self):
        self.assertEqual(self.of(b""), Record())

    def test_a_newer_workbook(self):
        new, ods = self.path(".xlsx"), self.path(".ods")
        SF.xlsx(new, [Sheet("One", ROWS)], title="Orders")
        SF.ods(ods, [Sheet("One", [["Item", "Amount"], ["Tables", "42"]])])
        for path in (new, ods):
            want = self.by(sheets, path)
            with open(path, "rb") as f:
                got = self.of(f.read())
            self.assertEqual((got.title, got.parts), (want.title, want.parts))
            self.assertTrue(got.parts[0].rows)

    def test_excels_own_xml_without_its_first_line(self):
        cells = "<Worksheet ss:Name='One'><Table><Row><Cell><Data ss:Type='String'>a</Data></Cell></Row></Table></Worksheet>"
        for data in ("<Workbook xmlns='u'>%s</Workbook>", "\ufeff\n<!-- x --><ss:Workbook xmlns:ss='u'>%s</ss:Workbook>",
                     "<?mso-application progid='Excel.Sheet'?>\n<Workbook>%s</Workbook>", "<?MSO-Application progid='Word'?><w>%s</w>"):
            self.assertEqual(self.of(data % cells), UNREADABLE, data)
        self.assertEqual(self.page("<!-- Workbook --><p>Workbook<table><tr><td>a</table>"), [["Workbook"], ["a"]])

    def test_a_web_archive(self):
        rest = "\r\n\r\n<html><table><tr><td>a</table>"
        for head in ("MIME-Version: 1.0", "From: a\r\nSubject: b\r\n c\r\n\td\r\nMIME-Version: 1.0", "Subject: b\nContent-Type: text/html",
                     "\ufeff\r\nDate: x\r\nmime-version: 1.0"):
            self.assertEqual(self.of(head + rest), UNREADABLE, head)
        self.assertEqual(self.rows(self.of("From:\tTo:\nann\tben\n")), [(1, ["From:", "To:"]), (2, ["ann", "ben"])])
        self.assertEqual(self.of("From: a\n\nMIME-Version: 1.0\n").flags, ())

    def test_they_all_come_this_far(self):
        """The check before the reader lets each of them pass."""
        new = self.path(".xlsx")
        SF.xlsx(new, [Sheet("One", ROWS)])
        for path in (new, O.xls(self.path(), [Sheet("One", ROWS)]), self.file(b""), self.file(b"a\tb\n"), self.file(b"<table><tr><td>a")):
            self.assertIsNone(sniff.takes(K.KINDS[".xls"], path))


WORDS = ("Place", "Floor", "Note", "Owner", "Day", "Item", "Colour")
SECRETS = ("Password", "WLAN-Passwort", "Login password", "PIN", "Mot de passe", "Door code")


class _Pages(object):
    """Tables with a secret's column in them, each as a sheet's rows and as a web page that shows the same."""

    def __init__(self, seed, secrets=SECRETS, names=("Sheet1", "Garden", "Passwords", "Logins")):
        self.dice, self.n, self.secrets, self.names = random.Random(seed), 0, secrets, names

    def may(self, chance=0.3):
        return self.dice.random() < chance

    def word(self):
        self.n += 1
        return "".join(self.dice.choice("bdfglmnprstvz") + self.dice.choice("aeiou") for _ in range(3)) + self.dice.choice(("", "", "-%d" % self.n))

    def cell(self, text, plain):
        """(what the sheet's cell holds, the HTML of it)"""
        if plain or not self.may(0.4):
            return text, self.dice.choice(("%s", "<b>%s</b>", " <div>%s</div>\n", "<p>%s")) % text
        end = lambda tag: "" if self.may() else "</%s>" % tag
        inner = "<tr><td>%s%s%s" % (text, end("td"), end("tr"))
        if self.may(0.4):                                # another word, before it, behind it, above or below
            other, how = self.word(), self.dice.randrange(5)
            text = (other + " " + text, text + " " + other, other + "\n" + text, text + "\n" + other, other + "\n" + text)[how]
            inner = ("<tr><td>%s<td>" % other + inner[8:], inner[:8] + text.split(" " + other)[0] + "<td>%s</tr>" % other,
                     "<tr><td>%s" % other + inner, inner + "<tr><td>%s" % other, inner)[how]
            before = other if how == 4 else ""
        else:
            before = ""
        page = "%s<table>%s</table>" % (before, inner)
        for _ in range(self.dice.choice((0, 0, 1, 2))):  # frames around it
            page = "<table border=0><tr><td>%s%s</table>" % (page, end("td"))
        return text, page

    def make(self):
        """(the sheet's name, its rows, the page, whether the page says the name)"""
        dice, end = self.dice, lambda tag: "" if self.may() else "</%s>" % tag
        high, wide, head = dice.randint(3, 8), dice.randint(2, 6), 1
        rows = [[self.word() if self.may(0.9) else "" for _c in range(wide)] for _r in range(high)]
        rows[0] = [dice.choice(WORDS) for _c in range(wide)]
        rows[0][dice.randrange(wide)] = dice.choice(self.secrets)
        if self.may(0.2):                                # a list on its side
            rows, high, wide, head = [list(r) for r in zip(*rows)], wide, high, 0
        ends = sorted(set([head] * head + [high] + [r for r in range(head + 1, high) if self.may(0.2)]))      # of its parts
        spans, covered = {}, set()
        for _ in range(dice.randint(0, 3)):              # one cell over several, whose own texts aren't there then
            r, c = dice.randrange(high), dice.randrange(wide)
            down, right = dice.randint(1, next(e for e in ends if e > r) - r), dice.randint(1, min(3, wide - c))
            area = {(i, j) for i in range(r, r + down) for j in range(c, c + right)}
            if down * right > 1 and not area & (covered | {k for a in spans.values() for k in a[2]}):
                spans[r, c] = down, right, area
                covered |= area - {(r, c)}
        parts, begin = [], 0
        for e in ends:
            tag, out = "thead" if e == head else "tbody", ""
            for r in range(begin, e):
                out += "<tr>"
                alone = sum(bool(rows[r][c]) and (r, c) not in covered for c in range(wide)) == 1     # a table there gives rows
                for c in range(wide):
                    if (r, c) in covered:
                        rows[r][c] = ""
                        continue
                    rows[r][c], inside = self.cell(rows[r][c], alone or not rows[r][c])
                    down, right, _area = spans.get((r, c), (1, 1, None))
                    down = 0 if down > 1 and r + down == e and self.may() else down
                    said = "".join(" %s=%s%s" % (k, n, dice.choice(("", "px", ".5"))) for k, n in (("rowspan", down), ("colspan", right)) if n != 1)
                    out += "<%s%s>%s%s" % ("th" if tag == "thead" else "td", said, inside, end("td" if tag == "tbody" else "th"))
                out += end("tr")
            parts.append("<%s>%s%s" % (tag, out, end(tag)))
            begin = e
        if head and self.may():
            parts.append(parts.pop(0))
        page = "<table>%s</table>" % "".join(parts)
        if self.may():
            page = "<table><tr><td>&nbsp;<tr><td>%s</table>" % page
        name, said = dice.choice(self.names), self.may()
        if said:
            page = "<!--[if gte mso 9]><xml><x:ExcelWorksheet><x:Name>%s</x:Name></x:ExcelWorksheet></xml><![endif]-->" % name + page
        return name if said else "Sheet1", rows, "<html><body>%s</body></html>" % page


    def laid_out(self):
        """The same for a page laid out with tables: the headings and the rows each stand in the outer table, in one of
        their own, or each row in one."""
        dice, end = self.dice, lambda tag: "" if self.may() else "</%s>" % tag
        many = self.may(0.2)
        wide, high, pairs = dice.randint(12, 20) if many else dice.randint(2, 6), dice.randint(1, 6), 1 if many else dice.choice((1, 1, 2))
        long = dice.choice(("%s", "%s", "%s", "%s for this one here", "The last %s of the house"))
        head = [dice.choice(WORDS) for _c in range(wide)]
        head[dice.randrange(wide)] = dice.choice(self.secrets)
        head = [long % x for x in head] * pairs
        rows = [head] + [[self.word() for _c in head] for _r in range(high)]
        aside = "<td>|" if self.may() else ""            # another column
        row = lambda cells: "<tr>%s%s" % ("".join("<td>%s%s" % (x, end("td")) for x in cells), end("tr"))
        def table(some):                                 # in one cell, or a cell for each pair of columns
            n = len(head) // pairs if self.may(0.5) else len(head)
            span = " colspan=%d" % n if self.may(0.5) else ""
            return "<tr>%s%s" % ("".join("<td%s><table>%s</table>" % (span, "".join(row(r[c:c + n]) for r in some)) for c in range(0, len(head), n)), aside)
        page = "<tr><td>Report" if self.may(0.4) else ""
        for some in rows[:1], rows[1:]:
            how = dice.randrange(3)
            page += table(some) if how == 0 else "".join(table([r]) if how == 1 else row(r) + aside for r in some)
        return "Sheet1", ([["Report"]] if page.startswith("<tr><td>Report") else []) + rows, "<html><body><table>%s</table></body></html>" % page


class TestAPageAsASheet(Case):
    """The same table as an .xlsx and as a web page under .xls: the same cells, and what the check for passwords takes out
    of the one isn't in the other."""

    def both(self, name, rows, page):
        new, old = self.path(".xlsx"), self.file(page.encode("utf-8"))
        SF.xlsx(new, [Sheet(name, rows)])
        return new, old

    def test_the_same_cells(self):
        pages = _Pages(11)
        for i in range(400):
            name, rows, page = pages.make()
            new, old = self.both(name, rows, page)
            want, got = (r.read(p).parts for r, p in ((sheets, new), (L, old)))
            self.assertEqual([[c for c in cells] for _no, cells in got[0].rows], [[c for c in cells] for _no, cells in want[0].rows], (i, page))

    def test_a_table_in_a_cell_and_a_label_anywhere(self):
        """Then nothing of the page is kept but that it was left out, as for a table that is left out whole."""
        self.guarded()
        rows, menu = "<tr><td>attic<td>moonlit<tr><td>cellar<td>zebra", "<table><tr><td>%s<td><table>%s</table><tr><td>end</table>"
        sheet, gone = "<x:ExcelWorksheet><x:Name>%s</x:Name></x:ExcelWorksheet>", Record(left_out=1)
        for page in (menu % ("Menu", "<tr><td>Place<td>Password" + rows), menu % ("Menu", rows + "<tr><td>card PIN<td>"), menu % ("Password", rows),
                     menu % ("Menu", "<caption>Passwords</caption>" + rows), "<h2>Passwords</h2>" + menu % ("Menu", rows), menu % ("Menu", rows) + "<p>Door code",
                     menu % ("Pass-<br>word", rows), menu % ("a", rows) + "<table><tr><td>PIN</table>", menu % ("<table><tr><td>PIN</table>", rows),
                     sheet % "Passwords" + menu % ("Menu", rows), sheet % "Logins" + menu % ("Menu", rows), menu % ("User", rows + "<tr><td>Pass"),
                     menu % ("Garage door", rows + "<tr><td>Code"), "<title>moonlit</title>" + menu % ("PIN", rows),
                     "<table><tr><td>%s</table>" % (menu % ("PIN", rows)), "<table>" + "<tr><td>a" * 9 + "<tr>" + "<td>" * (child.MAX_CELLS + 5) + "PIN<tr><td>a<td><table>%s</table></table>" % rows,
                     "<table><tr><td><table><tr><td>Password</table><tr><td><table>%s</table></table>" % rows,
                     "<table><tr><td><tr><td><table><tr><td>Password%s</table></table>" % rows):
            self.assertEqual(self.of(page), gone, page)
            self.assertEqual(L.read(self.file(page.encode())), Record(parts=[], left_out=1), page)
        for page in (menu % ("Menu", rows), menu % ("Code", rows + "<tr><td>Key"), "<title>Passwords</title>" + menu % ("Password policy", rows), sheet % "Codes" + menu % ("a", rows)):
            got = self.of(page)
            self.assertEqual((got.flags, got.left_out, "attic moonlit" in repr(got.parts)), ((), 0, True), page)
        page = self.file((menu % ("Menu", rows)).encode())
        self.assertIn("moonlit", repr(L.read(page, "garden.xls")))
        self.assertEqual(L.read(page, "my passwords for the garden.xls"), Record(parts=[], left_out=1))

    def test_a_page_without_a_table_in_a_cell(self):
        """It passes the check row by row, and so does one with nothing but a frame around its tables."""
        self.guarded()
        rows = "<table><tr><td>Place<td>PIN<tr><td>attic<td>4837</table><p>Forgot your password?"
        want = [(1, ("Place", "PIN")), (2, ("attic", tables_guard.MARK)), (3, ("Forgot your password?",))]
        for page in (rows, "<table><tr><td>%s</table>" % rows, "<table><tr><td><table><tr><td><p>%s</table></table>" % rows):
            got = self.of(page)
            self.assertEqual((got.left_out, [tuple(r) for r in got.parts[0].rows]), (0, want), page)

    def test_a_check_that_takes_too_long(self):
        def forever(*_a):
            while True:
                pass
        with mock.patch.object(tables_guard, "labelled", forever), mock.patch.object(L, "HTML_SECONDS", 0.05):
            self.assertEqual(self.of("<table><tr><td>a<td><table><tr><td>b</table></table>"), Record(left_out=1))

    def held(self, reader, path):
        return " ".join(c for p in self.by(reader, path).parts for _no, cells in p.rows for c in cells).split()

    def test_what_is_left_out_of_the_one_isnt_in_the_other(self):
        self.guarded()
        for make, some in ((_Pages(12).make, 3000), (_Pages(13).laid_out, 3000)):
            gone = 0
            for i in range(1200):
                name, rows, page = make()
                new, old = self.both(name, rows, page)
                kept, got = self.held(sheets, new), self.held(L, old)
                for word in {w for cells in rows for c in cells for w in c.split()} - set(kept):
                    self.assertNotIn(word, got, (i, page))
                    gone += 1
            self.assertGreater(gone, some)

    def test_without_a_label_nothing_goes(self):
        self.guarded()
        for pages in (_Pages(14, WORDS, ("Sheet1", "Garden")), _Pages(15, WORDS, ("Sheet1", "Garden"))):
            for i in range(300):
                name, rows, page = pages.laid_out() if i % 2 else pages.make()
                got = self.held(L, self.file(page.encode("utf-8")))
                self.assertEqual(sorted(x for x in got if x != "|"), sorted(w for r in rows for c in r for w in c.split()), (i, page))


class TestABanksTable(Case):
    """A bank whose name begins with OTP and a tax number behind NIP, in a file of every kind: nothing of the table goes."""
    ROWS = [["Date", "Payee", "Amount", "Reference"], ["2024-05-01", "Rent May", "-850.00", "4711"],
            ["2024-05-03", "Corner shop", "-12.50", "88231"], ["2024-05-04", "Salary", "2100.00", "INV-204"]]

    def read(self, rows, sheet, name):
        """[(the file's ending, its Record)] of the same table in files of every kind."""
        text = [[str(c) for c in r] for r in rows]
        page = "<table>%s</table>" % "".join("<tr>%s" % "".join("<td>%s" % c for c in r) for r in text)
        for ending, reader, data in ((".xlsx", sheets, SF.xlsx), (".ods", sheets, SF.ods), (".xls", L, O.xls),
                                     (".csv", sheets, "\n".join('"%s"' % '","'.join(r) for r in text)), (".xls", L, page),
                                     (".xls", L, "<table><tr><td>May<td>%s</table>" % page)):
            path = self.path(ending)
            if isinstance(data, str):
                O.save(path, data.encode("utf-8"))
            else:
                data(path, [Sheet(sheet, rows)])
            out = io.BytesIO()
            child.write(out, reader.read(path, name + ending), name + ending)
            yield ending, child.read_record(out.getvalue())

    def places(self, name):
        rows = self.ROWS
        yield [*rows, ["2024-05-05", name, "-9.00", "90412"]], "S", "may"
        yield [r[:1] + [name] + r[2:] for r in rows[1:]], "S", "may"
        yield [[name], *rows], "S", "may"
        yield [[name, "12345678-12345678"], ["Balance", "2100.00"]], "S", "may"
        yield [["Month", name, "Cash"], ["May", "2100.00", "150"], ["June", "1980.00", "90"]], "S", "may"
        yield rows, name.replace(":", ""), "may"         # no sheet's name has a colon
        yield rows, "S", name
        yield rows, "S", name + " 2024-05"

    def test_all_of_it_is_kept(self):
        self.guarded()
        for name in ("OTP Bank", "OTP Bank Nyrt.", "otp-bank", "OTP_Bank", "NIP 525-000-11-22", "NIP: PL5250001122", "NIP 525-00-01-122"):
            for rows, sheet, file in self.places(name):
                for ending, got in self.read(rows, sheet, file):
                    said = " ".join(c for p in got.parts for _no, cells in p.rows for c in cells)
                    self.assertEqual((got.flags, got.left_out, tables_guard.MARK in said), ((), 0, False), (ending, rows, sheet, file))
                    for cell_ in {c for r in rows for c in r}:
                        self.assertIn(cell_, said, (ending, rows, sheet, file))
                    self.assertIn(got.parts[0].label, (sheet, ""), ending)

    def test_the_words_alone_are_labels_there(self):
        self.guarded()
        for name in ("OTP", "Bank OTP", "OTP Bank PIN", "OTP Bank password", "OTP Bank code", "NIP", "NIP 525-000-11-2", "NIP 5250001122 PIN"):
            for ending, got in self.read(*list(self.places(name))[2]):
                self.assertEqual((got.parts, got.left_out), ((), 1), (ending, name))
            for ending, got in self.read(*list(self.places(name))[0]):
                self.assertNotIn("90412", repr(got.parts), (ending, name))


class TestInAProcessOfItsOwn(Case):
    def test_it_starts_without_the_home_or_a_package(self):
        path = O.xls(self.path(), [Sheet("One", ROWS)])
        got = O.alone(SRC, [(path, "a.xls")])
        self.assertEqual(got.files[0][:3], ("", 1, 3))
        self.assertEqual(got.ours, {"hayfind", "hayfind.cuts", "hayfind._vendor",
                                    "hayfind._vendor.olefile", "hayfind._vendor.olefile.olefile"} | {
            "hayfind._vendor.xlrd" + m for m in ("", ".biffh", ".book", ".compdoc", ".formatting", ".formula", ".info", ".sheet",
                                                 ".timemachine", ".xldate")} | {
            "hayfind.readers" + m for m in ("", ".charset", ".child", ".decode", ".kinds", ".legacy", ".sheets", ".slides", ".sniff",
                                            ".tables_guard", ".unpack", ".watch", ".xml_parts")})
        self.assertEqual(got.others, [])

    def test_nothing_a_library_says_gets_into_the_record(self):
        """xlrd writes its warnings to the output unless it is given another place."""
        odd = Raw(rec(0x0225, b"\x0f\0") + rec(0x0809, struct.pack("<HHHH", 0x600, 0x10, 0, 0) + bytes(8)) + rec(0x0A))
        got = O.alone(SRC, [(O.xls(self.path(), [Sheet("One", [odd] + ROWS)]), "a.xls")])       # looks at the output itself
        self.assertEqual(got.files[0][:3], ("", 1, 3))

    def test_a_large_workbook(self):
        """As many cells as are kept, and three times as many."""
        rows = [["row %d" % i] + list(range(19)) for i in range(30000)]
        path = O.save(self.path(), O.container({"Workbook": workbook([Sheet("One", rows)])}, big=True))
        got = O.alone(SRC, [(path, "a.xls")])
        self.assertEqual((got.files[0].flags, got.files[0].parts), ("", 1))
        self.assertGreater(got.files[0].lines, 5000)
        self.assertLess(got.mb, 250)

    def test_hostile_ones(self):
        many = b"".join
        cell = lambda r, c: rec(0x027E, struct.pack("<HHHl", r, c, 15, 6))
        texts = lambda n, body: rec(0xFC, struct.pack("<LL", n, n) + body)
        page = "<table>%s"
        books = {
            "a million cells in one place": [Sheet("One", [Raw(cell(0, 0) * 1_000_000)])],
            "cells all over": [Sheet("One", [Raw(many(cell(r, 255) for r in range(65536)))])],
            "a million records nobody reads": [Sheet("One", [Raw(rec(0x07AB) * 1_000_000), ["a"]])],
            "long cells of one string": [Sheet("One", [["x" * 30000] * 200 for _ in range(50)])],
            "two thousand sheets": [Sheet("S%d" % i, [["x"]]) for i in range(2000)],
            "rows without an end": [Sheet("One", [Raw(rec(0x208, struct.pack("<HHHHHHL", 5, 0, 256, 0, 0, 0, 0)) * 300_000)])],
        }
        before = {"formats": rec(0x041E, struct.pack("<H", 164) + O.text8("0" * 200)) * 20000,
                  "fonts": rec(0x31, bytes(20)) * 100_000,
                  "names": rec(0x18, bytes(40)) * 100_000, "code pages": rec(0x42, b"\xe4\4") * 100_000,
                  "nested parts": rec(0x0809, struct.pack("<HHHH", 0x600, 0x10, 0, 0) + bytes(8)) * 100_000}
        strings = {"four billion strings": texts(0xFFFFFFFF, b"\1\0\0a"), "a string without an end": texts(1, b"\xff\xff\0" + b"a" * 100),
                   "empty strings": texts(1_000_000, bytes(3_000_000)),
                   "strings with many runs": texts(9, b"\1\0\x08\xff\xffa" + bytes(200_000))}
        pages = {"cells in a row": page % ("<tr>" + "<td>a" * 1_000_000), "empty rows": page % ("<tr>" * 1_500_000),
                 "tables in tables": "<table><tr><td>" * 200_000, "wide and high cells": page % (("<tr>" + "<td colspan=99999 rowspan=99999>a") * 100_000),
                 "openings": "<table>" + "<" * 1_000_000, "remarks": "<table>" + "<!--" * 1_000_000,
                 "declarations": "<table>" + "<!x[" * 500_000, "references": "<table>" + "&#x" * 1_000_000,
                 "attributes": "<table " + "a=" * 1_000_000, "a quote": "<table a='" + "b" * 2_000_000,
                 "one long text": page % ("<tr><td>" + "word " * 2_500_000),
                 "a table in every cell": page % ("<tr><td>a<td><table><tr><td>b<td>c</table>" * 50_000),
                 "a long table deep down": "<table><tr><td>a<td>" * (L.MAX_DEPTH - 1) + page % ("<tr><td>b<td>c" * 50_000)}
        names, files = [], []

        def put(what, data):
            names.append(what)
            files.append((self.file(data), "a.xls"))
        for what, s in books.items():
            put(what, O.container({"Workbook": workbook(s)}, big=True))
        for what, b in before.items():
            put(what, O.container({"Workbook": workbook([Sheet("One", ROWS)], before=b)}, big=True))
        whole = workbook([Sheet("One", ROWS)])
        at = whole.index(b"\xfc\0")
        for what, s in strings.items():
            put(what, O.container({"Workbook": whole[:at] + s + whole[at:]}, big=True))
        for what, p in pages.items():
            put(what, p.encode())
        got = O.alone(SRC, files, seconds=3)
        last = O.alone(SRC, [(self.file(("<table><tr><td><td>" * (L.MAX_DEPTH - 1) + page % ("<tr><td>b<td>c" * 50_000)).encode()), "a.xls")], seconds=3)
        for what, r in zip(names + ["a long table far to the right"], got.files + last.files):
            with self.subTest(what):
                self.assertIn(r.flags, ("", "cut", "unreadable"))
                self.assertLess(r.seconds, 20)
        self.assertLess(max(got.mb, last.mb), runner.MAX_MEMORY / 1e6)        # where runner.py would end it
        said = dict(zip(names, got.files))
        self.assertEqual(said["a million records nobody reads"][:3], ("", 1, 1))
        self.assertEqual(said["names"][:3], ("", 1, 3))
        self.assertEqual(said["fonts"][:3], ("", 1, 3))
        self.assertEqual(said["tables in tables"][:2], ("unreadable", 0))
        self.assertEqual(said["one long text"][:3], ("cut", 1, 1))

    def test_the_memory(self):
        """700,000 looks of cells, texts whose letters look different six million times, and one text that steps back to
        its own start two billion times: far more in memory than in the file. The reader ends it by itself, before
        runner.py would have to."""
        whole = workbook([Sheet("One", ROWS)])
        at = whole.index(b"\xfc\0")
        runs = b"".join(rec(0x3C if i else 0xFC, (b"" if i else struct.pack("<LL", 90, 90)) + struct.pack("<HBH", 3, 8, 65535) + b"abc" +
                            bytes(4 * 65535)) for i in range(90))
        back = rec(0xFC, struct.pack("<LLHBl", 0x7FFFFFFF, 0x7FFFFFFF, 1, 4, -8) + b"abcd")
        for data in (workbook([Sheet("One", ROWS)], before=rec(0xE0, bytes(20)) * 700_000), whole[:at] + runs + whole[at:],
                     whole[:at] + back + whole[at:]):
            got = O.alone(SRC, [(self.file(O.container({"Workbook": data}, big=True)), "a.xls")])
            self.assertEqual(got.files[0].flags, "unreadable")
            self.assertGreater(got.mb, 290)              # so that was what ended it
            self.assertLess(got.mb, runner.MAX_MEMORY / 1e6)

    def test_a_container_that_lies(self):
        """Circles in its tables, sizes of four billion, and lists that begin nowhere: an answer, at once, in little memory."""
        books = {False: O.container({"Workbook": workbook([Sheet("One", [["a", i] for i in range(3000)])]), "x": b"y" * 900}),
                 True: O.container({"Workbook": workbook([Sheet("One", [["a", i] for i in range(9000)])])}, big=True)}
        names, files = [], []
        for big, whole in books.items():
            size = 4096 if big else 512
            table = (struct.unpack_from("<L", whole, 76)[0] + 1) * size
            folders = (struct.unpack_from("<L", whole, 48)[0] + 1) * size
            first, = struct.unpack_from("<L", whole, folders + 128 + 116)
            changes = {"a stream that goes round": [(table + 4 * (first + 1), first)], "a stream that is its own next": [(table + 4 * first, first)],
                       "every sector's next is the first": [(table + 4 * i, first) for i in range(first, first + 20)],
                       "a folder list that goes round": [(table + folders // size * 4 - 4, folders // size - 1)],
                       "a stream of 4 GB": [(folders + 128 + 120, 0xFFFFFFFF)], "a stream of 2 GB that goes round":
                       [(folders + 128 + 120, 0x7FFFFFFF), (table + 4 * (first + 1), first)],
                       "a stream of 2^63 bytes": [(folders + 128 + 120, 0), (folders + 128 + 124, 0x7FFFFFFF)],
                       "small streams of 4 GB": [(folders + 120, 0xFFFFFFFF)], "a stream that begins nowhere": [(folders + 128 + 116, 0x7FFFFFF0)],
                       "four billion tables": [(44, 0xFFFFFFFF)], "a table that is another": [(76, first)], "a table outside": [(76, 0x00FFFFFF)],
                       "four billion small tables": [(64, 0xFFFFFFFF)], "small tables that go round": [(60, first), (table + 4 * first, first)],
                       "four billion lists": [(72, 0xFFFFFFFF)], "a list that is its own next": [(68, 0), (72, 3)],
                       "a list of folders that is one of the stream": [(48, first)], "a name that points to itself": [(folders + 128 + 72, 1)],
                       "names in a circle": [(folders + 128 + 68, 1), (folders + 128 + 76, 1)], "sectors of 2^31": [(30, 31 | 6 << 16)],
                       "sectors of one byte": [(30, 6 << 16)], "small sectors of 2^16": [(30, 9 | 16 << 16)],
                       "a limit of 4 GB": [(56, 0xFFFFFFFF)], "no limit": [(56, 0)]}
            for what, spots in changes.items():
                data = bytearray(whole)
                for at, value in spots:
                    struct.pack_into("<L", data, at, value & 0xFFFFFFFF)
                names.append((what, big))
                files.append((self.file(bytes(data)), "a.xls"))
        got = O.alone(SRC, files)
        for what, r in zip(names, got.files):
            with self.subTest(what):
                self.assertIn(r.flags, ("", "cut", "unreadable"))
                self.assertLess(r.seconds, 5)
        self.assertLess(got.mb, 150)
        said = {what: r.flags for (what, big), r in zip(names, got.files) if not big}
        for what in ("a stream of 4 GB", "a stream of 2 GB that goes round", "small streams of 4 GB", "four billion tables", "sectors of 2^31",
                     "four billion small tables", "four billion lists", "small sectors of 2^16"):
            self.assertEqual(said[what], "unreadable", what)

    def test_three_thousand_broken_ones_of_each(self):
        """Cut short, with other bytes or with zeros: each ends with an answer."""
        dice = random.Random(18)
        full = [Sheet("One", [["a", 1, 2.5, True, Error("#N/A"), Formula("x"), Styled(46023, 1)], ["b" * 300, letters(0x3B1, 20)]] * 6),
                Sheet("Two", [["c", i] for i in range(40)], "hidden")]
        page = "<html><meta charset=utf-8><title>x</title><table><tr><td rowspan=2>a<td>b</tr><tr><td colspan=3>c&amp;d<br>e</table><!-- x --><p>f</html>"
        for what, whole in (("2003", O.container({"Workbook": workbook(full, (14,)), "\x05SummaryInformation": O.summary("Garden")})),
                            ("95", O.container({"Book": workbook([Sheet("One", ROWS)] * 2, page=1252)})), ("a page", page.encode())):
            files = [(self.file(O.broken(whole, dice, i)), "a.xls") for i in range(3000)]
            got = O.alone(SRC, files)
            flags = [r.flags for r in got.files]
            self.assertEqual(len(flags), 3000)
            self.assertEqual(set(flags) - {"", "cut", "unreadable", "locked"}, set(), what)
            self.assertLess(max(r.seconds for r in got.files), 10, what)
            self.assertLess(got.mb, 150, what)
            if what != "a page":
                self.assertGreater(flags.count("unreadable"), 300, what)
                self.assertGreater(flags.count(""), 300, what)
            for path, _name in files:
                os.unlink(path)


if __name__ == "__main__":
    unittest.main()
