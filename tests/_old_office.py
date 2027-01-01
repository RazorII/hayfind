"""_old_office.py: writes old Excel and PowerPoint files for tests, honest ones and ones that lie, with made-up words.

    xls(path, [Sheet("Orders", rows), ...], ...)     ppt(path, [Slide("Plan", ["Forty chairs"]), ...], ...)

Sheet is _sheet_files' and Slide is _decks', so one list makes the old file and the new one to hold it against. A row is a
list of cells, or (its number, the list), or its records in a Raw. A cell is None, a str, a number, a bool, an Error, or
a Styled number, whose style counts from 1 in `formats`. as_xlsx() turns the rows into what _sheet_files.xlsx() takes.

container() writes the file system both kinds stand in: {"name" or "folder/name": bytes}, short streams in sectors of
64 bytes as real ones are. The formats: [MS-CFB], [MS-XLS] and [MS-PPT], as far as the readers look at them.
alone() runs the reader in a process of its own, and broken() damages a file.

stdlib only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import json
import struct
import subprocess
import sys
from collections import namedtuple

import _sheet_files as SF
from _decks import Slide  # noqa: F401
from _sheet_files import Sheet

OLE = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
END, FREE, TABLE = 0xFFFFFFFE, 0xFFFFFFFF, 0xFFFFFFFD

Styled = namedtuple("Styled", "value style")
Error = namedtuple("Error", "text")
Formula = namedtuple("Formula", "result")
ERRORS = {"#NULL!": 0, "#DIV/0!": 7, "#VALUE!": 15, "#REF!": 23, "#NAME?": 29, "#NUM!": 36, "#N/A": 42}


class Raw(bytes):
    """Records that are written as they are."""

# ------------------------------------------------------------------ the container


def container(streams, big=False):
    """The bytes of an old container. `big`: sectors of 4,096 bytes instead of 512, for a file of many megabytes."""
    size = 4096 if big else 512
    body, chain = [], []

    def put(data, end=END):
        n = -(-len(data) // size)
        first = len(chain)
        chain.extend(list(range(first + 1, first + n)) + [end])
        body.append(data.ljust(n * size, b"\0"))
        return first

    small, small_chain, entries = [], [], []             # entries: [name, kind, child, next, first, size]
    entries.append(["Root Entry", 5, FREE, FREE, END, 0])
    last = {"": None}                                    # folder: the entry written last in it
    where = {"": 0}

    def entry(folder, name, kind, first, length):
        no = len(entries)
        entries.append([name, kind, FREE, FREE, first, length])
        if last.get(folder) is None:
            entries[where[folder]][2] = no
        else:
            entries[last[folder]][3] = no
        last[folder] = no
        return no
    for path, data in streams.items():
        folder, _slash, name = path.rpartition("/")
        if folder and folder not in where:
            where[folder] = entry("", folder, 1, 0, 0)
        if not data:
            first = END
        elif len(data) >= 4096:
            first = put(data)
        else:
            n = -(-len(data) // 64)
            first = len(small_chain)
            small_chain.extend(list(range(first + 1, first + n)) + [END])
            small.append(data.ljust(n * 64, b"\0"))
        entry(folder, name, 2, first, len(data))
    small = b"".join(small)
    if small:
        entries[0][4:] = [put(small), len(small)]
    raw = b""
    for name, kind, child, after, first, length in entries:
        n = (name + "\0").encode("utf-16-le")
        raw += n.ljust(64, b"\0") + struct.pack("<HBBLLL", len(n), kind, 1, FREE, after, child) + bytes(36) + struct.pack(
            "<LLL", first, length, 0)
    folders = put(raw.ljust(-(-len(raw) // size) * size, b"\0"))
    small_table = put(struct.pack("<%dL" % len(small_chain), *small_chain).ljust(
        -(-4 * len(small_chain) // size) * size, b"\xff")) if small_chain else END
    small_tables = -(-4 * len(small_chain) // size)
    n = 1
    while n * (size // 4) < len(chain) + n:
        n += 1
    assert n <= 109, "too big for this writer"
    at = list(range(len(chain), len(chain) + n))
    chain += [TABLE] * n
    table = struct.pack("<%dL" % len(chain), *chain).ljust(n * size, b"\xff")
    head = OLE + bytes(16) + struct.pack("<HHHHH", 62, 4 if big else 3, 0xFFFE, 12 if big else 9, 6) + bytes(6)
    head += struct.pack("<LLLLLLLLL", 1 if big else 0, n, folders, 0, 4096, small_table, small_tables, END, 0)
    head += struct.pack("<%dL" % n, *at).ljust(436, b"\xff")
    return head.ljust(size, b"\0") + b"".join(body) + table


def summary(title, page=1252, kind=30):
    """The stream with a file's title."""
    raw = title.encode("utf-16-le" if kind == 31 else {65001: "utf-8", 1200: "utf-16-le"}.get(page, "cp%d" % page))
    n = len(title) + 1 if kind == 31 else len(raw) + 1
    said = struct.pack("<LL", kind, n) + raw + b"\0\0\0"
    props = struct.pack("<LLLL", 1, 24, 2, 32) + struct.pack("<LHH", 2, page, 0) + said
    return struct.pack("<HHL16xL16xL", 0xFFFE, 0, 0, 1, 48) + struct.pack("<LL", 8 + len(props), 2) + props


def save(path, data):
    with open(str(path), "wb") as f:
        f.write(data)
    return str(path)

# ------------------------------------------------------------------ .xls


def rec(kind, data=b""):
    """A record; what goes over 8,224 bytes goes on in CONTINUE records."""
    out = struct.pack("<HH", kind, min(8224, len(data))) + data[:8224]
    for i in range(8224, len(data), 8224):
        out += struct.pack("<HH", 0x3C, len(data[i:i + 8224])) + data[i:i + 8224]
    return out


def text8(s, wide=2):
    """A string with its length in `wide` bytes, in the short form when Latin-1 has all its letters."""
    raw = s.encode("utf-16-le", "surrogatepass")
    n = struct.pack("<H" if wide == 2 else "<B", len(raw) // 2)
    try:
        return n + b"\0" + s.encode("latin-1")
    except UnicodeEncodeError:
        return n + b"\1" + raw


def _strings(texts, count):
    """The table of shared strings. A string that goes over a record's end goes on after a new flag."""
    out, piece = [], struct.pack("<LL", count, len(texts))
    for s in texts:
        raw = s.encode("utf-16-le", "surrogatepass")
        wide = any(ord(c) > 255 for c in s)
        if len(piece) + 3 > 8224:
            out.append(piece)
            piece = b""
        piece += struct.pack("<HB", len(raw) // 2, wide)
        raw = raw if wide else s.encode("latin-1")
        while raw:
            room = 8224 - len(piece)
            room -= room % 2 if wide else 0
            if len(raw) > room:
                out.append(piece + raw[:room])
                raw, piece = raw[room:], struct.pack("<B", wide)
            else:
                piece, raw = piece + raw, b""
    out.append(piece)
    return b"".join(struct.pack("<HH", 0x3C if i else 0xFC, len(p)) + p for i, p in enumerate(out))


def _cell(no, i, v, strings, page):
    at, style = struct.pack("<HH", no - 1, i), 0
    if isinstance(v, Styled):
        v, style = v
    at += struct.pack("<H", 15 + style)
    if v is None:
        return rec(0x0201, at)
    if isinstance(v, Raw):
        return bytes(v)
    if isinstance(v, Formula):
        r, after = v.result, b""
        if isinstance(r, str) and r:
            raw = r.encode("cp%d" % page) if page else b""
            result, after = b"\0" * 6 + b"\xff\xff", rec(0x0207, struct.pack("<H", len(raw)) + raw if page else text8(r))
        elif isinstance(r, (bool, Error, str)):
            kind = 1 if isinstance(r, bool) else 2 if isinstance(r, Error) else 3
            code = ERRORS[r.text] if isinstance(r, Error) else int(bool(r))
            result = struct.pack("<BBB3xH", kind, 0, code, 0xFFFF)
        else:
            result = struct.pack("<d", r)
        return rec(0x0006, at + result + struct.pack("<HLH", 0, 0, 3) + b"\x1e\1\0") + after
    if isinstance(v, bool):
        return rec(0x0205, at + struct.pack("<BB", v, 0))
    if isinstance(v, Error):
        return rec(0x0205, at + struct.pack("<BB", ERRORS[v.text], 1))
    if isinstance(v, str):
        if page:
            raw = v.encode("cp%d" % page)
            return rec(0x0204, at + struct.pack("<H", len(raw)) + raw)
        return rec(0x00FD, at + struct.pack("<L", strings.setdefault(v, len(strings))))
    if isinstance(v, int) and abs(v) < 1 << 29:
        return rec(0x027E, at + struct.pack("<l", v << 2 | 2))
    return rec(0x0203, at + struct.pack("<d", v))


def workbook(sheets, formats=(), from_1904=False, page=None, strings=None, before=b"", places=None):
    """The bytes of a workbook's stream. `page`: an Excel 95 workbook with its texts in this code page. `strings`: the
    shared strings, instead of the cells' own. `before`: records after the first one. `places`: where the list of sheets
    says they begin, by their number."""
    version, own = 0x0500 if page else 0x0600, {} if strings is None else {s: i for i, s in enumerate(strings)}
    bof = lambda kind: rec(0x0809, struct.pack("<HHHH", version, kind, 0x0DBB, 1996) + (b"" if page else bytes(8)))
    bodies = []
    for s in sheets:
        body, no = bof({"chartsheet": 0x20}.get(s.kind, 0x10)), 0
        body += rec(0x0200, struct.pack("<HHHHH" if page else "<LLHHH", 0, len(s.rows), 0, 256, 0))
        for row in s.rows:
            if isinstance(row, Raw):
                body += row
                continue
            no, cells = row if isinstance(row, tuple) and len(row) == 2 and isinstance(row[1], list) else (no + 1, row)
            body += b"".join(_cell(no, i, v, own, page) for i, v in enumerate(cells))
        bodies.append(body + rec(0x0A))
    head = bof(0x05) + before + rec(0x42, struct.pack("<H", page or 1200)) + rec(0x22, struct.pack("<H", from_1904))
    keys = []
    for i, f in enumerate(formats):
        if isinstance(f, str):
            raw = f.encode("latin-1")
            head += rec(0x041E, struct.pack("<H", 164 + i) + (struct.pack("<B", len(raw)) + raw if page else text8(f)))
        keys.append(164 + i if isinstance(f, str) else f)
    for i, key in enumerate([0] * 16 + keys):
        head += rec(0x00E0, struct.pack("<HHH", 0, key, 1 if i > 14 else 0xFFF5) + bytes(10 if page else 14))
    state = {"visible": 0, "hidden": 1, "veryHidden": 2}
    names = [rec(0x0085, struct.pack("<LBB", 0, state[s.state], 2 if s.kind == "chartsheet" else 0) + (
        struct.pack("<B", len(s.name.encode("cp%d" % page))) + s.name.encode("cp%d" % page) if page else text8(s.name, 1)))
        for s in sheets]
    after = (b"" if page else _strings(list(own), len(own))) + rec(0x0A)
    at = len(head) + sum(map(len, names)) + len(after)
    for i, body in enumerate(bodies):
        names[i] = names[i][:4] + struct.pack("<L", (places or {}).get(i + 1, at)) + names[i][8:]
        at += len(body)
    return head + b"".join(names) + after + b"".join(bodies)


def xls(path, sheets, title=None, **more):
    streams = {"Book" if more.get("page") else "Workbook": workbook(sheets, **more)}
    if title is not None:
        streams["\x05SummaryInformation"] = summary(title)
    return save(path, container(streams))


def as_xlsx(sheets):
    """The same sheets for _sheet_files.xlsx()."""
    def turned(v):
        if isinstance(v, Formula):
            r = v.result
            if isinstance(r, Error):
                return SF.cell(r.text, "e", formula="A1")
            if isinstance(r, bool):
                return SF.cell(int(r), "b", formula="A1")
            return SF.cell(r if isinstance(r, str) else repr(r), "str" if isinstance(r, str) else None, formula="A1")
        if isinstance(v, Error):
            return SF.cell(v.text, "e")
        if isinstance(v, Styled):
            return None if v.value is None else SF.cell(repr(v.value), style=v.style)
        return v
    return [Sheet(s.name, [(row[0], [turned(v) for v in row[1]]) if isinstance(row, tuple) else [turned(v) for v in row]
                           for row in s.rows], s.state, s.kind) for s in sheets]

# ------------------------------------------------------------------ .ppt


def atom(kind, data=b"", instance=0, version=0):
    return struct.pack("<HHL", instance << 4 | version, kind, len(data)) + data


def box(kind, *inside, instance=0):
    """A record that holds records."""
    return atom(kind, b"".join(inside), instance, 0xF)


def text_atom(s, narrow=None):
    """A text, in the form with a byte for a letter when Latin-1 has them all."""
    if narrow is None:
        narrow = all(ord(c) < 256 for c in s)
    return atom(0x0FA8, s.encode("latin-1")) if narrow else atom(0x0FA0, s.encode("utf-16-le", "surrogatepass"))


def said(lines, kind=4, more=b"", no=0):
    """The records of a text: its kind (0 title, 1 body, 2 notes, 4 any other), its letters, and what follows them. `no`
    is its place among the texts the document's list has of a slide."""
    return atom(0x0F9F, struct.pack("<L", kind), no) + text_atom("\r".join(lines)) + more


PLACES = {"title": 13, "ctrTitle": 15, "vertTitle": 17, "body": 14, "subTitle": 16, "dt": 7, "sldNum": 8, "ftr": 9,
          "hdr": 10, "sldImg": 11, "notes": 12}


def shape(inside, place=None, flags=0x0A00, art=None, at=None, geometry=1, data=b""):
    """A shape with the records `inside` its text box; `place` the kind of placeholder, `at` (left, top)."""
    parts = [atom(0xF00A, struct.pack("<LL", 1026, flags), geometry, 2)]
    if art is not None:
        raw = art.encode("utf-16-le") + b"\0\0"
        parts.append(atom(0xF00B, struct.pack("<HLHL", 0x0081, 5, 0xC0C0, len(raw)) + raw, 2, 3))
    if at is not None:
        parts.append(atom(0xF00F, struct.pack("<llll", at[0], at[1], at[0] + 1000, at[1] + 100)))
    if place is not None:
        data += atom(0x0BC3, struct.pack("<lBBH", 0, PLACES.get(place, place), 0, 0))
    if data:
        parts.append(box(0xF011, data))
    if inside:
        parts.append(box(0xF00D, inside))
    return box(0xF004, *parts)


def group(*inside, table=False):
    first = [atom(0xF009, struct.pack("<4l", 0, 0, 4000, 400), 0, 1), atom(0xF00A, struct.pack("<LL", 1025, 0x201), 0, 2)]
    if table:
        heights = struct.pack("<HHH3L", 3, 3, 4, 90, 90, 90)
        first.append(atom(0xF122, struct.pack("<HLHL", 0x039F, 1, 0x83A0, len(heights)) + heights, 2, 3))
        first.append(atom(0xF010, struct.pack("<4h", 400, 400, 4400, 800)))
    return box(0xF003, box(0xF004, *first), *inside)


def table(rows, order=None):
    """A group with a box for each cell that isn't None, and the lines of its border. `order` turns the boxes around."""
    cells = [shape(said(c if isinstance(c, list) else [c]) if c else b"", at=(1000 * x, 100 * y))
             for y, row in enumerate(rows) for x, c in enumerate(row) if c is not None]
    lines = [shape(b"", at=(500, 100 * y), geometry=20) for y in range(len(rows) + 1)]
    return group(*(order(cells) if order else cells), *lines, table=True)


def drawing(*shapes):
    return box(0x040C, box(0xF002, atom(0xF008, bytes(8), 1), group(*shapes)))


def _shapes(s, outline):
    """(the shapes of a slide, its texts in the document's list)."""
    shapes, listed = [], b""
    if s.title is not None:
        if outline:
            shapes.append(shape(atom(0x0F9E, struct.pack("<L", 0)), "title"))
            listed += said([s.title], 0)
        else:
            shapes.append(shape(said([s.title], 0), "title"))
    shapes += [shape(said(lines), kind) for kind, lines in s.boxes]
    if s.body:
        if outline:
            shapes.append(shape(atom(0x0F9E, struct.pack("<L", int(s.title is not None))), "body"))
            listed += said(s.body, 1, no=int(s.title is not None))
        else:
            shapes.append(shape(said(s.body)))
    if s.table:
        shapes.append(table(s.table))
    return shapes + ([s.raw] if s.raw else []), listed


def slide_record(s, no, outline=False):
    """(a slide's record, its texts for the list). The number of its notes page is 512 + no."""
    shapes, listed = _shapes(s, outline)
    head = atom(0x03EF, struct.pack("<L8sLLHH", 1, bytes(8), 0x80000000, 512 + no if s.notes else 0, 7, 0), 0, 2)
    show = atom(0x03F9, struct.pack("<lLHHBBH", 0, 0, 0, 4 if s.hidden else 0, 0, 0, 0)) if s.hidden else b""
    return box(0x03EE, head, show, drawing(*shapes)), listed


def notes_record(s, no):
    page = [shape(b"", "sldImg"), shape(said(s.notes, 2), "notes"), shape(said(["99"]), "sldNum"),
            shape(said(["Notes header"]), "hdr"), shape(said(["14 March"]), "dt")]
    return box(0x03F0, atom(0x03F1, struct.pack("<LHH", 255 + no, 7, 0), 0, 1), drawing(*page))


MASTER = box(0x03F8, atom(0x03EF, struct.pack("<L8sLLHH", 1, bytes(8), 0, 0, 0, 0), 0, 2),
             drawing(shape(said(["Click to edit the master"], 0), 1), shape(said(["Words of the master"]))))


def stream(saves, edit=None, turn=None):
    """(the "PowerPoint Document" stream, where its last save begins). saves: [(slides, order, outline)], the oldest
    first; every one writes all its slides and the document again and leaves the older ones in place. `edit` is more for
    a save's record, `turn` a call that gives the list of a save's records back changed: [(number, bytes)]."""
    data, last = b"", 0
    for slides, order, outline in saves:
        order = list(order or range(1, len(slides) + 1))
        made = [slide_record(s, i, outline) for i, s in enumerate(slides, 1)]
        items = [(2, MASTER)] + [(100 + i, m[0]) for i, m in enumerate(made, 1)]
        items += [(300 + i, notes_record(s, i)) for i, s in enumerate(slides, 1) if s.notes]
        entry = lambda number, own: atom(0x03F3, struct.pack("<LLlLL", number, 4, 0, own, 0))
        listed = [entry(100 + n, 255 + k) + (made[n - 1][1] if n <= len(made) else b"") for k, n in enumerate(order, 1)]
        document = box(0x03E8, atom(0x03E9, bytes(40), 0, 1), box(0x0FF0, entry(2, 0x80000000), instance=1),
                       box(0x0FF0, *listed, instance=0),
                       box(0x0FF0, *[entry(300 + i, 512 + i) for i, s in enumerate(slides, 1) if s.notes], instance=2),
                       atom(0x03EA))
        items.append((1, document))
        items = turn(items) if turn else items
        places = b""
        for number, raw in items:
            places += struct.pack("<LL", number | 1 << 20, len(data))
            data += raw
        at = len(data)
        data += atom(0x1772, places)
        data, last = data + atom(0x0FF5, struct.pack("<LHBBLLLLHH", 256, 0, 0, 3, last, at, 1, 400, 1, 0) + (
            edit or b"")), len(data)
    return data, last


def user(last, token=0xE391C05F):
    """The "Current User" stream."""
    return atom(0x0FF6, struct.pack("<LLLHHBBH", 20, token, last, 4, 0x03F4, 3, 0, 0) + b"Name")


def ppt_streams(slides, order=None, outline=False, before=(), title=None, **more):
    """`before`: the slides of an earlier save."""
    data, last = stream(([(before, None, outline)] if before else []) + [(slides, order, outline)], **more)
    out = {"Current User": user(last), "PowerPoint Document": data}
    if title is not None:
        out["\x05SummaryInformation"] = summary(title)
    return out


def ppt(path, slides, change=None, **more):
    """`change` replaces a stream, adds one, or leaves one out (None), as _decks' does with parts."""
    streams = dict(ppt_streams(slides, **more), **(change or {}))
    return save(path, container({k: v for k, v in streams.items() if v is not None}))

# ------------------------------------------------------------------ the reader in a process of its own

_ALONE = """
import io, json, resource, sys, time
resource.setrlimit(resource.RLIMIT_CPU, (150, 150))
sys.path.insert(0, sys.argv[1])
from hayfind.readers import child, legacy
if sys.argv[2] != "0":
    legacy.SECONDS = legacy.HTML_SECONDS = float(sys.argv[2])
size = lambda: resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * (1 if sys.platform == "darwin" else 1024)
before, got = size(), []
for line in sys.stdin:
    path, name = line.rstrip("\\n").split("\\t")
    at = time.process_time()
    out = io.BytesIO()
    child.write(out, legacy.read(path, name), name)
    took = time.process_time() - at
    r = child.read_record(out.getvalue())
    got.append([" ".join(r.flags), len(r.parts), sum(len(p.rows or p.lines or ()) for p in r.parts), took, len(out.getvalue())])
print(json.dumps([got, (size() - before) / 1e6, [m for m in sys.modules if m.startswith("hayfind")],
                  [m for m in sys.modules if "site-packages" in (getattr(sys.modules[m], "__file__", "") or "")]]), file=sys.stderr)
"""
Alone = namedtuple("Alone", "files mb ours others")
Read = namedtuple("Read", "flags parts lines seconds size")


def alone(src, files, seconds=0):
    """What the reader makes of `files`, [(path, name)], in a new process without the home folder, a package or a time
    without an end; its record is written and read again as between the two processes. `seconds` instead of its own limits."""
    p = subprocess.run([sys.executable, "-I", "-S", "-B", "-c", _ALONE, str(src), str(seconds)], env={}, timeout=600,
                       input="".join("%s\t%s\n" % f for f in files), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                       universal_newlines=True)
    assert p.returncode == 0, (p.returncode, p.stderr[-2000:])
    assert p.stdout == "", "on the output, where the record goes: %r" % p.stdout[:300]
    got, mb, ours, others = json.loads(p.stderr.splitlines()[-1])
    return Alone([Read(*g) for g in got], mb, set(ours), others)


def broken(data, dice, i):
    """The i-th broken copy of a file: cut short, a few bits turned, or zeros for some bytes."""
    data, at = bytearray(data), dice.randrange(len(data))
    if i % 3 == 0:
        del data[at:]
    elif i % 3 == 1:
        for _ in range(dice.choice((1, 1, 4))):
            data[dice.randrange(len(data))] ^= 1 << dice.randrange(8)
    else:
        n = min(dice.choice((1, 4, 64, 600)), len(data) - at)
        data[at:at + n] = bytes(n)
    return bytes(data)
