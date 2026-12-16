"""test_s_search_in_guard.py: what `hayfind search --in FOLDER` refuses and how it compares names, on the standard
library alone.

    scripts/run-tests.sh test_s_search_in_guard

resolve_in lists folders only through guard._listing (never os.listdir), so a folder the guard refuses (a credential
store, a link into one, a browser profile) is refused with C.FolderRefused and nothing inside it is listed; it
compares names folded only on a volume that ignores letter case; and with no roots the refusal never names
C.NO_ROOT.

Standard library only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from _harness import require_temp_home   # noqa: E402

require_temp_home("test_s_search_in_guard")

from hayfind import common as C             # noqa: E402
from hayfind import cmd_search, denylist, guard   # noqa: E402


class Base(unittest.TestCase):
    def setUp(self):
        self.base = Path(os.path.realpath(tempfile.mkdtemp(prefix="hf-ing-", dir="/tmp")))
        self.addCleanup(shutil.rmtree, str(self.base), True)
        self.r1 = self.base / "one"
        self.r1.mkdir()
        for p in (mock.patch.object(C, "ROOT_PATHS", (self.r1,)), mock.patch.object(C, "FIRST_ROOT", self.r1)):
            p.start()
            self.addCleanup(p.stop)

    def one(self, name):
        return cmd_search.resolve_in([str(name)])


class TestRefused(Base):
    def store(self):
        d = Path(guard.HOME_DIR) / ".ssh" / "keys"      # a credential store under the (temp) home: deny-listed
        d.mkdir(parents=True, exist_ok=True)
        self.addCleanup(shutil.rmtree, str(Path(guard.HOME_DIR) / ".ssh"), True)
        self.assertTrue(guard.refuse(str(d), is_dir=True, on_disk=True))
        return d

    def listed(self):
        """Every folder os.listdir or os.scandir was asked for while it ran."""
        asked = []
        real_listdir, real_scandir = os.listdir, os.scandir
        return asked, (mock.patch("os.listdir", lambda p=".": asked.append(str(p)) or real_listdir(p)),
                       mock.patch("os.scandir", lambda p=".": asked.append(str(p)) or real_scandir(p)))

    def refused(self, name, root=None):
        asked, (a, b) = self.listed()
        with a, b, self.assertRaises(C.FolderRefused) as cm:
            self.one(name)
        for d in asked:
            self.assertNotIn(".ssh", d)
            self.assertNotIn("Profile", d)
        return str(cm.exception)

    def test_a_credential_store_is_refused(self):
        d = self.store()
        msg = self.refused(d)
        self.assertIn(str(d), msg)
        self.assertIn("credential store", msg)

    def test_a_folder_link_into_a_store_is_refused(self):
        d = self.store()
        (self.r1 / "Link").symlink_to(d)
        msg = self.refused(self.r1 / "Link")
        self.assertIn(str(self.r1 / "Link"), msg)

    def test_a_browser_profile_and_what_is_in_it_is_refused(self):
        marker = sorted(denylist.BROWSER_PROFILE_MARKERS)[0]
        (self.r1 / "Profile" / "sub").mkdir(parents=True)
        (self.r1 / "Profile" / marker).write_text("x", encoding="utf-8")
        for name in ("Profile", "Profile/sub"):
            msg = self.refused(self.r1 / name)
            self.assertIn(str(self.r1 / name), msg)
            self.assertIn("browser profile", msg)

    def test_a_normal_folder_takes_the_volumes_spelling(self):
        (self.r1 / "Shared" / "deep").mkdir(parents=True)
        self.assertEqual(self.one(self.r1 / "Shared" / "deep"), ["Shared/deep"])
        if (self.r1 / "SHARED").exists():
            self.assertEqual(self.one(self.r1 / "SHARED" / "DEEP"), ["Shared/deep"])

    def test_listings_go_through_the_guard(self):
        (self.r1 / "Shared" / "deep").mkdir(parents=True)
        asked = []
        real = guard._listing
        with mock.patch.object(guard, "_listing", lambda f, seen: asked.append(f) or real(f, seen)):
            self.assertEqual(self.one(self.r1 / "Shared" / "deep"), ["Shared/deep"])
        self.assertIn(str(self.r1 / "Shared"), asked)
        with mock.patch("os.listdir", side_effect=AssertionError("os.listdir")):
            self.assertEqual(self.one(self.r1 / "Shared" / "deep"), ["Shared/deep"])


class TestCase(Base):
    def setUp(self):
        super().setUp()
        (self.r1 / "sub").mkdir()
        (self.r1 / "dev" / "x").mkdir(parents=True)

    def test_a_case_sensitive_volume_keeps_the_spelling_as_typed(self):
        with mock.patch("hayfind.setup.ignores_case", return_value=False):
            self.assertEqual(self.one(self.r1 / "SUB"), ["SUB"])
            self.assertEqual(self.one(self.r1 / "sub"), ["sub"])

    def test_a_case_sensitive_root_does_not_take_another_case(self):
        root = self.base / "Dev"
        (root / "x").mkdir(parents=True)
        with mock.patch.object(C, "ROOT_PATHS", (root,)), mock.patch.object(C, "FIRST_ROOT", root), \
                mock.patch("hayfind.setup.ignores_case", return_value=False):
            with self.assertRaises(C.FolderRefused):
                self.one(self.base / "dev" / "x")

    def test_a_case_insensitive_volume_folds(self):
        with mock.patch("hayfind.setup.ignores_case", return_value=True):
            self.assertEqual(self.one(self.r1 / "SUB"), ["sub"])
            self.assertEqual(self.one(self.base / "ONE" / "dev" / "x"), ["dev/x"])


class TestNoRoots(Base):
    def test_the_refusal_never_names_the_placeholder(self):
        with mock.patch.object(C, "ROOT_PATHS", ()), mock.patch.object(C, "FIRST_ROOT", C.NO_ROOT):
            with self.assertRaises(C.FolderRefused) as cm:
                self.one(self.base / "elsewhere")
        self.assertNotIn("/nonexistent", str(cm.exception))
        self.assertIn("none in the profile", str(cm.exception))


if __name__ == "__main__":
    unittest.main()
