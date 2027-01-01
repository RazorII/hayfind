"""child.py: what a file's reader hands back from its own process: the record, its writer and its checker.

A reader takes a staged copy apart in a child process, since any file can be made to break the code that reads it. The
child prints one record, and that is all the main process takes from it. The main process trusts nothing in it.

What a reader gives (in the child)
  Record(title, parts, flags)   `parts` a list of Part. write() turns it into the line
  Part(kind, no, label, hidden, rows, lines, cut)   one place in the file, with `rows` or with `lines`, never both.
                                A slide's `lines` may hold a Table among its strings: write() has it checked for
                                passwords, with every line of the slide and the tables before it as what may be its
                                heading, and writes its rows as lines, " | " between the cells
  Table(label, rows)            rows as below; what tables_guard.clean takes and gives back
A reader gives cells and never writes a table out itself, so no table's text gets past that check. Turning a sheet's
rows into entries comes later, in the main process, from the checked record.

The record (version 1): one line of JSON in UTF-8 with exactly these keys, ended by one line break
  {"v": 1, "title": "...", "parts": [...], "flags": [...], "left_out": 0}
  title     the document's own title, "" for none
  parts     each {"kind", "no", "label", "hidden", "cut"} and either "rows" or "lines", in the file's order:
    kind, no, label   the place. Text of two places never shares a part.
              "sheet"  no: the sheet's number in the workbook, from 1, hidden ones counted; label: its name
              "row"    a file that is one table (CSV); no: null
              "slide"  no: the slide's number in the presentation's order, from 1, hidden ones counted; label: its title
              "page"   no: the page, from 1
              "time"   no: seconds from the start; label: who speaks
              "text"   a text without places; no: null
    hidden    true for a hidden sheet or slide
    cut       true when a limit left some of this part out
    rows      [[number, [cell, ...]], ...] ("sheet" and "row" only): number is the row's own number, as the
              spreadsheet program shows it and from 1 in a CSV file, always rising, with gaps where rows are empty.
              A cell is a string, "" for an empty one, and its place in the list is its column; empty cells at a
              row's end aren't there
    lines     ["...", ...]: one per paragraph or table row, in reading order (every other kind)
  flags     what the file as a whole is, each at most once:
              "cut"         a limit left something out, in a part or by leaving out parts
              "locked"      it wants a password
              "unreadable"  it was opened and can't be read: damaged, hostile, or not what its ending says
            With "locked" or "unreadable" there are no parts and no title: such a file is known by its name only.
            Neither ever stands for "couldn't look": a child that didn't start, or was stopped, has no record.
  left_out  how many tables were left out whole for the passwords in them, by tables_guard or by the reader itself

What counts as cut: whatever a limit leaves out that holds something, so a row, a line, a cell, the rest of one, or a
part with a name or a text. Empty cells, rows and lines are no loss, and neither is a part with neither name nor text. A
title or label is a name, and one shortened to MAX_LABEL isn't a cut; one shortened because the text ran out is. Either
way it ends with a whole word, so one long word leaves no name.

Limits, the same for the writer, which cuts, and the checker, which refuses: MAX_TEXT characters in all strings
together, MAX_VALUES cells, rows and lines together, MAX_PARTS parts, MAX_CELLS cells in a row, MAX_LABEL characters in
a title or label, MAX_RECORD bytes in the line. Strings hold no control characters but tab and line break, and no halves
of surrogate pairs. A reader counts with a Budget while it reads, so that it stops at the same limits and never holds
more.

read_record(line) checks all of this in the main process and gives a Record of plain tuples, or raises Broken: another
version, a missing or unknown key, a key twice, a wrong type (true is no number), a number out of range, rows that don't
rise, nesting, more than one line, text that isn't UTF-8. The size and the number of values are looked at before
anything is parsed, so a hostile line costs no more memory than the largest honest one. A Broken record means that the
file couldn't be read. Its message never quotes the record.

The process. runner.py starts start.py with a reader's module as its argument, and hands it one line of JSON: {"path",
"name", "write"}. For a document the child calls the module's read(path) or read(path, name) and prints the record, or
its text(path) or text(path, name) and prints the Text. unpack.Refused stands for "locked" or "unreadable"; anything
else that goes wrong ends it with an exit code: NO_READER when the module can't be loaded, NO_FILE when the copy can't be
read from the disk, else 1, which means "unreadable" too. An OSError is the disk's only when it has the disk's number
(_the_disk): gzip and bz2 raise one without a number for damaged data.

An archive's module has members(path, name) instead, and `write` names the one file the child may write. It gives an
object with
  listed         [Member(name, size, date, why), ...], its number being its place. `date` in seconds since 1970 or
                 None; `why` "" when it can be asked for, else in one word why it is only listed. archive.py has the rest
  more, flags    how many aren't in the list; "locked" or "unreadable" for the archive
  marks          names that may say something of their folder (tells()) and aren't in the list: of files `more` counts,
                 of folders with nothing in them (those too that tell nothing, as long as there's room), and those that
                 lead up (".."), as they are; None when there may be others that can't be told
  put(no, out)   writes one member to `out`, a binary file, or raises unpack.Refused. Whatever else it raises is said of
                 this member too ("broken") and the next one can be asked for, but not the disk's error or a module
                 that isn't there
The child prints {"v", "members", "more", "flags", "marks"}, and then, for every number it reads from its input, writes
that member and prints {"v", "no", "why"}, with "" or what is wrong with it. read_members() and read_answer() check these
two lines as read_record() checks a record: at most MAX_MEMBERS names of MAX_NAME characters, MAX_TEXT in all.

A web page and a mail are one running text, and that text is kept letter for letter as it stands: its blank lines, its
spaces and its control characters too. Their modules (page.py, mail.py, and fetched.py for a page from the web) have
text() and give a Text:
  text      the whole text, for a mail with its lead lines
  title     a page's title
  heads     a mail's From, To and Subject, or ()
  links, shown   a page's href values, and the words its links show, line by line: for the files it mentions
  late      a page took too long to convert, and there is no text of it; or a mail's HTML body did, and is left out
The child prints {"v", "text", "title", "heads", "links", "shown", "late"}. MAX_LONG holds for the text, MAX_TEXT for the
title and the heads together, for the links and for `shown`, each for itself, MAX_VALUES for links and `shown` together,
MAX_RECORD for the line. page.py and mail.py give no more than MAX_TEXT of a text, since no more of a file is indexed; a
fetched page is kept whole. write_text() cuts, read_text() refuses. Only halves of surrogate pairs aren't kept: no index
holds one.

Nothing here loads common, the guard or the profile. stdlib only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import errno
import importlib
import json
import os
import re
import sys
from collections import namedtuple

from hayfind import cuts

VERSION = 1
MAX_RECORD = 20_000_000             # bytes of the line: the other limits can't make a longer one
MAX_TEXT = 2_000_000                # characters of every string together: files.MAX_CHARS
MAX_LONG = 6_000_000                # characters of a Text's text: more than a fetched page has bytes
MAX_VALUES = 1_000_000              # cells, rows and lines together
MAX_PARTS = 10_000
MAX_CELLS = 16_384                  # a row's columns: as many as a spreadsheet has
MAX_LABEL = 200
MAX_NO = 2_000_000_000              # a row's, slide's or page's number, or seconds
MAX_MEMBERS = 20_000                # of an archive: unpack.MAX_NAMES
MAX_NAME = 4_096                    # a member's name
MAX_SIZE = 1 << 60                  # 19 digits; a member that says it is longer is listed with this size
MAX_DATE = 253_402_300_799          # the year 9999
BATCH = 5_000                       # rows or lines write() turns into bytes at a time

NO_READER, NO_FILE = 3, 4           # exit codes: the reader can't be loaded; the disk doesn't give the file

KINDS = frozenset(("sheet", "row", "slide", "page", "time", "text"))
ROW_KINDS = frozenset(("sheet", "row"))
WITHOUT_NO = frozenset(("row", "text"))
FLAGS = ("cut", "locked", "unreadable")
NAME_ONLY = frozenset(("locked", "unreadable"))

_RECORD_KEYS = frozenset(("v", "title", "parts", "flags", "left_out"))
_PART_KEYS = frozenset(("kind", "no", "label", "hidden", "cut"))
_FEW = 20 * MAX_PARTS               # quotes, commas and brackets a part needs besides its cells, rows and lines
_TEXT_KEYS = frozenset(("v", "text", "title", "heads", "links", "shown", "late"))
MAX_MARKS = 2_000
PROFILE = frozenset(("local state", "profiles.ini", "login data", "key4.db", "logins.json"))
_BAD = re.compile("[\x00-\x08\x0b-\x1f\x7f-\x9f\ud800-\udfff]")
_HALF = re.compile("[\ud800-\udfff]")

Table = namedtuple("Table", "label rows")
Part = namedtuple("Part", "kind no label hidden rows lines cut", defaults=(None, "", False, None, None, False))
Record = namedtuple("Record", "title parts flags left_out", defaults=("", (), (), 0))
Member = namedtuple("Member", "name size date why", defaults=(None, ""))
Members = namedtuple("Members", "members more flags marks", defaults=((), 0, (), ()))
Text = namedtuple("Text", "text title heads links shown late", defaults=("", "", (), (), (), False))


class Broken(ValueError):
    """A record the main process doesn't take."""


class Budget(object):
    """What a record may still hold, for a reader to count with while it reads, and for write().

    line() and row() also say whether everything was kept, and that alone says what is cut: `spent` is true as well when
    the last line fitted exactly and nothing follows. So a reader goes on until something is refused:

        kept, whole = budget.row(cells)
        if not whole:
            cut = True
            if budget.spent:
                break
    """

    def __init__(self, text=MAX_TEXT, values=MAX_VALUES):
        self.text, self.values = text, values

    @property
    def spent(self):
        return self.text <= 0 or self.values <= 0

    def line(self, s):
        """(as much of a line as still fits, whether that is all of it). An empty line costs nothing."""
        if not s:
            return "", True
        if self.spent:
            return "", False
        self.values -= 1
        if len(s) > self.text:
            s, self.text = cuts.text(s, self.text), 0
            return s, False
        self.text -= len(s)
        return s, True

    def row(self, cells):
        """(as many of a row's cells as still fit, the last one maybe cut, whether that is all of them). Empty cells at
        the row's end aren't kept, and a row of nothing else costs nothing."""
        cells = _trimmed(cells)
        if not cells:
            return [], True
        if self.spent:
            return [], False
        self.values -= 1
        out = cells[:min(MAX_CELLS, self.values)]
        whole = len(out) == len(cells)
        self.values -= len(out)
        for i, c in enumerate(out):
            if len(c) > self.text:
                out = out[:i] + [cuts.text(c, self.text)]
                self.text = 0
                return _trimmed(out), False
            self.text -= len(c)
        return _trimmed(out), whole

# ------------------------------------------------------------------ the writer, in the child


def plain(s):
    """A string as a record may hold it: line breaks as \\n, a space for every other control character and for half a
    surrogate pair."""
    return _BAD.sub(" ", s.replace("\r\n", "\n").replace("\r", "\n")) if _BAD.search(s) else s


def _label(s):
    return _within(" ".join(plain(s).split()), MAX_LABEL)


def _within(name, limit):
    """`name` in `limit` characters, without the word the limit cuts through: nothing could tell what the start of a
    word is the start of, so a part of a key would pass the secret scan."""
    return name if len(name) <= limit else name[:limit + 1].rpartition(" ")[0]


def _trimmed(cells):
    n = len(cells)
    while n and not cells[n - 1]:
        n -= 1
    return list(cells[:n])


def _row(cells):
    return _trimmed([plain(c) for c in cells])


def _line(s):
    return plain(s).replace("\n", " ").strip()


def _holds(part, held):
    """Whether a part that is left out is a loss."""
    return bool(part.cut or plain(part.label).strip()
                or any(_row(x[1]) if part.rows is not None else _line(x) for x in held))


def _checked(name, parts):
    """The parts with every table as tables_guard left it: [(part, rows or lines)], and how many tables it left out.
    A sheet that is left out goes with its name; one on a slide leaves the slide's other lines."""
    tables = []
    for p in parts:
        if (p.rows is None) == (p.lines is None) or (p.rows is not None) != (p.kind in ROW_KINDS):
            raise ValueError("a part of kind %s has rows or lines it can't have" % p.kind)
        if p.rows is not None:
            tables.append(Table(p.label, p.rows))
        else:
            tables += _on_a_slide(p.lines) if p.kind == "slide" else [x for x in p.lines if isinstance(x, Table)]
    kept = []
    if tables:
        from hayfind.readers import tables_guard
        kept = tables_guard.clean(name, [t for t in tables if t is not None])
        if not isinstance(kept, list) or len(kept) != len(tables) - tables.count(None):
            raise ValueError("tables_guard gave another number of tables back")
        left = iter(kept)
        kept = [t if t is None else next(left) for t in tables]
    out, after = [], iter(kept)
    for p in parts:
        if p.rows is not None:
            t = next(after)
            if t is not None:
                out.append((p._replace(label=t.label), t.rows))
            continue
        lines = []
        for x in p.lines:
            if not isinstance(x, Table):
                lines.append(x)
                continue
            t = next(after)
            lines += [" | ".join(_row(cells)) for _no, cells in t.rows] if t is not None else []
        out.append((p, lines))
    return out, sum(t is None for t in kept)


def _on_a_slide(lines):
    """A slide's tables, None for one that is left out for what stands around it: any of the slide's lines may be its
    heading, and so may those of a table before it."""
    tables = [x for x in lines if isinstance(x, Table)]
    if tables:
        from hayfind.readers import tables_guard
        over, before = tables_guard.headings(x for x in lines if not isinstance(x, Table)), set()
        for i, t in enumerate(tables):
            tables[i] = tables_guard.under(t, over, before)
            before |= tables_guard.columns(t.rows)
    return tables


def _json(x):
    return json.dumps(x, ensure_ascii=False, separators=(",", ":"))


class _Line(object):
    """The record's line, made and checked BATCH rows or lines at a time: only its finished bytes are kept, not a second
    and a third copy of every cell."""

    def __init__(self, title):
        self.pieces, self.parts, self.budget = [], 0, Budget()
        self.pieces.append((_json({"v": VERSION, "title": title})[:-1] + ',"parts":[').encode("utf-8"))
        _string(title, MAX_LABEL, self.budget)

    def part(self, p, label):
        """Begins a part: its head waits until the end says whether it was cut."""
        self.head = {"kind": p.kind, "no": p.no, "label": label, "hidden": bool(p.hidden), "cut": False}
        self.holds, self.last, self.batches = "rows" if p.rows is not None else "lines", 0, 0
        self.at = len(self.pieces)
        self.pieces.append(b"")

    def held(self, batch):
        text = _json(batch)
        got = json.loads(_json(self.head)[:-1] + ',"%s":%s}' % (self.holds, text))
        if self.batches:
            got["label"] = ""                            # counted with the first batch
        part = _part(got, self.budget)                   # a reader's mistake shows here, not in the main process
        if part.rows:
            if part.rows[0][0] <= self.last:
                raise Broken("rows that don't rise")
            self.last = part.rows[-1][0]
        if batch:
            self.pieces.append((("," if self.batches else "") + text[1:-1]).encode("utf-8"))
            self.batches += 1

    def ended(self, cut):
        if not self.batches:
            self.held([])                                # its head is checked all the same
        self.head["cut"] = cut
        self.pieces[self.at] = (("," if self.parts else "") + _json(self.head)[:-1] + ',"%s":[' % self.holds).encode(
            "utf-8")
        self.pieces.append(b"]}")
        self.parts += 1

    def whole(self, flags, left_out):
        self.pieces.append(("]," + _json({"flags": flags, "left_out": _number(left_out, 0)})[1:] + "\n").encode("utf-8"))
        if sum(map(len, self.pieces)) > MAX_RECORD:
            raise Broken("too long")
        return self.pieces


def write(out, record, name=""):
    """Writes the reader's Record to `out`, a binary stream, as one line, every table checked by tables_guard first and
    everything cut to the limits. `name` is the file's name, for tables_guard. Nothing is written when anything raises,
    so no unchecked text ever leaves."""
    flags, reader_left_out = set(record.flags), _number(record.left_out, 0)
    parts, left_out = ([], 0) if flags & NAME_ONLY else _checked(name, record.parts)
    budget = Budget()
    title = "" if flags & NAME_ONLY else _label(record.title)
    budget.text -= len(title)
    line = _Line(title)
    for p, held in parts:
        if line.parts == MAX_PARTS or budget.spent:
            if _holds(p, held):
                flags.add("cut")
                break
            continue
        name_ = _label(p.label)
        label = _within(name_, budget.text)
        budget.text -= len(label)
        cut, batch = bool(p.cut) or label != name_, []
        line.part(p, label)
        for x in held:
            if p.rows is not None:
                got, whole = budget.row(_row(x[1]))
                got = [x[0], got] if got else None
            else:
                got, whole = budget.line(_line(x))
            if got:
                batch.append(got)
                if len(batch) == BATCH:
                    line.held(batch)
                    batch = []
            if not whole:
                cut = True
                if budget.spent:
                    break
        if batch:
            line.held(batch)
        line.ended(cut)
        if cut:
            flags.add("cut")
    for piece in line.whole([f for f in FLAGS if f in flags], left_out + reader_left_out):
        out.write(piece)


def _fitting(strings, budget):
    """The strings that aren't empty, as many as fit, the last one maybe cut."""
    out = []
    for s in strings:
        kept = _HALF.sub(" ", budget.line(s)[0])
        if kept:
            out.append(kept)
        if budget.spent:
            break
    return out


def write_text(out, t):
    """Writes the reader's Text to `out`, a binary stream, as one line, cut to the limits."""
    heads, values = Budget(), Budget()
    title, *heads = [_HALF.sub(" ", heads.line(s)[0]) for s in (t.title,) + tuple(t.heads)]
    links = _fitting(t.links, values)
    values.text = MAX_TEXT
    line = _json({"v": VERSION, "text": _HALF.sub(" ", t.text[:MAX_LONG]), "title": title, "heads": heads, "links": links,
                  "shown": _fitting(t.shown, values), "late": bool(t.late)}).encode("utf-8") + b"\n"
    if len(line) > MAX_RECORD:
        raise Broken("too long")
    out.write(line)

# ------------------------------------------------------------------ the checker, in the main process


def _few_enough(line):
    """Refuses a line with more values than a record may hold, before they are made: a number, an empty list or a
    string of two letters costs the parser up to 90 bytes, and a line has room for millions."""
    bare = line.replace(b"\\\\", b"").replace(b'\\"', b"")   # every quote left opens or ends a string
    if bare.count(b'"') > 2 * (MAX_VALUES + _FEW):
        raise Broken("too many values")
    bare = b"".join(bare.split(b'"')[::2])               # what stands between the strings
    if bare.count(b",") + bare.count(b"[") + bare.count(b"{") > 2 * MAX_VALUES + _FEW:
        raise Broken("too many values")


def _whole(s):
    if len(s) > 19:                                      # Python 3.9 takes hours over a number of 30 million digits
        raise Broken("a number too long")
    return int(s)


def _object(pairs):
    out = dict(pairs)
    if len(out) != len(pairs):
        raise Broken("a key twice")
    return out


def _string(s, longest, budget, bad=_BAD):
    if type(s) is not str or len(s) > longest or bad.search(s):
        raise Broken("a string that can't be one")
    budget.text -= len(s)
    if budget.text < 0:
        raise Broken("too much text")
    return s


def _list(x, most):
    if type(x) is not list or len(x) > most:
        raise Broken("a list that can't be one")
    return x


def _number(n, low=1):
    if type(n) is not int or not low <= n <= MAX_NO:
        raise Broken("a number out of range")
    return n


def _part(p, budget):
    if type(p) is not dict or type(p.get("kind")) is not str or p["kind"] not in KINDS:
        raise Broken("a part of no known kind")
    kind = p["kind"]
    holds = "rows" if kind in ROW_KINDS else "lines"
    if set(p) != _PART_KEYS | {holds}:
        raise Broken("a part's keys")
    if type(p["hidden"]) is not bool or type(p["cut"]) is not bool:
        raise Broken("a part's marks")
    if kind in WITHOUT_NO:
        if p["no"] is not None:
            raise Broken("a number where none belongs")
    else:
        _number(p["no"], 0 if kind == "time" else 1)
    label = _string(p["label"], MAX_LABEL, budget)
    held, out, last = _list(p[holds], budget.values), [], 0
    budget.values -= len(held)
    for x in held:
        if holds == "lines":
            out.append(_string(x, MAX_TEXT, budget))
            continue
        if len(_list(x, 2)) != 2 or _number(x[0]) <= last:
            raise Broken("rows that don't rise")
        last = x[0]
        cells = _list(x[1], min(MAX_CELLS, budget.values))
        budget.values -= len(cells)
        out.append((last, tuple(_string(c, MAX_TEXT, budget) for c in cells)))
    out = tuple(out)
    return Part(kind, p["no"], label, p["hidden"], out if holds == "rows" else None,
                out if holds == "lines" else None, p["cut"])


def _parsed(line, keys):
    try:
        r = json.loads(line.decode("utf-8"), parse_int=_whole, object_pairs_hook=_object)
    except Broken:
        raise
    except (ValueError, RecursionError, MemoryError) as e:
        raise Broken("not a record: %s" % type(e).__name__) from None
    if type(r) is not dict or type(r.get("v")) is not int or r["v"] != VERSION:
        raise Broken("another version")
    if set(r) != keys:
        raise Broken("the record's keys")
    return r


def _flags(x, known):
    flags = _list(x, len(known))
    if any(type(f) is not str or f not in known for f in flags) or len(set(flags)) != len(flags):
        raise Broken("a flag that isn't one")
    return flags


def read_record(line):
    """The Record in a child's output (bytes), checked as the head of this file says, its parts, rows and lines as
    tuples. Raises Broken."""
    if len(line) > MAX_RECORD:
        raise Broken("too long")
    if line.find(b"\n") != len(line) - 1 or not line:
        raise Broken("not one line")
    _few_enough(line)
    r = _parsed(line, _RECORD_KEYS)
    flags = _flags(r["flags"], FLAGS)
    budget = Budget()
    title = _string(r["title"], MAX_LABEL, budget)
    parts = tuple(_part(p, budget) for p in _list(r["parts"], MAX_PARTS))
    if NAME_ONLY & set(flags) and (parts or title):
        raise Broken("a text in a file that couldn't be read")
    if any(p.cut for p in parts) and "cut" not in flags:
        raise Broken("a cut part in a whole file")
    return Record(title, parts, tuple(flags), _number(r["left_out"], 0))


def read_text(line):
    """The Text in the output (bytes) of a page's or a mail's child, checked. Raises Broken."""
    if len(line) > MAX_RECORD or line.find(b"\n") != len(line) - 1 or not line:
        raise Broken("not one line")
    _few_enough(line)
    r = _parsed(line, _TEXT_KEYS)
    heads, values = Budget(), Budget()

    def strings(x, budget):
        budget.values -= len(_list(x, budget.values))
        return tuple(_string(s, MAX_TEXT, budget, _HALF) for s in x)
    if type(r["heads"]) is not list or len(r["heads"]) not in (0, 3) or type(r["late"]) is not bool:
        raise Broken("a mail's heads or a mark")
    text, title = _string(r["text"], MAX_LONG, Budget(MAX_LONG), _HALF), _string(r["title"], MAX_TEXT, heads, _HALF)
    links = strings(r["links"], values)
    values.text = MAX_TEXT
    return Text(text, title, strings(r["heads"], heads), links, strings(r["shown"], values), r["late"])


def _why(word):
    if type(word) is not str or not re.fullmatch("[a-z_]{0,30}", word):
        raise Broken("not an answer")
    return word


def tells(name):
    """Whether a file of this name (a path, divided by "/") may say something of the folder it lies in: hidden ones do,
    such as one that leaves its folder out, and those of a browser's profile (denylist.BROWSER_PROFILE_MARKERS). What
    the Mac puts beside a file ("._offer.docx") doesn't."""
    last = name.rpartition("/")[2]
    return last.startswith(".") and not last.startswith("._") or last.casefold() in PROFILE


def read_members(line):
    """The Members in the first line of an archive's child, checked. Raises Broken."""
    if len(line) > MAX_RECORD or line.find(b"\n") != len(line) - 1 or not line:
        raise Broken("not one line")
    _few_enough(line)
    r = _parsed(line, frozenset(("v", "members", "more", "flags", "marks")))
    flags, budget, out = _flags(r["flags"], ("locked", "unreadable")), Budget(), []
    for m in _list(r["members"], MAX_MEMBERS):
        if len(_list(m, 4)) != 4 or type(m[1]) is not int or not 0 <= m[1] <= MAX_SIZE:
            raise Broken("a member that can't be one")
        if m[2] is not None and (type(m[2]) is not int or not 0 < m[2] <= MAX_DATE):
            raise Broken("a date that can't be one")
        out.append(Member(_string(m[0], MAX_NAME, budget), m[1], m[2], _why(m[3])))
    marks, more = r["marks"], _number(r["more"], 0)
    if marks is not None:
        marks = tuple(_string(m, MAX_NAME, budget) for m in _list(marks, MAX_MARKS))
    if flags and (out or marks != ()):
        raise Broken("members of an archive that couldn't be read")
    return Members(tuple(out), more, tuple(flags), marks)


def read_answer(line, no):
    """"" when the child has written member `no`, or what is wrong with it in one word. Raises Broken."""
    if len(line) > 1_000 or line.find(b"\n") != len(line) - 1 or not line:
        raise Broken("not one line")
    r = _parsed(line, frozenset(("v", "no", "why")))
    if type(r["no"]) is not int or r["no"] != no:
        raise Broken("another member's answer")
    return _why(r["why"])

# ------------------------------------------------------------------ the process


def _say(out, **what):
    out.write(json.dumps(dict(what, v=VERSION), ensure_ascii=False, separators=(",", ":")).encode("utf-8") + b"\n")
    out.flush()


def _serve(archive, write_to, asked, out):
    """An archive's list, and then its members, one for each number that comes."""
    from hayfind.readers.unpack import Refused
    listed, left, more, marks = [], MAX_TEXT, archive.more, archive.marks
    marks = None if marks is None else [plain(m) for m in marks]
    left -= sum(map(len, marks or ()))
    flags = [f for f in ("locked", "unreadable") if f in archive.flags]
    for name, size, date, why in () if flags else (Member(*m) for m in archive.listed):
        name = plain(name)
        left -= len(name)
        if more > archive.more or len(listed) == MAX_MEMBERS or len(name) > MAX_NAME or left < 0:
            more += 1                                    # from the first one on, so that a number stays a place
            if marks is not None and tells(name):
                marks = None                             # there's no room to say so
            continue
        listed.append([name, max(0, min(size, MAX_SIZE)), date, why])
    _say(out, members=listed, more=0 if flags else more, flags=flags, marks=[] if flags else marks)
    for line in asked:
        no, why = int(line), ""
        try:
            with open(write_to, "xb") as f:
                archive.put(no, f)
        except Refused as e:
            why = e.why
        except ImportError:
            raise
        except Exception as e:
            if isinstance(e, OSError) and e.errno == errno.EFBIG:     # the limit runner.py set for what may be written
                why = "too_big"
            elif _the_disk(e) and e.errno != errno.EPERM:             # EPERM: the wall refused what no reader does
                raise
            else:
                why = "broken"
        _say(out, no=no, why=why)


def _the_disk(e):
    """Whether an error says something about the disk and nothing about the file. A place before the file's start or
    past what a number holds (EINVAL, EOVERFLOW) comes from the file."""
    return isinstance(e, OSError) and e.errno not in (None, errno.EINVAL, errno.EOVERFLOW)


def _called(read, path, name):
    return read(path, name) if read.__code__.co_argcount > 1 else read(path)


def main(module, asked, out):
    """Reads the one file that `asked` names, with hayfind.readers.<module>. Returns the exit code."""
    try:
        reader = importlib.import_module("hayfind.readers." + module)
        what = json.loads(asked.readline().decode("utf-8"))
        whole = not (hasattr(reader, "read") or hasattr(reader, "members"))
        if not whole:                                    # a page or a mail needs nothing of it
            from hayfind.readers.unpack import Refused
    except Exception:
        return NO_READER
    path, name = what["path"], what["name"]
    try:
        if whole:
            write_text(out, _called(reader.text, path, name))
            out.flush()
            return 0
        if what["write"]:
            try:
                archive = reader.members(path, name)
            except Refused as e:
                _say(out, members=[], more=0, marks=[],
                     flags=["locked" if e.why == "encrypted" else "unreadable"])
                return 0
            _serve(archive, what["write"], asked, out)
            return 0
        try:
            record = _called(reader.read, path, name)
        except Refused as e:
            record = Record(flags=("locked" if e.why == "encrypted" else "unreadable",))
        write(out, record, name)
        out.flush()
    except OSError as e:
        if not _the_disk(e):
            raise
        return NO_FILE
    return 0
