"""_cli_golden.py: the command-line parser as the golden --help test compares it (tests/golden/cli_help.json).

    dump(parser) -> {"commands": [...], "structure": {...}, "help": {...}}

- commands: the subcommands in --help's order.
- structure: per parser ("" for the top level, else the subcommand's name), its actions in order. Each row
  keeps the generic fields in clear (option strings, dest, nargs, the action and type names, and `required`
  for an option; a positional's follows from its nargs, and 3.14 reports it differently) and folds the rest (default, choices, const, help, metavar) into a short hash, together with the parser's own
  prog, description, usage, epilog and set_defaults keys, and its mutually exclusive groups.
- help: per parser, a short hash of format_help() with COLUMNS=80 and colours off. The text differs between
  Python versions (3.10 renamed "optional arguments", 3.13 shortened "-k K, --kk K"), so the golden keeps one
  set per version.

Hashes, not text: a golden copy of every help text would be a second copy of the command line to keep in step,
and the hash is enough to see a change. On a mismatch the test prints the parser's text as it reads now.

The generator dumps the package's own parser (hayfind.cli.parser()) in a child process on each Python, and
imports this file there by path, so it uses the standard library only and imports nothing from the package.
Runs on /usr/bin/python3 3.9 and the venv.
"""
from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import os

COLUMNS = "80"
HASH_LEN = 12
# Fixed width, no colour (3.14's argparse colours help on a terminal unless told not to).
HELP_ENV = {"COLUMNS": COLUMNS, "LINES": "25", "NO_COLOR": "1", "PYTHON_COLORS": "0"}


def short_hash(obj):
    raw = json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"), default=repr)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:HASH_LEN]


@contextlib.contextmanager
def help_env():
    """HELP_ENV in os.environ for the duration (argparse reads the width and colour settings from it)."""
    saved = {k: os.environ.get(k) for k in HELP_ENV}
    os.environ.update(HELP_ENV)
    try:
        yield
    finally:
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def subparsers_action(parser):
    for a in parser._actions:
        if isinstance(a, argparse._SubParsersAction):
            return a
    return None


def _choices(a):
    if a.choices is None:
        return None
    if isinstance(a.choices, dict):
        return list(a.choices)
    return [repr(c) for c in a.choices]


def _type_name(a):
    if a.type is None:
        return None
    return getattr(a.type, "__name__", repr(a.type))


def action_row(a):
    sub = isinstance(a, argparse._SubParsersAction)
    return {"opts": list(a.option_strings), "dest": a.dest, "nargs": repr(a.nargs),
            "required": bool(a.required) if a.option_strings else None,
            "action": type(a).__name__, "type": _type_name(a),
            "detail": short_hash([repr(a.default), _choices(a), repr(a.const), None if sub else a.help,
                                  repr(a.metavar)])}


def parser_entry(p):
    groups = [[x.dest for x in g._group_actions] + ["required" if g.required else "optional"]
              for g in p._mutually_exclusive_groups]
    return {"actions": [action_row(a) for a in p._actions], "exclusive": groups,
            "parser": short_hash([p.prog, p.description, p.usage, p.epilog, p.add_help, sorted(p._defaults)])}


def parsers(parser):
    """[(name, parser)]: the top level as "", then every subcommand in --help's order."""
    out = [("", parser)]
    sp = subparsers_action(parser)
    if sp is not None:
        out += list(sp.choices.items())
    return out


def help_texts(parser):
    with help_env():
        return {name: p.format_help() for name, p in parsers(parser)}


def dump(parser):
    sp = subparsers_action(parser)
    return {"commands": list(sp.choices) if sp is not None else [],
            "structure": {name: parser_entry(p) for name, p in parsers(parser)},
            "help": {name: short_hash(text) for name, text in help_texts(parser).items()}}
