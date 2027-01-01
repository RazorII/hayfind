"""_zip_parts.py: writes ZIP files for tests, honest ones and ones that lie.

    write(path, [Part("a.xml", b"text"), ...], front=b"", comment=b"", wide_end=False)

A Part's data is packed as its method says (0 stored, 8 DEFLATE, 12 bzip2, 14 LZMA). What its two headers say about it
can be changed one by one: `listed` for the list at the file's end, `own` for the header in front of the data, each a
dict of name, method, flags, crc, packed, size, extra and (in the list) start, host and mode. later=True writes sizes and checksum
behind the data, as programs do that can't go back; wide=True writes them in zip64 fields. `data` can be a packed
stream made elsewhere: Part(name, packed=..., size=..., crc=...).

stdlib only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import bz2
import lzma
import struct
import zlib

FULL = 0xFFFFFFFF


def deflate(data):
    z = zlib.compressobj(9, zlib.DEFLATED, -15)
    return z.compress(data) + z.flush()


def _lzma(data):
    one = {"id": lzma.FILTER_LZMA1, "lc": 3, "lp": 0, "pb": 2, "dict_size": 1 << 16}
    return struct.pack("<BBH", 9, 4, 5) + struct.pack("<BL", 93, 1 << 16) + lzma.compress(
        data, lzma.FORMAT_RAW, filters=[one])


PACK = {0: bytes, 8: deflate, 12: bz2.compress, 14: _lzma}


class Part(object):
    def __init__(self, name, data=b"", method=8, packed=None, size=None, crc=None, own=None, listed=None, later=False,
                 wide=False, gap=b""):
        self.name = name if isinstance(name, bytes) else name.encode("utf-8")
        self.packed = PACK[method](data) if packed is None else packed
        self.said = {"name": self.name, "method": method, "crc": zlib.crc32(data) if crc is None else crc,
                     "size": len(data) if size is None else size, "packed": len(self.packed),
                     "flags": (0 if self.name.isascii() else 0x800) | (8 if later else 0), "extra": b""}
        self.own, self.listed, self.later, self.wide, self.gap = own or {}, listed or {}, later, wide, gap


def own_header(p):
    h = dict(p.said)
    if p.later:
        h.update(crc=0, size=0, packed=0)
    if p.wide:
        h.update(extra=struct.pack("<2H2Q", 1, 16, h["size"], h["packed"]), size=FULL, packed=FULL)
    h.update(p.own)
    return struct.pack("<4s5H3L2H", b"PK\3\4", 20, h["flags"], h["method"], 0x4C00, 0x5C6E, h["crc"], h["packed"],
                       h["size"], len(h["name"]), len(h["extra"])) + h["name"] + h["extra"]


def write(path, parts, front=b"", comment=b"", wide_end=False, end=None, tail=b""):
    """Writes the file. `end` changes what its last record says: count, length, start."""
    lines = []
    with open(path, "wb") as f:
        f.write(front)
        for p in parts:
            h = dict(p.said, start=f.tell())
            f.write(own_header(p))
            f.write(p.packed)
            if p.later:
                f.write(struct.pack("<4sL" + ("2Q" if p.wide else "2L"), b"PK\7\x08", h["crc"], h["packed"],
                                    h["size"]))
            f.write(p.gap)
            if p.wide:
                h.update(extra=struct.pack("<2H3Q", 1, 24, h["size"], h["packed"], h["start"]), size=FULL, packed=FULL,
                         start=FULL)
            h.update(p.listed)
            lines.append(struct.pack("<4s6H3L5H2L", b"PK\1\2", h.get("host", 3) << 8 | 20, 20, h["flags"], h["method"], 0x4C00, 0x5C6E,
                                     h["crc"], h["packed"], h["size"], len(h["name"]), len(h["extra"]), 0, 0, 0,
                                     h.get("mode", 0o100644) << 16, h["start"]) + h["name"] + h["extra"])
        said = {"start": f.tell(), "count": len(lines), "length": sum(map(len, lines))}
        f.write(b"".join(lines))
        said.update(end or {})
        n, length, start = said["count"], said["length"], said["start"]
        if wide_end:
            at = f.tell()
            f.write(struct.pack("<4sQ2H2L4Q", b"PK\6\6", 44, 45, 45, 0, 0, n, n, length, start))
            f.write(struct.pack("<4sLQL", b"PK\6\7", 0, at, 1))
            n, length, start = 0xFFFF, FULL, FULL
        f.write(struct.pack("<4s4H2LH", b"PK\5\6", 0, 0, n, n, length, start, len(comment)) + comment + tail)
    return path
