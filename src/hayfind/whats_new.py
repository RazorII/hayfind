"""whats_new.py: what's new since the version somebody had, and who has seen it.

    hayfind whats-new             the page, at any time; in a terminal a number changes a setting
    hayfind setup                 the same page first, once after an upgrade (guided.py)
    hayfind setup --load all      in a terminal the same as a list, once after an upgrade (cmd_setup.py)
    hayfind status, search        one line in a terminal until the news was shown (cli.py)
    hayfind-run whats_new note    the index job: keeps the version from before the upgrade
    hayfind-run whats_new notice  the daily check: one notification a day after an upgrade, if nobody looked

ROWS is the news, as data. A release adds its rows there; EXCEPTIONS says for each new setting and command without a row
why it has none, and tests/_whats_new_checks.py fails for one that has neither. A row is shown when its version is newer
than the one somebody came from and not newer than this one, and when every unit it names is in: NOT_IN and
newcommands.UNFINISHED name those that aren't.

The state folder's state/whats-new.json keeps two versions: the last one whose news was shown, and the one before the
last upgrade. Whatever runs first after an upgrade notes the second, before it deploys anything; while nothing is noted,
the older copies of the code say it. Neither goes down. Writing it never makes the state folder. A file that can't be
read means no line and no notification, and no error: news isn't a problem.

stdlib only; runs on /usr/bin/python3 3.9. The rest of the package is imported where it's needed: every command and the
index job import this file.
"""
from __future__ import annotations

import collections
import json
import os
import re
import shutil
import stat
import sys
import tempfile
import textwrap
import time

import hayfind

NEEDS, SET, WORKS = "needs you", "you can set it", "works by itself"

FIRST = "0.1.6"                               # the version before the first one with this file: when nothing says more
DAY_S = 24 * 3600
VERSION_MAX = 40                              # a longer one is none: the page prints them
FILE = ("state", "whats-new.json")

# Units of 0.1.7 that aren't in and have no line in newcommands.UNFINISHED. Each takes out its own line; the `#` lines
# keep two branches that do so from meeting in one conflict.
NOT_IN = (
    #
    #
    #
)

ASKED = "what setup asks for"                 # a default that isn't one value

# id: the row's name in this file. version: the release that brought it. units: what it needs (NOT_IN).
# text: the sentence, or for SET the setting's name on the page; {…} is filled in by _fill(). listed: its name in the
# list without numbers, where that differs. keys: the settings it covers. new, old: what each of them is on a Mac first
# set up with this version, and on one that was set up before (a dict: by the old schedule.policy).
# commands: what changes it, as somebody types it. extra: the first to go when the page doesn't fit on one screen.
# said: what "Changed: …" calls it.
Row = collections.namedtuple("Row", "id version group units text listed keys new old commands extra said")


def _row(id, version, group, units, text, listed=None, keys=(), new=None, old=None, commands=(), extra=False, said=None):
    return Row(id, version, group, units, text, listed, keys, new or {}, old or {}, commands, extra, said)


ROWS = (
    # Before the full read, which goes over everything with the scanner that is there by then.
    _row("betterleaks", "0.2.0", NEEDS, (), "{betterleaks}"),
    _row("collect", "0.2.0", NEEDS, (), "Run hayfind collect --all once. It takes a while.",
         commands=("hayfind collect --all",)),
    _row("restart", "0.1.6", NEEDS, (),
         "Claude Desktop and Osaurus, if they use hayfind: quit them once and open them again."),
    _row("desktop", "0.2.0", NEEDS, (), "Claude Desktop: quit it once and open it again."),
    # What its agent is given hasn't changed since 0.1.7.
    _row("osaurus", "0.1.7", NEEDS, (), "{osaurus}",
         commands=("hayfind mcp connect osaurus --apply",)),

    _row("names", "0.1.7", SET, ("N1b",), "Find photos, videos and other files by their name",
         keys=("names.search",), new={"names.search": True}, old={"names.search": False},
         commands=("hayfind config set names.search=on",), said="files by their name"),
    _row("big", "0.1.7", SET, ("E1",), "When big jobs run, such as a new index",
         keys=("schedule.big",), new={"schedule.big": "idle"},
         old={"schedule.big": {"idle": "idle", "light": "never", "off": "off"}},
         commands=("hayfind schedule set big=night",), said="big jobs"),
    _row("new", "0.1.7", SET, ("E1",), "When new files are added",
         keys=("schedule.new",), new={"schedule.new": "now"},
         old={"schedule.new": {"idle": "now", "light": "now", "off": "off"}},
         commands=("hayfind schedule set new=night",), said="new files"),
    _row("night", "0.1.7", SET, ("E1",), "The hours that count as night, for {big} and {new}",
         listed="The hours that count as night, for these two",
         keys=("schedule.night",), new={"schedule.night": "01:00-06:00"}, old={"schedule.night": "01:00-06:00"},
         commands=("hayfind schedule set night=23:00-07:00",), said="the night hours"),
    _row("folders", "0.1.7", SET, ("RU", "RP"), "Folders: also leave out by name, or bring one back",
         keys=("locations", "exclude.patterns"), new={"locations": ASKED, "exclude.patterns": []},
         old={"locations": None, "exclude.patterns": []},
         commands=('hayfind exclude --name "*.log"', "hayfind locations include PATH"), said="folders"),
    _row("scans", "0.1.7", SET, ("D2",), "What to do with scans, once hayfind can read them",
         keys=("scans.answer",), new={"scans.answer": ASKED}, old={"scans.answer": None},
         commands=("hayfind config set scans.answer=index",), said="scans"),
    _row("suggest", "0.1.7", SET, ("G1", "H1a", "I3"), "Let an app prepare changes to your settings",
         keys=("suggest.share",), new={"suggest.share": "counts"}, old={"suggest.share": "counts"},
         commands=("hayfind mcp connect claude-desktop --setup",)),
    _row("archives", "0.2.0", SET, (), "Look into zip and tar archives",
         keys=("archives",), new={"archives": True}, old={"archives": True},
         commands=("hayfind config set archives=off",), said="archives"),
    _row("model", "0.1.6", SET, (), "The search model. voyage-4-nano is better on files",
         commands=("hayfind models check", "hayfind models set embedder voyage-4-nano")),

    _row("kinds", "0.2.0", WORKS, (),
         "hayfind reads spreadsheets, presentations, Pages, Numbers and Keynote documents, saved mail and "
         "Safari's web archives."),
    _row("where", "0.2.0", WORKS, (),
         "A result says where in its file it is: page, slide, or sheet and rows."),
    _row("reopen", "0.2.0", WORKS, (),
         "hayfind show gives the command that opens a Claude Code conversation again."),
    _row("search_in", "0.1.6", WORKS, (), "hayfind search --in FOLDER searches one folder only.",
         commands=("hayfind search --in FOLDER",)),
    _row("places", "0.1.7", WORKS, ("L1",),
         "Results say where a file is. In iCloud Drive, it has a link for your iPhone."),
    _row("mentioned", "0.1.7", WORKS, ("L2",), "Files that a document mentions are shown with that document."),
    _row("apps_off", "0.1.7", WORKS, ("A1",),
         "Apps that are off are hidden: {hidden}. hayfind apps off can delete them.",
         commands=("hayfind apps off NAME",)),
    _row("thai", "0.1.7", WORKS, ("T1", "T2"), "{thai}"),
    _row("awake", "0.1.7", WORKS, ("E1",), "While a job runs, the Mac doesn't go to sleep by itself."),
    # `listed` of this one and of now_path: under the list it says that --apply is needed.
    _row("pause", "0.1.7", WORKS, ("E1",), "hayfind pause 1h stops the work for an hour, hayfind run now starts it.",
         listed="hayfind pause 1h stops the work for an hour, hayfind run now starts it. Both act at once, without "
                "--apply.",
         commands=("hayfind pause 1h", "hayfind run now")),
    # The four below are what 0.1.7 can also do, and the first the page leaves out.
    _row("order", "0.1.7", WORKS, ("OR",),
         "What search by meaning gets ready first: hayfind config set order.first=notes",
         keys=("order.first",), new={"order.first": []}, old={"order.first": []},
         commands=("hayfind config set order.first=notes",), extra=True),
    _row("now_path", "0.1.7", WORKS, ("RM",), "One folder at once: hayfind run now FOLDER",
         listed="One folder at once: hayfind run now FOLDER. It needs no --apply.",
         commands=("hayfind run now FOLDER",), extra=True),
    _row("move", "0.1.7", WORKS, ("RM",),
         "A folder you renamed or moved keeps everything: hayfind locations move OLD NEW",
         commands=("hayfind locations move OLD NEW",), extra=True),
    _row("drive", "0.1.7", WORKS, ("TL",), "A drive that doesn't answer no longer holds up a search.", extra=True),
)

# New settings and commands without a row, each with the reason. Keys are a setting's name, or a command line as in
# newcommands.BODIES.
EXCEPTIONS = {
    "id_roots": "hayfind writes it itself when the folder list changes; nobody sets it",
    "config": "shows the settings; the page after `hayfind setup` names it",
    "config why": "shows why a file is indexed or not; it changes nothing",
    "config history": "shows what was changed; it changes nothing",
    "config undo": "named after every change",
    "config apply": "for a change an app prepared; the row about apps is where that starts",
    "config facts": "shows what an app would hear; it changes nothing",
    "config suggest": "shows suggestions; it changes nothing",
    "locations list": "shows the folders; it changes nothing",
    "locations add": "adding a folder isn't new, and the row about folders does it by number",
    "locations set": "the row about folders does it by number",
    "locations remove": "the row about folders does it by number",
    "locations exclude": "the same as `exclude PATH`, which the row about folders has",
    "apps": "shows the apps; it changes nothing",
    "apps on": "switching an app on or off isn't new; that one that's off is hidden has a row",
    "schedule": "shows when hayfind works; it changes nothing",
    "whats-new": "it shows this page itself",
    "status --files": "names the files behind the numbers of `hayfind status`, which names it; it changes nothing",
    "setup --yes": "for a first setup, and named wherever something is missing",
    "mcp --setup": "an app starts it, nobody types it",
    "mcp connect claude-desktop --mcpb": "another way to do what the row about apps does",
    "mcp connect osaurus --yes": "answers the question of `--apply`, which the row about Osaurus has",
}

# ------------------------------------------------------------------ the texts

HEAD, HEAD_SINCE = "New in hayfind %s.", "New in hayfind since %s."
AS_THEY_WERE = " Your settings are as they were."                     # until one is changed on the page
NOW = "NOW"
NOTHING_NEEDED = "Nothing. Everything goes on as before."
PROMPT = "Type a number to change it, or Enter to go on: "
PROMPT_PART = "Type a number to change it, or Enter to see what works by itself: "
PROMPT_NONE = "Press Enter to go on: "
WRONG = "Type a number from 1 to %d, or Enter to go on: "
WRONG_ONE = "Type 1, or Enter to go on: "
GO_THROUGH = "Go through all settings as well?"
AGAIN = "hayfind whats-new shows this again."
NOTHING_CHANGED = "Nothing changed. " + AGAIN
CHANGED_ALL = "Changed: %s. hayfind config shows all your settings, and " + AGAIN
STOPPED = "Stopped. Every change you said yes to is kept. %s shows this page again."
FOOT = ("Each command shows what it would change. With --apply at the end, it changes it.",
        "The last one, for an app, only prints what the app needs.",
        "To change these by number instead: hayfind whats-new")
FOOT_APP = "The one for an app only prints what the app needs."                               # not the last
NO_NEWS = ("hayfind %s has no new settings, and nothing needs you. The release notes say what else changed:",
           "https://github.com/RazorII/hayfind/releases/tag/v%s")
FIRST_SET_UP = "Nothing is new: hayfind was set up on this Mac with %s. hayfind config shows your settings."
NOT_SET_UP = "hayfind isn't set up yet. Run: hayfind setup"

LINE = "hayfind was updated to %s. To see what's new and what you can set: hayfind whats-new"
LINE_NEEDS = "hayfind was updated to %s, and something needs you. To see it: hayfind whats-new"
NOTICE = ("hayfind was updated to %s. To see what's new and what you can set, type this in Terminal: "
          "hayfind whats-new")

JOB = "The background job is still the one from %s. Run `hayfind setup --load all` to bring it up to date."
PLUGIN = "The plug-in for Claude Code is %s. Update it with `claude plugin update hayfind@razorii`."
BETTERLEAKS = ("Betterleaks: run brew install betterleaks%s. It knows more kinds of passwords and keys than gitleaks, "
               "which hayfind uses until then.")
BETTERLEAKS_NAMED = ", and take tools.gitleaks out of the profile"
OSAURUS = "%s to give its hayfind agent the current tools and instructions, %s"
OSAURUS_SURE, OSAURUS_IF = "Osaurus:", "If you use Osaurus with hayfind:"
OSAURUS_RUN = "run\nhayfind mcp connect osaurus --apply"
OSAURUS_STEPS = "do steps 7 and 8 of docs/other-apps.md again."

THAI = "PDFs and mail are read again with the big jobs, for the Thai fixes."
THAI_NOT = ("PDFs and mail are read again only by hayfind collect --all, for the Thai fixes, because big jobs never "
            "run%s.")

NAMES = ("hayfind can also find files it can't read, such as photos and videos, by their name. For that, it keeps a list "
         "of their names and places on this Mac. It opens none of them. Apps connected to hayfind can then find those "
         "names too. Files that one of your documents mentions are listed with that document either way.")
NAMES_ON, NAMES_OFF = "Turn it on?", "Turn it off?"
NAMES_IS_ON = ("Turned on. The next index run lists the names. To turn it off: "
               "hayfind config set names.search=off --apply")
NAMES_IS_OFF = "Turned off."
ARCHIVES = ("hayfind looks into zip and tar archives, within limits, so the documents inside them can be found, by the "
            "apps connected to hayfind too. Old archives often hold things you've forgotten about. What you leave out "
            "stays out inside them, and files with a password are never opened.")
ARCHIVES_IS_ON = "Turned on. The next index run looks into them."
BIG_QUESTION = ("When should big jobs run? Those are a new index after you change the model, and reading files again after "
                "an upgrade.")
BIG = ("When you're away and the Mac is on power (recommended).", "At night, %s.",
       "Never. New files are still added, but none of this ever happens.")
CHANGE_IT = "Change it?"
CHANGED = "Changed. hayfind config undo shows how to take it back."
NOT_CHANGED = "Not changed."
NOT_WRITTEN = "Not changed: %s."
WRITTEN_BUT = "Changed. What comes after that failed: %s."
WENT_OFF = ("Not changed: indexing was turned off in another window. Type the number again, and it asks about big jobs "
            "and new files together.")
SUGGEST = ("An app you connect for this can show your settings and prepare a change. You apply it yourself, in Terminal. "
           "For each folder it sees how many files are in it. Documents, Desktop, Downloads and iCloud Drive have their "
           "names there, every other folder is F1, F2 and so on. To connect Claude Desktop:\n"
           "  hayfind mcp connect claude-desktop --setup")
MODEL = ("In our test with files and PDFs, voyage-4-nano was better at finding the right one than F2LLM-v2-0.6B. It takes "
         "more memory while it indexes: about 3.8 GB instead of 3.2. hayfind builds a new index with it, and search uses "
         "the old one until the new one is ready. To change it:\n"
         "  hayfind models check\n"
         "  hayfind models set embedder voyage-4-nano --apply")
# What a setting is now, short enough for its column.
AT_NIGHT = "at night"
SCANS_NOW = {None: "not answered", "index": "into the index", "pdf": "into the PDFs", "none": "left alone"}
YOUR_FOLDERS, ONE_FOLDER = "your %s folders", "your folder"
NOT_CONNECTED = "not connected"

WIDTH, VALUE_AT = 80, 58

# ------------------------------------------------------------------ versions


def order(v):
    """A sort key in PEP 440's order for N(.N)*, an a, b or rc part, .postN and .devN; None for anything else."""
    m = re.match(r"(\d+(?:\.\d+)*)(?:(a|b|rc)(\d+))?(?:\.post(\d+))?(?:\.dev(\d+))?\Z", v)
    if m is None:
        return None
    release = [int(x) for x in m.group(1).split(".")]
    while len(release) > 1 and release[-1] == 0:
        release.pop()                                    # 1.0 is 1.0.0
    if m.group(2):
        pre = (("a", "b", "rc").index(m.group(2)), int(m.group(3)))
    elif m.group(5) is not None and m.group(4) is None:
        pre = (-1, 0)                                    # 1.0.dev1 comes before 1.0a1
    else:
        pre = (3, 0)                                     # a release comes after its pre-releases
    post = -1 if m.group(4) is None else int(m.group(4))
    dev = float("inf") if m.group(5) is None else int(m.group(5))
    return (tuple(release), pre, post, dev)


def release(v):
    """The release of a version, as a key: a candidate counts as the release it's for. None for anything else."""
    got = order(v) if isinstance(v, str) and len(v) <= VERSION_MAX and v.isascii() else None
    return got[0] if got else None


def own():
    """This package's version."""
    return hayfind.__version__


def _start_of(path, most):
    """The first `most` bytes of the file `path`. OSError at once for what isn't a file: every command, search and index
    job reads through this, and opening a pipe the usual way waits until somebody writes into it."""
    fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOCTTY | os.O_CLOEXEC)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise OSError("not a file: %s" % path)
        with open(fd, "rb", closefd=False) as f:
            return f.read(most)
    finally:
        os.close(fd)


def version_in(folder):
    """The version the copy of the code in `folder` names in hayfind/__init__.py, as text; None when none can be read."""
    try:
        text = _start_of(os.path.join(str(folder), "hayfind", "__init__.py"), 1 << 16)
    except (OSError, ValueError):
        return None
    for ln in text.decode("utf-8", "replace").splitlines():
        key, eq, value = ln.strip().partition("=")
        if eq and key.strip() == "__version__":
            s = value.split("#", 1)[0].strip()
            return s[1:-1] if len(s) > 1 and s[0] == s[-1] and s[0] in "\"'" else None
    return None


def came_from(env=None):
    """The version before this one, while nothing is noted: what the newest older copy of the code in the state folder
    says, else FIRST."""
    from hayfind import config
    state, mine, found = config.state_home(env), release(own()), []
    try:
        names = os.listdir(state)
    except OSError:
        names = []
    for n in names:
        p = os.path.join(state, n)
        if re.match(r"code-[0-9]", n) and not os.path.islink(p):
            v = version_in(p)
            if release(v) and mine and release(v) < mine:
                try:
                    found.append((os.stat(p).st_mtime, n, v))
                except OSError:
                    pass
    return max(found)[2] if found else FIRST

# ------------------------------------------------------------------ what the state folder keeps


class Unreadable(Exception):
    """The file is there and can't be used."""


def _path(env):
    from hayfind import config
    return os.path.join(config.state_home(env), *FILE)


def _read(env=None):
    """{"shown", "before", "version", "since", "told"}, or None when nothing is kept yet. Unreadable otherwise."""
    try:
        got = json.loads(_start_of(_path(env), 1 << 16))
    except FileNotFoundError:
        return None
    except (OSError, ValueError, RecursionError):
        raise Unreadable()
    if not isinstance(got, dict) or not all(release(got.get(k)) for k in ("shown", "before", "version")) or \
            isinstance(got.get("since"), bool) or not isinstance(got.get("since"), (int, float)):
        raise Unreadable()
    return got


def _write(got, env=None):
    """Whole or not at all, and never the state folder itself. OSError, ValueError or statefolder.Missing when it can't
    be written."""
    from hayfind import config, statefolder
    home = config.state_home(env)
    folder = str(statefolder.make(os.path.join(home, FILE[0]), home))
    fd, tmp = tempfile.mkstemp(prefix=".whats-new-", dir=folder)                # 0600
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(json.dumps(got, indent=1, sort_keys=True) + "\n")
        os.replace(tmp, os.path.join(folder, FILE[1]))
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _before(env):
    got = _read(env)
    return got["before"] if got and release(got["before"]) < release(own()) else None


def _set_up(env):
    from hayfind import config, statefolder
    return statefolder.has_profile(env) and os.path.isdir(config.state_home(env))


def _later(a, b):
    return a if release(a) >= release(b) else b


def _quiet(f, *args):
    """f(*args), or None: nothing here stops the command it's part of."""
    try:
        return f(*args)
    except (Exception, SystemExit):                      # noqa: BLE001
        return None


def _note(env):
    mine = own()
    if release(mine) is None or not _set_up(env):
        return
    got = _read(env)
    if got is None:
        was = came_from(env)
        if release(was) > release(mine):
            was = mine
        _write({"shown": was, "before": was, "version": mine, "since": time.time(), "told": None}, env)
    elif release(got["version"]) < release(mine):
        _write(dict(got, before=got["version"], version=mine, since=time.time()), env)


def note(env=None):
    """Keep the version from before the upgrade this version came with. Called before anything deploys, which takes the
    older copies of the code out. Does nothing the second time, on a Mac without settings, or when it can't."""
    _quiet(_note, env)


def _note_new_mac(env):
    try:
        got = _read(env)
    except Unreadable:
        got = None
    mine = own()
    last = _later(got["version"], mine) if got else mine
    _write({"shown": last, "before": last, "version": last, "since": time.time(), "told": last}, env)


def note_new_mac(env=None):
    """Setup has just written this Mac's first settings: to it, nothing is new."""
    _quiet(_note_new_mac, env)


def _mark_shown(env):
    _note(env)
    got = _read(env)
    if release(got["shown"]) < release(own()):
        # What was shown just now began at the older of the two, so that's where `whats-new` begins from now on.
        _write(dict(got, shown=own(), before=min(got["shown"], got["before"], key=release)), env)


def mark_shown(env=None):
    """This version's news was shown to its end, in a terminal."""
    try:
        _mark_shown(env)
    except Unreadable:                                   # begin again: this version's news, at least, was seen
        _quiet(_note_new_mac, env)
    except Exception:                                    # noqa: BLE001: it's shown once more then
        pass


def upgraded_at(env=None):
    """When this version came after an older one, in seconds since 1970; None when it didn't, or nothing says so."""
    got = _quiet(_read, env)
    return got["since"] if got and release(got["before"]) < release(got["version"]) else None


def _unseen_from(env):
    """The version whose news was last shown, when this one is newer; else None."""
    if not _set_up(env) or release(own()) is None:
        return None
    got = _read(env)
    was = got["shown"] if got else came_from(env)
    return was if release(was) < release(own()) else None

# ------------------------------------------------------------------ the news on this Mac


def missing_units():
    from hayfind import newcommands
    return set(NOT_IN) | {v.split()[0] for v in newcommands.UNFINISHED.values()}


def rows_since(was):
    """The rows from after the version `was` up to this one whose units are in, in the table's order."""
    out, last, mine = missing_units(), release(was), release(own())
    return [r for r in ROWS if last < release(r.version) <= mine and not out & set(r.units)]


class Look(object):
    """The news since `was` on this Mac, with what each setting is now. `plugin`: also look at what Claude Code has;
    not from a launchd job, where a look into another app's folder can make macOS ask."""

    def __init__(self, was, env=None, plugin=True):
        from hayfind import config, when
        self.was, self.env, self.plugin = was, env, plugin
        self.touched = False                             # was a setting changed since the page came up
        self.prof = config.load(env=env)
        self.sched = when._sched(self.prof, env)
        self.facts = {}
        self.rows = [r for r in rows_since(was) if self._applies(r)]
        self.sets = [r for r in self.rows if r.group == SET]
        self.works = [r for r in self.rows if r.group == WORKS]
        self.numbers = {r.id: i for i, r in enumerate(self.sets, 1)}
        self.needs = self._needs()                       # [(text, is it certain)]

    def __bool__(self):
        return bool(self.rows or self.needs)

    def _applies(self, r):
        check = {"apps_off": self._hidden, "model": self._old_model, "osaurus": self._osaurus,
                 "desktop": self._desktop, "betterleaks": self._gitleaks}.get(r.id)
        if check is None:
            return True
        self.facts[r.id] = _quiet(check)
        return bool(self.facts[r.id])

    # -------------------------------------------------------------- what a row depends on

    def _hidden(self):
        """How many entries of apps that are off the index still has."""
        from hayfind import overview
        db = overview._index()
        if db is None:
            return 0
        try:
            return sum(a["count"] or 0 for a in overview._apps(self.prof, db) if a["state"] == "off")
        finally:
            db.close()

    def _old_model(self):
        """Does this Mac search with the small model where setup now chooses the better one?"""
        from hayfind import tiers
        now = tiers.current()
        return (now.get("tier") == 1 and now.get("main") == "f2llm-v2-0.6b" and not now.get("next")
                and tiers.embedder_for(1, tiers.memsize_bytes())[0] == "voyage-4-nano")

    def _gitleaks(self):
        """"yes" while hayfind scans for secrets with gitleaks, "named" when that's because the profile names it."""
        from hayfind import common as C
        from hayfind import scanner
        one = scanner.pick()
        if one.name != scanner.GITLEAKS or not one.there():
            return None
        return "named" if C.SETTINGS.get("tools.gitleaks") else "yes"

    def _osaurus(self):
        """"yes" when it's connected, "maybe" when it's on this Mac, None when neither can be seen."""
        from hayfind import guided
        from hayfind import setup as S
        if "osaurus" in (self.prof.get("log.owner_askers") or ()):
            return "yes"
        return "maybe" if "Osaurus" in guided.apps_found(S._env(self.env)) else None

    def _desktop(self):
        """"yes" when Claude Desktop is connected and the row for an older hayfind doesn't say the same already. It runs
        a new version by itself, but keeps the list of tools it read when it started."""
        if release(self.was) >= release("0.1.6") and "claude-desktop" in (self.prof.get("log.owner_askers") or ()):
            return "yes"
        return None

    def _needs(self):
        out = []
        if _quiet(self._old_job):
            out.append((JOB % (_quiet(_before, self.env) or self.was), True))
        plugin = _quiet(self._old_plugin) if self.plugin else None
        if plugin:
            out.append((PLUGIN % plugin, True))
        for r in self.rows:
            if r.group == NEEDS:
                out.append((self.text(r), r.id == "collect" or self.facts.get(r.id) in ("yes", "named")))
        return out

    def _old_job(self):
        """Is a job installed that isn't the one this version makes? Each is compared with one that has the model
        folders it was given itself: that the shell asking names others, or none, says nothing about its age."""
        import plistlib
        from hayfind import config, labels
        from hayfind import setup as S
        env = {k: v for k, v in S._env(self.env).items() if k not in S.HF_CACHE_VARS}
        state, prefix = config.state_home(env), self.prof.get("launchd.label_prefix")
        hooks = S.setup_hooks(self.prof, env)[0]
        for kind in labels.KINDS:
            try:
                data = _start_of(os.path.join(S.agents_dir(env), labels.label(kind, prefix) + ".plist"), 1 << 20)
            except OSError:                              # not installed
                continue
            has = _quiet(lambda: dict(plistlib.loads(data)["EnvironmentVariables"])) or {}
            its = dict(env, **{k: v for k, v in has.items() if k in S.HF_CACHE_VARS and isinstance(v, str)})
            if S.apply_job_hooks({kind: S.render(kind, state, its, prefix)}, hooks, state, its)[kind][1] != data:
                return True
        return False

    def _old_plugin(self):
        """The version of the plug-in Claude Code has, when it's older than this one: its own list of plug-ins says so."""
        from hayfind import config
        path = config.expand("~/.claude/plugins/installed_plugins.json", self.env)
        got = json.loads(_start_of(path, 8 << 20))["plugins"].get("hayfind@razorii")
        have = [x.get("version") for x in (got if isinstance(got, list) else [got])]
        old = [v for v in have if release(v) and release(v) < release(own())]
        return min(old, key=release) if old and len(old) == len(have) else None

    # -------------------------------------------------------------- its words

    def value(self, r):
        """What the setting of row `r` is now."""
        return _quiet({"names": self._names, "archives": self._archives, "big": self._big, "new": self._new,
                       "night": self._night,
                       "folders": self._folders, "scans": lambda: SCANS_NOW[self.prof.get("scans.answer")],
                       "suggest": lambda: NOT_CONNECTED, "model": lambda: "F2LLM-v2-0.6B"}[r.id]) or ""

    def _names(self):
        return "on" if self.prof.get("names.search") else "off"

    def _archives(self):
        from hayfind.locations import archives_on
        return "on" if archives_on(self.prof.get) else "off"

    def _big(self):
        from hayfind import when
        big = self.sched["big"]
        return {"off": "off", "night": AT_NIGHT}.get(big) or when.big_words(self.sched)

    def _new(self):
        from hayfind import when
        return {"off": "off", "night": AT_NIGHT}.get(self.sched["new"]) or when.new_words(self.sched)

    def _night(self):
        from hayfind import when
        return when.hours(self.sched["night"])

    def _folders(self):
        from hayfind import estimate
        n = len(estimate.indexed_folders(self.prof))
        return ONE_FOLDER if n == 1 else YOUR_FOLDERS % (format(n, ",") if n else "0")

    def text(self, r, listing=False):
        """Row `r`'s sentence; `listing`: without a number in it."""
        if listing and r.listed:
            return r.listed
        fill = {"big": str(self.numbers.get("big", "")), "new": str(self.numbers.get("new", ""))}
        if r.id == "osaurus":
            sure = self.facts[r.id] == "yes"
            fill["osaurus"] = OSAURUS % (OSAURUS_SURE if sure else OSAURUS_IF,
                                         OSAURUS_STEPS if "I3" in missing_units() else OSAURUS_RUN)
        elif r.id == "betterleaks":
            fill["betterleaks"] = BETTERLEAKS % (BETTERLEAKS_NAMED if self.facts[r.id] == "named" else "")
        elif r.id == "thai":
            fill["thai"] = THAI if self.sched["big"] not in ("never", "off") else THAI_NOT % (
                " (%s)" % fill["big"] if fill["big"] and not listing else "")
        elif r.id == "apps_off":
            n = self.facts[r.id]
            fill["hidden"] = "%s %s" % (format(n, ","), "entry" if n == 1 else "entries")
        return r.text.format(**fill)

    def head(self):
        only = {release(r.version) for r in self.rows} <= {release(own())}
        return (HEAD % own() if only else HEAD_SINCE % self.was) + ("" if self.touched else AS_THEY_WERE)


def look(env=None, plugin=True):
    """The news nobody has seen yet, or None when there is none or it can't be told. `plugin`: see Look."""
    def go():
        was = _unseen_from(env)
        return (Look(was, env, plugin) or None) if was else None
    return _quiet(go)

# ------------------------------------------------------------------ on the screen


def _wrap(text, width, first="  ", then="  "):
    """`text` in lines of at most `width`. A line that begins with "hayfind " after a line break is a command: whole."""
    out = []
    for i, part in enumerate(text.split("\n")):
        if i and part.startswith("hayfind "):
            out.append(then + part)
        else:
            out += textwrap.wrap(part, max(width, 20), initial_indent=then if i else first, subsequent_indent=then,
                                 break_long_words=False, break_on_hyphens=False)
    return out


def _set_lines(news, width, listing):
    out = []
    for r in news.sets:
        value = news.value(r)
        name = "  " + news.text(r, listing) if listing else "%3d %s" % (news.numbers[r.id], news.text(r))
        line = name.ljust(VALUE_AT) + value
        if len(line) <= width:
            out.append(line.rstrip())
        else:
            text = name.lstrip()
            pad = name[:len(name) - len(text)]
            out += _wrap(text + (": " + value if value else ""), width, pad, "    ")
        if listing:
            out += ["    " + c for c in _commands(r)]
    return out


def _commands(r):
    """What row `r` gives to type: nothing for Osaurus until its command is in, whose row names steps to do till then."""
    return () if r.id == "osaurus" and "I3" in missing_units() else r.commands


def parts(news, width, listing=False, extra=True):
    """(what needs somebody and what can be set, what works by itself), as lines."""
    width = min(width, WIDTH)
    top = _wrap(news.head(), width, "", "") + ["", "NEEDS YOU"]
    for text, _sure in news.needs or [(NOTHING_NEEDED, True)]:
        top += _wrap(text, width)
    if news.sets:
        title = "YOU CAN SET IT"
        top += ["", title.ljust(VALUE_AT) + NOW if width >= WIDTH else title] + _set_lines(news, width, listing)
    works = [r for r in news.works if extra or not r.extra]
    below = ["WORKS BY ITSELF"] if works else []
    for r in works:
        below += _wrap(news.text(r, listing), width)
    return top, below


def listed(news, width=WIDTH):
    """The news as a list with the command under each setting, for `setup --load all` and a pipe."""
    top, below = parts(news, width, True)
    out = top + ([""] + below if below else [])
    if news.sets:
        ids = [r.id for r in news.sets]
        foot = [FOOT[0]] + ([FOOT[1] if ids[-1] == "suggest" else FOOT_APP] if "suggest" in ids else []) + [FOOT[2]]
        for x in [""] + foot:
            out += _wrap(x, min(width, WIDTH), "", "") if x else [""]
    return out


def _screens(news, width, height):
    """The page as [(lines, prompt)]: one screen when it fits into the window, else two. The rows marked `extra` are left
    out when only they would make it two; the list has them all."""
    prompt = PROMPT if news.sets else PROMPT_NONE
    for extra in (True, False):
        top, below = parts(news, width, extra=extra)
        lines = top + ([""] + below if below else [])
        if sum(_rows(x, width) for x in lines) + 1 + _rows(prompt, width) <= height or not below:
            return [(lines, prompt)]
    top, below = parts(news, width)
    return [(top, PROMPT_PART if news.sets else PROMPT_NONE), (below, PROMPT_NONE)]


def _rows(text, width):
    return max(1, -(-len(text.rstrip()) // max(width, 1)))


def show(tty, news, who):
    """The page, until somebody goes on. A number asks its one question, and the page comes back with the new value.
    `who`: the command. Returns what was changed, in words. guided.Stopped for Ctrl-C."""
    from hayfind import profile_store as store
    changed, first, start = [], True, store.read(env=news.env).digest
    while True:
        size = shutil.get_terminal_size()
        screens = _screens(news, size.columns, size.lines)
        lines, prompt = screens[0]
        tty.say(*([] if first else [""]) + lines + [""])
        first, got = False, tty.line(prompt)
        n = len(news.sets)
        while got and n and not (re.match(r"[0-9]{1,3}\Z", got) and 1 <= int(got) <= n):
            got = tty.line(WRONG % n if n > 1 else WRONG_ONE)
        if not got or not n:
            for lines, prompt in screens[1:]:
                tty.say("", *lines + [""])
                tty.line(prompt)
            return changed
        row = news.sets[int(got) - 1]
        if CHANGE[row.id](tty, news, who) and row.said not in changed:
            changed.append(row.said)
        news = Look(news.was, news.env)
        news.touched = bool(changed) or store.read(env=news.env).digest != start

# ------------------------------------------------------------------ one question each


def _para(tty, text):
    tty.say("", *[ln for part in text.split("\n") for ln in (
        [part] if part.startswith("  ") else textwrap.wrap(part, min(shutil.get_terminal_size().columns, WIDTH),
                                                           break_long_words=False, break_on_hyphens=False))])


def _failed(p, e, env):
    """What the page says when the disk or another program was in the way of the plan `p` (None: of making one)."""
    from hayfind import plan
    return (WRITTEN_BUT if p is not None and plan.written(p, env) else NOT_WRITTEN) % (e.strerror or str(e)).rstrip(".")


def _write_it(tty, news, who, ops, done, ask=None):
    """Shows what `ops` change, asks, and writes it on a yes. `ask`: the question, when it already says what changes."""
    from hayfind import config, plan
    from hayfind import profile_store as store
    from hayfind import scheduler
    p = None
    try:
        p = plan.build(ops, news.env)
        if p.nothing:
            tty.say("", NOT_CHANGED)
            return False
        if ask is None:
            tty.say("", *plan.lines(p) + [""])
        if not tty.yes(ask or CHANGE_IT, False):
            tty.say(NOT_CHANGED)
            return False
        try:
            plan.carry_out(p, who, who, say=tty.say, env=news.env)
        except plan.Stopped:                             # Ctrl-C while another program had the settings
            tty.say("", NOT_CHANGED)
            raise
        if "schedule.big" in p.changes:                  # an answer to "Build it now" from before is taken back
            _quiet(lambda: scheduler.stop_build(config.effective(config.load(env=news.env), env=news.env)))
        tty.say(done)
        return True
    except (plan.Sorry, store.Refused, config.ProfileError) as e:
        _para(tty, WENT_OFF if str(e) == store.TEXT_BOTH else str(e))
    except OSError as e:                                 # store.Busy too
        _para(tty, _failed(p, e, news.env))
    tty.line("\n" + PROMPT_NONE)                         # the page would push it off the screen
    return False


def _change_names(tty, news, who):
    from hayfind import plan
    on = bool(news.prof.get("names.search"))
    _para(tty, NAMES)
    tty.say("")
    return _write_it(tty, news, who, [plan.set_key("names.search", not on)], NAMES_IS_OFF if on else NAMES_IS_ON,
                     NAMES_OFF if on else NAMES_ON)


def _change_archives(tty, news, who):
    """Off takes the documents inside out of the index, so the plan with their number comes before the question. While
    it's off and the index still has some, they are what is asked about."""
    from hayfind import plan
    on = news.value(next(r for r in ROWS if r.id == "archives")) == "on" or bool(_quiet(lambda: any(
        i["what"] == "archives" for i in plan.build([plan.set_key("archives", False)], news.env).items)))
    _para(tty, ARCHIVES)
    return _write_it(tty, news, who, [plan.set_key("archives", not on)], NAMES_IS_OFF if on else ARCHIVES_IS_ON)


def _ask_big(run):
    from hayfind import guided, when
    now = {"off": "off", "night": "at night, " + when.hours(run.night)}.get(run.big) or when.big_words(
        {"big": run.big, "night": run.night})
    got = guided.choose(run.tty, BIG_QUESTION, [a % when.hours(run.night) if "%s" in a else a for a in BIG],
                        prompt=guided.NOW_IS % now)
    if got:
        run.big = ("idle", "night", "never")[got - 1]
    return got


def _ask_new(run):
    from hayfind import guided, when
    now = "off" if run.new == "off" else when.new_words({"new": run.new, "night": run.night})
    got = guided.choose(run.tty, guided.NEW_QUESTION, list(guided.NEW) + [guided.NEW_NIGHT % when.hours(run.night)],
                        prompt=guided.NOW_IS % now)
    if got:
        run.new = ("now", "idle", "night")[got - 1]
    return got


def _change_when(tty, news, who, first, second):
    """Big jobs or new files. When indexing is off, the two are asked together: the one alone would start the other."""
    from hayfind import guided
    run = guided.begin(tty, news.env)
    off, nightly = run.big == "off", "night" in (run.big, run.new)
    if not first(run) or off and not second(run):
        tty.say(NOT_CHANGED)
        return False
    if not nightly and "night" in (run.big, run.new):    # the first thing set to it: which hours that means
        guided.ask_hours(run, [False])
    return _write_it(tty, news, who, run.ops(), CHANGED)


def _change_big(tty, news, who):
    return _change_when(tty, news, who, _ask_big, _ask_new)


def _change_new(tty, news, who):
    return _change_when(tty, news, who, _ask_new, _ask_big)


def _change_night(tty, news, who):
    from hayfind import guided
    run = guided.begin(tty, news.env)
    guided.ask_hours(run, [False])
    return _write_it(tty, news, who, run.ops(), CHANGED)


def _change_folders(tty, news, who):
    from hayfind import guided
    run = guided.begin(tty, news.env)
    guided.screen_folders(run, "Folders to index")
    if not run.ops():
        tty.say("", NOT_CHANGED)
        return False
    rc = guided.change(run, "The plan", who, lambda p, e: _failed(p, e, news.env))
    if rc > guided.EXIT_NONE:
        tty.line(PROMPT_NONE)
    return rc == 0


def _change_scans(tty, news, who):
    from hayfind import guided, plan
    got = guided.ask_scans(tty, None, news.prof.get("scans.answer"))
    if got is None:
        tty.say(NOT_CHANGED)
        return False
    return _write_it(tty, news, who, [plan.set_key("scans.answer", got)], CHANGED)


def _tell(text):
    def tell(tty, _news, _who):
        _para(tty, text)
        tty.line("\n" + PROMPT_NONE)
        return False
    return tell


CHANGE = {"names": _change_names, "archives": _change_archives, "big": _change_big, "new": _change_new,
          "night": _change_night,
          "folders": _change_folders, "scans": _change_scans, "suggest": _tell(SUGGEST), "model": _tell(MODEL)}

# ------------------------------------------------------------------ where it's shown


def before_setup(tty, env=None):
    """`hayfind setup` on a Mac that's set up: the page first, while nobody has seen it. None when setup goes on with its
    screens, else setup's exit code."""
    from hayfind.guided import EXIT_NONE, Stopped
    news = look(env)
    if news is None:
        return None
    try:
        changed = show(tty, news, "hayfind setup")
    except (Stopped, KeyboardInterrupt):
        tty.say("", STOPPED % "hayfind setup")
        return EXIT_NONE
    mark_shown(env)
    try:
        tty.say("")
        if tty.yes(GO_THROUGH, False):
            return None
    except (Stopped, KeyboardInterrupt):
        pass
    tty.say("", CHANGED_ALL % ", ".join(changed) if changed else NOTHING_CHANGED)
    return 0


def after_load(env=None):
    """The end of `setup --load all` in a terminal: the list, while nobody has seen it."""
    news = look(env)
    if news is None:
        return
    from hayfind.cli import term_text
    print(term_text("\n".join([""] + listed(news, shutil.get_terminal_size().columns))))
    sys.stdout.flush()
    mark_shown(env)


def line(env=None):
    """The one line after `status` and `search`, or None once the news was shown."""
    news = look(env)
    return news and (LINE_NEEDS if any(sure for _t, sure in news.needs) else LINE) % own()


def _terminal():
    try:
        return sys.stdin.isatty() and sys.stdout.isatty()
    except (AttributeError, ValueError):
        return False


def _back_to(env):
    """What `whats-new` begins from: the older of the two versions that are kept."""
    try:
        got = _read(env)
    except Unreadable:
        got = None
    return min((got["shown"], got["before"]), key=release) if got else came_from(env)


def cmd_whats_new(a):
    """`hayfind whats-new`."""
    from hayfind import config, guided, plan
    from hayfind.cli import die, term_text
    if not _set_up(None):
        print(NOT_SET_UP)
        return guided.EXIT_NONE
    was = _back_to(None)
    try:
        news = Look(was)
        if not news:
            print("\n".join([FIRST_SET_UP % own()] if release(was) == release(own()) else [
                NO_NEWS[0] % own(), NO_NEWS[1] % own()]))
            return 0
        if not _terminal():
            print(term_text("\n".join(listed(news))))
            return 0
        with guided.Ask() as tty:
            try:
                show(tty, news, "hayfind whats-new")
            except (guided.Stopped, KeyboardInterrupt):
                tty.say("", STOPPED % "hayfind whats-new")
                return guided.EXIT_NONE
        mark_shown()
        return 0
    except plan.Sorry as e:
        return die(e.code, str(e))
    except (config.ProfileError, guided.S.SetupError) as e:                 # broken by another program meanwhile
        return die(guided.S.EXIT_REFUSED, str(e))

# ------------------------------------------------------------------ the index job and the daily check


def _notice(env):
    _note(env)
    got = _read(env)
    if not got or (release(got.get("told")) or ()) >= release(own()) or time.time() - got["since"] < DAY_S or \
            not look(env, plugin=False):
        return None
    from hayfind import notify
    _write(dict(got, told=own()), env)                   # first: what can't be kept would come again every day
    said = notify.alert("whats-new", "updated to %s" % own(), NOTICE % own(), logs=False)
    if said.startswith("not sent"):
        _write(dict(_read(env), told=got.get("told")), env)
    return said


def notice(env=None):
    """One notification a day after an upgrade, once per version, when nobody has seen the news. What notify.alert
    says, or None when there's nothing to send. One that couldn't be sent is tried again the next day."""
    return _quiet(_notice, env)


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    {"note": note, "notice": notice}.get(argv[0] if argv else "", lambda: None)()
    return 0


if __name__ == "__main__":
    sys.exit(main())
