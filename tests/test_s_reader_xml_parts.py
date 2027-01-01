"""test_s_reader_xml_parts.py: XML parts as a stream (readers/xml_parts.py): the same text as ElementTree's for honest
ones, and an end within bounds for hostile ones.

    scripts/run-tests.sh test_s_reader_xml_parts
"""
from __future__ import annotations

import os
import random
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from _harness import SRC, require_temp_home, temp_tree
_T = temp_tree("ls-xml-")
require_temp_home("test_s_reader_xml_parts")

from _xml_same import difference  # noqa: E402
from _zip_parts import Part, write  # noqa: E402

from hayfind.readers import unpack as U, xml_parts as X  # noqa: E402
from hayfind.readers.xml_parts import END, START, TEXT  # noqa: E402

OPEN = "http://schemas.openxmlformats.org/"
STRICT = "http://purl.oclc.org/ooxml/"
SHEET = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<worksheet xmlns="%s" xmlns:r="%s" xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006"
  xmlns:x14ac="http://schemas.microsoft.com/office/spreadsheetml/2009/9/ac"><sheetData>
<row r="1" x14ac:dyDescent="0.2"><c r="A1" t="inlineStr"><is><t xml:space="preserve"> Forty &amp; one &#x263A; </t></is>
</c><c r="C1" s="3"><v>46095</v></c></row></sheetData><!-- a note --><drawing r:id="rId1"/>
<mc:AlternateContent><mc:Choice Requires="x14"><legacyDrawing r:id="rId2"/></mc:Choice><mc:Fallback><extLst/>
</mc:Fallback></mc:AlternateContent></worksheet>"""
ODS = """<?xml version="1.0" encoding="UTF-8"?>
<office:document-content xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0"
  xmlns:t="urn:oasis:names:tc:opendocument:xmlns:table:1.0" xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0"
  xmlns:calcext="urn:org:documentfoundation:names:experimental:calc:xmlns:calcext:1.0"><office:body><office:spreadsheet>
<t:table t:name="Orders"><t:table-row><t:table-cell office:value-type="float" office:value="40"
calcext:value-type="float"><text:p>Forty<text:s text:c="2"/><text:span>oak</text:span> chairs</text:p></t:table-cell>
<t:table-cell t:number-columns-repeated="1000000000"/></t:table-row></t:table></office:spreadsheet></office:body>
</office:document-content>"""
NOISE = (b"<", b">", b"&", b"/", b"\0", b"\xff", b'"', b"<!", b"x")


class Pieces(object):
    def __init__(self, data, size=U.PIECE):
        self.data, self.size, self.at = data, size, 0

    def read(self):
        out = self.data[self.at:self.at + self.size]
        self.at += len(out)
        return out


def got(data, size=U.PIECE):
    return list(X.events(Pieces(data if isinstance(data, bytes) else data.encode(), size)))


def text(data):
    return [e[1:] for e in got(data) if e[0] == TEXT]


class Case(unittest.TestCase):
    def refused(self, why, data, size=U.PIECE):
        with self.assertRaises(U.Refused) as c:
            got(data, size)
        self.assertEqual(c.exception.why, why)
        self.assertIsNone(c.exception.__cause__)

    def package(self, files):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        p = U.Package(write(os.path.join(d.name, "a.zip"), [Part(n, x.encode() if isinstance(x, str) else x)
                                                           for n, x in files.items()]))
        self.addCleanup(p.close)
        return p


class TestHonest(Case):
    def test_the_events(self):
        self.assertEqual(got('<a b="1">x<c/>y<d>z</d></a>'), [
            (START, "a", {"b": "1"}), (TEXT, "x", True), (START, "c", {}), (END, "c", None), (TEXT, "y", True),
            (START, "d", {}), (TEXT, "z", True), (END, "d", None), (END, "a", None)])

    def test_the_same_as_elementtree(self):
        p = self.package({
            "sheet": SHEET % (OPEN + "spreadsheetml/2006/main", OPEN + "officeDocument/2006/relationships"),
            "ods": ODS, "utf16": ODS.replace("UTF-8", "UTF-16").encode("utf-16"),
            "cdata": "<a>one <![CDATA[<two>]]> three<!-- not this -->, four<?nor this?></a>",
            "long": "<a>" + "Σχ<b>c</b>&amp;\r\n" * 60_000 + "</a>"})
        for name in p.names():
            self.assertIsNone(difference(p, name), name)

    def test_pieces_make_no_difference(self):
        whole = got(ODS)
        for size in (1, 7, 100):
            self.assertEqual(got(ODS, size), whole)
        for encoding in ("utf-16", "utf-16-le", "utf-16-be"):
            data = ODS.replace("UTF-8", "UTF-16").encode(encoding)
            self.assertEqual(got(data if encoding == "utf-16" else "\ufeff".encode(encoding) + data, 3), whole)

    def test_strict_and_transitional_have_one_name(self):
        a = got(SHEET % (OPEN + "spreadsheetml/2006/main", OPEN + "officeDocument/2006/relationships"))
        self.assertEqual(a, got(SHEET % (STRICT + "spreadsheetml/main", STRICT + "officeDocument/relationships")))
        names = [e[1] for e in a if e[0] == START]
        self.assertEqual(names, ["x:worksheet", "x:sheetData", "x:row", "x:c", "x:is", "x:t", "x:c", "x:v", "x:drawing",
                                 "x:legacyDrawing"])
        self.assertIn((START, "x:row", {"r": "1", "?:dyDescent": "0.2"}), a)
        self.assertIn((START, "x:drawing", {"r:id": "rId1"}), a)

    def test_a_prefix_means_nothing(self):
        for e in got('<x:row xmlns:x="urn:made-up" x:r="1"/>'):
            self.assertEqual(e[1], "?:row")
        self.assertIn("table:table", [e[1] for e in got(ODS)])

    def test_one_version_of_each_thing(self):
        mc = '<a xmlns:mc="%smarkup-compatibility/2006">%%s</a>' % OPEN
        choice, fallback = "<mc:Choice>%s</mc:Choice>", "<mc:Fallback>%s</mc:Fallback>"
        both = "<mc:AlternateContent>%s</mc:AlternateContent>"
        for inner, want in ((choice % "<b>new</b>" + fallback % "<b>old<c/></b>", ["new"]),
                            (choice % "<b>new</b>" + choice % "<b>newer</b>" + fallback % "<b>old</b>", ["new"]),
                            (fallback % "<b>old</b>", ["old"]),
                            (choice % ("<b>1</b>" + both % (choice % "<b>2</b>" + fallback % "<b>3</b>") + "<b>4</b>")
                             + fallback % (both % (choice % "<b>5</b>")), ["1", "2", "4"])):
            events = got(mc % (both % inner + "<d>after</d>"))
            self.assertEqual([e[1] for e in events if e[0] == TEXT], want + ["after"])
            self.assertEqual({e[1] for e in events if e[0] == START}, {"a", "b", "d"})
            self.assertEqual(sum(e[0] == START for e in events), sum(e[0] == END for e in events))

    def test_a_reader_may_stop(self):
        stream = Pieces(b"<a>" + b"<b>x</b>" * 100_000 + b"</a>")
        for what, name, _value in X.events(stream):
            if name == "b":
                break
        self.assertLessEqual(stream.at, U.PIECE)


class TestRelations(Case):
    def rels(self, *lines):
        return '<Relationships xmlns="%spackage/2006/relationships">%s</Relationships>' % (OPEN, "".join(
            '<Relationship Id="%s" Type="%s" Target="%s"%s/>' % (i, t, x, ' TargetMode="External"' if e else "")
            for i, t, x, e in lines))

    def test_what_a_part_points_to(self):
        kind, strict = OPEN + "officeDocument/2006/relationships/", STRICT + "officeDocument/relationships/"
        p = self.package({
            "_rels/.rels": self.rels(("rId1", kind + "officeDocument", "ppt/presentation.xml", False)),
            "ppt/_rels/presentation.xml.rels": self.rels(
                ("a", kind + "slide", "slides/slide2.xml", False),
                ("b", strict + "slide", "/ppt/slides/a%20b.xml", False),
                ("c", kind + "slide", "slides/missing.xml", False), ("d", kind + "slide", "../../../etc/hosts", False),
                ("e", kind + "hyperlink", "https://example.org/", True), ("f", kind + "x", "slides/slide2.xml", True),
                ("a", kind + "slide", "presentation.xml", False)),
            "ppt/presentation.xml": "<a/>", "ppt/slides/slide2.xml": "<a/>", "ppt/slides/a b.xml": "<a/>"})
        self.assertEqual(X.relations(p, ""), {"rId1": X.Relation("officeDocument", "ppt/presentation.xml")})
        self.assertEqual(X.relations(p, "ppt/presentation.xml"), {
            "a": X.Relation("slide", "ppt/slides/slide2.xml"), "b": X.Relation("slide", "ppt/slides/a b.xml")})
        self.assertEqual(X.relations(p, "ppt/slides/slide2.xml"), {})

    def test_too_many(self):
        p = self.package({"_rels/.rels": self.rels(*[("r%d" % i, "t/x", "a", False) for i in range(6)]), "a": "<a/>"})
        self.assertEqual(len(X.relations(p, "")), 6)
        with mock.patch.object(X, "MAX_RELATIONS", 5), self.assertRaises(U.Refused) as c:
            X.relations(p, "")
        self.assertEqual(c.exception.why, "too_many")


class TestHostile(Case):
    def test_not_well_formed(self):
        for data in (b"", b"  ", b"<a>", b"<a></b>", b"<a", b"text", b"<a/><b/>", b"<a>&nbsp;</a>", b"<a>\0</a>",
                     b"<a>\xff</a>", b"<n:a/>", b"<a b='1' b='2'/>", b"<a>&#xD800;</a>", b"PK\3\4",
                     b"\xff\xfe<\0a\0>\0\0\xdc<\0/\0a\0>\0", "<a>caf\u00e9</a>".encode("latin-1")):
            self.refused("xml", data)
            self.refused("xml", data, 1)

    def test_a_doctype(self):
        laughs = "".join('<!ENTITY e%d "%s">' % (i, "&e%d;" % (i - 1) * 10) for i in range(1, 12))
        for data in ("<!DOCTYPE a><a/>", '<!DOCTYPE a SYSTEM "file:///etc/hosts"><a/>',
                     '<!DOCTYPE a [<!ENTITY e0 "ten chairs">%s]><a>&e11;</a>' % laughs,
                     '<?xml version="1.0"?><!-- x --><!DOCTYPE a [<!ENTITY % e SYSTEM "http://127.0.0.1/"> %e;]><a/>'):
            self.refused("doctype", data)
            self.refused("doctype", data.encode("utf-16"))
        self.refused("xml", "<a><!DOCTYPE a></a>")
        self.refused("xml", "<a/><!DOCTYPE a>")

    def test_the_parser_never_gets_what_stands_behind_a_doctype(self):
        fed, feed = [], X._Reader.feed

        def spy(reader, piece, last=False):
            fed.append(piece)
            feed(reader, piece, last)
        with mock.patch.object(X._Reader, "feed", spy):
            self.refused("doctype", '<!DOCTYPE a [<!ENTITY e "x">]><a>&e;</a>')
        self.assertNotIn(b"<!ENTITY", b"".join(fed))

    def test_encodings(self):
        for name in ("ISO-8859-1", "windows-1252", "us-ascii", "utf-7", "UTF-32", "made-up", "idna"):
            self.refused("encoding", '<?xml version="1.0" encoding="%s"?><a/>' % name)
        for name in ("utf-8", "UTF-8"):
            self.assertEqual(len(got('<?xml version="1.0" encoding="%s"?><a/>' % name)), 2)

    def test_nesting(self):
        self.assertEqual(len(got("<a>" * X.MAX_DEPTH + "</a>" * X.MAX_DEPTH)), 2 * X.MAX_DEPTH)
        self.refused("deep", "<a>" * (X.MAX_DEPTH + 1) + "</a>" * (X.MAX_DEPTH + 1))
        self.refused("deep", b"<a>" * 2_000_000 + b"</a>" * 2_000_000)

    def test_a_long_text_is_cut(self):
        for unit in ("ab ", "&#65; ", "<![CDATA[x ]]>", "x <!-- -->"):
            with mock.patch.object(X, "MAX_TEXT", 1000):
                (short, whole), (after, fine) = text("<a><b>" + unit * 50_000 + "</b><c>after</c></a>")
            self.assertEqual((998 <= len(short) <= 1000, whole, after, fine), (True, False, "after", True))
        with mock.patch.object(X, "MAX_TEXT", 5):
            self.assertEqual(text("<a>abcde</a>"), [("abcde", True)])

    def test_too_many(self):
        self.assertEqual(len(got("<a>%s</a>" % ("<b/>" * 10))), 22)
        with mock.patch.object(X, "MAX_ELEMENTS", 10):
            self.refused("too_many", "<a>%s</a>" % ("<b/>" * 10))
        many = " ".join('a%d=""' % i for i in range(X.MAX_ATTRIBUTES + 1))
        self.assertEqual(len(got("<a><b %s/></a>" % many.partition(" ")[2])), 4)
        self.refused("too_many", "<a><b %s/></a>" % many)

    def test_different_names(self):
        """The parser never forgets a name, so each of these would grow with the part."""
        for unit in ("<b%d/>", '<b c%d=""/>', '<b xmlns:p%d="u"/>'):
            data = "<a>%s</a>" % "".join(unit % i for i in range(120))
            got(data)
            with mock.patch.object(X, "MAX_WORDS", 100):
                self.refused("too_many", data)
        long = "n" * (X.MAX_NAME + 1)
        for unit in ("<%s/>", '<b %s=""/>', '<b xmlns:%s="u"/>', '<b xmlns="%s"/>'):
            self.refused("too_long", "<a>%s</a>" % (unit % long))
            got("<a>%s</a>" % (unit % long[1:]))

    def test_a_tag_or_comment_without_an_end(self):
        for front in ('<a><b c="', "<a><!--", "<a><?p "):
            self.refused("too_long", front + "x" * 2 * X.MAX_TOKEN)
        self.assertEqual(len(got('<a><b c="%s"/><!--%s--></a>' % ("x" * 500_000, "y" * 900_000))), 4)
        self.refused("too_long", "<!--%s--><a/>" % ("x" * X.MAX_PROLOG))
        self.refused("too_long", '<a b="%s"/>' % ("x" * X.MAX_PROLOG), 100)

    def test_errors_from_below_stay_as_they_are(self):
        class Gone(object):
            def read(self):
                raise OSError("the disk is gone")
        self.assertRaises(OSError, list, X.events(Gone()))
        p = self.package({"a": "<a/>"})
        with mock.patch.object(U, "MAX_UNPACKED", 2), self.assertRaises(U.Refused) as c, p.open("a") as s:
            list(X.events(s))
        self.assertEqual(c.exception.why, "too_big")

    def test_any_bytes(self):
        dice, whole = random.Random(18), ODS.encode()
        for _ in range(3000):
            data = bytearray(whole)
            for _ in range(dice.randint(1, 4)):
                i = dice.randrange(len(data))
                data[i:i + dice.randint(0, 3)] = dice.choice(NOISE)
            try:
                got(bytes(data), dice.choice((50, U.PIECE)))
            except U.Refused:
                pass


PEAK = """
import resource, sys
sys.path.insert(0, sys.argv[1])
from hayfind.readers import xml_parts as X
front, unit, back = (x.encode() for x in sys.argv[2:5])
class Made(object):
    left = [front] + [unit * (60_000 // len(unit))] * 500 + [back]
    def read(self):
        return self.left.pop(0) if self.left else b""
before = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
n = sum(1 for _ in X.events(Made()))
print((resource.getrusage(resource.RUSAGE_SELF).ru_maxrss - before) * (1 if sys.platform == "darwin" else 1024))
"""


class TestMemory(unittest.TestCase):
    def test_thirty_megabytes_cost_a_few(self):
        for front, unit, back in (("<a>", "one cell ", "</a>"), ("<a>", '<c r="A1"><v>12</v></c>', "</a>"),
                                  ("<a>", "<b/>text", "</a>")):
            out = subprocess.run([sys.executable, "-I", "-B", "-c", PEAK, str(SRC), front, unit, back], check=True,
                                 timeout=60, stdout=subprocess.PIPE).stdout
            self.assertLess(int(out), 20_000_000, unit)


if __name__ == "__main__":
    unittest.main()
