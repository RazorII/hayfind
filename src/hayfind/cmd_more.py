"""cmd_more.py: `hayfind locations move OLD NEW`, `hayfind apps`, `apps on NAME`, `apps off NAME` and
`hayfind run now PATH`. The parsers are in cmd_config.py and cmd_daily.py, the plan and its questions in plan.py.

  locations move   says that a folder was renamed or moved: the settings and what the index has of it change together
                   (moving.py), whatever stops it
  apps off         hides an app at once. Deleting what hayfind read from it is a second question, asked at every run of
                   the command, and Enter is no. The yes stands in the state folder (removal.app_delete): what a stop
                   leaves over goes with the next index run, and switching the app on again ends it.
  run now PATH     one folder, by the rules of the settings. The ten minutes a run gives to slow kinds (files.BUDGET_S)
                   don't hold here: a person asked for this folder and waits for it

stdlib only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import collections
import contextlib
import copy
import os
import sqlite3
import stat
import time
import types

from hayfind import config
from hayfind import plan as P
from hayfind.setup import _PC_CASE_SENSITIVE, _pathconf

# ------------------------------------------------------------------ a folder that was moved

def move_folder(old, new, env=None):
    """The Plan of a folder that was at `old` and is at `new` now (both whole paths), its journal in p.move. Sorry when
    that can't be."""
    from hayfind import locations as L
    from hayfind import moving
    from hayfind.readers import files
    env = dict(os.environ) if env is None else env
    seen = P.store.read(env=env)
    if seen.error is not None:
        raise seen.error
    P.answering(env, seen.data or {}, paths=(old, new))
    base = P.one_list(seen.data or {}, env)[0]
    p = P.build([], env, seen=seen, target=base)
    old, new = (L._usual(x) if L._system_spelling(x) else x for x in (old, new))
    was = P._rules(base, env)
    here, same = _moved_to(old, new, was)
    real = L._usual(here.stored) if L._system_spelling(here.stored) else here.stored     # NEW, whatever link names it
    olds = [os.path.join(os.path.realpath(os.path.dirname(old)), os.path.basename(old))]
    if not same:
        olds.append(was.follow(old).stored)
    olds = list(collections.OrderedDict.fromkeys(x for x in olds + [old] if x not in (real, here.stored) or same))
    old_fold = here.fold if same else _folds(old)

    def under(path):
        """The parts below the folder of what the settings call `path`: by its spelling, or by the place it leads to
        through links, whose far end is the folder that isn't there any more."""
        ways = [path] if same else [path, was.follow(path).stored]
        return next((x for x in (moving._below(w, o, old_fold) for w in ways for o in olds) if x is not None), None)
    olds = list(collections.OrderedDict.fromkeys(         # as the settings spell it, which facts.py goes by
        [r.path for r in was.s.rows if under(r.path) == []] + olds))
    if not same and any(moving._below(a, b, here.fold or old_fold) is not None for x in olds for a, b in (
            (x, here.stored), (here.stored, x))):
        raise P.Sorry("One of the two folders is inside the other, and hayfind can't carry that over. Move the folder "
                    "to another place first, or change the list: `hayfind locations`.")
    pairs = []

    def there(text):
        full = config.expand(text, env)
        rest = under(full)
        if rest is None:
            return text
        to = "/".join([real.rstrip("/")] + rest)
        pairs.append([full, to])
        return P._short(to) if text[:1] == "~" else to
    data, own, rows, stay = copy.deepcopy(base), None, [], []
    for row in data["locations"]:
        to = there(row["path"])
        if to == row["path"]:
            stay.append(row)
            continue
        own = row if under(config.expand(row["path"], env)) == [] else own
        row["path"] = to
        if row not in rows:                              # one that was spelled in two ways has one row now
            rows.append(row)
    data["locations"] = [r for r in data["locations"] if any(r is x for x in rows + stay)]
    after = P._rules(data, env)
    for row in rows:
        pl = after.follow(config.expand(row["path"], env))
        if any(q.stored == pl.stored or after._same(pl.stored, pl.key, q) for q in (
                after.follow(config.expand(x["path"], env)) for x in stay)):
            raise P.Sorry("%s is in your list already. Take that row off first, then run this again: hayfind locations "
                        "remove %s" % (P.shown(pl.path), P._arg(pl.path)))
    names = [there(x) for x in data.get("id_roots") or ()]
    data["id_roots"] = list(collections.OrderedDict.fromkeys(names))
    out = data.get("exclude")
    if isinstance(out, dict) and out.get("paths"):       # beside the one list too they leave something out
        out["paths"] = [there(x) for x in out["paths"]]
    first = data.get("order", {}).get("first") if isinstance(data.get("order"), dict) else None
    if isinstance(first, list):
        said = [there(x) if isinstance(x, str) and x[:1] in "/~" else x for x in first]
        # one folder named in two ways, one of them through a link, stands there once now
        data["order"]["first"] = [x for i, x in enumerate(said) if x == first[i] or x not in said[:i]]
        if data["order"]["first"] != first:
            p.items.append({"what": "order_moved", "path": real})
    p.new, p.after = data, P._loads(data, env)
    P.store._check(p.after, p.changes)
    now = P._rules(data, env)
    j = moving.journal(olds, here.stored, [[s, pl.stored] for s, pl in was._naming],
                       [[s, pl.stored] for s, pl in now._naming], here.fold, old_fold, now._skip._keys,
                       moving.folders_of(seen.data or {}), moving.folders_of(data), pairs,
                       # a drive that's taken away right after this leaves an empty folder, whose documents stay
                       [h for r, x in files._Drives.folders(now) if moving._below(x, here.stored, here.fold) is not None
                        for h in files._Drives.look(x, set())[:1] if h])
    if not moving.sound(j):                              # nobody would follow it
        raise P.Sorry("hayfind can't carry that over: one of the two folders holds your whole home folder. Nothing was "
                    "changed.")
    try:
        held = moving.holds(j)
    except (OSError, sqlite3.Error):
        raise P.Sorry("Nothing was changed: the index can't be read now, so hayfind can't say what moves along. Run "
                    "this again in a moment.")
    docs = held.places
    listed = any(under(r.path) is not None for r in was.s.rows) or bool(data["id_roots"] != base.get("id_roots"))
    if not listed and not held.known:
        raise P._not_in_list(old)
    a = now.read(here.stored, is_dir=True)
    left_out = own is not None and own.get("index") is False
    above = own is None and any(under(r.path) is not None for r in was.s.rows)      # only folders in it have rows
    if not left_out and not above and not (a.known and a.yes):
        if a.rule in (L.NO_ROW, L.LEFT_OUT):
            raise P.Sorry("%s isn't in a folder hayfind indexes. Add it first, then run this again: hayfind locations "
                        "add %s" % (P.shown(real), P._arg(real)))
        P._can_index(real, p, env)
        raise P.Sorry("hayfind can't look at %s now. Nothing was changed." % P.shown(real))
    gone, hidden, out, shut = 0, 0, 0, 0
    for q in docs:
        try:
            os.lstat(q)
        except (FileNotFoundError, NotADirectoryError):
            gone += 1
            continue
        except OSError:                                  # it can't be looked at, which isn't the same
            hidden += 1
            continue
        a = now.read(q)
        if a.known and not a.yes:
            out, shut = out + 1, shut + held.inside.get(q, 0)
    if docs and gone == len(docs):
        raise P.Sorry("None of the %s hayfind has from %s is in %s. Look at the two names again." % (
            P._n(len(docs), "document"), P.shown(old), P.shown(real)))
    p.items.insert(0, {"what": "moved", "old": old, "path": real, "again": held.again,
                       "n": None if left_out else len(docs) - out, "in_archives": sum(held.inside.values()) - shut})
    for what, n, closes in (("leaves", out, True), ("forgotten_go", held.shut, True), ("not_there", gone, False),
                            ("cannot_look", hidden, False)):
        if n:
            p.items.append({"what": what, "path": real, "n": n, "closes": closes,
                            "in_archives": shut if what == "leaves" else 0})
    missing = None if same else _missing_above(old)
    if missing:
        p.items.append({"what": "place_gone", "path": missing, "old": old, "n": None})
        p.asks.add("always")
    elif not same and _was_drive(old, olds)[0]:
        p.items.append({"what": "drive_gone", "path": old, "n": None})
        p.asks.add("always")
    p.beyond = _read_more(was, now, olds, here.stored, under, moving, (base, data), env)
    if p.beyond:
        p.items += p.beyond
        p.asks.add("opens")
    p.rules = True
    p.move = j if p.changes or held.again or held.more or not same else None
    return p


def _read_more(was, now, olds, new, under, moving, both, env):
    """What is read in the moved folder from now on and wasn't before, as items of the plan: the rows moved along by the
    places they stand for, but the folders above the two can have rules of their own. It asks both sets of rules at each
    folder in it that one of them has a row for; between two such folders only the name patterns can differ."""
    paper = []

    def reads(n, path):
        a = (was, now)[n].read(path, is_dir=True)
        if not a.known:                                  # the old place isn't there, the new one may be shut
            if not paper:
                paper.extend(P._rules(x, env, False) for x in both)
            a = paper[n].read(path, is_dir=True)
        return bool(a.known and a.yes)
    rests, shut = {(): None}, set()                      # shut: left out by itself, so a line about its folder isn't it
    for r in was.s.rows:
        rest = under(r.path)
        if rest is not None:
            rests[tuple(rest)] = None
            shut |= {tuple(rest)} if r.index is False else set()
        for o in olds:                                   # in another letter case it may be another place, which isn't
            rest = moving._below(r.path, o, True)        # carried along; while nothing is there, the rules take it for
            if rest is not None:                         # this one all the same
                rests[tuple(rest)] = None
    for r in now.s.rows:
        for p in (r.path, now.follow(r.path).stored):
            rest = moving._below(p, new, False)
            if rest is not None:
                rests[tuple(rest)] = None
    out, names, opened = [], set(), []
    for rest in sorted(rests, key=len):
        a, b = "/".join([olds[-1].rstrip("/")] + list(rest)), "/".join([new.rstrip("/")] + list(rest))
        if not reads(1, b):
            continue
        if not reads(0, a):
            if rest in shut or not any(rest[:len(x)] == x for x in opened):
                out.append({"what": "opened", "path": b, "n": None, "opens": True})
            opened.append(rest)
            continue
        still = {g for g, _row in now.patterns_at(b)}
        for g, _row in was.patterns_at(a):
            if g not in still and g not in names:
                names.add(g)
                out.append({"what": "names_in", "path": b, "name": g, "n": None, "opens": True})
    return out


def _folds(path):
    """Whether two letter cases of a name are one on the volume of `path`, which may be gone: the closest folder above
    it that's there says so. Nobody knows of a drive that isn't there, and most take them for one."""
    up = os.path.dirname(path)
    while up != "/" and not os.path.isdir(up):
        up = os.path.dirname(up)
    if up in ("/", "/Volumes") and path.startswith("/Volumes/"):
        return True
    try:
        return not _pathconf(up, _PC_CASE_SENSITIVE)
    except (OSError, ValueError):
        return True


def _was_drive(old, olds):
    """(whether OLD was a drive's own top, by what the index holds of earlier runs or by its place, whether all that
    was left of the drive is an empty folder)."""
    from hayfind import common as C
    from hayfind.readers import files
    held = set()
    with contextlib.suppress(OSError, sqlite3.Error), contextlib.closing(C.open_index(readonly=True)) as db:
        held = files._Drives.held(C.meta_get(db, files._Drives.META))
    seen = [files._Drives.look(x, held) for x in olds]
    return any(h for h, _dev, _away in seen) or os.path.dirname(old) == "/Volumes", any(a for _h, _dev, a in seen)


def _missing_above(path):
    """The highest folder above `path` that isn't there, or None: then nobody can say that `path` itself was moved."""
    up, out = os.path.dirname(path), None
    while up != "/" and not os.path.lexists(up):
        out, up = up, os.path.dirname(up)
    return out


Moved = collections.namedtuple("Moved", "stored key fold")


def _moved_to(old, new, rules):
    """(where `new` is on the disk, whether `old` is the same folder in another spelling). Sorry when `new` isn't a
    folder hayfind may read, or when `old` is still there as well."""
    pl = rules.follow(new)
    if pl.refused:
        raise P.Sorry(P._never(new))
    if pl.error:
        raise P.Sorry("hayfind can't look at %s now. Nothing was changed." % P.shown(new))
    if pl.kind is None:
        raise P.Sorry("There's no folder %s." % P.shown(new))
    if pl.kind != "dir":
        raise P.Sorry("%s is a file, and only a folder can be moved this way." % P.shown(new))
    try:
        st = os.lstat(old)
    except (FileNotFoundError, NotADirectoryError):
        st = None
    except OSError:
        raise P.Sorry("hayfind can't look at %s now. Nothing was changed." % P.shown(old))
    try:
        here = Moved(pl.stored, pl.key, not _pathconf(pl.stored, _PC_CASE_SENSITIVE))
    except (OSError, ValueError):
        raise P.Sorry("hayfind can't look at %s now. Nothing was changed." % P.shown(new))
    if st is None:
        return here, False
    link = stat.S_ISLNK(st.st_mode)
    try:
        one = os.path.samefile(old, new)
    except OSError:
        one = False
    if one and link:
        return here, False                               # a link was left where the folder was
    if one and not os.path.islink(new):
        return here, True
    if one:
        raise P.Sorry("%s is only a link to %s, so the folder is still where it was." % (P.shown(new), P.shown(old)))
    if stat.S_ISDIR(st.st_mode) and _was_drive(old, [os.path.realpath(old)])[1]:
        return here, False
    raise P.Sorry("%s is still there, so %s is a copy and not the same folder under a new name. To index the copy too: "
                "hayfind locations add %s" % (P.shown(old), P.shown(new), P._arg(new)))


@P._wrapped
def cmd_locations_move(a):
    from hayfind import moving
    old, new = P._path(a.old), P._path(a.new)

    def done(p, applied):
        i = next(i for i in p.items if i["what"] == "moved")
        out = ["Done. %s" % ("%s stays left out." % P.shown(new) if i["n"] is None else
                             "The index job reads %s again at its next runs. Until then searches find what hayfind "
                             "had read." % P.shown(new) if i["again"] else
                             "Searches find the documents in %s as before." % P.shown(new))]
        if P.went(applied):
            out.append("%s can't be found any more." % P.went(applied))
        back = next(i for i in p.items if i["what"] == "moved")["path"]
        return out + ["To take it back, move the folder back, then run this: hayfind locations move %s %s" % (
            P._arg(back), P._arg(old))]
    return P.run(lambda: move_folder(old, new), moving.WHO, "hayfind locations move %s %s" % (P._arg(old), P._arg(new)),
               apply=a.apply, done=done)


# ------------------------------------------------------------------ the apps

def _app(name, on):
    """The source an app's name stands for, whatever its case. Sorry for a name hayfind has no app for."""
    from hayfind import overview, sources
    word = name.strip().lower()
    source = sources.SWITCH_KEYS.get(word)
    if source is None:
        try:
            source = sources.resolve(word)
        except KeyError:                                 # a plug-in that is gone: what it left can still be deleted
            source = next((s for s in sources.off_sources() if s.lower() == word), None)
    if source == "file":
        raise P.Sorry("Files aren't an app. `hayfind locations` shows your folders and how to change them.", 2)
    if source is None or on and sources.spec(source) is None and source not in sources.SWITCH_KEYS.values():
        raise P.Sorry("There's no app %s. `hayfind apps` lists them." % P._t(name), 2)
    return source


def _key(source):
    from hayfind import sources
    return "sources." + next((k for k, s in sources.SWITCH_KEYS.items() if s == source), source)


def _switch(source, on):
    """The steps that switch `source`: its own key is written, and any other name it has in `sources` goes. With a
    plug-in's reader gone nobody knows any more what its other names stood for."""
    from hayfind import sources
    reg, key = sources.registry(), _key(source)
    data = P.store.read().data or {}
    given = data.get("sources") if isinstance(data.get("sources"), dict) else {}
    others = [k for k in given if "sources." + k != key and sources._switch_target(reg, k) == source]
    return [P.set_key(key, on)] + [{"op": "alias", "name": k} for k in others]


def _app_plan(source, on, count=None):
    """The Plan of switching an app, with what it hides or brings back. A plug-in's reader runs as a program, so
    switching one on asks; switching off never does."""
    from hayfind import sources
    ops, key = _switch(source, on), _key(source)
    p = P.build(ops)
    if (source in sources.off_sources(p.seen.profile)) == (not on):      # nothing to switch: at most a name to tidy up
        p.new, p.items = copy.deepcopy(p.seen.data or {}), []
        p.asks.clear()
        return p
    p.items = [i for i in p.items if not (i["what"] in ("app", "setting") and i["key"].startswith("sources."))]
    if count is None:
        with contextlib.suppress(_Silent):
            count = _held(source, p.after)
    n = count.docs.get(source, 0) if count else None
    p.items.append({"what": "app", "key": key, "value": on, "n": n, "pages": count.pages if count else 0})
    if not on or key in P.APPS:
        p.asks.discard("key")
    if not on and n:
        p.items.append({"what": "app_asks", "n": n, "only_here": count.only_here})
    return p


_LIST = config.FOLDER_KEYS + ("roots", "exclude.paths", "contract_version")   # what makes the folder list


class _Silent(Exception):
    """The folder an app's data is in, whose drive doesn't answer."""


def _held(source, profile):
    """removal.Count of what the index holds of one app: how many entries, how many of them exist only there, and how
    many web pages only they link to. None when it can't be read now. All entries of the app count, whatever the folder
    list says, so it's counted without one: a folder whose drive doesn't answer would hold the count up. Such a one of
    the app's own is an error, _Silent."""
    from hayfind import removal as R
    if source == "convo" and P.store.Looks().there(str(R.C.PROJECTS)) is None:
        raise _Silent(str(R.C.PROJECTS))
    bare = types.SimpleNamespace(get=lambda k: None if k in _LIST else profile.get(k))
    return R.count(bare, apps=(source,), only=(source,))


@P._wrapped
def cmd_apps(_a):
    from hayfind import overview
    db = overview._index()
    try:
        apps = overview._apps(config.load(), db)
    finally:
        if db is not None:
            db.close()
    rows = []
    for a in apps:
        n = a["count"]
        rows.append((P._t(overview.app_name(a["app"])), {"on": "on", "off": "off"}.get(a["state"], "missing"),
                     P._t(a["name"]) if a["builtin"] else "a plug-in", "" if not n else
                     "%s%s" % (P._n(n, a["noun"]), ", hidden from searches" if a["state"] == "off" else "")))
    wide = [max(len(r[i]) for r in rows) for i in range(3)] if rows else []
    out = ["  ".join([r[i].ljust(wide[i]) for i in range(3)] + [r[3]]).rstrip() for r in rows]
    P._print(out + ["", "To switch one: hayfind apps on NAME, or hayfind apps off NAME."])
    return 0


@P._wrapped
def cmd_apps_on(a):
    from hayfind import overview
    from hayfind import removal as R
    source = _app(a.name, True)
    return P.run(lambda: _app_plan(source, True), "hayfind apps on",
                 "hayfind apps on " + P.shlex.quote(P._c(overview.app_name(source))), apply=a.apply,
                 before=lambda: R.app_keep(source))      # a yes to deleting is over before the app is on


@P._wrapped
def cmd_apps_off(a):
    from hayfind import overview, sources
    source = _app(a.name, False)
    typed = "hayfind apps off " + P.shlex.quote(P._c(overview.app_name(source)))
    was_off = source in sources.off_sources()
    if not was_off:
        code = P.run(lambda: _app_plan(source, False), "hayfind apps off", typed, apply=a.apply)
        if code or not a.apply or source not in sources.off_sources():
            return code
    return _second_question(source, was_off, a.plan, typed)


def _second_question(source, was_off, only_plan, typed):
    """Whether to delete what hayfind read from an app that is off now. Asked at every run, whatever option was given;
    without a terminal nothing is deleted, and the app stays off all the same."""
    from hayfind import removal as R
    from hayfind.cli import EXIT_REFUSED, die
    name, key = P.app_name(_key(source)), _key(source)
    name = name[:1].upper() + name[1:] if was_off else name
    text = None
    for turn in range(P.ROUNDS):
        try:
            c = _held(source, config.load())
        except _Silent as e:
            return die(EXIT_REFUSED, "%s %s off. hayfind can't ask about deleting what it has from there now, because "
                       "the drive with %s isn't answering. Run this again when it answers: %s" % (
                           name[:1].upper() + name[1:], _are(key), P.shown(str(e)), typed))
        if c is None:
            if R.C.P.index_db.exists():
                return die(EXIT_REFUSED, "%s %s off. The index can't be read now, so hayfind can't ask about deleting "
                           "what it has from there. Run this again in a moment: %s" % (
                               name[:1].upper() + name[1:], _are(key), typed))
            c = R.Count({}, 0, 0, 0, 0, 0, 0, {})
        n = c.docs.get(source, 0)
        if not n:
            if was_off:
                P._print(["%s %s off already, and hayfind has nothing from there." % (name, _are(key))])
            return 0
        now = _question(name, key, n, c.pages, c.only_here, was_off)
        if text == now:
            break
        if only_plan:
            P._print(["Nothing has changed yet.", "", now, "", "To answer that: " + typed])
            return 0
        again, text = text is not None, now
        try:
            with P.Terminal("") as tty:
                if again:
                    tty.show("\nThis changed while the question was open. Here it is again.\n\n")
                if not tty.ask(now + " [y/N] "):
                    R.app_keep(source)
                    P._print(["Nothing was deleted. %s, and they're back when you switch it on again: hayfind apps on "
                              "%s" % (_kept(n, key), typed.split(" ", 3)[3])])
                    return 0
        except P.Sorry:                                  # no terminal
            P._print(["Nothing was deleted, because there is no terminal to ask in. %s. To be asked: %s" % (
                _kept(n, key), typed)])
            return 0
    else:
        raise P.Sorry("Nothing was deleted: the index is changing right now. Run it again in a moment: %s" % typed)
    try:
        R.app_delete(source)
    except ValueError:                                   # somebody switched it on while the question was open
        raise P.Sorry("Nothing was deleted: %s %s on again." % (name, _are(key)))

    def busy(what):
        print({"busy": "An index run is busy. Waiting for it to stop.",
               "old": "An index run from before the upgrade is still busy. Waiting until it's done."}[what], flush=True)
    done = R.Applied(False, 0, 0, {}, 0, 0)
    with contextlib.suppress(KeyboardInterrupt, P.Sorry):    # the yes is written: the next run does what is left
        P.answering(dict(os.environ), P.store.read().data or {})        # all of it while a drive doesn't answer
        done = R.apply_now(say=busy)
    P._print(P.said_done(None, done, "") if done.done else [
        "They aren't deleted yet. The next index run does it, and until then they stay hidden."])
    return 0


def _are(key):
    return "are" if key == P.CHATS or key == "sources.apple_reminders" or key == "sources.apple_notes" else "is"


def _kept(n, key):
    return "hayfind keeps the %s, hidden" % P._apps_noun(key, n)


def _question(name, key, n, pages, only_here, was_off):
    what = P._apps_noun(key, n) + (" and " + P._n(pages, "web page") if pages else "")
    tail = " %s of them exist%s only there and can't be brought back." % (
        "{:,}".format(only_here), "s" if only_here == 1 else "") if only_here else ""
    if was_off:
        return "%s %s already off, and %s %s hidden. Delete %s from the index?%s" % (
            name, _are(key), what, "is" if n + pages == 1 else "are", "it" if n + pages == 1 else "them", tail)
    return "Also delete the %s from the index?%s" % (what, tail)


# ------------------------------------------------------------------ one folder now

WAIT_S = 2.0                               # between two looks whether the other run has ended


@P._wrapped
def cmd_run_now_path(a):
    """`run now PATH`: a collect of one folder in this process. It goes by the settings' rules, so it's no way around a
    row that leaves the folder out, and it never counts as a whole run."""
    from hayfind import collect, overview, when
    from hayfind.cli import EXIT_NO_INDEX, EXIT_REFUSED, EXIT_USAGE, die, term_text
    path = P._path(a.path)
    k = when.look()
    missing = when._home(k["eff"])
    if missing:
        return die(EXIT_NO_INDEX, missing)
    if collect.GUARD_ERROR is not None:
        return die(EXIT_REFUSED, term_text(str(collect.GUARD_ERROR)))
    if os.path.islink(path):                             # the folder it leads to, by that one's own rules
        with contextlib.suppress(OSError, ValueError):
            pl = overview.rules(config.load()).follow(path)
            path = path if pl.refused or pl.error or pl.kind is None else pl.stored
    w = overview.why(path)
    if not w["folder"]:
        return die(EXIT_USAGE, "%s is a file. Name the folder it's in." % P.shown(path))
    if not os.path.lexists(path):
        return die(EXIT_REFUSED, "There's no folder %s." % P.shown(path))
    from hayfind.readers import files
    try:                                                 # the folder itself may be left out and hold one that is read
        files.one_folder(files.new_rules(), path)
    except files.NoFolder:
        return die(EXIT_REFUSED, "\n".join(overview.why_lines(w)))
    except OSError:
        pass                                             # it can't be looked at now: the run says so itself
    why = when.refusal(k)
    if why:
        return when._say(why, EXIT_REFUSED)
    print("Indexing %s now, and no other folder." % P.shown(path), flush=True)
    waits = False
    while True:
        try:
            res = collect.run(folder=path)
            break
        except collect.AlreadyRunning:
            if not waits:
                print(when.AFTER_THIS, flush=True)
            waits = True
        except collect.NoFolder:
            return die(EXIT_REFUSED, "\n".join(overview.why_lines(overview.why(path))))
        except collect.MakeWay:
            return die(EXIT_REFUSED, "Your settings were just changed, so nothing was read. Run it again.")
        except (collect.G.Refused, collect.schema.SchemaError, collect.X.SecretScanError) as e:
            return die(EXIT_REFUSED, term_text("Nothing was read: %s" % collect._one_line(e)))
        time.sleep(WAIT_S)
    if not res["ok"]:
        return die(EXIT_REFUSED, "%s couldn't be read now%s. Nothing of it was taken out of the index." % (
            P.shown(path), "" if res.get("failed") != "skipped" else ": macOS doesn't let hayfind look, or it isn't "
            "there any more"))
    read, gone = res.get("docs_changed", 0), res.get("docs_deleted", 0) + res.get("docs_removed", 0)
    inside, out = res.get("members_changed", 0), res.get("members_deleted", 0)
    print("Done. " + ("Nothing had changed." if not read and not gone else ", ".join(
        [P.docs_words(read - inside - res.get("entries_twice", 0), inside) + " read"] * bool(read) + [
            P.docs_words(gone - out, out) + " taken out"] * bool(gone)) + "."))
    return 0
