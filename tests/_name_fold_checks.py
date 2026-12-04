"""_name_fold_checks.py: one fold for every name compare, a canonical caseless match that a second fold never
changes, and the earlier compares kept beside it; test_s_name_fold (/usr/bin/python3) and test_v_name_fold (the
venv) both run them, each on its own interpreter, whose Unicode tables may differ: a key is made and compared in one
process, never across the two, and every set of names below is computed by the interpreter that runs it.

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
    casefold) still matches; and so does a folder matched only by an entry's earlier key taken twice (the key a
    link's target was compared by): for the entries 'x', a code point a casefold or a decomposition changes, and
    nothing or one of the sweep's marks or a grave below, whose earlier key changes when taken again, every folder
    among those keys, their capitals and NFD that the volume holds as a name no entry folds to, and that no entry's
    earlier key but only one taken twice matches, is skipped by the walk directly and through a link, and rederive
    makes it again neither way;
  * the name rules refuse every name their earlier compare refused (casefold for a name known by its spelling,
    lower case for a name the volume holds) where the fold alone misses it, because NFC composes a part's last
    letter with the mark after it: the manager and file-part rules meet 'my', each CREDENTIAL_NAME_PARTS and
    CREDENTIAL_FILE_PARTS entry, each mark that composes with its last letter, and 'x', written so; refuse(), by
    name, refuses as a manager's folder, a parent folder or a credential-like file each such name that NFC keeps
    (the part's last letter, or last two, spelled by a capital, a long s, a sharp s or a capital sharp s); the walk
    and safe_open refuse a file the volume holds so whose lower case alone shows the part (a capital T before a
    diaeresis, in 'secret'). The store-folder and credential-file rules compare whole names, and every shipped
    entry is ASCII, whose fold finds all the earlier compare finds; so a plug-in's entry stands in: a letter with
    ypogegrammeni before a mark below, which refuses, by name, the name its casefold spells (the letter, an iota,
    the mark), one name under the earlier key and two under the fold;
  * a document's, picture's, sound's or script's extension lets a name the volume holds past the file-part rule
    only where its fold and its lower case both read it so: 'my', each CREDENTIAL_FILE_PARTS and
    CREDENTIAL_NAME_PARTS entry, '.', and a shipped safe extension with one letter, or two or three, spelled by a
    long s, a sharp s, a capital sharp s or a Latin ligature (lower case keeps it, the fold makes it ASCII letters)
    is refused by the rule, by refuse() by name and on disk, by the walk and by safe_open; the same name in ASCII
    is read;
  * a path that spells such a Greek letter (with ypogegrammeni before a mark below) as its casefold does, which only
    the casefolded compare kept beside the fold puts under a path holding the letter, is refused there: under a
    deny-list path (a plug-in's entry, or a home folder so named), by name, through the walk and through safe_open;
    under Safari's folder in a home folder so named, an item not one of the three allowed, by name, through the
    walk and through safe_open; and in the store copies' folder of a state folder so named, by _in_stores,
    refuse_deep and safe_open, as only the apple reader's copy;
  * a lookup takes the name a case-insensitive volume may open by the casefolded compare too: in a folder holding a
    plug-in's store-folder entry (such a letter) and the name its casefold spells, a path spelling that name in
    capitals, which the fold matches to the name and the casefolded compare to both, is refused on disk and by
    safe_open as the entry's browser storage;
  * the other name compares use the same fold: an exclusion entry in another canonically equivalent form matches
    by name, and the data volume's spelling is found however a path's letters fold.
Every document and path here is invented.

stdlib only; runs on /usr/bin/python3 3.9 and the venv.
"""
from __future__ import annotations

import collections
import contextlib
import functools
import os
import shutil
import unicodedata
from pathlib import Path
from unittest import mock

import _folder_lookup_checks as K            # noqa: E402  (sets up the test home before hayfind is imported)

from hayfind import common as C              # noqa: E402
from hayfind import denylist                 # noqa: E402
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

# ====================================================================== the earlier compares kept beside the fold

MANAGER = "credential store (password manager / keychain name)"
FILE = "credential-like file name"
DENIED = "credential store (deny-list)"
SAFARI_ITEM = "browser profile (Safari, not one of the three allowed items)"
STORE_COPY = "a store copy of hayfind's (the apple reader only)"
NAME_PARTS = tuple(denylist.CREDENTIAL_NAME_PARTS)
FILE_PARTS = tuple(denylist.CREDENTIAL_FILE_PARTS) + NAME_PARTS    # the parts the file-part rule looks for
SKIP_MARKS = MARKS + (chr(0x316),)                                 # MARKS and a grave below
BELOW = tuple(chr(m) for m in (0x316, 0x323, 0x331))               # a grave, a dot and a macron below
BASE = "/Users/example/notes/"                                     # refuse() by name: nothing here is on disk


def nfc(s):
    return unicodedata.normalize("NFC", s)


@functools.lru_cache(maxsize=None)
def composing_marks():
    """Every combining mark NFC composes with some lower-case ASCII letter (an acute, a caron, a dot below, a
    cedilla and so on), on this interpreter."""
    letters = [chr(c) for c in range(ord("a"), ord("z") + 1)]
    return tuple(m for m in map(chr, range(0x110000))
                 if unicodedata.combining(m) and any(len(nfc(a + m)) == 1 for a in letters))


@functools.lru_cache(maxsize=None)
def stand_ins():
    """Every code point but a lower-case ASCII letter whose lower case or casefold is ASCII letters: the capitals, a
    long s, a sharp s and a capital sharp s, the Latin ligatures, the Kelvin sign, on this interpreter."""
    return tuple(c for c in map(chr, range(0x110000))
                 if any(f != c and f.isascii() and f.isalpha() for f in (c.lower(), c.casefold())))


def raw_class(parts):
    """[(part, name)]: 'my', the part, a mark that composes with its last letter, and 'x', written so (not NFC).
    The fold composes the letter with the mark, so it alone misses the part; the earlier compare (casefold for a
    name known by its spelling, lower case for a name the volume holds) finds it."""
    out = []
    for part in parts:
        for m in composing_marks():
            name = "my" + part + m + "x"
            if G.folded(part) not in G.folded(name):
                out.append((part, name))
    return out


def spelled_class(parts, low):
    """[(part, name)], each name NFC, as refuse() takes a path: 'my', the part with its last letter (or last two)
    spelled by a stand-in, a mark NFC composes with the letters the stand-in folds to but not with the stand-in,
    and 'x'; those whose earlier compare (`low` of the name: str.casefold for a name known by its spelling,
    str.lower for a name the volume holds) finds the part where the fold alone doesn't."""
    out = set()
    for part in parts:
        for k in (1, 2):
            for c in stand_ins():
                if part[-k:] not in (c.lower(), c.casefold()):
                    continue
                for m in composing_marks():
                    name = nfc("my" + part[:-k] + c + m + "x")
                    if part in low(name) and G.folded(part) not in G.folded(name):
                        out.add((part, name))
    return sorted(out)


@functools.lru_cache(maxsize=None)
def ypogegrammeni_pairs():
    """[(entry, name)]: an entry, NFC, 'x' and a letter with ypogegrammeni before a mark below (BELOW), and the
    name its casefold spells, NFC (the letter, an iota, then the mark). Their earlier keys (NFC, then casefold) are
    one key; the canonical caseless match puts the mark before the iota, so their folds differ, and the volume holds
    them as two names. Every code point whose decomposition holds the ypogegrammeni, on this interpreter; a name
    whose fold is some entry's is left out."""
    pairs = []
    for c in map(chr, range(0x110000)):
        if unicodedata.combining(c) or chr(0x345) not in nfd(c):
            continue
        for m in BELOW:
            entry = nfc("x" + c + m)
            name = nfc(entry.casefold())
            if earlier_key(name) == earlier_key(entry) and G.folded(name) != G.folded(entry):
                pairs.append((entry, name))
    folds = {G.folded(e) for e, _ in pairs}
    out, names = [], set()
    for entry, name in pairs:
        if G.folded(name) not in folds and G.folded(name) not in names:
            names.add(G.folded(name))
            out.append((entry, name))
    return tuple(out)


@functools.lru_cache(maxsize=None)
def twice_taken():
    """(entries, folders), the audit's set: the entries 'x', a code point, and nothing or one of SKIP_MARKS, whose
    earlier key changes when taken again, over every code point a casefold or a decomposition changes (one that
    neither changes adds no entry on Unicode 13.0.0 or 16.0.0); and, one spelling for each name the volume holds
    (fold), the folders among each entry's keys and their capitals and NFD that only an entry's earlier key taken
    twice matches: neither any entry's fold nor any entry's earlier key."""
    entries = []
    for c in map(chr, range(0x110000)):
        if c.casefold() == c and nfd(c) == c:
            continue
        for tail in ("",) + SKIP_MARKS:
            e = "x" + c + tail
            k = earlier_key(e)
            if earlier_key(k) != k:
                entries.append(e)
    folds = {G.folded(e) for e in entries}
    once = {earlier_key(e) for e in entries}
    folders = {}
    for e in entries:
        k1 = earlier_key(e)
        k2 = earlier_key(k1)
        for x in (k2, k2.upper(), nfd(k2), k1, k1.upper()):
            if earlier_key(x) == k2 and k2 not in once and G.folded(x) not in folds:
                folders.setdefault(G.folded(x), x)
    return tuple(entries), tuple(folders[k] for k in sorted(folders))


@contextlib.contextmanager
def extra_entries(store_dirs=(), files=()):
    """The guard's lists as a plug-in's DENYLIST_EXTRA adding these BROWSER_STORE_DIRS and CREDENTIAL_FILES entries
    (NFC, lower-case) leaves them, with the keys the name rules compare by."""
    sd = set(G.S.BROWSER_STORE_DIRS) | set(store_dirs)
    cf = set(G.S.CREDENTIAL_FILES) | set(files)
    with mock.patch.object(G.S, "BROWSER_STORE_DIRS", sd), mock.patch.object(G.S, "CREDENTIAL_FILES", cf), \
            mock.patch.object(G, "_FOLDED_STORE_DIRS", frozenset(G.folded(x) for x in sd)), \
            mock.patch.object(G, "_FOLD_STORE_DIRS", frozenset(x.casefold() for x in sd)), \
            mock.patch.object(G, "_FOLDED_FILES", frozenset(G.folded(x) for x in cf)), \
            mock.patch.object(G, "_FOLD_FILES", frozenset(x.casefold() for x in cf)):
        yield


def ext(name):
    return os.path.splitext(name)[1][1:]


@functools.lru_cache(maxsize=None)
def held_stand_ins():
    """Every code point whose casefold is ASCII letters while its lower case isn't ASCII: a long s, a sharp s, a
    capital sharp s and the Latin ligatures, on this interpreter. A name the volume holds is lower-cased by the
    earlier compare, so such a letter stays itself there, and is those letters under the fold."""
    return tuple(c for c in map(chr, range(0x110000))
                 if not c.lower().isascii() and c.casefold().isascii() and c.casefold().isalpha())


@functools.lru_cache(maxsize=None)
def held_safe_class():
    """[(part, name)]: 'my', each CREDENTIAL_FILE_PARTS and CREDENTIAL_NAME_PARTS entry, '.', and a document's,
    picture's, sound's or script's extension (guard._SAFE_EXT) with one letter, or two or three, spelled by one of
    held_stand_ins(), NFC: the names whose extension is safe folded but not lower-cased, so the two readings
    disagree and the file-part rule refuses the name, as the lower-cased reading alone did before the fold."""
    safe = frozenset(G._SAFE_EXT)
    spelled = set()
    for e in safe:
        for k in (1, 2, 3):
            for i in range(len(e) - k + 1):
                for c in held_stand_ins():
                    if c.casefold() == e[i:i + k] and nfc(e[:i] + c + e[i + k:]) == e[:i] + c + e[i + k:]:
                        spelled.add(e[:i] + c + e[i + k:])
    out = []
    for part in FILE_PARTS:
        for s in sorted(spelled):
            name = "my" + part + "." + s
            if ext(G.folded(name)) in safe and ext(name.lower()) not in safe:
                out.append((part, name))
    return tuple(out)


def one_spelling(names):
    """`names`, one for each name the volume holds (fold), in order."""
    out = {}
    for n in names:
        out.setdefault(G.folded(n), n)
    return list(out.values())


class EarlierKeyChecks(object):
    """Where the fold alone finds fewer names than the compare it replaced, the earlier compare kept beside it still
    refuses or skips them. Each check counts what it missed by kind, and names the first few."""

    def assertNoneMissed(self, missed, first, of):
        self.assertEqual(dict(missed), {}, "of %s; the first missed: %s" % (of, first[:4]))

    def test_the_name_rules_find_a_part_their_earlier_compare_finds(self):
        managers, files = raw_class(NAME_PARTS), raw_class(FILE_PARTS)
        self.assertGreater(len(managers), 0)
        self.assertGreater(len(files), 0)
        composes ={p for p in FILE_PARTS if any(len(nfc(p[-1] + m)) == 1 for m in composing_marks())}
        self.assertEqual({p for p, _ in managers}, composes & set(NAME_PARTS))     # every part a mark reaches
        self.assertEqual({p for p, _ in files}, composes)
        missed, first = collections.Counter(), []
        for rule, meets, cases, is_dir in (("manager", G._manager, managers, True),
                                           ("file part", G._file_part, files, False)):
            for part, name in cases:
                for n in (G._Spelled(name), name):               # as a path spells it, and as the volume holds it
                    if not (meets(n) and G._meets(n, is_dir)):
                        missed[rule, type(n).__name__] += 1
                        first.append((rule, part, ascii(name)))
        self.assertNoneMissed(missed, first, "%d and %d names, each two ways" % (len(managers), len(files)))

    def test_refuse_refuses_by_name_what_only_the_casefolded_compare_finds(self):
        managers, files = spelled_class(NAME_PARTS, str.casefold), spelled_class(FILE_PARTS, str.casefold)
        self.assertGreater(len(managers), 0)
        self.assertGreater(len(set(files) - set(managers)), 0)
        missed, first = collections.Counter(), []
        for kind, cases, ways in (
                ("a manager's name", managers, (("folder", "", True, MANAGER), ("parent", "/a.md", False, MANAGER),
                                                ("file", "", False, FILE))),
                ("a file part", files, (("file", "", False, FILE),))):
            for part, name in cases:
                for way, tail, is_dir, want in ways:
                    got = G.refuse(BASE + name + tail, is_dir=is_dir)
                    if got != want:
                        missed[kind, way] += 1
                        first.append((part, ascii(name + tail), got))
        self.assertNoneMissed(missed, first, "%d and %d names" % (len(managers), len(files)))
        self.assertIsNone(G.refuse(BASE + "mykeepasx/a.md", is_dir=False))       # a control

    def test_the_walk_and_safe_open_refuse_a_file_only_its_lower_case_names(self):
        held = spelled_class(FILE_PARTS, str.lower)
        self.assertGreater(len(held), 0)
        root = K.mkdtemp("hf-nf-held-")
        self.addCleanup(shutil.rmtree, root, True)
        for _, name in held:
            K.write(root, "docs/" + name)
        K.write(root, "docs/plain")
        missed, first = collections.Counter(), []
        for rel in K.walk(root):
            if rel != "docs/plain":
                missed["walk"] += 1
                first.append(ascii(rel))
        with mock.patch.object(C, "ROOTS", {"file": [Path(root)]}):
            for _, name in held:
                try:
                    G.safe_read_bytes(os.path.join(root, "docs", name))
                except G.Refused as e:
                    if e.reason != FILE:
                        missed["safe_read_bytes, another reason"] += 1
                        first.append((ascii(name), e.reason))
                else:
                    missed["safe_read_bytes"] += 1
                    first.append(ascii(name))
            self.assertEqual(G.safe_read_bytes(os.path.join(root, "docs", "plain")), K.TEXT.encode())  # a control
        self.assertNoneMissed(missed, first, "%d files" % len(held))

    def test_a_plug_in_s_store_folder_or_file_entry_refuses_the_name_its_earlier_key_matched(self):
        # The shipped store folders and credential files are ASCII and compared as whole names: the fold finds every
        # name their earlier compare finds. A plug-in's non-ASCII entry is where the kept compare shows.
        pairs = ypogegrammeni_pairs()
        self.assertGreater(len(pairs), 0)
        entries = [e for e, _ in pairs]
        controls = [ascii(n) for _, n in pairs if G.refuse(BASE + n, is_dir=True) or G.refuse(BASE + n, is_dir=False)]
        self.assertEqual(controls, [], "refused without the entries")
        missed, first = collections.Counter(), []
        with extra_entries(store_dirs=entries):
            for _, name in pairs:
                for way, tail, is_dir in (("folder", "", True), ("parent", "/a.md", False)):
                    got = G.refuse(BASE + name + tail, is_dir=is_dir)
                    if got != "browser storage (%s)" % name:
                        missed["store folder", way] += 1
                        first.append((ascii(name + tail), got))
        with extra_entries(files=entries):
            for _, name in pairs:
                got = G.refuse(BASE + name, is_dir=False)
                if got != FILE:
                    missed["credential file", "file"] += 1
                    first.append((ascii(name), got))
        self.assertNoneMissed(missed, first, "%d names" % len(pairs))

    def test_a_path_only_the_casefolded_compare_puts_under_a_deny_list_path_is_refused(self):
        # A deny-list path holding a Greek letter with ypogegrammeni before a mark below (a plug-in's
        # CREDENTIAL_PATHS entry, or a home folder so named), and a path spelling that letter as its casefold does.
        pairs = ypogegrammeni_pairs()
        self.assertGreater(len(pairs), 0)
        root = K.mkdtemp("hf-nf-deny-")
        self.addCleanup(shutil.rmtree, root, True)
        for _, name in pairs:
            K.write(root, name + "/a.md")
        K.write(root, "plain/a.md")
        every = sorted([name + "/a.md" for _, name in pairs] + ["plain/a.md"])
        self.assertEqual(K.walk(root), every)                                           # a control
        deny = [os.path.join(root, e) for e, _ in pairs]
        missed, first = collections.Counter(), []
        with mock.patch.object(G, "CRED_PATHS", list(G.CRED_PATHS) + deny):
            for _, name in pairs:
                got = G.refuse(os.path.join(root, name, "a.md"), is_dir=False)
                if got != DENIED:
                    missed["refuse(), by name"] += 1
                    first.append((ascii(name), got))
            for rel in K.walk(root):
                if rel != "plain/a.md":
                    missed["walk"] += 1
                    first.append(ascii(rel))
            with mock.patch.object(C, "ROOTS", {"file": [Path(root)]}):
                for _, name in pairs:
                    try:
                        G.safe_read_bytes(os.path.join(root, name, "a.md"))
                    except G.Refused:
                        pass
                    else:
                        missed["safe_read_bytes"] += 1
                        first.append(ascii(name))
                self.assertEqual(G.safe_read_bytes(os.path.join(root, "plain", "a.md")), K.TEXT.encode())
        self.assertNoneMissed(missed, first, "%d paths" % len(pairs))

    def test_a_folder_only_an_entry_s_earlier_key_taken_twice_matches_is_skipped_everywhere(self):
        entries, folders = twice_taken()
        self.assertGreater(len(folders), 0)
        root = K.mkdtemp("hf-nf-twice-")
        self.addCleanup(shutil.rmtree, root, True)
        K.write(root, "docs/plain.md")
        links = []
        for i, folder in enumerate(folders):
            K.write(root, folder + "/x.md")
            links.append("docs/to_%04d.md" % i)
            os.symlink("../" + folder + "/x.md", os.path.join(root, links[-1]))
        files = [folder + "/x.md" for folder in folders]
        builtin = frozenset(F.BUILTIN_SKIP_DIRS)
        self.assertEqual(K.walk(root, skip_dirs=builtin), sorted(files + links + ["docs/plain.md"]))  # a control
        skip = set(builtin) | set(entries)
        walked = set(K.walk(root, skip_dirs=skip))
        missed, first = collections.Counter(), []
        with K._Rederive(self, root, skip=skip) as rederive:
            for folder, rel, link in zip(folders, files, links):
                for way, hit in (("walk, directly", rel in walked), ("walk, through a link", link in walked),
                                 ("rederive, directly", rederive(nfc(rel)) is not None),
                                 ("rederive, through a link", rederive(link) is not None)):
                    if hit:
                        missed[way] += 1
                        first.append((way, ascii(folder)))
            self.assertIsNotNone(rederive("docs/plain.md"))                             # a control
        self.assertNoneMissed(missed, first, "%d folders, %d entries" % (len(folders), len(entries)))
        self.assertEqual(walked, {"docs/plain.md"})

    def test_a_held_name_whose_extension_only_the_fold_reads_as_safe_is_refused(self):
        # A name the volume holds gets past the file-part rule for its extension only where the fold and its lower
        # case both read a document's, picture's, sound's or script's extension there.
        held = held_safe_class()
        self.assertGreater(len(held), 0)
        self.assertEqual({p for p, _ in held}, set(FILE_PARTS))                  # every part
        names = one_spelling(n for _, n in held)
        part, name = held[0]
        plain = "my" + part + "." + ext(G.folded(name))      # the same name in ASCII: read, as its extension says
        root = K.mkdtemp("hf-nf-ext-")
        self.addCleanup(shutil.rmtree, root, True)
        for n in names:
            K.write(root, "docs/" + n)
        K.write(root, "docs/plain.md")
        K.write(root, "ascii/" + plain)
        missed, first = collections.Counter(), []
        for _, n in held:
            for way, hit in (("the rule", G._meets(n, False)),
                             ("refuse(), by name", G.refuse(BASE + n, is_dir=False) == FILE)):
                if not hit:
                    missed[way] += 1
                    first.append((way, ascii(n)))
        for n in names:
            got = G.refuse(os.path.join(root, "docs", n), is_dir=False, on_disk=True)
            if got != FILE:
                missed["refuse(), on disk"] += 1
                first.append((ascii(n), got))
        walked = K.walk(root)
        for rel in walked:
            if rel not in ("docs/plain.md", "ascii/" + plain):
                missed["walk"] += 1
                first.append(ascii(rel))
        self.assertIn("docs/plain.md", walked)                                    # a control
        self.assertIn("ascii/" + plain, walked)                                   # a control
        with mock.patch.object(C, "ROOTS", {"file": [Path(root)]}):
            for n in names:
                try:
                    G.safe_read_bytes(os.path.join(root, "docs", n))
                except G.Refused as e:
                    if e.reason != FILE:
                        missed["safe_read_bytes, another reason"] += 1
                        first.append((ascii(n), e.reason))
                else:
                    missed["safe_read_bytes"] += 1
                    first.append(ascii(n))
            self.assertEqual(G.safe_read_bytes(os.path.join(root, "docs", "plain.md")), K.TEXT.encode())  # a control
        self.assertNoneMissed(missed, first, "%d names, %d on disk" % (len(held), len(names)))

    def test_a_path_only_the_casefolded_compare_puts_under_safari_s_folder_is_refused(self):
        # Safari's folder under a home folder holding a Greek letter with ypogegrammeni before a mark below, and a
        # path spelling that letter as its casefold does, which only the casefolded compare kept beside the fold
        # puts under that folder.
        pairs = ypogegrammeni_pairs()
        self.assertGreater(len(pairs), 0)
        item, allowed = "zz-item.db", sorted(G.S.SAFARI_ALLOWED)[0]
        self.assertNotIn(item, G.S.SAFARI_ALLOWED)
        root = K.mkdtemp("hf-nf-safari-")
        self.addCleanup(shutil.rmtree, root, True)
        missed, first = collections.Counter(), []
        for i, (entry, name) in enumerate(pairs):
            base = os.path.join(root, "%03d" % i)
            inside, other = name + "/Library/Safari/", name + "/Library/Other/"
            for rel in (inside + item, inside + allowed, other + item):
                K.write(base, rel)
            if i == 0:                                                            # a control: not refused unpatched
                self.assertEqual(K.walk(base), sorted([inside + item, inside + allowed, other + item]))
            with mock.patch.object(G, "SAFARI", os.path.join(base, entry, "Library", "Safari")), \
                    mock.patch.object(C, "ROOTS", {"file": [Path(base)]}):
                got = G.refuse(os.path.join(base, inside + item), is_dir=False)
                if got != SAFARI_ITEM:
                    missed["refuse(), by name"] += 1
                    first.append((ascii(name), got))
                walked = K.walk(base)
                if inside + item in walked:
                    missed["walk"] += 1
                    first.append(("walk", ascii(name)))
                self.assertIn(inside + allowed, walked)                           # a control
                self.assertIn(other + item, walked)                               # a control
                try:
                    G.safe_read_bytes(os.path.join(base, inside + item))
                except G.Refused as e:
                    if e.reason != SAFARI_ITEM:
                        missed["safe_read_bytes, another reason"] += 1
                        first.append((ascii(name), e.reason))
                else:
                    missed["safe_read_bytes"] += 1
                    first.append(("safe_read_bytes", ascii(name)))
                self.assertEqual(G.safe_read_bytes(os.path.join(base, other + item)), K.TEXT.encode())  # a control
        self.assertNoneMissed(missed, first, "%d paths" % len(pairs))

    def test_a_path_only_the_casefolded_compare_puts_in_the_store_copies_folder_is_refused(self):
        # The store copies' folder under a state folder holding such a letter (a state folder may be any path), and
        # a path spelling the letter as its casefold does.
        pairs = ypogegrammeni_pairs()
        self.assertGreater(len(pairs), 0)
        root = K.mkdtemp("hf-nf-stores-")
        self.addCleanup(shutil.rmtree, root, True)
        missed, first = collections.Counter(), []
        for i, (entry, name) in enumerate(pairs):
            base = os.path.join(root, "%03d" % i)
            inside, other = K.write(base, name + "/stores/a.md"), K.write(base, name + "/other/a.md")
            with mock.patch.object(C.P, "stores", Path(base, entry, "stores")), \
                    mock.patch.object(C, "ROOTS", {"file": [Path(base)]}):
                for way, hit in (("_in_stores", G._in_stores(inside)),
                                 ("refuse_deep", G.refuse_deep(inside) == STORE_COPY)):
                    if not hit:
                        missed[way] += 1
                        first.append((way, ascii(name)))
                try:
                    G.safe_read_bytes(inside)
                except G.Refused as e:
                    if e.reason != STORE_COPY:
                        missed["safe_read_bytes, another reason"] += 1
                        first.append((ascii(name), e.reason))
                else:
                    missed["safe_read_bytes"] += 1
                    first.append(("safe_read_bytes", ascii(name)))
                self.assertFalse(G._in_stores(other))                             # a control
                self.assertIsNone(G.refuse_deep(other))                           # a control
                self.assertEqual(G.safe_read_bytes(other), K.TEXT.encode())       # a control
        self.assertNoneMissed(missed, first, "%d paths" % len(pairs))

    def test_a_lookup_takes_the_entry_a_name_matches_by_casefold_where_its_fold_matches_another_name(self):
        # A folder holding a plug-in's store-folder entry (such a letter) and the name its casefold spells: a path
        # spelling that name in capitals matches the name by fold and both by casefold, and the volume's name for
        # it is the entry, which the store-folder rule meets.
        pairs = ypogegrammeni_pairs()
        self.assertGreater(len(pairs), 0)
        root = K.mkdtemp("hf-nf-look-")
        self.addCleanup(shutil.rmtree, root, True)
        cases = []
        for i, (entry, name) in enumerate(pairs):
            base = os.path.join(root, "%03d" % i)
            K.write(base, entry + "/a.md")
            K.write(base, name + "/a.md")
            cases.append((base, entry, name, name.upper()))
        # Controls: the volume holds the entry and the name as two names; the capitals fold as the name does and
        # casefold as the entry does; and without the entry nothing is refused.
        self.assertEqual([ascii(n) for b, e, n, _ in cases if sorted(os.listdir(b)) != sorted([e, n])], [])
        self.assertEqual([ascii(u) for _, e, n, u in cases
                          if G.folded(u) != G.folded(n) or u.casefold() != e.casefold() or u in (e, n)], [])
        self.assertEqual([ascii(u) for b, _, _, u in cases
                          if G.refuse(os.path.join(b, u, "a.md"), is_dir=False, on_disk=True)], [])
        missed, first = collections.Counter(), []
        with extra_entries(store_dirs=[e for e, _ in pairs]), mock.patch.object(C, "ROOTS", {"file": [Path(root)]}):
            for base, entry, _, upper in cases:
                want, path = "browser storage (%s)" % entry, os.path.join(base, upper, "a.md")
                got = G.refuse(path, is_dir=False, on_disk=True)
                if got != want:
                    missed["refuse(), on disk"] += 1
                    first.append((ascii(upper), got))
                try:
                    G.safe_read_bytes(path)
                except G.Refused as e:
                    if e.reason != want:
                        missed["safe_read_bytes, another reason"] += 1
                        first.append((ascii(upper), e.reason))
                else:
                    missed["safe_read_bytes"] += 1
                    first.append(("safe_read_bytes", ascii(upper)))
        self.assertNoneMissed(missed, first, "%d folders" % len(cases))
