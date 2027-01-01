"""test_s_archive_rules.py: what takes the files in an archive out of the index, and what makes their text anew.

    scripts/run-tests.sh test_s_archive_rules

- Inside: the person's rules, hidden and never-read names, the marker file and a browser's profile, in an archive.
- Again: a new version of a reader (the re-derive gate) reaches the files in archives.
- Commands: `exclude`, `forget`, `locations move` and the index runs, end to end, by programs of their own. They run on a
  copy of the package in which nothing puts a reader behind the wall (the suite runs in one).

Every file is invented. stdlib only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import collections
import json
import os
import random
import shutil
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from _harness import SRC, require_temp_home                                      # noqa: E402

require_temp_home("test_s_archive_rules")

import _removal_checks as RC                                                     # noqa: E402
import test_s_archive_members as TM                                              # noqa: E402
from test_s_archive_members import note, sheet                                   # noqa: E402
from test_s_collect import C, files_reader as F                                  # noqa: E402
import _reader_process as RP                                                     # noqa: E402
from _sheet_files import xlsx                                                    # noqa: E402
from test_s_reader_archive import zipped                                         # noqa: E402
from hayfind import denylist, derived as D, guard as G, locations as LO, members as MB, moving     # noqa: E402
from hayfind import plan, profile_store as PS, removal, settled                 # noqa: E402
from hayfind.readers import child, formats as FM, in_archive as IN, kinds as K, runner as RUN     # noqa: E402

no, yes = RC.no, RC.yes


def quiet(*_a, **_kw):
    pass


class Rows(TM.Case):
    def setUp(self):
        super().setUp()
        self.rows()

    def rows(self, *more, **kw):
        """The rules from here on: the root is read, and these rows below it."""
        root = str(self.t.files_root)
        self.rules = {"contract_version": 2, "id_roots": [root], "exclude.patterns": kw.get("patterns", []),
                      "exclude.marker_file": kw.get("marker", ".hayfind-ignore"), "locations": [{"path": root, "index": True}]
                      + [dict(r, path=os.path.join(root, r["path"])) for r in more]}

    def run_(self, **kw):
        with mock.patch.dict(C.SETTINGS, self.rules):
            return super().run_(**kw)


class Inside(Rows):
    def left(self, *names, **kw):
        """Which of these files in one archive have an entry, after a run with these settings."""
        self.put("x.zip", [(n, b"" if n.endswith("/") else note("leek")) for n in names])
        if kw:
            self.rows(**kw)
        self.run_()
        got = set(self.inside())
        self.nowhere_named([n for n in names if n not in got])
        return got

    def nowhere_named(self, names):
        text = self.text("x.zip") + json.dumps(self.extra("file:x.zip"))
        for n in names:
            self.assertNotIn(os.path.basename(n.rstrip("/")), text)

    def test_the_persons_names_and_patterns(self):
        got = self.left("a.txt", "Private/b.txt", "deep/Private/c.txt", "deep/d.draft.txt", "Private.txt", "e.DRAFT.txt",
                        patterns=["*.draft.txt", "private"])
        self.assertEqual(got, {"a.txt", "Private.txt"})
        self.assertEqual(self.extra("file:x.zip")["members_left"], 4)

    def test_other_rules_have_it_listed_again(self):
        self.assertEqual(self.left("a.txt", "b.draft.txt"), {"a.txt", "b.draft.txt"})
        self.run_()
        self.assertEqual(self.spy.opened, 0)
        self.rows(patterns=["*.draft.txt"])
        self.run_()
        self.assertEqual((self.spy.opened, self.spy.taken, set(self.inside())), (1, [], {"a.txt"}))
        self.nowhere_named(["b.draft.txt"])
        self.run_()
        self.assertEqual(self.spy.opened, 0)
        self.rows()
        self.run_()
        self.assertEqual((self.spy.taken, set(self.inside())), (["b.draft.txt"], {"a.txt", "b.draft.txt"}))

    def test_folder_names(self):
        with mock.patch.object(F, "SKIP_DIRS", F.SKIP_DIRS | {"Attic"}):
            self.assertEqual(self.left("a.txt", "Attic/b.txt", "deep/Attic/d.txt", "Attic.txt"), {"a.txt", "Attic.txt"})

    def test_a_row_above_the_archive(self):
        for name in ("box/x.zip", "y.zip"):
            self.put(name, [("a.txt", note("leek")), ("b.draft.txt", note("chard"))])
        self.rows({"path": "box", "skip": ["*.draft.txt"]})
        self.run_()
        self.assertEqual((set(self.inside("box/x.zip")), set(self.inside("y.zip"))), ({"a.txt"}, {"a.txt", "b.draft.txt"}))

    def test_two_rows_for_one_folder(self):
        """As for a folder on the disk, the one that leaves it out counts."""
        self.put("x.zip", [("a.txt", note("leek"))])
        self.put("T/in/a.txt", note("chard"))
        for first in (True, False):
            self.rows(*[{"path": top + "/in", "index": i} for top in ("T", "x.zip") for i in (first, not first)])
            with mock.patch.dict(C.SETTINGS, self.rules):
                r = F.new_rules()
                self.assertIs(r.read(self.path("T/in/a.txt")).yes, False)
                self.assertIsNotNone(r.within(self.path("x.zip"))("in/a.txt"))

    def test_a_kind_that_can_be_read_from_now_on(self):
        self.put("x.zip", [("a.txt", note("leek")), ("beds.xlsx", sheet([[b, "North"] for b in TM.BEDS], self.t.dir))])
        with mock.patch.object(FM, "on", lambda _real=FM.on: {e: k for e, k in _real().items() if e != ".xlsx"}):
            self.run_()
        self.assertEqual(set(self.inside()), {"a.txt"})
        self.run_()
        self.assertEqual(set(self.inside()), {"a.txt", "beds.xlsx"})

    def test_what_is_never_read(self):
        got = self.left("a.txt", ".hidden/b.txt", ".c.txt", "node_modules/d.txt", ".ssh/e.txt", "id_rsa", "home/.aws/f.txt",
                        "credentials.json", "Library/Caches/g.txt", "deep/.git/h.txt", "__MACOSX/i.txt", ".SSH/j.txt",
                        "Vault.opvault/k.txt")
        self.assertEqual(got, {"a.txt", "Library/Caches/g.txt"})

    def test_a_row_below_what_is_never_read(self):
        """An indexed row brings back what a name leaves out, and nothing that is never read: the rules already refuse
        such a row, and Inside asks for itself."""
        self.put("x.zip", [("a.txt", note("leek"))])
        self.rows({"path": "x.zip/.old/in", "index": True})
        with mock.patch.dict(C.SETTINGS, self.rules):
            r = F.new_rules()
            row = r.within(self.path("x.zip"))._below[".old/in"]
            inside = LO.Inside(r, [], {".ssh/in": row, ".old/in": row})
        self.assertEqual([inside(n) is None for n in (".old/in/a.txt", ".ssh/in/a.txt", ".ssh/in/on/a.txt")], [True, False, False])

    def test_as_the_same_files_in_a_folder(self):
        """Under random rules, an archive's files are the ones that are read when it is unpacked."""
        rng = random.Random("members")
        folders = ["Work", "work2", "Private", "node_modules", ".ssh", ".git", "Notes.app", "a b", "Caf" + chr(0xe9), "dist",
                   "Pics.photoslibrary", "venv", "Old.bundle", "Library"]
        names = ["a.txt", "b.md", "Read.TXT", "c.draft.txt", ".dot.txt", "id_rsa", "Logins.txt", "credentials.json", "x.html",
                 "na%sve.txt" % chr(0xef), "keys.pem.txt", ".hayfind-ignore"]
        patterns = ["*.md", "*.TXT", "work", "x*", "*.draft.*", "n?" + chr(0xef) + "ve*", "CAF" + chr(0xc9), "a b"]
        seen = collections.Counter()
        for n in range(12):
            files = {}
            for _ in range(40):
                at = "/".join(rng.sample(folders, rng.choice([0, 1, 1, 2, 3])) + [rng.choice(names[:-1] if rng.random() < .97
                                                                                             else names)])
                files[at] = note("leek %d" % len(files))
            every = sorted({d.rpartition("/")[0] for d in files} - {""})
            dirs = [d for d in every if ".ssh" not in d]
            rows = [dict([("path", d)] + rng.choice([[("index", False)], [("skip", rng.sample(patterns, 2))]]))
                    for d in rng.sample(dirs, 4)]
            some = {"patterns": rng.sample(patterns, rng.randint(0, 2)), "marker": rng.choice([None, ".hayfind-ignore"])}
            for d, data in files.items():
                with open(self.path("T%d/%s" % (n, d)), "wb") as f:
                    f.write(data)
            self.put("T%d.zip" % n, list(files.items()))
            self.rows(*[dict(r, path="T%d%s/%s" % (n, x, r["path"])) for r in rows for x in ("", ".zip")], **some)
            self.run_()
            for _ in range(10):                          # and of read rows below those that are left out, by the rules alone
                more = [dict([("path", d), ("index", rng.random() < .5), ("skip", rng.sample(patterns, rng.randint(0, 1)))])
                        for d in rng.sample(every, 6)]
                self.rows(*[dict(r, path="T%d%s/%s" % (n, x, r["path"])) for r in more for x in ("", ".zip")],
                          **dict(some, marker=None))
                with mock.patch.dict(C.SETTINGS, self.rules):
                    r = F.new_rules()
                    inside = r.within(self.path("T%d.zip" % n))
                    for d in files:
                        a = r.read(self.path("T%d/%s" % (n, d)))
                        self.assertEqual(inside(d) is None, a.yes, (d, more, some, a))
                        seen["by a row below %s" % a.yes] += 1
            top = "file:T%d/" % n
            loose = {d[len(top):] for d in self.t.docs("file") if d.startswith(top)}
            self.assertEqual(set(self.inside("T%d.zip" % n)), loose, (rows, some))
            seen["read"] += len(loose)
            seen["not"] += len(files) - len(loose)
        self.assertGreater(min(seen.values()), 60, seen)

    def test_what_the_rules_leave_out_now_goes_with_the_removal_step(self):
        """Not with the archive's new list: the limit on deletes would have no say."""
        for i in range(30):
            self.put("%02d.zip" % i, [("a.txt", note("leek %d" % i)), ("b.draft.txt", note("chard %d" % i)),
                                      ("in.zip", zipped([("c.draft.txt", note("fennel %d" % i))]))])
        self.run_()
        before = self.t.docs("file")
        self.rows(patterns=["*.draft.txt"])
        self.assertEqual(self.run_()["docs_kept_left_out"], 30)     # one for each archive
        self.assertEqual(self.t.docs("file"), before)
        self.run_(allow_deletes=True)
        self.assertEqual([d for d in self.t.docs("file") if "draft" in d], [])

    def test_where_the_archive_cant_be_asked_about_its_files_stay(self):
        self.left("a.draft.txt")
        self.rows(patterns=["*.draft.txt"])
        with mock.patch.dict(C.SETTINGS, self.rules), self.t.db() as db:
            asked = "file:x.zip//a.draft.txt", "file", "x.zip", "{}"
            self.assertEqual(removal.Judge(db, F.new_rules()).ask(*asked), removal.RULE)
            with mock.patch.object(removal.Judge, "_file", lambda *_a: removal.UNSURE):
                self.assertEqual(removal.Judge(db, F.new_rules()).ask(*asked), removal.UNSURE)
            never = ("file:x.zip//.ssh/a.txt",) + asked[1:]
            self.assertEqual(removal.Judge(db, F.new_rules()).ask(*never), removal.REFUSED)

    def test_the_files_inside_dont_raise_the_limit(self):
        for i in range(10):
            self.put("%d.zip" % i, [("%d.txt" % n, note("leek %d %d" % (i, n))) for n in range(4)] + [
                ("%s.txt" % ("b.draft" if i < 6 else "b"), note("chard %d" % i))])
        self.run_()
        self.rows(patterns=["*.draft.txt"])
        with mock.patch.object(C, "DELETE_CAP", (5, .5)):
            self.assertEqual(self.run_()["docs_kept_left_out"], 6)
            self.rows()
            for i in range(6):
                os.rename(self.path("%d.zip" % i), self.path("%d.away" % i))
            self.assertEqual(self.run_()["deletes_refused_cap"], 6)
            for i in range(6):
                os.rename(self.path("%d.away" % i), self.path("%d.zip" % i))
            for i in (8, 9):                             # and those of an archive that is gone don't use it up
                os.unlink(self.path("%d.zip" % i))
            self.rows({"path": "0.zip", "index": False}, {"path": "1.zip", "index": False}, {"path": "2.zip", "index": False})
            got = self.run_()
            self.assertEqual((got["docs_kept_left_out"], got.get("deletes_refused_cap", 0)), (0, 0))
            self.assertEqual({d[5:10] for d in self.t.docs("file") if ".zip" in d}, {"%d.zip" % i for i in range(3, 8)})

    def test_going_back_to_a_profile_in_its_old_form(self):
        """What an undo counts: the older rules are asked about the names inside, too."""
        self.left("a.txt")
        with mock.patch.dict(C.SETTINGS, self.rules):
            now = F.new_rules()
        old = LO.Rules(now.s._replace(rows=None, roots=(str(self.t.files_root),), patterns=()))
        with self.t.db() as db:
            ask = plan._asker(db, old, now)[1]
            got = [ask("file:x.zip//" + n, "file", self.path("x.zip"), None) for n in ("a.txt", "node_modules/a.txt", ".ssh/a.txt")]
        self.assertEqual(got, [None, removal.RULE, removal.REFUSED])

    def test_which_settings_look_into_archives(self):
        """One without a word about it does, and one that says anything else than true doesn't."""
        said = {}
        for v in (None, True, False, "off", 0, ""):
            get = dict({"contract_version": 2, "id_roots": ["/u"], "locations": [{"path": "/u", "index": True}]},
                       **({} if v is None else {"archives": v})).get
            s = LO.settings(get)
            said[repr(v)] = s.archives
            self.assertEqual(LO.fingerprint(s) == LO.fingerprint(s._replace(archives=True)), s.archives)
        self.assertEqual(said, {"None": True, "True": True, "False": False, "'off'": False, "0": False, "''": False})
        kept, real = [], json.dumps                      # a yes from before there was a choice still holds
        with mock.patch.object(LO.json, "dumps", lambda x, **kw: kept.append("archives" in x) or real(x, **kw)):
            for on in (True, False):
                LO.fingerprint(s._replace(archives=on))
        self.assertEqual(kept, [False, True])
        off = LO.Rules(s, disk=False)
        for name, one in (("a.zip", True), ("a.tar.gz", True), ("a.md", False), ("a.docx", False), ("a", False)):
            said = off.left_inside("/u/" + name, "file:" + name)
            self.assertEqual(said is not None and said.rule == LO.ARCHIVES_OFF, one, name)
        self.assertEqual(off.left_inside("/u/a.zip", "file:a.zip//b.md").rule, LO.ARCHIVES_OFF)

    def test_the_disk_is_asked_once_about_all_files_of_an_archive(self):
        asked, p = [], self.path("x.zip")
        rows = [("note", json.dumps({"run": "r", "files": 2, "rules": "h"}), None), ("run", "r", None), ("file", p, "file:x.zip"),
                ("file", p, "file:x.zip//a.txt")]
        with mock.patch.object(settled, "_same_disk", lambda files, *_a: asked.append(list(files)) or True):
            self.assertTrue(settled.holds(rows, [], "h", None, None))
        self.assertEqual(asked, [[(p, "file:x.zip")]])

    def test_a_marker_file(self):
        mark = ".hayfind-ignore"
        self.assertEqual(self.left("a.txt", "b/c.txt", "b/" + mark, "b/d/e.txt", "bc/f.txt"), {"a.txt", "bc/f.txt"})
        self.assertEqual(self.left("a.txt", "b/" + mark.upper(), "B/c.txt"), {"a.txt"})
        self.assertEqual(self.left("a.txt", mark, "b/c.txt"), set())
        self.assertEqual(self.left("a.txt", "b/" + mark, "b/c.txt", marker=None), {"a.txt", "b/c.txt"})

    def test_a_marker_that_is_an_empty_folder(self):
        mark = ".hayfind-ignore"
        self.assertEqual(self.left("a.txt", "b/%s/" % mark, "b/c.txt", "b/d/e.txt"), {"a.txt"})
        self.assertEqual(self.left("a.txt", "b/%s/" % mark, "b/c.txt", marker=None), {"a.txt", "b/c.txt"})
        self.assertEqual(self.left("a.txt", "b/.git/", "b/c.txt"), {"a.txt", "b/c.txt"})
        self.assertEqual(self.left("a.txt", "b/%s/sub.d/" % mark, "b/c.txt", marker=mark), {"a.txt"})
        self.assertEqual(self.left("a.txt", "b/KEEPOUT/", "b/c.txt"), {"a.txt", "b/c.txt"})
        self.assertEqual(self.left("a.txt", "b/KEEPOUT/", "b/c.txt", marker="keepout"), {"a.txt"})

    def test_a_marker_whose_name_leads_up(self):
        """Nobody knows whose folder it is, so nothing is read. Any other hidden file says nothing."""
        mark = ".hayfind-ignore"
        for name in ("a/../b/" + mark, "../" + mark, "a/../b/%s/" % mark, "a/../.d/b/" + mark, "../%s/x.txt" % mark):
            self.assertEqual(self.left("a.txt", name, "b/c.txt"), set(), name)
        self.assertEqual(self.left("a.txt", "../b/.other", "b/c.txt"), {"a.txt", "b/c.txt"})

    def test_a_marker_that_is_locked_or_behind_the_end_of_the_list(self):
        for more, marks, there in ((0, [], {"a.txt", "b/c.txt"}), (3, ["b/.hayfind-ignore"], {"a.txt"}), (3, None, set()),
                                   (3, ["../.hayfind-ignore"], set()), (3, [], {"a.txt", "b/c.txt"})):
            with self.subTest(more=more, marks=marks):
                self.spy.listed = lambda m, more=more, marks=marks: m._replace(more=more, marks=marks)
                self.put("x.zip", [("a.txt", note("leek")), ("b/c.txt", note("chard %s%s" % (more, marks)))])
                self.run_()
                self.assertEqual(set(self.inside()), there)
                self.assertEqual(bool(self.extra("file:x.zip").get("truncated")), more > 0)
        self.spy.listed = lambda m: m._replace(members=[x._replace(why="locked") if x.name.startswith("b/.h") else x
                                                        for x in m.members])
        self.put("x.zip", [("a.txt", note("leek")), ("b/.hayfind-ignore", b""), ("b/c.txt", note("chard"))])
        self.run_()
        self.assertEqual(set(self.inside()), {"a.txt"})

    def test_a_marker_of_another_name_isnt_looked_for_behind_the_end(self):
        """The reader looks for known names only; for another one, a list that ends early is no answer."""
        self.spy.listed = lambda m: m._replace(more=3, marks=[])
        self.assertEqual(self.left("a.txt", marker="keep-out"), set())

    def test_a_browsers_profile(self):
        marker = sorted(denylist.BROWSER_PROFILE_MARKERS)[0]
        self.assertEqual(self.left("a.txt", "p/" + marker, "p/notes.txt", "p/q/more.txt"), {"a.txt"})
        self.assertEqual({G.folded(x) for x in denylist.BROWSER_PROFILE_MARKERS}, set(child.PROFILE))

    def test_an_archive_in_it_is_asked_about_like_a_folder(self):
        self.put("x.zip", [("Private/in.zip", zipped([("a.txt", note("leek"))])),
                           ("in.zip", zipped([("Private/b.txt", note("chard")), ("c.txt", note("fennel"))])),
                           ("Private.zip", zipped([("d.txt", note("celery"))]))])
        self.rows(patterns=["private", "private.zip"])
        self.run_()
        self.assertEqual(set(self.inside()), {"in.zip//c.txt"})
        self.rows({"path": "x.zip/in.zip/Private", "index": False}, {"path": "x.zip/c.txt", "index": False})
        self.run_()
        self.assertEqual(set(self.inside()), {"in.zip//c.txt", "Private/in.zip//a.txt", "Private.zip//d.txt"})
        self.assertNotIn("Private/b.txt", self.spy.taken)

    def test_a_forgotten_archive_is_never_opened(self):
        self.put("x.zip", [("a.txt", note("larkspur"))])
        self.put("y.zip", [("b.txt", note("billhook"))])
        self.run_()
        with self.t.db() as db:
            db.execute("INSERT INTO forgotten(path, doc_id, at) VALUES ('x.zip', 'file:x.zip', 'now')")
            removal.remove(db, ["file:x.zip"])
        self.assertEqual({d for d in self.t.docs("file") if ".zip" in d}, {"file:y.zip", "file:y.zip//b.txt"})
        self.put("x.zip", [("a.txt", note("quincewort"))])
        staged = []
        with mock.patch.object(F, "_stage", lambda p, *a, _real=F._stage, **kw: staged.append(p) or _real(p, *a, **kw)):
            self.run_()
        self.assertEqual((self.spy.opened, staged), (0, []))
        self.assertEqual({d for d in self.t.docs("file") if "x.zip" in d}, set())


class Again(Rows):
    def newer(self, **rules):
        """New versions of the readers' rules from here on."""
        real = FM._rules
        RP.patch(self, FM, "_rules", lambda module: rules.get(module) or real(module))

    def again(self, doc_id, staging):
        with mock.patch.dict(C.SETTINGS, self.rules):
            return F.rederive(doc_id, staging)

    def queue(self):
        with sqlite3.connect(str(D.path())) as con:
            return dict(con.execute("SELECT state, count(*) FROM rederive_queue GROUP BY state"))

    def test_a_new_version_reaches_the_files(self):
        beds = [[b, "North"] for b in TM.BEDS]
        self.put("x.zip", [("beds.xlsx", sheet(beds, self.t.dir)), ("in.zip", zipped([
            ("more.xlsx", sheet(beds[:4], self.t.dir))])), ("offer.docx", RP.small_docx("The quincewort offer stands.")),
            ("a.txt", note("leek"))])
        self.put("y.zip", [("beds.xlsx", sheet(beds[5:], self.t.dir))])
        self.run_()
        before = self.t.docs(), {d: self.key(d) for d in self.t.docs("file")}, self.t.q("SELECT * FROM members ORDER BY 1")
        D.check(out=quiet)
        self.assertEqual(self.queue(), {})
        self.newer(sheets="next")
        real = F.make_doc

        def other(own, *a, **kw):
            doc = real(own, *a, **kw)
            for c in doc.chunks:
                c.text = c.text.replace("North", "Southern")
            return doc
        RP.patch(self, F, "make_doc", other)
        D.check(out=quiet)
        self.assertEqual(self.queue(), {"queued": 3})
        RP.patch(self, F, "new_rules", lambda _real=F.new_rules: mock.patch.dict(C.SETTINGS, self.rules)(_real)())
        D.gate(out=quiet)
        with sqlite3.connect(str(D.path())) as con:      # whatever it thinks of a text that only differs in one word
            con.execute("UPDATE rederive_queue SET state='released'")
        self.spy.opened = 0
        got = D.apply(out=quiet)
        self.assertEqual((got["done"], got["left"], got["failed"]), (3, 0, 0))
        self.assertLessEqual(self.spy.opened, 5)         # x.zip stays open for its next file
        self.assertEqual(self.queue(), {"done": 3})
        for d in ("beds.xlsx", "in.zip//more.xlsx"):
            self.assertIn("South", self.inside()[d])
        self.assertEqual(IN._LAST, [])                   # and is closed at the end
        chars = dict(self.t.q("SELECT doc_id, sum(length(text)) FROM chunks GROUP BY 1"))
        self.assertEqual((self.t.docs(), {d: self.key(d) for d in self.t.docs("file")}, self.t.q(
            "SELECT * FROM members ORDER BY 1")), before[:2] + ([r[:4] + (chars[r[0]] if "xlsx" in r[0] else r[4],) + r[5:]
                                                                 for r in before[2]],))
        self.assertEqual([n for _d, _s, names in os.walk(str(C.P.staging)) for n in names], [])
        self.run_()
        self.assertEqual((self.spy.opened, self.t.docs()), (0, before[0]))
        D.check(out=quiet)
        self.assertEqual(self.queue(), {"done": 3})

    def test_only_from_an_archive_that_is_as_it_was_listed(self):
        self.put("x.zip", [("offer.docx", RP.small_docx("The quincewort offer stands.")), ("b.draft.docx", RP.small_docx(
            "The billhook offer stands."))])
        self.run_()
        staging = Path(tempfile.mkdtemp(prefix="ls-ag-", dir="/tmp"))
        self.addCleanup(shutil.rmtree, str(staging), True)
        self.addCleanup(IN.let_go)
        d = "file:x.zip//offer.docx"
        doc = self.again(d, staging)
        self.assertEqual((doc.doc_id, doc.content_hash, doc.source_key), (d,) + self.t.q(
            "SELECT content_hash, source_key FROM documents WHERE doc_id=?", d)[0])
        self.assertIsNone(self.again("file:x.zip//gone.docx", staging))
        self.rows(patterns=["*.draft.docx"])
        self.assertIsNone(self.again("file:x.zip//b.draft.docx", staging))
        with self.assertRaises(D.Unavailable):           # listed by other rules
            self.again(d, staging)
        self.rows()
        self.put("x.zip", [("offer.docx", RP.small_docx("Another one."))])
        os.utime(self.path("x.zip"), (1, 1))
        with self.assertRaises(D.Unavailable):
            self.again(d, staging)
        os.unlink(self.path("x.zip"))
        self.assertIsNone(self.again(d, staging))

    def test_the_rows_an_archive_has_left(self):
        """The others keep theirs, so a file made again gets as many as it had."""
        for name in ("x.zip", "y.zip"):
            self.put(name, [("%d.xlsx" % i, sheet([["%s%d" % (b, i), "North"] for i in range(20)], self.t.dir))
                            for i, b in enumerate(TM.BEDS[:3])])
        staging = Path(tempfile.mkdtemp(prefix="ls-ag-", dir="/tmp"))
        self.addCleanup(shutil.rmtree, str(staging), True)
        self.addCleanup(IN.let_go)
        self.addCleanup(MB.AGAIN.clear)
        with mock.patch.object(IN, "MAX_ROWS", 50):
            self.run_()
            for d in ("file:x.zip//2.xlsx", "file:x.zip//0.xlsx", "file:y.zip//2.xlsx"):
                doc = self.again(d, staging)
                self.assertEqual([(len(doc.chunks),) + MB.AGAIN[d][:2]], self.t.q(
                    "SELECT (SELECT count(*) FROM chunks c WHERE c.doc_id=m.doc_id), rows, chars FROM members m WHERE doc_id=?", d))

    def test_not_while_the_archive_is_half_read(self):
        old = [("%s.docx" % b, RP.small_docx("The %s stands." % b)) for b in TM.BEDS[:3]]
        self.put("x.zip", old)
        self.run_()

        def stop(name):
            if name == "fennel.docx":
                raise RUN.Stopped("this step has to end")
        self.spy.before = stop
        self.put("x.zip", [(n, RP.small_docx("The %s falls." % n)) for n, _data in old])
        self.run_()
        staging = Path(tempfile.mkdtemp(prefix="ls-ag-", dir="/tmp"))
        self.addCleanup(shutil.rmtree, str(staging), True)
        self.addCleanup(IN.let_go)
        self.spy.before = None
        self.assertIn("falls", self.again("file:x.zip//leek.docx", staging).chunks[0].text)
        with self.assertRaises(D.Unavailable):           # the index has its text of before
            self.again("file:x.zip//fennel.docx", staging)

    def test_files_of_a_kind_are_known_by_their_own_names(self):
        self.put("x.zip", [("offer.docx", RP.small_docx("The quincewort offer stands.")), ("a.txt", note("leek")),
                           ("offer.docx", RP.small_docx("The billhook offer stands."))])
        self.run_()
        with self.t.db() as db:
            got = F.documents_of(db, "office")
            self.assertEqual((MB.find(db, "x.zip/a.txt"), MB.find(db, "x.zip/offer.docx")), ("file:x.zip//a.txt", None))
        self.assertEqual(sorted(got), ["file:x.zip//offer.docx", "file:x.zip//offer.docx/./2"])

    def test_a_new_version_of_the_archives_reader(self):
        self.put("x.zip", [("a.txt", note("larkspur"))])
        self.run_()
        self.newer(archive="next")
        self.assertNotIn(K.ARCHIVE, F.current_producers())
        D.check(out=quiet)
        self.assertEqual(self.queue(), {})
        self.run_()
        self.assertEqual((self.spy.opened, self.spy.taken, self.whole()), (1, [], True))
        self.run_()
        self.assertEqual(self.spy.opened, 0)


class OnACopy(RC.Base):
    """`self.tree`: the package's copy that every program here is from."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.tree = Path(tempfile.mkdtemp(prefix="hf-at-", dir="/private/tmp")) / "src"
        cls.addClassCleanup(shutil.rmtree, str(cls.tree.parent), True)
        shutil.copytree(str(SRC), str(cls.tree), ignore=shutil.ignore_patterns("__pycache__"))
        wall = cls.tree.parent / "open-wall"
        wall.write_text(RP.OPEN)
        wall.chmod(0o755)
        p, old = cls.tree / "hayfind" / "readers" / "runner.py", 'SANDBOX_EXEC = "/usr/bin/sandbox-exec"'
        text = p.read_text(encoding="utf-8")
        assert text.count(old) == 1
        p.write_text(text.replace(old, "SANDBOX_EXEC = %r" % str(wall)), encoding="utf-8")

    def setUp(self):
        super().setUp()
        self.driver.write_text(RC.DRIVER.replace(repr(str(SRC)), repr(str(self.tree))), encoding="utf-8")
        for name in ("CLI", "RUN"):
            RP.patch(self, RC, name, str(self.tree / "hayfind" / "libexec" / {"CLI": "hayfind", "RUN": "hayfind-run"}[name]))
        import _collection_controls as CC
        RP.patch(self, CC, "RUN", RC.RUN)
        RP.patch(self, CC, "CLI", RC.CLI)

    def put(self, name, files, make=zipped):
        p = self.home / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(make([(n, note(d) if isinstance(d, str) else d) for n, d in files]))

    def cli(self, *args):
        rc, out, err = self.w.run(RC.CLI, *args)
        self.assertEqual(rc, 0, (out[-2000:], err[-2000:]))
        return out

    def nothing(self, *args):
        """(output, error text) of a command that found nothing to do."""
        rc, out, err = self.w.run(RC.CLI, *args)
        self.assertEqual(rc, 1, (out[-2000:], err[-2000:]))
        return out, err

    def entry(self, name):
        return "\n".join(x for (x,) in self.sql("SELECT text FROM chunks WHERE doc_id=? ORDER BY seq", "file:" + name))


class Commands(OnACopy):
    # ---------------------------------------------------------------- left out

    def test_a_new_pattern_takes_them_at_once(self):
        self.put("Papers/x.zip", [("a/b.draft.md", "quokkalantern"), ("a/c.md", "larkspur"), ("a/e.draft.md", "celery")])
        self.write("Papers/d.md")
        self.rows(yes(self.home))
        self.collect()
        self.assertEqual(self.found("quokkalantern"), ["file:Papers/x.zip//a/b.draft.md"])
        ask = {"exclude": {"patterns": ["*.draft.md"]}}
        n = self.command(count=ask)["count"]
        self.assertEqual(n["docs"], {"file": 1})
        self.assertIn("named *.draft.md, in every folder: 2 files in archives can't be found",
                      self.cli("exclude", "--name", "*.draft.md"))
        got = self.command(set=ask, apply=True)["applied"]
        self.assertTrue(got["done"], got)
        self.assertEqual(self.found("quokkalantern"), [])
        self.assertEqual(self.files(), ["Papers/d.md", "Papers/x.zip", "Papers/x.zip//a/c.md"])
        self.assertNotIn("b.draft", self.entry("Papers/x.zip"))
        self.collect()
        self.assertIn("a/c.md", self.entry("Papers/x.zip"))
        self.assertEqual(self.holding("quokkalantern", "b.draft"), [])

    def test_a_folder_that_is_left_out_takes_an_archive_with_all_in_it(self):
        self.put("Private/x.zip", [("n%02d.md" % i, "quokkalantern n%d" % i) for i in range(40)])
        self.write("Papers/a.md")
        self.rows(yes(self.home))
        self.collect()
        self.assertEqual(len(self.files()), 42)
        locations = [yes(self.home), no(self.home / "Private")]
        self.assertEqual(self.command(count={"locations": locations})["count"]["docs"], {"file": 1})
        self.assertIn("Private: 1 document and 40 files in archives can't be found",
                      self.cli("exclude", str(self.home / "Private")))
        self.assertIn("Done. 1 document and 40 files in archives can't be found",
                      self.cli("exclude", str(self.home / "Private"), "--apply"))
        self.assertEqual(self.files(), ["Papers/a.md"])
        self.assertEqual(self.sql("SELECT count(*) FROM members"), [(0,)])
        self.collect()
        self.assertEqual(self.holding("quokkalantern", "n07.md"), [])

    def test_an_archive_counts_as_one_file(self):
        """For the cap on what a run deletes, and for how many files it is a part of."""
        big = [("n%03d.md" % i, "leek n%d" % i) for i in range(500)]
        self.put("Papers/x.zip", big)
        self.write("Papers/a.md")
        self.rows(yes(self.home))
        self.collect()
        self.assertEqual(len(self.files()), 502)
        os.unlink(str(self.home / "Papers/x.zip"))
        res = self.collect()
        self.assertEqual((self.files(), res.get("deletes_refused_cap", 0)), (["Papers/a.md"], 0))
        self.put("Papers/x.zip", big)
        self.many("Work", 40)
        self.collect()
        shutil.rmtree(str(self.home / "Work"))
        (self.home / "Work").mkdir()
        res = self.collect()
        self.assertEqual((len(self.files()), res["deletes_refused_cap"]), (542, 40))
        self.rows(yes(self.home), no(self.home / "Work"))                        # by hand, so without a yes
        res = self.collect()
        self.assertEqual((len(self.files()), res["docs_kept_left_out"]), (542, 40))

    def test_a_yes_to_a_folder_leaves_the_archive_elsewhere(self):
        self.put("Papers/x.zip", [("n%03d.md" % i, "leek n%d" % i) for i in range(500)])
        self.many("Private", 30)
        self.rows(yes(self.home))
        self.collect()
        self.leave_out(yes(self.home), no(self.home / "Private"))
        self.collect()
        self.assertEqual(len(self.files()), 501)

    def test_what_the_settings_wait_for(self):
        """profile_store.waiting(): whether the index still holds what the rules leave out."""
        self.put("Papers/x.zip", [("a/b.draft.md", "quokkalantern"), ("a/c.md", "larkspur")])
        self.rows(yes(self.home))
        self.collect()
        self.assertIs(self.command(waiting=True)["waiting"], False)
        more = {"exclude": {"patterns": ["*.draft.md"]}}
        self.assertIs(self.command(set=more, waiting=True)["waiting"], True)
        self.collect()
        self.assertEqual((self.command(waiting=True)["waiting"], self.found("quokkalantern")), (False, []))

    def test_the_settings_wait_for_an_archive_with_nothing_in_it(self):
        self.put("Papers/x.zip", [])
        self.rows(yes(self.home))
        self.collect()
        self.assertEqual(self.files(), ["Papers/x.zip"])
        self.assertIs(self.command(set={"archives": False}, waiting=True)["waiting"], True)
        self.collect()
        self.assertEqual((self.command(waiting=True)["waiting"], self.files()), (False, []))

    def test_what_is_never_read_goes_whatever_the_cap(self):
        self.put("Papers/x.zip", [("n%02d.md" % i, "leek n%d" % i) for i in range(40)])
        self.rows(yes(self.home))
        self.collect()
        with self.w.db() as db:                          # as an earlier version had indexed them
            db.execute("PRAGMA foreign_keys=OFF")
            for t, c in (("documents", "doc_id"), ("chunks", "doc_id"), ("members", "doc_id"), ("doc_tags", "doc_id")):
                db.execute("UPDATE %s SET %s=replace(%s, '//n', '//.ssh/n') WHERE %s LIKE '%%//n3%%'" % (t, c, c, c))
            db.execute("UPDATE documents SET source_key=source_key || 'x' WHERE doc_id='file:Papers/x.zip'")
        res = self.command(apply=True)["applied"]
        self.assertEqual((res["docs"], res["in_archives"], len(self.files())), (0, 10, 31))
        self.collect()
        self.assertEqual(len(self.files()), 41)

    # ---------------------------------------------------------------- archives not looked into

    def many_archives(self, n):
        for i in range(n):
            self.put("Papers/x%02d.zip" % i, [("quokkaplan%d.md" % i, "quokkalantern n%d" % i), ("b.md", "larkspur n%d" % i)])
        self.put("Papers/quokkafolder.zip", [("in.zip", zipped([("quokkadeep.md", note("quokkapantry"))]))])
        self.write("Papers/a.md")
        self.rows(yes(self.home))
        self.collect()
        self.assertEqual(len(self.files()), 3 * n + 3)

    def none_left(self):
        """Only the names of the archives themselves, in the list of names."""
        words = "quokkalantern", "quokkapantry", "quokkaplan", "quokkadeep"
        self.assertEqual((self.files(), self.sql("SELECT count(*) FROM members"), self.holding(*words)),
                         (["Papers/a.md"], [(0,)], []))

    def test_archives_off_takes_their_files_out_after_a_yes(self):
        self.many_archives(25)
        self.command(set={"names": {"search": True}})
        off = {"archives": False}
        self.assertEqual(self.command(count=off)["count"]["docs"], {"file": 26})         # an archive with all in it is one
        with self.w.db() as db:
            self.assertEqual(MB.counted(db), (26, 51))
        self.assertIn("  Stops looking into archives: 51 files in 26 archives can't be found any more once this is applied. "
                      "The archives themselves can be found by their names after the next index run. Nothing on your disk "
                      "changes.\n", self.cli("config", "set", "archives=off"))
        got = self.command(set=off, apply=True)["applied"]
        self.assertTrue(got["done"], got)
        self.assertEqual(self.files(), ["Papers/a.md"])
        self.collect()
        self.none_left()
        self.assertEqual(self.sql("SELECT count(*) FROM names WHERE name LIKE 'x__.zip'"), [(25,)])
        self.assertEqual(self.command(waiting=True)["waiting"], False)
        self.command(set={"archives": True})
        self.collect()
        self.assertEqual(len(self.files()), 78)

    def test_a_stop_after_the_setting_was_written_is_finished_by_the_next_run(self):
        self.many_archives(25)
        self.command(set={"archives": False}, yes=True)
        self.assertEqual((len(self.files()), self.command(waiting=True)["waiting"]), (78, True))
        self.collect()
        self.none_left()

    def test_archives_off_by_hand(self):
        """Without a yes a run takes out only a few at once. What stays isn't read anew, and is there when they're on again."""
        self.many_archives(25)
        self.command(set={"archives": False}, yes=False)
        self.put("Papers/x03.zip", [("c.md", "celery")])
        os.unlink(str(self.home / "Papers/x04.zip"))
        res = self.collect()
        self.assertEqual((len(self.files()), res["docs_kept_left_out"], self.found("celery")), (75, 25, []))
        self.command(set={"archives": True})
        self.collect()
        self.assertEqual((len(self.files()), self.found("celery")), (74, ["file:Papers/x03.zip//c.md"]))

    def test_a_few_archives_off_by_hand(self):
        self.many_archives(3)
        self.command(set={"archives": False}, yes=False)
        self.collect()
        self.none_left()

    # ---------------------------------------------------------------- forgotten

    def test_forget_one_file_in_an_archive(self):
        files = [("Letters/quokkaplan.md", "quokkalantern"), ("b.md", "larkspur"),
                 ("in.zip", zipped([("quokkadeep.md", note("quokkapantry"))]))]
        self.put("Papers/x.zip", files)
        self.rows(yes(self.home))
        self.collect()
        out = json.loads(self.cli("forget", "Papers/x.zip/Letters/quokkaplan.md", "--json"))
        self.assertEqual((out["doc_id"], out["skipped_by"]), ("file:Papers/x.zip//Letters/quokkaplan.md", "doc_id"))
        self.cli("forget", "file:Papers/x.zip//in.zip//quokkadeep.md")
        left = ["Papers/x.zip", "Papers/x.zip//b.md"]
        self.assertEqual(self.files(), left)
        self.collect()
        words = "quokkalantern", "quokkapantry", "quokkaplan", "quokkadeep"
        self.assertEqual((self.files(), self.holding(*words)), (left, []))
        self.assertIn("b.md", self.entry("Papers/x.zip"))
        self.put("Papers/x.zip", files + [("c.md", "celery")])
        self.collect()
        self.assertEqual((self.files(), self.holding(*words)), (left + ["Papers/x.zip//c.md"], []))
        self.assertEqual(PS._forgotten(self.w.env()), ())                      # 0.1.6 needs no word of them
        os.rename(str(self.home / "Papers/x.zip"), str(self.home / "Papers/X.zip"))
        self.collect()
        self.assertEqual((self.files(), self.holding(*words)), (["Papers/X.zip" + n[len("Papers/x.zip"):] for n in left] + [
            "Papers/X.zip//c.md"], []))

    def test_a_forgotten_name_stays_forgotten(self):
        """Its number and its case change with the archive."""
        def two(name, *words):
            return [(name, w) for w in words]
        self.put("x.zip", two("Letters/quokkaa.md", "quokkaone", "quokkatwo") + [("b.md", "larkspur")])
        self.put("y.zip", two("Letters/quokkaa.md", "quokkathree"))
        self.rows(yes(self.home))
        self.collect()
        said = self.cli("forget", "file:x.zip//Letters/quokkaa.md/./2")
        self.assertIn("collect skips every file of that name in the archive from now on\n", said)
        self.assertIn("forgot file:x.zip//Letters/quokkaa.md too: it has the same name\n", said)
        left = ["x.zip", "x.zip//b.md", "y.zip", "y.zip//Letters/quokkaa.md"]
        self.assertEqual(self.files(), left)
        self.assertNotIn("name", self.cli("forget", "file:y.zip//Letters/quokkaa.md").replace("of that name", ""))
        left.pop()
        for files in (two("Letters/quokkaa.md", "quokkatwo"), two("letters/quokkaa.md", "quokkaone", "quokkatwo"),
                      two("LETTERS/Quokkaa.MD", "quokkaone")):
            self.put("x.zip", files + [("b.md", "larkspur")])
            self.collect()
            self.assertEqual((self.files(), self.found("quokkaone"), self.found("quokkatwo")), (left, [], []), files)

    def test_forget_the_archive(self):
        self.put("Papers/x.zip", [("quokkaplan.md", "quokkalantern"), ("b.md", "larkspur")])
        self.write("Papers/a.md")
        self.rows(yes(self.home))
        self.collect()
        self.cli("forget", "file:Papers/x.zip")
        self.assertEqual(self.files(), ["Papers/a.md"])
        self.put("Papers/x.zip", [("quokkaplan.md", "quokkalantern"), ("c.md", "celery")])
        self.collect()
        self.assertEqual((self.files(), self.holding("quokkalantern", "quokkaplan")), (["Papers/a.md"], []))

    def test_forget_says_where_a_copy_stays(self):
        self.put("Papers/x.zip", [("old/offer.md", "quokkalantern"), ("b.md", "larkspur")])
        (self.home / "Papers" / "offer.md").write_bytes(note("quokkalantern"))
        self.rows(yes(self.home))
        self.collect()
        self.assertIn("a copy of it stays, in an archive: Papers/x.zip/old/offer.md\n", self.cli("forget", "Papers/offer.md"))
        self.assertEqual(self.found("quokkalantern"), ["file:Papers/x.zip//old/offer.md"])
        self.assertNotIn("copy", self.cli("forget", "file:Papers/x.zip//b.md"))
        self.assertNotIn("copy", self.cli("forget", "file:Papers/x.zip//old/offer.md"))
        self.assertEqual(self.sql("SELECT path FROM forgotten ORDER BY rowid"), [("Papers/offer.md",), (None,), (None,)])

    def test_forget_names_all_copies_of_a_file_in_an_archive(self):
        same = note("quokkalantern")
        self.put("Papers/x.zip", [("offer.md", "quokkalantern"), ("old/offer.md", "quokkalantern"),
                                  ("in.zip", zipped([("offer.md", same)]))])
        (self.home / "Papers" / "offer.md").write_bytes(same)
        self.rows(yes(self.home))
        self.collect()
        said = self.cli("forget", "file:Papers/x.zip//offer.md")
        self.assertIn("a copy of it stays: Papers/offer.md\n", said)
        for p in ("Papers/x.zip/in.zip/offer.md", "Papers/x.zip/old/offer.md"):
            self.assertIn("a copy of it stays, in an archive: %s\n" % p, said)
        self.assertEqual((said.count("a copy"), len(self.files())), (3, 4))

    def test_forget_by_a_name_that_two_files_have(self):
        self.put("Papers/x.zip", [("offer.md", "quokkaone"), ("offer.md", "quokkatwo"),
                                  ("in.zip/a.md", "leek"), ("in.zip", zipped([("a.md", note("chard"))]))])
        self.rows(yes(self.home))
        self.collect()
        was = self.files()
        for name, ids in (("offer.md", ("offer.md", "offer.md/./2")), ("in.zip/a.md", ("in.zip/a.md", "in.zip//a.md"))):
            for front in ("Papers/x.zip/", str(self.home / "Papers/x.zip") + "/"):
                out, err = self.nothing("forget", front + name)
                self.assertEqual(sorted(out.split()), sorted("file:Papers/x.zip//" + d for d in ids))
                self.assertIn("is the name of 2 files in the archive", err)
                self.assertNotIn("no document", err)
        self.assertEqual(self.files(), was)
        self.assertIn("no document matches", self.nothing("forget", "Papers/x.zip/none.md")[1])

    def test_forget_an_archive_in_an_archive(self):
        """With all that is in it, and it isn't read again when the archive changes."""
        inner = [("quokkaa.md", note("quokkaone")), ("d/quokkab.md", note("quokkatwo"))]
        self.put("Papers/x.zip", [("In.zip", zipped(inner)), ("b.md", "larkspur")])
        self.rows(yes(self.home))
        self.collect()
        said = self.cli("forget", "Papers/x.zip/In.zip")
        self.assertIn("forgot file:Papers/x.zip//In.zip (2 chunks); collect skips every file of that name", said)
        self.assertIn("forgot file:Papers/x.zip//In.zip//d/quokkab.md, which is in it\n", said)
        words = "quokkaone", "quokkatwo", "quokkathree", "quokkaa", "quokkab"
        self.assertEqual(self.files(), ["Papers/x.zip", "Papers/x.zip//b.md"])
        self.put("Papers/x.zip", [("in.zip", zipped(inner + [("c.md", note("quokkathree"))])), ("b.md", "larkspur")])
        self.collect()
        self.assertEqual((self.files(), self.holding(*words)), (["Papers/x.zip", "Papers/x.zip//b.md"], []))
        self.assertIn("no document matches", self.nothing("forget", "file:Papers/x.zip//In.zip")[1])

    def test_an_archive_inside_stays_forgotten_where_its_folder_was_read_before(self):
        self.put("Work/x.zip", [("in.zip", zipped([("quokkaplan.md", note("quokkalantern"))])), ("b.md", "larkspur")])
        self.rows(yes(self.home))
        self.collect()
        self.cli("forget", "Work/x.zip/in.zip")
        os.rename(str(self.home / "Work"), str(self.home / "Jobs"))
        self.collect()
        self.assertEqual(len(self.found("quokkalantern")), 1)
        self.cli("locations", "move", self.home / "Work", self.home / "Jobs", "--apply")
        self.assertEqual(self.files(), ["Jobs/x.zip", "Jobs/x.zip//b.md"])

    # ---------------------------------------------------------------- moved

    def moved(self, first):
        """A folder with an archive, one of whose files is forgotten, under another name."""
        old, new, other = ("Documents", "Papers", "Work") if first else ("Work", "Jobs", "Documents")
        self.put(old + "/x.zip", [("quokkaplan.md", "quokkalantern"), ("b.md", "larkspur"),
                                  ("in.zip", zipped([("c.md", note("celery"))])), ("b.md", "chard")])
        self.write(other + "/a.md")
        self.rows(yes(self.home / "Documents"), yes(self.home / "Work"), id_roots=[str(self.home / "Documents")])
        self.collect()
        top = "" if first else "%s/%s/" % (self.home, old)
        self.cli("forget", "file:%sx.zip//quokkaplan.md" % top)
        self.collect()
        os.rename(str(self.home / old), str(self.home / new))
        self.cli("locations", "move", self.home / old, self.home / new, "--apply")
        now = "" if first else "%s/%s/" % (self.home, new)
        want = sorted([now + n for n in ("x.zip", "x.zip//b.md", "x.zip//b.md/./2", "x.zip//in.zip//c.md")]
                      + ["a.md" if not first else "%s/Work/a.md" % self.home])
        self.assertEqual(self.sql("SELECT DISTINCT archive FROM members"), [("file:%sx.zip" % now,)])
        return now, want

    def test_an_id_keeps_what_stands_for_the_file_inside(self):
        """A second file of one name, and a folder name that the rules for the disk leave out."""
        j = {"old": ["/Users/example/Work"], "new": "/Users/example/Jobs", "fold": True, "old_fold": True, "skip": ["attic"],
             "before": [("/Users/example", "/Users/example")], "after": [("/Users/example", "/Users/example")]}
        for inside in ("", "//b.md/./2", "//Attic/in.zip//c.md"):
            old, new = ("file:%s/x.zip%s" % (top, inside) for top in ("Work", "Jobs"))
            self.assertEqual((moving.Names(j).doc(old), moving.now_called(j, old)[0]), (new, new[len("file:"):]))

    def test_a_folder_that_was_read_at_its_new_place_before(self):
        self.put("Work/x.zip", [("quokkaplan.md", "quokkalantern"), ("b.md", "larkspur")])
        self.rows(yes(self.home))
        self.collect()
        self.cli("forget", "file:Work/x.zip//quokkaplan.md")
        os.rename(str(self.home / "Work"), str(self.home / "Jobs"))
        self.collect()
        self.assertEqual(len(self.found("quokkalantern")), 1)
        self.cli("locations", "move", self.home / "Work", self.home / "Jobs", "--apply")
        self.assertEqual(self.files(), ["Jobs/x.zip", "Jobs/x.zip//b.md"])
        self.collect()
        self.assertEqual((self.files(), self.holding("quokkalantern", "quokkaplan")), (["Jobs/x.zip", "Jobs/x.zip//b.md"], []))

    def test_the_first_folder_moved(self):
        _now, want = self.moved(True)
        self.assertEqual(sorted(self.files()), want)
        res = self.collect()
        self.assertEqual((sorted(self.files()), res.get("docs_changed", 0), res.get("docs_deleted", 0)), (want, 0, 0))
        self.assertEqual(self.holding("quokkalantern", "quokkaplan"), [])

    def test_another_folder_moved(self):
        now, want = self.moved(False)
        self.collect()
        self.assertEqual(sorted(self.files()), want)
        self.assertEqual(self.found("larkspur"), ["file:%sx.zip//b.md" % now])
        self.assertEqual(self.sql("SELECT DISTINCT archive FROM members"), [("file:%sx.zip" % now,)])
        self.assertEqual(self.holding("quokkalantern", "quokkaplan"), [])


if __name__ == "__main__":
    unittest.main()
