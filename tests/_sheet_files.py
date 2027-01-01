"""_sheet_files.py: makes spreadsheets for the tests of readers/sheets.py, from invented cells.

    xlsx(path, [Sheet("Orders", rows), ...], ...)     ods(path, [Sheet(...), ...], ...)

A row is a list of cells, or (its number, the list), or the row's XML as it is. A cell is None, a str, a number, a
bool, or raw XML in a Raw. cell() and ods_cell() make the XML of one cell.

stdlib only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

from collections import namedtuple
from xml.sax.saxutils import escape, quoteattr

from _zip_parts import Part, write

MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
LINKS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PACKAGE = "http://schemas.openxmlformats.org/package/2006/relationships"
OASIS = "urn:oasis:names:tc:opendocument:xmlns:"
ODF = " ".join('xmlns:%s="%s%s:1.0"' % (n, OASIS, n) for n in ("office", "table", "text", "style", "manifest"))

Sheet = namedtuple("Sheet", "name rows state kind", defaults=((), "visible", "worksheet"))


class Raw(str):
    """XML that is written as it is."""


def column(i):
    s = ""
    while i:
        i, n = divmod(i - 1, 26)
        s = chr(65 + n) + s
    return s


def cell(value, kind=None, style=None, ref=None, formula=None):
    """A <c> of .xlsx: `value` is what stands in its <v>, or in its <t> with the kind inlineStr."""
    a = "".join(' %s="%s"' % x for x in (("r", ref), ("t", kind), ("s", style)) if x[1] is not None)
    f = "<f>%s</f>" % escape(formula) if formula else ""
    v = "<is><t>%s</t></is>" if kind == "inlineStr" else "<v>%s</v>"
    return Raw("<c%s>%s%s</c>" % (a, f, v % escape(str(value))))


def _cells(cells, no, strings):
    for i, v in enumerate(cells, 1):
        ref = column(i) + str(no)
        if v is None or isinstance(v, Raw):
            yield v or ""
        elif isinstance(v, bool):
            yield cell(int(v), "b", ref=ref)
        elif isinstance(v, str):
            yield cell(strings.setdefault(v, len(strings)), "s", ref=ref)
        else:
            yield cell(repr(v), ref=ref)


def _rels(links):
    return "<Relationships xmlns=%s>%s</Relationships>" % (quoteattr(PACKAGE), "".join(
        '<Relationship Id="%s" Type="%s/%s" Target="%s"/>' % (i, LINKS, kind, to) for i, kind, to in links))


def xlsx(path, sheets, formats=(), from_1904=False, strings=None, title=None, change=None):
    """`formats`: the number format of each style from 1 on, a built-in's number or a code. `strings`: the XML of the
    shared strings instead of the rows' own. `change`: {part name: its bytes, or None for one that isn't there}."""
    shared, parts = {}, {}
    for n, s in enumerate(sheets, 1):
        rows = []
        for no, row in enumerate(s.rows, 1):
            if isinstance(row, tuple):
                no, row = row
            rows.append(row if isinstance(row, Raw) else '<row r="%d">%s</row>' % (
                no, "".join(_cells(row, no, shared))))
        parts["xl/worksheets/sheet%d.xml" % n] = '<worksheet xmlns="%s"><sheetData>%s</sheetData></worksheet>' % (
            MAIN, "".join(rows))
    own = [(200 + i, f) for i, f in enumerate(formats) if isinstance(f, str)]
    ids = [0] + [200 + i if isinstance(f, str) else f for i, f in enumerate(formats)]
    parts["xl/styles.xml"] = '<styleSheet xmlns="%s"><numFmts>%s</numFmts><cellStyleXfs><xf numFmtId="14"/>' \
        "</cellStyleXfs><cellXfs>%s</cellXfs></styleSheet>" % (
            MAIN, "".join('<numFmt numFmtId="%d" formatCode=%s/>' % (i, quoteattr(f)) for i, f in own),
            "".join('<xf numFmtId="%d"/>' % i for i in ids))
    parts["xl/sharedStrings.xml"] = '<sst xmlns="%s">%s</sst>' % (MAIN, strings if strings is not None else "".join(
        "<si><t>%s</t></si>" % escape(s) for s in shared))
    parts["xl/workbook.xml"] = '<workbook xmlns="%s" xmlns:r="%s"><workbookPr%s/><sheets>%s</sheets></workbook>' % (
        MAIN, LINKS, ' date1904="1"' if from_1904 else "", "".join(
            '<sheet name=%s sheetId="%d" state="%s" r:id="s%d"/>' % (quoteattr(s.name), n, s.state, n)
            for n, s in enumerate(sheets, 1)))
    parts["xl/_rels/workbook.xml.rels"] = _rels(
        [("s%d" % n, s.kind, "worksheets/sheet%d.xml" % n) for n, s in enumerate(sheets, 1)]
        + [("a", "styles", "styles.xml"), ("b", "sharedStrings", "sharedStrings.xml")])
    top = [("a", "officeDocument", "xl/workbook.xml")]
    if title is not None:
        top.append(("b", "metadata/core-properties", "docProps/core.xml"))
        parts["docProps/core.xml"] = '<cp:coreProperties xmlns:cp="%s" xmlns:dc="http://purl.org/dc/elements/1.1/">' \
            "<dc:title>%s</dc:title></cp:coreProperties>" % (
                "http://schemas.openxmlformats.org/package/2006/metadata/core-properties", escape(title))
    parts["_rels/.rels"] = _rels(top)
    _write(path, parts, change)


def _write(path, parts, change):
    parts.update(change or {})
    write(path, [Part(name, x if isinstance(x, bytes) else x.encode("utf-8")) for name, x in parts.items()
                 if x is not None])


def ods_cell(text="", kind="string", value=None, repeat=None, covered=False, inner=None):
    name = {"date": "date-value", "time": "time-value", "boolean": "boolean-value"}.get(kind, "value")
    a = (' office:value-type="%s"' % kind if kind else "") + (
        ' office:%s="%s"' % (name, value) if value is not None else "") + (
        ' table:number-columns-repeated="%s"' % repeat if repeat else "")
    tag = "table:covered-table-cell" if covered else "table:table-cell"
    return Raw("<%s%s>%s</%s>" % (tag, a, inner if inner is not None else "<text:p>%s</text:p>" % escape(text)
                                  if text else "", tag))


def ods_row(cells, repeat=None):
    return Raw("<table:table-row%s>%s</table:table-row>" % (
        ' table:number-rows-repeated="%s"' % repeat if repeat else "", "".join(
            c if isinstance(c, Raw) else ods_cell(c or "", None if c is None else "string") for c in cells)))


def ods(path, sheets, title=None, change=None):
    tables = "".join('<table:table table:name=%s table:style-name="%s">%s</table:table>' % (
        quoteattr(s.name), s.state, "".join(r if isinstance(r, Raw) else ods_row(r) for r in s.rows)) for s in sheets)
    styles = "".join('<style:style style:name="%s" style:family="table"><style:table-properties table:display="%s"/>'
                     "</style:style>" % x for x in (("visible", "true"), ("hidden", "false")))
    parts = {"content.xml": "<office:document-content %s><office:automatic-styles>%s</office:automatic-styles>"
                            "<office:body><office:spreadsheet>%s</office:spreadsheet></office:body>"
                            "</office:document-content>" % (ODF, styles, tables),
             "META-INF/manifest.xml": "<manifest:manifest %s/>" % ODF}
    if title is not None:
        parts["meta.xml"] = '<office:document-meta %s xmlns:dc="http://purl.org/dc/elements/1.1/"><office:meta>' \
            "<dc:title>%s</dc:title></office:meta></office:document-meta>" % (ODF, escape(title))
    _write(path, parts, change)
