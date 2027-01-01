"""_iwork_files.py: writes Pages, Numbers and Keynote documents for tests, with made-up words.

    d = Doc()                                    # an empty document: messages that name each other by their numbers
    d.pages(path, d.text("Beds\nSow in March"))
    d.numbers(path, [Sheet("Beds", [d.table("Plants", [["Plant", "Row"], ["leek", 4]])])])
    d.keynote(path, [Slide("Beds", ["Sow in March"], notes=["Ask first"])])

text(), box(), table() and the other makers add their messages to the document and give the number of the one that stands
for the thing. numbers() and keynote() put a document together from what they are given. A document is written as Apple's
programs write one: a ZIP of stored parts, in them pieces of 65,536 bytes, packed with a Snappy that only stores, or
with `pack` one of the test's own. `form` "folder" makes a folder with the parts in Index, "zip in folder" one with an
Index.zip. `change` replaces a part, adds one, or leaves one out (None).

A cell is a string, a number, True or False, a datetime, a timedelta, or one of Money, Rich, When (a datetime and its
pattern), Error and Raw (the bytes of a cell). What a real file holds besides this (styles, places in a window, what a
calculation needs) is left out.

stdlib only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import os
import struct
import zipfile
from collections import namedtuple
from datetime import datetime, timedelta

from _zip_parts import Part, write

Sheet = namedtuple("Sheet", "name things")
Slide = namedtuple("Slide", "title body things notes hidden children", defaults=(None, (), (), (), False, ()))
Money, Rich, Raw = (namedtuple(n, "value") for n in ("Money", "Rich", "Raw"))
When = namedtuple("When", "value pattern")
Error = object()
FIRST = datetime(2001, 1, 1)
PLACEHOLDER, FIELD, LINK = 2031, 2036, 2032


def varint(n):
    out = bytearray()
    while n > 127:
        out.append(n & 127 | 128)
        n >>= 7
    out.append(n)
    return bytes(out)


def m(*fields):
    """A message: (field, value) for each field, a number, a string, bytes, or a float of eight or, in a list, four
    bytes. None leaves the field out."""
    out = []
    for field, v in fields:
        if v is None:
            continue
        wire = 0 if isinstance(v, int) else 1 if isinstance(v, float) else 5 if isinstance(v, list) else 2
        v = v.encode("utf-8") if isinstance(v, str) else v
        out.append(varint(field << 3 | wire) + (
            varint(v) if wire == 0 else struct.pack("<d", v) if wire == 1 else struct.pack("<f", *v) if wire == 5
            else varint(len(v)) + v))
    return b"".join(out)


def ref(number):
    return None if number is None else m((1, number))


def refs(field, numbers):
    return [(field, ref(n)) for n in numbers]


def stored(data):
    """Snappy's form of some bytes without anything saved."""
    out = [varint(len(data))]
    for i in range(0, len(data), 60):
        piece = data[i:i + 60]
        out.append(bytes(((len(piece) - 1) << 2,)) + piece)
    return b"".join(out)


def head(number, kind, length, *more):
    """What stands in front of a message; `more` (type, length) of others under the same number."""
    h = m((1, number), *[(2, m((1, k), (2, b"\x01\x00\x05"), (3, n))) for k, n in ((kind, length),) + more])
    return varint(len(h)) + h


def pieces(data, pack=stored, size=65_536):
    out = []
    for i in range(0, len(data), size):
        packed = pack(data[i:i + size])
        out.append(b"\0" + len(packed).to_bytes(3, "little") + packed)
    return b"".join(out)


def iwa(messages, pack=stored):
    """A part of (number, type, bytes)."""
    return pieces(b"".join(head(n, k, len(b)) + b for n, k, b in messages), pack)


def decimal(v):
    """A number as sixteen bytes: its digits times a power of ten."""
    s = format(abs(v), "f") if isinstance(v, int) else repr(abs(v))
    digits, _dot, rest = s.partition(".")
    power, digits = 6176 - len(rest), int(digits + rest)
    b = bytearray(digits.to_bytes(16, "little"))
    b[14] |= (power & 127) << 1
    b[15] = power >> 7 | (128 if v < 0 else 0)
    return bytes(b)


def seconds(v):
    return (v - FIRST).total_seconds()


class Doc(object):
    def __init__(self):
        self.held, self.where, self.last = {}, {}, 100

    def add(self, kind, data, number=None, part=None):
        if number is None:
            self.last += 1
            number = self.last
        self.held[number] = kind, data
        if part:
            self.where[number] = part
        return number

    # ---------------------------------------------------------- text

    def text(self, text, marked=(), attached=(), notes=(), deleted=(), sections=(), kind=2001):
        """`marked` (from, to, type) of its smart fields, `attached` and `notes` (place, what stands or is named there),
        `deleted` (from, to), `sections` the numbers of its sections, from place 0 on. Places in UTF-16 units."""
        def table(field, entries):
            return (field, m(*[(1, m((1, at), (2, ref(n)))) for at, n in entries])) if entries else (field, None)

        def ranges(field, found):
            entries = []
            for a, b, n in found:
                entries = [e for e in entries if e != (a, None)] + [(a, n), (b, None)]
            return table(field, entries)
        end = len(text.encode("utf-16-le")) // 2

        def points(field, found):
            return ranges(field, [(at, min(at + 1, end), n) for at, n in found])
        return self.add(kind, m(
            (1, 0), (3, text), points(9, [(at, self.add(2003, m((1, ref(n))))) for at, n in attached]),
            ranges(11, [(a, b, self.add(k, m((1, m((1, "an id")))))) for a, b, k in marked]),
            points(16, [(at, self.add(2008, m((2, ref(self.text(t)))))) for at, t in notes]),
            table(17, list(enumerate(sections))), ranges(22, [(a, b, self.add(2060, m((1, 1)))) for a, b in deleted])))

    # ---------------------------------------------------------- things on a page

    def drawable(self, x=0.0, y=0.0, title=None, caption=None, hide=(), said=None, comment=None):
        """What all things begin with. `hide` "title" or "caption"."""
        def named(t):
            return None if t is None else ref(self.add(633, m((1, self.shape_info(self.text(t))), (2, 1))))
        return m((1, m((1, m((1, [x]), (2, [y]))))), (6, ref(comment)), (8, said), (10, named(title)), (11, named(caption)),
                 (12, "title" in hide or None), (13, "caption" in hide or None))

    def shape_info(self, storage, flow=None, old=None, **at):
        return m((1, m((1, self.drawable(**at)))), (2, ref(old)), (3, ref(flow)), (4, ref(storage)), (6, 1))

    def box(self, text, **at):
        """A text box; `text` is a string or a text's number."""
        return self.add(2011, self.shape_info(self.text(text) if isinstance(text, str) else text, **at))

    def flowing(self, text):
        """Two boxes the text of which flows from one to the next."""
        shapes = [self.add(2011, b""), self.add(2011, b"")]
        flow = self.add(2410, m((1, ref(self.text(text))), *refs(2, shapes)))
        for n in shapes:
            self.held[n] = 2011, self.shape_info(self.text(""), flow)
        return shapes

    def group(self, *things, **at):
        return self.add(3008, m((1, self.drawable(**at)), *refs(2, things)))

    def picture(self, kind=3005, **at):
        return self.add(kind, m((1, self.drawable(**at))))

    # ---------------------------------------------------------- tables

    def table(self, name, rows, shown=False, wide=False, size=256, pages=False, says=None, old=False,
              segments=False, **at):
        """`rows` a list, or {row from 0: cells}. `size` rows to a tile. `wide` writes the cells' places in steps of
        four. `old` keeps the cells where programs from before 2017 did. `says` how many rows and
        columns it says it has. `segments` splits the lists. pages=True wraps it as Pages does."""
        rows = dict(enumerate(rows)) if isinstance(rows, list) else rows
        columns = max([len(r) for r in rows.values()] or [1])
        says = says or (max(rows, default=0) + 1, columns)
        words, rich, formats, tiles = [], [], [], {}
        for i, cells in sorted(rows.items()):
            places, held = [0xFFFF] * columns, b""
            for c, v in enumerate(cells):
                b = self.cell(v, words, rich, formats)
                if b:
                    held += b"\0" * (-len(held) % 4 if wide else 0)
                    places[c] = len(held) // (4 if wide else 1)
                    held += b
            places = struct.pack("<%dH" % len(places), *places)
            new = ((3, b""), (4, b""), (5, 5), (6, held), (7, places), (8, 1 if wide else None))
            tiles.setdefault(i // size, []).append(m((1, i % size), (2, len(cells)), *(((3, held), (4, places)) if old else new)))
        lists = [self.data_list(k, field, v, segments) for k, field, v in ((1, 3, words), (17, 9, rich), (2, 6, formats))]
        stands = [(1, m((1, i), (2, ref(self.add(6002, m((1, columns), *[(5, r) for r in found]),
                                                 part="Tables/Tile-%d" % (self.last + 1))))))
                  for i, found in tiles.items()]
        store = m((3, m(*stands, (2, size))), (4, ref(lists[0])), (17, ref(lists[1])), (22, ref(lists[2])))
        self.model = self.add(6001, m((1, "an id"), (4, store), (6, says[0]), (7, says[1]),
                                       (8, name), (22, 1 if shown else None)))
        info = m((1, self.drawable(**at)), (2, ref(self.model)))
        return self.add(6007, m((1, info))) if pages else self.add(6000, info)

    def data_list(self, kind, field, values, segments=False):
        entries = [(3, m((1, i), (2, 1), (field, v))) for i, v in enumerate(values, 1)]
        if not segments:
            return self.add(6005, m((1, kind), (2, len(values) + 1), *entries))
        parts = [self.add(6011, m((1, kind), (2, b""), e)) for e in entries]
        return self.add(6005, m((1, kind), (2, len(values) + 1), *refs(4, parts)))

    def cell(self, v, words, rich, formats):
        def made(kind, flags, *held):
            return bytes((5, kind)) + b"\0" * 6 + struct.pack("<L", flags) + b"".join(held)

        def key(values, v):
            if v not in values:
                values.append(v)
            return struct.pack("<L", values.index(v) + 1)
        four = struct.pack("<L", 77)                     # the number of a style or a format that isn't asked for
        if v is None or v == "":
            return b""
        if isinstance(v, Raw):
            return v.value
        if v is Error:
            return made(8, 0x200, four)
        if isinstance(v, bool):
            return made(6, 0x2 | 0x20 | 0x40000, struct.pack("<d", v), four, four)
        if isinstance(v, str):
            return made(3, 0x8 | 0x20 | 0x20000, key(words, v), four, four)
        if isinstance(v, Rich):
            return made(9, 0x10 | 0x20, key(rich, ref(self.add(6218, m((1, ref(v.value)))))), four)
        if isinstance(v, (datetime, When)):
            v, pattern = v if isinstance(v, When) else (v, None)
            form = key(formats, m((1, 261), (14, pattern))) if pattern is not None else b""
            return made(5, 0x4 | 0x20 | 0x2000 | (0x8000 if form else 0), struct.pack("<d", seconds(v)), four, four, form)
        if isinstance(v, timedelta):
            return made(7, 0x2 | 0x10000, struct.pack("<d", v.total_seconds()), four)
        if isinstance(v, Money):
            return made(10, 0x1 | 0x4000, decimal(v.value), four)
        return made(2, 0x1 | 0x20, decimal(v), four)

    # ---------------------------------------------------------- documents

    def pages(self, path, body, floating=(), sections=None, more=(), **how):
        """`floating` [(page from 0, [things])]; `more` things only the list of all things on the pages names."""
        found = [(1, m((1, no), *[(4, m((1, ref(n)))) for n in things])) for no, things in floating]
        self.add(10000, m((4, ref(body)), (3, ref(self.add(10010, m(*found)))),
                          (20, ref(self.add(10015, m(*refs(1, [body, *more]))))), (15, m((1, 1)))), 1)
        return self.write(path, **how)

    def section(self, rest, first=None, even=None, goes_on=False, blank_first=False, first_on=None, even_on=None):
        """A section with its headers and footers: each (three headers, three footers), strings, or texts made before."""
        def template(sides):
            if sides is None:
                return None
            headers, footers = ([self.text(t) if isinstance(t, str) else t for t in side] for side in sides)
            return ref(self.add(10143, m(*refs(1, headers), *refs(2, footers), *refs(3, [self.box("Only the template has it")]))))
        return self.add(10011, m(
            (17, int(goes_on)), (18, int(first is not None if first_on is None else first_on)),
            (19, int(even is not None if even_on is None else even_on)), (23, template(first)), (24, template(even)),
            (25, template(rest)), (28, int(blank_first))))

    def numbers(self, path, sheets, **how):
        found = [self.add(2, m((1, s.name), *refs(2, s.things), *refs(17, [self.text("Printed on top")]))) for s in sheets]
        self.add(1, m(*refs(1, found), (8, m((1, 1)))), 1)
        return self.write(path, **how)

    def holder(self, text, kind=2, **at):
        """A title's or a body's own box on a slide."""
        return self.add(7, m((1, self.shape_info(self.text(text), **at)), (2, kind)))

    def slide(self, s, no):
        title = None if s.title is None else self.holder(s.title)
        body = self.holder("\n".join(s.body), 3) if s.body else None
        number = self.holder("\ufffc", 1)
        note = self.add(15, m((1, ref(self.text("\n".join(s.notes)))))) if s.notes else None
        shown = [n for n in (body, title, number) if n is not None] + list(s.things)
        slide = self.add(5, m((5, ref(title)), (6, ref(body)), *refs(7, shown), (17, ref(1_000)), (20, ref(number)),
                              (27, ref(note))), part="Slide-%s" % no)
        children = [self.slide(c, "%s-%d" % (no, i)) for i, c in enumerate(s.children)]
        return self.add(4, m(*refs(1, children), (2, ref(slide)), (4, int(s.hidden))))

    def keynote(self, path, slides, old=False, **how):
        nodes = [self.slide(s, i) for i, s in enumerate(slides)]
        tree = refs(1, [self.add(4, m(*refs(1, nodes)))]) if old else refs(2, nodes)
        show = self.add(2, m((1, ref(1_001)), (3, m(*tree))))
        self.add(5, m((5, ref(self.holder("Double-tap to edit")))), 1_000)
        self.where.update(dict.fromkeys((1_000, self.last, self.last - 1), "TemplateSlide-1000"))
        self.add(1, m((2, ref(show)), (3, m((1, 1)))), 1)
        return self.write(path, **how)

    def parts(self, pack=stored):
        """{the part's name: its bytes}."""
        found = {"Document": []}
        for n, (kind, data) in sorted(self.held.items()):
            found.setdefault(self.where.get(n, "Document"), []).append((n, kind, data))
        out = {"Index/%s.iwa" % name: iwa(messages, pack) for name, messages in found.items()}
        out["Metadata/Properties.plist"] = b"<plist/>"
        return out

    def write(self, path, form="file", change=None, pack=stored):
        path = str(path)
        parts = self.parts(pack)
        parts.update(change or {})
        parts = {k: v for k, v in parts.items() if v is not None}
        parts = {k: iwa(v, pack) if isinstance(v, list) else v for k, v in parts.items()}
        if form == "file":
            write(path, [Part(name, data, 0) for name, data in parts.items()])
        elif form == "folder":
            for name, data in parts.items():
                to = os.path.join(path, name)
                os.makedirs(os.path.dirname(to), exist_ok=True)
                with open(to, "wb") as f:
                    f.write(data)
        else:
            os.makedirs(path)
            write(os.path.join(path, "Index.zip"), [Part(n, d, 0) for n, d in parts.items()])
        return path


def unpacked(file, folder):
    """The folder some programs make of the same document: every part as a file."""
    with zipfile.ZipFile(file) as z:
        z.extractall(folder)
    return folder
