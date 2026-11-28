"""test_s_gpu_owner_write.py: how the GPU lock's label files are written (gpu._write_json), on /usr/bin/python3 (3.9).

    scripts/run-tests.sh test_s_gpu_owner_write

gpu.owner.json and yield.request are written through "<file>.<pid>.tmp" and renamed into place, so a reader never
sees half a file. The temporary name is made new and never opened through a link:
- a normal write lands whole, 0600, with no temporary file left, and replaces the file that was there;
- a symlink planted at the temporary name, to a file or to nothing, is refused (FileExistsError), and nothing it
  points at is written or made; the file being written is left as it was;
- a folder or a FIFO there is refused at once, without waiting on the FIFO;
- a regular file of this account's own left there (a process of this pid died between its write and its rename)
  is removed and the write goes on; a hard link there is only unlinked, so the file it shares is left as it was;
  one this account doesn't own (os.geteuid patched to another id) is refused and left;
- GpuLock.acquire writes its owner label through it, and a planted temporary name stops that label and leaves the
  lock free (not held, open to the next taker), as any label that can't be written does (a full disk, an
  interrupt).

No real state, no model: every folder is a temp folder under /tmp. test_v_gpu_owner_write runs the same tests on
the venv's Python. stdlib only.
"""
from __future__ import annotations

import errno
import fcntl
import json
import os
import shutil
import signal
import stat
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from _harness import require_temp_home, temp_tree   # noqa: E402

_T = temp_tree("hf-gw-")
os.environ.setdefault("HAYFIND_FAKE_MODELS", "1")
os.environ.setdefault("HAYFIND_DRY_MAIL", "1")
require_temp_home("test_s_gpu_owner_write")

from hayfind import common as C            # noqa: E402
from hayfind import gpu as G               # noqa: E402

DATA = {"pid": 4242, "role": "embed", "models": ["test-model@00000000"], "started": "2026-01-01T00:00:00+00:00"}


class _Timeout(Exception):
    pass


def _alarm(signum, frame):
    raise _Timeout("the write waited")


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = Path(os.path.realpath(tempfile.mkdtemp(prefix="hf-gw-", dir="/tmp")))
        self.addCleanup(shutil.rmtree, str(self.dir), True)
        os.chmod(str(self.dir), 0o700)
        self.path = self.dir / "gpu.owner.json"
        self.tmp = "%s.%d.tmp" % (self.path, os.getpid())
        self.outside = Path(os.path.realpath(tempfile.mkdtemp(prefix="hf-gw-out-", dir="/tmp")))
        self.addCleanup(shutil.rmtree, str(self.outside), True)

    def write(self, data=None):
        G._write_json(self.path, DATA if data is None else data)

    def read(self, p=None):
        with open(str(p or self.path)) as f:
            return json.load(f)

    def names(self):
        return sorted(os.listdir(str(self.dir)))


class TestNormalWrite(Base):
    def test_a_write_lands_whole_and_private(self):
        self.write()
        self.assertEqual(self.read(), DATA)
        self.assertEqual(stat.S_IMODE(os.stat(str(self.path)).st_mode), 0o600)
        self.assertEqual(self.names(), ["gpu.owner.json"])
        with open(str(self.path)) as f:
            self.assertEqual(f.read(), json.dumps(DATA, sort_keys=True))

    def test_it_replaces_the_file_that_was_there(self):
        self.write({"pid": 1})
        self.write()
        self.assertEqual(self.read(), DATA)
        self.assertEqual(self.names(), ["gpu.owner.json"])

    def test_a_large_label_lands_whole(self):
        big = dict(DATA, models=["m%05d@00000000" % i for i in range(20000)])
        self.write(big)
        self.assertEqual(self.read(), big)

    def test_a_symlink_at_the_file_itself_is_replaced_not_followed(self):
        target = self.outside / "elsewhere.json"
        target.write_text("unchanged")
        os.symlink(str(target), str(self.path))
        self.write()
        self.assertFalse(os.path.islink(str(self.path)))
        self.assertEqual(self.read(), DATA)
        self.assertEqual(target.read_text(), "unchanged")


class TestPlantedTemporaryName(Base):
    def assert_refused(self, before_names):
        with self.assertRaises(FileExistsError):
            self.write()
        self.assertEqual(self.names(), before_names)

    def test_a_symlink_to_a_file_is_refused_and_the_file_untouched(self):
        target = self.outside / "planted-target"
        target.write_text("unchanged")
        os.chmod(str(target), 0o644)
        before = os.stat(str(target))
        os.symlink(str(target), self.tmp)
        self.assert_refused(sorted([os.path.basename(self.tmp)]))
        self.assertEqual(target.read_text(), "unchanged")
        after = os.stat(str(target))
        self.assertEqual((after.st_size, after.st_mtime_ns, stat.S_IMODE(after.st_mode)),
                         (before.st_size, before.st_mtime_ns, 0o644))
        self.assertTrue(os.path.islink(self.tmp))
        self.assertFalse(os.path.exists(str(self.path)))

    def test_a_symlink_to_nothing_makes_nothing(self):
        target = self.outside / "would-be-made"
        os.symlink(str(target), self.tmp)
        self.assert_refused(sorted([os.path.basename(self.tmp)]))
        self.assertFalse(os.path.lexists(str(target)))
        self.assertEqual(os.listdir(str(self.outside)), [])

    def test_the_file_being_written_is_left_as_it_was(self):
        self.write({"pid": 1})
        target = self.outside / "planted-target"
        target.write_text("unchanged")
        os.symlink(str(target), self.tmp)
        self.assert_refused(sorted(["gpu.owner.json", os.path.basename(self.tmp)]))
        self.assertEqual(self.read(), {"pid": 1})
        self.assertEqual(target.read_text(), "unchanged")

    def test_a_folder_there_is_refused(self):
        os.mkdir(self.tmp, 0o700)
        self.assert_refused(sorted([os.path.basename(self.tmp)]))
        self.assertTrue(os.path.isdir(self.tmp))

    def test_a_fifo_there_is_refused_without_waiting(self):
        os.mkfifo(self.tmp, 0o600)
        old = signal.signal(signal.SIGALRM, _alarm)
        self.addCleanup(signal.signal, signal.SIGALRM, old)
        signal.alarm(10)
        try:
            self.assert_refused(sorted([os.path.basename(self.tmp)]))
        finally:
            signal.alarm(0)
        self.assertTrue(stat.S_ISFIFO(os.lstat(self.tmp).st_mode))

    def test_a_file_of_another_account_is_refused_and_left(self):
        with open(self.tmp, "w") as f:
            f.write("not ours")
        other = os.geteuid() + 1
        with mock.patch("os.geteuid", return_value=other):
            self.assert_refused(sorted([os.path.basename(self.tmp)]))
        with open(self.tmp) as f:
            self.assertEqual(f.read(), "not ours")


class TestLeftBehind(Base):
    def test_our_own_stale_file_is_removed_first(self):
        with open(self.tmp, "w") as f:
            f.write('{"half": ')
        self.write()
        self.assertEqual(self.read(), DATA)
        self.assertEqual(self.names(), ["gpu.owner.json"])

    def test_a_hard_link_there_is_only_unlinked(self):
        shared = self.dir / "shared-file"
        shared.write_text("unchanged")
        os.link(str(shared), self.tmp)
        self.write()
        self.assertEqual(self.read(), DATA)
        self.assertEqual(shared.read_text(), "unchanged")
        self.assertEqual(os.stat(str(shared)).st_nlink, 1)
        self.assertEqual(self.names(), ["gpu.owner.json", "shared-file"])


class TestThroughTheLock(Base):
    def setUp(self):
        super(TestThroughTheLock, self).setUp()
        gpu = SimpleNamespace(lock=self.dir / "gpu.lock", owner=self.path, yield_req=self.dir / "yield.request")
        for p in (mock.patch.object(C, "GPU_DIR", self.dir), mock.patch.object(C, "GPU", gpu)):
            p.start()
            self.addCleanup(p.stop)

    def test_acquire_writes_its_owner_label(self):
        lk = G.GpuLock("check", ["test-model@00000000"])
        self.assertTrue(lk.acquire(0))
        self.addCleanup(lk.release)
        got = self.read()
        self.assertEqual((got["pid"], got["role"], got["models"]), (os.getpid(), "check", ["test-model@00000000"]))
        self.assertFalse(os.path.lexists(self.tmp))

    def assert_lock_free(self, lk):
        self.assertFalse(lk.held)
        self.assertEqual((lk.fd, lk.started), (None, None))
        fd = os.open(str(self.dir / "gpu.lock"), os.O_RDWR)     # another opener takes it at once
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            fcntl.flock(fd, fcntl.LOCK_UN)
        finally:
            os.close(fd)

    def test_a_planted_name_stops_the_label(self):
        target = self.outside / "planted-target"
        target.write_text("unchanged")
        os.symlink(str(target), self.tmp)
        lk = G.GpuLock("check", ["test-model@00000000"])
        self.addCleanup(lk.release)
        with self.assertRaises(FileExistsError):
            lk.acquire(0)
        self.assertEqual(target.read_text(), "unchanged")
        self.assertFalse(os.path.exists(str(self.path)))
        self.assert_lock_free(lk)
        os.unlink(self.tmp)                              # the planted name gone, the next taker gets the lock
        nxt = G.GpuLock("check", ["test-model@00000000"])
        self.assertTrue(nxt.acquire(0))
        self.addCleanup(nxt.release)
        self.assertEqual(self.read()["pid"], os.getpid())

    def test_any_label_that_cant_be_written_leaves_the_lock_free(self):
        for err in (OSError(errno.ENOSPC, "No space left on device"), KeyboardInterrupt()):
            with self.subTest(error=type(err).__name__):
                lk = G.GpuLock("check", ["test-model@00000000"])
                self.addCleanup(lk.release)
                with mock.patch.object(G, "_write_json", side_effect=err):
                    with self.assertRaises(type(err)):
                        lk.acquire(0)
                self.assert_lock_free(lk)
                self.assertFalse(os.path.lexists(str(self.path)))


if __name__ == "__main__":
    unittest.main()
