"""test_s_bench_fused.py - the fused list of the benchmark scripts: one table of cases, and every scripts/bench_*.py
that defines fuse checked against it.

    scripts/run-tests.sh test_s_bench_fused

A benchmark script that measures a fused list fuses its fast list and its exact list (each its top 50) by reciprocal
rank fusion with k 60 and equal weights, in one function, fuse(fast_ids, exact_ids, k=60): a document gets
1/(k + its rank) from each list that holds it, ranks counted from 1, and the sums order the union of the two lists,
the higher first; a tie goes to the better fast rank, then the better exact rank, then the smaller document id. A
document in neither list isn't in the fused list. Each list holds a document once: a caller removes repeats before
fuse (bench_scifact.py already does with the ids it ranks), so no case has one and how a fuse treats one isn't
checked.

* **The table.** Its cases: both lists empty, each list alone, a document in one list only, ties (the same sum, and
  one list's rank against the other's, each against the ids' order), the k-60 arithmetic on three hand-computed
  cases, an order that only k 60 with ranks counted from 1 gives (k 59 and k 61 don't), the union of two lists of
  50, whole-number ids, and a k other than 60. The table is checked first against a reference written here from the
  rule, once in exact fractions and once in floats, so no case's order depends on rounding, and the hand-computed
  scores are the reference's.
* **The scripts.** The glob finds every scripts/bench_*.py; a script that defines fuse at its top level (read from
  its text, nothing imported) is loaded, and its fuse must take (fast_ids, exact_ids, k=60), each of the three by
  position or by name, give every case's order as a list (k given by position, and once by name), and leave both
  lists as they were. A script whose text names a fused list (the whole word, in any letter case) must define fuse,
  so a benchmark script added later can't leave the table out.
* **The check itself.** A fuse written from the rule passes it; one whose k can only be named or only be given by
  position, one counting ranks from 0, one breaking ties by the id alone, one that changes a list it was given and
  one that gives a tuple don't. The word is found whole and in any letter case, never inside another word.

Standard library only; runs on /usr/bin/python3 3.9. Nothing reaches the network; the scripts are only read, and
those that define fuse are imported.
"""
from __future__ import annotations

import ast
import copy
import importlib.util
import inspect
import re
import sys
import tempfile
import unittest
from fractions import Fraction
from pathlib import Path

import _harness  # noqa: F401  (refuses a real HOME before anything here runs)

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
K = 60
NAMES_A_FUSED_LIST = re.compile(r"(?<![A-Za-z0-9_])fused(?![A-Za-z0-9_])", re.IGNORECASE)
needs_scripts = unittest.skipUnless((SCRIPTS / "bench_scifact.py").is_file(), "scripts/ is only in a work tree")


def ids(prefix, n):
    return ["%s%02d" % (prefix, i) for i in range(1, n + 1)]


def interleaved(a, b):
    out = []
    for x, y in zip(a, b):
        out += [x, y]
    return out


def placed(prefix, n, at):
    """A list of n ids made with `prefix`, with the documents of `at` ({rank: document}) at their ranks."""
    out = ids(prefix, n)
    for rank, d in at.items():
        out[rank - 1] = d
    return out


def by_rank(fast, exact, leave_out):
    """The documents of `fast` and `exact` but `leave_out`, rank by rank, the fast list's first at each rank: the fused
    order of documents that each sit in one list only."""
    out = []
    for i in range(max(len(fast), len(exact))):
        out += [d for d in (fast[i:i + 1] + exact[i:i + 1]) if d not in leave_out]
    return out


def exact_tie(x, y):
    """A case where x (fast rank, exact rank) and y (fast rank, exact rank) score the same, exactly, and only one list
    holds each other document: the fused list starts x, y (x's fast rank is the better), then the rest by rank."""
    fast = placed("f", max(x[0], y[0]), {x[0]: "x", y[0]: "y"})
    exact = placed("e", max(x[1], y[1]), {x[1]: "x", y[1]: "y"})
    return fast, exact, None, ["x", "y"] + by_rank(fast, exact, {"x", "y"}), None


# The cases: (name, fast list, exact list, k or None for fuse's default, the fused order, the hand-computed scores or
# None). Each score is 1/(k + rank) summed over the lists holding the document; no list holds a document twice.
CASES = [
    ("both lists empty", [], [], None, [], None),
    ("the fast list alone", ["a", "b", "c"], [], None, ["a", "b", "c"], None),
    ("the exact list alone", [], ["c", "b"], None, ["c", "b"], None),
    ("a document in one list only", ["a", "b"], ["b", "c"], None, ["b", "a", "c"], None),
    ("a tie on the same sum goes to the better fast rank", ["b", "a"], ["a", "b"], None, ["b", "a"], None),
    ("a tie between one list's rank and the other's goes to the fast list", ["c", "d"], ["a", "b"], None,
     ["c", "a", "d", "b"], None),
    ("k 60 by hand: both lists against one", ["a", "b", "c"], ["c", "a"], None, ["a", "c", "b"],
     {"a": Fraction(123, 3782), "b": Fraction(1, 62), "c": Fraction(124, 3843)}),
    ("k 60 by hand: a document in both lists above a first rank", ["x", "y"], ["z", "w", "y"], None,
     ["y", "x", "z", "w"],
     {"x": Fraction(1, 61), "y": Fraction(125, 3906), "z": Fraction(1, 61), "w": Fraction(1, 62)}),
    ("k 60 by hand: rank 50 of the fast list and rank 1 of the exact list", ids("d", 50), ["d50", "x01"], K,
     ["d50", "d01", "d02", "x01"] + ids("d", 49)[2:],
     {"d50": Fraction(171, 6710), "d01": Fraction(1, 61), "d02": Fraction(1, 62), "x01": Fraction(1, 62)}),
    ("the union of two lists of 50 is 100", ids("f", 50), ids("e", 50), None, interleaved(ids("f", 50), ids("e", 50)),
     None),
    ("k 60 with ranks counted from 1", ["p", "q", "f3", "f4", "r", "s"],
     ids("e", 7) + ["r", "s"] + ids("e", 12)[9:] + ["p", "q"], None,
     ["p", "r", "s", "q"] + ids("e", 2) + ["f3", "e03", "f4"] + ids("e", 7)[3:] + ids("e", 12)[9:], None),
    ("whole-number ids", [3, 4, 2], [2, 1], None, [2, 3, 4, 1], None),
    ("k 60 by default", ["a", "x", "b"], ["y", "z", "b"], None, ["b", "a", "y", "x", "z"], None),
    ("k is the caller's: k 1 makes three documents tie", ["a", "x", "b"], ["y", "z", "b"], 1, ["a", "b", "y", "x", "z"],
     None),
    ("an exact tie, fast 12 and exact 28 against fast 39 and exact 6",) + exact_tie((12, 28), (39, 6)),
    ("an exact tie, fast 28 and exact 12 against fast 39 and exact 6",) + exact_tie((28, 12), (39, 6)),
    ("an exact tie, fast 30 and exact 50 against fast 39 and exact 39",) + exact_tie((30, 50), (39, 39)),
]
# The cases whose two leading documents tie exactly while their sums in floats differ in the last place, the wrong
# way: summed in floats, their order would follow the rounding, not the rule.
EXACT_TIES = [c[0] for c in CASES if c[0].startswith("an exact tie, ")]


def reference_scores(fast, exact, k=K, number=Fraction):
    """{document: its score}, by the rule, in `number` arithmetic."""
    scores = {}
    for ranked in (fast, exact):
        for rank, d in enumerate(ranked, 1):
            scores[d] = scores.get(d, number(0)) + number(1) / (k + rank)
    return scores


def reference_order(fast, exact, k=K, number=Fraction):
    """The fused order by the rule: the higher score, then the better fast rank, then the better exact rank, then the
    smaller id; a document missing from a list ranks below every document in it."""
    scores = reference_scores(fast, exact, k, number)
    fr = {d: i for i, d in enumerate(fast, 1)}
    er = {d: i for i, d in enumerate(exact, 1)}
    absent = len(fast) + len(exact) + 1
    return sorted(scores, key=lambda d: (-scores[d], fr.get(d, absent), er.get(d, absent), d))


def names_a_fused_list(text):
    return NAMES_A_FUSED_LIST.search(text) is not None


def fuse_problems(fuse):
    """What `fuse` gets wrong against the table, one line each; [] when nothing."""
    params = list(inspect.signature(fuse).parameters.values())
    if [p.name for p in params] != ["fast_ids", "exact_ids", "k"]:
        return ["its parameters are %s" % ", ".join(p.name for p in params)]
    if any(p.kind is not inspect.Parameter.POSITIONAL_OR_KEYWORD for p in params):
        return ["a parameter can't be given both by position and by name"]
    if params[2].default != K:
        return ["k's default is %r" % (params[2].default,)]
    problems = []
    by_name = [c for c in CASES if c[3] not in (None, K)][0]
    for (name, fast, exact, k, want, _scores), named in [(c, False) for c in CASES] + [(by_name, True)]:
        a, b = copy.deepcopy(fast), copy.deepcopy(exact)
        name += ", k by name" if named else ""
        try:
            got = fuse(a, b) if k is None else fuse(a, b, k=k) if named else fuse(a, b, k)
        except Exception as e:  # noqa: BLE001  (any failure is the fuse's)
            problems.append("%s: %s" % (name, type(e).__name__))
            continue
        if not isinstance(got, list):
            problems.append("%s: gave a %s, not a list" % (name, type(got).__name__))
        elif got != want:
            problems.append("%s: gave %s" % (name, repr(got)[:200]))
        if (a, b) != (fast, exact):
            problems.append("%s: changed a list it was given" % name)
    return problems


def top_level_names(tree):
    """Every name a module binds at its top level: by def or class, by an assignment of any kind (a name stored to,
    in a tuple too), by an import (its `as` name, else its first part) and by an except clause's `as`, inside the
    module's if, try, with and loop blocks as well; never a name bound inside a function, a class, a lambda or a
    comprehension."""
    names, todo = set(), list(tree.body)
    while todo:
        n = todo.pop()
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.add(n.name)
            todo.extend(n.decorator_list)
            continue
        if isinstance(n, (ast.Lambda, ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)):
            continue                                       # their names are their own
        if isinstance(n, (ast.Import, ast.ImportFrom)):
            names.update((a.asname or a.name).split(".")[0] for a in n.names)
        elif isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store):
            names.add(n.id)
        elif isinstance(n, ast.ExceptHandler) and n.name:
            names.add(n.name)
        todo.extend(ast.iter_child_nodes(n))
    return names


def defines_fuse(path):
    """Whether the script at `path` binds fuse at its top level (a def, an assignment, an import), read from its
    text."""
    return "fuse" in top_level_names(ast.parse(path.read_text(encoding="utf-8"), filename=str(path)))


def bench_scripts():
    return sorted(SCRIPTS.glob("bench_*.py"))


def load_fuse(path):
    sys.dont_write_bytecode = True
    spec = importlib.util.spec_from_file_location("fused_check_%s" % path.stem, str(path))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.fuse


class TestTheTable(unittest.TestCase):
    def test_every_case_follows_the_rule_in_fractions_and_in_floats(self):
        for name, fast, exact, k, want, _scores in CASES:
            with self.subTest(case=name):
                kk = K if k is None else k
                self.assertEqual(reference_order(fast, exact, kk, Fraction), want)
                if name not in EXACT_TIES:
                    self.assertEqual(reference_order(fast, exact, kk, float), want)

    def test_the_exact_ties_tie_exactly_and_floats_order_them_against_the_rule(self):
        self.assertEqual(len(EXACT_TIES), 3)
        for name, fast, exact, k, want, _scores in [c for c in CASES if c[0] in EXACT_TIES]:
            with self.subTest(case=name):
                scores = reference_scores(fast, exact, K if k is None else k)
                self.assertEqual(scores["x"], scores["y"])
                self.assertEqual(want[:2], ["x", "y"])
                self.assertLess(fast.index("x"), fast.index("y"))
                floats = reference_scores(fast, exact, K if k is None else k, float)
                self.assertLess(floats["x"], floats["y"])
                self.assertEqual(reference_order(fast, exact, K if k is None else k, float)[:2], ["y", "x"])

    def test_the_hand_computed_scores_are_the_rules(self):
        by_hand = [(name, fast, exact, k, scores) for name, fast, exact, k, _want, scores in CASES if scores]
        self.assertEqual(len(by_hand), 3)
        for name, fast, exact, k, scores in by_hand:
            with self.subTest(case=name):
                got = reference_scores(fast, exact, K if k is None else k)
                self.assertEqual({d: got[d] for d in scores}, scores)

    def test_one_case_tells_k_60_from_k_59_and_k_61(self):
        _name, fast, exact, _k, want, _scores = [c for c in CASES if c[0] == "k 60 with ranks counted from 1"][0]
        for k in (K - 1, K + 1):
            with self.subTest(k=k):
                self.assertNotEqual(reference_order(fast, exact, k), want)

    def test_the_cases_are_well_formed(self):
        self.assertEqual(len({c[0] for c in CASES}), len(CASES))
        for name, fast, exact, _k, want, _scores in CASES:
            with self.subTest(case=name):
                self.assertLessEqual(max(len(fast), len(exact)), 50)
                self.assertEqual(len(set(fast)), len(fast))
                self.assertEqual(len(set(exact)), len(exact))
                self.assertEqual(sorted(map(str, want)), sorted(map(str, set(fast) | set(exact))))


@needs_scripts
class TestTheScripts(unittest.TestCase):
    def test_the_glob_sees_the_benchmark_scripts(self):
        names = [p.name for p in bench_scripts()]
        for name in ("bench_belebele.py", "bench_scifact.py"):
            self.assertIn(name, names)

    def test_a_script_that_names_a_fused_list_defines_fuse(self):
        for path in bench_scripts():
            with self.subTest(script=path.name):
                if names_a_fused_list(path.read_text(encoding="utf-8")):
                    self.assertTrue(defines_fuse(path), "%s names a fused list but defines no fuse" % path.name)

    def test_every_scripts_fuse_follows_the_table(self):
        for path in [p for p in bench_scripts() if defines_fuse(p)]:
            with self.subTest(script=path.name):
                self.assertEqual(fuse_problems(load_fuse(path)), [])


# Stand-in fuses for the check itself: one by the rule, and one for each way a fuse can go wrong.
def by_the_rule(fast_ids, exact_ids, k=60):
    return reference_order(fast_ids, exact_ids, k)


def k_by_name_only(fast_ids, exact_ids, *, k=60):
    return reference_order(fast_ids, exact_ids, k)


def k_by_position_only(fast_ids, exact_ids, k=60, /):
    return reference_order(fast_ids, exact_ids, k)


def ranks_from_0(fast_ids, exact_ids, k=60):
    return reference_order(fast_ids, exact_ids, k - 1)


def ties_by_id(fast_ids, exact_ids, k=60):
    scores = reference_scores(fast_ids, exact_ids, k)
    return sorted(scores, key=lambda d: (-scores[d], d))


def sums_in_floats(fast_ids, exact_ids, k=60):
    return reference_order(fast_ids, exact_ids, k, float)


def changes_its_lists(fast_ids, exact_ids, k=60):
    out = reference_order(fast_ids, exact_ids, k)
    fast_ids.reverse()
    return out


def gives_a_tuple(fast_ids, exact_ids, k=60):
    return tuple(reference_order(fast_ids, exact_ids, k))


class TestTheCheck(unittest.TestCase):
    def test_a_fuse_by_the_rule_passes(self):
        self.assertEqual(fuse_problems(by_the_rule), [])

    def test_what_the_check_refuses(self):
        for fuse in (k_by_name_only, k_by_position_only, ranks_from_0, ties_by_id, changes_its_lists, gives_a_tuple):
            with self.subTest(fuse=fuse.__name__):
                self.assertNotEqual(fuse_problems(fuse), [])

    def test_a_fuse_summing_floats_fails_on_the_exact_ties_only(self):
        problems = fuse_problems(sums_in_floats)
        self.assertEqual(len(problems), len(EXACT_TIES), problems)
        for name, line in zip(EXACT_TIES, problems):
            self.assertTrue(line.startswith(name + ": gave "), line)

    def test_any_top_level_binding_of_fuse_defines_it(self):
        binds = ["def fuse(fast_ids, exact_ids, k=60):\n    return []\n",
                 "async def fuse(fast_ids, exact_ids, k=60):\n    return []\n",
                 "def _rrf(fast_ids, exact_ids, k=60):\n    return list(fast_ids)\n\n\nfuse = _rrf\n",
                 "fuse: object = print\n", "fuse = other = print\n", "fuse, other = print, print\n",
                 "from bench_other import fuse\n", "from bench_other import rrf as fuse\n",
                 "import fuse\n", "import bench_other as fuse\n",
                 "try:\n    from bench_other import fuse\nexcept ImportError:\n    fuse = None\n",
                 "if True:\n    def fuse(fast_ids, exact_ids, k=60):\n        return []\n",
                 "class fuse(object):\n    pass\n", "for fuse in (print,):\n    pass\n",
                 "with open(__file__) as fuse:\n    pass\n"]
        others = ["def rrf(fast_ids, exact_ids, k=60):\n    fuse = 1\n    return [fuse]\n",
                  "class Ranks(object):\n    def fuse(self, fast_ids, exact_ids, k=60):\n        return []\n",
                  "class Ranks(object):\n    fuse = print\n", "print(fuse)\n", "from bench_other import fuse as rrf\n",
                  "import bench_other.fuse as rrf\n", "rrf = lambda fuse: fuse\n", "x = [fuse for fuse in ()]\n",
                  "fused = print\n", "from bench_other import *"]
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "bench_x.py"
            for text, want in [(t, True) for t in binds] + [(t, False) for t in others]:
                with self.subTest(text=text):
                    path.write_text(text, encoding="utf-8")
                    self.assertIs(defines_fuse(path), want)

    def test_the_word_is_found_whole_and_in_any_letter_case(self):
        for text in ("fused", "the fused list", 'HEAD = "| Fused MRR | Fused Recall@1 |"', "FUSED", "ranks.fused[]",
                     '"answers-fused.jsonl"'):
            self.assertTrue(names_a_fused_list(text), text)
        for text in ("refused", "Refused", "confused", "unfused", "fused_ids", "fusedness", "fuse", "fusion"):
            self.assertFalse(names_a_fused_list(text), text)


if __name__ == "__main__":
    unittest.main()
