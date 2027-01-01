"""test_s_reader_sheets.py: the cells of spreadsheets and CSV files (readers/sheets.py).

    scripts/run-tests.sh test_s_reader_sheets
"""
from __future__ import annotations

import io
import os
import re
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from _harness import SRC, require_temp_home, temp_tree
_T = temp_tree("ls-sheets-")
require_temp_home("test_s_reader_sheets")

from _sheet_files import MAIN, ODF, Raw, Sheet, cell, ods, ods_cell, ods_row, xlsx  # noqa: E402
from _zip_parts import Part, write  # noqa: E402

from hayfind.readers import child, kinds, sheets as S, tables_guard  # noqa: E402

DOCTYPE = b'<!DOCTYPE a [<!ENTITY b "tellingword">]>'
XML = b'<?xml version="1.0"?>'


class Case(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="ls-sheets-")
        self.n = 0
        p = mock.patch.object(tables_guard, "clean", lambda name, tables: tables)      # test_s_tables_guard.py's
        p.start()
        self.addCleanup(p.stop)

    def path(self, ending):
        self.n += 1
        return os.path.join(self.dir, "%d%s" % (self.n, ending))

    def through(self, path, name=""):
        """The Record as the main process gets it."""
        out = io.BytesIO()
        child.write(out, S.read(path, name), name)
        return child.read_record(out.getvalue())

    def xlsx(self, sheets, **more):
        path = self.path(".xlsx")
        xlsx(path, sheets, **more)
        return self.through(path)

    def ods(self, sheets, **more):
        path = self.path(".ods")
        ods(path, sheets, **more)
        return self.through(path)

    def csv(self, data, ending=".csv"):
        path = self.path(ending)
        with open(path, "wb") as f:
            f.write(data if isinstance(data, bytes) else data.encode("utf-8"))
        return self.through(path)

    def rows(self, record, n=0):
        return [(no, list(cells)) for no, cells in record.parts[n].rows]

    def cells(self, record):
        return [c for _no, cells in self.rows(record) for c in cells]

    def name_only(self, record, flag="unreadable"):
        self.assertEqual((record.flags, record.parts, record.title), ((flag,), (), ""))


class TestOnlyWithTheGuard(Case):
    def test_tables_stay_off_until_the_guard_is_ready(self):
        """This module's being there turns nothing on by itself."""
        for ending in (".xlsx", ".xlsm", ".ods", ".csv", ".tsv"):
            with mock.patch.object(tables_guard, "READY", False):
                self.assertIsNone(kinds.kind_of("a" + ending), ending)
            with mock.patch.object(tables_guard, "READY", True):
                self.assertEqual(kinds.kind_of("a" + ending).module, "sheets", ending)

    def test_it_starts_without_the_home(self):
        code = ("import sys; sys.path.insert(0, sys.argv[1])\nimport hayfind.readers.sheets\n"
                "print(' '.join(sorted(m for m in sys.modules if m.startswith('hayfind.'))))")
        got = subprocess.run([sys.executable, "-I", "-S", "-B", "-c", code, str(SRC)], check=True, timeout=60, env={},
                             stdout=subprocess.PIPE, universal_newlines=True).stdout.split()
        self.assertEqual([m.split(".")[-1] for m in got],
                         ["cuts", "readers", "charset", "child", "kinds", "sheets", "unpack", "xml_parts"])


class TestValues(unittest.TestCase):
    def test_numbers(self):
        for v, want in (("40", "40"), ("40.0", "40"), ("0.1", "0.1"), ("0.30000000000000004", "0.3"), ("-7", "-7"),
                        ("1E3", "1000"), ("1e+20", "1e+20"), ("123456789012345", "123456789012345"), ("x", "x"),
                        ("nan", "nan"), ("1e999", "1e999"), ("9" * 500, "9" * 500)):
            self.assertEqual(S.number(v), want)

    def test_what_a_format_shows(self):
        for code, want in (("yyyy-mm-dd", "d"), ("d. mmmm", "d"), ("mmm-yy", "d"), ("hh:mm", "t"), ("mm:ss.0", "t"),
                           ("dd/mm/yyyy hh:mm", "dt"), ("[h]:mm", "[h]"), ("[mm]:ss", "[m]"), ("[s]", "[s]"),
                           ("0.00", None), ("General", None), ("[Red]0.00", None), ('0 "days"', None),
                           ("#,##0 \\d", None), ("0;[Red]-0;d", None), ("[$-409]d/m/yyyy;@", "d"),
                           ("[$-F400]h:mm:ss", "t"), ("_-* #,##0.00_h", None), ("m", None)):
            self.assertEqual(S.format_kind(code), want, code)

    def test_days_in_both_calendars(self):
        for v, kind, old, want in (
                ("46023", "d", False, "2026-01-01"), ("44561", "d", True, "2026-01-01"),
                ("1", "d", False, "1900-01-01"),
                ("59", "d", False, "1900-02-28"), ("61", "d", False, "1900-03-01"), ("0", "d", True, "1904-01-01"),
                ("46023.396", "dt", False, "2026-01-01 09:30:14"), ("46023.5", "dt", False, "2026-01-01 12:00"),
                ("46023.99999999", "dt", False, "2026-01-02 00:00"), ("0.3125", "t", False, "07:30"),
                ("-1", "d", False, "-1"), ("1e12", "d", False, "1000000000000"), ("2958465", "d", True, "2958465"),
                ("soon", "d", False, "soon"), ("46023", None, False, "46023")):
            self.assertEqual(S.from_serial(v, kind, old), want, (v, kind, old))

    def test_a_duration_goes_on_past_a_day(self):
        for v, kind, want in (("1.3125", "[h]", "31:30"), ("0.5", "[h]", "12:00"), ("-0.0625", "[h]", "-1:30"),
                              ("0.0625", "[m]", "90:00"), ("0.001", "[s]", "86"), ("100", "[h]", "2400:00")):
            self.assertEqual(S.from_serial(v, kind), want)

    def test_dates_and_times_that_are_written_out(self):
        for v, want in (("2026-03-14", "2026-03-14"), ("2026-03-14T00:00:00", "2026-03-14"),
                        ("2026-03-14T09:30:00", "2026-03-14 09:30"), ("2026-03-14T09:30:05.25Z", "2026-03-14 09:30:05"),
                        ("next week", "next week")):
            self.assertEqual(S.iso_date(v), want)
        for v, want in (("PT31H30M00S", "31:30"), ("PT09H05M07.5S", "09:05:07"), ("-PT1H", "-01:00"),
                        ("P2DT1H", "49:00"), ("a while", "a while")):
            self.assertEqual(S.iso_span(v), want)


class TestXlsx(Case):
    def test_cells_of_every_kind(self):
        row = ["rake", 40, 2.5, True, False, cell(7, formula="3+4"), cell("a & b", "str", formula='"a"&"b"'),
               cell("#DIV/0!", "e"), cell(" in <line> ", "inlineStr"), cell("2026-03-14T00:00:00", "d")]
        got = self.xlsx([Sheet("Orders", [row])], title="Garden orders")
        self.assertEqual(self.rows(got), [(1, ["rake", "40", "2.5", "TRUE", "FALSE", "7", "a & b", "#DIV/0!",
                                               "in <line>", "2026-03-14"])])
        self.assertEqual((got.title, got.flags), ("Garden orders", ()))
        self.assertEqual(got.parts[0][:5], ("sheet", 1, "Orders", False, got.parts[0].rows))

    def test_dates_by_their_format(self):
        row = [cell(46023.3125, style=i) for i in range(8)] + [cell(1.3125, style=i) for i in (5, 6)]
        for old, day, time in ((False, "2026-01-01", "07:30"), (True, "2030-01-02", "07:30")):
            got = self.xlsx([Sheet("S", [row])], formats=(14, 20, 22, "0.00", "[h]:mm", 46, "d mmm"), from_1904=old)
            self.assertEqual(self.cells(got)[:4], ["46023.3125", day, time, day + " " + time])
            self.assertEqual(self.cells(got)[4:], ["46023.3125", "1104559:30", "1104559:30", day, "31:30", "31:30"])

    def test_the_built_in_formats_for_thai(self):
        day, time, hours, plain = "2026-01-01", "07:30", "1104559:30", "46023.3125"
        want = {**dict.fromkeys((71, 72, 73, 74, 81), day), **dict.fromkeys((75, 76, 78, 80), time),
                77: day + " " + time, 79: hours, **dict.fromkeys((*range(59, 63), *range(67, 71)), plain)}
        formats = sorted(want)
        row = [cell(46023.3125, style=i) for i in range(1, len(formats) + 1)]
        self.assertEqual(dict(zip(formats, self.cells(self.xlsx([Sheet("S", [row])], formats=formats)))), want)

    def test_texts_made_of_runs(self):
        got = self.xlsx([Sheet("S", [[cell(i, "s") for i in range(5)]])], strings=(
            '<si><r><t>water</t></r><r><rPr><b/></rPr><t xml:space="preserve"> can</t></r></si>'
            "<si><t>rake</t><rPh sb='0' eb='1'><t>sound</t></rPh><phoneticPr/></si><si/>"
            "<si><t>two_x000A_lines</t></si><si><t>a_x005F_x0041_b</t></si>"))
        self.assertEqual(self.cells(got), ["water can", "rake", "", "two\nlines", "a_x0041_b"])

    def test_every_worksheet_and_no_other(self):
        got = self.xlsx([Sheet("One", [["a"]]), Sheet("Chart", [["b"]], kind="chartsheet"),
                         Sheet("Old", [["c"]], "hidden"), Sheet("Deep", [["d"]], "veryHidden"), Sheet("Empty")])
        self.assertEqual([(p.no, p.label, p.hidden, len(p.rows)) for p in got.parts],
                         [(1, "One", False, 1), (3, "Old", True, 1), (4, "Deep", True, 1), (5, "Empty", False, 0)])
        self.assertEqual(got.flags, ())

    def test_cells_keep_their_column_and_rows_their_number(self):
        got = self.xlsx([Sheet("S", [(3, [None, "b", None, "d"]), (7, ["a"]), Raw('<row><c t="str"><v>e</v></c></row>'),
                                     Raw('<row r="2"><c r="B2"/><c><v>1</v></c></row>'), (20, [None]), (40, ["z"])])])
        self.assertEqual(self.rows(got), [(3, ["", "b", "", "d"]), (7, ["a"]), (8, ["e"]), (9, ["", "", "1"]),
                                          (40, ["z"])])

    def test_two_cells_in_one_place_both_stay(self):
        got = self.xlsx([Sheet("S", [[cell("a", "str", ref="A1"), cell("b", "str", ref="A1")]])])
        self.assertEqual(self.cells(got), ["a", "b"])

    def test_a_sheet_that_cant_be_read_leaves_the_others(self):
        part = "xl/worksheets/sheet1.xml"
        half = b'<worksheet xmlns="%s"><sheetData><row r="1"><c><v>1</v></c></row><row r="2"><c>' % MAIN.encode()
        for data, rows in ((None, 0), (half, 1), (half + b"<c/></c></row></sheetData></worksheet>", 1)):
            got = self.xlsx([Sheet("One", [["a"]]), Sheet("Two", [["b"]])], change={part: data})
            self.assertEqual([(len(p.rows), p.cut) for p in got.parts], [(rows, True), (1, False)])
            self.assertEqual(got.flags, ("cut",))

    def test_a_string_that_isnt_there_is_a_loss(self):
        got = self.xlsx([Sheet("S", [[cell(9, "s"), cell("x", "s"), 5]])])
        self.assertEqual((self.cells(got), got.flags), (["", "", "5"], ("cut",)))
        for part in ("xl/sharedStrings.xml", "xl/styles.xml"):
            got = self.xlsx([Sheet("S", [["rake", 5]])], change={part: b"<broken"})
            self.assertEqual((self.cells(got)[1], got.flags), ("5", ("cut",)), part)

    def test_more_strings_than_are_kept(self):
        with mock.patch.object(S, "MAX_STRINGS", 9):
            got = self.xlsx([Sheet("S", [["abcd", "efgh", "ijkl", 5]])])
        self.assertEqual((self.cells(got), got.flags), (["abcd", "efgh", "", "5"], ("cut",)))

    def test_another_document_under_this_ending(self):
        text = MAIN.replace("spreadsheetml", "wordprocessingml")
        self.name_only(self.xlsx([Sheet("S", [["a"]])], change={
            "xl/workbook.xml": ('<w:document xmlns:w="%s"/>' % text).encode()}))


class TestOds(Case):
    def test_cells_of_every_kind(self):
        row = ["rake", ods_cell("1.234,50 EUR", "currency", "1234.5"), ods_cell("12 %", "percentage", "0.12"),
               ods_cell("14.03.26", "date", "2026-03-14"), ods_cell("7:30", "time", "PT31H30M00S"),
               ods_cell("WAHR", "boolean", "true"), ods_cell("40", "float", "40"), ods_cell("Err:502", "string")]
        got = self.ods([Sheet("Orders", [row]), Sheet("Old", [["pot"]], "hidden")], title="Garden orders")
        self.assertEqual(self.rows(got), [(1, ["rake", "1234.5", "0.12", "2026-03-14", "31:30", "TRUE", "40",
                                               "Err:502"])])
        self.assertEqual([(p.no, p.label, p.hidden) for p in got.parts], [(1, "Orders", False), (2, "Old", True)])
        self.assertEqual((got.title, got.flags), ("Garden orders", ()))

    def test_a_cells_paragraphs_and_what_isnt_its_text(self):
        inner = ("<office:annotation><text:p>a remark</text:p></office:annotation><text:p>two<text:s/>words\n  "
                 "<text:span>here</text:span></text:p><text:p/><text:p>next<text:line-break/>last</text:p>")
        self.assertEqual(self.cells(self.ods([Sheet("S", [[ods_cell(inner=inner)]])])),
                         ["two words here\n\nnext\nlast"])

    def test_repeats(self):
        got = self.ods([Sheet("S", [
            ods_row([ods_cell(kind=None, repeat=3), "a", ods_cell("b", repeat=2), ods_cell("c", covered=True)]),
            ods_row([ods_cell(kind=None, repeat=16384)], repeat=5), ods_row(["d"], repeat=2),
            ods_row([ods_cell(kind=None, repeat="1000000000")], repeat="1000000000")])])
        self.assertEqual(self.rows(got), [(1, ["", "", "", "a", "b", "b", "c"]), (7, ["d"]), (8, ["d"])])
        self.assertEqual(got.flags, ())

    def test_a_filled_repeat_stops_at_the_limit(self):
        path = self.path(".ods")
        ods(path, [Sheet("S", [ods_row([ods_cell("pot", repeat="1000000000")], repeat="1000000000")])])
        got = S.read(path)                               # child.write would cut it as well
        self.assertTrue(got.parts[0].cut)
        self.assertEqual(self.through(path).flags, ("cut",))
        self.assertLessEqual(sum(len(c) for c in self.cells(got)), child.MAX_TEXT)
        self.assertLessEqual(len(got.parts[0].rows[0][1]), child.MAX_CELLS)

    def test_a_filled_repeat_of_rows_alone(self):
        got = self.ods([Sheet("S", [ods_row(["pot"], repeat="1000000000")])])
        self.assertEqual(got.flags, ("cut",))
        self.assertLessEqual(sum(len(c) for c in self.cells(got)), child.MAX_TEXT)
        self.assertLessEqual(len(got.parts[0].rows[0][1]), child.MAX_CELLS)

    def test_a_password(self):
        self.name_only(self.ods([Sheet("S", [["a"]])], change={"META-INF/manifest.xml": (
            '<manifest:manifest %s><manifest:file-entry><manifest:encryption-data/></manifest:file-entry>'
            "</manifest:manifest>" % ODF).encode()}), "locked")

    def test_a_file_that_ends_in_the_middle(self):
        path = self.path(".ods")
        text = ("<office:document-content %s><office:body><office:spreadsheet><table:table table:name='S'>%s"
                "<table:table-row>" % (ODF, ods_row(["rake"]))).encode()
        write(path, [Part("content.xml", text)])
        got = self.through(path)
        self.assertEqual((self.rows(got), got.flags), ([(1, ["rake"])], ("cut",)))

    def test_a_text_under_this_ending(self):
        path = self.path(".ods")
        write(path, [Part("content.xml", ("<office:document-content %s><office:body><office:text><text:p>a</text:p>"
                                          "</office:text></office:body></office:document-content>" % ODF).encode())])
        self.name_only(self.through(path))


class TestHostile(Case):
    def test_a_doctype_in_any_part(self):
        for part in ("xl/workbook.xml", "xl/sharedStrings.xml", "xl/styles.xml", "xl/worksheets/sheet2.xml",
                     "_rels/.rels", "xl/_rels/workbook.xml.rels", "docProps/core.xml"):
            self.name_only(self.xlsx([Sheet("One", [["a"]]), Sheet("Two", [["b"]])], title="T",
                                     change={part: XML + DOCTYPE + b"<a>&b;</a>"}))
        for part in ("content.xml", "meta.xml", "META-INF/manifest.xml"):
            self.name_only(self.ods([Sheet("One", [["a"]])], title="T", change={part: XML + DOCTYPE + b"<a>&b;</a>"}))

    def test_two_million_nested_tags(self):
        sheet = b'<worksheet xmlns="%s"><sheetData>' % MAIN.encode() + b"<row>" * 2_000_000
        self.name_only(self.xlsx([Sheet("S")], change={"xl/worksheets/sheet1.xml": sheet}))

    def test_cells_in_cells(self):
        for a, b in (("<table:table-row><table:table-cell>", "</table:table-cell></table:table-row>"),
                     ("<table:table table:name='T'>", "</table:table>")):
            path = self.path(".ods")
            write(path, [Part("content.xml", ("<office:document-content %s><office:body><office:spreadsheet>"
                                              "<table:table table:name='S'>%s<table:table-row>%s</table:table-row>%s"
                                              "</table:table></office:spreadsheet></office:body>"
                                              "</office:document-content>" % (
                                                  ODF, a * 5, ods_cell("rake"), b * 5)).encode())])
            self.name_only(self.through(path))

    def test_one_cell_of_30_million_characters(self):
        word = b"garden rake "
        xml = b'<worksheet xmlns="%s"><sheetData><row><c t="str"><v>%s</v></c></row></sheetData></worksheet>' % (
            MAIN.encode(), word * 2_500_000)
        got = self.xlsx([Sheet("S")], change={"xl/worksheets/sheet1.xml": xml})
        self.assertEqual(got.flags, ("cut",))
        self.assertGreater(len(self.cells(got)[0]), 1_900_000)

    def test_what_is_lost_behind_two_million_spaces(self):
        got = self.xlsx([Sheet("S", [[cell("pot" + " " * 2_100_000 + "rake", "str")]])])
        self.assertEqual((self.cells(got), got.flags), (["pot"], ("cut",)))

    def test_a_sheet_over_two_million_characters_is_cut(self):
        rows = [["%05d " % i + "x" * 994] for i in range(2_001)]
        self.assertEqual(self.xlsx([Sheet("S", rows[:1_999])]).flags, ())
        got = self.xlsx([Sheet("S", rows), Sheet("Two", [["pot"]])])
        self.assertEqual(got.flags, ("cut",))
        self.assertEqual(self.rows(got)[1_998][1][0][:5], "01998")

    def test_a_password_protected_workbook(self):
        ole = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\0" * 65_520
        for data, flag in ((ole + "EncryptedPackage".encode("utf-16-le"), "locked"), (ole, "unreadable"),
                           (b"no workbook", "unreadable"), (b"", "unreadable")):
            path = self.path(".xlsx")
            with open(path, "wb") as f:
                f.write(data)
            self.name_only(self.through(path), flag)

    def test_a_disk_that_cant_be_read_is_no_broken_file(self):
        for ending in (".xlsx", ".ods", ".csv"):
            with self.assertRaises(OSError):
                S.read(self.path(ending))

    def test_more_sheets_than_a_record_has(self):
        with mock.patch.object(S, "MAX_PARTS", 2):
            for make in (self.xlsx, self.ods):
                got = make([Sheet("S%d" % i, [["a"]]) for i in range(4)])
                self.assertEqual((len(got.parts), got.flags), (2, ("cut",)))


class TestCsv(Case):
    def test_separators(self):
        for text, want in (("Item,Price\npot,3\n", [["Item", "Price"], ["pot", "3"]]),
                           ("Item;Price\npot;3,50\ncan;4,50\n", [["Item", "Price"], ["pot", "3,50"], ["can", "4,50"]]),
                           ("Item\tPrice\npot, red\t3\n", [["Item", "Price"], ["pot, red", "3"]]),
                           ("Item|Price\npot|3\n", [["Item", "Price"], ["pot", "3"]]),
                           ("sep=;\nItem;a,b\n", [["Item", "a,b"]]),
                           ("just words\nmore\n", [["just words"], ["more"]])):
            for end in ("\n", "\r\n", "\r"):
                got = self.csv(text.replace("\n", end))
                self.assertEqual([c for _no, c in self.rows(got)], want, repr(text))
                self.assertEqual((got.parts[0][:4], got.flags), (("row", None, "", False), ()))
        self.assertEqual(self.cells(self.csv("a word\tb,c\n", ".tsv")), ["a word", "b,c"])

    def test_quotes(self):
        got = self.csv('Name,Note\n"Rake, small","one\ntwo ""and"" three"\n"",x\n"5" nails,6" pipe\n')
        self.assertEqual(self.rows(got), [(1, ["Name", "Note"]), (2, ["Rake, small", 'one\ntwo "and" three']),
                                          (3, ["", "x"]), (4, ["5 nails", '6" pipe'])])

    def test_a_quote_that_never_closes_costs_no_row(self):
        got = self.csv('Name,Note\n"rake,3\npot,4\ncan,5\n')
        self.assertEqual(self.rows(got)[1:], [(2, ['"rake', "3"]), (3, ["pot", "4"]), (4, ["can", "5"])])
        got = self.csv('Name,Note\n"rake,3\npot,4\ncan,"5"\n')
        self.assertEqual(self.rows(got)[1:], [(2, ['"rake', "3"]), (3, ["pot", "4"]), (4, ["can", "5"])])

    def test_empty_rows_count(self):
        self.assertEqual(self.rows(self.csv("\n\na,b\n\n,,\nc,d\n")), [(3, ["a", "b"]), (6, ["c", "d"])])
        self.assertEqual(self.rows(self.csv("sep=,\na,b\n")), [(2, ["a", "b"])])
        for nothing in ("", "\n\n", ",,,\n"):
            self.assertEqual((self.csv(nothing).parts, self.csv(nothing).flags), ((), ()))

    def test_a_zero_byte_and_a_long_field(self):
        got = self.csv(b"A,B\nx\0y,1\nrake," + b"z" * 140_000 + b"\nlast,2\n")
        self.assertEqual([c[0] for _no, c in self.rows(got)], ["A", "x y", "rake", "last"])
        self.assertEqual((len(self.rows(got)[2][1][1]), got.flags), (140_000, ()))

    def test_no_text_at_all(self):
        for data in (b"PK\3\4" + b"a" * 99, b"%PDF-1.4\n", bytes(range(32)) * 40):
            self.name_only(self.csv(data))

    def test_more_than_is_read(self):
        with mock.patch.object(S, "MAX_CSV", 16):
            got = self.csv("Größe\n12\nab cäö,3\n")
            self.assertEqual((self.cells(got)[:3], got.flags), (["Größe", "12", "ab"], ("cut",)))

    def test_more_columns_than_a_row_has(self):
        for quote in ("", '"a"'):
            got = self.csv(quote + "x," * child.MAX_CELLS + "last\n")
            self.assertEqual((len(self.cells(got)), got.flags), (child.MAX_CELLS, ("cut",)))
            self.assertEqual(self.csv(quote + "x," + "," * child.MAX_CELLS + "\ny,z\n").flags, ())

    def test_in_the_character_sets_of_six_languages(self):
        for name, head, item in (("cp874", "\u0e27\u0e31\u0e19\u0e17\u0e35\u0e48;\u0e23\u0e32\u0e22\u0e01\u0e32\u0e23;\u0e22\u0e2d\u0e14",
                                  "\u0e04\u0e23\u0e32\u0e14"),
                                 ("cp1250", "Dátum;Megnevezés;Összeg", "Fűrész"),
                                 ("cp1250", "Data;Narzędzie;Kwota", "Łopata"),
                                 ("cp1252", "Fecha;Artículo;Importe", "Podadora pequeña"),
                                 ("cp1252", "Datum;Gerät;Betrag", "Gießkanne"),
                                 ("mac_roman", "Date;Libellé;Montant", "Râteau")):
            text = head + "\n" + "".join("2026-01-%02d;%s;%d,50\n" % (i, item, i) for i in range(1, 13))
            for charset in (name, "utf-8", "utf-8-sig", "utf-16", "utf-16-le", "utf-16-be"):
                got = self.rows(self.csv(text.encode(charset)))
                self.assertEqual(got[0], (1, head.split(";")), (item, charset))
                self.assertEqual(got[12], (13, ["2026-01-12", item, "12,50"]), (item, charset))


class TestMemory(Case):
    def test_100_000_rows_in_under_100_mb(self):
        rows = Raw("".join('<row r="%d"><c t="s"><v>%d</v></c><c><v>%d</v></c></row>' % (i, i - 1, i)
                           for i in range(1, 100_001)))
        path = self.path(".xlsx")
        xlsx(path, [Sheet("S", [rows])], strings="".join("<si><t>rake %d</t></si>" % i for i in range(100_000)))
        code = ("import resource, sys; sys.path.insert(0, sys.argv[1])\nfrom hayfind.readers import sheets\n"
                "r = sheets.read(sys.argv[2])\n"
                "print(len(r.parts[0].rows), r.flags, resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)")
        got = subprocess.run([sys.executable, "-I", "-S", "-B", "-c", code, str(SRC), path], check=True, timeout=120,
                             stdout=subprocess.PIPE, universal_newlines=True).stdout
        self.assertTrue(got.startswith("100000 () "), got)
        self.assertLess(int(re.search(r"\d+$", got.strip()).group()), 100_000_000)


if __name__ == "__main__":
    unittest.main()
