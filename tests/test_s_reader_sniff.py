"""test_s_reader_sniff.py: a file is known by what it holds, not by its name (readers/sniff.py).

    scripts/run-tests.sh test_s_reader_sniff

Every file is made here: the old containers sector by sector (container()), the rest as bytes.
"""
from __future__ import annotations

import gzip
import io
import os
import plistlib
import random
import struct
import tarfile
import time
import unittest
import zlib
from unittest import mock

from _harness import require_temp_home, temp_tree
_T = temp_tree("ls-sniff-")
require_temp_home("test_s_reader_sniff")

import _reader_process as RP  # noqa: E402

from hayfind.readers import kinds as K  # noqa: E402
from hayfind.readers import sniff as S  # noqa: E402

PAGE = "<html><body><p>An invented page</p></body></html>"
WEB = {"WebMainResource": {"WebResourceData": PAGE.encode(), "WebResourceMIMEType": "text/html",
                           "WebResourceURL": "http://127.0.0.1:9/"}}
WORDML = ('<?xml version="1.0"?>\n<?mso-application progid="Word.Document"?>\n'
          '<w:wordDocument xmlns:w="http://schemas.microsoft.com/office/word/2003/wordml"/>')
MANIFEST = ('<?xml version="1.0"?><manifest:manifest xmlns:manifest="urn:x"><manifest:file-entry>%s'
            '</manifest:file-entry></manifest:manifest>')
HEADING = b'<?xml version="1.0" encoding="UTF-8"?>\n'
END, FREE, TABLE = 0xFFFFFFFE, 0xFFFFFFFF, 0xFFFFFFFD


def container(streams, cut_table=False):
    """An old container with these streams ({name: bytes}), each at least 4096 bytes long."""
    body, chain, entries = [], [], []

    def put(data):
        n = (len(data) + 511) // 512
        first = len(chain)
        chain.extend(list(range(first + 1, first + n)) + [END])
        body.append(data.ljust(n * 512, b"\0"))
        return first
    for name, data in streams.items():
        entries.append((name, 2, put(data.ljust(4096, b"\0")), max(4096, len(data))))
    raw = b""
    for name, kind, first, size in [("Root Entry", 5, END, 0)] + entries:
        n = (name + "\0").encode("utf-16-le")
        raw += n.ljust(64, b"\0") + struct.pack("<HBBLLL", len(n), kind, 1, FREE, FREE, FREE) + bytes(36) + struct.pack(
            "<LLL", first, size, 0)
    root = put(raw.ljust(-(-len(raw) // 512) * 512, b"\0"))
    at = len(chain)
    chain.append(TABLE)
    if cut_table:                                        # the list goes on in a sector that isn't in the table
        chain[root] = 60_000
    table = struct.pack("<%dL" % len(chain), *chain).ljust(512, b"\xff")
    head = S._OLE + bytes(16) + struct.pack("<HHHHH", 62, 3, 0xFFFE, 9, 6) + bytes(10) + struct.pack(
        "<LLLLLLLL", 1, root, 0, 4096, END, 0, END, 0) + struct.pack("<L", at)
    return head.ljust(512, b"\xff") + b"".join(body) + table


def tar():
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w") as t:
        info = tarfile.TarInfo("a.txt")
        info.size = 4
        t.addfile(info, io.BytesIO(b"text"))
    return out.getvalue()


WORD_HEAD = b"\xec\xa5" + bytes(9)
DOC = container({"WordDocument": WORD_HEAD + b"\0" + bytes(100), "1Table": b""})
# what: (bytes, content, why under a Word ending)
FILES = {
    "docx": (RP.small_docx("words"), S.ZIP, None),
    "a zip cut short": (RP.small_docx("words")[:-40], S.ZIP, None),
    "doc": (DOC, S.OLE, None),
    "a doc whose list breaks off": (container({"WordDocument": WORD_HEAD + b"\0"}, cut_table=True), S.OLE, None),
    "a doc with a password": (container({"WordDocument": WORD_HEAD + b"\1"}), S.OLE, "locked"),
    "a locked docx": (container({"EncryptionInfo": b"", "EncryptedPackage": b"x"}), S.OLE, "locked"),
    "an old workbook": (container({"Workbook": b""}), S.OLE, "unreadable"),
    "a container cut short": (DOC[:600], S.OLE, "unreadable"),
    "rtf": (b"{\\rtf1\\ansi words}", S.RTF, None),
    "a page": (PAGE.encode(), S.HTML, None),
    "a page after spaces": (b"\xef\xbb\xbf\r\n  " + PAGE.encode(), S.HTML, None),
    "a page in UTF-16": (PAGE.encode("utf-16"), S.HTML, None),
    "xhtml": (('<?xml version="1.0"?>' + PAGE).encode(), S.HTML, None),
    "word 2003": (WORDML.encode(), S.XML, None),
    "text": ("Straße, naïve\nand more".encode("utf-8"), S.TEXT, None),
    "text in Latin-1": ("Straße, naïve\nand more".encode("latin-1"), S.TEXT, None),
    "text in UTF-16": ("Straße".encode("utf-16"), S.TEXT, None),
    "text in UTF-16 without its mark": ("An invented letter to nobody".encode("utf-16-le"), S.TEXT, None),
    "the other UTF-16": ("An invented letter to nobody".encode("utf-16-be"), S.TEXT, None),
    "a page in UTF-16 without its mark": (PAGE.encode("utf-16-le"), S.HTML, None),
    "text filled up with zeros": (b"An invented letter\r\n" + b"\0" * 1000, S.TEXT, None),
    "zeros in the middle": (b"\0" * 30 + b"An invented letter\r\n" + b"\0" * 90 + b"goes on for a line or two, and ends", S.TEXT, None),
    "a DOS text": (b"\x15 12 of an invented act\r\n" + b"Its first line has forty letters or more.\r\n" * 3 + b"\x01\x02"
                   b"\x1a", S.TEXT, None),
    "an older text filled up with zeros": (b"An invented stra\xdfe" + b"\0" * 100, S.TEXT, None),
    "a printout with every letter twice": (b"N\bNA\bAM\bME\bE " * 30, S.TEXT, None),
    "a printout": (b"N\bNA\bAM\bME\bE of an invented command", S.TEXT, None),
    "xhtml that speaks of plist": (b'<?xml version="1.0"?>\n<!DOCTYPE html PUBLIC "x" "y">\n<html><body><p>how a '
                                   b'<![CDATA[<plist version="1.0">]]> begins</p></body></html>', S.HTML, None),
    "a remark that speaks of plist": (b'<?xml version="1.0"?><!-- <plist> --><doc><p>words</p></doc>', S.XML, None),
    "words after an xml heading": (HEADING + b"Export of an invented day\n" + PAGE.encode(), S.XML, None),
    "a mark of Word's own after one": (HEADING + b"<![if !vml]><![endif]>" + PAGE.encode(), S.XML, None),
    "a remark that ends as in a page": (HEADING + b"<!-- a remark --!>\n" + PAGE.encode(), S.XML, None),
    "words, and a long page": (HEADING + b"words " * (S.PROLOG // 6) + PAGE.encode(), S.XML, None),
    "words that begin like a picture": (b"GIF8 is no picture, and GIF90a isn't one", S.TEXT, None),
    "words that begin like a bitmap": (b"BM is short for an invented name", S.TEXT, None),
    "words that begin like a sound": (b"RIFF is WAVE, or is it?", S.TEXT, None),
    "fields with a zero between them": (b"name\0town\0street here\0" * 30, S.TEXT, None),
    "lines filled up with zeros": (b"some words\0\0\0" * 40, S.TEXT, None),
    "fields cut in a letter": ((b"name\0town\0" * S.HEAD)[:S.HEAD - 1] + b"\xce\xb1", S.TEXT, None),
    "marks around bold words": (b"\x02Title\x02\r\nthe \x13under\x13 words\r\n" * 3, S.TEXT, None),
    "empty": (b"", S.EMPTY, None),
    "a web archive": (plistlib.dumps(WEB, fmt=plistlib.FMT_BINARY), S.PLIST, "unreadable"),
    "a web archive in XML": (plistlib.dumps(WEB), S.PLIST, "unreadable"),
    "one after spaces": (b"\n\n  " + plistlib.dumps(WEB), S.PLIST, "unreadable"),
    "one without a heading": (plistlib.dumps(WEB).split(b"\n", 2)[2], S.PLIST, "unreadable"),
    "one in UTF-16": (plistlib.dumps(WEB).decode().replace("UTF-8", "UTF-16").encode("utf-16"), S.PLIST, "unreadable"),
    "one behind a remark": (plistlib.dumps(WEB).replace(b"<plist", b"<!-- %s --><plist" % (b"x" * 9000), 1), S.PLIST,
                            "unreadable"),
    "one behind a longer remark": (plistlib.dumps(WEB).replace(
        b"<plist", b"<!-- %s --><plist" % (b"x" * (S.PROLOG + 9)), 1), S.PLIST, "unreadable"),
    "one behind another heading": (b"<?xml version='1.0'?><!DOCTYPE html [ <!ENTITY a \"b]\"> ]>" + plistlib.dumps(
        WEB)[plistlib.dumps(WEB).index(b"<plist"):], S.PLIST, "unreadable"),
    "one in UTF-16 without its mark": (plistlib.dumps(WEB).decode().encode("utf-16-le"), S.PLIST, "unreadable"),
    "one behind a zero": (b"\0" + plistlib.dumps(WEB), S.PLIST, "unreadable"),
    "one behind words": (plistlib.dumps(WEB).replace(b"<plist", b"words <plist", 1), S.PLIST, "unreadable"),
    "one behind Word's own mark": (plistlib.dumps(WEB).replace(b"<!DOCTYPE", b"<![if !vml]><!DOCTYPE", 1), S.PLIST,
                                   "unreadable"),
    "one behind a remark in a remark": (plistlib.dumps(WEB).replace(b"<plist", b"<!-- a --!> --><plist", 1), S.PLIST,
                                        "unreadable"),
    "a remark without an end in sight": (HEADING + b"<!-- a --!>" + b"x" * S.PROLOG, S.PLIST, "unreadable"),
    "nothing but spaces in sight": (HEADING + b" " * S.PROLOG, S.PLIST, "unreadable"),
    "a page with zeros in it": (b"<p>some\0words\0here\0</p>" * 9, S.OTHER, "unreadable"),
    "fields of something else": (b"name\0town\0\xff\xfe\xfd\0" * 30, S.OTHER, "unreadable"),
    "more zeros than fields have": (b"a\0bcd\0" * 40, S.OTHER, "unreadable"),
    "a GIF": (b"GIF89a" + b"\x80\x81" * 900, S.OTHER, "unreadable"),
    "an older GIF": (b"GIF87a" + b"\x80\x81" * 900, S.OTHER, "unreadable"),
    "a TIFF": (b"II*\0" + b"\x80\x81" * 900, S.OTHER, "unreadable"),
    "the other TIFF": (b"MM\0*" + b"\x80\x81" * 900, S.OTHER, "unreadable"),
    "a sound": (b"RIFF\x24\x80\1\0WAVEfmt " + b"\x80\x81" * 900, S.OTHER, "unreadable"),
    "a bitmap": (b"BM" + struct.pack("<LLLLll", 60054, 0, 54, 40, 100, 100) + b"\xff" * 6000, S.OTHER, "unreadable"),
    "compressed data": (zlib.compress(random.Random(4).getrandbits(40000).to_bytes(5000, "big")), S.OTHER, "unreadable"),
    "a pdf": (RP.pdf("words"), S.OTHER, "unreadable"),
    "a picture": (b"\x89PNG\r\n\x1a\n\0\0\0\rIHDR", S.OTHER, "unreadable"),
    "gzip": (gzip.compress(b"words"), S.PACKED, "unreadable"),
    "tar": (tar(), S.TAR, "unreadable"),
    "bytes": (bytes(range(256)) * 4, S.OTHER, "unreadable"),
}


class Case(unittest.TestCase):
    def setUp(self):
        self.dir = RP.tmpdir(self)

    def file(self, data, name="0001.docx"):
        p = self.dir / name
        p.write_bytes(data)
        return str(p)


class TestAWordEnding(Case):
    def test_every_content(self):
        for what, (data, content, why) in FILES.items():
            for ext in (".docx", ".doc", ".odt", ".rtf"):
                with self.subTest(what, ext=ext):
                    self.assertEqual(S.word(self.file(data, "0001" + ext)), (content, why))

    def test_an_open_document_with_a_password(self):
        for inside, why in (("", None), ("<manifest:encryption-data/>", "locked")):
            p = self.file(RP.zipped([("mimetype", "application/vnd.oasis.opendocument.text"), ("content.xml", "<a/>"),
                                     ("META-INF/manifest.xml", MANIFEST % inside)]))
            self.assertEqual(S.word(p), (S.ZIP, why))

    def test_a_part_that_unpacks_to_a_thousand_times_its_size(self):
        p = self.file(RP.zipped([("word/document.xml", b" " * 12_000_000)]))
        self.assertEqual(S.word(p), (S.ZIP, "unreadable"))

    def test_it_can_be_ended(self):
        """What asks whether this step has to end is asked while a list is read."""
        class End(Exception):
            pass

        def end():
            raise End
        for data in (DOC, FILES["docx"][0]):
            p = self.file(data)
            with self.subTest(data[:4]), mock.patch.object(S, "heed", end), self.assertRaises(End):
                S.word(p)

    def test_a_link_isnt_followed(self):
        self.file(b"{\\rtf1 words}", "real.rtf")
        os.symlink("real.rtf", str(self.dir / "link.rtf"))
        with self.assertRaises(OSError):
            S.word(str(self.dir / "link.rtf"))


class TestAKind(Case):
    def test_a_kind_gets_only_what_it_may_hold(self):
        book = RP.zipped([("xl/workbook.xml", "<workbook/>")])
        data = dict({k: v[0] for k, v in FILES.items()}, book=book)
        fits = {".xlsx": {"book": None, "docx": None, "a locked docx": "locked"}, ".zip": {"book": None, "docx": None},
                ".csv": {"text": None, "text in UTF-16": None, "empty": None, "a page": None},
                ".xls": {"doc": None, "an old workbook": None, "a page": None, "text": None, "text in UTF-16": None, "book": None,
                         "docx": None, "a locked docx": "locked"},
                ".ppt": {"doc": None, "an old workbook": None, "book": None, "docx": None, "a locked docx": "locked"},
                ".webarchive": {"a web archive": None, "a web archive in XML": None}, ".tar": {"tar": None},
                ".gz": {"gzip": None}, ".emlx": {"text": None, "text in UTF-16": None}}
        for ext, good in fits.items():
            for what in ("book", "docx", "doc", "a locked docx", "an old workbook", "text", "text in UTF-16", "a page",
                         "a web archive", "a web archive in XML", "tar", "gzip", "a pdf", "a picture", "bytes"):
                with self.subTest(what, ext=ext):
                    got = S.takes(K.KINDS[ext], self.file(data[what]))
                    want = good.get(what, "unreadable")
                    self.assertEqual(got, "locked" if what == "a locked docx" else want)
        self.assertIsNone(S.takes(K.KINDS[".csv"], self.file(b"")))
        self.assertEqual(S.takes(K.KINDS[".xlsx"], self.file(b"")), "unreadable")
        self.assertEqual(S.takes(K.KINDS[".xlsx"], self.file(book[:-30])), "unreadable")

    def test_a_folder(self):
        self.assertIsNone(S.takes(K.KINDS[".pages"], str(self.dir)))
        self.assertEqual(S.takes(K.KINDS[".xlsx"], str(self.dir)), "unreadable")


class TestBrokenFiles(Case):
    def test_three_thousand_broken_files(self):
        """It looks in the main process: whatever a file holds, it answers, and at once."""
        r = random.Random(18)
        odt = RP.zipped([("mimetype", "application/vnd.oasis.opendocument.text"), ("content.xml", "<a/>"),
                         ("META-INF/manifest.xml", MANIFEST % "<manifest:encryption-data/>")])
        good = [DOC, FILES["a locked docx"][0], FILES["a doc whose list breaks off"][0], odt, FILES["docx"][0],
                FILES["word 2003"][0], FILES["a web archive in XML"][0], FILES["a page in UTF-16"][0]]
        known = {S.ZIP, S.OLE, S.RTF, S.PLIST, S.PACKED, S.TAR, S.HTML, S.XML, S.TEXT, S.OTHER, S.EMPTY}
        t = time.monotonic()
        for n in range(3000):
            data = bytearray(good[n % len(good)])
            how = n // len(good) % 3
            if how == 0:
                del data[r.randrange(len(data)):]
            else:
                for _ in range(r.choice((1, 4, 30))):
                    at = r.randrange(len(data) if how == 1 else min(len(data), 600))
                    data[at] = r.choice((0, 0xFF, r.randrange(256)))
            with self.subTest(n):
                p = self.file(bytes(data))
                content, why = S.word(p)
                self.assertIn(content, known)
                self.assertIn(why, (None, "locked", "unreadable"))
                for ext in (".xlsx", ".xls", ".ppt", ".csv", ".pages"):
                    self.assertIn(S.takes(K.KINDS[ext], p), (None, "locked", "unreadable"))
        self.assertLess(time.monotonic() - t, 60)

    def test_no_shape_takes_long(self):
        """A megabyte of each shape a pattern or a loop could go over again and again."""
        n, named = S.PROLOG, b"<!DOCTYPE "
        shapes = {"a name without an end": named + b"a" * n, "a name, then brackets": named + b"a" * n + b"[" + b"] " * n,
                  "a name of half the length": named + b"a" * (n // 2) + b"[" + b"] " * n,
                  "names": named + b"a " * n, "quotes": named + b'a"' * n, "spaces after the name": named + b"a" + b" " * n,
                  "spaces before the name": b"<!DOCTYPE" + b" " * n, "brackets": named + b"a[" + b"] " * n,
                  "brackets and spaces": named + b"a[" + (b"]" + b" " * 999) * 1000,
                  "a bracket and spaces": named + b"a[]" + b" " * n,
                  "doctypes": named * n, "remarks without an end": b"<!--" * n, "remarks": b"<!---->" * n,
                  "remarks that end otherwise": b"<!-- --!>" * n, "one of dashes": b"<!--" + b"-" * n,
                  "instructions": b" <??>" * n, "instructions without an end": b"<?" * n,
                  "question marks": b"<?" + b"?" * n,
                  "one long element": b"<" + b"a" * n, "colons": b"<" + b":" * n, "openings": b"<" * n, "spaces": b" " * n,
                  "zeros": b"a" + b"\0" * n, "zeros in sevens": b"a" + (b"\0" * 7 + b"a") * n,
                  "no UTF-8": b"<a" + b"\xff" * n,
                  "half a letter": b"<a" + b"\xe2\x82" * n, "ends of a list": b"PK\3\4" + b"PK\5\6" * n}
        shapes = {k: v[:n + 60] for k, v in shapes.items()}
        shapes.update({"after a heading: " + k: HEADING + v for k, v in shapes.items() if v.startswith(b"<")})
        shapes.update({"in UTF-16: " + k: v.decode("latin-1").encode("utf-16")[:n + 60] for k, v in shapes.items()
                       if v.startswith(b"<")})
        took = RP.seconds(self, shapes, "sniff.word(path)")
        self.assertEqual({k: v for k, v in took.items() if v > 2}, {})

    def test_lists_that_go_round(self):
        """A list of streams, and a table, that name themselves."""
        n = len(DOC) // 512 - 1                          # its last sector is the table
        round_ = bytearray(DOC)
        struct.pack_into("<%dL" % n, round_, n * 512, *([struct.unpack_from("<L", DOC, 48)[0]] * n))
        table = bytearray(DOC)
        struct.pack_into("<L", table, 48, 200_000)       # the list begins far outside
        struct.pack_into("<L", table, 68, 0)
        for data in (round_, table):
            t = time.monotonic()
            S.word(self.file(bytes(data)))
            self.assertLess(time.monotonic() - t, 5)


if __name__ == "__main__":
    unittest.main()
