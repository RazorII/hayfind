"""saved.py: a mail Apple Mail saved (.emlx) and a page Safari saved (.webarchive), in a reader's own process.

  text(path)    child.Text, by the ending of `path`: a mail as mail.py makes it of an .eml file, a page as page.py does of
                an .html one

.emlx     a line with the message's length in bytes, the message, and a property list with Mail's own marks and dates,
          which is no part of the text. The length counts when the file bears it out: that list is where the message
          ends, or nothing but white space is there and the message doesn't itself end in such a list. Any other, or
          none at all, counts for nothing: the message then goes from the first line that can be a header to the last
          property list in the file. One that has no such line is Refused. A .partial.emlx is the same without its
          attachments, which aren't read anyway
.webarchive
          a property list, binary or XML, whose WebMainResource is the page: its bytes, their type and their charset. A
          page (TYPES) goes through page.py, read in the charset the list names, else as UTF-8; plain text is the text.
          Anything else, a picture or a PDF, is Refused. Pictures, scripts, styles, frames and the page's address are
          passed by. Of a binary list only the main resource is looked up, so what else is in it, how deep, how much or
          in which circles, costs nothing. An XML one is read as far as the end of the main resource, by xml_parts with
          its limits; Apple's DOCTYPE may stand in it, one that declares anything may not. A page over MOST bytes is
          Refused in either

Refused: the file goes by its name alone. stdlib only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import binascii
import os
import re

from hayfind import cuts
from hayfind.readers import child, decode, mail, page
from hayfind.readers.unpack import Refused
from hayfind.readers.xml_parts import END, START, TEXT, events

RULES = "1"                         # raise it when the text of either changes; a mail's also follows files.EML_RULES
TYPES = ("text/html", "application/xhtml+xml")
PLAIN = "text/plain"
MOST = 25_000_000                   # bytes of a page that are read; a longer one is Refused
MOST_KEYS = 1_000                   # of the list's own, and of the main resource's
MOST_NAME = 200                     # characters of a key, a type or a charset

# ------------------------------------------------------------------ a mail

_LENGTH = re.compile(rb"[ \t]*([0-9]{1,18})[ \t]*\r?\n")
_HEADER = re.compile(rb"(?:From |[!-9;-~]{1,200}[ \t]*:)")
_LIST = re.compile(rb"\s{0,20}(?:<\?xml\b|<!DOCTYPE plist\b|<plist\b|bplist00)")
_BEFORE = re.compile(rb"(?:<\?xml\b[^<>]{0,200}>\s{0,20})?(?:<!DOCTYPE plist\b[^<>]{0,300}>\s{0,20})?\Z")


def message(data):
    """The mail in an .emlx file's bytes."""
    m = _LENGTH.match(data)
    if m:
        end = m.end() + int(m.group(1))
        if end <= len(data) and data[m.end():end].strip() and (
                _LIST.match(data, end) or not data[end:].strip() and _goes_on(data[m.end():end])):
            return data[m.end():end]
    start = 0
    if not _HEADER.match(data):
        start = data.find(b"\n") + 1
        if not start or not _HEADER.match(data, start):
            raise Refused("missing")
    return data[start:_list_at(data)]


def _list_at(data):
    """Where the last property list begins, the end of `data` when it has none."""
    for tag in (b"<plist", b"<!DOCTYPE plist", b"bplist00"):
        at = data.rfind(tag)
        if at >= 0:
            head = data[max(0, at - 1000):at]
            return at - len(head) + _BEFORE.search(head).start()
    return len(data)


def _goes_on(raw):
    """Whether these bytes don't end in a property list, whole or cut short."""
    last = raw[_list_at(raw):]
    return not last or b"</plist>" in last and bool(last.rpartition(b"</plist>")[2].strip())


# ------------------------------------------------------------------ a page


class _Binary(object):
    """The few things of a binary property list that are asked for: (what, value) for a string ("string", text) or bytes
    ("data", bytes), {key: number} for a dictionary."""

    def __init__(self, f):
        self.f, size = f, os.fstat(f.fileno()).st_size
        tail = self._at(size - 32, 32) if size >= 40 else b""
        if not tail:
            raise Refused("broken")
        self.wide, self.ref = tail[6], tail[7]
        self.count, self.top, self.table = (int.from_bytes(tail[i:i + 8], "big") for i in (8, 16, 24))
        if not (1 <= self.wide <= 8 and 1 <= self.ref <= 8 and 8 <= self.table
                and self.table + self.count * self.wide <= size - 32):
            raise Refused("broken")

    def _at(self, at, n):
        self.f.seek(at)
        got = self.f.read(n)
        if len(got) != n:
            raise Refused("broken")
        return got

    def _open(self, no):
        """(kind, how many, where they begin) of an object."""
        if no >= self.count:
            raise Refused("broken")
        at = int.from_bytes(self._at(self.table + no * self.wide, self.wide), "big")
        if not 8 <= at < self.table:
            raise Refused("broken")
        mark = self._at(at, 1)[0]
        kind, n, at = mark >> 4, mark & 15, at + 1
        if n == 15 and kind in (4, 5, 6, 7, 13):         # the count is a number of its own
            mark = self._at(at, 1)[0]
            if mark >> 4 != 1 or mark & 15 > 3:
                raise Refused("broken")
            wide = 1 << (mark & 15)
            n, at = int.from_bytes(self._at(at + 1, wide), "big"), at + 1 + wide
        return kind, n, at

    def get(self, no):
        kind, n, at = self._open(no)
        if kind == 4:
            if n > MOST:
                raise Refused("too_big")
            return "data", self._at(at, n)
        if kind in (5, 6, 7) and n <= MOST_NAME:
            return "string", self._at(at, n * (2 if kind == 6 else 1)).decode(
                {5: "ascii", 6: "utf-16-be", 7: "utf-8"}[kind], "replace")
        return None, None

    def dictionary(self, no):
        kind, n, at = self._open(no)
        if kind != 13:
            raise Refused("missing")
        if n > MOST_KEYS:
            raise Refused("too_many")
        refs = self._at(at, 2 * n * self.ref)
        refs = [int.from_bytes(refs[i:i + self.ref], "big") for i in range(0, len(refs), self.ref)]
        out = {}
        for k, v in zip(refs[:n], refs[n:]):
            if self._open(k)[0] in (5, 6, 7):
                out.setdefault(self.get(k)[1], v)
        return out


_MAIN, _BYTES, _TYPE, _CHARSET = "WebMainResource", "WebResourceData", "WebResourceMIMEType", "WebResourceTextEncodingName"


def _of_binary(f):
    b = _Binary(f)
    main = b.dictionary(b.top).get(_MAIN)
    if main is None:
        raise Refused("missing")
    main = b.dictionary(main)
    return {k: b.get(main[k]) for k in (_TYPE, _CHARSET, _BYTES) if k in main}


class _Pieces(object):
    def __init__(self, f):
        self.f = f

    def read(self):
        return self.f.read(1 << 16)


def _of_xml(f):
    at, text, whole, whose, key, out = [], "", True, None, None, {}
    for what, name, value in events(_Pieces(f), doctype="plist", most=2 * MOST):      # base64 and its line breaks
        if what == TEXT:
            text, whole = name, value
            continue
        if what == START:
            at.append(name)
        elif at[:2] == ["plist", "dict"]:
            if at[2:] == ["key"]:
                whose = text
            elif whose == _MAIN and at[2:] == ["dict"]:
                return out
            elif whose == _MAIN and at[2:] == ["dict", "key"]:
                key = text
            elif at[2:-1] == ["dict"] and key in (_TYPE, _CHARSET, _BYTES):
                out.setdefault(key, (name, _bytes(text, whole) if name == "data" else text[:MOST_NAME]))
        if what == END:
            at.pop()
        text, whole = "", True
    raise Refused("missing")


def _bytes(text, whole):
    """The bytes a <data> holds."""
    try:
        text = text.encode("ascii").translate(None, b" \t\r\n")
        out = binascii.a2b_base64(text[:len(text) // 4 * 4])
    except (binascii.Error, ValueError):
        raise Refused("broken") from None
    if not whole or len(out) > MOST:
        raise Refused("too_big")
    return out


def _archive(path):
    with open(path, "rb") as f:
        binary = f.read(6) == b"bplist"
        f.seek(0)
        got = (_of_binary if binary else _of_xml)(f)
    said = {k: v for k, (what, v) in got.items() if what == ("data" if k == _BYTES else "string")}
    kind = said.get(_TYPE, "").split(";")[0].strip().lower()
    if _BYTES not in said or kind not in TYPES + (PLAIN,):
        raise Refused("missing")
    text = decode.decode_text(said[_BYTES], said.get(_CHARSET)).replace("\r\n", "\n").replace("\r", "\n")
    return child.Text(cuts.text(text, child.MAX_TEXT)) if kind == PLAIN else page.of(text)

# ------------------------------------------------------------------ either


def text(path):
    return _archive(path) if path.lower().endswith(".webarchive") else mail.of(path, message)
