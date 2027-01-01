"""test_s_reader_record.py: the record a reader's process hands back (readers/child.py), and who may write a table.

    scripts/run-tests.sh test_s_reader_record

The writer puts every table through tables_guard and cuts to the limits. The checker takes nothing else than what the
head of child.py says, whatever the child printed, and says Broken for all of it.
"""
from __future__ import annotations

import io
import json
import random
import subprocess
import sys
import tracemalloc
import unittest
from unittest import mock

from _harness import SRC, require_temp_home, temp_tree
_T = temp_tree("ls-record-")
require_temp_home("test_s_reader_record")

import _reader_process as RP  # noqa: E402

from hayfind.readers import child as R  # noqa: E402
from hayfind.readers import tables_guard  # noqa: E402

SHEET = R.Part("sheet", 1, "Orders", rows=[(1, ["Item", "Pieces"]), (4, ["Chair", "", "40"])])
SLIDE = R.Part("slide", 2, "Plan", True, lines=["Forty chairs", "Two tables"])


def same(_name, tables):
    return list(tables)


def written(record, name="orders.xlsx", clean=same):
    out = io.BytesIO()
    with mock.patch.object(tables_guard, "clean", clean):
        R.write(out, record, name)
    return out.getvalue()


def good(**kw):
    part = {"kind": "sheet", "no": 1, "label": "Orders", "hidden": False, "cut": False, "rows": [[1, ["a", "b"]]]}
    return dict({"v": 1, "title": "", "parts": [part], "flags": [], "left_out": 0}, **kw)


def line(r):
    return json.dumps(r, ensure_ascii=False).encode("utf-8", "surrogatepass") + b"\n"


class TestThereAndBack(unittest.TestCase):
    def test_a_record(self):
        got = R.read_record(written(R.Record("An order", [SHEET, SLIDE])))
        self.assertEqual(got, R.Record("An order", (
            R.Part("sheet", 1, "Orders", False, ((1, ("Item", "Pieces")), (4, ("Chair", "", "40"))), None, False),
            R.Part("slide", 2, "Plan", True, None, ("Forty chairs", "Two tables"), False)), (), 0))

    def test_every_kind(self):
        parts = [R.Part("row", rows=[(1, ["a"])]), R.Part("page", 3, lines=["a"]), R.Part("text", lines=["a"]),
                 R.Part("time", 0, "Speaker 1", lines=["a"]), SHEET, SLIDE]
        got = R.read_record(written(R.Record("", parts)))
        self.assertEqual({p.kind for p in got.parts}, R.KINDS)

    def test_text_is_made_fit(self):
        got = R.read_record(written(R.Record(" A\r\ntitle\0 ", [
            R.Part("sheet", 1, "a\tb" + "c" * 300, rows=[(1, ["x\0y\r\nz\ud800", "Σχέδιο 😀", "", ""]), (2, ["", ""])]),
            R.Part("text", lines=["one\ntwo", " ", ""])])))
        self.assertEqual(got.title, "A title")
        self.assertEqual(got.parts[0].label, "a")
        self.assertEqual(got.parts[0].rows, ((1, ("x y\nz ", "Σχέδιο 😀")),))
        self.assertEqual(got.parts[1].lines, ("one two",))

    def test_known_by_its_name_only(self):
        for flag in ("locked", "unreadable"):
            got = R.read_record(written(R.Record("A title", [SHEET], [flag])))
            self.assertEqual(got, R.Record("", (), (flag,), 0))


class TestAPieceAtATime(unittest.TestCase):
    """write() makes and checks its line BATCH rows at a time."""

    def test_the_same_bytes_whatever_fits_in_a_batch(self):
        rows = [(n * 2, ["a\"%d" % n, "", "\u03a3"]) for n in range(1, 12)]
        record = R.Record("An order", [R.Part("sheet", 1, "One", rows=rows, cut=True), R.Part("sheet", 2, "Two", rows=[]),
                                       R.Part("page", 3, lines=["line %d" % n for n in range(10)])], ("cut",))
        want = written(record)
        self.assertEqual(json.loads(want.decode("utf-8")), {
            "v": 1, "title": "An order", "flags": ["cut"], "left_out": 0, "parts": [
                {"kind": "sheet", "no": 1, "label": "One", "hidden": False, "cut": True, "rows": [list(x) for x in rows]},
                {"kind": "sheet", "no": 2, "label": "Two", "hidden": False, "cut": False, "rows": []},
                {"kind": "page", "no": 3, "label": "", "hidden": False, "cut": False,
                 "lines": ["line %d" % n for n in range(10)]}]})
        for batch in (1, 2, 5, 10, 11):
            with self.subTest(batch), mock.patch.object(R, "BATCH", batch):
                self.assertEqual(written(record), want)

    def test_a_readers_mistake_after_the_first_batch_writes_nothing(self):
        for rows in ([(1, ["a"]), (2, ["b"]), (2, ["c"])], [(1, ["a"]), (2, ["b"]), (3, ["c"]), (R.MAX_NO + 1, ["d"])]):
            out = io.BytesIO()
            with mock.patch.object(R, "BATCH", 2), mock.patch.object(tables_guard, "clean", same):
                with self.assertRaises(R.Broken):
                    R.write(out, R.Record("", [R.Part("row", rows=rows)]))
            self.assertEqual(out.getvalue(), b"")

    def test_it_holds_little_more_than_the_line(self):
        rows = [(n, [str(n % 1000)]) for n in range(1, 200_001)]
        tracemalloc.start()
        try:
            n = len(written(R.Record("", [R.Part("row", rows=rows)])))
            peak = tracemalloc.get_traced_memory()[1]
        finally:
            tracemalloc.stop()
        self.assertLess(peak, 3 * n + 8_000_000)         # all at once it was over 100 MB for a line of 3


class TestTablesGuard(unittest.TestCase):
    def test_no_table_leaves_without_the_check(self):
        def refuses(_name, _tables):
            raise NotImplementedError
        for part in (SHEET, R.Part("row", rows=[(1, ["a"])]),
                     R.Part("slide", 1, lines=["a", R.Table("", [(1, ["b"])])])):
            out = io.BytesIO()
            with mock.patch.object(tables_guard, "clean", refuses):
                self.assertRaises(NotImplementedError, R.write, out, R.Record("", [SLIDE, part]))
            self.assertEqual(out.getvalue(), b"")

    def test_it_sees_every_table_with_the_files_name(self):
        seen = []
        t = R.Table("", [(1, ["b", "c"])])
        written(R.Record("", [SHEET, SLIDE._replace(lines=["a", t])]), "list.xlsx",
                lambda name, tables: seen.append((name, tables)) or tables)
        self.assertEqual(seen, [("list.xlsx", [R.Table("Orders", SHEET.rows), t])])

    def test_its_answer_is_what_is_written(self):
        def clean(_name, tables):
            return [None, R.Table("Second", [(3, ["kept"])]), R.Table("", [(1, ["x", "", "y"])]), None]
        got = R.read_record(written(R.Record("", [
            SHEET._replace(label="Invented passwords"), SHEET._replace(no=2),
            SLIDE._replace(lines=["before", R.Table("", [(1, ["q"])]), "after", R.Table("", [(1, ["r"])])])]),
            clean=clean))
        self.assertEqual([(p.no, p.label, p.rows, p.lines) for p in got.parts], [
            (2, "Second", ((3, ("kept",)),), None), (2, "Plan", None, ("before", "x |  | y", "after"))])
        self.assertEqual(got.left_out, 2)

    def test_how_many_the_reader_left_out(self):
        clean = lambda _n, tables: [None] * len(tables)
        for n in (0, 1, R.MAX_NO - 1):
            self.assertEqual(R.read_record(written(R.Record("", [SHEET], left_out=n), clean=clean)).left_out, n + 1)
        for n in (-1, -2, R.MAX_NO + 1, 1 << 70, True, None, "1", 1.0):
            for flags in ((), ("unreadable",)):
                out = io.BytesIO()
                self.assertRaises(R.Broken, R.write, out, R.Record("", [SHEET], flags, n))
                self.assertEqual(out.getvalue(), b"")

    def test_an_answer_of_another_length(self):
        for answer in ([], [None, None], None):
            self.assertRaises(ValueError, written, R.Record("", [SHEET]), clean=lambda _n, _t: answer)

    def test_rows_where_lines_belong(self):
        for part in (R.Part("slide", 1, rows=[(1, ["a"])]), R.Part("sheet", 1, lines=["a"]), R.Part("text"),
                     SHEET._replace(lines=["a"])):
            self.assertRaises(ValueError, written, R.Record("", [part]))

    def test_the_stand_in_refuses_until_it_is_ready(self):
        if tables_guard.READY is not True:
            self.assertRaises(NotImplementedError, tables_guard.clean, "", [])


class TestLimits(unittest.TestCase):
    def cut(self, record, **limits):
        with mock.patch.multiple(R, **limits), mock.patch.object(R, "Budget", lambda: BUDGET(
                limits.get("MAX_TEXT", R.MAX_TEXT), limits.get("MAX_VALUES", R.MAX_VALUES))):
            return R.read_record(written(record))

    def test_text(self):
        rows = [(i, ["abcde", "fghij"]) for i in range(1, 10)]
        got = self.cut(R.Record("", [R.Part("sheet", 1, "S", rows=rows), SLIDE]), MAX_TEXT=24)
        self.assertEqual(got.parts, (R.Part("sheet", 1, "S", False, (
            (1, ("abcde", "fghij")), (2, ("abcde", "fghij")), (3, ("abc",))), None, True),))
        self.assertEqual(got.flags, ("cut",))
        got = self.cut(R.Record("", [SLIDE._replace(label="", lines=["abcde", "fghij"])]), MAX_TEXT=7)
        self.assertEqual((got.parts[0].lines, got.parts[0].cut), (("abcde", "fg"), True))

    def test_values_cells_and_parts(self):
        rows = [(i, ["a", "b", "c"]) for i in range(1, 10)]
        got = self.cut(R.Record("", [R.Part("sheet", 1, rows=rows)]), MAX_VALUES=10)
        self.assertEqual([len(r[1]) for r in got.parts[0].rows], [3, 3, 1])
        got = self.cut(R.Record("", [R.Part("sheet", 1, rows=rows[:2])]), MAX_CELLS=2)
        self.assertEqual((got.parts[0].rows, got.flags), (((1, ("a", "b")), (2, ("a", "b"))), ("cut",)))
        got = self.cut(R.Record("", [SLIDE] * 4), MAX_PARTS=3)
        self.assertEqual((len(got.parts), got.flags), (3, ("cut",)))

    def test_what_comes_after_an_exact_fit_is_marked(self):
        """The text or the values end exactly with the first row or line. Whatever comes after it, in the same part or
        in the next one, marks the file, and its own part where that is kept."""
        after = SLIDE._replace(label="", lines=["more"])
        for limits in ({"MAX_TEXT": 5}, {"MAX_VALUES": 1}):
            part = R.Part("text", lines=["abcde", "", "fghij"])
            for parts in ([part], [part, after]):
                got = self.cut(R.Record("", parts), **limits)
                self.assertEqual([(p.lines, p.cut) for p in got.parts], [(("abcde",), True)], limits)
                self.assertEqual(got.flags, ("cut",))
            got = self.cut(R.Record("", [part._replace(lines=["abcde"]), after]), **limits)
            self.assertEqual(([p.cut for p in got.parts], got.flags), ([False], ("cut",)))
        for limits in ({"MAX_TEXT": 2}, {"MAX_VALUES": 3}):
            sheet = R.Part("sheet", 1, rows=[(1, ["a", "b"]), (2, ["", ""]), (3, ["c"])])
            for parts in ([sheet], [sheet, after]):
                got = self.cut(R.Record("", parts), **limits)
                self.assertEqual([(p.rows, p.cut) for p in got.parts], [(((1, ("a", "b")),), True)], limits)
                self.assertEqual(got.flags, ("cut",))
            got = self.cut(R.Record("", [sheet._replace(rows=[(1, ["a", "b"])]), after]), **limits)
            self.assertEqual(([p.cut for p in got.parts], got.flags), ([False], ("cut",)))

    def test_only_what_holds_something_counts_as_left_out(self):
        bare = R.Part("slide", 2, lines=["", " "])
        for limits in ({"MAX_TEXT": 5}, {"MAX_VALUES": 1}, {"MAX_PARTS": 1}):
            first = R.Part("text", lines=["abcde", " ", ""])
            for after, cut in (([], False), ([bare], False), ([bare._replace(label="Costs")], True),
                               ([bare._replace(cut=True)], True), ([bare, SLIDE], True)):
                got = self.cut(R.Record("", [first] + after), **limits)
                self.assertEqual((got.parts[0].cut, got.flags), (False, ("cut",) if cut else ()), (limits, after))
            sheet = R.Part("sheet", 1, rows=[(1, ["abcde", "", ""]), (2, ["", ""])])
            empty = R.Part("sheet", 2, rows=[(1, ["", ""])])
            self.assertEqual(self.cut(R.Record("", [first, empty]), **limits).flags, ())
            got = self.cut(R.Record("", [sheet]), **({"MAX_VALUES": 2} if "MAX_VALUES" in limits else limits))
            self.assertEqual((got.parts[0].rows, got.flags), (((1, ("abcde",)),), ()))

    def test_a_name(self):
        def names(s):
            got = self.cut(R.Record(s, [SLIDE._replace(label=s, lines=["a"])]), MAX_PARTS=3)
            self.assertEqual((got.title, got.flags, got.parts[0].cut), (got.parts[0].label, (), False))
            return got.title
        most = "word " * 39 + "whole"                    # as long as a name can be
        self.assertEqual(len(most), R.MAX_LABEL)
        for s, name in ((most, most), (most + " more", most), (most + "r", most[:-6]), ("w" + most, "w" + most[:-6]),
                        ("t" * 300, "")):
            self.assertEqual(names(s), name, s)
        for label, left in (("abc", ""), ("a bc", "a"), ("ab cd", "ab")):
            got = self.cut(R.Record("", [SLIDE._replace(label=label, lines=[])]), MAX_TEXT=2)
            self.assertEqual((got.parts[0].label, got.parts[0].cut, got.flags), (left, True, ("cut",)))

    def test_a_name_of_one_long_word_is_a_loss(self):
        long = R.Part("slide", 2, "l" * 300, lines=[])
        self.assertEqual(self.cut(R.Record("", [SLIDE, long]), MAX_PARTS=1).flags, ("cut",))

    def test_the_budget_tells_a_reader_what_was_lost(self):
        """`spent` alone says nothing: only a line or row that comes back shorter does."""
        b = R.Budget(text=5, values=10)
        self.assertEqual(b.line("abcde"), ("abcde", True))
        self.assertTrue(b.spent)
        self.assertEqual((b.line(""), b.row([]), b.row(["", ""])), (("", True), ([], True), ([], True)))
        self.assertEqual((b.line("a"), b.row(["", "a"])), (("", False), ([], False)))
        self.assertEqual(R.Budget(text=2).row(["ab", "", "c"]), (["ab"], False))
        self.assertEqual(R.Budget(values=2).row(["ab", "", ""]), (["ab"], True))
        self.assertEqual(R.Budget(values=3).row(["ab", "", "c"]), (["ab"], False))

    def test_what_just_fits_isnt_cut(self):
        got = self.cut(R.Record("", [R.Part("text", lines=["abcde"])]), MAX_TEXT=5, MAX_VALUES=1)
        self.assertEqual((got.parts[0].lines, got.flags), (("abcde",), ()))

    def test_the_longest_honest_records_pass(self):
        n = R.MAX_VALUES // 1001
        for part in (R.Part("sheet", 1, rows=[(i, ["\t"] * 1000) for i in range(1, n + 1)]),
                     R.Part("text", lines=["\U0001f600" * R.MAX_TEXT]),
                     R.Part("sheet", 1, rows=[(1, ["\t\\" * (R.MAX_TEXT // 2)])])):
            got = R.read_record(written(R.Record("", [part])))
            self.assertEqual(got.flags, ())
        got = R.read_record(written(R.Record("", [R.Part("slide", i, "\t", lines=["a"]) for i in range(1, 10_001)])))
        self.assertEqual(len(got.parts), R.MAX_PARTS)


BUDGET = R.Budget


class TestHostile(unittest.TestCase):
    def broken(self, data, why=None):
        with self.assertRaises(R.Broken) as c:
            R.read_record(data)
        if why:
            self.assertIn(why, str(c.exception))

    def part(self, **kw):
        p = dict(good()["parts"][0], **kw)
        self.broken(line(good(parts=[{k: v for k, v in p.items() if v is not Ellipsis}])))

    def test_the_good_one_is_good(self):
        self.assertEqual(R.read_record(line(good())).parts[0].rows, ((1, ("a", "b")),))

    def test_the_line(self):
        for data in (b"", b"\n", line(good())[:-1], line(good()) * 2, b"\n" + line(good()), b"null\n",
                     b"[]\n", b"{}\n"):
            self.broken(data)
        self.broken(line(good()).replace(b"Orders", b"Ord\xffrs"))
        self.broken(line(good(title="\ud800")))
        self.broken(b" " * R.MAX_RECORD + line(good()), "too long")

    def test_the_record(self):
        for kw in ({"v": 2}, {"v": True}, {"v": "1"}, {"v": 1.0}, {"title": None}, {"title": "a" * 201},
                   {"title": "a\0"}, {"title": "a\x85"}, {"parts": {}}, {"parts": [7]}, {"flags": ["odd"]},
                   {"flags": [[]]},
                   {"flags": ["cut", "cut"]}, {"left_out": -1}, {"left_out": None}, {"more": 1}):
            self.broken(line(good(**kw)))
        r = good()
        del r["flags"]
        self.broken(line(r), "keys")
        self.broken(line(good()).replace(b'"title": ""', b'"title": "", "title": ""'), "twice")

    def test_a_part(self):
        for kw in ({"kind": "cell"}, {"kind": []}, {"kind": "slide"}, {"no": 0}, {"no": True}, {"no": None},
                   {"no": R.MAX_NO + 1}, {"no": -3}, {"label": 7}, {"label": "a" * 201}, {"hidden": 0}, {"cut": 1},
                   {"cut": True}, {"rows": {}}, {"rows": Ellipsis}, {"lines": []}, {"more": 1}, {"kind": "row"}):
            self.part(**kw)

    def test_rows_and_lines(self):
        for rows in ([[1]], [[1, [], []]], [["1", []]], [[1, "ab"]], [[1, [7]]], [[1, [["a"]]]], [[1, ["\x1b[2J"]]],
                     [[2, ["a"]], [2, ["a"]]], [[3, ["a"]], [2, ["a"]]], [[0, ["a"]]], [[1, [None]]],
                     [[1, ["a"] * (R.MAX_CELLS + 1)]]):
            self.part(rows=rows)
        for lines in ([7], [["a"]], "ab", [None]):
            self.part(kind="slide", rows=Ellipsis, lines=lines)

    def test_a_file_that_couldnt_be_read_has_no_text(self):
        self.broken(line(good(flags=["unreadable"])))
        self.broken(line(good(flags=["locked"], parts=[], title="a")))

    def test_too_much(self):
        self.broken(line(good(parts=[dict(good()["parts"][0], rows=[[1, ["a" * (R.MAX_TEXT // 2)] * 3]])])), "text")
        self.broken(line(good(parts=[good()["parts"][0]] * (R.MAX_PARTS + 1))))
        row = ["a"] * 16_000
        self.broken(line(good(parts=[dict(good()["parts"][0], rows=[[i, row] for i in range(1, 64)])])))

    def test_numbers(self):
        for n in (b"1e999", b"1.5", b"NaN", b"Infinity", b"-Infinity", b"99999999999999"):
            self.broken(line(good()).replace(b'"no": 1', b'"no": ' + n))
        self.broken(line(good()).replace(b'"no": 1', b'"no": ' + b"9" * 50_000), "too long")   # before it is made

    def test_no_line_takes_long(self):
        """The longest line of each shape that could cost more than its length."""
        n = R.MAX_RECORD - 200
        inside = {"digits": b"1", "a fraction": b"1.1", "exponents": b"1e1", "signs": b"-", "spaces": b" ", "commas": b",",
                  "brackets": b"[", "objects": b'{"a":', "quotes": b'"', "letters": b"a", "no UTF-8": b"\xff",
                  "words": b"true,", "keys": b'"a":1,', "strings": b'"",', "slashes": b"\\\\",
                  "slashes and quotes": b'\\\\"'}
        lines = {k: b'{"v":1,"parts":[' + b * (n // len(b)) + b"]}\n" for k, b in inside.items()}
        lines["one number"] = b'{"v":1.' + b"1" * n + b"}\n"
        for k, b in (("escapes", b"\\u0061"), ("half pairs", b"\\ud800"), ("cut escapes", b"\\ud83"),
                     ("escaped quotes", b'\\"'), ("one string", b"a"), ("escaped slashes", b"\\\\")):
            lines[k] = b'{"v":1,"title":"' + b * (n // len(b)) + b'"}\n'
        lines["many keys"] = b"{" + b",".join(b'"%d":1' % i for i in range(R.MAX_VALUES)) + b"}\n"
        took = RP.seconds(self, lines, "\n    ".join((
            "for f in (child.read_record, child.read_members):", "    try:", "        f(data)",
            "    except child.Broken:", "        pass")))
        self.assertEqual({k: v for k, v in took.items() if v > 5}, {})

    def test_nesting(self):
        for n in (500, 5_000, 1_900_000):
            self.broken(b"[" * n + b"]" * n + b"\n")
            self.broken(line(good()).replace(b'"Orders"', b'{"a":' * n + b"1" + b"}" * n))

    def test_the_message_says_nothing_of_the_text(self):
        for data in (line(good(title="invented salary\0")), line(good()).replace(b"Orders", b'salary"')):
            with self.assertRaises(R.Broken) as c:
                R.read_record(data)
            self.assertNotIn("salary", str(c.exception))
            self.assertIsNone(c.exception.__cause__)

    def test_any_bytes(self):
        dice, whole = random.Random(18), line(good(parts=good()["parts"] * 2))
        for _ in range(5000):
            data = bytearray(whole)
            for _ in range(dice.randint(1, 4)):
                i = dice.randrange(len(data))
                data[i:i + dice.randint(0, 3)] = dice.choice((b'"', b"\\", b"[", b"}", b"\xff", b"0", b",", b"null"))
            try:
                R.read_record(bytes(data))
            except R.Broken:
                pass


HOSTILE = """
import resource, sys
sys.path.insert(0, sys.argv[1])
from hayfind.readers import child as R
unit, scale = eval(sys.argv[2]), 1 if sys.platform == "darwin" else 1024
line = b'{"v":[' + unit * ((R.MAX_RECORD - 10) // len(unit)) + b"0]}\\n"
before = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * scale
try:
    R.read_record(line)
except R.Broken:
    print((resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * scale - before) // 10 ** 6)
"""


class TestMemory(unittest.TestCase):
    def test_a_hostile_line_costs_no_more_than_its_length(self):
        """Parsed, each of these would take from 300 MB to over a gigabyte."""
        for unit in (b"[],", b"{},", b'"ab",', b"1,", b'{"a":1},'):
            got = subprocess.run([sys.executable, "-I", "-B", "-c", HOSTILE, str(SRC), repr(unit)], check=True,
                                 timeout=60, stdout=subprocess.PIPE).stdout
            self.assertLess(int(got), 250, unit)


if __name__ == "__main__":
    unittest.main()
