"""_guard_text_work_checks.py: the guard's short ways of comparing a path give the long ways' answers, which
test_s_guard_text_work (/usr/bin/python3) and test_v_guard_text_work (the venv) both run, each on its own interpreter.

The guard asks its rules about each file several times over, at different moments, and has to. What it may spare is
work on a path's text. What they hold the code to:
  * the real path of the home and of the stores (guard._realpath) is os.path.realpath's, whatever lies there: links to a
    folder, a file or nowhere, a loop, a folder that can't be looked at, a path in any form, a macOS without the
    "/.nofollow" it is asked under; and it is looked up at each call, so a link made since counts at once;
  * with no link on the way it is one look, however deep the home lies;
  * the deny-list compared in one step (guard._deny_keys) finds what a compare with one path after the other finds, an
    entry added to the list since included;
  * the answer a folder's names get (guard._clear) is the one its names give, whichever folder was asked about first,
    and a file's way down is asked about once, not once from every folder on it;
  * a path in its normal form (denylist.is_normal) is what os.path.normpath and os.path.abspath give for it.
Every file and folder here is invented.

stdlib only; runs on /usr/bin/python3 3.9 and the venv.
"""
from __future__ import annotations

import errno
import os
import random
import shutil
import stat
import tempfile
from pathlib import Path
from unittest import mock

from _harness import require_temp_home  # noqa: E402

require_temp_home("test_s_guard_text_work")

from hayfind import denylist                # noqa: E402
from hayfind import guard as G              # noqa: E402
from hayfind import locations as L          # noqa: E402

NAMES = ("a", "B", "caf\u00e9", "cafe\u0301", "x y", ".h", "stra\u00dfe")
REAL_LSTAT, REALPATH = os.lstat, os.path.realpath


def one_look_there():
    """Whether this macOS finds a path under "/.nofollow"."""
    try:
        return stat.S_ISDIR(os.lstat("/.nofollow/private/tmp").st_mode)
    except OSError:
        return False


class RealPathChecks(object):
    def setUp(self):
        self.base = REALPATH(tempfile.mkdtemp(prefix="hf-tw-", dir="/tmp"))
        self.addCleanup(shutil.rmtree, self.base, True)

    def tree(self, rnd, n):
        """Every path in a new random tree of folders, files and links."""
        top = os.path.join(self.base, "t%d" % n)
        os.mkdir(top)
        dirs, every = [top], [top]
        for _i in range(10):
            d = os.path.join(rnd.choice(dirs), rnd.choice(NAMES))
            if not os.path.lexists(d):
                os.mkdir(d)
                dirs.append(d)
                every.append(d)
        for i in range(4):
            f = os.path.join(rnd.choice(dirs), "f%d" % i)
            open(f, "w").close()
            every.append(f)
        for i in range(6):
            link = os.path.join(rnd.choice(dirs), "l%d" % i)
            to = rnd.choice(every + [link, top + "/gone"])
            os.symlink(to if rnd.random() < .5 else os.path.relpath(to, os.path.dirname(link)), link)
            every.append(link)
        return every

    def paths(self, rnd, every, n):
        for _i in range(n):
            p = rnd.choice(every)
            for _j in range(rnd.randrange(3)):
                p += "/" + rnd.choice(NAMES + ("l1", "l2", "f1", "gone", "..", ".", "", "n" * 300, "x\0"))
            yield rnd.choice(("", "", "", "", "/System/Volumes/Data", "/.nofollow", "/")) + p

    def same(self, p):
        def ask(f):
            try:
                return f(p)
            except ValueError as e:                      # a NUL in the name
                return type(e)
        self.assertEqual(ask(G._realpath), ask(REALPATH), p)

    def test_it_is_realpath(self):
        rnd = random.Random(17)
        own = 0
        for n in range(25):
            every = self.tree(rnd, n)
            for p in self.paths(rnd, every, 80):
                self.same(p)
                own += "\0" not in p and REALPATH(p) == p
        self.assertGreater(own, 300)                     # both kinds were asked about: with a link on the way, and not
        self.assertLess(own, 1700)
        for p in ("/", "//", "/tmp", "/tmp/x", "/etc/hosts", "/private/tmp", "/nowhere", "/nowhere/x", "", ".", "x"):
            self.same(p)

    def test_a_folder_that_cant_be_looked_at(self):
        d = os.path.join(self.base, "shut")
        os.makedirs(d + "/in")
        os.symlink(self.base, d + "/link")
        os.chmod(d, 0)
        self.addCleanup(os.chmod, d, 0o700)
        for p in (d, d + "/in", d + "/link", d + "/link/shut", d + "/gone"):
            self.same(p)

    def test_a_macos_without_the_one_look(self):
        def lstat(p, *a, **k):
            if isinstance(p, str) and p.startswith("/.nofollow"):
                raise FileNotFoundError(errno.ENOENT, "not here", p)
            return REAL_LSTAT(p, *a, **k)
        rnd = random.Random(3)
        every = self.tree(rnd, 0)
        with mock.patch("os.lstat", lstat):
            for p in self.paths(rnd, every, 200):
                self.same(p)

    def test_a_link_made_since_counts_at_once(self):
        home, other = os.path.join(self.base, "a/home"), os.path.join(self.base, "other")
        os.makedirs(home)
        os.makedirs(other + "/home")
        self.assertEqual(G._home_spellings(home), (home,))
        os.rename(self.base + "/a", self.base + "/was")
        self.assertEqual(G._home_spellings(home), (home,))               # nothing there now: as realpath says
        os.symlink(other, self.base + "/a")
        self.assertEqual(G._home_spellings(home), (home, other + "/home"))
        os.unlink(self.base + "/a")
        os.rename(self.base + "/was", self.base + "/a")
        self.assertEqual(G._home_spellings(home), (home,))
        os.rmdir(home)
        os.symlink(other, home)                                          # the last folder itself
        self.assertEqual(G._home_spellings(home), (home, other))

    def test_a_home_given_as_a_path_object(self):
        home, link = self.base + "/home", self.base + "/link"
        os.mkdir(home)
        os.symlink(home, link)
        for h in (home, link):
            self.assertEqual(G._home_spellings(Path(h)), G._home_spellings(h))
            self.assertEqual(G.deny_paths(Path(h)), G.deny_paths(h))
            with mock.patch.object(G, "HOME_DIR", Path(h)):
                self.assertEqual(G._home_spellings(), G._home_spellings(h))
                self.assertIsNone(G.refuse(h + "/notes/a.md", is_dir=False))
            with mock.patch.object(G, "CRED_PATHS", G.deny_paths(Path(h))):
                self.assertEqual(G.refuse(home + "/.ssh/x", is_dir=False), "credential store (deny-list)")

    def test_one_look_however_deep(self):
        if not one_look_there():
            self.skipTest('this macOS has no "/.nofollow"')
        home = os.path.join(self.base, *"abcdefghijkl")
        os.makedirs(home)
        for p, looks in ((home, 1), (home + "/stores", 2)):              # the second: nothing is there yet
            seen = []

            def lstat(q, *a, **k):
                seen.append(q)
                return REAL_LSTAT(q, *a, **k)
            with mock.patch("os.lstat", lstat):
                self.assertEqual(G._realpath(p), p)
            self.assertEqual(len(seen), looks, seen)


def by_each(q, p, paths):
    """guard._deny_listed() as one compare after the other, by the rule its text gives."""
    keys, before = [G.folded(q)], ([] if q.isascii() else [q.casefold()])
    if q != p:
        keys.append(G.folded(p))
        if not p.isascii():
            before.append(p.casefold())
    for c in paths:
        k, cf = G._deny_key(c)
        if any(G._under(x, k) for x in keys) or (cf is not None and any(G._under(x, cf) for x in before)):
            return True
    return False


class DenyListChecks(object):
    LISTS = (
        ("/Users/example/.ssh", "/Users/example/Library/Keychains"),
        ("/Users/example/caf\u00e9", "/Users/example/\u017fafe", "/Users/example/.aws", "/Volumes/\u0130"),
        ("/System/Volumes/Data", "/Users/example/.ssh/"),
        ("/",),
        (),
    )
    PATHS = ("/Users/example/.ssh", "/Users/example/.ssh/config", "/Users/example/.sshx", "/Users/example/.SSH/a",
             "/Users/example", "/Users/example/Library/Keychains/x/y", "/Users/example/library/keychain\u017f/x",
             "/Users/example/cafe\u0301/a.md", "/Users/example/CAF\u00c9", "/Users/example/safe/x", "/Users/example/.aw",
             "/Users/example/\u017fafe", "/System/Volumes/Data", "/System/Volumes/Data/Users/example/.ssh/x",
             "/system/volumes/data/Users/example/.aws", "/", "/x", "/Volumes/i\u0307/a", "/Volumes/\u0130/a")

    def test_one_step_is_each_in_turn(self):
        hits = 0
        for paths in self.LISTS:
            for p in self.PATHS:
                q = G._without_data_volume(p)
                want = by_each(q, p, paths)
                got = G._deny_listed(q, p, G.folded(q), None if q.isascii() else q.casefold(), paths)
                self.assertEqual(got, want, (p, paths))
                hits += want
        self.assertGreater(hits, 25)

    def test_the_casefolded_compare_stands_on_its_own(self):
        for entry, p, want in (("/Volumes/Stra\u00dfe", "/Volumes/STRASSE\u00e9/x", False),
                               ("/Volumes/Stra\u00dfe", "/Volumes/stra\u00dfe", True),
                               ("/Volumes/Stra\u00dfe/", "/Volumes/Stra\u00dfe/caf\u00e9", True),
                               ("/Volumes/plain", "/Volumes/PLAIN/caf\u00e9", True)):
            got = G._deny_listed(p, p, "/another/key", p.casefold(), (entry,))         # so the folded one finds nothing
            cf = G._deny_key(entry)[1]
            self.assertEqual(got, cf is not None and G._under(p.casefold(), cf), (entry, p))
            self.assertEqual(got, want and cf is not None, (entry, p))

    def test_an_entry_added_since_counts(self):
        p = "/Users/example/plain/notes.md"
        self.assertIsNone(G.refuse(p, is_dir=False))
        with mock.patch.object(G, "CRED_PATHS", list(G.CRED_PATHS)):
            G.CRED_PATHS.append("/Users/example/plain")
            self.assertEqual(G.refuse(p, is_dir=False), "credential store (deny-list)")
        self.assertIsNone(G.refuse(p, is_dir=False))


class ClearChecks(object):
    WAYS = ("/Users/example/a/b/c/d/x.md", "/Users/example/a/1Password/c/d/x.md", "/Users/example/WebKit/b/c/x.md",
            "/Users/example/a/b/\u017fkeychain/x.md", "/Users/example/a/IndexedDB/x.md", "/x.md", "/Keychains/x.md")

    def test_each_folders_answer_is_its_names(self):
        for order in (1, -1):                            # from the top down, and the file first
            seen = {}
            for way in self.WAYS:
                parts = way.split("/")
                for i in list(range(2, len(parts) + 1))[::order]:
                    p = "/".join(parts[:i])
                    want = not any(G._meets(G._Spelled(x), True) or G._meets(x, True) for x in parts[:i - 1])
                    self.assertEqual(bool(G._clear(p, p.split("/"), seen)), want, p)

    def test_a_way_down_is_asked_about_once(self):
        d, asked = "/Users/example/" + "/".join("f%d" % i for i in range(30)), []

        def meets(name, is_dir, _real=G._meets):
            asked.append(name)
            return _real(name, is_dir)
        with mock.patch.object(G, "_meets", meets):
            seen, parts = {}, d.split("/")
            for i in range(2, len(parts) + 1):           # as guard._resolve() goes down
                p = "/".join(parts[:i])
                G._clear(p, p.split("/"), seen)
        self.assertLessEqual(len(asked), 2 * len(parts))

    def test_a_folder_refused_is_refused_below_it(self):
        with mock.patch.object(G, "_linked_paths", lambda **k: ()):
            for way in self.WAYS[1:5]:
                seen = {}
                self.assertIsNone(G.refuse("/Users/example", is_dir=True, on_disk=True, _seen=seen))
                self.assertIsNotNone(G.refuse(way, is_dir=False, on_disk=True, _seen=seen), way)


class NormalFormChecks(object):
    def test_a_normal_path_is_what_normpath_gives(self):
        rnd = random.Random(29)
        yes = 0
        for _i in range(20000):
            p = "".join(rnd.choice(("/", "/", "a", "b.md", ".", "..", ".h", "...", "\u00e9", "e\u0301", " ")) for _ in
                        range(rnd.randrange(9)))
            normal = denylist.is_normal(p)
            yes += normal
            if normal:
                self.assertEqual((os.path.normpath(p), os.path.abspath(p)), (p, p))
            want = os.path.normpath(p)                   # and one leading slash, where normpath keeps two
            self.assertEqual(G._normpath(p), want[1:] if want.startswith("//") else want, p)
            full = os.path.normpath(os.path.abspath(G.C.nfc(p)))
            self.assertEqual(G._abspath(p), full, p)
            self.assertEqual(L._norm(p), "/" + full.lstrip("/"), p)
            up, ups = p, [p]
            while os.path.dirname(up) != up:
                up = os.path.dirname(up)
                ups.append(up)
            self.assertEqual(list(L._ups(p)), ups, p)
        self.assertGreater(yes, 1000)
        self.assertLess(yes, 18000)

    def test_a_path_in_any_form_is_resolved_as_abspath_has_it(self):
        for p in ("/private/tmp//hf-tw-gone/x.md", "/private/./tmp/hf-tw-gone", "/private/tmp/hf-tw-gone/../x.md",
                  "/private/tmp/hf-tw-gone/", "hf-tw-gone/x.md", "../hf-tw-gone"):
            self.assertEqual(G._resolve(p), G._resolve(os.path.abspath(p)), p)
            self.assertEqual(G._resolve(p), os.path.realpath(p), p)

    def test_a_safe_extension_is_splitexts(self):
        for name in ("a.md", "md", ".md", "..md", "a.b.MD", "a.", "a..md", "...", "", "x.key", "id_rsa.pub", "a.jpg ",
                     "caf\u00e9.Jpg", "\u00e9.pem", ".a.md", "\u017f.md", "x.\u017fh", "a.py"):
            for spelled in (name, G._Spelled(name)):
                forms = {G._name_key(spelled), G._name_key(spelled) if name.isascii() else G._low(spelled)}
                want = all(os.path.splitext(k)[1][1:] in G._SAFE_EXT for k in forms)
                self.assertEqual(G._safe_ext(spelled), want, name)
