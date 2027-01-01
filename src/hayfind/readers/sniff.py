"""sniff.py: what a file holds, by its first bytes and its structure, never by its name.

  word(path)            (content, why) for a file with a Word ending (.doc .docx .odt .rtf), before textutil gets it
  takes(kind, path)     why for a file of a kind in kinds.KINDS, before its reader gets it

`why` is None for a file that may be read, or the flag its record gets, and then its name is all that is kept:
  "locked"      it wants a password
  "unreadable"  it is something else than it may be, or nothing hayfind knows

Under a Word ending these pass, with their `content`: ZIP (.docx, .odt), OLE (old Word), RTF, and TEXT, HTML and XML, since
a letter saved as plain text or as a web page often has one. Refused are a property list, binary or XML, a locked file, an
old container without a Word document, another known format, and bytes that are no text. A ZIP that is damaged passes, and
so does an empty file: textutil gives its text or nothing, never bytes of it. A ZIP whose XML unpacks to over a thousand
times its size doesn't.

A text may have a few control bytes: old DOS programs left some, a printout strikes letters over with backspaces, and some
files are filled up with zeros. Up to one byte in CONTROL counts as a text; compressed data has one in ten. Up to one in
FIELDS does when all else is UTF-8: words parted by zeros, or an old program's marks around bold ones. UTF-16 without its
mark is known by its zeros, which stand at every other place.

It runs in the main process, on a staged copy, so it takes nothing apart: it reads the first HEAD bytes, a ZIP's list of
parts (unpack.py), an old container's list of streams, and the first bytes of an OpenDocument file's manifest. An OSError
is the disk's, and says nothing about the file. Every pattern here is matched in a time that grows with the length of the
text and no faster, whatever it holds: nothing can end a match that has begun.

stdlib only; runs on /usr/bin/python3 3.9. Nothing here loads common, the guard or the profile: runner.py puts its own
question into `heed`, which is asked where a file can make this long, and may raise to end it.
"""
from __future__ import annotations

import codecs
import os
import re
import stat
import struct

from hayfind.readers import kinds as K
from hayfind.readers import unpack

HEAD = 1 << 16
PROLOG = 1 << 20                    # an XML file's root element comes before this, or it isn't read
MANIFEST = 1 << 20
MAX_STREAMS = 40_000                # entries of an old container's list that are looked at
CONTROL, FIELDS = 25, 5
heed = None

ZIP, OLE, RTF, HTML, XML, TEXT = "zip", "ole", "rtf", "html", "xml", "text"
PLIST, TAR, PACKED, OTHER, EMPTY = "plist", "tar", "packed", "other", "empty"
LOCKED, UNREADABLE = "locked", "unreadable"

_OLE = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
_KNOWN = ((b"PK\3\4", ZIP), (b"PK\5\6", ZIP), (_OLE, OLE), (b"{\\rt", RTF), (b"bplist", PLIST), (b"\x1f\x8b", PACKED),
          (b"BZh", PACKED), (b"\xfd7zXZ\0", PACKED), (b"%PDF-", OTHER), (b"%!PS", OTHER), (b"SQLite format 3\0", OTHER),
          (b"\x89PNG\r\n", OTHER), (b"\xff\xd8\xff", OTHER), (b"GIF87a", OTHER), (b"GIF89a", OTHER))
# TIFF, RIFF (sound and film; its size stands before the kind) and BMP: words may begin like each, but for the zeros.
_MEDIA = re.compile(rb"II[*+]\0|MM\0[*+]|RIFF.{3}[\0-\x08\x0e-\x1f][A-Z]{3}[A-Z ]|BM.{4}\0{4}", re.S)
_CONTROL = bytes([*range(8), *range(0x0e, 0x1a), *range(0x1c, 0x20)])       # not the backspace
_FILLED, _ZEROS = re.compile(rb"\0{8,}"), re.compile(rb"\0+")
_BOMS = ((b"\xef\xbb\xbf", "utf-8"), (b"\xff\xfe\0\0", "utf-32-le"), (b"\0\0\xfe\xff", "utf-32-be"),
         (b"\xff\xfe", "utf-16-le"), (b"\xfe\xff", "utf-16-be"))
_SKIP = re.compile(r"\s+|<\?.*?\?>|<!--.*?-->", re.S)
# The (?!...) holds the name to its whole length: tried at each shorter one too, a long name took hours.
_DOCTYPE = re.compile(r"<!DOCTYPE\s+([^\s>\[]+)(?![^\s>\[])[^>\[]*(?:\[.*?\]\s*)?>", re.I | re.S)
_ELEMENT = re.compile(r"<([^\s<>/!?]+)")


def _read(path, n, at=0):
    """Up to n bytes of a plain file; a link isn't followed."""
    fd = os.open(path, os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise OSError("not a plain file")
        out = b""
        while len(out) < n:
            more = os.pread(fd, n - len(out), at + len(out))
            if not more:
                break
            out += more
        return out
    finally:
        os.close(fd)


def _markup(path, code):
    """HTML, XML or PLIST for a file that begins with "<" as text."""
    data = _read(path, PROLOG)
    text = data.decode(code, "replace").lstrip("\ufeff\0")
    xml, at, names = text.lstrip().startswith("<?xml"), 0, []
    for what in (_DOCTYPE, _ELEMENT):
        while True:
            m = _SKIP.match(text, at)
            if not m:
                break
            at = m.end()
        m = what.match(text, at)
        if m:
            at = m.end()
            names.append(m.group(1).split(":")[-1].lower())
    if "plist" in names:
        return PLIST
    if xml and not m:                                    # no root element: words, or "<![if", as web pages have it
        rest = text[at:at + 9].lower()
        cut = len(data) == PROLOG and (len(rest) < 9 or rest.startswith(("<?", "<!--", "<!doctype")))
        if cut or "plist" in text.lower():               # what comes next is out of sight, or it is there after all
            return PLIST
    return XML if xml and "html" not in names else HTML


def _controls(data):
    return len(data) - len(data.translate(None, _CONTROL))


def _no_text(data, fields):
    """Whether these bytes hold more control bytes than a text does. A long run of zeros is one. `fields`: it may be one
    in fields, too, where each run is one."""
    held = _FILLED.sub(b"\0", data)
    if _controls(held) <= max(1, len(held) // CONTROL):
        return False
    held = _ZEROS.sub(b"\0", data)
    if not fields or _controls(held) > len(held) // FIELDS:
        return True
    try:
        codecs.getincrementaldecoder("utf-8")().decode(held)         # it may be cut in the middle of a letter
        return False
    except UnicodeDecodeError:
        return True


def _unmarked(head):
    """"utf-16-le" or "utf-16-be" for UTF-16 without its mark in a language of Latin letters, else None."""
    head = head[:4096].rstrip(b"\0")
    low, high = head[::2].count(0), head[1::2].count(0)
    if len(head) < 4 or min(low, high) * 20 > len(head) or max(low, high) * 3 < len(head):
        return None
    return "utf-16-le" if high > low else "utf-16-be"


def look(path, mail=False):
    """What a plain file holds: ZIP, OLE, RTF, PLIST, PACKED, TAR, HTML, XML, TEXT, OTHER or EMPTY. Behind a `mail` a
    binary property list may stand; in a file longer than HEAD its few zeros don't count."""
    head = _read(path, HEAD)
    if mail and len(head) < HEAD and head.rfind(b"bplist00") > 0 and head[-32:-27] == bytes(5):      # how one ends
        head = head[:head.rfind(b"bplist00")]
    if not head:
        return EMPTY
    for magic, content in _KNOWN:
        if head.startswith(magic):
            return content
    if _MEDIA.match(head):
        return OTHER
    if head[257:262] == b"ustar":
        return TAR
    code = next((c for b, c in _BOMS if head.startswith(b)), None)
    if code is None:
        code = _unmarked(head) or "utf-8"
    start = head if code == "utf-8" else head.decode(code, "replace").encode("utf-8", "replace")
    start = start[3 if start.startswith(b"\xef\xbb\xbf") else 0:]
    markup = start.lstrip(b"\0 \t\r\n\f\v").startswith(b"<")
    if _no_text(start, not markup):
        return OTHER
    return _markup(path, code) if markup else TEXT


# ------------------------------------------------------------------ an old container (.doc, .xls, .ppt, .msg)


_LAST = 0xFFFFFFFE                  # "the last sector of this stream"


class _Bad(ValueError):
    pass


def streams(path):
    """{name: (first sector, size)} of an old container's streams and folders, as far as its list can be followed, with
    its sector size; _Bad when it can't be read at all."""
    fd = os.open(path, os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW)
    try:
        head = os.pread(fd, 512, 0)
        if len(head) < 512 or not head.startswith(_OLE):
            raise _Bad("header")
        shift, = struct.unpack_from("<H", head, 30)
        if shift not in (9, 12):
            raise _Bad("sector size")
        size, per = 1 << shift, 1 << (shift - 2)
        first, = struct.unpack_from("<L", head, 48)
        more, = struct.unpack_from("<L", head, 68)
        tables = list(struct.unpack_from("<109L", head, 76))

        def sector(n):
            data = os.pread(fd, size, (n + 1) << shift)
            if n > 0xFFFFFFFA or len(data) < 128:
                raise _Bad("sector")
            return data.ljust(size, b"\xff")             # the last one may be short

        held = {}

        def after(n):
            nonlocal more
            i = n // per
            while i >= len(tables):                      # where the sector table goes on: each step makes it longer
                if more > 0xFFFFFFFA or len(tables) > 1 << 21:
                    raise _Bad("table")
                part = struct.unpack("<%dL" % per, sector(more))
                tables.extend(part[:-1])
                more = part[-1]
            if i not in held:
                if len(held) > 64:
                    held.clear()
                held[i] = struct.unpack("<%dL" % per, sector(tables[i]))
            return held[i][n % per]

        out, seen, at = {}, 0, first
        while at != _LAST:
            if heed and not seen % 512:
                heed()
            data = sector(at)
            for i in range(0, size, 128):
                n, kind = struct.unpack_from("<HB", data, i + 64)
                if kind in (1, 2) and 2 <= n <= 64 and not n % 2:
                    name = data[i:i + n - 2].decode("utf-16-le", "replace")
                    out.setdefault(name, struct.unpack_from("<LL", data, i + 116))
            seen += size // 128
            if seen > MAX_STREAMS:
                break
            try:
                at = after(at)
                if at != _LAST:
                    sector(at)
            except _Bad:                                 # textutil itself writes files whose table is a page too short:
                break                                    # what the list has named so far stands
        return out, size
    finally:
        os.close(fd)


def _old(path, want=()):
    """None, "locked" or "unreadable" for an old container; `want`: one of these streams has to be there."""
    try:
        there, size = streams(path)
    except _Bad:
        return UNREADABLE
    if "EncryptedPackage" in there:
        return LOCKED
    if want and not any(w in there for w in want):
        return UNREADABLE
    if "WordDocument" in there and want:                 # a password of the old kind is a mark in Word's own header
        first, length = there["WordDocument"]
        head = _read(path, 12, (first + 1) * size) if length >= 4096 else b""
        if len(head) == 12 and head[:2] == b"\xec\xa5" and head[11] & 1:
            return LOCKED
    return None

# ------------------------------------------------------------------ a ZIP


def _zip(path, strict):
    """None, "locked" or "unreadable" for a ZIP: a document of ours when `strict`, else one textutil reads."""
    try:
        with unpack.Package(path, heed=heed) as p:
            for e in p.entries():
                if (e.name.lower().endswith((".xml", ".rels")) and e.size > unpack.RATIO_FROM
                        and e.size > unpack.MAX_RATIO * e.packed):
                    return UNREADABLE
            if "META-INF/manifest.xml" in p and _names_a_key(p):
                return LOCKED
    except unpack.Refused as e:
        if e.why == "encrypted":
            return LOCKED
        return UNREADABLE if strict else None
    return None


def _names_a_key(p):
    """Whether an OpenDocument file's manifest says that its parts are encrypted."""
    held, left = b"", MANIFEST
    with p.open("META-INF/manifest.xml") as s:
        while left > 0:
            piece = s.read()
            if not piece:
                return False
            left -= len(piece)
            held = held[-32:] + piece
            if b"encryption-data" in held:
                return True
    return False

# ------------------------------------------------------------------ the two questions


def word(path):
    content = look(path)
    if content == ZIP:
        return content, _zip(path, False)
    if content == OLE:
        return content, _old(path, ("WordDocument",))
    return content, None if content in (RTF, HTML, XML, TEXT, EMPTY) else UNREADABLE


_FITS = {K.ZIP: (ZIP,), K.OLE: (OLE,), K.PLIST: (PLIST,), K.TEXT: (TEXT, HTML, XML, EMPTY),
         K.MAIL: (TEXT,), K.TAR: (TAR,), K.PACKED: (PACKED,)}


def takes(kind, path):
    """None when the file at `path` holds what `kind` (a kinds.Kind) may hold, else "locked" or "unreadable". A folder
    fits a kind that can be a package."""
    if stat.S_ISDIR(os.lstat(path).st_mode):
        return None if K.PACKAGE in kind.container else UNREADABLE
    content = look(path, K.MAIL in kind.container)
    if content == OLE and _old(path) == LOCKED:
        return LOCKED                                    # a locked .xlsx or .pptx is an old container
    if not any(content in _FITS.get(c, ()) for c in kind.container):
        return UNREADABLE
    if content == ZIP and kind.kind != K.ARCHIVE:
        return _zip(path, True)
    return _old(path) if content == OLE else None
