"""test_s_guard_home_link.py: the deny-list and Safari's folder under a home folder reached through a link, on the
standard library alone.

    scripts/run-tests.sh test_s_guard_home_link

The guard follows every link before it judges a path (_resolve), so under a home folder whose own path runs through a
link (a home under /tmp is under /private/tmp) a path reaches the rules spelled from the home's real path. Each test
makes such a home, a temp folder and a link to it, never the account's home, and gives the guard the link as its home,
as a HOME under /tmp does. The deny-list's paths and Safari's folder are then refused under the real path as under the
link: by refuse(); by `--in` as the server resolves it (infolder.resolve): a store under a root by the guard's reason,
a folder link in a root into one by the fixed sentence that never names it, and a store under no root by its text,
with nothing in a store listed or stat'ed; by the collector's calls into the guard (check_root, walk,
safe_read_bytes), with nothing in a store listed, stat'ed or opened; and in a fresh process whose HOME is the link,
as the guard builds its lists on import. A home with no link on its path keeps its one spelling, and every entry the
link's spelling gave is still listed, in the same order.
The look up the parents for a browser-profile marker stops at the home under either spelling.

Standard library only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import builtins
import collections
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from _harness import SRC, require_temp_home   # noqa: E402

require_temp_home("test_s_guard_home_link")

from hayfind import common as C             # noqa: E402
from hayfind import guard, infolder         # noqa: E402

STORE = "credential store (deny-list)"
SAFARI_ITEM = "browser profile (Safari, not one of the three allowed items)"
ITEM = "zz-item.db"                                    # in Safari's folder, and not one of the three allowed items
ALLOWED = sorted(guard.S.SAFARI_ALLOWED)[0]
MARKER = sorted(guard.S.BROWSER_PROFILE_MARKERS)[0]
STORES = (".ssh", "Library/Keychains")                 # two deny-listed folders: one a dot-folder, one not
FILES = {
    ".ssh/keys/notes.txt": "quokka\n",                 # a name no other rule refuses: only the deny-list does
    "Library/Keychains/notes.txt": "quokka\n",
    "Library/Safari/" + ITEM: "quokka\n",
    "Library/Safari/" + ALLOWED: "quokka\n",
    "docs/a.md": "quokka\n",
}
LINKS = {                                              # file links below the home into its stores
    "docs/ssh.md": "../.ssh/keys/notes.txt",
    "docs/keychain.md": "../Library/Keychains/notes.txt",
}


def make_home(test):
    """(base, home, real): a fresh temp folder `base` holding the home folder `real` (FILES and LINKS made in it) and
    `home`, a link to it. Removed at the end of the test."""
    base = os.path.realpath(tempfile.mkdtemp(prefix="hf-hl-", dir="/tmp"))
    test.addCleanup(shutil.rmtree, base, True)
    real, home = os.path.join(base, "real-home"), os.path.join(base, "link-home")
    for rel, text in FILES.items():
        p = os.path.join(real, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8") as f:
            f.write(text)
    for rel, target in LINKS.items():
        os.symlink(target, os.path.join(real, rel))
    os.makedirs(os.path.join(real, "Library", "Safari", "LocalStorage"))
    os.symlink(real, home)
    test.assertNotEqual(os.path.realpath(home), home)                      # a control: the home runs through a link
    test.assertEqual(os.path.realpath(home), real)
    return base, home, real


class LinkedHome(unittest.TestCase):
    """The guard's home is `home`, a link to the folder `real`, with its lists made for it as test_s_foundation's
    scenario makes them for a fake home (deny_paths(home) added to CRED_PATHS) and Safari's folder under it."""

    def setUp(self):
        self.base, self.home, self.real = make_home(self)
        for p in (mock.patch.object(guard, "HOME_DIR", self.home),
                  mock.patch.object(guard, "CRED_PATHS", guard.deny_paths(self.home) + list(guard.CRED_PATHS)),
                  mock.patch.object(guard, "SAFARI", os.path.join(self.home, "Library", "Safari"))):
            p.start()
            self.addCleanup(p.stop)

    def spellings(self, rel):
        """`rel` below the home as the link spells it and as the real path does."""
        return [os.path.join(self.home, rel), os.path.join(self.real, rel)]

    def in_a_store(self, p):
        """True when `p` is a store of STORES, or inside one, under either spelling of the home."""
        p = os.path.normpath(os.fsdecode(p))
        return any(p == s or p.startswith(s + "/") for rel in STORES for s in self.spellings(rel))


class TestLists(LinkedHome):
    def expected(self, home):
        return [os.path.normpath(home + p[1:]) if p.startswith("~") else os.path.normpath(p)
                for p in list(guard.S.CREDENTIAL_PATHS) + guard.LOCAL_DENY]

    def test_the_deny_list_holds_both_spellings_of_the_home(self):
        got = guard.deny_paths(self.home)
        for p in self.expected(self.home) + self.expected(self.real):
            self.assertIn(p, got)

    def test_the_links_spelling_keeps_every_entry_in_its_order(self):
        got = guard.deny_paths(self.home)
        self.assertEqual([p for p in got if not p.startswith(self.real + "/")], self.expected(self.home))

    def test_a_home_with_no_link_on_its_path_keeps_one_spelling(self):
        self.assertEqual(guard.deny_paths(self.real), self.expected(self.real))


class TestRefuse(LinkedHome):
    def test_a_store_is_refused_under_either_spelling(self):
        for rel, is_dir in ((".ssh", True), (".ssh/keys", True), (".ssh/keys/notes.txt", False),
                            ("Library/Keychains", True), ("Library/Keychains/notes.txt", False)):
            for p in self.spellings(rel):
                with self.subTest(p=p):
                    self.assertEqual(guard.refuse(p, is_dir=is_dir), STORE)
                    self.assertEqual(guard.refuse(p, is_dir=is_dir, on_disk=True), STORE)

    def test_safari_keeps_its_three_items_under_either_spelling(self):
        for p in self.spellings("Library/Safari/" + ITEM):
            with self.subTest(p=p):
                self.assertEqual(guard.refuse(p, is_dir=False), SAFARI_ITEM)
        for p in self.spellings("Library/Safari/LocalStorage"):
            with self.subTest(p=p):
                self.assertEqual(guard.refuse(p, is_dir=True), SAFARI_ITEM)
        for p in self.spellings("Library/Safari/" + ALLOWED) + self.spellings("docs/a.md"):   # controls
            with self.subTest(p=p):
                self.assertIsNone(guard.refuse(p, is_dir=False))


class TestSearchIn(LinkedHome):
    """`--in FOLDER` as the server resolves it (infolder.resolve), with a profile root beside the home (root), the
    home through its link, or the home's real path. A folder under no root is refused by its text before the guard is
    asked; under a root, a store is refused with the guard's reason under either spelling of the home, and a folder
    link into one with the fixed sentence, which names neither the store nor the link's target."""

    def setUp(self):
        super().setUp()
        p = mock.patch.dict(infolder._REAL_ROOTS, clear=True)          # each test's roots resolved afresh
        p.start()
        self.addCleanup(p.stop)
        self.r1 = Path(self.base) / "root"
        (self.r1 / "Shared").mkdir(parents=True)
        (self.r1 / "Link").symlink_to(os.path.join(self.real, ".ssh", "keys"))
        os.mkdir(os.path.join(self.real, ".ssh", "keys", "sub"))
        self.roots(self.r1)

    def roots(self, *roots):
        for p in (mock.patch.object(C, "ROOT_PATHS", tuple(roots)), mock.patch.object(C, "FIRST_ROOT", roots[0])):
            p.start()
            self.addCleanup(p.stop)
        infolder._REAL_ROOTS.clear()

    def resolve(self, name):
        return infolder.resolve([infolder.normalise(str(name))], [])

    def refused(self, name, inside=STORES):
        """The Refused detail for --in `name`; no folder at or below a place of `inside` (under either spelling of
        the home) was given to os.listdir, os.scandir, os.lstat, os.stat or the guard's _kept_listing on the way."""
        asked = []

        def spy(real):
            def f(p=".", *a, **k):
                asked.append(p)
                return real(p, *a, **k)
            return f
        with mock.patch("os.listdir", spy(os.listdir)), mock.patch("os.scandir", spy(os.scandir)), \
                mock.patch("os.lstat", spy(os.lstat)), mock.patch("os.stat", spy(os.stat)), \
                mock.patch.object(guard, "_kept_listing", spy(guard._kept_listing)), \
                self.assertRaises(infolder.Refused) as cm:
            self.resolve(name)
        places = [s for rel in inside for s in self.spellings(rel)]
        for d in asked:
            if isinstance(d, (str, bytes, os.PathLike)):
                d = os.path.normpath(os.fsdecode(d))
                self.assertFalse(any(d == s or d.startswith(s + "/") for s in places), d)
        return str(cm.exception)

    def test_a_store_under_no_root_is_refused_by_its_text(self):
        for p in self.spellings(".ssh/keys") + self.spellings("Library/Keychains"):
            with self.subTest(p=p):
                self.assertIn("is not a root, not inside one and holds none", self.refused(p))

    def test_a_store_in_a_root_at_the_home_is_refused_under_either_spelling(self):
        self.roots(Path(self.home))
        for p in self.spellings(".ssh/keys") + self.spellings("Library/Keychains"):
            with self.subTest(p=p):
                self.assertEqual(self.refused(p), "--in %s is refused: %s" % (p, STORE))
        for p in self.spellings("docs"):                                             # controls
            with self.subTest(p=p):
                self.assertEqual(self.resolve(p), ["docs"])

    def test_a_folder_link_in_a_root_into_the_real_paths_store_gives_the_fixed_sentence(self):
        for name in (self.r1 / "Link", self.r1 / "Link" / "sub"):
            with self.subTest(name=name):
                msg = self.refused(name)
                self.assertEqual(msg, "--in %s is refused: it leads into a place the guard refuses" % name)
                self.assertNotIn(".ssh", msg)
                self.assertNotIn(self.real, msg)

    def test_a_store_in_a_root_at_the_homes_real_path_is_refused(self):
        self.roots(Path(self.real))
        for rel in (".ssh/keys", "Library/Keychains"):
            real_p, link_p = os.path.join(self.real, rel), os.path.join(self.home, rel)
            with self.subTest(p=real_p):
                self.assertEqual(self.refused(real_p), "--in %s is refused: %s" % (real_p, STORE))
            with self.subTest(p=link_p):                     # the link's spelling is under no root: by its text
                self.assertIn("is not a root, not inside one and holds none", self.refused(link_p))
        self.assertEqual(self.resolve(os.path.join(self.real, "docs")), ["docs"])    # a control

    def test_safaris_folder_is_refused_under_either_spelling(self):
        self.roots(Path(self.home))
        for p in self.spellings("Library/Safari/LocalStorage"):
            with self.subTest(p=p):
                self.assertEqual(self.refused(p, inside=("Library/Safari/LocalStorage",)),
                                 "--in %s is refused: %s" % (p, SAFARI_ITEM))

    def test_a_normal_folder_is_still_found(self):                                   # a control
        self.assertEqual(self.resolve(self.r1 / "Shared"), ["Shared"])


class TestProfileWalk(LinkedHome):
    """The look up the parents for a browser-profile marker (refuse_deep, and `--in`'s in infolder.resolve) stops at
    the home under either spelling: a marker above the home's real path, or in the home itself, refuses nothing in
    the home, and a profile inside the home is still refused."""

    def setUp(self):
        super().setUp()
        p = mock.patch.dict(infolder._REAL_ROOTS, clear=True)          # each test's roots resolved afresh
        p.start()
        self.addCleanup(p.stop)
        os.makedirs(os.path.join(self.real, "Profile", "sub"))
        self.mark(os.path.join(self.real, "Profile"))

    def mark(self, folder):
        with open(os.path.join(folder, MARKER), "w", encoding="utf-8") as f:
            f.write("x")

    def roots(self, root):
        for p in (mock.patch.object(C, "ROOT_PATHS", (Path(root),)), mock.patch.object(C, "FIRST_ROOT", Path(root))):
            p.start()
            self.addCleanup(p.stop)
        infolder._REAL_ROOTS.clear()

    def resolve(self, name):
        return infolder.resolve([infolder.normalise(name)], [])

    def check(self, spellings, roots):
        """For --in, a root at the home's real path places only the real spelling (the link's is under no root)."""
        for root in roots:
            self.roots(root)
            for p in spellings("docs"):
                if root == self.home or p.startswith(self.real + "/"):
                    with self.subTest(root=root, p=p):
                        self.assertEqual(self.resolve(p), ["docs"])
            for p in spellings("Profile/sub"):
                if root == self.home or p.startswith(self.real + "/"):
                    with self.subTest(root=root, p=p):
                        with self.assertRaises(infolder.Refused) as cm:
                            self.resolve(p)
                        self.assertEqual(str(cm.exception),
                                         "--in %s is refused: it leads into a place the guard refuses" % p)
        for p in spellings("docs/a.md"):
            with self.subTest(p=p):
                self.assertIsNone(guard.refuse_deep(p))
                self.assertIsNone(guard.refuse_deep(p, on_disk=True))
        for p in spellings("Profile/sub/a.md"):
            with self.subTest(p=p):
                self.assertIn("inside a browser profile", guard.refuse_deep(p))
        for p in spellings("Profile/sub"):
            with self.subTest(p=p):
                self.assertIsNone(guard._listing(p, {}))             # the names' listing: none in a profile

    def test_a_marker_above_the_homes_real_path_refuses_nothing_in_the_home(self):
        self.mark(self.base)
        self.check(self.spellings, (self.home, self.real))

    def test_the_home_itself_is_not_checked_under_either_spelling(self):
        self.mark(self.real)
        self.check(self.spellings, (self.home, self.real))

    def test_a_home_with_no_link_behaves_as_before(self):
        self.mark(self.base)
        self.mark(self.real)
        with mock.patch.object(guard, "HOME_DIR", self.real):
            self.check(lambda rel: [os.path.join(self.real, rel)], (self.real,))

    def test_a_marker_above_the_homes_real_path_leaves_the_names_matched_as_the_volume_holds_them(self):
        """A name the rules meet in some spelling is matched as its folder's listing holds it, and the listing's look
        up the parents stops at the home too: a user's own `Databases` is not the store `databases`."""
        if not os.path.exists(os.path.join(self.real, "DOCS")):
            self.skipTest("the temp volume is case-sensitive")
        self.mark(self.base)
        for rel in ("mine/Databases/deep", "app/databases/deep"):
            os.makedirs(os.path.join(self.real, rel))
        self.roots(self.home)
        for p in self.spellings("mine/Databases/deep"):
            with self.subTest(p=p):
                self.assertIsNone(guard.refuse(p, is_dir=True, on_disk=True))
                self.assertIsNone(guard.refuse_deep(p + "/a.md", on_disk=True))
                self.assertEqual(self.resolve(p), ["mine/Databases/deep"])
        for p in self.spellings("app/databases/deep") + self.spellings("app/Databases/deep"):
            with self.subTest(p=p):
                self.assertEqual(guard.refuse(p, is_dir=True, on_disk=True), "browser storage (databases)")
                self.assertEqual(guard.refuse_deep(p + "/a.md", on_disk=True), "browser storage (databases)")

    def test_the_homes_real_path_is_read_once_for_many_files(self):
        asked, realpath = [], os.path.realpath

        def spy(p, *a, **k):
            asked.append(os.fspath(p))
            return realpath(p, *a, **k)
        p = os.path.join(self.real, "docs", "a.md")
        with mock.patch("os.path.realpath", spy):
            for _ in range(3):
                self.assertIsNone(guard.refuse_deep(p))
        self.assertLessEqual(asked.count(self.home), 2)                    # once for Safari's folder, once for the walk


class TestCollector(LinkedHome):
    """The collector's calls into the guard (collect's check_root and access probe, every reader's walk and
    safe_open), for a root at the home's real path; the root reached through the link is the control."""

    def use_root(self, root):
        p = mock.patch.object(C, "ROOTS", {"file": [Path(root)]})
        p.start()
        self.addCleanup(p.stop)

    def test_check_root_refuses_a_store_under_either_spelling(self):
        self.use_root(self.real)
        for rel in (".ssh", ".ssh/keys", "Library/Keychains", "Library/Safari/LocalStorage"):
            for p in self.spellings(rel):
                with self.subTest(p=p), self.assertRaises(guard.Refused):
                    guard.check_root(p)
        guard.check_root(self.real)                                                  # a control

    def test_safe_read_refuses_a_store_and_a_link_into_one(self):
        self.use_root(self.real)
        for rel in (".ssh/keys/notes.txt", "Library/Keychains/notes.txt", "Library/Safari/" + ITEM,
                    "docs/ssh.md", "docs/keychain.md"):
            p = os.path.join(self.real, rel)
            with self.subTest(p=p), self.assertRaises(guard.Refused):
                guard.safe_read_bytes(p)
        for rel in ("docs/a.md", "Library/Safari/" + ALLOWED):                       # controls
            self.assertEqual(guard.safe_read_bytes(os.path.join(self.real, rel)), b"quokka\n")

    def test_the_walk_lists_stats_and_opens_nothing_in_a_store(self):
        for root in (self.real, self.home):                                          # the link's: a control
            with self.subTest(root=root):
                self.use_root(root)
                yielded, refused, touched = self.walk(root)
                self.assertIn("docs/a.md", yielded)                                  # controls
                self.assertIn("Library/Safari/" + ALLOWED, yielded)
                for rel in yielded:
                    self.assertFalse(self.in_a_store(os.path.join(root, rel)), rel)
                for rel in ("Library/Safari/" + ITEM, "docs/ssh.md", "docs/keychain.md"):
                    self.assertNotIn(rel, yielded)
                for rel in STORES + ("Library/Safari/LocalStorage", "Library/Safari/" + ITEM):
                    self.assertIn(rel, refused)
                self.assertEqual([p for p in touched if self.in_a_store(p)], [])

    def walk(self, root):
        """(yielded, refused, touched): the walk's documents and refusals, below `root`, with hidden folders entered,
        each yielded document read through safe_read_bytes; and every path opened, listed or stat'ed meanwhile."""
        touched = []
        real_open, real_os_open, real_scandir = builtins.open, os.open, os.scandir
        real_lstat, real_stat = os.lstat, os.stat

        def spy(real):
            def f(p, *a, **k):
                if isinstance(p, (str, bytes, os.PathLike)):
                    touched.append(os.path.normpath(os.fsdecode(p)))
                return real(p, *a, **k)
            return f
        ctx = C.ScanCtx(full=True, known={}, stats=collections.Counter(), staging=Path(self.base) / "staging")
        yielded, refused = [], {}
        with mock.patch.object(builtins, "open", spy(real_open)), mock.patch.object(os, "open", spy(real_os_open)), \
                mock.patch.object(os, "scandir", spy(real_scandir)), mock.patch.object(os, "lstat", spy(real_lstat)), \
                mock.patch.object(os, "stat", spy(real_stat)):
            for p, _st in guard.walk(root, ctx, hidden=True, on_refuse=lambda r, why: refused.setdefault(r, why)):
                yielded.append(os.path.relpath(p, root))
                guard.safe_read_bytes(p, 16)
        return yielded, refused, touched


class TestFreshProcess(unittest.TestCase):
    """A process whose HOME is the link builds its lists on import (CRED_PATHS, Safari's folder) for both spellings."""

    def test_the_guard_refuses_under_the_homes_real_path(self):
        base, home, real = make_home(self)
        state = os.path.join(base, "state")
        os.mkdir(state)
        probe = ("import json, sys\nsys.path.insert(0, %r)\nimport hayfind.guard as G\n"
                 "home, real, item, allowed = sys.argv[1:]\n"
                 "out = {'home': G.HOME_DIR == home}\n"
                 "for b in (home, real):\n"
                 "    out[b] = [G.refuse(b + '/.ssh/keys/notes.txt', is_dir=False),\n"
                 "              G.refuse(b + '/Library/Keychains', is_dir=True),\n"
                 "              G.refuse(b + '/Library/Safari/' + item, is_dir=False),\n"
                 "              G.refuse(b + '/Library/Safari/' + allowed, is_dir=False)]\n"
                 "print(json.dumps(out))\n" % str(SRC))
        env = {"HOME": home, "HAYFIND_HOME": state, "PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "LANG": "en_US.UTF-8",
               "TMPDIR": base, "HAYFIND_NO_AUTODEPLOY": "1", "HAYFIND_FAKE_MODELS": "1"}
        r = subprocess.run([sys.executable, "-I", "-B", "-c", probe, home, real, ITEM, ALLOWED], capture_output=True,
                           text=True, env=env, cwd=base, timeout=120)
        self.assertEqual(r.returncode, 0, r.stderr[-2000:])
        got = json.loads(r.stdout)
        self.assertTrue(got["home"])
        for b in (home, real):
            self.assertEqual(got[b], [STORE, STORE, SAFARI_ITEM, None], b)


if __name__ == "__main__":
    unittest.main()
