#!/usr/bin/env python3
"""cli.py: hayfind's command line.

`hayfind` (the installed entry point), or the deployed copy, which the jobs and other programs call:
    /usr/bin/python3 <state>/code/hayfind/libexec/hayfind search "<question>"

  search QUERY [--fast | --exact] [--source S[,S…]] [--ws NAME]… [--in FOLDER]… [--since D] [--until D]
               [--exclude-session ID]… [--include-self] [-k N] [--json] [--fallback-exact]
               [--asker A] [--initiator owner|claude] [--no-log]       (owner: the profile's log.owner_initiator)
  mark  SEARCH_ID|last  used N|DOC… | reworded | kept-prompting | not-it  [--found DOC|PATH|URL|SESSION] [--note T]
  show  DOC_ID [--chunk N] [--json]
  history [--limit N] [--json]   the newest searches in the log, newest first (the owner's, through the server)
  status [--json]
  selftest [--quick]
  collect …                      → collect.main
  pages sync|fetch|list|refetch  → fetch.main
  embed …                        → the venv's embed.py run …
  server start|stop|status
  gpu owner|wait-free [--timeout S]
  wait-ac [--deadline HH:MM]
  replay [--since D] [--deadline HH:MM] [--all]   → the venv's replay.py run
  report [--min-found N] [--include-inferred] [--json] [--mail-once] [--pdf PATH] [--share FILE]
  deploy
  gc
  calibrate-reword --queries F --reword F [--write]   (without both, the default threshold stands)
  --version                      prints `hayfind X.Y.Z` on one line and exits 0, before anything is deployed or
                                 run, and also when the profile can't be used

With a profile it can't use (one written for a newer hayfind, say), only --version, doctor, `config undo` and
`config history` run (doctor reports the profile as a failed check); every other command, --help too, stops with the
reason (exit 1).

Exit codes: 0 results / done · 1 no results · 2 usage · 3 index missing · 4 server failed · 5 refused.
Ctrl-C ends a command by the signal itself, which a shell shows as 130 (stopped.py).

stdlib only; runs on /usr/bin/python3 3.9.6. Venv work goes through os.execv on the deployed copy.
"""
from __future__ import annotations

import argparse
import importlib
import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
LIBEXEC = HERE / "libexec"
ROOT = HERE.parent                                       # the folder holding the package: src/ or code-<stamp>/

from hayfind import stopped              # noqa: E402
try:
    from hayfind import common as C      # noqa: E402
    PROFILE_ERROR = None
except SystemExit as e:                  # common stops on a profile it can't use: main() still answers --version
    PROFILE_ERROR = e                    # and doctor, and stops every other command with this

EXIT_OK, EXIT_NONE, EXIT_USAGE, EXIT_NO_INDEX, EXIT_SERVER, EXIT_REFUSED = 0, 1, 2, 3, 4, 5

# The modules whose register(sub) adds the subcommands, in --help's order. Append only: a new command module
# adds its line at the end.
COMMAND_MODULES = (
    "hayfind.cmd_search",
    "hayfind.cmd_status",
    "hayfind.cmd_admin",
    "hayfind.cmd_migrate",
    "hayfind.cmd_tier",
    "hayfind.cmd_forget",
    "hayfind.cmd_setup",
    "hayfind.cmd_history",
    "hayfind.cmd_mcp",
    "hayfind.cmd_config",
    "hayfind.cmd_daily",
)


# Every C0 control but tab and newline, DEL and every C1 control: what text output leaves out.
_CONTROLS = dict.fromkeys(list(range(0, 9)) + list(range(11, 32)) + list(range(127, 160)))


# DEL and every C1 control written as JSON escapes, as json.dumps writes C0 (with ensure_ascii off it leaves these raw).
_JSON_CONTROLS = {c: chr(92) + "u%04x" % c for c in range(127, 160)}

# The direction overrides and embeddings, the isolates, the line and paragraph separators and the byte-order mark:
# what text output writes as escapes, in json_text's form. The zero-width characters and the direction marks
# (U+200B to U+200F) are left as they are.
_FORMATS = {c: chr(92) + "u%04x" % c
            for c in list(range(0x202A, 0x202F)) + list(range(0x2066, 0x206A)) + [0x2028, 0x2029, 0xFEFF]}

# What term_text does: the controls left out, the format characters above escaped.
_TERM = dict(_CONTROLS)
_TERM.update(_FORMATS)


def term_text(s):
    """`s` as text output prints it: its control characters left out (tab and newline kept), so an escape
    sequence in a document's text, a title, a URL or a stored query can't retitle, relink or drive the terminal;
    and the characters that turn text around or break it unseen (the direction overrides and embeddings
    U+202A to U+202E, the isolates U+2066 to U+2069, the separators U+2028 and U+2029, the byte-order mark
    U+FEFF) written as escapes, a backslash, "u" and four hex digits, so a name that turns its text around is
    shown in the order it is stored. A backslash itself isn't escaped, so a text that holds such an escape's six
    characters prints the same as one that holds the character; --json tells them apart. The zero-width
    characters and direction marks (U+200B to U+200F) stay. Filtering twice changes nothing more.
    --json output goes through json_text instead; the MCP server keeps its own rules."""
    return str(s).translate(_TERM)


def json_text(s):
    """json.dumps's text `s` as --json output prints it: DEL and the C1 controls written as escapes too, so the
    answer loads back exactly as it was while none of its control characters reaches a terminal raw. Such a
    character can only stand inside a JSON string, where an escape means the same."""
    return str(s).translate(_JSON_CONTROLS)


def die(code, msg):
    print("hayfind: %s" % term_text(msg), file=sys.stderr)
    return code


def venv_python():
    return Path(os.environ.get("HAYFIND_VENV_PYTHON") or C.P.venv_python)


def code_file(name):
    """The deployed copy of a libexec program when one exists, else the one beside this file."""
    p = C.P.code / "hayfind" / "libexec" / name
    return p if p.is_file() else LIBEXEC / name


def running_from_deploy():
    """True when this package runs from a deployment of hayfind rather than from a git work tree of it: an
    installed wheel (the uv tool's site-packages, a venv's), the deployed copy in the state folder or any other
    copy, an unpacked source archive included. False only for src/hayfind in a git work tree of hayfind, the one
    place the command line redeploys from before every command (maybe_autodeploy). A work tree holds the package as
    src/hayfind, with the checkout's .git (a folder, or the file a linked worktree or a separate git folder
    leaves) and a pyproject.toml whose [project] table names the project hayfind beside src/ (`name = "hayfind"`,
    either quote, a comment after it). Any other copy's folder isn't src/ (the deployed copy's is code-<stamp>),
    so no file is read for it."""
    tree = HERE.parent.parent
    try:
        if HERE.parent.name != "src" or not (tree / ".git").exists():
            return True                                  # an installed wheel, the deployed copy, an archive
        with open(str(tree / "pyproject.toml"), encoding="utf-8") as f:
            lines = f.read(1 << 20).splitlines()
    except (OSError, ValueError):                        # ValueError: a pyproject.toml that isn't UTF-8
        return True
    table = None
    for ln in lines:
        s = ln.strip()
        if s.startswith("["):                            # a table's header: [project], [tool.x], [[array]]
            table = s.lstrip("[").split("]", 1)[0].strip()
        elif table == "project":
            key, eq, value = s.partition("=")
            if eq and key.strip() == "name":
                return value.split("#", 1)[0].strip() not in ('"hayfind"', "'hayfind'")
    return True


def maybe_autodeploy(cmd):
    """Before a command, bring the code to the deployed copy the jobs run, where that is cheap:

    - Run from a work tree (running_from_deploy() is false), the CLI first redeploys when the code changed
      (deploy.sh writes nothing when every hash matches), before every command, so an edit reaches the deployed
      copy.
    - Run from an installed wheel, it reads one small file instead of deploy.sh's hash check of every file (most
      of a second on a small Mac): the deployed copy's hayfind/__init__.py. It runs deploy.sh only when that
      holds an older __version__ than this package (a plain upgrade), in PEP 440's order for N(.N)*, an a, b or
      rc part, .postN and .devN, or tells none (no file, no version line, or one that isn't such a version), so
      an upgrade still reaches the deployed copy; never over the same or a newer version, and never when this
      package's own version can't be ordered. It tries once an hour at most for this version, whatever came of
      it: the try is written to the state folder's state/autodeploy-tried (this version, its time the file's)
      before deploy.sh runs, and a try that can't be written isn't made, so a deploy that fails doesn't make
      every later command wait for deploy.sh again. Never before `mcp`, whose server an app starts and waits
      for. The index job's own deploy, `hayfind setup` and `hayfind deploy` bring any other change across (a
      plug-in folder's edit, the same version rebuilt, a failed deploy tried again at once).
    - Run from the deployed copy, it never does.

    The excluded commands and HAYFIND_NO_AUTODEPLOY=1 deploy nothing from anywhere, without reading a file, and
    a state folder with no deployed code deploys nothing."""
    if cmd in ("deploy", "selftest", "calibrate-reword", "migrate", "setup", "doctor", "mcp"):
        return
    if os.environ.get("HAYFIND_NO_AUTODEPLOY") == "1":
        return
    installed = running_from_deploy()
    if installed:
        if cmd == "mcp":
            return                                       # an app is waiting for its server to start
        try:
            if str(HERE).startswith(os.path.realpath(str(C.HOME)) + os.sep):
                return                                   # the deployed copy
        except OSError:
            pass
        import time
        from hayfind import __version__, whats_new
        mine = whats_new.order(__version__)
        if mine is None:
            return                                       # this version can't be ordered against another
        there = whats_new.version_in(str(C.P.code))      # None: no deployed copy (below), or one that can't be read
        deployed = whats_new.order(there) if there else None
        if deployed is not None and deployed >= mine:
            return                                       # this version or a newer one is deployed
    if not C.P.code.exists():
        return
    if installed:
        stamp = C.P.state / "autodeploy-tried"
        try:
            with open(str(stamp), encoding="utf-8") as f:
                tried = f.read(256).strip()
            age = abs(time.time() - os.stat(str(stamp)).st_mtime)
        except (OSError, ValueError):                    # no try yet, or a record that can't be read
            tried, age = None, None
        if tried == __version__ and age < 3600:
            return                                       # tried within the hour: the next try waits
        try:
            from hayfind import statefolder as SF
            SF.make(C.P.state, C.HOME)
            with open(str(stamp), "w", encoding="utf-8") as f:
                f.write(__version__ + "\n")
        except OSError:
            return                                       # a try that can't be written down isn't made
    r = subprocess.run(["/bin/bash", str(LIBEXEC / "deploy.sh")], capture_output=True, text=True,
                       env=dict(os.environ, _HAYFIND_DEPLOY_GIT="1"))   # a terminal run: record the commit
    if r.returncode != 0:
        print(term_text("hayfind: deploy failed (%d); the deployed copy may be stale: %s"
                        % (r.returncode, (r.stderr or r.stdout).strip()[-300:])), file=sys.stderr)


def exec_venv(name, args):
    """os.execv the venv Python on a deployed module (hayfind-run NAME), from $HOME, offline, isolated (-I -B: no
    PYTHON* variable, user site-packages or script folder reaches it, and it writes no bytecode, in a work tree or
    anywhere else)."""
    py = venv_python()
    if not py.exists():
        return die(EXIT_USAGE, "no venv at %s: `hayfind setup --venv` makes it" % py)
    target = code_file("hayfind-run")
    env = dict(os.environ)
    env.update({"HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1", "TOKENIZERS_PARALLELISM": "false",
                "HF_HUB_DISABLE_TELEMETRY": "1", "DO_NOT_TRACK": "1", "ORT_DISABLE_TELEMETRY": "1"})
    os.chdir(str(Path.home()))
    os.execve(str(py), [str(py), "-I", "-B", str(target), name] + list(args), env)


def passthrough(modname, rest):
    mod = importlib.import_module(modname)
    try:
        rc = mod.main(list(rest))
    except Exception as e:                                # noqa: BLE001
        C.print_error(e)                                  # the job logs it: without a value that sqlite repeats
        return 1
    return rc if isinstance(rc, int) else EXIT_OK

# ------------------------------------------------------------------ argument parsing

def command_modules():
    return [importlib.import_module(name) for name in COMMAND_MODULES]


def version_line():
    """`hayfind X.Y.Z`: the package's version (hayfind.__version__), read when asked (a test may patch it)."""
    from hayfind import __version__
    return "hayfind %s" % __version__


class PrintVersion(argparse.Action):
    """--version: print version_line() and exit 0. argparse's own version action wraps its text to the
    terminal's width, which would split the line where the terminal is narrow; this never does."""

    def __init__(self, option_strings, dest=argparse.SUPPRESS, default=argparse.SUPPRESS,
                 help="show program's version number and exit"):
        super(PrintVersion, self).__init__(option_strings=option_strings, dest=dest, default=default, nargs=0,
                                           help=help)

    def __call__(self, parser, namespace, values, option_string=None):
        sys.stdout.write(version_line() + "\n")
        parser.exit(EXIT_OK)


def parser(handlers=None):
    """The argument parser. Each command module adds its subcommands; `handlers` (a dict) collects
    subcommand -> function."""
    ap = argparse.ArgumentParser(prog="hayfind", description="hayfind: search what is on this Mac, by meaning or exactly.")
    # main() answers a plain `hayfind --version` before it builds this parser; the action is here for --help and
    # for whatever else reaches the parser. The golden hashes its help, which holds no version, so a version bump
    # leaves the golden alone.
    ap.add_argument("--version", action=PrintVersion)
    sub = ap.add_subparsers(dest="cmd")
    for mod in command_modules():
        got = mod.register(sub)
        if handlers is not None:
            handlers.update(got)
    return ap


def main(argv=None):
    """The command's exit code. Ctrl-C in a command that has no words of its own for it ends the program as
    stopped.py says."""
    try:
        return _main(argv)
    except KeyboardInterrupt:
        stopped.quietly()                                # for a start without libexec/hayfind, which has done it
        raise


def _main(argv):
    argv = list(sys.argv[1:] if argv is None else argv)
    # --version first: before the profile is needed, a deploy or the venv, so an install whose profile it can't
    # use (one written for a newer hayfind) still tells its number.
    if argv[:1] == ["--version"]:
        print(version_line())
        return EXIT_OK
    if PROFILE_ERROR is not None:
        if argv[:1] == ["doctor"]:                       # doctor reports the profile as a failed check
            from hayfind import doctor
            return doctor.main(argv[1:])
        if argv[:1] == ["config"] and argv[1:2] in (["undo"], ["history"]):
            from hayfind import newcommands              # they show and put back a profile that can be used, so
            a = newcommands.every_parser("config").parse_args(argv)      # neither they nor this import common
            return newcommands.run(a)
        raise PROFILE_ERROR
    if argv and argv[0] not in ("setup", "doctor", "mcp"):   # setup does it itself, doctor writes nothing, and an app
        from hayfind import whats_new                    # that starts mcp waits for it
        whats_new.note()                                 # before a deploy takes out the copy that says what was here
    # Pass-through commands keep their own flags (argparse would eat -h and friends).
    if argv and argv[0] in ("collect", "pages", "report"):
        maybe_autodeploy(argv[0])
        return passthrough({"collect": "hayfind.collect", "pages": "hayfind.fetch", "report": "hayfind.report"}[argv[0]], argv[1:])
    if argv and argv[0] == "embed":
        rest = argv[1:]
        if not rest or rest[0] not in ("run", "gc", "check"):
            rest = ["run"] + rest
        return exec_venv("embed", rest)
    if argv and argv[0] == "replay":
        rest = argv[1:]
        if not rest or rest[0] != "run":
            rest = ["run"] + rest
        return exec_venv("replay", rest)
    from hayfind import newcommands
    rc = newcommands.answer(argv)                        # a command that isn't built yet: said before anything runs
    if rc is not None:
        return rc
    handlers = {}
    a = parser(handlers).parse_args(argv)
    if not a.cmd:
        parser().print_help()
        return EXIT_USAGE
    maybe_autodeploy(a.cmd)
    fn = handlers[a.cmd]
    rc = fn(a)
    if a.cmd in ("status", "search") and not getattr(a, "json", False) and not _front_end(a):
        whats_new_line()
    return rc


def _front_end(a):
    """Does the call say that a front end or Claude asks, not a person?"""
    return bool(getattr(a, "asker", None) or os.environ.get("HAYFIND_ASKER") or
                getattr(a, "initiator", None) == "claude")


def whats_new_line():
    """After an upgrade, one line on stderr under what `status` or a search printed, until somebody has seen what's new.
    Only for a person: with stdout and stderr both a terminal."""
    try:
        if sys.stdout.isatty() and sys.stderr.isatty():
            from hayfind import whats_new
            text = whats_new.line()
            if text:
                sys.stdout.flush()
                sys.stderr.write("\n%s\n" % text)
    except (AttributeError, OSError, ValueError, KeyboardInterrupt):    # the command has done its work already
        pass


if __name__ == "__main__":
    sys.exit(main())
