"""cmd_config.py: the parsers of `hayfind config` and `hayfind locations`.

  config [--advanced] [--json]           config why PATH [--json]
  config set KEY=VALUE [--plan | --apply]
  config apply ID                        config undo
  config history                         config facts [--level counts|names] [--show]
  config suggest
  locations [list]
  locations add PATH [--exclude] [--skip GLOB]… [--plan | --apply]
  locations exclude|include|remove PATH [--plan | --apply]
  locations set PATH KEY=VALUE… [--plan | --apply]
  locations move OLD NEW [--plan | --apply]

The bodies are elsewhere: newcommands.BODIES names each one's module, and newcommands.UNFINISHED the ones that
aren't built yet, which register() leaves out. `config apply` and `config undo` always ask in the terminal, so
they take neither --apply nor --yes.

The unit that builds a command owns its lines here from now on, the help lines that are missing included: config, why
and `locations list` are C1's, facts is H1a's, suggest H1b's, `locations move` RM's, and all the others are RP's.

stdlib only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

from hayfind import newcommands as N


def _config(sub, every):
    c = N.group(sub, "config", "config", "Show your settings on one page: apps, folders, schedule, model, and what "
                "the index waits for.", epilog=N.ALWAYS_ASK)
    if N.offered("config", every):
        c.add_argument("--advanced", action="store_true",
                       help="also show every default skip and every key in the profile")
        c.add_argument("--json", action="store_true", help="print it as JSON")
    s = c.add_subparsers(dest="config_cmd")
    if N.offered("config why", every):
        p = N.leaf(s, "why", "config why", "Say whether a file or folder is indexed, and which rule decides.")
        p.add_argument("path", metavar="PATH", type=N.word)
        p.add_argument("--json", action="store_true", help="print it as JSON")
    if N.offered("config set", every):
        p = N.leaf(s, "set", "config set", "Change one setting. Shows the plan; --apply writes it. A setting that "
                   "runs a program, reads a password, sends something or shares folder names always asks, also with "
                   "--apply.")
        p.add_argument("setting", metavar="KEY=VALUE", type=N.pair)
        N.changes(p)
    if N.offered("config apply", every):
        p = N.leaf(s, "apply", "config apply", "Show a prepared plan and apply it after your yes. It asks in the "
                   "terminal, and no option skips the question.")
        p.add_argument("id", metavar="ID", type=N.word)
    if N.offered("config undo", every):
        N.leaf(s, "undo", "config undo", "Show the last change to your settings and what taking it back would do, "
               "then ask. hayfind keeps the last ten.")
    if N.offered("config history", every):
        N.leaf(s, "history", "config history", "List what changed in your settings, when, and which program asked.")
    if N.offered("config facts", every):
        p = N.leaf(s, "facts", "config facts", "Show what an app connected to the setup server can see about your "
                   "folders.")
        p.add_argument("--level", choices=("counts", "names"), metavar="NAME",
                       help="show it for this level: counts or names")
        p.add_argument("--show", action="store_true", help="show what was really handed out, and when")
    if N.offered("config suggest", every):
        N.leaf(s, "suggest", "config suggest", "Suggest folders to leave out, from the number and kind of files in "
               "them.")


def _locations(sub, every):
    listing = "List the folders you index and leave out."
    c = N.group(sub, "locations", "locations list", "The folders you index and leave out.", epilog=N.ALWAYS_ASK)
    s = c.add_subparsers(dest="locations_cmd")
    if N.offered("locations list", every):
        N.leaf(s, "list", "locations list", listing)
    if N.offered("locations add", every):
        p = N.leaf(s, "add", "locations add", "Index one more folder. With --exclude, leave it out instead; "
                   "--skip GLOB leaves out files by name in it.")
        p.add_argument("path", metavar="PATH", type=N.word)
        p.add_argument("--exclude", action="store_true", help="leave the folder out instead of indexing it")
        p.add_argument("--skip", action="append", metavar="GLOB", type=N.word,
                       help="leave out files in it whose name fits; can be given more than once")
        N.changes(p)
    for verb, text in (
            ("exclude", "Leave a folder out. The same as exclude PATH."),
            ("include", "Index a folder again that you left out, also one inside a folder that stays left out."),
            ("remove", "Take a row out of the list. The folder is then treated like the one it's in. The plan says "
                       "what that brings in or takes out. For a folder you had left out, it always asks: hayfind "
                       "reads it again.")):
        if N.offered("locations " + verb, every):
            p = N.leaf(s, verb, "locations " + verb, text)
            p.add_argument("path", metavar="PATH", type=N.word)
            N.changes(p)
    if N.offered("locations set", every):
        p = N.leaf(s, "set", "locations set", "Change one folder's rules.")
        p.add_argument("path", metavar="PATH", type=N.word)
        p.add_argument("settings", metavar="KEY=VALUE", nargs="+", type=N.pair)
        N.changes(p)
    if N.offered("locations move", every):
        p = N.leaf(s, "move", "locations move", "Say that a folder was renamed or moved. Your marks and what you "
                   "told hayfind to forget move along. The plan says whether its documents stay or are read again.")
        p.add_argument("old", metavar="OLD", type=N.word)
        p.add_argument("new", metavar="NEW", type=N.word)
        N.changes(p)


def register(sub, every=False):
    out = {}
    for name, add in (("config", _config), ("locations", _locations)):
        if any(N.offered(n, every) for n in N.BODIES if n.split()[0] == name):
            add(sub, every)
            out[name] = N.run
    return out
