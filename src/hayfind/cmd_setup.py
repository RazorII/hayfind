"""cmd_setup.py: the `setup` and `doctor` subcommands (setup.py and doctor.py do the work).

    hayfind setup                 in a terminal: five screens that ask (guided.py)
    hayfind setup [--plan] [--prefix P] [--root PATH …] [--venv] [--models] [--no-deploy]
                  [--load server|all | --unload]
    hayfind doctor [--json] [--share]

stdlib only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import sys

from hayfind import newcommands as N


def cmd_setup(a):
    if N.line(a):
        return N.run(a)
    from hayfind import setup
    if _alone(a) and _in_terminal():
        from hayfind import guided
        return guided.cmd_setup_ask()
    rc = setup.run_main(a)
    if rc == setup.EXIT_OK and a.load == "all" and not a.plan and _in_terminal():
        from hayfind import whats_new
        whats_new.after_load()
    return rc


def _alone(a):
    """Is this `hayfind setup` without any option?"""
    return not any(getattr(a, k, None) for k in ("plan", "prefix", "root", "venv", "models", "no_deploy", "load",
                                                 "unload", "yes", "json"))


def _in_terminal():
    """Is a person at the other end?"""
    try:
        return sys.stdin.isatty() and sys.stdout.isatty()
    except (AttributeError, ValueError):                 # closed, or none at all
        return False


def cmd_doctor(a):
    from hayfind import doctor
    return doctor.run_main(a)


def register(sub, every=False):
    from hayfind import setup
    s = sub.add_parser("setup", description="Set hayfind up. In a terminal and without options, it asks on five "
                                              "screens; after an upgrade it shows what's new first. With options, it "
                                              "asks nothing.")
    setup.add_arguments(s)
    if N.offered("setup --yes", every):
        s.add_argument("--yes", action="store_true",
                       help="ask nothing: take the defaults on a new Mac, keep the settings of one that's set up")
    # doctor's options as doctor.add_arguments gives them (a test holds the two the same), written out here so that
    # building the command line doesn't import doctor: every command builds it, and only `doctor` needs it.
    s = sub.add_parser("doctor", description="Check hayfind's setup without changing anything.")
    s.add_argument("--json", action="store_true")
    s.add_argument("--share", action="store_true",
                   help="print the checks cleaned for a report (paths, names and your user id replaced), then a "
                        "summary of the alerts, cleaned the same way")
    return {"setup": cmd_setup, "doctor": cmd_doctor}
