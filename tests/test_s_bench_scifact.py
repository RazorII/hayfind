"""test_s_bench_scifact.py - scripts/bench_scifact.py, the SciFact benchmark: its metrics on hand-computed rankings,
the fetch on canned answers (no network; the cards' licence tag check and the data's own licences in the manifest),
the corpus files and their id check on a three-abstract invented corpus, run's wheel path made absolute,
the profile it writes (read back by hayfind's own config), the parsing of a canned search answer, the Mac readings'
parsers, the result's privacy check, the table, every refusal, its collect step through the real command line
with fake models (HAYFIND_FAKE_MODELS=1) on a stand-in corpus, the set file combine publishes (its refusals, the
names it refuses, query texts against a stand-in data folder, its runs' dates and no time of day, the table it
gives, no search-log shape), the script's own SHA-256 in every result, and run's
options, which keep their names and defaults.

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
        self.assertEqual(per["1"], {"ndcg@10": 1.0, "recall@10": 1.0, "recall@50": 1.0})
        n2 = (1 / math.log2(3)) / (1 + 1 / math.log2(3))
        self.assertAlmostEqual(per["2"]["ndcg@10"], n2, places=12)
        self.assertEqual(means, {"ndcg@10": round((1 + n2) / 2, 4), "recall@10": 0.75, "recall@50": 0.75})
        means, _ = B.score_rankings({}, qrels)                                # no answer scores 0
        self.assertEqual(means, {"ndcg@10": 0.0, "recall@10": 0.0, "recall@50": 0.0})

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
            B.make_profile(th, "medium")
        for p in (prof, small):
            got = config.effective(config.loads(json.dumps(p), source="bench"))     # hayfind's own reading
            self.assertEqual(got["schedule.policy"], "off")
            self.assertEqual(got["tier"], p["tier"])
            self.assertEqual(got["timezone"], "UTC")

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


def gitleaks():
    return shutil.which("gitleaks", path=os.pathsep.join([os.environ.get("PATH", ""), "/opt/homebrew/bin",
                                                          "/usr/local/bin"]))


@needs_script
@unittest.skipUnless(gitleaks(), "collect needs gitleaks")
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



def run_result(label, chip="Apple M1", ndcg=0.7, **over):
    """A finished real-model run's result, as run writes one (the fields the table reads, and per-query rows)."""
    r = {"contract": "hayfind-bench-scifact", "version": 1, "run": label, "fake_models": False,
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
        for v in (2, 0, "1", True, None):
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
# fetch, prepare, run or score may change.
PINNED_OPTIONS = {
    "fetch": [("data", ["--data"], None, True, "_StoreAction", None, None, None)],
    "prepare": [("data", ["--data"], None, True, "_StoreAction", None, None, None),
                ("corpus", ["--corpus"], None, True, "_StoreAction", None, None, None)],
    "run": [("data", ["--data"], None, True, "_StoreAction", None, None, None),
            ("test_home", ["--test-home"], None, True, "_StoreAction", None, None, None),
            ("tier", ["--tier"], None, True, "_StoreAction", ["large", "small"], None, None),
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


if __name__ == "__main__":
    unittest.main()
