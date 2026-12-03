"""_kept_compare_checks.py: the earlier compares the guard keeps beside its one name fold: a test notices each one
that decides for some name gone, and the three that never decide are swept; test_s_kept_compares,
test_s_kept_compare_sweeps and test_s_kept_compare_list (/usr/bin/python3) and their test_v_ twins (the venv) run
them, each on its own interpreter, whose Unicode tables may differ: every name below is made by the interpreter that
runs it. tests/kept_compares.py takes each kept compare out of a copy of the tree in turn and runs these files with
the name fold and folder lookup files; it fails when no test notices one.

What they hold the code to:
  * three kept compares never decide, and the sweeps (test_s_kept_compare_sweeps, test_v_kept_compare_sweeps) say
    why: a name part whose casefold is ASCII has that casefold as its fold, so the data volume's parts, compared
    casefolded beside the fold, are found by the fold alone; an earlier skip key (an entry's key, or that key taken
    twice) that is ASCII is that entry's fold, so an ASCII folder name a skip entry's earlier key matches is matched
    by its fold too; and a name's lower case folds as the name does, so a name the volume holds whose lower case is
    a credential file's entry has that entry's fold;
  * a folder only an entry's earlier key matches, and not that key taken twice, is skipped;
  * a folder whose name the volume stores decomposed (NFD), which only an entry's earlier key matches, is skipped by
    the walk: the name the walk meets is put in NFC before its earlier key is taken;
  * a skip entry written decomposed, whose earlier key alone matches a folder, skips that folder: the entry is put
    in NFC before its earlier key is taken;
  * a path under a deny-list path spelled through the data volume, which only the casefolded compare of the path as
    written puts under it, is refused, by name and on disk, whether the data volume is spelled plainly or so that
    only the fold takes it off;
  * a folder's lookup whose last step keeps to the casefolded compare: a path spelling a store-folder entry as the
    fold does, in a folder holding a name the fold alone matches to it and no rule meets, is still refused as that
    entry's browser storage;
  * tests/kept_compares.py checks its list against the code: a line naming an earlier key that repeats a line the
    list already names, a place's or an accounted one, is refused as unlisted.
Every name here is a Greek letter with ypogegrammeni beside a mark below, or the name its casefold spells, built with
chr(); every document and path is invented.

stdlib only; runs on /usr/bin/python3 3.9 and the venv.
"""
from __future__ import annotations

import os
import shutil
import unicodedata
from pathlib import Path
from unittest import mock

import _folder_lookup_checks as K            # noqa: E402  (sets up the test home before hayfind is imported)
import _name_fold_checks as N                # noqa: E402
import kept_compares as KC                   # noqa: E402  (the list check, tests/kept_compares.py)

from hayfind import common as C              # noqa: E402
from hayfind import guard as G               # noqa: E402
from hayfind.readers import files as F       # noqa: E402

SWEEP_MARKS = N.SKIP_MARKS


def nfc(s):
    return unicodedata.normalize("NFC", s)


def nfd(s):
    return unicodedata.normalize("NFD", s)


def earlier_key(s):
    return N.earlier_key(s)

# ==================================================================== the three that never decide

class NeverDecidesChecks(object):
    def test_a_casefold_the_fold_misses_is_never_ascii(self):
        # Every code point whose casefold is ASCII decomposes to no combining mark and casefolds as its
        # decomposition does, so a name made of them (any NFC part whose casefold is ASCII) has that casefold as its
        # fold; and the data volume's parts are ASCII, their fold and casefold one. So a part the casefolded compare
        # puts on the data volume the fold puts there too.
        bad = []
        for c in map(chr, range(0x110000)):
            if not c.casefold().isascii():
                continue
            if any(unicodedata.combining(x) for x in nfd(c)) or nfd(c).casefold() != c.casefold() \
                    or G.folded(c) != c.casefold():
                bad.append(c)
        self.assertEqual(bad, [], [ascii(s) for s in bad[:12]])
        self.assertEqual(G._DATA_PARTS, G._DATA_CASEFOLDED)
        found = []
        for s in N.sweep():
            s = nfc(s)
            if s.casefold().isascii() and G.folded(s) != s.casefold():
                found.append(s)
        self.assertEqual(found, [], [ascii(s) for s in found[:12]])

    def test_an_earlier_skip_key_that_is_ascii_is_a_fold(self):
        # An ASCII folder name is matched by its lower case against the fold's keys and the earlier keys; every
        # earlier key that is ASCII, of an entry or of that key taken again, is the entry's fold, so the fold's
        # keys hold it.
        found, n = [], 0
        for c in map(chr, range(0x110000)):
            for tail in ("",) + SWEEP_MARKS:
                for e in (c + tail, "x" + c + tail):
                    n += 1
                    k = earlier_key(e)
                    for x in (k, earlier_key(k)):
                        if x.isascii() and x != G.folded(e):
                            found.append(e)
        self.assertEqual(n, 0x110000 * (1 + len(SWEEP_MARKS)) * 2)
        self.assertEqual(found, [], [ascii(s) for s in found[:12]])

    def test_a_held_name_s_lower_case_and_its_fold_agree(self):
        # The credential-file rule compares a name the volume holds by its lower case beside its fold, as a whole
        # name: wherever the lower case is an entry, the fold is that entry's fold, so the fold finds it too.
        found = []
        for s in N.sweep():
            for h in (nfc(s), nfc("x" + s)):
                if not h.isascii() and G.folded(h) != G.folded(h.lower()):
                    found.append(h)
        self.assertEqual(found, [], [ascii(s) for s in found[:12]])

# ====================================================================== skip names: the earlier key's NFC steps

ACUTE = chr(0x301)
SHARP_S = chr(0xDF)
DENIED = "credential store (deny-list)"


class SkipEarlierKeyChecks(object):
    """A folder only an entry's earlier key matches, as the walk meets it (directly, through a link) and as rederive
    makes it again."""

    def check(self, folder, entry):
        root = K.mkdtemp("hf-kc-skip-")
        self.addCleanup(shutil.rmtree, root, True)
        K.write(root, folder + "/x.md")
        K.write(root, "docs/plain.md")
        os.symlink("../" + folder + "/x.md", os.path.join(root, "docs", "to_x.md"))
        names = os.listdir(root)
        if folder not in names:
            self.skipTest("the volume doesn't keep the name as written")
        builtin = frozenset(F.BUILTIN_SKIP_DIRS)
        self.assertEqual(K.walk(root, skip_dirs=builtin), sorted(["docs/plain.md", "docs/to_x.md", folder + "/x.md"]))
        skip = set(builtin) | {entry}
        self.assertEqual(K.walk(root, skip_dirs=skip), ["docs/plain.md"], (ascii(folder), ascii(entry)))
        with K._Rederive(self, root, skip=skip) as rederive:
            for rel in ("docs/to_x.md", nfc(folder) + "/x.md"):
                self.assertIsNone(rederive(rel), (ascii(rel), ascii(entry)))
            self.assertIsNotNone(rederive("docs/plain.md"))

    def pairs(self):
        pairs = N.ypogegrammeni_pairs()
        self.assertGreater(len(pairs), 0)
        return pairs

    def test_a_folder_stored_decomposed_that_only_an_entry_s_earlier_key_matches_is_skipped(self):
        # The volume holds the letter with ypogegrammeni and a mark below decomposed; the entry spells it as its
        # casefold does. Only their earlier keys agree, and only once the name the walk meets is put in NFC.
        for letter, name in self.pairs():
            folder = nfd(letter)
            self.assertNotEqual(folder, letter)
            self.assertNotEqual(G.folded(folder), G.folded(name))
            self.assertEqual(earlier_key(folder), earlier_key(name))
            self.assertNotEqual(folder.casefold(), earlier_key(name))
            with self.subTest(folder=ascii(folder)):
                self.check(folder, name)

    def test_an_entry_written_decomposed_skips_a_folder_only_its_earlier_key_matches(self):
        # The entry spells the letter decomposed; the volume holds the name its casefold spells. Only their earlier
        # keys agree, and only once the entry is put in NFC.
        for letter, name in self.pairs():
            entry = nfd(letter)
            self.assertNotEqual(G.folded(entry), G.folded(name))
            self.assertEqual(earlier_key(entry), earlier_key(name))
            self.assertNotIn(earlier_key(name), (entry.casefold(), earlier_key(entry.casefold())))
            with self.subTest(entry=ascii(entry)):
                self.check(name, entry)

    def test_a_folder_only_an_entry_s_earlier_key_matches_and_not_taken_twice_is_skipped(self):
        # The letter followed by a sharp s and an acute: the entry's earlier key changes when taken again (the sharp
        # s becomes "ss" before the acute, which then composes with the last s), and the folder, the name its
        # casefold spells followed by the same two, matches the first key only.
        for letter, name in self.pairs():
            entry, folder = letter + SHARP_S + ACUTE, name + SHARP_S + ACUTE
            k = earlier_key(entry)
            self.assertNotEqual(earlier_key(k), k)
            self.assertEqual(earlier_key(folder), k)
            self.assertNotEqual(G.folded(folder), G.folded(entry))
            with self.subTest(folder=ascii(folder)):
                self.check(folder, entry)

# ====================================================================== the deny-list: the path as written

class DenyListAsWrittenChecks(object):
    def test_a_path_through_the_data_volume_only_its_casefold_puts_under_such_a_deny_list_path_is_refused(self):
        # A deny-list path spelled through the data volume and holding the letter with ypogegrammeni and a mark
        # below (a plug-in's entry); a path spelling the data volume plainly, or so that only the fold takes it
        # off (an "st" ligature), and the letter as its casefold does. Taking the data volume off leaves nothing
        # under the deny-list path, and the folds of the letter differ: only the path as written, casefolded,
        # is under it.
        root = K.mkdtemp("hf-kc-deny-")
        self.addCleanup(shutil.rmtree, root, True)
        pairs = N.ypogegrammeni_pairs()
        self.assertGreater(len(pairs), 0)
        K.write(root, "plain/a.md")
        for _, name in pairs:
            K.write(root, name + "/a.md")
        data = G.DATA_VOLUME
        self.assertTrue(os.path.isdir(data + root), "the data volume spells the temp folder")
        missed = []
        for prefix in (data, "/Sy" + chr(0xFB06) + "em/Volumes/Data"):
            self.assertEqual(G._without_data_volume(prefix + root), root)
            for letter, name in pairs:
                path = prefix + os.path.join(root, name, "a.md")
                self.assertIsNone(G.refuse(path, is_dir=False))                    # a control
                deny = data + os.path.join(root, letter)
                with mock.patch.object(G, "CRED_PATHS", list(G.CRED_PATHS) + [deny]):
                    for way, on_disk in (("by name", False), ("on disk", True)):
                        got = G.refuse(path, is_dir=False, on_disk=on_disk)
                        if got != DENIED:
                            missed.append((ascii(prefix), ascii(name), way, got))
                    self.assertIsNone(G.refuse(prefix + os.path.join(root, "plain", "a.md"), is_dir=False))
        self.assertEqual(missed, [], "of %d paths, each two ways and two spellings" % len(pairs))
        with mock.patch.object(G, "CRED_PATHS", list(G.CRED_PATHS) + [data + os.path.join(root, l) for l, _ in pairs]):
            self.assertEqual(K.walk(data + root), ["plain/a.md"])                  # the walk of the data volume's root

# ====================================================================== a folder's lookup: its last step

class LookupLastStepChecks(object):
    def test_a_name_only_the_fold_matches_to_an_entry_no_rule_meets_leaves_the_path_refused(self):
        # A plug-in's store-folder entry spelled as the fold spells the letter with ypogegrammeni and a mark below;
        # a folder holding the letter itself (its fold is the entry's, its casefold isn't, and no rule meets it as
        # the volume holds it); a path spelling the entry. The rule step finds no entry a rule meets; the last step
        # keeps to the casefolded compare, which finds nothing, so the path is judged as it spells the name, and
        # refused as the entry's browser storage.
        pairs = N.ypogegrammeni_pairs()
        self.assertGreater(len(pairs), 0)
        root = K.mkdtemp("hf-kc-look-")
        self.addCleanup(shutil.rmtree, root, True)
        cases = []
        for i, (letter, _) in enumerate(pairs):
            base = os.path.join(root, "%03d" % i)
            K.write(base, letter + "/a.md")
            entry = G.folded(letter)
            self.assertNotEqual(entry, letter)
            self.assertNotEqual(entry.casefold(), letter.casefold())
            self.assertEqual(entry, nfc(entry.lower()))
            cases.append((base, letter, entry))
        self.assertEqual([ascii(e) for b, _, e in cases if G.refuse(os.path.join(b, e, "a.md"), is_dir=False,
                                                                    on_disk=True)], [])           # controls
        missed = []
        with N.extra_entries(store_dirs=[e for _, _, e in cases]), \
                mock.patch.object(C, "ROOTS", {"file": [Path(root)]}):
            for base, letter, entry in cases:
                self.assertIsNone(G.refuse(os.path.join(base, letter, "a.md"), is_dir=False, on_disk=True))
                want, path = "browser storage (%s)" % entry, os.path.join(base, entry, "a.md")
                got = G.refuse(path, is_dir=False, on_disk=True)
                if got != want:
                    missed.append(("refuse(), on disk", ascii(entry), got))
                try:
                    G.safe_read_bytes(path)
                except G.Refused as e:
                    if e.reason != want:
                        missed.append(("safe_read_bytes", ascii(entry), e.reason))
                else:
                    missed.append(("safe_read_bytes", ascii(entry), "read"))
        self.assertEqual(missed, [], "of %d folders" % len(cases))


# ====================================================================== kept_compares.py's own list check

class ListCheckChecks(object):
    def test_a_line_repeating_one_the_list_names_is_refused(self):
        tree = os.path.dirname(os.path.dirname(os.path.abspath(KC.__file__)))
        texts = KC.read_scanned(tree)
        before = set(KC.check_list(tree, texts))
        tried, missed = 0, []
        for rel in KC.SCANNED:
            lines = set(KC.ACCOUNTED.get(rel, {}))
            lines.update(ln.strip() for p in KC.PLACES if p.path == rel for ln in p.old.splitlines())
            for line in sorted(lines):
                body = "\n\ndef _planted_by_the_test(name):\n    %s\n    return name\n" % line
                try:
                    compile(body, "<planted>", "exec")
                except SyntaxError:
                    continue                                   # a header or a piece of one: no body of its own
                if not KC.earlier_lines(body):
                    continue
                tried += 1
                planted = dict(texts)
                planted[rel] = texts[rel] + body
                new = set(KC.check_list(tree, planted)) - before
                if not any(line[:100] in msg for msg in new):
                    missed.append((rel, line))
        self.assertGreater(tried, 20)
        self.assertEqual(missed, [])
