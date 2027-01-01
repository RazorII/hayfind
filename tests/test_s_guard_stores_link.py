"""test_s_guard_stores_link.py: hayfind's own copies of the Notes and Reminders databases stay the Apple reader's
alone when the way to them runs through a link, on the standard library alone.

    scripts/run-tests.sh test_s_guard_stores_link

The guard follows every link before it judges a path (_resolve), so a copy reaches the stores-owner rule spelled from
its real path, whatever way the state folder was named. Each layout below makes a home and a state folder in a temp
folder, one or both reached through a link, or stores/ itself a link, and names the state folder by the link or by
the real path. In each, a caller other than the Apple reader is refused a copy under every spelling of it and through
a file link in a root of its own, and the Apple reader's own code still copies a database there and reads it back. An
ordinary home, with no link, behaves as before. A plug-in reader's own folder in stores/ keeps its one owner too. A
".." after a link, and a stores/ linked only after a first look, are followed as the disk has them. What a link inside
stores/ leads to and a copy's second name (a hard link) are refused in the same way, by both walks and by the open.

Every folder is made for the test, every text is invented, and the account's home is never used. Standard library
only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import collections
import functools
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import types
import unittest
from pathlib import Path
from unittest import mock

from _harness import SRC, require_temp_home   # noqa: E402

require_temp_home("test_s_guard_stores_link")

from hayfind import common as C             # noqa: E402
from hayfind import guard as G              # noqa: E402
from hayfind import locations               # noqa: E402
from hayfind import sources                 # noqa: E402
from hayfind.readers import apple           # noqa: E402

STORE_COPY = "a store copy of hayfind's (the apple reader only)"
NAME = "NoteStore.sqlite"

# layout -> (what the links are, the state folder as named, whether a link is on the way to stores/). In the temp
# folder: real-home/, link-home -> real-home, and the state folder real-home/state, or elsewhere/ with
# real-home/state -> elsewhere.
LAYOUTS = {
    "an ordinary home": ((), "real-home/state", False),
    "home through a link, named by the link": (("home",), "link-home/state", True),
    "home through a link, named by the real path": (("home",), "real-home/state", False),
    "state through a link, named by the link": (("state",), "real-home/state", True),
    "state through a link, named by the real path": (("state",), "elsewhere", False),
    "both through links, named by both": (("home", "state"), "link-home/state", True),
    "both through links, named by the state's alone": (("home", "state"), "real-home/state", True),
    "both through links, named by the real path": (("home", "state"), "elsewhere", False),
    "stores/ itself a link": (("stores",), "real-home/state", True),
    "stores/ itself a link, in a home through one": (("home", "stores"), "link-home/state", True),
}


class Layout(object):
    """One layout on disk: `base`, the home as a user names it (`home`), C.HOME (`state`), stores/ as named
    (`stores`), its real path (`real`) and every spelling of it these links make (`spellings`)."""

    def __init__(self, test, name):
        links, state, self.linked = LAYOUTS[name]
        self.base = b = os.path.realpath(tempfile.mkdtemp(prefix="hf-sl-", dir="/tmp"))
        test.addCleanup(shutil.rmtree, b, True)
        os.makedirs(os.path.join(b, "real-home", "docs"))
        if "home" in links:
            os.symlink("real-home", os.path.join(b, "link-home"))
        self.home = os.path.join(b, "link-home" if "home" in links else "real-home")
        if "state" in links:
            os.mkdir(os.path.join(b, "elsewhere"))
            os.symlink(os.path.join(b, "elsewhere"), os.path.join(b, "real-home", "state"))
        else:
            os.mkdir(os.path.join(b, "real-home", "state"))
        self.state = os.path.join(b, state)
        self.stores = os.path.join(self.state, "stores")
        if "stores" in links:
            os.mkdir(os.path.join(b, "copies"))
            os.symlink(os.path.join(b, "copies"), self.stores)
        else:
            os.mkdir(self.stores)
        self.real = os.path.realpath(self.stores)
        ways = [os.path.join(b, w, "stores") for w in ("real-home/state", "link-home/state", "elsewhere")] + [self.real]
        self.spellings = [w for w in dict.fromkeys(ways) if os.path.isdir(w)]
        test.assertEqual(self.real != self.stores, self.linked, name)                # the layout is what it says


def in_each_layout(test):
    """The test method run once for each layout, as a subtest of its own, with hayfind's paths and the guard's home
    set to the layout's."""
    @functools.wraps(test)
    def run(self):
        for name in LAYOUTS:
            with self.subTest(layout=name):
                lay = Layout(self, name)
                with mock.patch.object(C, "HOME", Path(lay.state)), \
                        mock.patch.object(C.P, "stores", Path(lay.stores)), \
                        mock.patch.object(G, "HOME_DIR", lay.home):
                    test(self, lay)
    return run


class Case(unittest.TestCase):
    def roots(self, lay, *file_roots, **more):
        roots = {"file": [Path(r) for r in file_roots], "note": [Path(lay.stores)], "reminder": [Path(lay.stores)]}
        roots.update(more)
        return mock.patch.object(C, "ROOTS", roots)

    def put(self, lay, rel=NAME, data=b"quokka"):
        p = os.path.join(lay.real, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "wb") as f:
            f.write(data)
        return rel


def reader(module):
    """A function of a module named `module` that asks the guard: what the owner rule sees as its caller."""
    m = types.ModuleType(module)
    exec("def ask(f, *a):\n    return f(*a)\n", m.__dict__)
    return m.ask


class TestAnotherReader(Case):
    @in_each_layout
    def test_a_copy_is_refused_under_every_spelling(self, lay):
        rel = self.put(lay)
        self.put(lay, "raw/" + NAME)
        # its own root is the temp folder: every spelling of the copy is inside it, so only the owner rule refuses
        with self.roots(lay, lay.base):
            for s in lay.spellings:
                for r in (rel, "raw/" + NAME):
                    p = os.path.join(s, r)
                    with self.subTest(p=os.path.relpath(p, lay.base)):
                        for ask in (lambda f, *a: f(*a), reader("hayfind.readers.files")):
                            with self.assertRaises(G.Refused) as cm:
                                ask(G.safe_read_bytes, p)
                            self.assertIn(STORE_COPY, cm.exception.reason)

    @in_each_layout
    def test_the_resolved_path_alone_is_refused(self, lay):
        p = os.path.join(lay.real, self.put(lay))
        with self.roots(lay, lay.base):
            self.assertTrue(G._in_stores(p))
            self.assertEqual(G.refuse_deep(p), STORE_COPY)
            self.assertEqual(G.refuse_deep(p.upper()), STORE_COPY)               # as in any letter case
            self.assertEqual(G.refuse_deep(G.DATA_VOLUME + p), STORE_COPY)       # and through the data volume

    @in_each_layout
    def test_a_file_link_in_a_root_to_a_copy_is_refused_by_the_walk_and_the_open(self, lay):
        rel = self.put(lay)
        docs = os.path.join(lay.home, "docs")
        for i, s in enumerate(lay.spellings):
            os.symlink(os.path.join(s, rel), os.path.join(docs, "note-%d.md" % i))
        with open(os.path.join(docs, "a.md"), "w", encoding="utf-8") as f:
            f.write("wombat")
        for root in (lay.base, lay.home):
            refused = {}
            ctx = C.ScanCtx(full=True, known={}, stats=collections.Counter(), staging=Path(lay.base) / "staging")
            with self.roots(lay, root):
                got = [os.path.basename(p) for p, _ in G.walk(root, ctx, want=lambda n: n.endswith(".md"),
                                                              on_refuse=lambda r, w: refused.setdefault(r, w))]
                for i in range(len(lay.spellings)):
                    with self.assertRaises(G.Refused):
                        G.safe_read_bytes(os.path.join(docs, "note-%d.md" % i))
                self.assertEqual(G.safe_read_bytes(os.path.join(docs, "a.md")), b"wombat")   # a control
            self.assertEqual(sorted(set(got)), ["a.md"], refused)
            if root == lay.base:
                self.assertIn(STORE_COPY, refused.values())

    @in_each_layout
    def test_a_folder_beside_the_copies_is_read(self, lay):                               # a control
        beside = lay.real + "-notes"
        os.mkdir(beside)
        p = os.path.join(beside, "a.md")
        with open(p, "w", encoding="utf-8") as f:
            f.write("wombat")
        with self.roots(lay, lay.base):
            self.assertFalse(G._in_stores(p))
            self.assertEqual(G.safe_read_bytes(p), b"wombat")


class TestOtherNames(Case):
    """What a link inside stores/ leads to, and a second name of a copy (a hard link), are copies as well."""

    def look(self, lay, root):
        """({file name: why refused}, the names read) by walk(). walk_files() has to read the same names, and gives the
        same reasons but for a folder, which its rules may call hayfind's own without a word."""
        out = []
        for rows in (False, True):
            refused, ctx = {}, C.ScanCtx(full=True, known={}, stats=collections.Counter(),
                                         staging=Path(lay.base) / "staging")
            kw = dict(want=lambda n: n.endswith(".md"), on_refuse=lambda r, w: refused.setdefault(os.path.basename(r), w))
            if rows:
                with mock.patch.dict(os.environ, HOME=lay.home):
                    rules = locations.Rules(locations.settings({"roots": [root]}.get))
                    got = [f[1] for start in rules.starts() for f in G.walk_files(rules, start, ctx, **kw)]
            else:
                got = [p for p, _ in G.walk(root, ctx, **kw)]
            out.append((refused, sorted(os.path.basename(p) for p in got)))
        self.assertEqual(out[0][1], out[1][1])
        self.assertEqual({n: w for n, w in out[0][0].items() if n.endswith(".md")}, out[1][0])
        return out[0]

    @in_each_layout
    def test_a_second_name_of_a_copy(self, lay):
        rel, docs = self.put(lay), os.path.join(lay.home, "docs")
        os.link(os.path.join(lay.real, rel), os.path.join(docs, "note.md"))
        os.symlink("note.md", os.path.join(docs, "to-note.md"))
        with open(os.path.join(docs, "a.md"), "wb") as f:
            f.write(b"wombat")
        os.link(os.path.join(docs, "a.md"), os.path.join(docs, "b.md"))          # a control: two names, no copy
        with self.roots(lay, lay.home):
            for n in ("note.md", "to-note.md"):
                with self.assertRaises(G.Refused) as cm:
                    G.safe_read_bytes(os.path.join(docs, n))
                self.assertIn(STORE_COPY, cm.exception.reason)
            self.assertEqual(G.safe_read_bytes(os.path.join(docs, "b.md")), b"wombat")
            self.assertEqual(reader("hayfind.readers.apple")(G.safe_read_bytes, os.path.join(docs, "note.md")), b"quokka")
            self.assertEqual(self.look(lay, docs), ({"note.md": STORE_COPY, "to-note.md": STORE_COPY}, ["a.md", "b.md"]))

    @in_each_layout
    def test_where_a_link_among_the_copies_leads(self, lay):
        docs = os.path.join(lay.home, "docs")
        kept = os.path.join(docs, "kept")
        os.mkdir(kept)
        for p in (os.path.join(kept, NAME), os.path.join(kept, "k.md"), os.path.join(docs, "one.md"),
                  os.path.join(docs, "a.md")):
            with open(p, "wb") as f:
                f.write(b"quokka")
        os.symlink(kept, os.path.join(lay.real, "raw"))
        os.symlink(os.path.join(docs, "one.md"), os.path.join(lay.real, "one"))
        real = os.path.realpath(kept)
        with self.roots(lay, lay.home):
            for p in (os.path.join(real, NAME), os.path.join(real, NAME).upper(),
                      G.DATA_VOLUME + os.path.join(real, NAME), os.path.join(os.path.dirname(real), "one.md")):
                with self.subTest(p=p):
                    self.assertEqual(G.refuse_deep(p), STORE_COPY)
            for p in (os.path.join(kept, NAME), os.path.join(docs, "one.md")):
                with self.assertRaises(G.Refused):
                    G.safe_read_bytes(p)
                self.assertEqual(reader("hayfind.readers.apple")(G.safe_read_bytes, p), b"quokka")
            self.assertEqual(self.look(lay, docs), ({"kept": STORE_COPY, "one.md": STORE_COPY}, ["a.md"]))

    @in_each_layout
    def test_a_package_in_a_folder_a_link_leads_to_is_not_handed_over(self, lay):
        docs = os.path.join(lay.home, "docs")
        os.makedirs(os.path.join(docs, "kept", "a.rtfd"))
        os.makedirs(os.path.join(docs, "b.rtfd"))
        os.symlink(os.path.join(docs, "kept"), os.path.join(lay.real, "raw"))
        ctx = C.ScanCtx(full=True, known={}, stats=collections.Counter(), staging=Path(lay.base) / "staging")
        with self.roots(lay, lay.home), mock.patch.dict(os.environ, HOME=lay.home):
            rules = locations.Rules(locations.settings({
                "id_roots": [docs], "locations": [{"path": docs, "index": True}]}.get))
            got = [os.path.basename(f[1]) for start in rules.starts()
                   for f in G.walk_files(rules, start, ctx, package=lambda name, path: name.endswith(".rtfd"))]
        self.assertEqual((got, ctx.stats["refused"]), (["b.rtfd"], 1))

    @in_each_layout
    def test_a_link_to_the_home_or_above_the_copies_takes_nothing_else_along(self, lay):
        docs = os.path.join(lay.home, "docs")
        with open(os.path.join(docs, "a.md"), "wb") as f:
            f.write(b"wombat")
        for i, to in enumerate((lay.home, "/", lay.state, lay.real, "missing", "round")):
            os.symlink(to, os.path.join(lay.real, "round" if to == "round" else "l%d" % i))
        with self.roots(lay, lay.home):
            self.assertEqual(G.safe_read_bytes(os.path.join(docs, "a.md")), b"wombat")
            self.assertEqual(self.look(lay, docs), ({}, ["a.md"]))

    @in_each_layout
    def test_a_name_made_after_a_first_look(self, lay):
        rel, docs = self.put(lay), os.path.join(lay.home, "docs")
        note, a = os.path.join(docs, "note.md"), os.path.join(docs, "a.md")
        with open(a, "wb") as f:
            f.write(b"wombat")
        with self.roots(lay, lay.home):
            self.assertEqual(G.safe_read_bytes(a), b"wombat")
            self.put(lay, "raw/new.db")
            os.link(os.path.join(lay.real, "raw/new.db"), note)
            with self.assertRaises(G.Refused):
                G.safe_read_bytes(note)
            os.symlink(os.path.realpath(a), os.path.join(lay.real, "way"))
            with self.assertRaises(G.Refused):
                G.safe_read_bytes(a)
            os.unlink(os.path.join(lay.real, "way"))
            self.assertEqual(G.safe_read_bytes(a), b"wombat")
            self.assertEqual(self.look(lay, docs), ({"note.md": STORE_COPY}, ["a.md"]))

    @in_each_layout
    def test_a_plug_ins_folder_kept_elsewhere_has_its_one_owner(self, lay):
        names = {"zz-mine": "zz_mine_plugin", "zz-other": "zz_other_plugin"}
        kept = os.path.join(lay.home, "docs", "kept")
        os.mkdir(kept)
        os.mkdir(os.path.join(lay.real, "readers"))
        os.symlink(kept, os.path.join(lay.real, "readers", "zz-mine"))
        with open(os.path.join(kept, "copy.db"), "wb") as f:
            f.write(b"quokka")
        with self.roots(lay, lay.base, **{n: [Path(lay.base)] for n in names}), \
                mock.patch.object(sources, "module_of", lambda n: names.get(n, "hayfind.readers." + n)):
            p = os.path.join(kept, "copy.db")
            self.assertEqual(reader("zz_mine_plugin")(G.safe_read_bytes, p), b"quokka")
            for other in ("zz_other_plugin", "hayfind.readers.files"):
                with self.assertRaises(G.Refused) as cm:
                    reader(other)(G.safe_read_bytes, p)
                self.assertIn(STORE_COPY, cm.exception.reason)

    def test_a_folder_that_cant_be_listed(self):
        """Nobody can say what it holds: a file with two names is kept as it is and not read; one name is read."""
        lay = Layout(self, "an ordinary home")
        docs, shut = os.path.join(lay.home, "docs"), os.path.join(lay.real, "raw")
        for n in ("a.md", "b.md"):
            with open(os.path.join(docs, n), "wb") as f:
                f.write(b"wombat")
        os.link(os.path.join(docs, "a.md"), os.path.join(docs, "a2.md"))
        os.mkdir(shut, 0)
        self.addCleanup(os.chmod, shut, 0o700)
        with mock.patch.object(C.P, "stores", Path(lay.stores)), mock.patch.object(G, "HOME_DIR", lay.home), \
                self.roots(lay, lay.home):
            self.assertRaises(G.Changed, G.safe_read_bytes, os.path.join(docs, "a.md"))
            self.assertEqual(G.safe_read_bytes(os.path.join(docs, "b.md")), b"wombat")
            self.assertEqual(self.look(lay, docs), ({}, ["a.md", "a2.md", "b.md"]))

    def test_many_folders_are_looked_at_again_within_a_second(self):
        lay = Layout(self, "an ordinary home")
        for i in range(G._FOLDERS_ASKED + 1):
            os.makedirs(os.path.join(lay.real, "readers", "zz", str(i)))
        with mock.patch.object(C.P, "stores", Path(lay.stores)), mock.patch.object(G, "HOME_DIR", lay.home), \
                mock.patch.object(G, "_mark", side_effect=G._mark) as asked:
            G._stores_inside()
            first = asked.call_count
            G._stores_inside()
            self.assertEqual(asked.call_count, first)
            with mock.patch.object(G.time, "monotonic", lambda t=time.monotonic(): t + 5):
                G._stores_inside()
            self.assertGreater(asked.call_count, first)


class TestTheAppleReader(Case):
    def database(self, lay, name=NAME):
        src = os.path.join(lay.base, "live", name)
        os.makedirs(os.path.dirname(src), exist_ok=True)
        with sqlite3.connect(src) as db:
            db.execute("CREATE TABLE t (x)")
            db.execute("INSERT INTO t VALUES ('quokka')")
        db.close()
        return src

    @in_each_layout
    def test_it_makes_a_copy_and_reads_it_back(self, lay):
        src = self.database(lay)
        with self.roots(lay, lay.base):
            dst = apple.copy_store(src, NAME)
            self.assertEqual(str(dst), os.path.join(lay.stores, NAME))
            self.assertEqual(apple._read_status(dst), "ok")
            with self.assertRaises(G.Refused):                                   # and nobody else does
                G.safe_read_bytes(dst)

    @in_each_layout
    def test_it_reads_the_copies_the_job_put_in_raw(self, lay):
        rem = "Data-example.sqlite"
        raw = os.path.join(lay.real, "raw")
        os.mkdir(raw)
        for name in (NAME, rem):
            shutil.copy(self.database(lay, name), os.path.join(raw, name))
        with self.roots(lay, lay.base), mock.patch.dict(os.environ, {"HAYFIND_APPLE_RAW": "1"}), \
                mock.patch.object(C, "NOTES_DB", Path(lay.base) / "live" / NAME):
            self.assertEqual(apple.probe("note", fresh=True), "ok")
            self.assertEqual(apple.probe("reminder", fresh=True), "ok")
        self.assertTrue(os.path.isfile(os.path.join(lay.real, NAME)))
        self.assertTrue(os.path.isfile(os.path.join(lay.real, rem)))

    @in_each_layout
    def test_it_is_let_through_under_every_spelling(self, lay):
        ask = reader("hayfind.readers.apple")
        rel = self.put(lay)
        with self.roots(lay, lay.base):
            for s in lay.spellings:
                p = os.path.join(s, rel)
                with self.subTest(p=os.path.relpath(p, lay.base)):
                    self.assertIsNone(ask(G.refuse_deep, p))
                    self.assertEqual(ask(G.safe_read_bytes, p), b"quokka")


class TestOwners(Case):
    @in_each_layout
    def test_a_plugins_own_folder_keeps_its_one_owner(self, lay):
        names = {"zz-mine": "zz_mine_plugin", "zz-other": "zz_other_plugin"}
        rel = self.put(lay, "readers/zz-mine/copy.db")
        more = {n: [Path(lay.base)] for n in names}
        with self.roots(lay, lay.base, **more), \
                mock.patch.object(sources, "module_of", lambda n: names.get(n, "hayfind.readers." + n)):
            for p in (os.path.join(lay.stores, rel), os.path.join(lay.real, rel)):
                self.assertEqual(reader("zz_mine_plugin")(G.safe_read_bytes, p), b"quokka")
                for other in ("zz_other_plugin", "hayfind.readers.files"):
                    with self.assertRaises(G.Refused):
                        reader(other)(G.safe_read_bytes, p)

    @in_each_layout
    def test_the_owners_are_the_same_under_each_spelling(self, lay):
        rel = self.put(lay)
        with self.roots(lay, lay.base):
            for s in (lay.stores, lay.real):
                self.assertEqual(G._store_owners(os.path.join(s, rel)), {"hayfind.readers.apple"})

    @in_each_layout
    def test_a_registry_that_cant_answer_gives_no_owner(self, lay):
        p = os.path.join(lay.real, self.put(lay))
        with self.roots(lay, lay.base), mock.patch.object(sources, "module_of", side_effect=RuntimeError("no")):
            self.assertEqual(reader("hayfind.readers.apple")(G.refuse_deep, p), STORE_COPY)

    def test_a_link_moved_while_the_process_runs_is_followed(self):
        lay = Layout(self, "state through a link, named by the link")
        new = os.path.join(lay.base, "moved")
        os.makedirs(os.path.join(new, "stores"))
        with mock.patch.object(C.P, "stores", Path(lay.stores)), self.roots(lay, lay.base):
            p = os.path.join(new, "stores", NAME)
            self.assertIsNone(G.refuse_deep(p))
            os.unlink(lay.state)
            os.symlink(new, lay.state)
            self.assertEqual(G.refuse_deep(p), STORE_COPY)

    @in_each_layout
    def test_a_plug_in_with_a_named_place_opens_its_own_copy(self, lay):
        """The place a plug-in names is its own folder in stores/, and no other root holds the copy."""
        names = {"zz-mine": "zz_mine_plugin", "zz-other": "zz_other_plugin"}
        p = os.path.join(lay.stores, self.put(lay, "readers/zz-mine/copy.db"))
        roots = {"zz-mine": [Path(os.path.dirname(p))], "zz-other": []}
        with mock.patch.object(C, "ROOTS", roots), mock.patch.object(sources, "module_of", names.get):
            self.assertEqual(reader("zz_mine_plugin")(G.safe_read_bytes, p), b"quokka")
            with self.assertRaises(G.Refused) as cm:
                reader("zz_other_plugin")(G.safe_read_bytes, p)
            self.assertIn(STORE_COPY, cm.exception.reason)

    @in_each_layout
    def test_a_root_that_is_a_link_to_anothers_folder_owns_nothing_there(self, lay):
        """A root is moved between the folder's spellings by its text, never resolved: resolved, this one would be the
        other plug-in's folder."""
        names = {"zz-mine": "zz_mine_plugin", "zz-other": "zz_other_plugin"}
        rel = self.put(lay, "readers/zz-other/copy.db")
        self.put(lay, "readers/zz-mine/own.db")
        peek = os.path.join(lay.stores, "readers", "zz-mine", "peek")
        os.symlink(os.path.join("..", "zz-other"), peek)
        with self.roots(lay, **{"zz-mine": [Path(peek)], "zz-other": []}), \
                mock.patch.object(sources, "module_of", names.get):
            for s in (lay.stores, lay.real):
                p = os.path.join(s, rel)
                with self.subTest(p=os.path.relpath(p, lay.base)):
                    self.assertEqual(reader("zz_mine_plugin")(G.refuse_deep, p), STORE_COPY)
                    self.assertIsNone(reader("zz_other_plugin")(G.refuse_deep, p))               # a control

    def test_a_stores_folder_linked_after_a_first_look_is_found(self):
        base = os.path.realpath(tempfile.mkdtemp(prefix="hf-sl-", dir="/tmp"))
        self.addCleanup(shutil.rmtree, base, True)
        stores, first, then = (os.path.join(base, n) for n in ("stores", "first", "then"))
        os.mkdir(first)
        os.mkdir(then)
        with mock.patch.object(C.P, "stores", Path(stores)), mock.patch.object(C, "ROOTS", {}):
            self.assertIsNone(G.refuse_deep(os.path.join(first, "a.md")))                        # not made yet
            os.symlink(first, stores)
            self.assertEqual(G.refuse_deep(os.path.join(first, "a.md")), STORE_COPY)
            os.unlink(stores)
            os.symlink(then, stores)
            self.assertEqual(G.refuse_deep(os.path.join(then, "a.md")), STORE_COPY)
            self.assertIsNone(G.refuse_deep(os.path.join(first, "a.md")))                        # no longer the copies'

    def test_the_folder_the_disk_reaches_is_the_one_guarded(self):
        """A state folder spelled way/../state, `way` a link to disk/x: the disk takes ".." after the link, so the
        copies are in disk/state, not in the state/ the text alone collapses to."""
        base = os.path.realpath(tempfile.mkdtemp(prefix="hf-sl-", dir="/tmp"))
        self.addCleanup(shutil.rmtree, base, True)
        for d in ("disk/x", "disk/state/stores/raw", "docs"):
            os.makedirs(os.path.join(base, d))
        os.symlink(os.path.join("disk", "x"), os.path.join(base, "way"))
        stores = os.path.join(base, "way", "..", "state", "stores")
        copy = os.path.join(base, "disk", "state", "stores", "raw", NAME)
        with open(copy, "wb") as f:
            f.write(b"quokka")
        link = os.path.join(base, "docs", "n.md")
        os.symlink(copy, link)
        self.assertEqual(os.path.realpath(stores), os.path.dirname(os.path.dirname(copy)))       # a control
        roots = {"file": [Path(base)], "note": [Path(stores)]}
        with mock.patch.object(C.P, "stores", Path(stores)), mock.patch.object(C, "ROOTS", roots):
            self.assertEqual(G.refuse_deep(copy), STORE_COPY)
            for p in (copy, link):
                with self.subTest(p=p), self.assertRaises(G.Refused) as cm:
                    G.safe_read_bytes(p)
                self.assertIn(STORE_COPY, cm.exception.reason)
            self.assertIsNone(reader("hayfind.readers.apple")(G.refuse_deep, copy))              # the owner keeps it
            self.assertEqual(reader("hayfind.readers.apple")(G.safe_read_bytes, copy), b"quokka")

    def test_an_ordinary_home_has_one_spelling(self):
        lay = Layout(self, "an ordinary home")
        with mock.patch.object(C.P, "stores", Path(lay.stores)):
            self.assertEqual(G._stores_spellings(), (lay.stores,))


class TestFreshProcess(Case):
    """The paths as a process makes them itself, from HOME alone, from HAYFIND_HOME, or both."""

    PROBE = ("import json, sys, types\nsys.path.insert(0, %r)\n"
             "from pathlib import Path\nfrom hayfind import common as C, guard as G\n"
             "C.ROOTS = {'file': [Path(sys.argv[1])], 'note': [C.P.stores]}\n"
             "m = types.ModuleType('hayfind.readers.apple')\n"
             "exec('def ask(f, p):\\n    return f(p)', m.__dict__)\n"
             "def tried(ask, p):\n"
             "    try:\n        return ask(G.safe_read_bytes, p).decode()\n"
             "    except G.Refused as e:\n        return 'refused: ' + e.reason\n"
             "p = str(C.P.stores / %r)\n"
             "print(json.dumps([p, tried(m.ask, p)] + [tried(lambda f, q: f(q), q) for q in [p] + sys.argv[2:]]))\n")

    def test_the_rule_holds_as_the_environment_names_the_folders(self):
        base = os.path.realpath(tempfile.mkdtemp(prefix="hf-sl-", dir="/tmp"))
        self.addCleanup(shutil.rmtree, base, True)
        real, home = os.path.join(base, "real-home"), os.path.join(base, "link-home")
        away, link = os.path.join(base, "elsewhere"), os.path.join(base, "link-state")
        for d in (os.path.join(real, ".hayfind"), away):
            os.makedirs(os.path.join(d, "stores"))
            with open(os.path.join(d, "stores", NAME), "w", encoding="utf-8") as f:
                f.write("quokka")
        os.symlink(real, home)
        os.symlink(away, link)
        for h, state, at in ((real, None, real + "/.hayfind"), (home, None, real + "/.hayfind"),
                             (real, link, away), (home, link, away), (home, away, away),
                             (home, home + "/.hayfind", real + "/.hayfind")):
            with self.subTest(home=os.path.basename(h), state=state and os.path.relpath(state, base)):
                env = {"HOME": h, "PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "LANG": "en_US.UTF-8", "TMPDIR": base,
                       "HAYFIND_NO_AUTODEPLOY": "1", "HAYFIND_FAKE_MODELS": "1"}
                if state:
                    env["HAYFIND_HOME"] = state
                r = subprocess.run([sys.executable, "-I", "-B", "-c", self.PROBE % (str(SRC), NAME), base,
                                    os.path.join(at, "stores", NAME)], capture_output=True, text=True, env=env,
                                   cwd=base, timeout=120)
                self.assertEqual(r.returncode, 0, r.stderr[-2000:])
                named, by_apple, by_name, by_real = json.loads(r.stdout)
                self.assertEqual(named, os.path.join(state or h + "/.hayfind", "stores", NAME))
                self.assertEqual(by_apple, "quokka")
                self.assertIn(STORE_COPY, by_name)
                self.assertIn(STORE_COPY, by_real)


if __name__ == "__main__":
    unittest.main()
