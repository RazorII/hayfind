"""docs/benchmarks/history.json, the releases' benchmark history: it says what the published runs say.

scripts/bench_history.py checks the file's shape and draws docs/benchmarks/history.svg and the table on
docs/benchmarks.md from it. Here each entry's figures are held against the run file it names, every SciFact run of ours
is in it, and the chart and the table are up to date.
"""
import json
import subprocess
import unittest
from pathlib import Path

import _harness  # noqa: F401  (refuses a real HOME)

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "bench_history.py"
RUNS = ROOT / "docs" / "benchmarks" / "scifact"
# The pre-releases a release was measured with, by the version their runs name.
MEASURED_AS = {"0.0.0": "0.1.0", "0.1.6rc0": "0.1.6"}


def expected():
    """{(run path, variant): the entry's other fields} from the run files: a fast search per run, or the full one
    where the tier has no reranker, and a second entry for a full search with the reranker."""
    out = {}
    for path in sorted(RUNS.glob("*.json")):
        env = json.loads(path.read_text(encoding="utf-8"))
        if env["source"] != "ours":
            continue
        run, mac = env["result"], env["mac"]
        search, profile = run["search"], run["profile"]
        rows = [(profile["embedder"], search.get("fast") or search["full"], "search_s")]
        if profile["reranker"]:
            rows.append((profile["embedder"] + "-reranked", search["full"], "search_reranked_s"))
        version = run["hayfind"]["version"]
        for variant, got, seconds in rows:
            out[(path.relative_to(ROOT).as_posix(), variant)] = {
                "version": MEASURED_AS.get(version, version), "date": env["date"],
                "mac": mac["model"].lower().replace(",", "-"), "chip": mac["chip"], "memory_gb": mac["memory_gb"],
                "dataset": {"id": "BeIR/scifact", "revision": run["dataset"]["revisions"]["BeIR/scifact"]},
                "values": {"ndcg@10": got["quality"]["ndcg@10"], "recall@10": got["quality"]["recall@10"],
                           seconds: round(got["warm"]["client_ms"]["p50"] / 1000, 3)}}
    return out


class TestTheHistory(unittest.TestCase):
    def setUp(self):
        self.entries = json.loads((ROOT / "docs" / "benchmarks" / "history.json").read_text(encoding="utf-8"))["entries"]

    def test_every_run_of_ours_is_in_it_with_its_own_figures(self):
        want = expected()
        self.assertGreater(len(want), 10)
        got = {}
        for e in self.entries:
            if "run" in e:
                chip = e["mac"]["description"]
                w = want.get((e["run"], e["variant"]), {})
                self.assertIn(", %s, %s GB" % (w.get("chip"), w.get("memory_gb")), chip)
                got[(e["run"], e["variant"])] = {
                    "version": e["version"], "date": e["date"], "mac": e["mac"]["id"], "chip": w["chip"],
                    "memory_gb": w["memory_gb"], "dataset": e["dataset"],
                    "values": {k: m["value"] for k, m in e["metrics"].items()}}
        self.assertEqual(got, want)

    def test_the_chart_and_the_table_are_up_to_date(self):
        r = subprocess.run(["/usr/bin/python3", "-I", "-B", str(SCRIPT), "render", "--check", "--root", str(ROOT)],
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True, timeout=60)
        self.assertEqual((r.returncode, r.stderr), (0, ""))


if __name__ == "__main__":
    unittest.main()
