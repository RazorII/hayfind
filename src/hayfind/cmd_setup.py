"""cmd_setup.py: the `setup` and `doctor` subcommands (setup.py and doctor.py do the work).

    hayfind setup [--plan] [--prefix P] [--root PATH …] [--venv] [--models] [--no-deploy]
                  [--load server|all | --unload]
    hayfind doctor [--json] [--share]

stdlib only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations


def cmd_setup(a):
    from hayfind import setup
    return setup.run_main(a)


def cmd_doctor(a):
    from hayfind import doctor
    return doctor.run_main(a)


def register(sub):
    from hayfind import setup
    s = sub.add_parser("setup", description="Set hayfind up on this Mac: the state folder, the profile, the deploy "
                                              "and the launchd jobs (loaded only when asked).")
    setup.add_arguments(s)
    # doctor's options as doctor.add_arguments gives them (a test holds the two the same), written out here so that
    # building the command line doesn't import doctor: every command builds it, and only `doctor` needs it.
    s = sub.add_parser("doctor", description="Check hayfind's setup without changing anything.")
    s.add_argument("--json", action="store_true")
    s.add_argument("--share", action="store_true",
                   help="print the checks cleaned for a report (paths, names and your user id replaced), then a "
                        "summary of the alerts, cleaned the same way")
    return {"setup": cmd_setup, "doctor": cmd_doctor}
