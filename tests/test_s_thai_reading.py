"""test_s_thai_reading.py: text in a charset Python doesn't know, or under a wrong label, keeps its letters, and a
PDF's Thai words come out whole.

    scripts/run-tests.sh test_s_thai_reading

Outlook names Thai mail's charset windows-874, a name Python doesn't know before 3.14 (its own is cp874).
TestCharsets reads mail (the body, an HTML body, the subject and the sender) and web pages through
common.decode_text: by Outlook's names and other spellings of a code page's name; the label's reading kept where it is
right, with the signs of the wider Windows code page and with letters that are lost; UTF-8 under a wrong label, one
test per part of the rule; a name nobody knows; one bad byte, which costs one letter and still shows as lost.
TestHeaders: encoded words with a language tag or a letter split between two, a sender's quotes, and headers the
email package can't read. The mail is made up here.

pdftotext puts a space inside a Thai word where the PDF places a mark by hand, and an exact search then misses the
word. TestThaiWordsInPdfs: common.pdf_clean drops the spaces Thai spelling can't have, one test per part of the rule,
and keeps every space that could stand between two words: each kind of ending is tried beside each kind of beginning.
TestPdfText: ligatures, NFC, a PDF's title and keywords, and the time the cleaning takes. TestExactQuery: a word
pasted from a PDF is found, by itself or among other words, whether the index holds it cleaned or not.
TestPdfProducer: the PDF producer names these rules' version.

stdlib only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import base64
import os
import sqlite3
import tempfile
import time
import unicodedata
import unittest
from unittest import mock

from _harness import require_temp_home, temp_tree  # noqa: E402

_T = temp_tree("hf-thm-")        # a temp tree for every folder, unless the runner gave one
os.environ.setdefault("HAYFIND_FAKE_MODELS", "1")
os.environ.setdefault("HAYFIND_DRY_MAIL", "1")
require_temp_home("test_s_thai_reading")

from hayfind import common as C            # noqa: E402
from hayfind import exact, replay          # noqa: E402
from hayfind.readers import fetched, files as F, markup  # noqa: E402
import _reader_process as RP               # noqa: E402

LEASE = "\u0e2a\u0e31\u0e0d\u0e0d\u0e32\u0e40\u0e0a\u0e48\u0e32"      # "lease contract"
BOOK = "\u0e2b\u0e19\u0e31\u0e07\u0e2a\u0e37\u0e2d"                    # "book"
HELLO = "\u0e2a\u0e27\u0e31\u0e2a\u0e14\u0e35"         # "hello": its UTF-8 bytes are all letters in cp874
RUSSIAN = "\u0414\u043e\u0433\u043e\u0432\u043e\u0440"                 # "contract"
JAPANESE = "\u5951\u7d04\u66f8"                                    # "contract"
LOST = "\ufffd"


def mail(charset, body, subject=None, kind="plain"):
    """An .eml's bytes: `body` (bytes), its charset named `charset`; the subject and the sender's name are encoded
    words named so too, of `subject` (bytes)."""
    word = "=?%s?B?%s?=" % (charset, base64.b64encode(subject or b"plain").decode("ascii"))
    head = ("From: %s <a@example.com>\r\nTo: b@example.com\r\nSubject: Re: %s\r\nMIME-Version: 1.0\r\n"
            "Content-Type: text/%s; charset=%s\r\nContent-Transfer-Encoding: 8bit\r\n\r\n"
            % (word, word, kind, charset))
    return head.encode("ascii") + body


def read_mail(raw):
    """(the text, {"from", "to", "subject"}) a mail's reader makes of these bytes."""
    with tempfile.NamedTemporaryFile(suffix=".eml") as f:
        f.write(raw)
        f.flush()
        t = RP.here("eml", f.name)
    return t.text, dict(zip(("from", "to", "subject"), t.heads))


class TestCharsets(unittest.TestCase):
    def read(self, charset, raw):
        """`raw` read as a mail body, an HTML body, a subject, a sender's name and a web page under one label."""
        text, meta = read_mail(mail(charset, raw, subject=raw))
        html, _ = read_mail(mail(charset, b"<p>" + raw + b"</p>", kind="html"))
        self.assertEqual(meta["subject"][:4], "Re: ")
        self.assertTrue(meta["from"].endswith(" <a@example.com>"), ascii(meta["from"]))
        return {"body": text.split("\n\n", 1)[1], "html body": html.split("\n\n",
                                                                          1)[1], "subject": meta["subject"][4:],
                "sender": meta["from"][:-len(" <a@example.com>")],
                "page": fetched.decode(raw, "text/html; charset=" + charset)}

    def check(self, charset, raw, want):
        with self.subTest(charset=charset, text=ascii(want)):
            self.assertEqual(self.read(charset, raw), dict.fromkeys(
                ("body", "html body", "subject", "sender", "page"), want))

    def test_every_name_of_a_code_page(self):
        for name in ("windows-874", "Windows-874", "x-windows-874", "ms874", "MS874", "cp-874", "x-tis-620", "cp874",
                     "tis-620", "iso-8859-11"):
            self.check(name, LEASE.encode("cp874"), LEASE)
        self.check("win-1251", RUSSIAN.encode("cp1251"), RUSSIAN)
        for name in ("x-sjis", "windows-31j"):
            self.check(name, JAPANESE.encode("cp932"), JAPANESE)
        for name in ("iso-8859-8-i", "iso-8859-8-e"):
            self.check(name, b"\xf9\xec\xe5\xed", b"\xf9\xec\xe5\xed".decode("iso-8859-8"))
        for name in ("dos-874", "ibm-874", "windows_874", " windows-874 "):
            self.assertEqual(C.decode_text(LEASE.encode("cp874"), name), LEASE)

    def test_the_names_python_knows_are_read_as_before(self):
        self.check("utf-8", LEASE.encode("utf-8"), LEASE)
        self.check("iso-8859-1", "caf\xe9".encode("latin-1"), "caf\xe9")
        self.check("shift_jis", JAPANESE.encode("shift_jis"), JAPANESE)
        self.check("iso-2022-jp", JAPANESE.encode("iso2022_jp"), JAPANESE)
        self.check("us-ascii", b"plain", "plain")

    def test_a_short_right_label_is_kept(self):
        # Their cp874 bytes are valid UTF-8, too.
        for word in ("\u0e23\u0e16", "\u0e41\u0e1a\u0e1a", "\u0e41\u0e1c\u0e19", "\u0e40\u0e18\u0e2d",
                     "\u0e40\u0e18\u0e04"):
            for name in ("windows-874", "cp874", "tis-620", "iso-8859-11"):
                self.check(name, word.encode("cp874"), word)
        partly = "\u0e1e\u0e32\u0e23\u0e4c\u0e40\u0e18\u0e19\u0e2d\u0e19"
        self.assertRegex(partly.encode("cp874").decode("utf-8", "replace"), "[\u0e01-\u0e5b]")
        self.check("windows-874", partly.encode("cp874"), partly)
        self.check("cp850", "manh\xe3\xa9".encode("cp850"), "manh\xe3\xa9")     # UTF-8 for one accented letter
        for raw in (b"\xd1\xab\xd0\xa3\xcf\xb5\xcd\xb3",      # and this for four letters
                    b"\xd0\xb0\xce\xbb"):                      # this for two that the label's charset has as well
            self.assertEqual(len(raw.decode("utf-8")), len(raw) // 2)
            self.check("gb2312", raw, raw.decode("gb2312"))
        thai = b"\xe0\xb8\xa4\xe0\xb8\xb9\xcd\xb9"        # for two letters the charset has, and an unassigned character
        self.check("cp874", thai, thai.decode("cp874"))

    def test_windows_quotes_under_an_iso_label(self):
        # An accented capital or sharp s and the quote after it are valid UTF-8 for one other letter.
        for text in ("\u201eSpa\xdf\u201c", "\u201cCAF\xc9\u201d", "\u201cfianc\xe9\u2026\u201d"):
            raw = text.encode("cp1252")
            self.check("iso-8859-1", raw, text)
            self.assertEqual(C.decode_text(raw, "iso-8859-15"), raw.decode("iso-8859-15"))
        quoted = b"\x93" + LEASE.encode("cp874") + b"\x94"
        for name in ("tis-620", "iso-8859-11"):
            self.check(name, quoted, "\u201c" + LEASE + "\u201d")

    def test_a_right_label_that_loses_characters_is_kept(self):
        # ISO-2022-JP, UTF-7 and HZ are written in ASCII bytes, so as UTF-8 they lose nothing and read as raw code.
        japanese = JAPANESE.encode("iso2022_jp")
        mostly = b"\xc3\xb6 \xc3\xa9 \xc5\xb4 \xb4\xd5"                    # as UTF-8 three letters, two lost
        for name, raw in (("us-ascii", mostly), ("iso-2022-jp", b"\x1b$B-!\x1b(B ok"),
                          ("iso-2022-jp", japanese + b" \x1b$B-!-\"-#-$-%\x1b(B"), ("utf-7", b"caf+AOk- a+!! b"),
                          ("hz", b"~{Dc:C~} ~x y"), ("windows-874", LEASE.encode("cp874")[:4] + b"\xfc\xfd"),
                          ("shift_jis", JAPANESE.encode("shift_jis") + b"\x87"),
                          ("iso-8859-7", b"\xd3\xf0\xdf\xf4\xe9 \xae\xd2")):
            want = raw.decode({"windows-874": "cp874"}.get(name, name), "replace")
            self.assertIn(LOST, want)
            self.check(name, raw, want)

    def test_utf8_under_a_thai_label(self):
        for text in (HELLO, LEASE, BOOK):
            self.check("windows-874", text.encode("utf-8"), text)

    def test_utf8_under_another_label(self):
        for name in ("us-ascii", "tis-620", "iso-8859-11", "iso-8859-1", "windows-1252"):
            for text in (LEASE, "it\u2019s", "caf\xe9"):    # different characters; a mark; an accented letter
                self.check(name, text.encode("utf-8"), text)
        self.check("iso-2022-jp", (LEASE + " \xc9").encode("utf-8"), LEASE + " \xc9")
        for name, text in (("us-ascii", "\xc9"),                         # the label reads nothing
                           ("cp850", "manh\xe3 irm\xe3 n\xe3o"),          # three accented letters, as it reads some
                           ("windows-1251", JAPANESE),                  # three characters where it reads mostly signs
                           ("windows-874", JAPANESE),                   # and where it loses some
                           ("ptcp154", LEASE + BOOK)):                  # twelve where it reads letters
            self.check(name, text.encode("utf-8"), text)

    def test_the_page_names_its_charset_itself(self):
        page = b"<meta charset=windows-874>" + LEASE.encode("cp874")
        self.assertTrue(fetched.decode(page, "text/html").endswith(LEASE))

    def test_a_name_nobody_knows(self):
        for name in ("no-such-charset", "hex", "x-user-defined"):
            self.check(name, (LEASE + " caf\xe9").encode("utf-8"), LEASE + " caf\xe9")
        self.assertEqual(C.decode_text(LEASE.encode("utf-8"), "undefined"), LEASE)
        self.assertEqual(C.decode_text(LEASE.encode("utf-8"), None), LEASE)

    def test_a_bad_byte_costs_one_letter_and_shows(self):
        raw = LEASE.encode("utf-8")
        for name in ("utf-8", "no-such-charset", "windows-874"):
            self.check(name, raw[:6] + b"\x81" + raw[6:], LEASE[:2] + LOST + LEASE[2:])
            self.check(name, raw[:-1], LEASE[:-1] + LOST)

    def test_letters_that_are_lost_still_count_as_garbled(self):
        for name, codec, text in (("no-such-charset", "cp874", LEASE), ("no-such-charset", "cp1251", RUSSIAN)):
            for where, got in self.read(name, text.encode(codec)).items():
                with self.subTest(where=where, codec=codec):
                    self.assertGreater(replay.garbled_chars(got), len(text) // 2)


class TestHeaders(unittest.TestCase):
    def read(self, sender="", subject=""):
        return read_mail(("From: %s\r\nSubject: %s\r\n\r\nbody" % (sender, subject)).encode("ascii"))[1]

    def words(self, charset, *parts):
        return " ".join("=?%s?B?%s?=" % (charset, base64.b64encode(p).decode("ascii")) for p in parts)

    def test_a_language_tag(self):
        for name in ("windows-874*th", "tis-620*th"):
            self.assertEqual(self.read(subject=self.words(name, LEASE.encode("cp874")))["subject"], LEASE)

    def test_a_letter_split_between_two_words(self):
        raw = BOOK.encode("utf-8")
        for name in ("utf-8", "windows-874", "tis-620"):
            self.assertEqual(self.read(subject=self.words(name, raw[:4], raw[4:]))["subject"], BOOK)
        both = self.words("windows-874", LEASE.encode("cp874")) + " " + self.words("utf-8", raw)
        self.assertEqual(self.read(subject=both)["subject"], LEASE + BOOK)

    def test_a_sender_keeps_the_quotes_around_a_comma(self):
        sender = "=?iso-8859-1?Q?M=FCller=2C_Jan?= <j@example.com>, " + self.words("windows-874", LEASE.encode("cp874"))
        self.assertEqual(self.read(sender + " <a@example.com>")["from"],
                         '"M\xfcller, Jan" <j@example.com>, %s <a@example.com>' % LEASE)

    def test_what_stays_as_the_email_package_reads_it(self):
        word = self.words("x-windows-874", LEASE.encode("cp874"))
        raw = ("Subject: %s\n\n" % word).encode("ascii")
        self.assertNotEqual(markup.eml_text(raw, longest=len(word) - 1)[1]["subject"], LEASE)
        self.assertEqual(markup.eml_text(raw, longest=len(word))[1]["subject"], LEASE)
        name = "=?iso-8859-1?Q?J=FCrgen?= =?iso-8859-1?Q?M=FCller?= <a@example.com>"
        msg = F.email.message_from_string("From: %s\n\n" % name, policy=F.email.policy.default)
        self.assertEqual(self.read(name)["from"], str(msg["From"]))
        self.assertEqual(self.read(subject=word)["subject"], LEASE)
        for broken in ("=?windows-874?B?a?=", "=?utf-8?B?a?= x"):
            msg = F.email.message_from_string("Subject: %s\n\n" % broken, policy=F.email.policy.default)
            self.assertEqual(self.read(subject=broken)["subject"], str(msg["Subject"]))

    def test_a_header_the_email_package_fails_on_is_empty(self):
        with mock.patch.object(type(F.email.policy.default), "header_fetch_parse", side_effect=IndexError):
            self.assertEqual(self.read("a@example.com", "x"), {"from": "", "to": "", "subject": ""})


class TestThaiWordsInPdfs(unittest.TestCase):
    def mended(self, *split):
        for text in split:
            with self.subTest(text=ascii(text)):
                self.assertEqual(C.pdf_clean(text), text.replace(" ", ""))

    def kept(self, *texts):
        for text in texts:
            with self.subTest(text=ascii(text)):
                self.assertEqual(C.pdf_clean(text), text)

    def test_before_a_vowel_or_a_mark(self):
        self.mended("\u0e01 \u0e31\u0e19", "\u0e21 \u0e37\u0e2d", "\u0e21 \u0e32", "\u0e23 \u0e47\u0e27",
                    "\u0e0a \u0e48\u0e27\u0e22", "\u0e22\u0e19\u0e15 \u0e4c", "\u0e08 \u0e33",
                    "\u0e01 \u0e38 \u0e49\u0e07")

    def test_a_tone_mark_after_its_vowel(self):
        self.mended("\u0e17 \u0e35 \u0e48", "\u0e15 \u0e31 \u0e49\u0e07", "\u0e23 \u0e39 \u0e49",
                    "\u0e19 \u0e4d \u0e49\u0e32")

    def test_sara_am_as_two_characters(self):
        self.mended("\u0e19\u0e4d \u0e32", "\u0e19\u0e49 \u0e4d\u0e32", "\u0e19\u0e49\u0e4d \u0e32")

    def test_a_vowel_after_a_tone_mark(self):
        self.mended("\u0e1a\u0e49 \u0e32\u0e19", "\u0e19\u0e49 \u0e33", "\u0e08\u0e49 \u0e30")

    def test_the_other_signs(self):
        self.mended("\u0e2a\u0e34\u0e17\u0e18\u0e34 \u0e4c", "\u0e1e\u0e31\u0e19\u0e18\u0e38 \u0e4c",
                    "\u0e40\u0e01\u0e32 \u0e30")

    def test_after_a_leading_vowel(self):
        self.mended("\u0e40 \u0e02\u0e32", "\u0e41 \u0e15\u0e48", "\u0e42 \u0e15", "\u0e43 \u0e08", "\u0e44 \u0e1b")

    def test_silent_consonants(self):
        self.mended("\u0e2a\u0e31\u0e1b\u0e14\u0e32 \u0e2b\u0e4c", "\u0e08\u0e31\u0e19 \u0e17\u0e23\u0e4c",
                    "\u0e2d\u0e32\u0e17\u0e34 \u0e15\u0e22 \u0e4c", "\u0e1f\u0e34 \u0e25 \u0e4c\u0e21",
                    "\u0e28\u0e38\u0e01 \u0e23\u0e4c", "\u0e28\u0e31\u0e01 \u0e14\u0e34\u0e4c")

    def test_after_mai_han_akat(self):
        self.mended("\u0e27\u0e31 \u0e19", "\u0e23\u0e31 \u0e01", "\u0e2a\u0e21\u0e1a\u0e31 \u0e15\u0e34",
                    "\u0e19\u0e31\u0e49 \u0e19", "\u0e15\u0e31\u0e49 \u0e07\u0e41\u0e15\u0e48")

    def test_after_sara_e_with_i_or_ii(self):
        self.mended("\u0e40\u0e1b\u0e34 \u0e14", "\u0e40\u0e14\u0e34 \u0e19\u0e17\u0e32\u0e07",
                    "\u0e40\u0e02\u0e35 \u0e22\u0e19", "\u0e40\u0e01\u0e34 \u0e14\u0e34\u0e19",
                    "\u0e40\u0e23\u0e34\u0e48 \u0e21", "\u0e40\u0e1e\u0e34\u0e48 \u0e21\u0e40\u0e15\u0e34\u0e21",
                    "\u0e40\u0e25\u0e35\u0e49 \u0e22\u0e27")

    def test_after_sara_uee(self):
        self.mended("\u0e21\u0e37 \u0e2d", "\u0e04\u0e37 \u0e19", "\u0e0a\u0e37\u0e48 \u0e2d",
                    "\u0e40\u0e21\u0e37\u0e48 \u0e2d", "\u0e0b\u0e37\u0e49 \u0e2d", "\u0e40\u0e14\u0e37 \u0e2d\u0e19")

    def test_after_maitaikhu(self):
        self.mended("\u0e40\u0e1b\u0e47 \u0e19", "\u0e40\u0e23\u0e47 \u0e27", "\u0e40\u0e14\u0e47 \u0e01",
                    "\u0e40\u0e01\u0e47 \u0e1a", "\u0e41\u0e01\u0e47 \u0e07")

    def test_a_space_before_the_mark_and_one_after_it(self):
        self.mended("\u0e40\u0e1b \u0e47 \u0e19", "\u0e2b \u0e49 \u0e2d\u0e07", "\u0e0a \u0e37\u0e48 \u0e2d",
                    "\u0e27 \u0e31 \u0e19")

    def test_after_a_tone_mark_on_a_bare_consonant(self):
        self.mended("\u0e15\u0e49 \u0e19", "\u0e2b\u0e49 \u0e2d\u0e07", "\u0e01\u0e48 \u0e2d\u0e19",
                    "\u0e19\u0e49 \u0e2d\u0e07", "\u0e15\u0e49 \u0e2d\u0e07\u0e01\u0e32\u0e23",
                    "\u0e1a\u0e49 \u0e27\u0e19", "\u0e01\u0e49 \u0e2d\u0e19", "\u0e2d\u0e48 \u0e2d\u0e19")

    def test_a_real_space_stays_whatever_the_words_end_and_begin_with(self):
        ends = ("\u0e41\u0e25\u0e30", "\u0e21\u0e32", "\u0e21\u0e34", "\u0e14\u0e35", "\u0e25\u0e36", "\u0e14\u0e38",
                "\u0e14\u0e39", "\u0e17\u0e33", "\u0e01\u0e47", "\u0e1a\u0e48", "\u0e17\u0e35\u0e48",
                "\u0e01\u0e48", "\u0e01\u0e49", "\u0e08\u0e49", "\u0e08\u0e4b", "\u0e2d\u0e48",    # casual, Northern
                "\u0e1c\u0e39\u0e49", "\u0e41\u0e21\u0e48", "\u0e41\u0e15\u0e48", "\u0e44\u0e21\u0e48",
                "\u0e43\u0e2b\u0e49", "\u0e43\u0e01\u0e25\u0e49", "\u0e42\u0e15\u0e49", "\u0e41\u0e25\u0e49\u0e27",
                "\u0e2b\u0e19\u0e49\u0e32", "\u0e40\u0e19\u0e37\u0e49\u0e2d", "\u0e40\u0e2a\u0e37\u0e48\u0e2d",
                "\u0e40\u0e2a\u0e35\u0e22", "\u0e40\u0e1a\u0e35\u0e22\u0e23\u0e4c",
                "\u0e2a\u0e34\u0e17\u0e18\u0e34\u0e4c", "\u0e1e\u0e31\u0e19\u0e18\u0e38\u0e4c",
                "\u0e2a\u0e31\u0e1b\u0e14\u0e32\u0e2b\u0e4c", "\u0e24\u0e45", "\u0e46", "\u0e2f",
                "\u0e2f\u0e25\u0e2f", "\u0e04\u0e19", "\u0e01", "\u0e23\u0e31\u0e01", "\u0e40\u0e2b\u0e47\u0e19",
                "\u0e51\u0e52", "12", "abc")
        begins = ("\u0e19\u0e32\u0e19", "\u0e23\u0e16", "\u0e23\u0e31\u0e01", "\u0e02\u0e2d\u0e07", "\u0e01\u0e47",
                  "\u0e17\u0e35\u0e48", "\u0e2a\u0e35", "\u0e21\u0e37\u0e2d", "\u0e40\u0e02\u0e32",
                  "\u0e41\u0e21\u0e48", "\u0e42\u0e15", "\u0e43\u0e08", "\u0e44\u0e1b", "\u0e46",
                  "\u0e2f\u0e25\u0e2f", "\u0e24\u0e45", "\u0e13", "\u0e01", "\u0e18\u0e38\u0e23\u0e30",
                  "\u0e51\u0e52", "12", "abc")
        self.kept(*["%s %s" % (a, b) for a in ends for b in begins])

    def test_a_space_that_could_be_real_stays(self):
        self.kept("\u0e1d\u0e36 \u0e01", "\u0e1b\u0e34 \u0e14", "\u0e17\u0e35 \u0e21", "\u0e15\u0e49 \u0e21\u0e32",
                  "\u0e21\u0e37 \u0e14\u0e35", "\u0e14\u0e35 \u0e17\u0e23\u0e19\u0e4c")

    def test_lists_of_vowels_stay(self):
        self.kept("\u0e2a\u0e23\u0e30 \u0e32 \u0e34 \u0e35 \u0e36 \u0e38 \u0e39",
                  "\u0e40 \u0e41 \u0e42 \u0e43 \u0e44", "\u0e48 \u0e49 \u0e4a \u0e4b", "\u0e30 \u0e32", "- \u0e31",
                  "a \u0e32")

    def test_only_a_single_space_goes(self):
        self.kept("\u0e2b\u0e19\u0e31  \u0e07\u0e2a\u0e37\u0e2d", "\u0e2b\u0e19\u0e31\n\u0e07\u0e2a\u0e37\u0e2d",
                  "\u0e2b\u0e19\u0e31\u00a0\u0e07\u0e2a\u0e37\u0e2d", "one two", "", " ", LEASE + " 100 " + BOOK)

    def test_the_word_is_found_as_the_whole_word_is(self):
        split = BOOK[:3] + " " + BOOK[3:]
        self.assertNotEqual(C.fts_text(split), C.fts_text(BOOK))
        self.assertEqual(C.fts_text(C.pdf_clean(split)), C.fts_text(BOOK))


class TestPdfText(unittest.TestCase):
    def test_letters_for_ligatures(self):
        self.assertEqual(C.pdf_clean("o\ufb03ce \ufb01le \ufb02ow \ufb00 \ufb04 \ufb05 \ufb06"),
                         "office file flow ff ffl st st")

    def test_nfc_wherever_a_piece_ends(self):
        for n in (0, 498, 499, 500, 501, 998, 999, 1000, 1001):
            with self.subTest(before=n):
                self.assertEqual(C.pdf_clean("x" * n + "cafe\u0301 " * 700), "x" * n + "caf\u00e9 " * 700)
        for text in ("\uac01", "\u304c", "\u03ac", "\u0439"):      # and where no space or ASCII letter comes
            for n in (0, 1, 2):
                with self.subTest(before=n, text=ascii(text)):
                    self.assertEqual(C.pdf_clean("x" * n + unicodedata.normalize("NFD", text) * 700),
                                     "x" * n + text * 700)

    def test_the_text_the_title_the_subject_and_the_keywords(self):
        split = BOOK[:3] + " " + BOOK[3:]
        info = "Title: %s\nSubject: o\ufb03ce\nKeywords: cafe\u0301, %s\nAuthor: x\n" % (split, split)
        with mock.patch.object(F, "_run", side_effect=[(split + "\n") * 5, info]):
            got = F.pdf_text("/nonexistent/x.pdf")
        self.assertEqual(got, ((BOOK + "\n") * 5, {"Title": BOOK, "Subject": "office", "Keywords": "caf\u00e9, " + BOOK}))

    def test_a_run_of_combining_marks_takes_no_time(self):
        # As they stand, 300,000 marks take Python 3.9 over 8 seconds, in order 0.1; 3.14 is fast either way.
        marks = "\u0301\u0323" * 150_000
        start = time.perf_counter()
        self.assertEqual(C.pdf_clean(marks), "\u0323" * 150_000 + "\u0301" * 150_000)
        self.assertLess(time.perf_counter() - start, 3)

    def test_nothing_past_the_cap_is_cleaned(self):
        ran = ["xx " * 20, "Title: %s\n" % ("tt " * 20)]
        with mock.patch.object(F, "MAX_CHARS", 10), mock.patch.object(F, "_run", side_effect=ran):
            text, info = F.pdf_text("/nonexistent/x.pdf")
        self.assertEqual(text, "xx xx xx x")
        self.assertRegex(info["Title"], r"\A[t ]{1,10}\Z")


class TestExactQuery(unittest.TestCase):
    def found(self, indexed, query):
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.execute("CREATE VIRTUAL TABLE fts USING fts5(body, tokenize='unicode61 remove_diacritics 2')")
        db.execute("CREATE TABLE chunks (chunk_id INTEGER PRIMARY KEY, text TEXT)")
        db.execute("INSERT INTO fts(rowid, body) VALUES (1, ?)", (C.fts_text(indexed),))
        db.execute("INSERT INTO chunks VALUES (1, ?)", (indexed,))
        hit = db.execute("SELECT 1 FROM fts WHERE fts MATCH ?", (exact._phrase(query),)).fetchone()
        return bool(hit), exact.snippet_needle(db, {"best_chunk": 1}, [query])

    def test_text_pasted_from_a_pdf_finds_the_cleaned_and_the_old_text(self):
        for pasted in ("o\ufb03ce rent", "\u0e2b\u0e49 \u0e2d\u0e07\u0e2a\u0e21\u0e38\u0e14",
                       "\u0e2b\u0e19\u0e31 \u0e07\u0e2a\u0e37\u0e2d"):
            clean = C.pdf_clean(pasted)
            self.assertNotEqual(clean, pasted)
            for indexed in (clean, pasted):
                with self.subTest(indexed=ascii(indexed)):
                    hit, needle = self.found("before " + indexed + " after", pasted)
                    self.assertTrue(hit)
                    self.assertIn(needle.casefold(), indexed.casefold())

    def test_its_words_find_the_cleaned_and_the_old_text(self):
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.execute("CREATE VIRTUAL TABLE fts USING fts5(body)")
        db.executemany("INSERT INTO fts VALUES (?)", [("the office lease",), ("the o\ufb03ce",), ("a lease",)])
        terms = exact._terms_query("o\ufb03ce opening hours")
        self.assertEqual(db.execute("SELECT rowid FROM fts WHERE fts MATCH ?", (terms,)).fetchall(), [(1,), (2,)])
        self.assertEqual(terms.count("opening"), 1)
        self.assertEqual(exact._terms_query("one two one"), '"one" OR "two" OR "one"')

    def test_two_phrases_and_any_other_text(self):
        self.assertEqual(exact._phrase("plain words"), '"plain words"')
        self.assertEqual(self.found("nothing of it", "o\ufb03ce"), (False, None))
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.execute("CREATE VIRTUAL TABLE fts USING fts5(body)")
        db.executemany("INSERT INTO fts VALUES (?)", [("the office lease",), ("the o\ufb03ce",), ("a lease",)])
        both = " AND ".join(exact._phrase(s) for s in ("o\ufb03ce", "lease"))
        self.assertEqual(len(db.execute("SELECT 1 FROM fts WHERE fts MATCH ?", (both,)).fetchall()), 1)


class TestPdfProducer(unittest.TestCase):
    def test_the_rules_version_is_part_of_the_producer(self):
        from hayfind import derived as D
        with mock.patch.object(D, "tool_version", return_value="1.0"):
            now = F.producer("pdf")
            with mock.patch.object(F, "PDF_RULES", "0"):
                before = F.producer("pdf")
        self.assertEqual(now["engines"]["pdf_rules"], F.PDF_RULES)
        self.assertNotEqual(D.producer_key(now), D.producer_key(before))


if __name__ == "__main__":
    unittest.main()
