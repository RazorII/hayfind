"""test_s_guard_system_prefix.py: paths that begin with one of macOS's own prefixes, on the standard library alone.

    scripts/run-tests.sh test_s_guard_system_prefix

/.nofollow/Users/me and /.resolve/<number>/Users/me are /Users/me, and /.vol/<device>/<inode> is the folder with that
inode. os.path.realpath leaves such a path as it is, so the guard's path rules can't tell what it names. A root, a file
or a link's target in such a spelling is refused, and so is every root while a place the guard protects is spelled so
(HOME, the state folder, what a deny-list path leads to). A plug-in's deny-list entry is refused when it is read, and
the state folder at setup. An exclude.paths entry holds in these spellings too, by its device and inode.

Every folder is made for the test in a temp folder, every text is invented, and the account's home is never used.
Standard library only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import collections
import os
import unittest
from pathlib import Path
from unittest import mock

from _harness import require_temp_home   # noqa: E402

require_temp_home("test_s_guard_system_prefix")

import test_s_guard_marker_walk as M        # noqa: E402
from hayfind import common as C             # noqa: E402
from hayfind import denylist, guard         # noqa: E402
from hayfind import setup as S              # noqa: E402

SENTENCE = "a prefix of macOS's own; write the folder's usual path"
PLACE = "which the guard protects, begins with a prefix of macOS's own"


def spelled(p):
    """The existing path `p` (resolved) in every spelling of macOS's own that opens it here."""
    st = os.stat(p)
    vol = "/.vol/%d/%d" % (st.st_dev, st.st_ino)
    out = ["/.nofollow" + p, "/.resolve/0" + p, "/.resolve/1" + p, vol, "/.nofollow" + vol,
           "/.nofollow" + guard.DATA_VOLUME + p]
    return [x for x in out if os.path.exists(x) and os.path.samefile(x, p)]


@unittest.skipUnless(spelled("/private/tmp"), "this macOS knows none of the prefixes")
class Case(M.Case):
    pass


class TestThePrefix(unittest.TestCase):
    def test_only_at_the_very_start(self):
        for p, want in (("/.vol/1/2", "/.vol"), ("/.nofollow/Users/me", "/.nofollow"), ("//.resolve/0/x", "/.resolve"),
                        ("/.vol", None), ("/.volume/x", None), ("/Users/me/.vol/1/2", None), ("/", None), ("", None),
                        ("/.VOL/1/2", None), (guard.DATA_VOLUME + "/.vol/1/2", None), (".vol/1/2", None)):
            self.assertEqual(denylist.system_prefix(p), want, p)


class TestRootsAndFiles(Case):
    def test_a_root_is_refused_and_says_what_to_write(self):
        self.make("plain")
        for rel in ("", "docs", ".ssh", ".aws", "dotfiles/aws", "Library/Safari", "Profile", "state/stores"):
            for p in spelled(os.path.realpath(self.at("up/home/" + rel))):
                for root in (p, "/" + p):                # (the guard makes one slash of two on the way)
                    self.assertIn(SENTENCE, self.root(root) or "", root)
                    self.assertIsNone(self.walk(root), root)

    def test_a_root_that_is_a_link_to_one(self):
        self.make("plain")
        for i, p in enumerate(spelled(self.at("up/home/.ssh")) + spelled(self.at("up/home/docs"))):
            os.symlink(p, self.at("root%d" % i))
            self.assertIn("resolves to ", self.root(self.at("root%d" % i)) or "")
            self.assertIn(SENTENCE, self.root(self.at("root%d" % i)))
            self.assertIsNone(self.walk(self.at("root%d" % i)))

    def test_a_file_in_a_root_that_holds_it(self):
        """The root is "/", which holds these spellings: one file is asked for at a time, and nothing is walked."""
        self.make("plain")
        n = 0
        for rel in (".ssh/f.md", "Library/Safari/h.md", "docs/a.md"):
            for folder in spelled(self.at("up/home/" + os.path.dirname(rel))):
                p = os.path.join(folder, os.path.basename(rel))
                self.assertIn(SENTENCE, self.read(p, "/"))
                n += 1
                link = self.at("up/home/docs/link%d.md" % n)
                os.symlink(p, link)
                self.assertIn(SENTENCE, self.read(link, "/"))
        self.assertEqual(self.read(self.at("up/home/docs/a.md"), "/"), M.TEXT)      # a control

    def test_a_folder_with_such_a_name_elsewhere_is_read(self):
        self.make("plain")
        for name in (".vol", ".nofollow", ".resolve"):
            self.write("up/home/docs/%s/1/2.md" % name)
            root = self.at("up/home/docs/" + name)
            self.assertIsNone(self.root(root))
            self.assertEqual(self.walk(root), ["1/2.md"])


class TestAProtectedPlaceSpelledSo(Case):
    def refused(self, *roots):
        for root in roots or (self.at("up/home/docs"), self.at("up")):
            self.assertIn(PLACE, self.root(root) or "", root)
            self.assertIsNone(self.walk(root), root)

    def test_the_home(self):
        self.make("plain")
        self.assertIsNone(self.root(self.at("up/home/docs")))                       # a control
        for i, p in enumerate(spelled(self.real)):
            self.use_home(p)
            self.refused()
            os.symlink(p, self.at("home%d" % i))
            self.use_home(self.at("home%d" % i))
            self.refused()

    def test_the_home_with_no_link_in_it_and_the_state_folder_elsewhere(self):
        self.make("plain")
        os.unlink(self.at("up/home/.aws"))
        for p in spelled(self.real):
            self.use_home(p)
            self.patch(C.P, "stores", Path(self.at("elsewhere/stores")))
            self.refused()

    def test_what_a_deny_list_path_leads_to(self):
        self.make("plain")
        for p in spelled(self.at("up/home/dotfiles/aws")):
            os.unlink(self.at("up/home/.aws"))
            os.symlink(p, self.at("up/home/.aws"))
            self.refused(self.at("up/home/dotfiles"), self.at("up/home/docs"))

    def test_the_state_folder(self):
        self.make("plain")
        for p in spelled(self.at("up/home/state")):
            self.patch(C.P, "stores", Path(p) / "stores")
            self.refused(self.at("up/home/state"), self.at("up/home/docs"))

    def test_the_state_folder_at_setup(self):
        self.make("plain")
        env = {"HOME": self.real}
        self.assertIsNone(S.state_place_problem(self.at("up/home/state"), env))     # a control
        self.write("up/home/Documents/state/x.md")
        for rel in ("state", "Documents/state"):
            for i, p in enumerate(spelled(self.at("up/home/" + rel))):
                link = self.at("%s-%d" % (os.path.basename(rel) + rel[:1], i))
                os.symlink(p, link)
                for state in (p, p + "/new", link):
                    with self.assertRaises(S.SetupError) as cm:
                        S.check_state_place(state, env)
                    self.assertEqual(cm.exception.code, S.EXIT_REFUSED)
                    self.assertIn("a prefix of macOS's own", str(cm.exception))


class TestLists(Case):
    def test_a_plug_ins_entry(self):
        self.make("plain")
        plug = self.at("plug")
        os.makedirs(plug)
        for entry in spelled(self.at("up/home/docs")) + ["//.vol/1/2", "/x/../.nofollow/Users/me/vault"]:
            Path(plug, "x.py").write_text("DENYLIST_EXTRA = {'CREDENTIAL_PATHS': [%r]}\n" % entry)
            with self.assertRaises(denylist.DenyListError) as cm:
                denylist.load([plug])
            self.assertIn("write the place's usual path", str(cm.exception))
        Path(plug, "x.py").write_text("DENYLIST_EXTRA = {'CREDENTIAL_PATHS': ['~/.vol/1', '/x/.nofollow/y']}\n")
        self.assertEqual(denylist.load([plug]).CREDENTIAL_PATHS[-2:], ["/x/.nofollow/y", "~/.vol/1"])

    def test_an_exclusion_holds_by_device_and_inode(self):
        self.make("plain")
        for entry in spelled(self.at("up/home/docs")):
            with mock.patch.dict(C.SETTINGS, {"exclude.paths": [entry]}):
                self.assertTrue(guard.excluded(self.at("up/home/docs/a.md")), entry)
                self.assertFalse(guard.excluded(self.at("up/home/top.md")), entry)
                ctx = C.ScanCtx(full=True, known={}, stats=collections.Counter(), staging=None)
                got = [p for p, _st in guard.walk(self.real, ctx)]
                self.assertIn(self.at("up/home/top.md"), got)
                self.assertEqual([p for p in got if "/docs/" in p], [], entry)


if __name__ == "__main__":
    unittest.main()
