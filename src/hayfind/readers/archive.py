"""archive.py: what is in an archive (.zip, .tar, a tar behind gzip, bzip2 or xz, one file behind them), and its members
one at a time. It runs in the reader's own process (child.py) and is asked through runner.members().

For the main process. It gets a list and asks for members by their number:

  with runner.members(kind, copy, name) as a:         `name`: the archive's own name, its ending counts
      a.list.flags       ("locked",), ("unreadable",) or (). With a flag there are no members, and `more` is 0
      a.list.members     every file in it as Member(name, size, date, why), its number being its place, from 0
      a.list.more        at least how many files are in it that aren't in the list
      a.list.marks       the names of those, and of some others, that may say something of their folder, or None
      a.take(no, ext)    the path of a copy of member `no`, and its SHA-256; NotRead, or NotLooked (see "A stop")

What the list says
  Order     as in the archive: a zip's own list, a tar from its front.
  name      the path inside, never empty, its parts divided by "/". It is made harmless and fit to be asked about, and
            isn't always letter for letter what the archive says: no "/", drive letter, "." or ".." is left that leads
            anywhere, "\\" counts as "/", and control characters, line breaks, marks for the writing direction and most
            other letters nobody sees are gone (not the joiners U+200C and U+200D, which some scripts are written
            with). All other parts stay, so ".git", ".env" or a browser's folder is seen in any place, and so does a
            colon that isn't a drive letter's at the front. A copy never has this name: only the number goes to the
            child.
            Two members may have one name, or names that differ only in case or in how a letter is put together: only
            the number tells them apart.
  size      bytes. take() gives exactly as many or refuses. With "too_big" of a single packed file: at least as many.
  date      its own date, as seconds since 1970, or None. A tar's is right. A zip has a clock's time without its zone,
            and it is given as if that clock had stood in Greenwich: in_archive.clock_time() reads it as this Mac's. A single packed file has none: the archive's own holds for it.
  why       "" for a member that can be asked for. Else it is only listed, and take() is NotRead whenever it's asked:
              "link"      a symbolic or a hard one. It isn't followed, and where it leads isn't said
              "device"    a device or a pipe
              "sparse"    a tar's file with holes
              "method"    a zip's member packed in another way than stored or DEFLATE
              "too_big"   over MAX_MEMBER, or over MAX_INNER when its ending is an archive's
              "ratio"     over a megabyte and more than a thousand times its packed size
              "other"     a tar's member of a kind that isn't known here
  more      counts what is never named: encrypted members, those after the first MAX_NAMES entries (folders are entries
            too), those with a name of nothing or longer than child.MAX_NAME, those behind the place where the names
            get too long together (child.MAX_TEXT), and at least one when a packed tar goes on behind a limit
            (MAX_UNPACKED or the ratio, for all of it) or something else stands behind a tar's end. Of a zip also what
            other programs may see otherwise: a member with a second name (the Unicode Path field) that isn't the first
            in other letters, one that is a folder and has data, and all of them when there are two lists. A "?" or
            "_" in the first name can stand for a letter beyond ASCII that the packer couldn't write. The second name
            is then the one in the list, and the one the rules judge.
  marks     hidden files and those of a browser's profile among `more`, by name, for a rule that goes by such a file to
            hold for its folder. A member whose two names don't fit gives both. None when there may be another one:
            behind a limit of a packed tar or behind a tar's end, with a name too long to be read, or when there are two
            lists or more than MAX_MARKS such names. Folders aren't in the list, so one with nothing in it is here as
            well, up to its last hidden part when it has one (the others only as long as there is room: a marker that
            is an empty folder and has a name of the person's own isn't seen in an archive with more than MAX_MARKS
            of them, or MAX_FOLDERS folders), and so is a listed name with ".." in it, up to its hidden part and with the ".." left in.
  Folders   aren't in the list and aren't counted in `more`.
  flags     "locked": all files in it are encrypted. "unreadable": it is damaged, cut short or not what its ending says,
            also when that shows only at its end, so of a damaged tar nothing is listed.

What the main process has to do itself, since nothing here knows a rule about it
  What is private. The child names everything it may name and leaves nothing out for its name: passwords.csv, id_rsa,
  .env, node_modules, a file that marks its folder as left out. Of those in `more` it's `marks` that says so.
  An archive inside another is a member like any other. Take it, open the copy with members() as well, and no deeper.
  Count what is taken, from the list alone, so that the same members come out whatever stopped in between: MAX_READ
  members, and MAX_UNPACKED bytes over the archive and those inside it. Of a packed tar all listed sizes count, taken or
  not, since all of it is unpacked to get at one, and with `more` it is MAX_UNPACKED. The child counts nothing from one
  question to the next.

A stop. The list and what is said of a number depend on the file and on nothing else: not on the time, on what was asked
before, or on how often the child was started. So whoever was stopped opens the archive again and goes on with the number
that is next. After NotRead (this member can't be read, and won't be) ask for the next number. After NotLooked (the clock,
the disk, a stop) nothing is known about the member: close, and come back to the same number in a later run. Numbers hold
for one content of the file: another SHA-256, and they start anew.
  Ask in rising order. A zip gives any member at once. A tar is read forward, so a lower number than the last one starts
  at its front again. One question never costs more than one pass over the file, and neither does the list, which is a
  pass of its own.

For child.py: members(path, name) gives an object with `listed`, `more`, `marks`, `flags` and put(no, out). Whys that only a
damaged or lying member gives come from put(): those of unpack.Refused.

Nothing is unpacked by a program or by Python's zipfile and tarfile, nothing is held whole, and only `out` is written.
A packed tar is read as a stream a piece at a time, with bounded memory: xz that wants more than XZ_MEMORY is refused.
kinds.ARCHIVES_READY is the kind's switch. stdlib only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import bz2
import calendar
import datetime
import errno
import lzma
import os
import re
import stat
import unicodedata
import zlib
from collections import namedtuple

from hayfind.readers import charset, kinds
from hayfind.readers.child import MAX_MARKS, MAX_NAME, MAX_TEXT, Member, tells
from hayfind.readers.unpack import (DEFLATE, MAX_NAMES, MAX_RATIO, MAX_UNPACKED, PIECE, RATIO_FROM, STORED, Package,
                                    Refused, noted)

MAX_READ = 2_000                    # members the main process takes out of an archive, those of an inner one with them
MAX_MEMBER = 50_000_000             # bytes of a member
MAX_INNER = 64_000_000              # bytes of a member that is an archive
MAX_HEAD = 1_000_000                # bytes of a tar's long name or its further fields
MAX_STREAMS = 100_000               # packed streams one behind the other in a file
MAX_FOLDERS = 10_000                # folders of any name that are looked at, whether they're empty
MAX_UNSEEN = 16_000_000             # bytes of a tar's names, up to which those that aren't in its list are looked at
XZ_MEMORY = 70 << 20                # what xz -9 needs, and a little

_BLOCK = 512
_ZERO = b"\0" * _BLOCK
_FOLDER, _VOLUME = (b"5", b"D"), b"V"
_WHY = {b"0": "", b"\0": "", b"7": "", b"1": "link", b"2": "link", b"3": "device", b"4": "device", b"6": "device",
        b"S": "sparse"}
_NO_DATA = frozenset((b"1", b"2", b"3", b"4", b"5", b"6"))      # whatever their size says
_UNSEEN = re.compile("[\x00-\x1f\x7f-\x9f\xad\u061c\u200b\u200e\u200f\u2028-\u202e\u2060-\u2069\ufeff\ud800-\udfff]")
_DRIVE = re.compile(r"(?:[\\/]*[A-Za-z]:(?=[\\/]))+")           # matched at the front only
_OLD_SETS = ("utf-8", "cp437", "cp850", "cp852", "cp866", "cp874", "cp1250", "cp1251", "cp1252",
             "cp932", "cp936", "cp949", "cp950")
_LAST = 253_402_300_799             # the year 9999

_Item = namedtuple("_Item", "name size date why at")
_Item.__doc__ = """A file in an archive: `name` its bytes, or a string when the archive says it is Unicode; `at` where
its data starts in the unpacked tar, or a zip's Entry."""


class _Cut(Exception):
    """A limit for the whole of a packed stream."""

    def __init__(self, why):
        super().__init__(why)
        self.why = why

# ------------------------------------------------------------------ names


def _clean(name, up=("..",)):
    """The path as the list gives it, "" when nothing is left of it. Without `up` its steps up stay in it."""
    name = _UNSEEN.sub("", name)
    drive = _DRIVE.match(name)
    name = name[drive.end():] if drive else name
    return "/".join(p for p in name.replace("\\", "/").split("/") if p not in ("", ".", *up))


def _utf8(raw):
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return None


def _marks(unseen, folders, listed):
    """`marks`: of files whose names aren't in the list, and of folders with nothing in it, which it hasn't either; None
    for one of the two: there are some that nobody saw. And of files that `listed` has, by [(name, as the list has it)],
    whose own name leads up (".."): the list doesn't say which folder is meant, so the name is given as it is. A marker
    file may have any name, so a folder nothing tells of is there too, unless that makes too many."""
    if unseen is None or folders is None:
        return None
    out = [_up(name) for name, _as in listed if ".." in name]
    empty = {}                                           # a folder with nothing in it: whether its name tells something
    for raws, of_folders in ((unseen, False), (list(folders), True)):
        for name in _names(raws):
            up, clean = _up(name) if ".." in name else None, _clean(name)
            if up is not None:
                out.append(up)
            elif clean and of_folders:
                told = _told(clean.split("/"))
                empty[told or clean] = bool(told)
            elif clean and tells(clean):
                out.append(clean)
    for _name, there in listed if empty else ():
        at = there.find("/")
        while at > 0:
            empty.pop(there[:at], None)
            at = there.find("/", at + 1)
    names = list(dict.fromkeys(n for n in out + [n for n, tell in empty.items() if tell] if n))
    if len(names) > MAX_MARKS or any(len(n) > MAX_NAME for n in names):
        return None
    plain = [n for n, tell in empty.items() if not tell and len(n) <= MAX_NAME]
    return names + plain if len(names) + len(plain) <= MAX_MARKS else names


def _with_folder(folders, raws):
    """`folders` with this one, by the names an archive has for it, or None as in noted(): always when a part of it may
    tell something, else as long as there's room. What lies in a hidden folder says no more than that one's own name."""
    if folders is None or None in raws:
        return None
    for raw in raws:
        parts = raw.replace(b"\\", b"/").split(b"/")
        at = max((i for i, part in enumerate(parts) if noted([], (part,))), default=None)
        if at is not None and parts[at][:1] == b"." and b".." not in parts:
            raw = b"/".join(parts[:at + 1])
        if at is not None or len(folders) < MAX_FOLDERS and len(raw) <= 4 * MAX_NAME:
            folders[raw] = True
    return folders


def _told(parts):
    """A path up to its last part that tells something, "" without one."""
    last = max((i for i, p in enumerate(parts) if p != ".." and tells(p)), default=-1)
    return "/".join(parts[:last + 1])


def _up(name):
    """Of a name that leads up, the part to the last one that tells something, "" without one; None for any other."""
    parts = _clean(name, ()).split("/")
    return _told(parts) if ".." in parts else None


def _names(raws):
    """The names as text. One that can be UTF-8 is, and the others are read together in one older character set."""
    out = [r if isinstance(r, str) else _utf8(r) for r in raws]
    old = [i for i, name in enumerate(out) if name is None]
    if old:
        name = charset.sniff_names(b"\n".join(raws[i].replace(b"\n", b" ") for i in old))
        for i in old:
            out[i] = raws[i].decode(name, "replace")
    return out


def _one_name(e):
    """The name of a zip's Entry that has a second one: that one, when it says the first in Unicode, else None. The
    first may have a mark where it lacks a letter."""
    names = set()
    for raw in e.said:
        names.add(None if raw is None else _utf8(raw))
    if len(names) != 1 or None in names:
        return None
    name, first = names.pop(), {e.name}
    if not e.utf8:
        first.update(e.raw.decode(old, "replace") for old in _OLD_SETS)
    if unicodedata.normalize("NFC", name) in {unicodedata.normalize("NFC", n) for n in first}:
        return name
    wide = "".join(c * 2 if ord(c) > 0xFFFF else c for c in name)      # two marks for such a letter, or one
    return name if any(_marked(n, full) for n in first for full in {name, wide}) else None


def _marked(name, full):
    """Whether `name` is `full` but for a "?" or "_" in the place of some letters, none of them one that counts as
    ASCII or that _clean takes out."""
    return len(name) == len(full) and all(
        a == b or a in "?_" and not unicodedata.normalize("NFC", b).isascii() and not _UNSEEN.match(b)
        for a, b in zip(name, full))


def _most(name):
    k = kinds.KINDS.get(kinds.ending(name))
    return MAX_INNER if k is not None and k.kind == kinds.ARCHIVE else MAX_MEMBER

# ------------------------------------------------------------------ a file, and what is packed in it, as one stream


class _Plain(object):
    """A file read forward. `at`: how far."""

    def __init__(self, fd):
        self._fd, self.at, self._size = fd, 0, os.fstat(fd).st_size

    def read(self, n):
        """At most n bytes, b"" at the end."""
        n = min(n, PIECE, self._size - self.at)
        if n <= 0:
            return b""
        out = os.pread(self._fd, n, self.at)
        if not out:
            raise OSError(errno.EIO, "the file grew shorter while it was read")
        self.at += len(out)
        return out

    def skip(self, n):
        if self.at + n > self._size:
            raise Refused("broken")
        self.at += n


class _Gzip(object):
    """zlib's gzip with bz2's and lzma's ways."""

    def __init__(self):
        self._z, self._held = zlib.decompressobj(31), b""

    def decompress(self, data, most):
        out = self._z.decompress(self._held + data, most)
        self._held = self._z.unconsumed_tail
        return out

    @property
    def needs_input(self):
        return not self._held

    @property
    def eof(self):
        return self._z.eof

    @property
    def unused_data(self):
        return self._z.unused_data


_PACKED = ((b"\x1f\x8b", _Gzip), (b"BZh", bz2.BZ2Decompressor),
           (b"\xfd7zXZ\0", lambda: lzma.LZMADecompressor(lzma.FORMAT_XZ, XZ_MEMORY)))


class _Packed(object):
    """What is packed in a file, read forward: one stream or several one behind the other. It is unpacked in the same
    pieces however it is read, so that a limit is always met at the same place. _Cut at one."""

    def __init__(self, fd):
        self._fd, self._from, self._in, self._streams = fd, 0, b"", 0
        self._z, self._out, self._out_at, self._all, self.at = None, b"", 0, 0, 0
        self._pull()
        for self._magic, self._new in _PACKED:
            if self._in.startswith(self._magic):
                break
        else:
            raise Refused("broken")

    def _pull(self):
        """Another piece of the file behind what is held; whether there was one."""
        piece = os.pread(self._fd, PIECE, self._from)
        self._from += len(piece)
        self._in += piece
        return bool(piece)

    def _another(self):
        """Whether another stream starts here. Zero bytes may stand between two and behind the last."""
        while True:
            if self._streams:
                self._in = self._in.lstrip(b"\0")
            if len(self._in) >= len(self._magic):
                break
            if not self._pull():
                if self._in:
                    raise Refused("broken")
                return False
        if not self._in.startswith(self._magic):
            raise Refused("broken")
        self._streams += 1
        if self._streams > MAX_STREAMS:
            raise _Cut("too_big")
        self._z = self._new()
        return True

    def _next(self):
        while self._z is not None or self._another():
            data, ended = b"", False
            if self._z.needs_input:
                ended = not self._in and not self._pull()
                data, self._in = self._in, b""
            try:
                out = self._z.decompress(data, PIECE)
            except (zlib.error, lzma.LZMAError, EOFError, ValueError):
                raise Refused("broken") from None
            except OSError as e:                         # bz2 says it so of damaged data
                if e.errno is not None:
                    raise
                raise Refused("broken") from None
            if self._z.eof:
                self._in, self._z = self._z.unused_data + self._in, None
            elif ended and not out:
                raise Refused("broken")
            if out:
                self._all += len(out)
                if self._all > MAX_UNPACKED:
                    raise _Cut("too_big")
                if self._all > RATIO_FROM and self._all > MAX_RATIO * self._from:
                    raise _Cut("ratio")
                return out
        return b""

    def read(self, n):
        if self._out_at == len(self._out):
            self._out, self._out_at = self._next(), 0
        out = self._out[self._out_at:self._out_at + n]
        self._out_at += len(out)
        self.at += len(out)
        return out

    def skip(self, n):
        while n:
            piece = self.read(min(n, PIECE))
            if not piece:
                raise Refused("broken")
            n -= len(piece)


def _exactly(s, n):
    """n bytes, or fewer where it ends."""
    parts = []
    while n:
        piece = s.read(min(n, PIECE))
        if not piece:
            break
        parts.append(piece)
        n -= len(piece)
    return b"".join(parts)


def _copy(s, n, out):
    while n:
        piece = s.read(min(n, PIECE))
        if not piece:
            raise Refused("size")
        out.write(piece)
        n -= len(piece)

# ------------------------------------------------------------------ a tar's headers


def _number(raw):
    """A number field: octal digits, or bytes when the first says so. -1 for one below zero."""
    if raw[0] & 0x80:
        return -1 if raw[0] & 0x40 else int.from_bytes(raw, "big") - (1 << 8 * len(raw) - 1)
    digits = raw.split(b"\0", 1)[0].strip(b" ")
    if not re.fullmatch(b"[0-7]*", digits):
        raise Refused("broken")
    return int(digits or b"0", 8)


def _is_header(block):
    """Whether its checksum is right; some old programs counted bytes over 127 as below zero."""
    try:
        said = _number(block[148:156])
    except Refused:
        return False
    rest = block[:148] + b" " * 8 + block[156:]
    return said in (sum(rest), sum(rest) - 256 * sum(c > 127 for c in rest))


def _fields(data):
    """The further fields of a member ("12 path=a/b\\n", ...), those that count here."""
    out, at = {}, 0
    while at < len(data):
        space = data.find(b" ", at, at + 10)
        if space < 0 or not data[at:space].isdigit():
            raise Refused("broken")
        end = at + int(data[at:space])
        if not space + 1 < end <= len(data) or data[end - 1] != 10:
            raise Refused("broken")
        eq = data.find(b"=", space, end)
        if eq < 0:
            raise Refused("broken")
        key = data[space + 1:eq]
        if key in (b"path", b"size", b"mtime", b"GNU.sparse.name"):
            out[key] = data[eq + 1:end - 1].split(b"\0", 1)[0]          # as the names in a header end
        elif key.startswith(b"GNU.sparse."):
            out[b"sparse"] = b"1"
        at = end
    return out


def _date(seconds):
    return seconds if 0 < seconds <= _LAST else None


def _mtime(text):
    """The whole seconds of "1741944602.25"."""
    m = re.fullmatch(rb"([0-9]{1,12})(\.[0-9]*)?", text)
    return int(m.group(1)) if m else 0


def _walk(s):
    """(the files in a tar as Items, how many more there are, the names of these that may tell something or None, and
    such names of its folders or None)."""
    items, more, entries, held, extra, long_name, lost, unseen, folders = [], 0, 0, 0, {}, None, False, [], {}
    owed = 0                                             # bytes a hard link says it has; most have none
    try:
        while True:
            block = _exactly(s, _BLOCK)
            if not block or block == _ZERO:              # some programs leave out the end's mark
                break
            if owed and len(block) == _BLOCK and not _is_header(block):
                s.skip(owed + -owed % _BLOCK - _BLOCK)
                owed = 0
                continue
            owed = 0
            if len(block) < _BLOCK or not _is_header(block):
                raise Refused("broken" if entries or s.at > _BLOCK else "not_tar")
            kind, size = block[156:157], _number(block[124:136])
            if kind in (b"L", b"K", b"x", b"X", b"g"):
                if size < 0:
                    raise Refused("broken")
                padding = -size % _BLOCK
                if kind in (b"K", b"g") or size > MAX_HEAD:
                    s.skip(size + padding)
                    lost = lost or kind not in (b"K", b"g")
                    continue
                data = _exactly(s, size + padding)
                if len(data) < size + padding:
                    raise Refused("broken")
                if kind == b"L":
                    long_name = data[:size].split(b"\0", 1)[0]
                else:
                    extra = _fields(data[:size])
                continue
            entries += 1
            name = block[:100].split(b"\0", 1)[0]
            front = block[345:500].split(b"\0", 1)[0] if block[257:263] == b"ustar\0" else b""
            name = (front + b"/" + name if front else name) if long_name is None else long_name
            name = extra.get(b"GNU.sparse.name") or extra.get(b"path") or name
            if extra.get(b"size"):
                if not re.fullmatch(b"[0-9]{1,20}", extra[b"size"]):
                    raise Refused("broken")
                size = int(extra[b"size"])
            owed = size if kind == b"1" and size > 0 else 0
            size = 0 if kind in _NO_DATA else size
            if size < 0:
                raise Refused("broken")
            why = _WHY.get(kind, "other")
            if b"sparse" in extra or b"GNU.sparse.name" in extra:
                why = why or "sparse"
            date = _date(_mtime(extra[b"mtime"]) if extra.get(b"mtime") else _number(block[136:148]))
            goes_on = kind == b"S" and block[482]
            while goes_on:                               # more of the list of holes
                block = _exactly(s, _BLOCK)
                if len(block) < _BLOCK:
                    raise Refused("broken")
                goes_on = block[504]
            at = s.at
            s.skip(size + -size % _BLOCK)
            if not (kind in _FOLDER or kind == _VOLUME or name[-1:] == b"/" and not size):
                held += len(name)
                if lost or entries > MAX_NAMES or held > 4 * MAX_TEXT:       # child.py gives no more names than that
                    more += 1
                    unseen = noted(None if lost or held > MAX_UNSEEN else unseen, (name,))
                else:
                    said = b"path" in extra or b"GNU.sparse.name" in extra       # these are UTF-8 by their rule
                    items.append(_Item(said and _utf8(name) or name, size, date, why, at))
            elif kind != _VOLUME:
                folders = _with_folder(None if lost or len(folders or ()) > MAX_NAMES else folders, (name,))
            extra, long_name, lost = {}, None, False
        behind = False
        while block:                                     # to the end, where a packed file's checksum stands
            block = s.read(PIECE)
            behind = behind or block.count(0) < len(block)
        if behind:
            more, unseen = more + 1, None
    except _Cut:
        more, unseen = more + 1, None
    return items, more, unseen, folders

# ------------------------------------------------------------------ the three kinds of archive


class _Archive(object):
    """What child.py asks. `items` become the list: one whose name can't be told is only counted. `unseen`: the names of
    those that `more` counts, None when they aren't known; `folders`: those of the folders."""

    def __init__(self, items, more, unseen, folders=(), flags=()):
        self.more, self.flags, self.listed, self._items = more, flags, [], []
        names, lost = [], False
        for item, said in zip(items, _names([i.name for i in items])):
            name = _clean(said)
            if not name or len(name) > MAX_NAME:
                self.more += 1
                lost = lost or bool(name) and tells(name)
                continue
            names.append((said, name))
            why = item.why or ("too_big" if item.size > _most(name) else "")
            self.listed.append(Member(name, item.size, item.date, why))
            self._items.append(item)
        self.marks = None if lost else _marks(unseen, folders, names)

    def put(self, no, out):
        if not 0 <= no < len(self.listed):
            raise Refused("missing")
        if self.listed[no].why:
            raise Refused(self.listed[no].why)
        self._put(self._items[no], out)


class _Zip(_Archive):
    def __init__(self, path):
        self._package = p = Package(path, archive=True)
        items, locked, more, held, unseen, folders = [], 0, p.more, 0, p.unseen, {}

        def not_listed(e):
            nonlocal unseen
            unseen = noted(unseen, (e.raw,) + e.said)

        for e in p.entries():
            kind = stat.S_IFMT(e.mode)
            if (e.raw[-1:] in (b"/", b"\\") or kind == stat.S_IFDIR) and not e.size:
                folders = _with_folder(folders, (e.raw,) + e.said)
                continue
            if e.locked:
                locked += 1
                not_listed(e)
                continue
            name = _one_name(e) if e.said else e.name if e.utf8 else e.raw
            if name is None or kind == stat.S_IFDIR:
                more += 1
                not_listed(e)
                continue
            why = "link" if kind == stat.S_IFLNK else "device" if kind not in (0, stat.S_IFREG) else ""
            if not why and e.method not in (STORED, DEFLATE):
                why = "method"
            if not why and e.size > RATIO_FROM and e.size > MAX_RATIO * e.packed:
                why = "ratio"
            held += len(e.raw)
            if held > 4 * MAX_TEXT:
                more += 1
                not_listed(e)
            else:
                items.append(_Item(name, e.size, self._date(e.date), why, e))
        super().__init__(items, locked + more, unseen, folders, ("locked",) if locked and not items and not more else ())

    @staticmethod
    def _date(said):
        if said == (1980, 1, 1, 0, 0, 0):                # none was set
            return None
        try:
            return calendar.timegm(datetime.datetime(*said).timetuple())
        except ValueError:
            return None

    def _put(self, item, out):
        self._package.unpacked = 0                       # MAX_MEMBER holds for each, and no question for the next
        with self._package.open(item.at) as s:
            for piece in iter(s.read, b""):
                out.write(piece)


def _changed():
    """All of it was read for the list, and now it can't be: that says nothing about the member."""
    return OSError(errno.EIO, "the file isn't what it was")


class _Tar(_Archive):
    def __init__(self, fd, new):
        self._fd, self._new, self._s = fd, new, None
        super().__init__(*_walk(new(fd)))

    def _put(self, item, out):
        if self._s is None or self._s.at > item.at:
            self._s = self._new(self._fd)
        try:
            self._s.skip(item.at - self._s.at)
            _copy(self._s, item.size, out)
        except (Refused, _Cut):
            raise _changed() from None


class _Single(_Archive):
    def __init__(self, fd, name):
        self._fd, s, why = fd, _Packed(fd), ""
        try:
            while s.at <= _most(name) and s.read(PIECE):
                pass
        except _Cut as e:
            why = e.why
        super().__init__([_Item(name, s.at, None, why, 0)], 0, [])

    def _put(self, item, out):
        try:
            _copy(_Packed(self._fd), item.size, out)
        except (Refused, _Cut):
            raise _changed() from None


def members(path, name):
    end = kinds.ending(name)
    if end == ".zip":
        return _Zip(path)
    fd = os.open(path, os.O_RDONLY | os.O_CLOEXEC)       # until this process ends
    try:
        if end == ".tar":
            return _Tar(fd, _Plain)
        if end.startswith(".t"):
            return _Tar(fd, _Packed)
        return _Single(fd, os.path.basename(name)[:-len(end)])
    except BaseException:
        os.close(fd)
        raise
