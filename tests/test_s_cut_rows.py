"""test_s_cut_rows.py: a key that a limit goes through, in a table's long row, in its header or at the end of a text.

    scripts/run-tests.sh test_s_cut_rows

readers/sheets.py cuts a row over 3,000 characters into pieces, and the sheet's name, in windows the table's header too,
stands in front of each. redact._cut_runs has to see through that, or a key that a cut goes through stays in part.
TestLongRows, with the scanner: such rows of .xlsx, .csv and .xls files, as entries of their own and in windows, with
an access token, a signed token and a private key at many places around the cut; none leaves a part of itself. TestHeaders,
with the scanner: a first row of data with such keys in it, whose cells are shortened to be repeated. TestRuns: which
chunks are joined, and that it stays quick. TestCuts: cuts.py by itself. TestLimits: the longest text that is kept.

The keys are random and made at run time: never a real one, and none stands in this file.

stdlib only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import collections
import os
import random
import re
import secrets
import shutil
import string
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from _harness import require_temp_home, temp_tree, zoned  # noqa: E402

_T = temp_tree("hf-cr-")
os.environ.setdefault("HAYFIND_FAKE_MODELS", "1")
os.environ.setdefault("HAYFIND_DRY_MAIL", "1")
require_temp_home("test_s_cut_rows")

from hayfind import common as C            # noqa: E402
from hayfind import redact as X            # noqa: E402
from hayfind.readers import files as F     # noqa: E402
from hayfind.readers import formats        # noqa: E402
from hayfind.readers import legacy         # noqa: E402
from hayfind.readers import sheets as S    # noqa: E402

import _kinds_tree as T                    # noqa: E402
import _old_office as O                    # noqa: E402
import _scanners as SC                     # noqa: E402
import _sheet_files as SF                  # noqa: E402

HAVE = os.path.isfile(SC.SCANNER.path) and os.access(SC.SCANNER.path, os.X_OK)
DATE = "2026-10-01"
# No l or L: a random key then never holds "false" or "null", which the scanner's own rules let through.
ALNUM = string.ascii_letters.replace("l", "").replace("L", "") + string.digits
WORDS = ("garden", "compost", "river", "lamp", "window", "orange", "table", "kettle", "bridge", "pencil", "cloud",
         "harbor", "meadow", "copper", "violet", "thunder", "basket", "lantern", "pebble", "willow")
PART = 12                                  # so many characters of a key in a row are a part of it


def rnd(n, alphabet=ALNUM):
    return "".join(secrets.choice(alphabet) for _ in range(n))


def access():
    return "%s_%s" % ("gh" + "p", rnd(36))


def signed():
    head = "eyJhbGciOiJSUzI1NiIsInR5cCI6IkpXVCJ9"          # {"alg":"RS256","typ":"JWT"}, as every such token starts
    return ".".join((head, "eyJ" + rnd(500), rnd(342)))


def private():
    line = "%s%%s RSA PRIVATE KEY%s" % (("-" * 5,) * 2)
    return "\n".join([line % "BEGIN"] + [rnd(64) for _ in range(24)] + [rnd(40) + "==", line % "END"])


KEYS = (("access token", access), ("signed token", signed), ("private key", private))


def prose(n, seed):
    rng, out, size = random.Random(seed), [], 0
    while size < n + 20:
        out.append(rng.choice(WORDS))
        size += len(out[-1]) + 1
    return " ".join(out)[:n - 1] + "."


def secret_parts(key):
    """The random stretches of a key, as they're stored: without what every key of its kind has."""
    key = re.sub(r"-----[A-Z ]+-----|eyJhbGciOiJSUzI1NiIsInR5cCI6IkpXVCJ9", " ", key)
    return {w[i:i + PART] for w in re.findall(r"[A-Za-z0-9+/=_-]{%d,}" % PART, key) for i in range(len(w) - PART + 1)}


def card():
    digits = next(d for d in iter(lambda: "4" + rnd(15, string.digits), None) if X._luhn(d))
    return " ".join(digits[i:i + 4] for i in range(0, 16, 4))


class Case(unittest.TestCase):
    def setUp(self):
        self.dir = Path(os.path.realpath(tempfile.mkdtemp(prefix="hf-cr-", dir="/tmp")))
        self.addCleanup(shutil.rmtree, str(self.dir), True)

    def read(self, name, module):
        """The file's document as the files reader makes it, before the scan."""
        rec = module.read(str(self.dir / name), name)
        self.assertEqual(rec.flags, ())
        pieces = formats.pieces(rec)
        return C.Doc(doc_id="file:" + name, source="file", title=name, date=DATE, date_last=DATE, path=name,
                     content_hash=C.sha256_text(name), source_key="1", born=zoned(DATE + "T00:00:00"),
                     chunks=F.chunks_for(name, "sheet", "", "", DATE, pieces))

    def stored(self, doc):
        (got,), _stats = X.redact_docs([doc], self.dir)
        self.assertEqual(len(got.chunks), len(doc.chunks))
        return [ch.text for ch in got.chunks]

    def no_part(self, keys, texts):
        for key in keys:
            parts = secret_parts(key)
            self.assertGreater(len(parts), 20)
            for n, t in enumerate(texts):
                left = sorted(p for p in parts if p in t)
                self.assertEqual(len(left), 0, "chunk %d still has %d parts of a key" % (n, len(left)))


HEADER = ["Number", "Remark", "Place"]


def long_rows(make, rows, step, first=2200):
    """(rows, their keys): each row over two windows long, its key `step` characters further on than the one before it."""
    keys = [make() for _ in range(rows)]
    return [[str(i + 1), "%s %s %s" % (prose(first + i * step, i), k, prose(1500, i + 50)), "shed"]
            for i, k in enumerate(keys)], keys


@unittest.skipUnless(HAVE, "no scanner")
class TestLongRows(Case):
    """Twelve rows for each kind of key: their keys start from before the first cut's overlap to behind the cut."""

    def check(self, write, module, name, own, before=()):
        for what, make in KEYS:
            with self.subTest(what):
                rows, keys = long_rows(make, 12, 68)
                write(str(self.dir / name), [HEADER] + list(before) + rows)
                doc = self.read(name, module)
                long = [ch for ch in doc.chunks if len(ch.text) > C.WINDOW]
                self.assertGreaterEqual(len(long), 12)
                cut = [k for k in keys if not any(" ".join(k.split()) in ch.text for ch in doc.chunks)]
                if what != "access token":
                    self.assertGreater(len(cut), 4)      # whole in no chunk
                self.assertEqual(any("Remark: " in ch.text for ch in long), own)
                texts = self.stored(doc)
                self.no_part(keys, texts)
                self.assertGreaterEqual(sum("[redacted: " in t for t in texts), 12)
                self.assertTrue(all(any(w in t for w in WORDS) for t in texts if len(t) > 1000))

    @staticmethod
    def xlsx(path, rows):
        SF.xlsx(path, [SF.Sheet("Orders in the north", rows)])

    @staticmethod
    def csv(path, rows):
        Path(path).write_text("".join(",".join('"%s"' % c for c in r) + "\n" for r in rows), encoding="utf-8")

    def test_rows_with_an_entry_of_their_own(self):
        self.check(self.xlsx, S, "a.xlsx", True)

    def test_rows_in_windows_under_a_header(self):
        with mock.patch.object(S.entries, "__defaults__", (0,)):
            self.check(self.xlsx, S, "a.xlsx", False)

    def test_a_csv_file_behind_its_first_2000_rows(self):
        few = [[str(n), "peas", "bed"] for n in range(S.MAX_OWN)]
        self.check(self.csv, S, "a.csv", False, before=few)

    def test_an_old_workbook(self):
        self.check(lambda p, rows: O.xls(p, [O.Sheet("Orders", rows)]), legacy, "a.xls", True)

    def test_a_card_number_and_its_word_in_two_pieces(self):
        number = card()
        rows = [[str(i), prose(2900 + i * 4, i) + " credit card " + number + " " + prose(900, i), "x"] for i in range(20)]
        self.xlsx(str(self.dir / "a.xlsx"), [HEADER] + rows)
        texts = self.stored(self.read("a.xlsx", S))
        for t in texts:
            self.assertNotRegex(t, re.escape(number[5:14]) + "|" + re.escape(number[:9]) + "|" + re.escape(number[-9:]))


@unittest.skipUnless(HAVE, "no scanner")
class TestHeaders(Case):
    """The first row is data like the others, and has the keys in cells that are too long to be repeated."""

    def check(self, rows, own):
        for what, make in KEYS:
            for lead in (0, 200, 440, 470, 490):
                with self.subTest(what, lead=lead):
                    key = make()
                    first = ["shed", ((prose(lead, 3) + " ") if lead else "") + key + " behind the river", "north"]
                    SF.xlsx(str(self.dir / "a.xlsx"), [SF.Sheet("Orders", [first] + rows)])
                    with mock.patch.object(S.entries, "__defaults__", (S.MAX_OWN if own else 0,)):
                        doc = self.read("a.xlsx", S)
                    self.assertGreater(len(doc.chunks), 2)
                    self.no_part([key], self.stored(doc))

    def test_in_front_of_each_row(self):
        self.check([[str(n), prose(80, n), "bed"] for n in range(12)], True)

    def test_in_front_of_each_window(self):
        self.check([[str(n), prose(900, n), "bed"] for n in range(12)], False)

    def test_a_long_header_of_words_is_still_there(self):
        words = "Amount in euros with the tax of the country, as printed on the bill of the garden shop " * 8
        for cells in (["Site", words, "Bed"], ["Site", "Gärten, Wege (alt/neu) 2026 & " * 20, "Bed"]):
            cells = S._flat(cells)
            names = S._names(cells)
            self.assertEqual((names[0], names[2]), ("Site", "Bed"))
            self.assertTrue(cells[1].startswith(names[1]) and len(names[1]) > 480)
            self.assertTrue(S._line(cells).startswith(S._header_text(cells)))
            self.assertGreater(len(S._header_text(cells)), 480)
        self.assertEqual(S._header_text(["a", "", "b"] + [""] * 20 + ["c"]), S._line(["a", "", "b"] + [""] * 20 + ["c"]))
        for n in (497, 498, 499, 500, 501):
            self.assertLessEqual(len(S._header_text(["x" * 7 + " ", "beds " * 200])), S.HEADER_TEXT)
            self.assertLessEqual(len(S._header_text([("bed " * 200)[:n], "x", "y"])), S.HEADER_TEXT)


class TestRuns(unittest.TestCase):
    def pieces(self, top, line, head="File: a.xlsx › Beds"):
        return [head + "\n" + t for t in S._pieces(top, line)]

    def test_pieces_of_a_row_are_one_run(self):
        line = prose(9000, 5)
        for top in ("", "Orders\n", "Site | Bed\n", "Orders\nSite | Bed\n", "O" * 200 + "\n" + "s" * 500 + "\n"):
            texts = self.pieces(top, line)
            h = len("File: a.xlsx › Beds\n" + top)
            self.assertEqual(X._cut_runs(texts, list(range(len(texts)))), [(list(range(len(texts))), h)])
            body, members = X._windows_of(texts, list(range(len(texts))), h)
            self.assertEqual(body, line)
            for i, a, n, hh in members:
                self.assertEqual(texts[i][hh:], line[a:a + n])

    def test_two_rows_are_two_runs(self):
        a, b = self.pieces("Orders\n", prose(9000, 5)), self.pieces("Orders\n", prose(9000, 6))
        h, texts = len("File: a.xlsx › Beds\nOrders\n"), a + b
        self.assertEqual(X._cut_runs(texts, list(range(len(texts)))),
                         [(list(range(len(a))), h), (list(range(len(a), len(texts))), h)])
        other = self.pieces("Orders\n", prose(9000, 5))[:1] + self.pieces("Others\n", prose(9000, 5))[1:2]
        self.assertEqual(X._cut_runs(other, [0, 1]), [])
        self.assertEqual(X._cut_runs([a[0], b[1]], [0, 1]), [])

    def test_100_000_long_rows(self):
        one = self.pieces("Orders\nSite | Bed\n", prose(3500, 5))
        texts = one * 100_000
        began = time.process_time()
        self.assertEqual(len(X._cut_runs(texts, list(range(len(texts))))), 100_000)
        self.assertLess(time.process_time() - began, 5)


class TestCuts(unittest.TestCase):
    def setUp(self):
        from hayfind import cuts
        self.K = cuts

    def test_words_are_cut_where_the_limit_is(self):
        s = prose(500, 1)
        for n in range(0, 520):
            self.assertEqual(self.K.text(s, n), s[:n])
        thai = "".join(map(chr, (0xE01, 0xE32, 0xE23))) * 400
        self.assertEqual(self.K.text(thai, 1000), thai[:1000])

    def test_a_key_is_whole_or_not_there(self):
        for what, make in KEYS:
            for gap in ("\n", " "):
                key = gap.join(make().split("\n"))
                s = prose(300, 2) + " " + key + " " + prose(300, 3)
                at = s.index(key)
                for n in range(at, at + len(key)):
                    self.assertEqual(self.K.text(s, n).rstrip(" -"), s[:at].rstrip(), (what, n - at))
                for n in range(at + len(key), len(s)):
                    self.assertEqual(self.K.text(s, n), s[:n])

    def test_groups(self):
        for g in ("4000 1234 5678 9010", "4000-1234-5678-9010", "abcd efgh ijkm nopq"):
            s = "In the shed: " + g + " and more"
            for n in range(13, 13 + len(g)):
                self.assertEqual(self.K.text(s, n), "In the shed: ", (g, n))
                self.assertEqual(self.K.ended(s[:n]), "In the shed: ", (g, n))

    def test_a_number_as_long_as_a_cards(self):
        """The word that says what it is may stand up to 40 characters behind it."""
        for g in ("4000 1234 5678 9010", "4000123456789010", "4000-123456-78901"):
            s = "In the shed: %s is written on the credit card, and more of it" % g
            end = 13 + len(g)
            for n in range(end, end + 40):
                self.assertEqual(self.K.text(s, n), "In the shed: ", (g, n))
            for n in range(end + 40, len(s)):
                self.assertEqual(self.K.text(s, n), s[:n])
        for g in ("4000 1234 5678", "40001234567890123456"):         # too short, too long
            s = "In the shed: %s is written on the credit card, and more of it" % g
            self.assertEqual(self.K.text(s, 13 + len(g) + 5), s[:13 + len(g) + 5])

    def test_a_word_a_rule_may_take(self):
        for size in range(4, 24):
            word = rnd(size)
            s = "the river " + word + " runs"
            for n in range(11, 10 + size):
                self.assertEqual(self.K.text(s, n), "the river " if size >= 10 else s[:n], (size, n))

    def test_a_cut_nobody_knows_more_of(self):
        self.assertEqual(self.K.ended("the river behi"), "the river ")
        for name in ("AKIA", "xY", "Qabcd"):             # a word's own end isn't a group of four letters or digits
            for tail in ("bcde ", "1234 "):
                self.assertEqual(self.K.ended("the " + name + tail + "xyz"), "the " + name + tail)
        self.assertEqual(self.K.ended("the abcd efgh xyz"), "the ")
        self.assertEqual(self.K.ended("the river "), "the river ")
        self.assertEqual(self.K.ended(""), "")

    def test_data_without_a_blank(self):
        word = "ab12" * 40_000
        self.assertEqual(len(self.K.text(word, 150_000)), 150_000)
        data = '{"a":"%s"}' % '","b":"'.join(rnd(30) for _ in range(5000))
        for n in range(170_000, 170_060):
            got = self.K.text(data, n)
            self.assertTrue(got and got[-1] in '",:' and n - len(got) < 40, got[-3:])

    def test_it_is_quick(self):
        for s in ("a" * 3_000_000, "a " * 1_500_000, "1 " * 1_500_000, '"' * 3_000_000, "abcd " * 600_000):
            began = time.process_time()
            self.K.text(s, 2_000_000), self.K.ended(s)
            self.assertLess(time.process_time() - began, 4, s[:5])


@unittest.skipUnless(HAVE, "no scanner")
class TestLimits(Case):
    """The most characters of a text that are kept: 6,000 here."""

    def test_a_text(self):
        for what, make in KEYS:
            with self.subTest(what), T.Tree() as t, mock.patch.object(F, "MAX_CHARS", 6000):
                keys = [make() for _ in range(6)]
                for i, k in enumerate(keys):
                    at = 6000 - max(1, len(k) * (i + 1) // 7)
                    t.write("n%d.md" % i, "# Beds\n\n" + prose(at - 9, i) + "\n" + k + "\n" + prose(900, i))
                t.run()
                texts = [t.text("n%d.md" % i) for i in range(6)]
                self.assertTrue(all("Beds" in x and len(x) > 3000 for x in texts))
                self.no_part(keys, texts)

    def test_a_long_heading(self):
        for what, make in KEYS[:2]:
            for lead in (60, 100, 115):
                key = make()
                text = "# %s %s\n\n%s\n" % (prose(lead, 1), key, prose(7000, 2))
                doc = C.Doc(doc_id="file:a.md", source="file", title=F._one_line(F._first_heading(text)), date=DATE,
                            date_last=DATE, path="a.md", content_hash="1", source_key="1",
                            chunks=F.chunks_for("a.md", "md", text, "", DATE), born=zoned(DATE + "T00:00:00"))
                (got,), _n = X.redact_docs([doc], self.dir)
                self.no_part([key], [ch.text for ch in got.chunks] + [got.title])

    def docs_of(self, text, title):
        return C.Doc(doc_id="file:a.md", source="file", title=F._one_line(title), date=DATE, date_last=DATE, path="a.md",
                     content_hash="1", source_key="1", chunks=F.chunks_for("a.md", "md", text, "", DATE),
                     born=zoned(DATE + "T00:00:00"), gaps=F.heading_gaps(text))

    def test_a_card_number_in_a_long_heading_or_title(self):
        """Its word stands behind the cut: of the heading at 120 characters, of the title at 200."""
        for limit in (120, 200):
            for lead in range(limit - 60, limit, 7):
                number = card()
                head = "%s %s is on my credit card" % (prose(lead, lead), number)
                (got,), _n = X.redact_docs([self.docs_of("# %s\n\n%s\n" % (head, prose(7000, 2)), head)], self.dir)
                for t in [ch.text for ch in got.chunks] + [got.title]:
                    self.assertNotIn(number[:9], t, (limit, lead))
                (got,), _n = X.redact_docs([self.docs_of(prose(7000, 2), head)], self.dir)      # a page's title alone
                self.assertNotIn(number[:9], got.title, (limit, lead))
                self.assertTrue(got.title.startswith(head[:lead]))

    def test_a_card_number_that_is_a_heading(self):
        """The text says what it is, and each piece repeats the heading. Another number there stays."""
        number, other = card(), card()
        text = "# %s\n\n%s\n\nMy credit card is %s.\n\n%s\n\n## %s\n\n%s\n" % (
            number, prose(7000, 2), number, prose(300, 4), other, prose(5000, 3))
        (got,), _n = X.redact_docs([self.docs_of(text, number)], self.dir)
        self.assertGreater(len(got.chunks), 4)
        heads = [ch.text.split("\n")[0] for ch in got.chunks]
        self.assertEqual([t for t in heads + [got.title] if number in t], [])
        self.assertGreater(sum(other in t for t in heads), 1)
        self.assertGreater(heads.count("File: a.md \u203a [redacted: card-number]"), 1)
        self.assertGreaterEqual(got.chunks[1].redactions, 1)

    def test_a_cell_in_pieces(self):
        for cut in range(1, 12):
            with mock.patch.object(S, "MAX_TEXT", 9):
                t = S._Text()
                for piece in ("the abcdefghijkl"[:cut], "the abcdefghijkl"[cut:], "mnop"):
                    t.add(piece)
            self.assertEqual((t.text(), t.whole), ("the ", False), cut)

    def test_cells(self):
        from hayfind.readers import child
        for _what, make in KEYS:
            key = " ".join(make().split())
            for n in range(1, len(key), 7):
                row = ["shed", prose(100, 1) + " " + key]
                kept, whole = child.Budget(text=4 + 101 + n).row(row)
                self.assertEqual((kept, whole), (["shed", prose(100, 1) + " "], False))
                kept, whole = child.Budget(text=101 + n).line(row[1])
                self.assertEqual((kept, whole), (prose(100, 1) + " ", False))
                out = S._Rows(child.Budget(text=4 + 101 + n))
                out.cell(1, row[0]), out.cell(2, row[1]), out.end_row()
                out.cell(1, "more"), out.end_row()
                self.assertEqual((out.rows, out.cut, out.more), ([(1, ["shed", prose(100, 1) + " "])], True, False))


class TestPasswordNames(unittest.TestCase):
    """A file called just Passwords isn't read, on the disk or in an archive. A folder's name says nothing in either."""

    def test_packed_alone(self):
        for n in ("Passwords.csv.gz", "Passwords.xlsx.bz2", "Passwords.tar.gz", "logins.CSV.xz", "Passwords.gz"):
            for rel in (n, "a/" + n):
                self.assertTrue(F._shut_by_name(rel, F.K.ARCHIVE), rel)
        self.assertFalse(F._shut_by_name("Passwords/data.csv.gz", F.K.ARCHIVE))


class TestLog(Case):
    def test_no_address_or_path(self):
        said = C.log_words
        path = str(self.dir / "My beds" / "larkspur 1.md")
        for e in (OSError("no room for " + path), OSError(5, "Input/output error", path),
                  ValueError("live result for https://example.org/larkspur?a=b: " + path), "x at '%s'" % path,
                  "refused: " + path, "(%s)" % path, "~/beds/larkspur is gone"):
            self.assertNotRegex(said(e), "larkspur|My beds")
        for mark in "[<`,\"'(=:" + "".join(map(chr, (0x2018, 0x2019, 0x201C, 0x201D, 0x201E, 0xAB, 0xBB))):
            self.assertNotIn("larkspur", said("no room for x%s%s" % (mark, path)), mark)
        self.assertEqual(said("a/b and 1/2 stay, and x+y:z"), "a/b and 1/2 stay, and x+y:z")
        began = time.process_time()
        self.assertEqual(said("a" * 200_000), "a" * 300)
        self.assertLess(time.process_time() - began, 2)
        self.assertEqual(said(OSError(5, "Input/output error", path)), "OSError: [Errno 5] Input/output error")
        self.assertEqual(said("no page fetcher is installed"), "no page fetcher is installed")

    def test_a_copy_that_comes_out_short(self):
        p = self.dir / "larkspur.pdf"
        p.write_bytes(b"x" * 10)
        ctx = C.ScanCtx(full=True, known={}, stats=collections.Counter(), staging=self.dir / "staging")
        with mock.patch.object(F.os.path, "getsize", lambda _p: 4), mock.patch.object(
                F.G, "safe_open", lambda p, *a, **k: open(p, "rb")), self.assertRaises(OSError) as got:
            F.stage_copy(str(p), ctx, ".pdf")
        self.assertNotIn("larkspur", C.file_error(got.exception))


if __name__ == "__main__":
    unittest.main()
