"""test_v_bench_belebele.py - scripts/bench_belebele.py's whole run, end to end through hayfind's own loaders with fake
models (HAYFIND_FAKE_MODELS=1), on a tiny invented dataset in two languages in a temp test home: the model process on
this interpreter, the GPU lock taken and let go, the vectors' order and the reranker's on the tier that has one, the
measures and the drops from English over English, the result file and its privacy check, the texts given to the
model process removed afterwards, and combine and table on the runs.

    scripts/run-tests.sh test_v_bench_belebele

The venv suite: the model process imports numpy. Nothing reaches the network; the run's sandbox is left off because
the test runner may run this file inside one already.
"""
from __future__ import annotations

import importlib.util
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from _harness import PKG             # noqa: E402  (puts the package on sys.path; work tree or deploy)

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "bench_belebele.py"


def load_script():
    spec = importlib.util.spec_from_file_location("bench_belebele_v", str(SCRIPT))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


B = load_script() if SCRIPT.is_file() else None

# Invented passages in English and a made-up second language with other words; each question shares words with its
# own passage in its own language only.
PASSAGES = {"en": ["The heron folded its wings beside the quiet lake at dawn.",
                   "Copper kettles shine again after lemon juice and coarse salt.",
                   "The night tram to the observatory leaves every twelve minutes.",
                   "Violins have four strings tuned a fifth apart."],
            "es": ["La garza plego sus alas junto al lago tranquilo al alba.",
                   "Las teteras de cobre brillan con jugo de limon y sal gruesa.",
                   "El tranvia nocturno al observatorio sale cada doce minutos.",
                   "Los violines tienen cuatro cuerdas afinadas en quintas."]}
QUESTIONS = {"en": [["Where did the heron fold its wings?", "When was the heron by the quiet lake?"],
                    ["What makes copper kettles shine?", "Which salt helps the kettles shine?"],
                    ["How often does the night tram leave?", "Where does the night tram go?"],
                    ["How many strings do violins have?", "How are violin strings tuned?"]],
             "es": [["Donde plego la garza sus alas?", "Cuando estaba la garza junto al lago?"],
                    ["Que hace brillar las teteras de cobre?", "Que sal hace brillar las teteras?"],
                    ["Cada cuanto sale el tranvia nocturno?", "Adonde va el tranvia nocturno?"],
                    ["Cuantas cuerdas tienen los violines?", "Como estan afinadas las cuerdas?"]]}


def write_data(d):
    d = Path(d)
    d.mkdir(parents=True)
    for lang in ("en", "es"):
        rows = []
        for i, text in enumerate(PASSAGES[lang]):
            for n, q in enumerate(QUESTIONS[lang][i], 1):
                rows.append({"link": "passage-%d" % i, "question_number": n, "question": q, "flores_passage": text})
        (d / ("%s.jsonl" % B.FILES[lang][0])).write_text("".join(json.dumps(r) + "\n" for r in rows),
                                                         encoding="utf-8")
    return d


def numpy_there():
    return importlib.util.find_spec("numpy") is not None


@unittest.skipUnless(B is not None, "scripts/ is only in a work tree")
@unittest.skipUnless(numpy_there(), "the model process needs numpy")
class TestTheWholeRun(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="bbv-", dir="/tmp"))
        cls.data = write_data(cls.tmp / "data")
        cls.results = {}
        for tier in ("large", "small"):
            a = SimpleNamespace(data=str(cls.data), test_home=str(cls.tmp / ("th-" + tier)), tier=tier, embedder=None,
                                pairs="es>es,en>es,es>en", label="fake-" + tier, out=str(cls.tmp / ("out-" + tier)),
                                hayfind_src=str(PKG.parent), venv_python=sys.executable, hub=None, fake_models=True,
                                gpu_lock_dir=None, share_gpu_lock=False, sandbox=False, accept_other_data=True)
            cls.results[tier] = B.Run(a).run()

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(str(cls.tmp), ignore_errors=True)

    def read(self, tier):
        return json.loads((self.tmp / ("out-" + tier) / "result.json").read_text(encoding="utf-8"))

    def test_the_result_file(self):
        r = self.read("large")
        self.assertEqual(r, self.results["large"])
        self.assertEqual((r["contract"], r["version"], r["fake_models"]), ("hayfind-bench-belebele", 1, True))
        self.assertEqual(r["script_sha256"], B.SCRIPT_SHA256)
        self.assertRegex(r["date"], r"^\d{4}-\d{2}-\d{2}$")
        self.assertEqual(r["hayfind"]["version"], B.hayfind_version(str(PKG.parent)))
        self.assertEqual(r["dataset"]["hashes_match"], "differ: en,es")
        self.assertEqual((r["dataset"]["questions"], r["dataset"]["passages"]), (8, 4))
        self.assertEqual(r["gpu_lock"], "the test home's own")
        m = r["models"]
        self.assertEqual((m["tier"], m["embedder"], m["reranker"]), ("large", "nemotron3-8b", "nemotron35-rerank-8b"))
        self.assertTrue(m["embedder_tag"].startswith("nemotron3-8b@"))
        self.assertTrue(m["reranker_tag"].startswith("nemotron35-rerank-8b@"))
        self.assertEqual(m["depth"], 20)
        for k in ("gpu_wait_s", "load_s", "embed_s", "rerank_load_s", "rerank_s", "model_process_s"):
            self.assertIsInstance(r["timings"][k], (int, float), k)
        text = json.dumps(r)
        for th in ("th-large", "th-small", str(self.tmp)):
            self.assertNotIn(th, text)
        for q in QUESTIONS["en"] + QUESTIONS["es"]:
            for x in q:
                self.assertNotIn(x, text)                                   # no question's text in a result

    def test_the_pairs_and_their_measures(self):
        r = self.read("large")
        self.assertEqual([e["pair"] for e in r["pairs"]], ["en>en", "es>es", "en>es", "es>en"])
        for e in r["pairs"]:
            for mode in ("vectors", "reranked"):
                ranks = e["ranks"][mode]
                self.assertEqual(len(ranks), 8)
                self.assertTrue(all(1 <= x <= 4 for x in ranks))
                self.assertEqual(e[mode], B.measures(ranks))
        en, es = r["pairs"][0], r["pairs"][1]
        self.assertEqual(en["vectors"]["recall@1"], 1.0)                 # each question shares words with its passage
        self.assertEqual(es["vectors"]["recall@1"], 1.0)
        self.assertIsNone(en["drop"])
        for e in r["pairs"][1:]:
            for mode in ("vectors", "reranked"):
                self.assertEqual(e["drop"][mode], B.drop(en["ranks"][mode], e["ranks"][mode]))

    def test_the_reranker_only_reorders_the_first_twenty(self):
        r = self.read("large")
        for e in r["pairs"]:
            for v, rr in zip(e["ranks"]["vectors"], e["ranks"]["reranked"]):
                self.assertLessEqual(rr, 4)
                if v > 20:
                    self.assertEqual(rr, v)

    def test_the_tier_without_a_reranker(self):
        r = self.read("small")
        self.assertEqual((r["models"]["embedder"], r["models"]["reranker"]), ("f2llm-v2-0.6b", None))
        self.assertIsNone(r["models"]["reranker_tag"])
        self.assertIsNone(r["timings"]["rerank_s"])
        for e in r["pairs"]:
            self.assertIsNone(e["reranked"])
            self.assertIsNone(e["ranks"]["reranked"])
        self.assertTrue(all(e["drop"]["reranked"] is None for e in r["pairs"][1:]))

    def test_the_test_home_afterwards(self):
        for tier in ("large", "small"):
            th = self.tmp / ("th-" + tier)
            self.assertFalse((th / "work").exists())                         # the texts given to it are gone
            self.assertTrue((th / B.MARKER).is_file())
            log = (self.tmp / ("out-" + tier) / "logs" / "model-process.log").read_text(encoding="utf-8")
            self.assertIn("exit 0", log)
            lock = th / ".hayfind" / "run" / "gpu.lock"
            self.assertTrue(lock.exists())                                   # taken there, in the test home
            self.assertEqual(sorted(p.name for p in (th / ".hayfind").iterdir()
                                    if p.name.startswith("model-load-")), [])

    def test_combine_refuses_these_runs_and_table_reads_them(self):
        paths = [str(self.tmp / ("out-" + t) / "result.json") for t in ("large", "small")]
        with self.assertRaises(B.CheckFailed) as cm:
            B.combine(paths, self.tmp / "set.json", home=str(self.tmp / "acct"), names=[])
        self.assertIn("fake models", str(cm.exception))
        text = B.table(B.load_results(paths))
        self.assertIn("| fake-large |", text)
        self.assertIn("nemotron3-8b + nemotron35-rerank-8b", text)
        self.assertIn("Fake models", text)


if __name__ == "__main__":
    unittest.main()
