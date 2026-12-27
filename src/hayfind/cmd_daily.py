"""cmd_daily.py: the parsers of `hayfind exclude`, `apps`, `schedule`, `pause`, `run now` and `whats-new`.

  exclude PATH | --name GLOB [--plan | --apply]
  apps                                   apps on|off NAME [--plan | --apply]
  schedule                               schedule set KEY=VALUE… [--plan | --apply]
  pause [1h|tonight|off]                 run now [PATH]
  whats-new

The bodies are elsewhere: newcommands.BODIES names each one's module, and newcommands.UNFINISHED the ones that
aren't built yet, which register() leaves out. `pause` alone says until when hayfind is paused, or that it isn't.

The unit that builds a command owns its lines here from now on, the help lines that are missing included: exclude is
RP's, apps and `run now PATH` are RM's, schedule, pause and run are E1's, whats-new is D3's.

stdlib only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import argparse

from hayfind import newcommands as N

SCHEDULE_KEYS = ("big", "new", "night", "battery", "quiet")


def schedule_pair(s):
    key, value = N.pair(s)
    if key not in SCHEDULE_KEYS:
        raise argparse.ArgumentTypeError(N.TEXT_SCHEDULE_KEY % key)
    return key, value


def pause_for(s):
    """`tonight`, `off`, or a number of hours such as 1h."""
    s = N.word(s)
    hours = s[:-1]
    if s in ("tonight", "off") or (s.endswith("h") and hours.isascii() and hours.isdigit() and int(hours) > 0):
        return s
    raise argparse.ArgumentTypeError(N.TEXT_PAUSE)


def _exclude(sub, every):
    p = N.leaf(sub, "exclude", "exclude", "Leave a folder out. Its documents can't be found any more; the files "
               "stay where they are.")
    which = p.add_mutually_exclusive_group(required=True)
    which.add_argument("path", metavar="PATH", nargs="?", type=N.word)
    which.add_argument("--name", metavar="GLOB", type=N.word,
                       help="Leave out files whose name fits, in every folder.")
    N.changes(p)


def _apps(sub, every):
    text = ("List the apps hayfind can search. `apps on NAME` and `apps off NAME` switch one. Off hides it from "
            "searches; deleting what hayfind read is asked separately, and asked again when you run `apps off NAME` "
            "again.")
    s = N.group(sub, "apps", "apps", text, epilog=N.ALWAYS_ASK).add_subparsers(dest="apps_cmd")
    for verb, does in (("on", "Switch an app on. Searches find again what hayfind kept from it."),
                       ("off", "Hide an app from searches. Deleting what hayfind read is asked separately.")):
        if N.offered("apps " + verb, every):
            p = N.leaf(s, verb, "apps " + verb, does)
            p.add_argument("name", metavar="NAME", type=N.word)
            N.changes(p)


def _schedule(sub, every):
    text = ("Show when the work happens. `schedule set KEY=VALUE` changes it: big (idle, night, never), new (now, "
            "idle, night), night (the hours, such as 23:00-07:00), battery, quiet.")
    s = N.group(sub, "schedule", "schedule", text).add_subparsers(dest="schedule_cmd")
    if N.offered("schedule set", every):
        p = N.leaf(s, "set", "schedule set",
                   "Change when the work happens: big, new, night, battery or quiet.")
        p.add_argument("settings", metavar="KEY=VALUE", nargs="+", type=schedule_pair)
        N.changes(p)


def _pause(sub, every):
    p = N.leaf(sub, "pause", "pause", "Stop background work for a while, or go on. Searches keep working.")
    p.add_argument("until", metavar="1h|tonight|off", nargs="?", type=pause_for)


def _run(sub, every):
    text = ("Index now, also on battery and in quiet hours, but not during a pause or when the Mac is hot or short "
            "of memory. With a folder, only that folder.")
    s = N.group(sub, "run", None, "Start the index job now.").add_subparsers(dest="run_cmd")
    s.required = True
    p = N.leaf(s, "now", "run now", text)
    p.add_argument("path", metavar="PATH", nargs="?", type=N.word)


def _whats_new(sub, every):
    N.leaf(sub, "whats-new", "whats-new", "Show what's new since the version you had: what needs you, what you can "
           "set, with what it is now, and what works by itself. In a terminal, a number changes a setting.")


def register(sub, every=False):
    out = {}
    for name, add in (("exclude", _exclude), ("apps", _apps), ("schedule", _schedule), ("pause", _pause),
                      ("run", _run), ("whats-new", _whats_new)):
        if any(N.offered(n, every) for n in N.BODIES if n.split()[0] == name):
            add(sub, every)
            out[name] = N.run
    return out
