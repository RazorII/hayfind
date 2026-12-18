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

import contextlib
import io
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from _harness import is_temp, require_temp_home   # noqa: E402

require_temp_home("test_s_search_in_guard")

from hayfind import common as C             # noqa: E402
from hayfind import cli, cmd_search, denylist, guard   # noqa: E402

if not is_temp(guard.HOME_DIR):                 # the tests below make and remove $HOME/.ssh: only in a temp home
    raise SystemExit("test_s_search_in_guard refuses to run with the guard's home %s outside the temp folders: "
                     "give HOME a temp folder" % guard.HOME_DIR)


def make_store(case, *subs):
    """$HOME/.ssh with `subs` made under it, removed again at the end only when this test created it (a .ssh that
    was there before is never touched; the folders made inside it are removed one by one)."""
    store = Path(guard.HOME_DIR) / ".ssh"
    if not store.exists():                         # a dangling link or a file named .ssh: mkdir raises, nothing made
        store.mkdir()
        case.addCleanup(shutil.rmtree, str(store), True)
    for sub in subs:
        d = store
        for part in Path(sub).parts:               # each folder's cleanup is registered as soon as it is made
            d = d / part
            if not d.exists():
                d.mkdir()
                case.addCleanup(shutil.rmtree, str(d), True)
    return store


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
        d = make_store(self, "keys") / "keys"           # a credential store under the (temp) home: deny-listed
        self.assertTrue(guard.refuse(str(d), is_dir=True, on_disk=True))
        return d

    def listed(self):
        """Every folder os.listdir or os.scandir was asked for while it ran, and every resolved folder the guard's
        _kept_listing was given (guard's _OpenFolder stands for a descriptor, so a scandir spy sees no path)."""
        asked, kept = [], []
        real_listdir, real_scandir, real_kept = os.listdir, os.scandir, guard._kept_listing
        return asked, kept, (mock.patch("os.listdir", lambda p=".": asked.append(str(p)) or real_listdir(p)),
                             mock.patch("os.scandir", lambda p=".": asked.append(str(p)) or real_scandir(p)),
                             mock.patch.object(guard, "_kept_listing", lambda real: kept.append(real) or real_kept(real)))

    def refused(self, name, root=None):
        asked, kept, (a, b, c) = self.listed()
        with a, b, c, self.assertRaises(C.FolderRefused) as cm:
            self.one(name)
        store = str(Path(guard.HOME_DIR) / ".ssh")
        for d in asked + kept:
            self.assertNotIn(".ssh", d)
            self.assertNotIn("Profile", d)
            self.assertFalse(d == store or d.startswith(store + "/"), d)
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

    def test_a_folder_below_a_link_into_a_store_is_refused(self):
        d = make_store(self, "keys/sub") / "keys"
        (self.r1 / "Link").symlink_to(d)
        msg = self.refused(self.r1 / "Link" / "sub")
        self.assertIn("--in", msg)

    def test_the_spy_sees_the_folders_a_normal_search_lists(self):
        (self.r1 / "Shared" / "deep").mkdir(parents=True)
        asked, kept, (a, b, c) = self.listed()
        with a, b, c:
            self.one(self.r1 / "Shared" / "deep")
        self.assertIn(str(self.r1 / "Shared"), kept)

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


class TestMissingFolderNote(Base):
    """The "no such folder now" note stats the folder resolve_in judged, never the folder as typed."""

    def run_search(self, folder):
        handlers = {}
        a = cli.parser(handlers).parse_args(["search", "quokka", "--exact", "--no-log", "--in", str(folder)])
        touched, err = [], io.StringIO()
        real_stat, real_lstat = os.stat, os.lstat

        def spy(real):
            def f(p, *x, **k):
                touched.append(str(p))
                return real(p, *x, **k)
            return f
        with mock.patch("os.stat", spy(real_stat)), mock.patch("os.lstat", spy(real_lstat)), \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
            try:
                handlers["search"](a)
            except SystemExit:
                pass
        return touched, err.getvalue()

    def test_dotdot_after_a_link_into_a_store_touches_nothing_in_the_store(self):
        store = make_store(self, "keys", "id_rsa")            # id_rsa: what the typed path would reach through the link
        (self.r1 / "lnk").symlink_to(store / "keys")
        touched, err = self.run_search(self.r1 / "lnk" / ".." / "id_rsa")
        self.assertEqual([t for t in touched if t.startswith(str(store))], [])
        self.assertEqual([t for t in touched if "/lnk/.." in t], [])
        self.assertIn("no such folder now", err)              # judged as <root>/id_rsa, which is not there

    def test_a_missing_folder_under_a_root_is_still_noted_once(self):
        gone = self.r1 / "Shared" / "gone"
        touched, err = self.run_search(gone)
        self.assertEqual(err.count("note: --in %s: no such folder now" % gone), 1, err)

    def test_an_existing_folder_is_not_noted(self):
        (self.r1 / "Shared").mkdir()
        self.assertNotIn("no such folder", self.run_search(self.r1 / "Shared")[1])

    def test_an_existing_file_is_not_noted(self):
        (self.r1 / "a.md").write_text("quokka\n", encoding="utf-8")     # --in naming a file: that one document
        self.assertNotIn("no such folder", self.run_search(self.r1 / "a.md")[1])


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
