"""test_s_mentions_settled.py: while finding files by name is off, a run that finds nothing new doesn't ask again which
files are mentioned (readers.names._Settled), and whatever could change the answer makes it ask. System's Python.

Invented files under a temp HOME; every run is a child process.
"""
from __future__ import annotations

import contextlib
import json
import os
import unittest
import zipfile

from _harness import SRC
from _mentions_checks import CLI, MentionsBase, no, yes
from _removal_checks import OLD_WHEEL

# `collect` that says how often it matched the files with every mention, and how many of those that waited it looked at.
ASKS = r'''
import json, sys
sys.path.insert(0, %r)
from hayfind import collect, mentions as M
from hayfind.readers import names as N
asked = [0, 0]
among, settle = M.among, N.Gather.settle
def counted(*a):
    asked[0] += 1
    return among(*a)
def looked(self, *a):
    self._waiting = [((lambda *b, look=w[0]: (asked.__setitem__(1, asked[1] + 1), look(*b))),) + w[1:]
                     for w in self._waiting]
    return settle(self, *a)
M.among, N.Gather.settle = counted, looked
rc = collect.main(["--json"] + sys.argv[2:])
json.dump(asked, open(sys.argv[1], "w"))
sys.exit(rc)
''' % str(SRC)

OLD = "import sys\nsys.path.insert(0, %r)\nfrom hayfind import collect\nsys.exit(collect.main(['--json']))"


class SettledBase(MentionsBase):
    def asks(self, *args):
        p, log = self.w.base / "asks.py", self.w.base / "asked.json"
        p.write_text(ASKS, encoding="utf-8")
        rc, _out, err = self.w.run(str(p), str(log), *args)
        self.assertEqual(rc, 0, err[-2000:])
        return json.loads(log.read_text())

    def quiet(self):
        """After at most two runs one asks nothing, and looks only at files called like the listed ones."""
        self.asks()
        self.asks()
        held = self.listed()
        names = {os.path.basename(p) for p in held}
        asked, looked = self.asks()
        self.assertEqual(asked, 0)
        self.assertLessEqual(looked, sum(f in names for _d, _s, fs in os.walk(str(self.home)) for f in fs))
        self.assertEqual(self.listed(), held)

    def then(self, *want):
        """The next run asks, and the list holds `want`; after it, all is quiet again."""
        self.assertEqual(self.asks()[0], 1)
        self.assertEqual(self.listed(), sorted(want))
        self.quiet()
        self.assertEqual(self.listed(), sorted(want))


class Settled(SettledBase):
    def setUp(self):
        MentionsBase.setUp(self)
        self.put("Docs/a/plan.key", "Docs/a/deck.key", "Docs/a/idle.key")
        self.note("Docs/n.md", "plan.key")
        self.settings(yes("~/Docs"), **self.off)
        self.quiet()
        self.assertEqual(self.listed(), ["Docs/a/plan.key"])

    def test_a_new_mention(self):
        self.note("Docs/n.md", "plan.key and `deck.key`")
        self.then("Docs/a/deck.key", "Docs/a/plan.key")
        self.note("Docs/m.md", "`idle.key`")
        self.then("Docs/a/deck.key", "Docs/a/idle.key", "Docs/a/plan.key")
        self.note("Docs/n.md", "none")
        self.then("Docs/a/idle.key")

    def test_a_new_file(self):
        self.put("Docs/b/plan.key")
        self.then("Docs/a/plan.key", "Docs/b/plan.key")
        self.note("Docs/plan.md", "a document")                                  # a new document alone, too
        self.assertEqual(self.asks()[0], 1)

    def test_a_renamed_file(self):
        os.rename(str(self.home / "Docs/a/idle.key"), str(self.home / "Docs/plan.key"))
        self.then("Docs/plan.key")                                               # the note's own folder counts first
        os.rename(str(self.home / "Docs/plan.key"), str(self.home / "Docs/other.key"))
        self.then("Docs/a/plan.key")

    def test_a_removed_file(self):
        self.put("Docs/plan.key")
        self.then("Docs/plan.key")
        os.unlink(str(self.home / "Docs/plan.key"))
        self.then("Docs/a/plan.key")
        self.put("Docs/plan.key")
        self.then("Docs/plan.key")
        self.forget("Docs/plan.key")                                             # one that is forgotten makes room, too
        self.then("Docs/a/plan.key")
        os.unlink(str(self.home / "Docs/a/plan.key"))
        self.asks()
        self.assertEqual(self.listed(), [])

    def test_a_changed_rule(self):
        self.put("Docs/b/plan.key")
        self.then("Docs/a/plan.key", "Docs/b/plan.key")
        self.leave_out(yes("~/Docs"), no("~/Docs/a"))
        self.assertEqual(self.asks()[0], 1)
        self.assertEqual(self.listed(), ["Docs/b/plan.key"])
        self.quiet()
        self.leave_out(yes("~/Docs"))
        self.then("Docs/a/plan.key", "Docs/b/plan.key")

    def test_the_switch(self):
        self.settings(yes("~/Docs"))
        self.asks()
        self.assertEqual(len(self.listed()), 3)
        self.settings(yes("~/Docs"), **self.off)
        self.then("Docs/a/plan.key")

    def test_forget(self):
        self.forget("Docs/a/plan.key")
        self.assertEqual(self.listed(), [])
        self.asks()
        self.assertEqual(self.listed(), [])
        self.sql("DELETE FROM forgotten")
        self.then("Docs/a/plan.key")
        self.forget("file:Docs/n.md")
        self.asks()
        self.assertEqual(self.listed(), [])

    def test_a_moved_folder(self):
        os.rename(str(self.home / "Docs"), str(self.home / "Papers"))
        rc, _out, err = self.w.run(CLI, "locations", "move", str(self.home / "Docs"), str(self.home / "Papers"),
                                   "--apply")
        self.assertEqual(rc, 0, err)
        self.then("Papers/a/plan.key")
        self.assertEqual(self.named("Papers/n.md"), ["Papers/a/plan.key"])

    def test_what_a_listed_file_is_like(self):
        """Its size and date are looked up in every run, a quiet one too."""
        with open(str(self.home / "Docs/a/plan.key"), "ab") as f:
            f.write(b"longer")
        self.assertEqual(self.asks()[0], 0)
        self.assertEqual(self.sql("SELECT size FROM names"), [((self.home / "Docs/a/plan.key").stat().st_size,)])

    def test_a_name_that_may_become_a_file(self):
        """While a mentioned name is no file (a pipe here), no run is a quiet one: the walk sees the same name after."""
        p = self.home / "Docs/a/pipe.sketch"
        os.mkfifo(str(p))
        self.note("Docs/n.md", "`plan.key` `pipe.sketch`")
        for _ in range(3):
            self.assertEqual(self.asks()[0], 1)
        os.unlink(str(p))
        self.put("Docs/a/pipe.sketch")
        self.then("Docs/a/pipe.sketch", "Docs/a/plan.key")

    def test_a_run_of_a_part_settles_nothing(self):
        self.note("Docs/n.md", "plan.key and `deck.key`")
        self.asks("--folder", str(self.home / "Docs/a"))
        self.then("Docs/a/deck.key", "Docs/a/plan.key")

    def test_a_file_only_in_icloud(self):
        """One a reader takes doesn't wait, so the walk's own finds count, too."""
        self.note("Docs/n.md", "plan.key and far.pdf")
        self.quiet()
        self.put("Docs/a/far.pdf")
        self.run_(cloud=["Docs/a/far.pdf"])
        self.assertEqual(self.listed(), ["Docs/a/far.pdf", "Docs/a/plan.key"])

    def test_a_rule_that_changes_no_file(self):
        self.leave_out(yes("~/Docs"), no("~/Docs/none"))
        self.then("Docs/a/plan.key")

    def test_where_a_short_path_starts(self):
        """The index's paths may be the same below another folder, and mean other files."""
        self.assertTrue(self.python(
            "import json\nfrom hayfind import common as C, mentions as M\ndb = C.open_index()\nold = M.basis(db)\n"
            "C.FIRST_ROOT = C.HOME / 'elsewhere'\nprint(json.dumps(old != M.basis(db)))"))

    def test_reading_all_again(self):
        self.assertEqual(self.asks("--all")[0], 1)
        self.assertEqual(self.listed(), ["Docs/a/plan.key"])
        self.quiet()


class ThroughALink(SettledBase):
    """A folder of the profile that is a link, as a syncing app makes one in the home folder."""

    def setUp(self):
        MentionsBase.setUp(self)
        self.put("Store/One/a/plan.key", "Store/Two/a/plan.key")
        self.point("One")

    def point(self, to):
        with contextlib.suppress(FileNotFoundError):
            os.unlink(str(self.home / "Box"))
        os.symlink(str(self.home / "Store" / to), str(self.home / "Box"))

    def test_a_file_mentioned_by_either_path(self):
        held = {}
        for ids in (["~/Docs"], ["~/Box"], ["~/Docs", "~/Box"]):
            for by in ("~/Box/a/plan.key", "~/Store/One/a/plan.key", "~/Store/Two/a/plan.key"):
                self.note("Docs/n.md", "`%s`" % by)
                self.settings(yes("~/Docs"), yes("~/Box"), id_roots=ids, **self.off)
                self.quiet()
                held[ids[-1], len(ids), by[2:5]] = held.get((ids[-1], len(ids), by[2:5]), []) + [len(self.listed())]
        self.assertEqual(set(map(str, held.values())), {"[1]", "[1, 0]"}, held)

    def test_a_link_that_leads_elsewhere_now(self):
        """The same files under the same names: only where the link leads has changed."""
        self.note("Docs/n.md", "`~/Store/One/a/plan.key`")
        self.settings(yes("~/Docs"), yes("~/Box"), id_roots=["~/Box"], **self.off)
        self.quiet()
        self.assertEqual(len(self.listed()), 1)
        self.point("Two")
        self.then()
        self.point("One")
        self.assertEqual(self.asks()[0], 1)
        self.assertEqual(len(self.listed()), 1)

    def test_where_the_folders_lead_is_part_of_what_a_run_goes_by(self):
        """Of itself, not only through the rules' own mark."""
        self.settings(yes("~/Docs"), yes("~/Box"), id_roots=["~/Box"], **self.off)
        self.asks()
        said = self.python("""
import json
from hayfind import common as C, mentions
db = C.open_index()
out = [mentions.basis(db)]
for value in ("{}", None):
    db.execute("DELETE FROM meta WHERE key='leads'")
    if value:
        C.meta_set(db, "leads", value)
    out.append(mentions.basis(db))
db.rollback()
print(json.dumps([out[0] != out[1], out[0] != out[2], [len(x) for x in out]]))
""")
        self.assertEqual(said[:2], [True, True], said)


@unittest.skipUnless(OLD_WHEEL, "HAYFIND_TEST_OLD_WHEEL names no 0.1.6 wheel")
class FromTheEarlierVersion(SettledBase):
    """The same with 0.1.6 on the index between two runs, and on an index it made."""

    def setUp(self):
        MentionsBase.setUp(self)
        old = self.w.base / "old"
        with zipfile.ZipFile(OLD_WHEEL) as z:
            z.extractall(str(old))
        self.old = self.w.base / "old.py"
        self.old.write_text(OLD % str(old), encoding="utf-8")
        self.put("Docs/a/plan.key", "Docs/a/deck.key")
        self.note("Docs/n.md", "plan.key")
        self.w.profile({"contract_version": 1, "roots": [str(self.home)]})

    def before(self):
        rc, _out, err = self.w.run(str(self.old))
        self.assertEqual(rc, 0, err[-2000:])

    def test_its_index(self):
        self.before()
        self.then("Docs/a/plan.key")
        self.note("Docs/n.md", "deck.key")
        self.before()
        self.then("Docs/a/deck.key")


if __name__ == "__main__":
    unittest.main()
