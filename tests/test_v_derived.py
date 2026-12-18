"""test_v_derived.py: the derived-text store, producer capture and the re-derive gate on the venv's Python, plus
the gate's rank comparison (replay.sample_ranks), which needs numpy.

The shared checks are in _derived_checks.py (test_s_derived runs them on /usr/bin/python3). Here, too: a found
document's rank with its old and its new text, over replay's own candidates (the search's scope, nothing born
after it), from bag-of-words vectors built in the test; and the gate's ranker on the fake models, which have no
vectors yet, deciding on quality alone.
"""
from __future__ import annotations

import hashlib
import json
import re
import unittest

import numpy as np                           # noqa: E402

from _derived_checks import DerivedChecks, world, quiet, queue   # noqa: E402
from _derived_checks import C, D, RP, searchlog                  # noqa: E402

DIM = 64
BEFORE, SEARCH, AFTER = "2026-08-01T03:00:00+00:00", "2026-09-01T05:00:00+00:00", "2026-09-02T03:00:00+00:00"


def bow(text):
    v = np.zeros(DIM, dtype=np.float32)
    for t in re.findall(r"\w+", text.lower()):
        v[int(hashlib.sha1(t.encode()).hexdigest(), 16) % DIM] += 1.0
    n = np.linalg.norm(v)
    return v / n if n else v


def encode(texts):
    return np.stack([bow(t) for t in texts]) if texts else np.zeros((0, DIM), dtype=np.float32)


class TestDerived(DerivedChecks, unittest.TestCase):
    pass


class TestSampleRanks(unittest.TestCase):
    DOCS = {"file:a.pdf": ("File: a.pdf\nkettle descaling guide with citric acid", BEFORE),
            "file:b.pdf": ("File: b.pdf\nkettle warranty card for two years", BEFORE),
            "file:c.pdf": ("File: c.pdf\nsourdough starter schedule", BEFORE),
            "file:late.pdf": ("File: late.pdf\nkettle descaling kettle descaling", AFTER)}

    def index(self):
        db = C.open_index()
        self.addCleanup(db.close)
        now = C.now_iso()
        for doc_id, (text, born) in self.DOCS.items():
            db.execute("INSERT INTO documents(doc_id, source, title, date, born, path, content_hash, source_key, "
                       "first_seen, last_seen, n_chunks) VALUES (?, 'file', ?, '2026-08-01', ?, ?, ?, 'k', ?, ?, 1)",
                       (doc_id, doc_id, born, doc_id, C.sha256_text(doc_id), now, now))
            db.execute("INSERT INTO chunks(doc_id, seq, date, text, text_hash) VALUES (?, 0, '2026-08-01', ?, ?)",
                       (doc_id, text, C.sha256_text(text)))
        db.commit()
        texts = [t for t, _ in self.DOCS.values()]
        space = RP.Space("main", encode(texts), {C.sha256_text(t): i for i, t in enumerate(texts)})
        return db, space

    def found(self, answer, query="kettle descaling", sid=1, qvec=None):
        return {"search_id": sid, "ts": SEARCH, "query": query, "scope": {}, "mode": "full", "qvec":
                (bow(query) if qvec is None else qvec).astype(np.float32).tobytes(), "embed_model": "main@x",
                "answers": [answer]}

    def test_old_and_new_ranks(self):
        with world():
            db, space = self.index()
            garbage = ["File: a.pdf\n" + "".join(chr(0xE000 + i) for i in range(30))]
            rows = RP.sample_ranks(db, [self.found("file:a.pdf")], {"file:a.pdf": garbage}, encode, space)
            self.assertEqual(rows, [(1, "file:a.pdf", 1, 2)])          # b now outscores it; late was never a candidate
            better = ["File: b.pdf\nkettle descaling warranty"]
            rows = RP.sample_ranks(db, [self.found("file:b.pdf", sid=2)], {"file:b.pdf": better}, encode, space)
            self.assertEqual(rows, [(2, "file:b.pdf", 2, 1)])
            rows = RP.sample_ranks(db, [self.found("file:b.pdf", sid=3)], {"file:b.pdf": []}, encode, space)
            self.assertEqual(rows, [(3, "file:b.pdf", 2, 3)])          # no new text ranks last
            self.assertEqual(RP.sample_ranks(db, [self.found("file:late.pdf")], {"file:late.pdf": better}, encode,
                                             space), [])                # born after the search: not a candidate
            self.assertEqual(RP.sample_ranks(db, [self.found("file:a.pdf")], {"file:b.pdf": better}, encode,
                                             space), [])                # its answer isn't in the sample
            short = self.found("file:a.pdf", qvec=np.ones(8, dtype=np.float32))
            self.assertEqual(RP.sample_ranks(db, [short], {"file:a.pdf": garbage}, encode, space), [])

    def test_sample_ranks_skips_unresolvable_folders(self):
        with world():
            db, space = self.index()
            ok = self.found("file:a.pdf")
            self.assertEqual(len(RP.sample_ranks(db, [ok], {"file:a.pdf": ["File: a.pdf\nkettle"]}, encode, space)), 1)
            for paths in ("abc", [1], ["/x", 1], ["Shared"], ["/nowhere/at/all"], ["/x/a\x00b"]):
                f = dict(self.found("file:a.pdf"), scope={"paths": paths})
                self.assertEqual(RP.sample_ranks(db, [f], {"file:a.pdf": ["File: a.pdf\nkettle"]}, encode, space), [],
                                 paths)

    def test_the_gates_ranker_on_fake_models_without_vectors(self):
        with world() as t:
            t.tools.set("pdftotext", "mode", "clean")
            from _derived_checks import write_world
            write_world(t)
            t.collect(["file"])
            t.tools.set("pdftotext", "version", "2.0")
            D.check(out=quiet)
            ranker = RP.sample_ranker(wait_gpu=0)
            self.assertEqual(ranker(None, {"file:docs/a.pdf": ["File: docs/a.pdf\nx"]}), [])   # nothing logged
            db = searchlog.open_log()
            try:
                db.execute("INSERT INTO searches(search_id, ts, asker, initiator, query, mode, mode_used, scope, k, "
                           "vec_top, shown, qvec, embed_model) VALUES (1, ?, 't', 'claude', 'kettle', 'full', 'full', "
                           "'{}', 8, '[]', '[]', ?, ?)", (SEARCH, bow("kettle").tobytes(), RP.lock_tag(RP._models().MAIN)))
                db.execute("INSERT INTO outcomes(search_id, ts, outcome, doc_ids) VALUES (1, ?, 'used', ?)",
                           (SEARCH, json.dumps(["file:docs/a.pdf"])))
                db.commit()
            finally:
                db.close()
            self.assertEqual(ranker(None, {"file:docs/a.pdf": ["File: docs/a.pdf\nx"]}), [])   # no vectors yet
            self.assertEqual(D.gate(ranker=ranker, out=quiet), {"pdf": ("skip", "same")})
            score = json.loads(D.open_store(readonly=True).execute("SELECT score FROM rederive_verdict").fetchone()[0])
            self.assertEqual(score["rank"]["n"], 0)
            self.assertEqual(queue("pdf", "skipped"), ["file:docs/a.pdf", "file:docs/b.pdf", "file:docs/c.pdf"])


if __name__ == "__main__":
    unittest.main()
