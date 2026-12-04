"""test_v_bench_belebele.py - scripts/bench_belebele.py's whole run, end to end through hayfind's own loaders with fake
models (HAYFIND_FAKE_MODELS=1), on a tiny invented dataset in two languages in a temp test home: the model process on
this interpreter, the GPU lock taken and let go, both orders on the tier that has a reranker, the measures and the
drops from English over English, the result file and its privacy check, the texts given to the model process removed
afterwards, and combine and table on the runs. Then the ranking rules, through a stand-in hayfind package whose
scores are set by hand: the vectors' order and its tie-break by passage id, and the reranker's order of the first
DEPTH passages only, each cut to RR_CHARS.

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


# A stand-in hayfind package for the ranking rules: its embedder gives each text the vector a table names, so every
# score is set by hand (one passage per axis, so a question's vector is its scores), a passage's from the documents'
# side only and a question's from the questions' side only (each side's call written down), and its reranker scores
# a passage only by its text cut to RR_CHARS, writing down what each call was given. The depth is 3, not 20.
STANDIN = {
    "__init__.py": '__version__ = "0.0.0"\n',
    "tiers.json": json.dumps({"tiers": [{"name": "large", "embedder": "standin-embed",
                                         "reranker": "standin-rerank"}], "models": {}}) + "\n",
    "common.py": "DEPTH = 3\nRR_CHARS = 16\n",
    "gpu.py": ("class GpuLock(object):\n"
               "    def __init__(self, holder, tags):\n"
               "        self.holder, self.tags = holder, tags\n\n"
               "    def acquire(self, wait_s=0):\n"
               "        return True\n\n"
               "    def release(self):\n"
               "        pass\n"),
    "models.py": ("import json\nimport os\n\nimport numpy as np\n\n"
                  "MAIN, RERANK = 'standin-embed', 'standin-rerank'\n"
                  "with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'table.json'),"
                  " encoding='utf-8') as f:\n"
                  "    TABLE = json.load(f)\n\n\n"
                  "def model_tag(key):\n"
                  "    return key + '@standin'\n\n\n"
                  "class Embedder(object):\n"
                  "    dim, load_s = 6, 0.0\n\n"
                  "    def lock_row(self):\n"
                  "        return {'dtype': 'float64'}\n\n"
                  "    def encode_docs(self, texts):\n"
                  "        return self._encode('docs', texts)\n\n"
                  "    def encode_queries(self, texts):\n"
                  "        return self._encode('queries', texts)\n\n"
                  "    def _encode(self, side, texts):\n"
                  "        with open(os.path.join(os.environ['TMPDIR'], 'embed-calls.jsonl'), 'a',"
                  " encoding='utf-8') as f:\n"
                  "            f.write(json.dumps([side, list(texts)]) + '\\n')\n"
                  "        return np.array([TABLE[side].get(t, [0.0] * self.dim) for t in texts],"
                  " dtype=np.float64)\n\n"
                  "    def unload(self):\n"
                  "        pass\n\n\n"
                  "class Reranker(object):\n"
                  "    load_s = 0.0\n\n"
                  "    def score(self, query, docs):\n"
                  "        with open(os.path.join(os.environ['TMPDIR'], 'reranker-calls.jsonl'), 'a',"
                  " encoding='utf-8') as f:\n"
                  "            f.write(json.dumps([query, [len(d) for d in docs]]) + '\\n')\n"
                  "        return [TABLE['reranker'][query].get(d, 0.0) for d in docs]\n\n"
                  "    def unload(self):\n"
                  "        pass\n\n\n"
                  "def load_embedder(key):\n"
                  "    return Embedder()\n\n\n"
                  "def sanity(emb):\n"
                  "    return True, {}\n\n\n"
                  "def load_reranker(key):\n"
                  "    return Reranker()\n\n\n"
                  "def rsanity(rr):\n"
                  "    return True, []\n\n\n"
                  "def footprint_mb():\n"
                  "    return None, 1.0\n"),
}
LETTERS = "ABCDEF"
ABOUT = {"A": "kites over the dunes", "B": "a lighthouse keeper", "C": "moss on old stones",
         "D": "a ferry in the fog", "E": "bees in a lime tree", "F": "a clock that runs slow"}


@unittest.skipUnless(B is not None, "scripts/ is only in a work tree")
@unittest.skipUnless(numpy_there(), "the model process needs numpy")
class TestTheRankingRules(unittest.TestCase):
    """Each question's own passage, its vector scores over the six passages and the reranker's scores of the first
    three; the rank each order must give it."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="bbr-", dir="/tmp"))
        texts = {x: "Passage %s tells of %s." % (x, ABOUT[x]) for x in LETTERS}     # each longer than RR_CHARS
        pids = sorted(B.pid_of(t) for t in texts.values())
        y, x = sorted("EF", key=lambda c: pids.index(B.pid_of(texts[c])))   # y's passage id sorts before x's
        scenes = {  # the question's passage: (vector scores, reranker scores, the ranks: vectors, reranked)
            "A": ({"A": .9, "B": .8, "C": .7, "D": .1}, {"A": .1, "B": .9, "C": .5}, (1, 3)),   # moved down
            "B": ({"A": .9, "B": .8, "C": .7, "D": .1}, {"A": .2, "B": .9, "C": .1}, (2, 1)),   # moved up
            "C": ({"A": .9, "B": .8, "C": .7, "D": .6}, {"A": .2, "B": .1, "C": .9}, (3, 1)),   # last of the depth
            "D": ({"A": .9, "B": .8, "C": .7, "D": .6, "E": .5, "F": .4},                      # first past it:
                  {"A": .3, "B": .2, "C": .1, "D": .99}, (4, 4)),                              # never reranked
            x: ({x: .95, y: .95, "A": .5}, {x: .6, y: .6, "A": .1}, (2, 2)),                  # ties, both orders
            y: ({y: .9, "A": .5, "B": .4}, {y: .9, "A": .1, "B": .1}, (1, 1)),
        }
        cls.expect = {mode: [scenes[c][2][k] for c in LETTERS] for k, mode in enumerate(("vectors", "reranked"))}
        cls.questions = ["What does passage %s tell of?" % c for c in LETTERS]
        cls.texts = texts
        table = {"docs": {}, "queries": {}, "reranker": {}}
        for k, c in enumerate(LETTERS):
            table["docs"][texts[c]] = [1.0 if i == k else 0.0 for i in range(len(LETTERS))]
            table["queries"][cls.questions[k]] = [scenes[c][0].get(o, 0.0) for o in LETTERS]
            table["reranker"][cls.questions[k]] = {texts[o][:16]: s for o, s in scenes[c][1].items()}
        cls.src = src = cls.tmp / "src"
        (src / "hayfind").mkdir(parents=True)
        for name, body in STANDIN.items():
            (src / "hayfind" / name).write_text(body, encoding="utf-8")
        (src / "hayfind" / "table.json").write_text(json.dumps(table), encoding="utf-8")
        (cls.tmp / "data").mkdir()
        rows = [{"link": "passage-%s" % c, "question_number": 1, "question": cls.questions[k],
                 "flores_passage": texts[c]} for k, c in enumerate(LETTERS)]
        (cls.tmp / "data" / ("%s.jsonl" % B.FILES["en"][0])).write_text(
            "".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
        a = SimpleNamespace(data=str(cls.tmp / "data"), test_home=str(cls.tmp / "th"), tier="large", embedder=None,
                            pairs="en>en", label="standin", out=str(cls.tmp / "out"), hayfind_src=str(src),
                            venv_python=sys.executable, hub=None, fake_models=True, gpu_lock_dir=None,
                            share_gpu_lock=False, sandbox=False, accept_other_data=True)
        cls.result = B.Run(a).run()
        cls.calls = [json.loads(line) for line in
                     (cls.tmp / "th" / "tmp" / "reranker-calls.jsonl").read_text(encoding="utf-8").splitlines()]
        cls.embeds = [json.loads(line) for line in
                      (cls.tmp / "th" / "tmp" / "embed-calls.jsonl").read_text(encoding="utf-8").splitlines()]

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(str(cls.tmp), ignore_errors=True)

    def test_the_vectors_order_breaks_a_tie_by_the_passages_id(self):
        (pair,) = self.result["pairs"]
        self.assertEqual(pair["pair"], "en>en")
        self.assertEqual(pair["ranks"]["vectors"], self.expect["vectors"])

    def test_the_reranker_orders_the_first_depth_only(self):
        (pair,) = self.result["pairs"]
        self.assertEqual(self.result["models"]["depth"], 3)
        self.assertEqual(pair["ranks"]["reranked"], self.expect["reranked"])
        self.assertEqual(pair["reranked"], B.measures(self.expect["reranked"]))
        self.assertEqual([c[0] for c in self.calls], self.questions)     # each question once, its own text
        self.assertEqual([c[1] for c in self.calls], [[16, 16, 16]] * 6)  # the depth's passages, cut to RR_CHARS

    def test_questions_and_passages_are_each_embedded_as_their_side(self):
        sides = {"docs": [], "queries": []}
        for side, texts in self.embeds:
            sides[side].extend(texts)
        self.assertEqual(sorted(sides["docs"]), sorted(self.texts.values()))    # the passages, as documents
        self.assertEqual(sides["queries"], self.questions)                       # the questions, as queries

    def test_a_profile_that_selects_other_models_stops_the_model_process(self):
        src = self.tmp / "src-other"
        shutil.copytree(str(self.src), str(src))
        models = src / "hayfind" / "models.py"
        text = models.read_text(encoding="utf-8")
        self.assertEqual(text.count("MAIN, RERANK = 'standin-embed',"), 1)
        models.write_text(text.replace("MAIN, RERANK = 'standin-embed',", "MAIN, RERANK = 'other-embed',"),
                          encoding="utf-8")
        a = SimpleNamespace(data=str(self.tmp / "data"), test_home=str(self.tmp / "th-other"), tier="large",
                            embedder=None, pairs="en>en", label="other", out=str(self.tmp / "out-other"),
                            hayfind_src=str(src), venv_python=sys.executable, hub=None, fake_models=True,
                            gpu_lock_dir=None, share_gpu_lock=False, sandbox=False, accept_other_data=True)
        with self.assertRaises(B.CheckFailed) as cm:
            B.Run(a).run()
        self.assertIn("the model process exited 1", str(cm.exception))
        log = (self.tmp / "out-other" / "logs" / "model-process.log").read_text(encoding="utf-8")
        self.assertIn("the profile selects other-embed and standin-rerank, not standin-embed and standin-rerank", log)
        self.assertFalse((self.tmp / "th-other" / "tmp" / "embed-calls.jsonl").exists())   # nothing embedded


@unittest.skipUnless(B is not None, "scripts/ is only in a work tree")
@unittest.skipUnless(numpy_there(), "the model process needs numpy")
class TestAPassagePastTheDepth(unittest.TestCase):
    """hayfind's own depth, 20, over 25 passages: a question whose passage the vectors rank past the 20 the reranker
    orders keeps that rank in the reranked order too (23 and 25 here, never 21), and one inside them is reranked."""

    N = 25
    PLACED = {0: 23, 1: 25, 2: 3}             # question: the rank the vectors give its own passage (others: k + 1)

    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="bbd-", dir="/tmp"))
        n = cls.N
        texts = ["Passage %02d tells of the %s." % (k, ("dunes", "keeper", "stones", "ferry", "bees")[k % 5])
                 for k in range(n)]
        questions = ["What does passage %02d tell of?" % k for k in range(n)]
        cls.want = {"vectors": [], "reranked": []}
        table = {"docs": {}, "queries": {}, "reranker": {}}
        for k in range(n):
            table["docs"][texts[k]] = [1.0 if i == k else 0.0 for i in range(n)]
            rank = cls.PLACED.get(k, k % 20 + 1)
            others = [j for j in range(n) if j != k]
            order = others[:rank - 1] + [k] + others[rank - 1:]          # the vectors' order, best first
            scores = [0.0] * n
            for pos, j in enumerate(order):
                scores[j] = 1.0 - pos / float(n)
            table["queries"][questions[k]] = scores
            reranked = 1 if k == 2 else rank                              # only question 2's passage is moved up
            table["reranker"][questions[k]] = {texts[k][:16]: 0.9} if k == 2 else {texts[order[0]][:16]: 0.9}
            cls.want["vectors"].append(rank)
            cls.want["reranked"].append(reranked)
        src = cls.tmp / "src"
        (src / "hayfind").mkdir(parents=True)
        for name, body in STANDIN.items():
            (src / "hayfind" / name).write_text(body if name != "common.py" else "DEPTH = 20\nRR_CHARS = 16\n",
                                                encoding="utf-8")
        (src / "hayfind" / "table.json").write_text(json.dumps(table), encoding="utf-8")
        (cls.tmp / "data").mkdir()
        rows = [{"link": "passage-%02d" % k, "question_number": 1, "question": questions[k], "flores_passage": texts[k]}
                for k in range(n)]
        (cls.tmp / "data" / ("%s.jsonl" % B.FILES["en"][0])).write_text(
            "".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
        a = SimpleNamespace(data=str(cls.tmp / "data"), test_home=str(cls.tmp / "th"), tier="large", embedder=None,
                            pairs="en>en", label="standin-depth", out=str(cls.tmp / "out"), hayfind_src=str(src),
                            venv_python=sys.executable, hub=None, fake_models=True, gpu_lock_dir=None,
                            share_gpu_lock=False, sandbox=False, accept_other_data=True)
        cls.result = B.Run(a).run()
        cls.calls = [json.loads(line) for line in
                     (cls.tmp / "th" / "tmp" / "reranker-calls.jsonl").read_text(encoding="utf-8").splitlines()]

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(str(cls.tmp), ignore_errors=True)

    def test_a_passage_past_the_depth_keeps_the_vectors_rank(self):
        (pair,) = self.result["pairs"]
        self.assertEqual(self.result["models"]["depth"], 20)
        self.assertEqual(pair["ranks"]["vectors"], self.want["vectors"])
        self.assertEqual(pair["ranks"]["reranked"], self.want["reranked"])
        self.assertEqual([pair["ranks"]["reranked"][k] for k in (0, 1, 2)], [23, 25, 1])
        self.assertEqual([len(c[1]) for c in self.calls], [20] * self.N)      # the reranker saw the first 20 only


if __name__ == "__main__":
    unittest.main()
