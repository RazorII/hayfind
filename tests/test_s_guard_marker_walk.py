"""test_s_guard_marker_walk.py: where the look upwards for a browser profile's marker file ends, on the standard
library alone.

    scripts/run-tests.sh test_s_guard_marker_walk

A folder that holds a marker file (guard.S.BROWSER_PROFILE_MARKERS) is a browser profile, and nothing in it is read.
Every caller that looks upwards for one (refuse_deep, the listing behind a name's lookup, and --in) stops at the home
folder: a marker in the home or above it doesn't count. The home counts as spelled and by its real path, so a home
reached through a link, or through two, ends the look as a plain one does. Each test makes such homes in a temp folder
and asks every caller, for a marker above the home, in it, below it and beside it. What else is protected stays
refused with a marker in the home, under every spelling of it. A path with two leading slashes is judged as with one.

Every folder is made for the test, every text is invented, and the account's home is never used. Standard library
only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import collections
import errno
import os
import shutil
import tempfile
import types
import unicodedata
import unittest
from pathlib import Path
from unittest import mock

from _harness import require_temp_home   # noqa: E402

require_temp_home("test_s_guard_marker_walk")

from hayfind import common as C             # noqa: E402
from hayfind import guard, infolder, locations  # noqa: E402

TEXT = "quokka\n"
MARKERS = sorted(guard.S.BROWSER_PROFILE_MARKERS)
STORE = "credential store (deny-list)"
LINKED = "credential store (a deny-list path is a link to it)"
SAFARI_ITEM = "browser profile (Safari, not one of the three allowed items)"
STORE_COPY = "a store copy of hayfind's (the apple reader only)"
INSIDE = "inside a browser profile"
SENTENCE = "it leads into a place the guard refuses"
HOMES = {                                                # the home as named -> the links, in the temp folder
    "plain": ("up/home", {}),
    "a link": ("link-home", {"link-home": "up/home"}),
    "two links": ("first", {"first": "second", "second": "up/home"}),
    "a folder on the way is a link": ("way/home", {"way": "up"}),
}
ABOVE = {"above": "up", "far above": "", "in the home": "up/home"}    # where a marker doesn't count
FILES = ("up/home/docs/a.md", "up/home/docs/cookies/b.md", "up/home/docs/deep/er/c.md", "up/home/top.md",
         "up/home/Profile/d.md", "up/home/Profile/sub/e.md", "up/home/.ssh/f.md", "up/home/dotfiles/aws/g.md",
         "up/home/Library/Safari/h.md", "up/home/state/stores/NoteStore.sqlite", "up/home/state/stores/raw/i.md",
         "up/beside/j.md", "up/beside/sub/k.md", "other/l.md")
LINKS = {"up/home/.aws": "dotfiles/aws",                 # a deny-list folder that is a link
         "up/home/docs/profile": "../Profile",           # a folder link and file links into a profile
         "up/home/docs/sub": "../Profile/sub",           # one straight into it: no marker beside the link
         "up/home/docs/d.md": "../Profile/d.md",
         "up/home/docs/j.md": "../../beside/j.md"}
PROFILES = ("up/home/Profile", "up/beside")              # these always hold a marker


class Case(unittest.TestCase):
    def patch(self, obj, name, value):
        p = mock.patch.object(obj, name, value)
        p.start()
        self.addCleanup(p.stop)

    def make(self, kind, marker=None, name=MARKERS[0]):
        """A temp folder with FILES, LINKS and PROFILES, a marker file at ABOVE[marker], and the home named as HOMES
        has it, which the guard takes for the account's."""
        self.base = os.path.realpath(tempfile.mkdtemp(prefix="hf-mw-", dir="/tmp"))
        self.addCleanup(shutil.rmtree, self.base, True)
        for rel in FILES + tuple(p + "/" + name for p in PROFILES):
            self.write(rel)
        home, links = HOMES[kind]
        for rel, target in list(LINKS.items()) + list(links.items()):
            os.symlink(target, self.at(rel))
        if marker:
            self.write(os.path.join(ABOVE[marker], name))
        self.real = self.at("up/home")
        self.use_home(self.at(home))
        self.assertEqual(os.path.realpath(self.home), self.real)

    def use_home(self, home):
        self.home = home
        self.patch(guard, "HOME_DIR", home)
        self.patch(guard, "CRED_PATHS", guard.deny_paths(home))
        self.patch(guard, "SAFARI", os.path.join(home, "Library", "Safari"))
        self.patch(guard, "_LINKED", None)
        self.patch(C.P, "stores", Path(home) / "state" / "stores")

    def at(self, rel):
        return os.path.join(self.base, rel) if rel else self.base

    def write(self, rel):
        os.makedirs(os.path.dirname(self.at(rel)), exist_ok=True)
        with open(self.at(rel), "w", encoding="utf-8") as f:
            f.write(TEXT)

    def ways(self, rel):
        """`rel`, below the home, under the home as named and by its real path."""
        return [os.path.join(h, rel) for h in dict.fromkeys((self.home, self.real))]

    # ---- every caller, each with the configured root `root`

    def read(self, p, root):
        with mock.patch.object(C, "ROOTS", {"file": [Path(root)]}):
            try:
                return guard.safe_read_bytes(p).decode()
            except guard.Refused as e:
                return e.reason

    def walk(self, root):
        """What the walk of `root` yields and the reader then opens, below it; None when `root` is refused."""
        ctx = C.ScanCtx(full=True, known={}, stats=collections.Counter(), staging=Path(self.at("staging")))
        try:
            found = [p for p, _st in guard.walk(root, ctx, hidden=True)]
        except guard.Refused:
            return None
        return sorted(os.path.relpath(p, root) for p in found if self.read(p, root) == TEXT)

    def root(self, p):
        try:
            return guard.check_root(p)
        except guard.Refused as e:
            return e.reason

    def search_in(self, p, root):
        with mock.patch.dict(infolder._REAL_ROOTS, clear=True), mock.patch.object(C, "ROOT_PATHS", (Path(root),)), \
                mock.patch.object(C, "FIRST_ROOT", Path(root)):
            try:
                return infolder.resolve([infolder.normalise(p)], [])
            except infolder.Refused as e:
                return str(e)


class TestTheHomeEndsTheLook(Case):
    def everything_reads(self):
        docs = ["a.md", "cookies/b.md", "deep/er/c.md"]
        for h in dict.fromkeys((self.home, self.real)):
            root = os.path.join(h, "docs")
            self.assertIsNone(self.root(root))
            self.assertEqual(self.walk(root), docs)
            self.assertEqual(self.search_in(os.path.join(root, "deep"), root), ["deep"])
            for rel in docs:
                self.assertIsNone(guard.refuse_deep(os.path.join(root, rel), on_disk=True))
            self.assertEqual(self.read(os.path.join(h, "top.md"), h), TEXT)
            listing = guard._listing(root, {})
            self.assertIn("cookies", getattr(listing, "names", ()))

    def test_a_marker_in_the_home_or_above_it_does_not_count(self):
        for kind in HOMES:
            for marker in (None,) + tuple(ABOVE):
                with self.subTest(home=kind, marker=marker):
                    self.make(kind, marker)
                    self.everything_reads()

    def test_whatever_the_markers_name(self):
        for name in MARKERS:
            for marker in ("above", "in the home"):
                with self.subTest(name=name, marker=marker):
                    self.make("a link", marker, name)
                    self.everything_reads()

    def test_the_home_itself_as_a_root_is_judged_as_before(self):
        for kind in HOMES:
            for marker, why in ((None, None), ("above", INSIDE), ("in the home", "a browser profile (contains ")):
                with self.subTest(home=kind, marker=marker):
                    self.make(kind, marker)
                    for h in self.ways(""):
                        got = self.root(h)
                        self.assertTrue(got is None if why is None else why in got, got)

    def test_each_look_finds_the_homes_spellings_once(self):
        self.make("a link", "in the home")
        with mock.patch.object(guard, "_home_spellings", wraps=guard._home_spellings) as m:
            self.assertIsNone(guard._profile_above(os.path.join(self.real, "docs", "deep", "er")))
        self.assertEqual(m.call_count, 1)


class TestAProfileStaysRefused(Case):
    def test_below_the_home(self):
        for kind in HOMES:
            for marker in (None,) + tuple(ABOVE):
                with self.subTest(home=kind, marker=marker):
                    self.make(kind, marker)
                    for h in dict.fromkeys((self.home, self.real)):
                        for rel in ("Profile/d.md", "Profile/sub/e.md", "docs/d.md", "docs/profile/d.md",
                                    "docs/profile/sub/e.md", "docs/sub/e.md"):
                            self.assertIn(INSIDE, self.read(os.path.join(h, rel), h), rel)
                        for rel in ("Profile", "Profile/sub", "docs/profile", "docs/profile/sub", "docs/sub"):
                            self.assertIn("browser profile", self.root(os.path.join(h, rel)), rel)
                            self.assertIn(SENTENCE, self.search_in(os.path.join(h, rel), h), rel)
                            self.assertIsNone(guard._listing(os.path.join(h, rel), {}), rel)
                        got = self.walk(h)               # (a home with a marker in or above it is no root)
                        self.assertEqual(got is None, marker is not None)
                        if got is not None:
                            self.assertIn("docs/a.md", got)                          # a control
                            self.assertEqual([r for r in got if "rofile" in r
                                              or r in ("docs/d.md", "docs/j.md", "docs/sub/e.md")], [])
                        self.assertEqual(self.walk(os.path.join(h, "docs")), ["a.md", "cookies/b.md", "deep/er/c.md"])

    def test_beside_the_home(self):
        for kind in HOMES:
            for marker in (None, "in the home"):
                with self.subTest(home=kind, marker=marker):
                    self.make(kind, marker)
                    for rel in ("up/beside/j.md", "up/beside/sub/k.md", "up/home/docs/j.md"):
                        self.assertIn(INSIDE, self.read(self.at(rel), self.base), rel)
                    self.assertIn("browser profile", self.root(self.at("up/beside/sub")))
                    self.assertIn(SENTENCE, self.search_in(self.at("up/beside/sub"), self.base))
                    self.assertEqual(self.read(self.at("other/l.md"), self.base), TEXT)  # a control

    def test_a_marker_far_above_counts_for_what_is_not_in_the_home(self):
        for kind in HOMES:
            with self.subTest(home=kind):
                self.make(kind, "far above")
                self.assertIn(INSIDE, self.read(self.at("other/l.md"), self.base))
                self.assertEqual(self.read(self.at("up/home/docs/a.md"), self.base), TEXT)


class TestTheDiskDoesNotSay(Case):
    """Only "no such file" and "not a folder" mean that a folder holds no marker."""

    def failing(self, folder, code):
        plain = os.lstat

        def lstat(p, *a, **k):
            if isinstance(p, str) and os.path.dirname(p) == folder and os.path.basename(p) in MARKERS:
                raise OSError(code, os.strerror(code), p)
            return plain(p, *a, **k)
        return mock.patch.object(os, "lstat", lstat)

    def test_what_is_no_marker(self):
        self.make("plain")
        for code in (errno.ENOENT, errno.ENOTDIR):
            with self.failing(self.at("up/home/docs"), code):
                self.assertEqual(self.read(self.at("up/home/docs/a.md"), self.home), TEXT)

    def test_anything_else_is_not_read(self):
        self.make("plain")
        docs = self.at("up/home/docs")
        for code in (errno.EIO, errno.ETIMEDOUT, errno.EACCES, errno.EPERM, errno.ESTALE, errno.ELOOP):
            with self.subTest(error=os.strerror(code)), self.failing(docs, code):
                for rel in ("a.md", "deep/er/c.md"):
                    with self.assertRaises(guard.CantTell) as said:
                        self.read(os.path.join(docs, rel), self.home)
                    self.assertIn(os.strerror(code), str(said.exception))
                self.assertIsNone(guard._listing(os.path.join(docs, "deep"), {}))
                self.assertRaises(guard.CantTell, guard.check_root, docs)
                self.assertEqual(self.search_in(os.path.join(docs, "deep"), self.home), infolder._UNREADABLE % (
                    os.path.join(docs, "deep")))
                ctx = C.ScanCtx(full=True, known={}, stats=collections.Counter(), staging=Path(self.at("staging")))
                got = [os.path.relpath(p, self.home) for p, _st in guard.walk(self.home, ctx, skip_dirs=("state",))]
                self.assertEqual(got, ["top.md"])
                self.assertIn("docs", ctx.unlisted)
                with mock.patch.dict(os.environ, HOME=self.home):
                    a = locations.Rules(locations.settings({"roots": [self.home]}.get)).read(os.path.join(docs, "a.md"))
                self.assertFalse(a.known, a)
        self.assertEqual(self.read(os.path.join(docs, "a.md"), self.home), TEXT)     # a control

    def test_a_placeholder_of_icloud(self):
        self.make("plain")
        docs = self.at("up/home/docs")
        with self.failing(docs, errno.EDEADLK):
            self.assertRaises(guard.Evicted, self.read, os.path.join(docs, "a.md"), self.home)

    def test_a_link_into_a_placeholder_of_icloud(self):
        """Kept as a file that isn't downloaded, by both walks. That's no trouble to tell anybody about, so nothing is
        counted or noted as a place the disk can't tell about, as it is for any other error."""
        self.make("plain")
        docs = self.at("up/home/docs")
        os.symlink("docs/deep/er/c.md", self.at("up/home/c-link.md"))
        for code, kept in ((errno.EDEADLK, "evicted_dirs"), (errno.EIO, "unlisted")):
            for rows in (False, True):
                with self.subTest(error=os.strerror(code), rows=rows), self.failing(docs, code), mock.patch.dict(
                        os.environ, HOME=self.home):
                    ctx = C.ScanCtx(full=True, known={}, stats=collections.Counter(), staging=Path(self.at("staging")))
                    if rows:
                        rules = locations.Rules(locations.settings({"roots": [self.home]}.get))
                        for start in rules.starts():
                            list(guard.walk_files(rules, start, ctx))
                    else:
                        list(guard.walk(self.home, ctx, skip_dirs=("state",)))
                    other = {"evicted_dirs": "unlisted", "unlisted": "evicted_dirs"}[kept]
                    self.assertIn("c-link.md", {os.path.basename(x) for x in getattr(ctx, kept)})
                    self.assertNotIn("c-link.md", {os.path.basename(x) for x in getattr(ctx, other)})
                    self.assertEqual(bool(ctx.stats["cant_tell"]), kept == "unlisted")

    def test_a_marker_that_is_there_counts(self):
        """In the folder itself or one above it, whatever the disk says about the rest."""
        self.make("plain")
        with self.failing(self.at("up/home/Profile/sub"), errno.EIO):
            self.assertIn(INSIDE, self.read(self.at("up/home/Profile/sub/e.md"), self.home))
        plain, last = os.lstat, MARKERS[-1]
        shutil.move(self.at("up/home/Profile/" + MARKERS[0]), self.at("up/home/Profile/" + last))

        def lstat(p, *a, **k):
            if os.path.basename(p) in MARKERS[:-1]:
                raise OSError(errno.EIO, "io", p)
            return plain(p, *a, **k)
        with mock.patch.object(os, "lstat", lstat):
            self.assertEqual(guard._profile_marker(self.at("up/home/Profile")), last)


class TestTheRestStaysRefused(Case):
    def test_under_every_spelling_with_a_marker_in_the_home_or_not(self):
        for kind in HOMES:
            for marker in (None, "in the home"):
                with self.subTest(home=kind, marker=marker):
                    self.make(kind, marker)
                    for rel, why in ((".ssh/f.md", STORE), (".aws/g.md", STORE), ("dotfiles/aws/g.md", LINKED),
                                     ("Library/Safari/h.md", SAFARI_ITEM),
                                     ("state/stores/NoteStore.sqlite", STORE_COPY),
                                     ("state/stores/raw/i.md", STORE_COPY)):
                        for p in self.ways(rel):
                            guard._LINKED = None
                            self.assertEqual(guard.refuse_deep(p, on_disk=True), why, p)
                            self.assertIn(why, self.read(p, self.base), p)
                            self.assertNotEqual(self.read(p, os.path.dirname(p)), TEXT, p)
                    self.assertEqual(self.walk(os.path.join(self.home, "dotfiles")), [])
                    got = self.walk(self.home)
                    if marker is None:
                        self.assertEqual(got, ["docs/a.md", "docs/cookies/b.md", "docs/deep/er/c.md", "top.md"])

    def test_a_linked_home_answers_as_a_plain_one_for_every_file(self):
        for marker in (None,) + tuple(ABOVE):
            answers = {}
            for kind in HOMES:
                self.make(kind, marker)
                rels = sorted(os.path.relpath(os.path.join(d, n), self.base)
                              for d, _dirs, names in os.walk(self.base) for n in names)
                got = {}
                for rel in rels:
                    guard._LINKED = None
                    got[rel] = (self.read(self.at(rel), self.base).replace(self.base, "<base>"),
                                str(guard.refuse_deep(self.at(rel))).replace(self.base, "<base>"))
                answers[kind] = got
            for kind in HOMES:
                with self.subTest(home=kind, marker=marker):
                    self.assertEqual(answers[kind], answers["plain"])
            self.assertIn(TEXT, [a[0] for a in answers["plain"].values()])           # a control


class TestTwoLeadingSlashes(Case):
    """macOS reads //private/tmp as /private/tmp, and os.path.normpath keeps the two slashes."""

    def test_a_path_is_judged_as_with_one(self):
        """Every file and folder, with the home and hayfind's own folder written either way too: what is refused stays
        refused for the same reason, and a marker above the home refuses nothing in it."""
        for kind in HOMES:
            for marker in (None,) + tuple(ABOVE):
                self.make(kind, marker)
                rels = sorted(os.path.relpath(os.path.join(d, n), self.base)
                              for d, dirs, names in os.walk(self.base) for n in dirs + names)
                paths = [self.at(rel) for rel in rels] + [os.path.join(self.home, x) for x in (
                    ".ssh/f.md", ".SSH/f.md", "Library/Safari/h.md", "docs/a.md", "state/stores/NoteStore.sqlite")]
                want = [(guard.refuse_deep(p, on_disk=True), guard.refuse_deep(p), guard.refuse(p, is_dir=False),
                         guard.refuse(p, is_dir=True)) for p in paths]
                self.assertIsNone(want[rels.index("up/home/docs/a.md")][0])                      # controls
                for rel, why in (("up/home/.ssh/f.md", STORE), ("up/home/Library/Safari/h.md", SAFARI_ITEM),
                                 ("up/home/state/stores/NoteStore.sqlite", STORE_COPY)):
                    self.assertEqual(want[rels.index(rel)][0], why)
                for home in (self.home, "/" + self.home):
                    self.use_home(home)
                    for p, answers in zip(paths, want):
                        for way in ("/", "//", "///"):
                            q = way + p.lstrip("/")
                            with self.subTest(home=kind, marker=marker, spelled=home[:2], q=q):
                                self.assertEqual((guard.refuse_deep(q, on_disk=True), guard.refuse_deep(q),
                                                  guard.refuse(q, is_dir=False), guard.refuse(q, is_dir=True)), answers)

    def test_a_protected_place_written_with_two(self):
        """A plug-in's entry for the deny list, one that names the data volume itself included."""
        self.make("plain")
        for entry in (self.at("other"), guard.DATA_VOLUME):
            for spelled in (entry, "/" + entry):
                self.patch(guard, "CRED_PATHS", [spelled])
                self.patch(guard, "_LINKED", None)
                for p in (entry, entry + "/x.md", "/" + entry + "/x.md"):
                    with self.subTest(entry=spelled, p=p):
                        self.assertEqual(guard.refuse(p, is_dir=False), STORE)
                self.assertIsNone(guard.refuse(self.at("up/home/docs/a.md"), is_dir=False))      # a control

    def test_the_apple_reader_opens_its_copies(self):
        self.make("plain")
        ask = types.ModuleType("hayfind.readers.apple")
        exec("def ask(f, *a):\n    return f(*a)\n", ask.__dict__)
        rel = "up/home/state/stores/NoteStore.sqlite"
        for stores in (self.at("up/home/state/stores"), "/" + self.at("up/home/state/stores")):
            for root in (stores, "/" + stores.lstrip("/"), "//" + stores.lstrip("/")):
                with mock.patch.object(C.P, "stores", Path(stores)), \
                        mock.patch.object(C, "ROOTS", {"note": [Path(root)]}):
                    for p in (self.at(rel), "/" + self.at(rel)):
                        with self.subTest(stores=stores, root=root, p=p):
                            self.assertIsNone(ask.ask(guard.refuse_deep, p))
                            self.assertEqual(guard.refuse_deep(p), STORE_COPY)


class TestSpellings(Case):
    def test_a_home_whose_link_is_moved(self):
        """The next look follows the link: the new home ends it, and the old one is a folder like any other."""
        self.make("a link", "in the home")
        new = self.at("next/home")
        self.write("next/home/docs/a.md")
        self.write("next/home/" + MARKERS[0])
        self.write("next/home/.ssh/f.md")
        old_doc, new_doc = os.path.join(self.real, "docs/a.md"), os.path.join(new, "docs/a.md")
        self.assertIsNone(guard.refuse_deep(old_doc))
        self.assertIn(INSIDE, guard.refuse_deep(new_doc))
        os.unlink(self.home)
        os.symlink("next/home", self.home)
        guard._LINKED = None                             # as after _LINKS_KEPT seconds
        self.assertIsNone(guard.refuse_deep(new_doc))
        self.assertIn(INSIDE, guard.refuse_deep(old_doc))
        self.assertEqual(self.read(os.path.join(self.home, "docs/a.md"), self.home), TEXT)
        self.assertIn("credential store", guard.refuse_deep(os.path.join(new, ".ssh/f.md")))
        self.assertIn("credential store", self.read(os.path.join(self.home, ".ssh/f.md"), self.home))

    def test_a_path_with_two_leading_slashes_ends_the_look_too(self):
        """os.path.dirname("//") is "//", so a look that ends only at "/" never ends."""
        looks, real = [], os.path.dirname

        def dirname(p):
            looks.append(p)
            if len(looks) > 200:
                raise AssertionError("the look doesn't end: %s" % (looks[-3:],))
            return real(p)
        self.make("plain")
        with mock.patch.object(os.path, "dirname", dirname):
            for p in ("//", "//nowhere", "/" + self.at("other"), "/" + self.at("up/home/docs/deep")):
                with self.subTest(p=p):
                    del looks[:]
                    self.assertIsNone(guard._profile_above(p))
            del looks[:]
            self.assertEqual(guard._profile_above("/" + self.at("up/beside/sub")),
                             ("/" + self.at("up/beside"), MARKERS[0]))
            for rel, root, want in (("up/beside/sub/k.md", self.base, INSIDE),
                                    ("other/l.md", "/" + self.base, TEXT)):              # (the second: a control)
                del looks[:]
                self.assertIn(want, self.read("/" + self.at(rel), root))

    def test_a_home_not_written_in_its_normal_form(self):
        for spelled in ("up//home", "up/./home", "up/beside/../home", "up/home/"):
            with self.subTest(home=spelled):
                self.make("plain", "in the home")
                self.use_home(self.at(spelled))
                self.assertIsNone(guard.refuse_deep(self.at("up/home/docs/a.md")))
                self.assertIn(INSIDE, guard.refuse_deep(self.at("up/beside/j.md")))
        self.make("plain", "in the home")
        self.use_home("/" + self.real)
        self.assertIsNone(guard.refuse_deep(self.at("up/home/docs/a.md")))
        self.make("plain", "in the home")
        here = os.getcwd()
        self.addCleanup(os.chdir, here)
        os.chdir(self.base)
        self.use_home("up/home")
        self.assertIsNone(guard.refuse_deep(self.at("up/home/docs/a.md")))

    def test_either_unicode_form(self):
        nfc, nfd = (unicodedata.normalize(f, "caf\N{LATIN SMALL LETTER E WITH ACUTE}") for f in ("NFC", "NFD"))
        self.assertNotEqual(nfc, nfd)
        self.make("plain")
        for on_disk in (nfc, nfd):
            for spelled in (nfc, nfd):
                for link in (False, True):
                    with self.subTest(on_disk=ascii(on_disk), spelled=ascii(spelled), link=link):
                        os.makedirs(self.at(on_disk + "/docs"))
                        self.write(on_disk + "/docs/a.md")
                        self.write(on_disk + "/" + MARKERS[0])
                        if not os.path.isdir(self.at(spelled)):
                            self.skipTest("this volume tells the two forms apart")
                        home = self.at(spelled)
                        if link:
                            home = self.at("accent-link")
                            os.symlink(spelled, home)
                        self.use_home(home)
                        self.assertEqual(self.read(os.path.join(home, "docs/a.md"), home), TEXT)
                        self.assertIsNone(self.root(os.path.join(home, "docs")))
                        self.assertIsNotNone(guard._listing(os.path.join(home, "docs"), {}))
                        if link:
                            os.unlink(home)
                        shutil.rmtree(self.at(on_disk))

    def test_the_home_in_another_letter_case_or_through_another_link_is_like_any_folder(self):
        """The look goes on past the home there, for a plain home and for a linked one alike: more is refused, never
        less."""
        for kind in HOMES:
            with self.subTest(home=kind):
                self.make(kind, "in the home")
                os.symlink("up/home", self.at("another"))
                for p in (self.at("up/HOME/docs/a.md"), self.at("another/docs/a.md"),
                          guard.DATA_VOLUME + os.path.join(self.real, "docs/a.md")):
                    if os.path.exists(p):
                        self.assertIn(INSIDE, guard.refuse_deep(p), p)


if __name__ == "__main__":
    unittest.main()
