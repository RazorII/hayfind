"""test_s_calibrate_files.py: `hayfind calibrate-reword` reads only the files it is given, on the system Python (3.9).

    scripts/run-tests.sh test_s_calibrate_files

- neither --queries nor --reword, or only one of them: exit 0, one line naming both options and saying the default
  threshold stands, no file looked at and nothing written to the state folder (with --write too);
- both named, a file missing: as before, exit 0, the line saying the benchmark's cached files are missing (naming
  both paths) and that the default stands, nothing written;
- both named and there (a `~/` path expanded against HOME, as before): the threshold measured from them, written
  to state/reword-calibration.json only with --write, and only those two files looked at;
- the argparse definitions are unchanged (so the command line's golden doesn't move for them);
- the command's module names no benchmark folder of its own: test_hygiene's state-folder rule finds none in it,
  KNOWN_STATE_PATHS is empty, and the rule still catches the shape the old defaults had, planted in a copy of its
  text.

In-process through cli.main, in the runner's temp state (a temp tree of its own when run by hand). stdlib only;
runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import contextlib
import hashlib
import io
import json
import math
import os
import random
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from _harness import PKG, require_temp_home, temp_tree   # noqa: E402

_T = temp_tree("hf-cf-")             # a temp tree for every folder, unless the runner gave one
os.environ.setdefault("HAYFIND_FAKE_MODELS", "1")
os.environ.setdefault("HAYFIND_DRY_MAIL", "1")
os.environ["HAYFIND_NO_AUTODEPLOY"] = "1"
os.environ["HAYFIND_NO_LAUNCHD"] = "1"
require_temp_home("test_s_calibrate_files")

import test_hygiene                   # noqa: E402
from hayfind import cli               # noqa: E402
from hayfind import cmd_admin         # noqa: E402
from hayfind import common as C       # noqa: E402
from hayfind import searchlog         # noqa: E402

NAME_BOTH = "name both files, --queries"
MISSING = "the model benchmark's cached files are missing"


def run_cli(args):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            rc = cli.main(list(args))
        except SystemExit as e:
            rc = e.code if isinstance(e.code, int) else 2
    return rc, out.getvalue(), err.getvalue()


def unit(v):
    n = math.sqrt(sum(x * x for x in v))
    return [x / n for x in v]


def benchmark_files(folder, n=30, dim=256, seed=7):
    """A benchmark's two files as searchlog.calibrate reads them: question i and its rewrite at cosine
    0.50 + 0.01 i (so 80% of the pairs reach 0.56), random questions far apart."""
    rnd = random.Random(seed)
    vecs, reword = {}, {}

    def key(text):
        return hashlib.sha1(("query: " + chr(0) + text).encode()).hexdigest()

    for i in range(n):
        q, rw = "question %d" % i, "rewrite %d" % i
        v = unit([rnd.gauss(0, 1) for _ in range(dim)])
        other = unit([rnd.gauss(0, 1) for _ in range(dim)])
        dot = sum(a * b for a, b in zip(v, other))
        ortho = unit([o - dot * a for o, a in zip(other, v)])
        c = 0.50 + 0.01 * i
        vecs[key(q)] = v
        vecs[key(rw)] = [c * a + math.sqrt(1 - c * c) * b for a, b in zip(v, ortho)]
        reword[q] = {"rewrite": rw}
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "queries.json").write_text(json.dumps(vecs))
    (folder / "reword.json").write_text(json.dumps(reword))
    return folder / "queries.json", folder / "reword.json"


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(os.path.realpath(tempfile.mkdtemp(prefix="hf-cf-", dir="/tmp")))
        self.addCleanup(shutil.rmtree, str(self.tmp), True)
        self.cal = C.P.state / searchlog.CALIBRATION
        self.state_before = self.listing()
        self.addCleanup(lambda: self.cal.unlink() if self.cal.exists() else None)

    def listing(self):
        s = C.P.state
        return sorted(str(p.relative_to(s)) for p in s.rglob("*")) if s.is_dir() else []

    def looked_at(self, args):
        """Run the command with Path.is_file recording every path it is asked about; (rc, out, err, paths)."""
        seen = []
        real = Path.is_file

        def is_file(p):
            seen.append(str(p))
            return real(p)

        with mock.patch.object(Path, "is_file", is_file):
            rc, out, err = run_cli(["calibrate-reword"] + list(args))
        return rc, out, err, seen


class TestWithoutBothFiles(Base):
    def test_neither_option_says_so_and_writes_nothing(self):
        for write in ([], ["--write"]):
            with self.subTest(write=write):
                rc, out, err, seen = self.looked_at(write)
                self.assertEqual(rc, 0, err)
                self.assertEqual(out.splitlines(), ["calibrate-reword: name both files, --queries (the benchmark's "
                                                    "cached query vectors) and --reword (its question rewrites); the "
                                                    "%.2f default stands" % C.REWORD_SIM_DEFAULT])
                self.assertEqual(err, "")
                self.assertEqual(seen, [])
                self.assertFalse(self.cal.exists())
                self.assertEqual(self.listing(), self.state_before)

    def test_only_one_option_says_so_and_writes_nothing(self):
        q, rw = benchmark_files(self.tmp / "bench")
        for args in (["--queries", str(q)], ["--reword", str(rw)], ["--queries", str(q), "--write"],
                     ["--reword", str(rw), "--write"], ["--queries", str(q), "--reword", ""]):
            with self.subTest(args=args):
                rc, out, err, seen = self.looked_at(args)
                self.assertEqual(rc, 0, err)
                self.assertEqual(len(out.splitlines()), 1, out)
                self.assertIn(NAME_BOTH, out)
                self.assertIn("--reword", out)
                self.assertIn("the %.2f default stands" % C.REWORD_SIM_DEFAULT, out)
                self.assertNotIn(MISSING, out)
                self.assertEqual(seen, [])
                self.assertFalse(self.cal.exists())
                self.assertEqual(self.listing(), self.state_before)


class TestWithBothFiles(Base):
    def test_a_missing_file_keeps_the_message_it_had(self):
        q, rw = benchmark_files(self.tmp / "bench")
        gone = self.tmp / "gone" / "reword.json"
        for qq, rr in ((q, gone), (gone, rw)):
            with self.subTest(queries=str(qq), reword=str(rr)):
                rc, out, err, seen = self.looked_at(["--queries", str(qq), "--reword", str(rr), "--write"])
                self.assertEqual(rc, 0, err)
                self.assertEqual(out.splitlines(), ["calibrate-reword: %s (%s, %s); the %.2f default stands"
                                                    % (MISSING, qq, rr, C.REWORD_SIM_DEFAULT)])
                self.assertTrue(set(seen) <= {str(qq), str(rr)}, seen)
                self.assertFalse(self.cal.exists())
                self.assertEqual(self.listing(), self.state_before)

    def test_both_there_measure_and_write_only_with_write(self):
        q, rw = benchmark_files(self.tmp / "bench")
        rc, out, err, seen = self.looked_at(["--queries", str(q), "--reword", str(rw)])
        self.assertEqual(rc, 0, err)
        self.assertTrue(out.startswith("reword threshold 0.56: "), out)
        self.assertIn("(not written: --write)", out)
        self.assertEqual(sorted(set(seen)), sorted({str(q), str(rw)}))
        self.assertFalse(self.cal.exists())
        rc, out, err, _ = self.looked_at(["--queries", str(q), "--reword", str(rw), "--write"])
        self.assertEqual(rc, 0, err)
        self.assertIn("written to state/%s" % searchlog.CALIBRATION, out)
        self.assertEqual(json.loads(self.cal.read_text())["threshold"], 0.56)
        self.assertEqual(searchlog.reword_sim(), 0.56)

    def test_a_home_relative_path_is_expanded_as_before(self):
        home = Path(os.environ["HOME"])
        sub = Path(tempfile.mkdtemp(prefix="hf-cf-", dir=str(home)))
        self.addCleanup(shutil.rmtree, str(sub), True)
        q, rw = benchmark_files(sub)
        rel = "~" + os.sep + sub.name + os.sep
        rc, out, err, seen = self.looked_at(["--queries", rel + q.name, "--reword", rel + rw.name])
        self.assertEqual(rc, 0, err)
        self.assertTrue(out.startswith("reword threshold 0.56: "), out)
        self.assertEqual(sorted(set(seen)), sorted({str(q), str(rw)}))


class TestDefinitions(unittest.TestCase):
    def test_the_options_are_defined_as_before(self):
        p = cli.parser()
        sp = [a for a in p._actions if a.dest == "cmd"][0]
        acts = {a.dest: a for a in sp.choices["calibrate-reword"]._actions}
        self.assertEqual(sorted(acts), ["help", "queries", "reword", "write"])
        for dest in ("queries", "reword"):
            a = acts[dest]
            self.assertEqual((a.option_strings, a.default, a.required, a.help, a.type, a.nargs),
                             (["--" + dest], None, False, None, None, None))
        self.assertEqual((acts["write"].option_strings, acts["write"].default), (["--write"], False))


class TestNoBenchmarkFolder(unittest.TestCase):
    def test_the_module_names_no_other_engines_folder(self):
        text = (PKG / "cmd_admin.py").read_text(encoding="utf-8")
        self.assertEqual(test_hygiene.KNOWN_STATE_PATHS, {})
        self.assertEqual(test_hygiene.state_paths(text), [])

    def test_the_rule_still_catches_the_old_shape_planted(self):
        text = (PKG / "cmd_admin.py").read_text(encoding="utf-8")
        h = "~" + "/"                                   # written apart, so this file holds no such path itself
        planted = text + ('\nQ = "%s.some-bench/index/main/queries.json"\nR = "%s.some-bench/a2/reword.json"\n'
                          % (h, h))
        found = len(test_hygiene.state_paths(planted))
        self.assertEqual(found, 2)
        rel = "src/hayfind/cmd_admin.py"
        self.assertEqual({k: v for k, v in {rel: found}.items() if v > test_hygiene.KNOWN_STATE_PATHS.get(k, 0)},
                         {rel: 2})


if __name__ == "__main__":
    unittest.main()
