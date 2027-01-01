"""overview.py: what hayfind is set to and what it holds, on one page (`hayfind config`, `config why`, `locations`).

    facts = gather(advanced=False, profile=None)   everything the page says, as plain data
    lines(facts), page(facts)                      the page
    share(facts)                                   the same facts without a name of the person's, for `doctor --share`
    folders(rules, db), left_out_gone(rules)       the folders alone; the left-out ones that aren't there any more
    why(path)                                      whether a place is indexed, and by which rule; why_lines() says it

The facts come first and the texts are made from them alone: a renderer looks nothing up. A folder, a name pattern, a
plug-in and what the last change was about each stand in a field of their own, so that a renderer can leave them out
(share() does). What a fact can't be told for is None, and its line isn't printed.

    version    the package's
    mac        {model, chip, memory_gb, free_disk_gb}
    model      {name, peak_gib, next}: the search model, None for exact search only; `next` is being built beside it
    by_meaning order.progress(): what search by meaning is ready for, only while many texts wait
    answers    the model that answers in chat; None until something knows it
    scans      {answer}: scans.answer, None in it for "not answered", which is told only when the index holds a PDF
               without text; None without an answer and without such a PDF
    schedule   when.lines(), whole, with {code, text} of `now` and `sleep`, the warning about a Mac that sleeps
    apps       [{app, name, builtin, state, count, noun}]: on, off or missing (switched on, not installed)
    folders    [{path, state, count, not_downloaded, scans, why, marker, in}] in the profile's order, by `state`
               (`scans`: always None, their number isn't told yet):
               indexed        `count` documents; `why` not_read_yet: no index run has looked at it;
                              not_counted: none found, and without the disk that may be wrong
               left_out       `why`: gone (nothing is there), away (its volume isn't connected), by_path (hayfind
                              never looks there, so only its path counts), marker (the file `marker` lies in `in`),
                              other_row (an indexed row whose place the row `in` leaves out, through a link say)
               waiting        macOS doesn't let the index job read it (`why` denied), or can't say now (cant_tell);
                              not_looked: no index run has looked where a left-out folder leads, maybe here
               not_found      `count` documents are kept
               refused        an indexed row that can't be used: denied, own_folder or file_row
    patterns   [{pattern, in}]: names left out, everywhere or in the folder `in`
    not_downloaded   what the last index run passed over because it's only in the cloud
    names      {on, count}: files found by their name; None when they are to be and there is no index to count them in
    default_skips    [words]; `skips` ([{kind, name, folders}]) and `keys` ([{key, value}]) only with advanced
    access     {ok, at}: Full Disk Access as the index job found it
    last_change      {at, who, changes, undo}; a change is {what, path or name or key, value}

Every count comes from the index. The disk is asked only what locations.Rules asks to place the profile's folders and
those above them (lstat, how a name is stored and, where the guard needs it to tell a name, one folder's own list):
nothing is walked, no file is opened or downloaded, and neither the server nor the venv is needed.

stdlib only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import copy
import json
import os
import plistlib
import re
import shlex
import shutil
import sqlite3
from datetime import datetime

from hayfind import common as C
from hayfind import config
from hayfind import locations as L

WIDTH = 20                                 # VIEW-1's label column, as when.WIDTH
CLOUD = "Library/Mobile Documents/com~apple~CloudDocs"
APP_WORDS = {"convo": ("Claude Code chats", "conversation"), "note": ("Apple Notes", "note"),
             "reminder": ("Apple Reminders", "reminder"), "page": ("Linked web pages", "page")}
OFF_KEPT = "   (off: searches leave it out; %s in the index; `hayfind apps off %s` can delete them)"      # MSG-3
OFF_EMPTY = "   (off)"
OFF_LINE = "off (hayfind apps switches them): "
ALWAYS = ("password managers, browser profiles and cookies, keychains, locked notes, Apple Mail's own mail "
          "folder, files that hold keys or passwords, and login folders such as .ssh and .aws")
CHANGE = "Change something: hayfind locations, exclude, apps, schedule, models"
NAMES_OFF = "off: only files that one of your documents mentions are listed, with that document"
GONE = "isn't there any more. If you renamed it, leave out the new name"
TO_BE_REMOVED = {"nothing": "nothing",
                 "waiting": "files you've left out, at the next run of the index job", "unknown": "can't tell now"}
HELD = "held: %s %s out. %s can still be found until you run hayfind collect --allow-deletes"
HELD_WHY = {"marker": "a %s file leaves", "browser": "a browser's file in the same folder leaves",
            "link": "a changed link leaves", "rule": "your changed settings leave"}
CLEAN_UP_DUE = ("clean-up: due. Text you took out is still in hayfind's files, where no search finds it. An index run "
                "cleans it out when there's enough free disk space and no search is open")
SCAN_LEFT = {True: "1 document couldn't be scanned for keys and passwords. What hayfind had of it stays searchable; if "
                   "it's new, that's only its name. hayfind may try again by itself; `hayfind collect --all` tries "
                   "again at once.",
             False: "%d documents couldn't be scanned for keys and passwords. What hayfind had of them stays searchable; "
                    "of new ones that's only the name. hayfind may try again by itself; `hayfind collect --all` "
                    "tries again at once."}

# ------------------------------------------------------------------ small things


def _quiet(ask, *args):
    """ask(*args), or None when it can't be told: one fact that fails never costs the page."""
    try:
        return ask(*args)
    except Exception:                                # noqa: BLE001
        return None


def _t(s):
    """A name on a terminal: no control character, and no line break that could begin a line of its own."""
    from hayfind.cli import term_text
    return term_text(str(s).replace("\r", "\\r").replace("\n", "\\n").replace("\t", "\\t"))


def _short(path):
    home = config.expand("~").rstrip("/")
    for h in (home, C.nfc(os.path.realpath(home))):          # a rule may name a place by where the home really is
        if path == h or path.startswith(h + "/"):
            return "~" + path[len(h):]
    return path


def shown(path):
    """A folder as the page writes it: ~ for the home folder, iCloud Drive by its name."""
    s = _short(path)
    return "iCloud Drive" if s == "~/" + CLOUD else _t(s)


def _arg(path):
    """A path as an argument to copy into a shell."""
    s = _short(path)
    if s.startswith("~/"):
        return _t("~/" + shlex.quote(s[2:]) if s[2:] else "~")
    return _t(s if s == "~" else shlex.quote(s))


def _count(n, noun):
    return "%d %s%s" % (n, noun, "" if n == 1 else "s")


def in_archives(n):
    return "1 file in an archive" if n == 1 else "%d files in archives" % n


def _time(at):
    """An aware datetime from a time as the index or the history keeps it; Python 3.9 wants a colon in its zone."""
    return datetime.fromisoformat(re.sub(r"([+-]\d\d)(\d\d)\Z", r"\1:\2", at)).astimezone()


def _when(at):
    """A time of the past as the page writes it: 14:05 today, else "22 December, 14:05"."""
    from hayfind import when
    return when.moment(_time(at), datetime.now().astimezone())


def _day(at):
    from hayfind.when import MONTHS
    t, now = _time(at), datetime.now().astimezone()
    return "%d %s%s" % (t.day, MONTHS[t.month - 1], " %d" % t.year if t.year != now.year else "")

# ------------------------------------------------------------------ the facts


def gather(advanced=False, profile=None, disk=True):
    """The facts. `profile` (a config.Profile) stands in for the one on disk: the page after a change that isn't
    written yet. Its folders are then judged by the new rules, with today's documents counted under them. The folders
    of a drive that doesn't answer are told as looked() has them. With `disk` False nothing is asked about the person's
    folders, and what the last index run found of them stands instead: for an answer to an app (facts.py), which must
    raise no question from macOS."""
    from hayfind import __version__
    prof = config.load() if profile is None else profile
    db = _index()
    r, there = looked(prof, db) if disk else (rules(prof, disk, db), None)
    try:
        facts = {"version": __version__, "mac": _mac(), "model": _quiet(_model, prof),
                 "by_meaning": _quiet(_by_meaning, prof, db), "answers": _answers(),
                 "scans": _scans(prof, r, db), "archives": _quiet(_archives, prof, db),
                 "schedule": _quiet(_schedule, prof if profile is not None else None),
                 "apps": _quiet(_apps, prof, db),
                 "folders": folders(r, db, there), "patterns": _patterns(r.s),
                 "not_downloaded": _quiet(_passed_over, db),
                 "names": _quiet(_names, prof, db), "default_skips": _default_words(r.s), "access": _quiet(_access, db),
                 "last_change": _quiet(_last_change)}
        if advanced:
            facts["skips"], facts["keys"] = _skips(r.s, db), _keys(prof._given)
        return facts
    finally:
        if db is not None:
            db.close()


def rules(prof, disk=True, db=None):
    """New locations.Rules for the Profile `prof`. With `disk` False they know where its folders lead from the index
    `db` (leads())."""
    first = os.environ.get("HAYFIND_FIRST_ROOT") if prof.get("locations") is None else None
    return L.Rules(L.settings(prof.get, None, first or None), disk=disk, leads=None if disk else leads(db))


def _asked(prof):
    """(the profile_store.Looks, its folders()) for the profile's folders."""
    from hayfind import profile_store
    looks = profile_store.Looks()
    return looks, looks.folders(rules(prof, disk=False).s)


def looked(prof, db=None):
    """(rules(prof), None), or beside a drive that doesn't answer rules that ask no disk and {folder: is it there?},
    None for no answer. For what is shown to a person at once: every folder of the profile is asked about first, with a
    limit."""
    looks, there = _asked(prof)
    return (rules(prof, disk=False, db=db), there) if looks.silent else (rules(prof), None)


def no_answer(there):
    """[path] of the profile's folders whose drive didn't answer (looked()), one that only skips something or only names
    documents among them."""
    return [path for path, got in (there or {}).items() if got is None]


def leads(db):
    """file_links.leads() of the index `db`; {} when there is none, or it can't be read now."""
    from hayfind import file_links
    try:
        return file_links.leads(db) if db is not None else {}
    except sqlite3.Error:
        return {}


def _index():
    try:
        return C.open_index(readonly=True)
    except (OSError, sqlite3.Error):
        return None


def _mac():
    from hayfind import tiers
    total = _quiet(tiers.memsize_bytes)
    free = _quiet(lambda: shutil.disk_usage(str(C.HOME) if C.HOME.exists() else os.path.expanduser("~")).free)
    return {"model": _quiet(_product) or "Mac",
            "chip": _quiet(_tool, "sysctl", "-n", "machdep.cpu.brand_string") or None,
            "memory_gb": int(round(total / 1024.0 ** 3)) if total else None,
            "free_disk_gb": int(free / 1e9) if free is not None else None}


def _tool(name, *args):
    from hayfind import scheduler
    return (scheduler.Probes()._text(name, *args) or "").strip()


def _product():
    """The Mac's name as Apple writes it (MacBook Air (13-inch, M3, 2024)), without what is in brackets."""
    name = plistlib.loads(_tool("ioreg", "-ard1", "-n", "product").encode("utf-8"))[0]["product-name"]
    return name.decode("utf-8", "replace").strip("\0 ").split(" (", 1)[0]


def _model(prof):
    from hayfind import tiers
    sel = tiers.current()
    key, nxt = None if sel.get("exact_only") else sel.get("main"), sel.get("next")
    if not key:
        return {"name": None, "peak_gib": None, "next": None}
    return {"name": tiers.display_name(key), "peak_gib": tiers.index_peak_gib(nxt or key),
            "next": tiers.display_name(nxt) if nxt else None}


def _by_meaning(prof, db):
    from hayfind import order, sources, tiers
    with open(str(C.P.vec_dir / tiers.current()["main_folder"] / "coverage.json"), encoding="utf-8") as f:
        cov = json.load(f)
    return order.progress(cov, C.meta_get(db, "index_gen"), prof.get("order.first"), sources.off_sources(prof))


def _archives(prof, db):
    """Whether hayfind looks into archives, and what goes from the index with them: `archives`, their own documents, and
    `documents`, the files in them. None while it can't look into any."""
    from hayfind import members
    from hayfind.readers import kinds
    if not kinds.ARCHIVES_READY:
        return None
    n = docs = None
    if db is not None:
        docs = _quiet(lambda: members.counted(db)[1])
        n = None if docs is None else sum(1 for (path,) in db.execute(
            "SELECT path FROM documents WHERE source='file' AND instr(doc_id, '//')=0") if L.is_archive(path or ""))
    return {"on": L.archives_on(prof.get), "archives": n, "documents": docs}


def _answers():
    """The model that answers in chat: nothing in hayfind knows it yet."""
    return None


def _schedule(prof=None):
    from hayfind import scheduler, when
    k = when.look()
    if prof is not None:
        eff = config.effective(prof)
        k = dict(k, prof=prof, eff=eff, sched=scheduler.schedule_settings(eff, prof))
    return {"lines": when.lines(k), "now": when.now(k),
            "sleep": when.sleep_note() if k["sched"]["big"] == "night" else None}


def _apps(prof, db):
    from hayfind import sources
    counts = dict(db.execute("SELECT source, COUNT(*) FROM documents GROUP BY source")) if db is not None else {}
    states, off = sources.switch_state(prof), sources.off_apps(db, prof)
    states.update({n: "off" for n, left in off.items() if n in states or left})   # one whose reader is gone too
    out = []
    for name in ["convo", "note", "reminder"] + [n for n in states if n not in ("convo", "note", "reminder", "file")]:
        state = states.get(name)
        if state is None or name == "page" and state == "on":        # the pages chats link to go with them
            continue
        words = APP_WORDS.get(name)
        out.append({"app": name, "name": words[0] if words else name, "builtin": words is not None, "state": state,
                    "count": counts.get(name, 0) if db is not None else None,
                    "noun": words[1] if words else "document"})
    return out


def _rows(s):
    """The profile's folders as Rows, in its order; an older profile's roots, then its exclusions."""
    if s.rows is not None:
        return s.rows
    return [L.Row(p, True, (), p, "roots") for p in s.roots] + [L.Row(p, False, (), p, "exclude.paths")
                                                                  for p in s.exclude]


def last_run(db):
    """{the path of an indexed folder: (its state, why)} as the last index run found them, for an answer that doesn't
    look at the disk. `why` is the rule of locations.py for one that is "refused" or "left_out": it's a file, a link to
    a place hayfind never reads, or it holds the marker file."""
    from hayfind.readers.files import REFUSED_ROW
    out = {}
    for path, state, reason, _at in _extra(db, "folder_states"):
        out[path] = (state, L.MARKER if state == "left_out" else next(
            (k for k, v in REFUSED_ROW.items() if v == reason), L.DENIED) if state == "refused" else None)
    return out


def _beside(f, there, found):
    """The folder `f` of folders() by looked()'s answer. Without rules that ask the disk nobody knows now that a folder
    is read which no index run has found, and nothing is known of one whose drive doesn't answer."""
    if f["state"] == "left_out" and f["why"] is None and there is not True:
        f["why"] = "cant_tell" if there is None else "away" if _away(f["path"]) else "gone"
    elif f["state"] in ("indexed", "not_found", "waiting"):
        if there is None:
            f.update(state="waiting", why="cant_tell")
        elif not there:
            f.update(state="not_found", why=None)
        elif f["state"] != "waiting" and found in (None, "missing"):
            f.update(state="waiting", why="not_looked")


def folders(r, db, there=None):
    """The profile's folders as the facts have them. What the last index run found of one counts for whether it can be
    read, since that job reads it and not whoever asks; that a folder isn't there, or its drive, is looked up now, or
    has been (`there`: looked())."""
    from hayfind.readers.files import _Drives
    rows = [x for x in _rows(r.s) if x.index is not None]
    problems, counts = {}, _counts(r, rows, db)
    for p in r.problems():
        problems.setdefault((p.row.path, p.row.index), p)
    seen = last_run(db)
    empty = {row.path for row in _Drives.away(r, db)} if r.disk and db is not None else ()
    denied = not seen and (_quiet(_job, db) or ({},))[0].get("file") == "denied"
    out = []
    for i, row in enumerate(rows):
        f = {"path": row.path, "state": "indexed" if row.index else "left_out", "count": None, "not_downloaded": None,
             "scans": None, "why": None, "marker": None, "in": None}
        p, (found, why) = problems.get((row.path, row.index)), seen.get(row.path, (None, None))
        rule = p.rule if p is not None else None
        # the folder itself is asked for: a row that is a link counts for the place it leads to
        a = r.read(r.follow(row.path).stored if r.disk else row.path, is_dir=True) if row.index else None
        if not row.index:
            if rule == L.MISSING:                        # then alone: _away() asks the disk
                f["why"] = "away" if _away(row.path) else "gone"
            elif rule == L.DENIED:
                f["why"] = "by_path"
        else:
            if rule in (L.DENIED, L.OWN_FOLDER, L.FILE_ROW):
                f.update(state="refused", why=rule)
            elif rule == L.MARKER:
                f.update(state="left_out", why="marker", marker=r.s.marker, **{"in": p.folder})
            elif a.rule == L.LEFT_OUT and rule != L.MISSING:
                f.update(state="left_out", why="other_row", **{"in": a.row.path if a.row is not None else None})
            elif not r.disk and found == "refused":
                f.update(state="refused", why=why)       # what the path alone doesn't say
            elif not r.disk and found == "left_out":
                f.update(state="left_out", why=why, marker=r.s.marker)
            else:
                n, evicted, inside = counts[i] if counts is not None else (None, 0, 0)
                # without a look at the disk a 0 proves nothing: a link may lead to where the documents are filed
                f.update(count=n if r.disk else n or None, not_downloaded=evicted or None,
                         in_archives=inside or None)
                if rule == L.MISSING or not r.disk and found == "missing" or row.path in empty:
                    f["state"] = "not_found"
                elif found == "denied" or denied:
                    f.update(state="waiting", why="denied")
                elif found == "cant_tell" or rule == L.CANT_TELL and found not in ("ok", "evicted"):
                    f.update(state="waiting", why="cant_tell")
                elif not a.known and a.reason == L.NOT_LOOKED:
                    f.update(state="waiting", why="not_looked")
                else:
                    if found is None and not n:
                        f["why"] = "not_read_yet"
                    elif not r.disk and counts is not None and not n:
                        f["why"] = "not_counted"
        if there is not None:
            _beside(f, there.get(row.path), found)
        out.append(f)
    return out


def _away(path):
    """True when `path` lies on a volume that isn't connected."""
    parts = path.split("/")
    return parts[1:2] == ["Volumes"] and len(parts) > 3 and not os.path.lexists("/".join(parts[:3]))


def _extra(db, name):
    from hayfind import schema
    return (_quiet(schema.extra_rows, db, name) or []) if db is not None else []


def _counts(r, rows, db):
    """[(documents, those not downloaded, files in archives, which aren't among the documents)] for each Row: every
    document counts once, for the closest folder of the list it lies in. None without an index."""
    if db is None:
        return None
    try:
        docs = db.execute("SELECT path, doc_id, state FROM documents WHERE source='file'").fetchall()
    except sqlite3.Error:
        return None
    from hayfind import members
    got = [[0, 0, 0] for _ in rows]
    for i, (_path, doc_id, state) in _placed(r, rows, docs):
        inside = members.is_member(doc_id)
        got[i][2 if inside else 0] += 1
        got[i][1] += state == "evicted" and not inside
    return [tuple(x) for x in got]


def _placed(r, rows, docs):
    """(the number of the closest of `rows` it lies in, the document) for each of `docs`, whose first two values are
    path and doc_id. One that lies in none is left out."""
    exact, folded = {}, {}
    for i in sorted(range(len(rows)), key=lambda n: len(r.follow(rows[n].path).stored)):
        for name in r.names_below(rows[i].path):         # a closer folder comes later and takes a name both have
            exact[name] = folded[r.G.folded(name)] = i
    for doc in docs:
        p = doc[0] or doc[1][len("file:"):]
        i = _closest(p, exact)
        i = _closest(r.G.folded(p), folded) if i is None else i      # a folder that isn't there, written another way
        if i is not None:
            yield i, doc


def _closest(name, places):
    while True:
        if name in places:
            return places[name]
        up = os.path.dirname(name)
        if up == name:
            return None
        name = up


# A PDF without text is stored as its header line alone; so is one whose converter failed (an encrypted one), but no
# doc_producer row names that. A chunk the secret scan withheld has another beginning.
_PDFS = """SELECT d.path, d.doc_id, d.n_chunks = 1 AND EXISTS (SELECT 1 FROM chunks c WHERE c.doc_id = d.doc_id
             AND substr(c.text, 1, 6) = 'File: ' AND instr(c.text, char(10)) = 0)
           FROM documents d WHERE d.source = 'file' AND lower(substr(d.doc_id, -4)) = '.pdf'
             AND EXISTS (SELECT 1 FROM doc_producer p WHERE p.doc_id = d.doc_id)"""


def _pdfs(r, db):
    """{an indexed folder of the profile: (its PDFs hayfind has read, those of them without text)}; {} when that can't
    be told."""
    rows, out = [x for x in _rows(r.s) if x.index is not None], {}
    try:
        docs = db.execute(_PDFS).fetchall() if db is not None else []
    except sqlite3.Error:
        return {}
    for i, (_path, _doc_id, empty) in _placed(r, rows, docs) if docs else ():
        if rows[i].index:
            n, without = out.get(rows[i].path, (0, 0))
            out[rows[i].path] = (n + 1, without + empty)
    return out


def pdfs_of(prof):
    """_pdfs() for the Profile `prof` and the index as it is."""
    db = _index()
    try:
        return _pdfs(rules(prof), db)
    finally:
        if db is not None:
            db.close()


def _scans(prof, r, db):
    answer = prof.get("scans.answer")
    return {"answer": answer} if answer or any(without for _n, without in (_quiet(_pdfs, r, db) or {}).values()) \
        else None


def _names(prof, db):
    """{on, count} of the files found by their name alone, or None: a count nobody can tell isn't 0."""
    from hayfind.readers import names
    v = names.overview(prof, db)
    return dict(v, count=v["count"] or 0) if v["count"] is not None or not v["on"] else None


def _patterns(s):
    return [{"pattern": p, "in": None} for p in s.patterns] + [
        {"pattern": p, "in": row.path} for row in s.rows or () for p in row.skip]


def left_out_gone(r, there=None):
    """[path] of the folders left out that aren't there any more. For status and doctor: one lstat for each, or none
    with looked()'s answers `there`."""
    if there is not None:
        return [row.path for row in _rows(r.s) if row.index is False and there.get(row.path) is False
                and not _away(row.path)]
    return [p.row.path for p in r.problems() if p.rule == L.MISSING and p.row.index is False
            and not _away(p.row.path)]


def _default_words(s):
    """The default skips in words; an older profile has only those that go by a name or a size."""
    rows = ["~/Library", "apps", "photo and music libraries"] if s.rows is not None else []
    return rows + ["hidden folders", ".git", "node_modules", ".Trash", "text files over 2 MB"]


def _skips(s, db):
    """Every skip that isn't a row of the person's: {kind, name, folders}, `folders` as many as it stopped in the last
    whole index run (None: not counted, or no such run)."""
    from hayfind.readers import files
    counted = {(rule, name): n for rule, name, n in _extra(db, "name_skips")}
    ran = bool(_extra(db, "folder_states"))
    out = []

    def add(kind, rule, names):
        for name in names:
            out.append({"kind": kind, "name": name, "folders": counted.get((rule, name), 0) if ran else None})
    if s.rows is not None:
        add("place", L.DEFAULT_SKIP, L.DEFAULT_PLACES)
        add("folder", L.DEFAULT_SKIP, L.DEFAULT_FOLDER_NAMES)
    add("hidden", L.HIDDEN, (".*",))
    add("folder", L.TOOL_FOLDER, sorted(files.BUILTIN_SKIP_DIRS))
    add("own", L.DIR_NAME, s.dir_names)
    add("own", L.PATTERN, sorted(set(s.patterns) | {p for row in s.rows or () for p in row.skip}))
    for name, size in (("text", files.MAX_TEXT_BYTES), ("mail", files.MAX_EML_BYTES),
                       ("pdf", files.MAX_BINARY_BYTES)):
        out.append({"kind": "size", "name": name, "folders": None, "mb": size // 1000000})
    return out


def _keys(data, above=""):
    """[{key, value}] of what the profile itself holds, its lists whole."""
    out = []
    for k, v in data.items():
        out += _keys(v, above + k + ".") if isinstance(v, dict) and v else [{"key": above + k, "value": v}]
    return out


def _job(db):
    """({source: answer}, start, end) of the index job's last run that looked: what doctor goes by (job_access)."""
    if db is None:
        return {}, None, None
    for started, ended, raw in db.execute("SELECT started, ended, stats FROM runs WHERE kind='collect' "
                                          "AND instr(stats, ?) > 0 ORDER BY julianday(started) DESC, rowid DESC",
                                          ('"job_run"',)):
        try:
            stats = json.loads(raw)
        except (TypeError, ValueError):
            continue
        got = {k[len("access."):]: v for k, v in stats.items() if k.startswith("access.")}
        if got and "job_run" in stats:
            return got, started, ended
    return {}, None, None


def _passed_over(db):
    """How many files and folders the last whole index run passed over because they're only in the cloud."""
    row = db.execute("SELECT stats FROM runs WHERE kind='collect' AND stats LIKE '%\"access.file\"%' "
                     "ORDER BY julianday(started) DESC, rowid DESC LIMIT 1").fetchone()
    return json.loads(row[0]).get("evicted_skipped") or None if row else None


def _access(db):
    """Whether the index job has Full Disk Access: no when macOS denied it something, yes when it read a place that
    can't be read without it, else nobody knows."""
    from hayfind import setup
    got, at, end = _job(db)
    if at is None:
        return None
    states = [] if end is None else [
        x for x in _extra(db, "folder_states") if _time(at) <= _time(x[3]) <= _time(end)]    # not a run from a terminal
    if "denied" in got.values() or any(state == "denied" for _p, state, _r, _a in states):
        return {"ok": False, "at": at}
    if "ok" in (got.get("note"), got.get("reminder")) or got.get("file") == "ok" and any(
            state == "ok" and setup.protected_where(p) for p, state, _r, _a in states):
        return {"ok": True, "at": at}
    return None


def _last_change():
    from hayfind import newcommands, profile_store
    last = next((e for e in reversed(profile_store.history()) if e["done"]), None)
    if last is None:
        return None
    return {"at": last["at"], "who": last["who"], "changes": _changes(last["changes"]),
            "undo": newcommands.offered("config undo")}


def _changes(changed):
    """What changed, one entry for each folder, name or setting."""
    out = []

    def say(what, **field):
        out.append(dict({"what": what, "path": None, "name": None, "key": None, "value": None}, **field))
    if "locations" in changed and not isinstance((changed["locations"] or {}).get("was"), list) and isinstance(
            (changed["locations"] or {}).get("now"), list):
        say("new_list")
        changed = {k: v for k, v in changed.items() if k not in ("locations", "roots", "exclude.paths")}
    for key, v in changed.items():
        was, now = (v or {}).get("was"), (v or {}).get("now")
        if key in ("id_roots", "contract_version"):          # follow from the others
            continue
        if key in ("locations", "roots", "exclude.paths") and (was is not None or now is not None):
            a, b = _by_path(was, key), _by_path(now, key)
            for p in list(b) + [p for p in a if p not in b]:
                x, y = a.get(p), b.get(p)
                if x == y:
                    continue
                what = "taken_off" if y is None else "names_in" if y[0] is None or x is not None and x[0] == y[0] \
                    else "added" if y[0] else "left_out"
                say(what, path=config.expand(p))
        elif key == "exclude.patterns":
            a, b = was or [], now or []
            for p in [p for p in b if p not in a]:
                say("name_out", name=p)
            for p in [p for p in a if p not in b]:
                say("name_in", name=p)
        else:
            say("setting", key=key, value=[] if key == "order.first" and now is None else now)      # None: not told
    return out


def _by_path(value, key):
    """{path as written: (index, skip)} of a list of folders as the history keeps it."""
    out = {}
    for x in value if isinstance(value, list) else ():
        if isinstance(x, dict) and isinstance(x.get("path"), str):
            out[x["path"]] = (x.get("index"), x.get("skip") or [])
        elif isinstance(x, str):
            out[x] = (key == "roots", [])
    return out


def _since(row):
    """When the person left the place of the Row `row` out, by the history; None when it was done by hand or before
    there was one."""
    from hayfind import profile_store

    def out(value):
        return any(config.expand(p).rstrip("/") == row.path and not index
                   for p, (index, _skip) in _by_path(value, row.source).items())
    for e in reversed(profile_store.history()):
        v = (e["changes"] or {}).get(row.source) if e["done"] else None
        if v and out(v.get("now")) and not out(v.get("was")):
            return e["at"] if e["who"] is not None and v.get("was") is not None else None
    return None

# ------------------------------------------------------------------ the page


def _line(label, text):
    return label.ljust(WIDTH) + text


def lines(facts):
    """The page as lines, from the facts alone."""
    mac, set_to = facts["mac"], []
    has = [x for x in (mac["chip"], "%d GB memory" % mac["memory_gb"] if mac["memory_gb"] else None,
                       "%d GB free disk" % mac["free_disk_gb"] if mac["free_disk_gb"] is not None else None) if x]
    parts = [["hayfind %s on this %s%s" % (facts["version"], _t(mac["model"]), ": " + ", ".join(has) if has else "")]]
    m = facts["model"]
    if m is not None:
        from hayfind import fit
        text = _t(m["name"]) if m["name"] else "off: searches go by exact words only"
        if m["next"]:
            text += ", until the index of %s is done" % _t(m["next"])
        if m["peak_gib"]:
            text += ", about %s GB while it indexes" % fit.about(m["peak_gib"])
        set_to.append(_line("Search by meaning", text))
    if facts["by_meaning"]:
        from hayfind import order
        set_to.append(_line("Ready so far", order.words(facts["by_meaning"], shown)))
    if facts["answers"]:
        set_to.append(_line("Answers in chat", _t(facts["answers"])))
    if facts["schedule"]:
        set_to += facts["schedule"]["lines"]
        if facts["schedule"]["sleep"]:
            set_to.append(_line("Night", facts["schedule"]["sleep"]))
    if facts["scans"]:
        from hayfind import plan
        set_to.append(_line("Scans", plan.scans_line(facts["scans"]["answer"])))
    if facts.get("archives"):
        a = facts["archives"]
        n, inside = a["archives"], a["documents"]
        text = in_archives(inside) if inside and not n else _count(n, "archive") + (
            ", with %s in %s" % (_count(inside, "file"), "it" if n == 1 else "them") if inside else "") if n else ""
        set_to.append(_line("Archives", "off: hayfind doesn't look into them" if not a["on"] else "on" + ": " * bool(
            text) + text))
    parts += [set_to, ["APPS"] + [_app_line(a) for a in facts["apps"]] if facts["apps"] else [], folder_lines(facts)]
    if facts["names"]:
        n = facts["names"]["count"]
        on = "on: %s hayfind can't read %s found by %s name" % (
            (_count(n, "file"),) + (("is", "its") if n == 1 else ("are", "their")))
        parts.append(["FILES BY NAME", "  " + (on if facts["names"]["on"] else NAMES_OFF)])
    left = ["ALWAYS LEFT OUT (can't be changed)", "  " + ALWAYS]
    if "skips" in facts:
        left += ["LEFT OUT BY DEFAULT, OR BY A NAME YOU CHOSE"] + _skip_lines(facts["skips"])
    else:
        left += ["LEFT OUT BY DEFAULT (hayfind config --advanced shows them all, and how many folders each name rule "
                 "skipped)", "  " + ", ".join(facts["default_skips"])]
    parts.append(left)
    if facts.get("keys"):
        parts.append(["EVERY KEY IN THE PROFILE"] + [
            "  %s = %s" % (_t(k["key"]), _t(json.dumps(k["value"], ensure_ascii=False))) for k in facts["keys"]])
    end = []
    if facts["access"]:
        end.append(_line("Full Disk Access", ("the index job has it, checked %s" if facts["access"]["ok"] else
                                              "the index job doesn't have it, checked %s"
                                              ) % _when(facts["access"]["at"])))
    if facts["last_change"]:
        end.append(_line("Last change", _change_line(facts["last_change"])))
    out = []
    for part in [p for p in parts + [end, [CHANGE]] if p]:
        out += [""] * bool(out) + part
    return out


def page(facts):
    return "\n".join(lines(facts))


def _app_line(a):
    text = ""
    if a["state"] == "missing":
        text = "switched on, but its reader isn't installed"
        if a["count"]:
            text += ". %s stay in the index" % _count(a["count"], a["noun"]) if a["count"] > 1 else \
                ". %s stays in the index" % _count(a["count"], a["noun"])
    elif a["count"] is not None and (a["count"] or a["state"] == "on"):
        text = _count(a["count"], a["noun"]) + (" hidden, not deleted" if a["state"] == "off" else "")
    return ("  %-5s %-19s %s" % ("off" if a["state"] == "off" else "on", _t(a["name"]), text)).rstrip()


def folder_lines(facts):
    """The FOLDERS part, which `hayfind locations` prints alone."""
    rows = [(_STATES[f["state"]], shown(f["path"]), _folder_words(f)) for f in facts["folders"]]
    rows += [("by name", _t(p["pattern"]), "left out in %s" % shown(p["in"]) if p["in"] else
              "left out everywhere") for p in facts["patterns"]]
    wide = max([24] + [len(name) for _s, name, _w in rows if len(name) <= 48])
    out = ["FOLDERS"] + [("  %-11s %s  %s" % (s, name.ljust(wide), words)).rstrip() for s, name, words in rows]
    if not rows:
        out.append("  none yet: hayfind locations add FOLDER")
    more = (facts.get("not_downloaded") or 0) - sum(f["not_downloaded"] or 0 for f in facts["folders"])
    if more > 0:
        out.append("  In the last index run, %s in these places %s not downloaded, never fetched and not read."
                   % (_count(more, "more file"), "was" if more == 1 else "were"))
    return out


_STATES = {"indexed": "indexed", "left_out": "left out", "waiting": "waiting", "not_found": "not found",
           "refused": "not indexed"}


def _folder_words(f):
    n = _count(f["count"], "document") if f["count"] is not None else None
    if n and f.get("in_archives"):
        n += " and " + in_archives(f["in_archives"])
    if f["state"] == "indexed":
        if f["why"] == "not_counted":
            return "not counted"
        if n is None or f["why"] == "not_read_yet":
            return "not read yet"
        return "   ".join([n] + (["%s, not read yet" % _count(f["scans"], "scan")] if f["scans"] else []) + (
            ["%d not downloaded, never fetched" % f["not_downloaded"]] if f["not_downloaded"] else []))
    if f["why"] == "not_looked":
        return "hayfind can't tell before the next index run whether it's left out"
    if f["state"] == "waiting":
        need = "needs Full Disk Access" if f["why"] == "denied" else "can't be looked at now"
        return need + (". %s kept, not updated" % n if f["count"] else "")
    if f["state"] == "not_found":
        return "%s kept in the index" % n if f["count"] else ""
    return {None: "", "gone": GONE,
            "away": "its volume isn't connected",
            "cant_tell": "can't be looked at now",
            "by_path": "hayfind never looks in here anyway",
            "marker": "there's a file named %s in %s" % (_t(f["marker"]), shown(f["in"]) if f["in"] else ""),
            "other_row": "because %s is left out" % shown(f["in"]) if f["in"] else
                         "because another row of the list leaves it out",
            L.DENIED: "hayfind never reads this place, and no setting changes that",
            L.OWN_FOLDER: "this is hayfind's own folder",
            L.FILE_ROW: "this isn't a folder"}[f["why"]]


def _skip_lines(skips):
    """What else is left out, for the page with every setting."""
    size = {"text": "text files over %d MB", "mail": "mail files over %d MB", "pdf": "PDF and Office files over %d MB"}
    out = []
    for s in skips:
        name = size[s["name"]] % s["mb"] if s["kind"] == "size" else _t(s["name"])
        said = {"place": "", "folder": "folders of this name",
                "hidden": "files and folders whose name begins with a dot",
                "own": "a name you chose", "size": ""}[s["kind"]]
        if s["folders"]:
            said += "%s%s skipped in the last index run" % (": " if said else "", _count(s["folders"], "folder"))
        out.append(("  %-24s  %s" % (name, said)).rstrip())
    return out


def _change_line(c):
    """{WHEN}, {WHO}: {WHAT}."""
    return "%s, %s: %s.%s" % (_when(c["at"]), _t(c["who"]) if c["who"] else "not through hayfind",
                              changes_words(c["changes"]) or "the profile was changed",
                              " `hayfind config undo` shows how to take it back, and asks" if c["undo"] else "")


def changes_words(changes):
    """The first three of _changes() in words, and how many more there are."""
    words = {"new_list": "the folder list has its new form", "taken_off": "took %s off the list",
             "names_in": "changed which names are left out in %s", "added": "added %s", "left_out": "left out %s",
             "name_out": "left out %s everywhere", "name_in": "stopped leaving out %s", "setting": "set %s",
             "old_form": "the folder list has its old form again"}
    said = []
    for x in changes[:3]:
        thing = shown(x["path"]) if x["path"] else _t(x["name"] or "") if x["name"] else _t(x["key"] or "")
        if x["key"] == "order.first" and x["value"] is not None:
            from hayfind import order
            thing += " to " + order.said(x["value"])
        elif x["value"] is not None:
            thing += " to " + _t(x["value"] if isinstance(x["value"], str) else json.dumps(x["value"],
                                                                                            ensure_ascii=False))
        said.append(words[x["what"]] % thing if "%s" in words[x["what"]] else words[x["what"]])
    if len(changes) > 3:
        said.append("%d more" % (len(changes) - 3))
    return ", ".join(said)

# ------------------------------------------------------------------ the same without names


def share(facts):
    """The facts for a public issue: every folder is `folder 1`, `folder 2`, every pattern `pattern 1` and a plug-in
    `plugin-1`, the same one everywhere on the page. The last change keeps what was changed, not to what, and not
    which program asked. The profile's keys and values aren't in it."""
    from hayfind import order
    facts, names = copy.deepcopy(facts), {}
    facts.pop("keys", None)

    def label(kind, name, sep=" "):
        known = names.setdefault(kind, {})
        return known.setdefault(name, "%s%s%d" % (kind, sep, len(known) + 1)) if name is not None else None
    for a in facts["apps"] or ():
        if not a["builtin"]:
            a["app"] = a["name"] = label("plugin", a["app"], "-")
    for f in facts["folders"]:
        f["path"], f["in"] = label("folder", f["path"]), label("folder", f["in"])
        if f["marker"] not in (None, config.defaults()["exclude"]["marker_file"]):
            f["marker"] = "<name>"
    for p in facts["patterns"]:
        p["pattern"], p["in"] = label("pattern", p["pattern"]), label("folder", p["in"])
    for s in facts.get("skips") or ():
        if s["kind"] == "own":
            s["name"] = label("pattern", s["name"])
    ready, known = facts["by_meaning"], {source for source, _word, _turn in order.KINDS}
    for names_ in [r["what"] for r in ready["ready"]] + [ready["to_do"]] if ready else ():
        names_[:] = [x if x in known else label("folder", x) if x.startswith("/") else label("plugin", x, "-")
                     for x in names_]
    last = facts["last_change"]
    if last:
        last["who"] = last["who"] and "a program"
        for c in last["changes"]:
            c.update(path=label("folder", c["path"]), name=label("pattern", c["name"]), value=None)
            if c["key"] not in config.SCHEMA:
                c["key"] = c["key"] and "<key>"
    return facts

# ------------------------------------------------------------------ one place: why


NO_ANSWER = "a drive isn't answering"                    # a reason of cant_tell


def why(path):
    """{path, folder, answer, rule, row, other, place, pattern, reason, target, since, app, size_mb, not_downloaded,
    itself, marker, list, can_add}: whether the place is indexed, and what decides. `answer` is indexed, not_indexed,
    by_name, not_by_name or cant_tell; `rule` is the one locations.Rules decided by, or kind, size or app where
    the file itself or an app's switch does. A place that isn't there is answered by the rules as well. `itself` says whether the rule
    is about this very place and not a folder above it, `marker` is the marker file's name,
    `list` False for an older profile, where a folder can't be added inside one that is left out, and `can_add` False
    when no row can be written for the folder that why_lines() would else tell to add. A folder of the profile that is
    a link is answered by the folder it leads to, as the index job reads it.

    The profile's folders and the place are asked about first, with a limit (looked()). Of a place on a drive that
    doesn't answer nothing is known: cant_tell, with the reason NO_ANSWER. Any other place is judged by the disk
    without the folders that gave no answer, and is cant_tell too, with the reason locations.NOT_LOOKED, when one of
    those may decide it."""
    prof, full = config.load(), C.nfc(os.path.abspath(config.expand(path)))
    looks, there = _asked(prof)
    if looks.there(full) is None:
        return _said(rules(prof, disk=False), full, path.endswith("/") or not os.path.splitext(full)[1], "cant_tell",
                     L.CANT_TELL, reason=NO_ANSWER)
    if not looks.silent:
        return _why(path, full, prof, rules(prof))
    s, silent = rules(prof, disk=False).s, {p for p, got in there.items() if got is None}
    r = without(s, silent)
    out = _why(path, full, prof, r)
    if _may_decide(s, silent, full, out):
        return _said(r, full, out["folder"], "cant_tell", L.CANT_TELL, reason=L.NOT_LOOKED)
    return out


def without(s, silent):
    """locations.Rules that ask the disk, for the settings `s` without the folders `silent`, which gave no answer."""
    few = {k: tuple(p for p in getattr(s, k) if p not in silent) for k in ("roots", "exclude", "id_roots")}
    return L.Rules(s._replace(rows=s.rows and tuple(x for x in s.rows if x.path not in silent), **few))


def _may_decide(s, silent, full, out):
    """May one of the folders `silent`, which gave no answer, decide about the place `full`, of which the others say
    `out`? One leads there by what the last index run found, or no run has looked where it leads."""
    if out["rule"] in (L.DENIED, L.OWN_FOLDER) or out["rule"] == "app" and out["answer"] == "not_indexed":
        return False                                     # no folder of the list decides that
    db = _index()
    try:
        held = leads(db)
    finally:
        if db is not None:
            db.close()
    row = L.Rules(s, disk=False, leads=held).read(full, is_dir=out["folder"]).row
    if row is not None and row.path in silent:
        return True
    read = out["answer"] != "not_indexed" or out["rule"] == "size"       # only a row that says otherwise changes it
    rows = [(x.path, x.index) for x in s.rows] if s.rows is not None else [(p, True) for p in s.roots] + [
        (p, False) for p in s.exclude]
    return bool(L.unlooked([p for p, index in rows if p in silent and index is not read], held))


def _why(path, full, prof, r):
    """why() by the Rules `r`, which ask the disk."""
    from hayfind.readers import files
    asked, pl = full, r.place(full)
    if any(L._norm(p) == L._norm(full) for p in _listed(r.s)):
        to = r.follow(full)                              # by the rules for folders, whatever the link is named
        if to.kind == "dir" and not to.refused:
            full, pl = to.stored, to
    name = os.path.basename(full)
    folder = pl.kind == "dir" or pl.kind is None and (path.endswith("/") or not os.path.splitext(name)[1])
    app = _app_at(full, folder)
    a = r.left_out(full) if app else None
    if app and a.known and not a.yes:
        on = _app_on(app, prof)
        return _said(r, asked, folder, "indexed" if on else "not_indexed", "app", app=app)
    a = r.read(full, is_dir=folder) if a is None or a.rule == L.NOT_LEFT_OUT else a
    out = _said(r, asked, folder, "cant_tell", a.rule)
    at = a.folder or (r.follow(a.row.path).stored if a.row is not None else None)
    out.update(itself=at == pl.stored, row=a.row.path if a.row is not None else None,
               other=a.other.path if a.other is not None else None,
               place=a.folder, pattern=a.pattern, reason=a.reason,
               target=a.target.rule if a.target is not None else None)
    if not a.known:
        return out
    out["answer"] = "indexed" if a.rule == L.INDEXED else "not_indexed"
    if a.rule == L.LEFT_OUT:
        out["since"] = _quiet(_since, a.row)
    elif a.rule == L.DENIED:                             # is it the file, or the folder it's in?
        up = r.read(os.path.dirname(full), is_dir=True)
        out["place"] = os.path.dirname(full) if folder or up.known and up.rule == L.DENIED else None
    elif a.rule in (L.NO_ROW, L.DEFAULT_SKIP, L.HIDDEN, L.TOOL_FOLDER):
        near = r.follow(full if folder else os.path.dirname(full))
        out["can_add"] = r._refuses(None, near) is None
    elif a.rule == L.INDEXED and not folder:
        name = os.path.basename(full)
        if not files._takes(name) or files.kind_of(name) == files.K.ARCHIVE and not L.archives_on(prof.get):
            on = prof.get("names.search") is True
            out.update(answer="by_name" if on else "not_by_name", rule="kind")
        elif pl.kind is not None:
            try:
                st = os.stat(full)
            except OSError:
                st = None
            if st is not None and files._too_big(files.kind_of(name), st.st_size):
                out.update(answer="not_indexed", rule="size", size_mb=_limit(files, files.kind_of(name)))
            elif st is not None and C.is_dataless(st):
                out["not_downloaded"] = True
    return out


def _listed(s):
    """The folders of the settings `s`, as the profile has them."""
    return [x.path for x in s.rows] if s.rows is not None else list(s.roots) + list(s.exclude)


def _said(r, path, folder, answer, rule, **more):
    return dict({"path": path, "folder": folder, "answer": answer, "rule": rule, "row": None, "other": None,
                 "place": None, "pattern": None, "reason": None, "target": None, "since": None, "app": None,
                 "size_mb": None, "not_downloaded": None, "itself": False, "can_add": None,
                 "marker": r.s.marker, "list": not r.old}, **more)


def _limit(files, kind):
    return (files.MAX_TEXT_BYTES if kind in ("md", "txt", "html") else files.MAX_EML_BYTES if kind in files.MAILS else
            files.MAX_BINARY_BYTES) // 1000000


def _app_at(path, folder):
    """The app that keeps its own data at `path`, where hayfind reads it as the app's: convo, note or reminder."""
    places = [(app, p) for app, p in _quiet(L.store_places) or ()]
    if folder or path.endswith(".jsonl"):
        places.append(("convo", str(C.PROJECTS)))
    for app, p in places:
        for top in {C.nfc(p), C.nfc(os.path.realpath(p))}:
            if path == top or path.startswith(top.rstrip("/") + "/"):
                return app
    return None


def _app_on(app, prof):
    from hayfind import sources
    return sources.switch_state(prof).get(app) == "on"


def why_lines(w):
    """VIEW-3: the answer, then the rule in one sentence and what would change it."""
    p, rule = shown(w["path"]), w["rule"]
    this = "folder" if w["folder"] else "file"
    near = w["path"] if w["folder"] else os.path.dirname(w["path"])
    row, place = shown(w["row"]) if w["row"] else "", shown(w["place"]) if w["place"] else ""
    first = "%s: %s" % (p, {"indexed": "indexed.", "not_indexed": "not indexed.", "by_name": "found by name only.",
                            "not_by_name": "not found by its name.", "cant_tell": "can't tell now."}[w["answer"]])
    if rule == L.LEFT_OUT:
        since = " You did that on %s." % _day(w["since"]) if w["since"] else ""
        if w["itself"] and not w["folder"]:
            return [first, "You left out this file.%s To bring it back: hayfind locations remove %s"
                    % (since, _arg(w["path"]))]
        return [first, "%s is left out.%s To bring this folder back: hayfind locations include %s"
                % (row, since, _arg(near))]
    if rule == L.INDEXED and w["other"]:
        said = "%s is indexed, and it's closer to this %s than %s, which is left out." % (row, this, shown(w["other"]))
    elif rule == L.INDEXED:
        said = "%s is indexed." % row if not w["itself"] else "It's one of the folders you index."
    elif rule == L.DENIED:
        return ["%s hayfind never reads this %s, and no setting changes that." % (first, "folder" if w["place"] else
                                                                                  "file")]
    elif rule == L.MARKER:
        return ["%s There's a file named %s in %s. Remove it to index the folder." % (
            first, _t(w["marker"] or ""), place)]
    elif rule == L.DEFAULT_SKIP:
        return ["%s hayfind leaves out %s%s" % (first, place, "." if w["can_add"] is False else
                                                " unless you add a folder in it: hayfind locations add %s" % _arg(near))]
    elif rule == L.PATTERN:
        return ["%s You leave out %ss named %s in %s." % (
            first, "file" if w["itself"] and not w["folder"] else "folder", _t(w["pattern"]),
            "every folder" if w["row"] is None else row)]
    elif rule == "kind":
        return ["%s hayfind can't read this kind of file%s" % (first, "." if w["answer"] == "by_name" else (
            ", and finding files by name is off. If one of your documents mentions it, it's listed there."))]
    else:
        return ["%s %s" % (first, _why_else(w, place, near))]
    if w["not_downloaded"]:
        said += " It isn't downloaded to this Mac, and hayfind never fetches it."
    return [first, said]


def _why_else(w, place, near):
    """The cases VIEW-3 has no sentence for."""
    rule, app = w["rule"], APP_WORDS.get(w["app"] or "", ("",))[0]
    if rule == L.CANT_TELL and w["reason"] in (NO_ANSWER, L.NOT_LOOKED):
        return "It can't be looked at now, because %s. What hayfind has of it stays." % NO_ANSWER if (
            w["reason"] == NO_ANSWER) else "hayfind can't tell before the next index run whether it's left out."
    leads = {L.LEFT_OUT: "which is left out", L.DENIED: "which hayfind never reads",
             L.OWN_FOLDER: "hayfind's own folder",
             L.MARKER: "which a file named %s leaves out" % _t(w["marker"] or "")}
    if rule == "app":
        return ("%s keeps its data here, and hayfind reads it from there." % app).replace(
            "Claude Code chats keeps its data", "Claude Code keeps its chats").replace(
            "reads it", "reads them" if w["app"] == "convo" else "reads it") if w["answer"] == "indexed" else \
            "%s: switched off. `hayfind apps` lists the apps." % app
    if rule in (L.HIDDEN, L.TOOL_FOLDER):
        if w["itself"] and not w["folder"]:
            return "hayfind leaves out files whose name begins with a dot."
        what = "folders named %s" % _t(os.path.basename(w["place"])) if rule == L.TOOL_FOLDER else "hidden folders"
        if w["list"] and w["can_add"] is not False:
            return "hayfind leaves out %s unless you add one: hayfind locations add %s" % (what, _arg(near))
        return "hayfind leaves out %s, here %s." % (what, place)
    if rule == L.LINK_TARGET:
        return "It's a link to %s." % ((place + ", " if place else "a place ") + leads.get(
            w["target"], "which isn't in a folder you index" if w["target"] == L.NO_ROW else "which is left out"))
    if rule == L.NO_ROW and w["can_add"] is False:
        return "It isn't in a folder you index, and %s can't be added by itself: passwords or keys may be kept there." % (
            shown(near))
    return {
        L.NO_ROW: "It isn't in a folder you index. To add its folder: hayfind locations add %s" % _arg(near),
        L.OWN_FOLDER: "It's in hayfind's own folder, which hayfind never reads.",
        L.DIR_NAME: "You leave out folders named %s everywhere." % _t(w["pattern"] or ""),
        L.LINK_FOLDER: "It's a link to the folder %s, and hayfind doesn't follow those." % place,
        L.LINK_OUTSIDE: "It's a link to %s, outside the folder you index it in." % place,
        L.LINK_GONE: "It's a link to %s, and nothing is there." % place,
        L.CANT_TELL: "macOS doesn't let hayfind look (%s). What hayfind has of it stays." % _t(w["reason"] or "?"),
        "size": "hayfind leaves out files of this kind over %s MB." % w["size_mb"],
    }.get(rule, "A rule named %s decides that." % rule)

# ------------------------------------------------------------------ status, and the commands


def to_be_removed(answers=True):
    """What status says of what is left out and still in the index: "nothing", "waiting" or "unknown", for files from
    profile_store.waiting(), which asks about no other kind (0.1.6 needs no more), and for chats, notes and reminders
    from removal.count(); None for a profile without `locations`. Seconds for a big index. With `answers` False a drive
    doesn't answer: no file is asked about, and nobody knows."""
    if config.load().get("locations") is None:
        return None
    if not answers:
        return "unknown"
    from hayfind import profile_store, removal

    def files():
        removal.no_downloads()
        return profile_store.waiting()
    said = {False: "nothing", True: "waiting"}.get(_quiet(files), "unknown")
    if said == "nothing":
        c = _quiet(lambda: removal.count(config.load(), removal.apps_to_delete(), ("convo", "note", "reminder")))
        return "waiting" if c is not None and c.docs else said
    return said


def _meta(key):
    from hayfind import profile_store
    rows = _quiet(profile_store._ask_index, "meta", "SELECT value FROM meta WHERE key='%s'" % key, None)
    return rows[0][0] if rows else None


def held_back():
    """{why: {source: how many}} of the documents the last run left in the index because something nobody said yes to
    leaves out more of them than one run may delete ("marker", "browser", "link", "rule"), for the settings in force;
    {} for none. The next run holds them back as well."""
    from hayfind import profile_store, settled
    text = _meta(settled.HELD)
    return {} if text is None else settled.held(text, _quiet(profile_store.rules_now)) or {}


def held_words(held):
    """Status's lines about held_back()."""
    marker = _quiet(lambda: L.settings(config.load().get).marker) or ".hayfind-ignore"
    out = []
    for why, by in sorted(held.items()):
        said, n = HELD_WHY.get(why, HELD_WHY["rule"]), sum(by.values())
        what = _count(n, "file") if set(by) == {"file"} else "1 entry" if n == 1 else "%d entries" % n
        out.append(HELD % (what, said % _t(marker) if "%s" in said else said, "It" if n == 1 else "They"))
    return out


def clean_up_due():
    """Whether text the person took out is still inside hayfind's files, until a clean-up (removal.clean)."""
    from hayfind import removal
    return _meta(removal.DUE) is not None


def scan_left():
    """{"documents": how many, "since": when} of the unchanged files the last run that read some again couldn't finish the
    secret scan of (collect._Left), of the documents of any source whose stored text it couldn't (collect._clean_again),
    and of the new and changed ones it couldn't (collect._Aside): what the index held of them stays. {} for none. A
    number, never a name."""
    from hayfind import profile_store, removal
    n, since = _quiet(int, _meta(removal.SCAN_LEFT_FILES)), _meta(removal.SCAN_LEFT)
    n = n if since and n and n > 0 else 0
    rows = _quiet(profile_store._ask_index, "scan_again", "SELECT COUNT(*), MAX(tried) FROM scan_again "
                  "WHERE tried IS NOT NULL AND reader=0", None)
    more, tried = rows[0] if rows else (0, None)
    if not n and more:
        since = _quiet(lambda: datetime.fromtimestamp(tried, C.ZONE).isoformat(timespec="seconds"))
    aside = _quiet(lambda: [int(r[4]) for r in json.loads(_meta(removal.SCAN_ASIDE) or "{}").values()]) or ()
    if not n + more and aside:
        since = _quiet(lambda: datetime.fromtimestamp(max(aside), C.ZONE).isoformat(timespec="seconds"))
    n += len(aside)
    return {"documents": n + more, "since": since} if since and n + more else {}


def scan_left_words(left):
    """Status's line about scan_left()."""
    return SCAN_LEFT[True] if left["documents"] == 1 else SCAN_LEFT[False] % left["documents"]


def app_name(source):
    """The name `hayfind apps` takes for a source: notes, reminders, chats, or a plug-in's own."""
    return {"convo": "chats", "note": "notes", "reminder": "reminders"}.get(source, source)


def off_words(source, n):
    """MSG-3: what status puts behind a source that's off, of which `n` entries are in the index."""
    if not n:
        return OFF_EMPTY
    return OFF_KEPT % ("%d entr%s" % (n, "y stays" if n == 1 else "ies stay"), _t(app_name(source)))


def gone_words(paths, name=shown):
    """status's line about left-out folders that aren't there any more, each as `name` writes it."""
    return "left out, but not there any more: %s. If you renamed %s, leave out the new name" % (
        ", ".join(name(p) for p in paths), "it" if len(paths) == 1 else "one")


def _json(value):
    from hayfind.cli import json_text
    print(json_text(json.dumps(value, ensure_ascii=False, indent=1, default=str)))
    return 0


def cmd_config(a):
    facts = gather(advanced=a.advanced)
    if a.json:
        return _json(facts)
    print(page(facts))
    return 0


def cmd_why(a):
    w = why(a.path)
    if a.json:
        return _json(w)
    print("\n".join(why_lines(w)))
    return 0


def cmd_locations(a):
    prof, db = config.load(), _index()
    try:
        r, there = looked(prof, db)
        facts = {"folders": folders(r, db, there), "patterns": _patterns(r.s), "not_downloaded": None}
    finally:
        if db is not None:
            db.close()
    print("\n".join(folder_lines(facts)))
    return 0
