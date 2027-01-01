"""suggest.py: folders the person may want to leave out, from the number and the kind of files in them.

`hayfind config suggest` shows them in Terminal, each with the command that does it, and the setup server's tool
setup_suggest gives an app the same without a command or a name (facts.py's kind "suggest"). Nothing is changed here.

    data()                  what there is to go by: facts.facts_data(), so the settings, the index and what the job in the
                            background counted (estimate.py). Nothing here looks at a folder of the person's
    found(rows, ...)        the rules, on numbers alone: [(rule, row, its figures)]
    render(...)             the text for facts.py; cmd_suggest() is the one for Terminal

A wrong suggestion costs documents nobody can find any more, so every doubt means none: a folder that wasn't counted, or
not all of it, or too long ago gives none, and the answer says so. RULES has every number.

Standard library only (Python 3.9).
"""
from __future__ import annotations

import collections
import os
import shlex
import time

# {rule: (at least so many, at least this share)}, each of what the rule counts:
RULES = {
    "installers": (10, 0),                 # .dmg and .pkg files in Downloads, whatever else is in there
    "repository": (50, 0.80),              # files in it beside photos, and how many of these are no documents
    "repositories": (5, 0.95),             # git repositories in a folder, and how many of its documents lie in them
    "scans": (10, 0.50),                   # PDFs without text, of the PDFs hayfind has read in the folder
    "photos": (100, 0.80),                 # photos, of the folder's files
}
SOURCE = 0.50                              # of what is neither a document nor a photo, so much is source code
NOTES = 50                                 # documents: a repository with more is no mere code, whatever else is in it,
PAPERS = 5                                 # nor is one with more PDFs, Office files and mails
AGE_S, AHEAD_S = 30 * 86400, 86400         # older counts say nothing any more, nor do some from a clock set wrong
AGAIN_S = 3600                             # a person's count this young isn't made again: it would say the same
INDEXED = ("indexed", "waiting")           # overview.folders()' states of a folder that is meant to be read

# {f} is the folder's name, as whoever reads it may have it; of three, the
# first is for no document, the second for one.
TEXTS = {
    "installers": "{f} holds {n} installers ({types}), of {files} files. hayfind can't read them.",
    "repository": ("{f} is a git repository, and hayfind reads none of its {files} files: it looks like code.",
                   "{f} is a git repository, and only one of its {files} files is a document: it looks like code. If you "
                   "leave it out, that document can't be found any more.",
                   "{f} is a git repository, and only {d} of its {files} files are documents: it looks like code. If you "
                   "leave it out, those documents can't be found any more."),
    "repositories": ("{f} holds {n} git repositories, and hayfind reads no file in it: it looks like code.",
                     "{f} holds {n} git repositories, and its only document is in one of them: it looks like code. If you "
                     "leave it out, that document can't be found any more.",
                     "{f} holds {n} git repositories, and {i} of its {d} documents are in them: it looks like code. If you "
                     "leave it out, none of these documents can be found any more."),
    "scans": "{n} of the {d} PDFs in {f} look like scans: they have no searchable text. hayfind can't read them yet. It "
             "asks in setup where their text should go.",
    "photos": "{f} holds {n} photos, of {files} files. hayfind can't read photos. There's nothing to change.",
}
INSTALLERS_APP = ("{f} holds {n} installers, of {files} files. hayfind can't read them. The user can leave them out, if they "
                  "aren't left out already.")
SCANS_APP = ("Some of the user's PDFs look like scans, and the user hasn't said yet where their text should go. `hayfind "
             "setup` in Terminal asks.")
NOTHING = "hayfind has nothing to suggest from the counts it has."
BY_NAME = "hayfind finds files by their names on this Mac, too. What is left out can't be found that way either."
FOOT = "Nothing has changed. Each command shows what it would do before anything changes."
FOOT_APP = ("These are suggestions from fixed rules over the counts, so ask the user. `hayfind config suggest` in Terminal "
            "has the command for each. If you prepare a change with setup_plan instead, its `skip` takes the place of all "
            "the names a folder leaves out now.")
UNCOUNTED = "No suggestions about these folders, because hayfind has no whole count of them:"
PARTLY = "not counted in full: hayfind couldn't look into some folders in it"
OTHER_NAMES = "not counted yet with the names it leaves out now"
ADDED = "not counted yet: it wasn't in your settings when hayfind counted last"
OLD = "hayfind counted your files too long ago to suggest anything (%s)."
NO_TIME = "hayfind can't tell when it counted your files, so it suggests nothing."
ASKS = "hayfind now counts your files in the background. macOS may ask whether it may look into a folder."
UNSURE = ("hayfind can't tell yet which of your folders are left out: no index run has looked at every folder of your list. "
          "It suggests nothing about them until one has.")
SOON = "Run `hayfind config suggest` again in a few minutes."
RUNNING = "hayfind is counting your files right now, in the background."
LATER = ("hayfind counted your files less than an hour ago. Run `hayfind config suggest` again in an hour, and it counts "
         "them anew.")
UNFINISHED = ("hayfind started to count your files less than an hour ago, and that count didn't finish. Run `hayfind config "
              "suggest` again in an hour, and it starts another one.")
NOT_SET_UP = "hayfind counts your files in the background once it's set up. `hayfind setup` does that."
FAILED = "hayfind couldn't start to count your files."
NO_COMMAND = "(its name has characters that can't stand in a command, so there is none here)"
NO_COMMAND_NAMES = "(a name it leaves out has characters that can't stand in a command, so there is none here)"

# held: the documents the index has from there, None when nobody can tell; again: could a new count say more? told: can
# hayfind tell now whether the folder is read?
Row = collections.namedtuple("Row", "folder path known state counted held again told")
Row.__new__.__defaults__ = (None, False, True)


def data():
    """facts.facts_data() with "now", "names" ({a folder of the settings, or a known one: the patterns left out in it}),
    "reads" (is each of these read, by the settings? None when that can't be told: a folder was left out since the last
    index run, and it may be a link to any other), "covered" (the kinds of installers Downloads leaves out already, or
    may), "by_name" (are files found by name, too?) and "scans": {"answer", "folders": {path: (PDFs read, those without
    text)}}, None as long as nobody can tell."""
    from hayfind import config, estimate, facts, overview
    prof, db = config.load(), overview._index()
    try:
        r = overview.rules(prof, disk=False, db=db)
        scans = _scans(prof, r, db)
    finally:
        if db is not None:
            db.close()
    down = config.expand(dict(facts.KNOWN)["Downloads"])
    covered = []
    for end in ("dmg", "pkg"):
        a = r.read(os.path.join(down, "invented." + end), is_dir=False)
        if not a.known or not a.yes:                     # can't tell: that's no reason to suggest it
            covered.append(end)
    got, names, reads = facts.facts_data(), {}, {}
    for path in [f["path"] for f in got["folders"]]:
        a = r.read(config.expand(path), is_dir=True)
        names[path], reads[path] = estimate.names_at(r, config.expand(path)), a.yes if a.known else None
    return dict(got, now=int(time.time()), covered=covered, names=names, reads=reads,
                by_name=bool(prof.get("names.search")), scans=scans)


def _scans(prof, r, db):
    """What the index knows about PDFs without text; None when it has none, or that can't be told."""
    from hayfind import overview
    folders = overview._quiet(overview._pdfs, r, db)
    return {"answer": prof.get("scans.answer"), "folders": folders} if folders else None


def _known():
    """The known folders, folded. Documents and Desktop lie in iCloud Drive when it keeps them."""
    from hayfind import facts
    at = dict(facts.KNOWN)
    return [facts._fold(p) for p in list(at.values()) + [at["iCloud Drive"] + "/" + x for x in ("Documents", "Desktop")]]


def _again(entry, c):
    """Could a new count say more about a folder than the job's `entry`? Not when the folder wasn't there or macOS said
    no, or when a part of it couldn't be looked into: that would be the same each time."""
    if entry is None or entry.get("only_person") or entry.get("state") == "cant_tell":
        return True
    return entry.get("state") == "counted" and c["partly"] is False and not whole(c)


def rows_of(facts_, names, left=None):
    """The Rows for data(), each `folder` as `names` calls it. A folder that was counted while other names were left out
    in it counts as not counted: with the documents of *.md left out, notes look like code."""
    from hayfind import facts
    got = facts._safe_folders({k: facts_[k] for k in ("folders", "counts")}, names, set() if left is None else left)
    known, homes = _known(), [facts._fold(h) for h in facts._homes()]
    job = {facts._fold(facts._plain(x["path"])): x for x in (facts_["counts"] or {}).get("folders") or ()}
    paths = [x["path"] for x in sorted(facts_["folders"], key=lambda x: names.order(x["path"]))]
    out = []
    for path, f in zip(paths, got["folders"]):
        fold = facts._fold(facts._plain(path))
        # one of the four, the home folder, or one with any of these in it: never left out as a whole
        above = fold in known + ["~"] or any(k.startswith(fold.rstrip("/") + "/") for k in known + homes)
        entry, c = job.get(fold), f["counted"]
        again = _again(entry, c)
        if entry is None and facts_["counts"]:
            c = dict(c, said=ADDED)
        elif whole(c) and {facts._fold(x) for x in entry.get("names") or ()} != {
                facts._fold(x) for x in facts_["names"][path]}:
            c, again = dict(c, counted=False, said=OTHER_NAMES), True
        reads = facts_["reads"][path]
        state = "left_out" if reads is False and f["state"] in INDEXED else f["state"]
        out.append(Row(f["folder"], path, "Downloads" if fold == facts._fold(dict(facts.KNOWN)["Downloads"]) else
                       "above" if above else None, state, c, f["in_index"], again, reads is not None))
    return out


def whole(c):
    """Is this a count of everything in the folder, with all the rules go by?"""
    from hayfind import estimate
    return c["counted"] and c["partly"] is False and None not in [c["files"], c["documents"], c["not_downloaded"]] + [
        c.get(k) for k in estimate.FOR_SUGGEST]


def fresh(at, now):
    """Whether counts from `at` (seconds since 1970) still say something."""
    return type(at) is int and now - AGE_S <= at <= now + AHEAD_S


def _enough(rule, n, of):
    least, share = RULES[rule]
    return n >= least and n >= share * of


def _code(c, documents):
    """Is most of it no document, most of that source code, and are there few notes and papers beside it? Photos say
    nothing either way: notes with pictures are no code, nor are notes with recordings. A .csv or an archive beside
    source code is no paper."""
    files = c["files"] - c["photos"]
    papers = sum(n for k, n in c["kinds"].items() if k not in ("md", "txt", "html", "csv", "archive")) + c["not_downloaded"]
    least, share = RULES["repository"]
    return (files >= least and files - documents >= share * files and c["code"] >= SOURCE * (files - c["documents"])
            and documents <= NOTES and papers <= PAPERS)


def found(rows, covered=(), usable=True, scans=None):
    """[(rule, Row, figures)] for `rows`. `usable`: are the counts fresh? The scans don't go by them."""
    out = []
    for row in rows:
        if row.state not in INDEXED or not row.told:
            continue
        c = row.counted
        if usable and whole(c):
            ends = [e for e in ("dmg", "pkg") if e not in covered and c[e]]
            n = sum(c[e] for e in ends)
            if row.known == "Downloads" and _enough("installers", n, c["files"]):
                out.append(("installers", row, {"n": n, "all": c["dmg"] + c["pkg"], "files": c["files"], "ends": ends}))
            code, d = None, max(c["documents"], row.held or 0)         # the index may know of more since the count
            if row.known is None and _code(c, d):
                if c["repository"]:
                    code = ("repository", row, {"d": d, "files": c["files"]})
                elif c["repositories"] >= RULES["repositories"][0] and c["in_repositories"] >= RULES["repositories"][
                        1] * d:
                    code = ("repositories", row, {"n": c["repositories"], "i": c["in_repositories"], "d": d})
            if code:
                out.append(code)
            elif _enough("photos", c["photos"], c["files"]):
                out.append(("photos", row, {"n": c["photos"], "files": c["files"]}))
        if scans and scans["answer"] is None and row.path in scans["folders"]:
            pdfs, without = scans["folders"][row.path]
            if _enough("scans", without, pdfs):
                out.append(("scans", row, {"n": without, "d": pdfs}))
    return out


def _said(rule, f, figures):
    text = TEXTS[rule] if isinstance(TEXTS[rule], str) else TEXTS[rule][min(figures["d"], 2)]
    return text.format(f=f, types=" and ".join("." + e for e in figures.get("ends", ())), **{
        k: v for k, v in figures.items() if k != "ends"})


def _old(at, now):
    """The line for counts that are too old, [] for others: no counts at all is what each folder's own line says."""
    from hayfind import facts, overview
    when = facts._seconds(at)
    return [] if at is None or fresh(at, now) else [OLD % overview._when(when)] if when and at < now else [NO_TIME]


def _unsure(rows):
    """The line for folders of which hayfind can't tell whether they are read. It names none."""
    return [UNSURE] if any(x.state in INDEXED and not x.told for x in rows) else []


def _uncounted(rows):
    """The indexed folders without a whole count."""
    return [x for x in rows if x.state in INDEXED and not whole(x.counted)]


def render(facts_, names, left):
    """The text of setup_suggest: numbers setup_facts shows too, the folders as `names` calls them, and no command that
    holds a name. That some kinds of installers are left out already is a pattern of the person's, so the answer is the
    same whether they are or not. Why a folder has no count isn't said either."""
    rows = rows_of(facts_, names, left)
    at, now, scans = (facts_["counts"] or {}).get("at"), facts_["now"], facts_["scans"]
    out, got = [], found(rows, (), fresh(at, now))
    for rule, row, figures in got:
        out.append(INSTALLERS_APP.format(f=row.folder, n=figures["all"], files=figures["files"]) if rule == "installers" else
                   _said(rule, row.folder, figures))
    if facts_["by_name"] and any(rule != "photos" for rule, _row, _f in got):
        out.append(BY_NAME)
    if scans and scans["answer"] is None and any(without for _n, without in scans["folders"].values()):
        out.append(SCANS_APP)                            # setup_overview says as much, and no more
    out = out + [FOOT_APP] if out else [NOTHING]
    missing = _uncounted(rows)
    out += _old(at, now) or ([UNCOUNTED + " " + ", ".join(x.folder for x in missing)] if missing else [])
    return "\n".join(out + _unsure(rows))


# ------------------------------------------------------------------ hayfind config suggest


class _Own(object):
    """The person's own names for the folders, in place of facts._Names."""

    def __init__(self, paths):
        self.at = list(paths)

    def row(self, path):
        from hayfind import facts
        return None if path is None else facts._plain(path)

    def label(self, path):
        return path

    def order(self, path):
        return self.at.index(path) if path in self.at else len(self.at)


def _own_skip(path):
    """The names the folder's own row leaves out now: a new list takes their place, so they go into the command."""
    from hayfind import config, facts, overview
    fold = facts._fold(facts._plain(path))
    for row in overview._rows(overview.rules(config.load(), disk=False).s):
        if row.index is not None and facts._fold(facts._plain(row.path)) == fold:
            return list(row.skip)
    return []


def _odd(word):
    """Would `word` be printed otherwise than it is? A command with it would name something else."""
    from hayfind import plan
    return plan._c(word) != word


def command(rule, row, figures):
    """The command line that does it, as the person can paste it; None when there is none."""
    from hayfind import plan
    if rule in ("repository", "repositories"):
        words, more = [plan._short(row.path)], []
    elif rule == "installers":
        have = _own_skip(row.path)
        more = have + [p for p in ("*." + e for e in figures["ends"]) if p not in have]
        words = [plan._short(row.path)] + more
    else:
        return "hayfind setup" if rule == "scans" else None
    if any(_odd(w) for w in words):
        return None
    return plan._typed("locations add" if more else "exclude", row.path, *["--skip=" + shlex.quote(g) for g in more])


def _count(counts, now, missing):
    """Has the job count when the counts can't answer and new ones could, and prints what comes of it: the person asked in
    this moment, so a folder macOS asks about may be counted, which an app's own start leaves out. That macOS may ask is
    on the screen before the job starts."""
    from hayfind import estimate as E
    at = (counts or {}).get("at")
    if fresh(at, now):
        if not any(x.again for x in missing):
            return
        if counts.get("started_by") == E.PERSON and abs(now - at) < AGAIN_S:
            print("\n" + LATER)
            return
    said = []

    def before():
        said.append(ASKS)
        print("\n" + ASKS, flush=True)
    got = E.start_count(E.PERSON, again=False, before=before)
    print(("" if said else "\n") + {"started": SOON, "running": RUNNING + " " + SOON, "unfinished": UNFINISHED,
                                    "not_set_up": NOT_SET_UP}.get(got, FAILED))


def cmd_suggest(_a):
    from hayfind import plan
    from hayfind.cli import EXIT_NO_INDEX, die
    from hayfind.statefolder import Missing
    try:
        facts_ = data()
    except Missing as e:
        return die(EXIT_NO_INDEX, str(e))
    rows = rows_of(facts_, _Own([f["path"] for f in facts_["folders"]]))
    at, now = (facts_["counts"] or {}).get("at"), facts_["now"]
    out, commands = [], 0
    for rule, row, figures in found(rows, facts_["covered"], fresh(at, now), facts_["scans"]):
        out.append(_said(rule, plan.shown(row.path), figures))
        if rule != "photos":
            line = command(rule, row, figures)
            commands += line is not None and rule != "scans"
            out.append("    " + (line or (NO_COMMAND if _odd(plan._short(row.path)) else NO_COMMAND_NAMES)))
        out.append("")
    out = out + [BY_NAME] * facts_["by_name"] + [FOOT] if commands else out[:-1] or [NOTHING]
    old, missing = _old(at, now), _uncounted(rows)
    if old or missing:
        out += [""] + (old or [UNCOUNTED] + ["  %s: %s" % (plan.shown(x.path), x.counted["said"] or PARTLY)
                                             for x in missing])
    out += [x for line in _unsure(rows) for x in ("", line)]
    print("\n".join(out))
    _count(facts_["counts"], now, missing)
    return 0
