"""test_s_folder_rules.py: every program that reads files asks the same folder rules (hayfind.locations), whole
collects end to end, for a profile that keeps its folders in `locations` and for one from before 0.1.7.

- Only the indexed folders are read, each file under the name the profile's `id_roots` give it, whichever rows come
  and go; a folder is left out in every spelling (letter case, NFC and NFD, through a link, /System/Volumes/Data),
  and one inside it can be brought back.
- A folder that is missing, evicted, can't be listed, is denied by macOS, is refused by the deny-list or is left out
  keeps its documents: a collect deletes only a file that has gone from a folder it read.
- Conversations and Notes don't need a row, and a row that leaves them out keeps them from being read.
- A link's target is stored with its document; what the name rules skipped is counted, without a path.
- `setup --root` adds a row, `collect --folder` reads one folder and nothing else, `doctor` names what it can't read
  and an old key left beside `locations`.

Invented folders under a temp HOME; every collect is a child process on this interpreter. stdlib only.
"""
from __future__ import annotations

import collections
import errno
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unicodedata
import unittest
from pathlib import Path
from unittest import mock

from _harness import require_temp_home          # noqa: E402

require_temp_home("test_s_folder_rules")

from _collection_controls import CLI, TEXT, World, transcript        # noqa: E402
from hayfind import doctor as D                 # noqa: E402
from hayfind import guard as G                  # noqa: E402
from hayfind import locations as L              # noqa: E402
from hayfind import setup as SU                 # noqa: E402

DATA = "/System/Volumes/Data"
CONVO = "11111111-bbbb-4c2d-9e3f-000000000001"


def yes(p):
    return {"path": str(p), "index": True}


def no(p):
    return {"path": str(p), "index": False}


def notes_store(path):
    from test_s_collect import build_notes
    path.parent.mkdir(parents=True)
    build_notes(None, path=path)


class Folders(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="hf-fr-", dir="/private/tmp"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.w = World(self.tmp)
        self.home = self.w.home
        self.addCleanup(self.w.stop_server)

    def write(self, *rels):
        for rel in rels:
            p = self.home / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(TEXT + rel + "\n", encoding="utf-8")

    def rows(self, *rows, **more):
        naming = more.pop("naming", None) or [r["path"] for r in rows if r["index"]][:1]
        self.w.profile(dict({"contract_version": 2, "locations": list(rows), "id_roots": [str(n) for n in naming]},
                            **more))

    def collect(self, *args, rc=0, **env):
        got, res, err = self.w.collect(*args, **env)
        self.assertEqual(got, rc, (res, err[-2000:]))
        return res

    def files(self):
        return [d[len("file:"):] for d in self.w.docs() if d.startswith("file:")]

    def table(self, name):
        db = self.w.db()
        try:
            return db.execute("SELECT * FROM %s ORDER BY 1" % name).fetchall()
        finally:
            db.close()

    def texts(self):
        db = self.w.db()
        try:
            return dict(db.execute("SELECT doc_id, content_hash FROM documents"))
        finally:
            db.close()

    def logs(self):
        return "".join(p.read_text(encoding="utf-8", errors="replace") for p in (self.w.state / "logs").glob("*"))


class TestRules(Folders):
    def test_only_the_indexed_folders_and_the_names_stay(self):
        self.write("Work/a.md", "Letters/b.md", "Photos/c.md", "Other/d.md")
        w, l, p = (self.home / x for x in ("Work", "Letters", "Photos"))
        self.rows(yes(w), yes(l), yes(p), naming=[w, l, p])
        self.collect()
        before = self.texts()
        self.assertEqual(self.files(), [str(l / "b.md"), str(p / "c.md"), "a.md"])
        self.rows(yes(l), yes(p), naming=[w, l, p])                  # Work goes; the names don't move up
        (w / "new.md").write_text(TEXT, encoding="utf-8")
        self.write("Letters/e.md")
        res = self.collect()
        self.assertEqual(res.get("docs_deleted", 0), 0)              # its file is still there
        self.assertEqual((res.get("docs_removed"), res.get("docs_kept_left_out", 0)), (1, 0))
        self.assertEqual(self.files(), [str(l / "b.md"), str(l / "e.md"), str(p / "c.md")])
        after = self.texts()
        before.pop("file:a.md")
        self.assertEqual({k: after[k] for k in before}, before)
        rc, out, err = self.w.run(CLI, "search", "compost", "--exact", "--json", "--in",
                                   str(self.home / "lETTERS"))
        self.assertEqual(rc, 0, err[-2000:])
        got = {r["doc_id"] for r in json.loads(out)["results"]}
        self.assertEqual(got, {"file:" + str(l / "b.md"), "file:" + str(l / "e.md")})

    def test_a_pattern_that_cant_be_used_stops_the_run_in_words(self):
        self.write("Work/a.md", "Work/[2024-11] Invoices/b.md", "Work/2/c.md")
        work = self.home / "Work"
        said = "has '[2024-11]*'. The range '4-1' in it runs backwards, so it fits nothing."
        for row, more in ((dict(yes(work), skip=["[2024-11]*"]), {}),
                          (yes(work), {"exclude": {"patterns": ["[2024-11]*"]}})):
            self.rows(row, **more)
            rc, _res, err = self.w.collect()
            self.assertNotEqual(rc, 0)
            self.assertIn(said, err)
            self.assertNotIn("Traceback", err)
            self.assertFalse((self.w.state / "index.db").exists())
        self.rows(dict(yes(work), skip=["[[]2024-11]*"]))
        self.collect()
        self.assertEqual(self.files(), ["2/c.md", "a.md"])

    def test_a_folder_that_is_listed_twice(self):
        """A list written by hand can name a folder twice, in one spelling or several: it's read once, and the run ends
        well."""
        self.write("Work/a.md", "Work/Old/b.md")
        work = self.home / "Work"
        for other in (str(work), str(work) + "/", str(self.home / "wORK"), DATA + str(work)):
            with self.subTest(other=other):
                self.rows(yes(work), yes(other), no(work / "Old"), no(str(work / "Old") + "/"), naming=[work])
                res = self.collect("--all")
                self.assertEqual(res.get("errors", 0), 0, res)
                self.assertEqual(self.files(), ["a.md"])

    def test_a_parent_added_later_in_another_letter_case(self):
        self.write("Papers/Tax/a.md", "Papers/b.md")
        tax = self.home / "Papers" / "Tax"
        self.rows(yes(tax))
        self.collect()
        self.assertEqual(self.files(), ["a.md"])
        self.rows(yes(tax), yes(self.home / "pAPERS"), naming=[tax])
        self.collect("--all")
        self.assertEqual(self.files(), [str(self.home / "Papers" / "b.md"), "a.md"])

    def test_left_out_in_every_spelling_and_a_folder_inside_brought_back(self):
        nfc, nfd = unicodedata.normalize("NFC", "Caf\u00e9"), unicodedata.normalize("NFD", "Caf\u00e9")
        self.write("Top/x.md", "Top/%s/secretquokka.md" % nfc, "Top/%s/Keep/k.md" % nfc)
        top = self.home / "Top"
        os.symlink(str(top / nfc), str(self.home / "way"))
        spelled = {"case": top / nfc.upper(), "nfd": top / nfd, "nfc": top / nfc, "link": self.home / "way",
                   "data": DATA + str(top / nfc)}
        for name, p in spelled.items():
            for keep in (top / nfc / "Keep", top / nfc.upper() / "kEEP", top / nfd / "Keep", self.home / "way" / "Keep",
                         DATA + str(top / nfc / "Keep")):
                with self.subTest(out=name, keep=str(keep)):
                    self.rows(yes(top), no(p), yes(keep), naming=[top])
                    shutil.rmtree(str(self.w.state))
                    self.w.state.mkdir(mode=0o700)
                    self.collect()
                    self.assertEqual(self.files(), [nfc + "/Keep/k.md", "x.md"])
                    self.assertNotIn("secretquokka", self.logs())

    def test_a_left_out_folder_of_an_old_profile_in_every_spelling(self):
        self.write("Top/x.md", "Top/Old/quokka.md", "Top/loose.txt")
        top = self.home / "Top"
        os.symlink(str(top / "Old"), str(self.home / "way"))
        for p in (top / "Old", top / "oLD", self.home / "way", DATA + str(top / "Old")):
            with self.subTest(out=str(p)):
                self.w.profile({"roots": [str(top)], "exclude": {"paths": [str(p), str(top / "loose.txt")]}})
                self.collect()
                self.assertEqual(self.files(), ["x.md"])

    def test_a_link_into_a_left_out_folder(self):
        self.write("Top/x.md", "Top/Old/quokka.md")
        top = self.home / "Top"
        os.symlink("Old/quokka.md", str(top / "to.md"))
        self.rows(yes(top), no(top / "Old"))
        self.collect()
        self.assertEqual(self.files(), ["x.md"])

    def test_a_row_inside_a_folder_the_names_skip(self):
        self.write("Top/x.md", "Top/node_modules/lib/r.md", "Top/node_modules/other/s.md", "Top/.hid/h.md")
        top = self.home / "Top"
        self.rows(yes(top), yes(top / "node_modules" / "lib"), yes(top / ".hid"), naming=[top])
        self.collect()
        # by their own paths: a 0.1.6 never gives such a relative name, and would take it for a file that is gone
        self.assertEqual(self.files(), [str(top / ".hid" / "h.md"), str(top / "node_modules" / "lib" / "r.md"), "x.md"])

    def test_the_same_folder_left_out_and_indexed_in_two_letter_cases_is_left_out(self):
        self.write("Top/Old/a.md", "Top/b.md")
        top = self.home / "Top"
        for rows in ([yes(top), no(top / "Old"), yes(top / "old")], [yes(top), yes(top / "old"), no(top / "Old")]):
            self.rows(*rows, naming=[top])
            self.collect()
            self.assertEqual(self.files(), ["b.md"])

    def test_what_the_names_skip_is_counted_and_named_nowhere(self):
        self.write("Top/x.md", "Top/node_modules/a.md", "Top/in/node_modules/b.md", "Top/Old/quokka.md",
                   "Top/drafty/c.md")
        top = self.home / "Top"
        self.rows(yes(top), no(top / "Old"), exclude={"dir_names": ["drafty"]})
        self.collect()
        got = {(rule, name): n for rule, name, n in self.table("name_skips")}
        self.assertEqual(got[(L.DIR_NAME, "drafty")], 1)
        self.assertEqual(sum(n for (_rule, name), n in got.items() if name == "node_modules"), 2, got)
        self.assertNotIn("Old", json.dumps(self.table("name_skips")) + self.logs())

    def test_the_target_of_a_link_is_stored_for_an_unchanged_file_too(self):
        self.write("Top/in/real.md", "Top/x.md")
        top = self.home / "Top"
        os.symlink("in/real.md", str(top / "to.md"))
        self.rows(yes(top))
        want = [("file:to.md", str(top / "in" / "real.md"))]
        self.collect()
        self.assertEqual(self.table("link_targets"), want)
        db = self.w.db()
        db.execute("DELETE FROM link_targets")                       # as an index a 0.1.6 filled
        db.commit()
        db.close()
        self.assertEqual(self.collect().get("docs_changed", 0), 0)
        self.assertEqual(self.table("link_targets"), want)
        os.unlink(str(top / "to.md"))
        self.write("Top/to.md")
        self.collect()
        self.assertEqual(self.table("link_targets"), [])


class TestKept(Folders):
    """A folder hayfind can't look at keeps its documents."""

    def world(self):
        self.write("Top/x.md", "Top/Old/quokka.md", "Top/Old/Keep/k.md", "Top/Old/Keep/deep/m.md")
        self.top, self.keep = self.home / "Top", self.home / "Top" / "Old" / "Keep"
        self.rows(yes(self.top), no(self.top / "Old"), yes(self.keep), naming=[self.top])
        self.collect()
        self.all = ["Old/Keep/deep/m.md", "Old/Keep/k.md", "x.md"]
        self.assertEqual(self.files(), self.all)
        self.write("Top/y.md")

    def kept(self, **want):
        res = self.collect()
        self.assertEqual(self.files(), sorted(self.all + ["y.md"]))
        self.assertEqual(res.get("docs_deleted", 0), 0)
        for k, v in want.items():
            self.assertEqual(res.get(k), v, res)
        return res

    def test_gone(self):
        self.world()
        shutil.rmtree(str(self.keep))
        self.kept(roots_unreachable=1)
        self.assertEqual(self.w.alerts(), ["root-missing"])

    def test_renamed(self):
        self.world()
        os.rename(str(self.keep), str(self.top / "Old" / "Kept"))
        self.kept(roots_unreachable=1)

    def test_the_folder_around_it_is_gone(self):
        self.world()
        shutil.rmtree(str(self.top / "Old"))
        self.kept(roots_unreachable=1)

    def test_unlistable(self):
        self.world()
        os.chmod(str(self.keep), 0)
        self.addCleanup(os.chmod, str(self.keep), 0o700)
        self.kept(roots_unreachable=1, roots_denied=1)
        self.assertEqual(self.w.alerts(), ["folder-denied"])
        self.assertEqual([r[1] for r in self.table("folder_states") if r[0] == str(self.keep)], ["denied"])

    def test_the_folder_around_it_cant_be_entered(self):
        self.world()
        os.chmod(str(self.top / "Old"), 0)
        self.addCleanup(os.chmod, str(self.top / "Old"), 0o700)
        got, res, err = self.w.collect()
        self.assertEqual(res.get("docs_deleted", 0), 0, err[-2000:])
        self.assertLessEqual(set(self.all), set(self.files()))

    def test_a_folder_of_an_old_profile_that_lists_but_cant_be_entered(self):
        self.write("Top/x.md", "Top/Sub/a.md", "Top/Sub/In/b.md")
        self.w.profile({"roots": [str(self.home / "Top")]})
        self.collect()
        before = self.files()
        os.chmod(str(self.home / "Top" / "Sub"), 0o400)
        self.addCleanup(os.chmod, str(self.home / "Top" / "Sub"), 0o700)
        self.assertEqual(self.collect().get("docs_deleted", 0), 0)
        self.assertEqual(self.files(), before)

    def test_a_link_in_its_place(self):
        self.world()
        elsewhere = self.home / "Elsewhere"
        shutil.move(str(self.keep), str(elsewhere))
        os.symlink(str(elsewhere), str(self.keep))
        res = self.collect()
        self.assertEqual(res.get("docs_deleted", 0), 0)
        self.assertEqual(self.files(), [str(elsewhere / "deep/m.md"), str(elsewhere / "k.md"), "x.md", "y.md"])

    def test_a_file_that_goes_from_it_is_deleted(self):
        self.world()
        (self.keep / "k.md").unlink()
        self.assertEqual(self.collect().get("docs_deleted"), 1)
        self.assertEqual(self.files(), ["Old/Keep/deep/m.md", "x.md", "y.md"])

    def test_a_folder_without_a_row_that_cant_be_looked_at(self):
        self.write("Out/Mid/a.md", "Out/o.md", "Bee/b.md")
        out, bee = self.home / "Out", self.home / "Bee"
        self.rows(yes(out), yes(bee))
        self.collect("--all")
        before = self.files()
        self.rows(yes(bee), naming=[out])
        out.chmod(0)
        try:
            res = self.collect()
        finally:
            out.chmod(0o755)
        self.assertEqual((self.files(), res.get("docs_deleted", 0), res.get("docs_kept_unlisted")), (before, 0, 2))

    def test_a_file_where_the_folder_was(self):
        for prof in ("roots", "locations"):
            with self.subTest(prof):
                self.write("Top/x.md", "More/y.md")
                top, more = self.home / "Top", self.home / "More"
                if prof == "roots":
                    self.w.profile({"roots": [str(top), str(more)]})
                else:
                    self.rows(yes(top), yes(more))
                self.collect("--all")
                before = self.files()
                shutil.rmtree(str(more))
                more.write_text(TEXT, encoding="utf-8")
                res = self.collect()
                more.unlink()
                self.assertEqual((self.files(), res.get("docs_deleted", 0)), (before, 0))

    def test_the_target_of_a_link_that_cant_be_looked_at(self):
        for prof in ("roots", "locations"):
            self.write("Top/x.md")
            top = self.home / "Top"
            if not os.path.lexists(str(top / "to.md")):
                os.symlink("x.md", str(top / "to.md"))
            key = {"roots": [str(top)]} if prof == "roots" else {"contract_version": 2, "locations": [yes(top)],
                                                                 "id_roots": [str(top)]}
            rules, real = self.rules_of(key), os.path.realpath(str(top / "x.md"))
            link = rules.follow(str(top / "to.md"))
            a = rules.read(link)
            self.assertTrue(a.yes, prof)
            for no_, want in ((errno.EIO, "unlisted"), (errno.ETIMEDOUT, "unlisted"), (errno.ESTALE, "unlisted"),
                              (errno.EPERM, "unlisted"), (errno.ENOENT, "missing"), (errno.EDEADLK, "evicted")):
                look = os.lstat

                def lstat(p, *more, _n=no_, **k):
                    if os.fspath(p) == real:
                        raise OSError(_n, os.strerror(_n), p)
                    return look(p, *more, **k)
                with self.subTest(profile=prof, error=os.strerror(no_)), mock.patch.object(G.os, "lstat", lstat):
                    self.assertEqual(G.link_read(rules, a, link, G.walk_bases(rules, rules.starts()[0])), (None, want))

    def test_the_same_in_the_walk_of_other_readers(self):
        from hayfind import common as C
        self.write("Store/x.md")
        store, look = self.home / "Store", os.lstat
        os.symlink("x.md", str(store / "to.md"))
        for no_, kept in ((errno.EIO, {"to.md"}), (errno.ENOENT, set())):
            ctx = C.ScanCtx(full=True, known={}, stats=collections.Counter(), staging=Path(self.tmp))
            ctx.rules = self.rules_of({"roots": [str(self.home / "Docs")]})

            def lstat(p, *more, **k):
                if os.fspath(p) == str(store / "x.md") and sys._getframe(1).f_code.co_name == "walk":
                    raise OSError(no_, os.strerror(no_), p)
                return look(p, *more, **k)
            with self.subTest(error=os.strerror(no_)), mock.patch.object(G.os, "lstat", lstat):
                self.assertEqual([os.path.basename(p) for p, _st in G.walk(str(store), ctx)], ["x.md"])
                self.assertEqual(ctx.unlisted, kept)

    def rules_of(self, key):
        from hayfind import config
        prof = config.loads(json.dumps(dict({"contract": "profile", "contract_version": 1}, **key)), env=self.w.env())
        return L.Rules(L.settings(prof.get, self.w.env()))


class TestRenamed(Folders):
    """A file renamed in letter case only is one document, not two, whichever kind of profile."""

    def one(self, change, want, files=("Top/Sub/a.md", "Top/b.md")):
        for prof in ("roots", "locations"):
            with self.subTest(prof):
                shutil.rmtree(str(self.home / "Top"), True)
                self.write(*files)
                top = self.home / "Top"
                if prof == "roots":
                    self.w.profile({"roots": [str(top)]})
                else:
                    self.rows(yes(top))
                self.collect("--all")
                change(top)
                res = self.collect()
                self.assertEqual((self.files(), res.get("docs_kept_left_out", 0)), (want, 0))

    def test_in_letter_case_only(self):
        self.one(lambda top: os.rename(str(top / "b.md"), str(top / "B.md")), ["B.md", "Sub/a.md"])
        self.one(lambda top: os.rename(str(top / "Sub"), str(top / "sUB")), ["b.md", "sUB/a.md"])

    def test_a_folder_listed_twice_goes_down_to_one_name(self):
        self.write("Top/a.md")
        top = self.home / "Top"
        self.w.profile({"roots": [str(top), str(self.home / "tOP")]})
        self.collect()
        before = self.files()
        self.assertEqual(len(before), 2)
        self.rows(yes(top), naming=[top, self.home / "tOP"])
        self.assertEqual(self.collect().get("docs_removed"), 1)
        self.assertEqual(self.files(), ["a.md"])


class TestOpen(Folders):
    """The last look, as a file is opened (guard.safe_open): what the walk saw may have changed since."""

    def rules(self, *rows):
        s = {"locations": list(rows), "id_roots": [rows[0]["path"]], "contract_version": 2,
             "exclude.marker_file": ".hayfind-ignore"}
        return L.Rules(L.settings(s.get, {"HOME": str(self.home)}))

    def test_a_file_the_rules_dont_read_isnt_opened(self):
        self.write("Top/a.md", "Top/Old/b.md", "Other/c.md")
        top = self.home / "Top"
        rules = self.rules(yes(top), no(top / "Old"))
        self.assertTrue(G.safe_read_bytes(str(top / "a.md"), rules=rules))
        os.symlink(str(top / "Old" / "b.md"), str(top / "ln.md"))
        for p in (top / "Old" / "b.md", top / "oLD" / "B.md", Path(DATA + str(top / "Old" / "b.md")), top / "ln.md",
                  self.home / "Other" / "c.md"):
            with self.subTest(p=p), self.assertRaises(G.Refused):
                G.safe_read_bytes(str(p), rules=rules)

    def test_a_folder_that_changes_while_the_file_is_opened(self):
        self.write("Top/In/a.md", "Top/Old/a.md")
        top = self.home / "Top"
        real_open = os.open

        def marked():
            self.write("Top/In/.hayfind-ignore")

        def swapped():
            os.rename(str(top / "In"), str(top / "Was"))
            os.symlink(str(top / "Old"), str(top / "In"))
        for change in (marked, swapped):
            done, rules = [], self.rules(yes(top), no(top / "Old"))

            def opened(path, flags, *a, **k):            # the open that reads, not the look at how the name is spelled
                if not done and flags == os.O_RDONLY | G._NOFOLLOW and str(path).lower().endswith("in/a.md"):
                    done.append(1)
                    change()
                return real_open(path, flags, *a, **k)
            with self.subTest(change=change.__name__):
                with mock.patch.object(G.os, "open", opened), self.assertRaises((G.Refused, G.Changed)):
                    G.safe_read_bytes(str(top / ("iN" if change is marked else "In") / "a.md"), rules=rules)
                self.assertTrue(done)
            if change is marked:
                (top / "In" / ".hayfind-ignore").unlink()

    def test_a_folder_swapped_for_a_link_and_back_while_the_file_is_opened(self):
        self.write("Top/In/a.md", "Top/Old/a.md")
        top, real_open, done = self.home / "Top", os.open, []
        rules, real_look = self.rules(yes(top), no(top / "Old")), os.lstat

        def opened(path, flags, *a, **k):
            if not done and not flags & 0x8000 and str(path).endswith("In/a.md"):        # 0x8000: a look at the name
                done.append("swapped")
                os.rename(str(top / "In"), str(top / "Was"))
                os.symlink(str(top / "Old"), str(top / "In"))
            return real_open(path, flags, *a, **k)

        def looked(path, *a, **k):
            got = real_look(path, *a, **k)
            if done == ["swapped"] and str(path).endswith("In/a.md"):
                done.append("back")
                os.unlink(str(top / "In"))
                os.rename(str(top / "Was"), str(top / "In"))
            return got
        with mock.patch.object(G.os, "open", opened), mock.patch.object(G.os, "lstat", looked), \
                self.assertRaises((G.Refused, G.Changed)):
            G.safe_read_bytes(str(top / "In" / "a.md"), rules=rules)
        self.assertTrue(done)

    def test_swapped_between_the_answer_and_the_look_at_where_it_leads(self):
        """Every time the rules are asked about the path it is what it was; right after each answer it is a link."""
        self.write("Top/In/a.md", "Top/Old/a.md", "Other/a.md")
        top, real_read = self.home / "Top", L.Rules.read
        aside = self.home / "Aside"
        asked = str(top / "In" / "a.md")
        for swapped in (top / "In" / "a.md", top / "In"):
            for elsewhere in (top / "Old", self.home / "Other"):
                rules, done = self.rules(yes(top), no(top / "Old")), []
                to = elsewhere / "a.md" if swapped.name == "a.md" else elsewhere

                def read(rules_, path, *a, **k):
                    if str(path) != asked:
                        return real_read(rules_, path, *a, **k)
                    if swapped.is_symlink():
                        swapped.unlink()
                        os.rename(str(aside), str(swapped))
                    got = real_read(rules_, path, *a, **k)
                    os.rename(str(swapped), str(aside))
                    os.symlink(str(to), str(swapped))
                    done.append(got.yes)
                    return got
                with self.subTest(swapped=swapped.name, elsewhere=elsewhere.name):
                    with mock.patch.object(L.Rules, "read", read), self.assertRaises((G.Refused, G.Changed)):
                        G.safe_read_bytes(asked, rules=rules)
                    self.assertTrue(done and all(done))
                swapped.unlink()
                os.rename(str(aside), str(swapped))
        self.assertTrue(G.safe_read_bytes(asked, rules=self.rules(yes(top))))

    def test_a_file_reached_through_a_link_above_its_folder_is_read(self):
        """An older profile whose root is a link, and a link inside: the second look says yes to these."""
        self.write("Real/a.md", "Real/In/b.md")
        os.symlink(str(self.home / "Real"), str(self.home / "Top"))
        os.symlink("In/b.md", str(self.home / "Real" / "ln.md"))
        s = {"roots": [str(self.home / "Top")], "contract_version": 1, "exclude.marker_file": ".hayfind-ignore"}
        rules = L.Rules(L.settings(s.get, {"HOME": str(self.home)}))
        for n in ("a.md", "In/b.md", "ln.md"):
            with self.subTest(n=n), mock.patch.object(G.C, "ROOTS", {"file": [self.home / "Top"]}):
                self.assertTrue(G.safe_read_bytes(str(self.home / "Top" / n), rules=rules))

    def test_a_link_that_turns_back_into_a_folder_while_it_is_read(self):
        """readlink's EINVAL: the place is looked at again, as what it is now, and the run goes on."""
        self.write("Top/In/a.md", "Top/Old/a.md")
        top, real_link = self.home / "Top", os.readlink
        for now, wrong in (("folder", errno.EINVAL), ("gone", errno.ENOENT)):
            os.rename(str(top / "In"), str(top / "Was"))
            os.symlink(str(top / "Old"), str(top / "In"))
            done = []

            def read(path, *a, **k):
                if not done and str(path) == str(top / "In"):
                    done.append(1)
                    os.unlink(str(top / "In"))
                    if now == "folder":
                        os.rename(str(top / "Was"), str(top / "In"))
                    raise OSError(wrong, os.strerror(wrong), str(path))
                return real_link(path, *a, **k)
            with self.subTest(now=now), mock.patch.object(G.os, "readlink", read):
                self.assertEqual(G._resolve(str(top / "In" / "a.md"), {}), str(top / "In" / "a.md"))
                self.assertTrue(done)

    def test_what_the_rules_cant_tell_isnt_opened(self):
        self.write("Top/a.md", ".claude/projects/-p/c.jsonl")
        rules, unsure = self.rules(yes(self.home / "Top")), L.Answer(None, L.CANT_TELL, reason="the disk is busy")
        chat = self.home / ".claude" / "projects" / "-p" / "c.jsonl"
        with mock.patch.object(L.Rules, "read", lambda *a, **k: unsure), self.assertRaises(G.Changed):
            G.safe_open(str(self.home / "Top" / "a.md"), rules=rules)
        with mock.patch.object(L.Rules, "left_out", lambda *a, **k: unsure), self.assertRaises(G.Changed), \
                mock.patch.object(G.C, "ROOTS", {"convo": (chat.parents[1],)}):
            G.safe_open(str(chat), out=rules)

    def test_a_file_opened_without_rules_gets_the_profiles(self):
        """A plug-in's reader that opens a file below an indexed folder and hands no rules over."""
        self.write("Top/a.md", "Top/Old/b.md")
        top = self.home / "Top"
        rules = self.rules(yes(top), no(top / "Old"))
        with mock.patch.object(G.C, "ROOTS", {"file": (top,)}), mock.patch.object(G.C, "has_rows", lambda: True), \
                mock.patch.object(G.C, "rules", lambda *a, **k: rules):
            self.assertTrue(G.safe_read_bytes(str(top / "a.md")))
            with self.assertRaises(G.Refused):
                G.safe_read_bytes(str(top / "Old" / "b.md"))

    def chat(self, change, old):
        """What the reader of conversations gets when change(project, a left-out one) comes just before it opens."""
        from hayfind import common as C
        from hayfind.readers import convo as V
        projects = self.home / ".claude" / "projects"
        for proj, words in (("-open", "compost heaps"), ("-shut", "zebra quartz")):
            transcript(projects, proj, CONVO, words)
        shut, keys = str(projects / "-shut"), {"exclude.marker_file": ".hayfind-ignore"}
        keys.update({"exclude.paths": [shut]} if old else {"locations": [no(shut)], "contract_version": 2})
        ctx = C.ScanCtx(full=True, known={}, stats=collections.Counter(), staging=Path(self.tmp))
        ctx.rules, real_open, done = L.Rules(L.settings(keys.get, {"HOME": str(self.home)})), G.safe_open, []

        def opened(path, *a, **k):
            if not done:
                done.append(1)
                change(projects / "-open", projects / "-shut")
            return real_open(path, *a, **k)
        with mock.patch.object(C, "PROJECTS", projects), mock.patch.object(C, "ROOTS", {"convo": (projects,)}), \
                mock.patch.object(G, "safe_open", opened):
            got = [d.doc_id for d in V.scan(ctx) if isinstance(d, C.Doc)]
        self.assertTrue(done)
        shutil.rmtree(str(projects))
        return got

    def test_a_conversation_whose_project_is_closed_during_the_run(self):
        def swapped(here, shut):
            os.rename(str(here), str(here) + "-was")
            os.symlink(str(shut), str(here))

        def marked(here, shut):
            (here / ".hayfind-ignore").write_text("")
        for old in (True, False):
            self.assertEqual(self.chat(lambda here, shut: None, old), ["convo:" + CONVO])
            for change in (swapped, marked):
                with self.subTest(old=old, change=change.__name__):
                    self.assertEqual(self.chat(change, old), [])


class TestAsked(Folders):
    """What an app may ask for by a path (show, --in): a place that isn't read answers like one that isn't there."""

    CODE = """
import sqlite3, sys, os
sys.path.insert(0, sys.argv[1])
from hayfind import common as C, infolder as I
db = sqlite3.connect(str(C.P.index_db))
known = [r[0] for r in db.execute("SELECT path FROM documents")]
def forms(p):
    try:
        return I.resolve([p], known)
    except I.Refused as e:
        return str(e)
for p in sys.argv[2:]:
    print(repr((C.resolve_doc(db, p), forms(p))).replace(p, "<asked>").replace(p.split("/Top/", 1)[-1], "<rel>"))
"""

    def ask(self, *paths):
        r = subprocess.run([sys.executable, "-B", "-c", self.CODE, str(Path(G.__file__).parents[1])] + [
            str(p) for p in paths], env=self.w.env(), capture_output=True, text=True, timeout=120, cwd=self.tmp)
        self.assertEqual(r.returncode, 0, r.stderr[-2000:])
        return r.stdout.splitlines()

    def test_a_link_in_a_place_that_isnt_read(self):
        self.write("Top/In/a.md", "Top/Old/b.md", "Shut/c.md", ".ssh/d.md")
        top, shut = self.home / "Top", self.home / "Shut"
        for d in (top / "Old", shut):
            os.symlink(str(top / "In"), str(d / "in"))
            os.symlink(str(self.home / ".ssh"), str(d / "ssh"))
            os.symlink("loop", str(d / "loop"))
        for profile in ("rows", "roots"):
            if profile == "rows":
                self.rows(yes(top), no(top / "Old"))
            else:
                self.w.profile({"roots": [str(top)], "exclude": {"paths": [str(top / "Old")]}})
            self.collect()
            self.assertEqual(self.files(), ["In/a.md"])
            for d in (top / "Old", shut):
                none = self.ask(d / "nothing")
                self.assertTrue(none[0].startswith("(None, "), none)
                for rel in ("in/a.md", "in", "ssh", "ssh/d.md", "loop", "loop/x"):
                    with self.subTest(profile=profile, d=d.name, rel=rel):
                        self.assertEqual(self.ask(d / rel), none)


class TestOtherSources(Folders):
    def world(self, *rows):
        notes_store(self.home / "Library/Group Containers/group.com.apple.notes/NoteStore.sqlite")
        self.projects = self.home / ".claude" / "projects"
        transcript(self.projects, "-proj-a", CONVO, "compost heaps")
        self.write("Docs/a.md", "Library/Mobile Documents/com~apple~CloudDocs/cloud.md", "Library/Preferences/p.md")
        self.on = {"sources": {"apple_notes": True}}
        self.rows(*rows, **self.on)
        self.collect()
        return self.w.docs()

    def test_one_folder_and_chats_and_notes_stay(self):
        self.w.profile({"roots": [str(self.home / "Docs")], "sources": {"apple_notes": True}})
        self.world(yes(self.home / "Docs"))
        before = self.texts()
        self.assertTrue([d for d in before if d.startswith("note:")])
        self.assertIn("convo:" + CONVO, before)
        self.collect("--all")
        self.assertEqual(self.texts(), before)

    def test_the_whole_home(self):
        cloud = self.home / "Library/Mobile Documents/com~apple~CloudDocs"
        docs = self.world(yes(self.home))
        self.assertEqual([d for d in docs if d.startswith("file:")], ["file:Docs/a.md"])
        self.assertTrue([d for d in docs if d.startswith("note:")])  # ~/Library's own rule binds files alone
        self.rows(yes(self.home), yes(cloud), naming=[self.home], **self.on)
        self.collect()
        self.assertEqual(self.files(), ["Docs/a.md", "Library/Mobile Documents/com~apple~CloudDocs/cloud.md"])

    def test_a_row_that_leaves_them_out(self):
        old = self.world(yes(self.home / "Docs"))
        notes = self.home / "Library/Group Containers"
        self.rows(yes(self.home / "Docs"), no(notes), no(self.projects / "-proj-b"), **self.on)
        second = "22222222-bbbb-4c2d-9e3f-000000000002"
        transcript(self.projects, "-proj-b", second, "zebra quartz")
        db = sqlite3.connect(str(notes / "group.com.apple.notes" / "NoteStore.sqlite"))
        db.execute("UPDATE ZICCLOUDSYNCINGOBJECT SET ZTITLE1 = 'Rye starter renamed', ZMODIFICATIONDATE1 = "
                   "ZMODIFICATIONDATE1 + 86400 WHERE ZIDENTIFIER = 'NOTE-0006'")
        db.commit()
        db.close()
        res = self.collect()
        self.assertEqual([r[2] for r in self.table("documents") if r[1] == "note"], [])
        self.assertEqual(res.get("docs_deleted", 0), 0)
        self.assertEqual(self.w.docs(), [d for d in old if not d.startswith("note:")])
        self.assertFalse((self.w.state / "stores" / "NoteStore.sqlite").exists())     # hayfind's own copy


class TestRawCopies(Folders):
    """The job's raw mode: bash copied the app's stores, and this program looks at nothing of its own accord in the
    app's folder."""

    def found(self, *rows):
        from hayfind import common as C
        from hayfind.readers import apple as A
        app, raw = self.home / "Library/App/Stores", Path(self.tmp) / "stores"
        for d in (app, raw / "raw"):
            d.mkdir(parents=True, exist_ok=True)
            for name in ("Data-1.sqlite", "Data-2.sqlite"):
                (d / name).write_bytes(b"x")
        s = {"locations": [yes(self.home / "Docs"), *rows], "id_roots": [str(self.home / "Docs")],
             "contract_version": 2, "exclude.marker_file": ".hayfind-ignore"}
        s = L.settings(s.get, self.w.env())
        ctx = C.ScanCtx(full=True, known={}, stats=collections.Counter(), staging=Path(self.tmp))
        ctx.rules, touched = L.Rules(s), []

        def noted(real):
            def call(p, *a, **k):
                if isinstance(p, (str, os.PathLike)) and os.fspath(p).startswith(str(app)):
                    touched.append(os.fspath(p))
                return real(p, *a, **k)
            return call
        with mock.patch.dict(os.environ, {"HAYFIND_APPLE_RAW": "1"}), mock.patch.object(C, "REM_DIR", app), \
                mock.patch.object(C, "rules", lambda disk=True, *a: L.Rules(s, disk)), \
                mock.patch.object(A, "_raw_dir", lambda: raw / "raw"), \
                mock.patch.object(os, "open", noted(os.open)), mock.patch.object(os, "scandir", noted(os.scandir)):
            names = [os.path.basename(p) for p, _st in A._rem_stores(ctx)]
        self.assertLessEqual(set(touched), {r["path"] for r in rows})      # a row's own place is looked up, no more
        return names, sorted(getattr(ctx, "left_out", ()))

    def test_a_store_left_out_by_itself(self):
        app = self.home / "Library/App/Stores"
        both = ["Data-1.sqlite", "Data-2.sqlite"]
        self.assertEqual(self.found(), (both, []))
        self.assertEqual(self.found(no(app / both[0])), (both[1:], both[:1]))
        self.assertEqual(self.found(no(app)), ([], [""]))


class TestStates(Folders):
    def test_a_left_out_row_that_leaves_nothing_out(self):
        self.write("Docs/a.md", "Docs/Old/b.md", ".ssh/config.md")
        docs, way = self.home / "Docs", self.home / ".ssh" / "way"
        login = docs / "project" / ".aws"                # never read wherever it is, so there is nothing to say of it
        login.mkdir(parents=True)
        os.symlink(str(docs / "Old"), str(way))
        for prof in ("rows", "roots"):
            if prof == "rows":
                self.rows(yes(docs), no(way), no(self.home / ".ssh"), no(login), no(docs / "Gone"))
            else:
                self.w.profile({"roots": [str(docs)], "exclude": {"paths": [
                    str(way), str(self.home / ".ssh"), str(login), "/.nofollow" + str(docs / "Old")]}})
            with self.subTest(prof):
                rc, out, _ = self.w.run(CLI, "doctor", "--json")
                rows = [r for r in json.loads(out)["checks"] if r["id"] == "folders"]
                want = [("warn", "%s leaves nothing out: hayfind never looks in there. Name the folder itself." % way)]
                if prof == "rows":                       # that one is gone, which is another thing
                    want.append(("warn", "left out, but not there any more: ~/Docs/Gone. If you renamed it, leave out "
                                         "the new name"))
                self.assertEqual([(r["level"], r["message"]) for r in rows], want)

    def test_the_alert_for_a_folder_that_is_gone(self):
        self.write("Docs/a.md")
        self.rows(yes(self.home / "Docs"), yes(self.home / "Gone"))
        self.collect()
        self.assertEqual(self.w.alerts(), ["root-missing"])
        said = "".join(p.read_text(encoding="utf-8", errors="replace") for p in Path(self.tmp).rglob("*alerts*")
                       if p.is_file()) + self.logs()
        self.assertIn("1 of your folders are missing", said)
        self.assertNotIn("roots", said)

    def test_one_row_in_a_place_hayfind_never_reads(self):
        self.write("Docs/a.md", ".ssh/config.md")
        self.rows(yes(self.home / ".ssh"), yes(self.home / "Docs"), naming=[self.home / "Docs"])
        res = self.collect()
        self.assertEqual((self.files(), res.get("roots_refused"), res["ok"]), (["a.md"], 1, True))
        rc, out, _ = self.w.run(CLI, "doctor", "--json")
        rows = [r for r in json.loads(out)["checks"] if r["id"] == "folders"]
        self.assertEqual([(r["level"], r["message"]) for r in rows],
                         [("warn", "hayfind never reads %s, and no setting changes that." % (self.home / ".ssh"))])

    def test_every_row_in_such_a_place(self):
        self.write(".ssh/config.md")
        self.rows(yes(self.home / ".ssh"))
        res = self.collect(rc=6)
        self.assertEqual((res["access.file"], res["failed"]), ("denied", "skipped"))
        self.assertEqual(self.w.alerts(), ["permission"])
        self.assertNotIn("Full Disk Access may have dropped", self.logs())

    def test_the_documents_of_a_refused_root_of_an_old_profile_go(self):
        self.write("Docs/a.md", "Docs/Inner/b.md", "More/c.md")
        inner = self.home / "Docs" / "Inner"
        self.w.profile({"roots": [str(self.home / "Docs"), str(inner), str(self.home / "More")]})
        self.collect()
        self.assertEqual(self.files(), [str(self.home / "More" / "c.md"), "Inner/b.md", "a.md"])
        (inner / "Login Data").write_text("x", encoding="utf-8")     # what marks a browser's profile
        (inner / "Local State").write_text("x", encoding="utf-8")
        self.write("More/new.md")
        res = self.collect()
        self.assertEqual((res.get("roots_refused"), res.get("docs_deleted", 0)), (1, 0))
        self.assertEqual(self.files(), [str(self.home / "More" / "c.md"), str(self.home / "More" / "new.md"), "a.md"])
        # what a browser's file leaves out goes under the cap, as beside `locations`; it isn't refused for its own sake
        self.assertEqual((res.get("docs_removed"), res.get("docs_refused", 0)), (1, 0))

    def test_a_link_out_of_an_inner_root_of_an_old_profile(self):
        self.write("Docs/a.md", "Docs/Inner/b.md")
        docs = self.home / "Docs"
        os.symlink(str(docs / "a.md"), str(docs / "Inner" / "ln.md"))
        self.w.profile({"roots": [DATA + str(docs / "Inner"), str(docs)]})
        self.collect()
        self.assertEqual(self.files(), [str(docs / "Inner" / "b.md"), str(docs / "Inner" / "ln.md"),
                                        str(docs / "a.md"), "b.md"])

    def test_macos_denies_the_first_folder(self):
        self.write("One/a.md", "Two/b.md")
        one, two = self.home / "One", self.home / "Two"
        self.rows(yes(one), yes(two), naming=[one, two])
        self.collect()
        for d in (one, two):
            self.addCleanup(os.chmod, str(d), 0o700)
        os.chmod(str(one), 0)
        self.write("Two/c.md")
        res = self.collect()
        self.assertEqual(self.files(), [str(two / "b.md"), str(two / "c.md"), "a.md"])
        self.assertEqual((res["ok"], self.w.alerts()), (True, ["folder-denied"]))
        os.chmod(str(two), 0)
        self.assertEqual(self.collect(rc=6)["access.file"], "denied")
        self.assertEqual(len(self.files()), 3)

    def test_an_old_key_beside_locations_takes_away_and_is_named(self):
        self.write("Top/a.md", "Top/Old/b.md", "More/c.md")
        top = self.home / "Top"
        self.rows(yes(top), roots=[str(self.home / "More")], exclude={"paths": [str(top / "Old")]})
        self.collect()
        self.assertEqual(self.files(), ["a.md"])
        rc, out, _ = self.w.run(CLI, "doctor", "--json")
        said = [r["message"] for r in json.loads(out)["checks"] if r["id"] == "profile" and r["level"] == "warn"]
        for key in ("roots", "exclude.paths"):
            self.assertIn("`%s` is still in your profile beside `locations`. It can only leave things out now. To "
                          "index a folder, use `hayfind locations add`" % key, said)


class TestSetupRoot(Folders):
    def add(self, *paths):
        return SU.add_roots(str(self.w.profile_path), [str(p) for p in paths], self.w.env())

    def data(self):
        return json.loads(self.w.profile_path.read_text(encoding="utf-8"))

    def test_a_row_is_added_and_read(self):
        self.write("Top/a.md", "Top/Old/b.md", "More/c.md")
        top, more = self.home / "Top", self.home / "More"
        self.rows(yes(top), no(top / "Old"))
        self.assertEqual(self.add(top, more), [str(more)])           # Top is read already
        self.assertEqual(self.data()["locations"], [yes(top), no(top / "Old"), yes(more)])
        self.assertNotIn("roots", self.data())
        self.collect()
        self.assertEqual(self.files(), [str(more / "c.md"), "a.md"])
        self.assertEqual(self.add(top / "oLD"), [str(top / "oLD")])  # the row that left it out goes
        self.assertEqual(self.data()["locations"], [yes(top), yes(more), yes(top / "oLD")])
        self.collect()
        self.assertEqual(self.files(), [str(more / "c.md"), "Old/b.md", "a.md"])

    def test_one_that_stays_left_out_is_refused(self):
        self.write("Top/a.md", "Top/Old/b.md", "Top/Quiet/c.md", "Top/Quiet/.hayfind-ignore")
        top = self.home / "Top"
        self.rows(yes(top), exclude={"paths": [str(top / "Old")]})
        before = self.w.profile_path.read_bytes()
        for p, said in ((top / "Old", "exclude.paths"), (top / "Quiet", ".hayfind-ignore")):
            with self.assertRaises(SU.SetupError) as e:
                self.add(p)
            self.assertIn(said, str(e.exception))
        self.assertEqual(self.w.profile_path.read_bytes(), before)

    def test_an_old_profile_gets_a_root(self):
        self.write("Top/a.md", "More/c.md")
        self.w.profile({"roots": [str(self.home / "Top")]})
        self.assertEqual(self.add(self.home / "More"), [str(self.home / "More")])
        self.assertEqual(self.data()["roots"], [str(self.home / "Top"), str(self.home / "More")])
        self.assertNotIn("locations", self.data())

    def test_a_new_profile_reads_and_names_like_one_with_roots(self):
        self.write("Top/a.md", "More/c.md")
        dirs = [str(self.home / "Top"), str(self.home / "More")]
        new = SU.initial_profile({"name": "exact"}, None, dirs)
        self.assertEqual((new["locations"], new["id_roots"]), ([yes(d) for d in dirs], dirs[:1]))
        seen = []
        for prof in (new, {"roots": dirs}):
            shutil.rmtree(str(self.w.state))
            self.w.state.mkdir(mode=0o700)
            self.w.profile(prof)
            self.collect()
            seen.append(self.texts())
        self.assertEqual(set(seen[0]), {"file:a.md", "file:" + dirs[1] + "/c.md"})
        self.assertEqual(*seen)


class TestOneFolder(Folders):
    def test_nothing_else_is_touched(self):
        self.write("One/a.md", "One/sub/b.md", "One/sub/gone.md", "Two/c.md")
        one, two = self.home / "One", self.home / "Two"
        for old in (True, False):
            with self.subTest(old=old):
                shutil.rmtree(str(self.w.state))
                self.w.state.mkdir(mode=0o700)
                self.write("One/a.md", "One/sub/gone.md", "Two/c.md")
                for p in (one / "new.md", one / "sub" / "new.md", two / "new.md"):
                    if p.exists():
                        p.unlink()
                if old:
                    self.w.profile({"roots": [str(one), str(two)]})
                else:
                    self.rows(yes(one), yes(two), naming=[one, two])
                self.collect()
                before, runs, states = self.texts(), len(self.w.runs()), self.table("folder_states")
                ok = [r for r in self.table("meta") if r[0] == "last_collect_ok"]
                for gone in (one / "a.md", one / "sub" / "gone.md", two / "c.md"):
                    gone.unlink()
                self.write("One/new.md", "One/sub/new.md", "Two/new.md")
                res = self.collect("--folder", str(one / "SUB"))
                want = dict(before)
                del want["file:sub/gone.md"]
                after = self.texts()
                self.assertEqual(set(after) - set(want), {"file:sub/new.md"})
                self.assertEqual({k: after[k] for k in want}, want)
                self.assertEqual(res.get("docs_deleted"), 1)
                self.assertEqual(len(self.w.runs()), runs + 1)
                self.assertEqual([r for r in self.table("meta") if r[0] == "last_collect_ok"], ok)
                self.assertEqual(self.table("folder_states"), states)
                db = self.w.db()
                self.assertEqual([k for k, in db.execute("SELECT kind FROM runs ORDER BY rowid")],
                                 ["collect"] * runs + ["collect-folder"])
                db.close()

    def test_a_folder_that_isnt_read(self):
        self.write("One/a.md", "One/Old/b.md", "Two/c.md")
        self.rows(yes(self.home / "One"), no(self.home / "One" / "Old"))
        self.collect()
        for p in ("Two", "One/Old"):
            got, res, err = self.w.collect("--folder", str(self.home / p))
            self.assertNotEqual(got, 0)
            self.assertIn("Nothing was read", err)
        self.assertEqual(self.files(), ["a.md"])

    def test_a_folder_that_is_gone_or_closed_fails_and_keeps_its_documents(self):
        self.write("One/a.md", "One/sub/b.md")
        sub, aside = self.home / "One" / "sub", self.home / "aside"
        self.rows(yes(self.home / "One"))
        self.collect()
        sub.rename(aside)
        self.collect("--folder", str(sub), rc=6)
        aside.rename(sub)
        self.addCleanup(sub.chmod, 0o700)
        sub.chmod(0)
        self.collect("--folder", str(sub), rc=6)
        self.assertEqual(self.files(), ["a.md", "sub/b.md"])


class TestWords(unittest.TestCase):
    def test_the_guard_knows_the_rules_by_their_names(self):
        # guard.py compares an answer's rule with these words, since locations imports the guard and not the reverse
        self.assertEqual((L.DENIED, L.MARKER, L.LEFT_OUT, L.NO_ROW, L.OWN_FOLDER, L.LINK_FOLDER, L.LINK_OUTSIDE,
                          L.LINK_TARGET),
                         ("denied", "marker", "left_out", "no_row", "own_folder", "link_folder", "link_outside",
                          "link_target"))
        self.assertEqual(set(G._LINK_SAID), {L.LINK_FOLDER, L.LINK_OUTSIDE})
        self.assertEqual(set(D.FOLDER_TEXTS), {L.DENIED, L.OWN_FOLDER, L.FILE_ROW, L.MARKER, L.CANT_TELL})

    def test_doctor_share_cleans_every_folder_row(self):
        home = tempfile.mkdtemp(prefix="hf-fr-", dir="/private/tmp")
        self.addCleanup(shutil.rmtree, home, True)
        sh = D.Sharer({"HOME": home, "HAYFIND_HOME": home + "/.hayfind"}, None)
        at = {"PATH": home + "/Zebra quartz", "FOLDER": home + "/Zebra quartz/Plan B", "NAME": ".quagga-marker",
              "REASON": "Errno 5 Input/output error"}
        for rule, (text, _fix) in list(D.FOLDER_TEXTS.items()) + [("nothing", D.LEAVES_NOTHING_OUT)]:
            for k, v in at.items():
                text = text.replace("{%s}" % k, v)
            with self.subTest(rule=rule):
                said = sh.row({"id": "folders", "level": "warn", "message": text, "fix": None})["message"]
                self.assertNotEqual(said, "<text>")
                self.assertIn("hayfind" if rule != L.MARKER else "stays left out", said)
                for word in ("Zebra", "quartz", "Plan B", "quagga", home):
                    self.assertNotIn(word, said)


if __name__ == "__main__":
    unittest.main()
