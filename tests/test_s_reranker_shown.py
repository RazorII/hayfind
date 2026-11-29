"""test_s_reranker_shown.py: status and doctor show whether the reranker runs (on, off or none).

    scripts/run-tests.sh test_s_reranker_shown

- status --json: models.reranker_state is on for a tier-3 profile with its reranker, off after `profile
  set-reranker off`, on again after `on`; none on tier 1 and on the exact tier.
- status's models line: "· reranker on (KEY)", "· reranker off (tier 3's KEY; hayfind profile set-reranker
  on)" and "· no reranker" on tier 1; the exact tier's line names no reranker.
- doctor --json: its reranker row is ok when the reranker is on (naming it and its memory floor), info when it is
  off (the fix: `hayfind profile set-reranker on`), and ok on tier 1 ("none").

The commands run as the CLI does, in a child on /usr/bin/python3 with a temp HOME, state home and an invented
profile (test_s_set_reranker's World). Standard library only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import json
import unittest

from _harness import require_temp_home   # noqa: E402

require_temp_home("test_s_reranker_shown")

from test_s_set_reranker import LARGE, RERANK, World   # noqa: E402  (the world and the invented profile only)


class Base(unittest.TestCase):
    def setUp(self):
        self.w = World()
        self.addCleanup(self.w.close)

    def status(self, p):
        return self.w.json_cli(p, "status", "--json", "--no-scan")

    def status_line(self, p):
        r = self.w.cli(p, "status", "--no-scan")
        self.assertEqual(r.returncode, 0, r.stderr)
        lines = [x for x in r.stdout.splitlines() if x.startswith("models: ")]
        self.assertEqual(len(lines), 1, r.stdout)
        return lines[0]

    def doctor_row(self, p):
        r = self.w.cli(p, "doctor", "--json")
        try:
            out = json.loads(r.stdout)
        except ValueError:
            raise AssertionError("doctor printed no JSON: %s %s" % (r.stdout[-2000:], r.stderr[-2000:]))
        rows = [c for c in out["checks"] if c["id"] == "reranker"]
        self.assertEqual(len(rows), 1, json.dumps(out["checks"], indent=1))
        return rows[0]


class TestStatus(Base):
    def test_on_off_and_on_again(self):
        p = self.w.write_profile(LARGE)
        st = self.status(p)
        self.assertEqual((st["models"]["reranker"], st["models"]["reranker_state"]), (RERANK, "on"))
        self.assertEqual(self.status_line(p), "models: tier 3 (large) · bfloat16 · reranker on (%s)" % RERANK)
        self.w.json_cli(p, "profile", "set-reranker", "off", "--json")
        st = self.status(p)
        self.assertEqual((st["models"]["reranker"], st["models"]["reranker_state"]), (None, "off"))
        self.assertEqual(self.status_line(p), "models: tier 3 (large) · bfloat16 · reranker off (tier 3's %s; "
                                              "hayfind profile set-reranker on)" % RERANK)
        self.w.json_cli(p, "profile", "set-reranker", "on", "--json")
        self.assertEqual(self.status(p)["models"]["reranker_state"], "on")

    def test_tiers_without_one(self):
        small = self.w.write_profile({"contract": "profile", "contract_version": 1, "tier": "small"}, name="s.json")
        self.assertEqual(self.status(small)["models"]["reranker_state"], "none")
        self.assertEqual(self.status_line(small), "models: tier 1 (small) · float16 · no reranker")
        exact = self.w.write_profile({"contract": "profile", "contract_version": 1, "tier": "exact"}, name="e.json")
        self.assertEqual(self.status(exact)["models"]["reranker_state"], "none")
        self.assertEqual(self.status_line(exact), "models: tier 0 (exact) · exact search only")


class TestDoctor(Base):
    def test_on_off_and_none(self):
        p = self.w.write_profile(LARGE)
        row = self.doctor_row(p)
        self.assertEqual((row["level"], row.get("hint")), ("ok", None))
        self.assertEqual(row["message"], "on: a full search reranks its top 20 results with %s while 30 GiB of "
                                         "memory is available" % RERANK)
        self.w.json_cli(p, "profile", "set-reranker", "off", "--json")
        row = self.doctor_row(p)
        self.assertEqual(row["level"], "info")
        self.assertIn("off: tier 3 (large) has a reranker, %s" % RERANK, row["message"])
        self.assertEqual(row["hint"], "`hayfind profile set-reranker on` turns it back on")
        small = self.w.write_profile({"contract": "profile", "contract_version": 1, "tier": "small"}, name="s.json")
        row = self.doctor_row(small)
        self.assertEqual((row["level"], row["message"]), ("ok", "none: tier 1 (small) runs no reranker"))


if __name__ == "__main__":
    unittest.main()
