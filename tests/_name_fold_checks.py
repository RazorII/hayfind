"""_name_fold_checks.py: one fold for every name compare, a canonical caseless match that a second fold never
changes; test_s_name_fold (/usr/bin/python3) and test_v_name_fold (the venv) both run them, each on its own
interpreter, whose Unicode tables may differ: a key is made and compared in one process, never across the two.

What they hold the code to:
  * guard.folded() is idempotent: folding any code point, alone or followed by a combining mark (an acute, a dot
    above, a diaeresis, the Greek breathings, a dot below, the perispomeni, the ypogegrammeni), and folding the
    result again gives the same key; it gives canonically equivalent names one key, and keeps the parts of a path
    apart;
  * a skipped folder whose name changed under the earlier fold when folded twice (a sharp s before an acute, a long
    s, a capital sharp s, an apostrophe n, the lunate epsilon, an iota or upsilon with dialytika, the Greek letters
    with ypogegrammeni before a mark) is skipped by the walk directly and through a link alike, and rederive leaves
    out what the walk leaves out;
  * a skip entry written in another canonically equivalent form, or in NFD, skips the folder the volume opens for
    it, directly and through a link;
  * no skip name matches fewer folders than before the one fold: a name matched by the earlier key (NFC, then
    casefold) still matches;
  * the other name compares use the same fold: an exclusion entry in another canonically equivalent form matches
    by name, and the data volume's spelling is found however a path's letters fold.
Every document and path here is invented.

stdlib only; runs on /usr/bin/python3 3.9 and the venv.
"""
from __future__ import annotations

import os
import shutil
import unicodedata
from unittest import mock

import _folder_lookup_checks as K            # noqa: E402  (sets up the test home before hayfind is imported)

from hayfind import common as C              # noqa: E402
from hayfind import guard as G               # noqa: E402
from hayfind.readers import files as F       # noqa: E402

ACUTE = chr(0x301)
# The combining marks the sweep puts after every code point: acute, dot above, diaeresis, psili, dasia, dot below,
# perispomeni, ypogegrammeni.
MARKS = tuple(chr(m) for m in (0x301, 0x307, 0x308, 0x313, 0x314, 0x323, 0x342, 0x345))
SHARP_S = "x" + chr(0xDF) + ACUTE            # a folder named so: the volume opens it for "xs" + s-acute too
S_ACUTE = "xs" + chr(0x15B)


def nfd(s):
    return unicodedata.normalize("NFD", s)


def earlier_key(s):
    """The key the skip names were compared by before the one fold: NFC, then casefold."""
    return unicodedata.normalize("NFC", s).casefold()


def sweep():
    """Every code point alone, and followed by each of MARKS."""
    for cp in range(0x110000):
        c = chr(cp)
        yield c
        for m in MARKS:
            yield c + m


def fold_edges():
    """The names the earlier key changed when taken twice, among the code points that showed it (alone or before a
    mark), each after an 'x': the cases a walk once skipped directly but not through a link."""
    cps = [0xDF, 0x17F, 0x1E9E, 0x149, 0x3F5, 0x3AA, 0x3AB] + list(range(0x1F80, 0x1F90))
    out = []
    for cp in cps:
        for tail in ("",) + MARKS:
            s = "x" + chr(cp) + tail
            if earlier_key(earlier_key(s)) != earlier_key(s):
                out.append(s)
    return out

# ====================================================================== the fold itself

class FoldChecks(object):
    def test_folding_a_key_again_gives_the_same_key(self):
        bad, n = [], 0
        for s in sweep():
            n += 1
            k = G.folded(s)
            if G.folded(k) != k:
                bad.append(s)
        self.assertEqual(n, 0x110000 * (1 + len(MARKS)))
        self.assertEqual(bad, [], "%d names change when folded twice, among them %s"
                         % (len(bad), [ascii(s) for s in bad[:12]]))

    def test_canonically_equivalent_names_get_one_key(self):
        bad = []
        for s in sweep():
            if unicodedata.is_normalized("NFC", s) and unicodedata.is_normalized("NFD", s):
                continue
            k = G.folded(s)
            if G.folded(nfd(s)) != k or G.folded(unicodedata.normalize("NFC", s)) != k:
                bad.append(s)
        self.assertEqual(bad, [], [ascii(s) for s in bad[:12]])

    def test_the_volume_s_spellings_of_one_name_get_one_key(self):
        keys = {G.folded(s) for s in (SHARP_S, S_ACUTE, nfd(S_ACUTE), SHARP_S.upper(), S_ACUTE.upper())}
        self.assertEqual(len(keys), 1, [ascii(k) for k in keys])
        # A Greek alpha with ypogegrammeni and a mark below: the mark sorts before the iota it becomes.
        a = chr(0x1FB3) + chr(0x316)
        self.assertEqual(G.folded(a), G.folded(chr(0x3B1) + chr(0x316) + chr(0x3B9)))
        self.assertEqual(G.folded("Node_Modules"), "node_modules")

    def test_an_ascii_name_needs_no_second_compare(self):
        # The guard compares an ASCII name by its fold alone: a list entry whose casefold is ASCII folds to that
        # same casefold, and an ASCII name's earlier key is its fold.
        bad = []
        for cp in range(0x110000):
            c = chr(cp)
            if c.casefold().isascii() and G.folded(c) != c.casefold():
                bad.append(c)
        self.assertEqual(bad, [], [ascii(s) for s in bad])
        for cp in range(0x80):
            s = "Ab" + chr(cp) + "Z"
            self.assertEqual(G.folded(s), G._nfc_casefold(s))
            self.assertEqual(G.folded(s), s.lower())

    def test_a_fold_keeps_each_part_of_a_path_apart(self):
        bad = []
        for cp in range(0x110000):
            c = chr(cp)
            for s in (c, c + ACUTE):
                if G.folded("a/" + s + "/b") != "a/" + G.folded(s) + "/b" or G.folded(s).count("/") != s.count("/"):
                    bad.append(s)
        self.assertEqual(bad, [], [ascii(s) for s in bad[:12]])

# ====================================================================== skipped folders

class SkipFoldChecks(object):
    def tree(self, folder):
        """A folder holding x.md, docs/plain.md and a link docs/to_x.md to that file."""
        root = K.mkdtemp("hf-nf-")
        self.addCleanup(shutil.rmtree, root, True)
        K.write(root, folder + "/x.md")
        K.write(root, "docs/plain.md")
        os.symlink("../" + folder + "/x.md", os.path.join(root, "docs", "to_x.md"))
        return root

    def check_skipped(self, folder, entry):
        root = self.tree(folder)
        skip = set(F.BUILTIN_SKIP_DIRS) | {entry}
        self.assertEqual(K.walk(root, skip_dirs=skip), ["docs/plain.md"], ascii(entry))
        self.assertEqual(K.walk(root, skip_dirs=frozenset(F.BUILTIN_SKIP_DIRS)),
                         sorted(["docs/plain.md", "docs/to_x.md", folder + "/x.md"]))     # a control: not skipped
        with K._Rederive(self, root, skip=skip) as rederive:
            for rel in ("docs/to_x.md", C.nfc(folder + "/x.md")):
                with self.subTest(entry=ascii(entry), rel=ascii(rel)):
                    self.assertIsNone(rederive(rel))
            self.assertIsNotNone(rederive("docs/plain.md"))

    def test_a_name_the_earlier_key_changed_twice_is_skipped_through_a_link_too(self):
        names = fold_edges()
        self.assertGreater(len(names), 20)
        for name in names:
            with self.subTest(name=ascii(name)):
                self.check_skipped(name, name)

    def test_an_entry_in_another_canonically_equivalent_form_skips_the_folder(self):
        for entry in (SHARP_S, S_ACUTE, nfd(S_ACUTE), S_ACUTE.upper()):
            with self.subTest(entry=ascii(entry)):
                self.check_skipped(SHARP_S, entry)

    def test_a_folder_stored_in_nfd_is_skipped_by_its_nfc_entry(self):
        folder = nfd("x" + chr(0x15B) + chr(0x1F80))
        self.check_skipped(folder, unicodedata.normalize("NFC", folder).upper())

    def test_a_name_the_earlier_key_matched_still_matches(self):
        # An alpha with ypogegrammeni and a mark below, against an alpha, an iota and the mark: one name under the
        # earlier key (NFC, then casefold), two under the canonical caseless match. It stays skipped.
        folder = chr(0x1FB3) + chr(0x316)
        entry = chr(0x3B1) + chr(0x3B9) + chr(0x316)
        self.assertEqual(earlier_key(folder), earlier_key(entry))
        self.check_skipped(folder, entry)

    def test_skip_names_are_folded_once(self):
        skip = G.skip_names({"Private", SHARP_S})
        self.assertIs(G.skip_names(skip), skip)                  # handed on, never folded again
        for name in ("private", "PRIVATE", S_ACUTE, nfd(S_ACUTE), SHARP_S):
            with self.subTest(name=ascii(name)):
                self.assertIn(name, skip)
        self.assertNotIn("public", skip)
        self.assertTrue(G.link_target_skipped("/r/" + S_ACUTE + "/x.md", "/r", skip))
        self.assertTrue(G.link_target_skipped("/r/" + S_ACUTE + "/x.md", "/r", {SHARP_S}))
        self.assertFalse(G.link_target_skipped("/r/docs/x.md", "/r", skip))

# ====================================================================== the other name compares

class OtherCompareChecks(object):
    def test_an_exclusion_entry_in_another_form_matches_by_name(self):
        root = K.mkdtemp("hf-nf-excl-")
        self.addCleanup(shutil.rmtree, root, True)
        entry = os.path.join(root, S_ACUTE)                      # neither the entry nor the path is on disk
        with mock.patch.dict(C.SETTINGS, {"exclude.paths": [entry], "exclude.marker_file": None}):
            for path in (os.path.join(root, SHARP_S, "a.md"), os.path.join(root, nfd(S_ACUTE).upper()),
                         entry):
                with self.subTest(path=ascii(path)):
                    self.assertTrue(G.excluded(path))
            self.assertFalse(G.excluded(os.path.join(root, S_ACUTE + "-other", "a.md")))
            self.assertFalse(G.excluded(os.path.join(root, "xs", "a.md")))

    def test_the_data_volume_is_found_however_its_letters_fold(self):
        ligature = "/Sy" + chr(0xFB06) + "em/Volumes/Data"          # an "st" ligature: casefold makes it "st"
        self.assertEqual(G._without_data_volume(ligature + "/Users/example/a"), "/Users/example/a")
        self.assertEqual(G._without_data_volume("/SYSTEM/volumes/DATA/Users/example/a"), "/Users/example/a")
        self.assertEqual(G._without_data_volume("/System/Volumes/Data"), "/")
        self.assertEqual(G._without_data_volume("/System/Volumes/Database/a"), "/System/Volumes/Database/a")
        home = "/Users/example"
        with mock.patch.object(G, "CRED_PATHS", G.deny_paths(home)):
            self.assertEqual(G.refuse(ligature + home + "/.ssh/config", is_dir=False), "credential store (deny-list)")
            self.assertEqual(G.refuse(home + "/.SSH/config", is_dir=False), "credential store (deny-list)")
            self.assertIsNone(G.refuse(home + "/notes/plain.md", is_dir=False))
        # A deny-list entry spelled through the data volume still meets a path the fold takes the data volume off,
        # as it did when that spelling was compared as written.
        with mock.patch.object(G, "CRED_PATHS", ["/System/Volumes/Data/nf-store"]):
            self.assertEqual(G.refuse(ligature + "/nf-store/x.md", is_dir=False), "credential store (deny-list)")
            self.assertIsNone(G.refuse(ligature + "/nf-other/x.md", is_dir=False))
