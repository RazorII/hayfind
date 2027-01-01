"""test_s_benchmark_results.py - scripts/benchmark_results.py, the one door every benchmark run's file goes through
into docs/benchmarks/: the repository's own files and page, check, add, uncredit and page.

    scripts/run-tests.sh test_s_benchmark_results

* **The repository's own files.** docs/benchmarks.md shows what the files in docs/benchmarks/ hold (the test that
  fails when they disagree), with each of its two markers once; every file is in a known benchmark's folder, so the
  old set can't linger beside them; every name comes from its own date and Mac, the numbers unique; every file is
  written as the benchmark scripts write JSON; no run is there twice; the files and the page are ASCII but for the
  degree sign, which a run's conditions block and its Test conditions table write; every conditions block is one a
  published file may hold (scripts/bench_conditions.py's check --public). From each
  file's result the test derives its benchmark, result_contract, result_version, script_sha256, hayfind, date and
  mac again. A runner speed file's attachment_sha256 is its result's, as the kit writes it; SciFact files that share
  one rebuild that set together, and only the three November files, which rebuild the old set, lack a SHA-256.
  Their source, issue, credit and script_commit come from the issue and the history, which a one-commit checkout
  doesn't have: check and the temporary repository test those.
* **check, on stand-ins.** A temporary git repository holds stand-in benchmark scripts whose combine writes a pair or
  a set deterministically. check finds the commit of the script that made a file; calls combine with the options the
  file records (a pair declared --same-weights no passes, and fails when the option is dropped); takes a written
  pair whatever combine's exit code; refuses an edited script, no SHA-256 (the pinned November set aside), two of
  them, a pair whose checks don't follow from its runs, runs from two Macs, Osaurus first, another runner, a run's
  own file, a name given with --refuse, a result already in, and a version REF never held; refuses the author's
  username in an uncredited file (exit 3, saying it is the author's, without the name), and a username too short to
  look for without --credit, and takes it in a credited one; when combine refuses for something else too, passes on
  the line it gave without the username; passes a pair whose only difference is its count of values left out; and
  passes the pinned November set without --data, while the same set with one byte changed doesn't.
* **add, uncredit and page.** add numbers a second run on the same day and Mac 2, never reuses a removed file's
  number, makes a set a file per run in label order and a pair one file, never writes over a file, puts credit in
  only with --credit and --issue, and changes only the generated part of the page. uncredit sets credit to null,
  changes nothing else, and fails on a file with no credit; it refuses, changing nothing, a file whose run holds the
  username as a whole word in any letter case, or whose username is too short to look for. page --check fails on an
  edited cell and on an edited file; a second version starts a table of its own above the first; every reader still
  reads its fixture, one per result contract and version ever read.
* **Version 2.** check reruns the combine of a SciFact and a Belebele set of version 2 runs, and fails one edited
  after combine. page gives version 2 and version 1 a table each, under each version's own line and head: SciFact's
  version 2 adds MRR@10, an exact row and a fused row with no times, the fused list read beside the search only;
  Belebele's adds the fused columns, on the vectors' row only. Every version a reader reads has its table, and every
  fixture's rows fit its head. A result version that isn't a whole number (2.0, true) is refused by check and by
  page. Each Belebele run the tests build has measures that follow from its ranks, a rank outside a list counting 0.
* **Files and PDFs.** A temporary repository holds the real scripts/bench_files.py, and sets its combine writes from
  runs with real models on the published set (its pins, hashes_match "match"). check reruns that combine as the
  history holds it, with --refuse reaching it, and refuses --data and an edited set; add writes a file per run in
  docs/benchmarks/files/; page writes the heading, its two lines, the chart and the table after Belebele's and
  before Runner speed's, a row per mode (fast, exact, the fused list, then full where the run has it), and "No
  result yet." with no file; page --check fails on a changed table and on a changed file; a result of another
  version gets a table of its own; a point left out keeps its row. A set's Mac is its model, chip and memory_gb.
  The chart takes MRR over all questions, full then fast, labelled reranked where the reranker ran, the median of
  runs of the same models, and no value that isn't a number from 0 to 1. Its texts, the benchmarks' order and the
  module docstring's words are pinned.
* **Charts.** page draws a Mermaid chart above each benchmark's tables, from every version's files: under the
  heading with two or more versions, after the intro with one. Every reader has a points function. A chart for each
  of the three, with its caption, the fixed first line and its value axis; the median across runs of the same
  models; no bar for a measure that wasn't comparable or has no ratio; a label holding a quote, a bracket, a
  backtick, a directive's opening or a non-ASCII letter, or longer than 56 characters, and a value that isn't a
  number from 0 to 10, leave the point out while the table keeps the row; bars that would share a label are told
  apart; no chart for a benchmark with no file or no point; page --check fails when a chart differs; the page stays
  ASCII; and every label the repository's own files make fits the cap.
* **Pinned.** The map of the kit's matched pairs has exactly the kit's keys and ids; the subcommands, options, help
  texts and exit codes are pinned; a date, a Mac's model and a file's name take ASCII digits only.

Standard library only; runs on /usr/bin/python3 3.9. Nothing reaches the network; every folder it writes is a temp
folder, and the repository's own files are only read.
"""
from __future__ import annotations

import argparse
import contextlib
import copy
import hashlib
import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import _harness  # noqa: F401  (refuses a real HOME before anything here runs)

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "benchmark_results.py"
KIT = ROOT / "scripts" / "bench_runner_speed.py"


def load(path, name):
    sys.dont_write_bytecode = True
    spec = importlib.util.spec_from_file_location(name, str(path))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


BR = load(SCRIPT, "benchmark_results") if SCRIPT.is_file() else None
needs_script = unittest.skipUnless(BR is not None, "scripts/ is only in a work tree")
PAIR_CONTRACT = "hayfind-bench-runner-speed-pair"


def dump(doc):
    return json.dumps(doc, ensure_ascii=False, indent=1, sort_keys=True) + "\n"

DEGREE = chr(0xB0)       # the one character beyond ASCII a file or the page may hold: a temperature's degree sign

# ------------------------------------------------------------------ the repository's own files


@needs_script
class TestTheRepositorysFiles(unittest.TestCase):
    def files(self):
        """The run files: all but the releases' history and its chart, which tests/test_s_bench_history.py checks."""
        top = ROOT / "docs" / "benchmarks"
        return sorted(p for p in top.rglob("*") if p.is_file() and not (p.parent == top and p.name in BR.HISTORY)) \
            if top.is_dir() else []

    def test_the_page_shows_what_the_files_hold(self):
        old, new = BR.page_text(str(ROOT))
        if old != new:
            import difflib
            diff = "".join(difflib.unified_diff(old.splitlines(True), new.splitlines(True), "docs/benchmarks.md",
                                                "what the files make", n=1))
            self.fail("docs/benchmarks.md doesn't show what docs/benchmarks/ holds; run python3 "
                      "scripts/benchmark_results.py page\n" + diff[:4000])

    def test_each_marker_is_there_once(self):
        lines = (ROOT / "docs" / "benchmarks.md").read_text(encoding="utf-8").split("\n")
        self.assertEqual((lines.count(BR.BEGIN), lines.count(BR.END)), (1, 1))
        self.assertLess(lines.index(BR.BEGIN), lines.index(BR.END))

    def test_every_file_is_in_a_known_benchmarks_folder(self):
        top = ROOT / "docs" / "benchmarks"
        self.assertTrue(top.is_dir())
        for p in sorted(top.iterdir()):
            if p.name in BR.HISTORY:
                self.assertTrue(p.is_file() and not p.is_symlink(), p.name)
                continue
            self.assertTrue(p.is_dir() and not p.is_symlink() and p.name in BR.BENCHMARKS, p.name)
        self.assertFalse((top / "scifact-2026-11.json").exists())
        got = BR.accepted(str(ROOT))
        self.assertEqual(sum(len(v) for v in got.values()), len(self.files()))

    def test_every_name_comes_from_its_own_date_and_mac(self):
        seen = set()
        for b, items in BR.accepted(str(ROOT)).items():
            for name, env in items:
                date, mac, _hayfind = BR.BENCHMARKS[b]["readers"][(env["result_contract"], env["result_version"])][0](
                    env["result"])
                m = BR.FILE_NAME.fullmatch(name)
                self.assertEqual((m.group(1), m.group(2)), (date, BR.mac_part(mac["model"])), name)
                self.assertNotIn((b, name), seen)
                seen.add((b, name))
        self.assertEqual(len(seen), len(self.files()))

    def test_every_file_is_written_as_the_scripts_write_json(self):
        for p in self.files():
            raw = p.read_bytes()
            self.assertEqual(dump(json.loads(raw.decode("utf-8"))).encode("utf-8"), raw, p.name)

    def test_no_run_is_there_twice(self):
        seen = {}
        for b, items in BR.accepted(str(ROOT)).items():
            for name, env in items:
                runs = BR.runs_of(b, env["result"]) if b == "runner-speed" else [env["result"]]
                for r in runs:
                    key = BR.canonical(r)
                    self.assertNotIn(key, seen, "%s/%s holds a run %s holds" % (b, name, seen.get(key)))
                    seen[key] = "%s/%s" % (b, name)

    def test_the_files_and_the_page_are_ascii(self):
        for p in self.files() + [ROOT / "docs" / "benchmarks.md"]:
            text = p.read_bytes().decode("utf-8")
            if p.name == "benchmarks.md":                # but for the table scripts/bench_history.py writes: its arrows
                before, table = text.split("<!-- bench-history:start -->")
                text = before + table.split("<!-- bench-history:end -->")[1]
            self.assertEqual([c for c in text if (ord(c) > 126 and c != DEGREE) or (ord(c) < 32 and c != "\n")], [],
                             p.name)

    def test_every_conditions_block_is_a_published_one(self):
        for b, items in BR.accepted(str(ROOT)).items():
            for name, env in items:
                c = BR.conditions_of(env)
                if c is not None:
                    with self.subTest(file="%s/%s" % (b, name)):
                        self.assertEqual(BR._bench_conditions().check(c, public=True), [])

    def test_every_label_the_charts_make_from_these_files_fits_the_cap(self):
        longest = {}
        for b, items in BR.accepted(str(ROOT)).items():
            for name, env in items:
                for _order, label, _bar, _line in BR.reader_of(b, env["result_contract"], env["result_version"])[2](
                        env):
                    longest[b] = max(longest.get(b, 0), len(label))
                    self.assertLessEqual(len(label), BR.LABEL_MAX, (b, name, label))
        if any(items for items in BR.accepted(str(ROOT)).values()):
            self.assertTrue(longest)

    def test_each_envelope_follows_from_its_result(self):
        for b, items in BR.accepted(str(ROOT)).items():
            for name, env in items:
                with self.subTest(file=name):
                    r = env["result"]
                    self.assertEqual(env["benchmark"], b)
                    self.assertEqual((env["result_contract"], env["result_version"]), (r["contract"], r["version"]))
                    date, mac, hayfind = BR.BENCHMARKS[b]["readers"][(r["contract"], r["version"])][0](r)
                    self.assertEqual((env["date"], env["mac"], env["hayfind"]), (date, mac, hayfind))
                    shas = [x.get("script_sha256") for x in (BR.runs_of(b, r) if b == "runner-speed" else [r])]
                    if env["script_sha256"] is None:
                        self.assertEqual((b, env["attachment_sha256"], env["script_commit"]),
                                         ("scifact", BR.NOVEMBER_SET_SHA256, None))
                        self.assertEqual(shas, [None])
                    else:
                        self.assertTrue(BR.SHA256.fullmatch(env["script_sha256"]))
                        self.assertEqual(set(shas), {env["script_sha256"]})
                        self.assertTrue(re.fullmatch(r"[0-9a-f]{40}", env["script_commit"] or ""))

    def test_each_attachment_sha256_is_what_came_in(self):
        sets = {}
        for b, items in BR.accepted(str(ROOT)).items():
            for name, env in items:
                if b == "runner-speed":
                    self.assertEqual(env["attachment_sha256"], BR.sha256_of(dump(env["result"]).encode("utf-8")), name)
                else:
                    sets.setdefault((b, env["attachment_sha256"]), []).append(env["result"])
        for (b, sha), runs in sets.items():
            contract = BR.BENCHMARKS[b]["attachment"][0]
            doc = {"contract": contract, "version": 1, "runs": sorted(runs, key=lambda r: r["run"])}
            self.assertEqual(BR.sha256_of(dump(doc).encode("utf-8")), sha, b)
        if sets:
            self.assertIn(("scifact", BR.NOVEMBER_SET_SHA256), sets)
            self.assertEqual(len(sets[("scifact", BR.NOVEMBER_SET_SHA256)]), 3)

# ------------------------------------------------------------------ stand-in benchmark scripts


# The stand-in kit: combine copies run's fields (counting the rest as left out), refuses a name given with --refuse
# (exit 3), writes the pair with checks that follow from the runs and --same-weights, and exits 1 when a check
# failed (4 for the planned model), the file written all the same.
KIT_STANDIN = r'''import argparse, json, os, re, sys
FIELDS = ("contract", "version", "date", "script_sha256", "machine", "runner", "model", "rates", "notes")


def dump(doc):
    return json.dumps(doc, ensure_ascii=False, indent=1, sort_keys=True) + "\n"


def judge(r):
    return "slower" if r < 0.9 else "faster" if 1 / r < 0.9 else "about as fast"


def main():
    ap = argparse.ArgumentParser(prog="bench_runner_speed.py")
    sub = ap.add_subparsers(dest="cmd")
    c = sub.add_parser("combine")
    c.add_argument("--same-weights", choices=("yes", "no"))
    c.add_argument("--refuse", action="append", default=[])
    c.add_argument("--out", required=True)
    c.add_argument("runs", nargs="*")
    a = ap.parse_args()
    if any(len(n) < 3 for n in a.refuse):
        print("usage: --refuse takes names of 3 characters or more", file=sys.stderr)
        return 2
    runs, left = [], []
    for p in a.runs:
        text = open(p, encoding="utf-8").read()
        for n in a.refuse:
            if re.search(r"(?<![A-Za-z0-9])%s(?![A-Za-z0-9])" % re.escape(n), text, re.I):
                print("refused: %s holds a name; not combined" % os.path.basename(p), file=sys.stderr)
                return 3
        doc = json.loads(text)
        if doc.get("contract") != "hayfind-bench-runner-speed":
            print("failed: %s isn't a run file of this script" % os.path.basename(p), file=sys.stderr)
            return 1
        kept = {k: v for k, v in doc.items() if k in FIELDS}
        runs.append(kept)
        left.append(len(doc) - len(kept))
    x, y = runs
    checks = [{"check": "same_mac", "held": x["machine"] == y["machine"]},
              {"check": "same_weights", "held": a.same_weights != "no"},
              {"check": "long_answers", "held": "short" not in x.get("notes", []) + y.get("notes", [])}]
    overall = {}
    for m in ("prefill", "decode"):
        r = round(y["rates"][m] / x["rates"][m], 3)
        overall[m] = {"ratio": r, "verdict": judge(r) if all(c["held"] for c in checks) else "not comparable"}
    pair = {"contract": "hayfind-bench-runner-speed-pair", "version": 1, "first": x, "second": y, "checks": checks,
            "left_out": {"first": left[0], "second": left[1]}, "results": {"overall": overall},
            "same_weights_declared": a.same_weights}
    if os.path.lexists(a.out):
        print("refused: %s is there already" % os.path.basename(a.out), file=sys.stderr)
        return 3
    with open(a.out, "w", encoding="utf-8") as f:
        f.write(dump(pair))
    failed = not all(c["held"] for c in checks)
    print("wrote %s" % os.path.basename(a.out), file=sys.stderr)
    return (4 if x["model"]["id"] == "planned-model" else 1) if failed else 0


sys.exit(main())
'''

# The stand-in SciFact script: combine puts result.json files into one set in label order, refuses a name given with
# --refuse, and with --data a run that holds one of that folder's query texts.
SCIFACT_STANDIN = r'''import argparse, json, os, re, sys


def main():
    ap = argparse.ArgumentParser(prog="bench_scifact.py")
    sub = ap.add_subparsers(dest="cmd")
    c = sub.add_parser("combine")
    c.add_argument("--out", required=True)
    c.add_argument("--refuse", action="append", default=[])
    c.add_argument("--data")
    c.add_argument("results", nargs="+")
    a = ap.parse_args()
    texts = []
    if a.data:
        with open(os.path.join(a.data, "queries.jsonl"), encoding="utf-8") as f:
            texts = [json.loads(ln)["text"].lower() for ln in f if ln.strip()]
    runs = []
    for p in a.results:
        text = open(p, encoding="utf-8").read()
        for n in a.refuse:
            if re.search(r"(?<![A-Za-z0-9])%s(?![A-Za-z0-9])" % re.escape(n), text, re.I):
                print("bench: failed: run/result.json names a name; not combined", file=sys.stderr)
                return 1
        if any(t in text.lower() for t in texts):
            print("bench: failed: run/result.json holds the text of a query; not combined", file=sys.stderr)
            return 1
        runs.append(json.loads(text))
    runs.sort(key=lambda r: r["run"])
    with open(a.out, "w", encoding="utf-8") as f:
        json.dump({"contract": "hayfind-bench-scifact-set", "version": 1, "runs": runs}, f, ensure_ascii=False,
                  indent=1, sort_keys=True)
        f.write("\n")
    return 0


sys.exit(main())
'''

# The stand-in Belebele script: the SciFact stand-in's combine, writing a Belebele set.
BELEBELE_STANDIN = SCIFACT_STANDIN.replace('prog="bench_scifact.py"', 'prog="bench_belebele.py"').replace(
    '"hayfind-bench-scifact-set"', '"hayfind-bench-belebele-set"')

MAC = {"model": "Mac14,2", "chip": "Apple M2", "memory_gb": 16, "macos": "26.6"}
# A Belebele pair's version 2 parts in the runs the tests build: six questions, each measure from its ranks.
BELEBELE_V2_PAIR = {"exact": {"mrr": 0.4167, "recall@1": 0.3333, "recall@5": 0.5},
                    "fused": {"mrr": 0.9167, "recall@1": 0.8333, "recall@5": 1.0}}
BELEBELE_V2_RANKS = {"exact": [1, None, 1, None, 2, None], "fused": [1, 1, 1, 1, 2, 1]}
PAGE = """# Benchmarks

Text above the tables.

%s

%s

## How to rerun

Text below the tables.
""" % ("<!-- Written by scripts/benchmark_results.py page from the files in docs/benchmarks/. Edit those, not this "
       "part. -->", "<!-- End of the part scripts/benchmark_results.py page writes. -->")
QUERY = "do herons fold their wings at night"


def git_env(home):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(HOME=home, GIT_CONFIG_NOSYSTEM="1", GIT_AUTHOR_NAME="Stand In", GIT_AUTHOR_EMAIL="standin@example.com",
               GIT_COMMITTER_NAME="Stand In", GIT_COMMITTER_EMAIL="standin@example.com", GIT_TERMINAL_PROMPT="0")
    return env


def has_git():
    try:
        return subprocess.run(["git", "--version"], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              timeout=60).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


needs_git = unittest.skipUnless(has_git(), "check and add need git")


@needs_script
@needs_git
class Repo(unittest.TestCase):
    """A temporary repository with this benchmark_results.py, the two stand-in scripts and a page, on main."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="br-", dir="/tmp"))
        self.addCleanup(shutil.rmtree, str(self.tmp), True)
        self.home = self.tmp / "home"
        self.home.mkdir()
        self.root = self.tmp / "repo"
        (self.root / "scripts").mkdir(parents=True)
        (self.root / "docs").mkdir()
        shutil.copyfile(str(SCRIPT), str(self.root / "scripts" / "benchmark_results.py"))
        (self.root / "docs" / "benchmarks.md").write_text(PAGE, encoding="utf-8")
        self.git("init", "-q")
        self.git("symbolic-ref", "HEAD", "refs/heads/main")
        self.kit_sha = self.commit_script("bench_runner_speed.py", KIT_STANDIN)
        self.kit_commit = self.head()
        self.scifact_sha = self.commit_script("bench_scifact.py", SCIFACT_STANDIN)
        self.work = self.tmp / "in"
        self.work.mkdir()
        self.n = 0
        self.data = self.tmp / "data"
        self.data.mkdir()
        (self.data / "queries.jsonl").write_text(json.dumps({"_id": "1", "text": QUERY}) + "\n", encoding="utf-8")

    def git(self, *args):
        r = subprocess.run(["git", "-C", str(self.root)] + list(args), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                           env=git_env(str(self.home)), timeout=120)
        self.assertEqual(r.returncode, 0, r.stderr.decode("utf-8", "replace"))
        return r.stdout.decode("utf-8")

    def commit_script(self, name, text, message="a script"):
        (self.root / "scripts" / name).write_text(text, encoding="utf-8")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", message)
        return hashlib.sha256(text.encode("utf-8")).hexdigest()

    def head(self):
        return self.git("rev-parse", "HEAD").strip()

    # -- runs and the files combine writes

    def run_file(self, runner="ollama", date="2026-12-14", mac=None, sha=None, model=None, rates=None, **over):
        doc = {"contract": "hayfind-bench-runner-speed", "version": 1, "date": date, "script_sha256": sha or self.kit_sha,
               "machine": dict(mac or MAC), "runner": {"name": runner, "version": "0.40.19" if runner == "ollama"
                                                       else "1.0.16"},
               "model": {"id": model or ("qwen3.5:4b-nvfp4" if runner == "ollama" else
                                         "mlx-community/Qwen3.5-4B-nvfp4")},
               "rates": rates or ({"prefill": 1000.0, "decode": 50.0} if runner == "ollama" else
                                  {"prefill": 1420.0, "decode": 48.5}),
               "notes": []}
        doc.update(over)
        return doc

    def combine(self, script, args, inputs, out=None):
        """The stand-in's combine run on files of `inputs`, the file it wrote (or None) and its exit code."""
        self.n += 1
        d = self.work / ("c%d" % self.n)
        d.mkdir()
        paths = []
        for i, doc in enumerate(inputs, 1):
            sub = d / ("r%d" % i)
            sub.mkdir()
            p = sub / ("result.json" if script == "bench_scifact.py" else "run.json")
            p.write_text(json.dumps(doc), encoding="utf-8")
            paths.append(str(p))
        out = Path(out) if out else d / ("pair.json" if script == "bench_runner_speed.py" else "set.json")
        r = subprocess.run([sys.executable, "-I", "-B", str(self.root / "scripts" / script), "combine", "--out",
                            str(out)] + list(args) + paths, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                           timeout=120)
        return (out if out.is_file() else None), r.returncode

    def pair(self, a=None, b=None, args=()):
        out, _code = self.combine("bench_runner_speed.py", list(args), [a or self.run_file(),
                                                                       b or self.run_file("osaurus")])
        self.assertIsNotNone(out)
        return out

    def scifact_run(self, label, ended="2026-12-10", model="Mac14,2", sha=None, **over):
        r = {"contract": "hayfind-bench-scifact", "version": 1, "run": label, "fake_models": False,
             "started_utc": ended, "ended_utc": ended, "script_sha256": sha or self.scifact_sha,
             "machine": {"model": model, "chip": "Apple M2", "memory_gib": 16, "macos": "26.6"},
             "hayfind": {"wheel_sha256": "e" * 64, "version": "0.1.4"},
             "profile": {"tier": "small", "embedder": "f2llm-v2-0.6b", "reranker": None},
             "builds": [{"n": 1, "collect": {"wall_s": 30.0}, "embed": {"run_s": 270.0}}],
             "search": {"full": {"mode": "full", "modes_used": {"fast": 300}, "quality": {"ndcg@10": 0.7, "recall@10":
                                                                                         0.8},
                                 "cold": {"client_ms": 2690.0}, "warm": {"client_ms": {"p50": 110.0}}}}}
        r.update(over)
        return r

    def scifact_set(self, *runs):
        out, code = self.combine("bench_scifact.py", [], list(runs))
        self.assertIsNotNone(out, code)
        return out

    def scifact_run_2(self, label, ended="2026-12-12"):
        """A version 2 run, its search with the exact phase and the fused list beside it."""
        q = {"ndcg@10": 0.7, "recall@10": 0.8, "recall@50": 0.9, "mrr@10": 0.6}
        return self.scifact_run(
            label, ended=ended, version=2, hayfind={"wheel_sha256": "e" * 64, "version": "0.1.5"},
            search={"full": {"mode": "full", "modes_used": {"fast": 300}, "quality": q, "cold": {"client_ms": 2690.0},
                             "warm": {"client_ms": {"p50": 110.0}}},
                    "exact": {"mode": "exact", "modes_used": {"exact": 300},
                              "quality": {"ndcg@10": 0.5, "recall@10": 0.6, "recall@50": 0.7, "mrr@10": 0.45},
                              "cold": {"client_ms": 900.0}, "warm": {"client_ms": {"p50": 40.0}}}},
            fused={"of": "full", "quality": {"ndcg@10": 0.75, "recall@10": 0.85, "recall@50": 0.95, "mrr@10": 0.65},
                   "per_query": [{"qid": "1", "ndcg@10": 1.0, "recall@10": 1.0, "recall@50": 1.0, "mrr@10": 1.0}]})

    def belebele_run(self, label, version=1, date="2026-12-12", sha=None):
        m = {"mrr": 0.8056, "recall@1": 0.6667, "recall@5": 1.0}
        r = {"contract": "hayfind-bench-belebele", "version": version, "run": label, "fake_models": False,
             "date": date, "script_sha256": sha or self.belebele_sha,
             "machine": {"model": "Mac16,1", "chip": "Apple M4", "memory_gb": 48, "macos": "26.6"},
             "hayfind": {"wheel_sha256": None, "version": "0.1.4" if version == 1 else "0.1.5"},
             "models": {"tier": "small", "embedder": "f2llm-v2-0.6b", "reranker": None},
             "pairs": [{"pair": "en>en", "q_lang": "en", "p_lang": "en", "n": 6, "vectors": m, "reranked": None,
                        "drop": None, "ranks": {"vectors": [1, 2, 1, 1, 3, 1], "reranked": None}}],
             "notes": []}
        if version > 1:
            r["models"]["embedder_class"] = "example.Embedder"
            r["vectors_sha256"] = {"en": {"passages": "a" * 64, "questions": "b" * 64}}
            r["pairs"][0].update(copy.deepcopy(BELEBELE_V2_PAIR))
            r["pairs"][0]["ranks"].update(copy.deepcopy(BELEBELE_V2_RANKS))
        return r

    def belebele_set(self, *runs):
        out, code = self.combine("bench_belebele.py", [], list(runs))
        self.assertIsNotNone(out, code)
        return out

    # -- benchmark_results, in this process, on the temporary repository

    def options(self, path, ours=False, issue=None, author=None, credit=False, data=None, refuse=(), ref="main"):
        return SimpleNamespace(file=str(path), ours=ours, issue=issue, author=author, credit=credit,
                               data=None if data is None else str(data), refuse=list(refuse), ref=ref)

    def run_br(self, cmd, path=None, check=False, **kw):
        """(exit code, stdout, stderr) of benchmark_results' main on the temporary repository."""
        argv = [cmd]
        if cmd in ("check", "add"):
            o = self.options(path, **kw)
            argv.append(o.file)
            if o.ours:
                argv.append("--ours")
            if o.issue is not None:
                argv += ["--issue", str(o.issue)]
            if o.author is not None:
                argv += ["--author", o.author]
            if o.credit:
                argv.append("--credit")
            if o.data:
                argv += ["--data", o.data]
            for n in o.refuse:
                argv += ["--refuse", n]
            argv += ["--ref", o.ref]
        elif cmd == "uncredit":
            argv.append(str(path))
        elif check:
            argv.append("--check")
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = BR.main(argv, root=str(self.root))
            except SystemExit as e:
                code = e.code
        return code, out.getvalue(), err.getvalue()

    def files(self, benchmark):
        d = self.root / "docs" / "benchmarks" / benchmark
        return sorted(p.name for p in d.iterdir()) if d.is_dir() else []

    def envelope(self, benchmark, name):
        return json.loads((self.root / "docs" / "benchmarks" / benchmark / name).read_text(encoding="utf-8"))

    def page(self):
        return (self.root / "docs" / "benchmarks.md").read_text(encoding="utf-8")

# ------------------------------------------------------------------ check


class TestCheck(Repo):
    def test_a_pair_passes_and_names_the_commit_of_its_script(self):
        commit = self.kit_commit
        self.commit_script("other.txt", "a later commit that doesn't touch the kit\n")
        code, out, err = self.run_br("check", self.pair(), issue=12, author="octocat")
        self.assertEqual(code, 0, err)
        self.assertEqual(out, "ok: docs/benchmarks/runner-speed/2026-12-14-mac14-2-1.json (runner speed, Apple M2, "
                              "16 GB, Mac14,2, 2026-12-14, script %s)\n" % commit[:7])
        self.assertEqual(self.files("runner-speed"), [])                  # check writes nothing
        planned = BR.check(str(self.root), self.options(self.pair(), issue=12, author="octocat"), say=lambda s: None)
        self.assertEqual(planned[0][1]["script_commit"], commit)
        self.assertEqual(planned[0][1]["script_sha256"], self.kit_sha)

    def test_the_first_commit_that_holds_a_version_is_named(self):
        first = self.kit_commit
        self.commit_script("bench_runner_speed.py", KIT_STANDIN + "# changed\n")
        self.commit_script("bench_runner_speed.py", KIT_STANDIN, message="back as it was")
        self.assertEqual(BR.script_versions(str(self.root), "main", "scripts/bench_runner_speed.py")[self.kit_sha][0],
                         first)

    def test_the_options_the_pair_records_are_given_to_combine(self):
        p = self.pair(args=["--same-weights", "no"])             # a failed check: written, exit 1
        doc = json.loads(p.read_text(encoding="utf-8"))
        self.assertEqual(doc["same_weights_declared"], "no")
        code, _out, err = self.run_br("check", p, ours=True)
        self.assertEqual(code, 0, err)
        dropped = copy.deepcopy(doc)
        dropped["same_weights_declared"] = None                  # the same pair, its option dropped
        q = self.work / "dropped.json"
        q.write_text(dump(dropped), encoding="utf-8")
        code, _out, err = self.run_br("check", q, ours=True)
        self.assertEqual((code, err), (1, "failed: dropped.json isn't what combine writes from its own runs; send the "
                                          "file combine wrote, unchanged\n"))

    def test_a_written_pair_passes_whatever_combines_exit_code(self):
        a = self.run_file(model="planned-model", notes=["short"])
        b = self.run_file("osaurus", model="planned-model")
        out, code = self.combine("bench_runner_speed.py", [], [a, b])
        self.assertEqual(code, 4)
        code, _out, err = self.run_br("check", out, ours=True)
        self.assertEqual(code, 0, err)

    def test_a_pair_whose_only_difference_is_left_out_passes(self):
        a = self.run_file(extra_field="a value run doesn't write", other=1)
        out = self.pair(a=a)
        self.assertEqual(json.loads(out.read_text(encoding="utf-8"))["left_out"], {"first": 2, "second": 0})
        code, _out, err = self.run_br("check", out, ours=True)
        self.assertEqual(code, 0, err)

    def edited(self, path, change):
        doc = json.loads(Path(path).read_text(encoding="utf-8"))
        change(doc)
        q = self.work / ("edited-%d.json" % self.n)
        self.n += 1
        q.write_text(dump(doc), encoding="utf-8")
        return q

    def failed(self, path, want, code=1, **kw):
        kw = kw or {"ours": True}
        got = self.run_br("check", path, **kw)
        self.assertEqual((got[0], got[2]), (code, want + "\n"), got)
        self.assertEqual(self.files("runner-speed") + self.files("scifact"), [])

    def test_what_check_refuses(self):
        p = self.pair()

        def setp(doc, keys, value):
            for k in keys[:-1]:
                doc = doc[k]
            doc[keys[-1]] = value

        def checks_held(doc):
            doc["checks"][0]["held"] = False
        name = lambda q: os.path.basename(str(q))         # noqa: E731
        q = self.edited(p, checks_held)
        self.failed(q, "failed: %s isn't what combine writes from its own runs; send the file combine wrote, "
                       "unchanged" % name(q))
        q = self.edited(p, lambda d: d["first"].pop("script_sha256"))
        self.failed(q, "failed: %s doesn't say which version of its script made it; get the script again and run the "
                       "test again" % name(q))
        q = self.edited(p, lambda d: setp(d, ["second", "script_sha256"], "0" * 64))
        self.failed(q, "failed: %s holds runs made by two versions of the script; run them again with one" % name(q))
        edited_sha = hashlib.sha256((KIT_STANDIN + "# edited\n").encode("utf-8")).hexdigest()
        q = self.pair(a=self.run_file(sha=edited_sha), b=self.run_file("osaurus", sha=edited_sha))
        self.failed(q, "failed: pair.json was made by a version of scripts/bench_runner_speed.py that main never held; "
                       "get the script again, unchanged, and run the test again")
        q = self.pair(b=self.run_file("osaurus", mac=dict(MAC, model="Mac15,3")))
        self.failed(q, "failed: pair.json holds runs from more than one Mac")
        q = self.pair(a=self.run_file(mac=dict(MAC, model="mac")), b=self.run_file("osaurus", mac=dict(MAC, model="mac")))
        self.failed(q, "failed: pair.json doesn't name the Mac's model")
        q = self.pair(a=self.run_file("osaurus"), b=self.run_file("ollama"))
        self.failed(q, "failed: pair.json has Osaurus's run first; give combine Ollama's file first")
        q = self.pair(b=self.run_file("other"))
        self.failed(q, "failed: pair.json isn't Ollama against Osaurus")
        q = self.work / "run.json"
        q.write_text(dump(self.run_file()), encoding="utf-8")
        self.failed(q, "failed: run.json is one run's file; send the file combine wrote")
        q = self.edited(p, lambda d: d.update(version=2))
        self.failed(q, "failed: %s is hayfind-bench-runner-speed-pair version 2, which this copy of "
                       "benchmark_results.py doesn't take" % name(q))
        q = self.work / "notes.json"
        q.write_text("not JSON", encoding="utf-8")
        self.failed(q, "failed: notes.json can't be read as JSON, or is bigger than 5 MB")
        q.write_text(json.dumps({"x": "y" * (5 * 1000 * 1000)}), encoding="utf-8")
        self.failed(q, "failed: notes.json can't be read as JSON, or is bigger than 5 MB")

    def test_left_out_is_a_whole_count_for_each_run_or_the_file_is_refused(self):
        p = self.pair()
        msg = ("refused: %s holds something in left_out other than a count for each of its two runs; send the file "
               "combine wrote, unchanged")
        bad = (("a path", {"first": 0, "second": "/Users/example/x/plan.txt"}, {}),
               ("a question's text", {"first": QUERY, "second": 0}, {}),
               ("an object", {"first": {"kept": "a note"}, "second": 0}, {}),
               ("a third key", {"first": 0, "second": 0, "note": "kept"}, {}),
               ("a list", [0, 0], {}),
               ("the author's username", {"first": "octocat", "second": 0}, {"issue": 12, "author": "octocat"}),
               ("a bool", {"first": True, "second": 0}, {}),
               ("a negative", {"first": 0, "second": -1}, {}),
               ("a float", {"first": 1.5, "second": 0}, {}),
               ("a whole float", {"first": 2.0, "second": 0}, {}),
               ("one count only", {"first": 0}, {}))
        for what, value, kw in bad:
            with self.subTest(left_out=what):
                q = self.edited(p, lambda d, value=value: d.update(left_out=value))
                self.failed(q, msg % os.path.basename(str(q)), code=3, **(kw or {"ours": True}))
                self.assertEqual(self.run_br("add", q, **(kw or {"ours": True}))[0], 3)
                self.assertEqual(self.files("runner-speed"), [])
        for value in ({"first": 0, "second": 0}, {"first": 7, "second": 12}):    # within its run's values: passes
            q = self.edited(p, lambda d, value=value: d.update(left_out=value))
            code, _out, err = self.run_br("check", q, ours=True)
            self.assertEqual(code, 0, (value, err))

    def test_a_third_key_holding_a_whole_number_is_refused(self):
        p = self.pair()
        q = self.edited(p, lambda d: d.update(left_out={"first": 0, "second": 0, "third": 1}))
        self.failed(q, "refused: %s holds something in left_out other than a count for each of its two runs; send the "
                       "file combine wrote, unchanged" % os.path.basename(str(q)), code=3)
        self.assertEqual(self.run_br("add", q, ours=True)[0], 3)
        self.assertEqual(self.files("runner-speed"), [])

    def test_a_count_larger_than_the_values_its_run_holds_is_refused(self):
        def values(v):          # each value of a mapping and each item of a list, at any depth
            inner = list(v.values()) if isinstance(v, dict) else v if isinstance(v, list) else []
            return len(inner) + sum(values(x) for x in inner)
        p = self.pair()
        doc = json.loads(p.read_text(encoding="utf-8"))
        first, second = values(doc["first"]), values(doc["second"])
        # nine fields, and the four of machine, the two of runner, model's id and the two rates; notes is empty
        self.assertEqual((first, second), (18, 18))
        msg = ("refused: %s holds something in left_out other than a count for each of its two runs; send the file "
               "combine wrote, unchanged")
        for value in ({"first": first + 1, "second": 0}, {"first": 0, "second": second + 1},
                      {"first": 10 ** 30, "second": 0}):
            with self.subTest(left_out=value):
                q = self.edited(p, lambda d, value=value: d.update(left_out=value))
                self.failed(q, msg % os.path.basename(str(q)), code=3)
                self.assertEqual(self.run_br("add", q, ours=True)[0], 3)
                self.assertEqual(self.files("runner-speed"), [])
        q = self.edited(p, lambda d: d.update(left_out={"first": first, "second": second}))
        code, _out, err = self.run_br("check", q, ours=True)
        self.assertEqual(code, 0, err)

    def test_a_version_ref_never_held_is_refused(self):
        self.git("checkout", "-q", "-b", "side")
        sha = self.commit_script("bench_runner_speed.py", KIT_STANDIN + "# on a side branch\n")
        self.git("checkout", "-q", "main")
        p = self.pair(a=self.run_file(sha=sha), b=self.run_file("osaurus", sha=sha))
        self.failed(p, "failed: pair.json was made by a version of scripts/bench_runner_speed.py that main never held; "
                       "get the script again, unchanged, and run the test again")
        self.assertEqual(self.run_br("check", p, ours=True, ref="side")[0], 0)

    def test_a_name_given_with_refuse_is_combines_refusal(self):
        p = self.pair(a=self.run_file(notes=["made on bench-host-77"]))
        self.failed(p, "refused: first.json holds a name; not combined", code=3, ours=True, refuse=["bench-host-77"])

    def test_the_authors_username_without_credit(self):
        p = self.pair(a=self.run_file(notes=["kept by octocat"]))
        self.failed(p, "refused: pair.json holds the issue author's username; check it with --credit only if the "
                       "report asked for credit", code=3, issue=12, author="octocat")
        code, out, err = self.run_br("check", p, issue=12, author="octocat", credit=True)
        self.assertEqual(code, 0, err)
        self.assertNotIn("octocat", out + err)
        code, out, err = self.run_br("check", p, issue=12, author="octocat")
        self.assertNotIn("octocat", out + err)

    def test_a_username_too_short_to_look_for_goes_with_credit_only(self):
        p = self.pair(a=self.run_file(notes=["kept by ab"]))
        for author in ("ab", "q"):
            got = self.run_br("check", p, issue=12, author=author)
            self.assertEqual((got[0], got[2]), (2, "usage: --author shorter than 3 characters can't be looked for in "
                                                   "the file, so it goes with --credit only\n"), author)
        code, out, err = self.run_br("check", p, issue=12, author="ab", credit=True)
        self.assertEqual(code, 0, err)

    def test_a_refusal_for_another_reason_too_is_passed_on_as_combine_gave_it_without_the_username(self):
        p = self.pair(a=self.run_file(notes=["kept by octocat"]))
        doc = json.loads(p.read_text(encoding="utf-8"))
        doc["first"]["contract"] = "another-contract"
        p.write_text(dump(doc), encoding="utf-8")
        self.failed(p, "failed: first.json isn't a run file of this script", issue=12, author="octocat")

    def test_a_result_already_in(self):
        p = self.pair()
        self.assertEqual(self.run_br("add", p, ours=True)[0], 0)
        self.failed_again = self.run_br("check", p, ours=True)
        self.assertEqual(self.failed_again[0], 1)
        self.assertEqual(self.failed_again[2], "failed: pair.json is in docs/benchmarks/ already, as "
                                               "runner-speed/2026-12-14-mac14-2-1.json\n")
        # a new pair that reuses one of its runs is refused the same way
        q = self.pair(b=self.run_file("osaurus", rates={"prefill": 900.0, "decode": 40.0}))
        self.assertEqual(self.run_br("check", q, ours=True)[2], "failed: pair.json is in docs/benchmarks/ already, "
                                                                "as runner-speed/2026-12-14-mac14-2-1.json\n")

    def test_the_options(self):
        p = self.pair()
        for kw, want in (({}, "usage: give --ours, or --issue with --author"),
                         ({"ours": True, "issue": 12, "author": "octocat"}, "usage: give --ours, or --issue with --author"),
                         ({"issue": 12}, "usage: give --ours, or --issue with --author"),
                         ({"author": "octocat"}, "usage: give --ours, or --issue with --author"),
                         ({"issue": 12, "author": "a_b"}, "usage: give --ours, or --issue with --author"),
                         ({"ours": True, "credit": True}, "usage: --credit goes with --issue only"),
                         ({"ours": True, "data": self.data}, "usage: a SciFact file needs --data, and only a SciFact "
                                                             "file takes it")):
            got = self.run_br("check", p, **kw)
            self.assertEqual((got[0], got[2]), (2, want + "\n"), kw)

    def test_a_scifact_set_needs_data_and_it_reaches_combine(self):
        s = self.scifact_set(self.scifact_run("b-t1"), self.scifact_run("a-t1"))
        got = self.run_br("check", s, ours=True)
        self.assertEqual((got[0], got[2]), (2, "usage: a SciFact file needs --data, and only a SciFact file takes "
                                               "it\n"))
        code, out, err = self.run_br("check", s, ours=True, data=self.data)
        self.assertEqual(code, 0, err)
        self.assertEqual([ln.split(" ")[1] for ln in out.splitlines()],
                         ["docs/benchmarks/scifact/2026-12-10-mac14-2-1.json",
                          "docs/benchmarks/scifact/2026-12-10-mac14-2-2.json"])
        bad = self.scifact_set(self.scifact_run("c-t1", notes=[QUERY]))
        got = self.run_br("check", bad, ours=True, data=self.data)
        self.assertEqual((got[0], got[2]), (1, "bench: failed: run/result.json holds the text of a query; not "
                                               "combined\n"))

    def test_a_scifact_set_from_two_macs_is_refused(self):
        s = self.scifact_set(self.scifact_run("a-t1"), self.scifact_run("b-t1", model="Mac15,3"))
        self.failed(s, "failed: set.json holds runs from more than one Mac", ours=True, data=self.data)

    def test_the_pinned_set_passes_without_data_and_one_byte_changed_doesnt(self):
        runs = [self.scifact_run("a-t1", model="Mac15,3"), self.scifact_run("b-t1")]   # two Macs, as November's
        for r in runs:
            r.pop("script_sha256")
        s = self.scifact_set(*runs)
        raw = s.read_bytes()
        self.patch_br("NOVEMBER_SET_SHA256", hashlib.sha256(raw).hexdigest())
        self.patch_br("NOVEMBER_SCRIPT_SHA256", self.scifact_sha)
        code, out, err = self.run_br("check", s, ours=True)
        self.assertEqual(code, 0, err)
        self.assertEqual(len(out.splitlines()), 2)
        planned = BR.check(str(self.root), self.options(s, ours=True), say=lambda x: None)
        self.assertEqual([(e["script_sha256"], e["script_commit"]) for _r, e in planned], [(None, None)] * 2)
        changed = self.work / "set.json"
        changed.write_bytes(raw.replace(b'"ndcg@10": 0.7', b'"ndcg@10": 0.8', 1))
        self.assertNotEqual(changed.read_bytes(), raw)
        got = self.run_br("check", changed, ours=True)
        self.assertEqual((got[0], got[2]), (2, "usage: a SciFact file needs --data, and only a SciFact file takes "
                                               "it\n"))
        got = self.run_br("check", changed, ours=True, data=self.data)
        self.assertEqual((got[0], got[2]), (1, "failed: set.json doesn't say which version of its script made it; "
                                               "get the script again and run the test again\n"))

    def patch_br(self, name, value):
        old = getattr(BR, name)
        setattr(BR, name, value)
        self.addCleanup(setattr, BR, name, old)

# ------------------------------------------------------------------ add, uncredit and page


class TestAdd(Repo):
    def test_a_pair_is_one_file_and_a_second_on_the_same_day_and_mac_gets_2(self):
        code, out, err = self.run_br("add", self.pair(), issue=12, author="octocat")
        self.assertEqual(code, 0, err)
        self.assertEqual(out.splitlines()[1:], ["wrote docs/benchmarks/runner-speed/2026-12-14-mac14-2-1.json",
                                                "wrote docs/benchmarks.md"])
        q = self.pair(a=self.run_file(rates={"prefill": 990.0, "decode": 51.0}),
                      b=self.run_file("osaurus", date="2026-12-13"))
        code, _out, err = self.run_br("add", q, issue=13, author="octocat")
        self.assertEqual(code, 0, err)
        self.assertEqual(self.files("runner-speed"), ["2026-12-14-mac14-2-1.json", "2026-12-14-mac14-2-2.json"])
        env = self.envelope("runner-speed", "2026-12-14-mac14-2-2.json")
        self.assertEqual({k: env[k] for k in ("benchmark", "date", "mac", "source", "issue", "credit", "hayfind",
                                                "result_contract", "result_version")},
                         {"benchmark": "runner-speed", "date": "2026-12-14", "mac": MAC, "source": "issue",
                          "issue": 13, "credit": None, "hayfind": None, "result_contract": PAIR_CONTRACT,
                          "result_version": 1})
        self.assertEqual(env["result"], json.loads(q.read_text(encoding="utf-8")))
        self.assertEqual(env["attachment_sha256"], hashlib.sha256(q.read_bytes()).hexdigest())

    def test_a_removed_files_number_is_never_used_again(self):
        self.assertEqual(self.run_br("add", self.pair(), ours=True)[0], 0)
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "a result")
        self.git("rm", "-q", "docs/benchmarks/runner-speed/2026-12-14-mac14-2-1.json")
        self.git("commit", "-q", "-m", "taken out")
        code, _out, err = self.run_br("add", self.pair(a=self.run_file(rates={"prefill": 990.0, "decode": 51.0})),
                                      ours=True)
        self.assertEqual(code, 0, err)
        self.assertEqual(self.files("runner-speed"), ["2026-12-14-mac14-2-2.json"])

    def test_a_set_is_a_file_per_run_in_label_order(self):
        s = self.scifact_set(self.scifact_run("b-t1"), self.scifact_run("a-t1", ended="2026-12-11"),
                             self.scifact_run("c-t1"))
        code, out, err = self.run_br("add", s, ours=True, data=self.data)
        self.assertEqual(code, 0, err)
        self.assertEqual([ln for ln in out.splitlines() if ln.startswith("wrote docs/benchmarks/")],
                         ["wrote docs/benchmarks/scifact/2026-12-11-mac14-2-1.json",
                          "wrote docs/benchmarks/scifact/2026-12-10-mac14-2-1.json",
                          "wrote docs/benchmarks/scifact/2026-12-10-mac14-2-2.json"])
        self.assertEqual([self.envelope("scifact", n)["result"]["run"] for n in self.files("scifact")],
                         ["b-t1", "c-t1", "a-t1"])
        sha = hashlib.sha256(s.read_bytes()).hexdigest()
        self.assertEqual({self.envelope("scifact", n)["attachment_sha256"] for n in self.files("scifact")}, {sha})

    @unittest.skipUnless((ROOT / "scripts" / "bench_belebele.py").is_file(), "the Belebele script is in a work tree")
    def test_a_belebele_set_the_real_combine_wrote_is_a_file_per_run_with_its_rows(self):
        real = (ROOT / "scripts" / "bench_belebele.py").read_text(encoding="utf-8")
        sha = self.commit_script("bench_belebele.py", real)
        version = int(re.search(r"^SCRIPT_VERSION = (\d+)", real, re.M).group(1))
        self.assertIn(version, (1, 2))           # the runs below are written as each version's result is

        def run(label, emb, rr):
            m = {"mrr": 0.8056, "recall@1": 0.6667, "recall@5": 1.0}
            r = {"contract": "hayfind-bench-belebele", "version": version, "run": label, "fake_models": False,
                 "date": "2026-12-04", "wall_s": 12.5, "script_sha256": sha,
                 "machine": {"model": "Mac16,1", "chip": "Apple M4", "memory_gb": 48, "macos": "26.6"},
                 "hayfind": {"wheel_sha256": None, "version": "0.1.4"},
                 "dataset": {"repo": "facebook/belebele",
                             "revision": "7899cdfa4e1e0d733fd77c848e2c273cb1d32be2", "licence": "CC BY-SA 4.0",
                             "files": {"en": "a" * 64}, "hashes_match": "match", "questions": 6, "passages": 3,
                             "questions_sha256": "b" * 64},
                 "models": {"tier": label, "embedder": emb, "reranker": rr, "depth": 20},
                 "pairs": [{"pair": "en>en", "q_lang": "en", "p_lang": "en", "n": 6, "vectors": m,
                            "reranked": m if rr else None, "drop": None,
                            "ranks": {"vectors": [1, 2, 1, 1, 3, 1],
                                      "reranked": [1, 2, 1, 1, 3, 1] if rr else None}}],
                 "notes": []}
            if version == 2:
                r["models"]["embedder_class"] = "example.Embedder"
                r["vectors_sha256"] = {"en": {"passages": "c" * 64, "questions": "d" * 64}}
                r["pairs"][0].update(copy.deepcopy(BELEBELE_V2_PAIR))
                r["pairs"][0]["ranks"].update(copy.deepcopy(BELEBELE_V2_RANKS))
            return r
        paths = []
        for i, r in enumerate((run("large", "nemotron3-8b", "nemotron35-rerank-8b"),
                               run("small", "f2llm-v2-0.6b", None))):
            d = self.work / ("bb-%d" % i)
            d.mkdir()
            (d / "result.json").write_text(json.dumps(r), encoding="utf-8")
            paths.append(str(d / "result.json"))
        out = self.work / "belebele-set.json"
        r = subprocess.run([sys.executable, "-I", "-B", str(self.root / "scripts" / "bench_belebele.py"), "combine",
                            "--out", str(out)] + paths, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=120)
        self.assertEqual(r.returncode, 0, r.stderr.decode("utf-8", "replace"))
        code, _out, err = self.run_br("add", out, ours=True)
        self.assertEqual(code, 0, err)
        self.assertEqual(self.files("belebele"), ["2026-12-04-mac16-1-1.json", "2026-12-04-mac16-1-2.json"])
        self.assertEqual(self.envelope("belebele", "2026-12-04-mac16-1-1.json")["script_sha256"], sha)
        page = self.page()
        fused, none = ("", "") if version == 1 else (" 0.917 | 0.833 | 1.000 |", " - | - | - |")
        self.assertIn("| [2026-12-04](benchmarks/belebele/2026-12-04-mac16-1-1.json) | Apple M4, 48 GB, Mac16,1 | "
                      "0.1.4 | `nemotron3-8b` and `nemotron35-rerank-8b` | English, English | 0.806 | 0.667 | 1.000 |"
                      "%s ours |" % none, page)
        self.assertIn("| [2026-12-04](benchmarks/belebele/2026-12-04-mac16-1-2.json) | Apple M4, 48 GB, Mac16,1 | "
                      "0.1.4 | `f2llm-v2-0.6b` | English, English | 0.806 | 0.667 | 1.000 |%s ours |" % fused, page)
        self.assertEqual(self.run_br("page", check=True)[0], 0)

    def test_it_never_writes_over_a_file(self):
        self.assertEqual(self.run_br("add", self.pair(), ours=True)[0], 0)
        before = (self.root / "docs" / "benchmarks" / "runner-speed" / "2026-12-14-mac14-2-1.json").read_bytes()
        old = BR.next_number
        BR.next_number = lambda *a: 1
        self.addCleanup(setattr, BR, "next_number", old)
        with self.assertRaises(FileExistsError):
            self.run_br("add", self.pair(a=self.run_file(rates={"prefill": 990.0, "decode": 51.0}),
                                         b=self.run_file("osaurus", rates={"prefill": 1400.0, "decode": 48.0})),
                        ours=True)
        self.assertEqual((self.root / "docs" / "benchmarks" / "runner-speed" / "2026-12-14-mac14-2-1.json")
                         .read_bytes(), before)

    def test_credit_only_with_credit_and_issue(self):
        self.assertEqual(self.run_br("add", self.pair(), ours=True, credit=True)[0], 2)
        self.assertEqual(self.files("runner-speed"), [])
        self.assertEqual(self.run_br("add", self.pair(), issue=12, author="octocat", credit=True)[0], 0)
        env = self.envelope("runner-speed", "2026-12-14-mac14-2-1.json")
        self.assertEqual((env["source"], env["issue"], env["credit"]), ("issue", 12, "octocat"))
        self.assertIn("| [#12](https://github.com/RazorII/hayfind/issues/12), octocat |", self.page())
        code, _o, err = self.run_br("add", self.pair(a=self.run_file(rates={"prefill": 990.0, "decode": 51.0}),
                                                     b=self.run_file("osaurus", rates={"prefill": 1400.0,
                                                                                       "decode": 48.0})),
                                    ours=True)
        self.assertEqual(code, 0, err)
        env = self.envelope("runner-speed", "2026-12-14-mac14-2-2.json")
        self.assertEqual((env["source"], env["issue"], env["credit"]), ("ours", None, None))

    def test_it_changes_only_the_generated_part_of_the_page(self):
        before = self.page()
        self.assertEqual(self.run_br("add", self.pair(), ours=True)[0], 0)
        after = self.page()
        a, b = before.index(BR.BEGIN), before.index(BR.END) + len(BR.END)
        c, d = after.index(BR.BEGIN), after.index(BR.END) + len(BR.END)
        self.assertEqual((before[:a], before[b:]), (after[:c], after[d:]))
        self.assertNotEqual(before, after)

    def test_add_writes_nothing_without_the_markers(self):
        (self.root / "docs" / "benchmarks.md").write_text("# Benchmarks\n", encoding="utf-8")
        got = self.run_br("add", self.pair(), ours=True)
        self.assertEqual((got[0], got[2]), (1, "failed: docs/benchmarks.md needs each of its two markers once\n"))
        self.assertEqual(self.files("runner-speed"), [])


class TestUncredit(Repo):
    def test_it_takes_the_username_out_and_nothing_else(self):
        self.assertEqual(self.run_br("add", self.pair(), issue=12, author="octocat", credit=True)[0], 0)
        path = self.root / "docs" / "benchmarks" / "runner-speed" / "2026-12-14-mac14-2-1.json"
        before = json.loads(path.read_text(encoding="utf-8"))
        code, out, err = self.run_br("uncredit", path)
        self.assertEqual(code, 0, err)
        self.assertEqual(out, "wrote docs/benchmarks/runner-speed/2026-12-14-mac14-2-1.json (the username taken "
                              "out)\nwrote docs/benchmarks.md\n")
        after = json.loads(path.read_text(encoding="utf-8"))
        self.assertIsNone(after.pop("credit"))
        before.pop("credit")
        self.assertEqual(after, before)
        self.assertNotIn("octocat", self.page())
        self.assertIn("| [#12](https://github.com/RazorII/hayfind/issues/12) |", self.page())
        got = self.run_br("uncredit", path)
        self.assertEqual((got[0], got[2]), (1, "failed: docs/benchmarks/runner-speed/2026-12-14-mac14-2-1.json holds "
                                               "no username\n"))

    def credited(self, author, notes):
        """A pair whose first run's notes are `notes`, added with `author`'s credit; its path and page."""
        p = self.pair(a=self.run_file(notes=notes))
        self.assertEqual(self.run_br("add", p, issue=12, author=author, credit=True)[0], 0)
        path = self.root / "docs" / "benchmarks" / "runner-speed" / "2026-12-14-mac14-2-1.json"
        return path, path.read_bytes(), self.page()

    def test_a_file_whose_run_holds_the_username_keeps_its_credit(self):
        path, raw, page = self.credited("octocat", ["kept by OctoCat"])
        got = self.run_br("uncredit", path)
        self.assertEqual(got, (3, "", "refused: docs/benchmarks/runner-speed/2026-12-14-mac14-2-1.json holds the "
                                      "author's username in its run; take the file out instead\n"))
        self.assertEqual((path.read_bytes(), self.page()), (raw, page))

    def test_the_username_is_looked_for_as_a_whole_word(self):
        path, _raw, _page = self.credited("octocat", ["kept by octocats and octocat2"])
        code, _out, err = self.run_br("uncredit", path)
        self.assertEqual(code, 0, err)
        self.assertIsNone(json.loads(path.read_text(encoding="utf-8"))["credit"])

    def test_a_username_too_short_to_look_for_keeps_its_credit(self):
        path, raw, page = self.credited("ab", [])
        got = self.run_br("uncredit", path)
        self.assertEqual(got, (3, "", "refused: the username in "
                                      "docs/benchmarks/runner-speed/2026-12-14-mac14-2-1.json is too short to look "
                                      "for in its run; take the file out instead\n"))
        self.assertEqual((path.read_bytes(), self.page()), (raw, page))


class TestPage(Repo):
    def test_check_fails_on_an_edited_cell_and_an_edited_file(self):
        self.assertEqual(self.run_br("add", self.pair(), ours=True)[0], 0)
        self.assertEqual(self.run_br("page", check=True)[0], 0)
        want = (1, "failed: docs/benchmarks.md doesn't show what docs/benchmarks/ holds; run python3 "
                   "scripts/benchmark_results.py page\n")
        text = self.page()
        self.assertEqual(text.count("| 1.42, faster |"), 1)
        (self.root / "docs" / "benchmarks.md").write_text(text.replace("| 1.42, faster |", "| 1.50, faster |"),
                                                          encoding="utf-8")
        got = self.run_br("page", check=True)
        self.assertEqual((got[0], got[2]), want)
        (self.root / "docs" / "benchmarks.md").write_text(text, encoding="utf-8")
        path = self.root / "docs" / "benchmarks" / "runner-speed" / "2026-12-14-mac14-2-1.json"
        env = json.loads(path.read_text(encoding="utf-8"))
        env["result"]["results"]["overall"]["prefill"]["ratio"] = 1.5
        path.write_text(dump(env), encoding="utf-8")
        got = self.run_br("page", check=True)
        self.assertEqual((got[0], got[2]), want)
        self.assertEqual(self.run_br("page")[:2], (0, "wrote docs/benchmarks.md\n"))
        self.assertIn("| 1.50, faster |", self.page())
        self.assertEqual(self.run_br("page", check=True)[0], 0)

    def test_the_tables_as_page_writes_them(self):
        self.assertEqual(self.run_br("add", self.pair(), issue=12, author="octocat", credit=True)[0], 0)
        a = self.run_file(model="qwen3.8:27b-mxfp8", rates={"prefill": 1000.0, "decode": 50.0}, notes=["short"])
        b = self.run_file("osaurus", model="osaurusai/Qwen3.8-27B-mxfp8", rates={"prefill": 910.0, "decode": 40.0})
        self.assertEqual(self.run_br("add", self.pair(a=a, b=b), issue=13, author="octocat")[0], 0)
        s = self.scifact_set(self.scifact_run("a-t1"))
        self.assertEqual(self.run_br("add", s, ours=True, data=self.data)[0], 0)
        text = self.page()
        part = text[text.index(BR.BEGIN):text.index(BR.END) + len(BR.END)]
        self.assertEqual(part, "\n".join([
            BR.BEGIN, "", "### SciFact", "",
            "Each row is one search mode of one run. Index time is the first build's collect and embed. Search "
            "times up to hayfind 0.1.7 are rounded up, as Across releases says."]
            + block("scifact", ["f2llm-v2-0.6b (tier 1)"], "1", ["0.700"]) + ["",
            BR.SCIFACT_HEAD[0], BR.SCIFACT_HEAD[1],
            "| [2026-12-10](benchmarks/scifact/2026-12-10-mac14-2-1.json) | Apple M2, 16 GB, Mac14,2 | 26.6 | 0.1.4 | "
            "`f2llm-v2-0.6b` | fast | 0.700 | 0.800 | 5.0 min | 2.69 s | 0.11 s | ours |", "",
            "### Runner speed", "",
            "Each row is one pair. Prefill and Decode are its Overall rows: Osaurus's rate over Ollama's, then the "
            "verdict, as", "[docs/runner-speed.md](runner-speed.md#reading-the-table) says."]
            + block("runner-speed", ["4B prefill (Osaurus 1.0.16 on M2 16 GB)", "4B decode (Osaurus 1.0.16 on M2 16 GB)"],
                    "1.5", ["1.420", "0.970"], ["1.000", "1.000"]) + ["",
            BR.RUNNER_SPEED_HEAD[0], BR.RUNNER_SPEED_HEAD[1],
            "| [2026-12-14](benchmarks/runner-speed/2026-12-14-mac14-2-1.json) | Apple M2, 16 GB, Mac14,2 | 26.6 | 4B | "
            "0.40.19 | 1.0.16 | 3 of 3 | 1.42, faster | 0.97, about as fast | "
            "[#12](https://github.com/RazorII/hayfind/issues/12), octocat |",
            "| [2026-12-14](benchmarks/runner-speed/2026-12-14-mac14-2-2.json) | Apple M2, 16 GB, Mac14,2 | 26.6 | "
            "27B MXFP8 | 0.40.19 | 1.0.16 | 2 of 3 | 0.91, not comparable | 0.80, not comparable | "
            "[#13](https://github.com/RazorII/hayfind/issues/13) |", "", BR.END]))
        self.assertNotIn(BR.PRE_RELEASE, text)

    def test_markup_in_a_scifact_run_reaches_the_page_as_plain_text(self):
        run = self.scifact_run("a-t1", machine={"model": "Mac14,2", "chip": "[a link](https://example.com) <b>M2</b>",
                                                "memory_gib": 16, "macos": "26.6"},
                               profile={"tier": "small", "embedder": "f`<b>x</b>` [a link](https://example.com)",
                                        "reranker": None})
        self.assertEqual(self.run_br("add", self.scifact_set(run), ours=True, data=self.data)[0], 0)
        text = self.page()
        self.assertIn(r"| \[a link\](https\://example.com) \<b\>M2\</b\>, 16 GB, Mac14,2 | 26.6 | 0.1.4 | "
                      "``f`<b>x</b>` [a link](https://example.com)`` | fast |", text)
        self.assertNotIn("| [a link]", text)
        self.assertNotIn(" <b>M2", text)
        self.assertEqual(self.run_br("page", check=True)[0], 0)

    def test_the_pre_release_sentence_is_a_paragraph_of_its_own(self):
        run = self.scifact_run("a-t1", hayfind={"wheel_sha256": "e" * 64, "version": "0.0.0"})
        self.assertEqual(self.run_br("add", self.scifact_set(run), ours=True, data=self.data)[0], 0)
        self.assertIn("\n".join(["### SciFact", "", BR.BENCHMARKS["scifact"]["tables"][1][0][0]]
                                + block("scifact", ["f2llm-v2-0.6b (tier 1)"], "1", ["0.700"])
                                + ["", BR.PRE_RELEASE, "", BR.SCIFACT_HEAD[0]]), self.page())

    def test_no_result_yet_and_a_heading_only_with_its_script(self):
        self.assertEqual(self.run_br("page")[0], 0)
        text = self.page()
        self.assertEqual(text.count(BR.NO_RESULT), 2)
        self.git("rm", "-q", "scripts/bench_scifact.py")
        self.assertEqual(self.run_br("page")[0], 0)
        self.assertNotIn("### SciFact", self.page())
        self.assertEqual(self.page().count(BR.NO_RESULT), 1)

    def test_a_second_version_starts_a_table_of_its_own_above_the_first(self):
        self.assertEqual(self.run_br("add", self.pair(), ours=True)[0], 0)
        spec = BR.BENCHMARKS["runner-speed"]
        readers = dict(spec["readers"])
        readers[(PAIR_CONTRACT, 2)] = readers[(PAIR_CONTRACT, 1)]
        tables = dict(spec["tables"])
        tables[2] = tables[1]
        for key, value in (("readers", readers), ("tables", tables)):
            self.addCleanup(spec.__setitem__, key, spec[key])
            spec[key] = value
        path = self.root / "docs" / "benchmarks" / "runner-speed" / "2026-12-14-mac14-2-1.json"
        env = json.loads(path.read_text(encoding="utf-8"))
        env["result"]["version"] = env["result_version"] = 2
        (path.parent / "2026-12-15-mac14-2-1.json").write_text(dump(dict(env, date="2026-12-15")), encoding="utf-8")
        self.assertEqual(self.run_br("page")[0], 0)
        text = self.page()
        two, one = text.index("#### Version 2\n"), text.index("#### Version 1\n")
        self.assertLess(two, one)
        self.assertLess(two, text.index("2026-12-15-mac14-2-1.json"))
        self.assertLess(text.index("2026-12-15-mac14-2-1.json"), one)
        self.assertLess(one, text.index("2026-12-14-mac14-2-1.json"))

    def test_what_page_refuses(self):
        self.assertEqual(self.run_br("add", self.pair(), ours=True)[0], 0)
        top = self.root / "docs" / "benchmarks"
        path = top / "runner-speed" / "2026-12-14-mac14-2-1.json"
        moved = top / "runner-speed" / "2026-12-13-mac14-2-1.json"
        path.rename(moved)
        got = self.run_br("page")
        self.assertEqual((got[0], got[2]), (1, "failed: docs/benchmarks/runner-speed/2026-12-13-mac14-2-1.json isn't "
                                               "named by its own date and Mac\n"))
        moved.rename(path)
        (top / "notes.txt").write_text("a note\n", encoding="utf-8")
        got = self.run_br("page")
        self.assertEqual((got[0], got[2]), (1, "failed: docs/benchmarks/notes.txt isn't a benchmark's file\n"))
        (top / "notes.txt").unlink()
        # The releases' history and its chart (scripts/bench_history.py) lie there too, as files and nothing else.
        for name in ("history.json", "history.svg"):
            (top / name).write_text("x\n", encoding="utf-8")
            self.assertEqual(self.run_br("page")[0], 0, name)
            (top / name).unlink()
            (top / name).mkdir()
            got = self.run_br("page")
            self.assertEqual((got[0], got[2]), (1, "failed: docs/benchmarks/%s isn't a benchmark's file\n" % name))
            (top / name).rmdir()
        env = json.loads(path.read_text(encoding="utf-8"))
        for change in ({"credit": "[a](https://example.com)"}, {"source": "issue"}, {"benchmark": "scifact"},
                       {"result_version": 9}):
            path.write_text(dump(dict(env, **change)), encoding="utf-8")
            got = self.run_br("page")
            self.assertEqual((got[0], got[2]), (1, "failed: docs/benchmarks/runner-speed/2026-12-14-mac14-2-1.json "
                                                   "isn't a benchmark's file\n"), change)
        (self.root / "docs" / "benchmarks.md").write_text(PAGE + PAGE, encoding="utf-8")
        got = self.run_br("page")
        self.assertEqual((got[0], got[2]), (1, "failed: docs/benchmarks.md needs each of its two markers once\n"))


class TestVersionTwo(Repo):
    """SciFact and Belebele runs of version 2 beside version 1's, through the stand-in combines."""

    def setUp(self):
        Repo.setUp(self)
        self.belebele_sha = self.commit_script("bench_belebele.py", BELEBELE_STANDIN)

    def test_the_belebele_stand_in_writes_a_belebele_set(self):
        self.assertEqual(BELEBELE_STANDIN.count("bench_belebele.py"), 1)
        self.assertEqual(BELEBELE_STANDIN.count("hayfind-bench-belebele-set"), 1)
        self.assertNotIn("scifact", BELEBELE_STANDIN)

    def test_check_reruns_a_version_2_combine_of_each_benchmark(self):
        for benchmark, s, data, sha in (
                ("scifact", self.scifact_set(self.scifact_run_2("b-t2")), self.data, self.scifact_sha),
                ("belebele", self.belebele_set(self.belebele_run("b-small", 2)), None, self.belebele_sha)):
            with self.subTest(benchmark=benchmark):
                code, out, err = self.run_br("check", s, ours=True, data=data)
                self.assertEqual(code, 0, err)
                self.assertRegex(out, r"\Aok: docs/benchmarks/%s/2026-12-12-mac1[46]-[12]-1\.json \(%s, Apple M[24], "
                                      r"(16|48) GB, Mac1[46],[12], 2026-12-12, script [0-9a-f]{7}\)\n\Z"
                                 % (benchmark, BR.BENCHMARKS[benchmark]["title"]))
                planned = BR.check(str(self.root), self.options(s, ours=True, data=data), say=lambda x: None)
                self.assertEqual([(e["result_contract"], e["result_version"], e["script_sha256"]) for _r, e in planned],
                                 [(BR.BENCHMARKS[benchmark]["run"], 2, sha)])
                doc = json.loads(s.read_text(encoding="utf-8"))
                other = self.work / ("%s-reindented.json" % benchmark)
                other.write_text(json.dumps(doc, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
                                 encoding="utf-8")
                got = self.run_br("check", other, ours=True, data=data)
                self.assertEqual((got[0], got[2]), (1, "failed: %s isn't what combine writes from its own runs; send "
                                                       "the file combine wrote, unchanged\n" % other.name))

    def test_the_page_gives_version_2_and_version_1_a_table_each_with_their_heads(self):
        for s, data in ((self.scifact_set(self.scifact_run("a-t1")), self.data),
                        (self.scifact_set(self.scifact_run_2("b-t2")), self.data),
                        (self.belebele_set(self.belebele_run("a-small", 1, date="2026-12-04")), None),
                        (self.belebele_set(self.belebele_run("b-small", 2)), None)):
            code, _out, err = self.run_br("add", s, ours=True, data=data)
            self.assertEqual(code, 0, err)
        text = self.page()
        part = text[text.index(BR.BEGIN):text.index(BR.END) + len(BR.END)]
        sf = "| Apple M2, 16 GB, Mac14,2 | 26.6 |"
        bb = "| Apple M4, 48 GB, Mac16,1 |"
        self.assertEqual(part, "\n".join([
            BR.BEGIN, "", "### SciFact"] + block("scifact", ["f2llm-v2-0.6b (tier 1)"], "1", ["0.700"]) + [
            "", "#### Version 2", "",
            "Each row is one search mode of one run. Index time is the first build's collect and embed. Search "
            "times up to hayfind 0.1.7 are rounded up, as Across releases says. The fused rows "
            "fuse the fast and exact lists, as Fused with exact search says; hayfind's searches don't fuse.", "",
            "| Date | Mac | macOS | hayfind | Models | Mode | nDCG@10 | Recall@10 | MRR@10 | Index time | First search "
            "(loads the model) | Later searches (median) | From |",
            "|---|---|---|---|---|---|---|---|---|---|---|---|---|",
            "| [2026-12-12](benchmarks/scifact/2026-12-12-mac14-2-1.json) %s 0.1.5 | `f2llm-v2-0.6b` | fast | 0.700 | "
            "0.800 | 0.600 | 5.0 min | 2.69 s | 0.11 s | ours |" % sf,
            "| [2026-12-12](benchmarks/scifact/2026-12-12-mac14-2-1.json) %s 0.1.5 | `f2llm-v2-0.6b` | exact | 0.500 | "
            "0.600 | 0.450 | - | - | - | ours |" % sf,
            "| [2026-12-12](benchmarks/scifact/2026-12-12-mac14-2-1.json) %s 0.1.5 | `f2llm-v2-0.6b` | fused | 0.750 | "
            "0.850 | 0.650 | - | - | - | ours |" % sf, "",
            "#### Version 1", "", BR.BENCHMARKS["scifact"]["tables"][1][0][0], "",
            BR.SCIFACT_HEAD[0], BR.SCIFACT_HEAD[1],
            "| [2026-12-10](benchmarks/scifact/2026-12-10-mac14-2-1.json) %s 0.1.4 | `f2llm-v2-0.6b` | fast | 0.700 | "
            "0.800 | 5.0 min | 2.69 s | 0.11 s | ours |" % sf, "",
            "### Belebele", "", "#### Version 2", "",
            "Each row is one model, or a model and its reranker, on one pair of languages: the questions in the first, "
            "the passages in the second. The fused columns are measured, not shipped (Fused with exact search).", "",
            "| Date | Mac | hayfind | Models | Questions, passages | MRR | Recall@1 | Recall@5 | Fused MRR | Fused "
            "Recall@1 | Fused Recall@5 | From |",
            "|---|---|---|---|---|---|---|---|---|---|---|---|",
            "| [2026-12-12](benchmarks/belebele/2026-12-12-mac16-1-1.json) %s 0.1.5 | `f2llm-v2-0.6b` | English, "
            "English | 0.806 | 0.667 | 1.000 | 0.917 | 0.833 | 1.000 | ours |" % bb, "",
            "#### Version 1", "", BR.BENCHMARKS["belebele"]["tables"][1][0][0], "",
            BR.BELEBELE_HEAD[0], BR.BELEBELE_HEAD[1],
            "| [2026-12-04](benchmarks/belebele/2026-12-04-mac16-1-1.json) %s 0.1.4 | `f2llm-v2-0.6b` | English, "
            "English | 0.806 | 0.667 | 1.000 | ours |" % bb, "",
            "### Runner speed", ""] + list(BR.BENCHMARKS["runner-speed"]["tables"][1][0]) + [
            "", BR.NO_RESULT, "", BR.END]))
        self.assertEqual(self.run_br("page", check=True)[0], 0)
        path = self.root / "docs" / "benchmarks" / "belebele" / "2026-12-12-mac16-1-1.json"
        env = json.loads(path.read_text(encoding="utf-8"))
        env["result"]["pairs"][0]["fused"]["mrr"] = 0.95
        path.write_text(dump(env), encoding="utf-8")
        self.assertEqual(self.run_br("page", check=True)[0], 1)

    def test_a_result_version_that_isnt_a_whole_number_is_refused(self):
        for v in (2.0, True):
            with self.subTest(at="check", version=v):
                run = self.scifact_run_2("b-t2")
                run["version"] = v
                s = self.scifact_set(run)
                got = self.run_br("check", s, ours=True, data=self.data)
                self.assertEqual((got[0], got[2]), (1, "failed: %s is hayfind-bench-scifact version %s, which this "
                                                       "copy of benchmark_results.py doesn't take\n"
                                                       % (s.name, json.dumps(v))))
        s = self.scifact_set(self.scifact_run_2("b-t2"))
        self.assertEqual(self.run_br("add", s, ours=True, data=self.data)[0], 0)
        path = self.root / "docs" / "benchmarks" / "scifact" / "2026-12-12-mac14-2-1.json"
        env = json.loads(path.read_text(encoding="utf-8"))
        for v in (2.0, True, "2"):
            with self.subTest(at="page", version=v):
                path.write_text(dump(dict(env, result_version=v)), encoding="utf-8")
                got = self.run_br("page")
                self.assertEqual((got[0], got[2]), (1, "failed: docs/benchmarks/scifact/2026-12-12-mac14-2-1.json "
                                                       "isn't a benchmark's file\n"))

# ------------------------------------------------------------------ the Files and PDFs benchmark

FILES_SCRIPT = ROOT / "scripts" / "bench_files.py"
needs_files_script = unittest.skipUnless(FILES_SCRIPT.is_file(), "the Files and PDFs script is in a work tree")
# The approved texts: what the page shows for the benchmark before its first file (its heading and the two lines
# under it), the table's head, and the chart's caption and value axis.
FILES_PART = ["### Files and PDFs", "",
              "Each row is one search mode of one run, or its fused list: its fast and exact results joined, as",
              "[Files and PDFs](#files-and-pdfs) says."]
FILES_HEAD = ["| Date | Mac | hayfind | pdftotext | Models | Mode | MRR | MRR@10 | Recall@1 | Recall@5 | Recall@10 | "
              "From |", "|---|---|---|---|---|---|---|---|---|---|---|---|"]
FILES_CAPTION = ("MRR for each tier's models, from the runs below: the median where the same models ran more than "
                 "once.")
FILES_AXIS = "MRR"
FILES_MAC = {"model": "Mac16,1", "chip": "Apple M4", "memory_gb": 48, "macos": "26.6", "macos_build": "25G100",
             "arch": "arm64"}
# The runs the tests build ask four questions, one of each kind and pair, two of each format; these are each search's
# ranks for them in that order (0: the document isn't among the first 50), the fused list's too.
FILES_GROUPS = {"kind": ["lookalike", "deep", "other", "literal"], "pair": ["no>no", "en>en", "no>en", "en>no"],
                "format": ["pdf", "file", "pdf", "file"]}
FILES_RANKS = {"fast": [1, 2, 0, 1], "exact": [1, 0, 0, 3], "fused": [1, 1, 0, 1], "full": [1, 1, 1, 2]}


def files_measures(ranks):
    """MRR, MRR@10 and Recall@1, @5 and @10 of a list of ranks (0: not among the first 50), as bench_files.py rounds
    them."""
    n = float(len(ranks))
    out = {"mrr": round(sum(1.0 / r for r in ranks if r) / n, 4),
           "mrr@10": round(sum(1.0 / r for r in ranks if 0 < r <= 10) / n, 4)}
    for k in (1, 5, 10):
        out["recall@%d" % k] = round(sum(1 for r in ranks if 0 < r <= k) / n, 4)
    return out


def files_quality(ranks):
    """A search's quality as bench_files.py writes it: over all the questions, then per kind, pair and format."""
    out = {"all": files_measures(ranks)}
    for dim, values in FILES_GROUPS.items():
        out[dim] = {v: files_measures([r for r, g in zip(ranks, values) if g == v]) for v in sorted(set(values))}
    return out


def files_env(embedder="f2llm-v2-0.6b", tier="small", reranker=None, fast=0.6, full=None, used=None, version=1):
    """A Files and PDFs file's envelope as the chart reads it: the fast phase's MRR `fast`, the full phase's `full`
    when given (with modes_used `used`, full's own by default), and an exact phase and a fused list whose MRR is
    higher than any other, which no point may take."""
    search = {"fast": {"mode": "fast", "modes_used": {"fast": 4}},
              "exact": {"mode": "exact", "modes_used": {"exact": 4}}}
    quality = {"fast": {"all": {"mrr": fast}}, "exact": {"all": {"mrr": 0.99}}, "fused": {"all": {"mrr": 0.98}}}
    if full is not None:
        search["full"] = {"mode": "full", "modes_used": used or {"full": 4}}
        quality["full"] = {"all": {"mrr": full}}
    return {"result_contract": "hayfind-bench-files", "result_version": version, "mac": dict(MAC),
            "result": {"profile": {"tier": tier, "embedder": embedder, "reranker": reranker}, "search": search,
                       "quality": quality}}


def files_block(labels, bars):
    """The lines page writes for the Files and PDFs chart, from the approved caption and axis: a blank line, the
    caption, a blank line and the block, its axis from 0 to 1."""
    return ["", FILES_CAPTION, "", "```mermaid", BR.CHART_INIT, "xychart-beta horizontal",
            "    x-axis [%s]" % ", ".join('"%s"' % x for x in labels), '    y-axis "%s" 0 --> 1' % FILES_AXIS,
            "    bar [%s]" % ", ".join(bars), "```"]


@needs_files_script
class TestFilesAndPDFs(Repo):
    """Sets the real scripts/bench_files.py's combine writes, as the temporary repository's history holds it, through
    check, add and page."""

    def setUp(self):
        super().setUp()
        real = FILES_SCRIPT.read_text(encoding="utf-8")
        self.files_sha = self.commit_script("bench_files.py", real, "the Files and PDFs script")
        self.files_commit = self.head()
        self.version = int(re.search(r"^SCRIPT_VERSION = (\d+)", real, re.M).group(1))
        self.assertEqual(self.version, 1)          # the runs below are written as version 1's result is
        self.pins = {k: re.search(r'^%s = "([^"]+)"' % k, real, re.M).group(1)
                     for k in ("SET_NAME", "CORPUS_SHA256", "TEXT_SHA256", "QUESTIONS_SHA256")}

    def files_run(self, label, tier="small", embedder="f2llm-v2-0.6b", reranker=None, day="2026-12-14", **over):
        """A run's result.json as bench_files.py writes it: real models on the published set (its pins, hashes_match
        "match"), the start and end with their time of day, which combine cuts. The full phase only with a
        reranker."""
        phases = ("fast", "exact", "full") if reranker else ("fast", "exact")
        ranks = {ph: list(FILES_RANKS[ph]) if ph != "full" or reranker else None
                 for ph in ("fast", "exact", "fused", "full")}
        r = {"contract": "hayfind-bench-files", "version": self.version, "run": label, "fake_models": False,
             "started_utc": day + "T05:10:00Z", "ended_utc": day + "T05:40:00Z", "wall_s": 1800.0,
             "machine": dict(FILES_MAC), "notes": [], "script_sha256": self.files_sha,
             "dataset": {"set": self.pins["SET_NAME"], "corpus_sha256": self.pins["CORPUS_SHA256"],
                         "text_sha256": self.pins["TEXT_SHA256"], "questions_sha256": self.pins["QUESTIONS_SHA256"],
                         "ids_sha256": "d" * 64, "hashes_match": "match", "documents": 3, "pdfs": 2, "files": 1,
                         "questions": 4},
             "profile": {"tier": tier, "embedder": embedder, "reranker": reranker, "gpu_lock": "shared"},
             "install": {"measured": {"wheel_sha256": "e" * 64}, "sizes_kib": None},
             "groups": copy.deepcopy(FILES_GROUPS), "tools": {"pdftotext": "25.10.0", "pdfinfo": "25.10.0"},
             "hayfind": {"wheel_sha256": "e" * 64, "version": "0.1.6"},
             "index": {"collect": {"wall_s": 30.0, "docs_changed": 3, "chunks": 12},
                       "embed": {"wall_s": 95.0, "run_s": 90.0}, "index_kib": 640},
             "search": {ph: {"mode": ph, "queries": 4, "cold": {"client_ms": 2100.0, "server_ms": 2000.0},
                             "warm": {"client_ms": {"p50": 60.0, "p95": 80.0, "mean": 65.0},
                                      "server_total_ms": {"p50": 50.0, "p95": 70.0, "mean": 55.0}},
                             "busy_retries": 0, "modes_used": {ph: 4},
                             "per_query": [{"id": "q%d" % i, "client_ms": 60.0, "server_ms": 50.0}
                                           for i in range(1, 5)]} for ph in phases},
             "ranks": ranks, "quality": {ph: files_quality(v) for ph, v in ranks.items() if v is not None}}
        r.update(over)
        return r

    def large_run(self, label="large", **over):
        return self.files_run(label, "large", "nemotron3-8b", "nemotron35-rerank-8b", **over)

    def files_set(self, *runs):
        """The set the real combine writes from `runs`, each its own result.json."""
        self.n += 1
        d = self.work / ("files-%d" % self.n)
        paths = []
        for i, r in enumerate(runs, 1):
            (d / ("run-%d" % i)).mkdir(parents=True)
            (d / ("run-%d" % i) / "result.json").write_text(json.dumps(r, indent=1), encoding="utf-8")
            paths.append(str(d / ("run-%d" % i) / "result.json"))
        out = d / "set.json"
        got = subprocess.run([sys.executable, "-I", "-B", str(self.root / "scripts" / "bench_files.py"), "combine",
                              "--out", str(out)] + paths, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=120)
        self.assertEqual(got.returncode, 0, got.stderr.decode("utf-8", "replace"))
        self.assertEqual(json.loads(got.stdout.decode("utf-8")), {"runs": sorted(r["run"] for r in runs),
                                                                  "set": "set.json"})
        return out

    def rewritten(self, path, change, name="edited.json"):
        """`path`'s set with `change` made to it, written as combine writes a set, to a file of its own."""
        doc = json.loads(Path(path).read_text(encoding="utf-8"))
        change(doc)
        self.n += 1
        q = self.work / ("e%d" % self.n) / name
        q.parent.mkdir()
        q.write_text(dump(doc), encoding="utf-8")
        return q

    def part(self):
        text = self.page()
        return text[text.index(BR.BEGIN):text.index(BR.END) + len(BR.END)].split("\n")

    def rows(self, n, embedder, reranker=None):
        """The rows of the file numbered `n`: fast, exact and the fused list, then full with a reranker."""
        at = ("| [2026-12-14](benchmarks/files/2026-12-14-mac16-1-%d.json) | Apple M4, 48 GB, Mac16,1 | 0.1.6 | "
              "25.10.0 | " % n)
        out = [at + "`%s` | fast | 0.625 | 0.625 | 0.500 | 0.750 | 0.750 | ours |" % embedder,
               at + "`%s` | exact | 0.333 | 0.333 | 0.250 | 0.500 | 0.500 | ours |" % embedder,
               at + "`%s` | fused | 0.750 | 0.750 | 0.750 | 0.750 | 0.750 | ours |" % embedder]
        if reranker:
            out.append(at + "`%s` and `%s` | full | 0.875 | 0.875 | 0.750 | 1.000 | 1.000 | ours |"
                       % (embedder, reranker))
        return out

    def test_a_set_the_real_combine_wrote_passes_check_and_names_its_script(self):
        s = self.files_set(self.files_run("small"), self.large_run())
        doc = json.loads(s.read_text(encoding="utf-8"))
        self.assertEqual((doc["contract"], doc["version"]), ("hayfind-bench-files-set", 1))
        self.assertEqual([(r["run"], r["started_utc"], r["ended_utc"]) for r in doc["runs"]],
                         [("large", "2026-12-14", "2026-12-14"), ("small", "2026-12-14", "2026-12-14")])
        self.commit_script("other.txt", "a later commit that doesn't touch the script\n")
        code, out, err = self.run_br("check", s, ours=True)
        self.assertEqual(code, 0, err)
        self.assertEqual(out, "".join("ok: docs/benchmarks/files/2026-12-14-mac16-1-%d.json (Files and PDFs, Apple M4, "
                                      "48 GB, Mac16,1, 2026-12-14, script %s)\n" % (n, self.files_commit[:7])
                                      for n in (1, 2)))
        self.assertEqual(self.files("files"), [])
        got = self.run_br("check", s, ours=True, ref="side")
        self.assertEqual((got[0], got[2]), (1, "failed: set.json was made by a version of scripts/bench_files.py that "
                                               "side never held; get the script again, unchanged, and run the test "
                                               "again\n"))

    def test_check_takes_no_data_and_combines_refusals_run_again(self):
        s = self.files_set(self.files_run("small", notes=["made on bench-host-77", "kept by octocat"]))
        got = self.run_br("check", s, ours=True, data=self.data)
        self.assertEqual((got[0], got[2]), (2, "usage: a SciFact file needs --data, and only a SciFact file takes "
                                               "it\n"))
        got = self.run_br("check", s, ours=True, refuse=["bench-host-77"])
        self.assertEqual((got[0], got[2]), (1, "bench: failed: run-1/result.json names a name (the account's, a host's "
                                               "or one given with --refuse); not combined\n"))
        got = self.run_br("check", s, issue=12, author="octocat")
        self.assertEqual((got[0], got[2]), (3, "refused: set.json holds the issue author's username; check it with "
                                               "--credit only if the report asked for credit\n"))
        code, out, err = self.run_br("check", s, issue=12, author="octocat", credit=True)
        self.assertEqual(code, 0, err)
        self.assertEqual(len(out.splitlines()), 1)
        for change, want in (
                (lambda d: d["runs"][0]["dataset"].update(hashes_match="differ"),
                 "bench: failed: run-1/result.json ran on another set than the published one"),
                (lambda d: d["runs"][0].update(fake_models=True),
                 "bench: failed: run-1/result.json is a run with fake models (or doesn't say): its numbers mean "
                 "nothing")):
            got = self.run_br("check", self.rewritten(s, change), ours=True)
            self.assertEqual((got[0], got[2]), (1, want + "\n"))
        self.assertEqual(self.files("files"), [])

    def test_an_edited_set_and_a_set_from_two_macs_are_refused(self):
        s = self.files_set(self.files_run("a"), self.files_run("b"))
        self.assertEqual(self.rewritten(s, lambda d: None).read_bytes(), s.read_bytes())   # combine's own form
        q = self.work / "reindented.json"
        q.write_text(json.dumps(json.loads(s.read_text(encoding="utf-8")), indent=2, sort_keys=True) + "\n",
                     encoding="utf-8")
        got = self.run_br("check", q, ours=True)
        self.assertEqual((got[0], got[2]), (1, "failed: reindented.json isn't what combine writes from its own runs; "
                                               "send the file combine wrote, unchanged\n"))
        # The same model and chip with more memory is another Mac: a set's Mac is its model, chip and memory_gb.
        q = self.rewritten(s, lambda d: d["runs"][1]["machine"].update(memory_gb=64))
        got = self.run_br("check", q, ours=True)
        self.assertEqual((got[0], got[2]), (1, "failed: edited.json holds runs from more than one Mac\n"))
        self.assertEqual(self.files("files"), [])

    def test_add_writes_a_file_per_run_and_page_the_part_after_belebeles(self):
        self.commit_script("bench_belebele.py", BELEBELE_STANDIN)
        self.assertEqual(self.run_br("page")[0], 0)
        lines = self.part()
        tables = {b: BR.BENCHMARKS[b]["tables"] for b in ("scifact", "belebele", "runner-speed")}
        before = ([BR.BEGIN, "", "### SciFact", ""] + tables["scifact"][max(tables["scifact"])][0] + ["", BR.NO_RESULT,
                  "", "### Belebele", ""] + tables["belebele"][max(tables["belebele"])][0] + ["", BR.NO_RESULT, ""])
        after = (["", "### Runner speed", ""] + tables["runner-speed"][1][0] + ["", BR.NO_RESULT, "", BR.END])
        self.assertEqual(lines, before + FILES_PART + ["", BR.NO_RESULT] + after)
        s = self.files_set(self.files_run("small"), self.large_run())
        code, out, err = self.run_br("add", s, ours=True)
        self.assertEqual(code, 0, err)
        self.assertEqual(out.splitlines()[2:], ["wrote docs/benchmarks/files/2026-12-14-mac16-1-1.json",
                                                "wrote docs/benchmarks/files/2026-12-14-mac16-1-2.json",
                                                "wrote docs/benchmarks.md"])
        self.assertEqual(self.files("files"), ["2026-12-14-mac16-1-1.json", "2026-12-14-mac16-1-2.json"])
        doc = json.loads(s.read_text(encoding="utf-8"))
        for n, run in ((1, doc["runs"][0]), (2, doc["runs"][1])):
            env = self.envelope("files", "2026-12-14-mac16-1-%d.json" % n)
            self.assertEqual({k: env[k] for k in ("benchmark", "date", "mac", "hayfind", "result_contract",
                                                  "result_version", "script_sha256", "script_commit", "source",
                                                  "issue", "credit", "attachment_sha256")},
                             {"benchmark": "files", "date": "2026-12-14",
                              "mac": {"model": "Mac16,1", "chip": "Apple M4", "memory_gb": 48, "macos": "26.6"},
                              "hayfind": "0.1.6", "result_contract": "hayfind-bench-files", "result_version": 1,
                              "script_sha256": self.files_sha, "script_commit": self.files_commit, "source": "ours",
                              "issue": None, "credit": None,
                              "attachment_sha256": hashlib.sha256(s.read_bytes()).hexdigest()})
            self.assertEqual(env["result"], run)
        self.assertEqual(self.part(), before + FILES_PART + files_block(
            ["f2llm-v2-0.6b (tier 1)", "nemotron3-8b (tier 3)", "nemotron3-8b reranked (tier 3)"],
            ["0.625", "0.625", "0.875"]) + [""] + FILES_HEAD + self.rows(1, "nemotron3-8b", "nemotron35-rerank-8b")
            + self.rows(2, "f2llm-v2-0.6b") + after)
        self.assertEqual([c for c in self.page().encode("utf-8") if c > 126], [])
        self.assertEqual(self.run_br("page", check=True)[0], 0)
        got = self.run_br("check", s, ours=True)
        self.assertEqual((got[0], got[2]), (1, "failed: set.json is in docs/benchmarks/ already, as "
                                               "files/2026-12-14-mac16-1-1.json\n"))

    def test_page_check_fails_on_a_changed_table_and_a_changed_file(self):
        self.assertEqual(self.run_br("add", self.files_set(self.large_run()), ours=True)[0], 0)
        self.assertEqual(self.run_br("page", check=True)[0], 0)
        want = (1, "failed: docs/benchmarks.md doesn't show what docs/benchmarks/ holds; run python3 "
                   "scripts/benchmark_results.py page\n")
        text = self.page()
        for old, new in (("| full | 0.875 |", "| full | 0.876 |"), ("| exact |", "| fast |"),
                         ("| 25.10.0 | `nemotron3-8b` and", "| 25.11.0 | `nemotron3-8b` and")):
            with self.subTest(edit=old):
                self.assertEqual(text.count(old), 1)
                (self.root / "docs" / "benchmarks.md").write_text(text.replace(old, new), encoding="utf-8")
                got = self.run_br("page", check=True)
                self.assertEqual((got[0], got[2]), want)
        (self.root / "docs" / "benchmarks.md").write_text(text, encoding="utf-8")
        path = self.root / "docs" / "benchmarks" / "files" / "2026-12-14-mac16-1-1.json"
        env = json.loads(path.read_text(encoding="utf-8"))
        env["result"]["quality"]["full"]["all"]["mrr"] = 0.5
        path.write_text(dump(env), encoding="utf-8")
        got = self.run_br("page", check=True)
        self.assertEqual((got[0], got[2]), want)
        self.assertEqual(self.run_br("page")[:2], (0, "wrote docs/benchmarks.md\n"))
        self.assertIn("| full | 0.500 | 0.875 |", self.page())
        self.assertIn('    bar [0.625, 0.500]', self.page())
        self.assertEqual(self.run_br("page", check=True)[0], 0)

    def test_no_result_yet_and_a_heading_only_with_its_script(self):
        self.assertEqual(self.run_br("page")[0], 0)
        text = self.page()
        self.assertIn("\n".join(FILES_PART + ["", BR.NO_RESULT, "", "### Runner speed"]), text)
        self.assertLess(text.index("### SciFact"), text.index("### Files and PDFs"))
        self.git("rm", "-q", "scripts/bench_files.py")
        self.assertEqual(self.run_br("page")[0], 0)
        self.assertNotIn("Files and PDFs", self.page())
        self.assertEqual(self.page().count(BR.NO_RESULT), 2)

    def test_a_point_left_out_keeps_its_row(self):
        small = self.files_run("small")
        small["quality"]["fast"]["all"]["mrr"] = 1.5
        code, _out, err = self.run_br("add", self.files_set(small, self.large_run()), ours=True)
        self.assertEqual(code, 0, err)
        text = self.page()
        self.assertIn('    x-axis ["nemotron3-8b (tier 3)", "nemotron3-8b reranked (tier 3)"]', text)
        self.assertIn("| `f2llm-v2-0.6b` | fast | 1.500 | 0.625 |", text)
        self.assertEqual(text.count("benchmarks/files/2026-12-14-mac16-1-2.json) |"), 3)
        self.assertEqual(self.run_br("page", check=True)[0], 0)

    def test_a_result_of_another_version_gets_a_table_of_its_own(self):
        self.assertEqual(self.run_br("add", self.files_set(self.files_run("small")), ours=True)[0], 0)
        spec = BR.BENCHMARKS["files"]
        readers = dict(spec["readers"])
        readers[("hayfind-bench-files", 2)] = readers[("hayfind-bench-files", 1)]
        tables = dict(spec["tables"])
        tables[2] = (["Version 2's lines."], tables[1][1])
        for key, value in (("readers", readers), ("tables", tables)):
            self.addCleanup(spec.__setitem__, key, spec[key])
            spec[key] = value
        path = self.root / "docs" / "benchmarks" / "files" / "2026-12-14-mac16-1-1.json"
        env = json.loads(path.read_text(encoding="utf-8"))
        env["result"]["version"] = env["result_version"] = 2
        env["result"]["quality"]["fast"]["all"]["mrr"] = 0.375
        (path.parent / "2026-12-15-mac16-1-1.json").write_text(dump(dict(env, date="2026-12-15")), encoding="utf-8")
        self.assertEqual(self.run_br("page")[0], 0)
        text = self.page()
        heading, chart = text.index("### Files and PDFs\n"), text.index("```mermaid")
        two, one = text.index("#### Version 2\n"), text.index("#### Version 1\n")
        self.assertLess(heading, chart)
        self.assertLess(chart, two)
        self.assertLess(two, text.index("Version 2's lines."))
        self.assertLess(text.index("2026-12-15-mac16-1-1.json"), one)
        self.assertLess(one, text.index(FILES_PART[2]))
        self.assertLess(text.index(FILES_PART[2]), text.index("2026-12-14-mac16-1-1.json"))
        self.assertIn('    x-axis ["f2llm-v2-0.6b (tier 1)"]\n    y-axis "MRR" 0 --> 1\n    bar [0.500]', text)
        self.assertEqual(self.run_br("page", check=True)[0], 0)


@needs_script
class TestTheFilesChart(unittest.TestCase):
    def test_the_caption_the_axis_and_its_end_are_the_approved_ones(self):
        spec = BR.BENCHMARKS["files"]["chart"]
        self.assertEqual((spec["caption"], spec["axis"], spec["median"], spec["most"]),
                         (FILES_CAPTION, FILES_AXIS, True, 1))
        self.assertEqual((spec["top"]([125], []), spec["top"]([1000, 500], [])), (1000, 1000))

    def test_mrr_full_then_fast_labelled_reranked_where_the_reranker_ran(self):
        env = files_env("nemotron3-8b", "large", "nemotron35-rerank-8b", fast=0.625, full=0.875)
        self.assertEqual(BR.files_points(env), [((3, True), "nemotron3-8b reranked (tier 3)", 0.875, None),
                                                ((3, False), "nemotron3-8b (tier 3)", 0.625, None)])
        self.assertEqual(BR.files_points(files_env()), [((1, False), "f2llm-v2-0.6b (tier 1)", 0.6, None)])
        # A reranker named but never run: the full phase measured the embedder alone, so the fast phase adds nothing.
        env = files_env("nemotron3-8b", "large", "nemotron35-rerank-8b", fast=0.625, full=0.6, used={"fast": 4})
        self.assertEqual(BR.files_points(env), [((3, False), "nemotron3-8b (tier 3)", 0.6, None)])
        for tier in ("tiny", None, 2):
            self.assertEqual(BR.files_points(files_env(tier=tier)), [], tier)
        for embedder in (None, ""):
            self.assertEqual(BR.files_points(files_env(embedder=embedder)), [], embedder)
        self.assertEqual(chart_of("files", files_env("nemotron3-8b", "large", "nemotron35-rerank-8b", fast=0.625,
                                                     full=0.875), files_env(fast=0.5), files_env(fast=0.6)),
                         files_block(["f2llm-v2-0.6b (tier 1)", "nemotron3-8b (tier 3)",
                                      "nemotron3-8b reranked (tier 3)"], ["0.550", "0.625", "0.875"]))

    def test_the_median_of_runs_of_the_same_models(self):
        got = chart_of("files", files_env(fast=0.5), files_env(fast=0.6))
        self.assertEqual((labels_of(got), bars_of(got)), (["f2llm-v2-0.6b (tier 1)"], ["0.550"]))
        got = chart_of("files", files_env(fast=0.5), files_env("other-1", fast=0.4), files_env(fast=0.9),
                       files_env(fast=0.6))
        self.assertEqual((labels_of(got), bars_of(got)), (["f2llm-v2-0.6b (tier 1)", "other-1 (tier 1)"],
                                                         ["0.600", "0.400"]))

    def test_an_mrr_that_isnt_a_number_from_0_to_1_leaves_its_point_out(self):
        for bad in (float("nan"), float("inf"), 1.001, 2, -0.001, True, "0.5", None, [0.5]):
            with self.subTest(value=bad):
                got = chart_of("files", files_env(fast=bad), files_env("ok-1", fast=0.6))
                self.assertEqual(labels_of(got), ["ok-1 (tier 1)"])
        for good in (0, 1, 0.0):
            self.assertEqual(labels_of(chart_of("files", files_env(fast=good))), ["f2llm-v2-0.6b (tier 1)"])
        self.assertEqual(chart_of("files", files_env(fast=None)), [])


@needs_script
class TestTheFilesTexts(unittest.TestCase):
    def test_the_benchmarks_texts_and_its_place(self):
        spec = BR.BENCHMARKS["files"]
        self.assertEqual(BR.ORDER, ("scifact", "belebele", "files", "runner-speed"))
        self.assertEqual((spec["title"], "### " + spec["heading"]), ("Files and PDFs", FILES_PART[0]))
        self.assertEqual(spec["tables"], {1: (FILES_PART[2:], FILES_HEAD)})
        self.assertEqual((spec["script"], spec["attachment"], spec["run"], set(spec["readers"])),
                         ("scripts/bench_files.py", ("hayfind-bench-files-set", (1,)), "hayfind-bench-files",
                          {("hayfind-bench-files", 1)}))

    def test_the_module_docstring_names_the_set_and_both_fixed_axes(self):
        lines = BR.__doc__.split("\n")
        want = ["FILE is the file a benchmark script's combine step wrote: a SciFact set (scripts/bench_scifact.py), "
                "a Belebele set",
                "(scripts/bench_belebele.py), a Files and PDFs set (scripts/bench_files.py) or a runner speed pair",
                "(scripts/bench_runner_speed.py). check reads it and changes"]
        at = lines.index(want[0])
        self.assertEqual(lines[at:at + 3], want)
        self.assertIn("(from 0 to 1 on the nDCG@10 and MRR charts, whose axes end at 1)", " ".join(BR.__doc__.split()))
        self.assertNotIn("whose axis ends", BR.__doc__)

# ------------------------------------------------------------------ the charts


def block(benchmark, labels, top, bars, line=None):
    """The lines page writes for `benchmark`'s chart: a blank line, the caption, a blank line and the block."""
    spec = BR.BENCHMARKS[benchmark]["chart"]
    out = ["", spec["caption"], "", "```mermaid", BR.CHART_INIT, "xychart-beta horizontal",
           "    x-axis [%s]" % ", ".join('"%s"' % x for x in labels),
           '    y-axis "%s" 0 --> %s' % (spec["axis"], top), "    bar [%s]" % ", ".join(bars)]
    if line is not None:
        out.append("    line [%s]" % ", ".join(line))
    return out + ["```"]


def sf_env(embedder="f2llm-v2-0.6b", tier="small", reranker=None, full=0.7, fast=None, version=1):
    """A SciFact file's envelope as the chart reads it: the full phase (the reranker's when there is one), and the
    fast phase when it has a value."""
    search = {}
    if full is not None:
        search["full"] = {"modes_used": {"full" if reranker else "fast": 300}, "quality": {"ndcg@10": full}}
    if fast is not None:
        search["fast"] = {"modes_used": {"fast": 300}, "quality": {"ndcg@10": fast}}
    return {"result_contract": "hayfind-bench-scifact", "result_version": version, "mac": dict(MAC),
            "result": {"profile": {"tier": tier, "embedder": embedder, "reranker": reranker}, "search": search}}


# The 15 pairs bench_belebele.py measures by default after English over English, in its order.
BB_PAIRS = ("es>es", "th>th", "hu>hu", "de>de", "nb>nb", "en>es", "es>en", "en>th", "th>en", "en>hu", "hu>en", "en>de",
            "de>en", "en>nb", "nb>en")


def bb_env(drops, embedder="f2llm-v2-0.6b", tier="small", reranked=None, pairs=BB_PAIRS, version=1):
    """A Belebele file's envelope: English over English with no drop, then the pairs `pairs` (by default the 15 a run
    measures after it), the first with the drops in MRR given and the rest with a drop of 0 (with the reranker's drop
    beside each when `reranked` is given, 0 past its list too)."""
    def nth(values, i):
        return values[i] if i < len(values) else 0.0
    out = [{"pair": "en>en", "drop": None}]
    for i, name in enumerate(pairs):
        out.append({"pair": name, "drop": {"vectors": {"mrr": nth(drops, i)},
                                           "reranked": None if reranked is None else {"mrr": nth(reranked, i)}}})
    return {"result_contract": "hayfind-bench-belebele", "result_version": version, "mac": dict(MAC),
            "result": {"models": {"tier": tier, "embedder": embedder,
                                  "reranker": None if reranked is None else "rerank-1"}, "pairs": out}}


def rs_env(prefill=1.42, decode=0.97, verdicts=("faster", "about as fast"), version="1.0.16",
           models=("qwen3.5:4b-nvfp4", "mlx-community/Qwen3.5-4B-nvfp4"), mac=None):
    """A runner speed file's envelope: the pair's Overall ratios and verdicts, the second run's version."""
    overall = {m: {"ratio": r, "verdict": v} for m, r, v in zip(("prefill", "decode"), (prefill, decode), verdicts)}
    return {"result_contract": PAIR_CONTRACT, "result_version": 1, "mac": dict(mac or MAC),
            "result": {"first": {"model": {"id": models[0]}, "runner": {"name": "ollama", "version": "0.40.19"}},
                       "second": {"model": {"id": models[1]}, "runner": {"name": "osaurus", "version": version}},
                       "results": {"overall": overall}}}


def chart_of(benchmark, *envs):
    return BR.chart(benchmark, [("x%d.json" % i, e) for i, e in enumerate(envs)])


def labels_of(lines):
    """The labels of a chart's x-axis line."""
    axis = [ln for ln in lines if ln.startswith("    x-axis [")]
    return re.findall(r'"([^"]*)"', axis[0]) if axis else []


def bars_of(lines):
    return [ln for ln in lines if ln.startswith("    bar [")][0][len("    bar ["):-1].split(", ")


RS_4B = ["4B prefill (Osaurus 1.0.16 on M2 16 GB)", "4B decode (Osaurus 1.0.16 on M2 16 GB)"]


@needs_script
class TestTheCharts(unittest.TestCase):
    def test_the_captions_the_first_line_the_axes_and_the_limits_are_pinned(self):
        self.assertEqual(BR.CHART_INIT, '%%{init: {"xyChart": {"plotReservedSpacePercent": 40}}}%%')
        self.assertEqual((BR.LABEL_MAX, BR.VALUE_MAX), (56, 10))
        self.assertEqual({b: BR.BENCHMARKS[b]["chart"].get("most") for b in BR.ORDER},
                         {"scifact": 1, "belebele": None, "files": 1, "runner-speed": None})
        want = {
            "scifact": ("nDCG@10 for each tier's models, from the runs below: the median where the same models ran "
                        "more than once.", "nDCG@10", True),
            "files": ("MRR for each tier's models, from the runs below: the median where the same models ran more "
                      "than once.", "MRR", True),
            "belebele": ("What the languages cost each model: the bar is its mean drop in MRR from English over English "
                         "across the other 15 pairs, and the line its largest drop.", "Drop in MRR", True),
            "runner-speed": ("Osaurus's rate over Ollama's for each pair below, from its Overall rows. The line is 1, "
                             "the same speed: a bar past it means Osaurus was faster. A measure that wasn't "
                             "comparable has no bar.", "Osaurus over Ollama", False)}
        for b in BR.ORDER:
            spec = BR.BENCHMARKS[b]["chart"]
            self.assertEqual((spec["caption"], spec["axis"], spec["median"]), want[b], b)

    def test_every_reader_has_a_points_function(self):
        for b in BR.ORDER:
            for key, reader in BR.BENCHMARKS[b]["readers"].items():
                with self.subTest(reader=key):
                    self.assertEqual(len(reader), 3)
                    self.assertTrue(callable(reader[2]))
        for key, (result, facts, _rows) in FIXTURES.items():
            b = [b for b in BR.ORDER if key in BR.BENCHMARKS[b]["readers"]][0]
            result = copy.deepcopy(result)
            for part in ("profile", "models"):
                if isinstance(result.get(part), dict):
                    result[part]["tier"] = "large"
            env = {"result": result, "mac": facts[1], "result_contract": key[0], "result_version": key[1]}
            with self.subTest(fixture=key):
                got = BR.BENCHMARKS[b]["readers"][key][2](env)
                self.assertTrue(isinstance(got, list) and all(isinstance(p, tuple) and len(p) == 4 for p in got), got)
        sf = FIXTURES[("hayfind-bench-scifact", 2)][0]
        env = {"result": dict(sf, profile=dict(sf["profile"], tier="large")), "mac": {}}
        self.assertEqual(BR.scifact_points(env), [((3, True), "nemotron3-8b reranked (tier 3)", 0.8351, None),
                                                  ((3, False), "nemotron3-8b (tier 3)", 0.8259, None)])
        result, facts, _rows = FIXTURES[(PAIR_CONTRACT, 1)]
        self.assertEqual(BR.runner_speed_points({"result": result, "mac": facts[1]}),
                         [((), "27B DFlash 2 prefill (Osaurus 1.0.16 on M2 16 GB)", 0.914, 1.0)])

    def test_a_chart_for_each_of_the_three(self):
        self.assertEqual(chart_of("scifact", sf_env("nemotron3-8b", "large", "nemotron35-rerank-8b", 0.8351, 0.8264),
                                  sf_env(full=0.6988), sf_env(full=0.6987)),
                         block("scifact", ["f2llm-v2-0.6b (tier 1)", "nemotron3-8b (tier 3)",
                                           "nemotron3-8b reranked (tier 3)"], "1", ["0.699", "0.826", "0.835"]))
        self.assertEqual(chart_of("belebele", bb_env([0.01, 0.03], "nemotron3-8b", "large", reranked=[0.004, 0.008]),
                                  bb_env([0.05, 0.118]), bb_env([0.02, 0.04], "f2llm-v2-4b", "medium")),
                         block("belebele", ["f2llm-v2-0.6b (tier 1)", "f2llm-v2-4b (tier 2)", "nemotron3-8b (tier 3)",
                                            "nemotron3-8b reranked (tier 3)"], "0.15",
                               ["0.011", "0.004", "0.003", "0.001"], ["0.118", "0.040", "0.030", "0.008"]))
        self.assertEqual(chart_of("runner-speed", rs_env()),
                         block("runner-speed", RS_4B, "1.5", ["1.420", "0.970"], ["1.000", "1.000"]))

    def test_the_median_across_runs_of_the_same_models(self):
        got = chart_of("scifact", sf_env(full=0.5), sf_env("other-1", full=0.4), sf_env(full=0.9), sf_env(full=0.6))
        self.assertEqual((labels_of(got), bars_of(got)), (["f2llm-v2-0.6b (tier 1)", "other-1 (tier 1)"],
                                                         ["0.600", "0.400"]))
        got = chart_of("belebele", bb_env([0.02, 0.04]), bb_env([0.06, 0.12]))
        self.assertEqual(got[-3:], ["    bar [0.008]", "    line [0.080]", "```"])
        got = chart_of("runner-speed", rs_env(), rs_env(prefill=1.2, decode=0.9))
        self.assertEqual(bars_of(got), ["1.420", "0.970", "1.200", "0.900"])

    def test_a_run_gives_its_models_one_point_and_the_exact_and_fused_lists_none(self):
        self.assertEqual(BR.scifact_points(sf_env(full=0.7, fast=0.6)),
                         [((1, False), "f2llm-v2-0.6b (tier 1)", 0.7, None)])
        env = sf_env("nemotron3-8b", "large", "nemotron35-rerank-8b", 0.8351, 0.8264, version=2)
        env["result"]["search"]["exact"] = {"modes_used": {"exact": 300}, "quality": {"ndcg@10": 0.6}}
        env["result"]["fused"] = {"quality": {"ndcg@10": 0.85}}
        self.assertEqual([p[1:3] for p in BR.scifact_points(env)], [("nemotron3-8b reranked (tier 3)", 0.8351),
                                                                    ("nemotron3-8b (tier 3)", 0.8264)])
        for tier in ("tiny", None, 2, ["small"]):
            self.assertEqual(BR.scifact_points(sf_env(tier=tier)), [], tier)
        for embedder in (None, ""):
            self.assertEqual(BR.scifact_points(sf_env(embedder=embedder)), [], embedder)
            self.assertEqual(BR.belebele_points(bb_env([0.05], embedder=embedder)), [], embedder)

    def test_a_belebele_bar_is_drawn_only_from_a_run_of_the_15_pairs(self):
        self.assertEqual(BR.BELEBELE_PAIRS, BB_PAIRS)
        one = bb_env([0.3], pairs=("es>en",))           # a run of bench_belebele.py's run --pairs 'es>en'
        self.assertEqual(BR.belebele_points(one), [((1, False), "f2llm-v2-0.6b (tier 1)", None, None)])
        self.assertEqual(chart_of("belebele", one), [])
        got = chart_of("belebele", bb_env([0.05] * 15), one)
        self.assertEqual((labels_of(got), got[-3:-1]), (["f2llm-v2-0.6b (tier 1)"], ["    bar [0.050]",
                                                                                     "    line [0.050]"]))
        for pairs in (BB_PAIRS + ("es>th",), BB_PAIRS[:-1] + ("es>es",), BB_PAIRS[:-1], BB_PAIRS[:-1] + (None,),
                      BB_PAIRS[:-1] + (["nb>en"],)):
            with self.subTest(pairs=pairs[-1]):
                self.assertEqual(chart_of("belebele", bb_env([0.05] * 16, pairs=pairs)), [])
        self.assertEqual(bars_of(chart_of("belebele", bb_env([0.05] * 15, pairs=BB_PAIRS[::-1]))), ["0.050"])
        env = bb_env([0.05] * 15, "nemotron3-8b", "large", reranked=[0.01] * 15)
        env["result"]["pairs"][-1]["drop"]["reranked"] = None      # the reranker's drops on 14 of the 15
        self.assertEqual(labels_of(chart_of("belebele", env)), ["nemotron3-8b (tier 3)"])

    def test_a_belebele_run_of_either_version_is_drawn(self):
        two = bb_env([0.02, 0.06], "b-2", version=2)
        for e in two["result"]["pairs"]:
            e.update(copy.deepcopy(BELEBELE_V2_PAIR))
        got = chart_of("belebele", bb_env([0.05, 0.1], "a-1"), two)
        self.assertEqual((labels_of(got), bars_of(got), got[-2]), (["a-1 (tier 1)", "b-2 (tier 1)"],
                                                                   ["0.010", "0.005"], "    line [0.100, 0.060]"))

    @unittest.skipUnless((ROOT / "scripts" / "bench_belebele.py").is_file(), "the Belebele script is in a work tree")
    def test_the_15_pairs_are_the_belebele_scripts(self):
        script = load(ROOT / "scripts" / "bench_belebele.py", "bench_belebele_for_pairs")
        self.assertEqual(tuple(p for p in script.DEFAULT_PAIRS.split(",") if p != "en>en"), BR.BELEBELE_PAIRS)

    def test_a_measure_that_wasnt_comparable_or_has_no_ratio_has_no_bar(self):
        got = chart_of("runner-speed", rs_env(verdicts=("faster", "not comparable")), rs_env(prefill=None))
        self.assertEqual((labels_of(got), bars_of(got)), (RS_4B, ["1.420", "0.970"]))
        self.assertEqual(chart_of("runner-speed", rs_env(verdicts=("not comparable", "not comparable"))), [])

    def test_a_label_a_chart_cant_show_safely_leaves_its_point_out(self):
        for bad in ('f2llm "x"', "f2llm [x]", "f2llm `x`", "f2llm %%{init}", "f2llm caf" + chr(0xE9),
                    "f2llm" + chr(0x0660), "f2llm, x", "f2llm\nx", "f2llm <b>", "f2llm_x"):
            with self.subTest(embedder=bad):
                got = chart_of("scifact", sf_env(bad, full=0.5), sf_env("ok-1", full=0.6))
                self.assertEqual((labels_of(got), bars_of(got)), (["ok-1 (tier 1)"], ["0.600"]))
        pieces = {"version": '1.0"]', "mac": dict(MAC, chip="Apple M2 %%{x}")}
        for k, v in pieces.items():
            with self.subTest(piece=k):
                self.assertEqual(chart_of("runner-speed", rs_env(**{k: v})), [])
        self.assertEqual(chart_of("runner-speed", rs_env(version=None)), [])
        self.assertEqual(labels_of(chart_of("runner-speed", rs_env(version=1.5, mac=dict(MAC, chip="M3",
                                                                                         memory_gb=24.0)))),
                         ["4B prefill (Osaurus 1.5 on M3 24.0 GB)", "4B decode (Osaurus 1.5 on M3 24.0 GB)"])
        self.assertEqual(labels_of(chart_of("runner-speed", rs_env(models=("llama3:8b", "llama-3-8b")))),
                         ["another model prefill (Osaurus 1.0.16 on M2 16 GB)",
                          "another model decode (Osaurus 1.0.16 on M2 16 GB)"])

    def test_a_value_that_isnt_a_number_from_0_to_10_leaves_its_point_out(self):
        for bad in (float("nan"), float("inf"), 11, 10.001, -0.001, True, "0.5", None, [0.5]):
            with self.subTest(value=bad):
                got = chart_of("scifact", sf_env(full=bad), sf_env("ok-1", full=0.6))
                self.assertEqual(labels_of(got), ["ok-1 (tier 1)"])
                got = chart_of("runner-speed", rs_env(prefill=bad))
                self.assertEqual(labels_of(got), [RS_4B[1]])
        for good in (0, 1, 0.0):
            self.assertEqual(labels_of(chart_of("scifact", sf_env(full=good))), ["f2llm-v2-0.6b (tier 1)"])
        for good in (0, 10, 0.0):
            self.assertEqual(labels_of(chart_of("runner-speed", rs_env(prefill=good))), RS_4B)
        for drops in ([0.05, "x"], [0.05, float("nan")], [0.05, None], [-0.02, 0.01], [0.05, 12]):
            with self.subTest(drops=drops):
                self.assertEqual(chart_of("belebele", bb_env(drops)), [])

    def test_a_scifact_value_past_its_fixed_axis_leaves_its_point_out(self):
        for bad in (1.001, 5.0, 10):
            with self.subTest(value=bad):
                got = chart_of("scifact", sf_env(full=bad), sf_env("ok-1", full=0.6))
                self.assertEqual((labels_of(got), bars_of(got)), (["ok-1 (tier 1)"], ["0.600"]))
                self.assertIn('    y-axis "nDCG@10" 0 --> 1', got)
        got = chart_of("scifact", sf_env(full=1.0))
        self.assertEqual((bars_of(got), got[-3]), (["1.000"], '    y-axis "nDCG@10" 0 --> 1'))

    def test_a_value_of_minus_zero_is_written_as_zero(self):
        got = chart_of("runner-speed", rs_env(prefill=-0.0, decode=0.5))
        self.assertEqual(bars_of(got), ["0.000", "0.500"])
        got = chart_of("belebele", bb_env([-0.0, -0.0]))
        self.assertEqual(got[-4:], ['    y-axis "Drop in MRR" 0 --> 0.05', "    bar [0.000]", "    line [0.000]",
                                    "```"])

    def test_a_drop_too_large_for_a_float_leaves_its_point_out(self):
        for big in (10 ** 400, -(10 ** 400), 11, -11):
            with self.subTest(drop=big):
                self.assertEqual(BR.belebele_points({"result": bb_env([big, 0.01, 0.02])["result"]}),
                                 [((1, False), "f2llm-v2-0.6b (tier 1)", None, None)])
                got = chart_of("belebele", bb_env([big, 0.01]), bb_env([0.02, 0.04], "ok-1"))
                self.assertEqual((labels_of(got), bars_of(got)), (["ok-1 (tier 1)"], ["0.004"]))
        self.assertEqual(BR.belebele_points({"result": bb_env([-10, 10, 0.5])["result"]}),
                         [((1, False), "f2llm-v2-0.6b (tier 1)", 0.5 / 15, 10)])

    def test_a_label_longer_than_the_cap_leaves_its_point_out(self):
        fits, over = "e" * 47, "e" * 48                 # " (tier 1)" makes 56 and 57 characters
        got = chart_of("scifact", sf_env(fits, full=0.5), sf_env(over, full=0.6), sf_env("ok-1", full=0.7))
        self.assertEqual(labels_of(got), ["%s (tier 1)" % fits, "ok-1 (tier 1)"])
        self.assertEqual(len(labels_of(got)[0]), 56)
        self.assertEqual(chart_of("scifact", sf_env(over)), [])

    def test_bars_that_would_share_a_label_are_told_apart(self):
        got = chart_of("runner-speed", rs_env(), rs_env(prefill=1.1), rs_env(decode=0.5))
        self.assertEqual(labels_of(got), RS_4B + [x + " 2" for x in RS_4B] + [x + " 3" for x in RS_4B])
        self.assertEqual(bars_of(got), ["1.420", "0.970", "1.100", "0.970", "1.420", "0.500"])
        got = chart_of("scifact", sf_env("x reranked", full=0.5), sf_env("x", reranker="rerank-1", full=0.6))
        self.assertEqual(labels_of(got), ["x reranked (tier 1)", "x reranked (tier 1) 2"])
        x = "e" * 38                                   # 56 characters: the cap is the label's, before its " 2"
        got = chart_of("scifact", sf_env(x, reranker="rerank-1", full=0.5), sf_env(x + " reranked", full=0.6))
        self.assertEqual((labels_of(got), bars_of(got)), (["%s reranked (tier 1)" % x, "%s reranked (tier 1) 2" % x],
                                                         ["0.600", "0.500"]))
        self.assertEqual([len(x) for x in labels_of(got)], [56, 58])
        self.assertEqual(chart_of("scifact", sf_env(x + "e", reranker="rerank-1", full=0.5),
                                  sf_env(x + "e reranked", full=0.6)), [])

    def test_both_measures_of_a_pair_run_twice_are_drawn_when_their_labels_fit(self):
        mac = dict(MAC, memory_gb="1" * 18)            # prefill's label 55 characters, decode's 54
        got = chart_of("runner-speed", rs_env(1.1, 0.9, mac=mac), rs_env(1.3, 0.8, mac=mac))
        first = labels_of(chart_of("runner-speed", rs_env(mac=mac)))
        self.assertEqual([len(x) for x in first], [55, 54])
        self.assertEqual((labels_of(got), bars_of(got)), (first + [x + " 2" for x in first],
                                                         ["1.100", "0.900", "1.300", "0.800"]))

    def test_the_value_axis_ends_past_the_largest_value(self):
        for line, top in ((0.118, "0.15"), (0.15, "0.2"), (0.0, "0.05"), (0.0494, "0.05"), (1.0, "1.05")):
            with self.subTest(line=line):
                got = chart_of("belebele", bb_env([0, line]))
                self.assertIn('    y-axis "Drop in MRR" 0 --> %s' % top, got)
        for bar, top in ((1.22, "1.5"), (0.5, "1.5"), (1.5, "1.75"), (1.6, "1.75"), (9.99, "10"), (10, "10.25")):
            with self.subTest(bar=bar):
                got = chart_of("runner-speed", rs_env(prefill=bar, decode=0.5))
                self.assertIn('    y-axis "Osaurus over Ollama" 0 --> %s' % top, got)
        self.assertIn('    y-axis "nDCG@10" 0 --> 1', chart_of("scifact", sf_env(full=0.9)))

    def test_no_chart_without_a_file_or_a_point(self):
        for b in BR.ORDER:
            self.assertEqual(BR.chart(b, []), [], b)
        self.assertEqual(chart_of("scifact", sf_env(full=None)), [])
        self.assertEqual(chart_of("belebele", bb_env([], pairs=())), [])


class TestTheChartsOnThePage(Repo):
    def test_a_chart_draws_both_versions_in_page_order(self):
        old = self.scifact_run("a-t1")
        old["profile"]["embedder"] = "a-1"
        new = self.scifact_run_2("b-t2")
        new["profile"]["embedder"] = "b-2"
        for run in (old, new):
            code, _out, err = self.run_br("add", self.scifact_set(run), ours=True, data=self.data)
            self.assertEqual(code, 0, err)
        text = self.page()
        self.assertIn("\n".join(["### SciFact"] + block("scifact", ["b-2 (tier 1)", "a-1 (tier 1)"], "1",
                                                         ["0.700", "0.700"]) + ["", "#### Version 2"]), text)

    def test_a_point_left_out_keeps_its_row_and_the_page_stays_ascii(self):
        bad = self.scifact_run("b-t1", ended="2026-12-11")
        bad["profile"]["embedder"] = 'f2llm "x"'
        for run in (self.scifact_run("a-t1"), bad):
            code, _out, err = self.run_br("add", self.scifact_set(run), ours=True, data=self.data)
            self.assertEqual(code, 0, err)
        text = self.page()
        self.assertIn('    x-axis ["f2llm-v2-0.6b (tier 1)"]', text)
        self.assertEqual(text.count("```mermaid"), 1)
        self.assertIn('| `f2llm "x"` | fast | 0.700 |', text)
        self.assertEqual([c for c in text.encode("utf-8") if c > 126], [])
        self.assertEqual(self.run_br("page", check=True)[0], 0)

    def test_a_drop_too_large_for_a_float_keeps_its_row_and_page_runs(self):
        env = dict(bb_env([10 ** 400, 0.01]), contract=BR.CONTRACT, version=BR.VERSION, benchmark="belebele",
                   date="2026-12-14", source="ours", issue=None, credit=None, hayfind="0.1.4")
        for e in env["result"]["pairs"]:
            e["vectors"] = {"mrr": 0.5, "recall@1": 0.5, "recall@5": 1.0}
        d = self.root / "docs" / "benchmarks" / "belebele"
        d.mkdir(parents=True)
        (d / "2026-12-14-mac14-2-1.json").write_text(json.dumps(env), encoding="utf-8")
        code, _out, err = self.run_br("page")
        self.assertEqual(code, 0, err)
        text = self.page()
        self.assertNotIn("```mermaid", text)
        self.assertEqual(text.count("| [2026-12-14](benchmarks/belebele/2026-12-14-mac14-2-1.json) |"), 16)
        self.assertEqual(self.run_br("page", check=True)[0], 0)

    def test_no_chart_when_a_benchmark_has_no_file(self):
        self.assertEqual(self.run_br("page")[0], 0)
        self.assertNotIn("```mermaid", self.page())
        self.assertEqual(self.run_br("add", self.pair(), ours=True)[0], 0)
        text = self.page()
        self.assertEqual(text.count("```mermaid"), 1)
        self.assertLess(text.index("### Runner speed"), text.index("```mermaid"))
        self.assertEqual([c for c in text.encode("utf-8") if c > 126], [])

    def test_check_fails_when_a_chart_differs(self):
        self.assertEqual(self.run_br("add", self.pair(), ours=True)[0], 0)
        self.assertEqual(self.run_br("page", check=True)[0], 0)
        text = self.page()
        self.assertEqual(text.count("    bar [1.420, 0.970]"), 1)
        want = (1, "failed: docs/benchmarks.md doesn't show what docs/benchmarks/ holds; run python3 "
                   "scripts/benchmark_results.py page\n")
        for old, new in (("    bar [1.420, 0.970]", "    bar [1.420, 0.971]"), (BR.CHART_INIT + "\n", ""),
                         ("0 --> 1.5", "0 --> 2")):
            with self.subTest(edit=old):
                (self.root / "docs" / "benchmarks.md").write_text(text.replace(old, new), encoding="utf-8")
                got = self.run_br("page", check=True)
                self.assertEqual((got[0], got[2]), want)
        (self.root / "docs" / "benchmarks.md").write_text(text, encoding="utf-8")
        self.assertEqual(self.run_br("page", check=True)[0], 0)


# ------------------------------------------------------------------ the readers and what is pinned


def measures_of(ranks):
    """{mrr, recall@1, recall@5} of a list of ranks, as bench_belebele.py rounds them; a rank outside a list (None)
    counts 0."""
    n = len(ranks)
    out = {"mrr": round(sum(1.0 / r for r in ranks if r) / n, 4)}
    for k in (1, 5):
        out["recall@%d" % k] = round(sum(1 for r in ranks if r and r <= k) / float(n), 4)
    return out


# One fixture per result contract and version any copy of benchmark_results.py has read, with the facts and rows its
# reader gives. A reader that changes must still read these.
FIXTURES = {
    ("hayfind-bench-scifact", 1): (
        {"contract": "hayfind-bench-scifact", "version": 1, "run": "x-full", "ended_utc": "2026-11-25",
         "machine": {"model": "Mac15,3", "chip": "Apple M3", "memory_gib": 24, "macos": "26.6"},
         "hayfind": {"version": "0.1.4"},
         "profile": {"embedder": "nemotron3-8b", "reranker": "nemotron35-rerank-8b"},
         "builds": [{"collect": {"wall_s": 120.0}, "embed": {"run_s": 1650.0}}],
         "search": {"full": {"modes_used": {"full": 300}, "quality": {"ndcg@10": 0.8351, "recall@10": 0.9444},
                             "cold": {"client_ms": 22930.0}, "warm": {"client_ms": {"p50": 7920.4}}},
                    "fast": {"modes_used": {"fast": 300}, "quality": {"ndcg@10": 0.8259, "recall@10": 0.94},
                             "cold": {"client_ms": 7420.0}, "warm": {"client_ms": {"p50": 220.0}}}}},
        ("2026-11-25", {"model": "Mac15,3", "chip": "Apple M3", "memory_gb": 24, "macos": "26.6"}, "0.1.4"),
        ["| [2026-11-25](benchmarks/scifact/x.json) | Apple M3, 24 GB, Mac15,3 | 26.6 | 0.1.4 | `nemotron3-8b` and "
         "`nemotron35-rerank-8b` | full | 0.835 | 0.944 | 29.5 min | 22.93 s | 7.92 s | ours |",
         "| [2026-11-25](benchmarks/scifact/x.json) | Apple M3, 24 GB, Mac15,3 | 26.6 | 0.1.4 | `nemotron3-8b` | fast "
         "| 0.826 | 0.940 | 29.5 min | 7.42 s | 0.22 s | ours |"]),
    ("hayfind-bench-belebele", 1): (
        {"contract": "hayfind-bench-belebele", "version": 1, "run": "x-large", "date": "2026-12-05",
         "machine": {"model": "Mac15,3", "chip": "Apple M3", "memory_gb": 48, "macos": "26.6"},
         "hayfind": {"version": "0.1.4"},
         "models": {"embedder": "nemotron3-8b", "reranker": "nemotron35-rerank-8b"},
         "pairs": [{"pair": "en>en", "q_lang": "en", "p_lang": "en", "vectors": {"mrr": 0.9421, "recall@1": 0.8911,
                                                                                 "recall@5": 0.99},
                    "reranked": {"mrr": 0.9612, "recall@1": 0.9333, "recall@5": 0.9944}},
                   {"pair": "nb>en", "q_lang": "nb", "p_lang": "en", "vectors": {"mrr": 0.8814, "recall@1": 0.8389,
                                                                                 "recall@5": 0.9344},
                    "reranked": None}]},
        ("2026-12-05", {"model": "Mac15,3", "chip": "Apple M3", "memory_gb": 48, "macos": "26.6"}, "0.1.4"),
        ["| [2026-12-05](benchmarks/belebele/x.json) | Apple M3, 48 GB, Mac15,3 | 0.1.4 | `nemotron3-8b` | English, "
         "English | 0.942 | 0.891 | 0.990 | [#13](https://github.com/RazorII/hayfind/issues/13) |",
         "| [2026-12-05](benchmarks/belebele/x.json) | Apple M3, 48 GB, Mac15,3 | 0.1.4 | `nemotron3-8b` and "
         "`nemotron35-rerank-8b` | English, English | 0.961 | 0.933 | 0.994 | "
         "[#13](https://github.com/RazorII/hayfind/issues/13) |",
         "| [2026-12-05](benchmarks/belebele/x.json) | Apple M3, 48 GB, Mac15,3 | 0.1.4 | `nemotron3-8b` | Norwegian "
         "Bokmal, English | 0.881 | 0.839 | 0.934 | [#13](https://github.com/RazorII/hayfind/issues/13) |"]),
    # Version 2 as bench_scifact.py's schema has it: MRR@10 in every quality, an exact phase, and the fused list
    # beside the search (from the fast phase on a tier with a reranker).
    ("hayfind-bench-scifact", 2): (
        {"contract": "hayfind-bench-scifact", "version": 2, "run": "x-large", "ended_utc": "2026-12-12",
         "machine": {"model": "Mac15,3", "chip": "Apple M3", "memory_gib": 24, "macos": "26.6"},
         "hayfind": {"version": "0.1.5"},
         "profile": {"embedder": "nemotron3-8b", "reranker": "nemotron35-rerank-8b"},
         "builds": [{"collect": {"wall_s": 120.0}, "embed": {"run_s": 1650.0}}],
         "search": {"full": {"modes_used": {"full": 300}, "quality": {"ndcg@10": 0.8351, "recall@10": 0.9444,
                                                                     "recall@50": 0.9722, "mrr@10": 0.8012},
                             "cold": {"client_ms": 22930.0}, "warm": {"client_ms": {"p50": 7920.4}}},
                    "fast": {"modes_used": {"fast": 300}, "quality": {"ndcg@10": 0.8259, "recall@10": 0.94,
                                                                     "recall@50": 0.9611, "mrr@10": 0.7911},
                             "cold": {"client_ms": 7420.0}, "warm": {"client_ms": {"p50": 220.0}}},
                    "exact": {"mode": "exact", "modes_used": {"exact": 300},
                              "quality": {"ndcg@10": 0.6123, "recall@10": 0.7461, "recall@50": 0.8522,
                                          "mrr@10": 0.5844},
                              "cold": {"client_ms": 510.0}, "warm": {"client_ms": {"p50": 35.0}}}},
         "fused": {"of": "fast", "quality": {"ndcg@10": 0.8402, "recall@10": 0.9556, "recall@50": 0.9833,
                                             "mrr@10": 0.8107},
                   "per_query": [{"qid": "1", "ndcg@10": 1.0, "recall@10": 1.0, "recall@50": 1.0, "mrr@10": 1.0}]}},
        ("2026-12-12", {"model": "Mac15,3", "chip": "Apple M3", "memory_gb": 24, "macos": "26.6"}, "0.1.5"),
        ["| [2026-12-12](benchmarks/scifact/x.json) | Apple M3, 24 GB, Mac15,3 | 26.6 | 0.1.5 | `nemotron3-8b` and "
         "`nemotron35-rerank-8b` | full | 0.835 | 0.944 | 0.801 | 29.5 min | 22.93 s | 7.92 s | ours |",
         "| [2026-12-12](benchmarks/scifact/x.json) | Apple M3, 24 GB, Mac15,3 | 26.6 | 0.1.5 | `nemotron3-8b` | fast "
         "| 0.826 | 0.940 | 0.791 | 29.5 min | 7.42 s | 0.22 s | ours |",
         "| [2026-12-12](benchmarks/scifact/x.json) | Apple M3, 24 GB, Mac15,3 | 26.6 | 0.1.5 | `nemotron3-8b` | exact "
         "| 0.612 | 0.746 | 0.584 | - | - | - | ours |",
         "| [2026-12-12](benchmarks/scifact/x.json) | Apple M3, 24 GB, Mac15,3 | 26.6 | 0.1.5 | `nemotron3-8b` | fused "
         "| 0.840 | 0.956 | 0.811 | - | - | - | ours |"]),
    # Version 2 as bench_belebele.py's schema has it: each pair's exact and fused measures and ranks, each language's
    # vector hashes and the class that loaded the model.
    ("hayfind-bench-belebele", 2): (
        {"contract": "hayfind-bench-belebele", "version": 2, "run": "x-large", "date": "2026-12-12",
         "machine": {"model": "Mac15,3", "chip": "Apple M3", "memory_gb": 48, "macos": "26.6"},
         "hayfind": {"version": "0.1.5"},
         "models": {"embedder": "nemotron3-8b", "embedder_class": "example.Embedder",
                    "reranker": "nemotron35-rerank-8b"},
         "vectors_sha256": {"en": {"passages": "a" * 64, "questions": "b" * 64},
                            "nb": {"passages": None, "questions": "c" * 64}},
         "pairs": [{"pair": "en>en", "q_lang": "en", "p_lang": "en", "n": 3,
                    "vectors": {"mrr": 0.5556, "recall@1": 0.3333, "recall@5": 0.6667},
                    "reranked": {"mrr": 0.6667, "recall@1": 0.3333, "recall@5": 1.0},
                    "exact": {"mrr": 0.4444, "recall@1": 0.3333, "recall@5": 0.6667},
                    "fused": {"mrr": 0.75, "recall@1": 0.6667, "recall@5": 1.0},
                    "ranks": {"vectors": [1, 2, 6], "reranked": [1, 2, 2], "exact": [3, None, 1], "fused": [1, 1, 4]}},
                   {"pair": "nb>en", "q_lang": "nb", "p_lang": "en", "n": 3,
                    "vectors": {"mrr": 0.4537, "recall@1": 0.3333, "recall@5": 0.6667},
                    "reranked": None, "exact": {"mrr": 0.0, "recall@1": 0.0, "recall@5": 0.0},
                    "fused": {"mrr": 0.4537, "recall@1": 0.3333, "recall@5": 0.6667},
                    "ranks": {"vectors": [1, 4, 9], "reranked": None, "exact": [None, None, None],
                              "fused": [1, 4, 9]}}]},
        ("2026-12-12", {"model": "Mac15,3", "chip": "Apple M3", "memory_gb": 48, "macos": "26.6"}, "0.1.5"),
        ["| [2026-12-12](benchmarks/belebele/x.json) | Apple M3, 48 GB, Mac15,3 | 0.1.5 | `nemotron3-8b` | English, "
         "English | 0.556 | 0.333 | 0.667 | 0.750 | 0.667 | 1.000 | "
         "[#13](https://github.com/RazorII/hayfind/issues/13) |",
         "| [2026-12-12](benchmarks/belebele/x.json) | Apple M3, 48 GB, Mac15,3 | 0.1.5 | `nemotron3-8b` and "
         "`nemotron35-rerank-8b` | English, English | 0.667 | 0.333 | 1.000 | - | - | - | "
         "[#13](https://github.com/RazorII/hayfind/issues/13) |",
         "| [2026-12-12](benchmarks/belebele/x.json) | Apple M3, 48 GB, Mac15,3 | 0.1.5 | `nemotron3-8b` | Norwegian "
         "Bokmal, English | 0.454 | 0.333 | 0.667 | 0.454 | 0.333 | 0.667 | "
         "[#13](https://github.com/RazorII/hayfind/issues/13) |"]),
    ("hayfind-bench-files", 1): (
        {"contract": "hayfind-bench-files", "version": 1, "run": "x-large", "started_utc": "2026-12-14",
         "ended_utc": "2026-12-14",
         "machine": {"model": "Mac16,1", "chip": "Apple M4", "memory_gb": 48, "macos": "26.6", "arch": "arm64"},
         "hayfind": {"wheel_sha256": "e" * 64, "version": "0.1.6"},
         "tools": {"pdftotext": "25.10.0", "pdfinfo": "25.10.0"},
         "profile": {"tier": "large", "embedder": "nemotron3-8b", "reranker": "nemotron35-rerank-8b"},
         "search": {"fast": {"mode": "fast", "modes_used": {"fast": 4}},
                    "exact": {"mode": "exact", "modes_used": {"exact": 4}},
                    "full": {"mode": "full", "modes_used": {"full": 4}}},
         "quality": {"fast": {"all": {"mrr": 0.625, "mrr@10": 0.6, "recall@1": 0.5, "recall@5": 0.75,
                                      "recall@10": 0.8}},
                     "exact": {"all": {"mrr": 0.3333, "mrr@10": 0.3, "recall@1": 0.25, "recall@5": 0.5,
                                       "recall@10": 0.55}},
                     "fused": {"all": {"mrr": 0.75, "mrr@10": 0.7, "recall@1": 0.65, "recall@5": 0.85,
                                       "recall@10": 0.9}},
                     "full": {"all": {"mrr": 0.8751, "mrr@10": 0.85, "recall@1": 0.75, "recall@5": 0.95,
                                      "recall@10": 1.0}}}},
        ("2026-12-14", {"model": "Mac16,1", "chip": "Apple M4", "memory_gb": 48, "macos": "26.6"}, "0.1.6"),
        ["| [2026-12-14](benchmarks/files/x.json) | Apple M4, 48 GB, Mac16,1 | 0.1.6 | 25.10.0 | `nemotron3-8b` | "
         "fast | 0.625 | 0.600 | 0.500 | 0.750 | 0.800 | [#13](https://github.com/RazorII/hayfind/issues/13) |",
         "| [2026-12-14](benchmarks/files/x.json) | Apple M4, 48 GB, Mac16,1 | 0.1.6 | 25.10.0 | `nemotron3-8b` | "
         "exact | 0.333 | 0.300 | 0.250 | 0.500 | 0.550 | [#13](https://github.com/RazorII/hayfind/issues/13) |",
         "| [2026-12-14](benchmarks/files/x.json) | Apple M4, 48 GB, Mac16,1 | 0.1.6 | 25.10.0 | `nemotron3-8b` | "
         "fused | 0.750 | 0.700 | 0.650 | 0.850 | 0.900 | [#13](https://github.com/RazorII/hayfind/issues/13) |",
         "| [2026-12-14](benchmarks/files/x.json) | Apple M4, 48 GB, Mac16,1 | 0.1.6 | 25.10.0 | `nemotron3-8b` and "
         "`nemotron35-rerank-8b` | full | 0.875 | 0.850 | 0.750 | 0.950 | 1.000 | "
         "[#13](https://github.com/RazorII/hayfind/issues/13) |"]),
    ("hayfind-bench-runner-speed-pair", 1): (
        {"contract": "hayfind-bench-runner-speed-pair", "version": 1,
         "first": {"date": "2026-12-13", "machine": {"model": "Mac14,2", "chip": "Apple M2", "memory_gb": 16,
                                                     "macos": "26.6"},
                   "runner": {"name": "ollama", "version": "0.40.19"}, "model": {"id": "qwen3.8:27b-dflash2-nvfp4"}},
         "second": {"date": "2026-12-14", "machine": {"model": "Mac14,2", "chip": "Apple M2", "memory_gb": 16,
                                                      "macos": "26.6"},
                    "runner": {"name": "osaurus", "version": "1.0.16"},
                    "model": {"id": "mlx-community/Qwen3.8-27B-nvfp4"}},
         "checks": [{"check": "same_mac", "held": True}, {"check": "long_answers", "held": False}],
         "results": {"overall": {"prefill": {"ratio": 0.914, "verdict": "about as fast"},
                                 "decode": {"ratio": None, "verdict": "not comparable"}}}},
        ("2026-12-14", {"model": "Mac14,2", "chip": "Apple M2", "memory_gb": 16, "macos": "26.6"}, None),
        ["| [2026-12-14](benchmarks/runner-speed/x.json) | Apple M2, 16 GB, Mac14,2 | 26.6 | 27B DFlash 2 | 0.40.19 | "
         "1.0.16 | 1 of 2 | 0.91, about as fast | not comparable | [#13](https://github.com/RazorII/hayfind/issues/13) |"]),
}


@needs_script
class TestTheReaders(unittest.TestCase):
    def test_every_reader_still_reads_its_fixture(self):
        readers = {k: v for b in BR.ORDER for k, v in BR.BENCHMARKS[b]["readers"].items()}
        self.assertEqual(set(readers), set(FIXTURES))
        for key, (result, facts, rows) in FIXTURES.items():
            with self.subTest(reader=key):
                facts_of, rows_of, _points_of = readers[key]
                self.assertEqual(facts_of(copy.deepcopy(result)), facts)
                b = [b for b in BR.ORDER if key in BR.BENCHMARKS[b]["readers"]][0]
                env = {"result": result, "date": facts[0], "mac": facts[1], "hayfind": facts[2],
                       "source": "ours" if b == "scifact" else "issue", "issue": None if b == "scifact" else 13,
                       "credit": None}
                self.assertEqual(rows_of("benchmarks/%s/x.json" % b, env), rows)

    def test_every_version_read_has_its_table_and_every_fixtures_rows_fit_its_head(self):
        def columns(line):
            return line.count("|") - 1
        for b in BR.ORDER:
            spec = BR.BENCHMARKS[b]
            with self.subTest(benchmark=b):
                self.assertEqual(set(spec["tables"]), {v for _c, v in spec["readers"]})
                for v, (intro, head) in spec["tables"].items():
                    self.assertTrue(intro and all(isinstance(x, str) and x for x in intro), v)
                    self.assertEqual(len(head), 2)
                    self.assertEqual(head[1], "|" + "---|" * columns(head[0]))
        for (contract, v), (_result, _facts, rows) in FIXTURES.items():
            b = [b for b in BR.ORDER if (contract, v) in BR.BENCHMARKS[b]["readers"]][0]
            head = BR.BENCHMARKS[b]["tables"][v][1]
            for row in rows:
                self.assertEqual(columns(row), columns(head[0]), (contract, v, row))

    def test_the_version_2_heads_and_lines(self):
        self.assertEqual(BR.SCIFACT_HEAD_2[0], BR.SCIFACT_HEAD[0].replace("| Recall@10 |", "| Recall@10 | MRR@10 |"))
        self.assertEqual(BR.BELEBELE_HEAD_2[0], BR.BELEBELE_HEAD[0].replace(
            "| From |", "| Fused MRR | Fused Recall@1 | Fused Recall@5 | From |"))
        self.assertEqual(BR.BENCHMARKS["scifact"]["tables"][2], (
            ["Each row is one search mode of one run. Index time is the first build's collect and embed. Search "
             "times up to hayfind 0.1.7 are rounded up, as Across releases says. The fused "
             "rows fuse the fast and exact lists, as Fused with exact search says; hayfind's searches don't fuse."],
            BR.SCIFACT_HEAD_2))
        self.assertEqual(BR.BENCHMARKS["belebele"]["tables"][2], (
            ["Each row is one model, or a model and its reranker, on one pair of languages: the questions in the "
             "first, the passages in the second. The fused columns are measured, not shipped (Fused with exact "
             "search)."], BR.BELEBELE_HEAD_2))
        self.assertEqual(BR.BENCHMARKS["scifact"]["tables"][1][0], [
            "Each row is one search mode of one run. Index time is the first build's collect and embed. Search "
            "times up to hayfind 0.1.7 are rounded up, as Across releases says."])
        self.assertEqual(BR.BENCHMARKS["belebele"]["tables"][1][0], [
            "Each row is one model, or a model and its reranker, on one pair of languages: the questions in the "
            "first, the passages in the second."])

    def test_a_scifact_fused_list_is_read_beside_the_search_only(self):
        result, facts, rows = copy.deepcopy(FIXTURES[("hayfind-bench-scifact", 2)])
        result["search"]["fused"] = result.pop("fused")
        env = {"result": result, "date": facts[0], "mac": facts[1], "hayfind": facts[2], "source": "ours",
               "issue": None, "credit": None}
        self.assertEqual(BR.scifact_rows_2("benchmarks/scifact/x.json", env), rows[:3])

    def test_every_belebele_runs_measures_follow_from_its_ranks(self):
        runs = [Repo.belebele_run(SimpleNamespace(belebele_sha="0" * 64), "x", v) for v in (1, 2)]
        runs.append(FIXTURES[("hayfind-bench-belebele", 2)][0])
        for i, r in enumerate(runs):
            for e in r["pairs"]:
                for side, ranks in e["ranks"].items():
                    if ranks is not None:
                        with self.subTest(run=i, pair=e["pair"], side=side):
                            self.assertEqual(e[side], measures_of(ranks))

    def test_a_version_2_run_without_its_new_parts_shows_dashes(self):
        result, facts, rows = copy.deepcopy(FIXTURES[("hayfind-bench-scifact", 2)])
        for q in (result["search"]["full"]["quality"], result["search"]["fast"]["quality"]):
            del q["mrr@10"]
        del result["search"]["exact"], result["fused"]
        env = {"result": result, "date": facts[0], "mac": facts[1], "hayfind": facts[2], "source": "ours",
               "issue": None, "credit": None}
        self.assertEqual(BR.scifact_rows_2("benchmarks/scifact/x.json", env),
                         [r.replace(m, "| - |") for r, m in zip(rows[:2], ("| 0.801 |", "| 0.791 |"))])
        result, facts, rows = copy.deepcopy(FIXTURES[("hayfind-bench-belebele", 2)])
        for e in result["pairs"]:
            del e["fused"]
        env = {"result": result, "date": facts[0], "mac": facts[1], "hayfind": facts[2], "source": "ours",
               "issue": None, "credit": None}
        got = BR.belebele_rows_2("benchmarks/belebele/x.json", env)
        self.assertEqual(len(got), 3)
        for row in got:
            self.assertTrue(row.endswith("| - | - | - | ours |"), row)

    def test_a_scifact_rows_chip_and_model_names_are_plain_text(self):
        result = copy.deepcopy(FIXTURES[("hayfind-bench-scifact", 1)][0])
        result["machine"]["chip"] = "[a link](https://example.com) <b>bold</b>"
        result["profile"] = {"embedder": "x`<b>bold</b>` [a link](https://example.com)",
                             "reranker": "<i>rr</i> [a link](https://example.com)"}
        facts = BR.scifact_facts(result)
        env = {"result": result, "date": facts[0], "mac": facts[1], "hayfind": facts[2], "source": "ours",
               "issue": None, "credit": None}
        chip = r"\[a link\](https\://example.com) \<b\>bold\</b\>"
        self.assertEqual(BR.scifact_rows("benchmarks/scifact/x.json", env), [
            "| [2026-11-25](benchmarks/scifact/x.json) | %s, 24 GB, Mac15,3 | 26.6 | 0.1.4 | "
            "``x`<b>bold</b>` [a link](https://example.com)`` and `<i>rr</i> [a link](https://example.com)` | full | "
            "0.835 | 0.944 | 29.5 min | 22.93 s | 7.92 s | ours |" % chip,
            "| [2026-11-25](benchmarks/scifact/x.json) | %s, 24 GB, Mac15,3 | 26.6 | 0.1.4 | "
            "``x`<b>bold</b>` [a link](https://example.com)`` | fast | 0.826 | 0.940 | 29.5 min | 7.42 s | 0.22 s | "
            "ours |" % chip])

    def test_a_belebele_rows_chip_model_names_and_languages_are_plain_text(self):
        result = copy.deepcopy(FIXTURES[("hayfind-bench-belebele", 1)][0])
        result["machine"]["chip"] = "[a link](https://example.com) <b>bold</b>"
        result["models"] = {"embedder": "x`<b>bold</b>` [a link](https://example.com)", "reranker": "<i>rr</i>"}
        result["pairs"][0]["reranked"] = None
        result["pairs"][1].update(q_lang="<b>xx</b>", p_lang={"a": "b"})
        facts = BR.belebele_facts(result)
        env = {"result": result, "date": facts[0], "mac": facts[1], "hayfind": facts[2], "source": "ours",
               "issue": None, "credit": None}
        chip = r"\[a link\](https\://example.com) \<b\>bold\</b\>"
        self.assertEqual(BR.belebele_rows("benchmarks/belebele/x.json", env), [
            "| [2026-12-05](benchmarks/belebele/x.json) | %s, 48 GB, Mac15,3 | 0.1.4 | "
            "``x`<b>bold</b>` [a link](https://example.com)`` | English, English | 0.942 | 0.891 | 0.990 | ours |"
            % chip,
            "| [2026-12-05](benchmarks/belebele/x.json) | %s, 48 GB, Mac15,3 | 0.1.4 | "
            "``x`<b>bold</b>` [a link](https://example.com)`` | \\<b\\>xx\\</b\\>, {'a'\\: 'b'} | 0.881 | 0.839 | "
            "0.934 | ours |" % chip])

    def files_env_of(self, result):
        facts = BR.files_facts(result)
        return {"result": result, "date": facts[0], "mac": facts[1], "hayfind": facts[2], "source": "ours",
                "issue": None, "credit": None}

    def test_a_files_rows_chip_tools_and_model_names_are_plain_text(self):
        result = copy.deepcopy(FIXTURES[("hayfind-bench-files", 1)][0])
        result["machine"]["chip"] = "[a link](https://example.com) <b>bold</b>"
        result["hayfind"]["version"] = "0.1.6_x"
        result["tools"]["pdftotext"] = "<b>25</b>"
        result["profile"].update(embedder="x`<b>bold</b>`y", reranker="<i>rr</i>")
        rows = BR.files_rows("benchmarks/files/x.json", self.files_env_of(result))
        at = (r"| [2026-12-14](benchmarks/files/x.json) | \[a link\](https\://example.com) \<b\>bold\</b\>, 48 GB, "
              r"Mac16,1 | 0.1.6\_x | \<b\>25\</b\> | ``x`<b>bold</b>`y``")
        self.assertEqual([r[:len(at)] for r in rows], [at] * 4)
        self.assertEqual([r[len(at):].split(" | ")[1] for r in rows], ["fast", "exact", "fused", "full"])
        self.assertTrue(rows[3][len(at):].startswith(" and `<i>rr</i>` | full | 0.875 |"), rows[3])

    def test_a_files_run_has_a_full_row_only_with_its_full_search_and_names_the_reranker_only_where_it_ran(self):
        result = copy.deepcopy(FIXTURES[("hayfind-bench-files", 1)][0])
        result["search"]["full"]["modes_used"] = {"fast": 3, "full": 1}
        cells = [r.split(" | ")[4:6] for r in BR.files_rows("benchmarks/files/x.json", self.files_env_of(result))]
        self.assertEqual(cells, [["`nemotron3-8b`", m] for m in ("fast", "exact", "fused")]
                         + [["`nemotron3-8b` and `nemotron35-rerank-8b`", "full"]])
        result["search"]["full"]["modes_used"] = {"fast": 4}
        cells = [r.split(" | ")[4:6] for r in BR.files_rows("benchmarks/files/x.json", self.files_env_of(result))]
        self.assertEqual(cells, [["`nemotron3-8b`", m] for m in ("fast", "exact", "fused", "full")])
        del result["quality"]["full"]
        cells = [r.split(" | ")[4:6] for r in BR.files_rows("benchmarks/files/x.json", self.files_env_of(result))]
        self.assertEqual(cells, [["`nemotron3-8b`", m] for m in ("fast", "exact", "fused")])
        for quality in (None, {}, {"fast": None, "exact": {"all": None}, "fused": {"all": {"mrr": "x"}}}):
            result["quality"] = quality
            rows = BR.files_rows("benchmarks/files/x.json", self.files_env_of(result))
            self.assertEqual([r.split(" | ")[5:11] for r in rows], [[m, "-", "-", "-", "-", "-"]
                                                                    for m in ("fast", "exact", "fused")], quality)

    def test_plain_text_and_code_spans(self):
        for v, want in (("Apple M5 Pro", "Apple M5 Pro"), ("27.2.1", "27.2.1"), (None, "-"), (16, "16"),
                        ("a_b *c* ~d~", r"a\_b \*c\* \~d\~"), ("<img src=x>", r"\<img src=x\>"),
                        ("[a](b) ![c](d)", r"\[a\](b) \!\[c\](d)"), ("https://example.com", r"https\://example.com"),
                        ("WWW.example.com and www.example.com", r"WWW\.example.com and www\.example.com"),
                        ("a@example.com #12 $x$ &amp; \\", r"a\@example.com \#12 \$x\$ \&amp; \\")):
            self.assertEqual(BR.plain(v), want, v)
        for v, want in (("nemotron3-8b", "`nemotron3-8b`"), (None, "`-`"), ("a`b", "``a`b``"),
                        ("a``b`", "``` a``b` ```"), ("`<b>x</b>`", "`` `<b>x</b>` ``")):
            self.assertEqual(BR.code(v), want, v)

    def test_a_cell_holds_no_character_that_would_end_it(self):
        self.assertEqual(BR.cell("a|b\nc"), "a b c")
        self.assertEqual((BR.cell(None), BR.cell("")), ("-", "-"))

    @unittest.skipUnless(KIT.is_file(), "the kit is only in a work tree")
    def test_the_pairs_are_the_kits(self):
        kit = load(KIT, "bench_runner_speed_for_pairs")
        self.assertEqual({p[0] for p in BR.PAIRS}, set(kit.MATCHED_PAIRS))
        for key, _name, ollama, osaurus in BR.PAIRS:
            self.assertEqual((ollama, osaurus), (kit.MATCHED_PAIRS[key]["ollama"], kit.MATCHED_PAIRS[key]["osaurus"]))
        self.assertEqual([p[1] for p in BR.PAIRS], ["4B", "27B NVFP4", "27B DFlash 2", "27B MXFP8"])
        short = {"first": {"model": {"id": "qwen3.5:4b", "size_bytes": 3973305013, "quantization": "nvfp4"}},
                 "second": {"model": {"id": "mlx-community/Qwen3.5-4B-nvfp4"}}}
        self.assertEqual(BR.pair_name(short), "4B")
        for key, other in (("size_bytes", 3973305014), ("quantization", "Q4_K_M"), ("size_bytes", None)):
            model = dict(short["first"]["model"], **{key: other})
            self.assertEqual(BR.pair_name(dict(short, first={"model": model})), "another model", (key, other))
        both = {"first": {"model": {"id": "qwen3.8:27b-mlx"}},
                "second": {"model": {"id": "mlx-community/Qwen3.8-27B-nvfp4"}}}
        self.assertEqual(BR.pair_name(both), "27B NVFP4")
        both["first"]["model"]["id"] = "qwen3.8:27b-dflash2-nvfp4"
        self.assertEqual(BR.pair_name(both), "27B DFlash 2")
        both["first"]["model"]["id"] = "llama3:8b"
        self.assertEqual(BR.pair_name(both), "another model")

    def test_the_mac_in_a_file_name(self):
        self.assertEqual([BR.mac_part(m) for m in ("Mac14,2", "MacBookAir10,1", "Mac17,8")],
                         ["mac14-2", "macbookair10-1", "mac17-8"])

    def test_only_ascii_digits_make_a_date_a_mac_or_a_files_name(self):
        def other_digits(s):
            return "".join(chr(0x0660 + int(c)) if c in "0123456789" else c for c in s)
        for pattern, text, part in ((BR.DATE, "2026-12-14", "2026-12-14"), (BR.MAC_MODEL, "Mac14,2", "14,2"),
                                    (BR.FILE_NAME, "2026-12-14-mac14-2-1.json", "2026-12-14")):
            self.assertIsNotNone(pattern.fullmatch(text), text)
            self.assertIsNone(pattern.fullmatch(text.replace(part, other_digits(part))), text)


@needs_script
class TestTheCommandLine(unittest.TestCase):
    HELP = {
        "check": "check a file a benchmark script's combine wrote, and change nothing",
        "add": "check a file, then add each run of a set, or the pair, to docs/benchmarks/ and write the page",
        "uncredit": "take the author's username out of a file, as its author asked, and write the page",
        "page": "write the tables and charts on docs/benchmarks.md from the files in docs/benchmarks/",
        "FILE": "the file a benchmark script's combine wrote (for uncredit, a file in docs/benchmarks/)",
        "--ours": "the file is one of our own runs",
        "--issue": "the number of the issue the file came from",
        "--author": "the GitHub username of the issue's author; unless --credit, the file must not hold it",
        "--credit": "put the author's username in the file, as the report asked",
        "--data": "SciFact only: the folder fetch wrote, so no query's text goes in",
        "--refuse": "another name for combine to refuse, such as a name of the Mac a run of ours was made on",
        "--ref": "where to look for the versions of the script (default main)",
        "--check": "write nothing, and fail when the page differs from the files",
    }

    def test_the_subcommands_options_and_help_are_pinned(self):
        ap = BR.build_parser()
        subs = [a for a in ap._actions if isinstance(a, argparse._SubParsersAction)][0]
        self.assertEqual(sorted(subs.choices), ["add", "check", "page", "uncredit"])
        for c in subs._choices_actions:
            self.assertEqual(c.help, self.HELP[c.dest])
        want = {"check": ["FILE", "--ours", "--issue", "--author", "--credit", "--data", "--refuse", "--ref"],
                "add": ["FILE", "--ours", "--issue", "--author", "--credit", "--data", "--refuse", "--ref"],
                "uncredit": ["FILE"], "page": ["--check"]}
        for name, p in subs.choices.items():
            got = []
            for a in p._actions:
                if isinstance(a, argparse._HelpAction):
                    continue
                key = a.option_strings[0] if a.option_strings else a.metavar
                got.append(key)
                self.assertEqual(a.help, self.HELP[key], (name, key))
            self.assertEqual(got, want[name])
        a = ap.parse_args(["check", "f.json", "--issue", "12", "--author", "octocat"])
        self.assertEqual((a.ref, a.refuse, a.ours, a.credit, a.data), ("main", [], False, False, None))

    def test_the_docstring_and_the_exit_codes(self):
        doc = BR.__doc__
        for phrase in ("python3 scripts/benchmark_results.py check FILE", "uncredit FILE", "page [--check]",
                       "Exit codes: 0 done; 1 a check failed; 2 usage; 3 refused for what the file holds.",
                       "Standard library only; Python 3.9 and later"):
            self.assertIn(phrase, doc)
        err = io.StringIO()
        with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaises(SystemExit) as e:
                BR.main(["check"])
        self.assertEqual(e.exception.code, 2)
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(BR.main([]), 2)

    def test_the_39_grammar_the_standard_library_only_and_ascii(self):
        import ast
        src = SCRIPT.read_text(encoding="utf-8")
        tree = ast.parse(src, feature_version=(3, 9))
        mods = set()
        for n in ast.walk(tree):
            if isinstance(n, ast.Import):
                mods |= {a.name.split(".")[0] for a in n.names}
            elif isinstance(n, ast.ImportFrom) and n.level == 0:
                mods.add(n.module.split(".")[0])
        self.assertEqual(mods, {"__future__", "argparse", "hashlib", "importlib", "json", "os", "re", "shutil",
                                "subprocess", "sys", "tempfile"})
        self.assertEqual([c for c in src if ord(c) > 126 or (ord(c) < 32 and c != "\n")], [])

    def test_the_systems_python_finds_its_repository(self):
        py = "/usr/bin/python3"
        if not os.path.exists(py):
            self.skipTest("no /usr/bin/python3")
        with tempfile.TemporaryDirectory(prefix="br-", dir="/tmp") as d:
            (Path(d) / "scripts").mkdir()
            (Path(d) / "docs").mkdir()
            shutil.copyfile(str(SCRIPT), os.path.join(d, "scripts", "benchmark_results.py"))
            (Path(d) / "docs" / "benchmarks.md").write_text(PAGE, encoding="utf-8")
            r = subprocess.run([py, "-I", "-B", os.path.join(d, "scripts", "benchmark_results.py"), "page"],
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd="/", timeout=120)
            self.assertEqual((r.returncode, r.stdout.decode(), r.stderr.decode()), (0, "wrote docs/benchmarks.md\n", ""))
            r = subprocess.run([py, "-I", "-B", os.path.join(d, "scripts", "benchmark_results.py"), "page", "--check"],
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd="/", timeout=120)
            self.assertEqual(r.returncode, 0, r.stderr)


@needs_script
@needs_git
class TestTheNovemberSetInTheHistory(unittest.TestCase):
    """The real November set, from the repository's history, where it has one: check finds its runs in already."""

    def test_the_november_set_is_in_already(self):
        def git(*args):
            try:
                r = subprocess.run(["git", "-C", str(ROOT)] + list(args), stdout=subprocess.PIPE,
                                   stderr=subprocess.PIPE, timeout=120, env=dict(os.environ, GIT_OPTIONAL_LOCKS="0"))
            except (OSError, subprocess.SubprocessError):
                return None
            return r.stdout if r.returncode == 0 else None
        raw = git("show", "c27c7c7375f81ade3e0414639f489ed3674f9ace:docs/benchmarks/scifact-2026-11.json")
        if raw is None:
            self.skipTest("the repository's history isn't here (a one-commit checkout)")
        self.assertEqual(hashlib.sha256(raw).hexdigest(), BR.NOVEMBER_SET_SHA256)
        script = git("show", "c27c7c7375f81ade3e0414639f489ed3674f9ace:scripts/bench_scifact.py")
        self.assertEqual(hashlib.sha256(script).hexdigest(), BR.NOVEMBER_SCRIPT_SHA256)
        with tempfile.TemporaryDirectory(prefix="br-", dir="/tmp") as d:
            p = os.path.join(d, "scifact-2026-11.json")
            with open(p, "wb") as f:
                f.write(raw)
            o = SimpleNamespace(file=p, ours=True, issue=None, author=None, credit=False, data=None, refuse=[],
                                ref="HEAD")
            with self.assertRaises(BR.Stop) as e:
                BR.check(str(ROOT), o, say=lambda s: None)
        self.assertEqual((e.exception.code, e.exception.line),
                         (1, "failed: scifact-2026-11.json is in docs/benchmarks/ already, as "
                             "scifact/2026-11-25-mac17-8-1.json"))



def conditions_block(clean):
    """A run's conditions block as a published file holds it, cut to what the Test conditions table reads."""
    c = {"schema": 1, "recorder_version": "0.1.4", "published": "reduced", "clean": clean,
         "not_clean": [] if clean else ["thermal pressure above nominal"],
         "machine": {"name": "MacBook Air", "chip": "Apple M2", "memory_gb": 16, "os": "macOS 26.6"},
         "setup": {"power": "AC", "nice": 0, "priority": 31},
         "start": {"date": "2026-12-18", "gate": {"met": clean, "waited_s": 240}},
         "run": {"die_max_c": {"mean": 71.0, "max": 85.0}, "memory": {"tool_peak_rss_gb": 2.7}},
         "sensors": {"source": "the Mac's own sensors"}}
    return c


def sf_page_env(conditions=None):
    """A SciFact version 2 file's envelope as the page reads it: the full, fast and exact phases with their times."""
    phase = {"modes_used": {"fast": 300}, "mode": "fast", "quality": {"ndcg@10": 0.7, "recall@10": 0.8, "mrr@10": 0.6},
             "cold": {"client_ms": 2000.0}, "warm": {"client_ms": {"p50": 120.0}}}
    result = {"contract": "hayfind-bench-scifact", "version": 2,
              "profile": {"tier": "small", "embedder": "f2llm-v2-0.6b", "reranker": None},
              "builds": [{"collect": {"wall_s": 30.0}, "embed": {"run_s": 900.0}}],
              "search": {"full": dict(phase), "fast": dict(phase), "exact": dict(phase, mode="exact")}}
    if conditions is not None:
        result["conditions"] = conditions
    return {"result_contract": "hayfind-bench-scifact", "result_version": 2, "mac": dict(MAC), "date": "2026-12-18",
            "hayfind": "0.1.6", "source": "ours", "result": result}


@unittest.skipUnless(BR is not None, "scripts/ is only in a work tree")
class TestTheConditions(unittest.TestCase):
    """A run's conditions block on the page: a run that wasn't clean shows no timings, and each run with a block gets
    its Test conditions table under its version's table."""

    def times(self, env):
        rows = BR.scifact_rows_2("benchmarks/scifact/x.json", env)
        return [[c.strip() for c in row.split("|")[10:13]] for row in rows]

    def test_a_run_that_wasnt_clean_shows_no_timings(self):
        got = self.times(sf_page_env(conditions_block(clean=False)))
        self.assertEqual(got[0], ["not clean"] * 3)              # full
        self.assertEqual(got[1], ["not clean"] * 3)              # fast
        self.assertEqual(got[2], ["-", "-", "-"])                # exact never has times

    def test_a_clean_run_and_a_run_before_blocks_show_them(self):
        for what, env in (("clean", sf_page_env(conditions_block(clean=True))), ("no block", sf_page_env())):
            with self.subTest(what):
                got = self.times(env)
                self.assertEqual(got[0], ["15.5 min", "2.00 s", "0.12 s"])
                self.assertNotIn("not clean", json.dumps(got))

    def test_a_pair_or_a_run_without_a_block_has_no_conditions(self):
        self.assertIsNone(BR.conditions_of(sf_page_env()))
        self.assertIsNone(BR.conditions_of({"result": {"checks": []}}))
        self.assertIsNone(BR.conditions_of({"result": {"conditions": "not a block"}}))

    def test_the_conditions_table_is_the_shared_one(self):
        env = sf_page_env(conditions_block(clean=False))
        lines = BR.conditions_lines("scifact", "benchmarks/scifact/x.json", env)
        self.assertEqual(lines[:3], ["", "Test conditions of the run of [2026-12-18](benchmarks/scifact/x.json) on "
                                         "Apple M2, 16 GB, Mac14,2 with `f2llm-v2-0.6b`:", ""])
        bc = BR._bench_conditions()
        self.assertEqual("\n".join(lines[3:]), bc.table(env["result"]["conditions"], "hayfind",
                                                        ("documents", 1000, "1,000 documents indexed and searched")))
        self.assertIn("| Not clean, so its timings, energy and memory aren't published | thermal pressure above nominal |",
                      lines)
        self.assertIn("| hayfind's peak memory | not published: the run wasn't clean |", lines)

    def test_the_page_puts_each_table_under_its_versions_rows(self):
        clean, dirty = sf_page_env(conditions_block(clean=True)), sf_page_env(conditions_block(clean=False))
        files = {b: [] for b in BR.ORDER}
        files["scifact"] = [("2026-12-18-mac14-2-1.json", clean), ("2026-12-18-mac14-2-2.json", sf_page_env()),
                            ("2026-12-18-mac14-2-3.json", dirty)]
        with mock.patch.object(BR, "accepted", return_value=files):
            page = BR.render(str(ROOT)).split("\n")
        heads = [i for i, line in enumerate(page) if line.startswith("Test conditions of the run of ")]
        self.assertEqual([page[i].split("](")[1].split(")")[0] for i in heads],
                         ["benchmarks/scifact/2026-12-18-mac14-2-1.json",
                          "benchmarks/scifact/2026-12-18-mac14-2-3.json"])
        last_row = max(i for i, line in enumerate(page) if "2026-12-18-mac14-2-3.json) |" in line)
        self.assertLess(last_row, heads[0])
        self.assertEqual(page[heads[0] + 1], "")
        self.assertEqual(page[heads[0] + 2], "| Condition | |")


if __name__ == "__main__":
    unittest.main()
