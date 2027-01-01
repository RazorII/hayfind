"""unpack.py: reads the parts of a ZIP file (.xlsx, .pptx, .ods, .odp, .pages, .key, .numbers, .zip) as streams.

Python's zipfile isn't used on files that may be hostile: it unpacks a bzip2 or LZMA part whole (319 MB from a file of
474 bytes), doesn't notice parts that share their bytes, and believes the sizes it is told. Here a part is stored or
DEFLATE or it isn't read, and only a piece of it is in memory at a time.

  p = Package(path)       reads the list of parts and refuses the file when the list can't be true. An open file's number
                          does for the path; it stays open, and where it is read next stays as it is
  p.names()               the parts' names, in the list's order, folders left out
  name in p               whether it has this part
  p.open(name)            a Stream: read(n) gives at most n bytes, b"" at the end; also a context manager. There is
                          no way to read a part whole. Several can be open at once
  p.close()               or use the Package in a with statement

Refused is raised for anything wrong with the file, with one word in .why and never a name or text from it:

  "not_zip"    no list of parts at its end: another kind of file, cut short, or bytes behind the end
  "broken"     a structure that breaks off or makes no sense, damaged data, a wrong checksum
  "disagrees"  the list and a part's own header name another part, method, size or checksum
  "overlap"    two parts share bytes, or one reaches into the list
  "twice"      two parts have one name
  "encrypted"  a part wants a password (the file is "locked", not damaged)
  "method"     a part packed in another way than stored or DEFLATE
  "size"       a part is longer or shorter than the list says
  "ratio"      a part of over a megabyte that unpacks to more than a thousand times its size
  "too_many"   more parts than MAX_NAMES, or a list over MAX_LIST bytes
  "too_big"    more than MAX_UNPACKED bytes came out of this file, every read counted, a part read twice too
  "missing"    open() of a part that isn't there

A disk that can't be read raises OSError with its number, which Refused is not: that says nothing about the file.

The list is checked before a part's own header is looked at, and the parts' places before anything in between is read. So
a list of any kind costs no more than its own length and that of the headers. `heed`, when given, is called now and then
while the list is read, and may raise to end it.

A part's length and checksum are proven at its end. A reader that stops earlier has read what the file holds, but not
that it is whole. A file may have gaps between its parts and data descriptors behind them, as honest writers leave them;
a file with anything in front of its first part is refused.

Package(path, archive=True) is for archives, whose list may hold what hayfind doesn't read: an encrypted part, another
method and a name that's there twice stay in entries() and are refused only when opened. Parts after the first MAX_NAMES
aren't listed; `more` counts them.
  p.entries()             every Entry, folders too. None when a second end record says where another list is: a program
                          can go by either, and `more` counts the parts of the one read here
  p.open(entry)           by its Entry, since a name can be there twice

stdlib only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import errno
import os
import re
import struct
import zlib
from array import array
from collections import namedtuple

MAX_NAMES = 20_000
MAX_LIST = 32_000_000               # bytes of the list of parts
MAX_NAME = 4_096                    # bytes of one part's name
MAX_FIELDS = 100                    # extra fields of a part that are looked through for its zip64 field
MAX_UNPACKED = 512_000_000          # bytes out of one Package, over all reads
MAX_RATIO = 1_000
RATIO_FROM = 1_000_000              # a small part may shrink as far as it likes
PIECE = 1 << 16                     # bytes read or unpacked at a time

STORED, DEFLATE = 0, 8
_LOCKED_BITS = 0x1 | 0x40 | 0x2000   # encrypted; strongly encrypted; its header hidden
_LATER = 0x8                        # sizes and checksum stand behind the data
_PATCH = 0x20
_UTF8 = 0x800
_UNIX, _MACOS = 3, 19                # what made the part, for the meaning of its mode
_NOT_PLAIN = re.compile(rb"[\x00-\x1f\x7f-\xff]").search
_FULL2, _FULL4 = 0xFFFF, 0xFFFFFFFF  # "see the zip64 field"

_END = struct.Struct("<4s4H2LH")
_END64 = struct.Struct("<4sQ2H2L4Q")
_LOCATOR = struct.Struct("<4sLQL")
_CENTRAL = struct.Struct("<4s6H3L5H2L")
_LOCAL = struct.Struct("<4s5H3L2H")

Entry = namedtuple("Entry", "name raw utf8 method locked size packed crc start date mode said", defaults=((),))
Entry.__doc__ = """One line of the list. `raw` the name's bytes and `utf8` whether the file says they are UTF-8 (else
`name` is read as cp437, often wrongly in old archives); `date` (year, month, day, hour, minute, second) as written,
unchecked; `mode` the Unix file mode or 0; `start` where its header lies;
`said` of an archive's part the bytes of each second name its Unicode Path fields give, None for one that is hard to
find."""


class Refused(ValueError):
    """The file isn't one this module reads; .why says why in one word."""

    def __init__(self, why):
        super().__init__("not a file hayfind reads: %s" % why)
        self.why = why


class Stream(object):
    """One part's bytes, a piece at a time."""

    def __init__(self, package, entry, start):
        self._package, self._entry = package, entry
        self._at, self._left = start, entry.packed       # what is still packed on the disk
        self._z = zlib.decompressobj(-15) if entry.method == DEFLATE else None
        self._held, self._crc, self._out, self._done = b"", 0, 0, False

    def __enter__(self):
        return self

    def __exit__(self, *_a):
        self.close()

    def close(self):
        self._held, self._done = b"", True

    def _pull(self, most):
        piece = self._package._read(self._at, min(PIECE, most, self._left))
        self._at += len(piece)
        self._left -= len(piece)
        return piece

    def _next(self, most):
        if self._z is None:
            return self._pull(most) if self._left else b""
        while not self._z.eof:
            packed = self._held or (self._pull(PIECE) if self._left else b"")
            try:
                out = self._z.decompress(packed, most)
            except zlib.error:
                raise Refused("broken") from None
            self._held = self._z.unconsumed_tail
            if out:
                return out
            if not packed and not self._z.eof:           # the data ends before the part does
                raise Refused("broken")
        return b""

    def read(self, n=PIECE):
        """At most n bytes, and never more than PIECE; b"" at the part's end."""
        if n is None or n < 0:
            raise ValueError("a part is read in pieces")
        if self._done or n == 0:
            return b""
        out = self._next(min(n, PIECE))
        e = self._entry
        if out:
            self._crc = zlib.crc32(out, self._crc)
            self._out += len(out)
            if self._out > e.size:
                raise Refused("size")
            self._package._count(len(out))
            return out
        if self._out != e.size or self._left or (self._z is not None and self._z.unused_data):
            raise Refused("size")
        if self._crc != e.crc:
            raise Refused("broken")
        self._done = True
        return b""


def noted(unseen, raws):
    """`unseen`, a list, with those of the names, as an archive has them, that child.tells() may say yes to once they
    are read; those that have to be read first are among them. None when it or one of the names is None."""
    if unseen is None or None in raws:
        return None
    for raw in raws:
        end = raw.rstrip(b"/\\.")
        last = end[max(end.rfind(b"/"), end.rfind(b"\\")) + 1:]
        if (last[:1] == b"." and last[1:2] != b"_" or _NOT_PLAIN(last) or
                last.lower() in (b"local state", b"login data", b"profiles.ini", b"key4.db", b"logins.json")):
            unseen.append(raw)
    return unseen


class Package(object):
    def __init__(self, path, archive=False, heed=None):
        self.archive, self.more, self.unpacked, self._heed = archive, 0, 0, heed or (lambda: None)
        self.unseen = []                                 # the names of those `more` counts, as noted() has them
        self._entries, self._by_name, self._two = [], {}, False
        self._fd = os.dup(path) if isinstance(path, int) else os.open(path, os.O_RDONLY | os.O_CLOEXEC)
        try:
            self._size = os.fstat(self._fd).st_size
            self._list()
        except BaseException:
            self.close()
            raise

    def __enter__(self):
        return self

    def __exit__(self, *_a):
        self.close()

    def close(self):
        fd, self._fd = self._fd, None
        if fd is not None:
            os.close(fd)

    def names(self):
        return [e.name for e in self._entries if not e.name.endswith("/")]

    def entries(self):
        return list(self._entries)

    def __contains__(self, name):
        return name in self._by_name

    def open(self, part):
        e = part if isinstance(part, Entry) else self._by_name.get(part)
        if e is None:
            raise Refused("missing")
        if e.locked:
            raise Refused("encrypted")
        if e.method not in (STORED, DEFLATE):
            raise Refused("method")
        if e.size > RATIO_FROM and e.size > MAX_RATIO * e.packed:
            raise Refused("ratio")
        return Stream(self, e, self._header(e.start)[-1])

    # -------------------------------------------------------------- the file's structures

    def _count(self, n):
        self.unpacked += n
        if self.unpacked > MAX_UNPACKED:
            raise Refused("too_big")

    def _read(self, at, n):
        """Exactly n bytes at a place in the file."""
        if at < 0 or at + n > self._size:
            raise Refused("broken")
        out = os.pread(self._fd, n, at)
        while len(out) < n:
            more = os.pread(self._fd, n - len(out), at + len(out))
            if not more:
                raise OSError(errno.EIO, "the file grew shorter while it was read")
            out += more
        return out

    def _end(self):
        """(where the list starts, where it ends, how many parts it says it has)."""
        n = min(self._size, _END.size + _FULL2)
        tail, i = self._read(self._size - n, n), n
        while True:
            i = tail.rfind(b"PK\5\6", 0, i)
            if i < 0:
                raise Refused("not_zip")
            if i + _END.size <= n:
                _sig, disk, first, here, count, length, start, comment = _END.unpack_from(tail, i)
                if i + _END.size + comment == n:         # its comment ends with the file
                    break
            i += 3                                       # another one may start before
        self._two = self._another_end(tail, i)
        at = self._size - n + i
        locator = self._read(at - _LOCATOR.size, _LOCATOR.size) if at >= _LOCATOR.size else b""
        if locator[:4] == b"PK\6\7":
            _sig, disk64, where, disks = _LOCATOR.unpack(locator)
            end = at - _LOCATOR.size
            if disk64 or disks > 1 or where + _END64.size > end:
                raise Refused("broken")
            sig, rest, _by, _need, disk_, first_, here_, count_, length_, start_ = _END64.unpack(
                self._read(where, _END64.size))
            if sig != b"PK\6\6" or where + 12 + rest != end:
                raise Refused("broken")
            for old, new, full in ((disk, disk_, _FULL2), (first, first_, _FULL2), (here, here_, _FULL2),
                                   (count, count_, _FULL2), (length, length_, _FULL4), (start, start_, _FULL4)):
                if old != new and old != full:
                    raise Refused("disagrees")
            disk, first, here, count, length, start, at = disk_, first_, here_, count_, length_, start_, where
        elif _FULL2 in (disk, first) or _FULL4 in (length, start):
            raise Refused("broken")
        if disk or first or here != count or start + length != at:
            raise Refused("broken")                      # in several files, or something in front of the first part
        return start, at, count

    @staticmethod
    def _another_end(tail, at):
        """Whether `tail` has another end record than the one at `at`: in its comment, or in front with a comment that
        goes to the file's end too."""
        i = tail.rfind(b"PK\5\6")
        while i >= 0:
            if i > at and i + _END.size <= len(tail):
                return True
            if i < at and i + _END.size + _END.unpack_from(tail, i)[-1] == len(tail):
                return True
            i = tail.rfind(b"PK\5\6", 0, i + 3)
        return False

    def _list(self):
        start, end, count = self._end()
        if end - start > MAX_LIST or count > MAX_NAMES and not self.archive:
            raise Refused("too_many")
        held, first, at = b"", start, start              # `held` is a piece of the list, from `first` on

        def take(n):
            nonlocal held, first, at
            if at + n > end:
                raise Refused("broken")
            if at + n > first + len(held):
                held, first = self._read(at, min(max(PIECE, n), end - at)), at
            at += n
            return held[at - n - first:at - first]

        starts, lengths, kept_flags = array("Q"), array("Q"), array("H")
        for i in range(count):
            if not i % 256:
                self._heed()
            head = _CENTRAL.unpack(take(_CENTRAL.size))
            (sig, by, _need, flags, method, clock, day, crc, packed, size, name_n, extra_n, note_n, disk, _inner, attr,
             where) = head
            if sig != b"PK\1\2" or not 0 < name_n <= MAX_NAME:
                raise Refused("broken")
            raw, extra = take(name_n), take(extra_n)
            take(note_n)
            size, packed, where = _wide(extra, (size, packed, where))
            if disk not in (0, _FULL2) or b"\0" in raw:
                raise Refused("broken")
            e = Entry(self._name(raw, bool(flags & _UTF8)), raw, bool(flags & _UTF8),
                      method if not flags & _PATCH else -1, bool(flags & _LOCKED_BITS), size, packed, crc, where,
                      (1980 + (day >> 9), day >> 5 & 15, day & 31, clock >> 11, clock >> 5 & 63, 2 * (clock & 31)),
                      attr >> 16 if by >> 8 in (_UNIX, _MACOS) else 0, _second_names(extra) if self.archive else ())
            if e.locked and not self.archive:
                raise Refused("encrypted")
            if e.method not in (STORED, DEFLATE) and not self.archive:
                raise Refused("method")
            if e.method == STORED and not e.locked and size != packed:
                raise Refused("size")
            if where + _LOCAL.size > self._size:
                raise Refused("broken")
            if where + _LOCAL.size + name_n + packed > start:
                raise Refused("overlap")
            starts.append(where)
            lengths.append(packed)
            if i >= MAX_NAMES:
                self.more += 1
                self.unseen = noted(self.unseen, (raw,) + e.said)
                continue
            if e.name in self._by_name and not self.archive:
                raise Refused("twice")
            self._entries.append(e)
            kept_flags.append(flags)
            if not e.name.endswith("/"):
                self._by_name.setdefault(e.name, e)
        if at != end or count and min(starts):           # more in the list, or something in front of the first part
            raise Refused("broken")
        order = sorted(range(count), key=starts.__getitem__)
        for n, i in enumerate(order):
            if not n % 256:
                self._heed()
            head = self._header(starts[i])
            behind = starts[order[n + 1]] if n + 1 < count else start
            if head[-1] + lengths[i] > behind:           # so all headers together are no longer than the file
                raise Refused("overlap")
            if i < len(self._entries):
                said = self._same(self._entries[i], kept_flags[i], head)
                if said:
                    self._entries[i] = self._entries[i]._replace(said=self._entries[i].said + said)
        if self._two and self.archive:
            self.more += len(self._entries)
            self._entries, self._by_name, self.unseen = [], {}, None

    def _name(self, raw, utf8):
        try:
            return raw.decode("utf-8" if utf8 else "cp437")
        except UnicodeDecodeError:
            if not self.archive:
                raise Refused("broken") from None
            return raw.decode("utf-8", "replace")

    def _header(self, at):
        """(flags, method, checksum, packed, size, where its name is, how long, where its data starts) of a part's own
        header."""
        sig, _need, own, method, _clock, _day, crc, packed, size, name_n, extra_n = _LOCAL.unpack(
            self._read(at, _LOCAL.size))
        if sig != b"PK\3\4":
            raise Refused("broken")
        at += _LOCAL.size
        return own, method, crc, packed, size, at, name_n, at + name_n + extra_n

    def _same(self, e, flags, head):
        """Holds a part's own header against its line in the list. An archive's second names in it."""
        own, method, crc, packed, size, at, name_n, data = head
        rest = self._read(at, data - at)
        size, packed = _wide(rest[name_n:], (size, packed))
        said, true = (crc, packed, size), (e.crc, e.packed, e.size)
        if own & _LATER:                                 # each may be left at nothing until behind the data
            same = all(s in (0, t) for s, t in zip(said, true))
        else:
            same = said == true
        if (rest[:name_n] != e.raw or not same or (own ^ flags) & (_LOCKED_BITS | _PATCH)
                or method != e.method and not flags & _PATCH):
            raise Refused("disagrees")
        return _second_names(rest[name_n:]) if self.archive else ()


def _second_names(extra):
    """The names in the Unicode Path fields of `extra`, whatever checksum stands beside them."""
    if b"\x75\x70" not in extra:
        return ()
    out, at = [], 0
    for _field in range(MAX_FIELDS):
        if at + 4 > len(extra):
            return tuple(out)
        tag, n = struct.unpack_from("<2H", extra, at)
        if tag == 0x7075 and n > 5:
            out.append(extra[at + 9:at + 4 + n])
        at += 4 + n
    return (None,)


def _wide(extra, values):
    """The values with each that is full (0xFFFFFFFF) taken from the zip64 field of `extra`, where they stand in
    order."""
    if _FULL4 not in values:
        return values
    at = 0
    for _field in range(MAX_FIELDS):
        if at + 4 > len(extra):
            break
        tag, n = struct.unpack_from("<2H", extra, at)
        if tag == 1:
            field, out = extra[at + 4:at + 4 + n], []
            for v in values:
                if v == _FULL4:
                    if len(field) < 8:
                        raise Refused("broken")
                    v, field = struct.unpack_from("<Q", field)[0], field[8:]
                out.append(v)
            return tuple(out)
        at += 4 + n
    raise Refused("broken")
