"""plan.py: a change to the settings, shown before it happens and made only with the person's yes.

Every command that changes the folders or a setting goes the same way:

  1. It says what it wants as a list of steps ("ops": put_row, drop_row, leave_out_names, set_key).
  2. build() works out the profile those steps make of the one that is there (`seen`), and what that changes: Plan.items,
     as data, each with a count where one can be told. What comes in stands before what goes.
  3. Without --apply the plan is printed and nothing is written. With it, the plan is worked out, printed and carried
     out. --apply is the yes of a person who typed the command.
  4. Where something can't be brought back, or a setting runs a program, reads a password or sends something, --apply
     isn't enough: the question is asked on /dev/tty (Terminal), and without one the command refuses. No option, no
     variable and nothing on stdin or stdout stands for the answer.
  5. carry_out() writes the profile (profile_store.mutate, for exactly the file the plan was worked out from) and then
     has removal.py take out what the rules leave out now. When it returns, no search finds it any more.

How many documents go is removal.count()'s number, and which ones is removal.Judge's answer: there is no second rule
here, only the question which line of the plan each one belongs to.

A prepared plan (save(), for the setup server) holds the steps, never the profile: `config apply ID` works everything out
again, with the disk, shows that, and asks. It takes the settings on profile_store.SETUP_KEYS alone, for a day, for the
profile it was made for. Its checksum notices a file edited by hand; it is no protection against a program that runs as
the user, which is why the words shown are never taken from the file.

This module, `config undo` and `config history` have to work when the profile can't be used. So nothing here imports
hayfind.common, or a module that does, at the top.

stdlib only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import collections
import contextlib
import copy
import hashlib
import json
import os
import re
import shlex
import sys
import threading
import time
import unicodedata
from datetime import datetime

from hayfind import config
from hayfind import members
from hayfind import profile_store as store

DAY = 86400
ROUNDS = 3                                 # how often a plan that changed while the question was open is asked again
PLAN_BYTES = 1 << 20
_ID = re.compile(r"[0-9a-f]{12}\Z")

# The settings `config set` changes without a question. Every other one asks, one nobody has thought of included.
QUIET = ("names.search", "scans.answer", "timezone", "log.owner_initiator", "log.owner_askers", "tags.depth",
         "memory.reranker_min_free_gib", "memory.max_model_procs", "schedule.idle_min_s", "schedule.heavy_needs_ac",
         "schedule.light_on_battery", "schedule.thermal_max", "schedule.pressure_max", "schedule.quiet_hours",
         "schedule.big", "schedule.new", "schedule.night", "models.embedder", "order.first",
         "sources.claude_transcripts", "sources.apple_notes", "sources.apple_reminders", "archives")
# scans.answer in words, as in "Now: left alone." (SETUP-22)
SCANS_SAID = {None: "not answered", "index": "only into hayfind's index", "pdf": "into the PDFs",
              "none": "left alone"}
# What such a setting does, said before the question (SRV-5). The first that fits.
DOES = (
    ("plugin_paths", "hayfind runs every plug-in it finds in this folder, with the index job's permissions. Name only a "
                     "folder whose files you trust."),
    ("tools.", "hayfind runs this program, with the index job's permissions."),
    ("pages.helper_python", "hayfind runs this program, with the index job's permissions."),
    ("notify.smtp", "hayfind sends its alerts through this mail server. Alerts can hold folder names."),
    ("pages.fetch", "hayfind then opens web pages your conversations link to. Their addresses leave this Mac."),
    ("suggest.share", "An app connected to the setup server then sees your folders' real names, not F1, F2 and so on."),
    ("sources.", "This switches a plug-in on or off. hayfind runs it with the index job's permissions."),
    ("models.", "hayfind downloads and runs the model this names."),
    ("", "This setting can change what hayfind runs, sends or reads."),
)
# Settings that have a command of their own, and `config set` refuses.
ELSEWHERE = (
    ("locations", "hayfind locations add PATH"), ("roots", "hayfind locations add PATH"),
    ("id_roots", "hayfind locations add PATH"), ("exclude.patterns", "hayfind exclude --name GLOB"),
    ("exclude", "hayfind exclude PATH"), ("tier", "hayfind profile set-tier TIER"),
)
FOLDER_KEYS = ("locations", "roots", "id_roots", "exclude")          # what decides which files are read
ARCHIVES = "archives"                      # and this, which leaves out what lies in archives
CHATS = "sources.claude_transcripts"
APPS = {"sources.claude_transcripts": "Claude Code chats", "sources.apple_notes": "Apple Notes",
        "sources.apple_reminders": "Apple Reminders"}


class Sorry(Exception):
    """The command can't go on, and nothing was changed: str(e) is the sentence, `code` the exit code (5: refused). The
    sentence can hold the person's names, so the setup server goes by `why` and `key`. A change that can't be taken
    back: "key" (it touched `key`), "moved" or "none". An app's plan that isn't kept: "many" (it opens more than
    OPENS_MOST things) or "full" (apps have PLANS_ALL plans waiting)."""

    def __init__(self, text, code=5, why=None, key=None):
        Exception.__init__(self, text)
        self.code, self.why, self.key = code, why, key


# ------------------------------------------------------------------ words
# overview.py has the same few helpers, but it imports hayfind.common, which needs a profile that can be used.

def _c(s):
    """A word of a command to copy: no control character, and no line break that could begin a line of its own. What
    can't be seen stays as it is, or the command would name another file."""
    from hayfind.cli import term_text
    return term_text(str(s).replace("\r", "\\r").replace("\n", "\\n").replace("\t", "\\t"))


# What has no shape of its own: the zero-width characters, the direction marks and the like. Text output leaves them
# as they are (cli.term_text), but in a plan two names that look alike would then read alike.
_UNSEEN = {c: chr(92) + "u%04x" % c for c in [0xAD, 0x61C, 0x180E] + list(range(0x200B, 0x2010)) + list(range(
    0x2060, 0x2065))}


def _t(s):
    """A name in a plan: _c(), and what can't be seen in it is written as an escape. So is a space of another kind, and
    what would begin a new line in some programs (U+2028)."""
    from hayfind import facts
    return "".join(chr(92) + ("u%04x" if ord(c) < 0x10000 else "U%08x") % ord(c) if ord(c) > 126 and (
        ord(c) in facts._UNSEEN or unicodedata.category(c) in ("Cf", "Co", "Cn", "Zl", "Zp", "Zs")) else c
        for c in _c(s).translate(_UNSEEN))


def _name(s, quote=False):
    """A name as one of a line's words. With `quote`, for a plan somebody else prepared, it stands in quotation marks and
    a mark or a backslash of its own is escaped, so that no name can pass for hayfind's words."""
    s = str(s)
    return '"%s"' % _t(s.replace("\\", "\\\\").replace('"', '\\"')) if quote else _t(s)


def _short(path):
    home = config.expand("~").rstrip("/")
    for h in (home, os.path.realpath(home)):
        if path == h or path.startswith(h + "/"):
            return "~" + path[len(h):]
    return path


def shown(path, quote=False):
    s = _short(path)
    return _name("iCloud Drive" if s == "~/Library/Mobile Documents/com~apple~CloudDocs" else s, quote)


def _arg(path):
    """A path as part of a command to copy: quoted for the shell, with ~ left to it."""
    s = _c(_short(path))
    return s if s == "~" else "~/" + shlex.quote(s[2:]) if s.startswith("~/") else shlex.quote(s)


def _n(n, noun="document"):
    return "{:,} {}{}".format(n, noun, "" if n == 1 else "s")


def docs_words(n, inside=0):
    """n documents, an archive among them counted as one, and how many files in archives go or come along."""
    return " and ".join([_n(n)] * bool(n or not inside) + [
        "1 file in an archive" if inside == 1 else "{:,} files in archives".format(inside)] * bool(inside))


def archives_words(n, inside=0):
    """n archives and how many files in them, where every document counted in `n` is an archive."""
    return "%s and %s in %s" % (_n(n, "archive"), _n(inside, "file"), "it" if n == 1 else "them") if n and inside else (
        _n(n, "archive") if n or not inside else docs_words(0, inside))


def _archives_off(n, inside, names):
    """`names`: finding files by name is on, so the next index run lists the archives among the names of files."""
    text = "Stops looking into archives: %s can't be found any more once this is applied%s. %sNothing on your disk " \
           "changes."
    itself, name = ("archive itself", "its name") if n == 1 else ("archives themselves", "their names")
    if not (names and n):
        return text % (archives_words(n, inside), "", "")
    if not inside:
        return text % (archives_words(n), ", until the next index run lists " + name, "")
    return text % ("%s in %s" % (_n(inside, "file"), _n(n, "archive")), "",
                   "The %s can be found by %s after the next index run. " % (itself, name))


def _time(at):
    return datetime.fromisoformat(re.sub(r"([+-]\d\d)(\d\d)\Z", r"\1:\2", at)).astimezone()


def _day(at):
    from hayfind.when import MONTHS
    t = at if isinstance(at, datetime) else _time(at)
    return "%d %s%s" % (t.day, MONTHS[t.month - 1], " %d" % t.year if t.year != datetime.now().year else "")


def _value(v, quote=False, key=None):
    """A setting's value as the person would type it."""
    if key == "order.first":
        from hayfind import order
        return order.said(v, quote)
    return "on" if v is True else "off" if v is False else "nothing" if v is None else _name(
        v, quote) if isinstance(v, str) else _t(json.dumps(v, ensure_ascii=False))


def change_list(changes):
    """{dotted key: {"was", "now"}} of the history as one dict for each folder, name or setting that changed, in the form
    of overview._changes(): {"what", "path", "name", "key", "value"}. "old_form" is this module's own."""
    out, changes = [], dict(changes or {})

    def say(what, **field):
        out.append(dict({"what": what, "path": None, "name": None, "key": None, "value": None}, **field))
    v = changes.get("locations") or {}
    if isinstance(v.get("was"), list) != isinstance(v.get("now"), list):
        say("new_list" if isinstance(v.get("now"), list) else "old_form")
        changes = {k: x for k, x in changes.items() if k not in ("locations", "roots", "exclude.paths")}
    for key, v in changes.items():
        was, now = (v or {}).get("was"), (v or {}).get("now")
        if key in ("id_roots", "contract_version", "contract"):
            continue
        if key in ("locations", "roots", "exclude.paths") and (was is not None or now is not None):
            a, b = _by_path(was, key), _by_path(now, key)
            for p in list(b) + [p for p in a if p not in b]:
                x, y = a.get(p), b.get(p)
                if x != y:
                    say("taken_off" if y is None else "names_in" if y[0] is None or x is not None and x[0] == y[0]
                        else "added" if y[0] else "left_out", path=config.expand(p))
        elif key == "exclude.patterns":
            a, b = [x if isinstance(x, list) else [] for x in (was, now)]
            for p in b:
                if p not in a:
                    say("name_out", name=p)
            for p in a:
                if p not in b:
                    say("name_in", name=p)
        else:
            say("setting", key=key, value=[] if key == "order.first" and now is None else now)
    return out


CHANGED = {"new_list": "the folder list has its new form",
           "old_form": "the folder list has its old form again",
           "taken_off": "took %s off the list", "names_in": "changed which names are left out in %s",
           "added": "added %s", "left_out": "left out %s", "name_out": "left out %s everywhere",
           "name_in": "stopped leaving out %s", "setting": "set %s"}


def said_changes(listed, most=3, quote=False):
    """What change_list() gives in a few words, for one line."""
    out = []
    for x in listed[:most]:
        thing = shown(x["path"], quote) if x["path"] else _name(x["name"], quote) if x["name"] else "%s to %s" % (
            _t(x["key"]), _value(x["value"], quote, x["key"]))
        words = CHANGED[x["what"]]
        out.append(words % thing if "%s" in words else words)
    if len(listed) > most:
        out.append("%d more" % (len(listed) - most))
    return ", ".join(out) or "the profile was changed"


def _by_path(value, key):
    out = {}
    for x in value if isinstance(value, list) else ():
        if isinstance(x, dict) and isinstance(x.get("path"), str):
            out[x["path"]] = (x.get("index"), x.get("skip") or [])
        elif isinstance(x, str):
            out[x] = (key == "roots", [])
    return out


# ------------------------------------------------------------------ the steps, and the profile they make

def put_row(path, index=None, skip=None):
    """The row for `path` is there, with `index` and `skip` where they aren't None; the rest of it stays."""
    return {"op": "row", "path": path, "index": index, "skip": None if skip is None else list(skip)}


def drop_row(path):
    return {"op": "drop", "path": path}


def leave_out_names(glob):
    return {"op": "name", "name": glob}


def set_key(key, value):
    return {"op": "set", "key": key, "value": value}


def _loads(data, env):
    return config.loads(json.dumps(data), env=env)


def _settings(data, env):
    from hayfind import locations as L
    return L.settings(_loads(data, env).get, env)


def _no_downloads():
    """Before the first look at a folder, for this process to its end (removal.no_downloads, which count() and
    apply_now() call as well): macOS would fetch the list of a folder that is only in iCloud. Nothing here needs a
    download, before the question or after it."""
    from hayfind import common as C
    C.downloads_off()


LATER = ("The list of folders can't change while the drive of one of them isn't answering. Nothing was changed: try "
         "again when it answers, or after you've ejected it.")
NOT_NOW = "hayfind can't look at %s now. Nothing was changed."


def answering(env, *lists, paths=(), looks=None):
    """Sorry when a drive doesn't answer that holds a folder of one of `lists` (each a profile's object), or one of
    `paths`: what a change of the list takes out can't be told then, and a look would wait for minutes. A folder that
    isn't there, or whose drive isn't connected, is in nobody's way, and {}, no profile yet, names none. `looks`: a
    store.Looks that may know already."""
    _no_downloads()
    looks = store.Looks() if looks is None else looks
    if any(None in looks.folders(_settings(data, env)).values() for data in lists if data):
        raise Sorry(LATER)
    for path in paths:
        if looks.there(config.expand(path, env)) is None:
            raise Sorry(NOT_NOW % shown(path))


def _rules(data, env, disk=True):
    from hayfind import locations as L
    if disk:
        _no_downloads()
        return L.Rules(_settings(data, env))
    return L.by_text(_settings(data, env), _leads())


def _leads():
    """Where the last index run found the folders of the profile to lead, for a plan that looks at none."""
    from hayfind import overview
    db = overview._index()
    try:
        return overview.leads(db)
    finally:
        if db is not None:
            db.close()


def one_list(data, env=None, disk=True, keep=()):
    """The profile's object with its folders as rows of `locations` (locations.moved), and the pairs of an indexed
    folder inside a left-out one: (object, ((folder, left out), ...)). One that has them already is only copied."""
    from hayfind import locations as L
    data = copy.deepcopy(data)
    if data.get("locations") is not None:
        return data, ()
    s, inside = _settings(data, env), ()
    if disk:
        _no_downloads()
        m = L.moved(s, keep)
        rows, inside = [(r.written, r.index) for r in m.settings.rows], m.inside
    else:                                                # by the paths alone; `config apply` asks the disk
        def under(p, q):
            return p == q or p.startswith(q.rstrip("/") + "/")
        rows = [(r, True) for i, r in enumerate(s.roots)
                if r not in s.roots[:i] and not any(under(r, e) for e in s.exclude)]
        inside = tuple((r, e) for r in s.roots for e in s.exclude if r != e and under(r, e))
        rows += [(e, False) for e in s.exclude]
    names = data.pop("roots", None)
    data["locations"] = [{"path": p, "index": i} for p, i in rows]
    data["id_roots"] = list(names if names else s.roots)
    if isinstance(data.get("exclude"), dict):
        data["exclude"].pop("paths", None)
        if not data["exclude"]:
            del data["exclude"]
    data["contract_version"] = config.NEWEST_VERSION
    return data, inside


def steps(data, ops, env=None, disk=True, keep=()):
    """What `ops` make of the profile's object `data`. Raises what config.loads raises for a value that can't be."""
    data = copy.deepcopy(data)
    for op in ops:
        if op["op"] == "set":
            data = _set(data, op["key"], op["value"])
            continue
        if op["op"] == "alias":                          # another name of an app in `sources`: its own is set instead
            data["sources"].pop(op["name"], None)
            continue
        data, _inside = one_list(data, env, disk, keep)
        if op["op"] == "name":
            have = data.setdefault("exclude", {}).setdefault("patterns", [])
            if op["name"] not in have:
                have.append(op["name"])
            continue
        rules, rows, hits = _rules(data, env, disk), data["locations"], []
        here = rules.follow(config.expand(op["path"], env))
        for i, r in enumerate(rows):
            there = rules.follow(config.expand(str(r.get("path")), env))
            if there.stored == here.stored or rules._same(here.stored, here.key, there):
                hits.append(i)
        if op["op"] == "drop":
            data["locations"] = [r for i, r in enumerate(rows) if i not in hits]
            continue
        row = dict(rows[hits[0]]) if hits else {"path": op["path"]}
        if op["index"] is not None:
            row["index"] = op["index"]
        if op["skip"] is not None:
            row.pop("skip", None)
            if op["skip"]:
                row["skip"] = list(op["skip"])
        if hits:
            rows[hits[0]] = row
            data["locations"] = [r for i, r in enumerate(rows) if i not in hits[1:]]
        else:
            rows.append(row)
        if row.get("index") and not data.get("id_roots"):            # the first folder names the documents
            data["id_roots"] = [row["path"]]
    return data


def _set(data, key, value):
    if key in ("schedule.big", "schedule.new"):
        return store.with_schedule(data, **{key.split(".")[1]: value})
    if key == "order.first" and value == []:             # back to the suggested order: as if nobody had chosen
        if isinstance(data.get("order"), dict):
            if data["order"].get("first"):
                del data["order"]["first"]
                if not data["order"]:
                    del data["order"]
        else:                                            # none, or something a hand put there
            data.pop("order", None)
        return data
    parts, at = key.split("."), data
    for part in parts[:-1]:
        if not isinstance(at.get(part), dict):
            at[part] = {}
        at = at[part]
    at[parts[-1]] = value
    return data


# ------------------------------------------------------------------ the plan

class Plan(object):
    """seen      profile_store's Seen the plan was worked out from
    new       the profile's object afterwards, `after` the config.Profile
    items     what changes, as data: dicts with "what" and the fields _facts() reads. "opens" is True for one that
              brings something in, "closes" for one that takes something out.
    count     removal.Count under the new rules, None when it wasn't or couldn't be asked
    first     the folders get their new form with it; `inside` the (folder, left out) pairs nobody has decided about
    rules     it is about which files are read: the yes is one to the rules, and removal.py runs after the write
    asks      why --apply isn't enough: a set of "only_here", "key", "always", "unknown", "opens"
    beyond    the items that open something the command doesn't name (_beyond): --apply is no yes to them
    learn     it says what real names may do (suggest.share is `names`, whatever it was before): facts.learn() runs
    quote     somebody else prepared it, so every name in it stands in quotation marks
    taken     last_change()'s Back when it takes a change back
    said      {folder: the words an app used for it}, `names` the name patterns its request wrote
    asked     what the app asked for (asked_for), () for an undo. None until prepare() or prepare_undo() says it: facts.py
              then tells an app nothing of the plan
    move      the journal of a folder that was moved (moving.journal), for carry_out()
    archives_off  a step says that hayfind doesn't look into archives, whether the settings said so before or not
    """

    def __init__(self, seen, new, after, **more):
        self.seen, self.new, self.after = seen, new, after
        self.items, self.count, self.inside, self.asks = [], None, (), set()
        self.first = self.rules = self.broken = self.listed_only = self.back = self.learn = self.quote = False
        self.taken, self.said, self.names, self.asked, self.beyond = None, {}, (), None, []
        self.move, self.archives_off = None, False
        self.__dict__.update(more)

    @property
    def docs(self):
        return sum(self.count.docs.values()) if self.count else 0

    @property
    def only_here(self):
        return self.count.only_here if self.count else 0

    @property
    def changes(self):
        return store.difference(self.seen.data or {}, self.new)

    @property
    def nothing(self):
        return not self.changes and not self.docs and not self.broken and not self.move

    def same_as(self, other):
        """Whether a yes to this plan is one to `other`, worked out since."""
        return (self.seen.digest, self.new, self.docs, self.only_here, self.asks, moves(self), _targets(self)) == (
            other.seen.digest, other.new, other.docs, other.only_here, other.asks, moves(other), _targets(other))


def moves(plan):
    """{(what, path, name)} of what comes in and what goes, to compare two plans by."""
    return {(i["what"], i.get("path"), i.get("name")) for i in plan.items if i.get("opens") or i.get("closes")} | {
        (i["what"], i["path"], i["n"], i["again"]) for i in plan.items if i["what"] == "moved"}


def _targets(plan):
    return {(i["path"], i["target"]) for i in plan.items if i["what"] == "leads_to"}


def _changed_keys(changes, keys):
    return [k for k in changes if any(k == x or k.startswith(x + ".") for x in keys)]


def build(ops, env=None, seen=None, disk=True, keep=(), always=False, target=None, broken=False, back=False,
          names=False, counts=None):
    """The Plan of `ops`, or of putting the object `target` in the place of the profile (undo). `disk` False works it
    out from the rows alone, without a look at any folder and without counts: for a process that isn't Terminal's.
    `keep` are the folders inside a left-out one the person has just said yes to; `names`: the command says itself which
    names a folder leaves out, all of them (`locations set PATH skip=`). `counts`, estimate.read_counts()' answer or {}:
    what a folder brings in comes from there, and no folder is walked."""
    env = dict(os.environ) if env is None else env
    seen = store.read(env=env) if seen is None else seen
    if seen.error is not None and not broken:
        raise seen.error
    old = {} if seen.data is None or broken else seen.data
    listed = any(op["op"] not in ("set", "alias") for op in ops)
    if disk and listed:
        answering(env, old, paths=[op["path"] for op in ops if op.get("path")])
    new = steps(old, ops, env, disk, keep) if target is None else copy.deepcopy(target)
    after = _loads(new, env)
    p = Plan(seen, new, after, broken=broken, back=back)
    changes = p.changes
    if target is None:
        store._check(after, changes)
    p.archives_off = any(op["op"] == "set" and op["key"] == ARCHIVES and op["value"] is False for op in ops)
    p.rules = listed or p.archives_off or bool(_changed_keys(changes, FOLDER_KEYS + (ARCHIVES,)))
    # An undo, or a key such as exclude.marker_file. Not from a profile that can't be used: common can't be loaded beside
    # one, and without it a look may download from iCloud. Nothing is counted then either.
    if disk and p.rules and not listed and not broken:
        answering(env, old, new)
    if p.rules and not broken:
        p.first = old.get("locations") is None and new.get("locations") is not None
        if p.first:
            p.inside = tuple(x for x in one_list(old, env, disk, keep)[1] if x[0] not in keep)
        _folders(p, old, new, env, disk, counts)
    _other_keys(p, old, new, changes, env, disk)
    # what is read from now on comes first, and then a folder nobody can say it of
    p.items.sort(key=lambda i: 0 if i.get("opens") or _switched_on(p, i) else 1 if (
        i["what"] == "cannot_tell_after" and not i.get("closes")) else 2)
    p.learn = any(op["op"] == "set" and op["key"] == "suggest.share" and op["value"] == "names" for op in ops)
    if always:
        p.asks.add("always")
    elif target is None and p.rules:
        p.beyond = _beyond(p, ops, keep, names, env, disk)
        if p.beyond:
            p.asks.add("opens")
    if p.only_here:
        p.asks.add("only_here")
    return p


def _beyond(p, ops, keep, names, env, disk):
    """The items that open something no step of the command names. A step names the folder it wants indexed, a folder it
    takes off the list, and with `names` the names its folder leaves out."""
    rules = _rules(one_list(p.new, env, disk)[0], env, disk)

    def place(path):
        return rules._fold(rules.follow(config.expand(path, env)).stored)
    folders = {place(k) for k in keep} | {place(op["path"]) for op in ops if op["op"] == "drop" or op.get("index")}
    named = {place(op["path"]) for op in ops if names and op["op"] == "row" and op["skip"] is not None}
    return [i for i in p.items if i.get("opens") and i["what"] != "old_form" and not (
        i.get("path") and place(i["path"]) in (named if i["what"] == "names_in" else folders))]


def _folders(p, old, new, env, disk, counts=None):
    """Fills in what the change does to the folders and names, with the counts when the disk may be asked."""
    from hayfind import locations as L
    mid = one_list(old, env, disk)[0]                    # the old list in its new form: what `ops` themselves change
    then = one_list(new, env, disk)[0]                   # only an undo goes back to the old form
    a, b = _rules(mid, env, disk), _rules(then, env, disk)

    def rows(r):
        return collections.OrderedDict((r._fold(r.follow(row.path).stored), row) for row in r.s.rows)
    x, y, items = rows(a), rows(b), p.items

    def add(what, **more):
        items.append(dict({"what": what, "n": None}, **more))
    held = {} if disk else _leads()                      # a folder it doesn't have can lead to one that is dropped
    fresh = not disk and bool(L.unlooked([row.path for row in y.values() if row.index is not None], held))
    for k, row in y.items():
        was = x.get(k)
        if was is not None and was.index == row.index:
            continue
        before, now = (r.read(row.path, is_dir=True) for r in (a, b))
        outer = next((o for q, o in sorted(((q, o) for q, o in y.items() if q != k and (k + "/").startswith(
            q.rstrip("/") + "/") and o.index is not None), key=lambda z: -len(z[0]))), None)
        if row.index:
            if before.known and before.yes and now.known and now.yes:
                add("own_row", path=row.path, by_text=fresh)            # by the texts of the rows alone
            elif was is not None and outer is not None and outer.index:
                add("again", path=row.path, inside=outer.path, opens=True, yours=True)
            elif outer is not None and not outer.index:
                by = _closed_by(before) or {}
                add("inside_out", path=row.path, inside=outer.path, opens=True, by=by if "pattern" in by else None)
            else:
                add("indexes", path=row.path, opens=True, by=_closed_by(before))
            to = b.follow(row.path).stored if disk else row.path
            if L._nfc(to) != L._nfc(row.path) and not to.startswith("/System/"):
                add("leads_to", path=row.path, target=to)
        elif row.index is False:
            add("leaves", path=row.path, closes=True, file=disk and b.place(row.path).kind == "file")
            for q, o in y.items():
                if o.index and q.startswith(k.rstrip("/") + "/"):
                    add("stays_in", path=o.path, inside=row.path)
    for k, row in x.items():
        if k in y or row.index is None:
            continue
        now = b.read(row.path, is_dir=True)
        blind = not disk and (fresh or L.unlooked([row.path], held))
        if not row.index:
            outer = next((o for q, o in sorted(y.items(), key=lambda z: -len(z[0])) if o.index and (
                k + "/").startswith(q.rstrip("/") + "/")), None)
            if now.known and not now.yes:
                add("cannot_tell_after" if blind else "off_list", path=row.path)
            else:
                add("again", path=row.path, inside=outer.path if outer else None, opens=True, yours=True)
        elif blind:
            add("cannot_tell_after", path=row.path, closes=True)
        elif now.known and now.yes:
            add("own_row_gone", path=row.path)
        else:
            add("leaves", path=row.path, closes=True)
    for k in list(x) + [k for k in y if k not in x]:
        one, two = (d[k].skip if k in d else () for d in (x, y))
        where = (y.get(k) or x[k]).path
        for g in two:
            if g not in one:
                add("names_out", path=where, name=g, closes=True)
    for g in b.s.patterns:
        if g not in a.s.patterns:
            add("names_out", path=None, name=g, closes=True)
    _openings(p, old, new, a, b, env, disk)
    if ARCHIVES in p.changes or p.archives_off and disk:
        on = L.archives_on(p.after.get)
        add("archives", on=on, closes=not on, names=p.after.get("names.search") is True)
    if old.get("locations") is not None and new.get("locations") is None:
        add("old_form", opens=True)
    if disk:
        for prob in a.problems():
            if prob.rule == L.CANT_TELL and a._fold(a.follow(prob.row.path).stored) not in y:
                add("later", path=prob.row.path)
        _count_going(p, old, new, mid, env)
        if ARCHIVES not in p.changes:                    # it was off already: a line only for what is still there
            items[:] = [i for i in items if i["what"] != "archives" or (i["n"] or 0) + i.get("in_archives", 0)]
        for i in items:
            if i.get("opens") and counts is None:
                _count_coming(i, p, (_loads(mid, env), a), b, env)
            elif i.get("opens"):
                _count_known(i, counts, b, env)
    items.sort(key=lambda i: (not i.get("opens"), i["what"] == "leads_to"))


def _closed_by(a):
    """What kept a place out until now, by the Answer about it: a pattern, a folder, or None."""
    if a.known and not a.yes:
        if a.pattern:
            return {"pattern": a.pattern}
        place = a.row.path if a.row is not None else a.folder
        return {"outer": place} if place else None
    return None


def _openings(p, old, new, mid, then, env, disk):
    """Adds an item for whatever is read afterwards and wasn't before, where no item says so yet. It compares the two
    sets of rules as they are in force, the old form as the old form, at every folder one of them has a row for: between
    two such folders nothing but the name patterns, the marker file and the skipped folder names can differ. `mid` and
    `then` are the rules of both as one list."""
    before = mid if old.get("locations") is not None else _rules(old, env, disk)
    after = then if new.get("locations") is not None else _rules(new, env, disk)
    paper = []           # the rules by the paths and where the last run found them to lead, for what the disk won't say

    def reads(n, path):
        a = (before, after)[n].read(path, is_dir=True)
        if not a.known:
            if not paper:
                paper.extend(_rules(x, env, False) for x in (old, new))
            a = paper[n].read(path, is_dir=True)
        return bool(a.known and a.yes)

    def fold(path):
        return after._fold(after.follow(path).stored).rstrip("/") + "/"
    places, out = collections.OrderedDict(), set()
    for r in (before, after, mid, then):
        rows = [(x.path, x.index is False) for x in r.s.rows] if r.s.rows is not None else [
            (x, False) for x in r.s.roots] + [(x, True) for x in r.s.exclude]
        for path, no in rows:
            places.setdefault(fold(path), path)
            if no and r is before:
                out.add(fold(path))                      # left out by itself: a line about a folder above isn't enough
    folders = {fold(i["path"]) for i in p.items if i.get("opens") and i.get("path")}
    names = collections.defaultdict(set)

    def add(what, **more):
        p.items.append(dict({"what": what, "n": None, "opens": True}, **more))
    for g in before.s.patterns:
        if g not in after.s.patterns:
            add("names_in", path=None, name=g)
            names[g].add("")
    for k, path in sorted(places.items(), key=lambda x: len(x[0])):
        if not reads(1, path):
            continue
        if not reads(0, path):
            if k not in folders and (k in out or not any(k.startswith(f) for f in folders)):
                add("move_opens" if p.first else "opened", path=path)
                folders.add(k)
            continue
        still = {g for g, _row in after.patterns_at(path)}
        for g, _row in before.patterns_at(path):
            if g not in still and not any(k.startswith(f) for f in names[g]):
                add("names_in", path=path, name=g)
                names[g].add(k)
    for g in before.s.dir_names:
        if g not in after.s.dir_names:
            add("folders_in", path=None, name=g)
    if before.s.marker and before.s.marker != after.s.marker:
        add("marker_in", path=None, name=before.s.marker)


def _count_coming(i, p, before, rules, env):
    """The number of documents a folder brings in: K1's count, from the names in it. It reads and fetches no file."""
    from hayfind import estimate as E
    if i.get("path") is None:
        return

    def count(profile, r):                               # with the name patterns of the rows it lies in
        row = {"path": i["path"], "index": True, "skip": [g for g, x in r.patterns_at(i["path"]) if x is not None]}
        return E.count([row], profile, env)["folders"][0]
    got = count(p.after, rules)
    if i["what"] != "names_in":
        i["archives"] = E.archives(got)
    i["state"], i["only_person"], i["n"] = got["state"], got["only_person"], got["documents"]
    if i["what"] == "names_in" and got["documents"] is not None:
        less = count(*before)["documents"]
        i["n"] = None if less is None else max(0, got["documents"] - less)
    guess = E.estimate(got, E.read_pace())
    i["seconds"] = guess["seconds"] or None


def _count_known(i, counts, rules, env):
    """_count_coming() for a process that walks through no folder: the number the counting job wrote down, where it
    counted this folder with the same names left out. Any other has none."""
    from hayfind import estimate as E
    i.update(state=E.NOT_YET, only_person=False, seconds=None)
    if i.get("path") is None or i["what"] in ("names_in", "folders_in", "marker_in"):
        return
    got = E.folder_in(counts, i["path"], env)
    skip = {g for g, x in rules.patterns_at(i["path"]) if x is not None}
    if got["state"] != E.COUNTED or set(got.get("skip") or ()) != skip:
        return
    i.update(state=got["state"], only_person=bool(got.get("only_person")), n=got["documents"], archives=E.archives(got),
             seconds=E.estimate(got, E.read_pace())["seconds"] or None)


def _asker(db, rules, before):
    """(removal's Judge, what to ask it). For a profile in its old form Judge answers for what hayfind never reads
    alone, since 0.1.6's way is to let a collect delete the rest under its cap; an undo has the person's yes to all of
    it, so here the old rules themselves are asked, and what only the disk says counts like a rule. A guess of the
    guard's stays a guess. `before`, the rules in force, knows what the names in the index stand for."""
    from hayfind import common as C
    from hayfind import locations as L
    from hayfind import removal as R
    judge = R.Judge(db, rules)
    if not rules.old:
        return judge, judge.ask

    def ask(doc_id, source, path, extra):
        if source != "file":
            why = judge.ask(doc_id, source, path, extra)
            return R.RULE if why == R.DISK else why
        try:
            p = before.where(C.nfc(path or doc_id[len("file:"):]))
            a = rules.read(p) if p is not None else None
            if a is None or not a.known:
                return R.UNSURE
            inner = rules.left_inside(p, doc_id) if a.yes else None
            if inner is not None:
                return R.REFUSED if inner.rule == L.DENIED else R.RULE
            if a.gone or a.yes:
                return None
            why = judge._why(p, a, doc_id)
            if why == R.UNSURE:
                return why
            judge.gone += rules.place(p).kind is None
            return why if why == R.REFUSED else R.RULE
        except (OSError, ValueError, L.CantTell, rules.G.Refused):
            return R.UNSURE
    return judge, ask


def _going(rules, before, db):
    """Yields (doc_id, source, its path in the index, its path on the disk, extra, why, whether the original is gone) of
    each document that goes or can't be told of."""
    from hayfind import common as C
    from hayfind import removal as R
    judge, ask = _asker(db, rules, before)
    for d, source, path, extra in R._documents(db):
        n = judge.gone
        why = ask(d, source, path, extra)
        if why in (R.RULE, R.REFUSED, R.DISK, R.UNSURE):
            p = path or ""
            if source == "file":
                p = before.where(C.nfc(path or d[len("file:"):])) or ""
            elif source == "convo" and p and not p.startswith("/"):
                p = os.path.join(str(C.PROJECTS), p)
            yield d, source, path, p, extra, why, judge.gone > n


def _count_going(p, old, new, mid, env):
    """Counts what goes, and says of each document which line of the plan it belongs to."""
    from hayfind import common as C
    from hayfind import locations as L
    from hayfind import removal as R
    if not C.P.index_db.exists():                        # nothing was read so far, so nothing goes
        for i in p.items:
            if i.get("closes"):
                i["n"] = 0
        return
    now, was = R.rules_of(p.after), R.rules_of(_loads(mid, env))
    first = R.rules_of(_loads(old, env)) if p.first else None
    if not now.old:
        p.count = R.count(p.after)
        if p.count is None:
            p.asks.add("unknown")
            return
    try:
        db = C.open_index(readonly=True)
    except Exception:                                    # noqa: BLE001  (it was there: then nobody can say what goes)
        p.asks.add("unknown")
        return
    try:
        docs, n, here, sids = collections.Counter(), collections.Counter(), 0, set()
        judged, extra_n = R.Judge(db, was), collections.Counter()
        groups = collections.OrderedDict()               # {line: [documents, those only here, a file, files in archives]}
        units = {}                                       # an archive and the files in it count as one
        for d, source, name, path, extra, why, gone in _going(now, was, db):
            unit = members.archive_of(d)
            inside = members.is_member(d)
            if unit in units or (unit, why) in units:
                if why != R.UNSURE and unit in units:
                    units[unit][3 if inside else 0] += 1
                continue
            if why == R.UNSURE:
                units[unit, why] = None
            n[why] += 1
            if why == R.UNSURE:
                continue
            docs[source] += 1
            here += gone
            if source == "convo":
                sids.add(d[len("convo:"):])
            key = _line_of(p, now, was, first, judged, (d, source, name, path, extra), extra_n, R, L)
            i = units[unit] = groups.setdefault(key, [0, 0, False, 0])
            i[3 if inside else 0] += 1
            i[1], i[2] = i[1] + gone, bool(key[0] != "item" and key[1] and _is_file(key[1], path, now))
        if now.old:
            pages = sum(1 for has in R.only_linked(db, sids).values() if has) if sids else 0
            p.count = R.Count(dict(docs), here, n[R.ONLY_HERE], pages, n[R.DISK], n[R.REFUSED], n[R.UNSURE], {})
        for i in p.items:
            if i.get("closes"):
                i["n"], i["gone"], _file, i["in_archives"] = groups.pop(("item", id(i)), (0, 0, False, 0))
        for key, (many, gone, file, inside) in groups.items():
            p.items.append({"what": key[0], "path": key[1], "rule": key[2] if len(key) > 2 else None, "n": many,
                            "in_archives": inside, "gone": gone, "closes": True, "file": file})
        if extra_n["blind"]:
            p.items.append({"what": "blind", "n": extra_n["blind"]})
        _chats(p, db, now)
    finally:
        db.close()


def _line_of(p, now, was, first, judged, doc, extra_n, R, L):
    """The key of the line a document that goes belongs to: ("item", id) for one of the plan's own, else (what, folder,
    rule) of a group."""
    d, source, name, path, extra = doc

    def by(rules):
        if source != "file":
            return rules.left_out(path) if path else None
        a = rules.read(path)
        inner = rules.left_inside(path, d) if a.known and a.yes else None
        return a if inner is None else inner

    a = by(now)
    before = judged.ask(d, source, name, extra)
    if before == R.UNSURE:
        extra_n["blind"] += 1
    kept = by(was) if before in (R.RULE, R.REFUSED, R.DISK) and source == "file" else None
    if L.ARCHIVES_OFF in (x.rule for x in (a, kept) if x is not None):       # also what a run held back
        item = next((id(i) for i in p.items if i["what"] == "archives"), None)
        return ("archives_kept", None) if item is None else ("item", item)
    if before not in (R.RULE, R.REFUSED, R.DISK):
        fits = [i for i in p.items if i.get("closes") and i["what"] == "names_out" and a is not None
                and a.rule == L.PATTERN and i["name"] == a.pattern
                and (i["path"] is None) == (a.row is None)
                and (a.row is None or now._fold(a.row.path) == now._fold(i["path"]))]
        if not fits:
            low = now._fold(path)
            fits = sorted((i for i in p.items if i["what"] == "leaves" and i.get("closes") and (low + "/").startswith(
                now._fold(now.follow(i["path"]).stored).rstrip("/") + "/")), key=lambda i: -len(i["path"]))
            if not fits:                                 # through a link, or a file under another name
                real = now._fold(now.place(path).stored) if path else ""
                fits = [i for i in p.items if i["what"] == "leaves" and (real + "/").startswith(
                    now._fold(now.follow(i["path"]).stored).rstrip("/") + "/")]
        return ("item", id(fits[0])) if fits else ("goes_too", _folder_of(path, a, was, True))
    if source == "file" and a is not None and a.known and a.yes:
        return "twice", _folder_of(path, a, was)
    if first is not None and source == "file":
        o = first.read(path)
        if o.known and o.yes:
            where, rule = _default_group(a, L)
            return "move", where or _folder_of(path, a, was), rule
        if a is not None and a.rule == L.LEFT_OUT:
            return "move_held", a.row.path
    if a is not None and a.rule == L.LEFT_OUT and a.row is not None:
        return "earlier", a.row.path
    if a is not None and a.rule == L.NO_ROW:
        return "earlier", _folder_of(path, a, was)
    return "earlier_rule", _folder_of(path, a, was, True), a.rule if a is not None else None


BUNDLES = {".app": "apps, in every folder", ".photoslibrary": "photo and music libraries",
           ".musiclibrary": "photo and music libraries"}


def _default_group(a, L):
    if a is None or not a.known:
        return None, None
    if a.rule == L.DEFAULT_SKIP and a.folder:
        words = BUNDLES.get(os.path.splitext(a.folder)[1].lower())
        return ("=" + words if words else a.folder), "default"
    return a.folder or (a.row.path if a.row is not None else None), a.rule


def _folder_of(path, a, rules, folder=False):
    """The folder to name for documents no row speaks of: the one of the lists hayfind has kept that held it, else the
    first one below the home folder. A rule that leaves out the file itself gives the file, or its folder with
    `folder`."""
    if a is not None and a.folder and a.rule != "no_row":
        return os.path.dirname(a.folder) if folder and _is_file(a.folder, path, rules) else a.folder
    known = set(rules.s.id_roots)
    with contextlib.suppress(OSError, ValueError):
        for k in store.kept():
            data = store.open_kept(k).data or {}
            for r in (data.get("roots") or []) + [x.get("path") for x in data.get("locations") or []
                                                  if isinstance(x, dict) and x.get("index")]:
                if isinstance(r, str):
                    known.add(config.expand(r).rstrip("/"))
    best = max((k for k in known if path.startswith(k + "/")), key=len, default=None)
    home = config.expand("~").rstrip("/")
    for h in (home, os.path.realpath(home)):
        if path.startswith(h + "/") and (best is None or best == h):
            rest = path[len(h) + 1:].split("/")
            return os.path.join(h, rest[0]) if len(rest) > 1 else h
    return best or os.path.dirname(path)


def _is_file(place, path, rules):
    """Whether what a rule names is the document at `path` and no folder above it."""
    return rules._fold(place) == rules._fold(path)


def _chats(p, db, rules):
    """Conversations that were held in a folder this leaves out, and stay (F27)."""
    out = [i for i in p.items if i["what"] == "leaves"]
    if not out:
        return
    held = collections.Counter()
    for (extra,) in db.execute("SELECT extra FROM documents WHERE source='convo'"):
        try:
            cwd = (json.loads(extra or "{}") or {}).get("cwd")
        except (ValueError, AttributeError):
            continue
        if isinstance(cwd, str) and cwd.startswith("/"):
            held[cwd] += 1
    for i in out:
        top = rules._fold(i["path"]).rstrip("/") + "/"
        i["chats"] = sum(n for cwd, n in held.items() if (rules._fold(cwd) + "/").startswith(top))


def _other_keys(p, old, new, changes, env, disk):
    """The settings beside the folders, one item each; the schedule in E1's words."""
    plain = [k for k in changes if k not in ("contract", "contract_version") and not _changed_keys(
        [k], FOLDER_KEYS + (() if p.broken else (ARCHIVES,)))]
    if any(k.startswith("schedule") for k in plain) and not p.broken:
        from hayfind import when
        with contextlib.suppress(config.ProfileError, KeyError, ValueError):
            told_of = when.changes(when._sched(p.seen.profile, env), when._sched(p.after, env))
            for s in told_of:
                p.items.append({"what": "schedule", "text": s})
            if told_of:                                  # a limit E1 has no sentence for is shown by its name
                plain = [k for k in plain if not k.startswith("schedule") or k in NO_SENTENCE]
    for k in plain:
        now = changes[k]["now"]
        i = {"what": "model" if k == "models.embedder" else "app" if k in APPS else "setting", "key": k, "value": now,
             "asks": not _quiet_key(k)}
        if i["what"] == "model":
            i["value"] = p.after.get(k)                  # without the key the default, and with null none at all
            i["bytes"] = _download(i["value"], env, disk) if i["value"] else None
        if i["asks"]:
            p.asks.add("key")
        p.items.append(i)


def switches_on(key, value):
    """Whether setting `key` to `value` lets hayfind find something it doesn't without it: an app, or files by name."""
    return (key in APPS or key == "names.search") and (config.at(config.defaults(), key) if value is None else value
                                                       ) is True


def _switched_on(p, i):
    """Whether the item `i` of the plan is an app, finding files by name or looking into archives, that is switched on."""
    if i["what"] == "archives":
        return i["on"]
    return i["what"] in ("app", "setting") and switches_on(i["key"], p.after.get(i["key"]))


NO_SENTENCE = ("schedule.idle_min_s", "schedule.thermal_max", "schedule.pressure_max", "schedule.heavy_needs_ac")


def _quiet_key(k):
    if k in ("schedule", "schedule.policy", "names", "scans", "order"):
        return True
    return k in QUIET


def _download(key, env, disk=True):
    """The bytes to fetch for a model, None when nobody knows, 0 when it is here (`disk` False: nobody looked)."""
    from hayfind import setup, tiers
    try:
        m = tiers.model_info(key) or {}
        fact = m.get("download") or {}
        if disk and fact.get("repo") and os.path.lexists(os.path.join(        # what setup's own check looks for
                setup.hub_cache(env), "models--" + fact["repo"].replace("/", "--"), "snapshots", fact["revision"],
                "config.json")):
            return 0
        got = setup.download_fact(key)
        return got["bytes"] if got else None
    except Exception:                                    # noqa: BLE001  (a number for the plan, never a reason to stop)
        return None


# ------------------------------------------------------------------ the plan as facts, and its words

def told(p, plan_id=None, env=None):
    """The plan as facts.py takes one: {"id", "rows": the folders of the settings now, "lines": [{"what", arguments}]}.
    lines() makes the words for Terminal of the same lines, so the person and an app never see two different plans.
    facts.PLAN has the kinds an app can be told; for one it doesn't know it says that Terminal shows more."""
    rows = []
    if p.seen.error is None and p.seen.data is not None:
        s = _settings(p.seen.data, env)
        rows = [r.path for r in s.rows if r.index is not None] if s.rows is not None else list(s.roots) + list(s.exclude)
    out = {"id": plan_id, "rows": rows, "lines": _move_facts(p) + _own_facts(p)}
    return out if p.asked is None else dict(out, asked=list(p.asked))


_IN_MOVE = ("move", "move_held", "twice", "move_opens")


def _own_facts(p):
    in_move, out = _IN_MOVE if p.first else (), []

    def say(what, **more):
        out.append(dict({"what": what}, **{k: v for k, v in more.items() if v is not None}))
    back, c = p.taken, p.count
    if back is not None and not p.broken:
        say("undoes", date=_stamp(back.at), changes=change_list(back.changes))
    for i in p.items:
        if i["what"] not in in_move:
            out += [_named(p, x) for x in _facts(i, p.back)]
    gone = p.only_here - sum(i.get("gone", 0) for i in p.items if i["what"] in in_move)
    if gone > 0:
        say("only_here", n=gone)
    if c is not None:
        for what, n in (("pages_too", c.pages), ("chats_stay", c.kept_chats), ("held", c.held), ("unsure", c.unsure)):
            if n:
                say(what, n=n)
    if "unknown" in p.asks:
        say("cannot_count")
    if back is not None and back.gone:
        say("lost", n=back.gone)
    if back is not None and back.by_hand:
        say("undoes_hand", date=_stamp(back.by_hand[0]), changes=change_list(back.by_hand[1]))
    return out


def _stamp(at):
    return at if isinstance(at, str) else at.isoformat(timespec="seconds")


def _named(p, x):
    """The line `x` with `said` where the app's request itself named its folder or its name pattern."""
    said = None
    if x["what"] in ("leaves_names", "leaves_names_in", "reads_names", "reads_names_all"):
        said = x["pattern"] if x["pattern"] in p.names else None
    elif x.get("path"):
        said = p.said.get(config.expand(x["path"]).rstrip("/"))
    return x if said is None else dict(x, said=said)


# What an item is called in a plan's lines, where nothing but its folder, number or name goes along.
_KINDS = {"leaves": "leaves_out", "inside_out": "brings_back", "earlier": "by_hand", "move_opens": "indexes",
          "opened": "indexes", "folders_in": "reads_folders", "marker_in": "reads_marked",
          "twice": "second_entries", "blind": "cannot_tell_before"}


def _facts(i, back=False):
    """The lines of one item. No words here but K1's and E1's, which come ready."""
    what, path, n = i["what"], i.get("path"), i.get("n")
    if what in ("move", "move_held"):
        return []
    kind, more = _KINDS.get(what, what), {}
    if kind == "indexes":
        if i.get("access") is False and i.get("state") in (None, "counted"):
            kind, n = "needs_access", None
        elif i.get("state") == "not_allowed" and not i.get("only_person"):
            kind, n = "not_counted", None
        elif n is not None:
            from hayfind.estimate import time_words
            more = {"time": time_words(i["seconds"]) if i.get("seconds") else None, "when": i.get("when")}
    elif what in ("inside_out", "again", "stays_in"):
        more = {"outer": i.get("inside")}
        if what == "again":
            told_why = i.get("yours") and i.get("inside") and not back
            kind, more = ("reads_again", more) if told_why else ("reads_back", {})
    elif what in ("names_out", "names_in"):
        kind = ("leaves_names" if path is None else "leaves_names_in") if what == "names_out" else (
            "reads_names_all" if path is None else "reads_names")
        more = {"pattern": i["name"]}
    elif what in ("folders_in", "marker_in"):
        more = {"pattern": i["name"]}
    elif what == "place_gone":
        more = {"old": i["old"]}
    elif what == "model":
        kind = "model" if i["value"] else "model_none"
        more = {"model": i["value"] or None, "download": round(i["bytes"] / 1e9, 1) if i.get("bytes") else None,
                "fetch": True if i["value"] and i.get("bytes") is None else None}
    elif what == "moved":
        kind = "stays_out" if i["n"] is None else "moved_again" if i["again"] else "moved_stays"
        more = {"old": i["old"]}
    elif what == "app" and i["value"] is False and i["key"] == CHATS and i.get("n") is not None:
        return [{"what": "chats_off", "n": i["n"], "pages": i["pages"]}]
    elif what == "archives":
        if i["on"] or not (n or i.get("in_archives")):
            return [{"what": "archives_on" if i["on"] else "archives_shut"}]
        kind = "archives_off"
        more = {"names": True} if i.get("names") else {}
    elif what == "app_asks":
        return [{"what": what, "n": i["n"]}] + ([{"what": "only_here", "n": i["only_here"]}] if i["only_here"] else [])
    elif what in ("app", "setting"):
        return [{k: v for k, v in (("what", what), ("key", i["key"]), ("value", i["value"]), ("n", i.get("n")))
                 if k != "n" or v is not None}]
    elif what == "earlier_rule":
        more = {"rule": i.get("rule")}
    elif what == "leads_to":
        more = {"target": i["target"]}
    elif what == "schedule":
        more = {"text": i["text"]}
    if what in ("own_row", "own_row_gone", "off_list", "later", "old_form", "stays_in",
                "cannot_tell_after"):
        n = None
    if i.get("by_text"):
        more["by_text"] = True
    if i.get("in_archives") and n is not None:
        more["in_archives"] = i["in_archives"]
    out = [{k: v for k, v in dict({"what": kind, "path": path, "n": n}, **more).items() if v is not None}]
    if i.get("state") not in (None, "counted") and kind != "not_counted":
        out.append({"what": "no_count", "path": path, "state": i["state"], "only_person": bool(i.get("only_person"))})
    if i.get("archives") and i.get("opens"):
        out.append({"what": "holds_archives", "archives": i["archives"]})
    if i.get("by"):
        out.append(dict({"what": "closed_by", "path": path}, **i["by"]))
    if i.get("chats"):
        out.append({"what": "conversations", "n": i["chats"]})
    return out


def _move_facts(p):
    """What the new list does otherwise than the old one (SETUP-18), before what the command itself does."""
    if not p.first:
        return []
    out = [{"what": "new_list"}]
    goes = [i for i in p.items if i["what"] in ("move", "move_held")]
    for i in goes:
        where = {"kind": i["path"][1:]} if i["path"].startswith("=") else {"path": i["path"]}
        if i.get("file"):
            where["file"] = True
        if i.get("in_archives"):
            where["in_archives"] = i["in_archives"]
        out.append(dict({"what": "new_list_leaves_out" if i["what"] == "move" else "held_until_now", "n": i["n"],
                         "rule": i.get("rule")}, **where))
    gone = sum(i["gone"] for i in goes)
    if gone:
        out.append({"what": "only_here", "n": gone})
    out += [{"what": "second_entries", "path": i["path"], "n": i["n"]} for i in p.items if i["what"] == "twice"]
    for i in p.items:
        if i["what"] == "move_opens":
            out += _facts(i)
    out += [{"what": "inside_stays_out", "path": inner, "outer": outer} for inner, outer in p.inside]
    return out


def _num(line, noun="document"):
    inside = line.get("in_archives") if noun == "document" else None
    return docs_words(line["n"], inside) if inside else _n(line["n"], noun) if line.get("n") else None


def _ending(line, more=""):
    """": about N documents." and what else belongs to a number; a full stop alone without one, or for 0."""
    return ": about %s.%s" % (_num(line), more) if line.get("n") else "."


def _cant_find(line, more=""):
    return ": %s can't be found any more once this is applied.%s" % (_num(line), more) if _num(line) else "."


def words(line, quote=False):
    """The line of a plan for Terminal, each name on the line it began on, in quotation marks with `quote`."""
    what, n = line["what"], line.get("n")
    path, outer = [shown(line[k], quote) if line.get(k) else None for k in ("path", "outer")]
    name = _name(line["pattern"], quote) if line.get("pattern") else None
    if what == "indexes":
        parts = ["about " + _num(line), "about %s of work" % line["time"] if line.get("time") else None,
                 line.get("when")] if n else []
        return "Indexes %s%s" % (path, ": %s." % ", ".join(x for x in parts if x) if n else ".")
    if what == "no_count":                                                                    # K1's sentence
        from hayfind.estimate import said
        text = said(line) or "not counted"
        return "  %s%s." % (text[0].upper(), text[1:])
    if what == "closed_by":
        return "  Until now it was left out by %s." % (name or outer)
    if what == "model":
        size = " %.1f GB to download, then" % line["download"] if line.get("download") else (
            " a download, hayfind doesn't know how big, then" if line.get("fetch") else "")
        return "Changes the model to %s:%s a new first index. Search uses the old one until the new one is ready." % (
            _name(line["model"], quote), size)
    if what == "archives_off":
        return _archives_off(n or 0, line.get("in_archives") or 0, line.get("names"))
    if what == "holds_archives":
        m = line["archives"]
        return "  It holds %s. The documents inside %s become searchable too; hayfind hasn't counted those." % (
            _n(m, "archive"), "it" if m == 1 else "them")
    if what == "chats_off":
        pages = ", and %s only %s to," % (_num(dict(line, n=line["pages"]), "web page"),
                                         "it links" if n == 1 else "they link") if line.get("pages") else ""
        return "Switches off Claude Code chats: searches stop finding %s%s once this is applied. hayfind keeps them, " \
               "and they're back when you switch it on again." % (_n(n or 0, "conversation"), pages)
    if what == "app":
        v = line["value"]
        found = _apps_noun(line["key"], n) if n else None
        return "Switches %s %s%s" % (
            "on" if v else "off" if v is False else "to its default", app_name(line["key"]),
            "." if v is None or not found else ": searches find %s again." % found if v else
            ": searches stop finding %s once this is applied. hayfind keeps them, and they're back when you switch it "
            "on again." % found)
    if what == "setting":
        k = line["key"]
        if k == "order.first":
            from hayfind import order
            return order.comes(line["value"], quote)
        if k == "scans.answer" and line["value"] in SCANS_SAID:                               # SETUP-22's sentence
            return "Scans: %s.%s" % (SCANS_SAID[line["value"]],
                                     " hayfind keeps your answer until it can read them." if line["value"] else "")
        if k == "names.search" and isinstance(line["value"], bool):
            return "Switches finding files by name %s." % ("on" if line["value"] else "off")
        from hayfind import when
        if when.setting(k, line["value"]):
            return when.setting(k, line["value"])
        does = "" if _quiet_key(k) else "\n" + next(s for x, s in DOES if k == x or k.startswith(x))
        return "Sets %s to %s.%s" % (_t(k), _value(line["value"], quote), does)
    if what in ("undoes", "undoes_hand"):
        return ("This takes back the change of %s: %s." if what == "undoes" else
                "It also takes back what you changed in the profile by hand on %s: %s.") % (
                    _day(line["date"]), said_changes(line["changes"], quote=quote))
    one = (n or 0) + (line.get("in_archives") or 0) == 1
    docs = _num(line) or _n(n or 0)
    return {
        "archives_on": lambda: "Looks into the archives in your folders. The documents inside them become searchable "
                               "too; hayfind hasn't counted those.",
        "archives_shut": lambda: "Stops looking into archives.",
        "archives_kept": lambda: "You had switched off looking into archives, and hayfind had kept %s. %s with this "
                                 "change." % (archives_words(n or 0, line.get("in_archives") or 0),
                                              "It goes" if one else "They go"),
        "needs_access": lambda: "Indexes %s: it needs Full Disk Access, so it waits until the index job has it." % path,
        "not_counted": lambda: "Indexes %s: not counted, macOS didn't allow it." % path,
        "brings_back": lambda: "Brings back %s, inside %s, which stays left out%s" % (path, outer, _ending(line)),
        "reads_again": lambda: "Reads %s again%s" % (
            path, _ending(line) + " You had left it out, and it's inside %s." % outer),
        "reads_back": lambda: "Reads %s again%s" % (path, _ending(line)),
        "reads_names": lambda: "Reads files and folders named %s in %s again%s You had left them out by name." % (
            name, path, _ending(line)),
        "moved_stays": lambda: "%s is now %s: its %s stay%s in the index as %s." % (
            shown(line["old"], quote), path, docs, "s" if one else "", "it is" if one else "they are"),
        "moved_again": lambda: "%s is now %s: hayfind reads its %s again. Your marks and what you told it to forget "
                               "move along." % (shown(line["old"], quote), path, docs),
        "leaves_out": lambda: "Leaves out %s%s" % (path, _cant_find(
            line, " The files themselves stay where they are.")),
        "leaves_names": lambda: "Leaves out files and folders named %s, in every folder%s" % (name, _cant_find(line)),
        "leaves_names_in": lambda: "Leaves out files and folders named %s, in %s%s" % (name, path, _cant_find(line)),
        "conversations": lambda: "%s held in this folder stay%s. To leave those out, switch the app off or leave out "
                                 "its own folder." % (_num(line, "conversation"), "s" if one else ""),
        "only_here": lambda: "%s of them exist%s only in hayfind and can't be brought back." % (
            "{:,}".format(n), "s" if one else ""),
        "lost": lambda: "%s can't be brought back: %s existed only in hayfind." % (_num(line), "it" if one else "they"),
        "by_hand": lambda: "%s left your list by hand earlier, and hayfind had kept its %s. %s with this change." % (
            path, docs, "It goes" if one else "They go"),
        "schedule": lambda: _t(line["text"]),
        "leads_to": lambda: "%s leads to %s." % (path, shown(line["target"], quote)),
        "app_asks": lambda: "Deleting %s from the index is a separate question, asked right after." % (
            "it" if one else "them"),
        "stays_out": lambda: "%s is now %s: it stays left out." % (shown(line["old"], quote), path),
        "not_there": lambda: "%s in %s: %s like any file you delete.%s" % (
            "1 of them isn't" if one else "{:,} of them aren't".format(n), path, "it goes" if one else "they go",
            "" if one else " When that's many at once, hayfind keeps them until you allow it."),
        "cannot_look": lambda: "hayfind can't look at {:,} of them now. {} until it can.".format(
            n, "It stays" if one else "They stay"),
        "place_gone": lambda: "The folder %s, where %s was, isn't there now. If it's on a drive that isn't connected, "
                              "connect it first and see whether %s is still there." % (
                                  path, shown(line["old"], quote), shown(line["old"], quote)),
        "drive_gone": lambda: "%s was a drive, and it isn't there now. If it's only not connected, connect it first "
                              "and see whether it still has that name." % path,
        "forgotten_go": lambda: "%s in %s can't be found any more: you had told hayfind to forget %s." % (
            _n(n), path, "it" if one else "them"),
        "order_moved": lambda: "The order you chose for the first index names %s from now on." % path,
        "reads_names_all": lambda: "Reads files and folders named %s in every folder again. You had left them out by "
                                   "name." % name,
        "stays_in": lambda: "%s is inside it and stays indexed, because it has a row of its own." % path,
        "reads_folders": lambda: "Reads folders named %s again, wherever they are in your folders." % name,
        "reads_marked": lambda: "Reads folders again that have a file named %s in them." % name,
        "model_none": lambda: "Switches search by meaning off: hayfind then finds exact words only.",
        "own_row": lambda: "%s is indexed already, and gets a row of its own." % path,
        "own_row_gone": lambda: "%s loses its own row and stays indexed with the folder it's in." % path,
        "off_list": lambda: "%s goes off your list and stays left out with the folder it's in." % path,
        "cannot_tell_after": lambda: "%s goes off your list. Whether it's indexed after that, hayfind can't say here: "
                                     "no index run has looked at every folder of your list yet." % path,
        "old_form": lambda: "Your folder list goes back to its old form. What only the new list leaves out is read "
                            "again.",
        "later": lambda: "hayfind can't look at %s now. What it holds from there stays for now, and goes once the "
                         "folder can be opened." % path,
        "cannot_tell_before": lambda: "hayfind couldn't look at %s of these just now, so it can't say whether they were "
                                      "left out before." % _num(line),
        "goes_too": lambda: "%s in %s can't be found any more either." % (_num(line), path),
        "earlier_rule": lambda: "%s in %s %s left out already, and hayfind had kept %s with this change." % (
            _num(line), path, "was" if one else "were", "it. It goes" if one else "them. They go"),
        "second_entries": lambda: "%s was in the index twice: %s, each file stays once." % (path, _seconds(line)),
        "pages_too": lambda: "%s only these conversations link to %s too." % (
            _num(line, "web page"), "goes" if one else "go"),
        "chats_stay": lambda: "%s stay%s although the folder is left out: hayfind has the only copy." % (
            _num(line, "conversation"), "s" if one else ""),
        "held": lambda: "%s of all these %s left out only by a marker file or a link that changed. When that's many at "
                        "once, hayfind keeps them for now." % ("{:,}".format(n), "is" if one else "are"),
        "unsure": lambda: "hayfind can't look at the place of %s now. %s, and what is left out goes once it can." % (
            _num(line), "It stays" if one else "They stay"),
        "cannot_count": lambda: "The index can't be read now, so hayfind can't say how many documents go, or how many "
                                "of them exist only there.",
    }[what]()


def scans_line(answer):
    """scans.answer on the page and in setup's plan."""
    return SCANS_SAID[answer] + {"none": "", None: ". hayfind can't read them yet"}.get(
        answer, ", once hayfind can read them")


def _seconds(line):
    return "1 second entry goes" if line["n"] == 1 else "{:,} second entries go".format(line["n"])


def app_name(key):
    """An app as a line names it: its own words for a built-in one, a plug-in by the name of its source."""
    return APPS.get(key) or _t(key.split(".", 1)[-1])


def _apps_noun(key, n):
    return _n(n, {CHATS: "conversation", "sources.apple_notes": "note", "sources.apple_reminders": "reminder"}.get(
        key, "document"))


def _table(rows):
    """Folder, number and reason in columns, each on a line of its own."""
    a, b = (max(len(r[i]) for r in rows) for i in (0, 1))
    return ["  %s   %s   %s" % (r[0].ljust(max(a, 27)), r[1].ljust(max(b, 13)), r[2]) for r in rows]


RULES = {"default": "left out by default from now on", "hidden": "left out by default from now on",
         "tool_folder": "left out by default from now on"}


def _move_lines(facts, quote=False):
    """SETUP-18, of _move_facts()'s lines."""
    out = ["This is the first change to your folders since the upgrade. hayfind puts your folders and what you leave "
           "out into one list. That list does some things differently.", ""]
    by = collections.defaultdict(list)
    for x in facts:
        by[x["what"]].append(x)
    goes = [x for x in facts if x["what"] in ("new_list_leaves_out", "held_until_now")]
    opens = [x for x in facts if x["what"] in ("indexes", "needs_access", "not_counted", "no_count")]

    def name(x):
        return x["kind"] if x.get("kind") else shown(x["path"], quote)
    if goes:
        out.append("Can't be found any more once this is applied:")
        out += _table([(name(x), _num(x) or _n(0), RULES.get(x["rule"], "left out by the new rules")
                        if x["what"] == "new_list_leaves_out" else
                        "you had left it out before, and hayfind had kept %s to be safe" % (
                            "it" if (x["n"] or 0) + (x.get("in_archives") or 0) == 1 else "them")) for x in goes])
        out += [words(x) for x in by["only_here"]] + [""]
    if by["second_entries"]:
        out.append("In your list twice until now, so its files were in the index twice:")
        out += _table([(name(x), "", _seconds(x) + ", each file stays once") for x in by["second_entries"]]) + [""]
    if opens:
        out.append("Indexed from now on, because the new list doesn't leave it out:")
        out += ["  " + words(x, quote) for x in opens] + [""]
    for x in by["inside_stays_out"]:
        out += ["You index %s, which is inside %s, a folder you leave out. It wasn't indexed until now, and that stays "
                "so. To index it: hayfind locations include %s" % (
                    shown(x["path"], quote), shown(x["outer"], quote), _arg(x["path"])), ""]
    if len(facts) > 1:
        out.append("Everything else stays as it is.")
        keep = [x["path"] for x in by["new_list_leaves_out"] if x.get("path") and not x.get("file")]
        if keep:
            out.append("To keep one of the folders above: hayfind locations add " + (
                _arg(keep[0]) if len(keep) == 1 else "PATH"))
    else:
        out.append("Nothing else changes.")
    out += ["If you ever go back to 0.1.6, copy %s over your profile first." % shown(
        os.path.join(config.state_home(), "profile-for-0.1.6.json")), ""]
    return out


def lines(p):
    """The whole plan in words, without the head and the foot: of told()'s lines and nothing else."""
    out = _move_lines(_move_facts(p), p.quote) if p.first else []
    for x in _own_facts(p):
        for s in words(x, p.quote).split("\n"):
            out.append(s if x["what"] == "undoes" else "  " + s)
    return out


def _opening_names(items, quote=False, most=10):
    """What these items open, in a few words: "~/Private, files and folders named *.log in ~/Documents"."""
    out = []
    for i in items[:most]:
        what = {"names_in": "files and folders named %s", "folders_in": "folders named %s",
                "marker_in": "folders with a file named %s"}.get(i["what"])
        where = shown(i["path"], quote) if i.get("path") else None
        name = what % _name(i["name"], quote) if what else None
        out.append("%s in %s" % (name, where) if name and where else name or where)
    return ", ".join(out) + (" and %d more" % (len(items) - most) if len(items) > most else "")


def question(p):
    m = p.only_here
    gone = "%s of these documents exist%s only in hayfind and will be gone for good. " % (
        "{:,}".format(m), "s" if m == 1 else "") if m and not p.back else ""
    more = "This also reads what your command doesn't name: %s. " % _opening_names(p.beyond) if p.beyond else ""
    return gone + more + ("Take it back? [y/N] " if p.back else "Go on? [y/N] ")


def _columns(s):
    """How many columns of a terminal `s` takes at most."""
    return sum(2 if unicodedata.east_asian_width(c) in "WFA" else 1 for c in s)


def _cut(s, most=70, end=25):
    """`s`, or its begin and its end where it takes more than `most` columns."""
    if _columns(s) <= most:
        return s
    a, b = 0, len(s)
    while _columns(s[:a + 1]) <= most - end - 3:
        a += 1
    while _columns(s[b - 1:]) <= end:
        b -= 1
    return s[:a] + "..." + s[b:]


OPENS_MOST = 10                            # openings an app may ask for in one plan, and folders the foot names


def _openings_foot(p):
    """What a long plan opens, once more, right above the question: a name an app wrote can be so long, or its folders
    so many, that the first lines are off the screen. So a long name is cut in the middle here, and what weighs most
    comes first: an app and finding files by name, then folders, then names that were left out."""
    said = reads_now(p)
    if not said or sum(1 + _columns(x) // 80 for x in lines(p)) <= 12:               # a small window has 24 lines
        return []
    return ["", said]


def reads_now(p):
    """What the plan opens, in one sentence, "" when it opens nothing."""
    opens = [i for i in p.items if i.get("opens") and i["what"] != "old_form"]
    opens.sort(key=lambda i: i["what"] in ("names_in", "folders_in", "marker_in"))
    on = ["what lies in archives" if i["what"] == "archives" else APPS.get(i["key"], "the names of files it can't read")
          for i in p.items if _switched_on(p, i)]
    if not (opens or on):
        return ""
    names = on + [_cut(_opening_names([i], p.quote)) for i in opens[:OPENS_MOST]]
    more = len(on) + len(opens) - len(names)
    return "It reads from now on: %s%s." % (", ".join(names), " and %d more" % more if more else "")


# ------------------------------------------------------------------ the question

class Stopped(Exception):
    """Ctrl-C, or the end of the input at a question whose "no" doesn't end the command: nothing was changed."""


class Terminal(object):
    """The person's terminal, opened by its name: what stdin and stdout are doesn't matter, and nothing a program puts
    into either is an answer. Sorry when there is none."""

    def __init__(self, refusal):
        try:
            self.fd = os.open("/dev/tty", os.O_RDWR | os.O_NOCTTY | os.O_CLOEXEC)
        except OSError:
            raise Sorry(refusal)
        if not os.isatty(self.fd):
            os.close(self.fd)
            raise Sorry(refusal)

    def __enter__(self):
        return self

    def __exit__(self, *_a):
        os.close(self.fd)

    def show(self, text):
        data = text.encode("utf-8", "replace")
        while data:
            data = data[os.write(self.fd, data):]

    def ask(self, text, stop=False):
        """True for y or yes, typed after the question stood there. Enter alone, end of file and Ctrl-C mean no; with
        `stop` the last two raise Stopped, for a question after which the command goes on."""
        import termios
        was = termios.tcgetattr(self.fd)
        now = list(was)
        now[3] |= termios.ICANON | termios.ECHO | termios.ISIG       # a whole line that the person can see
        self.show(text)
        termios.tcsetattr(self.fd, termios.TCSAFLUSH, now)           # and what was typed before it is thrown away
        try:
            got, long = b"", False
            while not got.endswith(b"\n"):
                more = os.read(self.fd, 256)
                if not more:
                    raise KeyboardInterrupt
                got = got + more
                got, long = got[-256:], long or len(got) > 256       # the end of a long line is no answer
            return not long and got.strip().lower() in (b"y", b"yes")
        except KeyboardInterrupt:
            self.show("\n")
            if stop:
                raise Stopped()
            return False
        finally:
            termios.tcsetattr(self.fd, termios.TCSANOW, was)


def no_terminal_opens(p, typed):
    return ("This also reads what the command doesn't name (%s), so hayfind asks you first, and there is no terminal to "
            "ask in. Run it in Terminal: %s" % (_opening_names(p.beyond), typed))


def no_terminal(typed):
    return "This asks you before it changes anything, and there is no terminal to ask in. Run it in Terminal: %s" % typed


# ------------------------------------------------------------------ before the first write in the new form

def _version(text):
    m = re.match(r"(\d+)\.(\d+)\.(\d+)(.*)", text or "")
    if not m:
        return (0, 0, 0, 0)
    return tuple(int(x) for x in m.groups()[:3]) + (0 if re.match(r"\.?(dev|a|b|rc)", m.group(4)) else 1,)


def _package(folder):
    """(version, whether it can read the new folder list) of the hayfind package in `folder`."""
    try:
        with open(os.path.join(folder, "__init__.py"), encoding="utf-8") as f:
            m = re.search(r"^__version__ = ['\"]([^'\"]+)", f.read(), re.M)
    except (OSError, ValueError):
        return None, False
    return (m.group(1) if m else None), all(os.path.isfile(os.path.join(folder, x))
                                            for x in ("locations.py", "profile_store.py"))


def _job_packages(env):
    """The package folder each installed index and freshness job runs from."""
    import plistlib
    from hayfind import setup
    folder, out = setup.agents_dir(env), []
    try:
        names = os.listdir(folder)
    except OSError:
        return out
    for name in sorted(names):
        if not name.endswith((".index.plist", ".freshness.plist")):
            continue
        try:
            with open(os.path.join(folder, name), "rb") as f:
                args = plistlib.load(f).get("ProgramArguments") or []
        except Exception:                                # noqa: BLE001  (somebody else's file, or a broken one)
            continue
        for a in args:
            if isinstance(a, str) and os.path.basename(a) in setup.JOB_SCRIPTS.values():
                out.append(os.path.dirname(os.path.dirname(a)))
    return out


def check_jobs(env=None):
    """Sorry unless every installed job runs a hayfind that can read the new list (F4). A deployed copy that is older is
    deployed again first."""
    from hayfind import __version__, setup
    env = dict(os.environ) if env is None else env
    code = os.path.join(config.state_home(env), "code", "hayfind")
    for turn in (0, 1):
        old = None
        for folder in _job_packages(env):
            version, fits = _package(folder)
            if not fits or _version(version) < _version(__version__):
                old = (folder, version)
                break
        if old is None:
            return
        if turn or os.path.realpath(old[0]) != os.path.realpath(code):
            break
        setup.deploy(env)
    raise Sorry("Nothing was changed: the index job still runs hayfind %s, which can't read the new folder list. Run "
                "`hayfind setup --load all`, then this again." % _t(old[1] or "0.1.6"))


# ------------------------------------------------------------------ carrying it out

def written(p, env=None):
    """Do the settings on the disk have what the plan `p` changes?"""
    try:
        now = store.read(env=env)
    except OSError:
        return False
    if not p.changes:
        return now.digest != p.seen.digest
    have = store.difference(p.seen.data or {}, now.data or {})
    return all(have.get(k) == v for k, v in p.changes.items())


def carry_out(p, who, typed, say=print, env=None, gate=None, wrote=None, wait=None):
    """Writes the profile of a plan the person said yes to, and takes out what it leaves out. Returns removal.Applied,
    or None when nothing had to be taken out. Stopped when the person stops it before anything was changed.

    A folder list in the new form is written first: the yes stands in the settings then, and whatever stops this process
    afterwards, the next index run takes out the rest. A run in the old form takes many at once only with a person's
    word, which that form can't hold. So an undo to it has the documents taken out first and the settings written after:
    whatever stops it in between, the old settings are there and the next index run reads those documents again.

    For a caller with a limit on its time: gate() runs right before the settings are written, with their lock held, and
    whatever it raises leaves them as they are; wrote() runs once they are written; `wait` is how many seconds what goes
    may wait for an index run to stop."""
    if "models.embedder" in p.changes and not p.broken:
        from hayfind import models as M
        M.keep_main()                                    # searches keep the space they use until the new one is whole
    if p.new.get("locations") is not None and (p.first or p.broken or p.back):
        check_jobs(env)

    def change(_old):
        if gate is not None:
            gate()
        return copy.deepcopy(p.new)

    def write():
        try:
            return store.mutate(change, who, seen=p.seen, yes=p.rules, env=env, only_listed=p.listed_only,
                                broken=p.broken or p.back)
        except store.Changed as e:
            raise Sorry(e.text(typed))
    if p.move:
        return _carry_move(p, write, say, env)
    name = next((shown(i["path"], p.quote) for i in p.items if i.get("closes") and i.get("path") and i["path"][0] == "/"),
                None) or "it"

    def busy(what):
        say({"busy": "An index run is busy. Waiting for it to stop, then %s is taken out.",
             "old": "An index run from before the upgrade is still busy. Waiting until it's done, then %s is taken "
                    "out."}[what] % name)
    old_form, took = p.rules and p.new.get("locations") is None, (0, 0, 0)
    try:
        if old_form and not p.broken:
            got, took = _take_out_old(p, _rules(p.seen.data or {}, env), busy, env, write)
        else:
            got = write()
    except KeyboardInterrupt:                            # each can wait seconds for another program
        if written(p, env):
            raise
        raise Stopped() from None
    if wrote is not None:
        wrote()
    if (p.changes.get("suggest.share") or {}).get("now") == "names" or p.learn:
        _learn(env)
    if not p.rules:
        return None
    _note_gone(got, p, env)
    from hayfind import removal as R
    done = R.Applied(False, 0, 0, {}, 0, 0)
    with contextlib.suppress(KeyboardInterrupt):         # while it waits for a run: the settings are written by now
        if old_form and p.broken:                        # nothing can be taken out by a profile that can't be used
            took = None
            took = _take_out_old(p, _rules(p.new, env), busy, env)[1]
        done = R.apply_now(wait, say=busy)
    if took is None:                                     # a run in the old form leaves many at once to a person
        say("Your settings are saved, but %s isn't taken out yet, and a search may still find it. Once no index run is "
            "busy, run `hayfind collect --allow-deletes`." % name)
        return done
    if not done.done:
        say("Your settings are saved, but %s isn't taken out yet. The next index run does it. Until then a search may "
            "still find it." % name)
        return done
    return done._replace(docs=done.docs + took[0], in_archives=done.in_archives + took[1], pages=done.pages + took[2])


def _carry_move(p, write, say, env):
    """carry_out() for a folder that was moved: the settings and what the index has of it change while nothing else can
    run (moving.py), and then what the rules leave out at the new place goes as always."""
    from hayfind import moving
    from hayfind import removal as R

    def busy(what):
        say({"busy": "An index run is busy. Waiting for it to stop, then the folder is carried over.",
             "old": "An index run from before the upgrade is still busy. Waiting until it's done, then the folder is "
                    "carried over."}[what])
    try:
        with R.make_way(None, busy), _no_ctrl_c() as begin:
            if any(i["what"] == "moved" and i["again"] for i in p.items) and not moving.allowed(p.move):
                raise Sorry("Nothing was changed: the new folder's name looks as if it had a password or a key in it, "
                            "and hayfind indexes nothing with such a name.")
            begin()
            got = moving.carry(p.move, write if p.changes else None)
    except KeyboardInterrupt:
        raise Stopped()
    from hayfind import common as C
    from pathlib import Path
    C.ROOT_PATHS = tuple(Path(x) for x in p.after.get("id_roots") or ())     # for what goes now: its files' places
    C.FIRST_ROOT = C.ROOT_PATHS[0] if C.ROOT_PATHS else C.FIRST_ROOT
    if got is not None:
        _note_gone(got, p, env)
    with contextlib.suppress(KeyboardInterrupt):
        return R.apply_now(say=busy)
    return R.Applied(False, 0, 0, {}, 0, 0)


def _learn(env):
    """An app may see real names from now on: facts.py looks once which rows are folders, since a file's name never goes
    out. Nothing while there is no facts.py. What fails here leaves such a row a number, so it stops nothing."""
    with contextlib.suppress(Exception):
        from hayfind import facts
        facts.learn(env)


def _take_out_old(p, before, busy, env, write=None):
    """Takes out what an undo to the old form leaves out, from the list of file names too: (what `write` gave, (the
    number of documents, that of files in archives, that of web pages)). Asked again now, by the rules, and left where the
    disk doesn't say. With `write`, which writes the settings, everything happens while no index run can begin, and
    nothing at all when the settings are others by now."""
    from hayfind import common as C
    from hayfind import removal as R
    from hayfind.readers import names
    with R.make_way(None, busy):
        n = 0, 0, 0
        if write is not None and store.read(env=env).digest != p.seen.digest:
            return write(), n                            # which says so
        with _no_ctrl_c() as begin:
            if C.P.index_db.exists():
                db = C.open_index()
                try:
                    ids = [d for d, _s, _n, _p, _e, why, _g in _going(R.rules_of(p.after), before, db)
                           if why != R.UNSURE]
                    # The names first: they are read again by themselves if nothing comes after this. begin() is asked
                    # right before one goes.
                    names.step(db, R.rules_of(p.after), stop=begin, listed=names.Listed(p.after))
                    begin()
                    if ids:
                        gone = R.remove(db, ids, pages_too=True)
                        n = gone.docs - gone.pages - gone.members, gone.members, gone.pages
                        C.bump(db, "index_gen")
                        db.commit()
                finally:
                    db.close()
            begin()
            try:
                return write() if write is not None else None, n
            except (Sorry, store.Refused, store.Busy, config.ProfileError, OSError) as e:
                if not any(n):
                    raise
                raise Sorry("%s hayfind had taken out %s by then. The next index run reads what your settings still "
                            "have." % (e, docs_words(*n[:2])))


@contextlib.contextmanager
def _no_ctrl_c():
    """Gives a function that has Ctrl-C do nothing from its call to the end of the block."""
    import signal
    was = []

    def begin():
        if not was:
            with contextlib.suppress(ValueError):        # not the main thread, which alone gets the signal
                was.append(signal.signal(signal.SIGINT, signal.SIG_IGN))
    try:
        yield begin
    finally:
        if was:
            signal.signal(signal.SIGINT, was[0])


def _gone_file(env):
    return os.path.join(store.folder("plans", env, make=False), "gone.json")


def _note_gone(got, p, env):
    """Keeps how many documents went for good with this change, for `config undo` to say."""
    if not p.only_here or got.id is None:
        return
    with contextlib.suppress(OSError, ValueError):
        kept = _gone(env)
        kept[got.id] = p.only_here
        store.folder("plans", env)
        store._put(_gone_file(env), store._text(dict(list(kept.items())[-store.KEEP:])))


def _gone(env):
    try:
        got = json.loads(store._bytes(_gone_file(env)) or b"{}")
        return {k: v for k, v in got.items() if isinstance(v, int)} if isinstance(got, dict) else {}
    except (OSError, ValueError):
        return {}


LOOKING = "Looking at your folders. This can take a while.\n"


def _looking(make):
    """make(), and a line on the person's screen when it takes longer than a second: it asks the disk about every folder
    of the settings and of the plan, and one that a server or iCloud holds can take long to answer."""
    if sys.stderr is None or not sys.stderr.isatty():
        return make()
    over = threading.Event()

    def say():
        if not over.wait(1.0):
            with contextlib.suppress(OSError):
                os.write(2, LOOKING.encode("ascii"))
    t = threading.Thread(target=say, daemon=True)
    t.start()
    try:
        return make()
    finally:
        over.set()
        t.join()


def run(make, who, typed, apply=False, always=False, done=None, refusal=None, head=None, foot=None, env=None,
        before=None, failed=None):
    """A command's whole way. `make()` works the plan out, and does so again after the question. `typed` is the command
    without --apply. `always`: it asks each time, so there is no form that only shows. `done(plan, applied)` gives the
    closing lines. `before()` runs right before the settings are written. `failed(plan, error)` gives the
    sentence for an OSError; the plan is None when there was none yet. Returns the exit code."""
    from hayfind.cli import EXIT_NONE, EXIT_OK, EXIT_REFUSED, die
    again, p = typed if always else typed + " --apply", None
    try:
        p = _looking(make)
        if p.nothing:
            if apply and p.learn:                        # a folder may have come since the names were allowed
                _learn(env)
            print("Nothing to change.")
            return EXIT_OK
        if not apply and not always:
            _print(["Nothing has changed yet.", ""] + lines(p) + ["", "To do it: " + again])
            return EXIT_OK
        if p.first:
            check_jobs(env)
        if always or p.asks:
            with Terminal(refusal or (no_terminal_opens(p, again) if p.beyond else no_terminal(again))) as tty:
                for turn in range(ROUNDS):
                    top = head(p) if head else ["Nothing has changed yet.", ""]
                    tty.show("\n".join(top + lines(p) + (foot(p) if foot else []) + ["", ""]))
                    if not tty.ask(question(p)):
                        print("Nothing was changed.")
                        return EXIT_NONE
                    now = make()
                    if now.seen.digest != p.seen.digest:
                        raise Sorry(store.Changed.text(again))
                    if p.same_as(now):
                        p = now
                        break
                    p = now
                    tty.show("\nThis changed while the question was open. Here it is again.\n\n")
                else:
                    raise Sorry("Nothing was changed: the index is changing right now. Run it again in a moment: %s"
                                % again)
        else:
            _print(lines(p) + [""])
        if before:
            before()
        applied = carry_out(p, who, again, env=env)
        if applied is None or applied.done:
            _print(done(p, applied) if done else said_done(p, applied))
        return EXIT_OK
    except Stopped:
        print("Nothing was changed.")
        return EXIT_NONE
    except Sorry as e:
        return die(e.code, str(e))
    except (store.Refused, store.Busy, config.ProfileError, OSError) as e:
        if failed and isinstance(e, OSError):
            _print([failed(p, e)])
            return EXIT_REFUSED
        return die(EXIT_REFUSED, str(e))


def _print(out):
    from hayfind.cli import term_text
    print(term_text("\n".join(out)))


UNDO = "`hayfind config undo` shows how to take this back."


def went(applied):
    """What a change took out, in words, "" for nothing: documents, files in archives and web pages."""
    n, inside, pages = (applied.docs, applied.in_archives, applied.pages) if applied else (0, 0, 0)
    out = [docs_words(n, inside)] * bool(n + inside) + [_n(pages, "web page")] * bool(pages)
    return (out[0].replace(" and ", ", ") if n and inside and pages else out[0]) + " and " + out[1] if len(
        out) == 2 else "".join(out)


def said_done(p, applied, back=UNDO):
    """The closing lines. `back`: how it's taken back, "" for what can't be."""
    what = went(applied)
    one = applied and applied.docs + applied.in_archives + applied.pages == 1
    out = [" ".join(["Done."] + ["%s can't be found any more. A later index run also cleans %s text out of hayfind's "
                                 "files." % (what, "its" if one else "their")] * bool(what) + [
                                     back] * bool(back))]
    if applied and sum(applied.held.values()):
        out.append("%s stay for now: only a marker file or a link that changed leaves them out, and they're many at "
                   "once." % _n(sum(applied.held.values())))
    return out


# ------------------------------------------------------------------ the folder commands

def _path(text):
    """The path a person typed, whole: ~ and what is relative to the folder they're in."""
    return os.path.abspath(config.expand(text))


def _typed(verb, path, *more):
    return " ".join(["hayfind", verb, _arg(path)] + [m for m in more if m])


def _never(path):
    return "hayfind never reads %s, and no setting changes that." % shown(path)


def _marker(rules, folder, path):
    return "There's a file named %s in %s, so %s stays left out. Remove that file first, then run this again." % (
        _t(rules.s.marker), shown(folder), shown(path))


def _can_index(path, p, env):
    """Sorry when `path` still isn't read although the plan gives it a row."""
    from hayfind import locations as L
    from hayfind import setup
    rules = _rules(one_list(p.new, env)[0], env)
    here = rules.follow(path)
    if here.refused:
        raise Sorry(_never(path))
    if here.kind == "file":
        raise Sorry("%s is a file, and hayfind indexes folders. To index this file, add the folder it's in: %s. A "
                    "single file can only be left out." % (shown(path), shown(os.path.dirname(path))))
    if here.kind is None and not here.error:
        raise Sorry("There's no folder %s." % shown(path))
    a = rules.read(here.stored, is_dir=True)
    if a.known and not a.yes:
        if a.rule == L.MARKER:
            raise Sorry(_marker(rules, a.folder, path))
        if a.rule == L.PATTERN:
            raise Sorry("%s stays left out: you leave out names like %s." % (shown(path), _t(a.pattern)))
        raise Sorry(_never(path))
    return setup.root_access(path, env)


def _when(p, path, needs, env):
    """Fills in when the folder will be read, for the plan's line and the last one: the end of "is read ..."."""
    from hayfind import overview, when
    end = "within 15 minutes"
    with contextlib.suppress(config.ProfileError, OSError, ValueError, KeyError, TypeError):
        end = when.new_files(when.look(env))
    access = None
    if needs and "/" in needs or needs and "volume" in needs:
        with contextlib.suppress(Exception):             # nobody knows is an answer too
            db = overview._index()
            try:
                access = overview._access(db) if db is not None else None
            finally:
                if db is not None:
                    db.close()
    for i in p.items:
        if i.get("opens"):
            i["when"], i["access"] = end, access["ok"] if access else None
    p.when = "once the index job has Full Disk Access" if access and not access["ok"] else end
    return p


def _added(path):
    def done(p, applied):
        out = ["Added. %s is read %s." % (shown(path), p.when)]
        return out + ([said_done(p, applied)[0]] if went(applied) else [UNDO])
    return done


def _folder_command(ops, path, typed, a, verb, always=False, opens=False, names=False, env=None):
    env = dict(os.environ) if env is None else env
    keep = []

    def make():
        p = build(ops, env, keep=tuple(keep), always=always, names=names)
        if opens:
            needs = _can_index(path, p, env)
            _when(p, path, needs, env)
        return p
    if a.apply:
        try:
            keep += _ask_inside(ops, env)
        except Stopped:
            from hayfind.cli import EXIT_NONE
            print("Nothing was changed.")
            return EXIT_NONE
        except (Sorry, config.ProfileError, OSError, ValueError):
            pass
    done = _added(path) if opens else None
    return run(make, "hayfind " + verb, typed, apply=a.apply, done=done, env=env)


def _ask_inside(ops, env):
    """The first move meets a folder of the list inside one that is left out: the person decides, in the terminal.
    Without one it stays unread, as it was."""
    data = store.read(env=env).data
    if not data or data.get("locations") is not None:
        return []
    answering(env, data)
    keep, pairs = [], one_list(data, env)[1]
    if pairs:
        with Terminal("") as tty:
            for inner, outer in pairs:
                if tty.ask("You index %s, which is inside %s, a folder you leave out. Until now %s wasn't indexed. "
                           "Index it from now on? [y/N] " % (shown(inner), shown(outer), shown(inner)), stop=True):
                    keep.append(inner)
    return keep


def cmd_locations_add(a):
    path = _path(a.path)
    typed = _typed("locations add", path, "--exclude" if a.exclude else "",
                   *["--skip=" + shlex.quote(_c(g)) for g in a.skip or ()])
    if a.exclude and a.skip:
        from hayfind.cli import EXIT_USAGE, die
        return die(EXIT_USAGE, "--skip leaves out files by name in a folder that is indexed; --exclude leaves out the "
                               "whole folder. Use one of them.")
    return _folder_command([put_row(path, not a.exclude, a.skip or None)], path, typed, a, "locations add",
                           opens=not a.exclude)


def cmd_exclude(a):
    line = getattr(a, "line", None) or "exclude"
    if getattr(a, "name", None) is not None:
        return _folder_command([leave_out_names(a.name)], None, "hayfind exclude --name " + shlex.quote(_c(a.name)), a,
                               "exclude")
    path = _path(a.path)
    return _folder_command([put_row(path, False)], path, _typed(line, path), a, line)


def cmd_locations_include(a):
    path = _path(a.path)
    return _folder_command([put_row(path, True)], path, _typed("locations include", path), a, "locations include",
                           opens=True)


def _row(path, env=None):
    """(the profile's object with one list, the row for `path` in it or None)."""
    seen = store.read(env=env)
    if seen.error is not None:
        raise seen.error
    answering(env, seen.data or {}, paths=[path])
    data = one_list(seen.data or {}, env)[0]
    rules = _rules(data, env)
    here = rules.follow(path)
    for r in data["locations"]:
        there = rules.follow(config.expand(str(r.get("path")), env))
        if there.stored == here.stored or rules._same(here.stored, here.key, there):
            return data, r
    return data, None


def _not_in_list(path):
    return Sorry("%s isn't in your list. `hayfind locations` shows it." % shown(path))


def _wrapped(fn):
    """A command body whose own look at the profile may fail."""
    def body(a):
        from hayfind.cli import EXIT_REFUSED, die
        try:
            return fn(a)
        except Sorry as e:
            return die(e.code, str(e))
        except (store.Refused, store.Busy, config.ProfileError, OSError) as e:
            return die(EXIT_REFUSED, str(e))
    body.__name__, body.__doc__ = fn.__name__, fn.__doc__
    return body


@_wrapped
def cmd_locations_remove(a):
    path = _path(a.path)
    _data, row = _row(path)
    if row is None:
        raise _not_in_list(path)
    return _folder_command([drop_row(path)], path, _typed("locations remove", path), a, "locations remove",
                           always=row.get("index") is False)


@_wrapped
def cmd_locations_set(a):
    path = _path(a.path)
    _data, row = _row(path)
    if row is None:
        raise _not_in_list(path)
    index = skip = None
    for key, value in a.settings:
        if key == "index" and value.lower() in ("on", "off", "true", "false"):
            index = value.lower() in ("on", "true")
        elif key == "skip":
            skip = [g.strip() for g in value.split(",") if g.strip()]
        else:
            raise Sorry("a folder has two settings: index=on or index=off, and skip=GLOB, with commas between several "
                        "names and nothing after the equals sign for none", 2)
    typed = _typed("locations set", path, *[shlex.quote(_c("%s=%s" % kv)) for kv in a.settings])
    return _folder_command([put_row(path, index, skip)], path, typed, a, "locations set", opens=index is True,
                           names=True)


# ------------------------------------------------------------------ one setting

def value_of(key, text):
    """The value `text` stands for, by the setting's own types. Sorry for one it can't have."""
    _pat, field = config.schema_entry(key)
    types, word = field.types, text.strip()
    if key == "order.first":
        return _first_of(text)
    if "bool" in types and word.lower() in ("on", "off", "true", "false"):
        return word.lower() in ("on", "true")
    if "null" in types and word.lower() in ("null", "none", ""):
        return None
    if ("int" in types or "number" in types) and re.match(r"-?\d+(\.\d+)?\Z", word):
        return int(word) if "." not in word else float(word)
    if "list" in types or "object" in types:
        with contextlib.suppress(ValueError):
            return json.loads(word)
        if "list" in types:
            return [x.strip() for x in word.split(",") if x.strip()]
    if "str" in types:
        return text
    raise Sorry("%s can't be %s: it takes %s" % (_t(key), _t(text), " or ".join(
        {"bool": "on or off", "int": "a whole number", "number": "a number", "list": "a list", "object": "a JSON object",
         "null": "none"}.get(t, t) for t in types)), 2)


def _first_of(text):
    """order.first as somebody typed it. Sorry says which entry is wrong, by its number."""
    from hayfind import order
    try:
        value = order.parse(text)
    except ValueError:
        raise Sorry("The quotation marks in order.first don't match up. Write it like this: %s" % FIRST_LIKE, 2)
    bad = order.wrong(value)
    if bad:
        raise Sorry("order.first %s. %s" % (
            bad, "A folder with a comma in its name goes in quotation marks: " + FIRST_LIKE if "," in text and " must be "
            in bad else "Nothing after the equals sign brings back the suggested order."), 2)
    return value


FIRST_LIKE = """hayfind config set 'order.first="~/Letters, old", notes'"""


@_wrapped
def cmd_config_set(a):
    key, text = a.setting
    for name, command in ELSEWHERE:
        if key == name or key.startswith(name + "."):
            raise Sorry("`hayfind config set` doesn't change %s. This does: %s" % (_t(key), command))
    if key in ("contract", "contract_version") or config.schema_entry(key)[1] is None:
        raise Sorry("There's no setting %s. `hayfind config --advanced` lists them." % _t(key), 2)
    if key == "models.embedder":
        a.name = text.strip()
        return cmd_set_embedder(a)
    short = {"schedule.big": "big", "schedule.new": "new", "schedule.night": "night",
             "schedule.light_on_battery": "battery", "schedule.quiet_hours": "quiet"}.get(key)
    if short:                                            # E1's words, its checks and its refusals
        from hayfind import when
        a.settings = [(short, {"true": "on", "false": "off", "null": "none"}.get(text.strip().lower(), text))]
        return when.schedule_set(a)
    value = value_of(key, text)
    typed = "hayfind config set " + shlex.quote(_c("%s=%s" % (key, text)))
    return run(lambda: build([set_key(key, value)]), "hayfind config set", typed, apply=a.apply)


def _fits(seen, name):
    """Sorry unless this Mac's tier offers the model `name` and its memory can run it."""
    from hayfind import cmd_tier, tiers
    if seen.error is not None:
        raise seen.error
    memsize = tiers.memsize_bytes()
    try:
        tier = tiers.tier_of(seen.profile.get("tier"))
        tier["embedder"], tier["embedder_options"] = tiers.embedder_for(tier["tier"], memsize)
        cmd_tier._fitting(copy.deepcopy(seen.data), tier, name, memsize)
    except (ValueError, KeyError, TypeError) as e:
        raise Sorry(str(e), 2)


def cmd_set_embedder(a):
    """`models set embedder NAME`: one of the models this Mac's tier offers and its memory can run."""
    def make():
        seen = store.read()
        if seen.error is not None:
            raise seen.error
        _fits(seen, a.name)
        return build([set_key("models.embedder", a.name)], seen=seen)
    return run(make, "hayfind models set embedder", "hayfind models set embedder " + shlex.quote(_c(a.name)),
               apply=a.apply)


# ------------------------------------------------------------------ prepared plans

TAKE_BACK = [{"op": "undo"}]               # the steps of a prepared `config undo`: the last change, whatever it is


def _app_words(ops):
    """(the steps without `said`, {folder: said}, the name patterns they write). A step that names a folder may carry
    the words the app used for it (F3, Documents, a path); they're for the answer to that app and are never saved. For
    order.first `said` is a list, one for each entry of its value."""
    if not isinstance(ops, list):
        return ops, {}, ()
    said, names = {}, []
    for op in ops:
        if isinstance(op, dict) and isinstance(op.get("path"), str):
            if isinstance(op.get("said"), str):
                said[config.expand(op["path"]).rstrip("/")] = op["said"]
            names += [g for g in op.get("skip") or () if isinstance(g, str)] if isinstance(
                op.get("skip"), list) else []
    out = []
    for op in ops:
        if isinstance(op, dict):
            op = {k: v for k, v in op.items() if k != "said" or "path" not in op and not _orders(op)}
            if _orders(op) and isinstance(op.get("value"), list):
                from hayfind import order
                op["value"] = order.once(op["value"]) if len(op["value"]) <= order.MOST else op["value"]
        out.append(op)
    return out, said, tuple(names)


def _orders(op):
    return op.get("op") == "set" and op.get("key") == "order.first"


def asked_for(ops):
    """What an app asked for, for facts.py: of its request alone, never of what the settings hold. A step without the
    app's own words (`said`) has none here either, and facts.py then tells nothing: its path can be a real name the app
    only knows as F3."""
    out = []
    for op in ops if isinstance(ops, list) else ():
        if isinstance(op, dict) and "path" in op:
            said = {"said": op["said"]} if isinstance(op.get("said"), str) and op["said"] else {}
            if op.get("op") == "drop":
                out.append(dict({"what": "off_list"}, **said))
            elif isinstance(op.get("index"), bool):
                out.append(dict({"what": "indexes" if op["index"] else "leaves_out"}, **said))
            if op.get("skip") is not None:
                out.append(dict({"what": "names"}, **said))
        elif isinstance(op, dict) and op.get("op") == "set" and (op.get("key") in APPS or op.get("key") == "names.search"):
            out.append({"what": "switch", "key": op["key"], "on": switches_on(op["key"], op.get("value"))})
        elif isinstance(op, dict) and _orders(op):
            from hayfind import order
            value, said = op.get("value"), op.get("said")
            if said is None and isinstance(value, list) and all(isinstance(x, str) and x in order.WORDS for x in value):
                said = value                             # no folder in it
            fits = isinstance(said, list) and isinstance(value, list) and len(said) == len(value) and all(
                isinstance(x, str) for x in said)
            out.append(dict({"what": "first"}, **({"said": list(said)} if fits else {})))
    return out


MAX_STEPS, MAX_TEXT = 200, 65536           # of a prepared plan: more than a person reads through
PLANS_MOST, PLANS_ALL = 20, 200            # prepared plans that wait: of one app, and of all apps together


def _strings(x):
    """Every text in the steps of a plan."""
    if isinstance(x, str):
        yield x
    elif isinstance(x, (list, dict)):
        for y in (x if isinstance(x, list) else list(x) + list(x.values())):
            for z in _strings(y):
                yield z


def _check_ops(ops):
    """Sorry unless every step is one an app may prepare: a row with path, index and skip, or a listed setting."""
    kinds = {"row": {"op", "path", "index", "skip"}, "drop": {"op", "path"}, "name": {"op", "name"},
             "set": {"op", "key", "value"}}
    if not isinstance(ops, list) or not ops:
        raise Sorry("the plan has no steps")
    if len(ops) > MAX_STEPS or len(json.dumps(ops, ensure_ascii=True)) > MAX_TEXT or any(
            len(x) > 1024 or "\0" in x or any(0xd800 <= ord(c) < 0xe000 for c in x) for x in _strings(ops)):
        raise Sorry("the plan is too long, or has a name hayfind can't read")
    if ops == TAKE_BACK:
        return
    for op in ops:
        fields = kinds.get(op.get("op")) if isinstance(op, dict) and isinstance(op.get("op"), str) else None
        if fields is None or set(op) != fields:
            raise Sorry("the plan has a step hayfind doesn't know")
        if op["op"] == "set" and not (isinstance(op["key"], str) and store.listed(op["key"])):
            raise Sorry(store.TEXT_NOT_LISTED % _t(op["key"]))
        if op["op"] == "set" and op["key"] == "locations":    # asked_for() reads folders from "row" and "drop" alone
            raise Sorry("the plan changes the whole folder list at once")
        if _orders(op):                                  # by the request alone: the answer can go to an app
            from hayfind import order
            bad = order.wrong(op["value"]) if isinstance(op["value"], list) else "must be a list"
            if bad:
                raise Sorry("order.first " + bad)
        if op["op"] == "name":                           # exclude.patterns isn't on the list
            raise Sorry(store.TEXT_NOT_LISTED % "exclude.patterns")
        if "path" in op and not (isinstance(op["path"], str) and config.expand(op["path"]).startswith("/")):
            raise Sorry("the plan names a folder without its whole path")
        if op["op"] == "row" and not ((op["index"] is None or isinstance(op["index"], bool)) and (
                op["skip"] is None or isinstance(op["skip"], list) and all(isinstance(g, str) for g in op["skip"]))
                and not (op["index"] is None and op["skip"] is None)):
            raise Sorry("the plan has a row hayfind can't read")


def prepare(ops, who, env=None, unshown=True):
    """For the setup server: (ID, Plan) of `ops`, worked out from the rows alone and saved, never applied. Looks at no
    folder and counts nothing. told(plan, ID) is what facts.py makes the app's answer of. Sorry, or what config.loads
    and profile_store raise, for one that can't be. `unshown`: whether a step names a folder the app wasn't shown."""
    env = dict(os.environ) if env is None else env
    asked = asked_for(ops)
    ops, said, names = _app_words(ops)
    if ops == TAKE_BACK:                                 # prepare_undo() checks what it takes back
        raise Sorry("the plan has a step hayfind doesn't know")
    _check_ops(ops)
    if sum(x["what"] in ("indexes", "off_list", "names") or bool(x.get("on")) for x in asked) > OPENS_MOST:
        raise Sorry("the plan opens too much at once", why="many")       # by the request alone: the rest would tell
    p = build(ops, env, disk=False)
    p.said, p.names, p.asked = said, names, asked
    for k in store.not_listed(p.seen.data or {}, p.new):
        raise Sorry(store.TEXT_NOT_LISTED % k)
    return save(ops, who, p, env, unshown), p


def prepare_undo(who, env=None):
    """The same for taking the last change back: (ID, Plan). Sorry when there is none, or when it (or a change by hand
    after it) touched a setting an app may not change."""
    env = dict(os.environ) if env is None else env
    seen, back = store.read(env=env), last_change(env)
    if seen.error is not None:
        raise seen.error
    _was_move(env, seen, app=True)
    if back is None:
        raise Sorry(NO_CHANGE, why="none")
    _undo_listed(seen, back)
    p = build([], env, seen=seen, disk=False, target=back.data, back=True)
    p.taken, p.asked = back, ()
    return save(TAKE_BACK, who, p, env), p


def _undo_listed(seen, back):
    """Sorry when taking `back` back touches a setting an app may not change. The comparison with the settings of now
    counts too: what was changed by hand can't always be listed (last_change)."""
    for changes in (back.changes or {}, back.by_hand[1] if back.by_hand else {}, store.difference(
            seen.data or {}, back.data)):
        for k in unlisted(changes):
            raise Sorry("The last change also touched `%s`, so it can't be taken back from here. The user can run "
                        "`hayfind config undo` in Terminal." % _t(k), why="key", key=k)


def unlisted(changes):
    """The keys of a change that an app may not change. The move to the one list touches others, and those are its
    own."""
    v = changes.get("locations") or {}
    own = ("contract", "contract_version") + (("roots", "id_roots", "exclude.paths", "exclude") if (
        v.get("was") is None) != (v.get("now") is None) else ())
    return [k for k in changes if k not in own and not store.listed(k)]


def _checksum(body):
    return hashlib.sha256(json.dumps(body, sort_keys=True, ensure_ascii=False).encode("utf-8", "surrogatepass")
                          ).hexdigest()


def save(ops, who, p, env=None, unshown=True):
    """Keeps the plan and gives its ID. Sorry when apps have as many waiting as they may; no person's plan counts."""
    folder = store.folder("plans", env)
    _tidy(folder, str(who))
    body = {"id": None, "at": time.time(), "who": str(who), "stamp": p.seen.digest, "ops": ops,
            "unshown": unshown, "moves": sorted([list(m) for m in moves(p)], key=repr)}
    while body["id"] is None or os.path.lexists(os.path.join(folder, body["id"] + ".json")):
        body["id"] = os.urandom(6).hex()
    store._put(os.path.join(folder, body["id"] + ".json"), store._text({"plan": body, "check": _checksum(body)}))
    return body["id"]


def _tidy(folder, who):
    """Takes away the plans whose day is over, and for an app its own oldest, so that PLANS_MOST are there with the next
    one. Sorry when all apps together have PLANS_ALL that can still be applied: an app can go by any number of names."""
    apps, now = [], time.time()                          # [(when, path, who)]
    for n in os.listdir(folder):
        p = os.path.join(folder, n)
        if n.endswith(ASKED_NOTE) and _ID.match(n[:-len(ASKED_NOTE)]):
            with contextlib.suppress(OSError):
                if not 0 <= now - os.lstat(p).st_mtime < 2 * DAY:
                    os.unlink(p)
        elif n.endswith(".json") and _ID.match(n[:-5]):
            with contextlib.suppress(OSError):
                at = os.lstat(p).st_mtime
                if not 0 <= now - at < 2 * DAY:
                    os.unlink(p)
                    continue
                by = _who_of(p)
                if by.startswith(BY_APP):
                    apps.append((at, p, by))
    if not who.startswith(BY_APP):
        return
    apps.sort()
    mine = [x for x in apps if x[2] == who]
    over = mine[:max(0, len(mine) + 1 - PLANS_MOST)]
    if len(apps) - len(over) >= PLANS_ALL:
        over += [x for x in apps if now - x[0] >= DAY and x not in over]
    for x in over:
        with contextlib.suppress(OSError):
            os.unlink(x[1])
    if len(apps) - len(over) >= PLANS_ALL:
        raise Sorry("too many prepared plans wait", why="full")


def _who_of(path):
    """Who prepared the plan in the file `path`, "" when it doesn't say."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as f:
            who = json.loads(f.read(PLAN_BYTES))["plan"]["who"]
    except (OSError, ValueError, KeyError, TypeError, RecursionError):
        return ""
    return who if isinstance(who, str) else ""


def load(plan_id, env=None):
    """The saved plan's body. Sorry when it isn't there, was edited, is older than a day, or was made for settings that
    aren't there any more."""
    no = Sorry("There's no prepared plan %s." % _t(plan_id))
    if not _ID.match(plan_id):
        raise no
    path = os.path.join(store.folder("plans", env, make=False), plan_id + ".json")
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK)
    except OSError:
        raise no
    with os.fdopen(fd, "rb") as f:
        blob = f.read(PLAN_BYTES)
    try:
        got = json.loads(blob)
        body = got["plan"]
        if set(got) != {"plan", "check"} or got["check"] != _checksum(body) or body["id"] != plan_id:
            raise ValueError("another plan")
        at, stamp, ops = float(body["at"]), body["stamp"], body["ops"]
        datetime.fromtimestamp(at).astimezone()          # NaN, or a year no calendar has
    except (ValueError, KeyError, TypeError, OverflowError, OSError, RecursionError):
        raise Sorry("The prepared plan %s was changed after hayfind made it, so it can't be applied. Make it again."
                    % plan_id)
    again = command_of(ops)
    if not 0 <= time.time() - at < DAY:
        raise Sorry("This plan is from %s and has expired. Make it again%s" % (
            _day(datetime.fromtimestamp(at).astimezone()), again))
    if stamp != store.read(env=env).digest:
        raise Sorry("Your settings have changed since this plan was made, so it no longer fits. Make it again%s" % again)
    _check_ops(ops)
    return body


def command_of(ops):
    """": COMMAND" for a plan one command can make again, else ".". Worked out from the steps and never read from the
    file, which could name any command."""
    try:
        if len(ops) == 1:
            op = ops[0]
            if op["op"] == "row" and not op["skip"] and op["index"] is not None:
                return ": " + _typed("locations add" if op["index"] else "exclude", op["path"])
            if op["op"] == "drop":
                return ": " + _typed("locations remove", op["path"])
            if op["op"] == "set":
                from hayfind import order
                value = order.typed(op["value"]) if op["key"] == "order.first" else _value(op["value"])
                return ": hayfind config set " + shlex.quote("%s=%s" % (_c(op["key"]), value))
    except (KeyError, TypeError, AttributeError):
        pass
    return "."


def for_apply(body, env, counts=None):
    """The Plan of load()'s `body`, worked out anew from its steps, as somebody is asked about it: with every name in
    quotation marks, and Sorry for what can't be. `counts` is build()'s."""
    for op in body["ops"]:
        if op["op"] == "set" and op["key"] == "models.embedder" and op["value"]:
            _fits(store.read(env=env), op["value"])
    p = build(body["ops"], env, always=True, counts=counts)
    p.listed_only = p.quote = True
    for op in body["ops"]:
        if op["op"] == "row" and op["index"]:
            _when(p, op["path"], _can_index(config.expand(op["path"]), p, env), env)
    return p


@_wrapped
def cmd_config_apply(a):
    env = dict(os.environ)
    body = load(a.id, env)
    by = _made_by(body)
    if body["ops"] == TAKE_BACK:
        return _undo(env, a.id, by)

    def make():
        p = for_apply(body, env)
        if p.nothing:
            _drop(a.id, env)
        return p

    def head(p):
        out = ["Plan %s. Nothing has changed yet." % a.id] + by + [""]
        if {tuple(m) for m in body["moves"]} != {m for m in moves(p) if m[0] in _FROM_ROWS}:
            out += ["The app made this plan without looking at your folders. What follows is worked out just now, and "
                    "it's what counts.", ""]
        return out

    def done(p, applied):
        _drop(a.id, env)
        return said_done(p, applied)
    return run(make, "hayfind config apply", "hayfind config apply " + a.id, always=True, head=head,
               foot=_openings_foot, done=done, refusal=NO_TERMINAL_APPLY, env=env)


BY_APP = "hayfind mcp --setup: "           # and the name the app gave itself: who prepared a plan


def _made_by(body):
    """Who prepared the plan, as a line for the page. An app's name is its own claim, so it stands in quotation marks."""
    who = body["who"] if isinstance(body.get("who"), str) else ""
    return ["An app prepared it. It calls itself %s." % _name(who[len(BY_APP):], True)] if who.startswith(BY_APP) else []


ASKED_NOTE = ".asked"                      # behind a plan's ID: an empty file beside it, ask_once()'s
NO_TERMINAL_APPLY = ("`hayfind config apply` asks you before it changes anything, and there is no terminal to ask in. "
                     "Run it in Terminal.")
_FROM_ROWS = ("indexes", "inside_out", "again", "leaves", "names_out", "names_in", "old_form", "move_opens", "opened")


def _drop(plan_id, env):
    with contextlib.suppress(OSError):
        os.unlink(os.path.join(store.folder("plans", env, make=False), plan_id + ".json"))


def ask_once(plan_id, env):
    """Notes that an app's window is about to show the question about this plan: False when it did before. Whoever makes
    the note is the only one that asks, whatever becomes of the question."""
    try:
        os.close(os.open(os.path.join(store.folder("plans", env), plan_id + ASKED_NOTE),
                         os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600))
    except FileExistsError:
        return False
    return True


# ------------------------------------------------------------------ taking the last change back

NO_CHANGE = "There's no change to take back: hayfind has no earlier version of your settings it can use."
Back = collections.namedtuple("Back", "data at changes by_hand gone")


def _was_move(env, seen, app=False):
    """Sorry when the last change hayfind made says that a folder was moved: putting the old path back into the
    settings alone would take the folder's documents out, so the way back is the same command. An `app` learns no
    name."""
    if seen.error is not None:                           # undo then puts the last good settings back, moved or not
        return
    from hayfind import moving
    past = [e for e in store.history(env) if e["done"] and e["before"] != e["after"] and e["who"] is not None]
    if past and past[-1]["who"] == moving.WHO:
        if app:
            raise Sorry("The last change said that a folder was moved, so it can't be taken back from here. The user "
                        "can run `hayfind config undo` in Terminal.")
        m = moving.last_move() or {}
        old, new = _arg(m.get("old") or "OLD"), _arg(m.get("new") or "NEW")
        raise Sorry("The last change said that %s is now %s. To take it back, move the folder back in Finder, then run "
                    "this: hayfind locations move %s %s" % (_c(old), _c(new), new, old), why="moved")


def last_change(env=None):
    """What `config undo` would take back: Back(the object to put back, when and what the change was, by_hand (at,
    changes) of what somebody changed in the file after it, how many documents went for good with it), or None. Works
    with a profile that can't be used; then it is the newest one that could."""
    seen = store.read(env=env)
    past = [e for e in store.history(env) if e["done"] and e["before"] != e["after"]]
    kept = {k.digest: k for k in reversed(store.kept(env))}

    def was(digest):
        got = store.open_kept(kept[digest], env) if digest in kept else None
        return got if got is not None and got.error is None else None
    if seen.error is not None:
        good = store.last_good(env)
        if good is None:
            return None
        hand = None
        with contextlib.suppress(Exception):             # it's a profile nobody could read: what can be said of it
            if seen.data and change_list(store.difference(good[1].data, seen.data)):
                hand = (_file_time(seen.path), store.difference(good[1].data, seen.data))
                said_changes(change_list(hand[1]))
        return Back(good[1].data, _kept_at(good[0]), None, hand, 0)
    at = next((i for i in range(len(past) - 1, -1, -1) if past[i]["who"] is not None), None)
    pending = bool(past) and past[-1]["after"] != seen.digest
    hands = past if at is None else past[at + 1:]
    e = None if at is None else past[at]
    old, then = (was(e["before"]), was(e["after"])) if e else (None, None)
    if old is None:                                      # no change of hayfind's to go back over: those by hand alone
        if pending:
            old = was(past[-1]["after"])
            return Back(old.data, _file_time(seen.path), store.difference(old.data, seen.data), None, 0) if old else None
        old = was(hands[-1]["before"]) if hands else None
        return Back(old.data, hands[-1]["at"], hands[-1]["changes"], None, 0) if old else None
    by_hand = None
    if hands or pending:
        by_hand = (_file_time(seen.path) if pending else hands[-1]["at"],
                   store.difference(then.data, seen.data) if then is not None else {})
    return Back(old.data, e["at"], e["changes"], by_hand, _gone(env).get(e["id"], 0))


def _kept_at(k):
    from datetime import timezone
    return datetime.strptime(k.at, "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc).astimezone()


def _file_time(path):
    try:
        return datetime.fromtimestamp(os.stat(path).st_mtime).astimezone()
    except OSError:
        return datetime.now().astimezone()


@_wrapped
def cmd_config_undo(_a):
    return _undo(dict(os.environ))


def _undo(env, plan_id=None, by=()):
    """Shows what taking the last change back does, and asks. `plan_id`: the prepared plan that wants it, `by` the line
    that says who prepared it."""
    found = {}

    def make():
        seen = store.read(env=env)
        _was_move(env, seen)
        back = last_change(env)
        if back is None:
            raise Sorry(NO_CHANGE)
        if plan_id:                                      # the last change may be another one than when it was prepared
            if seen.error is not None:
                raise seen.error
            _undo_listed(seen, back)
        found["back"], found["error"] = back, seen.error
        p = build([], env, seen=seen, always=True, target=back.data, broken=seen.error is not None, back=True)
        p.taken, p.quote = back, bool(plan_id)
        return p

    def head(_p):
        back = found["back"]
        if found["error"] is not None:
            return ["hayfind can't use your profile: %s." % _t(str(found["error"]).rstrip(".")),
                    "This puts back the last one that worked, from %s." % _day(back.at), ""]
        return ["Plan %s. Nothing has changed yet." % plan_id] + list(by) + [""] if plan_id else []

    def foot(p):
        out = _openings_foot(p)
        if p.broken:
            out.append("What you changed in the file since then is lost. hayfind can't say here which documents go: what "
                       "that profile leaves out can't be found any more afterwards.")
        return out

    def done(p, applied):
        if plan_id:
            _drop(plan_id, env)
        out = said_done(p, applied)
        return [out[0].replace(UNDO, "`hayfind config undo` once more changes it back.")] + out[1:]
    typed = "hayfind config " + ("apply " + plan_id if plan_id else "undo")
    return run(make, "hayfind config undo", typed, always=True, head=head, foot=foot, done=done,
               refusal=NO_TERMINAL_APPLY if plan_id else None, env=env)


@_wrapped
def cmd_config_history(_a):
    """The changes hayfind knows of, newest first, for the owner's terminal."""
    from hayfind.cli import EXIT_OK
    out = []
    for e in store.history():
        if e["done"] and e["before"] != e["after"]:
            t = _time(e["at"])
            out.append("%s, %02d:%02d  %s\n  %s" % (_day(t), t.hour, t.minute, _t(e["who"]) if e["who"] else
                                                   "not through hayfind", said_changes(change_list(e["changes"]), most=100)))
    if store.changed_since():
        out.append("Since then the profile was changed, not through hayfind.")
    _print(out[::-1] if out else ["hayfind hasn't noted a change to your settings yet."])
    return EXIT_OK
