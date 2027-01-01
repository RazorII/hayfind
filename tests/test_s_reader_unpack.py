"""test_s_reader_unpack.py: the ZIP reader (readers/unpack.py) opens honest files and refuses ones that lie.

    scripts/run-tests.sh test_s_reader_unpack

Every file is made here, the hostile ones byte by byte (_zip_parts.py). Each test names the one word Refused gives, so
a check that is taken out shows as another word or none.
"""
from __future__ import annotations

import contextlib
import io
import os
import random
import signal
import struct
import subprocess
import sys
import tempfile
import unittest
import zipfile
import zlib
from pathlib import Path
from unittest import mock

from _harness import SRC, require_temp_home, temp_tree
_T = temp_tree("ls-unpack-")
require_temp_home("test_s_reader_unpack")

from _zip_parts import FULL, Part, deflate, write  # noqa: E402

from hayfind.readers import unpack as U  # noqa: E402

TEXT = b"<row>an invented order of forty chairs</row>" * 50


@contextlib.contextmanager
def within(seconds):
    """Ends what takes longer: a read that never ends fails its test and doesn't hold up the run."""
    def late(_signum, _frame):
        raise AssertionError("no end after %d seconds" % seconds)
    before = signal.signal(signal.SIGALRM, late)
    signal.setitimer(signal.ITIMER_REAL, seconds)
    try:
        yield
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, before)


def everything(package, part):
    out = io.BytesIO()
    with within(5), package.open(part) as s:
        for b in iter(s.read, b""):
            out.write(b)
    return out.getvalue()


class Case(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.path = os.path.join(d.name, "a.zip")

    def package(self, **kw):
        p = U.Package(self.path, **kw)
        self.addCleanup(p.close)
        return p

    def refused(self, why, parts=None, **kw):
        """The file is refused when it is opened."""
        if parts is not None:
            write(self.path, parts, **kw)
        with self.assertRaises(U.Refused) as c:
            self.package()
        self.assertEqual(c.exception.why, why)

    def refused_reading(self, why, parts):
        """The list is taken, the part "a" is refused while it is opened or read."""
        write(self.path, parts)
        p = self.package()
        with self.assertRaises(U.Refused) as c:
            everything(p, "a")
        self.assertEqual(c.exception.why, why)


class TestHonest(Case):
    def test_stored_and_deflated(self):
        write(self.path, [Part("a.xml", TEXT), Part("dir/", method=0), Part("dir/b.xml", TEXT, 0), Part("empty", b""),
                          Part("none", b"", 0)])
        p = self.package()
        self.assertEqual(p.names(), ["a.xml", "dir/b.xml", "empty", "none"])
        self.assertEqual([everything(p, n) for n in p.names()], [TEXT, TEXT, b"", b""])
        self.assertIn("a.xml", p)
        self.assertNotIn("b.xml", p)

    def test_an_open_file(self):
        """By its number, from its start wherever it is read; it is as before afterwards."""
        write(self.path, [Part("a.xml", TEXT)])
        with open(self.path, "rb") as f:
            f.seek(7)
            with U.Package(f.fileno()) as p:
                self.assertEqual(everything(p, "a.xml"), TEXT)
            at, rest = f.tell(), f.read()
            f.seek(0)
            self.assertEqual((at, rest), (7, f.read()[7:]))

    def test_sizes_behind_the_data(self):
        write(self.path, [Part("a", TEXT, later=True), Part("b", TEXT, 0, later=True), Part("c", TEXT)])
        p = self.package()
        self.assertEqual([everything(p, n) for n in p.names()], [TEXT] * 3)

    def test_zip64(self):
        write(self.path, [Part("a", TEXT, wide=True), Part("b", TEXT, wide=True, later=True)], wide_end=True)
        p = self.package()
        self.assertEqual([everything(p, n) for n in p.names()], [TEXT] * 2)

    def test_a_comment_gaps_and_an_empty_file(self):
        write(self.path, [Part("a", TEXT, gap=b"\0" * 40), Part("b", TEXT)], comment=b"made by hand PK\5\6 " + b"x")
        p = self.package()
        self.assertEqual([everything(p, n) for n in p.names()], [TEXT] * 2)
        write(self.path, [])
        self.assertEqual(self.package().names(), [])

    def test_names(self):
        write(self.path, [Part("Überblick.xml", TEXT), Part("Σχέδιο", TEXT), Part(b"\x81ber", TEXT, own={"flags": 0},
                                                                                listed={"flags": 0})])
        self.assertEqual(self.package().names(), ["Überblick.xml", "Σχέδιο", "über"])

    def test_pythons_zipfile_and_the_macs_own_tools(self):
        with zipfile.ZipFile(self.path, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("a", TEXT)
            with z.open("b", "w", force_zip64=True) as f:
                f.write(TEXT)
        with open(self.path, "rb") as f:
            seekable = f.read()

        class Pipe(io.RawIOBase):                        # can't go back, so the sizes stand behind the data
            def __init__(self):
                self.got = b""

            def writable(self):
                return True

            def write(self, b):
                self.got += bytes(b)
                return len(b)
        pipe = Pipe()
        with zipfile.ZipFile(pipe, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("a", TEXT)
            z.writestr("b", TEXT)
        for data in (seekable, pipe.got):
            Path(self.path).write_bytes(data)
            p = self.package()
            self.assertEqual({n: everything(p, n) for n in p.names()}, {"a": TEXT, "b": TEXT})
        src = Path(self.path).parent / "folder"
        src.mkdir()
        (src / "a").write_bytes(TEXT)
        (src / "none").write_bytes(b"")
        for argv in (["/usr/bin/ditto", "-c", "-k", str(src), self.path], ["/usr/bin/zip", "-qr", self.path, "."]):
            if not os.path.exists(argv[0]):
                continue
            os.unlink(self.path)
            subprocess.run(argv, cwd=str(src), check=True, timeout=60)
            p = self.package()
            # ditto adds a file of attributes for each
            got = sorted(everything(p, n) for n in p.names() if "._" not in n)
            self.assertEqual(got, [b"", TEXT], argv[0])

    def test_two_parts_read_in_turns(self):
        a, b = os.urandom(200_000), TEXT * 100
        write(self.path, [Part("a", a, 0), Part("b", b)])
        p = self.package()
        with p.open("a") as x, p.open("b") as y:
            got = [b"", b""]
            for _ in range(4000):
                got[0] += x.read(1000)
                got[1] += y.read(777)
        self.assertEqual(got, [a, b])

    def test_reads_come_in_pieces(self):
        write(self.path, [Part("a", TEXT * 1000)])
        with self.package().open("a") as s:
            self.assertEqual(len(s.read(10)), 10)
            self.assertLessEqual(len(s.read(10 ** 9)), U.PIECE)
            for n in (-1, None):
                self.assertRaises(ValueError, s.read, n)


class TestStructure(Case):
    def test_no_zip_at_all(self):
        for data in (b"", b"PK", b"PK\3\4" + b"x" * 100, b"\xd0\xcf\x11\xe0" * 300):
            Path(self.path).write_bytes(data)
            self.refused("not_zip")

    def test_cut_short_or_longer(self):
        write(self.path, [Part("a", TEXT)])
        whole = Path(self.path).read_bytes()
        Path(self.path).write_bytes(whole[:-1])
        self.refused("not_zip")
        Path(self.path).write_bytes(whole + b"\0")
        self.refused("not_zip")

    def test_something_in_front(self):
        self.refused("broken", [Part("a", TEXT)], front=b"#!/bin/sh\n")    # its places counted from the file's start
        self.refused("broken", [Part("a", TEXT)], front=b"PK\3\4 and more")
        write(self.path, [Part("a", TEXT)])                                       # and counted from the first part
        Path(self.path).write_bytes(b"#!/bin/sh\n" + Path(self.path).read_bytes())
        self.refused("broken")

    def test_the_last_record_lies(self):
        parts = [Part("a", TEXT), Part("b", TEXT)]
        for end in ({"count": 1}, {"count": 3}, {"start": 0}, {"length": 10}, {"start": FULL}):
            for wide in (False, True):
                self.refused("broken", parts, end=end, wide_end=wide)

    def test_the_last_records_changed_byte_by_byte(self):
        """(which record, the place in it, what stands there, the word). The zip64 record is 56 bytes long, its
        locator 20."""
        write(self.path, [Part("a", TEXT)], wide_end=True)
        whole = Path(self.path).read_bytes()
        last, locator, wide = len(whole) - 22, len(whole) - 42, len(whole) - 98
        for at, new, why in ((last + 8, b"\0\0", "disagrees"), (wide + 24, b"\2", "broken"),
                             (wide + 16, b"\1", "disagrees"), (wide, b"PK\6\5", "broken"),
                             (wide + 4, b"\x2d", "broken"),
                             (locator + 4, b"\1", "broken"),
                             (locator + 16, b"\2", "broken"), (locator + 8, struct.pack("<Q", len(whole)), "broken"),
                             (locator, b"PK\0\0", "broken")):
            Path(self.path).write_bytes(whole[:at] + new + whole[at + len(new):])
            with self.subTest(at=at - wide):
                self.refused(why)
        write(self.path, [Part("a", TEXT)])
        whole = Path(self.path).read_bytes()
        Path(self.path).write_bytes(whole[:-14] + b"\2" + whole[-13:])              # parts in this file, and in all
        self.refused("broken")

    def test_a_zip64_record_that_disagrees(self):
        write(self.path, [Part("a", TEXT)], wide_end=True)
        data = bytearray(Path(self.path).read_bytes())
        data[-14:-10] = struct.pack("<2H", 5, 5)
        Path(self.path).write_bytes(data)
        self.refused("disagrees")

    def test_the_two_headers_disagree(self):
        for own in ({"name": b"b"}, {"method": 0}, {"crc": 7}, {"size": 7}, {"packed": 7}, {"flags": 1}):
            self.refused("disagrees", [Part("a", TEXT, own=own)])
        self.refused("disagrees", [Part("a", TEXT, later=True, own={"size": 7})])

    def test_overlap(self):
        two = [Part("a", TEXT), Part("a", TEXT, listed={"start": 0})]
        write(self.path, two)
        with self.assertRaises(U.Refused) as c:                                   # an archive may repeat a name
            self.package(archive=True)
        self.assertEqual(c.exception.why, "overlap")
        inner = Part("b", b"x" * 20, 0)                                           # b lies whole inside a
        from _zip_parts import own_header
        data = own_header(inner) + inner.packed
        inside = 30 + 1
        write(self.path, [Part("a", data, 0), Part("b", b"x" * 20, 0, listed={"start": inside})])
        self.refused("overlap")

    def test_a_part_that_reaches_into_the_list(self):
        long = {"packed": 60, "size": 60}
        self.refused("overlap", [Part("a", b"x" * 20, 0, own=long, listed=long)])

    def test_a_part_beyond_the_file(self):
        huge = 2 ** 64 - 1
        extra = {"size": FULL, "packed": FULL, "extra": struct.pack("<2H2Q", 1, 16, huge, huge)}
        self.refused("overlap", [Part("a", b"x", 0, own=extra, listed=extra)])
        self.refused("broken", [Part("a", b"x", 0, listed={"start": 1 << 30})])
        self.refused("broken", [Part("a", b"x", 0, listed={"size": FULL})])       # no field that says more

    def test_many_parts_that_share_one_long_extra_field(self):
        """Each header says that its extra field reaches over all the others. No more is read than the file holds."""
        n, zeros, tail = 300, 40_000, struct.pack("<2H2Q", 1, 16, 5, 5)
        each = 30 + 8 + 4
        local, central = b"", b""
        for i in range(n):
            left = n * each + zeros + len(tail) - i * each - 38
            local += struct.pack("<4s5H3L2H", b"PK\3\4", 45, 0, 0, 0, 0, 0, FULL, FULL, 8, left) + b"%08d" % i
            local += struct.pack("<2H", 0x7777, left - 4 - len(tail))
            central += struct.pack("<4s6H3L5H2L", b"PK\1\2", 45, 45, 0, 0, 0, 0, 0, 0, 0, 8, 0, 0, 0, 0, 0,
                                   i * each) + b"%08d" % i
        data = local + b"\0" * zeros + tail
        end = struct.pack("<4s4H2LH", b"PK\5\6", 0, 0, n, n, len(central), len(data), 0)
        with open(self.path, "wb") as f:
            f.write(data + central + end)
        read, real = [], U.Package._read
        with mock.patch.object(U.Package, "_read", lambda p, at, m: read.append(m) or real(p, at, m)):
            self.refused("overlap")
        self.assertLess(sum(read), 2 * len(data + central))

    def test_a_field_of_many_fields(self):
        wide, other = struct.pack("<2H2Q", 1, 16, 5, 5), struct.pack("<2H", 0x7777, 0)
        self.assertEqual(U._wide(other * (U.MAX_FIELDS - 1) + wide, (FULL, FULL)), (5, 5))
        with self.assertRaises(U.Refused):
            U._wide(other * U.MAX_FIELDS + wide, (FULL, FULL))

    def test_reading_the_list_can_be_ended(self):
        write(self.path, [Part("a%d" % i, b"x", 0) for i in range(600)])
        asked = []
        self.package(heed=lambda: asked.append(1))
        self.assertEqual(len(asked), 6)

    def test_names_twice_or_odd(self):
        self.refused("twice", [Part("a", TEXT), Part("a", b"another text")])
        self.refused("broken", [Part("", TEXT)])
        self.refused("broken", [Part(b"a\0b", TEXT)])
        self.refused("broken", [Part("a" * (U.MAX_NAME + 1), TEXT)])
        bad = {"flags": 0x800}
        self.refused("broken", [Part(b"\xff\xfe", TEXT, own=bad, listed=bad)])

    def test_too_many_names(self):
        with mock.patch.object(U, "MAX_NAMES", 5):
            write(self.path, [Part("n%d" % i) for i in range(5)])
            self.assertEqual(len(self.package().names()), 5)
            self.refused("too_many", [Part("n%d" % i) for i in range(6)])
        with mock.patch.object(U, "MAX_LIST", 100):
            self.refused("too_many", [Part("n%d" % i) for i in range(6)])

    def test_a_hundred_thousand_names(self):
        write(self.path, [Part("part%d.xml" % i, b"", 0) for i in range(100_000)], wide_end=True)
        self.refused("too_many")
        p = self.package(archive=True)
        self.assertEqual((len(p.entries()), p.more), (U.MAX_NAMES, 100_000 - U.MAX_NAMES))


class TestParts(Case):
    def test_encrypted(self):
        for bit in (0x1, 0x41, 0x2000):
            both = {"flags": bit}
            self.refused("encrypted", [Part("a", TEXT, own=both, listed=both)])

    def test_other_methods(self):
        self.refused("method", [Part("a", TEXT, 12)])
        self.refused("method", [Part("a", TEXT, 14)])
        both = {"flags": 0x20}
        self.refused("method", [Part("a", TEXT, own=both, listed=both)])

    def test_sizes_that_arent_true(self):
        for size in (len(TEXT) - 1, len(TEXT) + 1, 0):
            self.refused_reading("size", [Part("a", TEXT, size=size)])
        self.refused("size", [Part("a", TEXT, 0, size=len(TEXT) + 1)])
        self.refused_reading("size", [Part("a", TEXT, packed=deflate(TEXT) + b"more")])
        data = os.urandom(U.PIECE - 5)                                            # one block that ends with a piece
        packed = struct.pack("<B2H", 1, len(data), len(data) ^ 0xFFFF) + data
        write(self.path, [Part("a", data, packed=packed)])
        self.assertEqual(everything(self.package(), "a"), data)
        self.refused_reading("size", [Part("a", data, packed=packed + b"more")])

    def test_no_byte_beyond_the_said_size_comes_out(self):
        write(self.path, [Part("a", TEXT * 1000, size=100)])
        with self.package().open("a") as s, self.assertRaises(U.Refused):
            s.read()

    def test_damaged_data(self):
        self.refused_reading("broken", [Part("a", TEXT, crc=7)])
        self.refused_reading("broken", [Part("a", TEXT, 0, crc=7)])
        self.refused_reading("broken", [Part("a", TEXT, packed=deflate(TEXT)[:-9])])
        self.refused_reading("broken", [Part("a", TEXT, packed=b"\xff" * 50)])
        self.refused_reading("broken", [Part("a", TEXT, packed=b"")])

    def test_a_part_that_unpacks_to_too_much(self):
        z = zlib.compressobj(9, zlib.DEFLATED, -15)
        zeros = b"\0" * 10_000_000
        packed = z.compress(zeros) + z.flush()
        self.assertGreater(len(zeros), 1000 * len(packed))
        self.refused_reading("ratio", [Part("a", packed=packed, size=len(zeros), crc=zlib.crc32(zeros))])
        write(self.path, [Part("a", b"\0" * 900_000)])                              # small ones may
        self.assertEqual(len(everything(self.package(), "a")), 900_000)

    def test_the_whole_files_bytes_are_counted(self):
        write(self.path, [Part("a", TEXT), Part("b", TEXT)])
        with mock.patch.object(U, "MAX_UNPACKED", 3 * len(TEXT)):
            p = self.package()
            for n in ("a", "b", "a"):
                everything(p, n)
            with self.assertRaises(U.Refused) as c:
                everything(p, "b")
        self.assertEqual(c.exception.why, "too_big")

    def test_a_part_that_isnt_there(self):
        write(self.path, [Part("a", TEXT)])
        with self.assertRaises(U.Refused) as c:
            self.package().open("salary of an invented person.xml")
        self.assertEqual(c.exception.why, "missing")
        self.assertNotIn("salary", str(c.exception))

    def test_a_disk_error_isnt_the_files_fault(self):
        self.assertRaises(OSError, U.Package, self.path + ".none")
        write(self.path, [Part("a", os.urandom(500_000), 0)])
        p = self.package()
        s = p.open("a")
        os.truncate(self.path, 1000)
        self.assertRaises(OSError, lambda: [s.read() for _ in range(20)])


class TestArchive(Case):
    def test_what_isnt_read_is_still_listed(self):
        locked = {"flags": 1}
        write(self.path, [Part("a", TEXT), Part("locked", TEXT, own=locked, listed=locked), Part("odd", TEXT, 12),
                          Part("a", b"the second"), Part("dir/", method=0)])
        p = self.package(archive=True)
        es = p.entries()
        self.assertEqual([e.name for e in es], ["a", "locked", "odd", "a", "dir/"])
        self.assertEqual([everything(p, es[0]), everything(p, es[3]), everything(p, "a")], [TEXT, b"the second", TEXT])
        self.assertEqual((es[0].size, es[0].date, es[0].mode), (len(TEXT), (2026, 3, 14, 9, 32, 0), 0o100644))
        for i, why in ((1, "encrypted"), (2, "method")):
            with self.assertRaises(U.Refused) as c:
                p.open(es[i])
            self.assertEqual(c.exception.why, why)


class TestAnyBytes(Case):
    def test_a_changed_byte_ends_in_refused_or_the_same_text(self):
        """No other error, and never another text: each run changes a few bytes of an honest file."""
        dice = random.Random(18)
        write(self.path, [Part("a", TEXT), Part("b", TEXT, 0, later=True), Part("c", TEXT, wide=True)], wide_end=True)
        whole, refused = Path(self.path).read_bytes(), 0
        for _ in range(3000):
            data = bytearray(whole)
            for _ in range(dice.randint(1, 3)):
                data[dice.choice((dice.randrange(len(data)), -dice.randint(1, 400)))] = dice.randrange(256)
            Path(self.path).write_bytes(data)
            try:
                with U.Package(self.path) as p:
                    for n in p.names():
                        self.assertEqual(everything(p, n), TEXT)
            except U.Refused:
                refused += 1
        self.assertGreater(refused, 1000)


PEAK = """
import resource, sys
sys.path.insert(0, sys.argv[1])
from hayfind.readers import unpack as U
def peak():
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // (1 if sys.platform == "darwin" else 1 / 1024)
before, n = peak(), 0
with U.Package(sys.argv[2]) as p, p.open("a") as s:
    for b in iter(s.read, b""):
        n += len(b)
print(n, int(peak() - before))
"""


class TestMemory(Case):
    def test_a_large_part_costs_no_memory(self):
        block = (b"a line of an invented table, " * 40 + os.urandom(64)) * 800
        z, crc, packed = zlib.compressobj(6, zlib.DEFLATED, -15), 0, []
        for _ in range(100):
            packed.append(z.compress(block))
            crc = zlib.crc32(block, crc)
        packed.append(z.flush())
        write(self.path, [Part("a", packed=b"".join(packed), size=100 * len(block), crc=crc)])
        out = subprocess.run([sys.executable, "-I", "-B", "-c", PEAK, str(SRC), self.path], check=True, timeout=120,
                             stdout=subprocess.PIPE).stdout.split()
        self.assertEqual(int(out[0]), 100 * len(block))
        self.assertLess(int(out[1]), 10_000_000, "reading %d MB" % (100 * len(block) // 10 ** 6))


if __name__ == "__main__":
    unittest.main()
