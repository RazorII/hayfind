"""legacy.py: reads the files of old Office programs: .xls workbooks, .ppt and .pps presentations.

  read(path, name)   a child.Record, in the child process. `path` is the staged copy, `name` the file's own name, whose
                     ending says what it should be; what is in it says how it is read

A workbook gives what sheets.py gives of an .xlsx, by the same functions: a Part for each sheet with its number and
name, hidden ones marked, dates of both calendars as their format shows them, errors as #DIV/0!, a formula's last
result. xlrd takes it apart. It hands over cell by cell, so a sheet stops when the Budget is spent and is never held as
a whole; the texts all sheets share are. Workbooks of Excel 5 and 95 are read too, older ones have no container and
aren't. An .xls is often something else:

  a web page          its tables' rows, a cell to a column, spans counted, a <thead> first and a <tfoot> last, and every
                      line outside a table as a row of one cell. Rows and no running text, so that every one of them
                      passes the check for password tables. One part: a sheet when the page has the name Excel gives a
                      sheet in it, else without a name, as a CSV file is
  tabs or commas      as a CSV file (sheets.py)
  a newer workbook    as what it is (sheets.py); a newer presentation under .ppt too (slides.py)
  a web archive in one file, or another XML, Excel's own too    refused

A row of which the only filled cell holds a table gives that table's rows, from this cell's column on: pages are laid out
with such tables, and a list in one keeps its headings. In a row with other filled cells the table is its cell's text, a
line for each of its rows.

Which heading then stands over which value, no check can always tell: a heading can stand in one table and its column in
another, or in the lines of one cell. So a page with a table in a table's cell is kept or left out as a whole. When one
cell or line of it, as it stands in the page, or the sheet's or the file's name is a label for a password, a PIN or a
card's code (tables_guard.labelled), nothing of the page is given, only that it was left out. Else its rows pass the
check like all others. That costs the rest of such a page: a menu with "Forgot your password?" in it is enough. A table
in the one cell of another is a page's frame and no reason for this.

A page that is cut inside a table loses that table's rows when the cut is in a <thead>, or one is still to come: it
might be theirs.

A presentation gives what slides.py gives of a .pptx: slides in their order with number, title and text, tables as
Tables, notes, hidden ones marked; no slide number, date, header or footer, and nothing a master shows. Its stream is a
heap of records in which every save leaves the old slides behind. So nothing is searched for: "Current User" names the
last save, each save the one before it, and together they say where the current version of everything is. A slide's title
and body can stand in the document's list of texts, with only a number in the slide; those no shape asks for are read at
the slide's end. Text boxes hold UTF-16, or the low bytes of it.

A damaged workbook keeps the sheets, and the rows of a sheet, that came before the damage, marked as cut, when that is
anything; a damaged presentation is "unreadable" as a whole. So is every file over which xlrd or olefile raises, whatever
that is. One with a password is "locked". Reading ends after SECONDS of the process's own time or when it has grown by
MEMORY, and what there is then is kept as cut. An OSError from the disk is raised.

The sizes in a container's header and its streams' lengths are held against the file's own size before anything goes by
them: a circle of sectors under a length of 4 GB would be read until it is full.

xlrd, olefile and tables_guard are loaded where they are used, not at the top: the main process asks this module for
RULES. RULES goes up with any change to the text this module gives, so also with one in the functions it has from
sheets.py and slides.py.

stdlib and hayfind/_vendor only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import contextlib
import html
import os
import re
import struct
from html.parser import HTMLParser

from hayfind import cuts
from hayfind.readers import charset, kinds, sheets, slides, sniff
from hayfind.readers.child import MAX_CELLS, MAX_PARTS, Budget, Part, Record, Table
from hayfind.readers.decode import decode_text
from hayfind.readers.unpack import Package, Refused
from hayfind.readers.watch import Watch

RULES = "1"
SECONDS = 60                        # of one file; a workbook with as many cells as are kept takes a few
MEMORY = 300_000_000                # bytes the process may grow by meanwhile; runner.py ends it at 500 million
HTML_SECONDS = 20                   # of a web page: broken ones can take the standard parser hours
MAX_DEPTH = 100                     # groups in groups on a slide, tables in tables on a page

_u16, _u32 = struct.Struct("<H"), struct.Struct("<L")

# ------------------------------------------------------------------ the container


@contextlib.contextmanager
def _container(path):
    """The olefile of an old container whose header can be true for a file of this size."""
    from hayfind._vendor.olefile import olefile
    with open(path, "rb") as f:
        size, head = os.fstat(f.fileno()).st_size, f.read(512)
        if len(head) < 512:
            raise Refused("broken")
        shift, small = struct.unpack_from("<HH", head, 30)
        if shift not in (9, 12) or small != 6:
            raise Refused("broken")
        sectors, each = size >> shift, 1 << (shift - 2)
        tables, small_tables, lists = (_u32.unpack_from(head, at)[0] for at in (44, 64, 72))
        if tables > 2 * (sectors // each) + 110 or small_tables > sectors or lists > tables:
            raise Refused("broken")
        ole = olefile.OleFileIO(f)
        if ole.root.size > size:
            raise Refused("broken")
        yield ole


def _stream(ole, *name):
    """A stream's bytes, None when there is none of that name."""
    name = list(name)
    if not ole.exists(name):
        return None
    if ole.get_size(name) > ole._filesize:
        raise Refused("broken")
    return ole.openstream(name).getvalue()


def _title(ole):
    """The title in a file's properties. One that can't be read is no reason to read nothing else."""
    try:
        data = _stream(ole, "\x05SummaryInformation") or b""
        at, = _u32.unpack_from(data, 44)
        there, page = {}, 1252
        for i in range(min(100, _u32.unpack_from(data, at + 4)[0])):
            what, where = struct.unpack_from("<LL", data, at + 8 + 8 * i)
            there.setdefault(what, at + where)
        if 1 in there:
            page, = _u16.unpack_from(data, there[1] + 4)
        if 2 not in there:
            return ""
        kind, n = struct.unpack_from("<LL", data, there[2])
        said = data[there[2] + 8:][:2 * n if kind == 31 else n]
        if kind == 31 or page == 1200:
            return said[:len(said) & ~1].decode("utf-16-le", "replace").split("\0")[0]
        name = {65001: "utf-8", 10000: "mac-roman"}.get(page, "cp%d" % page)
        return decode_text(said.split(b"\0")[0], name) if kind == 30 else ""
    except (struct.error, Refused):
        return ""

# ------------------------------------------------------------------ .xls


class _Full(Exception):
    """As many cells as the Budget has room for."""


class _Null(object):
    """Where xlrd writes its warnings: its own default is the output, which is the record's."""

    def write(self, _s):
        pass

    def flush(self):
        pass


def _decoded(raw, codec):
    """What xlrd takes for a text's letters. UTF-16's letters of two halves stay in halves until _joined, because xlrd
    counts by halves and a record can end between two. Half a letter, or a byte that is none, is no reason to lose a
    workbook."""
    if codec.lower().replace("-", "_") != "utf_16_le":
        return raw.decode(codec, "replace")
    return _halves(raw)


def _halves(raw):
    """UTF-16 with its letters of two halves left in halves: both kinds of file count by those."""
    s = raw[:len(raw) & ~1].decode("utf-16-le", "surrogatepass")
    return s if not s or max(s) <= "\uffff" else "".join(map(chr, struct.unpack("<%dH" % (len(raw) // 2), raw[:len(raw) & ~1])))


def _joined(s):
    """A text whose halves of letters stand side by side, with the letters."""
    if any("\ud800" <= c <= "\udfff" for c in s):
        return s.encode("utf-16-le", "surrogatepass").decode("utf-16-le", "replace")
    return s


def _workbook(data):
    """xlrd's Book of a workbook's stream, with nothing but its globals read. Its get_sheet(i) then puts the cells of a
    sheet in `cells`, {row: {column: text}}, both from 0, and raises _Full when there are more than `room` holds.
    Everything else in a workbook goes by unread, names, formulas, notes, pictures and looks, since a mistake in one of
    them would cost the cells."""
    from hayfind._vendor.xlrd import biffh, book, sheet
    biffh.unicode = book.unicode = sheet.unicode = _decoded              # their only way from bytes to letters
    errors = biffh.error_text_from_code

    def nothing(*_a):
        pass

    class Sheet(sheet.Sheet):
        handle_hlink = handle_quicktip = handle_obj = handle_msodrawingetc = nothing
        handle_txo = handle_note = handle_feat11 = nothing

        def put_cell_ragged(self, row, column, kind, value, form):
            self.book.put(row, column, kind, value, form)

        def string_record_contents(self, data):
            """The text a formula gave. Excel 95 counts its bytes, and xlrd the letters, of which some have two."""
            if self.biff_version >= 80:
                return super().string_record_contents(data)
            n, raw = _u16.unpack_from(data)[0], data[2:]
            while len(raw) < n:
                kind, _n, more = self.book.get_record_parts()
                if kind != biffh.XL_CONTINUE:
                    raise Refused("broken")
                raw += more
            return _decoded(raw, self.book.encoding or self.book.derive_encoding())[:n]

    class Book(book.Book):
        cells, room, forms = None, None, None
        handle_country = handle_externname = handle_externsheet = handle_supbook = handle_writeaccess = nothing
        handle_name = names_epilogue = handle_obj = nothing

        def __init__(self):
            super().__init__()                           # these on the object: xlrd puts its own on the class
            self.handle_font = self.handle_efont = self.handle_style = self.handle_palette = nothing
            self.xf_epilogue = self.palette_epilogue = nothing

        def handle_filepass(self, _data):
            raise Refused("encrypted")

        def get_sheet(self, i, update_pos=True):
            self._position = self._sh_abs_posn[i]
            self.getbof(biffh.XL_WORKSHEET)
            Sheet(self, self._position, self._sheet_names[i], i).read(self)

        def form(self, i):
            """What the cell format number i shows: format_kind's word for it."""
            if self.forms is None:
                own = {f.format_key: f.format_str for f in self.format_list if f.format_str is not None}
                self.forms = [sheets.format_kind(own[x.format_key]) if x.format_key in own
                              else sheets._BUILT_IN.get(x.format_key) for x in self.xf_list]
            return self.forms[i] if i < len(self.forms) else None

        def put(self, row, column, kind, value, form):
            if not (0 <= row < 65536 and 0 <= column < 256):
                raise Refused("broken")
            if kind is None:
                text = sheets.from_serial(repr(value), self.form(form), self.datemode == 1)
            elif kind == biffh.XL_CELL_TEXT:
                text = _joined(value)
            elif kind == biffh.XL_CELL_BOOLEAN:
                text = "TRUE" if value else "FALSE"
            elif kind == biffh.XL_CELL_ERROR:
                text = errors.get(value, "#ERROR!")
            else:
                return
            if not text:
                return
            held = self.cells.setdefault(row, {})
            self.room.text -= len(text) - len(held.get(column, ""))
            self.room.values -= column not in held
            held[column] = text                          # the one it ends in too: _Rows keeps as much of it as fits
            if self.room.spent:
                raise _Full()

    b = Book()
    b.biff2_8_load(file_contents=data, logfile=_Null(), on_demand=True, ragged_rows=True)
    b.biff_version = b.getbof(biffh.XL_WORKBOOK_GLOBALS)
    if b.biff_version not in (50, 70, 80):
        raise Refused("broken")
    b.parse_globals()
    return b


def _xls(path, budget, parts):
    """(title, whether all was read); the sheets go into `parts`."""
    with _container(path) as ole:
        title = _title(ole)
        data = _stream(ole, "Workbook") or _stream(ole, "Book")
    if not data or data.startswith(sheets._OLE):         # with that start xlrd would open it as a container itself
        raise Refused("broken")
    b, seen = _workbook(data), set()
    for no, i in enumerate(b._all_sheets_map, 1):
        if i < 0 or b._sh_abs_posn[i] in seen:
            continue                                     # a chart or a macro sheet, or a sheet the list names again
        if len(parts) == MAX_PARTS:
            return title, False
        seen.add(b._sh_abs_posn[i])
        name = _joined(b._sheet_names[i])
        out = sheets._Rows(budget, name)
        b.cells, b.room = {}, Budget(max(0, budget.text) + 1, max(0, budget.values) + 1)     # one over: that it is cut
        try:                                                                                 # shows when it is put in
            b.get_sheet(i)
        except Exception:                                # damage, in whatever way it shows; or _Full
            out.cut = True
        for row in sorted(b.cells):
            for column in sorted(b.cells[row]):
                out.cell(column + 1, b.cells[row][column])
            out.end_row(row + 1)
            if not out.more:
                break
        b.cells = None
        parts.append(Part("sheet", no, name, bool(b._sheet_visibility[i] & 3), out.rows, None, out.cut))
    return title, True

# ------------------------------------------------------------------ a web page under .xls

_META = re.compile(rb"<(?:meta|\?xml)\b[^>]{0,500}?(?:charset|encoding)\s*=\s*[\"']?\s*([\w.:-]{2,40})", re.I)


def _page_text(raw):
    said = None if raw[:3] == b"\xef\xbb\xbf" or b"\0" in raw[:1024] else _META.search(raw[:8192])
    name = said.group(1).decode("ascii", "replace").lower() if said else ""
    if not name or name.startswith(("utf-16", "ucs", "unicode")):    # what was read as bytes of ASCII isn't UTF-16
        return charset.decode(raw)
    return decode_text(raw, name)


def _is_workbook(text):
    """Whether a file that doesn't begin with <?xml is Excel's XML all the same."""
    at = 0
    while True:
        m = sniff._SKIP.match(text, at)
        if not m:
            break
        at = m.end()
    m = sniff._ELEMENT.match(text, at)
    return "<?mso-application" in text[:at].lower() or bool(m) and m.group(1).split(":")[-1].lower() == "workbook"


_NAMES = re.compile(r"<(/?)(?:[\w.-]{1,30}:)?(ExcelWorksheet|ExcelName|Name)\s*>([^<]{0,1000})", re.I)


def _sheet_name(text):
    """The name of the sheet a page was saved from. Excel puts it into the page's head, mostly in a remark. Where it names
    several, nothing says whose rows these are: one that is called after secrets speaks for all."""
    from hayfind.readers import tables_guard as G
    names, inside = [], False
    for m in _NAMES.finditer(text):
        ends, what, said = m.groups()
        if what.lower() != "name":                       # a name for some cells, <x:ExcelName>, has a <x:Name> too
            inside = not ends and what.lower() == "excelworksheet"
        elif inside and not ends:
            names.append(" ".join(html.unescape(said).split()))
            inside = False

    def secret(name):
        kinds = G._kinds(name)
        return bool(kinds & G.PASSWORD), bool(kinds & G.STRONG), "".join(G._words(name)) in G._LOGINS
    names = [n for n in dict.fromkeys(names) if n]
    first = max(names, key=secret, default="")
    return first if any(secret(first)) else ", ".join(names)


_SPAN = re.compile(r"[ \t\r\n\f]*\+?([0-9]{1,9})")
_TO_THE_END = 1 << 40


def _span(said):
    """The number a colspan or rowspan begins with, as a browser reads it, else 1."""
    m = _SPAN.match(said or "")
    return int(m.group(1)) if m else 1


class _Grid(object):
    """A table while it is read. A row is (column, text, column, text, ...) of the cells that hold something; in the
    place of a text there can be the list of the rows a cell with a table in it holds."""

    def __init__(self):
        self.above, self.head, self.body, self.foot = [], [], [], []      # what stands outside its rows, and its rows
        self.part = self.body                            # where a row goes
        self.cells, self.tables = 0, False               # how many it has, and whether a table stands in one
        self.row = None                                  # the open row
        self.inside = False                              # whether a cell is open
        self.held = None                                 # the rows of the open cell, once there's a table in it
        self.column, self.width = 0, 1                   # the open or the last cell's, and how many it is wide
        self.below, self.taken = {}, ()                  # column: rows it is still taken in by a cell above; in this one


class _Page(HTMLParser):
    """The rows of a page go into `out`, a sheets._Rows, whenever a table that isn't in another one ends. `nested`: a
    table stands in a cell of one that has more cells. `texts`: every cell and line as it stands in the page."""

    _SKIP = frozenset(("script", "style", "xml"))
    _BLOCK = frozenset(("p", "div", "br", "li", "h1", "h2", "h3", "h4", "h5", "h6", "ul", "ol", "pre", "hr", "dt", "dd",
                        "center", "form", "blockquote", "section", "article", "header", "footer", "caption", "body"))

    def __init__(self, out):
        super().__init__(convert_charrefs=True)
        self.out, self.title, self.texts, self.nested, self.at = out, [], [], False, 0
        self.grids, self.said, self.skip, self.titled = [], [], "", False
        # For what the open tables hold: one over, so that `out` says that it is cut.
        self.room = Budget(out.budget.text + 1, out.budget.values + 1)

    def updatepos(self, i, j):
        """The standard parser says here how far it has come. It would count lines; `at` is the place in the page."""
        self.at += max(0, j - i)
        return j

    def _put_away(self):
        """The text so far goes into the open cell, or, outside of one, into rows of its own."""
        said, self.said = "".join(self.said), []
        lines = [x for x in (_SPACES.sub(" ", y).strip() for y in said.split("\n")) if x]
        if not lines:
            return
        g = self.grids[-1] if self.grids else None
        if g and g.inside and g.held is None:
            lines = ["\n".join(lines)]
        self.texts += lines
        if g is None:
            self._give([(1, x) for x in lines])
        elif not g.inside:                               # a caption, or words a browser shows above the table
            g.above += [(1, x) for x in lines]
        elif g.held is not None:
            g.held += [(1, x) for x in lines]
        else:
            g.row += (g.column, lines[0])
        self._count(sum(map(len, lines)), sum(x.count("\n") + 1 for x in lines))

    def _count(self, text, values):
        self.room.text -= text
        self.room.values -= values
        if self.room.spent:
            raise _Full()

    def _give(self, rows):
        for i, row in enumerate(rows):
            rows[i] = None                               # `out` has it now
            for at in range(0, len(row), 2):
                self.out.cell(row[at], row[at + 1])
            self.out.end_row()
            if not self.out.more:
                raise _Full()

    def _close_cell(self):
        self._put_away()
        g = self.grids[-1]
        if g.inside:
            g.inside, held, g.held = False, g.held, None
            if held is not None and any(held):
                g.row += (g.column, held)

    def _close_row(self):
        self._close_cell()
        g = self.grids[-1]
        if g.row is not None:
            g.row, row = None, g.row
            g.part.append(tuple(row))
            self._count(0, 1 if row else 0)

    def _open_row(self):
        if not self.grids:
            self.grids.append(_Grid())                   # a row without its table
        self._close_row()
        g = self.grids[-1]
        g.row, g.column, g.width = [], 0, 1
        g.taken = frozenset(g.below)
        g.below = {c: n - 1 for c, n in g.below.items() if n > 1}

    def _open_cell(self, attrs):
        if not self.grids or self.grids[-1].row is None:
            self._open_row()
        self._close_cell()
        g, wide, high = self.grids[-1], _span(attrs.get("colspan")) or 1, _span(attrs.get("rowspan")) or _TO_THE_END
        at = g.column + g.width if g.column else 1
        while at in g.taken:
            at += 1
        g.cells += 1
        g.inside, g.column, g.width = True, min(at, MAX_CELLS + 1), min(wide, MAX_CELLS)
        if high > 1:
            for c in range(g.column, min(g.column + g.width, MAX_CELLS + 1)):
                g.below[c] = high - 1

    def _section(self, tag):
        """The first <thead> stands above everything, wherever it is written, and the first <tfoot> below. No cell goes
        on into the next part."""
        self._close_row()
        g = self.grids[-1]
        g.below = {}
        g.part = g.head if tag == "thead" and not g.head else g.foot if tag == "tfoot" and not g.foot else g.body

    def _close_table(self):
        self._close_row()
        g = self.grids[-1]
        rows = g.above + g.head + g.body + g.foot
        if g.tables:
            self.nested = self.nested or g.cells > 1
            rows = [told for row in rows for told in self._told(row)]
        self.grids.pop()
        del g                                            # _give empties `rows`, and nothing else should hold them
        if self.grids:
            self.grids[-1].held += rows
        else:
            self._give(rows)

    @staticmethod
    def _told(row):
        """The rows that a row with tables in its cells gives."""
        if len(row) == 2 and isinstance(row[1], list):
            by, rows = row[0] - 1, row[1]
            return [tuple(x if at % 2 else x + by for at, x in enumerate(r)) for r in rows] if by else rows
        return [tuple("\n".join(" ".join(r[1::2]) for r in x if r) if isinstance(x, list) else x for x in row)]

    def without_a_head(self, more):
        """At the end of a page that isn't all read: an open table is dropped in the middle of its head, and where its
        head may still have come. `more()` says whether there is one in what wasn't read."""
        if all(any(g.head) and g.part is not g.head for g in self.grids):
            return
        grids, self.grids, said, self.said = self.grids, [], self.said, []
        if any(g.part is g.head for g in grids):
            return
        if not more():                                   # where that takes too long, the table is gone
            self.grids, self.said = grids, said

    def handle_starttag(self, tag, attrs):
        if self.skip:
            if self.skip != "xml" or tag not in ("body", "table"):
                return
            self.skip = ""
        if tag in self._SKIP:
            self.skip = tag
        elif tag == "title":
            self.titled = not self.title
        elif tag == "table":
            while self.grids and not self.grids[-1].inside:       # not in a cell: the one before it ends here
                self._close_table()
            if len(self.grids) == MAX_DEPTH:
                raise Refused("nested")
            if self.grids and self.grids[-1].held is None:
                self.grids[-1].held, self.grids[-1].tables = [], True
            self._put_away()
            self.grids.append(_Grid())
        elif tag == "tr":
            self._open_row()
        elif tag in ("td", "th"):
            self._open_cell(dict(attrs))
        elif tag in ("thead", "tbody", "tfoot") and self.grids:
            self._section(tag)
        elif tag in self._BLOCK:
            self.said.append("\n")

    def handle_startendtag(self, tag, attrs):
        if tag not in self._SKIP and tag != "title":
            self.handle_starttag(tag, attrs)

    def handle_endtag(self, tag):
        if self.skip:
            self.skip = "" if tag == self.skip else self.skip
        elif tag == "title":
            self.titled = False
        elif tag == "table" and self.grids:
            self._close_table()
        elif tag == "tr" and self.grids:
            self._close_row()
        elif tag in ("td", "th") and self.grids:
            self._close_cell()
        elif tag in ("thead", "tbody", "tfoot") and self.grids:
            self._section("")
        elif tag in self._BLOCK:
            self.said.append("\n")

    def handle_data(self, data):
        if not self.skip:
            (self.title if self.titled else self.said).append(_SPACES.sub(" ", data))

    def finish(self):
        """What is still open ends here."""
        self.room = Budget(_TO_THE_END, _TO_THE_END)
        self._put_away()
        while self.grids:
            self._close_table()


_SPACES = re.compile(r"\s{2,}|[^\S ]")                    # all but a single space
_HEAD_TAG, _HEAD_BYTES = re.compile("<thead", re.I), re.compile(b"<\0*t\0*h\0*e\0*a\0*d", re.I)    # in UTF-16 too


def _html(path, budget, watch, name):
    """(title, the page's one part in a list, how many were left out: 1 for a page that _Page.nested says to keep or
    leave as a whole and that has a password's label)."""
    with open(path, "rb") as f:
        raw = f.read(sheets.MAX_CSV + 1)
    long = len(raw) > sheets.MAX_CSV
    text = _page_text(raw[:sheets.MAX_CSV])
    if long:
        text = cuts.ended(text, text.rfind(">") + 1)
    if _is_workbook(text):
        raise Refused("another_kind")
    label = _sheet_name(text)
    page = _Page(sheets._Rows(budget, label))
    out, out.cut = page.out, long

    def read_():
        page.feed(text)
        page.close()

    def a_head():
        if _HEAD_TAG.search(text, page.at):
            return True
        if long:
            with open(path, "rb") as f:
                f.seek(max(0, sheets.MAX_CSV - 24))      # one the limit went through counts too
                last = b""
                while True:
                    piece = f.read(1 << 20)
                    if _HEAD_BYTES.search(last + piece):
                        return True
                    if not piece:
                        break
                    last = piece[-24:]
        return False

    def tables():
        if out.cut:
            page.without_a_head(a_head)

    def guarded(step):
        try:
            step()
        except (Refused, OSError):
            raise
        except Exception:                                # _Full, or the standard parser over a broken declaration, in
            out.cut = True                               # several ways
    for step in read_, tables, page.finish:
        if not watch.within(HTML_SECONDS, guarded, step)[1]:
            out.cut = True
    if page.nested:
        from hayfind.readers import tables_guard
        said, whole = watch.within(HTML_SECONDS, tables_guard.labelled, name, label, page.texts)
        if said or not whole:
            return "", [], 1
    return " ".join("".join(page.title).split()), ([Part("sheet" if label else "row", 1 if label else None, label, False,
                                                         out.rows, None, out.cut)] if out.rows or out.cut else []), 0

# ------------------------------------------------------------------ .ppt and .pps

_DOCUMENT, _SLIDE, _SLIDE_ATOM, _NOTES, _SHOW = 0x03E8, 0x03EE, 0x03EF, 0x03F0, 0x03F9
_LISTED, _LIST, _DRAWING = 0x03F3, 0x0FF0, 0x040C
_USER, _EDIT, _PLACES = 0x0FF6, 0x0FF5, 0x1772
_HEAD, _WIDE, _NARROW, _REFERENCE = 0x0F9F, 0x0FA0, 0x0FA8, 0x0F9E
_FIELDS = frozenset((0x0FD8, 0x0FF7, 0x0FF8, 0x1015))    # slide number, date and time: a letter stands for each
_GROUPS, _GROUP, _SHAPE = 0xF002, 0xF003, 0xF004
_ABOUT, _TEXTBOX, _DATA, _INSIDE = 0xF00A, 0xF00D, 0xF011, 0xF00F
_OPTIONS = frozenset((0xF00B, 0xF121, 0xF122))
_PLACEHOLDER, _PLACEHOLDER_12 = 0x0BC3, 0x0420
_IS_TABLE, _WORD_ART = 0x039F, 0x00C0
_LEFT_OUT = frozenset((5, 7, 8, 9, 10, 11))              # placeholders: a slide's picture, date, number, footer, header
_TITLES, _TITLE_TEXTS = frozenset((13, 15, 17)), frozenset((0, 6))
_LOCKED_TOKEN = 0xF3D1C4DF
_LINE = 20                                               # the shape that is a table's border


def _records(data, at, end):
    """(type, instance, start, end) of the records in a piece of a stream."""
    while at + 8 <= end:
        first, kind, length = struct.unpack_from("<HHL", data, at)
        at += 8
        if length > end - at:
            raise Refused("broken")
        yield kind, first >> 4, at, at + length
        at += length


def _record(data, at, kind):
    """(start, end) of the record at `at`, which has to be of this kind."""
    found = next(_records(data, at, len(data)), None)
    if found is None or found[0] != kind:
        raise Refused("broken")
    return found[2:]


def _current(data, user):
    """(where the document is, {number: where it is now} for everything a save has a number for)."""
    if len(user) >= 20 and _u16.unpack_from(user, 2)[0] == _USER:
        token, at = struct.unpack_from("<LL", user, 12)
        if token == _LOCKED_TOKEN:
            raise Refused("encrypted")
    else:                                                # without it, the last save is the last one in the stream
        at = max((start - 8 for kind, _n, start, _end in _records(data, 0, len(data)) if kind == _EDIT), default=0)
    where, document, seen = {}, None, set()
    while at and at not in seen:
        seen.add(at)
        start, end = _record(data, at, _EDIT)
        if end - start < 28:
            raise Refused("broken")
        at, places, number = struct.unpack_from("<8xLLL", data, start)
        if end - start >= 32 and _u32.unpack_from(data, start + 28)[0]:
            raise Refused("encrypted")
        document = number if document is None else document
        start, end = _record(data, places, _PLACES)
        while start + 4 <= end:
            first, = _u32.unpack_from(data, start)
            first, n = first & 0xFFFFF, first >> 20
            start += 4
            if start + 4 * n > end:
                raise Refused("broken")
            for i, place in enumerate(struct.unpack_from("<%dL" % n, data, start)):
                where.setdefault(first + i, place)       # the newest save comes first
            start += 4 * n
    if document not in where:
        raise Refused("broken")
    return where[document], where


class _Said(object):
    """One text: what kind of box it is for, its letters, and the places of those that stand for a field."""

    def __init__(self, kind=None):
        self.kind, self.text, self.fields = kind, "", set()

    def paragraphs(self):
        text = self.text
        if self.fields:
            text = "".join(c for i, c in enumerate(text) if i not in self.fields)
        return text.replace("\x0b", "\n").split("\r")


def _texts(data, start, end, out):
    """Adds the texts of a piece to `out`, a list of _Said and, for a text that stands in the document's list, of its
    number there."""
    for kind, _n, at, stop in _records(data, start, end):
        if kind == _HEAD:
            out.append(_Said(_u32.unpack_from(data, at)[0] if stop - at >= 4 else None))
        elif kind == _REFERENCE and stop - at >= 4:
            out.append(_u32.unpack_from(data, at)[0])
        elif kind in (_WIDE, _NARROW):
            if not out or not isinstance(out[-1], _Said) or out[-1].text:
                out.append(_Said())
            raw = data[at:stop]
            out[-1].text = raw.decode("latin-1") if kind == _NARROW else _halves(raw)
        elif kind in _FIELDS and stop - at >= 4 and out and isinstance(out[-1], _Said):
            out[-1].fields.add(_u32.unpack_from(data, at)[0])


def _lists(data, document):
    """(the slides, the notes pages) as the document lists them: [(number for _current, its own number, its texts)]."""
    out = {0: [], 2: []}
    start, end = _record(data, document, _DOCUMENT)
    for kind, n, at, stop in _records(data, start, end):
        if kind != _LIST or n not in out:
            continue
        for what, _n, here, over in _records(data, at, stop):
            if what == _LISTED:
                if over - here < 16:
                    raise Refused("broken")
                number, own = struct.unpack_from("<L8xL", data, here)
                out[n].append((number, own, []))
            elif out[n]:
                _texts(data, here - 8, over, out[n][-1][2])
    return out[0], out[2]


class _Shape(object):
    """What a shape's record says of it."""

    def __init__(self, data, start, end):
        self.line = self.gone = self.table = False
        self.placeholder, self.art, self.box, self.texts = None, "", None, []
        for kind, n, at, stop in _records(data, start, end):
            if kind == _ABOUT and stop - at >= 8:
                self.line, self.gone = n == _LINE, bool(_u32.unpack_from(data, at + 4)[0] & 8)
            elif kind in _OPTIONS:
                self._options(data, n, at, stop)
            elif kind == _INSIDE and stop - at >= 16:
                self.box = struct.unpack_from("<ll", data, at)
            elif kind == _TEXTBOX:
                _texts(data, at, stop, self.texts)
            elif kind == _DATA:
                for what, _n, here, over in _records(data, at, stop):
                    if what == _PLACEHOLDER and over - here >= 5 and self.placeholder not in _LEFT_OUT:
                        self.placeholder = data[here + 4]
                    elif what == _PLACEHOLDER_12 and over > here and data[here] in _LEFT_OUT:
                        self.placeholder = data[here]

    def _options(self, data, n, at, stop):
        more = at + 6 * n                                # where the values too long for four bytes begin
        if more > stop:
            raise Refused("broken")
        for i in range(n):
            what, value = struct.unpack_from("<HL", data, at + 6 * i)
            if what & 0x3FFF == _IS_TABLE:
                self.table = bool(value & 1)
            if what & 0x8000:
                if what & 0x3FFF == _WORD_ART:
                    raw = data[more:min(stop, more + value)]
                    self.art = raw[:len(raw) & ~1].decode("utf-16-le", "surrogatepass").split("\0")[0]
                more += value


class _Deck(object):
    def __init__(self, data, user):
        self.data = data
        document, self.where = _current(data, user)
        self.slides, notes = _lists(data, document)
        self.notes = {own: (number, texts) for number, own, texts in reversed(notes)}
        self.seen = set()

    def page(self, number, kind):
        """The (start, end) of a slide or a notes page, None when it was read before or nothing is there."""
        place = self.where.get(number)
        if place is None or place in self.seen:
            return None
        self.seen.add(place)
        found = next(_records(self.data, place, len(self.data)), None) if place < len(self.data) else None
        return found[2:] if found and found[0] == kind else None

    def read(self, budget, parts):
        """Whether the list of slides was read to its end."""
        for no, (number, _own, texts) in enumerate(self.slides, 1):
            if no > slides.MAX_LISTED:
                return False
            place = self.page(number, _SLIDE)
            if place is None:
                continue
            slide, hidden, notes = slides._Slide(budget), False, 0
            for kind, _n, at, stop in _records(self.data, *place):
                if kind == _SLIDE_ATOM and stop - at >= 20:
                    notes, = _u32.unpack_from(self.data, at + 16)
                elif kind == _SHOW and stop - at >= 12:
                    hidden = bool(self.data[at + 10] & 4)
            self._page(slide, place, texts)
            number, texts = self.notes.get(notes, (None, ())) if notes and not slide.full else (None, ())
            place = self.page(number, _NOTES)
            if place is not None:
                slide.out = slide.notes
                self._page(slide, place, texts)
            if not slides._add(parts, slide.part(no, hidden)) or slide.full:
                break
        return True

    def _page(self, slide, place, listed):
        asked = set()
        for kind, _n, at, stop in _records(self.data, *place):
            if kind == _DRAWING:
                self._group(slide, at, stop, listed, asked, 0)
        for i, said in enumerate(listed):
            if i not in asked and isinstance(said, _Said):
                self._say(slide, said.paragraphs(), said.kind in _TITLE_TEXTS)

    def _group(self, slide, start, end, listed, asked, depth):
        if depth > MAX_DEPTH:
            raise Refused("nested")
        for kind, _n, at, stop in _records(self.data, start, end):
            if slide.full:
                return
            if kind == _GROUP:
                first = next(_records(self.data, at, stop), None)
                if first and first[0] == _SHAPE and _Shape(self.data, *first[2:]).table:
                    self._table(slide, at, stop, listed, asked)
                    continue
            if kind in (_GROUPS, _GROUP):
                self._group(slide, at, stop, listed, asked, depth + 1)
            elif kind == _SHAPE:
                shape = _Shape(self.data, at, stop)
                titled = shape.placeholder in _TITLES
                for said, title in self._said(shape, listed, asked):
                    self._say(slide, said, titled or title)

    @staticmethod
    def _said(shape, listed, asked):
        """[(paragraphs, whether they are a title's)] of a shape. What it asks of the document's list is asked for even
        when the shape itself is left out."""
        out = []
        for said in shape.texts:
            if not isinstance(said, _Said):
                asked.add(said)
                said = listed[said] if said < len(listed) else None
            if isinstance(said, _Said):
                out.append((said.paragraphs(), said.kind in _TITLE_TEXTS))
        if shape.gone or shape.placeholder in _LEFT_OUT:
            return []
        return out or ([(shape.art.replace("\r\n", "\r").replace("\n", "\r").split("\r"), False)] if shape.art else [])

    @staticmethod
    def _say(slide, paragraphs, titled=False):
        slide.titled = titled
        for p in paragraphs:
            if slide.full:
                break
            slide.start_paragraph()
            slide.text(_joined(p))
            slide.end_paragraph()
        slide.titled = False

    def _table(self, slide, start, end, listed, asked):
        """A table is a group of boxes: their places say which row and which column each is."""
        rows, columns = {}, set()
        for i, (kind, _n, at, stop) in enumerate(_records(self.data, start, end)):
            shape = _Shape(self.data, at, stop) if i and kind == _SHAPE else None
            if kind == _GROUP:
                raise Refused("nested")
            if shape is None or shape.line or shape.gone:
                continue
            if shape.box is None:
                raise Refused("broken")
            left, top = shape.box
            columns.add(left)
            said = [p for paragraphs, _title in self._said(shape, listed, asked) for p in paragraphs]
            rows.setdefault(top, {}).setdefault(left, []).extend(said)
        order = {left: i for i, left in enumerate(sorted(columns))}
        slide.start_table()
        for top in sorted(rows):
            slide.start_row()
            done = 0
            for left in sorted(rows[top]):
                if order[left] > done:
                    slide.start_cell()
                    slide.end_cell(order[left] - done)
                slide.start_cell()
                self._say(slide, rows[top][left])
                slide.end_cell()
                done = order[left] + 1
            slide.end_row()
            if slide.full:
                break
        slide.end_table()


def _ppt(path, budget, parts):
    with _container(path) as ole:
        if ole.exists("EncryptedSummary"):
            raise Refused("encrypted")
        # A file for PowerPoint 95 and 97 at once has what 97 reads in a folder.
        inside = ("PP97_DUALSTORAGE",) if ole.exists("PP97_DUALSTORAGE/PowerPoint Document") else ()
        data = _stream(ole, *inside, "PowerPoint Document")
        user = _stream(ole, *inside, "Current User") or b""
    if not data:
        raise Refused("broken")
    return _Deck(data, user).read(budget, parts)

# ------------------------------------------------------------------ the reader


_ARCHIVE = re.compile(rb"(?:[\w-]+:[^\n]*\n(?:[ \t][^\n]*\n)*){0,100}?(?:mime-version|content-type):", re.I)


def _sheet(path, budget, parts, watch, name):
    """(title, whether all was read, how many tables were left out) of a file with the ending .xls, by what it holds."""
    content, left_out = sniff.look(path), 0
    if content == sniff.OLE:
        return _xls(path, budget, parts) + (0,)
    if content == sniff.ZIP:
        with Package(path) as package:
            newer = sheets._ods if "content.xml" in package else sheets._xlsx
            title, got, whole = newer(package, budget)
    elif content == sniff.HTML:
        (title, got, left_out), whole = _html(path, budget, watch, name), True
    elif content in (sniff.TEXT, sniff.EMPTY):
        with open(path, "rb") as f:
            if _ARCHIVE.match(f.read(sniff.HEAD).lstrip(b"\xef\xbb\xbf\r\n\t ")):       # a mail's first lines
                raise Refused("another_kind")
        title, got, whole = sheets._csv(path, ".tsv", budget)
    else:
        raise Refused("another_kind")
    parts += got
    return title, whole, left_out


def _guarded(call, *args):
    """What `call` gives. Whatever xlrd, olefile or this module raises over a file says that the file can't be read."""
    try:
        return call(*args)
    except Refused:
        raise
    except Exception as e:
        if isinstance(e, OSError) and e.errno is not None:   # the disk's; olefile's own errors have no number
            raise
        raise Refused("broken") from None


def read(path, name=""):
    """The Record of an old Office file, for child.write. A file that can't be read gives one with a flag and no parts;
    a disk that can't raises OSError."""
    old_sheet = kinds.ending(name or os.path.basename(path)) == ".xls"
    if not old_sheet and sniff.look(path) == sniff.ZIP:
        return slides.read(path)
    parts, title, left_out = [], "", 0
    try:
        with Watch() as watch:
            if old_sheet:
                got, whole = watch.within(SECONDS, _guarded, _sheet, path, Budget(), parts, watch, name, most=MEMORY)
                title, whole, left_out = got if whole else ("", False, 0)
            else:
                got, whole = watch.within(SECONDS, _guarded, _ppt, path, Budget(), parts, most=MEMORY)
                whole = whole and got
        if not any(p.rows or p.lines for p in parts) and (not whole or any(p.cut for p in parts)):
            raise Refused("broken")
    except Refused as e:
        return Record(flags=("locked" if e.why == "encrypted" else "unreadable",))
    return Record(title, parts, () if whole else ("cut",), left_out)
