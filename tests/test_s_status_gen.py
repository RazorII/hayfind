"""test_s_status_gen.py: status counts a vector coverage written at another index gen as an estimate.

    scripts/run-tests.sh test_s_status_gen

coverage.json carries the index_gen embed counted at. When that differs from the index's, status gives
`estimated_missing` as the larger of the recorded missing and chunks - covered (at most the chunks), and the
percentage from it; `missing` stays what the file says. With the same gen, no gen, or a gen that isn't a number,
status is as it was. The text says "about N missing" with both gens, the next role keeps "becomes main once
complete", and the MAIN warning uses the estimated percentage. Every case runs `status --json --no-scan` and the
text, on a temp home.

Standard library only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import json
import unittest
from unittest import mock

from _harness import require_temp_home   # noqa: E402

require_temp_home("test_s_status_gen")

from hayfind import common as C          # noqa: E402
from hayfind import cmd_status           # noqa: E402
from test_s_cli import Base, build_index, run_cli, clean_env   # noqa: E402


def plant(folder, planted):
    d = C.P.vec_dir / folder
    d.mkdir(parents=True, exist_ok=True)
    (d / "coverage.json").write_text(json.dumps(planted), encoding="utf-8")
    return d


def status(main=None, nxt=None):
    """Status as JSON and as text, with coverage.json planted for main and, if given, for next."""
    folders = {}
    if main is not None:
        folders["nemotron3-8b"] = plant("nemotron3-8b-abcd1234", main)
    if nxt is not None:
        folders["next-model"] = plant("next-model-abcd1234", nxt)
    with mock.patch.object(cmd_status, "_vec_folder", side_effect=lambda k: folders.get(k)), \
            mock.patch.object(cmd_status, "NEXT_KEY", "next-model" if nxt is not None else None):
        st = json.loads(run_cli(["status", "--json", "--no-scan"], clean_env())[1])
        text = run_cli(["status", "--no-scan"], clean_env())[1]
    return st, text


def main_cov(st):
    return st["vectors"]["main"]["coverage"]


class StatusGen(Base):
    def test_behind(self):
        build_index()
        st, text = status({"index_gen": "5", "covered": 6, "missing": 0})
        c = main_cov(st)
        self.assertEqual((c["missing"], c["estimated_missing"], c["pct"]), (0, 2, 75.0))
        self.assertNotIn("current", c)
        self.assertIn("MAIN vectors cover only 75.0% of chunks", st["warnings"])
        self.assertIn("75.0% of chunks (about 2 missing; last counted at gen 5, the index is at gen 7)", text)
        self.assertIn("\nWARNING: MAIN vectors cover only 75.0% of chunks", text)

    def test_at_the_index_gen(self):
        build_index()
        st, text = status({"index_gen": "7", "covered": 7, "missing": 1})
        c = main_cov(st)
        self.assertEqual((c["missing"], c["pct"]), (1, 87.5))
        self.assertNotIn("estimated_missing", c)
        self.assertNotIn("current", c)
        self.assertIn("87.5% of chunks (1 missing)", text)
        self.assertNotIn("last counted", text)
        self.assertNotIn("(about", text)

    def test_deleted_since(self):
        build_index()
        c = main_cov(status({"index_gen": "5", "covered": 10, "missing": 3})[0])
        self.assertEqual((c["missing"], c["estimated_missing"], c["pct"]), (3, 3, 62.5))

    def test_no_gen_in_the_file(self):
        build_index()
        st, text = status({"covered": 7, "missing": 1})
        c = main_cov(st)
        self.assertEqual((c["missing"], c["pct"]), (1, 87.5))
        self.assertNotIn("estimated_missing", c)
        self.assertNotIn("current", c)
        self.assertIn("87.5% of chunks (1 missing)", text)
        self.assertNotIn("last counted", text)

    def test_gen_that_is_not_a_number(self):
        """json.loads reads Infinity and NaN too; int() of either raises, so they count as no gen."""
        build_index()
        for gen in ("five", float("inf"), float("nan")):
            with self.subTest(gen=gen):
                st, text = status({"index_gen": gen, "covered": 6, "missing": 0})
                c = main_cov(st)
                self.assertEqual((c["missing"], c["pct"]), (0, 100.0))
                self.assertNotIn("estimated_missing", c)
                self.assertIn("100.0% of chunks (0 missing)", text)

    def test_coverage_gen_newer_than_the_index(self):
        build_index()
        st, text = status({"index_gen": "9", "covered": 6, "missing": 0})
        c = main_cov(st)
        self.assertEqual((c["estimated_missing"], c["pct"]), (2, 75.0))
        self.assertIn("last counted at gen 9, the index is at gen 7", text)

    def test_recorded_missing_larger_than_the_chunks(self):
        build_index()
        c = main_cov(status({"index_gen": "5", "covered": 0, "missing": 20})[0])
        self.assertEqual((c["missing"], c["estimated_missing"], c["pct"]), (20, 8, 0.0))

    def test_next_role_keeps_becomes_main(self):
        build_index()
        st, text = status({"index_gen": "7", "covered": 8, "missing": 0}, {"index_gen": "5", "covered": 6, "missing": 0})
        self.assertEqual(st["vectors"]["next"]["coverage"]["estimated_missing"], 2)
        self.assertIn("(about 2 missing; last counted at gen 5, the index is at gen 7); becomes main once complete", text)

    def test_no_chunks_with_the_gens_apart(self):
        db = C.open_index()
        C.meta_set(db, "index_gen", "7")
        db.commit()
        db.close()
        st, text = status({"index_gen": "5", "covered": 6, "missing": 0})
        c = main_cov(st)
        self.assertEqual((c["estimated_missing"], c["pct"]), (0, None))
        self.assertFalse([w for w in st.get("warnings", []) if "MAIN vectors" in w])

    def test_a_real_index_size(self):
        """45672 chunks counted at gen 240, the index at 247: 83 missing, 99.8%, under the 95% warning."""
        build_index()
        db = C.open_index()
        doc = db.execute("SELECT doc_id FROM chunks LIMIT 1").fetchone()[0]
        db.executemany("INSERT INTO chunks(doc_id, seq, date, ts, text, text_hash) VALUES (?,?,?,?,?,?)",
                       [(doc, 1000 + i, "2026-08-10", None, "x", "h") for i in range(45672 - 8)])
        C.meta_set(db, "index_gen", "247")
        db.commit()
        db.close()
        st, text = status({"index_gen": "240", "covered": 45589, "missing": 0})
        c = main_cov(st)
        self.assertEqual((c["estimated_missing"], c["pct"]), (83, 99.8))
        self.assertFalse([w for w in st.get("warnings", []) if "MAIN vectors" in w])
        self.assertIn("99.8% of chunks (about 83 missing; last counted at gen 240, the index is at gen 247)", text)


if __name__ == "__main__":
    unittest.main()
