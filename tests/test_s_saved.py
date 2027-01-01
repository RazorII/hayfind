"""test_s_saved.py: a mail saved by Apple Mail and a page saved by Safari (readers/saved.py), read in this process.

    scripts/run-tests.sh test_s_saved

What is in them has the text it has as an .eml or an .html file. Nothing of Mail's own list is ever text, whatever the
length line says, and nothing of an archive but its main resource. A broken file ends in a text or a refusal, at once.

Every file is invented; stdlib only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import base64
import io
import plistlib
import random
import struct
import subprocess
import sys
import unittest
import warnings
from pathlib import Path
from unittest import mock

from _harness import require_temp_home, temp_tree
_T = temp_tree("ls-saved-")
require_temp_home("test_s_saved")

import _honest_mail as H  # noqa: E402
import _reader_process as RP  # noqa: E402
from _saved_files import IN_TRAILER, MARKS, TRAILER, emlx, mail, resource, webarchive  # noqa: E402

from hayfind.readers import child, kinds as K, mail as M, page as PG, saved, sniff  # noqa: E402
from hayfind.readers.unpack import Refused  # noqa: E402

PAGE = "<html><head><title>Beds</title></head><body><p>The quincewort</p><a href='plan.numbers'>the plan</a></body></html>"


def there(t):
    """A Text as the main process has it."""
    out = io.BytesIO()
    child.write_text(out, t)
    return child.read_text(out.getvalue())


class Case(unittest.TestCase):
    def setUp(self):
        self.folder = RP.tmpdir(self)
        warnings.simplefilter("ignore")
        self.addCleanup(warnings.resetwarnings)

    def file(self, data, name):
        p = self.folder / name
        p.write_bytes(data)
        return str(p)

    def emlx(self, data):
        return there(saved.text(self.file(data, "0007.emlx")))

    def eml(self, raw):
        return there(M.text(self.file(raw, "0007.eml")))

    def archive(self, data):
        return there(saved.text(self.file(data, "0007.webarchive")))

    def html(self, raw):
        return there(PG.text(self.file(raw, "0007.html")))

    def refused(self, data, name="0007.webarchive"):
        with self.assertRaises(Refused):
            saved.text(self.file(data, name))


class Mails(Case):
    def test_the_text_of_the_same_mail(self):
        for what, raw in H.mails(5, 300):
            with self.subTest(what):
                p = self.file(emlx(raw), "0007.emlx")
                self.assertIsNone(sniff.takes(K.KINDS[".emlx"], p))
                self.assertEqual(there(saved.text(p)), self.eml(raw))

    def test_a_length_that_is_wrong(self):
        raw = mail("The quincewort is in bloom.")
        n = len(raw)
        for length in (0, 1, 40, n - 1, n + 1, n + 60, n + len(TRAILER), n + len(TRAILER) - 3, n + 10 ** 6,
                       10 ** 17, "9" * 60,
                       -1, -n, "", "x", "0x20", "%d %d" % (n, n), None):
            for trailer in (TRAILER, TRAILER[:-30], b""):
                with self.subTest(length, trailer=len(trailer)):
                    got = self.emlx(emlx(raw, length, trailer))
                    self.assertEqual(got.text.rstrip(), self.eml(raw).text.rstrip())
                    self.assertEqual(got.heads, self.eml(raw).heads)

    def test_the_list_is_never_text(self):
        """Without an end of its line the list follows the last word."""
        raw = mail("The quincewort is in bloom.").rstrip()
        for length in (len(raw), 0, len(raw) + 100, len(raw + TRAILER), None):
            for trailer in (TRAILER, TRAILER.split(b"\n", 1)[1], TRAILER.split(b"\n", 2)[2],
                            plistlib.dumps({"remote-id": "4837"}, fmt=plistlib.FMT_BINARY)):
                got = self.emlx(emlx(raw, length, trailer))
                self.assertTrue(got.text.endswith("in bloom."), (length, got.text[-60:]))
                for w in IN_TRAILER:
                    self.assertNotIn(w, got.text)

    def test_other_letters_in_an_old_charset(self):
        for charset, letter in (("koi8-r", chr(0x0436)), ("windows-1251", chr(0x0436)), ("iso-8859-7", chr(0x03b8))):
            raw = mail("quincewort", kind="text/plain; charset=" + charset).replace(b"quincewort", (letter * 9).encode(charset))
            self.assertIn(letter * 9, self.emlx(emlx(raw))[0])
            page = webarchive(("<p>%s</p>" % (letter * 9)).encode(charset), charset=charset)
            self.assertEqual(self.archive(page).text.strip(), letter * 9)

    def test_a_list_in_the_mail_itself_stays(self):
        raw = mail("Before.\r\n%s\r\nAfter the larkspur." % TRAILER.decode())
        self.assertIn("After the larkspur.", self.emlx(emlx(raw)).text)
        self.assertIn("After the larkspur.", self.emlx(emlx(raw, 7)).text)

    def test_a_right_length_without_marks_behind_it(self):
        raw = mail("Before.\r\n%s\r\nAfter the larkspur." % TRAILER.decode())
        for behind in (b"", b"\n", b" \r\n\n"):
            self.assertEqual(self.emlx(emlx(raw, trailer=behind)), self.eml(raw))

    def test_marks_in_a_binary_list(self):
        raw, marks = mail("The quincewort"), plistlib.dumps(MARKS, fmt=plistlib.FMT_BINARY)
        p = self.file(emlx(raw, trailer=marks), "0007.emlx")
        self.assertIsNone(sniff.takes(K.KINDS[".emlx"], p))
        self.assertEqual(there(saved.text(p)), self.eml(raw))
        for data in (emlx(raw, trailer=marks[:8] + b"\0\1\2\3" * 90 + b"x" * 32), marks, emlx(b"\0\1" * 90, trailer=marks)):
            self.assertEqual(sniff.takes(K.KINDS[".emlx"], self.file(data, "0008.emlx")), "unreadable")
        self.assertEqual(sniff.takes(K.KINDS[".csv"], p), "unreadable")

    def test_what_is_no_mail(self):
        for data in (b"12\nonly words\n", b"0\n" + TRAILER, TRAILER, b"\n", b"5", b"no mail, just words\nand more\n", b""):
            self.refused(data, "0007.emlx")

    def test_without_its_attachments(self):
        """A .partial.emlx says where they were, in headers alone."""
        raw = (b"From: Ada <ada@example.org>\nSubject: Garden\nMIME-Version: 1.0\n"
               b"Content-Type: multipart/mixed; boundary=B\n\n"
               b"--B\nContent-Type: text/plain\n\nThe quincewort\n--B\nContent-Type: application/pdf; name=plan.pdf\n"
               b"Content-Disposition: attachment\nX-Apple-Content-Length: 48370\n\n\n--B--\n")
        got = there(saved.text(self.file(emlx(raw), "0007.partial.emlx")))
        self.assertEqual(got, self.eml(raw))
        self.assertTrue(got.text.endswith("\n\nThe quincewort"))

    def test_a_long_one_is_cut_as_an_eml(self):
        raw = mail("word\r\n" * 60)
        with mock.patch.object(M, "MOST_LINES", 20), mock.patch.object(M, "FEW", 300):
            got = self.emlx(emlx(raw))
            self.assertEqual(got, self.eml(raw))
        self.assertLess(got.text.count("word"), 60)

    def test_an_html_body_that_takes_too_long(self):
        raw = mail("<p>The quincewort</p>", kind="text/html")
        self.assertFalse(self.emlx(emlx(raw)).late)
        raw = mail("<a href=x>y</a>" * 200_000, kind="text/html")
        with mock.patch.object(M.markup, "HTML_SECONDS", 0.05):
            got = self.emlx(emlx(raw))
        self.assertTrue(got.late)
        self.assertEqual(got.heads[2], "Garden")

    def test_three_thousand_broken_ones(self):
        r, raw = random.Random(4), mail("The quincewort is in bloom.\r\n" * 5)
        good, n = emlx(raw), 0
        for i in range(3000):
            data = broken(r, good)
            try:
                got = self.emlx(data)
            except Refused:
                n += 1
                continue
            if TRAILER in data:                          # it is whole and at the end, or something is written after it
                self.assertNotIn("date-last-viewed", got.text, data[:40])
        self.assertLess(n, 1000)


def broken(r, good):
    data = bytearray(good)
    for _ in range(r.choice((1, 1, 2, 8, 40))):
        at = r.randrange(len(data))
        what = r.randrange(5)
        if what == 0:
            data[at] = r.randrange(256)
        elif what == 1:
            del data[at:at + r.choice((1, 3, 50))]
        elif what == 2:
            data[at:at] = bytes(r.randrange(256) for _ in range(r.choice((1, 4, 30))))
        elif what == 3:
            data[-r.randrange(1, 40)] = r.choice((0, 1, 255, 127, 8))
        elif r.random() < 0.2:
            del data[at:]
        if len(data) < 45:
            break
    return bytes(data)


class Archives(Case):
    def test_the_text_of_the_same_page(self):
        for what, raw in H.pages(5, 200):
            for binary in (True, False):
                with self.subTest(what, binary=binary):
                    p = self.file(webarchive(raw, binary=binary), "0007.webarchive")
                    self.assertIsNone(sniff.takes(K.KINDS[".webarchive"], p))
                    self.assertEqual(there(saved.text(p)), self.html(raw))

    def test_title_and_links(self):
        for binary in (True, False):
            got = self.archive(webarchive(PAGE, binary=binary))
            self.assertEqual((got.title, got.links), ("Beds", ("plan.numbers",)))
            self.assertIn("quincewort", got.text)
            self.assertNotIn("example.org", repr(got))   # an .html file doesn't say where it is from

    def test_the_charset_of_the_list(self):
        words = "S%s heron" % chr(0xe9)
        for charset, codec in (("ISO-8859-1", "latin-1"), ("windows-1252", "cp1252"), ("utf-16le", "utf-16-le"),
                               ("UTF-8", "utf-8"),
                               (None, "utf-8"), ("no such", "utf-8")):
            for binary in (True, False):
                got = self.archive(webarchive(("<p>%s</p>" % words).encode(codec), charset=charset, binary=binary))
                self.assertEqual(got.text.strip(), words, charset)

    def test_the_main_resource_alone(self):
        def sub(words, mime="text/html"):
            return resource(("<p>%s</p>" % words).encode(), mime)
        frame = {"WebMainResource": sub("larkspur"), "WebSubresources": [sub("billhook")]}
        for binary in (True, False):
            got = self.archive(webarchive(PAGE, binary=binary, others=[sub("marrowfat"), sub("salsify", "image/png")],
                                          WebSubframeArchives=[frame], AAA=sub("teasel")))
            self.assertEqual(got, self.html(PAGE.encode()))

    def test_plain_text(self):
        for binary in (True, False):
            got = self.archive(webarchive("a <b>quincewort</b>\r\nand\rmore", "Text/Plain; charset=x", binary=binary))
            self.assertEqual(got, child.Text("a <b>quincewort</b>\nand\nmore"))

    def test_what_is_no_page(self):
        for binary in (True, False):
            for mime in ("image/png", "application/pdf", "text/css", "text/javascript", "", None, 7, b"text/html"):
                self.refused(webarchive(PAGE, mime, binary=binary))
            fmt = plistlib.FMT_BINARY if binary else plistlib.FMT_XML
            main = resource(PAGE.encode())
            for whole in ({}, [], "words", {"WebMainResource": 7}, {"WebMainResource": [main]}, [{"WebMainResource": main}],
                          {"Other": {"WebMainResource": main}}, {"WebMainResource": resource(PAGE)},
                          {"WebMainResource": resource(None)}, {"WebSubresources": [main]}):
                self.refused(plistlib.dumps(whole, fmt=fmt))

    def test_a_page_that_takes_too_long(self):
        long = "<title>t</title>" + "<a href=x>y</a>" * 200_000
        with mock.patch.object(PG.markup, "HTML_SECONDS", 0.05):
            for binary in (True, False):
                self.assertEqual(self.archive(webarchive(long, binary=binary)), child.Text(late=True))

    def test_three_thousand_broken_ones(self):
        r = random.Random(4)
        for binary in (True, False):
            good, n = webarchive(PAGE, binary=binary, others=[resource(b"x" * 90, "image/png")]), 0
            for i in range(3000):
                try:
                    got = self.archive(broken(r, good))
                    self.assertIsInstance(got, child.Text)
                except Refused:
                    n += 1
            self.assertGreater(n, 100)
            self.assertLess(n, 2900)


class Hostile(Case):
    """Lists no honest program writes. `binary` puts one together from its objects."""

    def binary(self, objects, top=0, count=None, wide=2, ref=2, table=None):
        out, at = bytearray(b"bplist00"), []
        for o in objects:
            at.append(len(out))
            out += o
        table = len(out) if table is None else table
        out += b"".join(a.to_bytes(wide, "big") for a in at)
        return bytes(out) + b"\0" * 6 + struct.pack(
            ">BBQQQ", wide, ref, len(objects) if count is None else count, top, table)

    @staticmethod
    def word(s):
        return b"\x5f\x11" + struct.pack(">H", len(s)) + s.encode("ascii")

    @staticmethod
    def dic(*refs):
        return bytes([0xd0 | len(refs) // 2]) + struct.pack(">%dH" % len(refs), *refs)

    def objects(self, *more):
        """A sound archive: 0 the list, 1 the main resource."""
        return [self.dic(2, 1), self.dic(3, 5, 4, 6), self.word("WebMainResource"), self.word("WebResourceData"),
                b"\x4f\x11" + struct.pack(">H", len(PAGE)) + PAGE.encode(), self.word("WebResourceMIMEType"),
                self.word("text/html")] + list(more)

    def test_a_sound_one(self):
        self.assertIn("quincewort", self.archive(self.binary(self.objects())).text)

    def test_deep_and_in_circles(self):
        """What isn't the main resource is never followed."""
        o = self.objects(self.word("WebSubresources"), b"\xa1\x00\x08")            # a list that holds itself
        o[0] = self.dic(2, 7, 1, 8)
        self.assertIn("quincewort", self.archive(self.binary(o)).text)
        o = self.objects(self.word("deep"))
        o[0] = self.dic(2, 7, 1, 8)
        o += [b"\xa1" + struct.pack(">H", i + 1) for i in range(8, 20000)] + [b"\x08"]
        self.assertIn("quincewort", self.archive(self.binary(o, wide=3)).text)
        o = self.objects()
        o[1] = self.dic(3, 5, 0, 6)                      # the page is the list itself
        self.refused(self.binary(o))
        o[0] = self.dic(2, 0)
        self.refused(self.binary(o))

    def test_a_mark_of_another_kind(self):
        o = self.objects()
        listed = b"\xa2" + self.dic(3, 5, 4, 6)[1:]            # a list where the resource stands
        self.refused(self.binary([o[0], listed] + o[2:]))
        size = struct.pack(">H", len(PAGE))
        for count in (b"\x51" + size, b"\x14" + bytes(14) + size):      # no number, and one of sixteen bytes
            self.refused(self.binary(o[:4] + [b"\x4f" + count + PAGE.encode()] + o[5:]))

    def test_huge_counts(self):
        o = self.objects()
        for bad in (b"\x4f\x13" + b"\x7f" * 8, b"\x4f\x12\x7f\xff\xff\xff", b"\x4f\x14" + b"\xff" * 16, b"\x4f\x5f",
                    b"\x4f"):
            self.refused(self.binary(o[:4] + [bad] + o[5:]))
        self.refused(self.binary([b"\xdf\x13" + b"\x7f" * 8] + o[1:]))
        self.refused(self.binary([b"\xdf\x11\x03\xe9" + b"\0\2" * 1001 + b"\0\1" * 1001] + o[1:]))
        for given in (dict(count=2 ** 63), dict(top=2 ** 63), dict(top=99), dict(table=2 ** 63), dict(table=0),
                      dict(wide=0), dict(ref=0), dict(count=0)):
            self.refused(self.tail(self.binary(o), **given))
        self.refused(b"bplist00")
        self.refused(b"bplist00" + b"\0" * 40)

    @staticmethod
    def tail(data, **given):
        names = ("wide", "ref", "count", "top", "table")
        have = dict(zip(names, struct.unpack(">BBQQQ", data[-26:])), **given)
        return data[:-26] + struct.pack(">BBQQQ", *(have[n] for n in names))

    def test_more_than_is_read(self):
        with mock.patch.object(saved, "MOST", 50):
            self.refused(self.binary(self.objects()))

    def xml(self, before="", doctype=None, inside=PAGE, more=""):
        doctype = '<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">' \
            if doctype is None else doctype
        return ('<?xml version="1.0" encoding="UTF-8"?>\n%s<plist version="1.0"><dict>%s<key>WebMainResource</key><dict>'
                '<key>WebResourceData</key><data>%s</data><key>WebResourceMIMEType</key><string>text/html%s</string></dict>'
                '</dict></plist>' % (doctype, before, base64.b64encode(inside.encode()).decode(), more)).encode()

    def test_a_doctype(self):
        self.assertIn("quincewort", self.archive(self.xml()).text)
        self.assertIn("quincewort", self.archive(self.xml(doctype="")).text)
        laugh = "".join('<!ENTITY a%d "%s">' % (i, "&a%d;" % (i - 1) * 9 if i else "ha") for i in range(12))
        for doctype in ("<!DOCTYPE plist []>", "<!DOCTYPE plist [<!ENTITY a 'text/html'>]>",
                        "<!DOCTYPE plist [%s]>" % laugh, "<!DOCTYPE other SYSTEM 'plist'>",
                        "<!DOCTYPE plist SYSTEM 'x' [<!ENTITY % a SYSTEM 'file:///etc/hosts'> %a;]>"):
            self.refused(self.xml(doctype=doctype))
        got = self.archive(self.xml(before="<key>a</key><string>&nowhere;</string>"))      # declared nowhere: nothing
        self.assertIn("quincewort", got.text)
        self.refused(self.xml(doctype="", before="<key>a</key><string>&nowhere;</string>"))

    def test_deep(self):
        self.assertIn("quincewort", self.archive(self.xml("<key>a</key>" + "<array>" * 200 + "</array>" * 200)).text)
        self.refused(self.xml("<key>a</key>" + "<array>" * 100000 + "</array>" * 100000))

    def test_what_stands_after_it_isnt_read(self):
        data = self.xml()
        at = data.index(b"</dict></dict>") + len(b"</dict>")
        broken = data[:at] + b"<key>a</key>" + b" " * 200000 + b"<array>" * 100 + b"</wrong>"
        self.assertIn("quincewort", self.archive(broken).text)

    def test_a_long_page_is_whole_or_refused(self):
        page = "<!--%s--><p>The last quincewort</p>" % ("x" * 1_600_000)
        for data in (webarchive(page, binary=False), webarchive(page)):
            self.assertIn("The last quincewort", self.archive(data).text)
            with mock.patch.object(saved, "MOST", len(page)):
                self.archive(data)
            for most in (len(page) - 1, 600_000):
                with mock.patch.object(saved, "MOST", most):
                    self.refused(data)
        data = self.xml().replace(b"<data>", b"<data>" + b" " * 5000)
        self.assertIn("quincewort", self.archive(data).text)
        with mock.patch.object(saved, "MOST", 2510):     # few bytes, but more characters than are kept
            self.refused(data)

    def test_the_longest_page_fits_the_memory_a_reader_has(self):
        p = self.file(b"", "0007.webarchive")
        out = subprocess.run([sys.executable, "-I", "-B", "-c", PEAK, str(SRC), p], check=True, timeout=120,
                             stdout=subprocess.PIPE).stdout
        self.assertLess(int(out), 350_000_000)


SRC = Path(saved.__file__).resolve().parents[2]
PEAK = """
import resource, sys
sys.path.insert(0, sys.argv[1])
from hayfind.readers import saved
line = b"\\t" * 4 + b"PHA+" * 17 + b"\\n"
with open(sys.argv[2], "wb") as f:
    f.write(b"<plist><dict><key>WebMainResource</key><dict><key>WebResourceData</key><data>")
    for _ in range(saved.MOST // 51 // 1000):
        f.write(line * 1000)
    f.write(b"</data><key>WebResourceMIMEType</key><string>text/plain</string></dict></dict></plist>")
with open(sys.argv[2], "rb") as f:
    assert len(saved._of_xml(f)["WebResourceData"][1]) > 0.99 * saved.MOST
print(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * (1 if sys.platform == "darwin" else 1024))
"""


if __name__ == "__main__":
    unittest.main()
