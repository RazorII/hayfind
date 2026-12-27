"""newcommands.py: where each command line that is new in 0.1.7 has its body, and which of them aren't built yet.

The parsers are in cmd_config.py (config, locations), cmd_daily.py (exclude, apps, schedule, pause, run,
whats-new), cmd_mcp.py (mcp --setup and connect's new options), cmd_tier.py (models check, models set embedder)
and cmd_setup.py (setup --yes). None of them holds a body: BODIES names each one's module and function, and run()
imports that module only when its command runs, so no other command waits for it.

A line in UNFINISHED isn't offered: --help and the usage errors don't name it, and cli.main() answers it through
answer(), before the deploy check and before anything else happens. To finish one, write the function BODIES names
(it takes the parsed arguments and returns the exit code), then take its line out of UNFINISHED; that is the one
edit in this file, made when the branch is merged, together with the --help golden and the documents. Before that,
a test runs the command by patching UNFINISHED. tests/test_release.py fails a release while the list isn't empty.

How the new command lines read their words (leaf() below sets it up):

- an option is written in full; a word that begins with a dash and isn't an option is refused;
- a path or a name that begins with a dash goes after `--` (or, a path, as ./--name), and an option's value that
  does is joined to it: --skip=--name;
- `exclude --name GLOB` is two words, never --name=GLOB: that is what a folder of this name looks like, and it would
  leave files out everywhere. A pattern that begins with a dash is written [-]old*;
- options that stand between a group and its command count for the command: `config --json why PATH`;
- --apply comes after every path, name and KEY=VALUE, so a path called --apply that a program puts in a path's
  place is an error and never a yes.

The commands that always ask in the terminal have neither --apply nor --yes, so no option can stand for the answer.

What these lines say when they can't be read is in one place, the TEXT_ constants.

stdlib only, and nothing of the package at import: runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import argparse
import contextlib
import importlib
import io

EXIT_USAGE = 2

# Every new command line (a path, name or value left out, unless it picks another body) -> its body.
BODIES = {
    "config": "hayfind.overview:cmd_config",                    # with --advanced, --json
    "config why": "hayfind.overview:cmd_why",
    "config set": "hayfind.plan:cmd_config_set",
    "config apply": "hayfind.plan:cmd_config_apply",
    "config undo": "hayfind.plan:cmd_config_undo",
    "config history": "hayfind.plan:cmd_config_history",
    "config facts": "hayfind.facts:cmd_facts",
    "config suggest": "hayfind.suggest:cmd_suggest",
    "locations list": "hayfind.overview:cmd_locations",         # `locations` alone too
    "locations add": "hayfind.plan:cmd_locations_add",
    "locations exclude": "hayfind.plan:cmd_exclude",            # the same as `exclude PATH`
    "locations include": "hayfind.plan:cmd_locations_include",
    "locations set": "hayfind.plan:cmd_locations_set",
    "locations remove": "hayfind.plan:cmd_locations_remove",
    "locations move": "hayfind.cmd_more:cmd_locations_move",
    "exclude": "hayfind.plan:cmd_exclude",                      # a path, or --name GLOB
    "apps": "hayfind.cmd_more:cmd_apps",
    "apps on": "hayfind.cmd_more:cmd_apps_on",
    "apps off": "hayfind.cmd_more:cmd_apps_off",
    "schedule": "hayfind.scheduler:cmd_schedule",
    "schedule set": "hayfind.scheduler:cmd_schedule_set",
    "pause": "hayfind.scheduler:cmd_pause",
    "run now": "hayfind.scheduler:cmd_run_now",
    "run now PATH": "hayfind.cmd_more:cmd_run_now_path",
    "models check": "hayfind.fit:cmd_check",
    "models set embedder": "hayfind.plan:cmd_set_embedder",
    "whats-new": "hayfind.whats_new:cmd_whats_new",
    "setup --yes": "hayfind.guided:cmd_setup_yes",
    "mcp --setup": "hayfind.cmd_mcp_setup:cmd_mcp_setup",
    "mcp connect claude-desktop --setup": "hayfind.cmd_mcp:cmd_connect_setup",
    "mcp connect claude-desktop --mcpb": "hayfind.cmd_mcp:cmd_connect_mcpb",        # with --setup too
    "mcp connect osaurus --apply": "hayfind.cmd_mcp:cmd_connect_osaurus_apply",
}

# The lines above that aren't built yet: the unit of the 0.1.7 plan that builds each, and the place in the plan's
# texts it comes from. The `#` lines keep the units' blocks apart, so that two branches that each take out their own
# lines merge without a conflict: leave them there.
UNFINISHED = {
    #
    #
    #
    #
    #
    #
    #
}

# The new options of commands 0.1.6 has, whose parsers take abbreviations: these are taken only in full.
# The command -> where its parser puts each one.
WHOLE_OPTIONS = {
    "setup": {"yes": "--yes"},
    "mcp": {"setup_tools": "--setup", "for_setup": "--setup", "mcpb": "--mcpb", "apply": "--apply", "yes": "--yes"},
}

# The module whose register() adds each command that has new lines.
PARSERS = {"config": "hayfind.cmd_config", "locations": "hayfind.cmd_config", "exclude": "hayfind.cmd_daily",
           "apps": "hayfind.cmd_daily", "schedule": "hayfind.cmd_daily", "pause": "hayfind.cmd_daily",
           "run": "hayfind.cmd_daily", "whats-new": "hayfind.cmd_daily", "models": "hayfind.cmd_tier",
           "setup": "hayfind.cmd_setup", "mcp": "hayfind.cmd_mcp"}

ALWAYS_ASK = ("These always ask in Terminal, also with --apply, and refuse without one: config apply, config undo, "
              "locations remove on a folder you left out, a plan that deletes text only hayfind still has, a change that "
              "would read something your command didn't name, and settings that run a program, read a password, "
              "send something or share folder names.")

# What the new command lines say themselves when they can't be read. argparse puts "hayfind COMMAND: error: " before
# most of them, and "argument PATH: " too before the four about one word.
TEXT_APPLY_LAST = "--apply comes after the path, the name or the setting"
TEXT_NOT_AN_OPTION = "%s isn't an option here; a path or name that begins with a dash goes after --"
TEXT_VALUE_DASH = "%s needs a value; one that begins with a dash is written %s=%s"
TEXT_VALUE = "%s needs a value after it"
TEXT_NAME = "--name needs a pattern; write one that begins with a dash as [-]old*"
TEXT_AFTER_DASHES = "a path or a name has to follow --"
TEXT_IN_FULL = "%s is shortened; write %s in full"
TEXT_EMPTY = "it's empty; write a path, a name or a setting"                                      # one word
TEXT_PAIR = "write it as KEY=VALUE: the setting, an equals sign and its new value"               # one word
TEXT_SCHEDULE_KEY = "the schedule has no setting %s; it has big, new, night, battery and quiet"  # one word
TEXT_PAUSE = "write a number of hours, such as 1h, or tonight, or off"                           # one word
TEXT_SETUP_PLACE = "--setup goes after the app's name: hayfind mcp connect claude-desktop --setup"
TEXT_YES_ALONE = "--yes only works together with --apply"
# Never in a release: tests/test_release.py fails one that could still say it.
TEXT_NOT_YET = "`hayfind %s` isn't there yet: this version doesn't have it. Nothing was changed."

# ------------------------------------------------------------------ which line it is, and its body


def offered(line, every=False):
    """True when the parser shows `line`: it is built, or the caller wants `every` line."""
    return every or line not in UNFINISHED


def line(a):
    """The new command line the parsed arguments `a` are (a key of BODIES), or None for one 0.1.6 has too."""
    cmd = getattr(a, "cmd", None)
    if cmd == "mcp":
        if getattr(a, "setup_tools", False):
            return "mcp --setup"
        if getattr(a, "mcpb", False):
            return "mcp connect claude-desktop --mcpb"
        if getattr(a, "for_setup", False):
            return "mcp connect claude-desktop --setup"
        if getattr(a, "apply", False) or getattr(a, "yes", False):
            return "mcp connect osaurus --apply"
        return None
    if cmd == "setup":
        return "setup --yes" if getattr(a, "yes", False) else None
    got = getattr(a, "line", None)
    return "run now PATH" if got == "run now" and a.path is not None else got


def not_yet(name):
    from hayfind.cli import die
    return die(EXIT_USAGE, TEXT_NOT_YET % name)


def run(a):
    """The handler of every new command line: import its body, and call it."""
    name = line(a)
    if name in UNFINISHED:
        return not_yet(name)
    module, function = BODIES[name].split(":")
    return getattr(importlib.import_module(module), function)(a)


def answer(argv):
    """What cli.main() asks before it parses: None when `argv` is a line to go on with, else the exit code, the
    reason printed (a line that isn't built yet, or a new option that is abbreviated). Nothing is written."""
    lines = [n for n in BODIES if n.split()[0] == argv[0]] if argv else []
    whole = WHOLE_OPTIONS.get(argv[0], {}) if lines else {}
    if not whole and not any(n in UNFINISHED for n in lines):
        return None
    try:
        with contextlib.redirect_stderr(io.StringIO()), contextlib.redirect_stdout(io.StringIO()):
            a = every_parser(argv[0]).parse_args(argv)
        name = line(a)
        for dest, opt in whole.items():               # it was taken, but isn't there in full: an abbreviation of it
            if name not in UNFINISHED and getattr(a, dest, False) and opt not in argv:
                from hayfind.cli import die
                return die(EXIT_USAGE, TEXT_IN_FULL % (next(
                    (w for w in argv[1:] if len(w) > 2 and opt.startswith(w)), opt), opt))
    except SystemExit:                                # help, or a mistake in it: the line its first words name
        words = []
        for word in argv:
            if word.startswith("-"):
                break
            words.append(word)
        while words and " ".join(words) not in BODIES:
            words.pop()
        name = " ".join(words)
        if len(words) < 2 and argv[0] not in ("mcp", "models", "setup"):       # those are 0.1.6's
            return None if any(offered(n) for n in lines) else not_yet(argv[0])
    return not_yet(name) if name in UNFINISHED else None


def every_parser(cmd):
    """A parser with the one command `cmd` and every new line it has, those that aren't built yet too."""
    ap = argparse.ArgumentParser(prog="hayfind", allow_abbrev=False)
    importlib.import_module(PARSERS[cmd]).register(ap.add_subparsers(dest="cmd"), every=True)
    return ap

# ------------------------------------------------------------------ the parsers' parts

GUARD = "\0"                              # no word of a command line can hold it


def word(s):
    """A path, name or value as it was typed (leaf() puts GUARD before one that begins with a dash)."""
    s = s[len(GUARD):] if s.startswith(GUARD) else s
    if not s:
        raise argparse.ArgumentTypeError(TEXT_EMPTY)
    return s


def pair(s):
    """KEY=VALUE as (key, value); the value may be empty and may hold more = signs."""
    key, eq, value = word(s).partition("=")
    if not eq or not key.strip():
        raise argparse.ArgumentTypeError(TEXT_PAIR)
    return key.strip(), value


def _in_order(p, args):
    """The command line `args` of the new command `p`, its words first and its options after them, so that every
    Python's argparse reads it the same; a word after `--` that begins with a dash is guarded. Stops, as argparse
    does (usage, exit 2), at a dash word that isn't an option in full and at an --apply before a path or name."""
    options = {s: x for x in p._actions for s in x.option_strings}
    words, opts, applied, i = [], [], False, 0

    def late():
        if applied:
            p.error(TEXT_APPLY_LAST)

    while i < len(args):
        arg = args[i]
        i += 1
        if arg == "--":
            if not args[i:]:
                p.error(TEXT_AFTER_DASHES)
            late()
            words += [GUARD + w if w.startswith("-") else w for w in args[i:]]
            break
        if not arg.startswith("-") or arg == "-":
            late()
            words.append(arg)
            continue
        name, eq, value = arg.partition("=")
        if name not in options:
            p.error(TEXT_NOT_AN_OPTION % arg)
        if name == "--name" and (eq or i == len(args) or args[i].startswith("-")):
            p.error(TEXT_NAME)
        if options[name].nargs is None and not eq:                 # an option with a value
            if i == len(args):
                p.error(TEXT_VALUE % name)
            value = args[i]
            i += 1
            if value.startswith("-"):
                p.error(TEXT_VALUE_DASH % (name, name, value))
            arg = "%s=%s" % (name, value)
        if name == "--name":                                       # exclude --name GLOB: it stands for the path
            late()
        applied = applied or name == "--apply"
        opts.append(arg)
    return words + opts


def leaf(subs, name, line, text, **kw):
    """Add the new command `name` to `subs`: its help `text`, no abbreviations, and its words read by _in_order."""
    p = subs.add_parser(name, help=text, description=text, allow_abbrev=False, **kw)
    p.set_defaults(line=line)
    parse = p.parse_known_args

    def parse_known_args(args=None, namespace=None):
        got, rest = parse(_in_order(p, list(args)), namespace)
        return got, [w[len(GUARD):] if w.startswith(GUARD) else w for w in rest]

    p.parse_known_args = parse_known_args
    return p


def group(subs, name, line, text, **kw):
    """Add a new command that has subcommands; `line` is what it is without one (None: it needs one)."""
    p = subs.add_parser(name, help=text, description=text, allow_abbrev=False, **kw)
    if line is not None:
        p.set_defaults(line=line)
    parse = p.parse_known_args

    def parse_known_args(args=None, namespace=None):
        # An option before the command goes behind it, where it means something or is refused; argparse would take it
        # for the group and then lose it. Not -h, which asks for the group's own help.
        args, i = list(args), 0
        while i < len(args) and args[i].startswith("-") and args[i] not in ("-h", "--help"):
            i += 1
        if 0 < i < len(args) and not args[i].startswith("-"):
            args = [args[i]] + [w for w in args[:i] if w != "--"] + args[i + 1:]
        return parse(args, namespace)

    p.parse_known_args = parse_known_args
    return p


def changes(p):
    """--plan and --apply, which every command that changes a setting takes."""
    g = p.add_mutually_exclusive_group()
    g.add_argument("--plan", action="store_true", help="show what would change; write nothing (the default)")
    g.add_argument("--apply", action="store_true", help="write the change; this is your yes")
