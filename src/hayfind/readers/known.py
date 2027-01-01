"""known.py: reads runner.py's own small file, so that a run knows whether a reader's child works on this Mac.

It goes the way every reader goes: out of a ZIP (unpack.py), through the XML parser (xml_parts.py), into a record.
stdlib only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

from hayfind.readers.child import Part, Record
from hayfind.readers.unpack import Package
from hayfind.readers.xml_parts import TEXT, events


def read(path):
    with Package(path) as p, p.open("known.xml") as s:
        return Record(parts=(Part("text", lines=[name for what, name, _v in events(s) if what == TEXT]),))
