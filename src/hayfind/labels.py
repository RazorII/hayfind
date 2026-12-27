"""labels.py - the launchd labels of hayfind's three jobs.

Each label is ``<prefix>.<kind>``: the prefix is the profile's ``launchd.label_prefix`` (reverse DNS),
the kind one of KINDS (or of ONE_SHOT, a job that is there only while it runs). A second install on the same Mac (a
test home, say) takes its own prefix, which keeps its labels apart from the first one's but not its state: setup
writes no HOME into a job, so launchd runs each job with the account's own home, and its jobs read the first
install's state folder and profile unless setup runs with HAYFIND_HOME and HAYFIND_PROFILE naming places other than
their defaults (setup writes only those into a job).

    labels.py label KIND [--prefix P]
    labels.py all [--prefix P]
    labels.py plist KIND [--prefix P] [--home DIR]
    labels.py check PREFIX
    exit 0 ok, 2 usage or a bad prefix or kind

Standard library only; runs on /usr/bin/python3 3.9. Importing it does no I/O. setup, client and doctor import it
(config checks the profile's prefix with its own copy of the pattern).
"""
from __future__ import annotations

import argparse
import os
import re
import sys

DEFAULT_PREFIX = "io.github.razorii.hayfind"
KINDS = ("index", "server", "freshness")
ONE_SHOT = ("count",)                      # jobs that run once and take themselves away (hayfind.estimate): no part of
#                                            all_labels(), so nothing loads, shows or expects them
MAX_PREFIX = 200
_PREFIX_RE = re.compile(r"[A-Za-z][A-Za-z0-9-]*(?:\.[A-Za-z0-9][A-Za-z0-9-]*)+\Z")


def check_prefix(prefix):
    """`prefix` when it is a reverse-DNS name (two parts or more, letters, digits and hyphens, no part
    empty); ValueError otherwise."""
    if not isinstance(prefix, str) or not prefix:
        raise ValueError("a label prefix must be a non-empty string")
    if len(prefix) > MAX_PREFIX:
        raise ValueError("a label prefix may be at most %d characters" % MAX_PREFIX)
    if not _PREFIX_RE.match(prefix):
        raise ValueError("%r is not a reverse-DNS label prefix (like %s)" % (prefix, DEFAULT_PREFIX))
    return prefix


def label(kind, prefix=None):
    """``<prefix>.<kind>``; ValueError for a kind outside KINDS and ONE_SHOT or a bad prefix (an empty one included:
    only None means the default)."""
    if kind not in KINDS + ONE_SHOT:
        raise ValueError("unknown job kind %r (known: %s)" % (kind, ", ".join(KINDS)))
    return "%s.%s" % (check_prefix(DEFAULT_PREFIX if prefix is None else prefix), kind)


def all_labels(prefix=None):
    """The three labels, in KINDS order."""
    return tuple(label(k, prefix) for k in KINDS)


def one_shot_labels(prefix=None):
    """The labels of the ONE_SHOT jobs: for whoever takes hayfind's jobs away."""
    return tuple(label(k, prefix) for k in ONE_SHOT)


def plist_path(kind, prefix=None, home=None):
    """Where the job's LaunchAgent plist lives: <home>/Library/LaunchAgents/<label>.plist."""
    home = home or os.path.expanduser("~")
    return os.path.join(home, "Library", "LaunchAgents", label(kind, prefix) + ".plist")


def main(argv=None):
    ap = argparse.ArgumentParser(prog="labels.py", description="hayfind's launchd labels.")
    sub = ap.add_subparsers(dest="cmd")
    p = sub.add_parser("label")
    p.add_argument("kind")
    p.add_argument("--prefix")
    p = sub.add_parser("all")
    p.add_argument("--prefix")
    p = sub.add_parser("plist")
    p.add_argument("kind")
    p.add_argument("--prefix")
    p.add_argument("--home")
    p = sub.add_parser("check")
    p.add_argument("prefix")
    try:
        a = ap.parse_args(argv)
    except SystemExit as e:
        return 0 if e.code in (0, None) else 2
    if not a.cmd:
        ap.print_usage(sys.stderr)
        return 2
    try:
        if a.cmd == "label":
            print(label(a.kind, a.prefix))
        elif a.cmd == "all":
            for lab in all_labels(a.prefix):
                print(lab)
        elif a.cmd == "plist":
            print(plist_path(a.kind, a.prefix, a.home))
        else:
            print(check_prefix(a.prefix))
    except ValueError as e:
        sys.stderr.write("labels: %s\n" % e)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
