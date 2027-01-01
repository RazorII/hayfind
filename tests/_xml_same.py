"""_xml_same.py: what readers/xml_parts.py gives for a part, against ElementTree's reading of the same bytes.

    difference(package, name)   None when both give the same tags, attributes and text in the same order

ElementTree holds the whole part and expands what a DOCTYPE declares, so this is for honest files only.
"""
from __future__ import annotations

import xml.etree.ElementTree as ET

from hayfind.readers import xml_parts as X

MC = "{http://schemas.openxmlformats.org/markup-compatibility/2006}AlternateContent"


def short(name):
    address, _, local = name[1:].rpartition("}") if name.startswith("{") else ("", "", name)
    return X.SPACES.get(address, "?") + ":" + local if address else local


def _walk(e, out):
    if e.tag == MC:
        out.append(e.text or "")
        for i, version in enumerate(e):
            if not i:
                out.append(version.text or "")
                for x in version:
                    _walk(x, out)
                    out.append(x.tail or "")
            out.append(version.tail or "")
        return
    out.append((X.START, short(e.tag), {short(k): v for k, v in e.attrib.items()}))
    out.append(e.text or "")
    for x in e:
        _walk(x, out)
        out.append(x.tail or "")
    out.append((X.END, short(e.tag), None))


def _joined(found):
    out = []
    for x in found:
        if isinstance(x, str) and out and isinstance(out[-1], str):
            out[-1] += x
        elif x != "":
            out.append(x)
    return out


def difference(package, name):
    with package.open(name) as s:
        whole = b"".join(iter(s.read, b""))
    theirs = []
    _walk(ET.fromstring(whole), theirs)
    with package.open(name) as s:
        ours = [e[1] if e[0] == X.TEXT else e for e in X.events(s)]
    theirs = _joined(theirs)
    if ours == theirs:
        return None
    return next(((i, a, b) for i, (a, b) in enumerate(zip(ours, theirs)) if a != b), (len(ours), len(theirs)))
