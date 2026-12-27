"""_locations_checks.py: hayfind.locations, the rules that say which files are read and which places are left out.
test_s_locations (/usr/bin/python3) and test_v_locations (the venv) both run them, each on its own interpreter.

What they hold the module to:
  * TABLE below, one row per place: read or not and by which rule, and left out or not for conversations, Notes,
    Reminders and plug-ins;
  * an older profile (`roots`, `exclude.paths`) is judged as 0.1.6's own walk does: 2,000 random profiles with a fixed
    seed over 100 random trees, against what 0.1.6 read and named there (fixtures/locations-0.1.6.json, recorded from
    the tagged release by `--record`), and against this tree's files reader;
  * a profile with `locations` is judged as a plain second telling of the rules does (plain_read), and walks that begin
    at starts() reach exactly the files that are read, each once;
  * the move from the older form changes only what DIFFERENCES names, and the list in the older keys never makes 0.1.6
    read what the rows leave out;
  * spellings, missing places, files as rows, links, a home reached through a link, ids, bad profiles;
  * places that are replaced during a run, a disk that doesn't say what is there, files with several names.
Every name and path here is invented.

    python3 tests/_locations_checks.py --record SRC > tests/fixtures/locations-0.1.6.json    SRC: 0.1.6's src folder

stdlib only; runs on /usr/bin/python3 3.9 and the venv.
"""
from __future__ import annotations

import collections
import errno
import fnmatch
import hashlib
import json
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
import unicodedata
from pathlib import Path
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
FIXTURE = os.path.join(HERE, "fixtures", "locations-0.1.6.json")
DATA = "/System/Volumes/Data"
MARKER = ".hayfind-ignore"
SEED, TREES, PROFILES = 20261222, 100, 20

E_ACUTE, SHARP_S = chr(0xe9), chr(0xdf)
CAFE, CAFE_NFD = "Caf" + E_ACUTE, "Cafe" + chr(0x301)
NAMES = ["Docs", "docs", "Work", "WORK", "Shared", "Shared-private", CAFE, CAFE_NFD, "Stra%se" % SHARP_S, "STRASSE",
         "Notes.app", "Pics.photoslibrary", ".hidden", "node_modules", "a b", "x"]
FILES = ["a.txt", "b.md", "Read.TXT", "c.txt", "Disk.dmg.txt", ".dot.txt", "na%sve.txt" % chr(0xef), "img.png"]
PATTERNS = ["*.md", "DISK*", "x", "*.TXT", "n?" + chr(0xef) + "ve*", "Work"]


class Tree(object):
    """A random tree of invented folders, files, links and now and then a marker file, the same for one `rng` state."""

    def __init__(self, base, rng):
        shutil.rmtree(base, ignore_errors=True)
        os.makedirs(base)
        self.base, self.rng, self.dirs, self.files, self.links = base, rng, [base], [], []
        for _ in range(rng.randint(6, 16)):
            d = rng.choice(self.dirs)
            if d.count("/") - base.count("/") >= 4:
                continue
            p = os.path.join(d, rng.choice(NAMES))
            try:
                os.mkdir(p)
            except OSError:
                continue
            self.dirs.append(p)
        for d in self.dirs:
            for _ in range(rng.randint(0, 3)):
                p = os.path.join(d, rng.choice(FILES))
                if not os.path.lexists(p):
                    Path(p).write_text("invented words")
                    self.files.append(p)
        for _ in range(rng.randint(0, 3)):
            n = os.path.join(rng.choice(self.dirs), rng.choice(["Link", "ln.txt", "Alias", "ln2.md"]))
            t = rng.choice(self.dirs[1:] + self.files or [base])
            if not os.path.lexists(n):
                os.symlink(t, n)
                self.links.append(n)
        if rng.random() < 0.3:
            Path(rng.choice(self.dirs), MARKER).write_text("")

    def spell(self, p):
        """`p` written another way that names the same place."""
        r = self.rng.random()
        if r < 0.45:
            return p
        if r < 0.60:
            return self.base + p[len(self.base):].swapcase()
        if r < 0.70:
            return unicodedata.normalize("NFD", p)
        if r < 0.80:
            return DATA + p
        if r < 0.87:
            return p + "/"
        for ln in self.links:
            t = os.path.realpath(ln)
            if os.path.isdir(t) and (p == t or p.startswith(t + "/")):
                return ln + p[len(t):]
        return p

    def listed(self):
        """(path as listed, is a link) of every file and link below the base."""
        for d, ds, fs in os.walk(self.base):
            for n in sorted(fs + ds):
                p = os.path.join(d, n)
                if os.path.islink(p) or n in fs:
                    yield p, os.path.islink(p)


def old_profiles(base, seed, trees, profiles):
    """(case, tree, roots, exclude, dir names): random profiles in the older form over random trees."""
    for t in range(trees):
        rng = random.Random("%s-%d" % (seed, t))
        tree = Tree(base, rng)
        for i in range(profiles):
            roots = [tree.spell(rng.choice(tree.dirs)) for _ in range(rng.randint(1, 4))]
            out = [tree.spell(rng.choice(tree.dirs[1:] + tree.files or tree.dirs)) for _ in range(rng.randint(0, 3))]
            yield (t, i), tree, roots, out, rng.choice([(), (), ("Work",), ("STRASSE", "x")])


def walked(roots, out, dir_names):
    """The names of every file this package's files reader takes under an older profile, by its own walk."""
    from hayfind import collect, common as C, config, guard
    from hayfind.readers import files
    s = {"roots": [config.expand(r) for r in roots], "exclude.paths": [config.expand(e) for e in out],
         "exclude.marker_file": MARKER, "exclude.dir_names": list(dir_names)}
    paths = tuple(Path(r) for r in s["roots"])
    with mock.patch.dict(C.SETTINGS, s), mock.patch.object(C, "ROOT_PATHS", paths), \
            mock.patch.object(C, "FIRST_ROOT", paths[0]), mock.patch.object(C, "log_event", lambda *a, **k: None), \
            mock.patch.object(files, "SKIP_DIRS", set(files.BUILTIN_SKIP_DIRS) | set(dir_names)):
        guard._KEPT.clear()
        ctx = collect.CollectCtx(full=True, known={}, stats=collections.Counter(), staging=C.P.staging)
        ctx.excluded = set()
        got = sorted({rel for rel, _p, _st, _to in files._candidates(ctx)})
        guard._KEPT.clear()
        return got


def digest(names, base):
    """Six letters for a list of names, wherever the tree lies."""
    said = "\n".join(sorted(n.replace(base, "~") for n in names))
    return hashlib.sha256(said.encode("utf-8", "surrogatepass")).hexdigest()[:6]


def record():
    base = os.path.realpath(tempfile.mkdtemp(prefix="hf-loc-", dir="/tmp"))
    rows, read = collections.OrderedDict(), 0
    try:
        for (t, _i), _tree, roots, out, dn in old_profiles(base, SEED, TREES, PROFILES):
            names = walked(roots, out, dn)
            read += len(names)
            rows[t] = rows.get(t, "") + digest(names, base)
    finally:
        shutil.rmtree(base, ignore_errors=True)
    print(json.dumps({"from": "0.1.6", "seed": SEED, "profiles": PROFILES, "documents": read,
                      "trees": list(rows.values())}, indent=0))


if __name__ == "__main__" and sys.argv[1:2] == ["--record"]:
    _home = tempfile.mkdtemp(prefix="hf-loc-home-", dir="/tmp")
    os.environ.update(HOME=_home, HAYFIND_HOME=_home + "/.hayfind", HAYFIND_PROFILE=_home + "/profile.json",
                      HAYFIND_FAKE_MODELS="1", HAYFIND_PROJECTS=_home + "/projects")
    os.mkdir(_home + "/.hayfind")
    Path(_home, "profile.json").write_text('{"contract": "profile", "contract_version": 1}')
    sys.path.insert(0, os.path.abspath(sys.argv[2]))
    record()
    shutil.rmtree(_home, ignore_errors=True)
    raise SystemExit(0)

from _harness import is_temp, require_temp_home   # noqa: E402

require_temp_home("_locations_checks")

from hayfind import guard, locations as L   # noqa: E402
from hayfind.readers import files as F   # noqa: E402

if not is_temp(guard.HOME_DIR):
    raise SystemExit("_locations_checks refuses to run with the guard's home %s outside the temp folders: "
                     "give HOME a temp folder" % guard.HOME_DIR)

HOME = os.path.realpath(guard.HOME_DIR)
nfc = guard.C.nfc


def profile(rows=None, naming=None, patterns=(), **keys):
    """The settings() of a profile: with `rows`, one of version 2."""
    p = {"contract_version": 1, "exclude.marker_file": MARKER, "exclude.dir_names": []}
    if rows is not None:
        p.update({"contract_version": 2, "locations": rows, "id_roots": naming, "exclude.patterns": list(patterns)})
        if naming is None:
            p["id_roots"] = [r["path"] for r in rows if isinstance(r, dict) and r.get("index")][:1]
    p.update({k.replace("__", "."): v for k, v in keys.items()})
    return L.settings(p.get, {"HOME": guard.HOME_DIR, "HAYFIND_HOME": guard.HOME_DIR + "/.hayfind"})


def rules(rows=None, *a, **k):
    disk = k.pop("disk", True)
    return L.Rules(profile(rows, *a, **k), disk=disk)


def yes(path, *skip):
    return dict({"path": path, "index": True}, **({"skip": list(skip)} if skip else {}))


def no(path):
    return {"path": path, "index": False}


# The rules as a table a person can read. The profile (under the test's home folder):
ROWS = [yes("~"),                                       # everything of the home folder is read,
        no("~/Docs/Old"),                               #   but not Old,
        yes("~/Docs/Old/Keep"),                         #   except Keep in it,
        no("~/Docs/Old/Keep/In"),                       #   but not In in that;
        no("~/Docs/loose.txt"),                         # a file left out
        yes("~/Docs/node_modules/kit"),                 # a tool folder's folder, by its own row
        yes("~/Docs/.plans"),                           # a hidden folder, by its own row
        yes("~/Library/Mobile Documents/com~apple~CloudDocs", "*.log"),    # iCloud Drive, without logs
        {"path": "~/Docs/Logs", "skip": ["old*"]},      # a pattern of its own; read or not as the row above says
        yes("~/Docs/Twice"), no("~/DOCS/twice"),        # two rows for one place
        no("~/Mail"),
        yes("~/Mail/Marked/In"),                        # below a marker file
        yes("~/.ssh/notes")]                            # inside a place that is never read
EVERYWHERE = ["*.dmg"]
D, LIB = "~/Docs/", "~/Library/"
CLOUD = LIB + "Mobile Documents/com~apple~CloudDocs/"

TABLE = [
    # place                              read?  decided by        the row that decided     apps: left out?
    ("~/a.txt",                          True,  L.INDEXED,        "~",                     False),
    (D + "b.txt",                        True,  L.INDEXED,        "~",                     False),
    (D + "Old/c.txt",                    False, L.LEFT_OUT,       "~/Docs/Old",            True),
    (D + "Old/Keep/d.txt",               True,  L.INDEXED,        "~/Docs/Old/Keep",       False),
    (D + "Old/Keep/In/e.txt",            False, L.LEFT_OUT,       "~/Docs/Old/Keep/In",    True),
    (D + "Older/f.txt",                  True,  L.INDEXED,        "~",                     False),
    (D + "loose.txt",                    False, L.LEFT_OUT,       "~/Docs/loose.txt",      True),
    (D + "node_modules/g.txt",           False, L.TOOL_FOLDER,    "~",                     False),
    (D + "node_modules/kit/h.txt",       True,  L.INDEXED,        "~/Docs/node_modules/kit", False),
    (D + ".plans/i.txt",                 True,  L.INDEXED,        "~/Docs/.plans",         False),
    (D + ".plans/.in/j.txt",             False, L.HIDDEN,         "~/Docs/.plans",         False),
    (D + ".other/k.txt",                 False, L.HIDDEN,         "~",                     False),
    (D + ".k.txt",                       False, L.HIDDEN,         "~",                     False),
    (D + "Drafts/l.txt",                 False, L.DIR_NAME,       "~",                     False),
    (D + "Disk.DMG",                     False, L.PATTERN,        None,                    False),
    (D + "Box.dmg/m.txt",                False, L.PATTERN,        None,                    False),
    (D + "Logs/n.txt",                   True,  L.INDEXED,        "~",                     False),
    (D + "Logs/Old times.txt",           False, L.PATTERN,        "~/Docs/Logs",           False),
    (D + "Old times.txt",                True,  L.INDEXED,        "~",                     False),
    (D + "Tool.app/o.txt",               False, L.DEFAULT_SKIP,   "~",                     False),
    (LIB + "p.txt",                      False, L.DEFAULT_SKIP,   "~",                     False),
    (CLOUD + "q.txt",                    True,  L.INDEXED,        CLOUD[:-1],              False),
    (CLOUD + "r.LOG",                    False, L.PATTERN,        CLOUD[:-1],              False),
    (D + "Twice/s.txt",                  False, L.LEFT_OUT,       "~/DOCS/twice",          True),
    ("~/Mail/t.txt",                     False, L.LEFT_OUT,       "~/Mail",                True),
    ("~/Mail/Marked/u.txt",              False, L.MARKER,         "~/Mail",                True),
    ("~/Mail/Marked/In/v.txt",           False, L.MARKER,         "~/Mail/Marked/In",      True),
    ("~/Marked/w.txt",                   False, L.MARKER,         "~",                     True),
    ("~/.ssh/x.txt",                     False, L.DENIED,         "~",                     True),
    ("~/.ssh/notes/y.txt",               False, L.DENIED,         "~",                     True),
    ("~/.hayfind/z.txt",                 False, L.OWN_FOLDER,     "~",                     False),
    ("/tmp/elsewhere/none.txt",          False, L.NO_ROW,         None,                    False),
]


# ------------------------------------------------------------------ the rules told a second time, plainly

def fold(p):
    return guard.folded(p[len(DATA):] if p.lower().startswith(DATA.lower()) else p)


def same(a, b):
    try:
        return os.path.samestat(os.stat(a), os.stat(b))
    except OSError:
        return fold(os.path.realpath(a)) == fold(os.path.realpath(b))


def ups(p):
    while True:
        yield p
        if p == "/":
            return
        p = os.path.dirname(p)


def plain_judge(p, rows, patterns, dir_names):
    """(read?, the outermost indexed row's place) of the listed path `p`, as if it were no link."""
    if any(os.path.lexists(os.path.join(d, MARKER)) for d in ups(os.path.dirname(p))):
        return False, None
    at = [[r for r in rows if (r["path"], d) in SAME] for d in ups(p)]
    ds = list(ups(p))
    index = [False if any(r.get("index") is False for r in g) else True if any(r.get("index") for r in g) else None
             for g in at]
    outer = max([i for i, x in enumerate(index) if x] or [-1])
    first = next((i for i, x in enumerate(index) if x is not None), None)
    if first is None or not index[first]:
        return False, None if outer < 0 else ds[outer]
    for i in range(first):                               # every name below the closest row
        n = nfc(os.path.basename(ds[i]))
        if n.startswith("."):
            return False, ds[outer]
        if i and (guard.folded(n) in {guard.folded(x) for x in list(F.BUILTIN_SKIP_DIRS) + list(dir_names)}
                  or n.endswith((".app", ".photoslibrary"))):
            return False, ds[outer]
        globs = list(patterns) + [x for g in at[i + 1:] for r in g for x in r.get("skip", ())]
        if any(fnmatch.fnmatchcase(guard.folded(n), guard.folded(x)) for x in globs):
            return False, ds[outer]
    return True, ds[outer]


def plain_read(p, link, rows, patterns, dir_names):
    ok, outer = plain_judge(p, rows, patterns, dir_names)
    if not ok or not link:
        return ok
    to = os.path.realpath(p)
    if not os.path.isfile(to):
        return False
    to = stored(to)
    ok, other = plain_judge(to, rows, patterns, dir_names)
    return ok and other == outer


def stored(p):
    """`p` as its folders list it."""
    if p == "/":
        return p
    up = stored(os.path.dirname(p))
    try:
        names = os.listdir(up)
    except OSError:
        names = []
    name = os.path.basename(p)
    return next((os.path.join(up, n) for n in names if n == name or fold(n) == fold(name)),
                os.path.join(up, name))


SAME = set()                                             # (a row's path, a listed path) that are one place


# ------------------------------------------------------------------ the checks

class LocationsChecks(object):
    maxDiff = None

    def setUp(self):
        self.base = os.path.realpath(tempfile.mkdtemp(prefix="hf-loc-", dir="/tmp"))
        self.addCleanup(shutil.rmtree, self.base, True)

    def make(self, *paths):
        """Files with invented words, "~/" in the test's home (removed after), else in the test's folder."""
        for p in paths:
            q = Path(HOME + p[1:] if p.startswith("~") else os.path.join(self.base, p))
            if p.startswith("~"):
                top = Path(HOME, q.relative_to(HOME).parts[0])
                if not top.exists():
                    self.addCleanup(lambda t=top: shutil.rmtree(str(t), True) if t.is_dir() else t.unlink())
            q.parent.mkdir(parents=True, exist_ok=True)
            q.write_text("invented words")

    def at(self, p):
        return os.path.join(self.base, p) if p else self.base

    def reads(self, r, *paths):
        return [p for p in paths if r.read(self.at(p)).yes]

    def refusal(self, **keys):
        with self.assertRaises(L.LocationsError) as e:
            profile(**keys)
        return e.exception

    # ---- the table

    def table(self, r, written):
        for p, reads, rule, row, out in TABLE:
            p = HOME + p[1:] if p.startswith("~") else p
            if written is not None:
                p = written(p)
            with self.subTest(place=p):
                a, b = r.read(p), r.left_out(p)
                self.assertEqual((a.yes, a.rule), (reads, rule), a)
                named = a.row if a.rule not in (L.HIDDEN, L.TOOL_FOLDER, L.DIR_NAME, L.DEFAULT_SKIP) else a.other
                self.assertEqual(named.written if named else None, row, a)
                self.assertEqual(b.yes, out, b)

    def tabled(self):
        self.make(*[p for p, _a, _b, _c, _d in TABLE if p.startswith("~") and not p.startswith("~/.hayfind")])
        self.make("~/Mail/Marked/" + MARKER, "~/Marked/" + MARKER)
        return profile(ROWS, None, EVERYWHERE, exclude__dir_names=["drafts"])

    def test_the_table(self):
        s = self.tabled()
        self.table(L.Rules(s), None)

    def test_the_table_in_other_spellings(self):
        s = self.tabled()
        os.symlink(HOME, self.at("house"))
        for written in (lambda p: unicodedata.normalize("NFD", p), lambda p: DATA + p if p.startswith(HOME) else p,
                        lambda p: p + "/", lambda p: self.at("house") + p[len(HOME):] if p.startswith(HOME) else p,
                        lambda p: HOME + p[len(HOME):].swapcase() if p.startswith(HOME) else p):
            self.table(L.Rules(s), written)

    def test_rows_in_other_spellings(self):
        self.tabled()
        os.symlink(HOME, self.at("house"))
        for written in (lambda p: self.at("house") + p, lambda p: DATA + HOME + p, lambda p: HOME + p.swapcase()):
            rows = [dict(r, path=written(r["path"][1:])) for r in ROWS]
            r = rules(rows, None, EVERYWHERE, exclude__dir_names=["drafts"])
            for p, reads, rule, _row, out in TABLE:
                p = HOME + p[1:] if p.startswith("~") else p
                a = r.read(p)
                self.assertEqual((p, a.yes, a.rule, r.left_out(p).yes), (p, reads, rule, out), a)

    def test_the_table_without_the_disk(self):
        """By rows and names alone: the same answers, but a marker file isn't seen; nothing is there to be asked."""
        s, seen = profile(ROWS, None, EVERYWHERE, exclude__dir_names=["drafts"]), []
        r = L.Rules(s, disk=False)
        real = os.lstat

        def lstat(p, *a, **k):
            seen.append(str(p))
            return real(p, *a, **k)
        with mock.patch.object(os, "lstat", lstat), mock.patch.object(os, "open", side_effect=AssertionError):
            for p, reads, rule, _row, _out in TABLE:
                p = guard.HOME_DIR + p[1:] if p.startswith("~") else p
                a = r.read(p)
                if rule != L.MARKER:
                    self.assertEqual((p, a.yes, a.rule), (p, reads, rule), a)
        self.assertEqual([p for p in seen if "/Docs" in p or "/Mail" in p], [])

    def test_an_answer_is_no_truth_value(self):
        a, b = [rules([yes(self.base)]).read(self.at("a.txt")) for _ in range(2)]
        for use in (lambda: bool(a), lambda: a == True, lambda: a != False, lambda: a == b,   # noqa: E712
                    lambda: a != b,
                    lambda: a in (True,), lambda: [a].count(True), lambda: {True: 1}.get(a), lambda: {a},
                    lambda: a == None):                  # noqa: E711
            with self.assertRaises(TypeError):
                use()
        self.assertIsNotNone(a)                          # no code can catch this one: the docstring says so

    # ---- against 0.1.6

    def test_older_profiles_are_judged_as_0_1_6_does(self):
        with open(FIXTURE, encoding="utf-8") as f:
            kept = json.load(f)
        self.assertEqual((kept["seed"], kept["profiles"], len(kept["trees"])), (SEED, PROFILES, TREES))
        read, wrong = 0, []
        for (t, i), tree, roots, out, dn in old_profiles(self.base, SEED, TREES, PROFILES):
            r = rules(roots=roots, exclude__paths=out, exclude__dir_names=dn)
            got = sorted({n for p, _l in tree.listed() if F._want(os.path.basename(p)) for n in r.ids(p)})
            read += len(got)
            if digest(got, self.base) != kept["trees"][t][6 * i:6 * i + 6]:
                wrong.append((t, i, roots, out, dn, got))
            for p, _l in tree.listed() if i % 10 == 0 else ():       # yes with a name, no without one
                self.assertEqual(r.read(p).yes, bool(r.ids(p)), p)
        self.assertEqual(wrong[:3], [], "%d of %d" % (len(wrong), TREES * PROFILES))
        self.assertEqual(read, kept["documents"])

    def test_older_profiles_are_judged_as_this_trees_reader_does(self):
        for _c, tree, roots, out, dn in old_profiles(self.base, "walk", 25, 10):
            r = rules(roots=roots, exclude__paths=out, exclude__dir_names=dn)
            got = sorted({n for p, _l in tree.listed() if F._want(os.path.basename(p)) for n in r.ids(p)})
            self.assertEqual(got, walked(roots, out, dn), (roots, out, dn))

    # ---- random rows

    def random_rows(self, tree, rng, patterns=True):
        rows = []
        for _ in range(rng.randint(1, 6)):
            p = rng.choice(tree.dirs + tree.dirs + tree.files or tree.dirs)
            p = os.path.join(p, "gone") if rng.random() < 0.1 else p
            row = {"path": tree.spell(p)}
            if rng.random() < 0.9:
                row["index"] = rng.random() < 0.6 and not os.path.isfile(p)
            if patterns and rng.random() < 0.3:
                row["skip"] = [rng.choice(PATTERNS)]
            rows.append(row)
        return rows

    def random_cases(self, seed, trees, per, patterns=True):
        for t in range(trees):
            rng = random.Random("%s-%d" % (seed, t))
            tree = Tree(self.base, rng)
            listed = [(p, ln) for p, ln in tree.listed()]
            for _ in range(per):
                rows = self.random_rows(tree, rng, patterns)
                everywhere = [rng.choice(PATTERNS)] if patterns and rng.random() < 0.2 else []
                naming = [tree.spell(rng.choice(tree.dirs)) for _ in range(rng.randint(1, 3))]
                dn = rng.choice([(), ("Work",)])
                yield tree, listed, rows, everywhere, naming, dn

    def test_rows_are_judged_as_a_plain_second_telling_does(self, seed="rows", trees=40, per=15):
        n = 0
        for tree, listed, rows, everywhere, naming, dn in self.random_cases(seed, trees, per):
            r = rules(rows, naming, everywhere, exclude__dir_names=dn)
            places = {d for p, _l in listed for d in ups(p)} | {d for p, ln in listed if ln
                                                                for d in ups(stored(os.path.realpath(p)))}
            SAME.clear()
            SAME.update((w["path"], d) for w in rows for d in places if same(w["path"], d))
            for p, ln in listed:
                a = r.read(p)
                self.assertEqual(a.yes, plain_read(p, ln, rows, everywhere, dn), (p, a, rows, everywhere, dn))
                n += a.yes
        self.assertGreater(n, trees * per)               # and it did read something

    def test_walks_from_the_starts_reach_what_is_read_once(self, seed="walks", trees=25, per=15):
        for tree, listed, rows, everywhere, naming, dn in self.random_cases(seed, trees, per):
            r, met = rules(rows, naming, everywhere, exclude__dir_names=dn), collections.Counter()
            for start in r.starts():
                todo = [] if start.missing else [r.place(start.real)]
                while todo:
                    d = todo.pop()
                    for n in os.listdir(d.real):
                        c = r.child(d, n)
                        a = r.read(c)
                        self.assertEqual((a.yes, a.rule), (r.read(c.real).yes, r.read(c.real).rule), c.real)
                        if a.yes and c.kind == "dir":
                            todo.append(c)
                        elif a.yes:
                            met[c.raw] += 1
            read = [p for p, _l in listed if r.read(p).yes]
            self.assertEqual(met, collections.Counter(read), (rows, everywhere, dn))
            self.assertEqual(len({r.id(p) for p in read}), len(read), (rows, naming))

    # ---- the move, and the way back

    # What the move may change; difference() names every file of it, and the move shows them before it asks. A folder
    # listed in two spellings loses one of its two names. 0.1.6 passes by a folder that lies in one listed before it,
    # also when that one never gets there (a hidden folder on the way, a link, a place left out): it's read by its own
    # row now, and names what lies in it. A link is judged by where it leads, whatever the form of its name.
    DIFFERENCES = ("one of two names goes", "a link", "a folder 0.1.6 passed by is read",
                   "a folder 0.1.6 passed by names it", "a folder left out by the link to it counts")

    def moved_kind(self, c, link, s, m):
        real = [nfc(os.path.realpath(r)) for r in s.roots]
        passed = [r for i, r in enumerate(s.roots) if any(
            guard._under(r, s.roots[j]) or guard._under(real[i], real[j]) for j in range(i))]
        if set(c.new_names) < set(c.old_names) and c.new_names:
            return self.DIFFERENCES[0]
        if link:
            return self.DIFFERENCES[1]
        if c.after.yes and not c.before.yes and c.after.row.path in passed:
            return self.DIFFERENCES[2]
        if c.after.yes and c.before.yes and any(n.startswith(r + "/") for n in c.new_names for r in passed):
            return self.DIFFERENCES[3]
        if c.after.yes and any(guard._under(nfc(os.path.realpath(c.path)), nfc(os.path.realpath(r)))
                               for r, _out in m.inside):     # a root typed through a link in a left-out place, whose
                                                             # files 0.1.6 kept from the roots after it
            return self.DIFFERENCES[4]
        return "read before: %s, after: %s, names %s -> %s" % (c.before, c.after, c.old_names, c.new_names)

    def test_the_move_changes_only_what_it_names(self, seed="move", trees=40, per=15):
        kinds = collections.Counter()
        for _c, tree, roots, out, dn in old_profiles(self.base, seed, trees, per):
            s = profile(roots=roots, exclude__paths=out, exclude__dir_names=dn)
            m = L.moved(s)
            with mock.patch.object(L, "DEFAULT_FOLDER_NAMES", ()):      # 0.1.6 has no default skips
                new = L.Rules(m.settings)
                listed = {p: ln for p, ln in tree.listed()}
                for c in L.difference(L.Rules(s), new, listed):
                    k = self.moved_kind(c, listed[c.path], s, m)
                    kinds[k] += 1
                    self.assertIn(k, self.DIFFERENCES, (c.path, roots, out, dn, m))
        return kinds

    def test_the_older_keys_never_read_what_is_left_out(self, seed="back", trees=25, per=15):
        some = 0
        for tree, listed, rows, _e, naming, dn in self.random_cases(seed, trees, per, patterns=False):
            with mock.patch.object(L, "DEFAULT_FOLDER_NAMES", ()):
                s = profile(rows, naming, exclude__dir_names=dn)
                keys, r = L.old_keys(s).keys, L.Rules(s)
                old = rules(exclude__dir_names=dn, roots=keys["roots"], exclude__paths=keys["exclude.paths"])
                for p, _l in listed:
                    if old.read(p).yes:
                        some += 1
                        self.assertTrue(r.read(p).yes, (p, rows, naming, keys, r.read(p)))
        self.assertGreater(some, trees * per)

    def test_the_older_keys(self):
        self.make("Docs/a.txt", "Docs/Old/b.txt", "New/c.txt", "Gone/d.txt")
        d, new, gone = self.at("Docs"), self.at("New"), self.at("Gone")
        s = profile([yes(d), no(d + "/Old"), yes(d + "/Old/Keep"), yes(new)], [gone, d])
        self.assertEqual(L.old_keys(s), ({"roots": [gone, d, new], "exclude.paths": [d + "/Old", gone]},
                                         {"roots": [gone], "exclude.paths": [gone]}))
        s = profile([yes(d), no(d + "/Old")], [d, gone])         # not the first: no other name hangs on it
        self.assertEqual(L.old_keys(s), ({"roots": [d], "exclude.paths": [d + "/Old"]}, {}))
        s = profile(roots=[d, new], exclude__paths=[gone])
        self.assertEqual(L.old_keys(s), ({"roots": [d, new], "exclude.paths": [gone]}, {}))
        skips = [guard.HOME_DIR + "/Library", guard.HOME_DIR + "/Applications"]
        home = L.old_keys(profile([yes("~")]))
        self.assertEqual(home, ({"roots": [guard.HOME_DIR], "exclude.paths": skips}, {"exclude.paths": skips}))
        home = L.old_keys(profile([yes("~"), yes("~/Library")]))
        self.assertEqual(home.keys["exclude.paths"], skips[1:])

    def switches(self, *rows, **on):
        """(the switches old_keys() sets, whether both are among those set for 0.1.6 only)."""
        keys, only = L.old_keys(profile(list(rows), ["~"], **{"sources__" + k: v for k, v in on.items()}))
        said = {k: v for k, v in keys.items() if k.startswith("sources.")}
        self.assertEqual(said, {k: v for k, v in only.items() if k.startswith("sources.")})
        self.assertEqual(set(said.values()) - {False}, set())
        return sorted(k[8:] for k in said)

    def test_going_back_turns_an_app_off_that_a_default_skip_would_take(self):
        from hayfind import common
        notes, reminders = HOME + "/Library/Group Containers/n/NoteStore.sqlite", HOME + "/Library/Group Containers/r"
        self.make("~/Library/Group Containers/n/NoteStore.sqlite", "~/Library/Group Containers/r/Data-1.sqlite",
                  "~/D/a.txt")
        both = dict(apple_notes=True, apple_reminders=True)
        with mock.patch.object(common, "NOTES_DB", Path(notes)), mock.patch.object(common, "REM_DIR", Path(reminders)):
            self.assertEqual(L.store_places(), (("note", notes), ("reminder", reminders)))
            self.assertEqual(self.switches(yes("~"), **both), ["apple_notes", "apple_reminders"])
            self.assertEqual(self.switches(yes("~"), apple_notes=True), ["apple_notes"])     # the other is off already
            self.assertEqual(self.switches(yes("~"), apple_notes=True, apple_reminders=False), ["apple_notes"])
            self.assertEqual(self.switches(yes("~")), [])
            self.assertEqual(self.switches(yes("~"), note=False, reminders=False, **both), [])   # off by another name
            self.assertEqual(self.switches(yes("~"), no("~/Library"), **both), [])               # the person's own row
            self.assertEqual(self.switches(yes("~"), no(notes), **both), ["apple_reminders"])
            self.assertEqual(self.switches(yes("~"), yes("~/Library"), **both), [])              # no skip is written
            self.assertEqual(self.switches(yes("~/D"), **both), [])                              # ~ only names now
            self.assertEqual(self.switches(yes("~"), no("~/Library"), yes(notes[:-17]), **both), ["apple_notes"])
            self.make("~/Library/" + MARKER)
            self.addCleanup(os.unlink, os.path.join(HOME, "Library", MARKER))        # before make() takes the rest
            self.assertEqual(self.switches(yes("~"), **both), [])                                # 0.1.6 sees the marker

    def test_going_back_after_a_folder_was_narrowed_keeps_what_is_indexed(self):
        """An exclusion for the folder that only names now would have 0.1.6 delete what is still indexed in it."""
        self.make("Docs/Work/a.txt", "Docs/Work/In/b.txt", "Docs/Private/c.txt", "Vol/Priv/d.txt")
        docs, work, priv = self.at("Docs"), self.at("Docs/Work"), self.at("Vol/Priv")
        files = ("Docs/Work/a.txt", "Docs/Work/In/b.txt", "Docs/Private/c.txt", "Vol/Priv/d.txt")
        for naming in ([docs], [docs, priv], [priv, docs]):
            s = profile([yes(work), no(work + "/In")], naming)
            keys = L.old_keys(s).keys
            old = rules(roots=keys["roots"], exclude__paths=keys["exclude.paths"])
            self.assertEqual(self.reads(old, *files), ["Docs/Work/a.txt"], naming)
            self.assertFalse(old.left_out(docs).yes)                 # nor the conversations in it
        # a folder without a row stays unread also when its marker file goes, or it can be looked at again, later on
        s = profile([yes(docs)], [docs, priv])
        self.make("Vol/Priv/" + MARKER)
        self.assertEqual(L.old_keys(s).keys["roots"], [docs])
        os.unlink(priv + "/" + MARKER)
        with self.failing("Vol/Priv"):
            self.assertEqual(L.old_keys(s).keys["roots"], [docs])
        with self.failing("Docs"):                               # it has a row: it stays, and so do its documents
            self.assertEqual(L.old_keys(s).keys, {"roots": [docs], "exclude.paths": []})
        s = profile([yes(docs), yes(priv)], [docs, priv])        # and names its files first, as before
        with self.failing("Docs"):
            self.assertEqual(L.old_keys(s).keys["roots"], [docs, priv])
        self.make("Docs/" + MARKER)
        self.assertEqual(L.old_keys(s).keys["roots"], [docs, priv])

    def test_going_back_keeps_conversations_and_a_plug_ins_documents(self):
        """0.1.6 deletes what lies in an exclusion, also a conversation whose transcript is gone."""
        from hayfind import common
        self.make("~/.claude/projects/p/a.jsonl", "~/Library/x", "~/Plug/x", "New/b.txt", "Away/p/a.jsonl")
        new, chats, plug = self.at("New"), HOME + "/.claude/projects", HOME + "/Plug"
        home = guard.HOME_DIR                                    # as ~ is written out

        def back(rows, naming=("~",), places=None, **more):
            with mock.patch.object(common, "ROOTS", {"file": [HOME], **(places or {"convo": [chats]})}):
                keys, only = L.old_keys(profile(rows, list(naming), **more))
            off = keys.pop("sources.claude_transcripts", None)
            self.assertEqual(off, only.get("sources.claude_transcripts"))
            return keys["roots"], keys["exclude.paths"], off

        gone = ([new], [], None)                                 # the first folder drops out, without an exclusion
        self.assertEqual(back([yes(new)]), gone)
        self.assertEqual(back([yes(new)], places={"walker": [plug]}), gone)
        self.assertEqual(back([yes(new)], [chats + "/p"]), gone)                     # inside the conversations' folder
        self.assertEqual(back([]), ([], [], None))
        os.symlink(self.at("Away"), HOME + "/chats")
        self.assertEqual(back([yes(new)], places={"convo": [HOME + "/chats"]}), gone)        # 0.1.6 goes by both paths
        # nothing of theirs is lost: it stays, and the names hang on it
        stays = ([home, new], [home], None)
        self.assertEqual(back([yes(new)], places={"convo": [self.at("Away")]}), stays)
        self.assertEqual(back([yes(new)], places={"note": [HOME + "/Library"]}), stays)      # has its switch
        self.assertEqual(back([yes(new), no("~")]), stays)                                   # the person's own row
        self.assertEqual(back([yes(new), no("~/.claude")]), ([home, new], [home + "/.claude", home], None))
        self.assertEqual(back([yes(new), no("~"), yes(chats + "/p")]), ([new, chats + "/p"], [home], False))
        # a default skip holds them
        skips = [home + "/Library", home + "/Applications"]
        kept = {"convo": [HOME + "/Library/chats"]}
        self.assertEqual(back([yes("~")], places=kept), ([home], skips, False))
        self.assertEqual(back([yes("~")]), ([home], skips, None))
        self.assertEqual(back([yes("~")], places=kept, sources__chats=False), ([home], skips, None))
        self.assertEqual(back([yes("~"), no("~/Library")], places=kept)[2], None)

    def test_going_back_keeps_a_forgotten_file_forgotten(self):
        """0.1.6 knows it by its name, and gets new names where the first folder drops out."""
        self.make("Docs/Work/a.txt", "Docs/Work/b.txt", "Docs/c.txt", "New/d.txt")
        docs, work, new = self.at("Docs"), self.at("Docs/Work"), self.at("New")
        s = profile([yes(work), yes(new)], [docs])
        forgotten = [L.Rules(s).ids(work + "/a.txt")[0], "c.txt", new + "/d.txt"]
        self.assertEqual(forgotten[0], "Work/a.txt")
        got = L.old_keys(s, forgotten)
        self.assertEqual(got.keys, {"roots": [work, new], "exclude.paths": [work + "/a.txt"]})
        self.assertEqual(got.only_old, {"exclude.paths": [work + "/a.txt"]})
        self.assertEqual(L.old_keys(profile([yes(docs), yes(new)], [docs]), forgotten).keys["exclude.paths"], [])
        from hayfind import common                               # nothing indexed in it, but conversations
        with mock.patch.object(common, "ROOTS", {"convo": [docs + "/chats"]}):
            got = L.old_keys(profile([yes(new)], [docs]), [new + "/d.txt"])
        self.assertEqual(got.keys, {"roots": [new], "exclude.paths": [new + "/d.txt"]})
        self.assertEqual(L.old_keys(profile(roots=[docs]), forgotten).keys["exclude.paths"], [])

    def test_the_switches_are_the_readers_own_names(self):
        from hayfind import config, sources
        reg = sources.registry()
        for key, names in L.APPS.items():
            spec = next(x for x in reg.specs() if x.name == sources.SWITCH_KEYS[key])
            self.assertEqual(names, (spec.name,) + tuple(spec.aliases))
        chats = ("claude_transcripts",)                          # on unless a switch says no
        for said, on in (({}, chats), ({"apple_notes": True}, ("apple_notes",) + chats),
                         ({"apple_notes": True, "note": False}, chats), ({"claude_transcripts": False}, ()),
                         ({"claude_transcripts": True, "chat": False}, ())):
            p = config.Profile({"sources": said})
            self.assertEqual(L.settings(p.get, {"HOME": "/Users/example"}).apps, on, said)
            self.assertEqual("apple_notes" in on, sources.switch_state(p)["note"] == "on" and "apple_notes" in said)
            self.assertEqual(chats[0] in on, sources.switch_state(p)["convo"] == "on")

    def test_the_move_asks_about_a_folder_inside_a_left_out_one(self):
        self.make("Docs/a.txt", "Docs/Old/Keep/b.txt", "f.txt")
        d, old, keep = self.at("Docs"), self.at("Docs/Old"), self.at("Docs/OLD/keep")
        s = profile(roots=[d, keep, self.at("f.txt"), "~/.ssh"], exclude__paths=[old])
        m = L.moved(s)
        self.assertEqual(([(r.path, r.index) for r in m.settings.rows], m.inside, m.dropped),
                         ([(d, True), (old, False)], ((keep, old),), (self.at("f.txt"), guard.HOME_DIR + "/.ssh")))
        self.assertEqual(m.settings.id_roots, s.roots)
        self.assertFalse(L.Rules(m.settings).read(keep + "/b.txt").yes)
        self.assertTrue(L.Rules(L.moved(s, keep=[keep]).settings).read(keep + "/b.txt").yes)
        one = L.moved(profile(roots=[d], exclude__paths=[d + "/a.txt", d + "/none.txt", "~/.ssh"]))
        self.assertEqual([(r.path, r.index) for r in one.settings.rows],     # a file, a missing place and a denied one
                         [(d, True), (d + "/a.txt", False), (d + "/none.txt", False),
                           (guard.HOME_DIR + "/.ssh", False)])
        self.assertEqual(L.Rules(one.settings).read(d + "/a.txt").rule, L.LEFT_OUT)
        both = L.moved(profile(roots=[d, old], exclude__paths=[old]), keep=[old])
        self.assertEqual([(r.path, r.index) for r in both.settings.rows], [(d, True), (old, False)])

    def test_the_difference_a_move_makes(self):
        self.make("Docs/a.txt", "Docs/%s/b.txt" % CAFE)
        d, twice = self.at("Docs"), self.at("Docs").swapcase()
        s = profile(roots=[self.at("none"), d, self.at("docs")])
        old, new = L.Rules(s), L.Rules(L.moved(s).settings)
        f = d + "/a.txt"
        self.assertEqual(old.ids(f), (f, self.at("docs/a.txt")), twice)
        (c,) = L.difference(old, new, [f, self.at("away.txt")])
        self.assertEqual((c.kind, c.path, c.before.yes, c.after.yes, c.new_names), ("file", f, True, True, (f,)))
        self.assertEqual((c.known, c.leaves, c.comes), (True, False, False))

    def test_the_difference_for_every_kind_of_document(self):
        self.make("Docs/a.txt", "Chats/p/s.jsonl", "Store/n.sqlite", "Plug/x.db")
        d = self.at("Docs")
        before, after = rules([yes(d), no(self.at("Plug"))], [d]), rules([yes(d), no(self.at("Chats")),
                                                                         no(self.at("Store"))], [d])
        asked = [d + "/a.txt", ("conversation", self.at("Chats/p/s.jsonl")), ("note", self.at("Store/n.sqlite")),
                 ("reminder", self.at("Docs")), ("plug", self.at("Plug/x.db")), self.at("Plug/x.db")]
        got = L.difference(before, after, asked)
        self.assertEqual([(c.kind, c.path, c.leaves, c.comes, c.old_names, c.new_names) for c in got],
                         [("conversation", asked[1][1], True, False, (), ()),
                          ("note", asked[2][1], True, False, (), ()),
                          ("plug", asked[4][1], False, True, (), ())])
        gone = L.difference(before, rules([no(d)]), [d + "/a.txt"])
        self.assertEqual([(c.leaves, c.comes, c.old_names, c.new_names) for c in gone], [(True, False, ("a.txt",), ())])
        back = L.difference(rules([no(d)]), before, [d + "/a.txt"])
        self.assertEqual([(c.leaves, c.comes, c.old_names, c.new_names) for c in back], [(False, True, (), ("a.txt",))])

    def test_one_document_is_one_difference(self):
        self.make("Docs/Sub/a.md", "Docs/b.md")
        os.link(self.at("Docs/b.md"), self.at("Docs/c.md"))
        s = profile(roots=[self.at("Docs"), self.at("DOCS/sub")])
        old, new = L.Rules(s), L.Rules(L.moved(s).settings)
        names = old.ids(self.at("Docs/Sub/a.md"))
        self.assertEqual(len(names), 2)
        (c,) = L.difference(old, new, [old.where(n) for n in names])
        self.assertEqual(c.old_names, names)
        none = rules([no(self.at("Docs"))])
        gone = [self.at(p) for p in ("Docs/Sub/x.md", "Docs/Sub/X.md", "Docs/none/y.md", "DOCS/None/y.md")]
        self.assertEqual([c.path for c in L.difference(old, none, gone)], gone[::2])
        two = [self.at("Docs/b.md"), self.at("Docs/B.md"), self.at("Docs/c.md")]       # two names on the disk are two
        self.assertEqual([c.path for c in L.difference(old, none, two)], two[::2])
        a = [("conversation", two[0]), two[0], ("conversation", two[1])]               # and two kinds are two
        self.assertEqual([c.kind for c in L.difference(old, none, a)], ["conversation", "file"])

    # ---- plain cases, one by one

    def test_removing_a_folder_leaves_the_others_as_they_were(self):
        self.make("Work/a.txt", "Letters/b.txt", "Photos/c.txt")
        names = [self.at(x) for x in ("Work", "Letters", "Photos")]
        files = ["Work/a.txt", "Letters/b.txt", "Photos/c.txt"]
        before = rules([yes(p) for p in names], names)
        after = rules([yes(p) for p in names[1:]], names)
        self.assertEqual(self.reads(after, *files), files[1:])
        self.assertEqual([before.id(self.at(f)) for f in files], ["a.txt", self.at(files[1]), self.at(files[2])])
        self.assertEqual([after.id(self.at(f)) for f in files[1:]], [self.at(f) for f in files[1:]])

    def test_a_parent_added_later_in_another_case_keeps_ids(self):
        self.make("Docs/Work/a.txt", "Docs/b.txt")
        naming = [self.at("none"), self.at("docs/WORK")]
        r = rules([yes(self.at("Docs/Work")), yes(self.at("DOCS"))], naming)
        self.assertEqual(r.ids(self.at("Docs/Work/a.txt")), (self.at("docs/WORK/a.txt"),))
        self.assertEqual(r.ids(self.at("docs/b.txt")), (self.at("Docs/b.txt"),))

    def test_ids_pass_by_a_folder_that_never_read_the_file(self):
        self.make("Docs/.plans/In/a.txt", "Docs/node_modules/b.txt", "Docs/.c.txt")
        d = self.at("Docs")
        r = rules([yes(d), yes(d + "/.plans")], [d, d + "/.plans"])
        self.assertEqual(r.id(d + "/.plans/In/a.txt"), d + "/.plans/In/a.txt")
        self.assertEqual(r.id(d + "/x/y.txt"), "x/y.txt")
        self.assertEqual(r.id(d + "/node_modules/b.txt"), d + "/node_modules/b.txt")

    def test_names_below_a_folder_and_back(self):
        self.make("Docs/%s/a.txt" % CAFE, "More/b.txt")
        d, more = self.at("Docs"), self.at("More")
        r = rules([yes(d), yes(more)], [d, more.swapcase().replace(self.base.swapcase(), self.base)])
        self.assertEqual(r.names_below(self.at("docs/" + CAFE_NFD)), (CAFE, d + "/" + CAFE))
        self.assertEqual(r.names_below(d), ("", d))
        self.assertEqual(r.names_below(self.base), ("", self.at("mORE"), self.base))
        self.assertEqual((r.where("x/a.txt"), r.where(more + "/b.txt")), (d + "/x/a.txt", more + "/b.txt"))
        self.assertIsNone(rules([]).where("x/a.txt"))

    def test_one_folder_row_leaves_no_app_out(self):
        r = rules([yes(self.base)])
        for p in ("~/Library/Group Containers/group.com.apple.notes/NoteStore.sqlite", "~/.claude/projects/-p/s.jsonl"):
            self.assertFalse(r.left_out(HOME + p[1:]).yes, p)

    def test_a_name_that_only_begins_the_same(self):
        self.make("Shared/a.txt", "Shared-private/b.txt")
        r = rules([yes(self.base), no(self.at("Shared"))])
        self.assertEqual(self.reads(r, "Shared/a.txt", "Shared-private/b.txt"), ["Shared-private/b.txt"])

    def test_spellings_of_one_place(self):
        self.make("Docs/%s/a.txt" % CAFE)
        os.symlink(self.at("Docs"), self.at("Way"))
        places = [self.at("Docs/" + CAFE), self.at("Docs/" + CAFE_NFD), self.at("docs/" + CAFE.upper()),
                  self.at("Docs/%s/" % CAFE), DATA + self.at("Docs/" + CAFE), self.at("Way/" + CAFE)]
        for row in places:
            r = rules([yes(self.at("Docs")), no(row)])
            back = rules([no(self.at("Docs")), yes(row)])
            for p in places:
                f = os.path.join(p, "a.txt")
                self.assertEqual((r.read(f).rule, r.left_out(f).yes), (L.LEFT_OUT, True), (row, p))
                self.assertEqual((back.read(f).rule, back.left_out(f).yes), (L.INDEXED, False), (row, p))
            self.assertEqual(rules([yes(places[0]), no(row)]).read(places[0] + "/a.txt").rule, L.LEFT_OUT, row)
            self.assertEqual(rules([no(row), yes(places[0])]).read(places[0] + "/a.txt").rule, L.LEFT_OUT, row)

    def test_a_folder_that_is_gone_is_judged_by_its_path(self):
        self.make("Docs/a.txt")
        d = self.at("Docs")
        r = rules([yes(d), no(d + "/Old"), yes(d + "/Old/Keep"), yes(self.at("Disk"))])
        self.assertTrue(r.read(d + "/old/KEEP/b.txt").yes)
        self.assertFalse(r.read(d + "/OLD/c.txt").yes)
        self.assertTrue(r.read(self.at("Disk/d.txt")).yes)
        self.assertEqual([(s.path, s.missing) for s in r.starts()],
                         [(d, False), (d + "/Old/Keep", True), (self.at("Disk"), True)])
        self.assertEqual([(p.rule, p.row.path) for p in r.problems()],
                         [(L.MISSING, d + "/Old"), (L.MISSING, d + "/Old/Keep"), (L.MISSING, self.at("Disk"))])

    def test_rows_that_are_refused_are_named_and_the_others_read(self):
        self.make("Docs/a.txt", "Docs/f.txt", "Marked/In/b.txt", "Marked/" + MARKER, "~/.ssh/notes/c.txt")
        r = rules([yes("~/.ssh/notes"), yes(self.at("Docs/f.txt")), yes(self.at("Marked/In")), yes("~/.hayfind/x"),
                   yes(self.at("Docs")), no("~/.ssh")])
        self.assertEqual([(p.rule, p.row.written, p.folder) for p in r.problems()],
                         [(L.DENIED, "~/.ssh/notes", None), (L.FILE_ROW, self.at("Docs/f.txt"), self.at("Docs")),
                          (L.OWN_FOLDER, "~/.hayfind/x", None),
                          (L.MARKER, self.at("Marked/In"), self.at("Marked")), (L.DENIED, "~/.ssh", None)])
        self.assertTrue(r.problems()[0].reason)
        self.assertEqual([s.path for s in r.starts()], [self.at("Docs")])
        self.assertEqual(self.reads(r, "Docs/a.txt", "Docs/f.txt", "Marked/In/b.txt"), ["Docs/a.txt", "Docs/f.txt"])
        a = r.read(self.at("Marked/In/b.txt"))
        self.assertEqual((a.rule, a.folder, a.row.path), (L.MARKER, self.at("Marked"), self.at("Marked/In")))
        self.assertEqual(r.read(HOME + "/.ssh/notes/c.txt").rule, L.DENIED)

    def test_links(self):
        self.make("Docs/a.txt", "Docs/In/b.txt", "Docs/Out/c.txt", "Docs/.h/d.txt", "Else/e.txt")
        for n, to in (("In/up.txt", "Docs/a.txt"), ("down.txt", "Docs/In/b.txt"), ("out.txt", "Docs/Out/c.txt"),
                      ("hid.txt", "Docs/.h/d.txt"), ("else.txt", "Else/e.txt"), ("dir", "Docs/In"),
                      ("gone.txt", "Docs/none.txt")):
            os.symlink(self.at(to), self.at("Docs/" + n))
        Path(HOME, ".ssh").mkdir(exist_ok=True)
        self.addCleanup(shutil.rmtree, os.path.join(HOME, ".ssh"), True)
        os.symlink(HOME + "/.ssh/k.txt", self.at("Docs/key.txt"))
        d = self.at("Docs")
        r = rules([yes(d), yes(d + "/In"), no(d + "/Out"), yes(self.at("Else"))])
        got = {n: r.read(os.path.join(d, n)) for n in ("In/up.txt", "down.txt", "out.txt", "hid.txt", "else.txt", "dir",
                                                       "gone.txt", "key.txt")}
        self.assertEqual({n: (a.yes, a.rule, a.target.rule if a.target is not None else None) for n, a in got.items()},
                         {"In/up.txt": (True, L.INDEXED, None), "down.txt": (True, L.INDEXED, None),
                          "out.txt": (False, L.LINK_TARGET, L.LEFT_OUT), "hid.txt": (False, L.LINK_TARGET, L.HIDDEN),
                          "else.txt": (False, L.LINK_OUTSIDE, None), "dir": (False, L.LINK_FOLDER, None),
                          "gone.txt": (False, L.LINK_GONE, None), "key.txt": (False, L.LINK_TARGET, L.DENIED)})
        self.assertTrue(r.left_out(d + "/out.txt").yes)
        self.assertEqual(r.ids(d + "/In/up.txt"), ("In/up.txt",))
        inner = rules([yes(d + "/In")])                  # with the inner row alone the target lies outside
        self.assertEqual(inner.read(d + "/In/up.txt").target.rule, L.NO_ROW)

    def test_a_home_reached_through_a_link(self):
        self.make("home/Docs/a.txt", "home/Library/b.txt", "home/.ssh/c.txt")
        os.symlink(self.at("home"), self.at("house"))
        Path(self.at("profile.json")).write_text('{"contract": "profile", "contract_version": 1}')
        code = ("import sys, json; sys.path.insert(0, sys.argv[1]); from hayfind import locations as L;"
                "r = L.Rules(L.settings({'locations': [{'path': '~', 'index': True}], 'id_roots': ['~']}.get));"
                "print(json.dumps([r.read(h + p).rule for h in sys.argv[2:4] for p in"
                " ('/Docs/a.txt', '/Library/b.txt', '/.ssh/c.txt')] + [r.id(sys.argv[2] + '/Docs/a.txt')]))")
        env = dict(os.environ, HOME=self.at("house"), HAYFIND_HOME=self.at("state"),
                   HAYFIND_PROFILE=self.at("profile.json"))
        p = subprocess.run([sys.executable, "-B", "-c", code, os.path.dirname(os.path.dirname(L.__file__)),
                            self.at("home"), self.at("house")], env=env, capture_output=True, text=True, timeout=120)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(json.loads(p.stdout), [L.INDEXED, L.DEFAULT_SKIP, L.DENIED] * 2 + ["Docs/a.txt"])

    def test_an_older_profile_has_no_default_skips(self):
        self.make("Docs/Tool.app/a.txt", "~/Library/b.txt")
        r = rules(roots=[self.at("Docs"), "~"])
        self.assertTrue(r.read(self.at("Docs/Tool.app/a.txt")).yes)
        self.assertTrue(r.read(HOME + "/Library/b.txt").yes)
        self.assertEqual([s.path for s in r.starts()], [self.at("Docs"), guard.HOME_DIR])
        self.assertEqual(r.patterns_at(self.at("Docs")), [])

    def test_older_keys_beside_locations_only_take_away(self):
        self.make("Docs/a.txt", "Docs/Old/b.txt", "More/c.txt")
        d = self.at("Docs")
        s = profile([yes(d), yes(d + "/Old")], roots=[self.at("More")], exclude__paths=[d + "/OLD"])
        r = L.Rules(s)
        self.assertEqual(self.reads(r, "Docs/a.txt", "Docs/Old/b.txt", "More/c.txt"), ["Docs/a.txt"])
        self.assertEqual(s.roots, (self.at("More"),))
        self.assertEqual(r.read(d + "/Old/b.txt").row.source, "exclude.paths")

    def test_patterns_at_a_place(self):
        d = self.at("Docs")
        r = rules([yes(self.base, "*.a"), yes(d, "*.b"), yes(d + "/In", "*.c")], None, ["*.d"])
        self.assertEqual([(p, row.path if row else None) for p, row in r.patterns_at(d + "/x.txt")],
                         [("*.d", None), ("*.b", d), ("*.a", self.base)])

    def test_all_patterns_at_once_fit_what_each_one_does(self):
        rng, seen = random.Random("fits"), collections.Counter()

        def some(n):
            return "".join(rng.choice("aab.*?[]!-\\\n" + chr(0xe9)) for _ in range(rng.randint(0, n)))

        for _ in range(4000):
            patterns = [some(4) for _ in range(rng.randint(1, 4))]
            at_once = L._one_fits(patterns)
            for name in [some(4) for _ in range(6)] + [x.replace("*", "") for x in patterns]:
                want = any(fnmatch.fnmatchcase(name, x) for x in patterns)
                self.assertEqual(at_once(name), want, (patterns, name))
                seen[want] += 1
        self.assertGreater(min(seen.values()), 5000, seen)
        for x, fits in (("a*", "ab"), ("*b", "ab"), ("ab", "ab"), ("*", ""), ("a?", "ab"), ("*a*", "bab"), ("**b", "b"),
                        ("[ab]", "a"), ("[a", "[a")):
            self.assertTrue(L._one_fits([x])(fits), x)
            self.assertIs(L._one_fits([x])("c"), x == "*", x)

    # What a name is spelled as and the patterns that meet it: letter case, NFC and NFD, a sharp s, brackets, "?", more
    # than one "*", and names the default skips have as well.
    ODD = ["Work", "WORK", CAFE, CAFE_NFD, "CAF" + chr(0xc9), "Stra%se" % SHARP_S, "STRASSE", "[a]", "[a", "a", "a]b",
           "a?b", "a*b", "a\nb", "aab", "Notes.app", "NOTES.APP", "Pics.photoslibrary", ".hidden", "node_modules",
           "deep"]
    ODD_PATTERNS = ["work", CAFE.upper(), CAFE_NFD, "caf?", "stra%se" % SHARP_S, "Strasse", "*SS*", "*%s*" % SHARP_S,
                    "[[]a]", "[a", "[!w]*b", "a[?]b", "a[*]b", "a*b", "*a*b*", "**", "?", "a?b", "*\n*", "*.APP",
                    "notes*", "*.app", ".hid*", "node_*", "*]", "d??p", "", "[z-a]*"]

    def odd_rules(self, rng):
        """Rules over ODD names with ODD_PATTERNS, and paths to ask about. Settings refuse an empty pattern, so it's put
        in behind them."""
        def some():
            return tuple(rng.sample(self.ODD_PATTERNS, rng.choice((0, 1, 1, 2, 4))))

        def path(n):
            return "/".join([self.base] + [rng.choice(self.ODD) for _ in range(rng.randint(0, n))])
        more = [dict({"path": path(3)}, **rng.choice([{"index": True}, {}, {}, {"index": False}]))
                for _ in range(rng.randint(0, 3))]       # {} has patterns of its own and is read as the row above says
        s = profile([yes(self.base)] + more, exclude__dir_names=rng.choice([(), ("Work",)]))
        s = s._replace(patterns=some(), rows=tuple(r._replace(skip=some()) for r in s.rows))
        return s, [(path(5), rng.random() < 0.5) for _ in range(12)]

    def odd_answers(self, s, asked):
        """What the rules `s` say, each Answer written out, and what they ask on the way: every place compared."""
        out, r = [], L.Rules(s, disk=False)
        for name in ("_key", "_same"):
            def ask(*a, _real=getattr(r, name), _name=name):
                out.append((_name,) + tuple(x if isinstance(x, (str, tuple)) else getattr(x, "path", x) for x in a))
                return _real(*a)
            setattr(r, name, ask)
        for p, is_dir in asked:
            for ask in (lambda: r.read(p, is_dir), lambda: r.left_out(p)):
                try:
                    a = ask()
                    out.append((p, is_dir) + tuple(getattr(a, k) for k in L.Answer.__slots__))
                except re.error as e:                    # "[z-a]", which Python 3.9 can't compile
                    out.append((p, is_dir, str(e)))
        return out

    def test_a_name_gets_the_first_pattern_that_fits_it(self):
        """A folder's name is compared with all patterns at once first (Rules._may_fit). Told against the same rules
        with each pattern asked in turn: the whole Answer, the pattern and row it names, and the places asked for."""
        said = collections.Counter()
        for i in range(600):
            s, asked = self.odd_rules(random.Random("first-%d" % i))
            got = self.odd_answers(s, asked)
            with mock.patch.object(L.Rules, "_may_fit", lambda r, lists: lambda name: True):
                want = self.odd_answers(s, asked)
            self.assertEqual(got, want, (i, s.patterns, [(r.path, r.skip) for r in s.rows]))
            said.update(x[3] for x in want if len(x) == 10)
        self.assertGreater(min(said[x] for x in (L.PATTERN, L.DEFAULT_SKIP, L.INDEXED, L.HIDDEN)), 200, said)

    def test_each_odd_pattern_meets_its_names(self):
        """Each pattern alone, against fnmatch's own answer for the folded name."""
        plain = [x for x in self.ODD if x[0] != "." and not fold(x).endswith((".app", ".photoslibrary")) and
                 x != "node_modules"]
        met = set()
        for pattern in self.ODD_PATTERNS[:-1]:
            s = profile([yes(self.base)])
            for among in ((pattern,), ("none", "no*", "*ne", "n[o]ne", pattern)):
                r = L.Rules(s._replace(patterns=among), disk=False)
                for x in plain:
                    a = r.read(self.base + "/" + x + "/f")
                    want = fnmatch.fnmatchcase(guard.folded(x), guard.folded(pattern)) or fnmatch.fnmatchcase(
                        "f", guard.folded(pattern))
                    self.assertEqual((a.yes, a.pattern), (not want, pattern if want else None), (pattern, x))
                    met |= {pattern} if want else set()
        self.assertEqual(set(self.ODD_PATTERNS) - met, {"", "*.APP", "*.app", "notes*", ".hid*", "node_*", "[z-a]*"})

    def test_a_pattern_that_cant_be_compiled_counts_where_it_is_compared(self):
        """Python 3.9 raises for "[z-a]" when it's compared with a name, and not for a name that is out before that."""
        s = profile([yes(self.base), yes(self.base + "/Docs", "x*")])        # settings() itself refuses "[z-a]"
        s = s._replace(rows=(s.rows[0], s.rows[1]._replace(skip=("[z-a]", "x*"))))
        r = L.Rules(s, disk=False)
        self.assertEqual(r.read(self.base + "/Docs/.x/f").rule, L.HIDDEN)
        self.assertTrue(r.read(self.base + "/Docs", True).yes)          # a row's own folder is exempt
        self.assertTrue(r.read(self.base + "/Work/f").yes)
        try:
            fnmatch.fnmatchcase("x", "[z-a]")
        except re.error:
            self.assertRaises(re.error, r.read, self.base + "/Docs/xx")
        else:
            self.assertEqual(r.read(self.base + "/Docs/xx").pattern, "x*")

    # Skip patterns and the first range in them that runs backwards, once folded.
    RANGES = [("[2024-11]*", "4-1"), ("[z-a]", "z-a"), ("a[!9-0]b", "9-0"), ("[b-a-c]", "b-a"), ("[0-95-1]", "5-1"),
              ("[a][c-b]", "c-b"), ("[[c-b]", "c-b"), ("[]c-b]", "c-b"), ("[!]c-b]", "c-b"), ("[a--]", "a--"),
              ("[!a--]", "a--"), ("[--+]", "--+"), ("[a-" + chr(92) + "]", "a-" + chr(92)),
              ("[4" + chr(92) + "-1]", chr(92) + "-1"),                      # a backslash quotes nothing
              ("[Z-a]", "Z-a"), ("[Z-_]", "Z-_"), ("-[Z-%s-A-9]" % CAFE[-1], "A-9"),    # right as written
              ("[a%s-b]*" % SHARP_S, SHARP_S + "-b"), ("[%s-f]" % CAFE_NFD[-2:], CAFE[-1] + "-f"),
              ("[a-Z]", None), ("[]-A]", None), ("[%s-%s]" % (CAFE[-1], CAFE[-1].upper()), None),   # wrong as written
              ("[[]2024-11]*", None), ("[2024]-[11]*", None), ("[2024-11", None), ("2024-11]", None), ("[", None),
              ("[]", None), ("[]4-1", None), ("[!]", None), ("[!]4-1", None), ("[!", None), ("[-]", None),
              ("[--]", None), ("[---]", None), ("[!-]", None), ("[!--]", None), ("[-1]", None), ("[4-]", None),
              ("[!-1]", None), ("[!4-]", None), ("[--1]", None), ("[+--]", None), ("[a-a]", None), ("[a-c-b]", None),
              ("[a-]", None), ("[!a-]", None),
              ("[!!-a]", None), ("[^-a]", None), ("[&&~~||]", None), ("x[a]-[a]y", None)]

    def compiles(self, pattern):
        try:
            return re.compile(fnmatch.translate(guard.folded(pattern))) is not None
        except re.error:
            return False

    def test_a_range_that_runs_backwards_is_refused(self):
        """The same answer on every Python, though only 3.9 stops at such a pattern."""
        d = self.at("Docs")
        for pattern, wrong in self.RANGES:
            with self.subTest(pattern=pattern):
                if wrong is None:
                    s = profile([yes(d, pattern)], patterns=[pattern])
                    self.assertEqual((s.rows[0].skip, s.patterns), ((unicodedata.normalize("NFC", pattern),),) * 2)
                    self.assertTrue(self.compiles(pattern))
                    continue
                text = "has %r. The range %r in it runs backwards, so it fits nothing. If the name has a [ in it, " \
                       "write [[] for that" % (pattern, wrong)
                self.said("`skip` of the row for %s in `locations` %s" % (d, text), "value", d, "skip",
                          rows=[yes(d, "*.log", pattern)])
                self.said("`exclude.patterns` " + text, "value", None, "skip", rows=[yes(d)],
                          exclude__patterns=["*.log", pattern])
                self.assertEqual(self.compiles(pattern), self.compiles("[z-a]"))

    def test_what_the_sentence_says_to_write_fits_the_name(self):
        r = rules([yes(self.base), yes(self.base + "/Docs", "[[]2024-11]*")], disk=False)
        for name, reads in (("[2024-11] Invoices", False), ("[2024-11]", False), ("[2024-12] Invoices", True),
                            ("2024-11 Invoices", True), ("2", True)):
            self.assertEqual(r.read("%s/Docs/%s/f" % (self.base, name)).yes, reads, name)

    def test_every_pattern_the_settings_take_can_be_compiled(self):
        rnd, d, taken, refused = random.Random(11), self.at("Docs"), 0, 0
        marks = list("[[[]]----!!^*?&~|") + [chr(92)] + list("aAzZ_019 ") + [
            CAFE[-1], CAFE[-1].upper(), SHARP_S, chr(0x301), chr(0x130), chr(0x1c4)]
        whole = not self.compiles("[z-a]")               # this Python stops at each one that has to be refused
        for _ in range(60000):
            pattern = "".join(rnd.choice(marks) for _ in range(rnd.randint(1, 9)))
            if rnd.random() < .6:
                pattern = "[" + pattern + "]"
            try:
                profile([yes(d, pattern)])
                taken += 1
                self.assertTrue(self.compiles(pattern), ascii(pattern))
            except L.LocationsError as e:
                refused += 1
                wrong = L._backwards(unicodedata.normalize("NFC", pattern))
                self.assertIn("The range %r in it" % wrong, str(e))
                self.assertIn(wrong, unicodedata.normalize("NFC", pattern))
                self.assertTrue(len(wrong) == 3 and wrong[1] == "-", ascii(pattern))
                self.assertFalse(whole and self.compiles(pattern), ascii(pattern))
        self.assertGreater(min(taken, refused), 3000)

    def test_a_rows_own_folder_is_exempt_from_its_own_patterns_alone(self):
        d = self.base + "/Docs"
        for everywhere, rule in (((), L.INDEXED), (("do*",), L.PATTERN)):
            r = rules([yes(self.base), {"path": d, "skip": ["d*"]}], patterns=everywhere, disk=False)
            self.assertEqual(r.read(d + "/f").rule, rule)
            self.assertEqual(r.read(d + "/docs/f").pattern, "do*" if everywhere else "d*")

    def test_folders_beside_each_other_have_their_own_patterns(self):
        r = rules([yes(self.base)] + [{"path": self.base + "/" + x, "skip": ["n%s*" % x, "z"]} for x in "abcd"],
                  disk=False)
        for x in "abcdabcd":
            for n in "abcd":
                a = r.read(self.base + "/%s/n%s/f" % (x, n))
                self.assertEqual((a.yes, a.pattern), (x != n, "n%s*" % x if x == n else None), (x, n))

    def test_patterns_read_again_start_clean(self):
        p = self.base + "/Docs/Work/f"
        for skip, rule in (("x*", L.INDEXED), ("Work", L.PATTERN), ("*ORK", L.PATTERN), ("y*", L.INDEXED)):
            r = rules([yes(self.base), yes(self.base + "/Docs", skip)], disk=False)
            self.assertEqual(r._fitting, {})
            for _ in range(2):
                self.assertEqual(r.read(p).rule, rule, skip)
                self.assertTrue(r.read(self.base + "/Work/f").yes)      # the same rules, where other patterns count

    # ---- profiles that can't be used

    def said(self, text, code, path=None, name=None, **keys):
        e = self.refusal(**keys)
        self.assertEqual((e.code, e.path, e.name), (code, path, name))
        self.assertEqual(str(e), "hayfind can't use your profile: " + text)

    def test_bad_profiles_are_refused(self):
        d = self.at("Docs")
        self.said("the entry for %s in `locations` has a setting hayfind doesn't know, `idnex`; it can have `path`, "
                  "`index` and `skip`" % d, "key", d, "idnex", rows=[{"path": d, "idnex": False}])
        self.assertEqual(self.refusal(rows=[{"path": d, "scans": True}]).code, "key")
        for bad in (None, 0, 1, "false", []):
            self.said("`index` of the row for %s in `locations` must be true or false, without quotation marks" % d,
                      "value", d, "index", rows=[{"path": d, "index": bad}])
        self.said("`skip` of the row for %s in `locations` must be a list, such as [\"*.log\"]" % d, "value", d, "skip",
                  rows=[{"path": d, "index": True, "skip": "*.log"}])
        self.said("`exclude.patterns` must be a list, such as [\"*.log\"]", "value", None, "skip", rows=[yes(d)],
                  exclude__patterns="*.log")
        for bad, shown in ((1, "1"), ("", "''"), ("a/b", "'a/b'")):
            text = "has %s. It takes names only, such as *.log, never a path" % shown
            self.said("`skip` of the row for %s in `locations` %s" % (d, text), "value", d, "skip",
                      rows=[{"path": d, "index": True, "skip": ["*.md", bad]}])
            self.said("`exclude.patterns` " + text, "value", None, "skip", rows=[yes(d)], exclude__patterns=[bad])
        for bad in ({}, {"path": ""}, {"path": 3}, {"idnex": False}):
            self.said("entry 2 in `locations` doesn't say which folder it's for; it needs a `path`", "path",
                      rows=[yes(d), bad])
        self.said("the row for Docs in `locations` needs a path that starts with / or ~/", "path", "Docs",
                  rows=[{"path": "Docs"}])
        self.said("entry 1 in `locations` must look like {\"path\": \"~/Documents\", \"index\": true}", "row",
                  rows=["~/Docs"])
        for bad in ({}, "", False, 0, "~/Docs"):         # an empty value isn't an empty list
            self.said("`locations` must be a list, in square brackets, with one entry for each folder", "value",
                      rows=[], locations=bad)
        undo = "`hayfind config undo` brings back your settings from before the last change."
        for bad in (None, [], ()):
            self.said("it has `locations`, but not `id_roots`, a list hayfind writes itself. " + undo, "naming",
                      rows=[yes(d)], id_roots=bad)
        for bad in (d, ["Docs"], [3], {}):
            self.said("`id_roots` must be a list of folders. hayfind writes it itself: " + undo, "naming",
                      rows=[yes(d)], id_roots=bad)
        self.said("it has `locations`, but its `contract_version` is 1. Take `locations` out again, then add the "
                  "folders with `hayfind locations add`.", "version", rows=[yes(d)], contract_version=1)
        self.assertEqual(profile([no(d)], id_roots=None).id_roots, ())

    def test_a_version_2_profile_without_its_list_is_never_an_older_one(self):
        """Read by `roots`, it would index what the rows left out."""
        d = self.at("Docs")
        old = {"roots": [d], "exclude.paths": []}
        for name, keys in (("missing", {}), ("null", {"locations": None}), ("misspelt", {"locatoins": [no(d)]})):
            for more in ({"contract_version": 2}, {"contract_version": 2, "id_roots": [d]}, {"id_roots": [d]}):
                with self.subTest(name, **more), self.assertRaises(L.LocationsError) as e:
                    L.settings(dict(old, **dict(keys, **more)).get, {"HOME": "/Users/example"})
                self.assertEqual((e.exception.code, e.exception.key), ("missing", "locations"))
                self.assertEqual(str(e.exception), "hayfind can't use your profile: the list of your folders, "
                                 "`locations`, is missing. `hayfind config undo` brings back your settings from before "
                                 "the last change.")
        self.assertEqual(profile([], []).rows, ())       # an empty list is one: a new profile's
        self.assertIsNone(L.settings(dict(old, contract_version=1, locations=None).get).rows)

    def test_no_rows_read_nothing_and_leave_nothing_out(self):
        for r in (rules([]), rules(roots=[]), rules()):
            self.assertEqual((r.read(self.base).rule, r.left_out(self.base).yes, r.starts(), r.problems()),
                             (L.NO_ROW, False, [], []))

    def test_the_hash_of_the_rules(self):
        a, b = yes(self.at("a")), no(self.at("b"))
        one = L.fingerprint(profile([a, b], [self.at("a")]))
        self.assertEqual(one, L.fingerprint(profile([b, a], [self.at("c")])))
        others = [profile([a], [self.at("a")]), profile([a, no(self.at("a"))], [self.at("a")]),
                  profile([a, b], [self.at("a")], ["*.dmg"]), profile([dict(a, skip=["x"]), b], [self.at("a")]),
                  profile([a, b], [self.at("a")], exclude__dir_names=["x"]), profile(roots=[self.at("a")]),
                  profile(roots=[self.at("a")], exclude__paths=[self.at("b")])]
        self.assertEqual(len({one} | {L.fingerprint(s) for s in others}), len(others) + 1)

    def test_the_first_root_from_the_environment(self):
        s = L.settings({"roots": ["~/a", "~/b"]}.get, {"HOME": "/Users/example"}, first_root="/x")
        self.assertEqual((s.roots, s.own), (("/x", "/Users/example/b"), ("/Users/example/.hayfind",)))

    def test_a_left_out_folder_that_appears_during_a_run(self):
        self.make("Docs/b.txt")
        d = self.at("Docs")
        r = rules([yes(d), no(d + "/later")])
        self.make("Docs/later/a.txt")
        self.assertEqual(r.read(d + "/Later/a.txt").rule, L.LEFT_OUT)
        self.assertEqual(r.left_out(d + "/later/a.txt").rule, L.LEFT_OUT)

    # ---- places that are replaced during a run

    def saved(self, p):
        """`p` saved as an editor does: a new file beside it, renamed over it."""
        q = Path(self.at(p + ".new"))
        q.write_text("invented words, again")
        was = os.stat(self.at(p)).st_ino
        os.rename(str(q), self.at(p))
        self.assertNotEqual(os.stat(self.at(p)).st_ino, was)

    def everywhere(self, r, p):
        """The rule by which `p` is left out of each question, in two spellings and as a walk meets it."""
        up, name = os.path.split(self.at(p))
        return {r.read(self.at(p)).rule, r.read(self.at(p).replace("Docs", "DOCS")).rule, r.left_out(self.at(p)).rule,
                r.read(r.child(r.follow(up), name)).rule}

    def test_a_left_out_file_saved_during_a_run_stays_left_out(self):
        for old in (False, True):
            self.make("Docs/a.txt", "Docs/b.txt")
            d = self.at("Docs")
            r = rules(roots=[d], exclude__paths=[d + "/A.txt"]) if old else rules([yes(d), no(d + "/A.txt")])
            for asked_before in (False, True):
                if asked_before:
                    self.assertEqual(self.everywhere(r, "Docs/a.txt"), {L.LEFT_OUT})
                self.saved("Docs/a.txt")
                self.assertEqual(self.everywhere(r, "Docs/a.txt"), {L.LEFT_OUT}, (old, asked_before))
                self.assertTrue(r.read(d + "/b.txt").yes)

    def test_a_left_out_folder_made_again_stays_left_out(self):
        for old in (False, True):
            self.make("Docs/Old/In/a.txt")
            d = self.at("Docs")
            r = rules(roots=[d], exclude__paths=[d + "/OLD"]) if old else rules([yes(d), no(d + "/OLD")])
            self.assertEqual(self.everywhere(r, "Docs/Old/In/a.txt"), {L.LEFT_OUT})
            for _ in range(2):
                os.rename(self.at("Docs/Old"), self.at("away%d" % len(os.listdir(self.base))))
                self.make("Docs/Old/In/a.txt")
                self.assertEqual(self.everywhere(r, "Docs/Old/In/a.txt"), {L.LEFT_OUT}, old)

    def test_a_left_out_folder_whose_name_another_takes(self):
        """Both are left out for the rest of the run: the one that was, wherever it is, and what lies at its path."""
        for old in (False, True):
            self.make("Docs/Old/a.txt", "Docs/New/b.txt", "Docs/c.txt")
            d = self.at("Docs")
            r = rules(roots=[d], exclude__paths=[d + "/Old"]) if old else rules([yes(d), no(d + "/Old")])
            self.assertEqual(self.reads(r, "Docs/New/b.txt", "Docs/Old/a.txt"), ["Docs/New/b.txt"])
            os.rename(d + "/Old", d + "/Older")
            os.rename(d + "/New", d + "/Old")
            for p in ("Docs/Old/b.txt", "Docs/Older/a.txt"):
                self.assertEqual(self.everywhere(r, p), {L.LEFT_OUT}, (old, p))
            self.assertTrue(r.read(d + "/c.txt").yes)
            shutil.rmtree(d)

    def test_a_folder_made_again_keeps_its_ids_and_is_read(self):
        self.make("Docs/a.txt", "More/In/b.txt")
        d, more = self.at("Docs"), self.at("More")
        r = rules([yes(d), yes(more)], [d, more])
        self.assertEqual((r.ids(d + "/a.txt"), r.ids(more + "/In/b.txt")), (("a.txt",), (more + "/In/b.txt",)))
        for p in (d, more):
            os.rename(p, p + "-away")
        self.make("Docs/a.txt", "More/In/b.txt")
        self.assertEqual((r.ids(d + "/a.txt"), r.ids(more + "/In/b.txt")), (("a.txt",), (more + "/In/b.txt",)))

    def test_a_folder_swapped_for_another_between_two_questions(self):
        """What was kept about a folder doesn't outlive it, at any depth above the file, by path and in a walk."""
        for old in (False, True):
            for tail in ("A/B/C", "A/B", "A"):           # the folder that is swapped
                self.make("Docs/A/B/C/a.txt", "Docs/A/B/C/b.txt", "Else/A/B/C/a.txt", "Else/" + MARKER)
                d, at, file = self.at("Docs"), self.at("Docs/" + tail), self.at("Docs/A/B/C/a.txt")
                r = rules(roots=[d]) if old else rules([yes(d)])
                self.assertTrue(r.read(file).yes and r.read(d + "/A/B/C/b.txt").yes)
                self.assertFalse(r.left_out(file).yes)
                os.rename(at, d + "/away")
                os.symlink(self.at("Else/" + tail), at)  # a link into a marked folder has taken its place
                self.assertFalse(r.read(file).yes, (old, tail))
                self.assertEqual(r.left_out(file).rule, L.MARKER, (old, tail))
                os.unlink(at)
                shutil.copytree(self.at("Else/" + tail), at)
                self.assertTrue(r.read(file).yes, (old, tail))
                os.rename(at, d + "/away2")
                shutil.copytree(self.at("Else/" + tail), at)
                Path(at, MARKER).touch()                 # and now a folder that is marked itself
                self.assertEqual((r.read(file).rule, r.left_out(file).rule), (L.MARKER, L.MARKER), (old, tail))
                os.unlink(os.path.join(at, MARKER))
                r = rules(roots=[d]) if old else rules([yes(d)])
                self.assertTrue(r.read(file).yes)
                os.rename(at, self.at("Else/moved"))     # moved into the marked folder, with a link left behind: the
                os.symlink(self.at("Else/moved"), at)    # folder of the file is the one it was, those above aren't
                self.assertFalse(r.read(file).yes, (old, tail))
                self.assertEqual(r.left_out(file).rule, L.MARKER, (old, tail))
                shutil.rmtree(d)
                shutil.rmtree(self.at("Else"))

    def test_a_walk_sees_a_folder_swapped_while_it_is_in_it(self):
        for old in (False, True):
            self.make("Docs/A/a.txt", "Docs/A/b.txt", "Docs/A/c.txt", "Out/" + MARKER, "Out/b.txt")
            d = self.at("Docs")
            r = rules(roots=[d]) if old else rules([yes(d)])
            folder = r.child(r.place(d), "A")
            self.assertTrue(r.read(folder).yes)
            self.assertTrue(r.read(r.child(folder, "a.txt")).yes)
            os.rename(d + "/A", d + "/away")
            os.rename(self.at("Out"), d + "/A")
            self.assertEqual(r.read(r.child(folder, "b.txt")).rule, L.MARKER)
            self.assertEqual(r.read(r.child(r.place(d), "A")).rule, L.MARKER)
            self.assertTrue(r.read(d + "/away/c.txt").yes)
            shutil.rmtree(d)

    def test_a_walk_sees_a_folder_that_a_link_into_a_left_out_one_replaced(self):
        for old in (False, True):
            self.make("Docs/A/a.txt", "Docs/A/In/b.txt", "Docs/A/In/Deep/c.txt", "Docs/A/New/e.txt", "Docs/shut/d.txt")
            d, shut = self.at("Docs"), self.at("Docs/shut")
            r = rules(roots=[d], exclude__paths=[shut]) if old else rules([yes(d), no(shut)])
            a = r.child(r.place(d), "A")
            self.assertTrue(r.read(a).yes)
            self.assertTrue(r.read(r.child(a, "a.txt")).yes)
            os.rename(d + "/A", shut + "/A")
            os.symlink(shut + "/A", d + "/A")
            for name in ("In", "New"):                   # the second one after all was let go once
                folder = r.child(a, name)
                self.assertFalse(r.read(folder).yes, (old, name))
                self.assertEqual(r.ids(folder), ())
            self.assertFalse(r.read(r.child(r.child(a, "In"), "Deep")).yes)
            self.assertTrue(r.read(d).yes)
            shutil.rmtree(d)

    # ---- the short way for a plain file

    def told(self, r, asked):
        """Everything `r` says about each of `asked` (a path or a Place), the full Answers written out."""
        def flat(a):
            return a if a is None else tuple(flat(getattr(a, k)) if k == "target" else getattr(a, k)
                                             for k in L.Answer.__slots__)
        out = []
        for p in asked:
            pl = r.place(p)
            out.append((pl.path, flat(r.read(p)), r.ids(p), flat(r.left_out(pl.path))))
        return out

    def listing(self, r, top):
        """Every Place below the folder `top`, as a walk that enters everything meets them."""
        out, todo = [], [r.place(top)]
        while todo:
            folder = todo.pop()
            for n in sorted(os.listdir(folder.real)):
                out.append(r.child(folder, n))
                if out[-1].kind == "dir":
                    todo.append(out[-1])
        return out

    def test_the_short_way_says_what_every_rule_says(self, seed="short", trees=12, per=8):
        """A plain file takes its folder's answer (Rules._plain). Told against the same rules without that way, field
        by field, by path, by other spellings, in a walk and in any order."""
        short = [0]

        def way(real):
            def ask(r, pl):
                kept = real(r, pl)
                short[0] += kept is not None
                return kept
            return ask
        for t in range(trees):
            rng = random.Random("%s-%d" % (seed, t))
            tree = Tree(self.base, rng)
            for n in ("id_rsa", "Passwords.txt", "server.pem"):          # names the guard refuses, one a safe kind
                Path(rng.choice(tree.dirs), n).touch()
            for f in rng.sample(tree.files, min(2, len(tree.files))):    # and files with two names
                n = os.path.join(rng.choice(tree.dirs), "two.txt")
                if not os.path.lexists(n):
                    os.link(f, n)
                    tree.files.append(n)
            paths = tree.files + tree.dirs + tree.links + [tree.spell(p) for p in tree.files]
            for i in range(per):
                rows = self.random_rows(tree, rng)
                make = rng.choice([
                    lambda: L.Rules(profile(rows, patterns=PATTERNS[:rng.randint(0, 1)])),
                    lambda: rules(roots=[tree.spell(rng.choice(tree.dirs)) for _ in range(2)],
                                  exclude__paths=[tree.spell(rng.choice(tree.files or tree.dirs)) for _ in range(2)])])
                state = rng.getstate()
                a = make()
                rng.setstate(state)
                b = make()
                rng.shuffle(paths)
                with mock.patch.object(L.Rules, "_plain", way(L.Rules._plain)):
                    got = self.told(a, paths) + self.told(a, self.listing(a, self.base))
                with mock.patch.object(L.Rules, "_plain", lambda r, pl: None):
                    want = self.told(b, paths) + self.told(b, self.listing(b, self.base))
                for x, y in zip(got, want):
                    self.assertEqual(x, y, (t, i, [r._asdict() for r in a.s.rows or ()], a.s.roots, a.s.exclude))
        self.assertGreater(short[0], 1000)

    def test_a_file_below_a_browser_profile_is_denied(self):
        """The mark is a file in the folder above: the file's own name and its folder's say nothing."""
        d, mark = self.at("Docs"), sorted(guard.S.BROWSER_PROFILE_MARKERS)[0]
        self.make("Docs/a.txt", "Docs/P/notes/b.txt", "Docs/P/" + mark)
        file = d + "/P/notes/b.txt"
        for r in (rules([yes(d)]), rules(roots=[d])):
            self.assertTrue(r.read(d + "/a.txt").yes)
            self.assertEqual(r.read(file).rule, L.DENIED)
            self.assertEqual(r.read(d + "/P/notes", is_dir=True).rule, L.DENIED)

    def test_a_denied_folder_with_a_file_that_may_be_read(self):
        """Of Safari's folder the guard lets three names through: the folder's no isn't the answer for those."""
        d = HOME + "/Library/Safari"
        self.make("~/Library/Safari/Bookmarks.plist", "~/Library/Safari/notes.txt")
        r = rules([yes("~/Library")])
        self.assertEqual(r.read(d, is_dir=True).rule, L.DENIED)
        self.assertEqual([r.read(os.path.join(d, n)).rule for n in ("Bookmarks.plist", "notes.txt", "Bookmarks.plist")],
                         [L.INDEXED, L.DENIED, L.INDEXED])

    def test_a_walk_judges_a_folder_once(self):
        """Counted, not timed: what a file costs in a walk doesn't grow with its depth or with the rows."""
        deep = "Docs/" + "/".join("abcdefgh")
        self.make(*["%s/%d.txt" % (deep, i) for i in range(50)])
        d = self.at("Docs")
        for r in (rules([yes(d)] + [no("%s/none%d" % (d, i)) for i in range(50)]),
                  rules(roots=[d], exclude__paths=["%s/none%d" % (d, i) for i in range(50)])):
            folder = r.place(self.at(deep))
            self.assertTrue(r.read(folder).yes)
            files = [r.child(folder, n, os.lstat(os.path.join(folder.real, n))) for n in os.listdir(folder.real)]
            looks = [0]

            def counting(real):
                def ask(*a, **k):
                    looks[0] += 1
                    return real(*a, **k)
                return ask
            with mock.patch.object(os, "lstat", counting(os.lstat)), mock.patch.object(os, "stat", counting(os.stat)), \
                    mock.patch.object(guard, "refuse_deep", counting(guard.refuse_deep)):
                self.assertTrue(all(r.read(f).yes and r.ids(f) for f in files))
            self.assertLessEqual(looks[0], 6 * len(files), r.old)

    # ---- links on the way

    def test_a_place_reached_through_a_link_in_a_left_out_folder(self):
        self.make("Sync/p/x/c.jsonl", "Sync/p/top.txt", "Left/own.txt")
        os.symlink(self.at("Sync/p"), self.at("Left/projects"))
        os.symlink(self.at("Left/projects"), self.at("chats"))    # a link to a link in a left-out folder
        os.symlink("../Sync/p/top.txt", self.at("Left/top.txt"))
        for r in (rules([yes(self.at("Sync")), no(self.at("Left"))]),
                  rules(roots=[self.at("Sync")], exclude__paths=[self.at("Left")])):
            for p in ("Left/projects/x/c.jsonl", "chats/x/c.jsonl", "Left/projects", "chats", "Left/top.txt",
                      "left/PROJECTS/x/none.jsonl"):
                if not (r.old and p.startswith("chats")):               # 0.1.6 asks the path as typed and as resolved
                    self.assertEqual(r.left_out(self.at(p)).rule, L.LEFT_OUT, (r.old, p))
            for p in ("Sync/p/x/c.jsonl", "Sync/p"):
                self.assertFalse(r.left_out(self.at(p)).yes, (r.old, p))
            self.assertTrue(r.read(self.at("Sync/p/x/c.jsonl")).yes)
        r = rules([yes(self.at("Sync")), no(self.at("Left"))])
        self.assertEqual(r.read(self.at("Left/projects/x/c.jsonl")).rule, L.LEFT_OUT)
        self.assertEqual(r.read(self.at("chats/x/c.jsonl")).rule, L.LEFT_OUT)
        back = rules([yes(self.at("Sync")), no(self.at("Left")), yes(self.at("Left/projects/x"))])
        self.assertFalse(back.left_out(self.at("Left/projects/x/c.jsonl")).yes)     # brought back through that link
        self.assertTrue(back.read(self.at("Left/projects/x/c.jsonl")).yes)
        self.assertTrue(back.left_out(self.at("Left/projects/top.txt")).yes)        # and nothing beside it

    def test_a_link_in_a_marked_folder(self):
        self.make("Sync/p/c.jsonl", "Left/" + MARKER)
        os.symlink(self.at("Sync/p"), self.at("Left/projects"))
        r = rules([yes(self.at("Sync")), yes(self.at("Left/projects"))])
        self.assertEqual(r.left_out(self.at("Left/projects/c.jsonl")).rule, L.MARKER)
        self.assertEqual(r.read(self.at("Left/projects/c.jsonl")).rule, L.MARKER)

    def test_the_move_keeps_a_place_behind_a_link_left_out(self):
        self.make("Docs/a.txt", "Sync/p/x/c.jsonl")
        os.mkdir(self.at("Left"))
        os.symlink(self.at("Sync/p"), self.at("Left/projects"))
        chat = ("conversation", self.at("Left/projects/x/c.jsonl"))
        s = profile(roots=[self.at("Docs")], exclude__paths=[self.at("Left")])
        old, new = L.Rules(s), L.Rules(L.moved(s).settings)
        self.assertEqual((old.left_out(chat[1]).yes, new.left_out(chat[1]).yes), (True, True))
        self.assertEqual(L.difference(old, new, [chat]), [])
        (c,) = L.difference(new, rules([yes(self.at("Docs"))]), [chat])
        self.assertEqual((c.kind, c.comes), ("conversation", True))

    # ---- when the disk doesn't say

    def assert_cant_tell(self, a, reason=None):
        self.assertEqual((a.known, a.rule), (False, L.CANT_TELL), a)
        for word in ("yes", "gone"):
            with self.assertRaises(L.CantTell):
                getattr(a, word)
        self.assertTrue(a.reason)
        if reason:
            self.assertEqual(a.reason, reason)

    def failing(self, *places, **k):
        """os.lstat and os.stat answer with an error at or below each of `places` (tests' paths)."""
        code, tops = k.get("code", errno.EACCES), [self.at(p) for p in places]

        def failing(real):
            def ask(p, *a, **kw):
                if any(guard._under(os.path.normpath(os.fspath(p)), t) for t in tops):
                    raise OSError(code, os.strerror(code), p)
                return real(p, *a, **kw)
            return ask
        both = mock.patch.multiple(os, lstat=failing(os.lstat), stat=failing(os.stat))
        return both

    def both_kinds(self):
        d, out = self.at("Docs"), self.at("Docs/Out")
        return (lambda: rules([yes(d), no(out)], [d])), (lambda: rules(roots=[d], exclude__paths=[out]))

    def test_a_link_whose_target_the_disk_doesnt_show(self):
        self.make("Docs/In/b.txt", "Docs/Out/c.txt")
        for n in ("b", "c"):
            os.symlink(self.at("Docs/%s/%s.txt" % ("In" if n == "b" else "Out", n)), self.at("Docs/to %s.txt" % n))
        os.symlink(self.at("Docs/none.txt"), self.at("Docs/to none.txt"))
        for make in self.both_kinds():
            for code in (errno.EACCES, errno.EPERM, errno.EIO, errno.EDEADLK, errno.ETIMEDOUT, errno.ESTALE):
                with self.failing("Docs/In/b.txt", "Docs/Out/c.txt", code=code):
                    r = make()
                    self.assert_cant_tell(r.read(self.at("Docs/to b.txt")), os.strerror(code))
                    with self.assertRaises(L.CantTell):
                        r.ids(self.at("Docs/to b.txt"))
                    a = r.read(self.at("Docs/to c.txt"))             # a row says no, whatever the disk says
                    self.assertEqual((a.yes, a.gone, a.rule, a.target.rule), (False, False, L.LINK_TARGET, L.LEFT_OUT))
                a = make().read(self.at("Docs/to none.txt"))
                self.assertEqual((a.yes, a.gone, a.rule), (False, True, L.LINK_GONE))

    def test_a_folder_that_may_not_be_searched(self):
        self.make("Docs/In/b.txt", "Docs/a.txt")
        os.symlink(self.at("Docs/In/b.txt"), self.at("Docs/to.txt"))
        os.chmod(self.at("Docs/In"), 0)
        self.addCleanup(os.chmod, self.at("Docs/In"), 0o700)
        for make in self.both_kinds():
            r = make()
            self.assert_cant_tell(r.read(self.at("Docs/to.txt")), os.strerror(errno.EACCES))
            self.assert_cant_tell(r.read(self.at("Docs/In/b.txt")), os.strerror(errno.EACCES))
            self.assert_cant_tell(r.left_out(self.at("Docs/In/b.txt")), os.strerror(errno.EACCES))
            self.assertTrue(r.read(self.at("Docs/a.txt")).yes)

    def test_a_file_the_disk_doesnt_show(self):
        """The place asked about, where nothing else on the way fails: no marker file is looked for."""
        self.make("Docs/b.txt")
        for make in (lambda: rules([yes(self.at("Docs"))], exclude__marker_file=None),
                     lambda: rules(roots=[self.at("Docs")], exclude__marker_file=None)):
            with self.failing("Docs/b.txt", code=errno.EIO):
                self.assert_cant_tell(make().read(self.at("Docs/b.txt")), os.strerror(errno.EIO))
                self.assert_cant_tell(make().left_out(self.at("Docs/b.txt")), os.strerror(errno.EIO))

    def test_a_link_to_a_volume_that_is_away(self):
        self.make("Docs/a.txt")
        os.symlink("/Volumes/hf no such disk/x.txt", self.at("Docs/to.txt"))
        for r in (rules([yes(self.at("Docs")), yes("/Volumes/hf no such disk")]), rules([yes("/")])):
            self.assert_cant_tell(r.read(self.at("Docs/to.txt")), "its volume isn't connected")

    def test_a_marker_the_disk_doesnt_show(self):
        """A marker file is a no the disk may hide: without its look, the folder can't be told to be read."""
        self.make("Docs/In/b.txt")
        for make in self.both_kinds():
            with self.failing("Docs/In/" + MARKER):
                r = make()
                self.assert_cant_tell(r.read(self.at("Docs/In/b.txt")))
                self.assert_cant_tell(r.left_out(self.at("Docs/In/b.txt")))
                self.assertFalse(r.read(self.at("Docs/Out/c.txt")).yes)

    def test_what_the_disk_doesnt_show_is_named_and_kept(self):
        self.make("Docs/a.txt", "Else/b.txt", "Old/c.txt")
        d, other, out = self.at("Docs"), self.at("Else"), self.at("Old")
        s, old = profile([yes(d), yes(other), no(out)], [d, other]), profile(roots=[d, other], exclude__paths=[out])
        with self.failing("Else", "Old", code=errno.EIO):
            for r in (L.Rules(s), L.Rules(old)):
                self.assertEqual([(x.path, x.missing, x.reason) for x in r.starts()],
                                 [(d, False, None), (other, True, os.strerror(errno.EIO))])
                self.assertEqual([(p.rule, p.row.path, p.reason) for p in r.problems()],
                                 [(L.CANT_TELL, p, os.strerror(errno.EIO)) for p in (other, out)])
                self.assert_cant_tell(r.read(other + "/b.txt"))
                self.assertTrue(r.left_out(out + "/c.txt").yes)
            self.assertEqual([(r.path, r.index) for r in L.moved(old).settings.rows],
                             [(d, True), (other, True), (out, False)])
            self.assertEqual(L.old_keys(s).keys, {"roots": [d, other], "exclude.paths": [out]})
            for item in (other + "/b.txt", ("plug", other + "/b.txt")):
                (c,) = L.difference(L.Rules(s), rules([no(other)]), [item])      # out for certain, whatever it was
                self.assertEqual((c.known, c.leaves, c.comes), (False, True, False))
                (c,) = L.difference(rules([no(other)]), L.Rules(s), [item])
                self.assertEqual((c.known, c.leaves, c.comes), (False, False, False))
            gone = rules([yes(d)], [d, other])                   # its row taken away: kept until the disk says
            self.assertEqual(L.difference(L.Rules(s), gone, [other + "/b.txt"]), [])
            self.assert_cant_tell(gone.read(other + "/b.txt"))
        self.assertTrue(L.difference(L.Rules(s), rules([yes(d)], [d, other]), [other + "/b.txt"])[0].leaves)

    def test_a_row_through_a_link_the_disk_doesnt_show(self):
        """What its folder holds is asked about by where it lies, and nothing there says that a row leads to it."""
        self.make("Real/Work/a.txt", "Docs/b.txt")
        os.mkdir(self.at("L"))
        os.symlink(self.at("Real/Work"), self.at("L/work"))
        item, row, docs = self.at("Real/Work/a.txt"), self.at("L/work"), self.at("Docs")
        s = profile([yes(docs), yes(row)], [docs])
        before = L.Rules(s)
        self.assertTrue(before.read(item).yes)
        os.chmod(self.at("L"), 0)
        self.addCleanup(os.chmod, self.at("L"), 0o700)
        r = L.Rules(s)
        self.assert_cant_tell(r.read(item), os.strerror(errno.EACCES))
        (c,) = L.difference(before, r, [item])
        self.assertEqual((c.known, c.leaves), (False, False))
        self.assertTrue(r.read(docs + "/b.txt").yes)
        self.assertEqual([(p.rule, p.row.path) for p in r.problems()], [(L.CANT_TELL, row)])

    def test_a_row_through_a_link_counts_where_the_disk_shows_it(self):
        """The two limits the contract names: problems() says both."""
        self.make("Real/Priv/a.txt", "Real/Work/b.txt")
        os.mkdir(self.at("L"))
        os.symlink(self.at("Real/Priv"), self.at("L/priv"))
        real, row = self.at("Real"), self.at("L/priv")
        out = profile([yes(real), no(row)], [real])
        self.assertEqual(L.Rules(out).read(real + "/Priv/a.txt").rule, L.LEFT_OUT)
        with self.failing("L"):
            r = L.Rules(out)
            self.assertTrue(r.read(real + "/Priv/a.txt").yes)
            self.assertEqual([(p.rule, p.row.path) for p in r.problems()], [(L.CANT_TELL, row)])
        r = rules([yes(self.at("L/work"))], [self.at("L/work")])                 # that link is missing
        self.assertEqual(r.read(real + "/Work/b.txt").rule, L.NO_ROW)
        self.assertEqual([(p.rule, p.row.path) for p in r.problems()], [(L.MISSING, self.at("L/work"))])

    def test_a_marker_beside_a_link_the_disk_doesnt_show(self):
        self.make("Docs/M/x.txt", "Real/W/a.txt", "Docs/Out/c.txt")
        d, real = self.at("Docs"), self.at("Real")
        os.symlink(self.at("Real/W"), self.at("Docs/M/w"))
        os.symlink(self.at("Docs/M/w"), self.at("chats"))
        os.symlink(self.at("Docs/Out/c.txt"), self.at("Docs/M/out.txt"))
        os.symlink(self.at("Docs/Out/c.txt"), self.at("Real/W/out.txt"))
        for r in (lambda: rules([yes(d), yes(real), no(self.at("Docs/Out"))], [d]),
                  lambda: rules(roots=[d, real], exclude__paths=[self.at("Docs/Out")])):
            self.assertFalse(r().left_out(self.at("Docs/M/w")).yes)
            with self.failing("Docs/M/" + MARKER, code=errno.EIO):
                q = r()
                self.assert_cant_tell(q.left_out(self.at("Docs/M/w")), os.strerror(errno.EIO))
                self.assertEqual(q.left_out(self.at("Docs/M/out.txt")).rule, L.LEFT_OUT)     # a row says it
                a = q.read(self.at("Docs/M/out.txt"))
                self.assertEqual((a.rule, a.row.path), (L.LINK_TARGET, d))
                self.assertFalse(q.left_out(self.at("Real/W/a.txt")).yes)
                if not q.old:                            # 0.1.6 looks for no marker file along the path as typed
                    for p in ("Docs/M/w/a.txt", "chats/a.txt", "chats"):
                        self.assert_cant_tell(q.left_out(self.at(p)), os.strerror(errno.EIO))
                    self.assert_cant_tell(q.read(self.at("Docs/M/w/a.txt")), os.strerror(errno.EIO))
                    a = q.read(self.at("Docs/M/w/out.txt"))                  # its own target says no
                    self.assertEqual((a.rule, a.row.path), (L.LINK_TARGET, real))

    # ---- files with several names

    def test_a_file_with_two_names_is_judged_by_the_one_asked(self):
        """The system names such a file by whichever name was used last, by any program."""
        self.make("Docs/a.txt", "Out/x.txt")
        os.link(self.at("Docs/a.txt"), self.at("Out/b.txt"))
        d = self.at("Docs")
        for use in ("Docs/a.txt", "Out/b.txt", "Docs/a.txt"):
            for r in (rules([yes(d), no(self.at("Out"))]), rules(roots=[d], exclude__paths=[self.at("Out")])):
                Path(self.at(use)).read_text()
                self.assertEqual(self.reads(r, "Docs/a.txt", "Out/b.txt"), ["Docs/a.txt"], (use, r.old))
                Path(self.at(use)).read_text()
                self.assertEqual([r.left_out(self.at(p)).yes for p in ("Docs/a.txt", "Out/b.txt")], [False, True])
                self.assertEqual(r.ids(self.at("docs/A.txt")), ("a.txt",), (use, r.old))     # the name its folder lists

    def test_a_file_with_two_names_while_another_process_uses_one(self):
        self.make("Docs/a.txt")
        os.mkdir(self.at("Out"))
        os.link(self.at("Docs/a.txt"), self.at("Out/b.txt"))
        code = "import sys\nprint(1, flush=True)\nwhile True:\n    for p in sys.argv[1:]:\n        open(p).close()"
        p = subprocess.Popen([sys.executable, "-I", "-c", code, self.at("Docs/a.txt"), self.at("Out/b.txt")],
                             stdout=subprocess.PIPE)
        self.addCleanup(p.stdout.close)
        self.addCleanup(p.wait)
        self.addCleanup(p.kill)
        p.stdout.readline()
        s, got = profile([yes(self.at("Docs")), no(self.at("Out"))]), collections.Counter()
        for _ in range(400):
            r = L.Rules(s)
            a, b = self.at("Docs/a.txt"), self.at("Out/b.txt")
            got[r.read(a).yes, r.read(b).yes, r.left_out(b).yes, r.id(a)] += 1
        self.assertEqual(dict(got), {(True, False, True, "a.txt"): 400})

    def test_a_left_out_file_with_other_names_is_named(self):
        self.make("Docs/a.txt", "Docs/c.txt", "Docs/plain.txt")
        os.link(self.at("Docs/a.txt"), self.at("Docs/b.txt"))
        d = self.at("Docs")
        for r in (rules([yes(d), no(d + "/a.txt"), no(d + "/plain.txt")]),
                  rules(roots=[d], exclude__paths=[d + "/a.txt", d + "/plain.txt"])):
            self.assertEqual([(p.rule, p.row.path) for p in r.problems()], [(L.HARD_LINK, d + "/a.txt")])
            self.assertEqual(self.reads(r, "Docs/a.txt", "Docs/b.txt", "Docs/c.txt"), ["Docs/c.txt"])

    # ---- rows the guard or macOS's own spellings keep from being looked at

    def test_a_left_out_row_the_guard_doesnt_look_at_is_named(self):
        self.make("Docs/a.txt", "Else/b.txt")
        d = self.at("Docs")
        os.symlink(self.at("Else/b.txt"), d + "/keychain-list")
        os.symlink(d + "/loop", d + "/loop")
        for r in (rules([yes(d), yes(self.at("Else")), no(d + "/keychain-list"), no(d + "/loop")]),
                  rules(roots=[d, self.at("Else")], exclude__paths=[d + "/keychain-list", d + "/loop"])):
            got = r.problems()
            self.assertEqual([(p.rule, p.row.path) for p in got],
                             [(L.DENIED, d + "/keychain-list"), (L.DENIED, d + "/loop")])
            self.assertTrue(all(p.reason for p in got))
            self.assertTrue(r.left_out(d + "/keychain-list").yes)
            self.assertFalse(r.read(d + "/keychain-list").yes)

    def test_rows_in_macos_own_spellings(self):
        self.make("Docs/a.txt", "Docs/Out/b.txt", "~/.ssh/k.txt")
        d, st = self.at("Docs"), os.stat(self.at("Docs/Out"))
        spelled = [x for x in ("/.nofollow%s/Out" % d, "/.resolve/0%s/Out" % d, "/.vol/%d/%d" % (st.st_dev, st.st_ino))]
        for p in spelled:
            with self.subTest(p.split("/")[1]):
                why = "it begins with /%s, a prefix of macOS's own; write the folder's usual path" % p.split("/")[1]
                self.assertEqual(guard._system_spelling(p), why)
                for row in (yes(p), no(p), {"path": "/" + p, "skip": ["*.log"]}):
                    with self.assertRaises(L.LocationsError) as c:
                        profile([yes(d), row])
                    self.assertEqual((c.exception.code, c.exception.path), ("path", row["path"]))
                    self.assertEqual(str(c.exception), "hayfind can't use your profile: `locations` has %s, and %s"
                                     % (row["path"], why))
                for r in (rules([yes(d)], exclude__paths=[p]), rules(roots=[d], exclude__paths=[p])):
                    self.assertEqual([(x.rule, x.row.path, x.reason) for x in r.problems()], [(L.DENIED, p, why)])
                    self.assertEqual(r.read(d + "/Out/b.txt").rule, L.LEFT_OUT)          # while its place is there
                    self.assertTrue(r.left_out(d + "/Out/b.txt").yes)
                    self.assertTrue(r.read(d + "/a.txt").yes)
                    self.assertEqual((r.read(p + "/b.txt").yes, r.left_out(p + "/b.txt").yes), (False, True))
                m = L.moved(profile(roots=[d, p]))
                self.assertEqual(([x.path for x in m.settings.rows], m.dropped), ([d], (p,)))
                m = L.moved(profile(roots=[d], exclude__paths=[p]))      # the usual path, which can be a row
                self.assertEqual(([(x.path, x.index) for x in m.settings.rows], m.dropped),
                                 ([(d, True), (os.path.realpath(d) + "/Out" if ".vol" in p else d + "/Out", False)],
                                  ()))
        gone = "/.vol/%d/%d" % (st.st_dev, 2 ** 62)
        m = L.moved(profile(roots=[d], exclude__paths=[gone]))
        self.assertEqual(([x.path for x in m.settings.rows], m.dropped), ([d], (gone,)))
        for p in ("/.nofollow" + d, "/.resolve/0" + d, "/.vol/%d/%d" % (st.st_dev, os.stat(d).st_ino)):
            a = rules([yes(d)]).read(p + "/a.txt")       # the guard's list of places can't find one spelled so
            self.assertEqual((a.rule, rules([yes(d)]).left_out(p + "/a.txt").rule), (L.DENIED, L.DENIED))
            self.assertIn("a prefix of macOS's own", a.reason)
        os.symlink(d + "/Out", self.at("way"))
        for p in ("/.nofollow", "/.resolve/0"):          # macOS follows no link there; the entry's usual path does
            r = rules([yes(d)], exclude__paths=[p + self.at("way")])
            self.assertEqual(r.read(d + "/Out/b.txt").rule, L.LEFT_OUT, p)
        r = rules([yes(d)], exclude__paths=["/.nofollow" + HOME + "/.ssh"])
        self.assertEqual(r.read(HOME + "/.ssh/k.txt").rule, L.DENIED)
        looked, lstat = [], os.lstat                     # and nothing in a place on the deny list is looked at
        with mock.patch.object(os, "lstat", lambda p, *a, **k: (looked.append(os.fspath(p)), lstat(p, *a, **k))[1]):
            r = rules([yes(d)], exclude__paths=["/.nofollow" + HOME + "/.ssh/k.txt"])
            self.assertTrue(r.left_out("/.nofollow" + HOME + "/.ssh/k.txt").yes)
        self.assertEqual([p for p in looked if "/.ssh/" in p], [])
        self.assertEqual(L._system_spelling("/.volumes/x"), None)
        self.assertEqual(L._system_spelling("/Other/.vol/x"), None)

    def test_an_older_root_that_is_a_file_reads_nothing(self):
        self.make("Docs/a.txt", "Docs/b.txt", "Else/c.txt")
        f, d, other = self.at("Docs/a.txt"), self.at("Docs"), self.at("Else")
        for roots in ([f, d, other], [other, f]):
            r = rules(roots=roots)
            got = sorted(n for p in ("Docs/a.txt", "Docs/b.txt", "Else/c.txt") for n in r.ids(self.at(p)))
            self.assertEqual(got, walked(roots, [], ()), roots)
            self.assertEqual((r.read(f).yes, r.ids(f)), (False, ()))
            self.assertEqual([(p.rule, p.row.path, p.folder) for p in r.problems()], [(L.FILE_ROW, f, d)])
            self.assertEqual([x.path for x in r.starts() if x.missing], [f])     # as 0.1.6: what it has of it is kept
        self.assertEqual(L.difference(rules(roots=[other, f]), rules([yes(other)], [other]), [f]), [])

    def test_nothing_in_a_denied_place_is_looked_at(self):
        home = guard.HOME_DIR
        os.makedirs(home + "/.ssh/old", exist_ok=True)
        r, asked = rules([yes(home), no(home + "/.ssh")]), []

        def spy(real):
            return lambda p, *a, **k: (asked.append(os.fspath(p)), real(p, *a, **k))[1]
        with mock.patch.object(os, "stat", spy(os.stat)), mock.patch.object(os, "open", spy(os.open)):
            a = r.read(home + "/.ssh/old/key")
            self.assertEqual((a.rule, a.row.path), (L.DENIED, home + "/.ssh"))
            self.assertTrue(r.left_out(home + "/.ssh/old/key").yes)
            r.id(home + "/.ssh/old/key"), r.names_below(home + "/.ssh/old")
        self.assertEqual([p for p in asked if ".ssh" in p], [])

    def test_nothing_is_written_or_listed(self):
        self.make("Docs/a.txt")
        with mock.patch.object(os, "listdir", side_effect=AssertionError), \
                mock.patch.object(os, "scandir", side_effect=AssertionError):
            r = rules([yes(self.at("Docs"))])
            self.assertTrue(r.read(self.at("Docs/a.txt")).yes)
            r.starts(), r.problems(), L.old_keys(r.s)
