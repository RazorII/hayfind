"""test_v_tables_room.py: rows of tables leave room for everything else in a search by meaning, in the vectors' queue
and in replay: with the fake models, on an index the rows are written into as a reader for tables would leave them.

    scripts/run-tests.sh test_v_tables_room

The rest is in test_s_tables_room.py. No real model, no real state, no network.
"""
from __future__ import annotations

import random
import sqlite3
import time
import unittest

from _harness import require_temp_home     # noqa: E402

require_temp_home("test_v_tables_room")

import numpy as np                         # noqa: E402

from hayfind import common as C            # noqa: E402
from hayfind import embed, order, replay   # noqa: E402
import test_v_index_order as slices        # noqa: E402
import test_v_server as served             # noqa: E402
from test_s_tables_room import LETTER, QUERY, add_file, rows_of   # noqa: E402


class TestOneLightTick(slices.Base):
    N = 1

    def note_and_rows(self, sheet, kind):
        self.embed()
        rows = rows_of(sheet, 5000)
        db = sqlite3.connect(str(self.w.state / "index.db"))
        with db:
            add_file(db, sheet, rows, kind)
            note = add_file(db, "new.md", ["A new note about the well, and it is longer than any of the rows in there; "
                                           "so nothing but its place in the queue brings it to the front."])
            db.execute("UPDATE documents SET date=?, date_last=? WHERE doc_id IN (?, ?)",
                       (time.strftime("%Y-%m-%d"),) * 2 + (note, "file:" + sheet))
            C.bump(db, "index_gen")
        db.close()
        out = self.embed(1)
        return self.names(out)[0], out["cov"]

    def test_five_thousand_rows_and_one_new_note(self):
        for sheet, kind in (("orders.csv", "table"), ("old.zip//orders.csv", "table"), ("old.zip//a.txt", "member")):
            with self.subTest(sheet):
                got, cov = self.note_and_rows(sheet, kind)
                self.assertIn("new.md", got)
                self.assertEqual(cov["order"]["texts"], 4997)
                self.assertIsNone(cov["order"]["kinds"]["file"]["waits"])
                self.assertIsNotNone(cov["order"]["kinds"]["file:" + kind]["waits"])
            self.doCleanups()
            self.setUp()


class TestBesideTheServer(served.Base):
    def look(self, letters, sheets, **kw):
        """The documents a search finds, best first, by meaning alone and with the reranker."""
        db = C.open_index()
        with db:
            for path, texts in letters:
                add_file(db, path, texts)
            for path, texts in sheets:
                add_file(db, path, texts, "table")
            C.bump(db, "index_gen")
        db.close()
        code, said = self.w.embed()
        self.assertEqual(code, 0, said)
        self.w.server()
        out = {}
        for mode in ("fast", "full"):
            r = self.w.search(QUERY, mode=mode, k=50, **kw)
            self.assertTrue(r.get("ok"), r)
            out[mode] = [x.get("path") or x.get("doc_id") for x in r["results"]]
        return out

    def test_a_letter_beside_one_sheet_whose_rows_all_match(self):
        for got in self.look([("letter.txt", [LETTER])], [("year.csv", rows_of("year.csv", 2000))]).values():
            self.assertEqual(sorted(got), ["letter.txt", "year.csv"])

    def test_a_letter_beside_forty_monthly_ones(self):
        months = [("m-%02d.csv" % m, rows_of("m-%02d.csv" % m, 50, 100 * m)) for m in range(40)]
        for got in self.look([("letter.txt", [LETTER])], months).values():
            self.assertIn("letter.txt", got)

    def test_a_folder_of_tables_alone(self):
        months = [("Bank/m-%02d.csv" % m, rows_of("m-%02d.csv" % m, 50, 100 * m)) for m in range(40)]
        folder = self.w.t / "root" / "Bank"
        folder.mkdir(parents=True)
        for got in self.look([("letter.txt", [LETTER])], months, scope={"paths": [str(folder)]}).values():
            self.assertGreaterEqual(len(got), 30)
            self.assertNotIn("letter.txt", got)


def matrix(scores, docs, tables):
    """A Matrix whose cosines for the query [1] are `scores`; chunk i is number i + 1."""
    mx = embed.Matrix()
    mx.V = np.array(scores, dtype="float32").reshape(-1, 1)
    mx.chunk_row = np.arange(len(scores))
    mx.chunk_ids = np.arange(1, len(scores) + 1)
    mx.chunk_doc = np.array(docs, dtype=np.int32)
    if tables is not None:
        mx.doc_table = np.array(tables, dtype=bool)
    return mx


class TestThePick(unittest.TestCase):
    def top(self, scores, docs, tables, pool=300, mask=None):
        mask = np.ones(len(scores), dtype=bool) if mask is None else mask
        ids, by = matrix(scores, docs, tables).top(np.array([1.0], dtype="float32"), mask, pool)
        self.assertTrue(np.allclose([by[i] for i in ids], [scores[i - 1] for i in ids]))
        self.assertEqual(len(ids), len(set(ids)))
        return ids

    def test_the_same_places_as_reading_everything_in_order(self):
        rnd = random.Random(3)
        for turn in range(200):
            n_docs, n = rnd.randint(1, 60), rnd.randint(1, 3000)
            tables = [rnd.random() < rnd.choice((0.1, 0.5, 1)) for _ in range(n_docs)]
            docs = [min(n_docs - 1, int(rnd.expovariate(0.2))) for _ in range(n)]
            scores = rnd.sample(range(100000), n)
            scores = [s / 100000 for s in scores]
            pool, mask = rnd.choice((20, 150, 300)), np.array([rnd.random() < 0.9 for _ in range(n)])
            ranked = sorted((i for i in range(n) if mask[i]), key=lambda i: -scores[i])
            want = order.places(((i + 1, docs[i], tables[docs[i]]) for i in ranked), pool)
            self.assertEqual(self.top(scores, docs, tables, pool, mask), want, turn)

    def test_without_tables_the_best_ones(self):
        scores = [((i * 7919) % 5000) / 5000 for i in range(5000)]
        want = [i + 1 for i in sorted(range(5000), key=lambda i: -scores[i])[:300]]
        docs = [i // 100 for i in range(5000)]
        self.assertEqual(self.top(scores, docs, None), want)
        self.assertEqual(self.top(scores, docs, [False] * 50), want)

    def test_nothing_that_is_masked_or_no_number_comes_back(self):
        scores = [0.9] * 400 + [float("nan")] * 5 + [0.5] * 5
        docs = [0] * 400 + [1] * 10
        got = self.top(scores, docs, [True, False], mask=np.array([i != 0 for i in range(410)]))
        self.assertNotIn(1, got)
        self.assertFalse({401, 402, 403, 404, 405} & set(got))
        self.assertTrue({406, 407, 408, 409, 410} <= set(got))
        self.assertEqual(self.top([0.5] * 10, [0] * 10, [True], mask=np.zeros(10, dtype=bool)), [])


class TestTheMatrixKnowsThem(served.Base):
    def test_from_the_index_and_none_without_one(self):
        self.w.index([("file:a.md", "file", "a.md", "2026-05-01", C.now_iso(), "a.md", "h1", ["one"], [], {}, None)])
        self.assertEqual(self.w.embed()[0], 0)
        self.assertIsNone(embed.load_matrix(embed.M.MAIN).doc_table)
        db = C.open_index()
        with db:
            add_file(db, "b.csv", ["two", "three"], "table")
            add_file(db, "c.csv", ["four"], extra="{broken")
            C.bump(db, "index_gen")
        db.close()
        self.assertEqual(self.w.embed()[0], 0)
        mx = embed.load_matrix(embed.M.MAIN)
        self.assertEqual({d: bool(t) for d, t in zip(mx.doc_ids, mx.doc_table)},
                         {"file:a.md": False, "file:b.csv": True, "file:c.csv": False})


class TestReplay(served.Base):
    def test_the_letter_is_among_its_candidates_too(self):
        db = C.open_index()
        self.addCleanup(db.close)
        with db:
            add_file(db, "letter.txt", [LETTER])
            add_file(db, "year.csv", rows_of("year.csv", 2000), "table")
        table = replay.Table(db)
        self.assertEqual(dict(zip(table.docs, table.doc_table.tolist())),
                         {"file:letter.txt": False, "file:year.csv": True})
        cos = np.where(table.doc == table.doc_index["file:letter.txt"], 0.5, 0.9).astype("float32")
        space = replay.Space("fake", cos.reshape(-1, 1), {})
        got = replay.vec_rank(db, table, np.ones(len(cos), dtype=bool), np.arange(len(cos)), space, [1.0])
        self.assertEqual([g["rep"] for g in got], ["file:year.csv", "file:letter.txt"])


if __name__ == "__main__":
    unittest.main()
