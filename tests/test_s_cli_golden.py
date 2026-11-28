"""test_s_cli_golden.py: the command-line parser is the one the golden holds (tests/golden/cli_help.json).

    scripts/run-tests.sh test_s_cli_golden

cli.parser() is assembled from the modules in cli.COMMAND_MODULES, which later changes append to; this test
proves the result unchanged except for commands later modules append: the subcommands in order, every
parser's actions (see _cli_golden.py for what a row holds) and the --help text of every parser, by hash, for
the Python versions the golden was made on. Only the top-level parser, whose command list and --help grow
when a module is appended, is compared as the leading modules the golden was made from build it; every
command's own parser is compared as the whole command line builds it, so an appended module can add commands
but can't change one unseen.
test_v_cli_golden runs the same checks on the venv's Python. A change that means to alter the command line
regenerates the golden and shows the intended difference.

TestWithoutTheLog: the parser imports every command module, and none of them may need the search log to
load: without it the command line still builds (the search just goes unlogged, test_v_searchlog_fault).

stdlib only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import atexit
import json
import os
import shutil
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

from _harness import SWEEP_DIR, require_temp_home, stub_module  # noqa: E402
if SWEEP_DIR.is_dir() and str(SWEEP_DIR) not in sys.path:
    sys.path.insert(1, str(SWEEP_DIR))

if not os.environ.get("HAYFIND_HOME"):
    _T = os.path.realpath(tempfile.mkdtemp(prefix="hf-cg-", dir="/tmp"))
    atexit.register(shutil.rmtree, _T, True)
    for _var, _sub in (("HAYFIND_HOME", "home"), ("HAYFIND_PROJECTS", "projects"), ("HAYFIND_REM_DIR", "rem"),
                       ("HAYFIND_GPU_DIR", "gpu")):            # building the parser reads no file
        os.makedirs(os.path.join(_T, _sub), mode=0o700)
        os.environ[_var] = os.path.join(_T, _sub)
    os.environ["HAYFIND_NOTES_DB"] = os.path.join(_T, "notes", "NoteStore.sqlite")
os.environ.setdefault("HAYFIND_FAKE_MODELS", "1")
os.environ.setdefault("HAYFIND_DRY_MAIL", "1")
os.environ["HAYFIND_NO_AUTODEPLOY"] = "1"
os.environ["HAYFIND_NO_LAUNCHD"] = "1"
require_temp_home("test_s_cli_golden")

import _cli_golden as G             # noqa: E402
from hayfind import cli             # noqa: E402
from hayfind import cmd_search      # noqa: E402
from hayfind import searchlog       # noqa: E402

GOLDEN = Path(__file__).resolve().parent / "golden" / "cli_help.json"
VERSION = "%d.%d" % sys.version_info[:2]


def golden_parser(golden):
    """cli.parser() built from the leading modules of cli.COMMAND_MODULES whose subcommands are the golden's,
    for the top-level parser's checks: COMMAND_MODULES is append-only, so a module added later puts its
    commands after these. With none matching, the whole parser (and the checks say what differs)."""
    for n in range(1, len(cli.COMMAND_MODULES) + 1):
        with mock.patch.object(cli, "COMMAND_MODULES", cli.COMMAND_MODULES[:n]):
            p = cli.parser({})
        if list(G.subparsers_action(p).choices) == golden["commands"]:
            return p
    return cli.parser({})


class GoldenChecks(object):
    """The checks, on whatever Python runs them."""

    @classmethod
    def setUpClass(cls):
        with open(str(GOLDEN), encoding="utf-8") as f:
            cls.golden = json.load(f)
        cls.parser = golden_parser(cls.golden)              # the top level: its commands grow when appended to
        cls.now = G.dump(cls.parser)
        cls.full = cli.parser({})                           # every command's own parser: as the CLI builds it
        cls.full_now = G.dump(cls.full)

    def current(self, name):
        """The parser dump a golden entry is compared with: the top level's from golden_parser, every
        command's from the whole command line."""
        return self.now if name == "" else self.full_now

    def test_the_golden_is_whole(self):
        g = self.golden
        self.assertEqual(g["columns"], int(G.COLUMNS))
        self.assertEqual(set(g["structure"]), set([""] + g["commands"]))
        self.assertIn("3.9", g["help"])
        for ver, hashes in g["help"].items():
            self.assertEqual(set(hashes), set(g["structure"]), ver)

    def test_the_subcommands_and_their_order(self):
        self.assertEqual(self.now["commands"], self.golden["commands"])
        full = self.full_now["commands"]                    # later command modules only append their commands
        self.assertEqual(full[:len(self.golden["commands"])], self.golden["commands"])

    def test_every_parsers_actions(self):
        for name, want in self.golden["structure"].items():
            with self.subTest(parser=name or "top"):
                got = self.current(name)["structure"].get(name)
                self.assertIsNotNone(got, "no parser %r" % name)
                self.assertEqual(got, want, "parser %r changed: now %s" % (name, json.dumps(got, indent=1)))

    def test_every_help_text(self):
        want = self.golden["help"].get(VERSION)
        if want is None:
            self.skipTest("the golden holds no help texts for Python %s (it has %s)"
                          % (VERSION, ", ".join(self.golden["help"])))
        top, full = G.help_texts(self.parser), G.help_texts(self.full)
        for name, h in want.items():
            with self.subTest(parser=name or "top"):
                texts = top if name == "" else full
                self.assertIn(name, texts)
                self.assertEqual(G.short_hash(texts[name]), h,
                                 "the --help of %r changed; it now reads:\n%s" % (name or "top", texts[name]))

    def test_the_check_sees_a_change(self):
        p = cli.parser({})
        sub = G.subparsers_action(p)
        sub.choices["gc"].add_argument("--dry-run", action="store_true")
        d = G.dump(p)
        self.assertNotEqual(d["structure"]["gc"], self.golden["structure"]["gc"])
        self.assertNotEqual(d["help"]["gc"], self.now["help"]["gc"])
        self.assertEqual(d["structure"]["search"], self.now["structure"]["search"])


class TestCliGolden(GoldenChecks, unittest.TestCase):
    pass


class TestWithoutTheLog(unittest.TestCase):
    def initiator_choices(self, p):
        search = G.subparsers_action(p).choices["search"]
        return next(a.choices for a in search._actions if a.dest == "initiator")

    def test_with_the_log_the_owner_initiator_comes_from_it(self):
        self.assertEqual(cmd_search.default_initiator("cli"), searchlog.OWNER_INITIATOR)
        self.assertEqual(cmd_search.default_initiator("someone"), "unknown")
        choices = self.initiator_choices(cli.parser({}))
        self.assertEqual(tuple(choices), (cmd_search.OWNER_WORD, "claude"))     # the help names the word, never a name
        self.assertIn(searchlog.OWNER_INITIATOR, choices)

    def test_the_parser_builds_without_the_log_module(self):
        for stub in (None, types.ModuleType("hayfind.searchlog")):   # missing, or without OWNER_INITIATOR
            with self.subTest(stub=stub), stub_module("hayfind.searchlog", stub):
                handlers = {}
                p = cli.parser(handlers)
                self.assertIn("search", handlers)
                self.assertEqual(cmd_search.default_initiator("cli"), "unknown")
                self.assertIsNone(self.initiator_choices(p))
                self.assertIn("usage:", p.format_help())


if __name__ == "__main__":
    unittest.main()
