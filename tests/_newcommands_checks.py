"""_newcommands_checks.py: the checks test_s_newcommands and test_v_newcommands run, each on its own Python: the
command lines that are new in 0.1.7 (hayfind.newcommands).

TestLines: each parses into what its help says, and none takes --apply, --yes or an abbreviation where it mustn't.
TestPaths: a path, a name or a value that looks like an option never becomes one.
TestUnfinished: one that isn't built yet is in no help or usage text, says so, ends with 2 and writes nothing.
TestFinished: with the list patched, a line reaches its body, imported only then, and --help shows it.
TestOldLines: 0.1.6's command lines parse as they did, before and after the new ones are there.
"""
from __future__ import annotations

import argparse
import atexit
import contextlib
import fnmatch
import importlib
import io
import os
import shutil
import subprocess
import sys
import tempfile
import types
from pathlib import Path
from unittest import mock

from _harness import SWEEP_DIR, require_temp_home  # noqa: E402
if SWEEP_DIR.is_dir() and str(SWEEP_DIR) not in sys.path:
    sys.path.insert(1, str(SWEEP_DIR))

if not os.environ.get("HAYFIND_HOME"):
    _T = os.path.realpath(tempfile.mkdtemp(prefix="hf-nc-", dir="/tmp"))
    atexit.register(shutil.rmtree, _T, True)
    for _var, _sub in (("HAYFIND_HOME", "home"), ("HAYFIND_PROJECTS", "projects"), ("HAYFIND_REM_DIR", "rem"),
                       ("HAYFIND_GPU_DIR", "gpu")):
        os.makedirs(os.path.join(_T, _sub), mode=0o700)
        os.environ[_var] = os.path.join(_T, _sub)
    os.environ["HAYFIND_NOTES_DB"] = os.path.join(_T, "notes", "NoteStore.sqlite")
os.environ.setdefault("HAYFIND_FAKE_MODELS", "1")
os.environ.setdefault("HAYFIND_DRY_MAIL", "1")
os.environ["HAYFIND_NO_AUTODEPLOY"] = "1"
os.environ["HAYFIND_NO_LAUNCHD"] = "1"
require_temp_home("_newcommands_checks")

from hayfind import cli                     # noqa: E402
from hayfind import newcommands as N        # noqa: E402

SRC = Path(cli.__file__).resolve().parents[1]
BUTTER = "/Users/example/Butterf\u00e4sser \u00dcbung"            # umlauts and a space
# letters with combining marks, no word
MARKS = "/Users/example/\u0915\u093f \u0916\u0941\u0902"

NO, YES = {"plan": False, "apply": False}, {"plan": False, "apply": True}


def _with(d, **kw):
    return dict(d, **kw)


# (the words, the line, what they parse into): the command lines the help, the README and the screens print.
LINES = (
    (["config"], "config", {"advanced": False, "json": False}),
    (["config", "--advanced"], "config", {"advanced": True}),
    (["config", "--json"], "config", {"json": True}),
    (["config", "why", "/Users/example/Taxes"], "config why", {"path": "/Users/example/Taxes", "json": False}),
    (["config", "why", "/Users/example/Taxes", "--json"], "config why", {"json": True}),
    (["config", "--json", "why", "/Users/example/Taxes"], "config why",
     {"path": "/Users/example/Taxes", "json": True}),
    (["config", "set", "suggest.share=names"], "config set", _with(NO, setting=("suggest.share", "names"))),
    (["config", "set", "suggest.share=names", "--plan"], "config set", {"plan": True, "apply": False}),
    (["config", "set", "suggest.share=names", "--apply"], "config set",
     _with(YES, setting=("suggest.share", "names"))),
    (["config", "apply", "7f3a"], "config apply", {"id": "7f3a"}),
    (["config", "undo"], "config undo", {}),
    (["config", "history"], "config history", {}),
    (["config", "facts"], "config facts", {"level": None, "show": False}),
    (["config", "facts", "--show"], "config facts", {"level": None, "show": True}),
    (["config", "facts", "--level", "counts", "--show"], "config facts", {"level": "counts", "show": True}),
    (["config", "suggest"], "config suggest", {}),
    (["locations"], "locations list", {}),
    (["locations", "list"], "locations list", {}),
    (["locations", "add", BUTTER], "locations add", _with(NO, path=BUTTER, exclude=False, skip=None)),
    (["locations", "add", BUTTER, "--exclude"], "locations add", _with(NO, exclude=True)),
    (["locations", "add", "--exclude", BUTTER], "locations add", _with(NO, path=BUTTER, exclude=True)),
    (["locations", "add", MARKS, "--skip", "*.dmg", "--skip", "*.pkg", "--apply"], "locations add",
     _with(YES, path=MARKS, skip=["*.dmg", "*.pkg"])),
    (["locations", "exclude", MARKS], "locations exclude", _with(NO, path=MARKS)),
    (["locations", "include", MARKS], "locations include", _with(NO, path=MARKS)),
    (["locations", "set", BUTTER, "index=on", "skip=*.log"], "locations set",
     _with(NO, path=BUTTER, settings=[("index", "on"), ("skip", "*.log")])),
    (["locations", "remove", BUTTER, "--apply"], "locations remove", _with(YES, path=BUTTER)),
    (["locations", "move", BUTTER, MARKS], "locations move", _with(NO, old=BUTTER, new=MARKS)),
    (["exclude", BUTTER], "exclude", _with(NO, path=BUTTER, name=None)),
    (["exclude", BUTTER, "--apply"], "exclude", _with(YES, path=BUTTER)),
    (["exclude", "--plan", BUTTER], "exclude", {"plan": True, "apply": False, "path": BUTTER}),
    (["exclude", "--name", "*.log"], "exclude", _with(NO, path=None, name="*.log")),
    (["exclude", "--name", "*.log", "--apply"], "exclude", _with(YES, path=None, name="*.log")),
    (["apps"], "apps", {}),
    (["apps", "on", "notes"], "apps on", _with(NO, name="notes")),
    (["apps", "off", "chats", "--apply"], "apps off", _with(YES, name="chats")),
    (["schedule"], "schedule", {}),
    (["schedule", "set", "big=night"], "schedule set", _with(NO, settings=[("big", "night")])),
    (["schedule", "set", "big=idle", "new=now"], "schedule set", {"settings": [("big", "idle"), ("new", "now")]}),
    (["schedule", "set", "night=23:00-07:00", "--apply"], "schedule set",
     _with(YES, settings=[("night", "23:00-07:00")])),
    (["models", "check"], "models check", {}),
    (["models", "set", "embedder", "voyage-4-nano", "--apply"], "models set embedder",
     _with(YES, name="voyage-4-nano")),
    (["pause"], "pause", {"until": None}),
    (["pause", "1h"], "pause", {"until": "1h"}),
    (["pause", "tonight"], "pause", {"until": "tonight"}),
    (["pause", "off"], "pause", {"until": "off"}),
    (["run", "now"], "run now", {"path": None}),
    (["run", "now", MARKS], "run now PATH", {"path": MARKS}),
    (["whats-new"], "whats-new", {}),
    (["setup", "--yes"], "setup --yes", {"yes": True, "plan": False}),
    (["mcp", "--setup"], "mcp --setup", {"setup_tools": True}),
    (["mcp", "connect", "claude-desktop", "--setup"], "mcp connect claude-desktop --setup", {"for_setup": True}),
    (["mcp", "connect", "claude-desktop", "--mcpb"], "mcp connect claude-desktop --mcpb",
     {"mcpb": True, "for_setup": False}),
    (["mcp", "connect", "osaurus", "--model", "Ollama/qwen3.5:4b", "--apply"], "mcp connect osaurus --apply",
     {"model": "Ollama/qwen3.5:4b", "apply": True, "yes": False}),
    (["mcp", "connect", "osaurus", "--model", "Ollama/qwen3.5:4b", "--apply", "--yes"],
     "mcp connect osaurus --apply", {"apply": True, "yes": True}),
)

# Every command that takes a path or a name, with a stand-in where it goes.
SLOTS = (["config", "why", None], ["config", "apply", None], ["locations", "add", None],
         ["locations", "exclude", None], ["locations", "include", None], ["locations", "remove", None],
         ["locations", "set", None, "index=on", "skip=x"], ["locations", "move", None, "/Users/example/b"],
         ["locations", "move", "/Users/example/a", None], ["exclude", None], ["exclude", "--name", None],
         ["locations", "add", "/Users/example/a", "--skip", None], ["apps", "on", None], ["apps", "off", None],
         ["models", "set", "embedder", None], ["run", "now", None], ["config", "set", None],
         ["schedule", "set", None], ["pause", None], ["config", "facts", "--level", None],
         ["locations", "add", None, "--skip", "x"], ["locations", "set", "/Users/example/a", None],
         ["mcp", "connect", "osaurus", "--model", None])
OPTION_LIKE = ("--apply", "--app", "--plan", "--yes", "-h", "-x", "--", "-", "--name=x", "--name=*", "--name",
               "--apply=", "--skip=x", "--level=names", "--json", "--exclude", "--model=x")

OLD = (["search", "--exact", "QT-2718"], ["search", "--in", "/Users/example/plan", "grinder settings"],
       ["search", "--source", "chat", "--since", "2026-01-01", "grinder settings"],
       ["search", "butter churn", "--json", "--initiator", "owner"], ["search", "--json", "--no-log", "-k", "50", "q"],
       ["mark", "last", "used", "2"], ["show", "f1", "--json"], ["history", "--limit", "5", "--json"],
       ["status"], ["status", "--json"], ["status", "--no-scan"], ["selftest", "--quick"], ["server", "start"],
       ["server", "stop"], ["deploy"], ["gc"], ["calibrate-reword", "--write"], ["forget", "f1", "--json"],
       ["migrate"], ["profile", "set-reranker", "off"], ["profile", "set-reranker", "on", "--dry-run"],
       ["profile", "set-tier", "small", "--embedder", "voyage-4-nano"], ["models", "show"],
       ["models", "challenger-ready"], ["doctor"], ["doctor", "--share", "--json"], ["setup"],
       ["setup", "--load", "all"], ["setup", "--load", "server"], ["setup", "--models"], ["setup", "--unload"],
       ["setup", "--plan", "--root", "/Users/example/Notes", "--venv", "--load", "all"], ["setup", "--venv"],
       ["mcp"], ["mcp", "--asker", "x", "--no-log"], ["mcp", "connect", "claude-desktop"],
       ["mcp", "connect", "osaurus", "--model", "Ollama/qwen3.5:4b"],
       ["mcp", "connect", "osaurus", "--m", "x"], ["mcp", "--a", "hayfind"],
       ["setup", "--pl"], ["mcp", "--no-l"])                                      # abbreviations worked in 0.1.6
NEW_DESTS = {"yes", "setup_tools", "for_setup", "mcpb", "apply"}


def finished():
    return mock.patch.dict(N.UNFINISHED, clear=True)


@contextlib.contextmanager
def quiet():
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        yield out, err


def parse(argv):
    """`argv` through the parser that has every new line, or None when it refuses (exit 2)."""
    with quiet():
        try:
            return N.every_parser(argv[0]).parse_args(argv)
        except SystemExit as e:
            if e.code == 0:
                return "help"
            assert e.code == 2, e.code
            return None


def subcommands(p):
    """{name: parser} of `p`'s subcommands."""
    return next(x.choices for x in p._actions if isinstance(x, argparse._SubParsersAction))


def main(argv):
    """(exit code, stdout, stderr) of cli.main(argv)."""
    with quiet() as (out, err):
        try:
            rc = cli.main(argv)
        except SystemExit as e:
            rc = e.code
    return rc, out.getvalue(), err.getvalue()


def files(top):
    return sorted((d, tuple(sorted(f)), os.stat(d).st_mtime_ns) for d, _, f in os.walk(top))


class Lines(object):
    def test_each_line_parses_into_what_it_says(self):
        for argv, name, want in LINES:
            with self.subTest(argv=argv):
                a = parse(argv)
                self.assertNotIn(a, (None, "help"))
                self.assertEqual(N.line(a), name)
                self.assertEqual({k: getattr(a, k) for k in want}, want)

    def test_every_new_line_is_covered_and_has_a_parser(self):
        self.assertEqual({name for _, name, _ in LINES}, set(N.BODIES))
        self.assertEqual(set(N.PARSERS), {n.split()[0] for n in N.BODIES})
        self.assertLessEqual(set(N.UNFINISHED), set(N.BODIES))
        self.assertEqual({(cmd, opt) for cmd, opts in N.WHOLE_OPTIONS.items() for opt in opts.values()},
                         {(n.split()[0], w) for n in N.BODIES for w in n.split() if w.startswith("--")}
                         | {("mcp", "--yes")})

    def test_the_commands_that_ask_take_no_yes(self):
        for argv in (["config", "apply", "7f3a"], ["config", "undo"]):
            for opt in ("--apply", "--yes", "-y", "--force"):
                self.assertIsNone(parse(argv + [opt]), (argv, opt))
        config = subcommands(N.every_parser("config"))["config"]
        for name in ("apply", "undo"):
            p = subcommands(config)[name]
            self.assertEqual({s for x in p._actions for s in x.option_strings}, {"-h", "--help"}, name)

    def test_the_text_about_a_schedule_setting_names_them_all(self):
        from hayfind import cmd_daily
        for key in cmd_daily.SCHEDULE_KEYS:
            self.assertRegex(N.TEXT_SCHEDULE_KEY, r"\b%s\b" % key)

    def test_an_option_before_the_command_counts_for_it_or_is_refused(self):
        for argv in (["config", "--json", "undo"], ["config", "--advanced", "why", "/Users/example/a"],
                     ["config", "--json", "set", "a=b"], ["config", "--advanced", "--json", "facts"],
                     ["config", "--json", "apply", "7f3a"], ["config", "--json", "bogus"]):
            self.assertIsNone(parse(argv), argv)
        for argv in (["config", "-h", "why"], ["config", "--json", "-h", "undo"]):
            self.assertEqual(parse(argv), "help", argv)
        a = parse(["config", "--json", "--", "why", "/Users/example/a"])
        self.assertEqual((a.path, a.json), ("/Users/example/a", True))

    def test_no_new_line_takes_an_abbreviation(self):
        for argv in (["exclude", "/Users/example/a", "--app"], ["exclude", "/Users/example/a", "--pl"],
                     ["config", "--adv"], ["config", "facts", "--sh"], ["locations", "add", "/Users/example/a", "--ex"],
                     ["models", "set", "embedder", "x", "--app"], ["run", "now", "--p"]):
            self.assertIsNone(parse(argv), argv)
        with finished():
            for argv, opt in ((["setup", "--ye"], "--yes"), (["mcp", "--set"], "--setup"),
                              (["mcp", "connect", "claude-desktop", "--mc"], "--mcpb"),
                              (["mcp", "connect", "osaurus", "--model", "x", "--app"], "--apply"),
                              (["mcp", "connect", "osaurus", "--model", "x", "--apply", "--y"], "--yes")):
                rc, out, err = main(argv)
                self.assertEqual((rc, out), (2, ""), argv)
                self.assertIn(N.TEXT_IN_FULL % (argv[-1], opt), err)
            for argv in (["mcp", "connect", "claude-desktop", "--mcpb", "--set"],
                         ["mcp", "--asker", "connect", "--set"]):
                self.assertIn(N.TEXT_IN_FULL % ("--set", "--setup"), main(argv)[2], argv)

    def test_wrong_words_are_refused(self):
        for argv in (["exclude"], ["exclude", ""], ["exclude", "/Users/example/a", "--name", "*.log"],
                     ["exclude", "/Users/example/a", "--plan", "--apply"], ["config", "set", "suggest.share"],
                     ["config", "set", "=names"], ["locations", "set", "/Users/example/a"],
                     ["locations", "move", "/Users/example/a"], ["schedule", "set", "large=idle"], ["schedule", "set"],
                     ["pause", ""], ["pause", "0h"], ["pause", "h"], ["pause", "tomorrow"], ["run"],
                     ["run", "now", "/Users/example/a", "/Users/example/b"], ["config", "facts", "--level", "all"],
                     ["exclude", "/Users/example/a", "/Users/example/b"], ["config", "bogus"], ["models", "set"],
                     ["run", "now", "--"], ["exclude", "--"]):
            self.assertIsNone(parse(argv), argv)


class Paths(object):
    def test_a_word_that_looks_like_an_option_is_never_an_apply(self):
        for slot in SLOTS:
            for odd in OPTION_LIKE:
                argv = [odd if w is None else w for w in slot]
                with self.subTest(argv=argv):
                    a = parse(argv)
                    if a in (None, "help"):
                        continue
                    self.assertFalse(getattr(a, "apply", False))
                    self.assertFalse(getattr(a, "yes", False))
                    # What still parses: `-`, a name like any other; and `--` or --plan before two KEY=VALUE,
                    # whose first is then the path. None of them writes anything.
                    self.assertTrue(odd == "-" or argv[:2] == ["locations", "set"] and odd in ("--", "--plan"), argv)

    def test_nor_does_it_when_the_line_ends_with_an_apply(self):
        """`exclude "$X" --apply`: an --apply that counts goes with the word as a name, or not at all."""
        for slot in SLOTS:
            for odd in OPTION_LIKE:
                argv = [odd if w is None else w for w in slot] + ["--apply"]
                with self.subTest(argv=argv):
                    a = parse(argv)
                    if a in (None, "help"):
                        continue
                    if odd == "-":
                        self.assertIn("-", [v for v in vars(a).values() if isinstance(v, str)] + (vars(a).get("skip")
                                                                                                 or []))
                    else:                                              # after `--` the --apply is the word itself
                        self.assertEqual((odd, getattr(a, "apply", False)), ("--", False))

    def test_after_two_dashes_it_is_the_path(self):
        for odd in ("--apply", "--app", "-h", "-x", "--plan", "-", "--", "-\u00dcbung \u0915\u093f"):
            for argv, dest in ((["exclude"], "path"), (["locations", "add"], "path"), (["config", "why"], "path"),
                               (["locations", "remove"], "path"), (["run", "now"], "path"), (["apps", "on"], "name"),
                               (["models", "set", "embedder"], "name")):
                with self.subTest(argv=argv, odd=odd):
                    a = parse(argv + ["--", odd])
                    self.assertNotIn(a, (None, "help"))
                    self.assertEqual(getattr(a, dest), odd)
                    self.assertFalse(getattr(a, "apply", False))
            a = parse(["locations", "move", "--", odd, "/Users/example/b"])
            self.assertEqual((a.old, a.new, a.apply), (odd, "/Users/example/b", False))
        a = parse(["locations", "set", "--", "--apply", "index=on", "--x=y"])
        self.assertEqual((a.path, a.settings, a.apply), ("--apply", [("index", "on"), ("--x", "y")], False))

    def test_an_option_keeps_a_value_joined_to_it(self):
        a = parse(["locations", "add", "/Users/example/a", "--skip=--apply", "--skip", "*.log"])
        self.assertEqual((a.skip, a.apply), (["--apply", "*.log"], False))

    def test_a_name_pattern_is_two_words(self):
        with finished():
            for argv in (["--name=*"], ["--name=-old*"], ["--name="], ["--name"], ["--name", "-old*"],
                         ["--name", "--apply"], ["--name", "--", "-old*"]):
                for end in ([], ["--apply"]):
                    rc, out, err = main(["exclude"] + argv + end)
                    self.assertEqual((rc, out), (2, ""), argv + end)
                    self.assertIn("--name needs a pattern; write one that begins with a dash as [-]old*", err)
        a = parse(["exclude", "--name", "[-]old*", "--apply"])
        self.assertEqual((a.name, a.path, a.apply), ("[-]old*", None, True))
        self.assertTrue(fnmatch.fnmatchcase("-old.txt", a.name))

    def test_apply_comes_after_the_words(self):
        for argv in (["locations", "set", "--apply", "index=on", "skip=x"], ["exclude", "--apply", "/Users/example/a"],
                     ["exclude", "--apply", "--name", "*.log"], ["locations", "add", "--apply", "--", "-a"]):
            self.assertIsNone(parse(argv), argv)

    def test_an_error_names_the_word_as_it_was_typed(self):
        with finished():
            rc, _, err = main(["run", "now", "--", "--a", "--b"])
        self.assertEqual(rc, 2)
        self.assertIn("--b", err)
        self.assertNotIn("\0", err)


class Unfinished(object):
    """On a list of their own, so that they hold after the real one is empty too."""

    def setUp(self):
        p = mock.patch.dict(N.UNFINISHED, {n: "a test" for n in N.BODIES}, clear=True)
        p.start()
        self.addCleanup(p.stop)

    def test_each_says_so_and_writes_nothing(self):
        homes = [os.environ[v] for v in ("HAYFIND_HOME", "HAYFIND_PROJECTS")]
        before = [files(h) for h in homes]
        with mock.patch.object(cli, "maybe_autodeploy", side_effect=AssertionError("the deploy check ran")), \
                mock.patch("builtins.open", side_effect=AssertionError("a file was opened")):
            for argv, name, _ in LINES:
                with self.subTest(argv=argv):
                    rc, out, err = main(argv)
                    self.assertEqual((rc, out), (2, ""))
                    self.assertEqual(err, "hayfind: `hayfind %s` isn't there yet: this version doesn't have it. "
                                          "Nothing was changed.\n" % name)
        self.assertEqual([files(h) for h in homes], before)

    def test_help_and_mistakes_get_the_same_answer(self):
        for argv, name in ((["config", "-h"], "config"), (["config", "undo", "--help"], "config undo"),
                           (["config", "bogus"], "config"), (["exclude"], "exclude"), (["run"], "run"),
                           (["locations", "-h"], "locations"), (["locations", "add"], "locations add"),
                           (["pause", "--", "-1h"], "pause"), (["models", "set", "embedder"], "models set embedder")):
            rc, out, err = main(argv)
            self.assertEqual((rc, out), (2, ""), argv)
            self.assertIn("`hayfind %s` isn't there yet" % name, err)

    def test_no_help_or_usage_text_names_one(self):
        rc, out, _ = main(["--help"])
        self.assertEqual(rc, 0)
        for name in ("config", "locations", "exclude", "apps", "schedule", "pause", "whats-new"):
            self.assertNotRegex(out, r"(?m)[{,\s]%s[},\s]" % name)
        for argv in (["mcp", "-h"], ["mcp", "connect", "claude-desktop", "-h"], ["mcp", "connect", "osaurus", "-h"],
                     ["setup", "-h"], ["models", "-h"], ["setup", "--bogus"], ["models", "bogus"], ["bogus"]):
            _, out, err = main(argv)
            for new in ("--setup", "--mcpb", "--apply", "--yes", "embedder", "check,", ",set}", "whats-new"):
                self.assertNotIn(new, (out + err).replace("--bogus", ""), argv)

    def test_a_group_can_be_half_finished(self):
        del N.UNFINISHED["config undo"]
        rc, out, _ = main(["config", "-h"])
        self.assertEqual(rc, 0)
        self.assertIn("{undo}", out)
        self.assertNotIn("--advanced", out)
        self.assertRegex(main(["--help"])[1], r"(?m)^    config ")
        self.assertIn("`hayfind config` isn't there yet", main(["config"])[2])
        self.assertIn("`hayfind config set` isn't there yet", main(["config", "set", "a=b"])[2])
        body = types.ModuleType("hayfind.plan")
        body.cmd_config_undo = lambda a: 7
        with mock.patch.dict(sys.modules, {"hayfind.plan": body}):
            self.assertEqual(main(["config", "undo"])[0], 7)


class Finished(object):
    def test_each_line_reaches_its_body_and_no_other(self):
        for argv, name, want in LINES:
            module, function = N.BODIES[name].split(":")
            got = []
            body = types.ModuleType(module)
            setattr(body, function, lambda a: got.append(a) or 5)
            real = importlib.import_module
            with self.subTest(argv=argv), finished(), \
                    mock.patch.object(N.importlib, "import_module",
                                      lambda m, *r: body if m == module and m != "hayfind.cmd_mcp" else real(m, *r)):
                stand_in = mock.patch.object(real("hayfind.cmd_mcp"), function, getattr(body, function), create=True) \
                    if module == "hayfind.cmd_mcp" else contextlib.nullcontext()
                with stand_in:
                    self.assertEqual(main(argv)[0], 5)
                self.assertEqual({k: getattr(got[0], k) for k in want}, want)

    def test_help_shows_them(self):
        with finished():
            top = main(["--help"])[1]
            for name in ("config", "locations", "exclude", "apps", "schedule", "pause", "run", "whats-new"):
                self.assertRegex(top, r"(?m)^    %s( |$)" % name)
            for argv in (["config", "-h"], ["locations", "-h"], ["apps", "-h"]):
                rc, out, _ = main(argv)
                self.assertEqual(rc, 0)
                self.assertIn(N.ALWAYS_ASK, " ".join(out.split()))
            self.assertIn("--setup", main(["mcp", "-h"])[1])

    def test_options_that_belong_elsewhere_are_refused(self):
        with finished():
            self.assertIn(N.TEXT_SETUP_PLACE, main(["mcp", "--setup", "connect", "claude-desktop"])[2])
            rc, _, err = main(["mcp", "connect", "osaurus", "--model", "x", "--yes"])
            self.assertEqual(rc, 2)
            self.assertIn(N.TEXT_YES_ALONE, err)

    def test_what_is_off_the_list_has_its_body(self):
        for name, body in N.BODIES.items():
            if name not in N.UNFINISHED:
                module, function = body.split(":")
                self.assertTrue(callable(getattr(importlib.import_module(module), function, None)), name)

    def test_a_search_loads_no_body(self):
        """In a new process, with every line finished: building the whole parser imports no body's module but those
        the command line had before."""
        known = {"hayfind.cmd_mcp", "hayfind.scheduler"}
        code = ("import sys\nfrom hayfind import cli, newcommands as N\nN.UNFINISHED.clear()\ncli.parser({})\n"
                "print(' '.join(sorted({b.split(':')[0] for b in N.BODIES.values()} & set(sys.modules))))\n")
        r = subprocess.run([sys.executable, "-B", "-c", code], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                           env=dict(os.environ, PYTHONPATH=str(SRC)), timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr.decode("utf-8", "replace"))
        self.assertLessEqual(set(r.stdout.decode("utf-8").split()), known)


class OldLines(object):
    def test_they_parse_the_same_with_the_new_ones_there(self):
        # The golden (test_?_cli_golden) holds the parsers of the commands 0.1.6 has as they were.
        everything = {n: "a test" for n in N.BODIES}
        for argv in OLD:
            with self.subTest(argv=argv):
                with mock.patch.dict(N.UNFINISHED, everything, clear=True):
                    self.assertIsNone(N.answer(argv))
                    old = vars(cli.parser({}).parse_args(argv))
                with finished():
                    self.assertIsNone(N.answer(argv))
                    a = cli.parser({}).parse_args(argv)
                self.assertIsNone(N.line(a))
                self.assertEqual({k: v for k, v in vars(a).items() if k in old}, old)
                self.assertLessEqual(set(vars(a)) - set(old), NEW_DESTS)
