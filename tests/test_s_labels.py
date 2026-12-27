"""test_s_labels.py - the launchd labels: <prefix>.<kind>, prefix checks, plist paths, the command line.

    scripts/run-tests.sh test_s_labels

Standard library only; nothing is written and launchd is never called.
"""
from __future__ import annotations

import contextlib
import io
import subprocess
import sys
import unittest

from _harness import PKG             # noqa: E402  (puts the package on sys.path; work tree or deploy)
from hayfind import labels as L      # noqa: E402


def run_main(*argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = L.main(list(argv))
    return code, out.getvalue(), err.getvalue()


class TestLabels(unittest.TestCase):
    def test_constants(self):
        self.assertEqual(L.DEFAULT_PREFIX, "io.github.razorii.hayfind")
        self.assertEqual(L.KINDS, ("index", "server", "freshness"))

    def test_label(self):
        self.assertEqual(L.label("index"), "io.github.razorii.hayfind.index")
        self.assertEqual(L.label("server", "org.example.test-home"), "org.example.test-home.server")
        with self.assertRaises(ValueError):
            L.label("hourly")
        with self.assertRaises(ValueError):
            L.label("index", "nodots")

    def test_all_labels(self):
        self.assertEqual(L.all_labels(), ("io.github.razorii.hayfind.index", "io.github.razorii.hayfind.server",
                                          "io.github.razorii.hayfind.freshness"))
        self.assertEqual(len(set(L.all_labels("a.b"))), 3)

    def test_check_prefix(self):
        for good in ("io.github.razorii.hayfind", "org.example", "com.example.my-app", "A.b2"):
            self.assertEqual(L.check_prefix(good), good)
        for bad in ("", "single", ".a.b", "a..b", "a.b.", "a b.c", "1a.b", "a.b/c", "a.-b", "a._b",
                    "x." + "y" * 300, None, 5):
            with self.assertRaises(ValueError, msg=repr(bad)):
                L.check_prefix(bad)

    def test_plist_path(self):
        self.assertEqual(L.plist_path("freshness", "org.example", "/tmp/hf-home"),
                         "/tmp/hf-home/Library/LaunchAgents/org.example.freshness.plist")
        self.assertTrue(L.plist_path("index").endswith("/Library/LaunchAgents/io.github.razorii.hayfind.index.plist"))

    def test_one_shot_jobs_have_a_label_and_are_no_kind(self):
        # A job that runs once is named and removed like the others, and nothing that expects the three meets it.
        self.assertEqual(L.ONE_SHOT, ("count",))
        self.assertEqual(L.label("count", "org.example"), "org.example.count")
        self.assertEqual(L.plist_path("count", "org.example", "/tmp/hf-home"),
                         "/tmp/hf-home/Library/LaunchAgents/org.example.count.plist")
        self.assertEqual(L.one_shot_labels("org.example"), ("org.example.count",))
        self.assertEqual(set(L.KINDS) & set(L.ONE_SHOT), set())
        self.assertNotIn(L.label("count"), L.all_labels())
        with self.assertRaises(ValueError):
            L.one_shot_labels("")

    def test_every_label_carries_the_prefix(self):
        # labels.py holds no other label: every one it can make is <prefix>.<kind>.
        for lab in L.all_labels():
            self.assertTrue(lab.startswith(L.DEFAULT_PREFIX + "."), lab)
            self.assertIn(lab.rsplit(".", 1)[1], L.KINDS)


class TestMain(unittest.TestCase):
    def test_label_all_plist_check(self):
        self.assertEqual(run_main("label", "server")[:2], (0, "io.github.razorii.hayfind.server\n"))
        self.assertEqual(run_main("all", "--prefix", "org.example")[:2],
                         (0, "org.example.index\norg.example.server\norg.example.freshness\n"))
        self.assertEqual(run_main("plist", "index", "--prefix", "org.example", "--home", "/tmp/x")[:2],
                         (0, "/tmp/x/Library/LaunchAgents/org.example.index.plist\n"))
        self.assertEqual(run_main("check", "org.example")[:2], (0, "org.example\n"))

    def test_an_empty_prefix_is_refused_not_defaulted(self):
        with self.assertRaises(ValueError):
            L.label("index", "")
        with self.assertRaises(ValueError):
            L.all_labels("")
        self.assertEqual(L.label("index", None), L.DEFAULT_PREFIX + ".index")
        self.assertEqual(run_main("label", "index", "--prefix", "")[0], 2)
        self.assertEqual(run_main("all", "--prefix", "")[0], 2)

    def test_errors_exit_2(self):
        self.assertEqual(run_main("label", "bogus")[0], 2)
        self.assertEqual(run_main("check", "nodots")[0], 2)
        self.assertEqual(run_main()[0], 2)
        self.assertEqual(run_main("frobnicate")[0], 2)

    def test_runs_as_a_script_on_this_python(self):
        r = subprocess.run([sys.executable, "-I", "-B", str(PKG / "labels.py"), "label", "index"],
                           capture_output=True, text=True, timeout=60)
        self.assertEqual((r.returncode, r.stdout), (0, "io.github.razorii.hayfind.index\n"), r.stderr)


if __name__ == "__main__":
    unittest.main()
