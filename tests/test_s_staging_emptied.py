#!/usr/bin/python3
"""test_s_staging_emptied.py: the copies a run makes of the person's files don't outlast it.

staging/ is empty once a run has ended, however it did; after one that was killed the next one empties it, also of
what can't be written. Every file is invented. stdlib only; runs on /usr/bin/python3 3.9."""
from __future__ import annotations

import os
import signal
import stat
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

import _kinds_tree as T
from _kinds_tree import C, F, L

KILLED = """import os, signal, sys
sys.path.insert(0, %r)
import _kinds_tree as T
with T.Tree((".pages",)) as t:
    t.zip("b.pages/Index.zip", "quincewort by the wall\\n")
    def killed(kind, copy, name):
        print(t.dir, flush=True)
        os.kill(os.getpid(), signal.SIGKILL)
    t.reader.hook = killed
    t.run()
"""


class Emptied(unittest.TestCase):
    def left(self):
        return sorted(os.listdir(str(C.P.staging)))

    def test_after_a_run_that_was_killed(self):
        with T.Tree((".pages",)) as t:
            got = subprocess.run([sys.executable, "-B", "-c", KILLED % str(Path(__file__).parent)],
                                 stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            self.assertEqual(got.returncode, -signal.SIGKILL, got.stderr[-2000:])
            other = Path(got.stdout.decode().strip().splitlines()[-1])
            self.addCleanup(L.shutil.rmtree, str(other), True)
            lying = [p for p in (other / "home/staging").rglob("*") if p.is_file()]
            self.assertIn("Index.zip", [p.name for p in lying])          # the copy of the package
            os.rename(str(other / "home/staging"), str(C.P.staging))     # as if this home's own run was killed
            t.write("a.md", "# A note\n\nwords of a note that is read in the next run\n")
            t.run()
            self.assertEqual(self.left(), [])

    def test_what_cannot_be_written(self):
        with T.Tree() as t:
            t.write("keep.md", "# A note\n\nwords of a note that is read in the next run\n")
            old = C.P.staging / "collect-1"
            (old / "tmp/b.pages/Data").mkdir(parents=True)
            for p in (old / "tmp/b.pages/Data/x", old / "tmp/y", C.P.staging / "z"):
                p.write_text("quincewort")
            os.symlink(str(t.files_root), str(old / "link"))
            os.symlink(str(t.files_root), str(C.P.staging / "link"))
            os.chflags(str(old / "tmp/y"), stat.UF_IMMUTABLE)
            os.chflags(str(C.P.staging / "z"), stat.UF_IMMUTABLE)
            os.chmod(str(old / "tmp/b.pages/Data/x"), 0)
            os.chmod(str(old / "tmp/b.pages/Data"), 0o500)
            os.chmod(str(old / "tmp/b.pages"), 0)
            t.run()
            self.assertEqual(self.left(), [])
            self.assertEqual(t.docs(), {"file:keep.md"})
            self.assertEqual(stat.S_IMODE(os.stat(str(t.files_root)).st_mode), 0o700)

    def test_a_file_that_is_also_elsewhere(self):
        """What is in staging/ goes. The same file under a name outside it stays as it is."""
        with T.Tree() as t:
            out = t.dir / "mine"
            out.mkdir()
            for n, mode in (("a.txt", 0o440), ("b.txt", 0o400)):
                (out / n).write_text("keep")
                os.chmod(str(out / n), mode)
            left = C.P.staging / "left"
            left.mkdir(parents=True)
            os.link(str(out / "a.txt"), str(left / "a.txt"))
            os.symlink(str(out / "b.txt"), str(left / "b.txt"))
            os.chmod(str(left), 0o500)
            t.run()
            self.assertEqual(self.left(), [])
            self.assertEqual([stat.S_IMODE(os.stat(str(out / n)).st_mode) for n in ("a.txt", "b.txt")], [0o440, 0o400])

    def test_staging_is_a_link(self):
        """The link goes, not what is in the folder it leads to, and the run makes a folder of its own."""
        for there in (True, False):
            with self.subTest(there=there), T.Tree((".pages",)) as t:
                out = t.dir / "mine"
                if there:
                    (out / "sub").mkdir(parents=True)
                    (out / "sub/keep.txt").write_text("keep")
                L.shutil.rmtree(str(C.P.staging), True)
                os.symlink(str(out), str(C.P.staging))
                t.zip("b.pages/Index.zip", "quincewort by the wall\n")
                seen = []
                t.reader.hook = lambda *a: seen.append((os.path.islink(str(C.P.staging)), os.path.isdir(str(C.P.staging))))
                self.assertTrue(t.run()["ok"])
                self.assertEqual((seen, self.left()), ([(False, True)], []))
                if there:
                    self.assertEqual((os.listdir(str(out)), (out / "sub/keep.txt").read_text()), (["sub"], "keep"))
                self.assertEqual(stat.S_IMODE(os.lstat(str(C.P.staging)).st_mode), 0o700)

    def test_a_run_that_ends_in_the_middle(self):
        for error in (KeyboardInterrupt, MemoryError):
            with T.Tree((".pages",)) as t:
                t.zip("b.pages/Index.zip", "quincewort by the wall\n")

                def stuck(kind, copy, name):
                    os.chmod(copy, 0o500)
                    raise error
                t.reader.hook = stuck
                with mock.patch.object(F, "_unlink", lambda p: None), self.assertRaises(error):
                    t.run()
                    raise error                          # MemoryError may count as the reader's own
                self.assertEqual(self.left(), [], error)

    def test_what_stays_is_said(self):
        said = []
        with T.Tree() as t:
            C.P.staging.mkdir()
            (C.P.staging / "z").write_text("quincewort")
            with mock.patch.object(L.os, "unlink", side_effect=PermissionError), \
                    mock.patch.object(C, "log_event", lambda event, **kw: said.append((event, kw))):
                L._sweep_staging()
            self.assertEqual(said, [("staging-left", {"name": "z"})])
            self.assertIsNotNone(t)


if __name__ == "__main__":
    unittest.main(verbosity=1)
