"""facts.py: what an app connected to the setup server is told, and `hayfind config facts`, which shows it.

    hand_out(app, kind, make)       the one way out: make() gives the data, the answer is its text, noted in the log.
                                    Whatever fails comes out as a fixed sentence
    hand_out_done(app, name)        a sentence about what was done with the settings: it goes out noted or not
    render(kind, data, level)       the text alone, for the preview and for tests. KINDS has the kinds
    overview_data(), facts_data(), why_data(said)       the data for three of them; the others get theirs handed in
    for_person(plan)                a plan's lines with the real names, for the person's eyes: hand_out() can't make it
    path_of(said)                   the folder an app means by F3, Documents/F3 or Documents; None for anything else
    folder_facts()                  the folders and their counts as safe data (H1b's rules read these)
    level(), clean(name)            the share level now; a name with every character that can't be seen spelled out
    moved(old, new), learn()        what a renamed folder and a run in Terminal tell the list of numbers. Whatever sets
                                    the level `names` runs learn(), or most folders stay numbers
    note_handed_out(app, text), handed_out(), ask(app), answered(id, answer), unanswered(app)
                                    the log and the questions

The promise: at the level `counts` an app never gets a name but Documents, Desktop, Downloads and iCloud Drive. Every
other folder is F1, F2 and so on, the same one for good; at `names` it gets the names too of what is proved to be a
folder: learn() looked at it, or the index holds a document below it. Anything else could be a file and stays a number.
File names, name patterns, plug-ins' names and what the profile's settings hold reach it at neither level.

It's kept by an allowlist. The code below takes each fact by its name and with its kind (_Take), and builds a new
thing from them; a fact it doesn't ask for isn't in there, and `left` names it, which a test holds against what
overview.gather() gives. A new fact needs a line here before an app sees it. A path becomes words in _Names.label()
alone, and no exception's own words leave: error() has a sentence for each class. A state, a reason, a kind of change
or a code that isn't known here is noted in `left` as well.

What an app says is never confirmed: a path it wasn't shown gets the same words whether the folder is there, isn't, is
left out or can't be read, and is written as the app wrote it, never as the disk has it. Documents counts as Documents
and ~/Documents alone: a whole path would tell whether the name of the account in it is right.

Nothing here looks into a folder or changes the level. Only learn(), for the person in Terminal, looks at the disk.

In the state folder, 0600 in a folder of 0700, folder names in both:

    settings/shared/folders.json        the numbers: never given to another folder, never begun again
    settings/shared/handed-out.jsonl    what was told, when, and to which app by its own word. When it's too long, each
                                        app loses only from its own share, the oldest first
    settings/shared/kept.json           what no answer pushes out: the next number, for when folders.json is lost, and
                                        the questions

An older copy of folders.json that somebody puts back isn't noticed: a folder that came after it gets a new number.

Standard library only; runs on /usr/bin/python3 3.9. Imports neither common nor guard at import: common stops on a
profile that can't be used, and an app is to get its sentence then too.
"""
from __future__ import annotations

import collections
import contextlib
import errno
import fcntl
import functools
import json
import os
import random
import re
import sqlite3
import stat
import time
import unicodedata
from datetime import datetime

from hayfind import config
from hayfind import profile_store as S
from hayfind import statefolder

COUNTS, NAMES = "counts", "names"
KNOWN = (("Documents", "~/Documents"), ("Desktop", "~/Desktop"), ("Downloads", "~/Downloads"),
         ("iCloud Drive", "~/Library/Mobile Documents/com~apple~CloudDocs"))
SHARED, TABLE, LOG, KEPT, LOCK = "shared", "folders.json", "handed-out.jsonl", "kept.json", "lock"
LOCK_WAIT = 10.0                           # seconds
LOG_MOST = 5000000                         # bytes; when it's more, half as many stay
LOG_APPS = 16                              # the first so many apps have a share each, all later names one together
QUESTIONS_MOST = 500                       # the last ones stay
APP_MOST = 80                              # characters of an app's name
SAID_MOST = 1024                           # characters of what an app wrote that go back to it; no path is longer

HEAD = ("This is what an app connected to the setup server gets when it asks for your folders. If it asks about one of "
        "them, or prepares a change, it's also told which of these folders lies in which.")
HEAD_COUNTS = ("File names and what's in your files are never sent. Folders other than Documents, Desktop, Downloads "
               "and iCloud Drive are shown as F1, F2 and so on, and one inside those four as Documents/F2.")
HEAD_NAMES = ("File names and what's in your files are never sent. You've allowed it to see your folders' real names.")
# HEAD_LATER is for an app that gets the names.
HEAD_LATER = "A folder you add later is shown as a number until you run `hayfind config facts` again."
HEAD_SEARCH = "The search tools are a different connection: they show titles, paths and text."
NOT_SHARED = "%s (its name isn't shared with this app)"
TERMINAL = "hayfind counts it in Terminal, before you say yes."
NOT_YET = "not counted yet: hayfind counts files in the background, and that hasn't run since setup"
SEE_PLAN = ("Nothing has changed yet. To see this plan and apply it, run `hayfind config apply {id}` in Terminal. It "
            "asks you before it changes anything.")
SEE_ALL = ("hayfind can't show everything this plan does in the chat. To see all of it and apply it, run `hayfind "
           "config apply {id}` in Terminal.")
# NOT_SHOWN stands where SRV-6 has "That folder isn't in hayfind's settings": for one
# that is there under a number it wouldn't be true, and another answer than for a missing one would tell the app so.
NOT_SHOWN = "hayfind says nothing about a folder it hasn't shown you. `hayfind config why PATH` in Terminal says more."
SAYS_MORE = "`hayfind config why PATH` in Terminal says more."
OTHER_FOLDER, ABOVE, HERE_OR_ABOVE = "another folder", "a folder above it", "this folder or one above it"
A_PATTERN, A_PLUGIN, A_NAME, A_MODEL, A_SETTING, A_PROGRAM = (
    "a name pattern", "a plug-in", "(its name isn't shared)", "another model", "a setting", "a program")
E_SETTINGS = "hayfind's settings can't be used as they are. `hayfind config` in Terminal says why."
E_CHANGED = "hayfind's settings changed meanwhile, so nothing was done. Ask again."
E_BUSY = "Another program is changing hayfind's settings. Ask again in a moment."
E_SETUP = "hayfind isn't set up on this Mac yet. `hayfind setup` in Terminal does that."
E_FOLDER = ("hayfind's folder is missing on this Mac. `hayfind setup --no-deploy` in Terminal makes it again; `hayfind "
            "doctor` then says what else is missing.")
E_LOG = "hayfind couldn't write down what it tells this app, so it tells it nothing."
NOT_NOTED = "hayfind couldn't write this answer into its record of what apps were told."
E_OTHER = "hayfind can't answer that now. `hayfind doctor` in Terminal says more."
TABLE_BROKEN = ("hayfind can't read its record of what apps were shown, so no app is told anything: %s. If you move it "
                "away, hayfind begins a new one, and an app may then see your folders under other numbers")
ONLY_THIS = "At the moment an app gets only this sentence: %s"
LOG_HEAD = "WHAT APPS WERE TOLD"
LOG_NONE = "Nothing yet."
LOG_CUT = "Not everything that was told up to %s is kept any more."

# ------------------------------------------------------------------ small things

# Characters that are there and can't be seen, besides those Unicode's categories name: fillers, joiners, selectors.
_UNSEEN = frozenset([0x034F, 0x115F, 0x1160, 0x17B4, 0x17B5, 0x2800, 0x3164, 0xFFA0] + list(range(0x180B, 0x1810)) +
                    list(range(0xFE00, 0xFE10)) + list(range(0xE0000, 0xE1000)))


def clean(name):
    """A name on one line, so that two different names never look the same: whatever can't be seen, moves the text
    around or breaks the line is written as its number, \\u{202e}, and so is a space where none is expected (at the
    start, at the end, after another). A backslash of the name's own is doubled."""
    out, s = [], unicodedata.normalize("NFC", str(name))
    for i, c in enumerate(s):
        space = c == " " and (i in (0, len(s) - 1) or s[i - 1] == " ")
        if c == "\\":
            out.append("\\\\")
        elif space or c != " " and (unicodedata.category(c) in ("Cc", "Cf", "Cs", "Co", "Cn", "Zl", "Zp", "Zs")
                                    or ord(c) in _UNSEEN):
            out.append("\\u{%x}" % ord(c))
        else:
            out.append(c)
    return "".join(out)


def as_written(said):
    """What an app wrote, back to it, and no more of it than a path can have."""
    said = str(said)
    return clean(said[:SAID_MOST]) + ("..." if len(said) > SAID_MOST else "")


def app_name(claim):
    """The name an app gave itself, on one short line. It's a claim: nothing proves it."""
    s = clean(str(claim or "")[:APP_MOST * 4].strip())
    return (s[:APP_MOST] + "..." if len(s) > APP_MOST else s) or "an app without a name"


def level(profile=None):
    """How much an app gets now, read anew each time: `counts`, unless the person set `names` in Terminal."""
    try:
        got = (config.load() if profile is None else profile).get("suggest.share")
    except (ValueError, OSError):
        return COUNTS
    return NAMES if got == NAMES else COUNTS


class Unreadable(Exception):
    """The list of numbers, or what goes with it, is there and can't be read. It's never begun anew: F1 would be another
    folder."""

# ------------------------------------------------------------------ the files


def _path(name, env=None):
    return os.path.join(S.folder(SHARED, env, make=False), name)


@contextlib.contextmanager
def _locked(env=None):
    where = S.folder(SHARED, env)                        # statefolder.Missing before the first setup
    fd = os.open(os.path.join(where, LOCK), os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    try:
        end = time.monotonic() + LOCK_WAIT
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError as e:
                if e.errno not in (errno.EWOULDBLOCK, errno.EINTR):
                    raise
                if time.monotonic() > end:
                    raise S.Busy()
                time.sleep(0.02)
        S._tidy(where)
        yield where
    finally:
        os.close(fd)


def _read_json(name, make, env=None):
    """make() of what the file `name` holds, or of None when it isn't there. Unreadable for anything else."""
    path = _path(name, env)
    try:
        blob = S._bytes(path)
        got = make(None if blob is None else json.loads(blob.decode("utf-8")))
    except (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError) as e:
        raise Unreadable(path) from e
    return got


def _read_table(env=None):
    """{"version", "next", "folders": {number: {"path", "looked"}}}: `path` None once the folder at that place is
    another one, `looked` what learn() saw there, folder or file, None when it didn't look. When the list is lost, the
    numbers go on above those it had."""
    kept = _read_kept(env)["next"]

    def make(d):
        if d is None:
            return {"version": 1, "next": kept, "folders": {}}
        rows = {int(n): {"path": x["path"], "looked": x.get("looked")} for n, x in d["folders"].items()}
        if not (d["version"] == 1 and type(d["next"]) is int and all(0 < n < d["next"] for n in rows) and all(
                isinstance(x["path"], (str, type(None))) and x["looked"] in ("folder", "file", None)
                for x in rows.values())):
            raise ValueError
        return {"version": 1, "next": max(d["next"], kept), "folders": rows}
    return _read_json(TABLE, make, env)


def _write_table(table, env=None):
    kept = _read_kept(env)
    if kept["next"] < table["next"]:                     # first, so that no number is given out that isn't in there
        _write_kept(dict(kept, next=table["next"]), env)
    S._put(_path(TABLE, env), S._text(dict(table, folders={str(n): x for n, x in sorted(table["folders"].items())})))


def _read_kept(env=None):
    """{"version", "next": the next number, "questions": [{at, app, what, level, answer, id}], oldest
    first}."""
    def make(d):
        if d is None:
            return {"version": 1, "next": 1, "questions": []}
        if not (d["version"] == 1 and type(d["next"]) is int and d["next"] > 0 and isinstance(d["questions"], list) and
                all(isinstance(e, dict) for e in d["questions"])):
            raise ValueError
        return {"version": 1, "next": d["next"], "questions": d["questions"]}
    return _read_json(KEPT, make, env)


def _write_kept(kept, env=None):
    S._put(_path(KEPT, env), S._text(kept))

# ------------------------------------------------------------------ one path, one number


def _homes(env=None):
    home = config.expand("~", env).rstrip("/")
    return [h for h in dict.fromkeys((home, unicodedata.normalize("NFC", os.path.realpath(home)))) if h.strip("/")]


def _plain(path, env=None):
    """`path` in the one spelling the list keeps: no /System/Volumes/Data, no //, ~ for the home folder, NFC."""
    from hayfind import guard, locations
    p = guard._without_data_volume(locations._norm(config.expand(str(path), env)))
    parts = p.split("/")
    for home in _homes(env):
        n = home.count("/") + 1
        if guard.folded("/".join(parts[:n])) == guard.folded(home):
            return "/".join(["~"] + parts[n:])
    return p


def _fold(plain):
    from hayfind import guard
    return guard.folded(plain)


class _Names(object):
    """What the paths of one answer are called at a level. `rows` are the paths of the settings: those that have no
    number yet get one, in no order that tells anything."""

    def __init__(self, at_level, rows=(), env=None):
        self.level, self.env, self.told = at_level, env, set()
        self.known = {_fold(p): name for name, p in KNOWN}
        self.rows = list(dict.fromkeys(_plain(p, env) for p in rows))
        self.numbers = {}                                # a row, plain -> its number
        mine = [p for p in self.rows if _fold(p) not in self.known]
        with _locked(env):
            table = _read_table(env)
            was = json.dumps(table, sort_keys=True)
            random.SystemRandom().shuffle(mine)
            for p in mine:
                self.numbers[p] = _number(table, p, mine)
            for p, n in self.numbers.items():
                if table["folders"][n]["path"] != p:     # spelled another way: that could be a file beside the folder
                    table["folders"][n] = {"path": p, "looked": None}
            if json.dumps(table, sort_keys=True) != was:
                _write_table(table, env)
        looked = {p: table["folders"][n]["looked"] for p, n in self.numbers.items()}
        self.folders = set() if at_level == COUNTS else {p for p in looked if looked[p] == "folder"} | _holding(
            [p for p in looked if looked[p] is None], env)
        self.at = {_fold(p): p for p in reversed(self.rows)}

    def row(self, path):
        """The row of the settings, or the known folder, that `path` is, plain; None for any other."""
        p = _plain(path, self.env)
        if p in self.numbers or _fold(p) in self.known:
            return p
        return self.at.get(_fold(p))

    def label(self, path):
        """What `path` is called; None for a folder that has no name here. The first time in an answer, a number says
        that it stands for a name."""
        p = self.row(path) if path is not None else None
        if p is None:
            return None
        if _fold(p) in self.known:
            return self.known[_fold(p)]
        if self.by_name(p):
            return clean(p)
        short = "/".join([x for x in (self.inside(p),) if x] + ["F%d" % self.numbers[p]])
        if p in self.told:
            return short
        self.told.add(p)
        return NOT_SHARED % short

    def by_name(self, path):
        """Whether label() calls `path` by its name, so that nothing of it stays unsaid."""
        p = self.row(path)
        return p is not None and (_fold(p) in self.known or self.level == NAMES and p in self.folders)

    def inside(self, p):
        """The name of the known folder the row `p` lies in, None for the others."""
        return next((name for fold, name in self.known.items() if _fold(p).startswith(fold + "/")), None)

    def find(self, said):
        """path_of() with these names."""
        said = str(said).strip()
        fold = _fold(said.rstrip("/")) if said.startswith(("~", "/")) else None      # as written: no path is worked out
        for name, p in KNOWN:
            if said == name or fold == _fold(p):
                return config.expand(p, self.env)
        m, p = _TOKEN.match(said), None
        if m:
            p = next((p for p, n in self.numbers.items() if n == int(m.group(2)) and m.group(1) in (
                None, self.inside(p))), None)
        elif fold and self.level == NAMES:               # a name it was shown
            p = next((p for p in self.rows if clean(p) == said.rstrip("/")), None) or self.at.get(fold)
            p = p if p in self.folders else None
        return config.expand(p, self.env) if p is not None else None

    def order(self, path):
        """The four known folders first, then by number: the settings' own order would tell something."""
        p = self.row(path)
        if p is None:
            return 2, 0
        if _fold(p) in self.known:
            return 0, list(self.known).index(_fold(p))
        return 1, self.numbers[p]


def _holding(paths, env=None):
    """Those of `paths`, plain, below which the index holds a document. A document at the path itself proves nothing: a
    row can name a file. Compared letter by letter, since a volume can hold a file Work and a folder work."""
    from hayfind import overview
    out, db = {p for p in paths if p == "~"}, overview._index() if paths else None
    if db is None:
        return out
    try:
        r = overview.rules(config.load(), disk=False, db=db)
        for p in paths:
            for name in r.names_below(config.expand(p, env)):
                # "" is the folder the documents without a whole path lie in; "0" comes right after "/"
                a, b = ("file:%s/" % name, "file:%s0" % name) if name else ("file:0", "file;")
                if db.execute("SELECT 1 FROM documents WHERE source='file' AND doc_id > ? AND doc_id < ? LIMIT 1",
                              (a, b)).fetchone():
                    out.add(p)
    except sqlite3.Error:
        pass                                             # no proof: a number
    finally:
        db.close()
    return out


def _number(table, p, rows):
    """The number of the row `p`, a new one when it has none: by its spelling, else in another letter case or Unicode
    form, unless that one is a row of its own (a volume can hold Work and work)."""
    for n, x in table["folders"].items():
        if x["path"] == p:
            return n
    for n, x in table["folders"].items():
        if x["path"] is not None and x["path"] not in rows and _fold(x["path"]) == _fold(p):
            return n
    n = table["next"]
    table["next"], table["folders"][n] = n + 1, {"path": p, "looked": None}
    return n


def moved(old, new, env=None):
    """The folder at `old` is at `new` now, and what is below it moved along: they keep their numbers. A folder that
    was at `new` before is gone from there: its number is over."""
    a, b = _plain(old, env), _plain(new, env)
    if a == b:
        return
    with _locked(env):
        table = _read_table(env)
        go = {n: "/".join([b] + x["path"].split("/")[a.count("/") + 1:]) for n, x in table["folders"].items()
              if x["path"] is not None and (_fold(x["path"]) + "/").startswith(_fold(a) + "/")}
        there = {_fold(p) for p in go.values()}
        for n, x in table["folders"].items():
            if n in go:
                x["path"] = go[n]
            elif x["path"] is not None and _fold(x["path"]) in there:
                x["path"] = None
        _write_table(table, env)


def learn(env=None):
    """For the person in Terminal, never for an app: looks at each row of the settings whether it's a folder or a file,
    since at `names` a file's name must not go out. Nobody has looked: it stays a number."""
    names = _Names(COUNTS, _rows(), env=env)
    seen = {}
    for p, n in names.numbers.items():
        with contextlib.suppress(OSError, ValueError):
            mode = os.stat(config.expand(p, env)).st_mode
            seen[n] = {"path": p, "looked": "folder" if stat.S_ISDIR(mode) else "file"}
    with _locked(env):
        table = _read_table(env)
        new = {n: x for n, x in seen.items() if table["folders"].get(n, x) != x
               and table["folders"][n]["path"] == x["path"]}
        if new:
            table["folders"].update(new)
            _write_table(table, env)


def _rows(profile=None):
    from hayfind import overview
    prof = config.load() if profile is None else profile
    return [r.path for r in overview._rows(overview.rules(prof, disk=False).s) if r.index is not None]


_TOKEN = re.compile(r"(?:(Documents|Desktop|Downloads|iCloud Drive)/)?F([1-9][0-9]{0,8})\Z")


def path_of(said, env=None):
    """The path of the folder an app means by what it was shown: F3, Documents/F3, Documents, ~/Documents, or at `names`
    a folder's name. None for everything else: a whole path to Documents, and any other path at `counts`."""
    return _Names(level(), _rows(), env=env).find(said)

# ------------------------------------------------------------------ the kinds a fact can have


class _Take(object):
    """Reads a dict of facts by name and kind. What nobody asked for is noted in `left` by end()."""

    def __init__(self, data, left, at=""):
        self.data, self.left, self.at, self.seen = data if isinstance(data, dict) else {}, left, at, set()

    def get(self, name, kind, *more):
        """The fact `name` as `kind` makes it, None when it isn't there or isn't of that kind. A word that isn't among
        those it can be is a new one, and is noted."""
        self.seen.add(name)
        value = self.data.get(name)
        got = None if value is None else kind(value, *more)
        if got is None and value is not None and kind is _word:
            self.left.add(self.at + name)
        return got

    def never(self, *names):
        """Facts an app doesn't get, with the reason beside the call."""
        self.seen.update(names)

    def part(self, name):
        """The dict of facts below `name`."""
        self.seen.add(name)
        return _Take(self.data.get(name), self.left, self.at + name + ".")

    def parts(self, name):
        self.seen.add(name)
        got = self.data.get(name)
        return [_Take(x, self.left, self.at + name + ".") for x in got] if isinstance(got, (list, tuple)) else []

    def end(self, out):
        self.left.update(self.at + str(k) for k in self.data if k not in self.seen)
        return out


def _number_of(v):
    return v if type(v) in (int, float) else None


def _flag(v):
    return v if type(v) is bool else None


def _word(v, words):
    return v if isinstance(v, str) and v in words else None


def _like(v, pattern):
    return v if isinstance(v, str) and re.match(r"(?:%s)\Z" % pattern, v) else None


_TIME = r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?(?:[+-]\d\d:?\d\d|Z)"
_PRODUCT = r"(?:MacBook|MacBook Air|MacBook Pro|MacBook Neo|Mac|Mac mini|Mac Studio|Mac Pro|iMac|iMac Pro)"
_CHIP = r"Apple [AM]\d{1,2}(?: (?:Pro|Max|Ultra))?"
_VERSION = r"[0-9][0-9a-z.+-]{0,30}"
_ID = r"[A-Za-z0-9][A-Za-z0-9-]{0,63}"
_SCHEDULE = re.compile(r"(?:(?:Schedule|First index|Big jobs|New files|Quiet hours|Change the hours|Now) {2,}| {20})"
                       r"[A-Za-z0-9`'\",.:;()%=? -]+\Z")
# What says how long: figures and these words, nothing else.
_LONG = frozenset("about less more than a an half hour hours minute minutes second seconds day days week weeks and "
                  "or".split())
# What says when, besides the words of when.py.
_WHEN = _LONG | frozenset("at from to on in the next night tonight tomorrow now today once until after".split())
_CHARS = re.compile(r"[A-Za-z0-9`'\",.:;()%=? -]+\Z")


def _seconds(v):
    """Seconds since 1970, as the time the page writes."""
    return datetime.fromtimestamp(v).astimezone().isoformat(timespec="seconds") if type(v) is int and v > 0 else None


def _words(text):
    return re.findall(r"[^\W\d_]+(?:'[^\W\d_]+)*", text.lower())


@functools.lru_cache(maxsize=None)
def _texts_of(*names):
    """Every word when.py can write in its functions `names` and in what these use, read out of the functions
    themselves: a list of the words here would be old after the next change there."""
    from hayfind import when
    todo, seen, out = list(names), set(), set(_words(" ".join(config.POLICIES)))
    while todo:
        x = todo.pop()
        if isinstance(x, str) and x in vars(when) and x not in seen:
            seen.add(x)
            x = vars(when)[x]
            if getattr(x, "__module__", None) == when.__name__ and hasattr(x, "__code__"):
                codes = [x.__code__]
                while codes:
                    c = codes.pop()
                    codes += [k for k in c.co_consts if hasattr(k, "co_consts")]
                    out.update(w for s in _strings(c.co_consts) if s != x.__doc__ for w in _words(s))
                    todo += c.co_names
            else:
                out.update(w for s in _strings(x) for w in _words(s))
    return frozenset(out)


def _strings(x):
    if isinstance(x, dict):
        x = list(x.values())
    return [x] if isinstance(x, str) else [s for y in x for s in _strings(y)] if isinstance(
        x, (tuple, list, frozenset, set)) else []


def _made_of(v, known):
    """`v` when it is a text of figures and `known` words alone, so that no name is in it."""
    return v if isinstance(v, str) and _CHARS.match(v) and set(_words(v)) <= known else None


def _schedule_line(v):
    """A line of when.lines(): one of its labels, then its words."""
    return _made_of(v, _texts_of("lines")) if isinstance(v, str) and _SCHEDULE.match(v) else None


def _how_long(v):
    return _made_of(v, _LONG)


def _when_words(v):
    return _made_of(v, _WHEN | _texts_of("big_words", "new_words", "new_files"))


def _model(v):
    """A model hayfind knows, by the name texts give it; any other is one the person named."""
    from hayfind import tiers
    return v if v in {tiers.display_name(k) for k in tiers.models()} else A_MODEL


def _key(v):
    """A setting by its name in the documents: tools.<name>, never the name the person gave."""
    return (config.schema_entry(v)[0] if isinstance(v, str) else None) or A_SETTING


def _marker(v):
    return v if v == config.defaults()["exclude"]["marker_file"] else A_NAME


def _who(v):
    return "hayfind" if isinstance(v, str) and re.match(r"hayfind\b", v) else A_PROGRAM


def _value(v, key):
    """What a setting was set to: a word the schema lists, a figure, a switch or a time, for the settings an app may
    change; for any other only that it was."""
    if not isinstance(key, str) or not S.listed(key):
        return None
    if key == "order.first":                             # may hold a folder's name
        return None
    if type(v) in (bool, int, float):
        return v
    fld = config.schema_entry(key)[1]
    if key == "models.embedder":
        from hayfind import tiers
        return _model(tiers.display_name(v)) if isinstance(v, str) else None
    enum = getattr(fld, "enum", None) or ()
    return _word(v, enum) or _like(v, r"\d\d:\d\d-\d\d:\d\d")

# ------------------------------------------------------------------ the page


def overview_data():
    """The settings page's facts, without a question to the disk about the person's folders."""
    from hayfind import overview
    return overview.gather(disk=False)


def _names_for(data, at_level):
    """The _Names for facts that hold `folders` (overview.folders())."""
    return _Names(at_level, [f["path"] for f in data["folders"]])


def _folder(t, names):
    path = t.data["path"]
    f = {"path": t.get("path", names.label), "state": t.get("state", _word, _STATES),
         "count": t.get("count", _number_of), "not_downloaded": t.get("not_downloaded", _number_of),
         "scans": t.get("scans", _number_of), "in_archives": t.get("in_archives", _number_of),
         "why": t.get("why", _word, _WHYS), "marker": t.get("marker", _marker),
         "in": t.get("in", names.label)}
    if f["why"] == "marker" and f["in"] is None:
        f["in"] = ABOVE if t.data.get("in") else HERE_OR_ABOVE
    elif f["in"] is not None and names.row(t.data["in"]) == names.row(path):
        f["in"] = "it"
    if f["why"] == "other_row":                          # which one it is would say where a link leads: _UNTOLD
        f["in"] = None
    return t.end(f)


_STATES = ("indexed", "left_out", "waiting", "not_found", "refused")
_WHYS = ("gone", "away", "by_path", "marker", "denied", "cant_tell", "not_looked", "not_read_yet",
         "not_counted", "other_row", "own_folder", "file_row")
_CHANGES = ("new_list", "taken_off", "names_in", "added", "left_out", "name_out", "name_in", "setting", "old_form")
_CODES = ("paused", "off", "clash", "building", "indexing", "no_job", "quiet", "battery", "low_power", "hot", "memory",
          "away", "night", "never", "unknown", "soon", "up_to_date")


def _change(t, names):
    key = t.data.get("key")
    return t.end({"what": t.get("what", _word, _CHANGES),
                  "path": t.get("path", lambda p: names.label(p) or OTHER_FOLDER),
                  "name": t.get("name", lambda _n: A_PATTERN), "key": t.get("key", _key),
                  "value": t.get("value", _value, key)})


def _changed(t, name, names):
    return [c for c in (_change(x, names) for x in t.parts(name)) if c["what"]]


def _app(t):
    from hayfind.overview import APP_WORDS
    app = t.get("app", lambda v: _word(v, APP_WORDS))     # any other is a plug-in
    t.never("builtin", "name", "noun")                   # told by `app`: a plug-in's own words are the person's
    words = APP_WORDS[app] if app else (A_PLUGIN, "document")
    return t.end({"app": app or "plug-in", "name": words[0], "builtin": app is not None, "noun": words[1],
                  "state": t.get("state", _word, ("on", "off", "missing")) or "on",
                  "count": t.get("count", _number_of)})


def safe(data, names, left):
    """overview.gather()'s facts as an app gets them: a new object of the same form, for overview.lines(). `left`, a
    set, takes the names of the facts that have no kind here."""
    from hayfind import overview
    t = _Take(data, left)
    t.never("skips", "keys")                             # gather(advanced=True): every name and value of the profile
    soon = t.part("by_meaning")                          # may name a folder of order.first: an app gets none of it
    soon.never("texts", "to_do", "older")
    for x in soon.parts("ready"):
        x.never("what", "back_to")
        x.end(None)
    soon.end(None)
    t.never("answers")                                   # may be a model of the person's own
    mac, sched, access, found = (t.part(x) for x in ("mac", "schedule", "access", "names"))
    model, last = t.part("model"), t.part("last_change")
    out = {"version": t.get("version", _like, _VERSION) or "", "answers": None, "by_meaning": None,
           "mac": mac.end({"model": mac.get("model", _like, _PRODUCT) or "Mac", "chip": mac.get("chip", _like, _CHIP),
                           "memory_gb": mac.get("memory_gb", _number_of),
                           "free_disk_gb": mac.get("free_disk_gb", _number_of)}),
           "model": model.end({"name": model.get("name", _model), "peak_gib": model.get("peak_gib", _number_of),
                               "next": model.get("next", _model)}) if model.data else None}
    scans = t.part("scans")
    out["scans"] = scans.end({"answer": scans.get("answer", _word, config.SCANS)}) if scans.data else None
    now = sched.part("now")
    now.never("text")                                    # `lines` says it
    sched.seen.add("lines")
    lines = [_schedule_line(x) for x in sched.data.get("lines") or ()]
    if None in lines:
        left.add(sched.at + "lines")
    out["schedule"] = sched.end({
        "lines": [x for x in lines if x], "sleep": sched.get("sleep", _sleep),
        "now": now.end({"code": now.get("code", _word, _CODES), "text": None})}) if sched.data else None
    apps = [_app(x) for x in t.parts("apps")]
    out["apps"] = sorted(apps, key=lambda a: (0, "", 0) if a["builtin"] else (1, a["state"], -(a["count"] or 0)))
    out["folders"] = [_folder(x, names) for x in sorted(t.parts("folders"), key=lambda x: names.order(x.data["path"]))]
    out["patterns"] = [
        x.end({"pattern": x.get("pattern", lambda _p: A_PATTERN),
               "in": x.get("in", lambda p: names.label(p) or OTHER_FOLDER)}) for x in
        sorted(t.parts("patterns"), key=lambda x: names.order(x.data["in"]) if x.data.get("in") else (-1, 0))]
    out["not_downloaded"] = t.get("not_downloaded", _number_of)
    packed = t.part("archives")
    out["archives"] = packed.end({k: packed.get(k, f) for k, f in (("on", _flag), ("archives", _number_of), (
        "documents", _number_of))}) if packed.data else None
    out["names"] = found.end({"on": found.get("on", _flag), "count": found.get("count", _number_of) or 0}) \
        if found.data else None
    words = overview._default_words(_NewList)
    t.seen.add("default_skips")
    out["default_skips"] = [x for x in data.get("default_skips") or () if x in words]
    if len(out["default_skips"]) != len(data.get("default_skips") or ()):
        left.add("default_skips")
    out["access"] = access.end({"ok": access.get("ok", _flag), "at": access.get("at", _like, _TIME)}) \
        if access.data else None
    out["last_change"] = last.end({"at": last.get("at", _like, _TIME), "who": last.get("who", _who),
                                   "undo": last.get("undo", _flag), "changes": _changed(last, "changes", names)}) \
        if last.data else None
    for part in ("access", "last_change"):
        if out[part] and out[part]["at"] is None:
            out[part] = None
    return t.end(out)


class _NewList(object):
    rows = ()


def _sleep(v):
    """when.sleep_note(): one of its two texts, with a figure."""
    from hayfind import when
    minutes = re.search(r"\d+", v) if isinstance(v, str) else None
    text = when.SLEEPS % int(minutes.group()) if minutes else None
    return v if text is not None and v in (text, text + " " + when.LID) else None


def _render_overview(data, at_level, left):
    from hayfind import overview
    return "\n".join(overview.lines(safe(data, _names_for(data, at_level), left)))

# ------------------------------------------------------------------ the folders and their counts


def facts_data():
    """{"folders", "counts"}: the folders of the settings and the four known ones, with what the index holds of them,
    and what the job in the background counted (estimate.read_counts(); None: it hasn't run). Nothing's counted here."""
    from hayfind import overview
    db = overview._index()
    r = overview.rules(config.load(), disk=False, db=db)
    try:
        folders = overview.folders(r, db)
        have = {_fold(_plain(f["path"])) for f in folders}
        # one of the four that is no row of its own: what a folder above it says holds for it
        more = [_Place(config.expand(p)) for _name, p in KNOWN if _fold(p) not in have]
        counts = overview._counts(r, [x for x in overview._rows(r.s) if x.index is not None] + more, db)
        for i, x in enumerate(more, len(folders)):
            a = r.read(x.path, is_dir=True)
            state = ("waiting" if not a.known else "indexed" if a.yes else "left_out" if a.rule == "left_out" else None)
            folders.append({"path": x.path, "state": state,
                            "count": counts[i][0] or None if counts is not None and state == "indexed" else None,
                            "in_archives": counts[i][2] or None if counts is not None and state == "indexed" else None})
    finally:
        if db is not None:
            db.close()
    return {"folders": folders, "counts": _estimate().read_counts() if _estimate() else None}


class _Place(object):
    """A folder in the place of a row of the settings, for overview._counts()."""

    def __init__(self, path):
        self.path = path


def _estimate():
    """The module that counts. This function and _counted() are all that knows it."""
    try:
        from hayfind import estimate
    except ImportError:
        return None
    return estimate


# the names of the kinds; the numbers of those with the same name go together
_KINDS = (("md", "Markdown"), ("txt", "text"), ("html", "HTML"), ("webarchive", "HTML"), ("pdf", "PDF"),
          ("office", "Office"), ("pages", "Office"), ("sheet", "spreadsheets"), ("old_sheet", "spreadsheets"),
          ("numbers", "spreadsheets"), ("csv", "CSV"), ("slides", "presentations"), ("old_slides", "presentations"),
          ("keynote", "presentations"), ("eml", "mail"), ("emlx", "mail"), ("msg", "mail"), ("archive", "archives"))


def _counted(entry, left):
    """One folder of the job's file (None: it isn't in there): {counted, said, documents, files, not_downloaded, kinds,
    partly} and estimate.FOR_SUGGEST. Every number is None unless it was counted, and then `said` is None; else that is
    the sentence why not. `partly`: folders in it couldn't be looked into, and their files aren't in the numbers."""
    E = _estimate()
    t = _Take(entry or {}, left, "counts.")
    t.never("path", "skip", "names")                     # the caller knows which folder it is; the patterns are names
    t.never("ticked", "indexed", "link")                 # the settings say the first two; a link tells where things lie
    t.never("too_big")                                   # nothing says it yet
    state, only = t.get("state", _word, E.STATES if E else ()), t.get("only_person", _flag)
    kinds = t.part("kinds")
    out = {"counted": state == "counted", "said": None, "documents": t.get("documents", _number_of),
           "files": t.get("files", _number_of), "not_downloaded": t.get("not_downloaded", _number_of), "kinds": {}}
    for kind, _name in _KINDS:
        got = kinds.get(kind, lambda v: v[0] if isinstance(v, (list, tuple)) and v else None)
        if type(got) is int:
            out["kinds"][kind] = got
    kinds.end(None)
    unseen = [t.get(k, _number_of) for k in ("folders_not_downloaded", "folders_unread")]
    out["partly"] = any(unseen) if None not in unseen else None
    out.update((k, t.get(k, _flag if k == "repository" else _number_of)) for k in (E.FOR_SUGGEST if E else ()))
    if not out["counted"] or out["documents"] is None:
        state = "not_yet" if entry is None else "cant_tell" if state in (None, "counted") else state
        out.update(dict.fromkeys(set(out) - {"kinds"}), counted=False, kinds={},
                   said=E.said({"state": state, "only_person": only}) if E else NOT_YET)
    return t.end(out)


def _safe_folders(data, names, left):
    counts = {}
    t = _Take(data, left)
    job = t.part("counts")
    job.never("version", "total", "started_by")
    for x in (job.data.get("folders") or ()) if isinstance(job.data.get("folders"), list) else ():
        row = names.row(x["path"]) if isinstance(x, dict) and isinstance(x.get("path"), str) else None
        if row is not None:                              # a folder that is in no setting isn't told at all
            counts[_fold(row)] = x
    job.seen.add("folders")
    at = job.end(job.get("at", _seconds))
    folders = []
    for x in sorted(t.parts("folders"), key=lambda x: names.order(x.data["path"])):
        path = x.data["path"]
        f = _folder(x, names)
        folders.append({"folder": f["path"], "state": f["state"], "in_index": f["count"], "in_archives": f["in_archives"],
                        "counted": _counted(counts.get(_fold(names.row(path))), left)})
    return t.end({"at": at, "folders": folders})


def folder_facts(at_level=None):
    """{"at", "folders": [{folder, state, in_index, counted}]} as an app may have it: `folder` what it's called at the
    level, `state` as overview's or None when it's in no setting, `counted` _counted()'s. No path is in there."""
    data = facts_data()
    return _safe_folders(data, _names_for(data, at_level or level()), set())


_IN_SETTINGS = {None: "not in your settings", "indexed": "indexed", "left_out": "left out", "waiting": "waiting",
                "not_found": "not found", "refused": "not indexed"}


def _n(n, noun):
    return "%d %s%s" % (n, noun, "" if n == 1 else "s")


def _also(c):
    """What the suggestions go by (hayfind.suggest), so that no suggestion tells an app anything new."""
    out = [_n(c["dmg"] + c["pkg"], "installer")] if c.get("dmg") or c.get("pkg") else []
    out += [_n(c["photos"], "photo")] if c.get("photos") else []
    out += [_n(c["code"], "source code file")] if c.get("code") else []
    out += ["a git repository"] if c.get("repository") else []
    if c.get("repositories"):
        out.append("%d git %s in it, with %s" % (c["repositories"], "repository" if c["repositories"] == 1 else
                                                 "repositories", _n(c["in_repositories"] or 0, "document")))
    return out + (["some folders in it couldn't be counted"] if c["partly"] else [])


def _kinds_said(kinds):
    """"3 text, 2 spreadsheets" for {kind: number}."""
    named = collections.OrderedDict()
    for k, name in _KINDS:
        named[name] = named.get(name, 0) + (kinds.get(k) or 0)
    return ", ".join("%d %s" % (n, name[:-1] if n == 1 and name.endswith("s") else name) for name, n in named.items() if n)


def _render_facts(data, at_level, left):
    from hayfind import overview
    got = _safe_folders(data, _names_for(data, at_level), left)
    out = ["Files counted %s" % overview._when(got["at"])] if got["at"] else []
    for f in got["folders"]:
        c = f["counted"]
        said = [_IN_SETTINGS[f["state"]]]
        if f["in_index"] is not None:
            said.append("%s%s in the index" % (_n(f["in_index"], "document"), " and " + overview.in_archives(
                f["in_archives"]) if f["in_archives"] else ""))
        if c["counted"]:
            kinds = _kinds_said(c["kinds"])
            said.append("%s hayfind can read%s%s%s" % (
                _n(c["documents"], "document"), " (%s)" % kinds if kinds else "",
                ", of %s" % _n(c["files"], "file") if c["files"] is not None else "",
                ", %d not downloaded" % c["not_downloaded"] if c["not_downloaded"] else ""))
            said += _also(c)
        elif f["in_index"] is None:                      # else the index's own number stands for it
            said.append(c["said"])
        out.append("%s: %s" % (f["folder"], "; ".join(said)))
    return "\n".join(out)

# ------------------------------------------------------------------ one place: why


def why_data(said):
    """What the rules say of the folder an app names by `said`: {said, path, answer, rule, row, other, place, rows}.
    Asked of the settings and of what the last index run found, never of the disk. `path` is None for what the app
    wasn't shown: about that nothing is said, at `names` neither, since the answer for a file would tell which are in
    the settings and which name patterns there are."""
    from hayfind import overview
    prof = config.load()
    out = {"said": said, "path": path_of(said), "answer": None, "rule": None, "row": None, "other": None,
           "place": None, "rows": _rows(prof)}
    path = out["path"]
    if path is None:
        return out
    db = overview._index()
    try:
        a = overview.rules(prof, disk=False, db=db).read(path, is_dir=True)
        found = overview.last_run(db)
    finally:
        if db is not None:
            db.close()
    answer, rule = {True: "indexed", False: "not_indexed"}.get(a.yes if a.known else None, "cant_tell"), a.rule
    if answer == "indexed" and a.row is not None:        # what the path alone doesn't say, as overview.folders() has it
        state, why = found.get(a.row.path, (None, None))
        if state in ("refused", "left_out"):
            answer, rule = "not_indexed", why
    out.update(answer=answer, rule=rule, place=a.folder, row=a.row.path if a.row is not None else None,
               other=a.other.path if a.other is not None else None)
    return out


_WHY = {
    "left_out": "%(row)s is left out.", "indexed": "%(row)s is indexed.",
    "indexed, other": "%(row)s is indexed, and it's closer to this folder than %(other)s, which is left out.",
    "denied": "hayfind never reads this folder, and no setting changes that.",
    "no_row": "It isn't in a folder you index.",
    "own_folder": "It's in hayfind's own folder, which hayfind never reads."}
# The other rules locations.Rules decides by: an app is told that Terminal says more.
_NOT_TOLD = ("marker", "default_skip", "hidden", "tool_folder", "dir_name", "pattern", "link_folder", "link_outside",
             "link_target", "link_gone", "cant_tell", "file_row", "archives_off")


def _render_why(data, at_level, left):
    names = _Names(at_level, data["rows"])
    t = _Take(data, left)
    t.never("rows", "place")
    this = names.label(data["path"]) if data["path"] is not None and names.find(data["said"]) is not None else None
    if this is None:
        return NOT_SHOWN
    answer = t.get("answer", _word, ("indexed", "not_indexed", "cant_tell"))
    rule = t.get("rule", _word, tuple(_WHY) + _NOT_TOLD)
    f = {"row": t.get("row", names.label), "other": t.get("other", names.label)}
    t.never("said", "path")
    t.end(None)
    first = "%s: %s" % (this, {"indexed": "indexed.", "not_indexed": "not indexed."}.get(answer, "can't tell now."))
    above = (data["path"].rstrip("/") + "/").casefold()
    if rule in _NOT_TOLD or rule in ("indexed", "left_out") and (f["row"] is None or any(
            x and not above.startswith(x.rstrip("/").casefold() + "/") for x in (data["row"], data["other"]))):
        rule = None                                      # a row that isn't above it says where a link leads: _UNTOLD
    if rule == "indexed" and f["other"]:
        rule = "indexed, other"
    return first + " " + (_WHY[rule] % f if rule else SAYS_MORE)

# ------------------------------------------------------------------ a plan

# What a plan can say, a line each: {what: (the words before the numbers, the words with them)}. The arguments and their
# kinds are in _plan_line(). RP, RM and G2 hand in {"what": ..., the arguments}. The words are Terminal's (plan.words).
PLAN = {
    "leaves_out": ("Leaves out {path}: ", "{n} documents can't be found any more once this is applied. The files "
                   "themselves stay where they are."),
    "only_here": ("", "{n} of them exist only in hayfind and can't be brought back."),
    "conversations": ("", "{n} conversations held in this folder stay. To leave those out, switch the app off or leave "
                      "out its own folder."),
    "indexes": ("Indexes {path}: ", "about {n} documents, about {time} of work, {when}."),
    "needs_access": ("Indexes {path}: ", "it needs Full Disk Access, so it waits until the index job has it."),
    "not_counted": ("Indexes {path}: ", "not counted, macOS didn't allow it."),
    "brings_back": ("Brings back {path}, inside {outer}, which stays left out: ", "about {n} documents."),
    "reads_again": ("Reads {path} again: ", "about {n} documents. You had left it out, and it's inside {outer}."),
    "leaves_names": ("Leaves out files and folders named {pattern}, in every folder: ", "{n} documents can't be found "
                     "any more once this is applied."),
    "reads_names": ("Reads files and folders named {pattern} in {path} again: ", "about {n} documents. You had left them "
                    "out by name."),
    "archives_on": ("", "Looks into the archives in your folders. The documents inside them become searchable too; "
                    "hayfind hasn't counted those."),
    "archives_off": ("Stops looking into archives: ", "{n} archives can't be found any more once this is applied. "
                     "Nothing on your disk changes."),                       # plan.words has the numbers
    "archives_shut": ("", "Stops looking into archives."),
    "archives_kept": ("", "You had switched off looking into archives, and hayfind had kept {n} archives. They go with "
                      "this change."),                       # plan.words has the numbers
    "holds_archives": ("", "It holds {archives} archives. The documents inside them become searchable too; hayfind hasn't "
                       "counted those."),
    "chats_off": ("", "Switches off Claude Code chats: searches stop finding {n} conversations, and {pages} web pages "
                  "only they link to, once this is applied. hayfind keeps them, and they're back when you switch it on "
                  "again."),
    "moved_stays": ("{old} is now {path}: ", "its {n} documents stay in the index as they are."),
    "moved_again": ("{old} is now {path}: ", "hayfind reads its {n} documents again. Your marks and what you told it "
                    "to forget move along."),
    "by_hand": ("{path} left your list by hand earlier, and hayfind had kept ", "its {n} documents. They go with this "
                "change."),
    "schedule": ("", "{text}"),
    "model": ("", "Changes the model to {model}: {download} GB to download, then a new first index, about {time} of "
              "work. Search uses the old one until the new one is ready."),
    "undoes": ("", "This takes back the change of {date}: {changes}."),
    "lost": ("", "{n} documents can't be brought back: they existed only in hayfind."),
    "undoes_hand": ("", "It also takes back what you changed in the profile by hand on {date}: {changes}."),
    "leads_to": ("", "{path} leads to {target}."),
    "reads_back": ("Reads {path} again: ", "about {n} documents."),
    "leaves_names_in": ("Leaves out files and folders named {pattern}, in {path}: ", "{n} documents can't be found any "
                        "more once this is applied."),
    "reads_names_all": ("", "Reads files and folders named {pattern} in every folder again. You had left them out "
                        "by name."),
    "stays_in": ("", "{path} is inside it and stays indexed, because it has a row of its own."),
    "own_row": ("", "{path} is indexed already, and gets a row of its own."),
    "own_row_gone": ("", "{path} loses its own row and stays indexed with the folder it's in."),
    "off_list": ("", "{path} goes off your list and stays left out with the folder it's in."),
    "cannot_tell_after": ("", "{path} goes off your list. Whether it's indexed after that, hayfind can't say here: no "
                          "index run has looked at every folder of your list yet."),
    "later": ("", "hayfind can't look at {path} now. What it holds from there stays for now, and goes once the folder "
              "can be opened."),
    "goes_too": ("", "{n} documents in {path} can't be found any more either."),
    "earlier_rule": ("", "{n} documents in {path} were left out already, and hayfind had kept them. They go with this "
                     "change."),
    "second_entries": ("", "{path} was in the index twice: {n} second entries go, each file stays once."),
    "setting": ("", "Sets {key} to {value}."),
    "app": ("", "Switches {value} {key}."),
    "model_none": ("", "Switches search by meaning off: hayfind then finds exact words only."),
    "reads_folders": ("", "Reads folders named {pattern} again, wherever they are in your folders."),
    "reads_marked": ("", "Reads folders again that have a file named {pattern} in them."),
    "old_form": ("", "Your folder list goes back to its old form. What only the new list leaves out is read again."),
    "cannot_tell_before": ("", "hayfind couldn't look at {n} documents of these just now, so it can't say whether they "
                           "were left out before."),
    "pages_too": ("", "{n} web pages only these conversations link to go too."),
    "chats_stay": ("", "{n} conversations stay although the folder is left out: hayfind has the only copy."),
    "held": ("", "{n} of all these are left out only by a marker file or a link that changed. When that's many at "
             "once, hayfind keeps them for now."),
    "unsure": ("", "hayfind can't look at the place of {n} documents now. They stay, and what is left out goes once it "
               "can."),
    "cannot_count": ("", "The index can't be read now, so hayfind can't say how many documents go, or how many of them "
                     "exist only there."),
    "new_list": ("", "This is the first change to your folders since the upgrade. hayfind puts your folders and what you "
                 "leave out into one list. That list does some things differently."),
    "new_list_leaves_out": ("", "{path}: {n} documents can't be found any more once this is applied, {rule}."),
    "held_until_now": ("", "{path}: {n} documents can't be found any more once this is applied. You had left it out "
                       "before, and hayfind had kept them to be safe."),
    "inside_stays_out": ("", "You index {path}, which is inside {outer}, a folder you leave out. It wasn't indexed "
                         "until now, and that stays so."),
    "no_count": ("", "{state}."),
    "closed_by": ("", "Until now it was left out by {outer}."),
    "app_asks": ("", "Deleting them from the index is a separate question, asked right after."),
    "stays_out": ("", "{old} is now {path}: it stays left out."),
    "not_there": ("", "{n} of them aren't in {path}: they go like any file you delete. When that's many at once, hayfind "
                  "keeps them until you allow it."),
    "cannot_look": ("", "hayfind can't look at {n} of them now. They stay until it can."),
    "drive_gone": ("", "{path} was a drive, and it isn't there now. If it's only not connected, connect it first and "
                       "see whether it still has that name."),
    "place_gone": ("", "The folder {path}, where {old} was, isn't there now. If it's on a drive that isn't connected, "
                   "connect it first and see whether {old} is still there."),
    "forgotten_go": ("", "{n} documents in {path} can't be found any more: you had told hayfind to forget them."),
    "order_moved": ("", "The order you chose for the first index names {path} from now on."),
}
# The words with the numbers, of a line that is about one, where more than the noun (_one) is another.
PLAN_ONE = {
    "conversations": "{n} conversations held in this folder stays. To leave those out, switch the app off or leave out "
                     "its own folder.",
    "moved_stays": "its {n} documents stays in the index as it is.",
    "by_hand": "its {n} documents. It goes with this change.",
    "lost": "{n} documents can't be brought back: it existed only in hayfind.",
    "earlier_rule": "{n} documents in {path} was left out already, and hayfind had kept it. It goes with this change.",
    "held_until_now": "{path}: {n} documents can't be found any more once this is applied. You had left it out before, "
                      "and hayfind had kept it to be safe.",
    "pages_too": "{n} web pages only these conversations link to goes too.",
    "chats_stay": "{n} conversations stays although the folder is left out: hayfind has the only copy.",
    "held": "{n} of all these is left out only by a marker file or a link that changed. When that's many at once, hayfind "
            "keeps them for now.",
    "unsure": "hayfind can't look at the place of {n} documents now. It stays, and what is left out goes once it can.",
}
# Left out on purpose. `leads_to`: where a link leads is nobody's but the person's. `no_count`: what the disk said of
# the folder just now, and the line before it says already that Terminal counts. `closed_by`: why a folder was left out
# until now can be a name pattern, and for a folder that isn't in the settings it tells how they cover it.
# `reads_folders`, `reads_marked`: a folder's name, or a marker file's, that is the person's own. The others are lines
# of `apps off` and `locations move`, which no app can prepare.
_UNTOLD = ("leads_to", "no_count", "closed_by", "reads_folders", "reads_marked", "app_asks", "stays_out", "not_there",
           "cannot_look", "place_gone", "drive_gone", "forgotten_go", "order_moved")
_FOLLOWS = ("conversations", "lost", "holds_archives")     # about the line before: its numbers, when that one could say
                                                            # its own
_TOTALS = ("only_here", "pages_too", "chats_stay", "held", "unsure", "cannot_tell_before")    # about all lines so far
_FOLDERS = ("path", "outer", "old")
_ARGS = _FOLDERS + ("said", "n", "pages", "time", "when", "date", "model", "download", "text", "pattern", "changes",
                    "by_text", "target", "key", "value", "rule", "kind", "file", "state", "only_person", "fetch",
                    "archives", "in_archives", "names")
_RULES = {"default": "left out by default from now on", "hidden": "left out by default from now on",
          "tool_folder": "left out by default from now on"}
_GROUPS = ("apps, in every folder", "photo and music libraries")                             # plan.BUNDLES
_SWITCHES = {"sources.claude_transcripts": "convo", "sources.apple_notes": "note",
             "sources.apple_reminders": "reminder"}
# What an app can ask for about a folder: {"what": one of these, "said": the word it used for the folder}, one for each
# step of its request, in the plan's `asked`. Once it named a folder it wasn't shown, or a name pattern, it gets these
# lines in the place of the plan's own, without a figure: which lines a plan has, and what is in them, would tell
# whether the guess is right. A plan without `asked` isn't told at all.
# {"what": "switch", "key", "on"} is a step that switches an app, or finding files by name, on or off.
# A step about order.first is {"what": "first", "said": [its word for each entry]}; without `said` it gets FIRST. That
# line always stands in the place of the plan's own, which is there only when the value changes.
ASKED = {
    "indexes": "Indexes {path}: ", "leaves_out": "Leaves out {path}: ",
    # The two below: both can open what was closed, and whether they do, this app can't be told.
    "off_list": "Takes {path} off your list, so what you left out there may be read again: ",
    "names": "Changes which names are left out in {path}, so files you left out by name may be read again: ",
}
# In the place of a line that says what comes first in the person's own order.first.
FIRST = "Changes what search by meaning gets ready first."
_CHANGE_LINE = re.compile(r"[A-Za-z0-9',.: -]+\Z")


def _plan_words(v):
    """A line of when.changes()."""
    heads = ("Turns indexing back on.", "Switches indexing off: ", "Big jobs: ", "New files: ", "The night hours: ",
             "On battery: ", "Quiet hours: ")
    return _made_of(v, _texts_of("changes")) if isinstance(v, str) and v.startswith(heads) and _CHANGE_LINE.match(
        v) else None


def _one(text):
    text = re.sub(r"\b1 (document|conversation|web page|archive)s\b", r"1 \1", text)
    text = text.replace("holds 1 archive. The documents inside them", "holds 1 archive. The documents inside it")
    return text.replace("1 second entries go,", "1 second entry goes,").replace("1 of them exist ", "1 of them exists ")


def _day(v):
    from hayfind import overview
    return overview._day(v) if _like(v, _TIME) else None


class _Real(object):
    """The person's own names, in _Names' place, as the plan in Terminal writes them. With `quote` each one that can be
    anybody's words stands in quotation marks, as on the page of a plan an app prepared."""
    level = None

    def __init__(self, quote=False):
        self.quote = quote

    def label(self, path):
        from hayfind import plan
        return plan.shown(path, self.quote)

    row = label


def _first(said):
    """What an app asked for as order.first, in its own words and no others: whether a folder it names is there, is
    indexed or is one it was shown, and whether this changes anything, it can't tell from it."""
    from hayfind import order
    return order.comes([x if x in order.WORDS else "" for x in said], names=[as_written(x) for x in said])


def _asks(t, names, left):
    """(what the app asked for, a line each, whether it named something it wasn't shown, the lines among them about
    order.first). `names` finds what it was shown by the word alone."""
    if not isinstance(t.data.get("asked"), (list, tuple)):
        left.add("asked")
        return [], True, []
    lines, guess, first = [], False, []
    for x in t.parts("asked"):
        if x.data.get("what") == "first":
            x.never("what")
            said = x.get("said", lambda v: v if isinstance(v, list) and all(isinstance(s, str) for s in v) else None)
            x.end(None)
            first.append(FIRST if said is None else _first(said))
            lines.append(first[-1])
            continue
        if x.data.get("what") == "switch":
            x.never("what")
            app = _SWITCHES.get(x.data.get("key"))
            x.never("key")
            on = x.get("on", _flag)
            x.end(None)
            name = _app_words(app) if app else "finding files by name"
            lines.append("Switches %s %s." % (name, "on" if on else "off"))
            continue
        what, said = x.get("what", _word, ASKED), x.get("said", str)
        x.end(None)
        if what is None or said is None:
            left.add("asked.said" if what else "asked.what")
            guess = True
            continue
        path = names.find(said)
        # a pattern it writes may be there already, and the plan would show that by saying nothing of it
        guess = guess or path is None or what == "names"
        lines.append((ASKED[what] + TERMINAL).format(path=as_written(said) if path is None else names.label(path)))
    return lines, guess, first


def _app_words(app):
    from hayfind import overview
    return overview.APP_WORDS[app][0]


def _model_name(v):
    """A model by its name in texts or by its key."""
    from hayfind import tiers
    return _model(tiers.display_name(v) if v in tiers.models() else v)


def _switch(v):
    return "on" if v is True else "off" if v is False else v


def _plan_line(t, names):
    """(the line or None when it has nothing to say, whether it says everything) of one line of a plan."""
    from hayfind import overview
    real = names.level is None
    what = t.get("what", _word, PLAN)
    d = t.data
    t.never(*_ARGS)
    t.end(None)
    if what is None or what in _UNTOLD and not real:
        return None, False
    if what == "setting" and d.get("key") == "order.first":
        from hayfind import plan
        return (plan.words(dict(d, value=d.get("value")), names.quote), True) if real else (FIRST, False)
    f = {"n": t.get("n", _number_of), "archives": t.get("archives", _number_of), "pages": t.get("pages", _number_of),
         "time": t.get("time", _how_long), "when": t.get("when", _when_words), "date": t.get("date", _day),
         "model": t.get("model", _model_name), "download": t.get("download", _number_of),
         "text": t.get("text", _plan_words), "pattern": A_PATTERN if "pattern" in d else None,
         "rule": _RULES.get(d.get("rule"), "left out by the new rules"), "key": t.get("key", _key)}
    f["value"] = _switch(t.get("value", _value, d.get("key")))
    if what == "setting" and d.get("key") == "names.search" and f["value"] in ("on", "off"):
        return "Switches finding files by name %s." % f["value"], True
    if what == "setting" and "value" in d and (f["value"] is not None or d["value"] is None):
        from hayfind import when
        text = when.setting(f["key"], f["value"])
        if text:
            return text, True
    if real:
        from hayfind import plan
        f.update({k: t.get(k, plan._name, names.quote) for k in ("model", "pattern")}, key=t.get("key", plan._t),
                 target=t.get("target", plan.shown, names.quote))
        f["value"] = plan._t(_switch(d.get("value")))
        f["changes"] = plan.said_changes(d.get("changes") or (), quote=names.quote)
        if what == "no_count":
            from hayfind import estimate
            said = estimate.said(d) or "not counted"
            f["state"] = "  " + said[0].upper() + said[1:]
    else:
        f["changes"] = overview.changes_words(_changed(t, "changes", names))
    if what == "app":
        app = _SWITCHES.get(d.get("key"))
        f["key"] = _app_words(app) if app else None
        if "value" in d and d["value"] is None:
            f["value"] = "to its default"
    head, tail = PLAN[what]
    full = True
    for k in _FOLDERS:
        path = t.get(k, str)
        if path is not None:
            f[k] = names.label(path)
            if f[k] is None:
                f[k], full = OTHER_FOLDER, False
    if t.get("file", _flag) and not real:                # a file's name, whatever the settings hold
        return None, False
    if "kind" in d:                                      # a group of folders in the place of one
        f["path"] = t.get("kind", _word, _GROUPS)
    if not full and (OTHER_FOLDER in (f.get("path"), f.get("old")) or not head):
        return None, False                               # a folder this app hasn't been shown
    if any(f.get(k) in (None, "") for k in re.findall(r"{(\w+)}", head)):
        return None, False
    if not real and what in ("leaves_names", "leaves_names_in", "reads_names"):
        return (head + TERMINAL).format(**f), False      # what hayfind left out by a name is a name of the person's
    if what == "closed_by" and f["pattern"]:
        f["outer"] = f["pattern"]
    inside, by_name = t.get("in_archives", _number_of), t.get("names", _flag)
    if what in ("archives_off", "archives_kept") and (f["n"] or inside):
        from hayfind import plan
        return plan.words({"what": what, "n": f["n"] or 0, "in_archives": inside, "names": by_name}), full
    if (f["n"] or 0) + (inside or 0) == 1:
        tail = PLAN_ONE.get(what, tail)
    if inside:                                           # an archive is one document, the files in it are told apart
        from hayfind import plan
        tail = tail.replace("{n} documents", plan.docs_words(f["n"] or 0, inside))
    if t.get("fetch", _flag) and d.get("download") is None:
        tail = tail.replace("{download} GB to download, ", "a download, hayfind doesn't know how big, ")
    for k, words in (("pages", ", and {pages} web pages only they link to,"), ("download", "{download} GB to download, "
                     "then "), ("time", ", about {time} of work"), ("when", ", {when}")):
        if d.get(k) is None or k == "pages" and not d[k]:                # nobody said it, so the line goes without
            tail = tail.replace(words, "")
    needs = re.findall(r"{(\w+)}", tail)
    if any(f.get(k) in (None, "") for k in needs):
        return ((head + TERMINAL).format(**f) if head else None), False
    if f["n"] == 0 and "n" in needs:                     # a line that would say 0 isn't there, but what is asked is
        return (head.format(**f).rstrip(": ") + "." if head and what != "by_hand" else None), full
    return _one((head + tail).format(**f)), full and (real or what != "reads_names_all")


def _plan_lines(data, names, left):
    t = _Take(data, left)
    t.never("id", "rows")
    lines, full, hidden, there, indent, unsure = [], True, False, False, "", False
    before = len(left)
    asked, guess, first = [], False, []
    if names.level is not None:
        asked, guess, first = _asks(t, names, left)
        full = FIRST not in first
        guess = guess or any(x.data.get("said") is not None for x in t.parts("lines") if names.find(
            x.data.get("said")) is None)                 # nobody has to put it there, and what is there counts
    t.seen.add("asked")
    for x in t.parts("lines"):
        what = x.data.get("what")
        if guess and what != "schedule":                 # every other line could change with whether the guess is right
            continue
        if first and what == "setting" and x.data.get("key") == "order.first":
            continue                                     # it's there only when the value is another one than before
        text, whole = _plan_line(x, names)
        if _word(what, PLAN) and PLAN[what][0]:
            hidden, there = not whole, text is not None
        elif names.level is not None and (hidden and what in _FOLLOWS or not full and what in _TOTALS
                                          or not there and what == "stays_in"):
            text, whole = None, False                    # it would say something of a line that isn't told
        if text:
            lines.append(indent + text)
        if what == "undoes":
            indent = "  "
        full = full and whole
        # no run has looked where each folder of the list leads: the page in Terminal does, and may say otherwise
        unsure = unsure or names.level is not None and (what == "cannot_tell_after" or bool(x.data.get("by_text")))
    t.end(None)
    full = full and not unsure
    return ((asked if guess else first) + lines), full and not guess and len(left) == before


def _render_plan(data, at_level, left):
    """`data`: {"id", "rows": the folders of the settings now, "asked", "lines"}."""
    lines, full = _plan_lines(data, _Names(at_level, data["rows"]), left)
    last = (SEE_PLAN if full else SEE_ALL).format(id=_like(data["id"], _ID) or "ID")
    return "\n".join(lines + [last])


def for_person(plan):
    """The lines of a plan with every name, for Terminal or the person's own window. Never for an app."""
    return _plan_lines(plan, _Real(), set())[0]


def for_question(plan):
    """(for_person()'s lines with the names in quotation marks, whether they say everything the plan does)."""
    return _plan_lines(plan, _Real(True), set())


def all_by_name(plan, env=None):
    """Whether the lines of a plan hold no name but those of folders that an app at `names` is shown by their name: a
    file's or a name pattern stays with the person, also where the app wrote it, since the figures beside it say what's
    there."""
    names = _Names(NAMES, plan["rows"], env)
    return all("pattern" not in x and not x.get("file") and all(
        names.by_name(x[k]) for k in _FOLDERS + ("target",) if x.get(k) is not None) for x in plan["lines"])

# ------------------------------------------------------------------ the models, sentences, and what goes wrong


def _render_models(data, _level, left):
    """fit.report()."""
    from hayfind import fit, tiers
    t = _Take(data, left)
    t.never("default", "when")
    total, free = t.get("total_gib", _number_of), t.get("free_gib", _number_of)
    out = [fit.TEXT_NO_MEMORY if total is None else fit.TEXT_MAC % fit.gb(total) + (
        fit.TEXT_FREE % fit.gb(free) if free is not None else "") + "."]
    if t.get("exact_only", _flag):
        out.append(fit.TEXT_EXACT)
    said = []
    for x in t.parts("models"):
        mine = x.data.get("model") in tiers.models()
        x.never("model", "why", "peak_gib", "total_gib", "free_gib")     # `name` is the model, `say` holds the figures
        name, verdict = x.get("name", _model), x.get("verdict", _word, (fit.FITS, fit.TIGHT, fit.WONT_RUN))
        floor, role = x.get("floor_gib", _number_of), x.get("role", _word, fit.TEXT_ROLES)
        cells = [verdict or fit.NOT_MEASURED] + ([fit.TEXT_NEEDS % fit.gb(floor)] if floor is not None else [])
        out.append("  %s: %s%s" % (name if mine else A_MODEL, ", ".join(cells),
                                   " (%s)" % fit.TEXT_ROLES[role] if role else ""))
        x.seen.add("say")
        said += [s for s in x.data.get("say") or () if mine and isinstance(s, str)]      # made of figures and `name`
        x.end(None)
    t.end(None)
    return "\n".join(out + said)


PLAN_KEPT = "Nothing has changed. The plan is kept until {until}: `hayfind config apply {id}` in Terminal."
_PLAN_KEPT = {"id": lambda v: _like(v, _ID) or "ID", "until": lambda v: _until(v) or "tomorrow"}
TAKE_BACK = "`hayfind config undo` in Terminal shows how to take it back."


def _until(v):
    from hayfind import overview
    return overview._when(v) if _like(v, _TIME) else None


# Whole sentences for the tools that say nothing about folders: {name: (the text, {argument: its kind})}. A unit that
# needs another one adds it here.
SAYS = {
    "cant_change": ("This server can't change `{key}`. It changes folders, the three built-in apps, the schedule, the "
                    "model, what search by meaning gets ready first and whether files are found by name. To change "
                    "`{key}`, the user runs this in Terminal: hayfind config set {key}=VALUE", {"key": _key}),
    "plan_changes": ("Nothing was prepared: this plan also changes `{key}`, which this server can't. Make the plan "
                     "again without it.", {"key": _key}),
    "undo_touches": ("The last change also touched `{key}`, so it can't be taken back from here. The user can run "
                     "`hayfind config undo` in Terminal.", {"key": _key}),
    "apply": (SEE_PLAN, {"id": lambda v: _like(v, _ID) or "ID"}),
    "see_all": (SEE_ALL, {"id": lambda v: _like(v, _ID) or "ID"}),
    "answer_no": ("Not applied: the answer was no. " + PLAN_KEPT, _PLAN_KEPT),
    "answer_none": ("Not applied: no answer in {seconds} s. " + PLAN_KEPT, dict(_PLAN_KEPT, seconds=_number_of)),
    "answer_unclear": ("Not applied: this app didn't show the question, or gave no clear answer. " + PLAN_KEPT,
                       _PLAN_KEPT),
    "applied": ("Done: hayfind's settings have changed. " + TAKE_BACK, {}),
    "applied_goes_later": ("Done: hayfind's settings have changed. Not everything that is left out now is taken "
                           "out of the index yet, so a search may still find it. " + TAKE_BACK, {}),
    "not_applied": ("Not applied: the answer was yes, but by then something this plan is about had changed, or another "
                    "program was changing the settings. hayfind changed nothing. Prepare the change again if it's "
                    "still wanted.", {}),
    # All below: for the setup server (cmd_mcp_setup.py). None says what is in the settings.
    "bad_request": ("hayfind can't read that request, so nothing was prepared. The tool's description says what goes "
                    "in.", {}),
    "too_many": ("This plan has more than {most} steps that can let hayfind read more, such as a folder to index or "
                 "one to take off the list. A plan can have {most} of them, so nothing was prepared. Make smaller "
                 "plans, and have the user apply each before you prepare the next.", {"most": _number_of}),
    "too_many_plans": ("Apps have prepared {most} plans that nobody has applied yet, and hayfind keeps no more, so "
                       "nothing was prepared. A plan goes after a day. The user can change everything with `hayfind "
                       "config` in Terminal.", {"most": _number_of}),
    "bad_folder": ("hayfind can't tell which folder that is. Write it the way hayfind showed it to you, such as F3 or "
                   "Documents, or as a whole path, such as ~/Letters.", {}),
    "folder_twice": ("The same folder stands in that request twice, so nothing was prepared.", {}),
    "bad_row": ("hayfind can't use one of the folders or names in that request, so nothing was prepared.", {}),
    "bad_value": ("hayfind can't use that value for `{key}`, so nothing was prepared. setup_describe says what it "
                  "takes.", {"key": _key}),
    "no_setting": ("This server has no setting by that name, so nothing was prepared. setup_describe lists those it "
                   "has. Folders go in `folders` and `off_list`.", {}),
    "both": ("hayfind's indexing is switched off. To switch it on again, the plan has to set both schedule.big and "
             "schedule.new.", {}),
    "no_model": ("This Mac can't use that model, so nothing was prepared. setup_check_models lists those it can.", {}),
    "no_change": ("There's nothing to change: the settings are like that already.", {}),
    "no_undo": ("There's no change hayfind could take back.", {}),
    "undo_moved": ("The last change was about a folder that moved, so it can't be taken back from here. The user can run "
                   "`hayfind config undo` in Terminal, which says how.", {}),
    "no_plan": ("There's no such plan. A plan can be applied for a day after this app prepared it, and only while the "
                "settings stay as they were. Prepare it again.", {}),
}


def _render_say(data, _level, left):
    """`data`: {"say": a name of SAYS, and its arguments}."""
    t = _Take(data, left)
    text, kinds = SAYS[t.get("say", _word, SAYS)]
    return t.end(text.format(**{k: t.get(k, kind) for k, kind in kinds.items()}))


def error(exc):
    """The sentence for something that went wrong. The exception's own words can hold a path, a key or a name, so they
    never go out, nor into a log: that gets the class and the place in the code."""
    _note_error(exc)
    if isinstance(exc, statefolder.Missing):
        return _no_folder()
    if isinstance(exc, (config.ProfileError, SystemExit)):               # common stops on a profile it can't use
        return E_SETTINGS
    if isinstance(exc, S.Changed):
        return E_CHANGED
    if isinstance(exc, S.Busy):
        return E_BUSY
    return E_OTHER


def _no_folder():
    """Without hayfind's folder: nothing is set up yet, or, where the settings are there, only the folder is gone."""
    return E_FOLDER if statefolder.has_profile() else E_SETUP


def _note_error(exc):
    at, tb = "", exc.__traceback__
    while tb is not None:
        at, tb = "%s:%d" % (os.path.basename(tb.tb_frame.f_code.co_filename), tb.tb_lineno), tb.tb_next
    _log("setup-server-error", error=type(exc).__name__, errno=getattr(exc, "errno", None), at=at)


def _log(kind, **fields):
    with contextlib.suppress(Exception, SystemExit):
        from hayfind import common
        common.log_event(kind, **fields)


def _render_describe(keys, _level, _left):
    """What the setup server can change, from the program alone: `keys` are the settings beside the folders."""
    defaults = config.defaults()

    def show(v):
        return {True: "true", False: "false", None: "null"}[v] if v is None or isinstance(v, bool) else str(v) if v != [
            ] else "the suggested order"
    out = [DESCRIBE_FOLDERS, "", "Settings, each with its values and its default:"]
    for k in keys:
        fld = config.schema_entry(k)[1]
        words, values = DESCRIBE.get(k, (fld.doc or "", None))
        if values is None:
            values = ", ".join(fld.enum) if fld.enum else "true or false" if fld.types == ("bool",) else "/".join(fld.types)
        out.append("  %s: %s. Values: %s. Default: %s." % (k, words, values, show(config.at(defaults, k) if fld.default is None else fld.default)))
    return "\n".join(out + ["", DESCRIBE_ACCESS, DESCRIBE_REST])


# The page of setup_describe. {setting: (what it is, its values where the schema has no list)}
DESCRIBE_FOLDERS = ("Folders: each can be indexed or left out, and can leave out files and folders by name (`skip`, such as "
                    "*.log). A folder without a row of its own follows the one it's in. Taking a folder off the list "
                    "leaves it to the folder around it.")
DESCRIBE = {
    "sources.claude_transcripts": ("Claude Code chats", None),
    "sources.apple_notes": ("Apple Notes", None), "sources.apple_reminders": ("Apple Reminders", None),
    "schedule.policy": ("the older setting for when hayfind works; schedule.big and schedule.new are better", None),
    "schedule.big": ("when big jobs run, such as the first index: idle is when nobody uses the Mac, night is the night "
                     "hours, and with never search finds exact words only", None),
    "schedule.new": ("when new and changed files get ready for search by meaning", None),
    "schedule.night": ("the night hours", "FROM-TO, such as 01:00-06:00, at least 30 minutes"),
    "schedule.idle_min_s": ("how long nobody may have used the Mac before big jobs run",
                            "seconds, up to 86400 (a day)"),
    "schedule.heavy_needs_ac": ("big jobs run on the power adapter only", None),
    "schedule.light_on_battery": ("small jobs run on battery too", None),
    "schedule.thermal_max": ("how warm the Mac may be for big jobs", None),
    "schedule.pressure_max": ("how short of memory the Mac may be for big jobs", None),
    "schedule.quiet_hours": ("hours in which hayfind doesn't work", "FROM-TO, such as 09:00-17:00, or null"),
    "models.embedder": ("the model for search by meaning; another one means a download and a new first index",
                        "a name from setup_check_models, or null for exact words only"),
    "names.search": ("whether files hayfind can't read are found by their names", None),
    "order.first": ("what search by meaning gets ready first", "a list of notes, reminders, files, chats, pages and folders"),
}
DESCRIBE_ACCESS = ("Apple Notes, Apple Reminders, and the folders Documents, Desktop, Downloads and iCloud Drive need a macOS "
                   "permission: Full Disk Access for hayfind's index job. Only the user can give it, in System Settings.")
DESCRIBE_REST = "Every other setting is changed in Terminal. `hayfind config --advanced` lists them all."


def _render_suggest(data, at_level, left):
    from hayfind import suggest
    return suggest.render(data, _names_for(data, at_level), left)


KINDS = {"describe": _render_describe, "overview": _render_overview, "facts": _render_facts,
         "suggest": _render_suggest, "why": _render_why, "plan": _render_plan, "models": _render_models, "say": _render_say, "error": lambda data, _level, _left: error(data)}


def render(kind, data, at_level=None, left=None):
    """The text an app gets for `data`. `kind` is one of KINDS; an unknown one is an error, never the data itself.
    `left`, a set, takes the names of the facts that have no kind and so aren't in the text."""
    left = set() if left is None else left
    try:
        return KINDS[kind](data, at_level or level(), left)
    finally:                                             # also when the page can't be made without that fact
        if left:
            _log("fact-without-a-kind", facts=sorted(x for x in left if re.match(r"[a-z_.]{1,60}\Z", x)),
                 count=len(left))

# ------------------------------------------------------------------ the way out, and the log


def hand_out(app, kind, make):
    """What the app gets: the text of make()'s data, in the log before it goes. Never raises for what goes wrong; what
    can't be noted isn't told, but for the sentences without a fact that say so."""
    at_level = level()
    try:
        text = render(kind, make(), at_level)
    except (Exception, SystemExit) as e:                 # noqa: BLE001
        kind, text = "error", error(e)
        if isinstance(e, S.Busy):                        # the log is behind the same lock: no second wait for it
            return text
    try:
        note_handed_out(app, text, kind, at_level)
    except statefolder.Missing:                          # nowhere to note it, and nothing to tell yet
        return _no_folder()
    except (Exception, SystemExit) as e:                 # noqa: BLE001
        return _not_noted(e)
    return text


def hand_out_done(app, name):
    """The sentence `name` of SAYS about what hayfind has just done with the settings. It has no fact in it, and the app
    gets it also when it can't be noted: another sentence in its place would leave open whether they have changed."""
    text, args = SAYS[name]
    if args:
        raise ValueError("%s isn't a sentence of its own" % name)
    try:
        note_handed_out(app, text, "say")
    except (Exception, SystemExit) as e:                 # noqa: BLE001
        _note_error(e)
        return text + " " + NOT_NOTED
    return text


def _not_noted(exc):
    _note_error(exc)
    if isinstance(exc, statefolder.Missing):
        return _no_folder()
    return E_BUSY if isinstance(exc, S.Busy) else E_LOG


def note_handed_out(app, text, what="answer", at_level=None, env=None):
    """One line in the log: what went out, when, at which level, and to which app by its own word."""
    _append({"at": S._now(), "app": app_name(app), "what": what, "level": at_level or level(), "text": text}, env)


def ask(app, most=None, within=None, env=None):
    """Notes that the app's window is about to show a question, with the answer none, and gives what answered() takes.
    None, with nothing noted, when `most` questions of this app or more got no yes (unanswered()). Counted and noted in
    one step, so that servers beside each other share the limit, and one that is ended before an answer counts too."""
    with _locked(env):
        kept = _read_kept(env)
        if most is not None and _without_yes(kept["questions"], app_name(app), within) >= most:
            return None
        e = {"at": S._now(), "app": app_name(app), "what": "question", "level": level(), "answer": "none",
             "id": os.urandom(8).hex()}
        kept["questions"] = (kept["questions"] + [e])[-QUESTIONS_MOST:]
        _write_kept(kept, env)
    return e["id"]


def answered(asked, answer, env=None):
    """What came of the question ask() noted: yes, no or none."""
    if answer not in ("yes", "no", "none"):
        raise ValueError("yes, no or none")
    with _locked(env):
        kept = _read_kept(env)
        for e in kept["questions"]:
            if e.get("id") == asked:
                e["answer"] = answer
        _write_kept(kept, env)


def unanswered(app=None, within=None, env=None):
    """How many questions in a row, up to the last, got no yes, of the last `within` seconds alone if it is given; `app`
    None: whichever app asked, since its name is only what it says of itself. Unreadable when nobody can say: then no
    question may be asked."""
    return _without_yes(_read_kept(env)["questions"], None if app is None else app_name(app), within)


def _without_yes(questions, app, within):
    n, now = 0, time.time()
    for e in reversed(questions):
        if app is None or e.get("app") == app:
            if e.get("answer") == "yes":
                break
            at = _at(e.get("at"))                        # a time nobody can read, or one to come, counts
            n += within is None or at is None or at > now - within
    return n


def _append(line, env=None):
    blob = S._utf8(json.dumps(line, ensure_ascii=False, sort_keys=True) + "\n")
    with _locked(env):
        path = _path(LOG, env)
        fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_APPEND | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "r+b", buffering=0) as f:
            size = f.seek(0, os.SEEK_END)
            if size and os.pread(f.fileno(), 1, size - 1) != b"\n":
                blob = b"\n" + blob
            if f.write(blob) != len(blob):
                raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC))
        if size + len(blob) > LOG_MOST:
            S._put(path, _shorter(S._bytes(path)))


def _shorter(blob):
    """The log at half its size. The same answer to the same app stays once, with how often it went out. Then each app
    keeps the newest of its own share, so that one app's answers can't push out another's. An app can call itself
    something else each time, so all names after the first LOG_APPS share one."""
    cut, told, since = None, {}, {}
    for e in _entries(blob):
        if _at(e.get("cut")):
            cut = e["cut"]
        if not _sound(e):
            continue
        key = json.dumps([e.get(k) for k in ("app", "what", "level", "text")])
        was = told.pop(key, None)                        # and in again at the end: the order is that of the last time
        if was is not None:
            e = dict(e, first=was.get("first", was["at"]), times=_times(was) + _times(e))
        told[key] = e
        since.setdefault(e["app"], _at(e.get("first")) or _at(e["at"]))
    own = sorted(since, key=since.get)[:LOG_APPS]
    rows = [(e["app"] if e["app"] in own else None, e,
             S._utf8(json.dumps(e, ensure_ascii=False, sort_keys=True) + "\n")) for e in told.values()]
    sizes = {}
    for app, _e, raw in rows:
        sizes[app] = sizes.get(app, 0) + len(raw)
    left, room, keep = LOG_MOST // 2, {}, []
    for i, app in enumerate(sorted(sizes, key=sizes.get)):       # what a small one doesn't use, the others get
        room[app] = min(sizes[app], left // (len(sizes) - i))
        left -= room[app]
    for app, e, raw in reversed(rows):
        if len(raw) <= room[app] or not keep:            # the last one stays, whatever its size
            keep.append(raw)
            room[app] -= len(raw)
        else:
            room[app] = 0                                # and nothing older of this app: no gaps
            cut = e["at"] if (_at(cut) or 0) < _at(e["at"]) else cut
    return (S._utf8(json.dumps({"cut": cut}) + "\n") if cut else b"") + b"".join(reversed(keep))


def _entries(blob):
    out = []
    for raw in blob.split(b"\n"):
        try:
            d = json.loads(raw.decode("utf-8"))
        except (ValueError, RecursionError):
            continue                                     # cut off, or nothing
        if isinstance(d, dict):
            out.append(d)
    return out


def _at(v):
    """A time of the log as seconds, None for what isn't one."""
    from hayfind import overview
    try:
        return overview._time(v).timestamp() if _like(v, _TIME) else None
    except (ValueError, OverflowError):
        return None


def _sound(e):
    """Whether an entry has what one has: the files can be damaged, and written to by hand."""
    return bool(_at(e.get("at"))) and all(isinstance(e.get(k), str) for k in ("app", "what")) and isinstance(
        e.get("answer" if e["what"] == "question" else "text"), str)


def _times(e):
    return e["times"] if type(e.get("times")) is int and e["times"] > 0 else 1


def handed_out(env=None):
    """What apps were told and the questions, oldest first: {at, app, what, level, text}, with `times` and `first` when
    the same went out more often, or {at, app, what: "question", level, answer, id}. The first is {cut: a time} once
    something of up to then went."""
    return sorted(_entries(S._bytes(_path(LOG, env)) or b"") + _read_kept(env)["questions"],
                  key=lambda e: _at(e.get("at")) or 0)


def _log_lines(entries):
    """The log's entries in words, a line each."""
    from hayfind import overview
    out, last = [LOG_HEAD], {}
    for e in entries:
        if _at(e.get("cut")):
            out.append(LOG_CUT % overview._when(e["cut"]))
        if not _sound(e):
            continue
        who, body = (e["app"], e["what"]), e.get("text") or e.get("answer")
        x = last.get(who)
        if x is not None and x[0] == body:               # the same again: only how often
            x[2:] = [x[2] + _times(e), e["at"]]
            continue
        last[who] = x = [body, e, _times(e), e["at"]]
        out.append(x)
    lines = []
    for x in out:
        if isinstance(x, str):
            lines.append(x)
            continue
        body, e, n, until = x
        lines += ["", "%s, to an app that calls itself \"%s\": %s%s" % (
            overview._when(e["first"] if _at(e.get("first")) else e["at"]), overview._t(e["app"].replace('"', '\\"')),
            "asked, and the answer was %s" % overview._t(body) if e["what"] == "question" else overview._t(e["what"]),
            ", and the same %s more, last %s" % ("once" if n == 2 else "%d times" % (n - 1), overview._when(until))
            if n > 1 else "")]
        lines += ["    " + overview._t(line) for line in body.split("\n") if e["what"] != "question"]
    return lines + ([LOG_NONE] if len(lines) == 1 else [])

# ------------------------------------------------------------------ hayfind config facts


def _cant_note(env=None):
    """The sentence an app gets now in place of an answer, since that can't be noted; None when it can."""
    try:
        with _locked(env) as where:
            if os.path.lexists(_path(LOG, env)):
                os.close(os.open(_path(LOG, env), os.O_RDWR | os.O_APPEND | os.O_NOFOLLOW))
            elif not os.access(where, os.W_OK):
                return E_LOG
    except OSError as e:
        return _not_noted(e)
    return None


def cmd_facts(a):
    """The heads of SRV-7, then the texts of the three tools that tell about folders, letter for letter; with --show, what
    went out so far below."""
    from hayfind.cli import EXIT_NO_INDEX, EXIT_NONE, die
    prof = config.load()
    at_level = a.level or level(prof)
    try:
        with contextlib.suppress(PermissionError):       # what it saw can't be kept: an app gets numbers, too
            learn()
        from hayfind import suggest
        told = [("setup_overview", render("overview", overview_data(), at_level)),
                ("setup_facts", render("facts", facts_data(), at_level)),
                ("setup_suggest", render("suggest", suggest.data(), at_level))]
        log = _log_lines(handed_out()) if a.show else []
    except statefolder.Missing as e:
        return die(EXIT_NO_INDEX, str(e))
    except Unreadable as e:
        return die(EXIT_NONE, TABLE_BROKEN % e)
    except OSError as e:                                 # the lock, or a new number that can't be written down
        return die(EXIT_NONE, ONLY_THIS % (_cant_note() or error(e)))
    only = _cant_note()
    out = [HEAD] + ([HEAD_NAMES, HEAD_LATER] if at_level == NAMES else [HEAD_COUNTS])
    if [x for x in prof.get("log.owner_askers") or () if x != "cli"]:    # `mcp connect` puts the app there
        out.append(HEAD_SEARCH)
    if only:
        out.append(ONLY_THIS % only)
    for tool, text in told:
        out += ["", tool, text]
    print("\n".join(out + [""] * bool(log) + log))
    return 0
