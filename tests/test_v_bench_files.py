"""test_v_bench_files.py - scripts/bench_files.py's whole run, end to end through hayfind's real command line with
fake models (HAYFIND_FAKE_MODELS=1), in a temp test home: the set written and read back by pdftotext, collect taking
every document whole (nothing redacted or withheld, no PDF without text, no error), embed, the fast, exact and full
search phases and their fused list, every result naming a document of the set, a titled PDF's title in its chunks'
header, the result file and the answers files, combine refusing a run with fake models, and no server left running
afterwards. On a small stand-in set with tier large (a reranker: the full phase too), on the whole stand-in set (as
big as the set) with tier small, and on the published set once its data files are written; and the small set's run
with its conditions recorder on (scripts/bench_conditions.py), whose block counts the server the client starts in its
own session as the run's own.

    scripts/run-tests.sh test_v_bench_files

The venv suite: embed and the server run on this interpreter, which holds the store extra. Collect needs Betterleaks
and the set needs poppler's pdftotext; without either, this file skips. Nothing reaches the network; the run's
sandbox is left off because the test runner may run this file inside one already.
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from _harness import PKG             # noqa: E402  (puts the package on sys.path; work tree or deploy)
from test_s_bench_files import SMALL_PLAN, fixture_bank, have, write_data     # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "bench_files.py"


def load_script():
    spec = importlib.util.spec_from_file_location("bench_files_v", str(SCRIPT))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


B = load_script() if SCRIPT.is_file() else None
ACCEPT_NOTE = "the set or its data files aren't the published ones (--accept-other-data)"


def store_extra():
    return all(importlib.util.find_spec(m) is not None for m in ("numpy", "sqlite_vec"))


def questions_for(data_dir, plan):
    """A neutral question for each of the set's ids: what a search sends, nothing more."""
    s = B.load_set(data_dir, plan)
    return [{"id": i, "question": "Which document holds the figure asked for in case %s?" % i} for i in s.ids]


class WholeRun(object):
    """One run of the script's run step, made once for the class."""
    TIER = "large"
    PLAN = None
    LABEL = "fake-run"

    @classmethod
    def data(cls, folder):
        """The data files' folder (None: the script's own)."""
        raise NotImplementedError

    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(os.path.realpath(tempfile.mkdtemp(prefix="hf-bfv-", dir="/tmp")))
        cls.data_dir = cls.data(cls.tmp / "data")
        cls.set = B.load_set(cls.data_dir, cls.PLAN, need_questions=True)
        cls.th = cls.tmp / "th"
        cls.out = cls.tmp / "out"
        cls.a = cls.args(str(cls.out), accept_other_data=True)
        cls.runner = B.Runner(cls.a)
        try:
            cls.result = cls.runner.run()
        finally:
            cls.stop_server()

    @classmethod
    def args(cls, out, accept_other_data):
        return SimpleNamespace(test_home=str(cls.th), tier=cls.TIER, embedder=None, label=cls.LABEL, out=out,
                               wheel=None, fake_models=True, hayfind_src=str(PKG.parent), venv_python=sys.executable,
                               gpu_lock_dir=None, share_gpu_lock=False, python_from=None, uv_cache_from=None,
                               hub_from=None, uv=None, sandbox=False, accept_other_data=accept_other_data,
                               data_dir=None if cls.data_dir is None else str(cls.data_dir), plan=cls.PLAN)

    @classmethod
    def stop_server(cls):
        if (cls.th / ".hayfind").is_dir():
            subprocess.run(cls.runner.hayfind("server", "stop"), env=cls.runner.env(), capture_output=True,
                           timeout=120, cwd=str(cls.tmp))

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(str(cls.tmp), ignore_errors=True)

    def phases(self):
        return ["exact", "fast", "full"] if self.TIER == "large" else ["exact", "fast"]

    def test_the_result_file(self):
        r = json.loads((self.out / "result.json").read_text(encoding="utf-8"))
        self.assertEqual(set(r), {"contract", "version", "run", "fake_models", "started_utc", "ended_utc", "wall_s",
                                  "machine", "notes", "script_sha256", "dataset", "profile", "install", "groups",
                                  "tools", "hayfind", "index", "search", "ranks", "quality"})
        self.assertEqual((r["contract"], r["version"], r["run"]), ("hayfind-bench-files", 1, self.LABEL))
        self.assertTrue(r["fake_models"])
        self.assertEqual(r["script_sha256"], hashlib.sha256(SCRIPT.read_bytes()).hexdigest())
        d = r["dataset"]
        self.assertEqual(d["set"], "hayfind-files-1")
        self.assertEqual(d["corpus_sha256"], self.set.corpus_sha256())
        self.assertEqual({k: d[k] for k in ("documents", "pdfs", "files", "questions")}, self.set.counts())
        self.assertIn(d["hashes_match"], ("unset", "differ", "match"))
        self.assertEqual(ACCEPT_NOTE in r["notes"], d["hashes_match"] != "match")
        self.assertEqual(r["profile"]["tier"], self.TIER)
        self.assertEqual(r["profile"]["gpu_lock"], "the test home's own")
        self.assertEqual(set(r["machine"]), {"model", "chip", "memory_gb", "macos", "macos_build", "arch"})
        self.assertEqual(set(r["tools"]), {"pdftotext", "pdfinfo", "scanner"})
        self.assertEqual(r["install"], {"measured": None, "sizes_kib": None})
        self.assertEqual(r["groups"]["kind"], [c.kind for c in self.set.slots])
        text = json.dumps(r, ensure_ascii=False)
        for place in (str(self.tmp), str(self.th), B.account_home() + "/"):
            self.assertNotIn(place, text)
        self.assertEqual(B.query_text_places(r), [])
        self.assertEqual(B.set_private_strings(B.dates_only(json.loads(text)), B.account_home(), []), [])
        for q in self.set.questions.values():
            self.assertNotIn(q, text)

    def test_collect_takes_the_set_whole(self):
        self.assertRegex(self.result["tools"]["scanner"],
                         "^%s [0-9]" % ("betterleaks" if have("betterleaks") else "gitleaks"))
        idx = self.result["index"]
        c = idx["collect"]
        self.assertEqual(c["docs_changed"], len(self.set.docs))
        self.assertEqual((c["redactions"], c["chunks_withheld"], c["pdf_no_text"], c["errors"]), (0, 0, 0, 0))
        self.assertGreaterEqual(c["chunks"], len(self.set.docs))
        self.assertEqual(idx["embed"]["exits"], [0])
        self.assertGreater(idx["index_kib"]["total"], 0)

    def test_a_titled_pdf_shows_its_title_in_its_chunks_header(self):
        db = sqlite3.connect("file:%s?mode=ro" % (self.th / ".hayfind" / "index.db"), uri=True)
        self.addCleanup(db.close)
        titled = [d for d in self.set.docs if d.format == "pdf" and d.title]
        self.assertGreater(len(titled), 0)
        for d in titled:
            doc_id = "file:" + d.path
            self.assertEqual(db.execute("SELECT title FROM documents WHERE doc_id=?", (doc_id,)).fetchone(),
                             (d.title,), d.path)
            heads = {t.split("\n", 1)[0] for (t,) in db.execute("SELECT text FROM chunks WHERE doc_id=?", (doc_id,))}
            self.assertEqual(heads, {"File: %s %s %s" % (d.path, chr(0x203A), d.title)}, d.path)
        n = db.execute("SELECT COUNT(*) FROM documents WHERE doc_id LIKE 'file:%'").fetchone()[0]
        self.assertEqual(n, len(self.set.docs))

    def test_the_search_phases(self):
        s = self.result["search"]
        n = len(self.set.slots)
        self.assertEqual(sorted(s), self.phases())
        for ph, rec in s.items():
            self.assertEqual((rec["mode"], rec["queries"]), (ph, n))
            self.assertEqual(rec["modes_used"], {ph: n})
            self.assertEqual([q["id"] for q in rec["per_query"]], self.set.ids)
            for q in rec["per_query"]:
                self.assertEqual(set(q), {"id", "client_ms", "server_ms"})
            self.assertIsNotNone(rec["cold"]["client_ms"])
        self.assertEqual(("full" in s), self.TIER == "large")
        self.assertEqual(("tier small has no reranker: a full search would be a fast one, so the run asked fast and "
                          "exact only" in self.result["notes"]), self.TIER == "small")

    def test_the_answers_files_and_the_fused_list(self):
        ranked = {}
        for ph in self.phases() + ["fused"]:
            rows = [json.loads(ln) for ln in (self.out / ("answers-%s.jsonl" % ph)).read_text(
                encoding="utf-8").splitlines()]
            self.assertEqual([r["id"] for r in rows], self.set.ids, ph)
            for r in rows:
                self.assertEqual(set(r), {"id", "ranked"})
                self.assertLessEqual(len(r["ranked"]), 100 if ph == "fused" else 50)
                self.assertEqual(len(set(r["ranked"])), len(r["ranked"]))
                for path in r["ranked"]:
                    self.assertIn(path, self.set.by_path)
            ranked[ph] = {r["id"]: r["ranked"] for r in rows}
        for i in self.set.ids:
            self.assertEqual(ranked["fused"][i], B.fuse(ranked["fast"][i], ranked["exact"][i]), i)
        ranks = self.result["ranks"]
        gold = {c.id: c.doc.path for c in self.set.slots}
        for ph in self.phases() + ["fused"]:
            self.assertEqual(ranks[ph], [B.rank_of(ranked[ph][i], gold[i]) for i in self.set.ids], ph)
            self.assertEqual(self.result["quality"][ph], B.quality_of(ranks[ph], self.result["groups"]), ph)
        if self.TIER != "large":
            self.assertIsNone(ranks["full"])
            self.assertNotIn("full", self.result["quality"])

    def test_combine_refuses_a_run_with_fake_models(self):
        with self.assertRaises(B.CheckFailed) as cm:
            B.combine([str(self.out / "result.json")], self.tmp / "set.json", home=B.account_home(), names=[])
        self.assertIn("is a run with fake models (or doesn't say)", str(cm.exception))
        self.assertFalse((self.tmp / "set.json").exists())

    def test_no_server_is_left(self):
        self.assertIsNone(self.runner.server_pid(self.runner.env()))


def runnable():
    return B is not None and store_extra() and bool(have("betterleaks") or have("gitleaks")) and bool(have("pdftotext"))


@unittest.skipUnless(runnable(), "needs the script, the store extra, Betterleaks or gitleaks, and poppler's pdftotext")
class TestASmallSet(WholeRun, unittest.TestCase):
    """A few documents of each kind and twenty questions, tier large: fast, exact and full."""
    TIER = "large"
    PLAN = SMALL_PLAN
    LABEL = "fake-small-set"

    @classmethod
    def data(cls, folder):
        write_data(folder, fixture_bank(full=False))
        return write_data(folder, fixture_bank(full=False), questions_for(folder, SMALL_PLAN))

    def test_a_run_needs_accept_other_data_until_the_set_is_published(self):
        out = self.tmp / "out-refused"
        with self.assertRaises(B.CheckFailed) as cm:
            B.Runner(self.args(str(out), accept_other_data=False)).run()
        self.assertEqual(str(cm.exception), "bench_files_text.json isn't the published one (its SHA-256 differs), so "
                                            "the set isn't the published set")
        self.assertFalse(out.exists())

    def test_a_run_never_writes_over_a_result(self):
        with self.assertRaises(B.Refused) as cm:
            B.Runner(self.args(str(self.out), accept_other_data=True)).run()
        self.assertEqual(str(cm.exception), "%s holds a result already: give each run its own --out" % self.out)

    def test_a_second_run_in_the_same_test_home(self):
        out = self.tmp / "out-again"
        with self.assertRaises(B.Refused) as cm:
            B.Runner(self.args(str(out), accept_other_data=True)).run()
        self.assertEqual(str(cm.exception), "%s has a profile already" % self.th)
        self.assertFalse(out.exists())


PUBLISHED = ((ROOT / "scripts" / "bench_files_text.json").is_file()
             and (ROOT / "scripts" / "bench_files_questions.json").is_file())


@unittest.skipUnless(runnable(), "needs the script, the store extra, Betterleaks or gitleaks, and poppler's pdftotext")
@unittest.skipIf(PUBLISHED, "the published set's run takes its place")
class TestTheWholeStandIn(WholeRun, unittest.TestCase):
    """The stand-in text file at the set's size (392 documents, 300 questions, section 5's plan), tier small, until
    the set's own data files are written."""
    TIER = "small"
    LABEL = "fake-whole-stand-in"

    @classmethod
    def data(cls, folder):
        write_data(folder, fixture_bank())
        return write_data(folder, fixture_bank(), questions_for(folder, None))


@unittest.skipUnless(runnable(), "needs the script, the store extra, Betterleaks or gitleaks, and poppler's pdftotext")
@unittest.skipUnless(PUBLISHED, "the set's text and questions files aren't written yet")
class TestThePublishedSet(WholeRun, unittest.TestCase):
    """The set itself, from the script's own data files, tier small."""
    TIER = "small"
    LABEL = "fake-published-set"

    @classmethod
    def data(cls, folder):
        return None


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


@unittest.skipUnless(runnable(), "needs the script, the store extra, Betterleaks or gitleaks, and poppler's pdftotext")
@unittest.skipUnless(ps_runs(), "the recorder reads the Mac's processes with /bin/ps, which a sandbox won't start")
class TestTheConditionsAreRecorded(Recorded, unittest.TestCase):
    """The small set's run, tier small, with its conditions recorder on."""
    TIER = "small"
    PLAN = SMALL_PLAN
    LABEL = "fake-conditions"

    @classmethod
    def setUpClass(cls):
        with mock.patch.dict(os.environ), mock.patch.object(B, "Runner", recorded(B.Runner)):
            os.environ.pop("BENCH_CONDITIONS_SENSORS", None)
            WholeRun.setUpClass.__func__(cls)
        cls.WORK = {"documents": len(cls.set.docs)}

    data = classmethod(TestASmallSet.data.__func__)
    args = classmethod(WholeRun.args.__func__)
    stop_server = classmethod(WholeRun.stop_server.__func__)
    tearDownClass = classmethod(WholeRun.tearDownClass.__func__)


if __name__ == "__main__":
    unittest.main()
