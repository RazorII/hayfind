"""test_s_reader_rows.py: which rows of a table get an entry of their own, and the windows of the rest
(readers/sheets.py, entries).

    scripts/run-tests.sh test_s_reader_rows
"""
from __future__ import annotations

import time
import unittest

from _harness import require_temp_home, temp_tree
_T = temp_tree("ls-rows-")
require_temp_home("test_s_reader_rows")

from hayfind import common  # noqa: E402
from hayfind.readers import sheets as S  # noqa: E402
from hayfind.readers.child import Part  # noqa: E402

HEAD = ["Order", "Item", "Amount"]


def rows(cells, start=1):
    return [(i, [str(c) for c in row]) for i, row in enumerate(cells, start) if row]


def orders(n):
    return [["ORD-%04d" % i, "clay pot", i] for i in range(1, n + 1)]


def sheet(cells, label="Orders", hidden=False, no=1):
    return Part("sheet", no, label, hidden, rows(cells))


class Case(unittest.TestCase):
    def entries(self, *parts, **more):
        got = list(S.entries(parts, **more))
        for e in got:
            self.assertLessEqual(len(e.text), S.WINDOW)
            self.assertLessEqual(e.first, e.last)
        return got

    def own(self, cells, **more):
        return [e for e in self.entries(sheet(cells), **more) if e.own]


class TestRecords(Case):
    def test_a_window_is_as_long_as_everywhere(self):
        self.assertEqual((S.WINDOW, S.OVERLAP), (common.WINDOW, common.OVERLAP))

    def test_a_row_is_an_entry_with_its_place(self):
        got = self.entries(sheet([["Garden orders 2026"], [], HEAD] + orders(12), hidden=True, no=4))
        self.assertEqual(got[0], ("Orders\nGarden orders 2026\nOrder | Item | Amount", "sheet", "Orders", 1, 3, 4, True,
                                  False))
        self.assertEqual(got[1], ("Orders\nOrder: ORD-0001 | Item: clay pot | Amount: 1", "sheet", "Orders", 4, 4, 4,
                                  True, True))
        self.assertEqual([(e.first, e.last, e.own) for e in got[1:]], [(i, i, True) for i in range(4, 16)])

    def test_a_csv_file_has_no_name_in_its_entries(self):
        got = self.entries(Part("row", None, "", False, rows([HEAD] + orders(10))))
        self.assertEqual(got[1], ("Order: ORD-0001 | Item: clay pot | Amount: 1", "row", "", 2, 2, None, False, True))

    def test_ten_rows_under_the_header(self):
        self.assertEqual(len(self.own([HEAD] + orders(10))), 10)
        self.assertEqual(len(self.own([HEAD] + orders(9))), 0)
        self.assertEqual(len(self.own([HEAD] + orders(9) + [[" "]])), 0)

    def test_a_header_in_the_first_ten_rows(self):
        self.assertEqual(len(self.own([["note"]] * 9 + [HEAD] + orders(10))), 10)
        self.assertEqual(len(self.own([["note"]] * 10 + [HEAD] + orders(10))), 0)

    def test_nine_of_ten_rows_fit(self):
        for odd in ([["a remark"]], [["1", "2", "3", "too wide"]]):
            self.assertEqual(len(self.own([HEAD] + orders(18) + odd * 2)), 20)
            self.assertEqual(len(self.own([HEAD] + orders(17) + odd * 3)), 0)

    def test_what_is_no_header(self):
        for head in (["Order", "7", "Amount"], ["Order"], ["Order", "2026-01-02", "x"], ["a", "a", "a"],
                     ["Total", "EUR 1,200.50"], ["a", "b", "b", "b", "b"], ["Sum", "12 %", "x"], ["Sum", "3:30 pm"]):
            self.assertEqual(len(self.own([head] + [["1"] * len(head)] * 12)), 0, head)
        for head in (["Name", "Amount", "Amount"], ["Q1", "Q2"], ["1st half", "2nd half"],
                     ["\u0e27\u0e31\u0e19\u0e17\u0e35\u0e48", "\u0e22\u0e2d\u0e14"]):
            self.assertEqual(len(self.own([head] + [["1"] * len(head)] * 12)), 12, head)

    def test_names_that_stand_twice_and_cells_that_are_empty(self):
        got = self.own([["Name", "", "Amount", "Amount"]] + [["pot", "x", "", 4]] * 10)
        self.assertEqual(got[0].text, "Orders\nName: pot | x | Amount: 4")

    def test_line_breaks_in_a_cell(self):
        got = self.own([HEAD] + [["1", "a\nb  c", "2"]] * 10)
        self.assertEqual(got[0].text, "Orders\nOrder: 1 | Item: a b c | Amount: 2")


class TestTheLimit(Case):
    def test_row_2_001_goes_into_a_window(self):
        got = self.entries(sheet([HEAD] + orders(2_060)))
        own = [e for e in got if e.own]
        self.assertEqual((len(own), own[-1].last), (2_000, 2_001))
        rest = got[2_001:]
        self.assertEqual((rest[0].first, rest[-1].last), (2_002, 2_061))
        self.assertTrue(rest[0].text.startswith("Orders\nOrder | Item | Amount\nORD-2001 | clay pot | 2001\n"))

    def test_the_limit_counts_over_all_sheets(self):
        got = self.entries(sheet([HEAD] + orders(12)), sheet([HEAD] + orders(12), "Two", no=2), own=15)
        self.assertEqual([(e.name, e.first, e.last) for e in got if not e.own],
                         [("Orders", 1, 1), ("Two", 1, 1), ("Two", 5, 13)])
        self.assertEqual(len(self.own([HEAD] + orders(12), own=0)), 0)
        self.assertEqual(len(self.entries(sheet([HEAD] + orders(12)), own=0)), 1)


class TestWindows(Case):
    def test_whole_rows_with_the_header_and_their_place(self):
        cells = [["Plan"], HEAD] + [["ORD-%04d" % i, "x" * 200, ""] for i in range(9)] + [["the end " * 20]] * 60
        got = self.entries(sheet(cells))
        self.assertFalse(any(e.own for e in got))
        self.assertGreater(len(got), 3)
        self.assertEqual((got[0].first, got[-1].last), (1, len(cells)))
        self.assertTrue(got[0].text.startswith("Orders\nPlan\nOrder | Item | Amount\nORD-0000"))
        for a, b in zip(got, got[1:]):
            self.assertEqual(b.first, a.last + 1)
            self.assertTrue(b.text.startswith("Orders\nOrder | Item | Amount\n"))
            self.assertEqual(len(b.text.split("\n")), 2 + b.last - b.first + 1)

    def test_a_row_longer_than_a_window(self):
        long = " ".join("w%05d" % i for i in range(3_000))
        for cells, own in (([["pot"], [long, "7"], ["rake"]], False), ([HEAD] + orders(9) + [["1", long, "2"]], True)):
            got = self.entries(sheet(cells))
            of_it = [e for e in got if "w01500" in e.text or "w00000" in e.text or "w02999" in e.text]
            no = 2 if not own else 11
            self.assertEqual({(e.first, e.last, e.own) for e in of_it}, {(no, no, own)})
            text = "".join(e.text for e in got)
            self.assertEqual([w for w in long.split() if w not in text], [])
            self.assertEqual(got[-1].last, 3 if not own else 11)

    def test_a_long_header(self):
        for n in (2_800, 10_000):
            names = [" ".join("%s%04d" % (c, i) for i in range(n // 18)) for c in "abc"]
            for size, windows in ((12, 0), (3, 1)):
                got = self.entries(sheet([names] + orders(size)))
                text = "\n".join(e.text for e in got)
                self.assertEqual([w for x in names for w in x.split() if w not in text], [])
                last = got[-1].text
                if n > S.WINDOW or not windows:
                    self.assertLess(len(last), 700)
                self.assertIn("ORD-%04d" % size, last)
                self.assertIn("a0000", last)
                if not windows:
                    self.assertTrue(all(x in last for x in ("a0000", "b0000", "c0000")))

    def test_a_cell_of_4_million_characters(self):
        got = self.entries(sheet([["pot"], ["ä" * 4_200_000], ["rake"]]))
        self.assertGreater(len(got), 1_400)
        self.assertEqual({(e.first, e.last) for e in got[1:-1]}, {(2, 2)})

    def test_a_row_far_to_the_right(self):
        got = self.entries(sheet([["a", "", "b"], [""] * 16_000 + ["rake"], ["c"]]))
        self.assertEqual(len(got), 1)
        self.assertTrue(got[0].text.startswith("Orders\na |  | b\n"))
        self.assertIn("rake", got[0].text)
        self.assertLess(len(got[0].text), 100)

    def test_nothing(self):
        self.assertEqual(self.entries(sheet([]), sheet([[" "]]), Part("page", 1, "", False, None, ["a"])), [])

    def test_no_piece_holds_only_what_the_one_before_has(self):
        for n in list(range(2_900, 3_100)) + list(range(5_300, 5_800)):
            got = [e.text[7:] for e in self.entries(sheet([["x" * n]]))]
            self.assertEqual(sum(map(len, got)), n + S.OVERLAP * (len(got) - 1))
            self.assertTrue(len(got) == 1 or len(got[-1]) > S.OVERLAP, n)

    def test_many_rows_take_no_time(self):
        t = time.monotonic()
        self.entries(sheet([["pot", "3"]] * 200_000))
        self.assertLess(time.monotonic() - t, 20)


if __name__ == "__main__":
    unittest.main()
