"""test_s_index_order.py: which texts are prepared for search by meaning first, the profile's order.first, and what
status, the settings page and `doctor --share` say about it.

    scripts/run-tests.sh test_s_index_order

The order is made from an invented index in memory (hayfind.order.arrange), with locations.Rules on invented folders in
/tmp where a chosen folder is looked up. What embed does with it is in test_v_index_order.py.
"""
from __future__ import annotations

import copy
import json
import os
import shutil
import sqlite3
import tempfile
import unittest
from unittest import mock

from _harness import require_temp_home   # noqa: E402

require_temp_home("test_s_index_order")

from hayfind import cmd_status           # noqa: E402
from hayfind import common as C          # noqa: E402
from hayfind import config, doctor, facts, locations, order, overview   # noqa: E402
from hayfind import profile_store as S   # noqa: E402
from test_s_cli import Base, build_index, clean_env, run_cli   # noqa: E402
from test_s_status_gen import plant      # noqa: E402

TODAY = 20261223


class Index(object):
    """documents and chunks in memory; a text is its own hash."""

    def __init__(self, *docs):
        self.db = sqlite3.connect(":memory:")
        self.db.executescript("CREATE TABLE documents(doc_id TEXT PRIMARY KEY, source TEXT, date TEXT, "
                              "date_last TEXT, path TEXT, state TEXT, extra TEXT NOT NULL DEFAULT '{}'); CREATE TABLE chunks("
                              "chunk_id INTEGER PRIMARY KEY, doc_id TEXT, text_hash TEXT)")
        self.missing = {}
        for n, (source, date, texts) in enumerate(docs):
            self.add(source, date, texts, n)

    def add(self, source, date, texts, n, path=None, last=None, state="live"):
        doc = "file:" + path if path is not None and source == "file" else "%s:%s" % (source, n)
        self.db.execute("INSERT INTO documents VALUES (?,?,?,?,?,?,'{}')", (doc, source, date, last, path or "", state))
        for t in texts.split() if isinstance(texts, str) else texts:
            self.db.execute("INSERT INTO chunks(doc_id, text_hash) VALUES (?,?)", (doc, t))
            self.missing[t] = len(t)
        return self

    def plan(self, first=(), since=None, rules=None, today=TODAY):
        return order.arrange(self.db, self.missing, first, since, today, rules)

    def order(self, *a, **k):
        return self.plan(*a, **k).hashes


class TestTheOrder(unittest.TestCase):
    def mixed(self):
        return Index(("page", "2026-12-01", "page"), ("convo", "2026-11-01", "chat"), ("file", "2026-10-01", "file"),
                     ("mails", "2026-10-15", "mail"), ("reminder", "2020-01-01", "reminder"),
                     ("note", "2019-01-01", "note"), ("page", "2026-12-20", "newpage"), ("note", "2026-12-21", "newnote"),
                     ("file", "2026-12-22", "newfile"))

    def test_the_groups(self):
        with mock.patch.object(order, "BLOCK", 1):
            got = self.mixed().order(since=20261220)
        self.assertEqual(got, ["newnote", "newfile", "newpage", "reminder", "note", "chat", "mail", "file", "page"])

    def test_without_a_day_nothing_is_new(self):
        self.assertEqual(self.mixed().order(), ["note", "newnote", "reminder", "chat", "file", "mail", "newfile",
                                                "page", "newpage"])

    def test_the_day_itself_is_new_and_the_one_before_is_not(self):
        ix = Index(("page", "2026-12-20", "a"), ("page", "2026-12-19", "b"), ("note", "2026-01-01", "c"))
        self.assertEqual(ix.order(since=20261220), ["a", "c", "b"])

    def test_the_last_change_counts_and_not_the_first_day(self):
        ix = Index(("note", "2026-01-01", "note")).add("page", "2020-01-01", "page", 7, last="2026-12-23")
        self.assertEqual(ix.order(since=TODAY), ["page", "note"])

    def test_a_day_to_come_is_today_but_not_new(self):
        ix = Index(("page", "2027-05-01", "future"), ("page", "2026-12-23", "now"), ("page", "2026-12-22", "x"),
                   ("note", "2020-01-01", "note"))
        with mock.patch.object(order, "BLOCK", 1):
            self.assertEqual(ix.order(since=TODAY), ["now", "note", "future", "x"])
            ix = Index(("page", "2027-05-01", "b"), ("page", "2026-12-30", "a"), ("page", "2026-12-23", "c"))
            self.assertEqual(ix.order(), ["a", "b", "c"])           # one day: by their hash

    def test_no_date_or_a_wrong_one_is_the_oldest(self):
        ix = Index(("file", None, "none"), ("file", "2026-13-40", "bad"), ("file", "", "empty"),
                   ("file", "1999-01-01", "old"))
        with mock.patch.object(order, "BLOCK", 1):
            self.assertEqual(ix.order(since=0), ["old", "bad", "empty", "none"])

    def test_everything_from_today(self):
        docs = [(s, "2026-12-23", s) for s in ("page", "file", "convo", "note")]
        self.assertEqual(Index(*docs).order(since=TODAY), ["note", "file", "convo", "page"])

    def test_a_text_of_two_kinds_goes_by_the_better_one(self):
        ix = Index(("page", "2026-12-01", "both page"), ("note", "2020-01-01", "both"), ("file", "2026-12-01", "file"))
        self.assertEqual(ix.order(), ["both", "file", "page"])
        got = ix.plan().facts(1)["kinds"]                # and counts for both
        self.assertEqual((got["note"]["waits"], got["page"]["waits"]), (None, 20261201))
        self.assertEqual(ix.plan().facts(0)["kinds"]["page"]["waits"], 20261201)

    def test_newest_first_in_blocks_and_the_shortest_first_in_one(self):
        ix = Index(*[("file", "2026-%02d-01" % m, "x" * (m % 5 + 1) + str(m)) for m in range(1, 13)])
        with mock.patch.object(order, "BLOCK", 4):
            got = ix.order()
        months = [int(t.lstrip("x")) for t in got]
        self.assertEqual([sorted(months[i:i + 4]) for i in (0, 4, 8)], [[9, 10, 11, 12], [5, 6, 7, 8], [1, 2, 3, 4]])
        for i in (0, 4, 8):
            self.assertEqual([len(t) for t in got[i:i + 4]], sorted(len(t) for t in got[i:i + 4]))

    def test_each_text_once_and_the_same_order_every_time(self):
        docs = [(s, "2026-%02d-03" % (i % 12 + 1), " ".join("%s%d" % (s, (i * 7 + j) % 40) for j in range(5)))
                for i, s in enumerate(["file", "note", "page", "convo"] * 20)]
        one = Index(*docs)
        got = one.order(["pages"], since=20261101)
        self.assertEqual(sorted(got), sorted(one.missing))
        self.assertEqual(got, Index(*reversed(docs)).order(["pages"], since=20261101))
        with mock.patch.object(order, "FEW", 0):         # one pass over the chunks: the same
            self.assertEqual(one.order(["pages"], since=20261101), got)

    def test_only_what_waits_is_in_it(self):
        ix = Index(("file", "2026-01-01", "has waits"))
        del ix.missing["has"]
        self.assertEqual(ix.order(), ["waits"])

    def test_kinds_are_chosen_in_the_order_of_the_list(self):
        self.assertEqual(self.mixed().order(["pages", "chats"], since=20261222),
                         ["newfile", "page", "newpage", "chat", "note", "newnote", "reminder", "file", "mail"])


class TestAFolder(unittest.TestCase):
    def setUp(self):
        self.base = os.path.realpath(tempfile.mkdtemp(prefix="hf-io-", dir="/tmp"))
        self.addCleanup(shutil.rmtree, self.base, True)
        for d in ("Docs/Work/Deep", "Docs/Workshop", "Docs/Other"):
            os.makedirs(os.path.join(self.base, d))
        env = mock.patch.dict(os.environ, {"HOME": self.base})
        env.start()
        self.addCleanup(env.stop)

    def rules(self):
        return locations.Rules(locations.settings({"contract_version": 2, "id_roots": [self.base + "/Docs"], "locations":
                                                   [{"path": self.base + "/Docs", "index": True}]}.get))

    def index(self):
        ix = Index()
        for n, (path, text) in enumerate((("Work/Deep/a.md", "deep"), ("Work/b.md", "work"), ("Workshop/c.md", "shop"),
                                          ("Other/d.md", "other"))):
            ix.add("file", "2026-0%d-01" % (n + 1), text, n, path=path)
        return ix.add("note", "2026-01-01", "note", 9)

    def first(self, *chosen):
        """The texts that go before the notes."""
        got = self.index().order(list(chosen), rules=self.rules)
        return sorted(got[:got.index("note")])

    def test_everything_below_it_and_nothing_beside_it(self):
        self.assertEqual(self.first("~/Docs/Work"), ["deep", "work"])
        self.assertEqual(self.first("~/Docs/Work/"), ["deep", "work"])
        self.assertEqual(self.first(self.base + "/Docs/Work/Deep"), ["deep"])
        self.assertEqual(self.first("~/Docs"), ["deep", "other", "shop", "work"])
        self.assertEqual(self.first("~"), ["deep", "other", "shop", "work"])

    def test_the_other_letter_case_and_a_link_lead_to_the_same_folder(self):
        os.symlink(self.base + "/Docs/Work", self.base + "/shortcut")
        self.assertEqual(self.first("~/shortcut"), ["deep", "work"])
        if os.path.exists(self.base + "/docs/WORK"):     # a disk that takes both cases, as macOS sets one up
            self.assertEqual(self.first("~/docs/WORK"), ["deep", "work"])

    def test_a_folder_that_is_gone_is_told_by_its_name(self):
        shutil.rmtree(self.base + "/Docs/Work")
        self.assertEqual(self.first("~/Docs/Work"), ["deep", "work"])
        self.assertEqual(self.first("~/Docs/WORK"), ["deep", "work"])

    def test_one_that_is_not_there_or_not_indexed_changes_nothing(self):
        for x in ("~/Nowhere", "/Volumes/Nodisk/x", "~/Docs/Wor"):
            self.assertEqual(self.first(x), [], x)

    def test_folder_and_kind_in_the_order_of_the_list(self):
        got = self.index().order(["~/Docs/Other", "notes", "~/Docs/Work"], rules=self.rules)
        self.assertEqual(got, ["other", "note", "deep", "work", "shop"])
        got = self.index().order(["~/Docs/Work", "files"], rules=self.rules)
        self.assertEqual(sorted(got[:2]) + got[2:], ["deep", "work", "shop", "other", "note"])
        got = self.index().order(["files", "~/Docs/Work"], rules=self.rules)     # in both: the first of the two counts
        self.assertEqual(got, ["deep", "shop", "work", "other", "note"])

    def test_rules_that_fail_leave_the_kinds(self):
        def broken():
            raise OSError("no")
        self.assertEqual(self.index().order(["~/Docs/Other", "files"], rules=broken)[-1], "note")


class TestTheSetting(unittest.TestCase):
    def load(self, first):
        return config.loads(json.dumps({"contract": "profile", "contract_version": 1, "order": {"first": first}}))

    def test_a_wrong_value_is_a_warning_and_no_stop(self):
        for bad in ("notes", ["mail"], ["Work"], [""], [1], ["notes", "notes"], ["~/Work", "~/Work/"], ["~x"], None,
                    ["~/f%d" % i for i in range(21)], ["/Secretplan/x", "Secretplan"], ["~/a\0b"]):
            with self.subTest(bad=bad):
                prof = self.load(bad)
                self.assertEqual(prof.get("order.first"), [])
                said = [w for w in prof.warnings if w.startswith("order.first ")]
                self.assertEqual(len(said), 1)
                self.assertNotIn("Secretplan", said[0])
                self.assertIsNotNone(order.check(prof))
        prof = config.loads(json.dumps({"contract": "profile", "contract_version": 1, "order": ["notes"]}))
        self.assertEqual((prof.get("order.first"), bool(order.check(prof))), ([], True))

    def test_a_right_one_is_kept_as_it_was_written(self):
        for good in ([], ["notes"], ["~/Work", "~/Workshop", "pages"], ["~/f%d" % i for i in range(20)]):
            prof = self.load(good)
            self.assertEqual((prof.get("order.first"), list(prof.warnings), order.check(prof)), (good, [], None))

    def test_the_same_words_everywhere(self):
        """The change, its history, the settings page and the person's own window say the value alike."""
        from hayfind import plan
        for value, says in ((["~/Letters, old", "notes"], '"~/Letters, old", notes'), (None, "the suggested order"),
                            ([], "the suggested order")):
            changes = {"order.first": {"was": ["pages"], "now": value}}
            listed = plan.change_list(changes)
            self.assertEqual(listed, overview._changes(changes))
            self.assertEqual(plan.said_changes(listed), "set order.first to " + says)
            self.assertEqual(overview.changes_words(listed), "set order.first to " + says)
            line = {"what": "setting", "key": "order.first", "value": value}
            self.assertEqual(facts.for_person({"id": "p", "rows": [], "lines": [line]}), [plan.words(line)])
            self.assertIn("first: %s. Then" % says if value else "in the suggested order: ", plan.words(line))
        shared = [{"what": "setting", "path": None, "name": None, "key": "order.first", "value": None}]
        self.assertEqual(overview.changes_words(shared), "set order.first")              # a value that isn't told

    def test_what_is_typed_comes_back(self):
        for value in ([], ["notes"], ["~/a b", "/x/y,z", "pages"], ['/"', "~/\\"], ["~/x" + chr(0x200E) + "y", "~/\t"],
                      ["~/ends "], ["~/" + chr(0x1F600)], ["~/" + chr(0xE0001)], ["~/" + chr(0xDCFF)]):
            for quote in (False, True):
                text = order.typed(value, quote)
                self.assertEqual(order.parse(text), value, text)
                self.assertTrue(text.isprintable(), text)

    def test_writing_a_wrong_one_is_refused(self):
        base = os.path.realpath(tempfile.mkdtemp(prefix="hf-io-", dir="/tmp"))
        self.addCleanup(shutil.rmtree, base, True)
        path = os.path.join(base, "profile.json")
        env = {"HOME": base, "HAYFIND_HOME": os.path.join(base, "s"), "HAYFIND_PROFILE": path}
        os.mkdir(env["HAYFIND_HOME"])
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"contract": "profile", "contract_version": 1}, f)
        S.mutate(lambda d: dict(d, order={"first": ["~/Work", "notes"]}), env=env, who="test")
        with open(path, encoding="utf-8") as f:
            before = f.read()
        self.assertIn("~/Work", before)
        with self.assertRaises(S.Refused) as e:
            S.mutate(lambda d: dict(d, order={"first": ["Work"]}), env=env, who="test")
        self.assertIn("entry 1 must be notes, reminders, files, chats, pages, or a folder", str(e.exception))
        with open(path, encoding="utf-8") as f:
            self.assertEqual(f.read(), before)


def coverage(waiting, kinds, gen="7", first=(), slots=()):
    """A coverage.json with `waiting` texts to go; `kinds` {source: (newest, waits)}."""
    def slot(x):
        return None if x is None else {"newest": x[0], "waits": x[1]}
    return {"index_gen": gen, "covered": 6, "missing": 2, "order": {
        "texts": waiting, "today": TODAY, "choice": order.digest(list(first)),
        "kinds": {k: slot(v) for k, v in kinds.items()}, "first": [slot(x) for x in slots]}}


HALF = {"note": (20261201, None), "reminder": (20261201, None), "file": (20261222, 20260530),
        "convo": (20261223, 20260502), "page": (20261220, 20261220)}


class TestWhatIsReady(unittest.TestCase):
    def say(self, cov, first=(), off=()):
        p = order.progress(cov, "7", first, off)
        return p and order.words(p, overview.shown)

    def test_the_line(self):
        self.assertEqual(self.say(coverage(5000, HALF)), "ready for notes, reminders, and files and chats back to "
                                                         "June 2026; still to do: older ones, web pages")

    def test_nothing_ready_yet(self):
        none = {k: (n, n) for k, (n, _w) in HALF.items()}
        self.assertEqual(self.say(coverage(5000, none)), "still to do: notes, reminders, files, chats, web pages")

    def test_months_apart_december_and_a_plug_in(self):
        kinds = dict(HALF, convo=(20261223, 20251231), mails=(20261201, 0))
        self.assertEqual(self.say(coverage(5000, kinds)),
                         "ready for notes, reminders, files back to June 2026, and chats back to January 2026; still to "
                         "do: older ones, mails, web pages")

    def test_a_month_with_something_newer_than_the_newest_document_is_not_said(self):
        self.assertIn("still to do: files", self.say(coverage(5000, {"file": (20260530, 20260502)})))

    def test_left_out_when_it_can_not_be_told_or_is_small(self):
        good = coverage(5000, HALF)
        self.assertIsNotNone(self.say(good))
        self.assertIsNone(self.say(coverage(order.BLOCK, HALF)))
        self.assertIsNotNone(self.say(coverage(order.BLOCK + 1, HALF)))
        self.assertIsNone(self.say(coverage(5000, HALF, gen="6")))
        self.assertIsNone(self.say(good, first=["notes"]))
        for bad in ({}, None, [], dict(good, order=None), dict(good, order={"texts": 5000}), dict(good, order=[1])):
            self.assertIsNone(self.say(bad))

    def test_what_was_chosen_is_named_first_and_what_is_off_not_at_all(self):
        home = config.expand("~")
        first = [home + "/Work", "pages", home + "/Gone"]
        cov = coverage(5000, dict(HALF, page=(20261220, None)), first=first,
                       slots=[(20261220, None), (20261220, None), None])
        self.assertEqual(self.say(cov, first), "ready for ~/Work, web pages, notes, reminders, and files and chats back "
                                               "to June 2026; still to do: older ones")
        self.assertNotIn("notes", self.say(cov, first, {"note"}))

    def test_from_the_plan_itself(self):
        ix = Index(("note", "2026-12-01", "n1 n2"), ("file", "2026-12-02", "f1"), ("file", "2026-07-02", "f2"),
                   ("page", "2026-12-02", "p1"))
        with mock.patch.object(order, "BLOCK", 1):
            plan = ix.plan()
            got = [self.say_plan(plan, done) for done in range(6)]
        self.assertEqual(got, ["still to do: notes, files, web pages", "still to do: notes, files, web pages",
                               "ready for notes; still to do: files, web pages",
                               "ready for notes and files back to August 2026; still to do: older ones, web pages",
                               "ready for notes and files; still to do: web pages", None])

    def test_a_newer_one_later_in_its_block_still_waits(self):
        ix = Index(("file", "2026-12-02", "new and much longer".replace(" ", "-")), ("file", "2026-07-02", "old"),
                   ("page", "2026-12-02", "p1"))
        plan = ix.plan()
        self.assertEqual(plan.hashes[0], "old")
        self.assertEqual([self.say_plan(plan, done) for done in range(3)],
                         ["still to do: files, web pages"] * 2 + ["ready for files; still to do: web pages"])

    def say_plan(self, plan, done):
        with mock.patch.object(order, "BLOCK", 0):
            return self.say({"index_gen": 7, "order": plan.facts(done)})


class TestStatus(Base):
    def status(self, cov, off=()):                       # which kinds are off depends on the profile of the run
        with mock.patch.object(cmd_status, "_vec_folder", side_effect=lambda k: plant("nemotron3-8b-abcd1234", cov)), \
                mock.patch("hayfind.sources.off_sources", return_value=frozenset(off)):
            st = json.loads(run_cli(["status", "--json", "--no-scan"], clean_env())[1])
            return st, run_cli(["status", "--no-scan"], clean_env())[1], cmd_status.gather_status(False, server=False)

    def test_while_many_wait(self):
        build_index()
        st, text, answered = self.status(coverage(5000, HALF))
        self.assertIn("\nsearch by meaning: ready for notes, reminders, and files and chats back to June 2026; still to "
                      "do: older ones, web pages\n", text)
        self.assertEqual(st["by_meaning"]["texts"], 5000)
        self.assertNotIn("order", st["vectors"]["main"]["coverage"])
        self.assertNotIn("by_meaning", answered)         # what the server answers: no folder of the person's
        self.assertNotIn("order", answered["vectors"]["main"]["coverage"])

    def test_a_kind_that_is_off_is_left_out(self):
        build_index()
        self.assertIn("\nsearch by meaning: ready for notes, and files and chats back to June 2026; still to do: older "
                      "ones, web pages\n", self.status(coverage(5000, HALF), {"reminder"})[1])

    def test_else_no_line(self):
        build_index()
        for cov in (coverage(order.BLOCK, HALF), coverage(5000, HALF, gen="5"),
                    {"index_gen": "7", "covered": 8, "missing": 0}):
            st, text, _a = self.status(cov)
            self.assertNotIn("search by meaning", text)
            self.assertNotIn("by_meaning", st)


class TestWhoIsToldTheFolder(unittest.TestCase):
    def test_an_app_is_not(self):
        from _overview_checks import FULL
        left = set()
        self.assertIsNone(facts.safe(copy.deepcopy(FULL), facts._names_for(FULL, "names"), left)["by_meaning"])
        self.assertEqual(left, set())

    def test_doctor_cleans_it_in_a_profile_of_any_age(self):
        for more in ({"contract_version": 1}, {"contract_version": 2, "locations": []}):
            c = mock.Mock(raw_paths=[], folder_paths=set(), exact={}, folder_names=set(), _is_own=lambda v: False)
            data = dict(more, order={"first": ["/Volumes/x/Secretplan", "notes", "Oldjob"]})
            cls = next(v for v in vars(doctor).values() if isinstance(v, type) and "_folder_keys" in vars(v))
            cls._folder_keys(c, lambda k: cls._dig(data, k))
            self.assertIn("/Volumes/x/Secretplan", c.raw_paths)
            self.assertEqual(c.exact, {"Oldjob": doctor.SHARE_VALUE})


if __name__ == "__main__":
    unittest.main()
