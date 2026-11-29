#!/usr/bin/env python3
"""cli.py: hayfind's command line.

`hayfind` (the installed entry point), or the deployed copy, which the jobs and other programs call:
    /usr/bin/python3 <state>/code/hayfind/libexec/hayfind search "<question>"

  search QUERY [--fast | --exact] [--source S[,S…]] [--ws NAME]… [--since D] [--until D]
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
  report [--min-found N] [--include-inferred] [--json] [--mail-once]
  deploy
  gc
  calibrate-reword --queries F --reword F [--write]   (without both, the default threshold stands)
  --version                      prints `hayfind X.Y.Z` on one line and exits 0, before anything is deployed or
                                 run, and also when the profile can't be used

With a profile it can't use (one written for a newer hayfind, say), only --version and doctor run (doctor reports
the profile as a failed check); every other command, --help too, stops with the reason (exit 1).

Exit codes: 0 results / done · 1 no results · 2 usage · 3 index missing · 4 server failed · 5 refused.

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
)


def die(code, msg):
    print("hayfind: %s" % msg, file=sys.stderr)
    return code


def venv_python():
    return Path(os.environ.get("HAYFIND_VENV_PYTHON") or C.P.venv_python)


def code_file(name):
    """The deployed copy of a libexec program when one exists, else the one beside this file."""
    p = C.P.code / "hayfind" / "libexec" / name
    return p if p.is_file() else LIBEXEC / name


def running_from_deploy():
    """True unless this package is src/hayfind in a git work tree of hayfind, so the command line has no work
    tree to redeploy from: an installed wheel (the uv tool's site-packages, a venv's), the deployed copy in the
    state folder or any other copy, an unpacked source archive included. A work tree holds the package as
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
    """Run from a work tree (running_from_deploy() is false), the CLI first redeploys when the code changed
    (deploy.sh writes nothing when every hash matches), so an edit reaches the deployed copy. Run from an
    installed wheel it runs deploy.sh only when the deployed copy holds another version than this package (a
    plain upgrade), told by one small file instead of deploy.sh's hash check of every file (most of a second on
    a small Mac); a deployed copy that tells no version is redeployed too. The index job's own deploy, `hayfind
    setup` and `hayfind deploy` bring any other change across (a plug-in folder's edit, say). Run from the
    deployed copy it never does."""
    if cmd in ("deploy", "selftest", "calibrate-reword", "migrate", "setup", "doctor"):
        return
    if os.environ.get("HAYFIND_NO_AUTODEPLOY") == "1":
        return
    if running_from_deploy():
        try:
            if str(HERE).startswith(os.path.realpath(str(C.HOME)) + os.sep):
                return                                   # the deployed copy
        except OSError:
            pass
        from hayfind import __version__
        try:
            with open(str(C.P.code / "hayfind" / "__init__.py"), encoding="utf-8") as f:
                deployed = f.read(1 << 16).splitlines()
        except (OSError, ValueError):                    # no deployed copy (below), or one that can't be read
            deployed = []
        for ln in deployed:
            key, eq, value = ln.strip().partition("=")
            if eq and key.strip() == "__version__":
                if value.split("#", 1)[0].strip() in ('"%s"' % __version__, "'%s'" % __version__):
                    return                               # the same version: nothing to redeploy
                break
    if not C.P.code.exists():
        return
    r = subprocess.run(["/bin/bash", str(LIBEXEC / "deploy.sh")], capture_output=True, text=True,
                       env=dict(os.environ, _HAYFIND_DEPLOY_GIT="1"))   # a terminal run: record the commit
    if r.returncode != 0:
        print("hayfind: deploy failed (%d); the deployed copy may be stale: %s"
              % (r.returncode, (r.stderr or r.stdout).strip()[-300:]), file=sys.stderr)


def exec_venv(name, args):
    """os.execv the venv Python on a deployed module (hayfind-run NAME), from $HOME, offline."""
    py = venv_python()
    if not py.exists():
        return die(EXIT_USAGE, "no venv at %s: `hayfind setup --venv` makes it" % py)
    target = code_file("hayfind-run")
    env = dict(os.environ)
    env.update({"HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1", "TOKENIZERS_PARALLELISM": "false",
                "HF_HUB_DISABLE_TELEMETRY": "1", "DO_NOT_TRACK": "1", "ORT_DISABLE_TELEMETRY": "1"})
    if not str(target).startswith(str(C.P.code)):
        env["PYTHONDONTWRITEBYTECODE"] = "1"             # never a __pycache__ inside a work tree
    os.chdir(str(Path.home()))
    os.execve(str(py), [str(py), str(target), name] + list(args), env)


def passthrough(modname, rest):
    mod = importlib.import_module(modname)
    rc = mod.main(list(rest))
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
        raise PROFILE_ERROR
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
    handlers = {}
    a = parser(handlers).parse_args(argv)
    if not a.cmd:
        parser().print_help()
        return EXIT_USAGE
    maybe_autodeploy(a.cmd)
    fn = handlers[a.cmd]
    return fn(a)


if __name__ == "__main__":
    sys.exit(main())
