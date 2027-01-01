"""test_v_index_order.py: embed takes the texts in hayfind.order's order, each once, over cut-off runs and a changed
order.first, keeps the day the backlog began, and stores no vector with a value that is no finite number.

    scripts/run-tests.sh test_v_index_order

Fake models only; each test has its own tree in /tmp (test_v_coverage_gen's World), and embed runs in a venv child that
notes what gets its vector and when, in slices of four texts. Runs on the venv (numpy, sqlite-vec).
"""
from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import time
import unittest

from _harness import SRC, require_temp_home   # noqa: E402

require_temp_home("test_v_index_order")

from test_v_coverage_gen import VPY, World    # noqa: E402

# argv: the source tree, how many slices until the time is up (0: never), run or full, {a part of a text: what the
# model puts into its vector}
CHILD = r"""
import json, sys
sys.path.insert(0, sys.argv[1])
slices, full, spoilt = int(sys.argv[2]), sys.argv[3] == "full", json.loads(sys.argv[4])
from hayfind import common as C
from hayfind import embed as E
from hayfind import models as M
from hayfind import order
C.SLICE, order.BLOCK = 4, 4
real, real_fetch, real_passed, took, begun = E.commit_vectors, E.fetch_texts, C.deadline_passed, [], []
at_first = []


def commit_vectors(vdb, hashes, *a):
    took.append(list(hashes))
    at_first.append(E.state_get(vdb, "backlog"))
    return real(vdb, hashes, *a)


def fetch_texts(*a):
    begun.append(1)
    return real_fetch(*a)


missing, counted = [], E.write_coverage


def write_coverage(*a, **kw):
    cov = counted(*a, **kw)
    missing.append(cov["missing"])
    return cov


loads = []


def load(key, real=M.load_embedder):
    loads.append(key)
    emb = real(key)
    encode = emb.encode_docs

    def encode_docs(texts, **kw):
        vecs = encode(texts, **kw)
        for v, text in zip(vecs, texts):
            for part, value in spoilt.items():
                if part in text:
                    v[5] = float(value)
        return vecs
    emb.encode_docs = encode_docs
    return emb


M.load_embedder = load
E.commit_vectors, E.fetch_texts, E.write_coverage = commit_vectors, fetch_texts, write_coverage
C.deadline_passed = lambda d: bool(slices) and len(begun) >= slices or real_passed(d)
code = E.run("main", full=full)
folder = M.vec_folder(M.MAIN)
db = E.open_vec(M.MAIN)
print("RESULT " + json.dumps({"code": code, "took": took, "loads": len(loads), "missing": missing,
                              "at_first": at_first[:1], "backlog": E.state_get(db, "backlog"),
                              "cov": json.loads((folder / "coverage.json").read_text())}))
"""
GC = "import sys; sys.path.insert(0, sys.argv[1]); from hayfind import embed; embed.gc_run()"
DAY = 86400


class Base(unittest.TestCase):
    N = 12

    def setUp(self):
        self.w = World(self.N)
        self.addCleanup(self.w.close)
        self.old(self.w.root)
        self.w.collect()

    def old(self, folder, days=100):
        """Each file there is `days` old and one more for each."""
        for i, f in enumerate(sorted(folder.glob("*.md"))):
            os.utime(str(f), (time.time() - (days + i) * DAY,) * 2)

    def sql(self, q, *a):
        db = sqlite3.connect(str(self.w.state / "index.db"))
        try:
            with db:
                return db.execute(q, a).fetchall()
        finally:
            db.close()

    def first(self, *chosen):
        p = json.loads(self.w.profile_path.read_text(encoding="utf-8"))
        p["order"] = {"first": list(chosen)}
        self.w.profile_path.write_text(json.dumps(p), encoding="utf-8")

    def embed(self, slices=0, how="run", spoilt=None):
        r = subprocess.run([VPY, "-I", "-B", "-c", CHILD, str(SRC), str(slices), how, json.dumps(spoilt or {})],
                           env=self.w.env(), timeout=180, capture_output=True, text=True, cwd=str(self.w.home))
        self.assertEqual(r.returncode, 0, r.stderr[-2500:])
        out = json.loads(r.stdout.split("RESULT ", 1)[1])
        out["said"] = r.stdout.split("RESULT ", 1)[0] + r.stderr
        self.assertEqual(out["code"], 0, out)
        return out

    def names(self, out):
        """The documents whose texts got their vector, in slices."""
        by = {}
        for h, path in self.sql("SELECT c.text_hash, d.path FROM chunks c JOIN documents d ON d.doc_id=c.doc_id"):
            by.setdefault(h, path)
        return [sorted(by[h] for h in s) for s in out["took"]]

    def vectors(self):
        path = next((self.w.state / "vec").glob("*/vec.db"))
        db = sqlite3.connect(str(path))
        try:
            return sorted(h for (h,) in db.execute("SELECT text_hash FROM vid"))
        finally:
            db.close()

    def all_hashes(self):
        return sorted(h for (h,) in self.sql("SELECT DISTINCT text_hash FROM chunks"))


class TestNoFiniteNumber(Base):
    """A vector no search could rank isn't stored; its text waits, and every other text gets its own."""
    SPOILT = {"number 3 ": "nan", "number 7 ": "inf", "number 8 ": "-inf"}

    def test_its_text_waits_for_the_next_run(self):
        for how in ("run", "full"):                      # a full run takes up what is still missing, and has to end
            out = self.embed(how=how, spoilt=self.SPOILT)
            self.assertEqual((out["cov"]["missing"], out["cov"]["missing_docs"]), (3, 3))
            self.assertEqual(out["missing"][-2:], [3, 3])           # already while the run goes on: it may be killed
            self.assertEqual(out["backlog"], time.strftime("%Y-%m-%d"))
            self.assertIn("no usable vector for 3 texts", out["said"])
        self.assertEqual(len(self.vectors()), len(self.all_hashes()) - 3)
        out = self.embed()
        self.assertEqual((out["cov"]["missing"], self.vectors()), (0, self.all_hashes()))
        self.assertNotIn("usable", out["said"])

    def tries(self):
        db = sqlite3.connect(str(next((self.w.state / "vec").glob("*/vec.db"))))
        try:
            return sorted(n for (n,) in db.execute("SELECT runs FROM unusable"))
        finally:
            db.close()

    def test_after_three_runs_it_rests_until_it_changes(self):
        for i in range(3):
            out = self.embed(spoilt={"number 3 ": "nan"})
            self.assertEqual((out["loads"], self.tries()), (1, [i + 1]))
            self.assertIn("no usable vector for 1 text; after", out["said"])
        self.assertEqual((out["cov"]["missing"], out["cov"]["resting"], out["backlog"]), (0, 1, None))
        self.assertTrue(out["cov"]["completed"])         # one text never keeps a space from being whole
        out = self.embed()
        self.assertEqual((out["loads"], out["took"]), (0, []))
        self.assertIn("nothing to embed; 1 text has no usable vector and is found by its words only", out["said"])
        self.assertEqual((self.embed(how="full", spoilt={"number 3 ": "nan"})["loads"], self.tries()), (1, [1]))
        for _i in range(2):
            self.embed(spoilt={"number 3 ": "nan"})
        (self.w.root / "new.md").write_text("# New\n\nsomething else about a lighthouse by the sea\n", encoding="utf-8")
        self.old(self.w.root)
        self.w.collect()
        out = self.embed()                               # another text gets its vector, and this one isn't asked for
        self.assertEqual((out["loads"], [len(s) for s in out["took"]], out["cov"]["resting"]), (1, [1], 1))
        path = next(f for f in self.w.root.glob("*.md") if "number 3 " in f.read_text(encoding="utf-8"))
        path.write_text(path.read_text(encoding="utf-8").replace("number 3 ", "number 3 now "), encoding="utf-8")
        self.old(self.w.root)
        self.w.collect()
        out = self.embed()
        self.assertEqual((out["cov"]["missing"], out["cov"].get("resting"), self.vectors() == self.all_hashes()),
                         (0, 0, True))
        r = subprocess.run([VPY, "-I", "-B", "-c", GC, str(SRC)], env=self.w.env(), capture_output=True, text=True,
                           timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr[-900:])
        self.assertEqual(self.tries(), [])               # nothing is kept of a text that is gone

    def test_a_good_one_ends_the_count(self):
        for spoilt in ({"number 3 ": "nan"}, {"number 3 ": "nan"}, {}):
            self.embed(spoilt=spoilt)
        self.assertEqual((self.tries(), self.vectors()), ([], self.all_hashes()))


class TestTheRun(Base):
    def test_the_newest_first_and_the_day_until_nothing_waits(self):
        one = self.embed(1)
        self.assertEqual(self.names(one), [["note-0%d.md" % i for i in range(4)]])
        self.assertEqual(one["at_first"], [time.strftime("%Y-%m-%d")])           # before a run can be killed
        self.assertEqual(one["backlog"], time.strftime("%Y-%m-%d"))
        self.assertEqual(one["cov"]["order"]["texts"], len(self.all_hashes()) - 4)
        self.assertEqual(set(one["cov"]["order"]["kinds"]), {"file"})
        rest = self.embed()
        self.assertIsNone(rest["backlog"])
        self.assertNotIn("order", rest["cov"])
        took = [h for s in one["took"] + rest["took"] for h in s]
        self.assertEqual(sorted(took), self.all_hashes())                       # each once
        db = sqlite3.connect(str(next((self.w.state / "vec").glob("*/vec.db"))))
        with db:                                        # a day left behind, and a run with nothing to do
            db.execute("INSERT INTO state(key, value) VALUES('backlog', '2026-01-01')")
        db.close()
        self.assertIsNone(self.embed()["backlog"])
        self.assertEqual(self.vectors(), self.all_hashes())

    def test_the_day_stays_over_a_cut_off_run_and_what_is_new_since_goes_first(self):
        self.embed(1)
        path = next((self.w.state / "vec").glob("*/vec.db"))
        began = time.strftime("%Y-%m-%d", time.localtime(time.time() - 5 * DAY))
        db = sqlite3.connect(str(path))
        with db:
            db.execute("UPDATE state SET value=? WHERE key='backlog'", (began,))
        db.close()
        for name, days in (("since.md", 3), ("before.md", 50)):
            (self.w.root / name).write_text("# %s\n\nsomething else about a %s\n" % (name, name), encoding="utf-8")
            os.utime(str(self.w.root / name), (time.time() - days * DAY,) * 2)
        self.w.collect()
        self.first("~/nowhere", str(self.w.root / "note-11.md"))
        two = self.embed(1)
        self.assertEqual(two["backlog"], began)
        self.assertIn("since.md", self.names(two)[0])
        order = [h for s in two["took"] + self.embed()["took"] for h in s]
        self.assertEqual(len(order), len(set(order)))
        self.assertEqual(self.vectors(), self.all_hashes())

    def test_a_day_to_come_is_set_right(self):
        self.embed(1)
        path = next((self.w.state / "vec").glob("*/vec.db"))
        db = sqlite3.connect(str(path))
        with db:
            db.execute("UPDATE state SET value='2999-01-01' WHERE key='backlog'")
        db.close()
        self.assertEqual(self.embed(1)["backlog"], time.strftime("%Y-%m-%d"))

    def test_a_choice_changed_halfway(self):
        folder = self.w.root / "Secretplan"
        folder.mkdir()
        for i in range(4):
            (folder / ("s%d.md" % i)).write_text("# Sheet %d\n\nparagraph number %d about the weather.\n" % (i, i),
                                                 encoding="utf-8")
        self.old(folder, 3000)
        self.w.collect()
        one = self.embed(1)
        self.assertNotIn("Secretplan", str(self.names(one)))
        self.first(str(folder))
        two = self.embed(1)
        self.assertEqual(self.names(two), [["Secretplan/s%d.md" % i for i in range(4)]])
        self.assertIsNone(two["cov"]["order"]["first"][0]["waits"])
        self.assertNotIn("Secretplan", two["said"])
        self.assertNotIn("Secretplan", json.dumps(two["cov"]))
        for f in self.w.state.rglob("*.jsonl"):
            self.assertNotIn("Secretplan", f.read_text(encoding="utf-8"), f)
        three = self.embed()
        took = [h for o in (one, two, three) for s in o["took"] for h in s]
        self.assertEqual(sorted(took), self.all_hashes())

    def test_a_full_run_and_a_wrong_choice(self):
        self.first("no such kind")
        out = self.embed(how="full")
        self.assertEqual(self.names(out)[0], ["note-0%d.md" % i for i in range(4)])
        self.assertEqual(self.vectors(), self.all_hashes())
        self.assertIn("texts to embed (", out["said"])


if __name__ == "__main__":
    unittest.main()
