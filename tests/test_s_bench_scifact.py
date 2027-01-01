"""test_s_bench_scifact.py - scripts/bench_scifact.py, the SciFact benchmark: its metrics on hand-computed rankings
(MRR@10 and the fused list among them), whole runs on a stand-in for hayfind's command line (the exact phase over 300
queries and with no wait for the GPU lock, the fused list beside the search, --embedder and its refusal), the install
sizes of the embedder given, the fetch on canned answers (no network; the cards' licence tag check and the data's own
licences in the manifest), the corpus files and their id check on a three-abstract invented corpus, run's wheel path
made absolute, the profile it writes (read back by hayfind's own config), the parsing of a canned search answer, the
Mac readings' parsers, the result's privacy check, the table, every refusal, its collect step through the real command
line with fake models (HAYFIND_FAKE_MODELS=1) on a stand-in corpus, the set file combine publishes (its refusals, the
names it refuses, query texts against a stand-in data folder, its runs' dates and no time of day, the table it gives,
no search-log shape), the script's own SHA-256 in every result, and run's options, which keep their names and
defaults, and the help of --embedder and score.

    scripts/run-tests.sh test_s_bench_scifact

Standard library only. Nothing reaches the network; every folder it writes is a temp folder.
"""
from __future__ import annotations

import argparse
import ast
import contextlib
import hashlib
import importlib.util
import io
import json
import math
import os
import pwd
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import unittest
import urllib.error
import urllib.parse
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from _harness import PKG             # noqa: E402  (puts the package on sys.path; work tree or deploy)
from hayfind import config           # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "bench_scifact.py"
DOT = chr(0xB7)                      # the middle dot embed's progress lines carry


def load_script():
    spec = importlib.util.spec_from_file_location("bench_scifact", str(SCRIPT))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


B = load_script() if SCRIPT.is_file() else None
needs_script = unittest.skipUnless(B is not None, "scripts/ is only in a work tree")

CORPUS = [{"_id": "11", "title": "Heron wings", "text": "The heron folded its wings beside the lake."},
          {"_id": "22", "title": "", "text": "Copper kettles need lemon and salt, never steel wool, to shine."},
          {"_id": "33", "title": "Trams", "text": "The tram to the observatory leaves every twelve minutes."}]
QUERIES = [{"_id": "1", "text": "a bird by the water"}, {"_id": "2", "text": "how to clean copper"},
           {"_id": "3", "text": "an unjudged query"}]
QRELS = b"query-id\tcorpus-id\tscore\n1\t11\t1\n2\t22\t1\n"


def write_data(d, corpus=CORPUS, queries=QUERIES, qrels=QRELS):
    """A data folder as fetch leaves one: the three files and a MANIFEST.json naming their hashes."""
    d = Path(d)
    d.mkdir(parents=True, exist_ok=True)
    files = {"corpus.jsonl": "".join(B.canonical_line(r) for r in corpus).encode("utf-8"),
             "queries.jsonl": "".join(B.canonical_line(r) for r in queries).encode("utf-8"), "test.tsv": qrels}
    man = {"files": {}, "counts": {"documents": len(corpus)},
           "sources": {B.CORPUS_REPO: {"revision": "a" * 40}, B.QRELS_REPO: {"revision": "b" * 40}}}
    for name, data in files.items():
        (d / name).write_bytes(data)
        man["files"][name] = {"sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data)}
    (d / "MANIFEST.json").write_text(json.dumps(man), encoding="utf-8")
    return d


class Temp(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="bs-", dir="/tmp"))
        self.addCleanup(shutil.rmtree, str(self.tmp), True)


@needs_script
class TestMetrics(unittest.TestCase):
    def test_ndcg_by_hand(self):
        self.assertAlmostEqual(B.ndcg_at(["a", "x", "b"], {"a", "b"}), (1 + 0.5) / (1 + 1 / math.log2(3)), places=12)
        self.assertAlmostEqual(B.ndcg_at(["a", "x", "b"], {"a", "b"}), 0.9197207891481876, places=12)
        self.assertAlmostEqual(B.ndcg_at(["x", "a"], {"a"}), 1 / math.log2(3), places=12)
        self.assertEqual(B.ndcg_at(["a", "b"], {"a", "b"}), 1.0)

    def test_ndcg_edges(self):
        self.assertEqual(B.ndcg_at([], {"a"}), 0.0)
        self.assertEqual(B.ndcg_at(["a"], set()), 0.0)
        self.assertEqual(B.ndcg_at(["a", "a", "b"], {"a", "b"}), 1.0)         # a document counts once
        ranked = ["x%d" % i for i in range(10)] + ["a"]
        self.assertEqual(B.ndcg_at(ranked, {"a"}, 10), 0.0)                    # rank 11 is outside @10
        self.assertAlmostEqual(B.ndcg_at(ranked, {"a"}, 11), 1 / math.log2(12), places=12)
        # more relevant documents than k: the ideal ranking fills all k places
        self.assertAlmostEqual(B.ndcg_at(["r0"], {"r%d" % i for i in range(12)}, 10),
                               1.0 / sum(1 / math.log2(i + 2) for i in range(10)), places=12)

    def test_recall_by_hand(self):
        self.assertAlmostEqual(B.recall_at(["a", "x", "b"], {"a", "b", "c"}, 2), 1 / 3)
        self.assertAlmostEqual(B.recall_at(["a", "x", "b"], {"a", "b", "c"}, 3), 2 / 3)
        self.assertEqual(B.recall_at(["a", "a"], {"a", "b"}, 2), 0.5)
        self.assertEqual(B.recall_at([], {"a"}, 50), 0.0)
        self.assertEqual(B.recall_at(["a"], set(), 50), 0.0)

    def test_score_rankings_means_every_judged_query(self):
        qrels = {"1": {"a"}, "2": {"b", "c"}}
        means, per = B.score_rankings({"1": ["a"], "2": ["x", "b"], "9": ["z"]}, qrels)
        self.assertEqual(sorted(per), ["1", "2"])                              # unjudged queries don't count
        self.assertEqual(per["1"], {"ndcg@10": 1.0, "recall@10": 1.0, "recall@50": 1.0, "mrr@10": 1.0})
        n2 = (1 / math.log2(3)) / (1 + 1 / math.log2(3))
        self.assertAlmostEqual(per["2"]["ndcg@10"], n2, places=12)
        self.assertEqual(per["2"]["mrr@10"], 0.5)
        self.assertEqual(means, {"ndcg@10": round((1 + n2) / 2, 4), "recall@10": 0.75, "recall@50": 0.75,
                                 "mrr@10": 0.75})
        means, _ = B.score_rankings({}, qrels)                                # no answer scores 0
        self.assertEqual(means, {"ndcg@10": 0.0, "recall@10": 0.0, "recall@50": 0.0, "mrr@10": 0.0})

    def test_mrr_by_hand(self):
        self.assertEqual(B.mrr_at(["a", "x"], {"a"}), 1.0)
        self.assertEqual(B.mrr_at(["x", "y", "a", "b"], {"a", "b"}), 1 / 3)       # the first judged one counts
        self.assertEqual(B.mrr_at(["x", "x", "a"], {"a"}), 0.5)                  # a document counts once
        ranked = ["x%d" % i for i in range(9)] + ["a"]
        self.assertEqual(B.mrr_at(ranked, {"a"}), 0.1)                          # rank 10 is inside @10
        self.assertEqual(B.mrr_at(["x9"] + ranked, {"a"}), 0.0)                 # rank 11 isn't
        self.assertEqual(B.mrr_at(["x9"] + ranked, {"a"}, 11), 1 / 11)
        self.assertEqual(B.mrr_at([], {"a"}), 0.0)
        self.assertEqual(B.mrr_at(["a"], set()), 0.0)

    def test_score_rankings_counts_mrr_to_rank_10(self):
        ten = ["x%d" % i for i in range(9)] + ["a"]
        _means, per = B.score_rankings({"1": ten, "2": ["y"] + ten}, {"1": {"a"}, "2": {"a"}})
        self.assertEqual(per["1"]["mrr@10"], 0.1)                              # rank 10 counts
        self.assertEqual(per["2"]["mrr@10"], 0.0)                              # rank 11 doesn't
        self.assertEqual(per["2"]["recall@50"], 1.0)

    def test_percentile_and_summary(self):
        self.assertEqual(B.percentile([1, 2, 3, 4], 50), 2.5)
        self.assertAlmostEqual(B.percentile([1, 2, 3, 4], 95), 3.85)
        self.assertEqual(B.percentile([5], 95), 5.0)
        self.assertIsNone(B.percentile([], 50))
        self.assertEqual(B.summary([10, 20, None, 30]), {"p50": 20.0, "p95": 29.0, "mean": 20.0, "n": 3})


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class FakeHub(object):
    """Canned answers for the hub API, the rows API and the judgements file; it records every URL asked."""

    def __init__(self, corpus=CORPUS, queries=QUERIES, qrels=QRELS, fail=None):
        self.corpus, self.queries, self.qrels, self.fail = corpus, queries, qrels, dict(fail or {})
        self.urls, self.agents = [], set()

    def open(self, req, timeout=None):
        url = req.full_url
        self.urls.append(url)
        self.agents.add(req.headers.get("User-agent"))
        for part, codes in list(self.fail.items()):
            if part in url and codes:
                code = codes.pop(0)
                raise urllib.error.HTTPError(url, code, "canned", {}, None)
        if url.startswith(B.HUB_API):
            return FakeResponse(json.dumps({"sha": "c" * 40, "cardData": {"license": ["cc-by-sa-4.0"]},
                                            "siblings": [{"rfilename": "test.tsv"}]}).encode("utf-8"))
        if url.startswith(B.ROWS_API):
            q = dict(urllib.parse.parse_qsl(url.split("?", 1)[1]))
            rows = self.corpus if q["config"] == "corpus" else self.queries
            off, n = int(q["offset"]), int(q["length"])
            page = [{"row_idx": i, "row": rows[i], "truncated_cells": []} for i in range(off, min(off + n, len(rows)))]
            return FakeResponse(json.dumps({"rows": page, "num_rows_total": len(rows),
                                            "partial": False}).encode("utf-8"))
        if "/resolve/" in url:
            return FakeResponse(self.qrels)
        raise AssertionError("unexpected URL %s" % url)


@needs_script
class TestFetch(Temp):
    def test_assembles_checks_and_asks_once(self):
        hub = FakeHub()
        with self.assertRaises(B.CheckFailed) as cm:           # the invented corpus isn't SciFact's size
            B.fetch(self.tmp / "d", opener=hub, sleep=lambda s: None)
        self.assertIn("documents: 3, not 5183", str(cm.exception))
        self.assertEqual(hub.agents, {B.USER_AGENT})
        self.assertEqual(len(hub.urls), 5)                    # two hub answers, two rows pages, the judgements
        self.assertTrue(any("/resolve/%s/test.tsv" % ("c" * 40) in u for u in hub.urls))
        man = json.loads((self.tmp / "d" / "MANIFEST.json").read_text(encoding="utf-8"))
        self.assertEqual(man["counts"], {"documents": 3, "queries": 3, "judgements": 2, "test_queries": 2})
        self.assertEqual(man["sources"][B.CORPUS_REPO]["licence"], ["cc-by-sa-4.0"])
        self.assertEqual(man["hashes"], "differ")
        lines = (self.tmp / "d" / "corpus.jsonl").read_text(encoding="utf-8").splitlines()
        self.assertEqual(json.loads(lines[1]), CORPUS[1])
        self.assertEqual(lines[0], json.dumps(CORPUS[0], sort_keys=True, separators=(",", ":")))
        self.assertEqual((self.tmp / "d" / "test.tsv").read_bytes(), QRELS)
        self.assertEqual(oct(os.stat(str(self.tmp / "d" / "raw")).st_mode & 0o777), "0o700")
        again = FakeHub()
        with self.assertRaises(B.CheckFailed):
            B.fetch(self.tmp / "d", opener=again, sleep=lambda s: None)
        self.assertEqual(again.urls, [])                     # every answer kept in raw/ is read, not asked again

    def test_retries_429_and_5xx_and_stops_on_404(self):
        slept = []
        hub = FakeHub(fail={"config=corpus": [429, 503]})
        with self.assertRaises(B.CheckFailed):
            B.fetch(self.tmp / "d", opener=hub, sleep=slept.append)
        self.assertEqual(sum(1 for u in hub.urls if "config=corpus" in u), 3)
        self.assertIn(2.0, slept)
        self.assertIn(4.0, slept)
        with self.assertRaises(B.FetchError):
            B.fetch(self.tmp / "e", opener=FakeHub(fail={"config=corpus": [404]}), sleep=lambda s: None)

    def test_assemble_finds_bad_rows(self):
        rows = [{"_id": "1", "title": "", "text": "a"}, {"_id": "1", "title": "", "text": "b"},
                {"_id": "../x", "title": "", "text": "c"}, {"_id": "4", "text": "no title"}]
        _files, counts, problems = B.assemble(rows, QUERIES, QRELS)
        text = " | ".join(problems)
        self.assertIn("corpus id 1 twice", text)
        self.assertIn("isn't digits", text)
        self.assertIn("lacks _id, title or text", text)
        self.assertIn("judged document 11 isn't in the corpus", text)
        self.assertEqual(counts["documents"], 3)

    def test_qrels_parse(self):
        problems = []
        q = B.parse_qrels(b"query-id\tcorpus-id\tscore\n1\t5\t1\n1\t6\t1\n2\t7\t2\nbad line\n", problems)
        self.assertEqual(q, {"1": {"5", "6"}, "2": {"7"}})
        self.assertEqual(len(problems), 2)
        problems = []
        self.assertEqual(B.parse_qrels(b"a\tb\n", problems), {})
        self.assertEqual(len(problems), 1)

    def test_published_hashes_are_set(self):
        for name in B.DATA_FILES:
            self.assertRegex(B.EXPECTED_SHA256[name] or "", r"^[0-9a-f]{64}$")
        self.assertEqual(B.hash_check({n: {"sha256": B.EXPECTED_SHA256[n]} for n in B.DATA_FILES}), "match")

    def test_a_card_whose_licence_tag_changed_is_noticed(self):
        class OtherTag(FakeHub):                             # both cards now carry another tag
            def open(self, req, timeout=None):
                if req.full_url.startswith(B.HUB_API):
                    self.urls.append(req.full_url)
                    return FakeResponse(json.dumps({"sha": "c" * 40, "cardData": {"license": ["cc-by-4.0"]},
                                                    "siblings": [{"rfilename": "test.tsv"}]}).encode("utf-8"))
                return FakeHub.open(self, req, timeout)

        with self.assertRaises(B.CheckFailed):
            B.fetch(self.tmp / "d", opener=OtherTag(), sleep=lambda s: None)
        man = json.loads((self.tmp / "d" / "MANIFEST.json").read_text(encoding="utf-8"))
        tag = [p for p in man["problems"] if "licence tag" in p]
        self.assertEqual(tag, ["%s: its card no longer carries the %s licence tag it had (it names cc-by-4.0)"
                               % (repo, B.CARD_LICENCE_TAG) for repo in (B.CORPUS_REPO, B.QRELS_REPO)])
        self.assertEqual(man["sources"][B.CORPUS_REPO]["licence"], ["cc-by-4.0"])

    def test_the_manifest_names_the_datas_own_licences(self):
        with self.assertRaises(B.CheckFailed):                 # the invented corpus isn't SciFact's size
            B.fetch(self.tmp / "d", opener=FakeHub(), sleep=lambda s: None)
        man = json.loads((self.tmp / "d" / "MANIFEST.json").read_text(encoding="utf-8"))
        self.assertEqual([p for p in man["problems"] if "licence" in p], [])     # the tag is the one they had
        for words in ("claims and their annotations are CC BY 4.0", "abstracts ODC-By 1.0",
                      "CC BY-NC 2.0 until September 2023", "BeIR cards are tagged CC BY-SA 4.0"):
            self.assertIn(words, man["about"])
        self.assertEqual(B.CARD_LICENCE_TAG, "cc-by-sa-4.0")


@needs_script
class TestPrepare(Temp):
    def test_writes_one_file_per_abstract(self):
        d = write_data(self.tmp / "data")
        out = B.prepare(d, self.tmp / "corpus")
        self.assertEqual(out, {"documents": 3, "kept": False})
        self.assertEqual((self.tmp / "corpus" / "11.txt").read_text(encoding="utf-8"),
                         "Heron wings\n\nThe heron folded its wings beside the lake.\n")
        self.assertEqual((self.tmp / "corpus" / "22.txt").read_text(encoding="utf-8"),
                         "Copper kettles need lemon and salt, never steel wool, to shine.\n")
        self.assertEqual(sorted(p.name for p in (self.tmp / "corpus").glob("*.txt")), ["11.txt", "22.txt", "33.txt"])
        self.assertEqual(B.prepare(d, self.tmp / "corpus"), {"documents": 3, "kept": True})

    def test_refuses_an_id_that_isnt_digits(self):
        d = write_data(self.tmp / "data", corpus=CORPUS + [{"_id": "../../x", "title": "", "text": "t"}])
        with self.assertRaises(B.CheckFailed):
            B.prepare(d, self.tmp / "corpus")
        self.assertFalse((self.tmp / "x.txt").exists())
        self.assertFalse((self.tmp / "corpus").exists())        # checked before any file is written

    def test_refuses_another_folder_and_changed_data(self):
        d = write_data(self.tmp / "data")
        (self.tmp / "other").mkdir()
        (self.tmp / "other" / "keep.txt").write_text("mine", encoding="utf-8")
        with self.assertRaises(B.Refused):
            B.prepare(d, self.tmp / "other")
        (d / "corpus.jsonl").write_bytes(b"{}\n")
        with self.assertRaises(B.CheckFailed):                 # the manifest's hash no longer matches
            B.load_data(d)

    def test_load_data_keeps_the_judged_queries(self):
        corpus, queries, qrels, _man = B.load_data(write_data(self.tmp / "data"))
        self.assertEqual(len(corpus), 3)
        self.assertEqual(queries, {"1": "a bird by the water", "2": "how to clean copper"})
        self.assertEqual(qrels, {"1": {"11"}, "2": {"22"}})


@needs_script
class TestProfile(Temp):
    def test_the_profile_hayfind_reads(self):
        th = str(self.tmp)
        prof = B.make_profile(th, "large", "/somewhere/run")
        self.assertEqual(prof["models"], {"embedder": "nemotron3-8b", "reranker": "nemotron35-rerank-8b"})
        self.assertEqual(prof["roots"], [os.path.join(th, "corpus")])
        self.assertEqual(prof["sources"], {"claude_transcripts": False, "apple_notes": False, "apple_reminders": False})
        self.assertEqual(prof["schedule"], {"policy": "off"})
        self.assertEqual(prof["notify"], {"backend": "log"})
        self.assertEqual(prof["timezone"], "UTC")
        self.assertEqual(prof["gpu"], {"lock_dir": "/somewhere/run"})
        self.assertNotEqual(prof["launchd"]["label_prefix"], "io.github.razorii.hayfind")
        small = B.make_profile(th, "small")
        self.assertEqual(small["models"], {"embedder": "f2llm-v2-0.6b", "reranker": None})
        self.assertNotIn("gpu", small)
        with self.assertRaises(ValueError):
            B.make_profile(th, "tiny")
        for p in (prof, small):
            got = config.effective(config.loads(json.dumps(p), source="bench"))     # hayfind's own reading
            self.assertEqual(got["schedule.policy"], "off")
            self.assertEqual(got["tier"], p["tier"])
            self.assertEqual(got["timezone"], "UTC")

    def test_medium_and_another_embedder_the_tier_offers(self):
        th = str(self.tmp)
        medium = B.make_profile(th, "medium")
        self.assertEqual(medium["models"], {"embedder": "f2llm-v2-4b", "reranker": None})
        other = B.make_profile(th, "small", embedder="voyage-4-nano")
        self.assertEqual(other["models"], {"embedder": "voyage-4-nano", "reranker": None})
        self.assertEqual(B.make_profile(th, "small", embedder=None)["models"]["embedder"], "f2llm-v2-0.6b")
        self.assertEqual(B.tier_embedders("small"), ["f2llm-v2-0.6b", "voyage-4-nano"])
        self.assertEqual(B.tier_embedders("medium"), ["f2llm-v2-4b"])
        self.assertEqual(B.tier_embedders("large"), ["nemotron3-8b"])
        for p in (medium, other):
            got = config.effective(config.loads(json.dumps(p), source="bench"))     # hayfind's own reading
            self.assertEqual((got["tier"], got["models.embedder"]), (p["tier"], p["models"]["embedder"]))

    def test_an_unknown_tier_is_refused_in_the_tiers_words(self):
        with self.assertRaises(ValueError) as cm:
            B.make_profile(str(self.tmp), "tiny")
        self.assertEqual(str(cm.exception), "tier is small, medium or large")


@needs_script
class TestInstallSizes(Temp):
    """install_sizes measures the models the run's profile names: the embedder given with --embedder, not the tier's
    own. The installed package's tiers.json and the model snapshots are invented stand-ins in a temp test home."""

    MODELS = {"f2llm-v2-0.6b": ("example-org/model-one", "1" * 40, 3, 1000),
              "voyage-4-nano": ("example-org/model-two", "2" * 40, 4, 2000),
              "nemotron3-8b": ("example-org/model-three", "3" * 40, 5, 3000),
              "nemotron35-rerank-8b": ("example-org/model-four", "4" * 40, 6, 4000)}

    def sizes(self, tier, embedder):
        th = self.tmp / ("th-%s-%s" % (tier, embedder))
        pkg = th / ".local" / "share" / "uv" / "tools" / "hayfind" / "lib" / "python3.9" / "site-packages" / "hayfind"
        pkg.mkdir(parents=True)
        (pkg / "tiers.json").write_text(json.dumps({"models": {
            k: {"download": {"repo": r, "revision": rev, "files": f, "bytes": b}}
            for k, (r, rev, f, b) in self.MODELS.items()}}), encoding="utf-8")
        hub = th / ".cache" / "huggingface" / "hub"
        for n, (repo, rev, _f, _b) in enumerate(sorted(self.MODELS.values())):
            snap = hub / ("models--" + repo.replace("/", "--")) / "snapshots" / rev
            snap.mkdir(parents=True)
            (snap / "weights.bin").write_bytes(b"w" * 8192 * (n + 1))
        state = th / ".hayfind"
        state.mkdir()
        runner = SimpleNamespace(th=str(th), state=str(state), embedder=embedder, a=SimpleNamespace(tier=tier))
        runner.download_fact = lambda key: B.Runner.download_fact(runner, key)
        return B.Runner.install_sizes(runner)

    def test_the_models_are_the_profiles(self):
        for tier, embedder, want in (("small", "voyage-4-nano", ["voyage-4-nano"]),
                                     ("small", "f2llm-v2-0.6b", ["f2llm-v2-0.6b"]),
                                     ("large", "nemotron3-8b", ["nemotron3-8b", "nemotron35-rerank-8b"])):
            with self.subTest(tier=tier, embedder=embedder):
                got = self.sizes(tier, embedder)["models"]
                self.assertEqual(sorted(got), want)
                for key in want:
                    _repo, _rev, files, size = self.MODELS[key]
                    self.assertEqual((got[key]["download_files"], got[key]["download_bytes"]), (files, size))
                    self.assertGreater(got[key]["snapshot_kib"], 0)

    def test_the_tiers_are_the_packages(self):
        tiers = {t["name"]: t for t in json.loads((PKG / "tiers.json").read_text(encoding="utf-8"))["tiers"]}
        for name, t in B.TIERS.items():
            with self.subTest(tier=name):
                self.assertEqual((t["embedder"], t["reranker"]), (tiers[name]["embedder"], tiers[name]["reranker"]))
                self.assertEqual(B.tier_embedders(name), [tiers[name]["embedder"]] + tiers[name]["embedder_options"])
        self.assertEqual(sorted(B.TIERS), sorted(n for n, t in tiers.items() if t["embedder"]))

    def test_write_profile_never_over_one(self):
        p = B.write_profile(str(self.tmp), B.make_profile(str(self.tmp), "small"))
        self.assertEqual(oct(p.stat().st_mode & 0o777), "0o600")
        self.assertEqual(oct((self.tmp / ".config" / "hayfind").stat().st_mode & 0o777), "0o700")
        with self.assertRaises(B.Refused):
            B.write_profile(str(self.tmp), B.make_profile(str(self.tmp), "small"))


@needs_script
class TestRefusals(Temp):
    def setUp(self):
        super().setUp()
        self.home = str(self.tmp / "acct")            # a stand-in account home
        os.makedirs(self.home)

    def refused(self, th):
        with self.assertRaises(B.Refused):
            B.check_test_home(th, self.home)

    def test_the_home_and_what_holds_it(self):
        self.refused(self.home)
        self.refused(str(self.tmp))
        self.refused("/")
        self.refused("relative/th")

    def test_hayfinds_own_folders_and_the_protected_ones(self):
        for sub in (".hayfind/x", ".hayfind", ".config/hayfind/x", ".cache/uv/x", ".local/share/x", "Library/x",
                    "Documents/x", "Desktop/x", "Downloads/x", "iCloud Drive/x"):
            self.refused(os.path.join(self.home, sub))

    def test_through_a_link(self):
        os.makedirs(os.path.join(self.home, ".hayfind"))
        os.symlink(os.path.join(self.home, ".hayfind"), str(self.tmp / "link"))
        self.refused(str(self.tmp / "link" / "th"))

    def test_a_folder_in_use(self):
        th = self.tmp / "used"
        th.mkdir()
        (th / "something").write_text("x", encoding="utf-8")
        self.refused(str(th))
        (th / ".bench-test-home.json").write_text("{}", encoding="utf-8")
        self.assertEqual(B.check_test_home(str(th), self.home), os.path.realpath(str(th)))
        f = self.tmp / "file"
        f.write_text("x", encoding="utf-8")
        self.refused(str(f))

    def test_inside_a_folder_holding_an_index(self):
        state = os.path.join(self.home, "elsewhere", "state")
        os.makedirs(state)
        open(os.path.join(state, "index.db"), "w").close()
        self.refused(os.path.join(state, "th"))
        self.refused(os.path.join(state, "deeper", "th"))

    def test_a_long_socket_path(self):
        self.refused(str(self.tmp / ("x" * 120)))
        ok = self.tmp / "th"
        self.assertEqual(B.check_test_home(str(ok), self.home), os.path.realpath(str(ok)))

    def test_state_and_lock(self):
        th = os.path.realpath(str(self.tmp / "th"))
        os.makedirs(th)
        with self.assertRaises(B.Refused):
            B.check_state(os.path.join(self.home, ".hayfind"), th)
        with self.assertRaises(B.Refused):
            B.check_state(th, th)
        self.assertEqual(B.check_state(os.path.join(th, ".hayfind-b2"), th), os.path.join(th, ".hayfind-b2"))
        self.assertIsNone(B.check_lock_dir(None, th, False))
        live = os.path.join(self.home, ".hayfind", "run")
        with self.assertRaises(B.Refused):
            B.check_lock_dir(live, th, False)
        with self.assertRaises(B.Refused):
            B.check_lock_dir("run", th, True)
        self.assertEqual(B.check_lock_dir(live, th, True), live)
        self.assertEqual(B.check_lock_dir(os.path.join(th, "lock"), th, False), os.path.join(th, "lock"))

    def test_the_command_line_refuses_the_account_home_before_writing(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            code = B.main(["run", "--data", str(self.tmp / "nodata"), "--test-home", B.account_home(), "--tier",
                           "small", "--label", "x", "--out", str(self.tmp / "out"), "--fake-models", "--hayfind-src",
                           str(self.tmp), "--venv-python", "/usr/bin/false"])
        self.assertEqual(code, 3)
        self.assertIn("refused", err.getvalue())
        self.assertFalse((self.tmp / "out").exists())

    def test_the_command_line_wants_one_kind_of_run(self):
        with contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit) as cm:
                B.main(["run", "--data", "d", "--test-home", str(self.tmp / "t"), "--tier", "small", "--label", "x",
                        "--out", str(self.tmp / "o")])
        self.assertEqual(cm.exception.code, 2)


@needs_script
class TestParsing(Temp):
    ANSWER = {"ok": True, "mode_used": "full", "timings": {"load_ms": 5, "total_ms": 12},
              "results": [{"rank": 1, "path": "11.txt", "score_rr": 0.4}, {"rank": 2, "path": "/x/corpus/22.txt"},
                          {"rank": 3, "path": "notes/a.md"}, {"rank": 4, "path": None}]}

    def test_corpus_ids_from_a_search_answer(self):
        ids = [B.corpus_id(r) for r in self.ANSWER["results"]]
        self.assertEqual(ids, ["11", "22", None, None])

    def test_last_json(self):
        self.assertEqual(B._last_json(json.dumps(self.ANSWER, indent=1))["mode_used"], "full")
        self.assertEqual(B._last_json('starting\n{"a": 1}\nnoise\n{"b": 2}\n'), {"b": 2})
        self.assertIsNone(B._last_json("no json here"))

    def test_progress_lines_and_slices(self):
        m = B.PROGRESS.match("f2llm-v2-0.6b: 512/5258 texts %s 1.5 min" % DOT)
        self.assertEqual(m.groups(), ("f2llm-v2-0.6b", "512", "5258", "1.5"))
        self.assertIsNone(B.PROGRESS.match("f2llm-v2-0.6b: 5258 texts to embed (5258 chunks without a vector)"))
        rates = B.slice_rates([{"t_s": 10.0, "done": 512, "total": 1000}, {"t_s": 20.0, "done": 1000, "total": 1000}])
        self.assertEqual([r["texts_per_s"] for r in rates], [51.2, 48.8])

    def test_pmset_therm(self):
        self.assertEqual(B.parse_pmset_therm("Note: No thermal warning level has been recorded\n"), "nominal")
        self.assertEqual(B.parse_pmset_therm("Thermal Warning Level = 0\nCPU_Speed_Limit = 80\n"), "fair")
        self.assertEqual(B.parse_pmset_therm("Thermal Warning Level = 5\n"), "serious")
        self.assertEqual(B.parse_pmset_therm("Thermal Warning Level = 110\n"), "critical")
        self.assertEqual(B.parse_pmset_therm(""), "unknown")

    def test_throttling_verdicts(self):
        def build(rates):
            return {"embed": {"slices": [{"texts_per_s": r} for r in rates]}}
        calm = [{"thermal": "nominal", "thermal_state": "nominal"}]
        self.assertEqual(B.throttling([build([10, 10])], calm)["verdict"], "not seen")
        self.assertEqual(B.throttling([build([10, 10]), build([9.9, 10])], calm)["verdict"], "not seen")
        slow = B.throttling([build([10, 10, 10]), build([8, 8, 8])], calm)
        self.assertEqual(slow["verdict"], "throttled")
        self.assertEqual(slow["slice_ratio_last_vs_first"], 1.25)
        hot = B.throttling([build([10])], [{"thermal": "serious"}])
        self.assertEqual(hot["verdict"], "throttled")

    def test_du_kib(self):
        (self.tmp / "a").write_bytes(b"x" * 10000)
        os.symlink(str(self.tmp / "a"), str(self.tmp / "l"))
        self.assertGreaterEqual(B.du_kib(self.tmp / "a"), 9)
        self.assertLess(B.du_kib(self.tmp / "l"), B.du_kib(self.tmp / "a"))    # the link's own blocks only
        self.assertGreaterEqual(B.du_kib(self.tmp / "l", follow=True), 9)
        self.assertEqual(B.du_kib(self.tmp / "missing"), 0)

    def test_footprint_of_this_process(self):
        cur, peak = B.footprint_mb(os.getpid())
        self.assertGreater(cur, 0)
        self.assertGreaterEqual(peak, cur)
        self.assertEqual(B.footprint_mb(2 ** 30), (None, None))


@needs_script
class TestResult(Temp):
    def test_the_result_names_no_path_or_account(self):
        home = B.account_home()
        self.assertTrue(B.private_strings('{"a": "%s/x"}' % home, [home]))
        self.assertTrue(B.private_strings('{"a": "/Users/example/x"}', []))
        self.assertEqual(B.private_strings('{"a": "11.txt", "b": "Apple M1"}', [home, "/tmp/th"]), [])
        with self.assertRaises(B.CheckFailed):
            B.write_result(self.tmp / "r.json", {"x": str(self.tmp / "th")}, [str(self.tmp / "th")])
        self.assertFalse((self.tmp / "r.json").exists())
        B.write_result(self.tmp / "r.json", {"x": 1}, [str(self.tmp / "th")])
        self.assertEqual(json.loads((self.tmp / "r.json").read_text(encoding="utf-8")), {"x": 1})

    def test_answers_round_trip_and_score(self):
        d = write_data(self.tmp / "data")
        B.write_answers(self.tmp / "answers-full.jsonl", {"2": ["22", "11"], "1": ["33", "11"]})
        lines = (self.tmp / "answers-full.jsonl").read_text(encoding="utf-8").splitlines()
        self.assertEqual(json.loads(lines[0]), {"qid": "1", "ranked": ["33", "11"]})
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(B.main(["score", "--data", str(d), str(self.tmp / "answers-full.jsonl")]), 0)
        q = json.loads(out.getvalue())["quality"]
        self.assertEqual(q["recall@10"], 1.0)
        self.assertEqual(q["ndcg@10"], round((1 / math.log2(3) + 1.0) / 2, 4))

    def test_table(self):
        r = {"run": "x-t1", "fake_models": True, "machine": {"chip": "Apple M1", "memory_gib": 16},
             "profile": {"embedder": "f2llm-v2-0.6b", "reranker": None},
             "builds": [{"collect": {"wall_s": 30},
                         "embed": {"run_s": 90, "docs_per_s": 57.6, "peak_footprint_mb": 2048},
                         "index_kib_per_10k": 102400}],
             "search": {"full": {"quality": {"ndcg@10": 0.7123, "recall@10": 0.8}, "server_peak_mb": 3072,
                                 "cold": {"client_ms": 5400}, "warm": {"client_ms": {"p50": 140.0}}}}}
        t = B.table([r])
        row = t.splitlines()[2]
        for want in ("x-t1", "Apple M1, 16 GB", "f2llm-v2-0.6b", "0.712", "0.800", "2.0 min", "57.6", "3.0 GiB",
                     "100 MiB", "5.40 s", "0.14 s"):
            self.assertIn(want, row)
        self.assertIn("Fake models", t)

    def test_the_tables_run_mac_and_model_cells_are_plain_text(self):
        r = {"run": "x_t1 [a link](https://example.com)", "fake_models": False,
             "machine": {"chip": "[a link](https://example.com) <b>M1</b>", "memory_gib": "16 <i>GB</i>"},
             "profile": {"embedder": "<b>f2llm</b> [a link](https://example.com)", "reranker": "www.example.com|x"},
             "builds": [{"collect": {"wall_s": 30}, "embed": {"run_s": 90, "docs_per_s": 57.6}}],
             "search": {"full": {"quality": {"ndcg@10": 0.7123, "recall@10": 0.8}}}}
        row = B.table([r]).splitlines()[2]
        self.assertEqual(row, r"| x\_t1 \[a link\](https\://example.com) | "
                              r"\[a link\](https\://example.com) \<b\>M1\</b\>, 16 \<i\>GB\</i\> GB | "
                              r"\<b\>f2llm\</b\> \[a link\](https\://example.com) + www\.example.com x "
                              "| 0.712 | 0.800 | 2.0 min | 57.6 | - | - | - | - |")
        plain = {"run": "x-t1", "machine": {"chip": "Apple M5 Pro", "memory_gib": 64},
                 "profile": {"embedder": "nemotron3-8b", "reranker": "nemotron35-rerank-8b"}}
        self.assertEqual(B.table([plain]).splitlines()[2], "| x-t1 | Apple M5 Pro, 64 GB | nemotron3-8b + "
                                                           "nemotron35-rerank-8b | - | - | - | - | - | - | - | - |")


def scanner():
    """The program collect looks for secrets with here: Betterleaks, else gitleaks, else None."""
    path = os.pathsep.join([os.environ.get("PATH", ""), "/opt/homebrew/bin", "/usr/local/bin"])
    return shutil.which("betterleaks", path=path) or shutil.which("gitleaks", path=path)


@needs_script
@unittest.skipUnless(scanner(), "collect needs Betterleaks or gitleaks")
class TestCollectWithFakeModels(Temp):
    """The run's collect step through the real command line, HAYFIND_FAKE_MODELS=1, on the stand-in corpus."""

    def runner(self, th):
        a = SimpleNamespace(test_home=str(th), out=str(self.tmp / "out"), gpu_lock_dir=None, share_gpu_lock=False,
                            sandbox=False, sandbox_rules=None, fake_models=True, hayfind_src=str(PKG.parent),
                            venv_python="/usr/bin/false", tier="small", label="t", idle_wait=0.0, dry_run=False)
        return B.Runner(a)

    def test_collect_counts_the_stand_in_corpus(self):
        d = write_data(self.tmp / "data")
        r = self.runner(self.tmp / "th")
        r.make_home()
        B.prepare(d, os.path.join(r.th, "corpus"))
        r.make_state(r.state)
        B.write_profile(r.th, r.profile())
        r.docs = 3
        c = r.collect(r.state)
        self.assertEqual(c["docs_changed"], 3)
        self.assertGreaterEqual(c["chunks"], 3)
        self.assertGreater(c["max_rss_mb"], 0)
        self.assertTrue((Path(r.state) / "index.db").exists())
        sizes = B.index_sizes(r.state)
        self.assertGreater(sizes["index_db"], 0)
        log = sorted((self.tmp / "out" / "logs").glob("*-collect.log"))
        self.assertEqual(len(log), 1)
        self.assertNotIn("HAYFIND_PROFILE", log[0].read_text(encoding="utf-8"))
        r2 = self.runner(self.tmp / "th")                      # its own marker: the same test home again
        r2.docs = 4
        with self.assertRaises(B.CheckFailed):                 # collect now changes nothing, not 4
            r2.collect(r2.state)

    def run_main(self, out):
        err = io.StringIO()
        with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
            code = B.main(["run", "--data", str(write_data(self.tmp / "data")), "--test-home", str(self.tmp / "th"),
                           "--tier", "small", "--label", "t", "--out", str(out), "--fake-models", "--hayfind-src",
                           str(PKG.parent), "--venv-python", "/usr/bin/false", "--no-sandbox", "--accept-other-data",
                           "--idle-wait", "0"])
        return code, err.getvalue()

    def test_a_failed_run_keeps_what_it_measured(self):
        out = self.tmp / "out"
        code, err = self.run_main(out)                  # embed can't start: its venv Python is /usr/bin/false
        self.assertEqual(code, 1)
        self.assertIn("embed exited", err)
        self.assertFalse((out / "result.json").exists())
        failed = json.loads((out / "result-failed.json").read_text(encoding="utf-8"))
        self.assertIn("embed exited", failed["failed"])
        self.assertEqual(failed["install"], {"measured": None, "reported": None, "sizes_kib": None})
        self.assertNotIn(str(self.tmp), json.dumps(failed))

    def test_the_result_says_which_scanner_collect_ran(self):
        self.run_main(self.tmp / "out")
        failed = json.loads((self.tmp / "out" / "result-failed.json").read_text(encoding="utf-8"))
        name = os.path.basename(scanner())
        self.assertRegex(failed["tools"]["scanner"], r"^%s [0-9]+\.[0-9]+" % name)
        prof = json.loads((self.tmp / "th" / ".config" / "hayfind" / "profile.json").read_text(encoding="utf-8"))
        self.assertEqual(prof["tools"][name], scanner())

    def test_a_hayfind_before_betterleaks_is_said_to_run_gitleaks(self):
        r = self.runner(self.tmp / "th")
        r.scanners = lambda: {"betterleaks": "/bin/echo", "gitleaks": "/bin/echo"}
        self.assertEqual(r.scanner_said(), "betterleaks version")
        r.a.hayfind_src = str(self.tmp / "src")         # the installed package, as 0.1.7 has it: no scanner.py
        (self.tmp / "src" / "hayfind").mkdir(parents=True)
        self.assertEqual(r.scanner_said(), "gitleaks version")
        r.scanners = lambda: {"betterleaks": "/bin/echo"}
        self.assertIsNone(r.scanner_said())

    def test_a_used_out_folder_is_refused(self):
        out = self.tmp / "out"
        out.mkdir()
        (out / "result.json").write_text("{}", encoding="utf-8")
        code, err = self.run_main(out)
        self.assertEqual(code, 3)
        self.assertFalse((self.tmp / "th").exists())

    def test_the_environment_names_only_the_test_home(self):
        r = self.runner(self.tmp / "th")
        e = r.env()
        self.assertEqual(e["HOME"], r.th)
        self.assertNotIn("HAYFIND_HOME", e)
        self.assertNotIn("HAYFIND_PROFILE", e)
        self.assertEqual(e["HAYFIND_FAKE_MODELS"], "1")
        e2 = r.env(os.path.join(r.th, ".hayfind-b2"))
        self.assertEqual(e2["HAYFIND_HOME"], os.path.join(r.th, ".hayfind-b2"))
        with self.assertRaises(B.Refused):
            r.env("/tmp/elsewhere")


@needs_script
class TestWheelPath(Temp):
    """run's --wheel goes to uv tool install, which runs inside the test home, so the runner makes a relative path
    absolute first, against the folder the script runs in; an absolute one stays as it was given."""

    def runner(self, wheel):
        a = SimpleNamespace(test_home=str(self.tmp / "th"), out=str(self.tmp / "out"), gpu_lock_dir=None,
                            share_gpu_lock=False, sandbox=False, sandbox_rules=None, fake_models=False, wheel=wheel,
                            tier="small", label="t", idle_wait=0.0, dry_run=False)
        here = os.getcwd()
        self.addCleanup(os.chdir, here)
        os.chdir(str(self.tmp))
        return B.Runner(a)

    def test_a_relative_wheel_is_made_absolute(self):
        r = self.runner(os.path.join("dist", "hayfind-0.0.0-py3-none-any.whl"))
        self.assertTrue(os.path.isabs(r.a.wheel))
        self.assertEqual(r.a.wheel, os.path.join(os.getcwd(), "dist", "hayfind-0.0.0-py3-none-any.whl"))
        self.assertEqual(os.path.realpath(os.path.dirname(r.a.wheel)), os.path.realpath(str(self.tmp / "dist")))

    def test_an_absolute_wheel_stays_as_given(self):
        w = str(self.tmp / "w" / "hayfind-0.0.0-py3-none-any.whl")
        self.assertEqual(self.runner(w).a.wheel, w)

    def test_no_wheel_stays_none(self):
        self.assertIsNone(self.runner(None).a.wheel)



@needs_script
class TestFused(unittest.TestCase):
    """The fused list of a run: each query's fast list and exact list, each its first K documents, a document once,
    fused by fuse (the table every benchmark script's fuse shares is tests/test_s_bench_fused.py's)."""

    def test_fuse_by_hand(self):
        self.assertEqual(B.fuse(["a", "b", "c"], ["c", "a"]), ["a", "c", "b"])
        self.assertEqual(B.fuse(["b", "a"], ["a", "b"]), ["b", "a"])               # a tie: the better fast rank
        self.assertEqual(B.fuse([], ["c", "b"]), ["c", "b"])
        self.assertEqual(B.fuse([], []), [])
        self.assertEqual(B.RRF_K, 60)

    def test_each_list_its_first_k_and_a_document_once(self):
        fast = {"1": ["d%02d" % i for i in range(1, 61)], "2": ["x", "x", "y"]}
        exact = {"1": ["e01", "d55"], "3": ["z"]}
        got = B.fused_rankings(fast, exact, ["1", "2", "3", "4"])
        self.assertEqual(sorted(got), ["1", "2", "3", "4"])
        self.assertEqual(got["1"], B.fuse(fast["1"][:B.K], exact["1"]))
        # d55 is the exact list's second, and its fast rank (55) falls outside the fast list's top 50: one share
        self.assertEqual(got["1"][:4], ["d01", "e01", "d02", "d55"])
        self.assertEqual(len(got["1"]), 52)                   # the fast top 50, e01 and d55
        self.assertNotIn("d51", got["1"])
        self.assertIn("e01", got["1"])
        self.assertEqual(got["2"], ["x", "y"])
        self.assertEqual(got["3"], ["z"])
        self.assertEqual(got["4"], [])
        self.assertEqual(fast["2"], ["x", "x", "y"])          # the lists given stay as they were

    def test_the_result_block(self):
        qrels = {"1": {"a"}, "2": {"b"}}
        rankings = {"1": ["x", "a"], "2": ["b"], "9": ["a"]}
        got = B.fused_result("full", rankings, qrels)
        self.assertEqual(sorted(got), ["of", "per_query", "quality"])
        self.assertEqual(got["of"], "full")
        self.assertEqual(got["quality"], B.score_rankings(rankings, qrels)[0])
        self.assertEqual(got["quality"]["mrr@10"], 0.75)
        self.assertEqual([r["qid"] for r in got["per_query"]], ["1", "2"])
        self.assertEqual(got["per_query"][0], {"qid": "1", "ndcg@10": round(1 / math.log2(3), 4), "recall@10": 1.0,
                                               "recall@50": 1.0, "mrr@10": 0.5})


# A stand-in for hayfind's command line, for the run's tests: run starts /usr/bin/python3 -I -B on the libexec file
# of --hayfind-src, so a folder holding this as hayfind/libexec/hayfind (and an __init__.py with a version) stands
# in for hayfind. collect counts the corpus; a search by meaning gives every document in an order of the query's own;
# an exact search the documents holding a word of the query, the most such words first; the rest do nothing. Each
# call is appended to stand-in-calls.jsonl in the test home. answer() is also called in this process.
STAND_IN = r"""import hashlib, json, os, sys


def answer(args, home):
    corpus = os.path.join(home, "corpus")
    if args[:1] == ["collect"]:
        n = len([x for x in os.listdir(corpus) if x.endswith(".txt")])
        return 0, json.dumps({"docs_changed": n, "chunks_added": n})
    if args[:2] == ["server", "status"]:
        return 0, json.dumps({"server": {"pid": None}})
    if args[:1] != ["search"]:
        return 0, ""
    query = args[args.index("--") + 1]
    words = set(query.lower().split())
    docs = sorted(x[:-4] for x in os.listdir(corpus) if x.endswith(".txt"))
    with open(os.path.join(home, ".config", "hayfind", "profile.json"), encoding="utf-8") as f:
        reranker = json.load(f)["models"]["reranker"]
    if "--exact" in args:
        text = {}
        for d in docs:
            with open(os.path.join(corpus, d + ".txt"), encoding="utf-8") as f:
                text[d] = set(f.read().lower().replace(".", " ").split())
        hits = sorted((d for d in docs if words & text[d]), key=lambda d: (-len(words & text[d]), d))
        mode = "exact"
    else:
        hits = sorted(docs, key=lambda d: hashlib.sha256((query + "/" + d).encode("utf-8")).hexdigest())
        mode = "full" if reranker and "--fast" not in args else "fast"
    k = int(args[args.index("-k") + 1])
    results = [{"rank": i, "path": os.path.join(corpus, d + ".txt")} for i, d in enumerate(hits[:k], 1)]
    for r in results:
        if mode == "full":
            r["score_rr"] = 0.5
    return (0 if results else 1), json.dumps({"ok": True, "mode_used": mode, "timings": {"total_ms": 1.0},
                                              "results": results})


if __name__ == "__main__":
    home = os.environ["HOME"]
    with open(os.path.join(home, "stand-in-calls.jsonl"), "a", encoding="utf-8") as f:
        f.write(json.dumps(sys.argv[1:]) + "\n")
    rc, out = answer(sys.argv[1:], home)
    print(out)
    sys.exit(rc)
"""
ANSWER = {"__name__": "stand_in"}
exec(compile(STAND_IN, "<stand-in>", "exec"), ANSWER)

# 300 judged queries over twelve abstracts, as many as SciFact's test set: query n names two of the abstracts' words,
# and the first names the one abstract judged for it.
WORDS = ["heron", "copper", "tram", "lemon", "kettle", "harbour", "violin", "maple", "glacier", "pepper", "lantern",
         "meadow"]
CORPUS_12 = [{"_id": str(101 + i), "title": "", "text": "A short note on the %s." % w} for i, w in enumerate(WORDS)]
QUERIES_300 = [{"_id": str(n), "text": "%s %s" % (WORDS[n % 12], WORDS[(5 * n + 1) % 12])} for n in range(1, 301)]
QRELS_300 = ("query-id\tcorpus-id\tscore\n" + "".join("%d\t%d\t1\n" % (n, 101 + n % 12)
                                                      for n in range(1, 301))).encode("utf-8")
QUALITY = ["mrr@10", "ndcg@10", "recall@10", "recall@50"]


def stand_in_src(folder):
    """A folder that stands in for --hayfind-src: hayfind/libexec/hayfind is STAND_IN."""
    lib = Path(folder) / "hayfind" / "libexec"
    lib.mkdir(parents=True, exist_ok=True)
    (lib / "hayfind").write_text(STAND_IN, encoding="utf-8")
    (lib.parent / "__init__.py").write_text('__version__ = "0.0.0"\n', encoding="utf-8")
    return str(folder)


class InProcess(object):
    """A Runner whose commands the stand-in answers in this process (300 searches a phase in no time): every
    command's arguments, after the stand-in's own path, recorded in order."""

    def call(self, argv, name, env=None, timeout=None, on_line=None):
        args = [str(x) for x in argv[4:]]
        self.calls.append(args)
        pr = B.Proc()
        pr.rc, pr.out = ANSWER["answer"](args, (env or self.env())["HOME"])
        pr.wall_s, pr.max_rss_mb = 0.001, 1.0
        return pr


def run_args(tmp, data, tier, embedder=None, label="t"):
    return SimpleNamespace(data=str(data), test_home=str(tmp / ("th-" + label)), tier=tier, embedder=embedder,
                           label=label, out=str(tmp / ("out-" + label)), wheel=None, fake_models=True,
                           hayfind_src=stand_in_src(tmp / ("src-" + label)), venv_python="/usr/bin/false",
                           gpu_lock_dir=None, share_gpu_lock=False, builds=1, keep_builds=False, install_figures=None,
                           sandbox=False, sandbox_rules=None, accept_other_data=True, idle_wait=0.0, dry_run=False)


@needs_script
class TestTheExactPhaseAndTheFusedList(unittest.TestCase):
    """Whole runs with the stand-in: 300 queries on tier 1 with voyage-4-nano in place of its default, answered in
    this process, and three queries on tier 3 (a reranker, so a fast phase too)."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="bf-", dir="/tmp"))
        cls.addClassCleanup(shutil.rmtree, str(cls.tmp), True)      # whether or not the runs below succeed
        cls.runners = {}
        for label, tier, embedder, data in (
                ("small", "small", "voyage-4-nano", write_data(cls.tmp / "data-300", CORPUS_12, QUERIES_300,
                                                               QRELS_300)),
                ("large", "large", None, write_data(cls.tmp / "data-3"))):
            r = type("Run", (InProcess, B.Runner), {})(run_args(cls.tmp, data, tier, embedder, label))
            r.calls = []
            with contextlib.redirect_stderr(io.StringIO()):
                r.result = r.run()
            cls.runners[label] = r

    def out(self, label, name):
        return Path(self.runners[label].a.out) / name

    def test_the_profile_names_the_embedder_given(self):
        r = self.runners["small"]
        prof = json.loads((Path(r.th) / ".config" / "hayfind" / "profile.json").read_text(encoding="utf-8"))
        self.assertEqual(prof["models"], {"embedder": "voyage-4-nano", "reranker": None})
        self.assertEqual(r.result["profile"]["embedder"], "voyage-4-nano")
        self.assertEqual(r.result["profile"]["tier"], "small")
        self.assertEqual(self.runners["large"].result["profile"]["embedder"], "nemotron3-8b")

    def test_the_exact_phase_searches_every_query_once(self):
        r = self.runners["small"]
        searches = [c for c in r.calls if c[:1] == ["search"]]
        exact = [c for c in searches if "--exact" in c]
        self.assertEqual(len(exact), 300)
        self.assertEqual({tuple(c[:7]) for c in exact},
                         {("search", "--json", "--no-log", "-k", "50", "--exact", "--")})
        self.assertEqual(sorted(c[7] for c in exact), sorted(q["text"] for q in QUERIES_300))
        self.assertEqual(len(searches), 600)                  # the full phase's 300, then the exact phase's
        self.assertEqual(searches[300:], exact)
        before = r.calls[:r.calls.index(exact[0])]
        self.assertEqual(before[-2:], [["server", "status"], ["server", "stop"]])     # cold, and no GPU wait
        self.assertEqual([c for c in r.calls[r.calls.index(searches[299]):] if c[:1] == ["gpu"]], [])
        phase = r.result["search"]["exact"]
        self.assertEqual((phase["mode"], phase["queries"], phase["modes_used"]), ("exact", 300, {"exact": 300}))
        lines = self.out("small", "answers-exact.jsonl").read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(lines), 300)
        first = json.loads(lines[0])
        self.assertEqual(first, {"qid": "1", "ranked": ["102", "107"]})   # copper and violin: one word each

    def test_the_phases_in_order(self):
        self.assertEqual(sorted(self.runners["small"].result["search"]), ["exact", "full"])
        self.assertEqual(sorted(self.runners["large"].result["search"]), ["exact", "fast", "full"])
        modes = [[x for x in c if x in ("--fast", "--exact")] for c in self.runners["large"].calls
                 if c[:1] == ["search"]]
        self.assertEqual(modes, [[], [], ["--fast"], ["--fast"], ["--exact"], ["--exact"]])
        for label in ("small", "large"):
            for phase in self.runners[label].result["search"]:
                self.assertTrue(self.out(label, "answers-%s.jsonl" % phase).is_file(), (label, phase))

    def test_the_fused_list_follows_fuse(self):
        for label, of in (("small", "full"), ("large", "fast")):
            with self.subTest(run=label):
                r = self.runners[label]
                fast = B.read_answers(self.out(label, "answers-%s.jsonl" % of))
                exact = B.read_answers(self.out(label, "answers-exact.jsonl"))
                fused = B.read_answers(self.out(label, "answers-fused.jsonl"))
                self.assertEqual(sorted(fused), sorted(fast))
                for qid in fused:
                    self.assertEqual(fused[qid], B.fuse(fast[qid][:50], exact.get(qid, [])[:50]), qid)
                _c, _q, qrels, _m = B.load_data(r.a.data)
                self.assertEqual(r.result["fused"], B.fused_result(of, fused, qrels))
                self.assertEqual(r.result["fused"]["of"], of)
        some = B.read_answers(self.out("small", "answers-fused.jsonl"))["1"]
        self.assertEqual(sorted(some[:2]), ["102", "107"])    # in both lists: above every document in one only
        self.assertEqual(len(some), 12)

    def test_the_fused_list_sits_beside_the_search(self):
        for r in self.runners.values():
            self.assertIn("fused", r.result)
            self.assertNotIn("fused", r.result["search"])
            self.assertEqual(sorted(r.result["fused"]), ["of", "per_query", "quality"])
            self.assertEqual(sorted(r.result["fused"]["per_query"][0]), sorted(["qid"] + QUALITY))
        written = json.loads(self.out("small", "result.json").read_text(encoding="utf-8"))
        self.assertEqual(written["fused"], self.runners["small"].result["fused"])
        self.assertEqual(len(written["fused"]["per_query"]), 300)
        self.assertEqual(written["version"], 2)

    def test_every_phase_and_the_fused_list_have_mrr_at_10(self):
        for label, r in self.runners.items():
            blocks = dict(r.result["search"], fused=r.result["fused"])
            for name, block in blocks.items():
                with self.subTest(run=label, block=name):
                    self.assertEqual(sorted(block["quality"]), QUALITY)
                    for row in block["per_query"]:
                        self.assertIn("mrr@10", row)
                        self.assertGreaterEqual(row["mrr@10"], 0.0)
                        self.assertLessEqual(row["mrr@10"], 1.0)
        exact = self.runners["small"].result["search"]["exact"]["quality"]
        # the judged abstract and the other word's, in id order: first when its word comes first among the twelve
        by_hand = sum(1.0 if n % 12 < (5 * n + 1) % 12 else 0.5 for n in range(1, 301)) / 300
        self.assertEqual((exact["mrr@10"], exact["recall@10"]), (round(by_hand, 4), 1.0))

    def test_what_a_run_writes_passes_the_sets_check(self):
        for label, r in self.runners.items():
            with self.subTest(run=label):
                result = B.dates_only(json.loads(json.dumps(r.result)))
                self.assertEqual(B.set_private_strings(result, str(self.tmp), []), [])

    def test_score_reads_the_fused_answers(self):
        for label in ("small", "large"):
            r = self.runners[label]
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(B.main(["score", "--data", r.a.data, str(self.out(label, "answers-fused.jsonl")),
                                         str(self.out(label, "answers-exact.jsonl"))]), 0)
            got = [json.loads(ln) for ln in out.getvalue().splitlines()]
            self.assertEqual(got, [{"answers": "answers-fused.jsonl", "quality": r.result["fused"]["quality"]},
                                   {"answers": "answers-exact.jsonl",
                                    "quality": r.result["search"]["exact"]["quality"]}])


@needs_script
class TestTheClassFolderGoesWhenARunFails(unittest.TestCase):
    """The whole runs' class above, its first run made to raise: its folder in /tmp is removed all the same."""

    def test_a_run_that_raises_leaves_no_folder_behind(self):
        made, real_mkdtemp = [], tempfile.mkdtemp

        def mkdtemp(*a, **k):
            made.append(real_mkdtemp(*a, **k))
            return made[-1]

        def run(self):
            raise RuntimeError("an invented failure partway through a run")

        self.addCleanup(lambda: [shutil.rmtree(p, ignore_errors=True) for p in made])
        result = unittest.TestResult()
        suite = unittest.TestSuite([TestTheExactPhaseAndTheFusedList("test_the_profile_names_the_embedder_given")])
        with mock.patch.object(tempfile, "mkdtemp", mkdtemp), mock.patch.object(B.Runner, "run", run):
            suite.run(result)
        self.assertEqual(result.testsRun, 0)
        self.assertEqual(len(result.errors), 1)
        self.assertIn("an invented failure partway through a run", result.errors[0][1])
        folders = [p for p in made if os.path.basename(p).startswith("bf-")]
        self.assertEqual(len(folders), 1, made)
        self.assertFalse(os.path.exists(folders[0]), "the class's folder stayed in /tmp after a run raised")


class HeldDuringExact(InProcess):
    """InProcess, with the GPU lock held by another process all through the exact phase: hayfind's `gpu wait-free`
    gives up (exit 1) then. Every command is recorded with the phase it ran in."""

    def call(self, argv, name, env=None, timeout=None, on_line=None):
        args = [str(x) for x in argv[4:]]
        self.phased.append((self.phase, args))
        if args[:2] == ["gpu", "wait-free"] and self.phase == "search-exact":
            self.calls.append(args)
            pr = B.Proc()
            pr.rc, pr.wall_s, pr.max_rss_mb = 1, 0.001, 1.0
            return pr
        return InProcess.call(self, argv, name, env, timeout, on_line)


@needs_script
class TestTheExactPhaseTakesNoGpuLock(Temp):
    """hayfind's exact search takes no GPU lock and loads no model, so the exact phase never waits for the lock: a
    lock another process holds through it doesn't fail the run. The phases that search by meaning still wait."""

    def test_a_lock_held_through_the_exact_phase(self):
        for tier in ("small", "large"):
            with self.subTest(tier=tier):
                r = type("Run", (HeldDuringExact, B.Runner), {})(
                    run_args(self.tmp, write_data(self.tmp / ("data-" + tier)), tier, label=tier))
                r.calls, r.phased = [], []
                with contextlib.redirect_stderr(io.StringIO()):
                    result = r.run()
                self.assertNotIn("failed", result)
                self.assertTrue((Path(r.a.out) / "result.json").is_file())
                self.assertFalse((Path(r.a.out) / "result-failed.json").exists())
                self.assertEqual((result["search"]["exact"]["queries"], result["search"]["exact"]["busy_retries"]),
                                 (2, 0))
                self.assertIn("fused", result)
                waits = [p for p, args in r.phased if args[:2] == ["gpu", "wait-free"]]
                self.assertNotIn("search-exact", waits)
                by_meaning = ["search-full", "search-fast"] if tier == "large" else ["search-full"]
                self.assertEqual([p for p in waits if p.startswith("search-")], by_meaning)
                exact = [args for p, args in r.phased if p == "search-exact"]
                self.assertEqual([a for a in exact if a[:1] == ["gpu"]], [])
                self.assertEqual(len([a for a in exact if a[:1] == ["search"]]), 2)


@needs_script
class TestEmbedderOnTheCommandLine(Temp):
    """run --embedder through the command line and the stand-in started as a process: the profile names the embedder
    given, and an embedder the tier doesn't offer is refused (exit 2) before anything is written."""

    def argv(self, tier, embedder, data=None):
        out = ["run", "--data", str(data or self.tmp / "data"), "--test-home", str(self.tmp / "th"), "--tier", tier,
               "--label", "t", "--out", str(self.tmp / "out"), "--fake-models", "--hayfind-src",
               stand_in_src(self.tmp / "src"), "--venv-python", "/usr/bin/false", "--no-sandbox",
               "--accept-other-data", "--idle-wait", "0"]
        return out + (["--embedder", embedder] if embedder else [])

    def test_a_run_with_voyage(self):
        d = write_data(self.tmp / "data")
        err = io.StringIO()
        with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
            code = B.main(self.argv("small", "voyage-4-nano", d))
        self.assertEqual(code, 0, err.getvalue())
        prof = json.loads((self.tmp / "th" / ".config" / "hayfind" / "profile.json").read_text(encoding="utf-8"))
        self.assertEqual(prof["models"]["embedder"], "voyage-4-nano")
        r = json.loads((self.tmp / "out" / "result.json").read_text(encoding="utf-8"))
        self.assertEqual((r["version"], r["profile"]["embedder"]), (2, "voyage-4-nano"))
        self.assertEqual(sorted(r["search"]), ["exact", "full"])
        self.assertEqual(r["fused"]["of"], "full")
        calls = [json.loads(ln) for ln in (self.tmp / "th" / "stand-in-calls.jsonl").read_text(
            encoding="utf-8").splitlines()]
        exact = [c for c in calls if c[:1] == ["search"] and "--exact" in c]
        self.assertEqual([c[:6] for c in exact], [["search", "--json", "--no-log", "-k", "50", "--exact"]] * 2)
        for name in ("answers-full.jsonl", "answers-exact.jsonl", "answers-fused.jsonl"):
            self.assertEqual(len((self.tmp / "out" / name).read_text(encoding="utf-8").splitlines()), 2, name)

    def test_an_embedder_the_tier_doesnt_offer_is_refused(self):
        for tier, embedder in (("large", "voyage-4-nano"), ("small", "nemotron3-8b"), ("medium", "voyage-4-nano"),
                               ("small", "no-such-model")):
            with self.subTest(tier=tier, embedder=embedder):
                err = io.StringIO()
                with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
                    with self.assertRaises(SystemExit) as cm:
                        B.main(self.argv(tier, embedder))
                self.assertEqual(cm.exception.code, 2)
                self.assertIn("--embedder", err.getvalue())
                for offered in B.tier_embedders(tier):
                    self.assertIn(offered, err.getvalue())
                self.assertFalse((self.tmp / "th").exists())
                self.assertFalse((self.tmp / "out").exists())

    def test_the_tiers_own_embedder_and_its_options_pass(self):
        # past the embedder's check, the run stops at the test home: a folder this script didn't make (exit 3)
        busy = self.tmp / "busy"
        busy.mkdir()
        (busy / "note.txt").write_text("x", encoding="utf-8")
        for tier in sorted(B.TIERS):
            for embedder in B.tier_embedders(tier):
                with self.subTest(tier=tier, embedder=embedder):
                    argv = self.argv(tier, embedder)
                    argv[argv.index("--test-home") + 1] = str(busy)
                    err = io.StringIO()
                    with contextlib.redirect_stderr(err):
                        self.assertEqual(B.main(argv), 3)
                    self.assertIn("isn't empty", err.getvalue())
                    self.assertEqual([x.name for x in busy.iterdir()], ["note.txt"])


def run_result(label, chip="Apple M1", ndcg=0.7, **over):
    """A finished real-model run's result, as run writes one (the fields the table reads, and per-query rows)."""
    r = {"contract": "hayfind-bench-scifact", "version": 2, "run": label, "fake_models": False,
         "started_utc": "2026-11-24T10:00:00Z", "ended_utc": "2026-11-24T11:00:00Z", "wall_s": 3600.0,
         "machine": {"model": "Mac15,3", "chip": chip, "memory_gib": 16, "macos": "27.2", "macos_build": "27C5",
                     "arch": "arm64"},
         "hayfind": {"wheel_sha256": "e" * 64, "version": "0.0.0"},
         "dataset": {"repos": ["BeIR/scifact", "BeIR/scifact-qrels"], "hashes_match": "match",
                     "counts": {"documents": 5183, "queries": 1109, "judgements": 339, "test_queries": 300}},
         "profile": {"tier": "small", "embedder": "f2llm-v2-0.6b", "reranker": None, "gpu_lock": "the test home's own"},
         "install": {"measured": None, "reported": None, "sizes_kib": None},
         "builds": [{"n": 1, "collect": {"wall_s": 30}, "index_kib_per_10k": 102400,
                     "embed": {"run_s": 90, "docs_per_s": 57.6, "peak_footprint_mb": 2048}}],
         "search": {"full": {"mode": "full", "queries": 300, "quality": {"ndcg@10": ndcg, "recall@10": 0.8},
                             "server_peak_mb": 3072, "cold": {"client_ms": 5400},
                             "warm": {"client_ms": {"p50": 140.0}},
                             "per_query": [{"qid": "1", "client_ms": 5400.0, "ndcg@10": 1.0, "mode_used": "fast"},
                                           {"qid": "3", "client_ms": 140.0, "ndcg@10": 0.0, "mode_used": "fast"}]}},
         "samples": [{"t_s": 0.0, "phase": "prepare", "thermal": "nominal"}],
         "throttling": {"verdict": "not seen", "why": "no thermal warning, and one build only"},
         "notes": ["tier small has no reranker: a full search is a fast one, so it ran once"]}
    r.update(over)
    return r


@needs_script
class TestCombine(Temp):
    """combine: the one published file of several runs, and table reading it."""

    def setUp(self):
        super().setUp()
        self.home = str(self.tmp / "acct")                    # a stand-in account home
        os.makedirs(self.home)

    def put(self, folder, result):
        d = self.tmp / folder
        d.mkdir()
        (d / "result.json").write_text(json.dumps(result, indent=1, sort_keys=True), encoding="utf-8")
        return str(d / "result.json")

    def three(self):
        return [self.put("out-pro-t1", run_result("pro-t1", chip="Apple M4 Pro", ndcg=0.71)),
                self.put("out-air-t1", run_result("air-t1", chip="Apple M2", ndcg=0.69)),
                self.put("out-pro-full", run_result("pro-full", chip="Apple M4 Pro", ndcg=0.76))]

    def combine(self, paths, names=(), refuse=()):
        return B.combine(paths, self.tmp / "set.json", refuse=refuse, home=self.home, names=list(names))

    def refused(self, result, names=(), refuse=(), says=None):
        with self.assertRaises(B.CheckFailed) as cm:
            self.combine([self.put("out-%d" % len(os.listdir(str(self.tmp))), result)], names, refuse)
        self.assertFalse((self.tmp / "set.json").exists())
        if says:
            self.assertIn(says, str(cm.exception))
        return str(cm.exception)

    def test_one_set_in_label_order_with_sorted_keys(self):
        self.assertEqual(self.combine(self.three()), ["air-t1", "pro-full", "pro-t1"])
        text = (self.tmp / "set.json").read_text(encoding="utf-8")
        doc = json.loads(text)
        self.assertEqual(sorted(doc), ["contract", "runs", "version"])
        self.assertEqual((doc["contract"], doc["version"]), ("hayfind-bench-scifact-set", 1))
        self.assertEqual([r["run"] for r in doc["runs"]], ["air-t1", "pro-full", "pro-t1"])
        # each run as it was, but for its start and end, which keep their dates only
        self.assertEqual(doc["runs"][1], run_result("pro-full", chip="Apple M4 Pro", ndcg=0.76,
                                                    started_utc="2026-11-24", ended_utc="2026-11-24"))
        self.assertEqual(text, json.dumps(doc, ensure_ascii=False, indent=1, sort_keys=True) + "\n")

    def test_a_set_keeps_each_runs_start_and_end_as_dates(self):
        late = run_result("late", started_utc="2026-11-26T23:59:59Z", ended_utc="2026-11-27T00:30:01Z")
        self.combine(self.three() + [self.put("out-late", late)])
        text = (self.tmp / "set.json").read_text(encoding="utf-8")
        runs = json.loads(text)["runs"]
        self.assertEqual(len(runs), 4)
        for r in runs:
            for k in ("started_utc", "ended_utc"):
                self.assertRegex(r[k], r"^\d{4}-\d{2}-\d{2}$", r["run"])
        self.assertEqual([(r["started_utc"], r["ended_utc"]) for r in runs if r["run"] == "late"],
                         [("2026-11-26", "2026-11-27")])
        self.assertIsNone(re.search(r"\d:\d\d", text))           # no clock time anywhere in the set
        self.assertIsNone(B.TIME_OF_DAY.search(text))

    def test_refuses_a_time_of_day(self):
        for i, planted in enumerate([{"timeline_utc": {"setup_end": "09:41:30.25"}},
                                     {"about": "a reinstall, 2026-01-02 09:41 UTC, measured cold"},
                                     {"at": "2026-01-02T09:41:30Z"}, {"at": "09:41 -0500"}, {"at": "09:41+01:00"},
                                     {"at": "09:41 GMT"}]):
            msg = self.refused(run_result("x", install={"measured": None, "reported": planted, "sizes_kib": None}),
                               says="names a time of day")
            self.assertNotIn("09:4", msg, i)                      # never the time itself
        self.refused(run_result("x", notes=["ran 2026-01-02 09:15"]), says="names a time of day")
        self.refused(run_result("x", started_utc="at 09:41:30"), says="names a time of day")   # no date: left as is
        # a duration or a count is no time of day, and a date alone is none either
        ok = run_result("x", notes=["the hub's bar read 12/12 in 00:18", "ratio 3:2", "built 2026-11-26"])
        self.assertEqual(self.combine([self.put("ok", ok)]), ["x"])

    def test_refuses_fake_models(self):
        self.refused(run_result("x", fake_models=True), says="fake models")
        r = run_result("x")
        del r["fake_models"]
        self.refused(r, says="fake models")
        self.refused(run_result("x", fake_models=0), says="fake models")

    def test_refuses_another_contract_or_version(self):
        self.refused(run_result("x", contract="hayfind-bench-other"), says="contract")
        dated = run_result("x", started_utc="2026-11-24", ended_utc="2026-11-24")   # as a set's runs hold them
        self.refused({"contract": "hayfind-bench-scifact-set", "version": 1, "runs": [dated]}, says="contract")
        self.refused([dated], says="not a JSON object")
        self.refused({"contract": "hayfind-bench-scifact-set", "version": 1, "runs": [run_result("x")]},
                     says="time of day")                      # a set's inner runs aren't cut to their dates
        for v in (1, 3, 0, "2", 2.0, True, None):          # version 1 is the script before the exact phase
            self.refused(run_result("x", version=v), says="version")

    def test_refuses_failed_and_dry_runs_and_bad_labels(self):
        self.refused(run_result("x", failed="CheckFailed: embed exited 1"), says="failed")
        self.refused(run_result("x", dry_run=True), says="dry run")
        self.refused(run_result(""), says="no run label")
        self.refused(run_result(None), says="no run label")
        paths = [self.put("a", run_result("same")), self.put("b", run_result("same"))]
        with self.assertRaises(B.CheckFailed) as cm:
            self.combine(paths)
        self.assertIn("both labelled same", str(cm.exception))
        self.assertFalse((self.tmp / "set.json").exists())
        (self.tmp / "c").mkdir()
        (self.tmp / "c" / "result.json").write_text("{not json", encoding="utf-8")
        with self.assertRaises(B.CheckFailed):
            self.combine([str(self.tmp / "c" / "result.json")])
        with self.assertRaises(B.CheckFailed):
            self.combine([])

    def test_refuses_a_planted_path(self):
        planted = os.path.join(self.home, "bench", "out-t1")
        msg = self.refused(run_result("x", notes=["the logs are in %s" % planted]), says="names a path")
        self.assertNotIn(planted, msg)
        self.refused(run_result("x", install={"measured": None, "reported": {"from": "/Users/example/th"},
                                              "sizes_kib": None}), says="names a path")
        self.refused(run_result("x", notes=[os.path.realpath(self.home) + "/x"]), says="names a path")
        # another account's home folder with no slash after it, and in another letter case
        users = "/" + "Users/"                         # written apart, so this file holds no such path itself
        self.refused(run_result("x", notes=["home %sotheracct" % users]), says="names a path")
        self.refused(run_result("x", install={"measured": None, "reported": {"from": users.upper() + "otheracct"},
                                              "sizes_kib": None}), says="names a path")
        # the Shared folder there, and the folder itself, are no one's home
        shared = run_result("x", notes=["in %sShared" % users, "in %sShared, then." % users, users[:-1]])
        self.assertEqual(self.combine([self.put("shared", shared)]), ["x"])

    def test_refuses_a_path_an_address_or_a_time_in_a_typed_label(self):
        def typed(text):
            return (run_result(text), dict(run_result("x"), conditions={"sensors": {"source": text}}))
        users = "/" + "Users"                          # written apart, so this file holds no such path itself
        for text, kind in (("/Volumes/Jane Backup/bench", "a path"), ("on /Volumes/Jane", "a path"),
                           ("(/opt/x)", "a path"), ("two lines\n/opt/x", "a path"), ("file:///opt/x", "a path"),
                           ("//nas/share", "a path"), ("~/Private/taxes", "a path"), ("~jane/taxes", "a path"),
                           (users + "/Shared/bench", "a path"), ("jane@example.org", "an email address"),
                           ("run 14:05", "a time of day"), ("9:05 am", "a time of day")):
            for where, result in zip(("--label", "--sensors-label"), typed(text)):
                with self.subTest(text=text, where=where):
                    msg = self.refused(result, says="names " + kind)
                    self.assertNotIn(text, msg)
        self.refused(dict(run_result("x"), extra={"~/Private/taxes": 1}), says="names a path")       # a key
        # a slash that is no path, a ratio, a model's tag and a duration in a note stay; so do the words
        # bench_conditions.py writes itself
        for n, text in enumerate(("M1/16 GB", "BeIR/scifact", "count / 4.5", "ratio 3:2", "f2llm-v2-0.6b@8786315a",
                                  "~16 GB", "https://example.com/x")):
            for m, result in enumerate(typed(text)):
                with self.subTest(text=text, typed=m):
                    self.combine([self.put("ok-%d-%d" % (n, m), result)])
                    (self.tmp / "set.json").unlink()
        words = dict(run_result("x"), notes=["the hub's bar read 12/12 in 00:18"], conditions={
            "not_clean": ["background jobs weren't checked (/bin/ps can't run, as in a sandbox)"]})
        self.assertEqual(self.combine([self.put("words", words)]), ["x"])

    def test_the_published_runs_pass(self):
        paths = sorted((ROOT / "docs" / "benchmarks" / "scifact").glob("*.json"))
        self.assertTrue(paths)
        for p in paths:
            with self.subTest(file=p.name):
                result = json.loads(p.read_text(encoding="utf-8"))["result"]
                self.assertEqual(B.set_private_strings(result, self.home, []), [])

    def test_names_of_an_account_and_a_mac(self):
        apos = chr(0x2019)                                     # the apostrophe macOS puts in a computer name
        names = B.names_of("standinacct", " Maxi Max Example-Person ",
                           ["bench-host-77.local", "Stand-In%ss Mac Mini\n" % apos, "Bench-Host-77", "", None])
        for n in ("standinacct", "Maxi Max Example-Person", "Maxi", "Example", "Person", "bench-host-77.local",
                  "bench-host-77", "Stand-In%ss Mac Mini" % apos, "Bench-Host-77"):
            self.assertIn(n, names)
        for n in ("Max", "Mac", "Mini", "Stand", ""):        # too short alone, or a word of a computer name
            self.assertNotIn(n, names)
        self.assertEqual(len(names), len(set(names)))
        # a word of the full name alone is refused; a chip that holds a short word of it is not
        self.refused(run_result("maxi-pro-t1"), names, says="names a name")
        self.refused(run_result("x", notes=["by PERSON"]), names, says="names a name")
        self.refused(run_result("x", notes=["on stand-in%ss mac mini" % apos]), names, says="names a name")
        self.assertEqual(self.combine([self.put("max", run_result("x", chip="Apple M4 Max"))], names), ["x"])

    def test_refuses_a_planted_host_or_account(self):
        names = ["Bench-Host-77", "bench-host-77.local", "standinacct", "Stand In Person"]
        msg = self.refused(run_result("x", machine={"model": "Mac15,3", "chip": "Apple M1", "host": "bench-host-77"}),
                           names, says="names a name")
        self.assertNotIn("bench-host-77", msg.lower())
        self.refused(run_result("x", notes=["run by STANDINACCT"]), names, says="names a name")
        self.refused(run_result("x", notes=["by stand in person"]), names, says="names a name")
        self.refused(run_result("x", notes=["on other-mac-9"]), names, refuse=["Other-Mac-9"], says="names a name")
        # private strings are looked for first: no later message (here, two runs with one label) repeats one
        with self.assertRaises(B.CheckFailed) as cm:
            self.combine([self.put("dup-a", run_result("by-standinacct")),
                          self.put("dup-b", run_result("by-standinacct"))], names)
        self.assertIn("names a name", str(cm.exception))
        self.assertNotIn("standinacct", str(cm.exception).lower())
        self.refused(run_result("x", contract="by-standinacct"), names, says="names a name")
        # whole words only: a longer word holding a name is no hit, and short names are never looked for
        self.assertEqual(self.combine([self.put("ok", run_result("x", notes=["standinaccts", "an M1 run"]))],
                                      names + ["M1", "an"]), ["x"])

    def test_refuses_the_accounts_own_names_and_this_macs_host(self):
        own = B.own_names()
        pw = pwd.getpwuid(os.getuid())
        full = (pw.pw_gecos or "").split(",")[0].strip()
        host = socket.gethostname()
        macs = [host, host.split(".")[0]]
        for key in ("ComputerName", "LocalHostName"):          # the names under Sharing, when this Mac gives them
            try:
                got = subprocess.run(["/usr/sbin/scutil", "--get", key], capture_output=True, text=True, timeout=5,
                                     stdin=subprocess.DEVNULL)
            except (OSError, subprocess.SubprocessError):
                continue
            n = got.stdout.strip() if got.returncode == 0 else ""
            macs += [n, n.split(".")[0]]
        words = [w for w in re.findall(r"[^\W\d_]+", full) if len(w) >= B.NAME_PART_MIN]
        planted = [n for n in dict.fromkeys([pw.pw_name, full] + words + macs)
                   if len(n) >= B.NAME_MIN and n != "localhost"]
        if not planted:
            self.skipTest("no name of 3 characters or more to plant")
        for i, n in enumerate(planted):
            self.assertTrue(n in own, "planted name %d isn't one of own_names()" % i)   # never print a name
            shout = n.upper() if len(n.upper()) == len(n) else n
            with self.assertRaises(B.CheckFailed, msg="planted name %d" % i) as cm:
                B.combine([self.put("own-%d" % i, run_result("x", notes=["by " + shout]))], self.tmp / "set.json")
            self.assertFalse(n.lower() in str(cm.exception).lower(), "planted name %d is in the message" % i)
            self.assertFalse((self.tmp / "set.json").exists())
        with self.assertRaises(B.CheckFailed):                 # the account's real home folder, by default
            B.combine([self.put("own-home", run_result("x", notes=[B.account_home() + "/x"]))], self.tmp / "set.json")

    def test_refuses_query_text(self):
        r = run_result("x")
        r["search"]["full"]["per_query"][0]["query"] = "a bird by the water"
        msg = self.refused(r, says="query's text")
        self.assertIn('at 1 place, under the key "query"', msg)
        for word in ("bird", "per_query", "search", "$"):           # neither the text nor where it is
            self.assertNotIn(word, msg)
        r = run_result("x")
        r["search"]["full"]["per_query"][1]["text"] = "how to clean copper"
        r["search"]["full"]["per_query"][0]["query"] = "a bird by the water"
        self.assertIn('at 2 places, under the keys "query" and "text"', self.refused(r, says="query's text"))
        r = run_result("x")
        r["search"]["full"]["queries"] = ["how to clean copper"]
        self.refused(r, says='under the key "queries"')
        self.refused(run_result("x", claim="a claim"), says="query's text")
        # the keys above a "text" key are never named: a private one is refused as such, any other left out
        r = run_result("x", install={"measured": None, "reported": {self.home + "/bench": {"text": 1}},
                                     "sizes_kib": None})
        msg = self.refused(r, says="names a path")
        self.assertNotIn(self.home, msg)
        r = run_result("x", install={"measured": None, "reported": {"keyabovetext": {"text": 1}}, "sizes_kib": None})
        self.assertNotIn("keyabovetext", self.refused(r, says='under the key "text"'))

    def test_refuses_query_text_as_a_value_given_the_data(self):
        data = write_data(self.tmp / "data")
        trio = self.three()
        qsha = hashlib.sha256((data / "queries.jsonl").read_bytes()).hexdigest()
        planted = run_result("x", notes=["slow on: A Bird by the  Water."])
        self.assertEqual(self.combine([self.put("free", planted)]), ["x"])  # without the data, keys only
        os.remove(str(self.tmp / "set.json"))

        def with_data(paths, data=data):
            return B.combine(paths, self.tmp / "set.json", home=self.home, names=[], data=data)
        for i, r in enumerate([planted, run_result("x", install={"measured": None, "sizes_kib": None,
                                                                  "reported": {"how to clean copper": 1}}),
                               run_result("an unjudged query"), run_result("x", contract="How to clean copper")]):
            with self.assertRaises(B.CheckFailed) as cm:
                with_data([self.put("q-%d" % i, r)])
            self.assertIn("the text of 1 of the --data folder's queries", str(cm.exception))
            for word in ("bird", "copper", "unjudged"):
                self.assertNotIn(word, str(cm.exception).lower())
            self.assertFalse((self.tmp / "set.json").exists())
        # a run on other queries is refused; one on these, or that doesn't say, is combined
        other = run_result("x", dataset={"files": {"queries.jsonl": "0" * 64}})
        with self.assertRaises(B.CheckFailed) as cm:
            with_data([self.put("other", other)])
        self.assertIn("other queries", str(cm.exception))
        same = run_result("same", dataset={"files": {"queries.jsonl": qsha}})
        self.assertEqual(with_data(trio + [self.put("same", same)]), ["air-t1", "pro-full", "pro-t1", "same"])
        os.remove(str(self.tmp / "set.json"))
        # a data folder with no queries, or none with a text, is refused before anything is read
        (self.tmp / "none").mkdir()
        empty = write_data(self.tmp / "empty", queries=[{"_id": "1", "text": " "}, {"_id": "2"}])
        for d in (self.tmp / "none", empty):
            with self.assertRaises(B.CheckFailed) as cm:
                with_data([self.put("d-%s" % d.name, run_result("x"))], data=d)
            self.assertIn("--data folder", str(cm.exception))
        # the command line
        err = io.StringIO()
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
            self.assertEqual(B.main(["combine", "--data", str(data), "--out", str(self.tmp / "set.json"),
                                     self.put("cli", planted)]), 1)
        self.assertIn("failed:", err.getvalue())
        self.assertNotIn("bird", err.getvalue().lower())
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(B.main(["combine", "--data", str(data), "--out", str(self.tmp / "set.json")]
                                    + trio), 0)
        self.assertEqual(json.loads(out.getvalue())["runs"], ["air-t1", "pro-full", "pro-t1"])

    def test_never_over_a_file(self):
        paths = self.three()
        (self.tmp / "set.json").write_text("mine", encoding="utf-8")
        with self.assertRaises(B.Refused):
            self.combine(paths)
        self.assertEqual((self.tmp / "set.json").read_text(encoding="utf-8"), "mine")
        with self.assertRaises(B.Refused):                     # nor over one of its own inputs
            B.combine(paths, paths[0], home=self.home, names=[])
        self.assertEqual(json.loads(Path(paths[0]).read_text(encoding="utf-8"))["run"], "pro-t1")
        with self.assertRaises(B.CheckFailed):                 # no folder to write it in
            B.combine(paths, self.tmp / "missing" / "set.json", home=self.home, names=[])

    def test_the_set_isnt_shaped_like_a_search_log(self):
        from test_hygiene import looks_like_a_search_log      # the repo's own rule for committed JSON
        self.combine(self.three())
        self.assertFalse(looks_like_a_search_log((self.tmp / "set.json").read_text(encoding="utf-8")))

    def test_table_from_the_set_equals_the_three_files(self):
        paths = self.three()
        self.combine(paths)
        in_order = [paths[1], paths[2], paths[0]]             # air-t1, pro-full, pro-t1: the set's label order
        self.assertEqual(B.table(B.load_results([str(self.tmp / "set.json")])),
                         B.table([json.loads(Path(p).read_text(encoding="utf-8")) for p in in_order]))

        def cli(*args):
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(B.main(["table"] + list(args)), 0)
            return out.getvalue()
        from_set = cli(str(self.tmp / "set.json"))
        self.assertEqual(from_set, cli(*in_order))
        self.assertEqual(len(from_set.splitlines()), 5)         # the head, the rule and three rows
        self.assertNotIn("Fake models", from_set)
        self.assertEqual(cli(str(self.tmp / "set.json"), paths[0]), cli(*(in_order + [paths[0]])))

    def test_table_refuses_a_set_of_another_version(self):
        for v in (2, 0, True, "1", None):                    # True == 1 in Python, and is still no version
            (self.tmp / "s2.json").write_text(json.dumps({"contract": "hayfind-bench-scifact-set", "version": v,
                                                          "runs": []}), encoding="utf-8")
            with self.assertRaises(B.CheckFailed, msg=repr(v)):
                B.load_results([str(self.tmp / "s2.json")])
        (self.tmp / "s2.json").write_text(json.dumps({"contract": "hayfind-bench-scifact-set", "version": 1,
                                                      "runs": {}}), encoding="utf-8")
        with self.assertRaises(B.CheckFailed):
            B.load_results([str(self.tmp / "s2.json")])

    def test_a_run_with_the_exact_phase_and_the_fused_list(self):
        r = run_result("v2-t1")
        r["search"]["exact"] = {"mode": "exact", "queries": 300, "modes_used": {"exact": 300},
                                "quality": {"ndcg@10": 0.5, "recall@10": 0.6, "recall@50": 0.7, "mrr@10": 0.45},
                                "per_query": [{"qid": "1", "ndcg@10": 1.0, "mode_used": "exact"}]}
        r["fused"] = {"of": "full", "quality": {"ndcg@10": 0.75, "recall@10": 0.85, "recall@50": 0.95, "mrr@10": 0.65},
                      "per_query": [{"qid": "1", "ndcg@10": 1.0, "recall@10": 1.0, "recall@50": 1.0, "mrr@10": 1.0}]}
        self.assertEqual(self.combine([self.put("out-v2", r)]), ["v2-t1"])
        run = json.loads((self.tmp / "set.json").read_text(encoding="utf-8"))["runs"][0]
        self.assertEqual((run["version"], run["fused"], run["search"]["exact"]),
                         (2, r["fused"], r["search"]["exact"]))

    def test_the_command_line(self):
        paths = self.three()
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = B.main(["combine", "--out", str(self.tmp / "set.json")] + paths)
        self.assertEqual(code, 0, err.getvalue())
        self.assertEqual(json.loads(out.getvalue()), {"set": "set.json", "runs": ["air-t1", "pro-full", "pro-t1"]})
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(B.main(["combine", "--out", str(self.tmp / "set.json")] + paths), 3)   # there already
        fake = self.put("out-fake", run_result("fake-t1", fake_models=True))
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertEqual(B.main(["combine", "--out", str(self.tmp / "set2.json"), fake] + paths), 1)
        self.assertIn("failed:", err.getvalue())
        self.assertFalse((self.tmp / "set2.json").exists())
        with contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit) as cm:
                B.main(["combine", "--refuse", "ab", "--out", str(self.tmp / "set3.json")] + paths)
        self.assertEqual(cm.exception.code, 2)
        with contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit) as cm:
                B.main(["combine", "--out", str(self.tmp / "set3.json")])
        self.assertEqual(cm.exception.code, 2)
        self.assertFalse((self.tmp / "set3.json").exists())


# The subcommands' options as they stood when both Macs' runs pinned the script: (dest, option strings, default,
# required, action, choices, type, nargs). A pinned copy's result files must combine as they are, so none of
# fetch, prepare, run or score may change, but for what version 2 of the result added: run's medium tier and
# --embedder.
PINNED_OPTIONS = {
    "fetch": [("data", ["--data"], None, True, "_StoreAction", None, None, None)],
    "prepare": [("data", ["--data"], None, True, "_StoreAction", None, None, None),
                ("corpus", ["--corpus"], None, True, "_StoreAction", None, None, None)],
    "run": [("data", ["--data"], None, True, "_StoreAction", None, None, None),
            ("test_home", ["--test-home"], None, True, "_StoreAction", None, None, None),
            ("tier", ["--tier"], None, True, "_StoreAction", ["large", "medium", "small"], None, None),
            ("embedder", ["--embedder"], None, False, "_StoreAction", None, None, None),
            ("label", ["--label"], None, True, "_StoreAction", None, None, None),
            ("out", ["--out"], None, True, "_StoreAction", None, None, None),
            ("wheel", ["--wheel"], None, False, "_StoreAction", None, None, None),
            ("fake_models", ["--fake-models"], False, False, "_StoreTrueAction", None, None, 0),
            ("hayfind_src", ["--hayfind-src"], None, False, "_StoreAction", None, None, None),
            ("venv_python", ["--venv-python"], None, False, "_StoreAction", None, None, None),
            ("gpu_lock_dir", ["--gpu-lock-dir"], None, False, "_StoreAction", None, None, None),
            ("share_gpu_lock", ["--share-gpu-lock"], False, False, "_StoreTrueAction", None, None, 0),
            ("builds", ["--builds"], 1, False, "_StoreAction", None, "int", None),
            ("keep_builds", ["--keep-builds"], False, False, "_StoreTrueAction", None, None, 0),
            ("install_figures", ["--install-figures"], None, False, "_StoreAction", None, None, None),
            ("python_from", ["--python-from"], None, False, "_StoreAction", None, None, None),
            ("uv_cache_from", ["--uv-cache-from"], None, False, "_StoreAction", None, None, None),
            ("hub_from", ["--hub-from"], None, False, "_StoreAction", None, None, None),
            ("uv", ["--uv"], None, False, "_StoreAction", None, None, None),
            ("sandbox", ["--no-sandbox"], True, False, "_StoreFalseAction", None, None, 0),
            ("sandbox_rules", ["--sandbox-rules"], None, False, "_StoreAction", None, None, None),
            ("accept_other_data", ["--accept-other-data"], False, False, "_StoreTrueAction", None, None, 0),
            ("idle_wait", ["--idle-wait"], 60.0, False, "_StoreAction", None, "float", None),
            ("sensors", ["--sensors"], None, False, "_StoreAction", None, None, None),
            ("sensors_label", ["--sensors-label"], None, False, "_StoreAction", None, None, None),
            ("gate", ["--gate"], 5400.0, False, "_StoreAction", None, "float", None),
            ("no_conditions", ["--no-conditions"], False, False, "_StoreTrueAction", None, None, 0),
            ("dry_run", ["--dry-run"], False, False, "_StoreTrueAction", None, None, 0)],
    "score": [("data", ["--data"], None, True, "_StoreAction", None, None, None),
              ("answers", [], None, True, "_StoreAction", None, None, "+")],
    "table": [("results", [], None, True, "_StoreAction", None, None, "+")],
}


@needs_script
class TestTheScriptsOwnSha256(Temp):
    def result_literals(self):
        """The dict literals in the script that start a run's result: those with its contract and start."""
        out = []
        for node in ast.walk(ast.parse(SCRIPT.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Dict):
                keys = [k.value if isinstance(k, ast.Constant) else None for k in node.keys]
                if "contract" in keys and "started_utc" in keys:
                    out.append(dict(zip(keys, node.values)))
        return out

    def test_the_result_names_the_scripts_own_sha256(self):
        own = hashlib.sha256(SCRIPT.read_bytes()).hexdigest()
        self.assertEqual(B.SCRIPT_SHA256, own)
        literals = self.result_literals()
        self.assertEqual(len(literals), 1)
        value = literals[0].get("script_sha256")
        self.assertTrue(isinstance(value, ast.Name) and value.id == "SCRIPT_SHA256", ast.dump(value) if value else None)

    def test_combine_keeps_it_as_the_run_wrote_it(self):
        home = str(self.tmp / "acct")
        os.makedirs(home)
        paths = []
        for label in ("pro-t1", "air-t1"):
            d = self.tmp / ("out-" + label)
            d.mkdir()
            (d / "result.json").write_text(json.dumps(run_result(label, script_sha256=B.SCRIPT_SHA256)),
                                           encoding="utf-8")
            paths.append(str(d / "result.json"))
        B.combine(paths, self.tmp / "set.json", home=home, names=[])
        doc = json.loads((self.tmp / "set.json").read_text(encoding="utf-8"))
        self.assertEqual([r["script_sha256"] for r in doc["runs"]], [B.SCRIPT_SHA256] * 2)

    def test_a_script_run_from_standard_input_names_none(self):
        src = SCRIPT.read_text(encoding="utf-8")
        ns = {"__name__": "a_script_without_a_file"}
        exec(compile(src, "<stdin>", "exec"), ns)
        self.assertIsNone(ns["SCRIPT_SHA256"])
        r = subprocess.run([sys.executable, "-I", "-B", "-", "--help"], input=src.encode("utf-8"),
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd="/", timeout=120)
        self.assertEqual(r.returncode, 0, r.stderr.decode("utf-8", "replace"))


@needs_script
class TestCommandLineOptions(unittest.TestCase):
    def subparsers(self):
        ap = B.build_parser()
        return [a for a in ap._actions if isinstance(a, argparse._SubParsersAction)][0].choices

    def options(self, p):
        return [(a.dest, list(a.option_strings), a.default, a.required, type(a).__name__,
                 sorted(a.choices) if a.choices else None, getattr(a.type, "__name__", None), a.nargs)
                for a in p._actions if not isinstance(a, argparse._HelpAction)]

    def test_the_pinned_subcommands_keep_their_options_and_defaults(self):
        subs = self.subparsers()
        self.assertEqual(sorted(subs), ["combine", "fetch", "prepare", "run", "score", "table"])
        for name, want in PINNED_OPTIONS.items():
            self.assertEqual(self.options(subs[name]), [tuple(x) for x in want], name)
        a = B.build_parser().parse_args(["run", "--data", "d", "--test-home", "/t", "--tier", "small", "--label",
                                         "l", "--out", "o"])
        self.assertEqual((a.builds, a.idle_wait, a.sandbox, a.fake_models), (1, B.IDLE_READ_S, True, False))

    def test_every_run_option_says_what_it_does(self):
        subs = self.subparsers()
        for name in ("run", "combine"):
            bare = [a.dest for a in subs[name]._actions
                    if not isinstance(a, argparse._HelpAction) and a.option_strings and not (a.help or "").strip()]
            self.assertEqual(bare, [], name)
            self.assertIn("--out", subs[name].format_help())     # every help text formats
        tier = [a.help for a in subs["run"]._actions if a.dest == "tier"][0]
        for t in B.TIERS.values():
            self.assertIn(t["embedder"], tier)

    def test_the_embedder_and_score_help(self):
        ap = B.build_parser()
        sub = [a for a in ap._actions if isinstance(a, argparse._SubParsersAction)][0]
        helps = {a.dest: a.help for a in sub._choices_actions}
        self.assertEqual(helps["score"], "nDCG@10, Recall@10, Recall@50 and MRR@10 of answers files")
        embedder = [a.help for a in sub.choices["run"]._actions if a.dest == "embedder"][0]
        self.assertEqual(embedder, "another embedder the tier offers (small: voyage-4-nano)")


if __name__ == "__main__":
    unittest.main()
