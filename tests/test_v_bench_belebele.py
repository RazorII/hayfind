"""test_v_bench_belebele.py - scripts/bench_belebele.py's whole run, end to end through hayfind's own loaders with fake
models (HAYFIND_FAKE_MODELS=1), on a tiny invented dataset in two languages in a temp test home: the model process on
this interpreter, the GPU lock taken and let go, both orders on the tier that has a reranker, the measures and the
drops from English over English, the result file and its privacy check, the texts given to the model process removed
afterwards, and combine and table on the runs; each language's vector hashes, equal in two runs, and the class that
loaded the model; the exact and fused blocks. Then the ranking rules, through a stand-in hayfind package whose scores
are set by hand: the vectors' order and its tie-break by passage id, the reranker's order of the first DEPTH passages
only, each cut to RR_CHARS, the exact lists its exact search gives, the index it searches, and the two lists fused.

    scripts/run-tests.sh test_v_bench_belebele

The venv suite: the model process imports numpy. Nothing reaches the network; the run's sandbox is left off because
the test runner may run this file inside one already.
"""
from __future__ import annotations

import ast
import hashlib
import importlib.util
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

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
        cls.addClassCleanup(shutil.rmtree, str(cls.tmp), ignore_errors=True)
        cls.data = write_data(cls.tmp / "data")
        cls.results = {}
        for tier in ("large", "small"):
            a = SimpleNamespace(data=str(cls.data), test_home=str(cls.tmp / ("th-" + tier)), tier=tier, embedder=None,
                                pairs="es>es,en>es,es>en", label="fake-" + tier, out=str(cls.tmp / ("out-" + tier)),
                                hayfind_src=str(PKG.parent), venv_python=sys.executable, hub=None, fake_models=True,
                                gpu_lock_dir=None, share_gpu_lock=False, sandbox=False, accept_other_data=True)
            cls.results[tier] = B.Run(a).run()

    def read(self, tier):
        return json.loads((self.tmp / ("out-" + tier) / "result.json").read_text(encoding="utf-8"))

    def test_the_result_file(self):
        r = self.read("large")
        self.assertEqual(r, self.results["large"])
        self.assertEqual((r["contract"], r["version"], r["fake_models"]), ("hayfind-bench-belebele", 2, True))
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

    def test_the_exact_and_fused_blocks(self):
        for tier in ("large", "small"):
            r = self.read(tier)
            for e in r["pairs"]:
                for mode in ("exact", "fused"):
                    ranks = e["ranks"][mode]
                    self.assertEqual(len(ranks), 8)
                    self.assertTrue(all(x is None or 1 <= x <= 4 for x in ranks), ranks)
                    self.assertEqual(e[mode], B.measures(ranks))
                # four passages: the vectors' top 50 holds every one, so the fused list does too
                self.assertTrue(all(isinstance(x, int) for x in e["ranks"]["fused"]))
            for e in r["pairs"][:2]:                      # in one language each question shares words with its passage
                self.assertEqual(e["exact"]["recall@1"], 1.0, e["pair"])
                self.assertEqual(e["fused"]["recall@1"], 1.0, e["pair"])

    def test_the_fingerprints_and_the_loaded_class(self):
        for tier in ("large", "small"):
            r = self.read(tier)
            self.assertEqual(r["models"]["embedder_class"], "hayfind.models.FakeEmbedder")
            prints = r["vectors_sha256"]
            self.assertEqual(sorted(prints), ["en", "es"])                  # every language in the pairs
            for lang in ("en", "es"):
                self.assertEqual(sorted(prints[lang]), ["passages", "questions"])
                for side in ("passages", "questions"):
                    self.assertRegex(prints[lang][side], r"^[0-9a-f]{64}$")
            self.assertNotEqual(prints["en"]["passages"], prints["es"]["passages"])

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


@unittest.skipUnless(B is not None, "scripts/ is only in a work tree")
@unittest.skipUnless(numpy_there(), "the model process needs numpy")
class TestTwoRuns(unittest.TestCase):
    """Two fake runs of the same pairs give the same vector hashes and the same ranks; a language the pairs ask only
    questions in has no passages' hash."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="bb2-", dir="/tmp"))
        cls.addClassCleanup(shutil.rmtree, str(cls.tmp), ignore_errors=True)
        data = write_data(cls.tmp / "data")
        cls.results = {}
        for label, pairs in (("a", "es>es,en>es,es>en"), ("b", "es>es,en>es,es>en"), ("c", "es>en")):
            a = SimpleNamespace(data=str(data), test_home=str(cls.tmp / ("th-" + label)), tier="small", embedder=None,
                                pairs=pairs, label=label, out=str(cls.tmp / ("out-" + label)),
                                hayfind_src=str(PKG.parent), venv_python=sys.executable, hub=None, fake_models=True,
                                gpu_lock_dir=None, share_gpu_lock=False, sandbox=False, accept_other_data=True)
            cls.results[label] = B.Run(a).run()

    def test_two_runs_give_equal_hashes_and_ranks(self):
        a, b = self.results["a"], self.results["b"]
        self.assertEqual(a["vectors_sha256"], b["vectors_sha256"])
        self.assertEqual([e["ranks"] for e in a["pairs"]], [e["ranks"] for e in b["pairs"]])

    def test_a_language_with_questions_only(self):
        c = self.results["c"]
        self.assertEqual([e["pair"] for e in c["pairs"]], ["en>en", "es>en"])
        self.assertIsNone(c["vectors_sha256"]["es"]["passages"])
        self.assertEqual(c["vectors_sha256"]["es"]["questions"], self.results["a"]["vectors_sha256"]["es"]["questions"])
        self.assertEqual(c["vectors_sha256"]["en"], self.results["a"]["vectors_sha256"]["en"])


def real_schema():
    """hayfind's own index schema (schema.SCHEMA), read from its source, for the stand-in's schema module."""
    tree = ast.parse((PKG / "schema.py").read_text(encoding="utf-8"))
    (sql,) = [n.value.value for n in tree.body if isinstance(n, ast.Assign)
              and [getattr(t, "id", None) for t in n.targets] == ["SCHEMA"]]
    return sql


STANDIN_COMMON = """import hashlib

DEPTH = 3
RR_CHARS = 16


def nfc(s):
    return s


def fts_text(s):
    return s.upper()


def sha256_text(s):
    return hashlib.sha256(s.encode("utf-8")).hexdigest()


def now_iso():
    return "2026-01-01T00:00:00+00:00"


class Scope(object):
    pass
"""

STANDIN_EXACT = """import json
import os

from hayfind import models


def exact_groups(db, query, scope, n=50, pool=300):
    rows = db.execute("SELECT c.chunk_id, c.doc_id, c.text, f.body, c.seq, d.source, d.content_hash FROM chunks c"
                      " JOIN fts f ON f.rowid = c.chunk_id JOIN documents d ON d.doc_id = c.doc_id"
                      " ORDER BY c.chunk_id").fetchall()
    with open(os.path.join(os.environ["TMPDIR"], "exact-calls.jsonl"), "a", encoding="utf-8") as f:
        f.write(json.dumps([query, n, type(scope).__name__, [list(r[2:]) for r in rows]]) + "\\n")
    at = {r[2]: r for r in rows}
    groups = [{"rep": at[t][1], "docs": [at[t][1]], "best_chunk": at[t][0], "score": None}
              for t in models.TABLE.get("exact", {}).get(query, [])]
    return groups[:n], [query], "terms"
"""

# A stand-in hayfind package for the ranking rules: its embedder gives each text the vector a table names, so every
# score is set by hand (one passage per axis, so a question's vector is its scores), a passage's from the documents'
# side only and a question's from the questions' side only (each side's call written down), and its reranker scores
# a passage only by its text cut to RR_CHARS, writing down what each call was given. The depth is 3, not 20. Its
# exact search gives each question the passages the table lists for it, in that order, writing down what each call
# was given and the index it searched; that index has hayfind's own schema, and its FTS text is the passage's in
# capitals (the stand-in's fts_text).
STANDIN = {
    "__init__.py": '__version__ = "0.0.0"\n',
    "tiers.json": json.dumps({"tiers": [{"name": "large", "embedder": "standin-embed",
                                         "reranker": "standin-rerank"}], "models": {}}) + "\n",
    "common.py": STANDIN_COMMON,
    "schema.py": ("SCHEMA = %r\n\n\ndef on_open(db, readonly):\n    if not readonly:\n"
                  "        db.executescript(SCHEMA)\n" % real_schema()),
    "exact.py": STANDIN_EXACT,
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
        cls.addClassCleanup(shutil.rmtree, str(cls.tmp), ignore_errors=True)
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
        # the question's passage: (its exact list, the ranks: exact, fused); fused by hand, k 60, ranks from 1
        lists = {
            "A": ([], (None, 1)),                     # no exact hit: the fused list is the vectors' list
            "B": (["B"], (1, 1)),                     # 1/62 + 1/61 over A's 1/61
            "C": (["D", "C"], (2, 2)),                # D: 1/64 + 1/61 = 125/3904 over C: 1/63 + 1/62 = 125/3906
            "D": (["E", "A"], (None, 5)),             # A, E (1/65 + 1/61), B, C, then D at its 1/64
            x: ([x], (1, 1)),                         # first by both
            y: ([x, y], (2, 1)),                      # y: 1/61 + 1/62 over x's 1/61 and at best 1/64
        }
        cls.expect.update({mode: [lists[c][1][k] for c in LETTERS] for k, mode in enumerate(("exact", "fused"))})
        cls.questions = ["What does passage %s tell of?" % c for c in LETTERS]
        cls.texts = texts
        cls.pids = pids
        table = {"docs": {}, "queries": {}, "reranker": {}, "exact": {}}
        for k, c in enumerate(LETTERS):
            table["docs"][texts[c]] = [1.0 if i == k else 0.0 for i in range(len(LETTERS))]
            table["queries"][cls.questions[k]] = [scenes[c][0].get(o, 0.0) for o in LETTERS]
            table["reranker"][cls.questions[k]] = {texts[o][:16]: s for o, s in scenes[c][1].items()}
            table["exact"][cls.questions[k]] = [texts[o] for o in lists[c][0]]
        cls.table = table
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
        cls.exacts = [json.loads(line) for line in
                      (cls.tmp / "th" / "tmp" / "exact-calls.jsonl").read_text(encoding="utf-8").splitlines()]

    def test_the_exact_and_fused_ranks(self):
        (pair,) = self.result["pairs"]
        self.assertEqual(pair["ranks"]["exact"], self.expect["exact"])
        self.assertEqual(pair["ranks"]["fused"], self.expect["fused"])
        self.assertEqual(pair["exact"], B.measures(self.expect["exact"]))
        self.assertEqual(pair["fused"], B.measures(self.expect["fused"]))

    def test_each_question_is_searched_once_over_one_document_per_passage(self):
        by_id = [t for _p, t in sorted((B.pid_of(t), t) for t in self.texts.values())]
        self.assertEqual([c[0] for c in self.exacts], self.questions)     # each question once, its own text
        self.assertEqual({(c[1], c[2]) for c in self.exacts}, {(50, "Scope")})   # its top 50, every source
        for c in self.exacts:
            rows = c[3]
            self.assertEqual([r[0] for r in rows], by_id)                 # one chunk each, in the passages' id order
            self.assertEqual([r[1] for r in rows], [t.upper() for t in by_id])   # its FTS row through fts_text
            self.assertEqual({r[2] for r in rows}, {0})                   # the document's only chunk
            self.assertEqual({r[3] for r in rows}, {"file"})
            self.assertEqual(len({r[4] for r in rows}), 6)                # no two fold

    def test_the_fingerprints_are_the_vectors_bits_and_the_class_the_embedders(self):
        import numpy as np
        by_id = [t for _p, t in sorted((B.pid_of(t), t) for t in self.texts.values())]

        def sha(rows):
            return hashlib.sha256(np.asarray(rows, dtype="<f4").tobytes()).hexdigest()
        self.assertEqual(self.result["vectors_sha256"],
                         {"en": {"passages": sha([self.table["docs"][t] for t in by_id]),
                                 "questions": sha([self.table["queries"][q] for q in self.questions])}})
        self.assertEqual(self.result["models"]["embedder_class"], "hayfind.models.Embedder")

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
        cls.addClassCleanup(shutil.rmtree, str(cls.tmp), ignore_errors=True)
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
            (src / "hayfind" / name).write_text(body.replace("DEPTH = 3\n", "DEPTH = 20\n"), encoding="utf-8")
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

    def test_a_passage_past_the_depth_keeps_the_vectors_rank(self):
        (pair,) = self.result["pairs"]
        self.assertEqual(self.result["models"]["depth"], 20)
        self.assertEqual(pair["ranks"]["vectors"], self.want["vectors"])
        self.assertEqual(pair["ranks"]["reranked"], self.want["reranked"])
        self.assertEqual([pair["ranks"]["reranked"][k] for k in (0, 1, 2)], [23, 25, 1])
        self.assertEqual([len(c[1]) for c in self.calls], [20] * self.N)      # the reranker saw the first 20 only


def standin_run(tmp, texts, questions, table, label, models_py=None):
    """A whole run in `tmp` over the stand-in package (STANDIN, its models.py replaced by `models_py` when given)
    with the scores of `table`: one English passage per question, question k's own passage texts[k]. The result."""
    src = tmp / "src"
    (src / "hayfind").mkdir(parents=True)
    for name, body in STANDIN.items():
        body = models_py if name == "models.py" and models_py is not None else body
        (src / "hayfind" / name).write_text(body, encoding="utf-8")
    (src / "hayfind" / "table.json").write_text(json.dumps(table), encoding="utf-8")
    (tmp / "data").mkdir()
    rows = [{"link": "passage-%d" % k, "question_number": 1, "question": q, "flores_passage": t}
            for k, (q, t) in enumerate(zip(questions, texts))]
    (tmp / "data" / ("%s.jsonl" % B.FILES["en"][0])).write_text(
        "".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    a = SimpleNamespace(data=str(tmp / "data"), test_home=str(tmp / "th"), tier="large", embedder=None,
                        pairs="en>en", label=label, out=str(tmp / "out"), hayfind_src=str(src),
                        venv_python=sys.executable, hub=None, fake_models=True, gpu_lock_dir=None,
                        share_gpu_lock=False, sandbox=False, accept_other_data=True)
    return B.Run(a).run()


@unittest.skipUnless(B is not None, "scripts/ is only in a work tree")
@unittest.skipUnless(numpy_there(), "the model process needs numpy")
class TestTheFastListGoesFirst(unittest.TestCase):
    """The run fuses each question's vectors' list as the fast list and its exact list as the exact one. Passages A
    and B sit at crossed ranks: the vectors put A first and B second, the exact search B first and A second, so both
    sums are 1/61 + 1/62 and the tie goes to the better fast rank, A's. A's question finds its passage first in the
    fused list and B's second; with the two lists passed the other way round it would be the reverse. C's question,
    with no exact hit, keeps the vectors' rank."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="bbf-", dir="/tmp"))
        cls.addClassCleanup(shutil.rmtree, str(cls.tmp), ignore_errors=True)
        letters = "ABC"
        texts = ["Passage %s tells of %s." % (c, ABOUT[c]) for c in letters]
        questions = ["What does passage %s tell of?" % c for c in letters]
        scores = {"A": [.9, .8, .1], "B": [.9, .8, .1], "C": [.5, .4, .9]}     # over A, B, C
        exact = {"A": ["B", "A"], "B": ["B", "A"], "C": []}
        table = {"docs": {t: [1.0 if i == k else 0.0 for i in range(3)] for k, t in enumerate(texts)},
                 "queries": {questions[k]: scores[c] for k, c in enumerate(letters)},
                 "reranker": {q: {} for q in questions},
                 "exact": {questions[k]: [texts[letters.index(o)] for o in exact[c]] for k, c in enumerate(letters)}}
        cls.result = standin_run(cls.tmp, texts, questions, table, "standin-sides")

    def test_a_tie_on_crossed_ranks_goes_to_the_better_vectors_rank(self):
        (pair,) = self.result["pairs"]
        self.assertEqual(pair["ranks"]["vectors"], [1, 2, 1])
        self.assertEqual(pair["ranks"]["exact"], [2, 1, None])
        self.assertEqual(pair["ranks"]["fused"], [1, 2, 1])
        self.assertEqual(pair["fused"], B.measures([1, 2, 1]))

    def test_the_two_lists_the_other_way_round_give_the_other_order(self):
        """What the run would give with the lists swapped: the case tells the two calls apart."""
        self.assertEqual(B.fuse(["A", "B", "C"], ["B", "A"]), ["A", "B", "C"])
        self.assertEqual(B.fuse(["B", "A"], ["A", "B", "C"]), ["B", "A", "C"])


def sentence_transformer_models(attr):
    """The stand-in's models.py with an embedder shaped as a SentenceTransformer: its `model` a list whose first
    module holds the weights' class under `attr` (`model` as from Sentence Transformers 6, `auto_model` as before)."""
    old = "class Embedder(object):\n    dim, load_s = 6, 0.0\n\n"
    body = STANDIN["models.py"]
    assert body.count(old) == 1
    return body.replace(old, ("class WeightsModel(object):\n    pass\n\n\n"
                              "class FirstModule(object):\n    def __init__(self):\n"
                              "        self.%s = WeightsModel()\n\n\n" % attr) + old +
                        "    def __init__(self):\n        self.model = [FirstModule()]\n\n")


@unittest.skipUnless(B is not None, "scripts/ is only in a work tree")
@unittest.skipUnless(numpy_there(), "the model process needs numpy")
class TestTheClassThatHoldsTheWeights(unittest.TestCase):
    """A whole run with an embedder shaped as a SentenceTransformer names the class its first module holds, under
    `model` or under `auto_model`, never hayfind's own wrapper class."""

    def run_shaped(self, attr):
        tmp = Path(tempfile.mkdtemp(prefix="bbw-", dir="/tmp"))
        self.addCleanup(shutil.rmtree, str(tmp), ignore_errors=True)
        texts = ["Passage %s tells of %s." % (c, ABOUT[c]) for c in "AB"]
        questions = ["What does passage %s tell of?" % c for c in "AB"]
        table = {"docs": {t: [1.0 if i == k else 0.0 for i in range(2)] for k, t in enumerate(texts)},
                 "queries": {questions[0]: [.9, .1], questions[1]: [.1, .9]},
                 "reranker": {q: {} for q in questions}, "exact": {}}
        return standin_run(tmp, texts, questions, table, "standin-" + attr.replace("_", "-"),
                           models_py=sentence_transformer_models(attr))

    def test_the_first_modules_model(self):
        self.assertEqual(self.run_shaped("model")["models"]["embedder_class"], "hayfind.models.WeightsModel")

    def test_the_first_modules_auto_model(self):
        self.assertEqual(self.run_shaped("auto_model")["models"]["embedder_class"], "hayfind.models.WeightsModel")


@unittest.skipUnless(B is not None, "scripts/ is only in a work tree")
@unittest.skipUnless(numpy_there(), "the model process needs numpy")
class TestTheClassFoldersGoWhenARunFails(unittest.TestCase):
    """Each whole runs' class above that makes one folder in /tmp for the class, its first run made to raise: that
    folder is removed all the same."""

    maxDiff = None
    CLASSES = ((TestTheWholeRun, "bbv-", "test_the_result_file"),
               (TestTwoRuns, "bb2-", "test_two_runs_give_equal_hashes_and_ranks"),
               (TestTheRankingRules, "bbr-", "test_the_exact_and_fused_ranks"),
               (TestAPassagePastTheDepth, "bbd-", "test_a_passage_past_the_depth_keeps_the_vectors_rank"),
               (TestTheFastListGoesFirst, "bbf-", "test_a_tie_on_crossed_ranks_goes_to_the_better_vectors_rank"))

    def test_a_run_that_raises_leaves_no_folder_behind(self):
        made, real_mkdtemp = [], tempfile.mkdtemp

        def mkdtemp(*a, **k):
            made.append(real_mkdtemp(*a, **k))
            return made[-1]

        def run(self):
            raise RuntimeError("an invented failure partway through a run")

        self.addCleanup(lambda: [shutil.rmtree(p, ignore_errors=True) for p in made])
        seen, want = {}, {}
        for cls, prefix, name in self.CLASSES:
            result = unittest.TestResult()
            with mock.patch.object(tempfile, "mkdtemp", mkdtemp), mock.patch.object(B.Run, "run", run):
                unittest.TestSuite([cls(name)]).run(result)
            folders = [p for p in made if os.path.basename(p).startswith(prefix)]
            seen[cls.__name__] = {"run": result.testsRun, "errors": len(result.errors),
                                  "the run's own error": all("an invented failure partway through a run" in e[1]
                                                             for e in result.errors),
                                  "folders made": len(folders), "folders left": sum(os.path.exists(p) for p in folders)}
            want[cls.__name__] = {"run": 0, "errors": 1, "the run's own error": True, "folders made": 1,
                                  "folders left": 0}
        self.assertEqual(seen, want, "a class's folder stayed in /tmp after a run raised")


if __name__ == "__main__":
    unittest.main()
