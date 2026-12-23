"""test_s_infolder.py: hayfind.infolder, the server-side judge of a scope's `paths` folders, on the standard library.

    scripts/run-tests.sh test_s_infolder

A folder is judged by its text against the roots before the disk is touched (nothing of a folder under no root is
stat'ed), the deny list and Safari's folder by the text, then on the disk the name rules as the volume holds a name,
links and browser profiles (one fixed sentence, never what is behind it); names are respelled against the paths the
index holds, and no folder is listed to spell it.

Standard library only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import contextlib
import ctypes
import json
import os
import shutil
import subprocess
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from _harness import PKG, is_temp, require_temp_home   # noqa: E402

require_temp_home("test_s_infolder")

from hayfind import common as C             # noqa: E402
from hayfind import denylist, guard, infolder, setup   # noqa: E402

if not is_temp(guard.HOME_DIR):
    raise SystemExit("test_s_infolder refuses to run with the guard's home %s outside the temp folders: "
                     "give HOME a temp folder" % guard.HOME_DIR)


def make_store(case, *subs):
    store = Path(guard.HOME_DIR) / ".ssh"
    if not store.exists():
        store.mkdir()
        case.addCleanup(shutil.rmtree, str(store), True)
    for sub in subs:
        d = store
        for part in Path(sub).parts:
            d = d / part
            if not d.exists():
                d.mkdir()
                case.addCleanup(shutil.rmtree, str(d), True)
    return store


class Base(unittest.TestCase):
    def setUp(self):
        infolder._REAL_ROOTS.clear()                  # each test's roots resolved afresh
        self.addCleanup(infolder._REAL_ROOTS.clear)
        self.base = Path(os.path.realpath(tempfile.mkdtemp(prefix="hf-inf-", dir="/tmp")))
        self.addCleanup(shutil.rmtree, str(self.base), True)
        self.r1 = self.base / "one"
        self.r2 = self.base / "two"
        self.r1.mkdir()
        self.r2.mkdir()
        self.set_roots(self.r1)

    def set_roots(self, *roots):
        for p in (mock.patch.object(C, "ROOT_PATHS", tuple(roots)), mock.patch.object(C, "FIRST_ROOT", roots[0])):
            p.start()
            self.addCleanup(p.stop)

    def fold(self, value):
        p = mock.patch("hayfind.setup.ignores_case", return_value=value)
        p.start()
        self.addCleanup(p.stop)

    def res(self, folder, known=()):
        return infolder.resolve([infolder.normalise(str(folder))], list(known))

    def spies(self):
        """Every path os.lstat/stat/readlink/listdir/scandir, setup._pathconf and os.path.lexists/exists was asked for."""
        seen = []

        def spy(real):
            def f(p=".", *a, **k):
                seen.append(str(p))
                return real(p, *a, **k)
            return f
        names = ["os.lstat", "os.stat", "os.readlink", "os.listdir", "os.scandir", "os.path.lexists", "os.path.exists",
                 "setup._pathconf"]
        ctx = [mock.patch("hayfind." + n if n.startswith("setup.") else n, spy(eval(n))) for n in names]
        return seen, ctx


def below_or_is(paths, folder):
    folder = str(folder)
    return [p for p in paths if p == folder or p.startswith(folder.rstrip("/") + "/")]


class TestPlacing(Base):
    def test_a_folder_in_the_first_root_is_relative(self):
        (self.r1 / "Shared" / "deep").mkdir(parents=True)
        self.assertEqual(self.res(self.r1 / "Shared" / "deep"), ["Shared/deep"])

    def test_the_first_root_itself_is_dot(self):
        self.assertEqual(self.res(self.r1), ["."])

    def test_a_later_root_is_absolute(self):
        self.set_roots(self.r1, self.r2)
        (self.r2 / "docs").mkdir()
        self.assertEqual(self.res(self.r2 / "docs"), [str(self.r2 / "docs")])
        self.assertEqual(self.res(self.r2), [str(self.r2)])

    def test_a_folder_holding_a_root_is_that_root_whole(self):
        self.set_roots(self.r1, self.r2)
        self.assertEqual(self.res(self.base), [".", str(self.r2)])

    def test_a_folder_link_inside_a_root_gives_both_readings(self):
        (self.r1 / "real").mkdir()
        (self.r1 / "lnk").symlink_to(self.r1 / "real")
        self.assertEqual(self.res(self.r1 / "lnk"), ["lnk", "real"])

    def test_the_forms_have_no_repeats_across_folders(self):
        (self.r1 / "a").mkdir()
        got = infolder.resolve([str(self.r1 / "a"), str(self.r1 / "a")], [])
        self.assertEqual(got, ["a"])

    def test_a_link_outside_the_roots_is_refused_by_its_text_not_followed(self):
        self.set_roots(self.r1, self.r2)
        (self.r2 / "Other").mkdir()
        (self.base / "link").symlink_to(self.r2)
        with self.assertRaises(infolder.Refused) as cm:
            self.res(self.base / "link" / "Other")
        self.assertIn("is not a root, not inside one and holds none", str(cm.exception))

    def test_a_trailing_slash_dots_and_a_deeper_folder_link_give_both_readings(self):
        (self.r1 / "Real" / "sub").mkdir(parents=True)
        (self.r1 / "Link").symlink_to(self.r1 / "Real")
        self.assertEqual(self.res(str(self.r1 / "Link" / "sub") + "/"), ["Link/sub", "Real/sub"])
        self.assertEqual(self.res(self.r1 / "Real" / ".." / "Real"), ["Real"])
        self.assertEqual(self.res(self.r1 / "Real"), ["Real"])

    def test_a_later_root_that_is_the_filesystem_root_has_no_double_slash(self):
        self.set_roots(self.r1, Path("/"))
        self.assertEqual(self.res("/usr/bin"), ["/usr/bin"])
        self.assertEqual(self.res("/"), [".", "/"])

    def test_two_folders_in_two_roots_join_in_order(self):
        self.set_roots(self.r1, self.r2)
        (self.r1 / "Shared").mkdir()
        (self.r2 / "Other").mkdir()
        got = infolder.resolve([str(self.r1 / "Shared"), str(self.r2 / "Other")], [])
        self.assertEqual(got, ["Shared", str(self.r2 / "Other")])


class TestText(Base):
    def test_a_folder_under_no_root_is_refused_by_text_without_touching_it(self):
        outside = self.base / "elsewhere"
        (outside / "deep").mkdir(parents=True)
        self.set_roots(self.r1, self.r2)
        seen, ctx = self.spies()
        for c in ctx:
            c.start()
            self.addCleanup(c.stop)
        with self.assertRaises(infolder.Refused) as cm:
            self.res(outside / "deep")
        for c in ctx:
            c.stop()
        self.assertEqual(below_or_is(seen, outside), [])
        self.assertIn(str(self.r1), str(cm.exception))
        self.assertIn(str(self.r2), str(cm.exception))
        self.assertIn("is not a root, not inside one and holds none", str(cm.exception))

    def test_with_no_roots_the_message_says_none_in_the_profile(self):
        self.set_roots(C.NO_ROOT)
        with self.assertRaises(infolder.Refused) as cm:
            self.res(self.base / "x")
        self.assertIn("none in the profile", str(cm.exception))
        self.assertNotIn("nonexistent", str(cm.exception))

    def test_no_folder_is_ever_listed(self):
        (self.r1 / "Shared" / "deep").mkdir(parents=True)
        (self.r1 / "Shared" / "other").mkdir()
        self.fold(True)
        opened = []

        def spy(real):
            def f(p=".", *a, **k):
                if isinstance(p, (str, bytes, os.PathLike)):
                    opened.append(os.fsdecode(os.fspath(p)))
                return real(p, *a, **k)
            return f

        def boom(*a, **k):
            raise AssertionError("the guard listed a folder: %r" % (a[:1],))
        known = ["Shared/deep/a.md", "shared/other/b.md"]
        with mock.patch.object(guard, "_listing", boom), mock.patch.object(guard, "_kept_listing", boom), \
                mock.patch("os.listdir", spy(os.listdir)), mock.patch("os.scandir", spy(os.scandir)), \
                mock.patch("os.open", spy(os.open)):
            got = self.res(self.r1 / "Shared" / "deep", known)
            self.res(self.r1 / "Shared", known)
            self.res(self.base, known)
            self.assertEqual(got, ["Shared/deep"])
        self.assertEqual(below_or_is(opened, self.r1 / "Shared"), [])
        self.assertEqual(below_or_is(opened, self.r1), [])

    def test_normalise_refuses_relative_and_tilde(self):
        for p in ("~/x", "x", "./x", ""):
            with self.assertRaises(ValueError) as cm:
                infolder.normalise(p)
            self.assertEqual(str(cm.exception), "scope.paths takes absolute folders")

    def test_normalise_trims_slash_and_dotdot_textually(self):
        self.assertEqual(infolder.normalise("/a/./b//"), "/a/b")
        self.assertEqual(infolder.normalise("/a/b/../c"), "/a/c")
        self.assertEqual(infolder.normalise("//x"), "/x")
        self.assertEqual(infolder.normalise("/"), "/")


class TestGuard(Base):
    def test_a_credential_store_by_name_gives_the_reason(self):
        self.set_roots(Path(guard.HOME_DIR))
        folder = str(Path(guard.HOME_DIR) / ".ssh" / "keys")
        self.assertTrue(guard.refuse(folder, is_dir=True, on_disk=False))
        with self.assertRaises(infolder.Refused) as cm:
            self.res(folder)
        self.assertIn("--in %s is refused: " % folder, str(cm.exception))
        self.assertNotIn("leads into a place", str(cm.exception))

    def test_a_link_into_a_store_gives_the_fixed_sentence(self):
        store = make_store(self, "keys") / "keys"
        (self.r1 / "Link").symlink_to(store)
        folder = str(self.r1 / "Link")
        with self.assertRaises(infolder.Refused) as cm:
            self.res(folder)
        self.assertEqual(str(cm.exception),
                         "--in %s is refused: it leads into a place the guard refuses" % folder)
        self.assertNotIn(str(store), str(cm.exception))
        self.assertNotIn(".ssh", str(cm.exception))

    def test_a_browser_profile_gives_the_fixed_sentence(self):
        marker = sorted(denylist.BROWSER_PROFILE_MARKERS)[0]
        (self.r1 / "Profile" / "sub").mkdir(parents=True)
        (self.r1 / "Profile" / marker).write_text("x", encoding="utf-8")
        for name in ("Profile", "Profile/sub"):
            folder = str(self.r1 / name)
            with self.assertRaises(infolder.Refused) as cm:
                self.res(folder)
            self.assertEqual(str(cm.exception),
                             "--in %s is refused: it leads into a place the guard refuses" % folder)
            self.assertNotIn(marker, str(cm.exception))

    def test_a_users_own_folder_named_like_a_store_is_searched(self):
        """By text only the deny list and Safari's folder refuse; the name rules are matched on the disk, as the
        volume holds the name, as the collector does (only `databases` and `Cookies` are stores there)."""
        for name in ("Databases", "cookies"):
            (self.r1 / name / "deep").mkdir(parents=True)
            self.assertEqual(self.res(self.r1 / name), [name])
            self.assertEqual(self.res(self.r1 / name / "deep"), [name + "/deep"])

    def test_a_store_named_folder_on_the_disk_gives_the_fixed_sentence(self):
        for name in ("databases", "Cookies"):
            (self.r1 / ("in-" + name) / name / "deep").mkdir(parents=True)
            for folder in (self.r1 / ("in-" + name) / name, self.r1 / ("in-" + name) / name / "deep"):
                with self.assertRaises(infolder.Refused) as cm:
                    self.res(folder)
                self.assertEqual(str(cm.exception), "--in %s is refused: it leads into a place the guard refuses"
                                 % folder)

    def test_safari_by_text_gives_the_reason_without_touching_it(self):
        self.set_roots(Path(guard.HOME_DIR))
        folder = os.path.join(guard.SAFARI, "Other")
        seen, ctx = self.spies()
        with contextlib.ExitStack() as stack:
            for c in ctx:
                stack.enter_context(c)
            with self.assertRaises(infolder.Refused) as cm:
                self.res(folder)
        self.assertIn("--in %s is refused: browser profile (Safari" % folder, str(cm.exception))
        self.assertEqual(below_or_is(seen, guard.SAFARI), [])

    def test_a_folder_below_a_link_into_a_store_gives_the_fixed_sentence(self):
        store = make_store(self, "keys/sub") / "keys"
        (self.r1 / "Link").symlink_to(store)
        folder = str(self.r1 / "Link" / "sub")
        with self.assertRaises(infolder.Refused) as cm:
            self.res(folder)
        self.assertEqual(str(cm.exception), "--in %s is refused: it leads into a place the guard refuses" % folder)

    def test_a_refusal_lists_nothing_in_the_store(self):
        store = make_store(self, "keys") / "keys"
        (self.r1 / "Link").symlink_to(store)
        asked = []
        real_listdir, real_scandir = os.listdir, os.scandir
        with mock.patch("os.listdir", lambda p=".": asked.append(str(p)) or real_listdir(p)), \
                mock.patch("os.scandir", lambda p=".": asked.append(str(p)) or real_scandir(p)):
            with self.assertRaises(infolder.Refused):
                self.res(self.r1 / "Link")
        self.assertEqual([a for a in asked if ".ssh" in a], [])


class TestRespell(Base):
    def setUp(self):
        super().setUp()
        (self.r1 / "shared").mkdir()

    def test_respelled_from_the_index_on_a_volume_that_ignores_case(self):
        self.fold(True)
        self.assertEqual(self.res(self.r1 / "shared", ["Shared/a.md"]), ["Shared"])

    def test_a_file_typed_in_another_case_is_respelled(self):
        self.fold(True)
        self.assertEqual(self.res(self.r1 / "shared" / "plan.md", ["Shared/Plan.md"]), ["Shared/Plan.md"])
        self.assertEqual(self.res(self.r1 / "plan.md", ["Plan.md"]), ["Plan.md"])

    def test_a_file_of_a_later_root_typed_in_another_case_is_respelled(self):
        self.fold(True)
        self.set_roots(self.r1, self.r2)
        self.assertEqual(self.res(self.r2 / "plan.md", [str(self.r2 / "Plan.md")]), [str(self.r2 / "Plan.md")])

    def test_two_spellings_in_the_index_give_both(self):
        self.fold(True)
        self.assertEqual(self.res(self.r1 / "shared", ["Shared/a.md", "shared/b.md"]), ["Shared", "shared"])

    def test_no_indexed_document_keeps_the_typed_spelling(self):
        self.fold(True)
        self.assertEqual(self.res(self.r1 / "shared", ["Other/a.md"]), ["shared"])

    def test_a_fresh_index_keeps_typed_spellings(self):
        self.fold(True)
        self.assertEqual(self.res(self.r1 / "shared", []), ["shared"])

    def test_case_sensitive_volume_keeps_the_typed_spelling(self):
        self.fold(False)
        self.assertEqual(self.res(self.r1 / "shared", ["Shared/a.md"]), ["shared"])

    def test_nfd_typed_matches_nfc_indexed(self):
        self.fold(True)
        (self.r1 / "Fl\u00e5te" / "\u00f8st").mkdir(parents=True)
        typed = str(self.r1) + "/fla\u030ate/\u00d8ST"          # NFD, other case: normalise makes it NFC
        got = infolder.resolve([infolder.normalise(typed)], ["Fl\u00e5te/\u00f8st/a.md"])
        self.assertEqual(got, ["Fl\u00e5te/\u00f8st"])
        self.assertEqual(infolder.normalise("/x/fla\u030a"), "/x/fl\u00e5")

    def test_a_later_root_respells_by_its_absolute_prefix(self):
        self.set_roots(self.r1, self.r2)
        (self.r2 / "docs" / "sub").mkdir(parents=True)
        self.fold(True)
        known = [str(self.r2) + "/Docs/Sub/a.md", "Docs/x.md"]
        self.assertEqual(self.res(self.r2 / "docs" / "sub", known), [str(self.r2 / "Docs" / "Sub")])

    def test_a_root_that_is_a_link_still_respells(self):
        real = self.base / "real"
        (real / "shared").mkdir(parents=True)
        link = self.base / "lnkroot"
        link.symlink_to(real)
        self.set_roots(link)
        self.fold(True)
        self.assertEqual(self.res(link / "shared", ["Shared/a.md"]), ["Shared"])
        self.assertEqual(self.res(real / "shared", ["Shared/a.md"]), ["Shared"])


class TestCaseOfTheRoot(Base):
    def test_a_case_sensitive_root_does_not_take_another_case(self):
        root = self.base / "Dev"
        (root / "x").mkdir(parents=True)
        self.set_roots(root)
        self.fold(False)
        with self.assertRaises(infolder.Refused):
            self.res(self.base / "dev" / "x")

    def test_a_case_insensitive_volume_folds_the_root_and_the_names(self):
        (self.r1 / "dev" / "x").mkdir(parents=True)
        self.fold(True)
        self.assertEqual(self.res(self.base / "ONE" / "dev" / "x", ["dev/x/a.md"]), ["dev/x"])
        self.assertEqual(self.res(self.r1 / "DEV", ["dev/x/a.md"]), ["dev"])


class TestWhole(Base):
    """Folders are normalised by resolve itself and never reach the disk when the text is bad."""

    def spied(self):
        seen, ctx = self.spies()
        for c in ctx:
            c.start()
            self.addCleanup(c.stop)
        return seen

    def test_dotdot_is_judged_as_the_folder_it_names(self):
        (self.base / "elsewhere").mkdir()
        seen = self.spied()
        with self.assertRaises(infolder.Refused) as cm:
            infolder.resolve([str(self.r1) + "/../elsewhere"], [])
        self.assertIn("is not a root", str(cm.exception))
        self.assertIn("--in %s " % (self.base / "elsewhere"), str(cm.exception))
        self.assertEqual(below_or_is(seen, self.base / "elsewhere"), [])

    def test_dotdot_inside_a_root_is_normalised(self):
        (self.r1 / "a").mkdir()
        self.assertEqual(infolder.resolve([str(self.r1) + "/a/../a/"], []), ["a"])

    def test_a_nul_is_refused_without_a_disk_call(self):
        seen = self.spied()
        with self.assertRaises(infolder.Refused) as cm:
            infolder.resolve([str(self.r1) + "/a\x00b"], [])
        self.assertIn("scope.paths takes folders without a NUL", str(cm.exception))
        self.assertNotIn("\x00", str(cm.exception))
        self.assertEqual(below_or_is(seen, self.r1), [])

    def test_a_lone_surrogate_is_refused_without_a_disk_call(self):
        seen = self.spied()
        with self.assertRaises(infolder.Refused) as cm:
            infolder.resolve([str(self.r1) + "/a\udc80b"], [])
        self.assertIn("scope.paths takes folders that can be written as UTF-8", str(cm.exception))
        str(cm.exception).encode("utf-8")
        self.assertEqual(below_or_is(seen, self.r1), [])

    def test_normalise_raises_value_error_for_both(self):
        with self.assertRaises(ValueError) as cm:
            infolder.normalise("/a\x00")
        self.assertEqual(str(cm.exception), "scope.paths takes folders without a NUL")
        with self.assertRaises(ValueError) as cm:
            infolder.normalise("/a\ud800")
        self.assertEqual(str(cm.exception), "scope.paths takes folders that can be written as UTF-8")

    def test_a_relative_folder_is_refused_not_raised(self):
        with self.assertRaises(infolder.Refused) as cm:
            infolder.resolve(["x/y"], [])
        self.assertIn("scope.paths takes absolute folders", str(cm.exception))


class TestFoldedLengths(Base):
    def below(self, rootname, typed, known=()):
        root = self.base / rootname
        root.mkdir()
        self.set_roots(root)
        self.fold(True)
        return infolder.resolve([infolder.normalise(str(self.base) + "/" + typed)], list(known))

    def test_a_root_that_folds_longer_than_typed(self):
        self.assertEqual(self.below("Stra\u00dfe", "STRASSE/docs"), ["docs"])

    def test_a_typed_part_that_folds_longer_than_the_root(self):
        self.assertEqual(self.below("ssss", "\u00df\u00df/a"), ["a"])

    def test_a_deeper_one(self):
        self.assertEqual(self.below("ssss", "\u00df\u00df/a/b"), ["a/b"])

    def test_a_ligature(self):
        self.assertEqual(self.below("\ufb01", "FI/x"), ["x"])


class TestSiblings(Base):
    def test_many_sibling_folders_resolve_quickly(self):
        import time
        self.fold(True)
        known = ["Mail/m%d/f%d.eml" % (i // 2, i) for i in range(40000)]
        t = time.time()
        got = infolder.resolve([str(self.r1 / "mail")], known)
        self.assertEqual(got, ["Mail"])
        self.assertLess(time.time() - t, 2.0)

    def test_a_deep_name_is_still_respelled_among_many_siblings(self):
        self.fold(True)
        known = ["Mail/m%d/f.eml" % i for i in range(2000)] + ["Other/x/y.md"]
        self.assertEqual(infolder.resolve([str(self.r1 / "mail" / "m7")], known), ["Mail/m7"])


class TestFirstRoot(Base):
    def test_a_relative_first_root_is_refused_not_dropped(self):
        for p in (mock.patch.object(C, "ROOT_PATHS", (Path("rel/root"), self.r2)),
                  mock.patch.object(C, "FIRST_ROOT", Path("rel/root"))):
            p.start()
            self.addCleanup(p.stop)
        with self.assertRaises(infolder.Refused) as cm:
            self.res(self.r2)
        self.assertEqual(str(cm.exception),
                         "--in %s is refused: the first root rel/root is not an absolute path" % self.r2)

    def test_no_first_root_gives_no_relative_form(self):
        for p in (mock.patch.object(C, "ROOT_PATHS", (C.NO_ROOT, self.r2)),
                  mock.patch.object(C, "FIRST_ROOT", C.NO_ROOT)):
            p.start()
            self.addCleanup(p.stop)
        (self.r2 / "docs").mkdir()
        self.assertEqual(self.res(self.r2 / "docs"), [str(self.r2 / "docs")])
        self.assertEqual(self.res(self.r2), [str(self.r2)])

    def test_first_root_not_the_profiles_first_path_is_still_first(self):
        # HAYFIND_FIRST_ROOT may name a root that ROOT_PATHS lists later: it is the one with relative forms
        for p in (mock.patch.object(C, "ROOT_PATHS", (self.r1, self.r2)),
                  mock.patch.object(C, "FIRST_ROOT", self.r2)):
            p.start()
            self.addCleanup(p.stop)
        (self.r2 / "docs").mkdir()
        self.assertEqual(self.res(self.r2 / "docs"), ["docs"])


class TestLinkRoots(Base):
    """A root that is a link: its resolved path places a folder even when another root places it as named, since
    the files reader may keep the documents under the link root (files.py leaves a later root nothing at or below
    an earlier one)."""

    def setUp(self):
        super().setUp()
        self.fold(False)

    def link(self, name, target):
        target.mkdir(parents=True, exist_ok=True)
        lnk = self.base / name
        lnk.parent.mkdir(parents=True, exist_ok=True)
        lnk.symlink_to(target)
        return lnk

    def test_a_first_root_that_links_into_a_later_root(self):
        lnk = self.link("lnk", self.r2 / "sub")
        (self.r2 / "sub" / "x").mkdir()
        self.set_roots(lnk, self.r2)
        self.assertEqual(self.res(self.r2 / "sub" / "x", ["x/a.md"]), ["x", str(self.r2 / "sub" / "x")])

    def test_a_later_link_root_whose_target_a_third_root_holds_as_named(self):
        lnk = self.link("lnk", self.base / "elsewhere")
        (self.base / "elsewhere" / "x").mkdir()
        self.set_roots(self.r1, lnk, self.base)
        self.assertEqual(self.res(self.base / "elsewhere" / "x"),
                         [str(lnk / "x"), str(self.base / "elsewhere" / "x")])

    def test_a_folder_holding_a_link_roots_target_and_another_root_as_named(self):
        two = self.base / "sub" / "two"
        two.mkdir(parents=True)
        lnk = self.link("away/lnk", self.base / "sub" / "real")
        self.set_roots(two, lnk)
        self.assertEqual(self.res(self.base / "sub"), [".", str(lnk)])
        self.set_roots(lnk, two)
        self.assertEqual(self.res(self.base / "sub"), [".", str(two)])

    def test_a_folder_link_in_the_first_root_into_a_later_link_roots_target(self):
        lnk = self.link("lnk", self.base / "out")
        (self.base / "out" / "x").mkdir()
        (self.r1 / "l").symlink_to(self.base / "out" / "x")
        self.set_roots(self.r1, lnk)
        self.assertEqual(self.res(self.r1 / "l"), ["l", str(lnk / "x")])

    def test_an_explicit_root_list_takes_its_first_entry_as_the_first_root(self):
        (self.r2 / "x").mkdir()
        got = infolder.resolve([str(self.r2 / "x")], [], root_list=[str(self.r2), str(self.r1)])
        self.assertEqual(got, ["x"])


class TestARootsLinkMoves(Base):
    """A root that is a link, pointed elsewhere while a process keeps what it resolved: a folder is never refused,
    nor placed, by a target the link no longer has."""

    def setUp(self):
        super().setUp()                                # setup.ignores_case as it is: it reads the disk too
        self.old, self.new = self.base / "old", self.base / "new"
        (self.old / "x").mkdir(parents=True)
        (self.new / "x").mkdir(parents=True)
        self.lnk = self.base / "lnk"
        self.lnk.symlink_to(self.old)
        self.set_roots(self.r1, self.lnk)

    def move(self):
        self.lnk.unlink()
        self.lnk.symlink_to(self.new)

    def test_the_new_target_is_placed(self):
        self.assertEqual(self.res(self.old / "x"), [str(self.lnk / "x")])
        self.move()
        self.assertEqual(self.res(self.new / "x"), [str(self.lnk / "x")])

    def test_the_old_target_is_no_longer_placed(self):
        self.assertEqual(self.res(self.old / "x"), [str(self.lnk / "x")])
        self.move()
        seen, ctx = self.spies()
        with contextlib.ExitStack() as stack:
            for c in ctx:
                stack.enter_context(c)
            with self.assertRaises(infolder.Refused) as cm:
                self.res(self.old / "x")
        self.assertIn("not a root, not inside one", str(cm.exception))
        self.assertEqual(below_or_is(seen, self.old), [])     # refused by its text, never touched

    def watched(self, fn):
        seen, ctx = self.spies()
        with contextlib.ExitStack() as stack:
            for c in ctx:
                stack.enter_context(c)
            fn()
        return seen

    def test_a_refusal_reads_no_root_that_was_no_link(self):
        (self.r1 / "Shared").mkdir()
        self.set_roots(self.r1, self.lnk, self.r2)
        self.assertEqual(self.res(self.r1 / "Shared"), ["Shared"])

        def refused():
            with self.assertRaises(infolder.Refused):
                self.res(self.base / "elsewhere")
        seen = self.watched(refused)
        self.assertEqual(below_or_is(seen, self.r2), [])
        self.assertNotEqual(below_or_is(seen, self.lnk), [])        # the root kept as a link is read again

    def test_a_refusal_reads_each_root_once(self):
        infolder._REAL_ROOTS.clear()
        calls = []
        real = guard._resolve

        def spy(p, *a, **k):
            calls.append(str(p))
            return real(p, *a, **k)
        with mock.patch.object(guard, "_resolve", spy), self.assertRaises(infolder.Refused):
            self.res(self.base / "elsewhere")
        self.assertEqual(calls.count(str(self.lnk)), 1)

    def test_a_folder_link_into_the_old_target_loses_the_link_roots_form(self):
        (self.r1 / "f").symlink_to(self.old / "x")
        self.assertEqual(self.res(self.r1 / "f"), ["f", str(self.lnk / "x")])
        self.move()
        self.assertEqual(self.res(self.r1 / "f"), ["f"])


class TestTheDiskFails(Base):
    """An OSError while the guard resolves a folder (a link removed mid-search, a volume that answers with an error)
    is a refusal that says nothing the error said, never an internal error naming a path."""

    def test_an_os_error_on_the_folder_is_refused_without_its_words(self):
        (self.r1 / "Shared").mkdir()
        real = guard._resolve
        folder = str(self.r1 / "Shared")

        def failing(p, *a, **k):
            if str(p) == folder:
                raise OSError(5, "Input/output error", "/Volumes/Secret/thing")
            return real(p, *a, **k)
        with mock.patch.object(guard, "_resolve", failing), self.assertRaises(infolder.Refused) as cm:
            self.res(folder)
        self.assertEqual(str(cm.exception), "--in %s is refused: it can't be read now" % folder)

    def test_an_os_error_on_a_root_reads_it_as_named_and_keeps_nothing(self):
        (self.r1 / "Shared").mkdir()
        self.set_roots(self.r1, self.r2)
        real = guard._resolve

        def failing(p, *a, **k):
            if str(p) == str(self.r2):
                raise OSError(5, "Input/output error")
            return real(p, *a, **k)
        with mock.patch.object(guard, "_resolve", failing):
            self.assertEqual(self.res(self.r1 / "Shared"), ["Shared"])
        self.assertNotIn(str(self.r2), infolder._REAL_ROOTS)


class TestLazyRoots(Base):
    def test_each_root_is_resolved_once_per_process(self):
        """A later root on a dead volume would hang every --in search if each one resolved it again: the server
        resolves a root once and keeps it."""
        (self.r1 / "Shared").mkdir()
        self.set_roots(self.r1, self.r2)
        self.assertEqual(self.res(self.r1 / "Shared"), ["Shared"])
        seen, ctx = self.spies()
        with contextlib.ExitStack() as stack:
            for c in ctx:
                stack.enter_context(c)
            self.assertEqual(self.res(self.r1 / "Shared"), ["Shared"])
        self.assertNotEqual(below_or_is(seen, self.r1), [])        # the spies see the calls
        self.assertEqual(below_or_is(seen, self.r2), [])

    def test_a_later_unrelated_root_is_never_asked_about_case(self):
        dead = self.base / "dead"
        self.set_roots(self.r1, dead)
        (self.r1 / "Docs").mkdir()
        asked = []

        def spy_case(p):
            asked.append(str(p))
            return True
        with mock.patch("hayfind.setup.ignores_case", spy_case):
            got = self.res(self.r1 / "docs", ["Docs/a.md"])
        self.assertEqual(got, ["Docs"])
        self.assertNotIn(str(dead), asked)
        self.assertIn(str(self.r1), asked)


CHILD = r'''
import importlib.abc, json, sys
sys.path[0:0] = [sys.argv[1]]
folder = sys.argv[2]


class NoGuard(importlib.abc.MetaPathFinder):
    def find_spec(self, name, path=None, target=None):
        if name == "hayfind.guard":
            raise ImportError("the guard's deny lists can't be loaded here")
        return None


sys.meta_path.insert(0, NoGuard())
from hayfind import infolder
out = {"empty": infolder.resolve([], [])}
out["guard_loaded"] = "hayfind.guard" in sys.modules
try:
    infolder.resolve([folder], [])
    out["folder"] = "accepted"
except infolder.Refused as e:
    out["folder"] = "Refused"
    out["msg"] = str(e)
print(json.dumps(out))
'''


class TestWithoutTheGuard(unittest.TestCase):
    def test_the_guard_unloadable_is_refused_and_no_folders_need_no_guard(self):
        base = tempfile.mkdtemp(prefix="hf-inf-ng-", dir="/tmp")
        self.addCleanup(shutil.rmtree, base, True)
        home = os.path.join(base, "home")
        folder = os.path.join(base, "folder")
        os.makedirs(home)
        os.makedirs(folder)
        env = {k: v for k, v in os.environ.items() if k.startswith("HAYFIND_")}
        env.update({"PATH": "/usr/bin:/bin", "HOME": home, "TMPDIR": base, "PYTHONDONTWRITEBYTECODE": "1"})
        env.pop("HAYFIND_HOME", None)
        r = subprocess.run(["/usr/bin/python3", "-I", "-B", "-c", CHILD, str(PKG.parent), folder], env=env,
                           stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=120)
        self.assertEqual(r.returncode, 0, r.stderr[-2000:])
        got = json.loads(r.stdout.strip().splitlines()[-1])
        self.assertEqual(got["empty"], [])
        self.assertFalse(got["guard_loaded"])
        self.assertEqual(got["folder"], "Refused")
        self.assertIn("guard", got["msg"])
        self.assertIn("--in " + folder, got["msg"])


class TestARootThatDoesNotAnswer(Base):
    """A disk step that blocks, as on a network drive that stopped answering, held on an Event: no real volume. A
    step is held 30 s at most, so code that waits on it fails these tests by the clock and never hangs them."""

    def setUp(self):
        super().setUp()
        self.release = threading.Event()
        self.started = []                               # the paths a held step was started for
        self.addCleanup(getattr(infolder, "_WAITING", {}).clear)
        self.addCleanup(self.come_back)                  # first out: no thread outlives its test
        self.limits(wait=0.5, budget=2, grace=0.3)
        infolder._REAL_ROOTS.clear()
        getattr(infolder, "_LAST", {}).clear()
        self.addCleanup(getattr(infolder, "_LAST", {}).clear)
        (self.r1 / "Shared").mkdir()
        (self.r2 / "Other").mkdir()
        self.set_roots(self.r1, self.r2)

    def limits(self, wait, budget, grace):
        for name, value in (("DISK_WAIT_S", wait), ("DISK_BUDGET_S", budget), ("DISK_GRACE_S", grace)):
            p = mock.patch.object(infolder, name, value, create=True)
            p.start()
            self.addCleanup(p.stop)

    def come_back(self):
        self.release.set()
        for t in threading.enumerate():
            if t.name == "hayfind-disk":
                t.join(10)

    def hold(self, *dead):
        """guard._resolve of anything at or below one of `dead` answers only once released: with what the disk
        said when the step started."""
        real = guard._resolve
        dead = [str(d) for d in dead]

        def held(path, _seen=None, is_dir=False):
            p = str(path)
            if not any(p == d or p.startswith(d + "/") for d in dead):
                return real(path, _seen, is_dir)
            self.started.append(p)
            got = real(path, _seen, is_dir)
            self.release.wait(30)
            return got
        p = mock.patch.object(guard, "_resolve", held)
        p.start()
        self.addCleanup(p.stop)

    def timed(self, folder, known=()):
        t0 = time.monotonic()
        try:
            return self.res(folder, known), time.monotonic() - t0
        except infolder.Refused as e:
            return str(e), time.monotonic() - t0

    def test_a_folder_on_a_live_root_is_answered_beside_a_dead_one(self):
        self.hold(self.r2)
        got, took = self.timed(self.r1 / "Shared")
        self.assertEqual(got, ["Shared"])
        self.assertLess(took, 10)

    def test_the_next_search_neither_waits_again_nor_starts_a_second_step(self):
        self.hold(self.r2)
        self.timed(self.r1 / "Shared")
        self.limits(wait=20, budget=20, grace=0.3)
        for _ in range(3):
            got, took = self.timed(self.r1 / "Shared")
            self.assertEqual(got, ["Shared"])
            self.assertLess(took, 10)
        self.assertEqual(self.started, [str(self.r2)])
        self.assertEqual(len([t for t in threading.enumerate() if t.name == "hayfind-disk"]), 1)

    def test_a_root_that_answers_again_is_used_by_the_next_search(self):
        self.hold(self.r2)
        got, took = self.timed(self.r2 / "Other")
        self.assertIsInstance(got, str)
        self.come_back()
        self.assertEqual(self.res(self.r2 / "Other"), [str(self.r2 / "Other")])

    def test_a_folder_on_the_dead_root_is_refused_with_the_fixed_sentence(self):
        self.hold(self.r2)
        folder = self.r2 / "Other"
        for _ in range(2):
            got, took = self.timed(folder)
            self.assertEqual(got, "--in %s is refused: it can't be read now" % folder)
            self.assertLess(took, 10)
        self.assertEqual(len(self.started), 1)

    def test_several_dead_roots_stay_within_the_calls_budget(self):
        dead = [self.base / ("dead%d" % i) for i in range(10)]
        self.set_roots(self.r1, *dead)
        self.limits(wait=1, budget=1.5, grace=0.3)
        self.hold(*dead)
        got, took = self.timed(self.r1 / "Shared")
        self.assertEqual(got, ["Shared"])
        self.assertLess(took, 8)                         # one wait each would be 10 s

    def test_a_late_result_does_not_bring_back_an_old_link_target(self):
        old, new = self.base / "old", self.base / "new"
        (old / "in").mkdir(parents=True)
        (new / "in").mkdir(parents=True)
        link = self.base / "link"
        link.symlink_to(old)
        self.set_roots(self.r1, link)
        self.hold(link)
        self.timed(self.r1 / "Shared")                   # the root's step starts, with the old target
        link.unlink()
        link.symlink_to(new)
        self.come_back()
        self.assertNotIn(old, [Path(v) for v in infolder._REAL_ROOTS.values()])
        self.assertIn("is not a root", self.timed(old / "in")[0])
        self.assertEqual(self.res(new / "in"), [str(link / "in")])

    def test_what_a_step_raises_comes_back_as_it_was(self):
        for err in (guard.Refused("/x", "no"), OSError(5, "io"), ValueError("v")):
            def step(err=err):
                raise err
            with self.assertRaises(type(err)) as cm:
                infolder._disk(("/x", None), step, [1.0])
            self.assertIs(cm.exception, err)

    def slow_case(self, *dead):
        """The case rule of the volume of exactly these paths answers only once released."""
        real, dead = setup.ignores_case, [str(d) for d in dead]

        def held(path):
            if str(path) in dead:
                self.release.wait(30)
            return real(path)
        p = mock.patch("hayfind.setup.ignores_case", held)
        p.start()
        self.addCleanup(p.stop)

    def unreadable(self, folder, known=()):
        got, took = self.timed(folder, known)
        self.assertEqual(got, "--in %s is refused: it can't be read now" % folder)
        self.assertLess(took, 10)

    def test_a_case_rule_that_cant_be_asked_refuses_a_folder_that_needs_it(self):
        self.slow_case(self.r1)
        self.unreadable(self.base / "ONE" / "Shared")        # placed only if the volume ignores case
        self.unreadable(self.r1 / "Shared")                  # respelled only if it does

    def test_a_case_rule_that_cant_be_asked_is_not_needed_to_take_a_root_whole(self):
        self.slow_case(self.r2)
        self.assertEqual(self.timed(self.base)[0], [".", str(self.r2)])    # the folder holds the root as typed

    def test_a_slow_case_rule_of_a_link_roots_target_never_gives_a_form_unrespelled(self):
        ext = self.base / "Ext"
        (ext / "Shared").mkdir(parents=True)
        link = self.base / "L"
        link.symlink_to(ext)
        self.set_roots(self.r1, link)
        self.slow_case(ext)
        self.unreadable(ext / "shared", [str(link) + "/Shared/a.md"])

    def test_a_slow_case_rule_of_an_outer_root_never_gives_a_form_unrespelled(self):
        outer = self.base / "Ext"
        inner = outer / "Shared"
        (inner / "Deep").mkdir(parents=True)
        self.set_roots(outer, inner)
        self.slow_case(outer)
        self.unreadable(inner / "deep", ["Shared/Deep/a.md"])

    def live_link_root(self):
        """Roots X/a and LB -> X/b, both live; what is at or below LB/share* is stuck."""
        self.x = self.base / "X"
        (self.x / "a").mkdir(parents=True)
        for i in range(6):
            (self.x / "b" / ("share%d" % i)).mkdir(parents=True)
        (self.x / "b" / "fine").mkdir()
        self.lb = self.base / "LB"
        self.lb.symlink_to(self.x / "b")
        self.set_roots(self.x / "a", self.lb)
        self.assertEqual(self.res(self.x), [".", str(self.lb)])
        self.hold(*[self.lb / ("share%d" % i) for i in range(6)])

    def test_a_stuck_folder_leaves_the_rest_of_its_live_root_searchable(self):
        self.live_link_root()
        self.unreadable(self.lb / "share0")
        self.assertEqual(self.timed(self.lb)[0], [str(self.lb)])
        self.assertEqual(self.timed(self.x / "b")[0], [str(self.lb)])
        self.assertEqual(self.timed(self.x)[0], [".", str(self.lb)])

    def test_a_kept_target_that_cant_be_read_again_refuses_every_time_never_drops_the_root(self):
        self.live_link_root()
        self.hold(self.lb)                                   # now the root's link itself doesn't answer
        for folder in (self.x, self.x / "b", self.x / "b" / "fine"):
            for _ in range(2):                               # also once nothing is kept for the root
                self.unreadable(folder)
        self.assertEqual(self.timed(self.x / "a")[0], ["."])     # unrelated to that target
        self.assertEqual(self.timed(self.base)[0], [".", str(self.lb)])   # holds the root by name: whole

    def test_one_root_has_at_most_four_stuck_folders_and_others_still_answer(self):
        self.live_link_root()
        for i in range(6):
            self.unreadable(self.lb / ("share%d" % i))
        self.assertEqual(len(self.started), infolder.MAX_STUCK_FOLDERS)
        self.assertEqual(infolder.MAX_STUCK_FOLDERS, 4)
        self.unreadable(self.lb / "fine")
        self.assertEqual(self.timed(self.x / "a")[0], ["."])
        self.come_back()
        self.assertEqual(self.res(self.lb / "fine"), [str(self.lb / "fine")])

    def test_no_folder_step_starts_while_the_roots_own_step_is_out(self):
        self.slow_case(self.r2)
        self.hold(self.r2 / "Other")
        self.unreadable(self.r2 / "Other")
        self.assertEqual(self.started, [])

    def test_a_thread_that_cant_start_is_a_refusal_and_leaves_nothing_outstanding(self):
        with mock.patch.object(threading.Thread, "start", side_effect=RuntimeError("can't start new thread")):
            self.unreadable(self.r1 / "Shared")
        self.assertEqual(infolder._WAITING, {})
        self.assertEqual(self.res(self.r1 / "Shared"), ["Shared"])


class TestARootNeverRead(Base):
    """Roots X/a and LB -> X/b in a process that has read neither, as every new server is, with LB's link not
    answering: what LB holds can't be known, so a search that may be missing it says so."""

    NOTE = ("documents may be missing: a root of the profile didn't answer; if it links into a searched folder, "
            "its documents are not in these results: %s")
    hold, come_back, limits = (TestARootThatDoesNotAnswer.hold, TestARootThatDoesNotAnswer.come_back,
                               TestARootThatDoesNotAnswer.limits)

    def setUp(self):
        super().setUp()
        self.release, self.started = threading.Event(), []
        for d in (getattr(infolder, "_WAITING", {}), getattr(infolder, "_LAST", {})):
            d.clear()
            self.addCleanup(d.clear)
        self.addCleanup(self.come_back)
        self.limits(wait=0.5, budget=2, grace=0.3)
        self.x = self.base / "X"
        (self.x / "a").mkdir(parents=True)
        (self.x / "b").mkdir()
        self.lb = self.base / "LB"
        self.lb.symlink_to(self.x / "b")
        self.set_roots(self.x / "a", self.lb)

    def noted(self, folder):
        notes = []
        return infolder.resolve([str(folder)], [], notes=notes), notes

    def test_the_answer_says_that_the_root_may_be_missing(self):
        self.hold(self.lb)
        for _ in range(2):
            self.assertEqual(self.noted(self.x), (["."], [self.NOTE % self.lb]))

    def test_a_root_is_noted_once_however_many_folders(self):
        self.hold(self.lb)
        notes = []
        infolder.resolve([str(self.x), str(self.x / "a")], [], notes=notes)
        self.assertEqual(notes, [self.NOTE % self.lb])

    def test_no_note_when_another_folder_of_the_search_holds_the_root_by_its_name(self):
        top = self.base / "Links"
        top.mkdir()
        lb = top / "LB"
        lb.symlink_to(self.x / "b")
        self.set_roots(self.x / "a", lb)
        self.hold(lb)
        for folders in ((self.x, top), (top, self.x)):
            notes = []
            forms = infolder.resolve([str(f) for f in folders], [], notes=notes)
            self.assertEqual((sorted(forms), notes), ([".", str(lb)], []))

    def test_a_root_that_answers_only_for_a_later_folder_is_still_noted(self):
        later, real, back = self.x / "a" / "later", guard._resolve, []
        later.mkdir()

        def resolve(path, _seen=None, is_dir=False):
            if str(path) == str(later):
                back.append(path)                    # the second folder is asked about: LB answers from here on
            if str(path) == str(self.lb) and not back:
                raise OSError("not now")
            return real(path, _seen, is_dir)
        notes = []
        with mock.patch.object(guard, "_resolve", resolve):
            forms = infolder.resolve([str(self.x), str(later)], [], notes=notes)
        self.assertEqual((forms, notes), ([".", "later"], [self.NOTE % self.lb]))
        self.assertIn(str(self.lb), infolder._REAL_ROOTS)

    def test_no_note_when_every_root_answers(self):
        self.assertEqual(self.noted(self.x), ([".", str(self.lb)], []))

    def test_no_note_when_the_target_read_earlier_does_not_relate(self):
        self.noted(self.x)
        infolder._REAL_ROOTS.clear()                  # as after a failed re-read: only what was last read is left
        self.hold(self.lb)
        self.assertEqual(self.noted(self.x / "a"), (["."], []))

    def test_no_note_when_the_folder_holds_the_root_by_its_name(self):
        self.hold(self.lb)
        self.assertEqual(self.noted(self.base), ([".", str(self.lb)], []))

    def test_a_folder_that_may_be_in_the_unread_root_is_not_called_outside_the_roots(self):
        self.hold(self.lb)
        with self.assertRaises(infolder.Refused) as cm:
            self.res(self.x / "b")
        self.assertEqual(str(cm.exception), "--in %s is refused: it can't be read now" % (self.x / "b"))

    def test_spellings_of_a_stuck_folder_that_holds_a_root_share_one_cap(self):
        inner = self.base / "abcdefgh" / "root"
        inner.mkdir(parents=True)
        self.set_roots(inner)
        self.fold(True)
        real, stuck = guard._resolve, str(inner.parent).lower()

        def held(path, _seen=None, is_dir=False):
            if str(path).lower() == stuck:
                self.started.append(str(path))
                self.release.wait(30)
            return real(path, _seen, is_dir)
        with mock.patch.object(guard, "_resolve", held):
            for n in range(12):
                name = "".join(c.upper() if n >> i & 1 else c for i, c in enumerate("abcdefgh"))
                with self.assertRaises(infolder.Refused):
                    self.res(self.base / name)
        self.assertEqual(len(self.started), infolder.MAX_STUCK_FOLDERS)

    def test_replay_drops_the_search_rather_than_replay_it_narrower(self):
        from hayfind import replay
        self.hold(self.lb)
        table = mock.Mock(doc_paths=[])
        with self.assertRaises(replay.Unresolved) as cm:
            replay.scope_today({"paths": [str(self.x)]}, table, {})
        self.assertEqual(cm.exception.args, (str(self.x), self.NOTE % self.lb))


class TestPathconf(unittest.TestCase):
    """setup.ignores_case asks pathconf through ctypes: os.pathconf keeps the GIL while it blocks, so the wait for
    it in infolder could never time out and every thread of the process would stand still."""

    def test_the_case_rule_is_asked_on_a_route_that_releases_the_gil(self):
        asked = []
        real = setup._pathconf

        def spy(p, name):
            asked.append(p)
            return real(p, name)
        folder = os.path.realpath(tempfile.gettempdir())
        with mock.patch("os.pathconf", side_effect=AssertionError("holds the GIL")), \
                mock.patch.object(setup, "_pathconf", spy):
            self.assertIn(setup.ignores_case(folder), (True, False))
        self.assertEqual(asked, [folder])
        self.assertFalse(setup._libc_pathconf()._flags_ & ctypes._FUNCFLAG_PYTHONAPI)   # ctypes drops the GIL

    def test_it_answers_as_os_pathconf_does(self):
        base = tempfile.mkdtemp(prefix="hf-pc-", dir="/tmp")
        self.addCleanup(shutil.rmtree, base, True)
        odd = os.path.join(base, "m\u00f8te r")
        os.mkdir(odd)
        for path in (base, odd, os.fsencode(odd), "/"):
            for name in (setup._PC_CASE_SENSITIVE, os.pathconf_names["PC_NAME_MAX"],
                         os.pathconf_names["PC_PATH_MAX"]):
                self.assertEqual(setup._pathconf(path, name), os.pathconf(path, name), (path, name))
        missing = os.path.join(base, "gone")
        with self.assertRaises(OSError) as want:
            os.pathconf(missing, setup._PC_CASE_SENSITIVE)
        with self.assertRaises(OSError) as got:
            setup._pathconf(missing, setup._PC_CASE_SENSITIVE)
        self.assertEqual((type(got.exception), got.exception.errno, got.exception.filename),
                         (type(want.exception), want.exception.errno, want.exception.filename))
        for bad in ("a\x00b", "\ud800"):
            with self.assertRaises(ValueError):
                setup._pathconf(bad, setup._PC_CASE_SENSITIVE)


if __name__ == "__main__":
    unittest.main()
