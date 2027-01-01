"""test_s_tables_room.py: rows of tables leave room for everything else: what a document's `kind` says (order.mark), its
place in the queue for vectors, the line in `hayfind status`, and a search by exact words.

    scripts/run-tests.sh test_s_tables_room

No reader makes a table yet, so the tests write the rows into an index themselves, as a reader would. The search by
meaning is in test_v_tables_room.py. Standard library only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from _harness import require_temp_home   # noqa: E402

require_temp_home("test_s_tables_room")

from hayfind import common as C          # noqa: E402
from hayfind import exact, order, overview   # noqa: E402
from test_s_index_order import TODAY, Index   # noqa: E402

LETTER = "The garden rake was ordered in March and came broken; the shop will send another one."
QUERY = "garden rake ordered in March"


def rows_of(name, n, start=0):
    return ["File: %s\nItem,Place,State\ngarden rake %d,shop,ordered in March" % (name, start + i) for i in range(n)]


def add_file(db, path, texts, kind=None, extra=None, source="file"):
    """A document as collect stores it; `extra` is its text as it stands in the index."""
    doc, now = "%s:%s" % (source, path), C.now_iso()
    extra = json.dumps({"ext": "x", **({"kind": kind} if kind else {})}) if extra is None else extra
    db.execute("INSERT INTO documents(doc_id, source, title, date, born, date_last, path, content_hash, source_key, "
               "state, first_seen, last_seen, n_chunks, extra) VALUES (?,?,?,?,?,?,?,?,'k','live',?,?,?,?)",
               (doc, source, path, "2026-05-01", now, "2026-05-01", path, "h-" + path, now, now, len(texts), extra))
    for i, t in enumerate(texts):
        at = db.execute("INSERT INTO chunks(doc_id, seq, date, text, text_hash) VALUES (?,?,?,?,?)",
                        (doc, i, "2026-05-01", t, C.sha256_text(t))).lastrowid
        db.execute("INSERT INTO fts(rowid, body) VALUES (?, ?)", (at, C.fts_text(t)))
    return doc


class TestTheMark(unittest.TestCase):
    def test_what_it_says(self):
        for said in ("table", "member"):
            self.assertEqual(order.mark("file", json.dumps({"ext": "csv", "kind": said})), said)
        self.assertEqual(order.mark("file", '{"kind": "other"}'), "other")

    def test_one_without_it_or_a_damaged_one_is_other(self):
        for extra in ("{}", "", None, 7, b'{"kind": "table"}', '{"kind": "table"', '["kind", "table"]', '{"kind": 1}',
                      '{"kind": ["table"]}', '{"kind": "Table"}', '{"kind": null}', '{"x": {"kind": "table"}}',
                      '{"kind": ' + "[" * 100000, '"kind"', '{"ext": "csv"}'):
            self.assertEqual(order.mark("file", extra), "other", str(extra)[:40])

    def test_only_a_file_is_a_table(self):
        for source in ("note", "page", "convo", "mails"):
            self.assertEqual(order.mark(source, '{"kind": "table"}'), "other")


def tables(*names):
    """(chunk, document, table) for names like "a": a letter's row, and "T1": a row of that table."""
    return [(i, n, n.startswith("T")) for i, n in enumerate(names)]


class TestThePlaces(unittest.TestCase):
    def taken(self, rows, pool):
        got = order.places(iter(rows), pool)
        self.assertEqual(len(got), len(set(got)))
        names = [rows[i][1] for i in got]
        return {n: names.count(n) for n in names}

    def test_without_tables_the_first_ones(self):
        self.assertEqual(order.places(tables(*["a%d" % i for i in range(500)]), 300), list(range(300)))

    def test_ten_of_one_table(self):
        got = self.taken(tables(*["T1"] * 2000 + ["letter"] + ["x%d" % i for i in range(400)]), 300)
        self.assertEqual((got["T1"], got["letter"], sum(got.values())), (10, 1, 300))

    def test_a_hundred_of_all(self):
        got = self.taken(tables(*["T%d" % (i % 40) for i in range(2000)] + ["x%d" % i for i in range(400)]), 300)
        self.assertEqual(sum(n for t, n in got.items() if t[0] == "T"), 100)
        self.assertEqual((sum(got.values()), "x199" in got, "x200" in got), (300, True, False))

    def test_places_nothing_else_takes_go_to_more_tables_and_then_to_more_rows(self):
        got = self.taken(tables(*["T%d" % (i // 50) for i in range(2000)] + ["letter"]), 300)
        self.assertEqual((got["letter"], sum(got.values())), (1, 300))
        self.assertEqual(sorted(got.values()), [1] + [9] + [10] * 29)          # 30 tables, not 6
        got = self.taken(tables(*["T1"] * 500 + ["T2"] * 5 + ["letter"]), 300)
        self.assertEqual(got, {"T1": 294, "T2": 5, "letter": 1})

    def test_those_come_behind_everything_else(self):
        rows = tables(*["T%d" % (i // 50) for i in range(2000)] + ["letter"])
        docs = list(dict.fromkeys(rows[i][1] for i in order.places(rows, 300)))
        self.assertEqual(docs, ["T%d" % i for i in range(10)] + ["letter"] + ["T%d" % i for i in range(10, 30)])

    def test_it_reads_no_further_than_it_has_to(self):
        def rows():
            yield from tables(*["T1"] * 50 + ["x%d" % i for i in range(290)])
            raise AssertionError("read on")
        self.assertEqual(len(order.places(rows(), 300)), 300)


class Queue(Index):
    def file(self, path, date, texts, kind=None):
        self.add("file", date, texts, path, path=path)
        self.db.execute("UPDATE documents SET extra=? WHERE path=?", (json.dumps({"kind": kind} if kind else {}), path))
        return self


class TestTheQueue(unittest.TestCase):
    def mixed(self):
        ix = Queue(("page", "2026-01-01", "page"), ("note", "2020-01-01", "note"), ("mails", "2020-01-01", "mail"))
        return (ix.file("Work/orders.csv", "2026-12-23", "newrow", "table").file("Work/x.zip//a.md", "2026-12-23",
                "newmember", "member").file("Work/x.zip//b.csv", "2026-12-23", "newzipped", "table")
                .file("old.csv", "2020-01-01", "oldrow", "table")
                .file("y.zip//c.md", "2020-01-01", "oldmember", "member")
                .file("Work/letter.md", "2026-12-23", "newletter")
                .file("letter.md", "2020-01-01", "oldletter", "other"))

    def test_after_the_pages_first_members_then_tables_new_ones_too(self):
        with mock.patch.object(order, "BLOCK", 1):
            got = self.mixed().order(since=TODAY)
        self.assertEqual(got, ["newletter", "note", "mail", "oldletter", "page", "newmember", "oldmember"]
                         + ["newrow", "newzipped"] + ["oldrow"])

    def test_the_word_files_does_not_bring_them(self):
        got = self.mixed().order(["files"], since=TODAY)
        self.assertEqual(got[:2] + sorted(got[-3:]), ["newletter", "oldletter", "newrow", "newzipped", "oldrow"])

    def test_a_chosen_folder_brings_them_along(self):
        base = os.path.realpath(tempfile.mkdtemp(prefix="hf-tr-", dir="/tmp"))
        self.addCleanup(shutil.rmtree, base, True)
        os.makedirs(base + "/Docs/Work")
        from hayfind import locations
        rules = lambda: locations.Rules(locations.settings(                       # noqa: E731
            {"contract_version": 2, "id_roots": [base + "/Docs"],
             "locations": [{"path": base + "/Docs", "index": True}]}.get))
        for since in (TODAY, None):
            plan = self.mixed().plan([base + "/Docs/Work", "files"], since, rules)
            self.assertEqual(sorted(plan.hashes[:4]), ["newletter", "newmember", "newrow", "newzipped"], since)
            self.assertEqual(plan.hashes[-2:], ["oldmember", "oldrow"])
        self.assertEqual([x["waits"] for x in plan.facts(4)["first"]], [None, 20200101])
        self.assertIsNotNone(plan.facts(3)["first"][0]["waits"])

    def test_a_shared_text_takes_its_best_place(self):
        ix = (Queue(("page", "2026-01-01", "page")).file("a.csv", "2026-12-01", "both row", "table")
              .file("a.md", "2020-01-01", "both", "other"))
        self.assertEqual(ix.order(), ["both", "page", "row"])

    def test_five_thousand_new_rows_and_one_new_note(self):
        ix = Queue().file("big.csv", "2026-12-23", ["r%d" % i for i in range(5000)], "table")
        ix.add("note", "2026-12-23", ["a new note, longer than every row"], 1)
        self.assertEqual(ix.order(since=TODAY)[0], "a new note, longer than every row")


class TestTheStatusLine(unittest.TestCase):
    def say(self, plan, done, off=()):
        with mock.patch.object(order, "BLOCK", 0):
            p = order.progress({"index_gen": 7, "order": plan.facts(done)}, "7", (), off)
            return p and order.words(p, overview.shown)

    def plan(self):
        ix = Queue(("note", "2026-12-01", "n")).file("a.md", "2026-12-01", "f")
        return ix.file("z.zip//a.md", "2026-12-01", "m", "member").file("a.csv", "2026-12-23", "t1 t2", "table").plan()

    def test_waiting_rows_do_not_make_the_files_unready(self):
        self.assertEqual(self.say(self.plan(), 2), "ready for notes and files; still to do: files in archives, "
                                                   "spreadsheets")
        self.assertEqual(self.say(self.plan(), 3), "ready for notes, files, and files in archives; still to do: "
                                                   "spreadsheets")
        self.assertEqual(self.say(self.plan(), 1), "ready for notes; still to do: files, files in archives, "
                                                   "spreadsheets")

    def test_off_files_take_their_tables_with_them(self):
        self.assertIsNotNone(self.say(self.plan(), 2, {"note"}))
        self.assertNotIn("sheets", self.say(self.plan(), 0, {"file"}))

    def test_the_names_are_no_source_and_no_word_of_the_setting(self):
        from hayfind import registry
        for name in (order.TABLES, order.IN_ARCHIVES):
            self.assertIsNone(registry.NAME_RE.match(name))
            self.assertIn(name, {source for source, _word, _turn in order.KINDS})     # what `doctor --share` leaves
        self.assertNotIn(None, order.WORDS)
        self.assertEqual(sorted(order.WORDS), ["chats", "files", "notes", "pages", "reminders"])
        self.assertIn("in the suggested order: notes and reminders, then files and chats, then web pages.",
                      order.comes([]))
        self.assertTrue(order.wrong(["x"]).startswith("entry 1 must be notes, reminders, files, chats, pages, or a "))


class TestExactWords(unittest.TestCase):
    def setUp(self):
        self.home = Path(os.path.realpath(tempfile.mkdtemp(prefix="hf-tr-", dir="/tmp")))
        self.addCleanup(shutil.rmtree, str(self.home), True)
        for p in (mock.patch.object(C, "HOME", self.home), mock.patch.object(C.P, "index_db", self.home / "index.db"),
                  mock.patch.object(C.P, "run", self.home / "run"), mock.patch.object(C.P, "logs", self.home / "logs")):
            p.start()
            self.addCleanup(p.stop)
        self.db = C.open_index()
        self.addCleanup(self.db.close)

    def add(self, *a, **k):
        with self.db:
            return add_file(self.db, *a, **k)

    def groups(self, q=QUERY, **scope):
        got, _strings, self.how = exact.exact_groups(self.db, q, C.Scope(**scope))
        return [g["rep"] for g in got]

    def test_a_letter_beside_one_sheet_whose_rows_all_match(self):
        letter = self.add("letter.txt", [LETTER])
        sheet = self.add("orders-year.csv", rows_of("orders-year.csv", 2000), "table")
        self.assertEqual(self.groups(), [sheet, letter])
        self.assertEqual(self.how, "terms")
        self.assertEqual(self.groups('"ordered in March"'), [sheet, letter])
        self.assertEqual(self.how, "and")

    def test_a_letter_beside_forty_monthly_ones(self):
        letter = self.add("letter.txt", [LETTER])
        for m in range(40):
            self.add("orders-%02d.csv" % m, rows_of("orders-%02d.csv" % m, 50, 100 * m), "table")
        for q in (QUERY, '"ordered in March"'):
            got = self.groups(q)
            self.assertEqual((got.index(letter), len(got)), (10, 31))     # among those the reranker sees

    def test_few_matches_go_by_the_same_order_as_many(self):
        letter = self.add("letter.txt", [LETTER])
        for m in range(40):
            self.add("orders-%02d.csv" % m, rows_of("orders-%02d.csv" % m, 5, 100 * m), "table")
        got = self.groups()
        self.assertEqual((got.index(letter), len(got)), (20, 41))          # a hundred rows are twenty tables here

    def test_a_folder_of_tables_alone(self):
        self.add("letter.txt", [LETTER])
        for m in range(40):
            self.add("Bank/orders-%02d.csv" % m, rows_of("orders-%02d.csv" % m, 50, 100 * m), "table")
        got = self.groups(paths=["Bank"])
        self.assertGreaterEqual(len(got), 30)
        self.assertTrue(all(d.startswith("file:Bank/") for d in got), got)

    def test_one_file_alone_keeps_all_its_rows(self):
        self.add("orders-year.csv", rows_of("orders-year.csv", 2000), "table")
        rows = exact._match(self.db, "march", C.Scope(paths=["orders-year.csv"]), 300)
        self.assertEqual(len(rows), 300)
        self.assertEqual(len({c for c, _b in rows}), 300)

    def test_a_mark_that_can_not_be_read_is_no_crash_and_no_limit(self):
        self.add("letter.txt", [LETTER])
        self.add("orders.csv", rows_of("orders.csv", 2000), extra='{"kind": "table"')
        self.assertEqual(self.groups(), ["file:orders.csv"])

    def test_without_tables_one_query_ranks_as_before(self):
        self.add("letter.txt", [LETTER])
        for i in range(12):
            self.add("orders-%d.md" % i, rows_of("orders-%d.md" % i, 50, 100 * i), "other" if i % 2 else None)
        self.add("x.zip//a.md", rows_of("a.md", 50, 7000), "member")
        asked = []
        self.db.set_trace_callback(lambda s: asked.append(s) if "MATCH" in s else None)
        got = exact._match(self.db, "march", C.Scope(), 300)
        self.db.set_trace_callback(None)
        self.assertEqual(len(asked), 1)
        self.assertEqual(got, self.db.execute(
            "SELECT fts.rowid, bm25(fts) FROM fts JOIN chunks c ON c.chunk_id = fts.rowid JOIN documents d ON "
            "d.doc_id = c.doc_id WHERE fts MATCH 'march' ORDER BY bm25(fts) LIMIT 300").fetchall())


if __name__ == "__main__":
    unittest.main()
