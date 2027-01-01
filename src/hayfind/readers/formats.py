"""formats.py: what the files reader needs of the kinds that have a reader module of their own (kinds.py).

  on(), kind_of(name)       the kinds that can be read now, an archive's left out: its files are read one by one
  pieces(record, room)      a checked child.Record as pieces of text, each from one place in the file; `room`: how many
                            rows of an archive's files may still have a piece of their own (Room)
  text_of(record)           its whole text, for the names of other files in it
  stored(place)             a Place as the index keeps it (records.Place)
  producer(kind)            what made that text, as a text record names it
A Piece is (text, place) and becomes one chunk, in the same order. A Place is (kind, no, label, first, last, hidden): the
record's part it is from (child.Part), and for rows the first and the last one's number. No piece holds text of two.

stdlib only; runs on /usr/bin/python3 3.9. Opens no file.
"""
from __future__ import annotations

import importlib
import itertools
from collections import namedtuple

from hayfind import common as C
from hayfind.places import NAME_MAX
from hayfind.readers import kinds as K

LIMITS = "1"               # raise it when a limit of child.py, unpack.py or a reader moves: the files are read again
ROWS = "sheets"            # the module whose entries() cuts rows, whoever read them

Place = namedtuple("Place", "kind no label first last hidden")
Piece = namedtuple("Piece", "text place")

_ON = {}


def fresh():
    """At the start of a run: what is there is looked up anew."""
    _ON.clear()


def on():
    """{ending: Kind} of what can be read now."""
    if "on" not in _ON:
        known, out = {}, {}
        rows = K.is_on(next(k for k in K.KINDS.values() if k.module == ROWS))
        for e, k in K.KINDS.items():
            if k not in known:
                known[k] = K.is_on(k) and (rows or not k.is_table)
            if known[k]:
                out[e] = k
        _ON["on"] = out
    return _ON["on"]


def kind_of(name):
    return on().get(K.ending(name))


def by_name(kind):
    """The Kind called `kind` when it is on, else None."""
    return next((k for k in on().values() if k.kind == kind), None)


def endings_of(kind):
    """The endings of a kind, on or not."""
    return tuple(e for e, k in K.KINDS.items() if k.kind == kind)


def _module(name):
    return importlib.import_module("hayfind.readers." + name)


class Room(object):
    """How many rows may still have a piece of their own, over all files of an archive. `cut`: a file came to its end."""

    def __init__(self, left):
        self.left, self.cut = left, False

    def entries(self, module, parts):
        own = min(self.left, module.MAX_OWN)
        out = list(module.entries(parts, own))
        used = len({(e.no, e.first) for e in out if e.own})
        self.cut = self.cut or own < module.MAX_OWN and used == own
        self.left -= used
        return out


def pieces(record, room=None):
    out = []
    for rows, parts in itertools.groupby(record.parts, lambda p: p.rows is not None):
        if rows:                                         # all sheets at once: how many rows get a piece of their own is
            m, parts = _module(ROWS), list(parts)                                                # limited for the file
            out += [Piece(e.text, Place(e.kind, e.no, e.name, e.first, e.last, e.hidden))
                    for e in (m.entries(parts) if room is None else room.entries(m, parts))]
            continue
        for p in parts:
            text = "\n".join(p.lines or ()).strip()
            if text:
                place = Place(p.kind, p.no, p.label, None, None, p.hidden)
                out += [Piece(w, place) for w in C.windows(text)]
    return out


def stored(place):
    """None for text that is from no place anybody could look up. Only a slide and a sheet have a name, and a sheet's
    alone is a place too. A name that fills the limit may have been cut inside a word: it goes without its last one."""
    label = place.label or ""
    name = " ".join(label.split())
    if len(label) >= NAME_MAX:
        name = name[:NAME_MAX].rpartition(" ")[0]
    first, last, name = place.first, place.last, name or None
    if place.kind in ("slide", "page"):
        first = last = place.no
    if place.kind not in ("sheet", "row", "slide", "page") or first is None and not (place.kind == "sheet" and name):
        return None
    return C.Place(place.kind, first, last, name if place.kind in ("sheet", "slide") else None, bool(place.hidden))


def text_of(record):
    """Each cell on a line of its own: a file's name in a cell is whole."""
    out = []
    for p in record.parts:
        out += [c for _no, cells in p.rows for c in cells if c] if p.rows is not None else p.lines or ()
    return "\n".join(out)


def cut(record):
    return "cut" in record.flags or any(p.cut for p in record.parts)


def producer(kind):
    """hayfind itself, by the version of the reader's rules, of the limits and, for a kind that can hold tables, of the
    check for password tables. None while the kind isn't on."""
    from hayfind import derived as D
    k = by_name(kind)
    if k is None:
        return None
    engines = {k.kind + "_rules": _rules(k.module), "limits": LIMITS}
    if k.is_table and k.module != ROWS:
        engines["rows"] = _rules(ROWS)
    if k.guarded:
        engines["tables_guard"] = _rules("tables_guard")
    return {"tool": D.OWN_TOOL, "tool_version": None, "route": "layer", "packs": [], "engines": engines}


def _rules(module):
    return str(getattr(_module(module), "RULES", "1"))
