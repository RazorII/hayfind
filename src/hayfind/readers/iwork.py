"""iwork.py: reads the documents of Apple's Pages, Numbers and Keynote: .pages, .numbers and .key.

  read(path, name)   a child.Record, in the child process. `path` is the staged copy, a file or a folder, `name` the
                     file's own name. The document has to be of the program its ending names

What comes out
  Pages     one Part without a place, since a file doesn't say what stands on which page: the body with its text boxes,
            tables and footnotes behind the paragraph they belong to, then what stands on the pages by itself, page by
            page from the top, then headers and footers, each text once
  Numbers   a Part "sheet" for each table, with the sheet's number and as its label the sheet's name and the table's,
            "Orders \u2013 Garden orders". Rows, dates, times and TRUE and FALSE as sheets.py gives them: numbers without
            their format, a formula's last result. A cell with a formula's error is empty, for the file doesn't say which
            it is. Then one Part of text with the text boxes of all sheets
  Keynote   a Part "slide" for each slide that holds something, as slides.py: its number, hidden slides counted and marked,
            the title as label and first line, the text, tables, and the notes, "Notes: " in front of the first
A table on a page or slide has its name as a line above it when the document shows it.

Left out: comments, text that was deleted while changes are recorded, the text of a template that asks to be replaced (a
placeholder), what a page's or a slide's template shows, page numbers, tables of contents, charts, pictures and what is
said about them, the headers and footers a sheet is printed with, formulas and the addresses of links. A field for a
sender's or recipient's data is given as it stands: no file says whether somebody filled it in.

The format. A document is a ZIP, or a folder with the same parts in it or in its Index.zip. A part ending in .iwa is a
row of pieces, each a zero byte, its length in three bytes and its data packed with Snappy, but without the checksums
Snappy's own files have. Unpacked it holds messages of protobuf, in front of each its head: a number, a type and a
length. The messages name each other by their numbers and so make the document: a sheet names its tables, a table its
tiles of rows and its lists of texts. No file says what a type or a field means. The names in this module come from what
others have written about the format, and from documents and Apple's templates looked at for it.

A document with a password has a part ".iwpv2" and is "locked". One of iWork '09 or older, or of another program, is
"unreadable", and so is one of which nothing can be read. A damaged part, or one behind a limit, costs what stands in it:
the rest is kept and marked as cut. So is a document with a cell of a kind this module doesn't know, or with a thing of
such a type that names a text which is given nowhere.

Every part and every piece is counted before it is unpacked, and every step of the work too, so a hostile file ends by a
number and never by the clock. No message is followed twice, whichever way it is named, but for a table, which two things
may show, and a cell's text. Nothing in here calls itself, however deep groups lie in groups.

A table's rows pass tables_guard with what stands around it, for any of that may be the heading of a list of passwords:
its own name, title and caption; in Numbers the sheet's name and the lines of its boxes, in Keynote every line of the
slide. In Pages a table in the text has the NEAR things before it, and one that stands on a page by itself all boxes of
that page and the text's lines that are no sentences. A table without headings of its own has those of the tables before
it as well. A heading that can't be read counts as a password's over something like passwords.

tables_guard is loaded where it is used, not at the top: the main process asks this module for RULES, and whether a file
named .key is a document at all (is_document). RULES goes up with any change to the text this module gives, so also with
one in the functions it has from sheets.py.

stdlib only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import math
import os
import re
import stat
import struct
from collections import namedtuple
from datetime import datetime, timedelta

from hayfind.readers import kinds, sheets
from hayfind.readers.child import MAX_LABEL, MAX_NO, MAX_PARTS, MAX_TEXT, Budget, Part, Record, Table, _within
from hayfind.readers.unpack import MAX_NAMES, PIECE, STORED, Package, Refused

RULES = "1"
MAX_BYTES = 128_000_000             # of all parts, unpacked
MAX_PIECE = 1 << 20                 # of one piece, unpacked; Apple's programs write 65,536
MAX_PACKED = MAX_PIECE * 7 // 6 + 32                     # Snappy never makes one longer than this
MAX_STEPS = 25_000_000              # pieces of Snappy, fields, cells: what is looked at one by one, once while the
                                    # parts are unpacked and once more for what is in them
MAX_MESSAGES = 500_000              # that are kept
MAX_FIELDS = 2_000_000              # of one message
MAX_ENTRIES = 1_000_000             # of one table's lists
MAX_MARKS = 200_000                 # of one kind in one text: where a field, a footnote or a table stands
MAX_TILE = 65_536                   # rows in one tile of a table; Apple's programs write 256
MAX_DEPTH = 100                     # things in things: a group in a group, a table in a text box
MAX_UNREAD = 200                    # cells of one table's first rows that can't be read and are looked at as headings
NEAR = 3                            # things before a table in a Pages document's text that may be its heading
TABLE = 200                         # steps a table costs before anything in it is read

_LOCK = kinds.LOCK
_MAIN = "index/document.iwa"
_TEMPLATES = ("index/templateslide", "index/masterslide")          # what a slide's template shows: never opened
_LATE = ("index/calculationengine", "index/documentstylesheet", "index/metadata", "index/viewstate")
_ROOT = 1                           # the number of the message everything starts from
_READ = range(100)                  # the fields of a message that are kept: those this module asks for are under 40

# The types of messages. A type under 200 means something else in each program, and so the two of them that Numbers and
# Keynote share are told apart by who names them.
_DOCUMENT, _SHEET, _SHOW, _NODE, _SLIDE, _HOLDER, _NOTE = 1, 2, 2, 4, 5, 7, 15
_PAGES, _FLOATING, _SECTION, _ORDER, _PAGE_TEMPLATE = 10000, 10010, 10011, 10015, 10143
_STORAGES = (2001, 2005)
_ATTACHED, _FOOTNOTE, _SHAPE, _FLOW, _GROUP = 2003, 2008, 2011, 2410, 3008
_PLACEHOLDER = 2031
_PICTURE, _MOVIE, _CHART, _CAPTION = 3005, 3007, 5021, 633
_TABLE, _PAGES_TABLE, _MODEL, _TILE, _SEGMENT, _RICH = 6000, 6007, 6001, 6002, 6011, 6218
_LISTS = (6005, 6201)
_KEPT = frozenset((_DOCUMENT, _SHEET, _NODE, _SLIDE, _HOLDER, _NOTE, _PAGES, _FLOATING, _SECTION, _ORDER, _PAGE_TEMPLATE,
                   _ATTACHED, _FOOTNOTE, _SHAPE, _FLOW, _GROUP, _PLACEHOLDER, _PICTURE, _MOVIE, _CHART, _CAPTION, _TABLE,
                   _PAGES_TABLE, _MODEL, _TILE, _SEGMENT, _RICH) + _STORAGES + _LISTS)
_WITH_TEXT = frozenset((_SHAPE, _FLOW, _GROUP, _TABLE, _PAGES_TABLE) + _STORAGES)


class _Spent(Exception):
    """A limit of the whole file is reached: nothing more of it is read."""


class _Work(object):
    """What reading one file may still cost."""

    def __init__(self):
        self.steps, self.bytes = MAX_STEPS, MAX_BYTES

    def step(self, n=1):
        self.steps -= n
        if self.steps < 0:
            raise _Spent()

    def unpack(self, n):
        self.bytes -= n
        if self.bytes < 0:
            raise _Spent()

# ------------------------------------------------------------------ the parts


class _Folder(object):
    """The parts of a document that is a folder: what of unpack.Package is used here. A link, or a file with a second
    name, is never opened."""

    def __init__(self, path):
        self._at, self._found, self._read = path, {}, 0
        todo, seen = [""], 0
        while todo:
            inside = todo.pop()
            with os.scandir(os.path.join(path, inside)) as found:
                for e in found:
                    seen += 1
                    if seen > MAX_NAMES:
                        raise Refused("too_many")
                    name = inside + e.name
                    if e.is_dir(follow_symlinks=False):
                        if name.count("/") < 4:
                            todo.append(name + "/")
                    elif e.is_file(follow_symlinks=False):
                        self._found[name] = e.path

    def __enter__(self):
        return self

    def __exit__(self, *_a):
        pass

    def names(self):
        return sorted(self._found)

    def path(self, name):
        return self._found[name]

    def open(self, name):
        fd = os.open(self._found[name], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
        s = os.fstat(fd)
        if not stat.S_ISREG(s.st_mode) or s.st_nlink != 1:
            os.close(fd)
            raise Refused("broken")
        return os.fdopen(fd, "rb", 0)


def _parts(path):
    """The Package or _Folder with the document's parts."""
    if not os.path.isdir(path):
        return Package(path)
    folder = _Folder(path)
    inner = [n for n in folder.names() if n.lower() == "index.zip"]
    if any(n.lower() == _LOCK for n in folder.names()):
        raise Refused("encrypted")
    if not inner:
        return folder
    folder.open(inner[0]).close()                        # refuses a link, or a file with a second name
    return Package(folder.path(inner[0]))


def _pieces(stream):
    """The packed pieces of an .iwa part."""
    held, at = b"", 0

    def there(n):
        """Whether n more bytes follow. They are then in `held`, from `at` on."""
        nonlocal held, at
        if len(held) - at < n:
            more, size = [held[at:]], len(held) - at
            while size < n:
                piece = stream.read(PIECE)
                if not piece:
                    break
                more.append(piece)
                size += len(piece)
            held, at = b"".join(more), 0
        return len(held) - at >= n

    while there(1):
        if not there(4) or held[at]:
            raise Refused("broken")
        size = int.from_bytes(held[at + 1:at + 4], "little")
        if size > MAX_PACKED:
            raise Refused("too_big")
        if not there(4 + size):
            raise Refused("broken")
        at += 4 + size
        yield held[at - size:at]


def _varint(data, at):
    """(a number, the place behind it)."""
    n = shift = 0
    while True:
        if at >= len(data) or shift > 63:
            raise Refused("broken")
        c = data[at]
        at += 1
        n |= (c & 127) << shift
        if c < 128:
            return n, at
        shift += 7


def _unsnapped(data, work):
    """A piece unpacked. Its length stands in front, and it comes out no longer than that."""
    size, at = _varint(data, 0)
    if size > MAX_PIECE:
        raise Refused("too_big")
    work.unpack(size)
    out, end, steps = bytearray(), len(data), 0
    while at < end:
        steps += 1
        tag = data[at]
        kind = tag & 3
        if not kind:                                     # bytes as they are
            length, at = (tag >> 2) + 1, at + 1
            if length > 60:
                more = length - 60
                length, at = int.from_bytes(data[at:at + more], "little") + 1, at + more
            if at + length > end:
                raise Refused("broken")
            out += data[at:at + length]
            at += length
        else:                                            # bytes that came out before
            more = (0, 1, 2, 4)[kind]
            if at + more >= end:
                raise Refused("broken")
            back = int.from_bytes(data[at + 1:at + 1 + more], "little")
            if kind == 1:
                length, back = (tag >> 2 & 7) + 4, (tag & 0xE0) << 3 | back
            else:
                length = (tag >> 2) + 1
            at += 1 + more
            start = len(out) - back
            if start < 0 or not back:
                raise Refused("broken")
            if back >= length:
                out += out[start:start + length]
            else:                                        # they overlap: what is there goes on and on
                out += (bytes(out[start:]) * (length // back + 1))[:length]
        if len(out) > size:
            raise Refused("broken")
    work.step(steps + 1)
    if len(out) != size:
        raise Refused("broken")
    return out


def _fields(data, work, want=_READ):
    """{field: [its values]} of a message: a number for a varint, else the bytes. `want` the fields that are kept."""
    out, at, end, seen = {}, 0, len(data), 0
    while at < end:
        seen += 1
        if seen > MAX_FIELDS:
            raise Refused("too_many")
        key = data[at]
        at += 1
        if key > 127:
            key, at = _varint(data, at - 1)
        wire, field = key & 7, key >> 3
        if not field:
            raise Refused("broken")
        if wire == 2:
            if at < end and data[at] < 128:
                length, at = data[at], at + 1
            else:
                length, at = _varint(data, at)
            value = data[at:at + length] if field in want else None
            at += length
        elif wire == 0:
            if at < end and data[at] < 128:
                value, at = data[at], at + 1
            else:
                value, at = _varint(data, at)
        elif wire in (1, 5):
            length = 8 if wire == 1 else 4
            value = data[at:at + length]
            at += length
        else:
            raise Refused("broken")
        if field in want:
            out.setdefault(field, []).append(value)
    if at != end:
        raise Refused("broken")
    work.step(1 + seen + end // 16)
    return out


def _number(message, field, other=0):
    """The number in a field, `other` when it isn't there or is something else."""
    v = message.get(field, (other,))[0]
    return v if isinstance(v, int) else other


def _data(message, field):
    """All values of a field that are bytes."""
    return [v for v in message.get(field, ()) if not isinstance(v, int)]


def _text(message, field):
    return "".join(v.decode("utf-8", "replace") for v in _data(message, field)[:1])


def _name(message, field):
    return _within(" ".join(_text(message, field).split()), MAX_LABEL)


class _File(object):
    """The messages of a document by their numbers, as far as this module knows what is in them. `lost` is true when a
    part or a message couldn't be read, or a limit left one out."""

    def __init__(self, parts, work):
        self.work, self.lost, self._held = work, False, {}      # {number: (type, bytes)}
        self._others, self._more = {}, False                    # {number: bytes} of unknown types, and whether there are more
        names = sorted(((n.lower(), n) for n in parts.names()), key=lambda x: (x[0] != _MAIN, x[0].startswith(_LATE)))
        if any(low.rpartition("/")[2] == _LOCK for low, _n in names):
            raise Refused("encrypted")
        if not names or names[0][0] != _MAIN:
            raise Refused("another_kind")
        try:
            for low, name in names:
                if not low.startswith("index/") or not low.endswith(".iwa") or low.startswith(_TEMPLATES):
                    continue
                try:
                    with parts.open(name) as stream:
                        data = bytearray()
                        for piece in _pieces(stream):
                            data += _unsnapped(piece, work)
                    self._messages(data, not low.startswith(_LATE))
                except Refused:
                    self.lost = True
        except _Spent:
            self.lost = True
        self.work = _Work()

    def _messages(self, data, others):
        """`others`: whether something on a page may be in this part."""
        at, work = 0, self.work
        while at < len(data):
            size, at = _varint(data, at)
            if at + size > len(data):
                raise Refused("broken")
            head = _fields(data[at:at + size], work)
            at += size
            number, first = _number(head, 1), True
            for about in _data(head, 2):
                about = _fields(about, work)
                kind, size = _number(about, 1), _number(about, 3)
                if at + size > len(data):
                    raise Refused("broken")
                if first and kind in _KEPT and number not in self._held:       # those after it are changes to it
                    if len(self._held) >= MAX_MESSAGES:
                        raise _Spent()
                    self._held[number] = kind, bytes(data[at:at + size])
                elif first and others and kind not in _KEPT and size:
                    if len(self._others) + len(self._held) < MAX_MESSAGES:
                        self._others.setdefault(number, bytes(data[at:at + size]))
                    else:
                        self._more = True
                at, first = at + size, False

    def kind(self, number):
        return self._held.get(number, (0,))[0]

    def texts(self):
        """The numbers of all texts."""
        return [n for n, (kind, _data) in self._held.items() if kind in _STORAGES]

    def inside(self, number):
        """The numbers of the texts, boxes and tables that a message of an unknown type names somewhere in it."""
        found, todo = [], [(self._others.get(number, b""), 0)]
        self.lost = self.lost or self._more and number not in self._others
        while todo:
            data, deep = todo.pop()
            self.work.step(1 + len(data))
            try:
                held = _fields(data, self.work)
            except Refused:                              # a text or a picture, and no message
                continue
            if self.kind(_number(held, 1)) in _WITH_TEXT:
                found.append(_number(held, 1))
            if deep < 8:
                todo += [(v, deep + 1) for f in held for v in _data(held, f)]
        return found

    def message(self, number, *kinds_, want=_READ):
        """The fields of the message with this number, {} when there is none, or one of another type."""
        kind, data = self._held.get(number, (0, b""))
        return self.fields(data, want) if kind in kinds_ else {}

    def fields(self, data, want=_READ):
        """A message's fields, {} for one that is damaged."""
        try:
            return _fields(data, self.work, want)
        except Refused:
            self.lost = True
            return {}

    def named(self, message, *fields):
        """The numbers of the messages a message names in these fields."""
        return [n for n in (_number(self.fields(v), 1) for f in fields for v in _data(message, f)) if n]

# ------------------------------------------------------------------ text

_BREAK = re.compile("[\n\r\x04\x05\x0b\x0c\u2029]")
_NO_TEXT = re.compile("[\x0e\ufffc]")                    # where a footnote's mark or a thing stands
_LINES = {ord("\u2028"): "\n", ord("\u2029"): "\n"}
_NAMES = {_ATTACHED: 1, _FOOTNOTE: 2, _NOTE: 1, _FLOW: 1}                                        # what these stand for
# Where the fields every thing on a page has are: in the first field of the first field, and so on. Else in the first.
_COMES_WITH = {_SHAPE: (1, 1), _HOLDER: (1, 1, 1), _CAPTION: (1, 1, 1), _PAGES_TABLE: (1, 1)}


_Shown = namedtuple("_Shown", "model beside")            # a table on a page: its model's number, and those of its title
                                                         # and caption
# A table that was read: its name, whether the document shows that, its rows, [(row, column from 0)] of the cells that
# couldn't be read, and the lines of its title and caption
_Read = namedtuple("_Read", "name shown rows unread beside")


class _Document(object):
    def __init__(self, file):
        self.file, self.work, self.budget = file, file.work, Budget()
        self.seen, self.lost, self.left_out, self.full = set(), False, 0, False
        self.unknown = []                                # what things of an unknown type name: see hidden()
        self.parts = []

    def once(self, number):
        """Whether a message is named for the first time."""
        if number in self.seen:
            return False
        self.seen.add(number)
        return True

    # -------------------------------------------------------------- a text

    def ranges(self, message, field):
        """[(from, to, the message named)] of an attribute of a text. One reaches to where the next begins."""
        entries = [e for t in _data(message, field) for e in _data(self.file.fields(t), 1)]
        if len(entries) > MAX_MARKS:
            raise Refused("too_many")
        at, names = [], []
        for e in entries:
            e = self.file.fields(e)
            at.append(_number(e, 1))
            names.append(self.file.named(e, 2)[:1])
        return [(a, b, n[0]) for a, b, n in zip(at, at[1:] + [MAX_TEXT * 4], names) if n and b > a]

    def marks(self, held):
        """What of a text is left out, [(from, to)], and [(where something stands in it, the message named)]."""
        out = [r[:2] for r in self.ranges(held, 11) if self.file.kind(r[2]) == _PLACEHOLDER]
        return (sorted(out + [r[:2] for r in self.ranges(held, 22)]),
                sorted((r[0], r[2]) for f in (9, 16) for r in self.ranges(held, f)))

    def gone(self):
        """What stands in a part of a text that is left out counts as seen, with all it holds, for a list may name it
        as well."""
        todo = []
        for number in self.file.texts():
            try:
                out, there = self.marks(self.file.message(number, *_STORAGES, want=frozenset((9, 11, 16, 22))))
            except Refused:
                continue                                 # storage() says that this text is lost
            i = 0
            for place, what in there:
                self.work.step()
                while i < len(out) and out[i][1] <= place:
                    i += 1
                if i < len(out) and out[i][0] <= place:
                    todo.append(what)
        while todo:
            self.work.step()
            number = todo.pop()
            if self.once(number):
                todo += [n for n in self.open(number) if isinstance(n, int)]

    def hidden(self):
        """Whether a thing of an unknown type names a text that isn't given anywhere."""
        return any(not isinstance(x, str) or _NO_TEXT.sub("", x).strip() for x in self.walk(self.unknown))

    def storage(self, number):
        """The lines of a text, and behind each the numbers of what stands in it."""
        held = self.file.message(number, *_STORAGES, want=frozenset((3, 9, 11, 16, 22)))
        if not held:
            return
        text = b"".join(_data(held, 3))
        if len(text) > 4 * MAX_TEXT:
            self.lost, text = True, text[:4 * MAX_TEXT]
        self.work.step(len(text) // 16)
        text = text.decode("utf-8", "replace").encode("utf-16-le")
        try:
            out, there = self.marks(held)
        except Refused:                                  # nobody could say what of the text is left out
            self.lost = True
            return
        line, after, at, i = [], [], 0, 0

        def kept(end):
            """The text up to a place, without what is out, and whether the last letter is in it."""
            nonlocal at, i
            said, last = [], True
            while at < end:
                while i < len(out) and out[i][1] <= at:
                    i += 1
                if i < len(out) and out[i][0] <= at:
                    at, last = min(end, out[i][1]), False
                    continue
                to = min(end, out[i][0]) if i < len(out) else end
                said.append(text[2 * at:2 * to])
                at, last = to, True
            return b"".join(said).decode("utf-16-le", "replace"), last

        for place, what in there + [(len(text) // 2, None)]:
            self.work.step()
            said, last = kept(min(place + (what is not None), len(text) // 2))
            start = 0
            for x in _BREAK.finditer(said):
                self.work.step()
                yield "".join(line) + said[start:x.start()]
                yield from after
                line, after, start = [], [], x.end()
            line.append(said[start:])
            if what is not None and last:
                after.append(what)
        yield "".join(line)
        yield from after

    # -------------------------------------------------------------- the things on a page

    def drawable(self, number):
        """What every thing on a page has: its place, its title and its caption."""
        kind = self.file.kind(number)
        held = self.file.message(number, kind)
        for field in _COMES_WITH.get(kind, (1,)):
            held = self.file.fields(b"".join(_data(held, field)[:1]))
        return held

    def beside(self, number):
        """The numbers of a thing's title and caption, unless they are hidden."""
        held = self.drawable(number)
        return ([] if _number(held, 12) else self.file.named(held, 10)) + (
            [] if _number(held, 13) else self.file.named(held, 11))

    def placed(self, numbers):
        """Things in the order they stand in on their page, from the top."""
        def place(number):
            held = self.drawable(number)
            for _ in range(2):                           # the geometry, and in it the point
                held = self.file.fields(b"".join(_data(held, 1)[:1]))
            x, y = (struct.unpack("<f", v)[0] if len(v) == 4 else 0.0 for v in (
                b"".join(_data(held, f)[:1]) for f in (1, 2)))
            return y if math.isfinite(y) else 0.0, x if math.isfinite(x) else 0.0
        return sorted(numbers, key=place)

    def open(self, number):
        """What a message shows: lines, a _Shown for a table, and the numbers of others."""
        kind = self.file.kind(number)
        if not kind:
            self.unknown += self.file.inside(number)
            return
        if kind in _STORAGES:
            yield from self.storage(number)
            return
        if kind in _NAMES:
            yield from self.file.named(self.file.message(number, kind), _NAMES[kind])
            return
        if kind in (_SHAPE, _HOLDER, _CAPTION):
            held = self.file.message(number, kind)
            for _ in _COMES_WITH[kind][2:]:              # a shape inside something that has more to say
                held = self.file.fields(b"".join(_data(held, 1)[:1]))
            yield from (self.file.named(held, 3) or self.file.named(held, 4) or self.file.named(held, 2))
        elif kind == _GROUP:
            yield from self.placed(self.file.named(self.file.message(number, kind), 2))
        elif kind in (_TABLE, _PAGES_TABLE):
            held = self.file.message(number, kind)
            if kind == _PAGES_TABLE:
                held = self.file.fields(b"".join(_data(held, 1)[:1]))
            for model in self.file.named(held, 2)[:1]:
                yield _Shown(model, self.beside(number))
            return
        elif kind not in (_PICTURE, _MOVIE, _CHART):
            return
        if kind != _CAPTION:
            yield from self.beside(number)

    def walk(self, numbers):
        """The lines and tables of these messages and of all they name, each message once."""
        stack = [iter(numbers)]
        while stack and not self.full:
            try:
                self.work.step()
                x = next(stack[-1], None)
            except _Spent:                               # what there is so far is kept
                self.lost = self.full = True
                return
            if x is None:
                stack.pop()
            elif not isinstance(x, int):
                yield x
            elif self.once(x):
                if len(stack) < MAX_DEPTH:
                    stack.append(self.open(x))
                else:
                    self.lost = True

    def kept(self, line):
        """A line as the record will have it, "" when there is nothing in it or no room."""
        line, whole = self.budget.line(" ".join(_NO_TEXT.sub("", line).split()))
        if not whole:
            self.lost, self.full = True, self.full or self.budget.spent
        return line

    def lines(self, numbers):
        """The lines of these messages without their tables."""
        for x in self.walk(numbers):
            if isinstance(x, str):
                line = self.kept(x)
                if line:
                    yield line

    def things(self, numbers):
        """The lines and tables, a _Read each, of these messages."""
        out = []
        for x in self.walk(numbers):
            if isinstance(x, str):
                line = self.kept(x)
                if line:
                    out.append(line)
            else:
                out.append(self.table(x.model, list(self.lines(x.beside))))
        return out

    # -------------------------------------------------------------- a table

    def table(self, model, beside=(), label=""):
        """The _Read of a table's model. `beside` are the lines of its title and caption, `label` what else the text has
        to leave room for."""
        rows, held = _Rows(self, label), {}
        try:
            self.work.step(TABLE)
            held = self.file.message(model, _MODEL)
            rows.read(held)
        except _Spent:
            rows.out.cut, rows.out.more = True, False
        if rows.out.cut:
            self.lost = True
        self.full = self.full or not rows.out.more
        return _Read(_name(held, 8), _number(held, 22), rows.out.rows, rows.unread, beside)

    def checked(self, table, over, before):
        """The child.Table of a _Read as the check for passwords leaves it, or None. child.write asks once more, with the
        file's name. `over` is what the lines around it say, `before` what the tables before it do, and gets what this
        one does."""
        from hayfind.readers import tables_guard as guard
        got = guard.under(Table(table.name, table.rows), over | guard.headings(table.beside), before, table.unread)
        before |= guard.columns(table.rows, table.unread)
        self.left_out += got is None
        return got

    def content(self, things, label="", over=(), before=None, near=False):
        """The lines and child.Tables of things(). `label` is what the tables are called, or else each by its own name.
        Every line may be the heading of any table here; with `near` only those a few things before it, and not across
        a long one."""
        out, over, before = [], set(over), set() if before is None else before
        if not near:
            over |= headings(things)
        for i, x in enumerate(things):
            if isinstance(x, str):
                out.append(x)
                continue
            if near:
                over, before = self.near(things[max(0, i - NEAR):i])
            got = self.checked(x, over, before)
            shown = self.kept(got.label) if got and x.shown else ""
            out += x.beside + ([shown] if shown else [])
            if got and got.rows:
                out.append(Table(label or got.label, got.rows))
        return out

    @staticmethod
    def near(things):
        """What the lines and the tables before a table say of it, the last of `things` standing next to it."""
        from hayfind.readers import tables_guard as guard
        from_, before = 0, set()
        for i, x in enumerate(things):
            if isinstance(x, str) and len(x) > guard.MAX_CELL:
                from_ = i + 1
        for x in things[from_:]:
            if not isinstance(x, str):
                before |= guard.columns(x.rows, x.unread)
        return headings(things[from_:]), before


def headings(things, sentences=True):
    """What the lines among some things say of a table beside them, as tables_guard.headings() has it. A line with a
    whole sentence counts only with `sentences`."""
    from hayfind.readers import tables_guard as guard
    lines = [y for x in things for y in ([x] if isinstance(x, str) else x.beside)]
    return guard.headings(x for x in lines if sentences or not guard._a_text(x))

# ------------------------------------------------------------------ the rows of a table

_EPOCH = datetime(2001, 1, 1)
_QUOTED = re.compile("'[^']*'?")
_EMPTY, _DATE_FORMAT = 0xFFFF, 0x8000
_NOTHING, _NUMBER, _WORDS, _DATE, _CHECKBOX, _SPAN, _ERROR, _RICH_TEXT, _MONEY = 0, 2, 3, 5, 6, 7, 8, 9, 10


def _decimal(b):
    """A decimal128: 113 bits of digits, 14 of a power of ten, one for a minus."""
    digits = int.from_bytes(b[:14], "little") | (b[14] & 1) << 112
    return float("%s%de%d" % ("-" if b[15] & 128 else "", digits, ((b[15] & 127) << 7 | b[14] >> 1) - 6176))


def _shows(pattern):
    """What a date's format shows: "d", "t", "dt", or "" when that isn't said."""
    s = _QUOTED.sub("", pattern[:1_000])
    return ("d" if re.search("[GyYuUrQqMLwWdDFgEec]", s) else "") + ("t" if re.search("[hHKkmsSA]", s) else "")


def _date(seconds, shows):
    """A date and a time from the seconds since 2001, as sheets.py writes them."""
    try:
        day = _EPOCH + timedelta(seconds=round(seconds))
    except OverflowError:
        return ""
    clock = (day.hour * 60 + day.minute) * 60 + day.second
    shows = shows or ("dt" if clock else "d")
    return " ".join((["%04d-%02d-%02d" % (day.year, day.month, day.day)] if "d" in shows else [])
                    + ([sheets._clock(clock)] if "t" in shows else []))


class _Rows(object):
    """Reads a table's model into `out`, a sheets._Rows."""

    def __init__(self, document, label):
        self.document, self.file, self.work = document, document.file, document.work
        self.out = sheets._Rows(document.budget, label)
        self.room, self.unread = MAX_ENTRIES, []         # [(row, column from 0)] of cells that can't be read
        self.formats = {}                                # what a date's format shows, by its number

    def read(self, model):
        store = self.file.fields(b"".join(_data(model, 4)[:1]))
        self.columns = _number(model, 7) or MAX_NO
        rows = _number(model, 6) or MAX_NO
        self.words, self.rich = self.entries(store, 4, 3), self.entries(store, 17, 9)
        self.dates = {**self.entries(store, 11, 6), **self.entries(store, 22, 6)}
        held = self.file.fields(b"".join(_data(store, 3)[:1]))
        size, tiles, seen = _number(held, 2) or 256, [], set()
        for t in _data(held, 1):
            t = self.file.fields(t)
            tiles += [(_number(t, 1), n) for n in self.file.named(t, 2)[:1]]
        for no, number in sorted(tiles):
            if number in seen:
                continue
            seen.add(number)
            self.out.cut = self.out.cut or self.file.kind(number) != _TILE
            tile = self.file.message(number, _TILE, want=frozenset((5,)))
            found = _data(tile, 5)
            self.out.cut = self.out.cut or len(found) > MAX_TILE
            found = [self.file.fields(r) for r in found[:MAX_TILE]]
            for r in sorted(found, key=lambda r: _number(r, 1)):
                index = _number(r, 1)
                row = no * size + index + 1
                if index < size and row <= rows:         # what lies outside the table isn't shown either
                    try:
                        self.row(r, row)
                    except Refused:
                        self.out.cut = True
                    self.out.end_row(row)
                if not self.out.more:
                    return

    def entries(self, store, field, value):
        """{key: bytes} of one of the table's lists."""
        out, lists = {}, self.file.named(store, field)[:1]
        want = frozenset((3, 4))
        for number in lists:
            held = self.file.message(number, *_LISTS, want=want)
            for part in [held] + [self.file.message(n, _SEGMENT, want=want) for n in self.file.named(held, 4)]:
                for e in _data(part, 3):
                    self.room -= 1
                    if self.room < 0:
                        self.out.cut = True
                        return out
                    e = self.file.fields(e)
                    for v in _data(e, value)[:1]:
                        out[_number(e, 1)] = v
        return out

    def row(self, r, no):
        cells, places = (b"".join(_data(r, f)[:1]) for f in (6, 7))
        if not places:
            self.out.cut = self.out.cut or bool(_number(r, 2))         # written by a program from before 2017
            return
        places = places.rstrip(b"\xff")                  # columns without a cell have the place 65535
        places += b"\xff" * (len(places) % 2)
        self.work.step(1 + len(places) // 2)
        wide = 4 if _number(r, 8) else 1
        for column, at in enumerate(struct.unpack("<%dH" % (len(places) // 2), places), 1):
            if at != _EMPTY and column <= self.columns:
                self.work.step(4)
                try:
                    text = self.cell(cells, at * wide)
                except Refused:
                    text, self.out.cut = None, True
                if text is None and len(self.unread) < MAX_UNREAD:
                    self.unread.append((no, column - 1))
                self.out.cell(column, text or "")

    def cell(self, b, at):
        """A cell's text, or None when it has something that can't be read. Behind twelve bytes stand its values and the
        numbers of its formats, those its flags name."""
        if at + 12 > len(b) or b[at] != 5:
            raise Refused("broken")
        kind, flags = b[at + 1], int.from_bytes(b[at + 8:at + 12], "little")
        at += 12
        values = {}
        for flag, size in ((1, 16), (2, 8), (4, 8), (8, 4), (16, 4)):
            if flags & flag:
                values[flag] = b[at:at + size]
                at += size
        if at > len(b):
            raise Refused("broken")
        if not self.out.room:                            # the row is full: what the cell holds doesn't matter
            return "." if kind in (_NUMBER, _WORDS, _DATE, _CHECKBOX, _SPAN, _RICH_TEXT, _MONEY) else ""
        if kind in (_NUMBER, _MONEY):
            return self.double(values, 1 if 1 in values else 2, lambda f: sheets.number(repr(f)))
        if kind == _WORDS:
            return self.said(self.words, values.get(8), lambda v: v[:4 * MAX_TEXT].decode("utf-8", "replace"))
        if kind == _RICH_TEXT:
            return self.said(self.rich, values.get(16), self.paragraphs)
        if kind == _DATE:
            shows = ""
            if flags & _DATE_FORMAT:
                at += 4 * bin(flags & 0x7FE0).count("1")
                shows = self.shows(int.from_bytes(b[at:at + 4], "little"))
            return self.double(values, 4, lambda f: _date(f, shows))
        if kind == _CHECKBOX:
            return self.double(values, 2, lambda f: "TRUE" if f else "FALSE")
        if kind == _SPAN:
            return self.double(values, 2, lambda f: ("-" if f <= -.5 else "") + sheets._clock(round(abs(f)), "%d")
                               if abs(f) < 1e15 else "")
        self.out.cut = self.out.cut or kind not in (_NOTHING, _ERROR)
        return "" if kind == _NOTHING else None

    @staticmethod
    def double(values, flag, text):
        f = math.nan
        if flag in values:
            f = _decimal(values[flag]) if flag == 1 else struct.unpack("<d", values[flag])[0]
        return text(f) if math.isfinite(f) else ""

    def said(self, known, key, text):
        """The text a cell's key stands for. One of nothing but blanks is looked at once."""
        key = int.from_bytes(key or b"", "little")
        v = known.get(key, b"")
        if key and key not in known:
            self.out.cut = True
            return None
        self.work.step(len(v) // 16)
        said = _NO_TEXT.sub("", text(v)).translate(_LINES) if v else ""
        if v and not said.strip():
            known[key] = b""
        return said

    def paragraphs(self, v):
        """The lines of a cell with more than one style. Several cells may share it, so it is never counted as seen."""
        out = []
        for number in self.file.named({1: [v]}, 1)[:1]:
            for text in self.file.named(self.file.message(number, _RICH), 1)[:1]:
                out = [x for x in self.document.storage(text) if isinstance(x, str)]
        return "\n".join(out)

    def shows(self, key):
        if key not in self.formats:
            held = self.dates.get(key)
            self.formats[key] = _shows(_text(self.file.fields(held), 14)) if held else ""
        return self.formats[key]

# ------------------------------------------------------------------ the three programs


def _pages(document, root):
    """The Part of a Pages document."""
    lines = []
    try:
        for more in _page_texts(document, root):
            lines += more
    except _Spent:
        document.lost = True
    if lines:
        document.parts.append(Part("text", None, "", False, None, lines, document.lost))


def _page_texts(document, root):
    """The lines and Tables of a Pages document, some at a time."""
    file, body, said = document.file, document.file.named(root, 4)[:1], set()
    things, floating = document.things(body), []
    over, before = headings(things, sentences=False), set()
    yield document.content(things, near=True)
    for number in file.named(root, 3):
        for page in _data(file.message(number, _FLOATING), 1):
            page = file.fields(page)
            floating.append((_number(page, 1), [n for f in (2, 3, 4) for e in _data(page, f)
                                                for n in file.named(file.fields(e), 1)]))
    for _no, numbers in sorted(floating, key=lambda x: x[0]):
        things = document.things(document.placed(numbers))
        yield document.content(things, "", over)
        before |= headings(things)
    over |= before                                       # where the rest stands isn't known
    for number in file.named(root, 20):                  # everything on the pages, the lowest first
        rest = [n for n in file.named(file.message(number, _ORDER), 1) if n not in document.seen]
        if rest:
            document.gone()
            yield document.content(document.things(rest), "", over)
    for number in _margins(file, body):
        for line in document.content(document.things([number]), "", over):
            if isinstance(line, Table) or line not in said:
                yield [line]
            if isinstance(line, str):
                said.add(line)


def _margins(file, body):
    """The numbers of the headers and footers that are shown: those of the first page and of even ones only where they
    are others than on the rest, and none of a section that goes on with those before it."""
    for number in body:
        for table in _data(file.message(number, *_STORAGES, want=frozenset((17,))), 17):
            for i, e in enumerate(_data(file.fields(table), 1)):
                for section in file.named(file.fields(e), 2):
                    held = file.message(section, _SECTION)
                    if i and _number(held, 17):
                        continue
                    which = ([23] if _number(held, 18) and not _number(held, 28) else []) + (
                        [24] if _number(held, 19) else []) + [25]
                    for template in file.named(held, *which):
                        yield from file.named(file.message(template, _PAGE_TEMPLATE), 1, 2)


def _numbers(document, root):
    """The Parts of a Numbers document."""
    texts = []
    try:
        _sheets(document, root, texts)
    except _Spent:
        document.lost = True
    if texts:
        document.parts.append(Part("text", None, "", False, None, texts, False))


def _sheets(document, root, texts):
    """The Parts of the tables, and in `texts` the lines of what else is on the sheets."""
    file, no = document.file, 0
    for sheet in file.named(root, 1):
        if not document.once(sheet):
            continue
        no += 1
        if document.full or len(document.parts) > MAX_PARTS:
            document.lost = True
            break
        held = file.message(sheet, _SHEET)
        sheet_name = _name(held, 1)
        lines, tables = [], []
        for x in document.walk(document.placed(file.named(held, 2))):
            if isinstance(x, str):
                line = document.kept(x)
                lines += [line] if line else []
            else:
                lines += document.lines(x.beside)
                tables.append(x.model)
        texts += lines
        over, before = headings([sheet_name] + lines), set()
        for model in tables:
            _add_table(document, no, sheet_name, model, over, before)
            if document.full or len(document.parts) > MAX_PARTS:
                break
        if not tables:
            document.parts.append(Part("sheet", no, sheet_name, False, [], None, False))


def _add_table(document, no, sheet_name, model, over, before):
    lost, document.lost = document.lost, False
    got = document.checked(document.table(model, label=sheet_name), over, before)
    if got is not None:
        name = got.label
        document.budget.text -= len(name) + 3
        label = " \u2013 ".join(x for x in (sheet_name, name) if x) if name != sheet_name else name
        document.parts.append(Part("sheet", no, label, False, got.rows, None, document.lost))
    document.lost = document.lost or lost


def _slides(document, root):
    """The Parts of a Keynote document."""
    file, no = document.file, 0
    for show in file.named(root, 2)[:1]:
        tree = file.fields(b"".join(_data(file.message(show, _SHOW), 3)[:1]))
        first = file.named(tree, 2)
        if not first:                                    # an older file: one node over all others
            for top in file.named(tree, 1)[:1]:
                document.once(top)
                first = file.named(file.message(top, _NODE), 1)
        todo = first[::-1]
        while todo:
            number = todo.pop()
            if not document.once(number):
                continue
            node = file.message(number, _NODE)
            todo += file.named(node, 1)[::-1]
            no += 1
            if document.full or len(document.parts) > MAX_PARTS:
                document.lost = True
                return
            for slide in file.named(node, 2)[:1]:
                if document.once(slide):
                    _add_slide(document, no, file.message(slide, _SLIDE), bool(_number(node, 4)))


def _add_slide(document, no, held, hidden):
    file, lost = document.file, document.lost
    document.lost = False
    document.seen.update(file.named(held, 20))           # the slide's number
    lines = list(document.lines(file.named(held, 5)))
    title = " ".join(lines)
    things = document.things(file.named(held, 6, 30) + document.placed(file.named(held, 7)))
    notes = document.things(file.named(held, 27))
    lines += document.content(things, title)             # child.write asks again, with every line of the slide
    notes = document.content(notes, title)
    if notes:
        if isinstance(notes[0], Table):
            notes.insert(0, "Notes:")
        else:
            notes[0] = "Notes: " + notes[0]
    if lines or notes or document.lost:
        document.budget.text -= min(len(title), MAX_LABEL)
        document.parts.append(Part("slide", no, title, hidden, None, lines + notes, document.lost))
    document.lost = document.lost or lost


_READERS = {".pages": _pages, ".numbers": _numbers, ".key": _slides}


def _program(file):
    """(the ending the document's own program gives it, its first message)."""
    root = file.message(_ROOT, _PAGES, _DOCUMENT)
    if file.kind(_ROOT) == _PAGES and _data(root, 15):
        return ".pages", root
    if file.kind(_ROOT) == _DOCUMENT and _data(root, 8):
        return ".numbers", root
    if file.kind(_ROOT) == _DOCUMENT and _data(root, 2) and _data(root, 3):
        return ".key", root
    raise Refused("another_kind")


def is_document(fd):
    """Whether the open file has the parts of a document of Pages, Numbers or Keynote. The main process asks this of
    every file named .key, which may be a private key as well. It reads the list of parts and four bytes more, and
    unpacks nothing. A file whose list can't be true is none, and one of iWork '09, which has other parts, isn't either."""
    try:
        with Package(fd) as parts:
            names = {e.name.lower(): e for e in parts.entries()}
            main = names.pop(_MAIN, None)
            if main is None or not any(n.startswith(("index/", "metadata/")) for n in names):
                return False
            if main.method != STORED or any(n.rpartition("/")[2] == _LOCK for n in names):
                return True
            with parts.open(main) as f:
                head = f.read(4)                         # a zero byte and the length of the first piece
            return len(head) == 4 and not head[0] and 0 < int.from_bytes(head[1:], "little") <= main.size - 4
    except Refused:
        return False


def read(path, name=""):
    """The Record of the document at `path`, as the head of this file says."""
    try:
        with _parts(path) as parts:
            file = _File(parts, _Work())
        ending, root = _program(file)
        if ending != kinds.ending(name or os.path.basename(path)):
            raise Refused("another_kind")
        document = _Document(file)
        try:
            _READERS[ending](document, root)
            document.lost = document.lost or document.hidden()
        except _Spent:
            document.lost = True
        lost = document.lost or file.lost
        if lost and not document.left_out and not any(p.rows or p.lines for p in document.parts):
            raise Refused("broken")
    except (Refused, _Spent) as e:
        return Record(flags=("locked" if getattr(e, "why", "") == "encrypted" else "unreadable",))
    return Record("", document.parts, ("cut",) if lost else (), document.left_out)
