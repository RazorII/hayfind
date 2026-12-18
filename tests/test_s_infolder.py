"""test_s_infolder.py: hayfind.infolder, the server-side judge of a scope's `paths` folders, on the standard library.

    scripts/run-tests.sh test_s_infolder

A folder is judged by its text against the roots before the disk is touched (nothing of a folder under no root is
stat'ed), the deny list by name, then links and browser profiles on disk (one fixed sentence, never what is behind
it); names are respelled against the paths the index holds and no folder is ever listed.

Standard library only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from _harness import PKG, is_temp, require_temp_home   # noqa: E402

require_temp_home("test_s_infolder")

from hayfind import common as C             # noqa: E402
from hayfind import denylist, guard, infolder   # noqa: E402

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
        """Every path os.lstat/stat/readlink/listdir/scandir and os.path.lexists/exists was asked for."""
        seen = []

        def spy(real):
            def f(p=".", *a, **k):
                seen.append(str(p))
                return real(p, *a, **k)
            return f
        names = ["os.lstat", "os.stat", "os.readlink", "os.listdir", "os.scandir", "os.path.lexists", "os.path.exists"]
        ctx = [mock.patch(n, spy(eval(n))) for n in names]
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
        seen, ctx = self.spies()
        self.fold(True)
        for c in ctx:
            c.start()
            self.addCleanup(c.stop)
        got = self.res(self.r1 / "Shared" / "deep", ["Shared/deep/a.md"])
        for c in ctx:
            c.stop()
        self.assertEqual(got, ["Shared/deep"])
        listed = []
        real_listdir, real_scandir = os.listdir, os.scandir
        with mock.patch("os.listdir", lambda p=".": listed.append(str(p)) or real_listdir(p)), \
                mock.patch("os.scandir", lambda p=".": listed.append(str(p)) or real_scandir(p)):
            self.res(self.r1 / "Shared" / "deep", ["Shared/deep/a.md"])
            self.res(self.base, ["Shared/deep/a.md"])
        self.assertEqual(below_or_is(listed, self.r1 / "Shared"), [])
        self.assertEqual(below_or_is(listed, self.r1), [])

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


if __name__ == "__main__":
    unittest.main()
