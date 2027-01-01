"""xml_parts.py: reads the XML parts of a package (.xlsx, .pptx, .ods, .odp) as a stream of tags and text.

  with package.open(name) as stream:
      for what, name, value in events(stream): ...

    START  name, {attribute: value}
    END    name, None
    TEXT   the text between two tags, in one piece; value is True when it is all there, False when it went over MAX_TEXT
           characters, or over events(stream, most=N), and the rest was left out

A reader keeps what it needs, and may stop in the middle: no part is ever held, and there is no tree.

  relations(package, part)   {id: Relation(kind, part)}: what a part of an OOXML package points to, "" for the package
                             itself, whose "officeDocument" is the main part. `kind` is the last word of the type
                             ("worksheet", "slide", "notesSlide"), the same in both sorts of OOXML. Anything outside the
                             file, and any part that isn't in it, is left out

Names come as "x:row": the short name from SPACES and the name in it, whatever prefix the file has, and the same for
strict and transitional OOXML. A name without a namespace has no colon, as most attributes in OOXML do ("r", "s", "t").
"?:" stands in front of a name from any other namespace.

mc:AlternateContent holds one thing in several versions: the first is given, as if it stood there alone, and the others
are left out with all that is in them.

unpack.Refused is raised for anything wrong with a part, with one of unpack's words or one of these in .why:

  "xml"       not well-formed, or it ends too early
  "doctype"   it has a DOCTYPE; the parser gets nothing behind its first words, so no entity is declared or expanded.
              events(stream, doctype="plist") lets one of that name pass that declares nothing itself; what it points
              to is never looked for
  "encoding"  it says another encoding than UTF-8 or UTF-16
  "deep"      over MAX_DEPTH tags inside each other
  "too_many"  over MAX_ELEMENTS elements, MAX_ATTRIBUTES attributes in one, or MAX_WORDS different names, or over
              MAX_RELATIONS relations
  "too_long"  a tag or comment over MAX_TOKEN bytes, over MAX_PROLOG bytes up to the end of the first tag, or a
              name, a prefix or the address of a namespace over MAX_NAME characters

What was given before was in the file, so a reader may keep it, marked as cut; up to the last 64 KB before the fault are
lost with it. An OSError from the disk stays one.

stdlib only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import posixpath
import urllib.parse
from collections import namedtuple
from xml.parsers import expat

from hayfind import cuts
from hayfind.readers.child import MAX_TEXT
from hayfind.readers.unpack import Refused

MAX_DEPTH = 256
MAX_ELEMENTS = 20_000_000           # of one part
MAX_ATTRIBUTES = 1_000
MAX_WORDS = 10_000                  # different names of tags, attributes and prefixes: the parser keeps every one
MAX_TOKEN = 1_000_000               # a tag or comment that isn't at its end is gone over again with every piece
MAX_PROLOG = 20_000                 # read byte by byte, see _feed
MAX_NAME = 500                      # of a name, a prefix or a namespace's address: copied for every tag, or kept
MAX_RELATIONS = 20_000

START, END, TEXT = "start", "end", "text"

_OOXML = {"x": ("spreadsheetml/2006/main", "spreadsheetml/main"),
          "p": ("presentationml/2006/main", "presentationml/main"),
          "a": ("drawingml/2006/main", "drawingml/main"),
          "r": ("officeDocument/2006/relationships", "officeDocument/relationships"),
          "rels": ("package/2006/relationships", None),
          "cp": ("package/2006/metadata/core-properties", None),
          "mc": ("markup-compatibility/2006", None)}
_ODF = {"office": "office", "table": "table", "text": "text", "draw": "drawing", "presentation": "presentation",
        "style": "style", "number": "datastyle", "manifest": "manifest"}
SPACES = {"http://www.w3.org/XML/1998/namespace": "xml", "http://purl.org/dc/elements/1.1/": "dc",
          "http://www.w3.org/1999/xlink": "xlink"}
for _short, (_transitional, _strict) in _OOXML.items():
    SPACES["http://schemas.openxmlformats.org/" + _transitional] = _short
    if _strict:
        SPACES["http://purl.oclc.org/ooxml/" + _strict] = _short
SPACES.update(("urn:oasis:names:tc:opendocument:xmlns:%s:1.0" % _long, _short) for _short, _long in _ODF.items())

Relation = namedtuple("Relation", "kind part")


class _Names(dict):
    """The parser's "address name" -> the short name."""

    def __missing__(self, full):
        if len(self) >= MAX_WORDS:
            raise Refused("too_many")
        address, _, name = full.rpartition(" ")
        if len(name) > MAX_NAME:
            raise Refused("too_long")
        short = self[full] = name if not address else SPACES.get(address, "?") + ":" + name
        return short


class _Reader(object):
    """The parser's callbacks: they fill `out`, which events() empties after every piece."""

    def __init__(self, doctype=None, most=None):
        self._allowed, self._most = doctype, most or MAX_TEXT
        self.out, self.started, self.names, self.prefixes = [], False, _Names(), set()
        self._text, self._chars = [], 0
        self._depth = self._count = 0
        self._skip = 0                                   # the depth of the version that is being left out
        self._versions = []                              # [depth of an mc:AlternateContent, whether one was given]
        p = self.parser = expat.ParserCreate(namespace_separator=" ")
        p.buffer_text = True
        if hasattr(p, "SetReparseDeferralEnabled"):      # newer parsers wait with a long tag, and MAX_TOKEN is enough
            p.SetReparseDeferralEnabled(False)
        p.StartElementHandler, p.EndElementHandler, p.CharacterDataHandler = self._start, self._end, self._chardata
        p.StartDoctypeDeclHandler, p.XmlDeclHandler = self._doctype, self._declared
        p.StartNamespaceDeclHandler = self._namespace

    def _doctype(self, name, _system, _public, declares):
        if name != self._allowed or declares:
            raise Refused("doctype")

    def _declared(self, _version, encoding, _standalone):
        if encoding is not None and encoding.lower() not in ("utf-8", "utf-16", "utf-16le", "utf-16be"):
            raise Refused("encoding")

    def _namespace(self, prefix, address):
        self.prefixes.add(prefix)
        if len(self.prefixes) > MAX_WORDS:
            raise Refused("too_many")
        if max(len(prefix or ""), len(address or "")) > MAX_NAME:
            raise Refused("too_long")

    def _flush(self):
        text, whole = "".join(self._text), self._chars <= self._most
        self.out.append((TEXT, text if whole else cuts.ended(text), whole))
        self._text, self._chars = [], 0

    def _start(self, full, attributes):
        self.started = True
        self._depth += 1
        self._count += 1
        if self._depth > MAX_DEPTH:
            raise Refused("deep")
        if self._count > MAX_ELEMENTS or len(attributes) > MAX_ATTRIBUTES:
            raise Refused("too_many")
        names = self.names
        name, given = names[full], {names[k]: v for k, v in attributes.items()}
        if self._skip:
            return
        if name == "mc:AlternateContent":
            self._versions.append([self._depth, False])
            return
        if self._versions and self._depth == self._versions[-1][0] + 1:
            if self._versions[-1][1]:
                self._skip = self._depth
            self._versions[-1][1] = True
            return
        if self._text:
            self._flush()
        self.out.append((START, name, given))

    def _end(self, full):
        depth = self._depth
        self._depth -= 1
        if self._skip:
            if depth == self._skip:
                self._skip = 0
            return
        if self._versions:
            at = self._versions[-1][0]
            if depth == at:
                self._versions.pop()
            if depth in (at, at + 1):
                return
        if self._text:
            self._flush()
        self.out.append((END, self.names[full], None))

    def _chardata(self, s):
        if self._skip:
            return
        room = self._most - self._chars
        if room > 0:
            self._text.append(s[:room])
        self._chars += len(s)

    def feed(self, piece, last=False):
        try:
            self.parser.Parse(piece, last)
        except (expat.ExpatError, UnicodeError):
            raise Refused("xml") from None


def _feed(reader, piece, so_far):
    """One piece for the parser. Up to the end of the first tag it goes in byte by byte: a parser that is told to stop
    still works through what it was given, so a DOCTYPE mustn't come with its entities and the tags that use them."""
    i = 0
    while not reader.started and i < len(piece):
        if so_far + i >= MAX_PROLOG:
            raise Refused("too_long")
        reader.feed(piece[i:i + 1])
        i += 1
    if i < len(piece):
        reader.feed(piece[i:])


def events(stream, doctype=None, most=None):
    """The part's tags and text in order, as the head of this file says. `stream` is an unpack.Stream, or anything
    whose read() gives bytes in pieces and b"" at the end."""
    reader, fed = _Reader(doctype, most), 0
    while True:
        piece = stream.read()
        if not piece:
            break
        _feed(reader, piece, fed)
        fed += len(piece)
        out, reader.out = reader.out, []
        yield from out
        if fed - max(0, reader.parser.CurrentByteIndex) > MAX_TOKEN:
            raise Refused("too_long")
    reader.feed(b"", True)
    yield from reader.out


def _resolved(package, part, target):
    """The name of the part a relation of `part` means, None when the package hasn't got it."""
    target = posixpath.join("/", posixpath.dirname(part), target)
    for name in (target, urllib.parse.unquote(target)):
        name = posixpath.normpath(name).lstrip("/")
        if name in package:
            return name
    return None


def relations(package, part):
    """{id: Relation(kind, part)} of a part, "" for the package itself; {} when it has none."""
    folder, name = posixpath.split(part)
    where, out = posixpath.join(folder, "_rels", name + ".rels"), {}
    if where not in package:
        return out
    with package.open(where) as stream:
        for what, tag, a in events(stream):
            if what != START or tag != "rels:Relationship" or a.get("TargetMode", "").lower() == "external":
                continue
            key, target = a.get("Id"), _resolved(package, part, a.get("Target", ""))
            if key and target and key not in out:
                if len(out) >= MAX_RELATIONS:
                    raise Refused("too_many")
                out[key] = Relation(a.get("Type", "").rpartition("/")[2], target)
    return out
