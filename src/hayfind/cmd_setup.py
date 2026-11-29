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
    from hayfind import doctor
    s = sub.add_parser("doctor", description="Check hayfind's setup without changing anything.")
    doctor.add_arguments(s)
    return {"setup": cmd_setup, "doctor": cmd_doctor}
