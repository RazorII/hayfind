"""test_s_reader_archive.py: what the archives' reader (readers/archive.py) lists, hands out and refuses.

    scripts/run-tests.sh test_s_reader_archive

Honest archives are made with zipfile and tarfile, others byte by byte (_zip_parts.py, tar() here). Most tests ask the
reader itself; TestThroughTheRunner asks it as the main process does, in a process of its own. test_s_reader_wall.py has
the same behind the wall. Every file and name is invented.
"""
from __future__ import annotations

import bz2
import calendar
import gzip
import io
import lzma
import os
import random
import struct
import subprocess
import sys
import tarfile
import unittest
import zipfile
import zlib
from pathlib import Path
from unittest import mock

from _harness import SRC, require_temp_home, temp_tree
_T = temp_tree("ls-archive-")
require_temp_home("test_s_reader_archive")

import _reader_process as RP  # noqa: E402
from _zip_parts import Part, deflate, write  # noqa: E402

from hayfind.readers import archive as A  # noqa: E402
from hayfind.readers import child, kinds as K, unpack as U  # noqa: E402
from hayfind.readers import runner as R  # noqa: E402

WHEN = calendar.timegm((2026, 3, 14, 9, 30, 0))
PACK = {"": bytes, ".gz": gzip.compress, ".bz2": bz2.compress, ".xz": lzma.compress}
FILES = (("a.txt", b"an invented letter\n" * 40), ("b/c.txt", b""), ("b/d.bin", bytes(range(256)) * 9))


def block(name=b"a.txt", size=0, kind=b"0", prefix=b"", magic=b"ustar\x0000", mtime=b"%011o\0" % WHEN, sign=1, more=b"",
          size_field=None):
    """A tar's header. sign=-1 counts its checksum the old way; `more` goes to where GNU has its list of holes."""
    h = bytearray(512)
    for at, field in ((0, name), (100, b"0000644\0"), (124, size_field or b"%011o\0" % size), (136, mtime),
                      (156, kind), (157, b"x"), (257, magic), (345, prefix), (386 if more else 345, more or prefix)):
        h[at:at + len(field)] = field
    h[148:156] = b" " * 8
    total = sum(h) - (256 * sum(c > 127 for c in h) if sign < 0 else 0)
    h[148:156] = b"%06o\0 " % total
    return bytes(h)


def padded(data):
    return data + b"\0" * (-len(data) % 512)


def entry(name=b"a.txt", data=b"words", **kw):
    return block(name, len(data), **kw) + padded(data)


def fields(kind=b"x", **values):
    out = b""
    for k, v in values.items():
        line = b" " + k.replace("__", ".").encode() + b"=" + (v if isinstance(v, bytes) else v.encode()) + b"\n"
        n = len(line) + 1
        while len(b"%d" % n) + len(line) != n:
            n += 1
        out += b"%d" % n + line
    return entry(b"PaxHeader", out, kind=kind)


END = b"\0" * 1024


def made(files=FILES, fmt=tarfile.PAX_FORMAT):
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w", format=fmt) as t:
        for name, data in files:
            i = tarfile.TarInfo(name)
            i.size, i.mtime = len(data), WHEN
            t.addfile(i, io.BytesIO(data))
    return out.getvalue()


def zipped(files=FILES):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in files:
            z.writestr(zipfile.ZipInfo(name, (2026, 3, 14, 9, 30, 0)), data)
    return out.getvalue()


class Case(unittest.TestCase):
    def setUp(self):
        self.dir = RP.tmpdir(self, "ls-ar-")

    def file(self, name, data):
        p = self.dir / name
        p.write_bytes(data)
        return str(p)

    def open(self, name, data=None):
        """The reader's answer for a file of this name. `data` None: the file is there."""
        if data is not None:
            self.file(name, data)
        return A.members(str(self.dir / name), "Desktop/" + name)

    def get(self, a, no):
        out = io.BytesIO()
        a.put(no, out)
        return out.getvalue()

    def why(self, do, *args):
        with self.assertRaises(U.Refused) as c:
            do(*args)
        return c.exception.why

    def names(self, a):
        return [m.name for m in a.listed]


class TestHonest(Case):
    def test_every_kind_gives_its_files(self):
        shapes = {"a.zip": zipped()}
        for fmt in (tarfile.USTAR_FORMAT, tarfile.GNU_FORMAT, tarfile.PAX_FORMAT):
            shapes.update(("%d.tar%s" % (fmt, e), pack(made(fmt=fmt))) for e, pack in PACK.items())
        for short, pack in ((".tgz", ".gz"), (".tbz", ".bz2"), (".tbz2", ".bz2"), (".txz", ".xz"), (".TGZ", ".gz")):
            shapes["a" + short] = PACK[pack](made())
        for name, data in shapes.items():
            with self.subTest(name):
                a = self.open(name, data)
                self.assertEqual(a.listed, [child.Member(n, len(d), WHEN) for n, d in FILES])
                self.assertEqual((a.more, a.flags), (0, ()))
                for no in (0, 1, 2, 2, 0):               # back to the front too
                    self.assertEqual(self.get(a, no), FILES[no][1])
                self.assertEqual(self.why(a.put, 3, io.BytesIO()), "missing")
                self.assertEqual(self.why(a.put, -1, io.BytesIO()), "missing")

    def test_a_single_packed_file(self):
        data = b"a year,a sum\n" * 9000
        named = io.BytesIO()
        with gzip.GzipFile("../../.ssh/config", "wb", fileobj=named, mtime=7) as g:
            g.write(data)
        for name, raw in (("sums.csv.gz", named.getvalue()), ("Sums.csv.BZ2", bz2.compress(data)),
                          ("sums.csv.xz", lzma.compress(data))):
            a = self.open(name, raw)
            self.assertEqual(a.listed, [child.Member(os.path.splitext(name)[0], len(data))])
            self.assertEqual([self.get(a, 0), self.get(a, 0)], [data, data])
        self.assertEqual(self.names(self.open("tar.gz", gzip.compress(b"x"))), ["tar"])

    def test_empty_ones(self):
        self.assertEqual(self.open("a.zip", zipped(())).listed, [])
        for name in ("a.tar", "a.tar.gz"):
            a = self.open(name, PACK[name[5:]](END * 5))
            self.assertEqual((a.listed, a.more, a.flags), ([], 0, ()))
        self.assertEqual(self.open("a.gz", gzip.compress(b"")).listed, [child.Member("a", 0)])

    def test_several_streams_one_behind_the_other(self):
        """As parallel packers write them."""
        data = made()
        for ext, pack in list(PACK.items())[1:]:
            raw = b"".join(pack(data[i:i + 700]) for i in range(0, len(data), 700))
            for tail in (b"", b"\0" * 512, b"\0" * 70_000):
                a = self.open("a.tar" + ext, raw + tail)
                self.assertEqual(self.get(a, 2), FILES[2][1])
            self.assertEqual(self.why(self.open, "a.tar" + ext, raw + b"something else"), "broken")
            self.assertEqual(self.why(self.open, "a.tar" + ext, raw + b"B"), "broken")
        with mock.patch.object(A, "MAX_STREAMS", 3):
            a = self.open("a.tar.gz", b"".join(gzip.compress(data[i:i + 700]) for i in range(0, len(data), 700)))
        self.assertGreaterEqual(a.more, 1)

    def test_folders_arent_files(self):
        t = entry(b"d/", b"", kind=b"5") + entry(b"old/", b"", kind=b"\0") + entry(b"dump", b"a.txt", kind=b"D") + \
            entry(b"a disk", b"", kind=b"V") + entry(b"d/a.txt")
        self.assertEqual(self.names(self.open("a.tar", t + END)), ["d/a.txt"])
        write(self.dir / "a.zip", [Part("d/", method=0), Part("e\\", method=0), Part("d/a", b"x")])
        a = self.open("a.zip")
        self.assertEqual((self.names(a), a.more), (["d/a"], 0))


class TestZip(Case):
    def zip(self, *parts, **kw):
        write(self.dir / "a.zip", parts, **kw)
        return self.open("a.zip")

    def test_the_ways_a_zip_is_written(self):
        a = self.zip(Part("a", b"one" * 99), Part("b", b"two", 0, later=True), Part("c", b"three", wide=True),
                     comment=b"a comment PK", wide_end=True)
        self.assertEqual([self.get(a, n) for n in (2, 0, 1)], [b"three", b"one" * 99, b"two"])

    def test_one_that_lies(self):
        for parts, kw, why in (
                ([Part("a", b"x", own={"name": b"b"})], {}, "disagrees"), ([Part("a", b"x", own={"size": 9})], {}, "disagrees"),
                ([Part("a", b"x")], {"front": b"#!/bin/sh\n"}, "broken"), ([Part("a", b"x")], {"tail": b"x"}, "not_zip"),
                ([Part("a", b"x" * 99, 0), Part("b", b"y", listed={"start": 0})], {}, "overlap")):
            self.assertEqual(self.why(lambda: self.zip(*parts, **kw)), why)
        a = self.zip(Part("a", b"x" * 99, crc=7), Part("b", b"x" * 99, size=50), Part("c", b"fine"))
        self.assertEqual([self.why(self.get, a, 0), self.why(self.get, a, 1)], ["broken", "size"])
        self.assertEqual(self.get(a, 2), b"fine")

    def test_encrypted_files_are_counted_and_not_named(self):
        locked = {"own": {"flags": 1}, "listed": {"flags": 1}}
        a = self.zip(Part("secret plan", b"x", **locked), Part("a", b"open"), Part("other", b"x", **locked))
        self.assertEqual((self.names(a), a.more, a.flags), (["a"], 2, ()))
        self.assertEqual(self.get(a, 0), b"open")
        a = self.zip(Part("d/", method=0), Part("secret plan", b"x", **locked))
        self.assertEqual((a.listed, a.flags), ([], ("locked",)))

    def test_what_is_only_listed(self):
        def mode(m):
            return mock.patch.object(U, "_CENTRAL", _Modes(U._CENTRAL, m))
        write(self.dir / "a.zip", [Part("l", b"../../.ssh/id_rsa"), Part("p", b""), Part("f", b"x")])
        with mode({b"l": 0o120777, b"p": 0o010644}):
            a = self.open("a.zip")
        self.assertEqual([m.why for m in a.listed], ["link", "device", ""])
        self.assertEqual([self.why(self.get, a, n) for n in (0, 1)], ["link", "device"])
        a = self.zip(Part("a", b"x" * 99, 12), Part("b", b"x" * 99, 14), Part("c", b"x"))
        self.assertEqual([m.why for m in a.listed], ["method", "method", ""])
        z = zlib.compressobj(9, zlib.DEFLATED, -15)
        zeros = b"\0" * 10_000_000
        a = self.zip(Part("a", packed=z.compress(zeros) + z.flush(), size=len(zeros), crc=zlib.crc32(zeros)))
        self.assertEqual((a.listed[0].why, self.why(self.get, a, 0)), ("ratio", "ratio"))

    def test_the_mode_of_a_program_on_a_mac(self):
        a = self.zip(Part("l", b"../x", listed={"host": 19, "mode": 0o120777}), Part("d", listed={"host": 19, "mode": 0o040755}),
                     Part("f", b"x", listed={"host": 0, "mode": 0o120777}))
        self.assertEqual(([(m.name, m.why) for m in a.listed], a.more), ([("l", "link"), ("f", "")], 0))

    def test_a_folder_with_data_is_counted(self):
        folder = {"mode": 0o040755}
        a = self.zip(Part("d", listed=folder), Part("d/", listed=folder), Part("e", b"x", listed=folder),
                     Part("e/", b"x", listed=folder), Part("f", b"x"))
        self.assertEqual((self.names(a), a.more), (["f"], 2))

    def test_a_second_name(self):
        def field(name, raw=b""):
            return {"extra": struct.pack("<2HBL", 0x7075, 5 + len(name), 1, zlib.crc32(raw)) + name}
        def parts(name, **kw):
            return [Part("a", b"1"), Part(name, b"2", **kw), Part("z", b"3")]
        old = dict(flags=0)
        for kw in ({"own": field(b"c", b"b")}, {"listed": field(b"c", b"b")}, {"listed": field(b"c")},
                   {"own": field(b"b", b"b"), "listed": field(b"c", b"b")}, {"own": field(b"\xff", b"b")},
                   {"own": {"extra": struct.pack("<2H", 9, 0) * U.MAX_FIELDS + field(b"c", b"b")["extra"]}}):
            with self.subTest(kw):
                a = self.zip(*parts("b", **kw))
                self.assertEqual((self.names(a), a.more), (["a", "z"], 1))
                self.assertEqual(self.get(a, 1), b"3")
        said = "M\u00fcller"
        for raw in (said.encode(), said.encode("cp850"), said.encode("cp1252"), b"Mu\xcc\x88ller"):
            more = field(said.encode(), raw)
            a = self.zip(*parts(raw, own=dict(old, **more), listed=dict(old, **more)))
            self.assertEqual((self.names(a), a.more), (["a", said, "z"], 0))
            self.assertEqual(self.get(a, 1), b"2")

    def test_marks_for_letters_the_packer_lacked(self):
        def zipped(first, second):
            raw, name = first.encode("cp850"), second.encode("utf-8")
            said = {"flags": 0, "extra": struct.pack("<2HBL", 0x7075, 5 + len(name), 1, zlib.crc32(raw)) + name}
            return self.zip(Part("a", b"1"), Part(raw, b"2", own=said, listed=said))
        thai = "".join(chr(0x0E01 + i) for i in (0, 48, 7, 51))      # two letters, each with a sign above it
        far, both = chr(0x1F331), chr(0xFC) + thai[0]
        for first, second in (
                ("????.txt", thai + ".txt"), ("____.txt", thai + ".txt"),
                ("?_/a_b?.txt", thai[:2] + "/a_b" + thai[2] + ".txt"),
                ("\u00fc?.txt", both + ".txt"), ("?.txt", far + ".txt"), ("__.txt", far + ".txt"),
                ("??_?.txt", far + thai[:2] + ".txt"), ("?.env", thai[0] + ".env")):
            with self.subTest(ascii(second), first=first):
                a = zipped(first, second)
                self.assertEqual((self.names(a), a.more), (["a", second], 0))
                self.assertEqual(self.get(a, 1), b"2")
        for first, second in (
                ("????.txt", "id_rsa.txt"), ("??????.txt", "id_rsa.txt"), ("?" * 4 + ".txt", thai[:3] + "a.txt"),
                ("?env", ".env"), ("_env", ".env"), ("a?b", "a/b"), ("a_b", "a\\b"), ("a_b", "a?b"), ("a?", "a"),
                ("???.txt", thai + ".txt"), ("?????.txt", thai + ".txt"), ("???.txt", far + ".txt"),
                ("x?.txt", thai[:2] + ".txt"), ("ab.txt", thai[:2] + ".txt"), ("?b.txt", thai[0] + "c.txt"),
                ("?ey", chr(0x212A) + "ey"), ("?.env", chr(0x200B) + ".env"), ("\u00fc.txt", thai[0] + ".txt")):
            with self.subTest(ascii(second), first=first):
                a = zipped(first, second)
                self.assertEqual((self.names(a), a.more), (["a"], 1))

    def test_two_lists(self):
        write(self.dir / "b.zip", [Part("b", b"x")])
        other = (self.dir / "b.zip").read_bytes()
        a = self.zip(Part("a", b"x"), Part("c", b"x"), comment=other + b"words")
        self.assertEqual((a.listed, a.more, a.flags), ([], 2, ()))
        self.assertEqual(self.why(lambda: self.zip(Part("a", b"x"), comment=other)), "broken")
        for comment, listed in ((47 + 22, []), (47, ["a"])):         # to the file's end, and not
            end = struct.pack("<4s4H2LH", b"PK\5\6", 0, 0, 1, 1, 47, 0, comment)
            self.assertEqual(self.names(self.zip(Part("a", b"x", gap=end))), listed)
        a = self.zip(Part("a", b"x"), Part("b.zip", other, 0), comment=b"words PK")
        self.assertEqual((self.names(a), a.more), (["a", "b.zip"], 0))

    def test_the_size_of_a_member(self):
        with mock.patch.multiple(A, MAX_MEMBER=50, MAX_INNER=70):
            a = self.zip(Part("a.txt", b"x" * 50), Part("b.txt", b"x" * 51), Part("c.zip", b"x" * 70),
                         Part("d.tar.gz", b"x" * 71))
            self.assertEqual([m.why for m in a.listed], ["", "too_big", "", "too_big"])
            self.assertEqual([m.size for m in a.listed], [50, 51, 70, 71])
            self.assertEqual(self.why(self.get, a, 1), "too_big")

    def test_no_question_counts_for_the_next(self):
        a = self.zip(Part("a", b"x" * 900))
        with mock.patch.object(U, "MAX_UNPACKED", 1000):
            for _ in range(5):
                self.assertEqual(self.get(a, 0), b"x" * 900)

    def test_a_date(self):
        def date(day, clock):
            data = bytearray(zipped((("a", b"x"),)))
            at = data.index(b"PK\1\2")
            data[at + 12:at + 16] = struct.pack("<2H", clock, day)
            return self.open("a.zip", bytes(data)).listed[0].date
        self.assertEqual(date(46 << 9 | 3 << 5 | 14, 9 << 11 | 30 << 5), WHEN)
        for bad in ((0x21, 0), (0, 0), (46 << 9 | 2 << 5 | 30, 0), (46 << 9 | 3 << 5 | 14, 25 << 11)):
            self.assertIsNone(date(*bad))


class _Modes(object):
    """The list's line with another file mode for a part, by its name's length and first byte."""

    def __init__(self, real, modes):
        self.size, self._real, self._modes = real.size, real, list(modes.values())

    def unpack(self, data):
        got = list(self._real.unpack(data))
        got[15] = (self._modes.pop(0) if self._modes else 0o100644) << 16
        return tuple(got)


class TestTar(Case):
    def tar(self, *entries, end=END, name="a.tar"):
        return self.open(name, PACK[name[5:]](b"".join(entries) + end))

    def test_names_longer_than_their_field(self):
        long = "x" * 80 + "/" + "y" * 150 + ".txt"
        for fmt in (tarfile.GNU_FORMAT, tarfile.PAX_FORMAT):
            a = self.open("a.tar", made(((long, b"far"), ("a", b"near")), fmt))
            self.assertEqual((self.names(a), self.get(a, 0), self.get(a, 1)), ([long, "a"], b"far", b"near"))
        a = self.open("a.tar", made((("x" * 80 + "/" + "y" * 90, b"far"),), tarfile.USTAR_FORMAT))
        self.assertEqual(self.names(a), ["x" * 80 + "/" + "y" * 90])
        a = self.tar(entry(b"L", b"long.txt\0", kind=b"L"), entry(b"L", b"where\0", kind=b"K"), entry(b"short"))
        self.assertEqual(self.names(a), ["long.txt"])

    def test_further_fields(self):
        a = self.tar(fields(b"g", path="all"), fields(path="b/\u00e4.txt", size="5", mtime="7.9", comment="path=c"),
                     block(b"a", 1) + padded(b"words"), entry(b"next"))
        self.assertEqual(a.listed, [child.Member("b/\u00e4.txt", 5, 7), child.Member("next", 5, WHEN)])
        self.assertEqual([self.get(a, 0), self.get(a, 1)], [b"words", b"words"])

        for bad in (b"x", b"99999999999 a=b\n", b"12 path=a/b", b"5 a=b\n", b"0 a=b\n", b"-6 a=b\n", b"6 aabb\n",
                    b"6 a=b\n\0\0", b"\xb2 a=b\n", b"3 \n\n"):
            with self.subTest(bad):
                self.assertEqual(self.why(self.tar, entry(b"P", bad, kind=b"x"), entry()), "broken")
        self.assertEqual(self.why(self.tar, fields(size="-5"), entry()), "broken")

    def test_a_name_that_is_too_long(self):
        """It can't be told, so the file is counted."""
        a = self.tar(fields(path="n" * 5000), entry(), entry(b"L", b"n" * 5000, kind=b"L"), entry(), entry(b"b"))
        self.assertEqual((self.names(a), a.more), (["b"], 2))
        with mock.patch.object(A, "MAX_HEAD", 600):
            a = self.tar(fields(comment="c" * 700), entry(), entry(b"L", b"n" * 700, kind=b"L"), entry(),
                         fields(b"g", comment="c" * 700), entry(b"b"), entry(b"L", b"n" * 700, kind=b"K"), entry(b"c"))
        self.assertEqual((self.names(a), a.more), (["b", "c"], 2))
        self.assertEqual(self.get(a, 1), b"words")

    def test_what_is_only_listed(self):
        holes = block(b"s", 512, b"S", magic=b"ustar  \0", more=b"0" * 96 + b"\1")
        self.assertEqual(holes[482], 1)
        a = self.tar(entry(b"l", b"", kind=b"2"), block(b"h", 5, b"1"), entry(b"c", b"", kind=b"3"),
                     entry(b"b", b"", kind=b"4"), entry(b"p", b"", kind=b"6"), entry(b"?", b"what", kind=b"Z"),
                     holes + b"\0" * 504 + b"\1" + b"\0" * 7 + b"\0" * 512 + b"x" * 512,
                     fields(GNU__sparse__major="1", GNU__sparse__name="holes.txt"), entry(b"GNUSparseFile.0/holes.txt"),
                     entry(b"last"))
        self.assertEqual([(m.name, m.why) for m in a.listed], [
            ("l", "link"), ("h", "link"), ("c", "device"), ("b", "device"), ("p", "device"), ("?", "other"),
            ("s", "sparse"), ("holes.txt", "sparse"), ("last", "")])
        self.assertEqual([self.why(self.get, a, n) for n in range(8)], [m.why for m in a.listed[:8]])
        self.assertEqual(self.get(a, 8), b"words")

    def test_a_hard_link_with_data(self):
        for n in (1, 512, 513, 3000):
            a = self.tar(entry(b"a"), entry(b"h", b"x" * n, kind=b"1"), entry(b"b", b"more"), entry(b"g", b"y" * n, kind=b"1"))
            self.assertEqual(([(m.name, m.why) for m in a.listed], a.more),
                             ([("a", ""), ("h", "link"), ("b", ""), ("g", "link")], 0))
            self.assertEqual((self.get(a, 0), self.get(a, 2)), (b"words", b"more"))
        self.assertEqual(self.why(self.tar, block(b"h", 6000, b"1"), b"x" * 512), "broken")
        self.assertEqual(self.why(self.tar, block(b"h", 5, b"1"), b"x" * 1024), "broken")

    def test_marks_of_folders_and_of_names_that_lead_up(self):
        """Both aren't in the list: a folder with nothing in it, up to its last hidden part, and where a name with ".."
        is meant to lie."""
        files = ("a/.empty/", "a/plain/", ".full/", ".full/x", ".full/y/", ".full/y/x", "./", "b/.d/.e/",
                 "b/.d/x", "g/.h/i/", "g/.h/j/", "a/../H/.mark", "a/../H/.up/", "../c/x.txt", "../.f/y/z.txt", "c/..d/x")
        want = sorted(["a/../H/.mark", "../.f", "a/../H/.up", "a/.empty", "b/.d/.e", "g/.h", "a/plain"])
        for a in (self.tar(*(entry(n.encode(), b"" if n[-1] == "/" else b"x", kind=b"5" if n[-1] == "/" else b"0")
                             for n in files)),
                  self.open("a.zip", zipped([(n, b"" if n[-1] == "/" else b"x") for n in files]))):
            self.assertEqual((sorted(a.marks), a.more), (want, 0))
        with mock.patch.object(A, "MAX_HEAD", 600):
            self.assertIsNone(self.tar(fields(path="n" * 700), entry(b"a", b"", kind=b"5")).marks)
        many = range(child.MAX_MARKS + 1)
        self.assertIsNone(self.tar(*(entry(b"%d/.e/" % n, b"", kind=b"5") for n in many)).marks)
        plain = [entry(b"%d/e/" % n, b"", kind=b"5") for n in many] + [entry(b".e/", b"", kind=b"5")]
        self.assertEqual((self.tar(*plain).marks, len(self.tar(*plain[2:]).marks)), ([".e"], child.MAX_MARKS))
        many_in = [entry(b"r/.e/%d/" % n, b"", kind=b"5") for n in range(A.MAX_NAMES + 2)]
        self.assertEqual(self.tar(*many_in).marks, ["r/.e"])
        a = self.tar(*(entry(b"%d/.e/" % n, b"", kind=b"5") + entry(b"%d/.e/x" % n) for n in many))
        self.assertEqual(a.marks, [])
        with mock.patch.object(A, "MAX_FOLDERS", 1):
            a = self.tar(entry(b"p/", b"", kind=b"5"), entry(b"q/", b"", kind=b"5"), entry(b"r/../.e/s/", b"", kind=b"5"))
        self.assertEqual(sorted(a.marks), ["p", "r/../.e"], "there's room for each that has a hidden part anywhere")

    def test_a_name_ends_at_a_zero(self):
        a = self.tar(fields(path=b"id_rsa\0.txt"), entry(), fields(path=b"\0x"), entry(b"b"),
                     fields(GNU__sparse__name=b"c\0.txt", GNU__sparse__major="1"), entry())
        self.assertEqual(self.names(a), ["id_rsa", "b", "c"])

    def test_numbers(self):
        a = self.tar(entry(size_field=b"\x80" + b"\0" * 10 + b"\5"), entry(size_field=b"          5 "),
                     entry(b"\xe4.txt", sign=-1), entry(mtime=b"\xff" * 12), entry(mtime=b"0" * 11 + b"\0"),
                     entry(mtime=b"\x80" + b"\x7f" * 11))
        self.assertEqual([m.size for m in a.listed], [5] * 6)
        self.assertEqual([m.date for m in a.listed], [WHEN, WHEN, WHEN, None, None, None])
        for bad in (b"\xff" * 12, b"99999999999\0", b"-0000000005\0", b"\x80" + b"\x7f" * 11):
            for name in ("a.tar", "a.tar.gz"):
                self.assertEqual(self.why(lambda: self.tar(entry(), entry(size_field=bad), name=name)), "broken")
                self.assertEqual(self.why(lambda: self.tar(entry(), block(size_field=bad), name=name)), "broken")

    def test_a_damaged_one_lists_nothing(self):
        one = bytearray(entry(b"b"))
        one[0] ^= 1
        for name in ("a.tar", "a.tar.gz", "a.tar.bz2", "a.tar.xz"):
            with self.subTest(name):
                self.assertEqual(self.why(lambda: self.tar(entry(), bytes(one), name=name)), "broken")
                self.assertEqual(self.why(lambda: self.tar(entry(), entry()[:-100], end=b"", name=name)), "broken")
                self.assertEqual(self.why(lambda: self.tar(entry(), entry()[:-600], end=b"", name=name)), "broken")
                self.assertEqual(self.why(lambda: self.tar(b"words " * 200, name=name)), "not_tar")
                self.assertEqual(self.names(self.tar(entry(), entry(b"b"), end=b"", name=name)), ["a.txt", "b"])
                self.assertEqual(self.names(self.tar(entry(), entry(b"b"), end=END[:512], name=name)), ["a.txt", "b"])
        for ext, pack in list(PACK.items())[1:]:
            raw = pack(made() + b"\0" * 300_000)
            for cut in (raw[:-1], raw[:-9], raw[:len(raw) // 2], raw[:-6] + b"\0\1" + raw[-4:]):
                self.assertEqual(self.why(self.open, "a.tar" + ext, cut), "broken", "a checksum at its end")
        self.assertEqual(self.why(self.open, "a.tar.gz", made()), "broken")

    def test_what_stands_behind_the_end_is_told(self):
        for name in ("a.tar", "a.tar.gz"):
            a = self.tar(entry(), end=END + made(), name=name)
            self.assertEqual((self.names(a), a.more), (["a.txt"], 1))
            self.assertEqual(self.tar(entry(), end=END * 200, name=name).more, 0)

    def test_the_file_is_read_no_further_than_it_goes(self):
        p = self.file("a.tar", made())
        a = self.open("a.tar")
        os.truncate(p, 100)
        with self.assertRaises(OSError) as c:            # the disk's fault, not the member's
            self.get(a, 0)
        self.assertTrue(child._the_disk(c.exception))
        self.assertRaises(OSError, A.members, p + ".none.tar", "a.tar")


class TestNames(Case):
    def test_they_lead_nowhere(self):
        for raw, name in (
                ("../../etc/x", "etc/x"), ("/etc/x", "etc/x"), ("a/../.git/x", "a/.git/x"), ("./a//b/", "a/b"),
                ("C:\\Users\\x.txt", "Users/x.txt"), ("c:/x", "x"), ("\\\\server\\share\\x", "server/share/x"),
                ("..\\..\\x", "x"), ("a\0b", "ab"), ("a\nb\r\tc", "abc"), (".g\u200eit/x", ".git/x"),
                ("txt.\u202eexe", "txt.exe"), (".\u2066./x", "x"), ("a\u2028b\ufeff\x85", "ab"), ("12:30.txt", "12:30.txt"),
                ("C:\\C:\\x", "x"), ("a b/.env", "a b/.env"), ("node_modules:/x.txt", "node_modules:/x.txt"),
                ("secrets:/a", "secrets:/a"), ("a/C:/x", "a/C:/x"), ("/C:/x", "x"), ("\ud800x", "x"), ("..", ""), ("/", ""), ("\u202e", "")):
            with self.subTest(ascii(raw)):
                self.assertEqual(A._clean(raw), name)
                self.assertNotIn("..", A._clean(raw).split("/"))

    def test_in_an_archive(self):
        a = self.open("a.tar", entry(b"../../x\ny") + entry(b"..") + entry(b"/") + fields(path=b"a\0b") + entry() +
                      entry(b"node_modules/.env") + END)
        self.assertEqual((self.names(a), a.more), (["xy", "a", "node_modules/.env"], 2))
        self.assertEqual([self.get(a, n) for n in range(3)], [b"words"] * 3)
        write(self.dir / "a.zip", [Part("..\\../x", b"one"), Part("..", b""), Part("x", b"two"), Part("X", b"three")])
        a = self.open("a.zip")
        self.assertEqual((self.names(a), a.more), (["x", "x", "X"], 1))
        self.assertEqual([self.get(a, n) for n in range(3)], [b"one", b"two", b"three"])

    def test_older_character_sets(self):
        west = ("Stra\u00dfe/M\u00fcller B\u00f6den.txt", "\u00c4nderung.txt", "Gr\u00f6\u00dfe der T\u00fcr.txt")
        central = ("Sz\u00e1mla febru\u00e1r.txt", "\u0151szi \u00f6sszeg.txt", "f\u0171t\u00e9s d\u00e1tum.txt")
        thai = [bytes((0xA1 + (i * 7 + k) % 40, 0xD2, 0xA1 + (i * 11 + k) % 40, 0xA1 + i)) for i in range(6)
                for k in (0, 9)]
        for sets, names in ((("cp850", "cp1252", "mac_roman"), west), (("cp852", "cp1250"), central),
                            (("utf-8",), west + central)):
            for cp in sets:
                raws = [n.encode(cp) for n in names]
                with self.subTest(cp):
                    self.assertEqual(self.of_both(raws), [list(names)] * 2)
        self.assertEqual(self.of_both(thai), [[t.decode("cp874") for t in thai]] * 2)

    def of_both(self, raws):
        """The names in a zip that doesn't say what they are in, and in a tar."""
        write(self.dir / "a.zip", [Part(r, b"x", own={"flags": 0}, listed={"flags": 0}) for r in raws])
        return [self.names(self.open("a.zip")), self.names(self.open("a.tar", b"".join(map(entry, raws)) + END))]

    def test_one_odd_name_changes_no_other(self):
        good = ["\u00e4%d.txt" % i for i in range(3)]
        got = self.of_both([g.encode() for g in good] + [b"M\xfcller.txt"])
        self.assertEqual(got, [good + ["M\u00fcller.txt"]] * 2)
        old = ["stra\u00dfe.txt", "gr\u00fc\u00dfe.txt", "\u00e4rzte.txt"]
        got = self.of_both(["passw\u00f6rter.csv".encode()] + [n.encode("cp1252") for n in old])
        self.assertEqual(got, [["passw\u00f6rter.csv"] + old] * 2)
        write(self.dir / "a.zip", [Part("\u00e4", b"x"), Part(b"M\x81ller", b"x", own={"flags": 0}, listed={"flags": 0}),
                                   Part(b"B\x94den", b"x", own={"flags": 0}, listed={"flags": 0})])
        self.assertEqual(self.names(self.open("a.zip")), ["\u00e4", "M\u00fcller", "B\u00f6den"])


class TestLimits(Case):
    def test_a_hundred_thousand_names(self):
        n = 100_000
        t = b"".join(block(b"%d" % i) for i in range(n)) + END
        for name, data in (("a.tar", t), ("a.tar.gz", gzip.compress(t, 1))):
            with mock.patch.object(A, "MAX_RATIO", 10 ** 6):
                a = self.open(name, data)
            self.assertEqual((len(a.listed), a.more, a.listed[-1].name), (20_000, 80_000, "19999"))
        with mock.patch.object(U, "MAX_NAMES", 3):
            a = self.open("a.zip", zipped([("%d" % i, b"x") for i in range(9)]))
        self.assertEqual((self.names(a), a.more), (["0", "1", "2"], 6))

    def test_all_that_is_unpacked(self):
        """What lies in front of the limit is there, whatever was asked before, and what goes on is told."""
        files = [("%d" % i, os.urandom(1000) * 100) for i in range(9)]
        data = made(files, tarfile.USTAR_FORMAT)
        with mock.patch.object(A, "MAX_UNPACKED", 500_000):
            for ext, pack in list(PACK.items())[1:]:
                a = self.open("a.tar" + ext, pack(data))
                self.assertEqual((self.names(a), a.more, a.flags), (["0", "1", "2", "3"], 1, ()), ext)
                for no in (3, 0, 3, 3, 1, 2):
                    self.assertEqual(self.get(a, no), files[no][1])
            self.assertEqual(len(self.open("a.tar", data).listed), 9, "nothing is unpacked in a plain one")

    def test_a_ratio(self):
        big = entry(b"zeros", b"\0" * 30_000_000)
        for ext in (".gz", ".bz2", ".xz"):
            a = self.open("a.tar" + ext, PACK[ext](entry() + big + END))
            self.assertEqual((self.names(a), a.more), (["a.txt"], 1), ext)
            self.assertEqual(self.get(a, 0), b"words")
            a = self.open("a" + ext, PACK[ext](b"\0" * 30_000_000))
            self.assertEqual((a.listed[0].why, self.why(self.get, a, 0)), ("ratio", "ratio"), ext)

    def test_a_member(self):
        with mock.patch.multiple(A, MAX_MEMBER=50_000, MAX_INNER=70_000):
            for n, name, why in ((50_000, "a.gz", ""), (50_001, "a.gz", "too_big"), (70_000, "a.zip.gz", ""),
                                 (70_001, "a.zip.gz", "too_big"), (400_000, "a.gz", "too_big")):
                a = self.open(name, gzip.compress(os.urandom(n)))
                self.assertEqual(a.listed[0].why, why, n)
                self.assertGreaterEqual(n, a.listed[0].size)
                self.assertGreater(a.listed[0].size, 50_000 if why else 0)
            a = self.open("a.tar", entry(b"a", b"x" * 50_001) + entry(b"b.zip", b"x" * 50_001) + END)
            self.assertEqual([m.why for m in a.listed], ["too_big", ""])

    def test_an_archive_in_an_archive(self):
        """Each is a file like others, and nothing here opens it: who takes it out opens it, or not."""
        data = b"the innermost"
        for depth in range(3):
            data = zipped((("inner.zip", data),))
        for depth in range(3):
            a = self.open("a.zip", data)
            self.assertEqual(self.names(a), ["inner.zip"])
            data = self.get(a, 0)
        self.assertEqual(data, b"the innermost")
        self.assertEqual(self.names(self.open("a.tar.gz", gzip.compress(made((("a.tar.gz", gzip.compress(made())),))))),
                         ["a.tar.gz"])


class TestAnyBytes(Case):
    def test_a_changed_byte_ends_in_refused_or_a_list(self):
        """No other error and no end that doesn't come, and a member is as long as the list says. Where a checksum is
        over it, it's the same bytes."""
        dice = random.Random(18)
        long = (("n" * 200 + ".txt", b"far"),) + FILES
        base = dict({"a.tar" + e: pack(made(long)) for e, pack in PACK.items()}, **{
            "gnu.tar": made(long, tarfile.GNU_FORMAT), "a.zip": zipped(), "a.gz": gzip.compress(FILES[0][1]),
            "a.bz2": bz2.compress(FILES[0][1]), "a.xz": lzma.compress(FILES[0][1])})
        true = {d for _n, d in long}
        for name, whole in base.items():
            refused = 0
            for _ in range(3000):
                data = bytearray(whole)
                for _ in range(dice.randint(1, 3)):
                    data[dice.randrange(len(data))] = dice.randrange(256)
                if not dice.randrange(10):
                    del data[dice.randrange(len(data)):]
                try:
                    a = self.open(name, bytes(data))
                    for no, m in enumerate(a.listed):
                        if m.why:
                            continue
                        got = self.get(a, no)
                        self.assertEqual(len(got), m.size)
                        if not name.endswith(".tar"):
                            self.assertIn(got, true)
                except U.Refused:
                    refused += 1
                finally:
                    self.forget()
            self.assertGreater(refused, 300, name)

    def test_changed_headers_behind_a_packers_checksum(self):
        dice = random.Random(19)
        whole = made((("n" * 200 + ".txt", b"far"),) + FILES)
        for _ in range(3000):
            data = bytearray(whole)
            at = 512 * dice.randrange(len(data) // 512)
            data[at + dice.randrange(400)] = dice.randrange(256)
            if dice.randrange(4):                        # most have a checksum that is right again
                b = data[at:at + 512]
                b[148:156] = b" " * 8
                data[at + 148:at + 156] = b"%06o\0 " % sum(b)
            try:
                a = self.open("a.tar.gz", gzip.compress(bytes(data), 1))
                for no, m in enumerate(a.listed):
                    if not m.why:
                        self.assertEqual(len(self.get(a, no)), m.size)
            except U.Refused:
                pass
            finally:
                self.forget()

    def open(self, name, data=None):
        self.held = getattr(self, "held", [])
        with mock.patch.object(os, "open", side_effect=self._opened(os.open)):
            return super().open(name, data)

    def _opened(self, real):
        def do(*a, **kw):
            self.held.append(real(*a, **kw))
            return self.held[-1]
        return do

    def forget(self):
        for fd in self.held:
            try:
                os.close(fd)
            except OSError:
                pass                                     # the reader closed it when it refused the file
        self.held.clear()


PEAK = """
import resource, sys
sys.path.insert(0, sys.argv[1])
from hayfind.readers import archive as A, unpack as U
class Out(object):
    n = 0
    def write(self, b):
        self.n += len(b)
A.MAX_RATIO, out, why = int(sys.argv[3]), Out(), ""
try:
    a = A.members(sys.argv[2], sys.argv[2])
    for no, m in enumerate(a.listed):
        if not m.why:
            a.put(no, out)
except U.Refused as e:
    why = e.why
print(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // (1 if sys.platform == "darwin" else 1 / 1024), out.n, why)
"""


class TestMemory(Case):
    def peak(self, name, data, ratio=1000, most=100_000_000):
        got = subprocess.run([sys.executable, "-I", "-B", "-c", PEAK, str(SRC), self.file(name, data), str(ratio)],
                             check=True, timeout=200, stdout=subprocess.PIPE, universal_newlines=True).stdout.split(" ")
        self.assertLess(float(got[0]), most, name)
        return int(got[1]), got[2].strip()

    def test_bombs(self):
        """With the ratio's limit and without it, so that it isn't what keeps the memory small."""
        zeros = b"\0" * (88_000 * 512)
        for ext, pack in (("bz2", bz2.compress), ("xz", lambda d: lzma.compress(d, preset=9))):
            one = pack(zeros)
            self.assertEqual(self.peak("a." + ext, one), (0, ""))
            self.assertEqual(self.peak("a." + ext, one, 10 ** 9), (len(zeros), ""))
            head = pack(block(b"a", 10 * len(zeros)))
            self.assertEqual(self.peak("a.tar." + ext, head + one * 10), (0, ""))
            self.assertEqual(self.peak("a.tar." + ext, head + one * 10, 10 ** 9), (0, ""))
            head = pack(block(b"a", len(zeros)))
            self.assertEqual(self.peak("a.tar." + ext, head + one, 10 ** 9), (len(zeros), ""))

    def test_xz_that_wants_more(self):
        """The dictionary it asks for is what counts, not what it holds."""
        data = os.urandom(1000) * 200_000
        for size, why in ((64 << 20, ""), (256 << 20, "broken")):
            packed = lzma.compress(data, filters=[{"id": lzma.FILTER_LZMA2, "preset": 0, "dict_size": size}])
            got = self.peak("a.xz", packed, 10 ** 9)
            self.assertEqual(got, (0, why), "over MAX_MEMBER, or not opened at all")
        small = lzma.compress(data[:40_000_000], filters=[{"id": lzma.FILTER_LZMA2, "preset": 0, "dict_size": 64 << 20}])
        self.assertEqual(self.peak("a.xz", small, 10 ** 9), (40_000_000, ""))

    def test_many_and_long_names(self):
        t = b"".join(entry(b"L", b"%04d" % (i % 9999) + b"n" * 4000, kind=b"L") + block() for i in range(20_000))
        self.assertEqual(self.peak("a.tar.gz", gzip.compress(t + END, 1), 10 ** 9)[1], "")
        write(self.dir / "a.zip", [Part(b"%05d" % i + b"n" * 1400, b"x", 0) for i in range(22_000)])
        self.assertEqual(self.peak("a.zip", (self.dir / "a.zip").read_bytes(), most=130_000_000)[1], "",
                         "its list is as long as unpack.py takes one")


SLOW = """

import time as _time
_read, _give, _list = _Packed._next, _Archive.put, members

def _once(what, out=None):
    \"\"\"The clock runs out over this the first time it is asked.\"\"\"
    mark = %r + "/" + what
    if not os.path.exists(mark):
        open(mark, "x").close()
        if out:
            out.write(b"half of it")
            out.flush()
        _time.sleep(60)

def _next(self):
    _time.sleep(0.01)
    return _read(self)

def _put(self, no, out):
    if no in (3, 7):
        _once(str(no), out)
    _give(self, no, out)

def members(path, name):
    _once("list")
    return _list(path, name)

_Packed._next, _Archive.put = _next, _put
"""


class TestThroughTheRunner(Case):
    def setUp(self):
        super().setUp()
        RP.open_wall(self)

    def all_of(self, path):
        """The members the way the main process takes them: on NotLooked it opens the archive anew and goes on with the
        number it had reached."""
        got, at, runs = [], 0, 0
        while runs < 60:
            runs += 1
            try:
                with R.members(K.KINDS[K.ending(path)], path, path) as a:
                    while at < len(a.list.members):
                        try:
                            copy = a.take(at, ".txt")[0]
                            got.append((at, a.list.members[at].name, Path(copy).read_bytes()))
                            os.unlink(copy)
                        except R.NotRead:
                            got.append((at, "not read"))
                        at += 1
                    return got, runs
            except R.NotLooked:
                continue
        self.fail("it never ends")

    def test_the_list_and_the_copies(self):
        files = (("../a.txt", b"one"), ("Letters/b.txt", b"two" * 90_000), ("node_modules/.env", b"three"))
        for name, data in [("a.zip", zipped(files))] + [("a.tar" + e, p(made(files))) for e, p in PACK.items()]:
            with self.subTest(name):
                got, runs = self.all_of(self.file(name, data))
                self.assertEqual(got, [(0, "a.txt", b"one"), (1, "Letters/b.txt", b"two" * 90_000),
                                       (2, "node_modules/.env", b"three")])
                self.assertEqual(runs, 1)
                with R.members(K.KINDS[K.ending(name)], str(self.dir / name), name) as a:
                    self.assertEqual((a.list.members[1].date, a.list.members[1].size), (WHEN, 270_000))
                os.unlink(self.dir / name)
                self.assertEqual(os.listdir(self.dir), [], "nothing is left of it")

    def test_flags(self):
        locked = {"own": {"flags": 1}, "listed": {"flags": 1}}
        write(self.dir / "locked.zip", [Part("a", b"x", **locked)])
        self.file("torn.zip", zipped()[:-30])
        self.file("torn.tar.gz", gzip.compress(made())[:-9])
        self.file("page.tar", b"<html>")
        for name, flag in (("locked.zip", "locked"), ("torn.zip", "unreadable"), ("torn.tar.gz", "unreadable"),
                           ("page.tar", "unreadable")):
            with R.members(K.KINDS[K.ending(name)], str(self.dir / name), name) as a:
                self.assertEqual(a.list, child.Members(flags=(flag,)))

    def test_a_slower_reader_gives_the_same_members(self):
        """The clock stops it over the list and over two members, and what comes out in the end is the same."""
        files = [("%02d.txt" % i, os.urandom(200) * 400) for i in range(12)]
        path = self.file("a.tar.gz", gzip.compress(made(files)))
        want, runs = self.all_of(path)
        self.assertEqual(([g[2] for g in want], runs), ([d for _n, d in files], 1))
        text = (Path(SRC) / "hayfind" / "readers" / "archive.py").read_text(encoding="utf-8")
        RP.readers(self, archive=text + SLOW % str(RP.tmpdir(self)))
        with mock.patch.object(R, "SECONDS", 4):
            got, runs = self.all_of(path)
        self.assertEqual(got, want)
        self.assertGreaterEqual(runs, 4)

    def test_a_member_that_fails_doesnt_hide_the_next(self):
        write(self.dir / "a.zip", [Part("a", b"x" * 99, crc=7), Part("b", b"x", 12), Part("c", b"fine")])
        self.assertEqual(self.all_of(str(self.dir / "a.zip"))[0], [(0, "not read"), (1, "not read"), (2, "c", b"fine")])


if __name__ == "__main__":
    unittest.main()
