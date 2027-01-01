"""test_s_guard_data_volume.py: the guard's path rules in a home that is spelled through the data volume, and in one
whose link is moved while a process runs, on the standard library alone.

    scripts/run-tests.sh test_s_guard_data_volume

Every path on the Mac's data volume has a second spelling, under /System/Volumes/Data. HOME can be spelled that way, or
be a link to such a path, and so can a plug-in's deny-list entry. Every place a path rule protects (the deny list with
a plug-in's entries, what an entry leads to through a link, Safari's folder and the store copies) is then found under
each spelling alike, and what isn't protected is read as in a plain home.

Every folder is made for the test in a temp folder, every text is invented, and the account's home is never used.
Standard library only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import collections
import os
import unittest
from unittest import mock

from _harness import require_temp_home   # noqa: E402

require_temp_home("test_s_guard_data_volume")

import test_s_guard_marker_walk as M        # noqa: E402
from hayfind import guard                   # noqa: E402

DATA = guard.DATA_VOLUME
STORE, LINKED, SAFARI_ITEM, STORE_COPY = M.STORE, M.LINKED, M.SAFARI_ITEM, M.STORE_COPY
PROTECTED = {                                            # below the home -> why it is refused
    ".ssh/f.md": STORE, ".aws/g.md": STORE, "dotfiles/aws/g.md": LINKED, "Library/Safari/h.md": SAFARI_ITEM,
    "Library/Keychains/m.md": STORE, "state/stores/raw/i.md": STORE_COPY, "vault/n.md": STORE, "shelf/o.md": STORE,
    "box/p.md": STORE, "notes/drawer/q.md": LINKED}
READABLE = ("docs/a.md", "docs/cookies/b.md", "docs/deep/er/c.md", "top.md", "notes/r.md")
HOMES = {                                                # HOME, and the links it runs through (@: the real home)
    "plain": ("@", {}),
    "a link": ("link", {"link": "up/home"}),
    "through the data volume": (DATA + "@", {}),
    "in another letter case": (DATA.lower() + "@", {}),
    "a link through the data volume": ("link", {"link": DATA + "@"}),
    "two links": ("first", {"first": "second", "second": DATA + "@"}),
    "a folder on the way is such a link": ("way/home", {"way": DATA + "@/.."}),
    "a link named through the data volume": (DATA + "^/link", {"link": "up/home"}),
}


@unittest.skipUnless(os.path.isdir(DATA + "/private/tmp"), "no data volume with the temp folder on it")
class Case(M.Case):
    def make(self, kind, marker=None):
        super().make("plain", marker)
        for rel in tuple(PROTECTED) + READABLE:
            if not os.path.exists(self.at("up/home/" + rel)):
                self.write("up/home/" + rel)
        os.symlink("notes/drawer", self.at("up/home/drawer"))
        home, links = HOMES[kind]
        for rel, target in links.items():
            os.symlink(target.replace("@", self.real), self.at(rel))
        home = home.replace("@", self.real).replace("^", self.base)
        self.use_home(home if home.startswith("/") else self.at(home))

    def use_home(self, home):
        """The guard's own places for `home`, with a plug-in's entries: in the home, through a link, and spelled whole
        with and without the data volume."""
        super().use_home(home)
        real = self.at("up/home")
        more = ["~/vault", "~/drawer", DATA + real + "/shelf", real + "/box"]
        with mock.patch.object(guard.S, "CREDENTIAL_PATHS", list(guard.S.CREDENTIAL_PATHS) + more):
            self.patch(guard, "CRED_PATHS", guard.deny_paths(home))

    def whys(self, why, marker):
        """The reasons a place may be refused for: `why`, and, for a store copy in a home that holds a marker and is
        spelled another way than HOME, the marker, which is asked about first."""
        inside = "inside a browser profile (%s has %s)"
        return (why,) + (tuple(inside % (os.path.normpath(h), M.MARKERS[0]) for h in self.spellings(""))
                         if marker and why == STORE_COPY else ())

    def by_name(self, rel, p):
        """Whether refuse() alone knows `p`: an entry spelled whole by the home's real path is found through the home's
        link once the link is followed, as every read does."""
        return rel.lower().split("/")[0] not in ("shelf", "box") or self.real.lower() in p.lower()

    def spellings(self, rel):
        out = []
        for h in (self.home, self.real, DATA + self.real, DATA.upper() + self.real, DATA + self.at("up/../up/home")):
            out.append(os.path.join(h, rel))
        return list(dict.fromkeys(out))


class TestEverySpellingIsOnePlace(Case):
    def test_what_a_path_rule_protects_is_refused(self):
        for kind in HOMES:
            for marker in (None, "in the home"):
                with self.subTest(home=kind, marker=marker):
                    self.make(kind, marker)
                    for rel, why in PROTECTED.items():
                        for p in self.spellings(rel):
                            for on_disk in (False, True) if self.by_name(rel, p) else ():
                                self.assertIn(guard.refuse_deep(p, on_disk=on_disk), self.whys(why, marker), p)
                            for root in (os.path.dirname(p), self.base, DATA + self.base):
                                self.assertNotEqual(self.read(p, root), M.TEXT, (p, root))

    def test_in_another_letter_case(self):
        for kind in HOMES:
            with self.subTest(home=kind):
                self.make(kind)
                for rel in (".SSH/f.md", "DotFiles/AWS/g.md", "library/SAFARI/h.md", "Vault/n.md", "SHELF/o.md"):
                    for p in self.spellings(rel):
                        if self.by_name(rel, p):
                            self.assertIn(guard.refuse(p, is_dir=False), (STORE, LINKED, SAFARI_ITEM), p)
                        self.assertNotEqual(self.read(p, os.path.dirname(p)), M.TEXT, p)

    def test_a_walk_leaves_it_out(self):
        for kind in HOMES:
            with self.subTest(home=kind):
                self.make(kind)
                os.symlink("../Library/Safari/h.md", self.at("up/home/docs/s.md"))
                os.symlink("../.ssh/f.md", self.at("up/home/docs/t.md"))
                for h in self.spellings(""):
                    got = self.walk(h.rstrip("/"))
                    self.assertEqual([r for r in got if not r.startswith("Profile")],
                                     sorted(READABLE), h)
                    for sub in ("Library", "notes", "dotfiles", "state"):
                        self.assertEqual(self.walk(os.path.join(h, sub)), ["r.md"] if sub == "notes" else [], h)
                    for sub in (".ssh", ".aws", "dotfiles/aws", "Library/Safari", "vault", "shelf", "box", "drawer"):
                        self.assertFalse(self.walk(os.path.join(h, sub)), (h, sub))    # refused, or nothing read
                        if sub != "Library/Safari":      # (--in may name it: nothing in it is read)
                            self.assertIn("refuse", self.search_in(os.path.join(h, sub), h.rstrip("/")))

    def test_what_is_not_protected_is_read(self):
        for kind in HOMES:
            with self.subTest(home=kind):
                self.make(kind)
                for rel in READABLE:
                    for p in self.spellings(rel):
                        self.assertIsNone(guard.refuse_deep(p, on_disk=True), p)
                        self.assertEqual(self.read(p, p[:-len(rel) - 1]), M.TEXT, p)

    def test_two_leading_slashes(self):
        self.make("plain")
        for rel, why in PROTECTED.items():
            for p in ("/" + self.real, "/" + DATA + self.real):
                self.assertEqual(guard.refuse_deep(os.path.join(p, rel)), why, p)
        self.assertIsNone(guard.refuse_deep("/" + self.real + "/docs/a.md"))


class TestEntries(Case):
    def test_a_plain_home_has_the_places_it_is_given(self):
        self.make("plain")
        for h in (self.real, DATA + self.real):
            self.assertEqual(guard.deny_paths(h), [os.path.normpath(h + p[1:]) if p.startswith("~") else p
                                                   for p in list(guard.S.CREDENTIAL_PATHS) + guard.LOCAL_DENY])

    def test_an_entry_that_is_the_data_volume_itself_counts_as_spelled(self):
        self.make("plain")
        self.patch(guard, "CRED_PATHS", [DATA])
        self.assertEqual(guard.refuse(DATA + self.real + "/docs/a.md", is_dir=False), STORE)
        self.assertIsNone(guard.refuse(self.real + "/docs/a.md", is_dir=False))

    def test_an_entry_in_a_linked_home_named_through_the_data_volume(self):
        """The entry spells the home's link through the data volume: the place counts under the home's real path."""
        self.make("a link")
        self.write("up/home/Library/Vault/x.md")
        entry = DATA + self.home + "/Library/Vault"
        with mock.patch.object(guard.S, "CREDENTIAL_PATHS", [entry]):
            self.patch(guard, "CRED_PATHS", guard.deny_paths(self.home))
        for p in self.spellings("Library/Vault/x.md"):
            self.assertEqual(guard.refuse(p, is_dir=False), STORE, p)

    def test_the_users_exclusions_count_under_either_spelling(self):
        self.make("plain")
        for entry in (self.real + "/docs", DATA + self.real + "/docs"):
            with mock.patch.dict(guard.C.SETTINGS, {"exclude.paths": [entry]}):
                for p in (self.real, DATA + self.real):
                    self.assertTrue(guard.excluded(p + "/docs/a.md"), (entry, p))
                    self.assertFalse(guard.excluded(p + "/top.md"), (entry, p))
                    self.assertEqual([r for r in self.walk(p) if r.startswith("docs/")], [], (entry, p))


class TestTheHomesLinkIsMoved(Case):
    def test_the_new_homes_places_count_at_once_and_the_old_ones_still_do(self):
        for kind, target in (("a link", "%s"), ("a link through the data volume", DATA + "%s")):
            for marker in (None, "in the home"):
                with self.subTest(home=kind, marker=marker):
                    self.make(kind, marker)
                    rels = [r for r in PROTECTED if r.split("/")[0] not in ("shelf", "box")]
                    new = self.at("next/home")
                    for rel in rels + ["docs/a.md"]:
                        if not rel.startswith(".aws"):
                            self.write("next/home/" + rel)
                    os.symlink("dotfiles/aws", self.at("next/home/.aws"))
                    os.symlink("notes/drawer", self.at("next/home/drawer"))
                    if marker:
                        self.write("next/home/" + M.MARKERS[0])
                    for rel in rels:                     # asked before the move, so all that is kept is kept
                        self.assertIsNotNone(guard.refuse_deep(os.path.join(self.real, rel)))
                    os.unlink(self.home)
                    os.symlink(target % new, self.home)
                    for h in (self.home, new, DATA + new):
                        for rel in rels:
                            p = os.path.join(h, rel)
                            why = guard.refuse(p, is_dir=False)          # (by the path rules, whatever the marker says)
                            if PROTECTED[rel] == STORE_COPY:
                                self.assertIsNotNone(guard.refuse_deep(p), p)
                            else:                        # (the new home's deny-list paths are where the link leads)
                                self.assertIn(why, (PROTECTED[rel], LINKED), p)
                            self.assertNotEqual(self.read(p, os.path.dirname(p)), M.TEXT, p)
                        if marker is None:
                            self.assertEqual(self.read(os.path.join(h, "docs/a.md"), h), M.TEXT)     # a control
                    for h in (self.real, DATA + self.real):
                        for rel in rels:
                            if rel != "state/stores/raw/i.md":       # (where the state folder is now is what counts)
                                self.assertIsNotNone(guard.refuse_deep(os.path.join(h, rel), on_disk=True), rel)

    def test_the_homes_spellings_are_looked_up_once_for_each_question(self):
        self.make("a link")
        guard.refuse(self.real + "/docs/a.md", is_dir=False)
        with mock.patch.object(guard, "_home_spellings", wraps=guard._home_spellings) as m:
            self.assertIsNone(guard.refuse(self.real + "/docs/a.md", is_dir=False))
        self.assertEqual(m.call_count, 1)

    def test_a_walk_looks_the_home_up_once_for_each_folder(self):
        """However many files a folder holds: the lookups refuse() makes itself are counted, not those of the look for
        a marker above a link's target, which asks for each link."""
        self.make("a link")
        guard._first_spellings(self.home)
        guard._stores_inside()                           # its own look at the home, once while stores/ is unchanged
        counts = []
        for more in (0, 40):
            for i in range(more):
                self.write("up/home/docs/more/%d.md" % i)
                self.write("up/home/docs/deep/%d.md" % i)
            if not more:
                self.write("up/home/docs/more/x.md")
            with mock.patch.object(guard, "_home_spellings", wraps=guard._home_spellings) as m:
                ctx = guard.C.ScanCtx(full=True, known={}, stats=collections.Counter(), staging=None)
                found = list(guard.walk(self.home + "/docs", ctx))
            counts.append((len(found), m.call_count))
        self.assertEqual(counts[1][0], counts[0][0] + 80)
        self.assertEqual(counts[1][1], counts[0][1])

    def test_the_link_is_moved_in_the_middle_of_a_walk(self):
        """What the walk lists after the move, and all that is opened, is judged by the new home."""
        for target in ("%s", DATA + "%s"):
            with self.subTest(target=target):
                self.make("a link")
                rels = [r for r in PROTECTED if r.split("/")[0] not in ("shelf", "box", "state")]
                new = self.at("next/home")
                for rel in rels + ["docs/a.md"]:
                    if not rel.startswith(".aws"):
                        self.write("next/home/" + rel)
                self.write("next/first.md")
                os.symlink("dotfiles/aws", self.at("next/home/.aws"))
                os.symlink("notes/drawer", self.at("next/home/drawer"))
                ctx = guard.C.ScanCtx(full=True, known={}, stats=collections.Counter(), staging=None)
                root = self.at("next")
                walk = guard.walk(root, ctx, hidden=True)
                self.assertEqual(next(walk)[0], root + "/first.md")
                os.unlink(self.home)
                os.symlink(target % new, self.home)
                for rel in rels:
                    self.assertNotEqual(self.read(new + "/" + rel, root), M.TEXT, rel)
                self.assertEqual([p[len(new) + 1:] for p, _st in walk], ["docs/a.md"])


if __name__ == "__main__":
    unittest.main()
