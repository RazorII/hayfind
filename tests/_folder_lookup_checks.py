"""_folder_lookup_checks.py: a folder is judged as a folder, a listing is made at most once more for each spelling,
and a skipped folder's name matches in any letter case; test_s_folder_lookups (/usr/bin/python3) and
test_v_folder_lookups (the venv) both run them, each on its own interpreter.

What they hold the code to:
  * listing a folder to learn how the volume spells a name in it is not a decision to read that folder, and a
    folder is never judged by the file rules: under a parent whose name holds a credential file's word ('Secrets',
    'Trade secrets', 'Credentials') or is a credential file's name ('cookies'), and under a home folder whose
    account name holds such a word, a user's own folder named like a browser store in another letter case
    ('Databases', 'webkit', 'cookies', 'partitions') is walked, read, made again by rederive and accepted as a root,
    as before; a root that is such a parent is refused, as before; a store's own folder under such a parent, or a
    spelling that reaches one, is still refused;
  * the walk lists a folder once itself, however many names in it a rule looks at, through a root reached by a
    link too; a folder a link's lookup needs before the walk reaches it is listed at most once more for each
    spelling of it the links use, a walk, so a walk stays linear; one safe_open lists a folder once at most;
    reads under one folder list its parent once while the parent is unchanged (and settled: not changed in the
    last few seconds), and again once it changes (these two skipped where no listing is kept: the account's
    home folder isn't on the Mac's data volume);
  * a folder name the walk skips (the built-in ones and exclude.dir_names) matches the folder in any letter case
    and either Unicode form, directly, through a link and when rederive makes a document again;
  * an exclude.paths entry naming a folder whose name holds a credential file's word matches the folder in another
    letter case too, as any other folder's entry does, and so does an entry that is a link to a folder named so;
    such a link to a credential file or a store is still kept as written.
Every document and path here is invented.

stdlib only; runs on /usr/bin/python3 3.9 and the venv.
"""
from __future__ import annotations

import atexit
import collections
import os
import shutil
import sys
import tempfile
from pathlib import Path
from unittest import mock

from _harness import SWEEP_DIR, require_temp_home  # noqa: E402
if SWEEP_DIR.is_dir() and str(SWEEP_DIR) not in sys.path:
    sys.path.insert(1, str(SWEEP_DIR))

if not os.environ.get("HAYFIND_HOME"):
    _T = os.path.realpath(tempfile.mkdtemp(prefix="hf-fl-", dir="/tmp"))
    atexit.register(shutil.rmtree, _T, True)
    for _var, _sub in (("HAYFIND_HOME", "home"), ("HAYFIND_PROJECTS", "projects"), ("HAYFIND_REM_DIR", "rem"),
                       ("HAYFIND_GPU_DIR", "gpu")):
        os.makedirs(os.path.join(_T, _sub), mode=0o700)
        os.environ[_var] = os.path.join(_T, _sub)
    os.environ["HAYFIND_NOTES_DB"] = os.path.join(_T, "notes", "NoteStore.sqlite")
os.environ.setdefault("HAYFIND_FAKE_MODELS", "1")
os.environ.setdefault("HAYFIND_DRY_MAIL", "1")
os.environ["HAYFIND_NO_AUTODEPLOY"] = "1"
os.environ["HAYFIND_NO_LAUNCHD"] = "1"
require_temp_home("_folder_lookup_checks")
os.makedirs(os.environ["HAYFIND_HOME"], mode=0o700, exist_ok=True)

from hayfind import common as C            # noqa: E402
from hayfind import guard as G             # noqa: E402
from hayfind.readers import files as F     # noqa: E402

TEXT = "an invented line\n"
UMLAUT = chr(0x308)                          # a combining diaeresis: NFD spells a-umlaut as "a" + this


def settled():
    """Every folder counts as settled (not changed in the last few seconds), so a kept listing serves."""
    return mock.patch.object(G, "_SETTLED", float("-inf"))


def mkdtemp(prefix):
    return os.path.realpath(tempfile.mkdtemp(prefix=prefix, dir="/tmp"))


def case_insensitive(folder):
    probe = os.path.join(folder, "CaseProbe")
    with open(probe, "w") as fh:
        fh.write("x")
    try:
        return os.path.exists(os.path.join(folder, "caseprobe"))
    finally:
        os.unlink(probe)


def write(base, rel, text=TEXT):
    p = os.path.join(base, rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8") as fh:
        fh.write(text)
    return p


def walk(root, **kw):
    ctx = C.ScanCtx(full=True, known={}, stats=collections.Counter(), staging=Path(root))
    with mock.patch.object(C, "log_event", lambda kind, **f: None):
        return sorted(os.path.relpath(p, root) for p, _ in G.walk(root, ctx, **kw))


def skip_unless_kept_on(case, folder):
    """Skips the test `case` when no listing can be kept for a folder in `folder`: the account's home folder isn't
    on the Mac's data volume, or `folder` isn't on the home folder's volume."""
    G._home_volume.cache_clear()                           # found again, as the account's home folder is now
    dev = G._home_volume()
    if dev is None:
        case.skipTest("the account's home folder isn't on the Mac's data volume, so no listing is kept here")
    if os.stat(folder).st_dev != dev:
        case.skipTest("the temp folder isn't on the home folder's volume, so no listing is kept there")


class _Listings(object):
    """Counts os.scandir calls by the folder listed, while in a `with`."""

    def __init__(self):
        self.count = collections.Counter()
        self._real = os.scandir
        self._patch = mock.patch.object(os, "scandir", self._spy)

    def _spy(self, p="."):
        self.count[os.path.normpath(os.fsdecode(p))] += 1
        return self._real(p)

    def __enter__(self):
        self._patch.start()
        return self

    def __exit__(self, *exc):
        self._patch.stop()
        return False

    def twice(self):
        return sorted(p for p, n in self.count.items() if n > 1)


class _Rederive(object):
    """F.rederive with `root` as the files root, in a `with`."""

    def __init__(self, test, root, skip=None):
        self.staging = mkdtemp("hf-fl-staging-")
        test.addCleanup(shutil.rmtree, self.staging, True)
        self.patches = [mock.patch.object(C, "FIRST_ROOT", Path(root)),
                        mock.patch.object(C, "ROOT_PATHS", (Path(root),)),
                        mock.patch.object(C, "ROOTS", dict(C.ROOTS, file=[Path(root)])),
                        mock.patch.object(C, "log_event", lambda kind, **f: None)]
        if skip is not None:
            self.patches.append(mock.patch.object(F, "SKIP_DIRS", skip))

    def __enter__(self):
        for p in self.patches:
            p.start()
        return self

    def __exit__(self, *exc):
        for p in reversed(self.patches):
            p.stop()
        return False

    def __call__(self, rel):
        return F.rederive("file:" + rel, self.staging)

# ====================================================================== a folder is judged as a folder

class FolderKindChecks(object):
    """A user's own folder named like a store in another letter case, under a parent named with a credential file's
    word, reads as it did before: the walk, safe_read_bytes, rederive and check_root all take it."""
    READ = ["Credentials/partitions/c.md", "Secrets/Databases/notes.md", "Trade secrets/webkit/a.md",
            "cookies/cookies/b.md"]
    CONTROLS = ["Secrets/plain/e.md", "cookies/f.md", "plain/Databases/d.md"]

    def tree(self):
        root = mkdtemp("hf-fl-kind-")
        self.addCleanup(shutil.rmtree, root, True)
        for rel in self.READ + self.CONTROLS:
            write(root, rel)
        return root

    def test_the_walk_reads_them(self):
        root = self.tree()
        self.assertEqual(walk(root), sorted(self.READ + self.CONTROLS))

    def test_safe_read_bytes_reads_them(self):
        root = self.tree()
        with mock.patch.object(C, "ROOTS", {"file": [Path(root)]}):
            for rel in self.READ + self.CONTROLS:
                with self.subTest(rel=rel):
                    self.assertEqual(G.safe_read_bytes(os.path.join(root, rel)), TEXT.encode())

    def test_rederive_makes_them_again(self):
        root = self.tree()
        with _Rederive(self, root) as rederive:
            for rel in self.READ + self.CONTROLS:
                with self.subTest(rel=rel):
                    self.assertIsNotNone(rederive(rel))

    def test_check_root_takes_them_and_still_refuses_such_a_parent(self):
        root = self.tree()
        for rel in ("Secrets/Databases", "Trade secrets/webkit", "Credentials/partitions", "plain/Databases",
                    "Secrets/plain"):
            with self.subTest(accepted=rel):
                G.check_root(os.path.join(root, rel))
        self.assertEqual(walk(os.path.join(root, "Secrets", "Databases")), ["notes.md"])
        self.assertEqual(walk(os.path.join(root, "Trade secrets", "webkit")), ["a.md"])
        # A root is judged by either reading, folder or file, as it always was: these names meet a file rule.
        for rel in ("Secrets", "Trade secrets", "Credentials", "cookies", "cookies/cookies"):
            with self.subTest(refused=rel):
                with self.assertRaises(G.Refused):
                    G.check_root(os.path.join(root, rel))

    def home(self):
        base = mkdtemp("hf-fl-users-")
        self.addCleanup(shutil.rmtree, base, True)
        h = os.path.join(base, "secretary")      # an account name holding a credential file's word
        for rel in ("Databases/notes.md", "webkit/a.md", "cookies/b.md", "docs/plain.md"):
            write(h, rel)
        return base, h

    def test_a_store_like_child_of_such_a_home_folder_reads_as_before(self):
        base, h = self.home()
        read = ["secretary/Databases/notes.md", "secretary/cookies/b.md", "secretary/docs/plain.md",
                "secretary/webkit/a.md"]
        with mock.patch.object(G, "HOME_DIR", h):
            self.assertEqual(walk(base), read)
            for rel in ("Databases", "webkit"):
                with self.subTest(root=rel):
                    G.check_root(os.path.join(h, rel))
            self.assertEqual(walk(os.path.join(h, "Databases")), ["notes.md"])
            with mock.patch.object(C, "ROOTS", {"file": [Path(base)]}):
                for rel in read:
                    with self.subTest(read=rel):
                        self.assertEqual(G.safe_read_bytes(os.path.join(base, rel)), TEXT.encode())
            with _Rederive(self, base) as rederive:
                for rel in read:
                    with self.subTest(rederive=rel):
                        self.assertIsNotNone(rederive(rel))


class StoreUnderSuchParentChecks(object):
    """Under the same parents, a browser store's own folder, and a spelling that reaches one, are still refused."""

    def tree(self):
        root = mkdtemp("hf-fl-store-")
        self.addCleanup(shutil.rmtree, root, True)
        if not case_insensitive(root):
            self.skipTest("the temp volume is case-sensitive")
        for rel in ("Secrets/App/WebKit/s.md", "Credentials/Partitions/p.md", "cookies/Cookies/c.md",
                    "Trade secrets/docs/plain.md"):
            write(root, rel)
        for name, target in (("to_store.md", "../../Secrets/App/webkit/s.md"),
                             ("to_parts.md", "../../Credentials/PARTITIONS/p.md")):
            os.symlink(target, os.path.join(root, "Trade secrets", "docs", name))
            self.assertTrue(os.path.exists(os.path.join(root, "Trade secrets", "docs", name)), name)
        return root

    REFUSED = ("Secrets/App/WebKit/s.md", "Credentials/Partitions/p.md", "cookies/Cookies/c.md",
               "Trade secrets/docs/to_store.md", "Trade secrets/docs/to_parts.md", "Secrets/App/webkit/s.md")

    def test_the_walk_safe_open_and_rederive_refuse_them(self):
        root = self.tree()
        self.assertEqual(walk(root), ["Trade secrets/docs/plain.md"])
        with mock.patch.object(C, "ROOTS", {"file": [Path(root)]}):
            for rel in self.REFUSED:
                with self.subTest(read=rel):
                    with self.assertRaises(G.Refused):
                        G.safe_read_bytes(os.path.join(root, rel))
        with _Rederive(self, root) as rederive:
            for rel in self.REFUSED:
                with self.subTest(rederive=rel):
                    self.assertIsNone(rederive(rel))
            self.assertIsNotNone(rederive("Trade secrets/docs/plain.md"))

    def test_check_root_refuses_them(self):
        root = self.tree()
        for rel in ("Secrets/App/WebKit", "Secrets/App/webkit", "Credentials/partitions", "cookies/COOKIES/later"):
            with self.subTest(refused=rel):
                with self.assertRaises(G.Refused):
                    G.check_root(os.path.join(root, rel))

# ====================================================================== one listing per folder

class ListingCountChecks(object):
    N = 120

    def many(self):
        root = mkdtemp("hf-fl-many-")
        self.addCleanup(shutil.rmtree, root, True)
        for i in range(self.N):
            write(root, "box/cookie-%05d.bin" % i, "x")
        write(root, "box/note.md")
        write(root, "cookies/cookie-jar.bin", "x")
        write(root, "cookies/recipe.md")
        return root

    def test_the_walk_lists_each_folder_once(self):
        root = self.many()
        with _Listings() as seen:
            got = walk(root)
        self.assertEqual(got, ["box/note.md", "cookies/recipe.md"])
        self.assertEqual(seen.twice(), [])
        self.assertEqual(seen.count[os.path.join(root, "box")], 1)
        self.assertEqual(sum(seen.count.values()), 3, seen.count)      # the root, box and cookies

    def test_a_root_reached_through_a_link_lists_each_folder_once(self):
        root = self.many()
        base = mkdtemp("hf-fl-link-")
        self.addCleanup(shutil.rmtree, base, True)
        link = os.path.join(base, "linked-root")
        os.symlink(root, link)
        with _Listings() as seen:
            got = walk(link)
        self.assertEqual(got, ["box/note.md", "cookies/recipe.md"])
        self.assertEqual(sum(seen.count.values()), 3, seen.count)      # as the walk lists them, nothing again

    def links_ahead(self):
        """Links whose targets' names a rule looks up in a folder the walk reaches after them."""
        root = mkdtemp("hf-fl-ahead-")
        self.addCleanup(shutil.rmtree, root, True)
        write(root, "X/webkit/s.md")
        write(root, "X/Databases/t.md")
        os.makedirs(os.path.join(root, "A_links"))
        os.symlink("../X/webkit/s.md", os.path.join(root, "A_links", "to_s.md"))
        os.symlink("../X/Databases/t.md", os.path.join(root, "A_links", "to_t.md"))
        return root

    def test_a_folder_a_link_looks_into_ahead_of_the_walk_is_listed_once_more_at_most(self):
        # The guard lists X for the links' lookups before the walk reaches X, and the walk lists X itself: one more
        # listing for that spelling of X, once a walk, whether or not a kept listing could serve. No other folder
        # is listed twice.
        for name, mode in (("changed just now", mock.patch.object(G, "_SETTLED", 1e9)), ("settled", settled())):
            with self.subTest(mode=name):
                root = self.links_ahead()
                with mode, _Listings() as seen:
                    got = walk(root)
                self.assertEqual(got, ["A_links/to_s.md", "A_links/to_t.md", "X/Databases/t.md", "X/webkit/s.md"])
                x = os.path.join(root, "X")
                self.assertIn(seen.count[x], (1, 2), seen.count)
                self.assertEqual([p for p in seen.twice() if p != x], [], seen.count)
                self.assertLessEqual(sum(seen.count.values()), 6, seen.count)  # 5 folders, X once more at most

    def test_such_a_folder_is_listed_once_more_at_most_for_each_spelling_the_links_use(self):
        # Links that spell X as 'X' and as 'x', and a name in X as 'webkit' and 'WEBKIT': the guard lists X for the
        # lookups once per spelling of X before the walk reaches it, and the walk lists X itself, as the volume
        # spells it. Another spelling of a name in X lists nothing more, and no other folder is listed twice.
        probe = self.links_ahead()
        if not case_insensitive(probe):
            self.skipTest("the temp volume is case-sensitive")
        spellings = ("X", "x")
        for name, mode in (("changed just now", mock.patch.object(G, "_SETTLED", 1e9)), ("settled", settled())):
            with self.subTest(mode=name):
                root = self.links_ahead()
                os.symlink("../x/webkit/s.md", os.path.join(root, "A_links", "to_s_lower.md"))
                os.symlink("../X/WEBKIT/s.md", os.path.join(root, "A_links", "to_s_upper.md"))
                with mode, _Listings() as seen:
                    got = walk(root)
                self.assertEqual(got, ["A_links/to_s.md", "A_links/to_s_lower.md", "A_links/to_s_upper.md",
                                       "A_links/to_t.md", "X/Databases/t.md", "X/webkit/s.md"])
                x = {s: seen.count[os.path.join(root, s)] for s in spellings}
                self.assertLessEqual(x["X"], 2, seen.count)                # the walk's listing, and one for 'X'
                self.assertLessEqual(x["x"], 1, seen.count)                # one for 'x'
                self.assertLessEqual(sum(x.values()), 1 + len(spellings), seen.count)
                self.assertEqual([p for p in seen.twice() if p != os.path.join(root, "X")], [], seen.count)
                self.assertLessEqual(sum(seen.count.values()), 5 + len(spellings), seen.count)  # 5 folders

    def test_one_safe_open_lists_a_folder_once(self):
        root = mkdtemp("hf-fl-open-")
        self.addCleanup(shutil.rmtree, root, True)
        skip_unless_kept_on(self, root)
        write(root, "a/webkit/n.md")
        os.symlink("webkit", os.path.join(root, "a", "Databases"))   # two names in a/ a rule looks at
        with mock.patch.object(C, "ROOTS", {"file": [Path(root)]}), settled():
            with _Listings() as seen:
                self.assertEqual(G.safe_read_bytes(os.path.join(root, "a", "Databases", "n.md")), TEXT.encode())
            self.assertEqual(seen.twice(), [])
            self.assertEqual(seen.count[os.path.join(root, "a")], 1)
            with _Listings() as again:                                 # a second open, nothing in a/ changed
                self.assertEqual(G.safe_read_bytes(os.path.join(root, "a", "Databases", "n.md")), TEXT.encode())
            self.assertEqual(sum(again.count.values()), 0, again.count)

    def reads(self, n, m):
        """A root of m other files and a user's own 'cookies' folder of n documents: a rule looks up 'cookies' in
        the root for every document's path."""
        root = mkdtemp("hf-fl-reads-")
        self.addCleanup(shutil.rmtree, root, True)
        for i in range(m):
            write(root, "other-%05d.bin" % i, "x")
        return root, [write(root, "cookies/doc-%05d.md" % i) for i in range(n)]

    def test_reads_under_one_folder_list_its_parent_once(self):
        root, docs = self.reads(60, 60)
        skip_unless_kept_on(self, root)
        with mock.patch.object(C, "ROOTS", {"file": [Path(root)]}), settled():
            with _Listings() as seen:
                for p in docs:                                         # as collect reads what the walk yields
                    self.assertEqual(G.safe_read_bytes(p), TEXT.encode())
        self.assertEqual(seen.count[root], 1, seen.count)
        self.assertEqual(sum(seen.count.values()), 1, seen.count)

    def test_a_folder_that_changed_is_listed_again(self):
        root, docs = self.reads(2, 3)
        if not case_insensitive(root):
            self.skipTest("the temp volume is case-sensitive")
        with mock.patch.object(C, "ROOTS", {"file": [Path(root)]}), settled():
            self.assertEqual(G.safe_read_bytes(docs[0]), TEXT.encode())
            os.rename(os.path.join(root, "cookies"), os.path.join(root, "Cookies"))   # a store's name on disk now
            with _Listings() as seen:
                with self.assertRaises(G.Refused):
                    G.safe_read_bytes(docs[1])                         # the same spelling, as the volume holds it now
            self.assertEqual(seen.count[root], 1, seen.count)
            os.rename(os.path.join(root, "Cookies"), os.path.join(root, "cookies"))   # the user's own name again
            self.assertEqual(G.safe_read_bytes(docs[1]), TEXT.encode())

    def test_a_folder_changed_just_now_is_listed_every_time(self):
        root, docs = self.reads(3, 3)
        with mock.patch.object(C, "ROOTS", {"file": [Path(root)]}), \
                mock.patch.object(G, "_SETTLED", 1e9):                  # no folder has settled yet
            with _Listings() as seen:
                for p in docs:
                    self.assertEqual(G.safe_read_bytes(p), TEXT.encode())
        self.assertEqual(seen.count[root], 3, seen.count)

# ====================================================================== skipped folders in any letter case

class SkipCaseChecks(object):
    NFD = "Pla" + UMLAUT + "ne"                  # a folder name decomposed on disk
    SKIPPED = ["Node_Modules/pkg/readme.md", "Private/x.md", "docs/to_nm.md", "docs/to_private.md",
               NFD.upper() + "/y.md", "docs/to_plane.md"]

    def tree(self):
        root = mkdtemp("hf-fl-skip-")
        self.addCleanup(shutil.rmtree, root, True)
        write(root, "Private/x.md")
        write(root, "Node_Modules/pkg/readme.md")
        write(root, self.NFD.upper() + "/y.md")
        write(root, "docs/plain.md")
        for name, target in (("to_private.md", "../Private/x.md"), ("to_nm.md", "../Node_Modules/pkg/readme.md"),
                             ("to_plane.md", "../" + self.NFD.upper() + "/y.md")):
            os.symlink(target, os.path.join(root, "docs", name))
        return root

    def skip(self):
        return set(F.BUILTIN_SKIP_DIRS) | {"private", C.nfc(self.NFD)}

    def test_the_walk_skips_a_folder_in_another_letter_case(self):
        root = self.tree()
        self.assertEqual(walk(root, skip_dirs=self.skip()), ["docs/plain.md"])
        kept = [C.nfc(x) for x in walk(root, skip_dirs=set(F.BUILTIN_SKIP_DIRS))]
        self.assertEqual(sorted(kept), sorted(C.nfc(x) for x in (self.NFD.upper() + "/y.md", "Private/x.md",
                                                                  "docs/plain.md", "docs/to_plane.md",
                                                                  "docs/to_private.md")))

    def test_rederive_skips_it_too(self):
        root = self.tree()
        with _Rederive(self, root, skip=self.skip()) as rederive:
            for rel in self.SKIPPED:
                with self.subTest(rel=ascii(rel)):
                    self.assertIsNone(rederive(C.nfc(rel)))
            self.assertIsNotNone(rederive("docs/plain.md"))

# ====================================================================== an exclusion of such a folder

class ExclusionKindChecks(object):
    def test_an_entry_for_such_a_folder_matches_it_in_another_case(self):
        root = mkdtemp("hf-fl-excl-")
        self.addCleanup(shutil.rmtree, root, True)
        if not case_insensitive(root):
            self.skipTest("the temp volume is case-sensitive")
        write(root, "Secrets/x.md")
        write(root, "docs/plain.md")
        entry = os.path.join(root, "secrets")    # the folder 'Secrets', written in another letter case
        with mock.patch.dict(C.SETTINGS, {"exclude.paths": [entry], "exclude.marker_file": None}):
            self.assertEqual(walk(root), ["docs/plain.md"])
            self.assertTrue(G.excluded(os.path.join(root, "Secrets", "x.md")))
            self.assertFalse(G.excluded(os.path.join(root, "docs", "plain.md")))

    def links(self):
        root = mkdtemp("hf-fl-excl-")
        self.addCleanup(shutil.rmtree, root, True)
        other = mkdtemp("hf-fl-excl-links-")
        self.addCleanup(shutil.rmtree, other, True)
        write(root, "archive/x.md")
        write(root, "docs/plain.md")
        return root, other

    def test_an_entry_that_is_a_link_named_so_matches_its_folder(self):
        root, other = self.links()
        entry = os.path.join(other, "Secrets")   # a link named with a credential file's word, to a folder the root
        os.symlink(os.path.join(root, "archive"), entry)              # reaches by its own name
        with mock.patch.dict(C.SETTINGS, {"exclude.paths": [entry], "exclude.marker_file": None}):
            self.assertEqual(walk(root), ["docs/plain.md"])
            self.assertTrue(G.excluded(os.path.join(root, "archive", "x.md")))
            self.assertTrue(G.excluded(os.path.join(entry, "x.md")))
            self.assertFalse(G.excluded(os.path.join(root, "docs", "plain.md")))
        path = os.path.join(other, "Credentials")                      # a path in hand that is such a link
        os.symlink(os.path.join(root, "archive"), path)
        with mock.patch.dict(C.SETTINGS, {"exclude.paths": [os.path.join(root, "archive")],
                                          "exclude.marker_file": None}):
            self.assertTrue(G.excluded(path))

    def test_such_a_link_s_target_is_still_judged_as_it_is(self):
        root, other = self.links()
        write(root, "keys/id_rsa", "x")
        write(root, "App/WebKit/s.md")
        for target in ("keys/id_rsa", "App/WebKit"):
            with self.subTest(target=target):
                entry = os.path.join(other, "Secrets-" + target.split("/")[0])
                os.symlink(os.path.join(root, target), entry)
                with mock.patch.dict(C.SETTINGS, {"exclude.paths": [entry], "exclude.marker_file": None}):
                    paths, keys, marker = G.exclusions()
                self.assertEqual((paths, keys), ((entry,), frozenset()))   # kept as written, never resolved
