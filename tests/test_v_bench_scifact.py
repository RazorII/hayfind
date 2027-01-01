"""test_v_bench_scifact.py - scripts/bench_scifact.py's whole run, end to end through hayfind's real command line with
fake models (HAYFIND_FAKE_MODELS=1), on a three-abstract stand-in corpus in a temp test home: collect, embed twice
(two builds), the full, fast and exact search phases with their cold first search, the idle server's memory, the
fused list of the fast and exact lists, the result file and the answers files, and no server left running
afterwards; and the same run with its conditions recorder on (scripts/bench_conditions.py), whose block counts the
server the client starts in its own session as the run's own.

    scripts/run-tests.sh test_v_bench_scifact

The venv suite: embed and the server run on this interpreter, which holds the store extra. Nothing reaches the
network; the run's sandbox is left off because the test runner may run this file inside one already.
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from _harness import PKG             # noqa: E402  (puts the package on sys.path; work tree or deploy)

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "bench_scifact.py"


def load_script():
    spec = importlib.util.spec_from_file_location("bench_scifact_v", str(SCRIPT))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


B = load_script() if SCRIPT.is_file() else None

CORPUS = [{"_id": "11", "title": "Heron wings", "text": "The heron folded its wings beside the lake."},
          {"_id": "22", "title": "", "text": "Copper kettles need lemon and salt, never steel wool, to shine."},
          {"_id": "33", "title": "Trams", "text": "The tram to the observatory leaves every twelve minutes."}]
QUERIES = [{"_id": "1", "text": "a bird by the water"}, {"_id": "2", "text": "how to clean copper"}]
QRELS = b"query-id\tcorpus-id\tscore\n1\t11\t1\n2\t22\t1\n"


def store_extra():
    return all(importlib.util.find_spec(m) is not None for m in ("numpy", "sqlite_vec"))


def scanner():
    """The program collect looks for secrets with here: Betterleaks, else gitleaks, else None."""
    path = os.pathsep.join([os.environ.get("PATH", ""), "/opt/homebrew/bin", "/usr/local/bin"])
    return shutil.which("betterleaks", path=path) or shutil.which("gitleaks", path=path)


@unittest.skipUnless(B is not None, "scripts/ is only in a work tree")
@unittest.skipUnless(store_extra(), "the run's embed and server need the store extra")
@unittest.skipUnless(scanner(), "collect needs Betterleaks or gitleaks")
class TestTheWholeRun(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="bv-", dir="/tmp"))
        cls.addClassCleanup(shutil.rmtree, str(cls.tmp), ignore_errors=True)
        data = cls.tmp / "data"
        data.mkdir()
        files = {"corpus.jsonl": "".join(B.canonical_line(r) for r in CORPUS).encode("utf-8"),
                 "queries.jsonl": "".join(B.canonical_line(r) for r in QUERIES).encode("utf-8"), "test.tsv": QRELS}
        man = {"files": {}, "counts": {"documents": 3},
               "sources": {B.CORPUS_REPO: {"revision": "a" * 40}, B.QRELS_REPO: {"revision": "b" * 40}}}
        for name, blob in files.items():
            (data / name).write_bytes(blob)
            man["files"][name] = {"sha256": hashlib.sha256(blob).hexdigest()}
        (data / "MANIFEST.json").write_text(json.dumps(man), encoding="utf-8")
        figures = cls.tmp / "install.json"
        figures.write_text(json.dumps({"wall_s": {"setup_total": 199}}), encoding="utf-8")
        cls.th = cls.tmp / "th"
        cls.out = cls.tmp / "out"
        cls.a = SimpleNamespace(data=str(data), test_home=str(cls.th), tier="large", label="fake-large",
                                out=str(cls.out), wheel=None, fake_models=True, hayfind_src=str(PKG.parent),
                                venv_python=sys.executable, gpu_lock_dir=None, share_gpu_lock=False, builds=2,
                                keep_builds=False, install_figures=str(figures), python_from=None,
                                uv_cache_from=None, hub_from=None, uv=None, sandbox=False, sandbox_rules=None,
                                accept_other_data=True, idle_wait=0.2, dry_run=False)
        cls.runner = B.Runner(cls.a)
        try:
            cls.result = cls.runner.run()
        finally:
            cls.stop_server()

    @classmethod
    def stop_server(cls):
        env = cls.runner.env()
        subprocess.run(cls.runner.hayfind("server", "stop"), env=env, capture_output=True, timeout=60, cwd=str(cls.tmp))

    def test_the_result_file(self):
        r = json.loads((self.out / "result.json").read_text(encoding="utf-8"))
        self.assertEqual(r["contract"], "hayfind-bench-scifact")
        self.assertEqual(r["run"], "fake-large")
        self.assertTrue(r["fake_models"])
        self.assertEqual(r["dataset"]["hashes_match"], "differ")         # the stand-in isn't SciFact
        self.assertEqual(r["install"]["reported"], {"wall_s": {"setup_total": 199}})
        self.assertIsNone(r["install"]["measured"])
        self.assertEqual(set(r["machine"]), {"model", "chip", "memory_gib", "macos", "macos_build", "arch"})
        self.assertGreaterEqual(len(r["samples"]), 1)
        text = json.dumps(r)
        self.assertNotIn(str(self.tmp), text)
        self.assertNotIn(os.path.realpath(str(self.tmp)), text)
        self.assertNotIn(B.account_home() + "/", text)

    def test_two_builds_back_to_back(self):
        self.assertTrue(self.result["tools"]["scanner"].startswith(os.path.basename(scanner()) + " "))
        builds = self.result["builds"]
        self.assertEqual([b["n"] for b in builds], [1, 2])
        for b in builds:
            self.assertEqual(b["collect"]["docs_changed"], 3)
            self.assertEqual(b["embed"]["exits"], [0])
            self.assertEqual(b["embed"]["chunks"], b["collect"]["chunks"])
            self.assertEqual(b["embed"]["slices"][-1]["done"], b["embed"]["slices"][-1]["total"])
            self.assertGreater(b["index_kib"]["total"], 0)
        self.assertIn(self.result["throttling"]["verdict"], ("throttled", "not seen"))
        self.assertFalse((self.th / ".hayfind-b2").exists())              # the later build's folder is removed

    def test_the_search_phases(self):
        s = self.result["search"]
        self.assertEqual(sorted(s), ["exact", "fast", "full"])
        self.assertEqual(s["full"]["queries"], 2)
        self.assertEqual(s["full"]["reranked_top20"], 2)
        self.assertEqual(s["full"]["modes_used"], {"full": 2})
        self.assertEqual(s["fast"]["modes_used"], {"fast": 2})
        self.assertEqual(s["exact"]["modes_used"], {"exact": 2})
        for ph in s.values():
            for k in ("ndcg@10", "recall@10", "recall@50", "mrr@10"):
                self.assertGreaterEqual(ph["quality"][k], 0.0)
                self.assertLessEqual(ph["quality"][k], 1.0)
            self.assertEqual(ph["quality"]["recall@50"], 1.0)            # three documents: every one comes back
            self.assertIsNotNone(ph["cold"]["client_ms"])
            self.assertEqual(ph["warm"]["client_ms"]["n"], 1)
            self.assertEqual([q["qid"] for q in ph["per_query"]], ["1", "2"])
            self.assertNotIn("query", ph["per_query"][0])
            self.assertIsNotNone(ph["idle"]["phys_footprint_mb"])
        answers = (self.out / "answers-full.jsonl").read_text(encoding="utf-8").splitlines()
        self.assertEqual(sorted(json.loads(answers[0])["ranked"]), ["11", "22", "33"])

    def test_the_fused_list(self):
        f = self.result["fused"]
        self.assertNotIn("fused", self.result["search"])
        self.assertEqual(f["of"], "fast")                                   # tier large has a reranker
        fast = B.read_answers(self.out / "answers-fast.jsonl")
        exact = B.read_answers(self.out / "answers-exact.jsonl")
        fused = B.read_answers(self.out / "answers-fused.jsonl")
        self.assertEqual(sorted(fused), ["1", "2"])
        for qid, ranked in fused.items():
            self.assertEqual(ranked, B.fuse(fast[qid], exact.get(qid, [])))
        _c, _q, qrels, _m = B.load_data(self.a.data)
        self.assertEqual(f, B.fused_result("fast", fused, qrels))
        self.assertEqual(sorted(f["quality"]), ["mrr@10", "ndcg@10", "recall@10", "recall@50"])

    def test_no_server_is_left(self):
        self.assertIsNone(self.runner.server_pid(self.runner.env()))

    def test_score_agrees(self):
        _c, _q, qrels, _m = B.load_data(self.a.data)
        means, _per = B.score_rankings(B.read_answers(self.out / "answers-fast.jsonl"), qrels)
        self.assertEqual(means, self.result["search"]["fast"]["quality"])


@unittest.skipUnless(B is not None, "scripts/ is only in a work tree")
@unittest.skipUnless(store_extra(), "the run's embed and server need the store extra")
@unittest.skipUnless(scanner(), "collect needs Betterleaks or gitleaks")
class TestTheClassFolderGoesWhenARunFails(unittest.TestCase):
    """The whole run's class above, its run made to raise: its folder in /tmp is removed all the same."""

    def test_a_run_that_raises_leaves_no_folder_behind(self):
        made, real_mkdtemp = [], tempfile.mkdtemp

        def mkdtemp(*a, **k):
            made.append(real_mkdtemp(*a, **k))
            return made[-1]

        def run(self):
            raise RuntimeError("an invented failure partway through a run")

        self.addCleanup(lambda: [shutil.rmtree(p, ignore_errors=True) for p in made])
        result = unittest.TestResult()
        suite = unittest.TestSuite([TestTheWholeRun("test_the_result_file")])
        with mock.patch.object(tempfile, "mkdtemp", mkdtemp), mock.patch.object(B.Runner, "run", run):
            suite.run(result)
        self.assertEqual(result.testsRun, 0)
        self.assertEqual(len(result.errors), 1)
        self.assertIn("an invented failure partway through a run", result.errors[0][1])
        folders = [p for p in made if os.path.basename(p).startswith("bv-")]
        self.assertEqual(len(folders), 1, made)
        self.assertFalse(os.path.exists(folders[0]), "the class's folder stayed in /tmp after a run raised")


def recorded(runner):
    """The script's runner with its conditions recorder on, as a run on real models has it (fake models record none
    on their own), and a cool-and-idle wait of one 2 s window instead of minutes."""
    class Recorded(runner):
        def recorder(self):
            rec = self.make_recorder()
            wait = rec.wait_until_cool
            rec.wait_until_cool = lambda max_wait=0: wait(max_wait=0, window=2)
            return rec
    return Recorded


def ps_runs():
    """Whether /bin/ps starts here: the recorder samples the Mac with it, and a sandbox (run-tests.sh --offline) won't
    start a setuid program."""
    try:
        return subprocess.run(["/bin/ps", "-p", str(os.getpid())], capture_output=True, timeout=20).returncode == 0
    except OSError:
        return False


class Recorded(object):
    """What a run with its recorder on leaves: result.json holds the block as published, reduced, with the hayfind
    server the client started in its own session counted as the run's own; conditions-full.json the whole block;
    conditions-series.csv the samples."""
    WORK = None

    def test_the_block_in_the_result(self):
        r = json.loads((self.out / "result.json").read_text(encoding="utf-8"))
        c = r["conditions"]
        self.assertEqual(c["published"], "reduced")
        self.assertEqual(B.bench_conditions().check(c, public=True), [])
        self.assertEqual([k for k in ("ambient", "ambient_failure") if k in c], [])     # nothing of the room
        self.assertEqual(c["work"], self.WORK)
        self.assertIsInstance(c["clean"], bool)
        self.assertEqual(c["clean"], not c["not_clean"])
        self.assertGreaterEqual(c["run"]["memory"]["extra_roots"], 1)      # the detached server, found
        self.assertEqual(c["run"]["memory"]["extra_roots_failed"], 0)
        text = json.dumps(r, ensure_ascii=False)
        for place in (str(self.tmp), os.path.realpath(str(self.tmp)), B.account_home() + "/"):
            self.assertNotIn(place, text)

    def test_the_whole_block_and_the_samples_stay_beside_it(self):
        full = json.loads((self.out / "conditions-full.json").read_text(encoding="utf-8"))
        self.assertNotIn("published", full)
        self.assertEqual(B.bench_conditions().check(full), [])
        self.assertGreaterEqual(full["run"]["memory"]["extra_roots"], 1)
        self.assertGreater(full["run"]["memory"]["tool_peak_rss_gb"], 0)
        rows = (self.out / "conditions-series.csv").read_text(encoding="utf-8").splitlines()
        self.assertGreater(len(rows), 2)


@unittest.skipUnless(B is not None, "scripts/ is only in a work tree")
@unittest.skipUnless(store_extra(), "the run's embed and server need the store extra")
@unittest.skipUnless(scanner(), "collect needs Betterleaks or gitleaks")
@unittest.skipUnless(ps_runs(), "the recorder reads the Mac's processes with /bin/ps, which a sandbox won't start")
class TestTheConditionsAreRecorded(Recorded, unittest.TestCase):
    WORK = {"documents": 6}                     # three documents, two builds

    @classmethod
    def setUpClass(cls):
        with mock.patch.dict(os.environ), mock.patch.object(B, "Runner", recorded(B.Runner)):
            os.environ.pop("BENCH_CONDITIONS_SENSORS", None)
            TestTheWholeRun.setUpClass.__func__(cls)

    stop_server = classmethod(TestTheWholeRun.stop_server.__func__)


if __name__ == "__main__":
    unittest.main()
