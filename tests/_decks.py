"""_decks.py: writes presentations for tests, honest ones and ones that lie, with made-up words.

    pptx(path, [Slide("Plan", ["Forty chairs"], notes=["Ask first"])], order=[2, 1], change={part: data or None})

`order` says which slide stands where, by its number in the list, and may name one twice or one that isn't there; the
parts' names follow the list. `change` replaces a part, adds one, or leaves one out (None). A paragraph is a string, or
ready XML when it starts with "<". A box is (kind of placeholder or None, paragraphs), a table a list of rows.
odp() takes the same slides, with the kinds of placeholder an .odp has; it keeps them in their order.

stdlib only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

from collections import namedtuple
from xml.sax.saxutils import escape, quoteattr

from _zip_parts import Part, write

HEAD = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
OPEN = "http://schemas.openxmlformats.org/"
STRICT = "http://purl.oclc.org/ooxml/"
TABLE = OPEN + "drawingml/2006/table"
MC = 'xmlns:mc="%smarkup-compatibility/2006"' % OPEN

Slide = namedtuple("Slide", "title body table notes hidden boxes raw", defaults=(None, (), None, (), False, (), ""))


def lists_of_passwords(table):
    """Slides with a list whose second column has no heading, and what says that it has passwords somewhere else on the
    slide. `table` makes a table's XML, or its records."""
    pairs = [["bank", "tellingone"], ["pond", "tellingtwo"]]
    return [Slide("Home", ["Passwords", "As of March"], pairs), Slide("Passwords", ["As of March"], pairs),
            Slide("Home", [], pairs, notes=["All of our passwords"]),
            Slide("Home", raw=table([["Site", "Password"], ["shop", "tellingword"]]) + table(pairs)),
            Slide("Home", raw=table([["Our list"], ["Password", ""]]) + table(pairs))]


def spaces(strict=False):
    kinds = (("p", "presentationml"), ("a", "drawingml"))
    return " ".join(['xmlns:%s="%s"' % (k, STRICT + n + "/main" if strict else OPEN + n + "/2006/main")
                     for k, n in kinds] + ['xmlns:r="%s"' % _office(strict), MC])


def _office(strict=False):
    return STRICT + "officeDocument/relationships" if strict else OPEN + "officeDocument/2006/relationships"


def relations(items, strict=False):
    """items: [(id, kind, target)]"""
    return HEAD + '<Relationships xmlns="%spackage/2006/relationships">%s</Relationships>' % (OPEN, "".join(
        '<Relationship Id="%s" Type="%s/%s" Target=%s/>' % (i, _office(strict), kind, quoteattr(to))
        for i, kind, to in items))


def run(s):
    return "<a:r><a:rPr/><a:t>%s</a:t></a:r>" % escape(s)


def para(s):
    return "<a:p>%s</a:p>" % (s if s.startswith("<") else run(s))


def box(kind, lines):
    return ('<p:sp><p:nvSpPr><p:cNvPr id="2" name="Box"/><p:cNvSpPr/><p:nvPr>%s</p:nvPr></p:nvSpPr><p:spPr/><p:txBody>'
            '<a:bodyPr/>%s</p:txBody></p:sp>' % ('<p:ph type="%s"/>' % kind if kind else "",
                                                 "".join(map(para, lines)) or "<a:p/>"))


def group(inner):
    return "<p:grpSp><p:nvGrpSpPr/><p:grpSpPr/>%s</p:grpSp>" % inner


def table(rows):
    """A cell is a string, or a list of its paragraphs."""
    return ('<p:graphicFrame><p:nvGraphicFramePr/><p:xfrm/><a:graphic><a:graphicData uri="%s"><a:tbl><a:tblPr/>'
            '<a:tblGrid/>%s</a:tbl></a:graphicData></a:graphic></p:graphicFrame>' % (TABLE, "".join(
                "<a:tr>%s</a:tr>" % "".join("<a:tc><a:txBody><a:bodyPr/>%s</a:txBody><a:tcPr/></a:tc>" % "".join(
                    map(para, c if isinstance(c, list) else [c])) for c in row) for row in rows)))


def page(root, inner, attributes="", strict=False):
    return HEAD + "<p:%s %s%s><p:cSld><p:spTree><p:nvGrpSpPr/><p:grpSpPr/>%s</p:spTree></p:cSld></p:%s>" % (
        root, spaces(strict), attributes, inner, root)


def shapes(s):
    return ((box("title", [s.title]) if s.title is not None else "") + "".join(box(*b) for b in s.boxes)
            + (box(None, s.body) if s.body else "") + (table(s.table) if s.table else "") + s.raw)


def pptx_parts(slides, order=None, strict=False):
    order = order or range(1, len(slides) + 1)
    files = {"[Content_Types].xml": HEAD + '<Types xmlns="%spackage/2006/content-types"/>' % OPEN,
             "_rels/.rels": relations([("rId1", "officeDocument", "ppt/presentation.xml")], strict),
             "ppt/presentation.xml": HEAD + "<p:presentation %s><p:sldIdLst>%s</p:sldIdLst></p:presentation>" % (
                 spaces(strict), "".join('<p:sldId id="%d" r:id="rId%d"/>' % (255 + i, n)
                                         for i, n in enumerate(order, 1))),
             "ppt/_rels/presentation.xml.rels": relations(
                 [("rId%d" % i, "slide", "slides/slide%d.xml" % i) for i in range(1, len(slides) + 1)], strict)}
    for i, s in enumerate(slides, 1):
        files["ppt/slides/slide%d.xml" % i] = page("sld", shapes(s), ' show="0"' if s.hidden else "", strict)
        if s.notes:
            n = len(slides) + 1 - i                      # the notes' numbers aren't the slides'
            files["ppt/slides/_rels/slide%d.xml.rels" % i] = relations(
                [("rId1", "notesSlide", "../notesSlides/notesSlide%d.xml" % n)], strict)
            files["ppt/notesSlides/notesSlide%d.xml" % n] = page("notes", box("sldImg", []) + box("body", s.notes) + (
                box("sldNum", ["99"]) + box("hdr", ["Notes header"]) + box("dt", ["14 March"])), "", strict)
    return files


def pack(path, files, change=None, stored=()):
    files = dict(files, **(change or {}))
    return write(str(path), [Part(n, x if isinstance(x, bytes) else x.encode("utf-8"), 0 if n in stored else 8)
                             for n, x in files.items() if x is not None])


def pptx(path, slides, order=None, change=None, strict=False):
    return pack(path, pptx_parts(slides, order, strict), change)


ODF = "urn:oasis:names:tc:opendocument:xmlns:"
ODP_SPACES = " ".join(['xmlns:%s="%s%s:1.0"' % (k, ODF, n) for k, n in (
    ("office", "office"), ("table", "table"), ("text", "text"), ("draw", "drawing"), ("style", "style"),
    ("presentation", "presentation"), ("svg", "svg-compatible"))] + ['xmlns:dc="http://purl.org/dc/elements/1.1/"'])
HIDING = ('<style:style style:name="dp2" style:family="drawing-page"><style:drawing-page-properties '
          'presentation:visibility="hidden"/></style:style>')


def odp_para(s):
    return s if s.startswith("<") else "<text:p><text:span>%s</text:span></text:p>" % escape(s)


def odp_box(kind, lines):
    return "<draw:frame%s><draw:text-box>%s</draw:text-box></draw:frame>" % (
        ' presentation:class="%s"' % kind if kind else "", "".join(map(odp_para, lines)))


def odp_table(rows):
    """A row is ready XML, or a list of cells: each a string, or a list of its paragraphs."""
    return "<draw:frame><table:table><table:table-column/>%s</table:table></draw:frame>" % "".join(
        row if isinstance(row, str) else "<table:table-row>%s</table:table-row>" % "".join(
            "<table:table-cell>%s</table:table-cell>" % "".join(map(odp_para, c if isinstance(c, list) else [c]))
            for c in row) for row in rows)


def odp_page(s):
    notes = "<presentation:notes>%s</presentation:notes>" % (
        '<draw:page-thumbnail presentation:class="page"/>' + odp_box("header", ["Notes header"])
        + odp_box("notes", s.notes) + odp_box("page-number", ["99"]))
    return '<draw:page draw:name="page1" draw:style-name="dp%d">%s%s</draw:page>' % (1 + s.hidden, (
        odp_box("title", [s.title]) if s.title is not None else "") + "".join(odp_box(*b) for b in s.boxes)
        + (odp_box("outline", s.body) if s.body else "") + (odp_table(s.table) if s.table else "") + s.raw, notes)


def odp_content(body, styles=HIDING):
    return HEAD + ("<office:document-content %s><office:automatic-styles>%s</office:automatic-styles><office:body>%s"
                   "</office:body></office:document-content>" % (ODP_SPACES, styles, body))


def odp_manifest(inner=""):
    return HEAD + ('<manifest:manifest xmlns:manifest="%smanifest:1.0"><manifest:file-entry manifest:full-path='
                   '"content.xml">%s</manifest:file-entry></manifest:manifest>' % (ODF, inner))


def odp(path, slides, change=None):
    files = {"mimetype": "application/vnd.oasis.opendocument.presentation", "META-INF/manifest.xml": odp_manifest(),
             "content.xml": odp_content("<office:presentation>%s</office:presentation>" % "".join(
                 map(odp_page, slides)))}
    return pack(path, files, change, ("mimetype",))
