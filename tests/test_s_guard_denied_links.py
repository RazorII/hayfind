"""test_s_guard_denied_links.py: a deny-list path that is a link, or is reached through one, is refused under its real
path too, on the standard library alone.

    scripts/run-tests.sh test_s_guard_denied_links

People keep the settings of their tools in one folder and link to it from the home: ~/.ssh to ~/dotfiles/ssh, ~/.netrc
to ~/dotfiles/netrc, ~/.claude to ~/dotfiles/claude. A folder to index that holds dotfiles/ then reaches the same files
without the link. Each test makes such a home in a temp folder and asks every caller that judges a path: refuse,
refuse_deep, safe_open, the walk, check_root, the exclusions and --in. The rest settles what must not change: a real
path that is the home or holds it, links that lead nowhere or in a loop, places that are never looked up, and an
ordinary home.

Every folder is made for the test, every text is invented, and the account's home is never used. Standard library
only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import builtins
import collections
import errno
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

require_temp_home("test_s_guard_denied_links")

from hayfind import common as C             # noqa: E402
from hayfind import guard, infolder         # noqa: E402

STORE = "credential store (deny-list)"
LINKED = "credential store (a deny-list path is a link to it)"
TEXT = "quokka\n"
# In dotfiles/, below the home: names no other rule refuses, so only the deny-list's links can.
FILES = ("dotfiles/ssh/notes.txt", "dotfiles/ssh/sub/more.md", "dotfiles/netrc", "dotfiles/claude/sessions/a.md",
         "dotfiles/claude/projects/b.md", "dotfiles/vault/c.md", "store/aws/d.md", "dotfiles/readme.md",
         "dotfiles/ssh-notes/e.md", "docs/a.md")
LINKS = {".ssh": "dotfiles/ssh",                         # a folder
         ".netrc": "dotfiles/netrc",                     # a file
         ".claude": "dotfiles/claude",                   # a folder on the way to ~/.claude/sessions
         ".aws": "dotfiles/aws",                         # a chain: -> dotfiles/aws -> store/aws
         "dotfiles/aws": "../store/aws",
         ".vault-of-mine": "dotfiles/vault",             # a plug-in's entry (EXTRA)
         "docs/key.md": "../dotfiles/ssh/notes.txt",     # a file link and a folder link into one
         "docs/folder": "../dotfiles/ssh"}
EXTRA = "~/.vault-of-mine"
DENIED = ("dotfiles/ssh", "dotfiles/ssh/notes.txt", "dotfiles/ssh/sub", "dotfiles/ssh/sub/more.md", "dotfiles/netrc",
          "dotfiles/claude/sessions", "dotfiles/claude/sessions/a.md", "dotfiles/aws", "store/aws", "store/aws/d.md",
          "dotfiles/vault", "dotfiles/vault/c.md")
READ = ("docs/a.md", "dotfiles/claude/projects/b.md", "dotfiles/readme.md", "dotfiles/ssh-notes/e.md")
STORES = ("dotfiles/ssh", "dotfiles/netrc", "dotfiles/claude/sessions", "store/aws", "dotfiles/vault")


def spied(touched):
    """Patches that record in `touched` each path opened, listed or stat'ed."""
    def spy(real):
        def f(p=".", *a, **k):
            if isinstance(p, (str, bytes, os.PathLike)):
                touched.append(os.path.normpath(os.fsdecode(p)))
            return real(p, *a, **k)
        return f
    return [mock.patch.object(builtins, "open", spy(builtins.open))] + [
        mock.patch.object(os, n, spy(getattr(os, n))) for n in ("open", "scandir", "listdir", "lstat", "stat")]


class Home(unittest.TestCase):
    """A fresh home (`home`, its real path `real`) with FILES and LINKS, which the guard takes for the account's."""
    linked_home = False
    links = LINKS

    def setUp(self):
        self.base = os.path.realpath(tempfile.mkdtemp(prefix="hf-dl-", dir="/tmp"))
        self.addCleanup(shutil.rmtree, self.base, True)
        self.real = self.home = os.path.join(self.base, "home")
        for rel in FILES:
            self.write(rel)
        for rel, target in self.links.items():
            os.symlink(target, os.path.join(self.real, rel))
        if self.linked_home:
            self.home = os.path.join(self.base, "link-home")
            os.symlink("home", self.home)
        self.patch(guard, "HOME_DIR", self.home)
        self.patch(guard, "SAFARI", os.path.join(self.home, "Library", "Safari"))
        self.deny(EXTRA)
        self.patch(guard, "_LINKED", None, create=True)

    def patch(self, obj, name, value, **kw):
        p = mock.patch.object(obj, name, value, **kw)
        p.start()
        self.addCleanup(p.stop)

    def deny(self, *extra):
        """The guard's list for this home, with `extra` as a plug-in's DENYLIST_EXTRA adds its paths."""
        with mock.patch.object(guard.S, "CREDENTIAL_PATHS", list(guard.S.CREDENTIAL_PATHS) + list(extra)):
            self.patch(guard, "CRED_PATHS", guard.deny_paths(self.home))

    def write(self, rel):
        p = os.path.join(self.real, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8") as f:
            f.write(TEXT)
        return p

    def relink(self, rel, target):
        p = os.path.join(self.real, rel)
        if os.path.islink(p):
            os.unlink(p)
        os.symlink(target, p)

    def roots(self, *roots):
        self.patch(C, "ROOTS", {"file": [Path(r) for r in roots]})

    def ways(self, rel):
        return [os.path.join(h, rel) for h in dict.fromkeys((self.home, self.real))]

    def fresh(self):
        """What the links lead to is looked up at the next question, as after _LINKS_KEPT seconds."""
        guard._LINKED = None

    def walk(self, root):
        """(yielded, refused): what a walk of `root` gives, below it, hidden folders entered, each file read."""
        ctx = C.ScanCtx(full=True, known={}, stats=collections.Counter(), staging=Path(self.base) / "staging")
        yielded, refused = [], {}
        for p, _st in guard.walk(root, ctx, hidden=True, on_refuse=lambda r, why: refused.setdefault(r, why)):
            yielded.append(os.path.relpath(p, root))
            guard.safe_read_bytes(p, 16)
        self.assertEqual(ctx.stats["refused"], len(refused))
        return yielded, refused


class TestEveryCaller(Home):
    def test_refuse_and_refuse_deep(self):
        for rel in DENIED:
            for p in self.ways(rel):
                with self.subTest(p=p):
                    for is_dir in (False, True):
                        for on_disk in (False, True):
                            self.assertEqual(guard.refuse(p, is_dir=is_dir, on_disk=on_disk), LINKED)
                    self.assertEqual(guard.refuse_deep(p), LINKED)
        for rel in READ + ("dotfiles", "store", "dotfiles/claude", "dotfiles/claude/projects", "dotfiles/ssh-notes"):
            for p in self.ways(rel):
                with self.subTest(p=p):                                              # controls
                    self.assertIsNone(guard.refuse(p, is_dir=False))
                    self.assertIsNone(guard.refuse(p, is_dir=True))

    def test_any_spelling_of_the_real_path(self):
        for p in (os.path.join(self.real, "Dotfiles/SSH/notes.txt"),
                  "/System/Volumes/Data" + os.path.join(self.real, "dotfiles/ssh/notes.txt")):
            with self.subTest(p=p):
                self.assertEqual(guard.refuse(p, is_dir=False), LINKED)

    def test_the_entries_as_spelled_all_stay(self):
        for rel in (".ssh", ".ssh/notes.txt", ".netrc", ".claude/sessions/a.md", ".aws/d.md", ".vault-of-mine/c.md",
                    ".gnupg/x.md"):
            for p in self.ways(rel):
                with self.subTest(p=p):
                    self.assertEqual(guard.refuse(p, is_dir=False), STORE)

    def test_safe_open(self):
        self.roots(self.home)
        for rel in DENIED + ("docs/key.md",):
            for p in self.ways(rel)[:1]:
                with self.subTest(p=p), self.assertRaises(guard.Refused):
                    guard.safe_open(p)
        for rel in READ:                                                             # controls
            self.assertEqual(guard.safe_read_bytes(os.path.join(self.home, rel)), TEXT.encode())

    def test_the_walk(self):
        for root in dict.fromkeys((self.home, self.real)):
            with self.subTest(root=root):
                self.roots(root)
                touched = []
                patches = spied(touched)
                for p in patches:
                    p.start()
                try:
                    yielded, refused = self.walk(root)
                finally:
                    for p in patches:
                        p.stop()
                self.assertEqual(sorted(yielded), sorted(READ))
                for rel in STORES:
                    self.assertEqual(refused.get(rel), LINKED, rel)
                self.assertEqual(refused.get("docs/key.md"), LINKED)
                self.assertIn("docs/folder", refused)
                places = [w for rel in STORES for w in self.ways(rel)]
                self.assertEqual([p for p in touched if any(p == s or p.startswith(s + "/") for s in places)], [])

    def test_the_walk_of_the_folder_the_links_lead_to(self):
        root = os.path.join(self.home, "dotfiles")
        self.roots(root)
        yielded, refused = self.walk(root)
        self.assertEqual(sorted(yielded), ["claude/projects/b.md", "readme.md", "ssh-notes/e.md"])
        self.assertEqual(refused, dict.fromkeys(("ssh", "netrc", "claude/sessions", "aws", "vault"), LINKED))

    def test_a_root_at_or_inside_a_real_path(self):
        os.symlink(os.path.join(self.real, "dotfiles", "ssh"), os.path.join(self.base, "root-link"))
        for p in self.ways("dotfiles/ssh") + self.ways("dotfiles/ssh/sub") + self.ways("store/aws") + [
                os.path.join(self.base, "root-link"), os.path.join(self.base, "root-link", "sub")]:
            with self.subTest(p=p):
                with self.assertRaises(guard.Refused):
                    guard.check_root(p)
                self.roots(p)
                with self.assertRaises(guard.Refused):
                    self.walk(p)
        for rel in ("", "dotfiles", "dotfiles/claude", "docs"):                      # controls
            guard.check_root(os.path.join(self.home, rel))

    def test_the_exclusions(self):
        entry = os.path.join(self.base, "entry")
        os.symlink(os.path.join(self.real, "dotfiles", "ssh"), entry)
        with mock.patch.object(C, "SETTINGS", dict(C.SETTINGS, **{"exclude.paths": [entry]})):
            touched = []
            patches = spied(touched)
            for p in patches:
                p.start()
            try:
                self.assertTrue(guard.excluded(entry))
            finally:
                for p in patches:
                    p.stop()
        self.assertNotIn(os.path.join(self.real, "dotfiles", "ssh"), touched)

    def test_in_folder(self):
        root = Path(self.home)
        self.patch(C, "ROOT_PATHS", (root,))
        self.patch(C, "FIRST_ROOT", root)
        p = mock.patch.dict(infolder._REAL_ROOTS, clear=True)
        p.start()
        self.addCleanup(p.stop)

        def resolve(rel):
            return infolder.resolve([infolder.normalise(os.path.join(self.home, rel))], [])
        for rel in ("dotfiles/ssh", "dotfiles/ssh/sub", "dotfiles/claude/sessions", "store/aws", "docs/folder"):
            with self.subTest(rel=rel), self.assertRaises(infolder.Refused) as cm:
                resolve(rel)
            # the fixed sentence: that a link of the owner's leads there is what the disk said
            self.assertEqual(str(cm.exception), "--in %s is refused: it leads into a place the guard refuses"
                             % os.path.join(self.home, rel))
        self.assertEqual(resolve("dotfiles/ssh-notes"), ["dotfiles/ssh-notes"])      # a control


class TestEveryCallerInALinkedHome(TestEveryCaller):
    """The same, in a home that is itself reached through a link."""
    linked_home = True


class TestWhenItIsLookedUp(Home):
    def test_a_root_or_a_folder_in_hand_follows_a_moved_link_at_once(self):
        self.roots(self.home)
        for ask in (lambda p: guard.check_root(p), lambda p: guard._resolve(p, is_dir=True)):
            guard._linked_paths(fresh=True)
            self.relink(".ssh", "docs")
            with self.assertRaises(guard.Refused):
                ask(os.path.join(self.home, "docs"))
            self.relink(".ssh", "dotfiles/ssh")

    def test_a_file_follows_a_moved_link_once_the_kept_answer_is_old(self):
        self.roots(self.home)
        now = [1000.0]
        with mock.patch.object(guard.time, "monotonic", lambda: now[0]):
            old, new = (os.path.join(self.home, r) for r in ("dotfiles/ssh/notes.txt", "docs/a.md"))
            self.assertEqual((guard.refuse(old, is_dir=False), guard.refuse(new, is_dir=False)), (LINKED, None))
            self.relink(".ssh", "docs")
            now[0] += guard._LINKS_KEPT + 0.01
            self.assertEqual((guard.refuse(old, is_dir=False), guard.refuse(new, is_dir=False)), (None, LINKED))
            with self.assertRaises(guard.Refused):
                guard.safe_open(new)
            self.assertEqual(guard.safe_read_bytes(old), TEXT.encode())

    def test_a_large_walk_looks_the_links_up_once_in_each_interval(self):
        for i in range(300):
            self.write("many/f%03d.md" % i)
        reads = []
        real = os.readlink
        self.roots(self.home)
        ctx = C.ScanCtx(full=True, known={}, stats=collections.Counter(), staging=Path(self.base) / "staging")
        with mock.patch.object(guard.time, "monotonic", lambda: 1000.0), \
                mock.patch.object(os, "readlink", lambda p, *a, **k: reads.append(p) or real(p, *a, **k)):
            self.assertGreaterEqual(sum(1 for _ in guard.walk(self.home, ctx)), 300)
        self.assertLess(reads.count(os.path.join(self.home, ".ssh")), 6)

    def test_a_changed_list_is_looked_up_at_once(self):
        p = os.path.join(self.home, "docs", "a.md")
        os.symlink("docs", os.path.join(self.home, ".later"))
        self.assertIsNone(guard.refuse(p, is_dir=False))
        guard.CRED_PATHS.append(os.path.join(self.home, ".later"))
        self.assertEqual(guard.refuse(p, is_dir=False), LINKED)


class TestWhatIsLeftOut(Home):
    links = {}

    def test_a_real_path_that_is_the_home_or_holds_it(self):
        self.roots(self.home)
        for target in ("/", ".", self.home, self.base, os.path.dirname(self.base), "/System/Volumes/Data",
                       "/System/Volumes/Data" + self.home, os.path.join(self.base, "HOME")):
            with self.subTest(target=target):
                self.relink(".ssh", target)
                self.fresh()
                self.assertEqual(guard._linked_paths(), ())
                self.assertIsNone(guard.refuse(os.path.join(self.home, "docs/a.md"), is_dir=False))
                guard.check_root(self.home)
                self.assertIn("docs/a.md", self.walk(self.home)[0])
                self.assertEqual(guard.refuse(os.path.join(self.home, ".ssh/x.md"), is_dir=False), STORE)

    def test_the_home_through_its_other_spelling(self):
        link = os.path.join(self.base, "link-home")
        os.symlink("home", link)
        self.patch(guard, "HOME_DIR", link)
        self.patch(guard, "CRED_PATHS", guard.deny_paths(link))
        for target in (self.real, link):
            with self.subTest(target=target):
                self.relink(".ssh", target)
                self.fresh()
                self.assertEqual(guard._linked_paths(), ())

    def test_a_link_that_leads_nowhere_or_in_a_loop(self):
        self.relink(".ssh", "dotfiles/not-there")
        self.relink(".aws", ".aws")
        self.relink(".kube", ".docker")
        self.relink(".docker", ".kube")
        self.fresh()
        for rel in (".ssh", ".aws", ".kube", ".docker"):
            self.assertEqual(guard.refuse(os.path.join(self.home, rel, "x.md"), is_dir=False), STORE)
        self.assertIsNone(guard.refuse(os.path.join(self.home, "docs/a.md"), is_dir=False))
        # the place a link names is refused before anything is there
        self.assertEqual(guard.refuse(os.path.join(self.home, "dotfiles/not-there/x.md"), is_dir=False), LINKED)

    def test_a_lookup_that_fails(self):
        self.relink(".ssh", "dotfiles/ssh")
        for exc in (OSError(errno.EPERM, "no"), OSError(errno.EIO, "no"), OSError(errno.EDEADLK, "no"),
                    ValueError("embedded null byte")):
            with self.subTest(exc=exc), mock.patch.object(os, "readlink", mock.Mock(side_effect=exc)):
                self.fresh()
                self.assertEqual(guard.refuse(os.path.join(self.home, ".ssh/x.md"), is_dir=False), STORE)
                self.assertIsNone(guard.refuse(os.path.join(self.home, "docs/a.md"), is_dir=False))

    def test_places_macos_may_guard_are_never_looked_up(self):
        for rel in ("Library/Real/Keychains", "Documents/keys", "Documents/deep"):
            os.makedirs(os.path.join(self.home, rel))
        os.symlink("Real/Keychains", os.path.join(self.home, "Library", "Keychains"))
        os.symlink("deep", os.path.join(self.home, "Documents", "way"))
        self.relink(".ssh", "Documents/keys")
        self.relink(".aws", "Documents/way/aws")
        self.deny("~/Documents/way/more", "~/Desktop/x", "~/Downloads/x", "/Volumes/hf-none/x", "/Network/x",
                  "/Library/x", "/Users/me/Library/x")
        self.fresh()
        asked = []
        real = os.readlink
        with mock.patch.object(os, "readlink", lambda p, *a, **k: asked.append(p) or real(p, *a, **k)):
            got = guard._linked_paths()
        # a link into such a place counts as it is spelled; a link in one isn't followed
        self.assertEqual(set(got), {os.path.join(self.home, "Documents/keys"),
                                    os.path.join(self.home, "Documents/way/aws")})
        self.assertIn(os.path.join(self.home, ".ssh"), asked)                        # a control
        for p in asked:
            for place in [os.path.join(self.home, d) for d in ("Library", "Documents", "Desktop", "Downloads")] + [
                    "/Volumes", "/Network", "/Library", "/Users/me/Library"]:
                self.assertFalse(p == place or p.startswith(place + "/"), p)

    def test_a_home_on_another_volume_is_looked_up(self):
        h = ("/volumes/disk/home",)
        for p, untouched in (("/Volumes/Disk/home/.ssh", False), ("/Volumes/Disk", False), ("/Volumes/Other", True),
                             ("/Volumes/Disk/home/Library", True), ("/Users", False), ("/Users/me/.ssh", False),
                             ("/Users/me/Documents/x", True), ("/opt/x", False), ("/", False)):
            with self.subTest(p=p):
                self.assertEqual(bool(guard._untouched(p, h)), untouched)

    def test_an_ordinary_home_is_as_before(self):
        self.fresh()
        self.assertEqual(guard._linked_paths(), ())
        for rel in ("dotfiles/ssh/notes.txt", "store/aws/d.md", "docs/a.md"):
            self.assertIsNone(guard.refuse(os.path.join(self.home, rel), is_dir=False))


class TestAPluginsEntry(unittest.TestCase):
    """A DENYLIST_EXTRA path of a plug-in the profile names, in a process of its own whose home is made for it."""

    def test_its_real_path_is_refused(self):
        base = os.path.realpath(tempfile.mkdtemp(prefix="hf-dl-", dir="/tmp"))
        self.addCleanup(shutil.rmtree, base, True)
        home, plug, out = (os.path.join(base, d) for d in ("home", "plug", "elsewhere"))
        for d in (home, plug, out, os.path.join(home, "dot", "vault")):
            os.makedirs(d)
        os.symlink("dot/vault", os.path.join(home, ".vault-of-mine"))
        os.symlink(out, os.path.join(base, "abs"))
        with open(os.path.join(plug, "extra.py"), "w") as f:
            f.write("DENYLIST_EXTRA = {'CREDENTIAL_PATHS': ['~/.vault-of-mine', %r]}\n" % os.path.join(base, "abs"))
        prof = os.path.join(base, "profile.json")
        with open(prof, "w") as f:
            json.dump({"contract": "profile", "plugin_paths": [plug]}, f)
        env = {"HOME": home, "HAYFIND_HOME": os.path.join(base, "state"), "HAYFIND_PROFILE": prof,
               "HAYFIND_NO_AUTODEPLOY": "1", "HAYFIND_FAKE_MODELS": "1", "PATH": "/usr/bin:/bin"}
        code = ("import json, sys\nsys.path.insert(0, sys.argv[1])\nfrom hayfind import guard as G\n"
                "print(json.dumps([G.refuse(p, is_dir=False) for p in sys.argv[2:]]))\n")
        r = subprocess.run([sys.executable, "-I", "-B", "-c", code, str(SRC), os.path.join(home, "dot/vault/a.md"),
                            os.path.join(out, "a.md"), os.path.join(home, "dot/a.md")],
                           env=env, capture_output=True, text=True, timeout=120)
        self.assertEqual(r.returncode, 0, r.stderr[-2000:])
        self.assertEqual(json.loads(r.stdout.strip().splitlines()[-1]), [LINKED, LINKED, None])


if __name__ == "__main__":
    unittest.main()
