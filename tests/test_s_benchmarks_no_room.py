"""test_s_benchmarks_no_room.py - nothing about the room a benchmark ran in reaches the repository: no run file in
docs/benchmarks/ holds it, the benchmarks page draws no row for it, benchmark_results.py refuses a file that holds
it, and the benchmark scripts neither read it nor write it.

    scripts/run-tests.sh test_s_benchmarks_no_room

* **The repository's own files**, read as they are, without benchmark_results.py: no file under docs/benchmarks/
  holds a room reader's field (ambient, ambient_failure, room, temp_c, humidity_pct) at any depth, and
  docs/benchmarks.md has no row for the room and doesn't say ambient or humidity. The walk finds a field at any
  depth, in a mapping or a list.
* **benchmark_results.py.** page refuses (exit 3), writing nothing, a file in docs/benchmarks/ that holds ambient or
  ambient_failure at any depth, naming the file and each field; check refuses an attachment that holds one before
  it runs anything, naming the attachment; a page drawn from a run with a conditions block has no row for the room,
  whichever bench_conditions.py is vendored, and otherwise the shared Test conditions table.
* **The benchmark scripts.** bench_files.py, bench_scifact.py and bench_belebele.py take no --ambient on any
  subcommand, pass the recorder no ambient reader, say nothing of one in their help or docstrings, and their
  published_conditions() gives what bench_conditions.public() gives less ambient and ambient_failure, which a
  recorder before 0.1.9 writes in every block.

Standard library only; runs on /usr/bin/python3 3.9. Nothing reaches the network; every folder it writes is a temp
folder, and the repository's own files are only read.
"""
from __future__ import annotations

import argparse
import ast
import contextlib
import copy
import importlib.util
import io
import json
import re
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import _harness  # noqa: F401  (refuses a real HOME before anything here runs)

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
DOCS = ROOT / "docs"
BENCH_SCRIPTS = ("bench_files.py", "bench_scifact.py", "bench_belebele.py")

# A room reader's fields as JSON keys: the two bench_conditions.py 0.1.8 and earlier write in a conditions block, and
# those a reader prints.
ROOM_FIELDS = {"ambient", "ambient_failure", "room", "temp_c", "humidity_pct"}
# A Markdown table row for the room, as bench_conditions.py 0.1.8's table drew one, and words only a room reading says.
ROOM_ROW = re.compile(r"^\s*\|\s*(?:the\s+)?room\b", re.I | re.M)
ROOM_WORDS = re.compile(r"\b(?:ambient|humidity|temp_c|humidity_pct)\b", re.I)
# What a benchmark script's help never says: an option or a field of a room reader, or the room itself.
HELP_WORDS = re.compile(r"--ambient|\btemp_c\b|humidity|\bthe room\b", re.I)


def load(path, name):
    sys.dont_write_bytecode = True
    spec = importlib.util.spec_from_file_location(name, str(path))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


BR = load(SCRIPTS / "benchmark_results.py", "benchmark_results") \
    if (SCRIPTS / "benchmark_results.py").is_file() else None
needs_br = unittest.skipUnless(BR is not None, "scripts/ is only in a work tree")
needs_scripts = unittest.skipUnless(all((SCRIPTS / s).is_file() for s in BENCH_SCRIPTS),
                                    "scripts/ is only in a work tree")


def keys_in(value):
    """(dotted path, key) of every key of every mapping in the JSON value `value`, at any depth."""
    stack = [("", value)]
    while stack:
        at, v = stack.pop()
        if isinstance(v, dict):
            for k, x in v.items():
                here = "%s.%s" % (at, k) if at else str(k)
                yield here, k
                stack.append((here, x))
        elif isinstance(v, list):
            stack.extend(("%s[%d]" % (at, i), x) for i, x in enumerate(v))


def room_fields_in(value):
    return sorted(path for path, k in keys_in(value) if k in ROOM_FIELDS)


# ------------------------------------------------------------------ the repository's own files


@unittest.skipUnless((DOCS / "benchmarks.md").is_file(), "docs/ is only in a work tree")
class TestTheRepositorysFiles(unittest.TestCase):
    def run_files(self):
        top = DOCS / "benchmarks"                        # but for the chart, whose figures history.json holds too
        return sorted(p for p in top.rglob("*") if p.is_file() and p != top / "history.svg") if top.is_dir() else []

    def test_no_run_file_holds_a_room_field(self):
        for p in self.run_files():
            rel = p.relative_to(ROOT).as_posix()
            with self.subTest(file=rel):
                doc = json.loads(p.read_bytes().decode("utf-8"))
                self.assertEqual(room_fields_in(doc), [], rel)

    def test_the_page_has_no_row_for_the_room(self):
        text = (DOCS / "benchmarks.md").read_text(encoding="utf-8")
        self.assertEqual(ROOM_ROW.findall(text), [])
        self.assertEqual(ROOM_WORDS.findall(text), [])

    def test_the_walk_finds_a_field_at_any_depth(self):
        doc = {"result": {"runs": [{"x": 1}, {"conditions": {"ambient_failure": "the reader printed nothing"}}],
                          "ambient": "not recorded"}}
        self.assertEqual(room_fields_in(doc), ["result.ambient", "result.runs[1].conditions.ambient_failure"])
        self.assertEqual(room_fields_in({"result": {"conditions": {"sensors": {"source": "s"}}}}), [])
        self.assertTrue(ROOM_ROW.search("| Setup | on mains power |\n| The room | not recorded |\n"))
        self.assertFalse(ROOM_ROW.search("| Chip temperature | not recorded |\n"))


# ------------------------------------------------------------------ benchmark_results.py


PAGE = "# Benchmarks\n\nWords before.\n\n%s\n%s\n\nWords after.\n"
NAME = "2026-12-18-mac14-2-1.json"
MAC = {"model": "Mac14,2", "chip": "Apple M2", "memory_gb": 16, "macos": "26.6"}
REFUSAL = "no run file may hold anything about the room a run was made in"


def conditions_block():
    """A run's conditions block as a published file holds it from bench_conditions.py 0.1.9 on: no ambient field."""
    return {"schema": 1, "recorder_version": "0.1.9", "published": "reduced", "clean": True, "not_clean": [],
            "machine": {"name": "MacBook Air", "chip": "Apple M2", "memory_gb": 16, "os": "macOS 26.6"},
            "setup": {"power": "AC", "nice": 0, "priority": 31},
            "start": {"date": "2026-12-18", "gate": {"met": True, "waited_s": 240}},
            "run": {"memory": {"tool_peak_rss_gb": 2.7}}, "sensors": {"source": "the Mac's own sensors"}}


def sf_env(conditions):
    """A SciFact version 2 file's envelope as the page reads it, with a conditions block."""
    phase = {"modes_used": {"fast": 300}, "mode": "fast", "quality": {"ndcg@10": 0.7, "recall@10": 0.8, "mrr@10": 0.6},
             "cold": {"client_ms": 2000.0}, "warm": {"client_ms": {"p50": 120.0}}}
    result = {"contract": "hayfind-bench-scifact", "version": 2,
              "profile": {"tier": "small", "embedder": "f2llm-v2-0.6b", "reranker": None},
              "builds": [{"collect": {"wall_s": 30.0}, "embed": {"run_s": 900.0}}],
              "search": {"full": dict(phase), "fast": dict(phase), "exact": dict(phase, mode="exact")},
              "conditions": conditions}
    return {"result_contract": "hayfind-bench-scifact", "result_version": 2, "mac": dict(MAC), "date": "2026-12-18",
            "hayfind": "0.1.6", "source": "ours", "result": result}


@needs_br
class TestBenchmarkResultsRefusesTheRoom(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="br-room-", dir="/tmp")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        (self.root / "docs").mkdir()
        self.page = self.root / "docs" / "benchmarks.md"
        self.page.write_text(PAGE % (BR.BEGIN, BR.END), encoding="utf-8")

    def put(self, result):
        folder = self.root / "docs" / "benchmarks" / "scifact"
        folder.mkdir(parents=True, exist_ok=True)
        env = {"contract": BR.CONTRACT, "version": BR.VERSION, "benchmark": "scifact", "date": "2026-12-18",
               "mac": dict(MAC), "result": result}
        (folder / NAME).write_text(json.dumps(env, indent=1, sort_keys=True) + "\n", encoding="utf-8")
        return "docs/benchmarks/scifact/" + NAME

    def test_page_refuses_a_file_with_a_room_field_and_writes_nothing(self):
        for result, fields, them in (
                ({"conditions": {"ambient": "not recorded"}}, "result.conditions.ambient", "it"),
                ({"conditions": {"ambient_failure": "the reader printed nothing"}},
                 "result.conditions.ambient_failure", "it"),
                ({"runs": [{"x": 1}, {"conditions": {"ambient": "not recorded", "ambient_failure": "failed"}}]},
                 "result.runs[1].conditions.ambient, result.runs[1].conditions.ambient_failure", "them")):
            with self.subTest(fields=fields):
                rel = self.put(result)
                before = self.page.read_bytes()
                with self.assertRaises(BR.Stop) as e:
                    BR.page(str(self.root), say=lambda s: None)
                self.assertEqual((e.exception.code, e.exception.line),
                                 (3, "refused: %s holds %s: %s; take %s out of the file" % (rel, fields, REFUSAL,
                                                                                            them)))
                self.assertEqual(self.page.read_bytes(), before)

    def test_the_command_line_says_which_file(self):
        rel = self.put({"conditions": {"ambient": "not recorded"}})
        err = io.StringIO()
        with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
            for argv in (["page"], ["page", "--check"]):
                self.assertEqual(BR.main(argv, root=str(self.root)), 3, argv)
        self.assertEqual(err.getvalue().splitlines(),
                         ["refused: %s holds result.conditions.ambient: %s; take it out of the file" % (rel, REFUSAL)]
                         * 2)

    def test_check_refuses_an_attachment_with_a_room_field_before_it_runs_anything(self):
        attachment = self.root / "set.json"
        attachment.write_text(json.dumps({"contract": "hayfind-bench-files-set", "version": 1,
                                          "runs": [{"conditions": {"ambient": "not recorded"}}]}), encoding="utf-8")
        o = SimpleNamespace(file=str(attachment), ours=True, issue=None, author=None, credit=False, data=None,
                            refuse=[], ref="HEAD")
        nothing = mock.Mock(side_effect=AssertionError("ran"))
        with mock.patch.object(BR, "script_versions", nothing), mock.patch.object(BR, "run_combine", nothing), \
                mock.patch.object(BR, "accepted", nothing):
            with self.assertRaises(BR.Stop) as e:
                BR.check(str(self.root), o, say=lambda s: None)
        self.assertEqual((e.exception.code, e.exception.line),
                         (3, "refused: set.json holds runs[0].conditions.ambient: %s; take it out of each run's "
                             "result.json and combine again" % REFUSAL))
        nothing.assert_not_called()

    def test_the_page_draws_no_row_for_the_room(self):
        env = sf_env(conditions_block())
        with mock.patch.object(BR, "accepted", return_value={b: ([(NAME, env)] if b == "scifact" else [])
                                                             for b in BR.ORDER}):
            page = BR.render(str(self.root)).split("\n")
        self.assertEqual([line for line in page if ROOM_ROW.search(line)], [])
        at = page.index("| Condition | |")
        shared = BR._bench_conditions().table(env["result"]["conditions"], "hayfind",
                                              BR.CONDITIONS_PER["scifact"]).split("\n")
        want = [line for line in shared if not ROOM_ROW.search(line)]
        self.assertEqual(page[at:at + len(want)], want)
        self.assertEqual(page[at + len(want)], "")


# ------------------------------------------------------------------ the benchmark scripts


@needs_scripts
class TestTheBenchmarkScripts(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mods = {s: load(SCRIPTS / s, s[:-3] + "_no_room") for s in BENCH_SCRIPTS}

    def test_no_subcommand_takes_ambient(self):
        for s, mod in self.mods.items():
            ap = mod.build_parser()
            parsers = [ap] + [p for a in ap._actions if isinstance(a, argparse._SubParsersAction)
                              for p in a.choices.values()]
            self.assertGreater(len(parsers), 1, s)
            opts = [o for p in parsers for a in p._actions for o in a.option_strings]
            self.assertIn("--sensors-label", opts, s)
            self.assertEqual([o for o in opts if o.startswith("--amb")], [], s)
            for p in parsers:
                with self.subTest(script=s, parser=p.prog):
                    self.assertEqual(HELP_WORDS.findall(p.format_help()), [])

    def test_the_recorder_gets_no_ambient_reader(self):
        for s in BENCH_SCRIPTS:
            tree = ast.parse((SCRIPTS / s).read_text(encoding="utf-8"))
            calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call)
                     and getattr(n.func, "attr", getattr(n.func, "id", None)) == "Recorder"]
            self.assertEqual(len(calls), 1, s)
            self.assertEqual([k.arg for k in calls[0].keywords if k.arg in ("ambient", "read_ambient")], [], s)
            self.assertNotIn("**", [k.arg or "**" for k in calls[0].keywords], s)

    def test_the_scripts_say_nothing_of_a_room_reader(self):
        for s in BENCH_SCRIPTS:
            text = (SCRIPTS / s).read_text(encoding="utf-8")
            for word in ("--ambient", "temp_c", "humidity", "the room's temperature", "the room as a"):
                self.assertNotIn(word, text, s)

    def test_published_conditions_drops_the_room_fields_and_keeps_the_rest(self):
        block = {"schema": 1, "recorder_version": "0.1.8", "clean": True, "not_clean": [],
                 "machine": {"model": "Mac14,2"}, "setup": {"power": "AC"},
                 "start": {"time": "2026-12-18T09:30:00+00:00", "gate": None},
                 "idle_before": {"others": {"busy": ["one", "two"]}}, "run": {"others": {"busy": ["one"]}},
                 "ambient": "not recorded", "ambient_failure": "the reader printed nothing",
                 "sensors": {"source": "the Mac's own sensors", "failed_reads": 0}, "work": {"documents": 3}}
        for s, mod in self.mods.items():
            with self.subTest(script=s):
                kept = copy.deepcopy(block)
                got = mod.published_conditions(block)
                self.assertEqual(block, kept)                       # the input is left as it was
                want = mod.bench_conditions().public(block)
                for k in ("ambient", "ambient_failure"):
                    want.pop(k, None)
                self.assertEqual(got, want)
                self.assertEqual(room_fields_in(got), [])
                self.assertEqual((got["published"], got["start"]["date"]), ("reduced", "2026-12-18"))
                self.assertEqual(mod.published_conditions({k: v for k, v in block.items()
                                                           if k not in ("ambient", "ambient_failure")}), got)


if __name__ == "__main__":
    unittest.main()
