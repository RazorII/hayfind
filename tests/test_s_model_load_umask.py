"""test_s_model_load_umask.py: on /usr/bin/python3, a model's load folder is 0700 whatever the umask.

    scripts/run-tests.sh test_s_model_load_umask

tempfile.mkdtemp asks for 0700, which the umask cuts, so a umask that takes the owner's own bits away (0277, 0377,
0777) would leave a folder the library can't write in, or can't even list. The load sets the folder to 0700
outright, so under every umask here the library runs in a folder that is 0700, its own, and empty, can write in it,
and the folder is gone afterwards; the umask is the process's again once the load is over. The cases run on the
stand-ins and helpers of _model_workdir_checks.py; test_v_model_load_umask runs them on the venv's Python. No model
loads, and every folder and file here is invented. stdlib only; runs on /usr/bin/python3 3.9 and the venv.
"""
from __future__ import annotations

import os
import shutil
import unittest

from _harness import SRC as _SRC            # noqa: E402,F401  (puts the package on sys.path)
import _model_workdir_checks as F           # noqa: E402

UMASKS = (0o022, 0o077, 0o277, 0o377, 0o777)


class LoadUmaskChecks(object):
    setUp = F.ModelWorkdirChecks.setUp
    snapshot = F.ModelWorkdirChecks.snapshot
    write = F.ModelWorkdirChecks.write
    loaders = F.ModelWorkdirChecks.loaders
    fresh = F.ModelWorkdirChecks.fresh
    load_folders = F.ModelWorkdirChecks.load_folders

    def remove_load_folders(self):
        """Each load folder left behind opened to its owner again and removed, so the next case starts without one
        and the temp tree can be removed (only when a load left one, under a umask that took the owner's bits
        away)."""
        for n in self.load_folders():
            folder = os.path.join(self.state, n)
            os.chmod(folder, 0o700)
            shutil.rmtree(folder)

    def load_under(self, mask, key, row, load):
        """One load under the umask `mask`, and what the library saw of the folder it ran in."""
        self.fresh()
        self.snapshot(row["id"], row["rev"])
        old = os.umask(mask)
        try:
            load(key)
        finally:
            back = os.umask(old)
        self.assertEqual(back, mask, "the load changed the process's umask")
        self.assertEqual(len(self.seen), 1, self.seen)
        got = self.seen[0]
        self.assertIsNotNone(got["folder"], "the library ran outside a load folder of the state folder")
        self.assertEqual(oct(got["mode"]), oct(0o700))
        self.assertEqual(got["uid"], os.getuid())
        self.assertEqual(got["listing"], [])
        self.assertFalse(os.path.exists(got["folder"]))
        self.assertEqual(self.load_folders(), [])

    def test_the_load_folder_is_0700_whatever_the_umask(self):
        self.behaviour["write"] = True                  # the library writes into the folder it runs in
        for what, key, row, load in self.loaders():
            for mask in UMASKS:
                with self.subTest(loader=what, umask=oct(mask)):
                    try:
                        self.load_under(mask, key, row, load)
                    finally:
                        self.remove_load_folders()      # a folder one case left never reaches the next


class TestModelLoadUmask(LoadUmaskChecks, unittest.TestCase):
    pass


if __name__ == "__main__":
    unittest.main()
