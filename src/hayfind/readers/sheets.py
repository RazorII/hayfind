"""sheets.py: the cells of .xlsx, .xlsm, .ods, .csv and .tsv files, and the rule that makes entries of any table's rows.

  read(path, name)      a file's child.Record, in the child process. `path` is the staged copy, `name` the file's own
                        name, whose ending says how it is read
  entries(parts, own)   the Entry list of a record's parts, in the main process, for every kind that has rows

read() gives one Part per sheet, in the workbook's order and with its number there; hidden ones are marked, and chart
sheets are counted but have no part. A CSV file is one part. Cells are text as a person reads them:

  numbers     without a needless point, 15 digits at most; percentages and amounts as their plain number
  dates       2026-03-14, 09:30 or 2026-03-14 09:30, where the cell's format is one; a number without such a format
              stays a number. Both calendars. A duration ([h]:mm) is one: 31:30, never 07:30
  formulas    their result as the file last saved it, never the formula
  the rest    TRUE and FALSE, errors as #DIV/0!, texts with their line breaks

Not read: charts, pictures, shapes, macros, comments on cells, phonetic text. A row has its own number, so a gap shows
where rows are empty.

A file with a DOCTYPE, or anything else no honest file has, is "unreadable" as a whole. One that is damaged or goes
over a limit of unpack or xml_parts keeps what came before, marked as cut, when that is anything. A CSV file never
fails for its letters or its quotes: see charset.py and _records.

entries(): a sheet or a CSV file whose rows are records gives each row as an entry, "Header: value" for every filled
cell, up to `own` rows in the file; everything else goes into windows of whole rows, " | " between the cells.

  records     a header in the first HEADER_ROWS rows, at least MIN_ROWS rows under it, and at least FIT of them with the
              header's number of columns. Empty cells at a row's end aren't known here, so that means: two or more
              filled cells, and none to the right of the header's last
  a header    two or more filled cells, none a number, a date or an amount, at most half of them there before
  a window    the sheet's name, the header (HEADER_TEXT characters of it) unless it is in the window, the rows
  Entry       text; kind, name, first and last: the place, "sheet" or "row", the sheet's name, the first and the last
              row in it; no: the sheet's number; hidden; own: whether it is one row's own entry

No entry is over WINDOW characters. A row that is longer is cut into several, each with the row's number. The rows down
to the header are always in a window too, so a title above it and a long header's every word are found.

stdlib only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import math
import os
import re
from array import array
from collections import namedtuple
from datetime import datetime, timedelta

from hayfind import cuts
from hayfind.readers import charset, kinds
from hayfind.readers.child import MAX_CELLS, MAX_LABEL, MAX_NO, MAX_PARTS, MAX_TEXT, Budget, Part, Record
from hayfind.readers.unpack import Package, Refused
from hayfind.readers.xml_parts import START, TEXT, events, relations

MAX_STRINGS = 32_000_000            # bytes of shared strings kept, and
MAX_STRING_COUNT = 4_000_000        # how many
MAX_STYLES = 100_000
MAX_CSV = 16_000_000                # bytes of a CSV file that are read
KEEPS = frozenset(("broken", "size", "xml", "missing", "too_big", "too_many"))   # damaged, or longer than is read

WINDOW, OVERLAP = 3_000, 300        # as common's
MAX_OWN = 2_000                     # rows of one file with an entry of their own
HEADER_ROWS, MIN_ROWS, FIT = 10, 10, 0.9
HEADER_TEXT = 500                   # characters of a header that are repeated
MAX_GAP = 8                         # empty cells in a row a window keeps; those after them are left out

Entry = namedtuple("Entry", "text kind name first last no hidden own")

# ------------------------------------------------------------------ a cell's text

_ISO = re.compile(r"(\d{4}-\d\d-\d\d)(?:[T ](\d\d:\d\d)(?::(\d\d)(?:[.,]\d+)?)?)?(?:Z|[+-]\d\d:?\d\d)?\Z")
_SPAN = re.compile(r"(-?)P(?:(\d{1,9})D)?(?:T(?:(\d{1,9})H)?(?:(\d{1,9})M)?(?:(\d{1,9})(?:[.,]\d+)?S)?)?\Z")
_ESCAPE = re.compile("_x([0-9A-Fa-f]{4})_")
# Excel's own formats that show a date, a time, both, or hours that go on past 24. A file has only their number: what it
# means is in ECMA-376 Part 1, 18.8.30. From 71 on they are the Thai ones.
_BUILT_IN = {**{i: "d" for i in (14, 15, 16, 17, *range(27, 37), *range(50, 59), 71, 72, 73, 74, 81)},
             **{i: "t" for i in (18, 19, 20, 21, 45, 47, 75, 76, 78, 80)}, 22: "dt", 77: "dt", 46: "[h]", 79: "[h]"}


def format_kind(code):
    """What a number format shows: "d" a date, "t" a time of day, "dt" both, "[h]", "[m]" or "[s]" a duration in that
    unit, None a number. A single m is a month or a minute and says nothing."""
    s = re.sub(r'"[^"]*"|\\.|_.|\*.', "", code[:1_000]).split(";")[0].lower()
    s = re.sub(r"\[(?!(?:h+|m+|s+)\])[^\]]*\]", "", s)
    if re.search(r"y|d|mmm", s):
        return "dt" if re.search(r"[hs]", s) else "d"
    span = re.search(r"\[([hms])", s)
    return "[%s]" % span.group(1) if span else "t" if re.search(r"[hs]", s) else None


def _float(v):
    try:
        f = float(v) if len(v) <= 400 else math.nan
    except ValueError:
        f = math.nan
    return f if math.isfinite(f) else None


def number(v):
    """A stored number as text; what isn't one stays as it is."""
    f = _float(v)
    if f is None:
        return v
    return str(int(f)) if f == int(f) and abs(f) < 1e15 else "%.15g" % f


def _clock(seconds, hours="%02d"):
    m, s = divmod(seconds, 60)
    return (hours + ":%02d") % divmod(m, 60) + (":%02d" % s if s else "")


def from_serial(v, kind, from_1904=False):
    """A stored day count as its format shows it. Days count from 1899-12-30, as Excel's 1900 has a 29 February that
    never was, and from the day after for the days before it; or from 1904-01-01."""
    f = _float(v)
    if f is None or not kind or abs(f) >= 2_958_466:
        return number(v)
    seconds = int(round(abs(f) * 86_400))
    if kind[0] == "[":
        sign = "-" if f < 0 and seconds else ""
        if kind == "[h]":
            return sign + _clock(seconds, "%d")
        return sign + ("%d" % seconds if kind == "[s]" else "%d:%02d" % divmod(seconds, 60))
    if f < 0:
        return number(v)
    day, seconds = divmod(seconds, 86_400)
    start = datetime(1904, 1, 1) if from_1904 else datetime(1899, 12, 31 if f < 61 else 30)
    try:
        date = (start + timedelta(days=day)).date().isoformat()
    except OverflowError:
        return number(v)
    return date if kind == "d" else _clock(seconds) if kind == "t" else date + " " + _clock(seconds)


def iso_date(v):
    """A date written out, as .ods has every one: without a time of 00:00:00."""
    m = _ISO.match(v)
    if not m:
        return v
    day, clock, seconds = m.groups()
    seconds = "" if seconds in (None, "00") else ":" + seconds
    return day if clock in (None, "00:00") and not seconds else "%s %s%s" % (day, clock, seconds)


def iso_span(v):
    """A time of day or a duration as .ods has it: PT31H30M00S is 31:30."""
    m = _SPAN.match(v)
    if not m:
        return v
    d, h, mi, s = (int(x or 0) for x in m.groups()[1:])
    return m.group(1) + _clock(((d * 24 + h) * 60 + mi) * 60 + s)


def _count(s, most=MAX_NO):
    """A whole number from 1 to `most` in an attribute, else None."""
    return int(s) if s and len(s) <= 10 and s.isascii() and s.isdigit() and 1 <= int(s) <= most else None


def _column(ref):
    """The column a cell's "AB12" names, None when it names none."""
    n = 0
    for c in (ref or "")[:4]:
        if not "A" <= c <= "Z":
            break
        n = n * 26 + ord(c) - 64
    return n or None

# ------------------------------------------------------------------ rows, counted while they are read


class _Text(object):
    """The pieces of one text, up to MAX_TEXT characters."""

    def __init__(self):
        self.pieces, self.room, self.whole = [], MAX_TEXT, True

    def add(self, s, whole=True):
        self.whole = self.whole and whole and len(s) <= self.room
        if self.room >= 0:                               # below: a text that was cut
            self.pieces.append(s[:self.room])
            self.room -= len(s)

    def text(self):
        said = "".join(self.pieces)
        return cuts.ended(said) if self.room < 0 else said


class _Rows(object):
    """One part's rows, as many as the budget has room for. `more` turns False when no other row can be kept."""

    def __init__(self, budget, label=""):
        budget.text -= min(len(label), MAX_LABEL)
        self.budget, self.rows, self.cut, self.more, self.last = budget, [], False, True, 0
        self.full = False                                # a cell was cut: its row is the last one
        self._new()

    def _new(self):
        self.cells, self.end, self.room = {}, 0, self.budget.text

    def no_cell(self, column):
        """An empty cell: the next one that names no column stands behind it."""
        self.end = max(self.end, min(MAX_CELLS, column or self.end + 1))

    def cell(self, column, text, times=1):
        """A cell in its column (None: behind the one before), or `times` equal ones."""
        column = column if column and column not in self.cells else self.end + 1
        self.end = max(self.end, min(MAX_CELLS, column + times - 1))
        text = text.strip()
        if not text:
            return
        if column + times - 1 > MAX_CELLS:
            self.cut = True
        for c in range(column, min(MAX_CELLS, column + times - 1) + 1):
            if len(text) > self.room:
                text, self.room, self.cut, self.full = cuts.text(text, self.room), 0, True, True
                self.cells.setdefault(c, text or " ")    # it counts as filled: the row is refused, not taken for empty
                return
            self.cells[c] = text
            self.room -= len(text)

    def end_row(self, number=None, times=1):
        """The row is complete. Its number is the next one where it has none, or one that doesn't rise."""
        first = number if number and number > self.last else self.last + 1
        cells = [self.cells.get(c, "") for c in range(1, max(self.cells) + 1)] if self.cells else []
        self._new()
        if cells:
            for no in range(first, first + times):
                if no > MAX_NO:
                    self.cut, self.more = True, False
                    return
                kept, whole = self.budget.row(cells)
                if kept:
                    self.rows.append((no, kept))
                if self.full:
                    self.budget.text = 0
                if not whole:
                    self.cut = True
                    if self.budget.spent:
                        self.more = False
                        return
        self.last = min(MAX_NO, first + times - 1)

# ------------------------------------------------------------------ .xlsx and .xlsm


class _Strings(object):
    """The shared strings, packed: there can be more of them than all sheets show, and a str for each takes three
    times the room."""

    def __init__(self):
        self._bytes, self._ends, self._short, self._cache = bytearray(), array("I"), set(), {}

    def read(self, stream):
        """Those over the limits are left out, which is a loss only where a cell names one: see get."""
        now, take, phonetic = None, False, 0
        for what, name, value in events(stream):
            if what == TEXT:
                if take:
                    now.add(name, value)
            elif name == "x:si":
                if what == START:
                    now = _Text()
                elif now is not None:
                    b = _unescaped(now.text()).strip().encode("utf-8", "replace")
                    if len(self._bytes) + len(b) > MAX_STRINGS or len(self._ends) >= MAX_STRING_COUNT:
                        return
                    if not now.whole:
                        self._short.add(len(self._ends))
                    self._bytes += b
                    self._ends.append(len(self._bytes))
                    now = None
            elif name == "x:rPh":
                phonetic += 1 if what == START else -1
            elif name == "x:t":
                take = what == START and now is not None and not phonetic

    def get(self, i):
        """(the text, whether it is all there)."""
        if i is None or i >= len(self._ends):
            return "", False
        if i not in self._cache:
            if len(self._cache) >= 10_000:
                self._cache.clear()
            self._cache[i] = self._bytes[self._ends[i - 1] if i else 0:self._ends[i]].decode("utf-8")
        return self._cache[i], i not in self._short


def _unescaped(s):
    """Excel writes a control character as _x000D_, and an underscore that would look like one as _x005F_."""
    return _ESCAPE.sub(lambda m: chr(int(m.group(1), 16)), s) if "_x" in s else s


def _formats(stream):
    """For each cell format, by its place in the list, what format_kind says."""
    own, out, inside = {}, [], None
    for what, name, a in events(stream):
        if name in ("x:numFmts", "x:cellXfs"):
            inside = name if what == START else None
        elif what != START:
            continue
        elif name == "x:numFmt" and inside == "x:numFmts" and len(own) < MAX_STYLES:
            own[a.get("numFmtId")] = format_kind(a.get("formatCode", ""))
        elif name == "x:xf" and inside == "x:cellXfs" and len(out) < MAX_STYLES:
            i = a.get("numFmtId", "0")
            out.append(own[i] if i in own else _BUILT_IN.get(_count(i)))
    return out


def _xlsx_value(cell, text, strings, formats, from_1904, room):
    """(a cell's text, whether it is all there)."""
    t, whole, kind = text.text(), text.whole, cell.get("t", "n")
    if not t:
        return "", whole
    if not room:                                         # the row is full: what the cell holds doesn't matter
        return ".", whole
    if kind == "s":
        return strings.get(0 if t == "0" else _count(t))
    if kind == "b":
        return {"1": "TRUE", "true": "TRUE", "0": "FALSE", "false": "FALSE"}.get(t, t), whole
    if kind == "d":
        return iso_date(t), whole
    if kind == "n":
        i = _count(cell.get("s")) or 0
        return from_serial(t, formats[i] if i < len(formats) else None, from_1904), whole
    return _unescaped(t), whole


def _xlsx_sheet(stream, out, strings, formats, from_1904):
    number_, cell, text, take, phonetic = None, None, None, False, 0
    for what, name, value in events(stream):
        if what == TEXT:
            if take:
                text.add(name, value)
        elif name == "x:c":
            if what == START:
                if cell is not None:
                    raise Refused("broken")              # a cell in a cell
                cell = value
                continue
            col = _column(cell.get("r"))
            if text is None:                             # a format and nothing else, as whole columns can have it
                out.no_cell(col)
            else:
                t, whole = _xlsx_value(cell, text, strings, formats, from_1904, out.room > 0)
                out.cut = out.cut or not whole
                out.cell(col, t)
            cell = text = None
        elif name == "x:row":
            if what == START:
                number_ = _count(value.get("r"))
            else:
                out.end_row(number_)
                if not out.more:
                    return
        elif name == "x:rPh":
            phonetic += 1 if what == START else -1
        elif name in ("x:v", "x:t"):
            take = (what == START and cell is not None and not phonetic
                    and (name == "x:v") != (cell.get("t") == "inlineStr"))
            if take and text is None:
                text = _Text()


def _workbook(stream):
    """[(name, relation, hidden)] in the workbook's order, and whether it counts days from 1904."""
    sheets, from_1904, root = [], False, None
    for what, name, a in events(stream):
        if what != START:
            continue
        root = root or name
        if name == "x:sheet":
            sheets.append((a.get("name", ""), a.get("r:id"), a.get("state", "visible") != "visible"))
        elif name == "x:workbookPr":
            from_1904 = a.get("date1904", "").lower() in ("1", "true")
    if root != "x:workbook":
        raise Refused("broken")                          # a text or a presentation under another ending
    return sheets, from_1904


def _xlsx(package, budget):
    top = {r.kind: r.part for r in relations(package, "").values()}
    main = top.get("officeDocument", "xl/workbook.xml")
    to = relations(package, main)
    beside = {r.kind: r.part for r in to.values()}
    with package.open(main) as s:
        sheets, from_1904 = _workbook(s)
    title, whole = _title(package, top.get("core-properties"))
    strings, formats = _Strings(), []

    def read_strings():
        with package.open(beside["sharedStrings"]) as s_:
            strings.read(s_)

    def read_formats():
        with package.open(beside["styles"]) as s_:
            formats.extend(_formats(s_))
    for kind, read_ in (("sharedStrings", read_strings), ("styles", read_formats)):
        if kind in beside and not _kept(read_):
            whole = False
    parts, seen = [], set()
    for no, (name, link, hidden) in enumerate(sheets, 1):
        there = to.get(link)
        if there is not None and (there.kind != "worksheet" or there.part in seen):
            continue                                     # a chart, a dialog, or a sheet the list names again
        if len(parts) == MAX_PARTS:
            whole = False
            break
        out = _Rows(budget, name)
        if there is not None:
            seen.add(there.part)
        parts.append(_part(package, there and there.part, out, no, name, hidden,
                           lambda s, o: _xlsx_sheet(s, o, strings, formats, from_1904)))
    return title, parts, whole


def _part(package, part, out, no, name, hidden, read_):
    def sheet():
        with package.open(part) as s:                    # None, a sheet that isn't there: "missing"
            read_(s, out)
    if not _kept(sheet):
        out.cut = True
    return Part("sheet", no, name, hidden, out.rows, None, out.cut)


def _kept(read_):
    """Whether a part was read to its end. False: it is damaged or too long, and what came before may be kept."""
    try:
        read_()
        return True
    except Refused as e:
        if e.why not in KEEPS:
            raise
        return False


def _title(package, part):
    """(the title in a file's properties, whether that part could be read)."""
    out, take = _Text(), False

    def properties():
        nonlocal take
        with package.open(part) as s:
            for what, name, value in events(s):
                if what == TEXT:
                    if take:
                        out.add(name)
                elif name == "dc:title":
                    take = what == START
    whole = part is None or _kept(properties)
    return out.text(), whole

# ------------------------------------------------------------------ .ods

_CELLS = ("table:table-cell", "table:covered-table-cell")
_NOT_READ = frozenset(("office:annotation", "table:tracked-changes", "table:content-validations", "table:shapes",
                       "table:dde-links", "text:note", "text:ruby-text", "text:tracked-changes"))
_SPACE = re.compile("[ \t\r\n]+")


def _ods_value(a, text):
    """A cell's text: from its value where it has one, since the text beside it is written for one language."""
    kind = a.get("office:value-type")
    if kind in ("float", "percentage", "currency") and a.get("office:value"):
        return number(a["office:value"])
    if kind == "date" and a.get("office:date-value"):
        return iso_date(a["office:date-value"])
    if kind == "time" and a.get("office:time-value"):
        return iso_span(a["office:time-value"])
    if kind == "boolean" and a.get("office:boolean-value"):
        return a["office:boolean-value"].upper()
    return text or a.get("office:string-value", "")


def _ods(package, budget):
    if "META-INF/manifest.xml" in package:
        with package.open("META-INF/manifest.xml") as s:
            if any(name == "manifest:encryption-data" for _what, name, _a in events(s)):
                raise Refused("encrypted")
    title, whole = _title(package, "meta.xml" if "meta.xml" in package else None)
    parts, out = [], None                                # `out` the rows of the sheet that is being read
    label, no, hides = "", 0, False

    def close():
        parts.append(Part("sheet", no, label, hides, out.rows, None, out.cut))

    def content():
        nonlocal out, label, no, hides
        root, body, style, hidden = None, False, None, set()
        skip = 0                                         # inside something that isn't read, how deep
        times, cell, text, paragraph, first = 1, None, None, 0, True
        for what, name, a in events(s):
            if skip:
                skip += 0 if what == TEXT else 1 if what == START else -1
                continue
            if what == TEXT:
                if paragraph:
                    text.add(_SPACE.sub(" ", name), a)
                continue
            if what == START:
                root = root or name
                if name in _NOT_READ or name.startswith("draw:"):
                    skip = 1
                elif name == "office:spreadsheet":
                    body = True
                elif not body:
                    if name == "style:style":
                        style = a.get("style:name")
                    elif name == "style:table-properties" and a.get("table:display") == "false" and (
                            len(hidden) < MAX_STYLES):
                        hidden.add(style)
                elif name == "table:table":
                    if out is not None:
                        raise Refused("broken")          # a table in a table
                    if len(parts) == MAX_PARTS:
                        raise Refused("too_many")
                    label, no, hides = a.get("table:name", ""), no + 1, a.get("table:style-name") in hidden
                    out = _Rows(budget, label)
                elif out is None:
                    pass
                elif name == "table:table-row":
                    times = _count(a.get("table:number-rows-repeated")) or 1
                elif name in _CELLS:
                    if cell is not None:
                        raise Refused("broken")
                    cell, text, first = a, _Text(), True
                elif cell is None:
                    pass
                elif name in ("text:p", "text:h"):
                    if not first:
                        text.add("\n")
                    paragraph, first = paragraph + 1, False
                elif name in ("text:s", "text:tab"):
                    text.add(" ")
                elif name == "text:line-break":
                    text.add("\n")
                continue
            if out is None:
                body = body and name != "office:spreadsheet"
            elif name in ("text:p", "text:h") and paragraph:
                paragraph -= 1
            elif name in _CELLS and cell is not None:
                out.cut = out.cut or not text.whole
                out.cell(None, _ods_value(cell, text.text()), _count(cell.get("table:number-columns-repeated")) or 1)
                cell = None
            elif name == "table:table-row":
                out.end_row(None, times)
                if not out.more:
                    close()
                    return
            elif name == "table:table":
                close()
                out = None
        if root != "office:document-content" or not no:
            raise Refused("broken")

    with package.open("content.xml") as s:
        if not _kept(content):
            whole = False
            if out is not None:
                out.cut = True
                close()
    return title, parts, whole

# ------------------------------------------------------------------ .csv and .tsv

_OLE = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
_FOREIGN = (b"PK\3\4", _OLE, b"%PDF-")
SAMPLE = 65_536                     # characters _separator looks at
_CONTROL = re.compile("[\0-\x08\x0e-\x1f]")
_SEP_LINE = re.compile('"?sep=([^\n"])"?(?:\n|\\Z)', re.I)
MAX_OPEN = 100                      # quotes that never close, after which none is taken for one


def _records(text, sep):
    """The rows of a CSV text that hold anything: (cells, whether they are all there, how many empty rows stand before
    it). A cell in quotes may hold the separator, line breaks and doubled quotes. A quote that opens a cell and never
    closes it, or closes it lines later in the middle of a word, is a letter, so one stray quote doesn't take the rest
    of the file into one cell."""
    stop, filled = re.compile("[%s\n]" % re.escape(sep)), re.compile(r"[^\s%s]" % re.escape(sep))
    at, n, open_ = 0, len(text), 0
    while True:
        first = filled.search(text, at)
        if not first:
            return
        start = text.rfind("\n", at, first.start()) + 1 or at
        empty, at = text.count("\n", at, start), start
        end = text.find("\n", at)
        end = n if end < 0 else end
        if text.find('"', at, end) < 0:
            cells = text[at:end].split(sep, MAX_CELLS)
            at = end + 1
            rest = cells.pop() if len(cells) > MAX_CELLS else ""
            yield cells, not rest.replace(sep, "").strip(), empty
            continue
        cells, whole = [], True
        while True:
            value = ""
            if text.startswith('"', at) and open_ < MAX_OPEN:
                i = text.find('"', at + 1)
                while i >= 0 and text.startswith('"', i + 1):
                    i = text.find('"', i + 2)
                if i >= 0 and (text[i + 1:i + 2] in ("", "\n", sep) or text.find("\n", at, i) < 0):
                    value, at = text[at + 1:i].replace('""', '"'), i + 1
                else:
                    open_ += 1
            m = stop.search(text, at)
            end = m.start() if m else n
            value += text[at:end]
            if len(cells) < MAX_CELLS:
                cells.append(value)
            elif value.strip():
                whole = False
            at = end + 1
            if end >= n or text[end] == "\n":
                break
        yield cells, whole, empty


def _separator(text, ending):
    """The one that gives the most rows the same number of cells, over the first hundred. In a tie a tab or a semicolon
    wins against a comma, which stands in numbers and sentences too, and else the one with more columns."""
    head, found = text[:SAMPLE], {}
    if len(text) > SAMPLE:
        head = head[:head.rfind("\n") + 1] or head
    for sep in "\t;,|":
        widths = []
        for cells, _whole, _empty in _records(head, sep):
            widths.append(len(cells))
            if len(widths) == 100:
                break
        usual = max(sorted(set(widths)), key=widths.count, default=1)
        if usual > 1:
            found[sep] = (widths.count(usual) / len(widths), usual)
    if not found:
        return "\t" if ending == ".tsv" else ","
    best = max(share for share, _n in found.values())
    found = {s: n for s, (share, n) in found.items() if share >= best - .05}
    for strong in "\t;":
        if strong in found:
            return strong
    return max(found, key=found.get)


def _csv(path, ending, budget):
    with open(path, "rb") as f:
        raw = f.read(MAX_CSV + 1)
    more = len(raw) > MAX_CSV
    if more:
        raw = raw[:MAX_CSV]
        for _ in range(3):                               # the last letter may be cut in two
            raw = raw[:-1] if raw[-1] > 127 else raw
    if raw.startswith(_FOREIGN):
        raise Refused("broken")
    text = charset.decode(raw)
    if more:
        text = cuts.ended(text)
    del raw
    head = text[:SAMPLE]
    if len(_CONTROL.findall(head)) > .1 * len(head):
        raise Refused("broken")
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    out, said = _Rows(budget), _SEP_LINE.match(text)
    if said:
        out.last, text = 1, text[said.end():]
    for cells, whole, empty in _records(text, said.group(1) if said else _separator(text, ending)):
        for i, c in enumerate(cells, 1):
            out.cell(i, c)
        out.cut, out.last = out.cut or not whole, out.last + empty
        out.end_row()
        if not out.more:
            break
    out.cut = out.cut or more
    return "", [Part("row", None, "", False, out.rows, None, out.cut)] if out.rows or out.cut else [], True

# ------------------------------------------------------------------ the reader


def _locked(path):
    """Whether a file is an Office file with a password: an old container with the real one in it."""
    with open(path, "rb") as f:
        piece = f.read(1 << 16)
        if not piece.startswith(_OLE):
            return False
        want, end = "EncryptedPackage".encode("utf-16-le"), b""
        while piece:
            if want in end + piece:
                return True
            end, piece = piece[-len(want):], f.read(1 << 16)
    return False


def read(path, name=""):
    """The Record of a spreadsheet or CSV file, for child.write. A file that can't be read gives one with a flag and
    no parts; a disk that can't raises OSError."""
    budget, ending = Budget(), kinds.ending(name or os.path.basename(path))
    try:
        if ending in (".csv", ".tsv"):
            title, parts, whole = _csv(path, ending, budget)
        else:
            with Package(path) as package:
                title, parts, whole = (_ods if ending == ".ods" else _xlsx)(package, budget)
        if not whole and not any(p.rows for p in parts):
            raise Refused("broken")
    except Refused as e:
        locked = e.why == "encrypted" or e.why == "not_zip" and _locked(path)
        return Record(flags=("locked" if locked else "unreadable",))
    return Record(title, parts, () if whole else ("cut",))

# ------------------------------------------------------------------ from rows to entries, in the main process

_LETTER = re.compile(r"[^\W\d_]")
_MONEY = "EUR|USD|GBP|CHF|THB|HUF|PLN|CZK|NOK|SEK|DKK|BRL|JPY|kr|Ft|zł|Kč"
_AMOUNT = re.compile(r"\W*(?:%s)?\W*\d[\d\s.,:/'’-]*(?:%s|[ap]m)?\W*\Z" % (_MONEY, _MONEY), re.I)


def _flat(cells):
    out = [" ".join(c.split()) for c in cells]
    while out and not out[-1]:
        out.pop()
    return out


def _is_header(cells):
    filled = [c for c in cells if c]
    return (len(filled) >= 2 and 2 * len(set(filled)) >= len(filled) and len(set(filled)) > 1
            and all(_LETTER.search(c) and not (len(c) < 60 and _AMOUNT.match(c)) for c in filled))


def _size(cells):
    """(the last filled column, how many are filled)."""
    filled = [i for i, c in enumerate(cells, 1) if c and not c.isspace()]
    return (filled[-1], len(filled)) if filled else (0, 0)


def find_header(rows):
    """(the header's place in `rows`, or None; whether the rows under it are records). Rows that aren't records can have
    a header too: the widest of the first rows that could be one."""
    head = [_flat(cells) for _no, cells in rows[:HEADER_ROWS]]
    maybe = [i for i, cells in enumerate(head) if _is_header(cells)]
    sizes = [_size(cells) for _no, cells in rows] if maybe else []
    for i in maybe:
        below = [size for size in sizes[i + 1:] if size[1]]
        fit = sum(width <= sizes[i][0] and filled >= 2 for width, filled in below)
        if len(below) >= MIN_ROWS and fit >= FIT * len(below):
            return i, True
    return max(maybe, key=lambda i: (sizes[i][0], -i), default=None), False


def _names(header):
    """The header's cells, the longest shortened until all together have HEADER_TEXT characters. It may be a
    row of the data, so none ends in the middle of a key (cuts.py)."""
    left, most = HEADER_TEXT, 0
    lengths = sorted(len(h) for h in header)
    for i, n in enumerate(lengths):
        most = left // (len(lengths) - i)
        if n > most:
            break
        left -= n
        most = n
    return [h if len(h) <= most else cuts.text(h, most).rstrip() for h in header]


def _header_text(cells):
    """What windows repeat of a header: _line's text up to HEADER_TEXT characters, the cell at the limit shortened as in
    _names."""
    out, gap, left = [], 0, HEADER_TEXT
    for c in cells:
        gap = 0 if c else gap + 1
        if gap <= MAX_GAP:
            if len(c) > left:
                out.append(cuts.text(c, max(0, left)).rstrip())
                break
            out.append(c)
            left -= len(c) + 3
            if left < 0:
                break
    return " | ".join(out)


def _record_line(names, cells):
    names = names + [""] * (len(cells) - len(names))
    return " | ".join("%s: %s" % (h, c) if h else c for h, c in zip(names, cells) if c)


def _line(cells):
    out, gap = [], 0
    for c in cells:
        gap = 0 if c else gap + 1
        if gap <= MAX_GAP:
            out.append(c)
    return " | ".join(out)


def _pieces(top, line):
    """A text over a window's length in several, each with `top` in front of it. The secret scan joins them again, so a
    key that a cut goes through is found (redact._cut_runs): it knows `top` by its last line break."""
    room = WINDOW - len(top)
    if len(line) <= room:
        return [top + line]
    return [top + line[i:i + room] for i in range(0, len(line) - OVERLAP, room - OVERLAP)]


def _windows(rows, name, header, header_no):
    """(text, first, last) of rows in windows: whole rows, as many as fit, and a longer one in several."""
    held, size, first, last = [], 0, 0, 0

    def top(no):
        return name + (header if no > header_no else "")
    for no, cells in rows:
        line = _line(_flat(cells))
        if not line:
            continue
        if held and size + 1 + len(line) > WINDOW:
            yield top(first) + "\n".join(held), first, last
            held = []
        if len(top(no)) + len(line) > WINDOW:
            for t in _pieces(top(no), line):
                yield t, no, no
            continue
        if not held:
            first, size = no, len(top(no)) - 1
        held.append(line)
        size, last = size + 1 + len(line), no
    if held:
        yield top(first) + "\n".join(held), first, last


def entries(parts, own=MAX_OWN):
    """The Entry of every row or window of `parts` (child.Part, those without rows left out), in their order. `own` is
    how many rows may still have an entry of their own: an archive counts them over its files."""
    for p in parts:
        if not p.rows:
            continue
        label = " ".join(p.label.split())[:MAX_LABEL]
        name, rows = label + "\n" if label else "", list(p.rows)
        at, records = find_header(rows)
        header, header_no, done = "", MAX_NO, 0
        if at is not None:
            header_no, cells = rows[at][0], _flat(rows[at][1])
            header = _header_text(cells)
            header += "\n" if header else ""

        def entry(text, first, last, single):
            return Entry(text, p.kind, label, first, last, p.no, p.hidden, single)
        if records and own > 0:
            for t, first, last in _windows(rows[:at + 1], name, "", MAX_NO):
                yield entry(t, first, last, False)
            names, done = _names(cells), at + 1
            while done < len(rows) and own > 0:
                no, cells = rows[done]
                done += 1
                line = _record_line(names, _flat(cells))
                if line:
                    own -= 1
                    for t in _pieces(name, line):
                        yield entry(t, no, no, True)
        for t, first, last in _windows(rows[done:], name, header, header_no):
            yield entry(t, first, last, False)
