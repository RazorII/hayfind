"""file_counts.py: what became of the files in the indexed folders, by kind: how many are searchable, and of the others
how many wait for the next run or have only their name in the index, and why.

    gather(db)        {group: {what: how many}} for the groups of GROUPS that have any, from the index and from what the
                      runs noted (files._Waits.COUNTS). Numbers only
    unwalled(db)      the programs that last read files without being shut off from the rest of the Mac
    names(db)         {why: [path]} of the files that aren't searchable whole, for a person who asks: as many of each as
                      gather() counts, and `new` for those no run came to yet. It walks the folders again for those the
                      index doesn't know, and opens none
    lines(counts)     gather()'s lines in `status`

The numbers of a group, each file in one of them but for those of BESIDE:
  searchable    its text is in the index, that of an archive when a file in it is. `cut`: how many of them only in part,
                since the text of a file, or of an archive with all in it, ends at a limit
  no_text       read, and there's no text in it, as in a scan
  short         a note without a part of 40 characters (common.heading_chunks): no search finds it
  a REASONS key the index has its name at most. `not_read` is known only while files are found by their name
  nothing       an archive without a file that is read
`again` is how many of these all wait for another look: the index has them as they were before, or an archive in part.
An archive counts as one file. What is in it is counted beside it: `members`, the files the index has, `members_name` of
them by their name alone, and `members_left`, the others.

stdlib only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import collections
import contextlib
import json
import sqlite3
import stat

BESIDE = ("cut", "again", "members", "members_name", "members_left")

# the names of the groups, and the words behind their numbers
GROUPS = (("text", "Text and Markdown"), ("word", "Word and other texts"), ("pdf", "PDF"), ("table", "Spreadsheets"),
          ("slides", "Presentations"), ("mail", "Saved mail"), ("web", "Web pages"), ("archive", "Archives"),
          ("other", "Other"))
_GROUP = {"md": "text", "txt": "text", "html": "web", "webarchive": "web", "pdf": "pdf", "office": "word",
          "pages": "word", "sheet": "table", "csv": "table", "old_sheet": "table", "numbers": "table",
          "slides": "slides", "old_slides": "slides", "keynote": "slides", "eml": "mail", "emlx": "mail", "msg": "mail",
          "archive": "archive"}
REASONS = (
    ("left", "left for the next run"),
    ("not_looked", "not looked at, see `hayfind doctor`"),
    ("no_answer", "couldn't be read within the limits"),
    ("aside", "couldn't be checked for keys and passwords"),
    ("locked", "with a password"),
    ("damaged", "damaged"),
    ("too_big", "too big"),
    ("password_name", "named like a password list, never opened"),
    ("refused", "refused, for the name, the place or a key in it"),
    ("icloud", "only in iCloud"),
    ("unopened", "couldn't be opened"),
    ("not_read", "of a kind that isn't read"),
    ("no_text", "without text, like a scan"),
    ("nothing", "without a file hayfind reads"),
    ("short", "too short to be searchable"))
SEARCHABLE, CUT, AGAIN = "%s searchable", "%s only in part", "%s to be read again"
MEMBERS, MEMBERS_NAME, MEMBERS_LEFT = "with %s in them", "%s of those by name alone", "%s more in them not read"
TITLE = "Files:"
MORE = "Which files these are: hayfind status --files"
WHY = {"cut": "Searchable only in part", "again": "To be read again", "left": "Left for the next run",
       "not_looked": "Not looked at", "no_answer": "Couldn't be read within the limits",
       "aside": "Couldn't be checked for keys and passwords", "locked": "With a password", "damaged": "Damaged",
       "too_big": "Too big",
       "password_name": "Named like a password list, never opened", "icloud": "Only in iCloud",
       "refused": "Refused, for the name, the place or a key in it", "unopened": "Couldn't be opened",
       "no_text": "Without text, like a scan",
       "nothing": "Archives without a file hayfind reads", "short": "Too short to be searchable",
       "members_name": "In an archive, and found by the name alone", "new": "Not in the index yet"}
AND_MORE = "  and %s more. All of them: hayfind status --files --json"
UNWALLED = ("%s reads %s without being shut off from the rest of the Mac, since it doesn't work otherwise. "
            "More: hayfind doctor")
READS = {"textutil": "Word and RTF files", "pdftotext": "PDFs", "pdfinfo": "PDFs"}
NONE = "Every file hayfind reads is searchable whole."
SHOWN = 50


def _files(db):
    """(doc_id, path, group, what, its numbers of BESIDE, the paths of those in `members_name`) of every file in the index,
    none for one in an archive."""
    from hayfind import members as MB
    from hayfind.readers import files as F
    from hayfind.readers import kinds as K
    rows, inside = ("SELECT d.doc_id, d.path, d.source_key, d.content_hash, d.extra, c.text IS NULL OR "
                    "instr(c.text, char(10))=0 FROM documents d LEFT JOIN chunks c ON c.doc_id=d.doc_id AND c.seq=0 "
                    "WHERE d.source='file'"), {}
    alone = collections.defaultdict(list)
    for d, path, _key, _h, extra, bare in db.execute(rows + " AND instr(d.doc_id, ?)", (MB.SEP,)):
        if MB.is_member(d):
            c = inside.setdefault(MB.archive_of(d), collections.Counter())
            c.update(members=1, members_name=bare, cut=bool(_extra(extra).get("truncated")))
            if bare:
                alone[MB.archive_of(d)].append(MB.shown(d, path))
    for d, path, key, h, extra, bare in db.execute(rows):
        if MB.is_member(d):
            continue
        extra, sign, beside = _extra(extra), str(key).split(":", 1)[0], dict(inside.get(d, ()))
        ext = ".%s" % extra.get("ext")
        kind = F.KIND.get(ext) or (K.KINDS[ext].kind if ext in K.KINDS else None)
        what = {"name": "password_name", "aside": "aside", "wait": "no_answer"}.get(sign)
        beside["cut"] = int(bool(extra.get("truncated") or beside.get("cut")))
        if kind == K.ARCHIVE and what is None:
            left, half = extra.get("members_left"), sign + ":" == MB.PART
            beside.update(members_left=left if type(left) is int and not half else 0, again=int(half and bool(inside.get(d))))
            what = ("searchable" if d in inside else "left" if half else extra["unread"] if extra.get("unread") in (
                "locked", "damaged") else "no_answer" if h == F._unread(d, key) else "nothing")
        elif what is None:
            what = "searchable" if not bare else extra.get("unread") if extra.get("unread") in (
                "locked", "damaged", "no_text") else "no_answer" if h == F._unread(d, key) else "short" if kind in (
                "md", "txt") else "no_text"
        yield d, path, _GROUP.get(kind, "other"), what, beside, alone.get(d, ())


def _extra(text):
    try:
        extra = json.loads(text or "{}")
    except ValueError:
        return {}
    return extra if isinstance(extra, dict) else {}


def _told(db):
    """{the hash of a file's id: why} of those the runs noted."""
    from hayfind.readers import files as F
    return {h: w for w, of in F._Waits.lists(_meta(db, F._Waits.TOLD, {})).items() if w in WHY
            for hs in of.values() for h in hs}


def _meta(db, key, default):
    row = db.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
    try:
        value = json.loads(row[0]) if row else default
    except ValueError:
        return default
    return value if type(value) is type(default) else default


def noted(db):
    """What the runs noted: {why: {kind: how many}}. Nothing of archives once they aren't looked into."""
    from hayfind.locations import archives_on
    from hayfind.common import SETTINGS
    from hayfind.readers import files as F
    known, on = dict(REASONS, again=AGAIN), archives_on(SETTINGS.get)
    return {w: {k: n for k, n in of.items() if on or k != F.K.ARCHIVE}
            for w, of in F._Waits.numbers(_meta(db, F._Waits.COUNTS, {})).items() if w in known}


def unwalled(db):
    from hayfind.readers import files as F
    return [t for t in _meta(db, F._Waits.BARE, []) if isinstance(t, str) and t in READS]


def gather(db):
    from hayfind.readers import files as F
    out, told = collections.defaultdict(collections.Counter), _told(db)
    for d, _path, group, what, beside, _alone in _files(db):
        out[group][what] += 1
        out[group].update(beside)
        if beside.get("again") or group == "archive" and what == "left":        # by its key; a run may have noted it, too
            out[group]["again"] -= told.get(F._Waits._of(d)) == "again"
    for why, of in noted(db).items():
        for kind, n in of.items():
            out[_GROUP.get(kind, "other")][why] += n
    from hayfind.readers import names as N
    if N.Listed().on:                                    # else the list has only the names a document mentions
        with contextlib.suppress(sqlite3.Error):         # no list yet
            out["other"]["not_read"] = db.execute("SELECT COUNT(*) FROM names WHERE evicted=0").fetchone()[0]
    return {g: {k: n for k, n in sorted(out[g].items()) if n} for g, _name in GROUPS if any(out[g].values())}


def _n(n):
    return format(n, ",")


def lines(counts):
    out, more = [], False
    for group, name in GROUPS:
        c = counts.get(group)
        if not c:
            continue
        said = [SEARCHABLE % _n(c.get("searchable", 0))]
        if c.get("members"):
            said[0] += ", " + MEMBERS % (_n(c["members"]) + " file" + "s" * (c["members"] != 1))
            if c.get("members_name"):
                said[0] += " (%s)" % (MEMBERS_NAME % _n(c["members_name"]))
        if c.get("members_left"):
            said.append(MEMBERS_LEFT % _n(c["members_left"]))
        if c.get("cut"):
            said.append(CUT % _n(c["cut"]))
        if c.get("again"):
            said.append(AGAIN % _n(c["again"]))
        said += ["%s %s" % (_n(c[why]), words) for why, words in REASONS if c.get(why)]
        listed = len(said) - bool(c.get("members_left")) - bool(c.get("not_read"))              # names() has neither
        more = more or listed > 1 or bool(c.get("members_name"))
        out.append("  %-20s %s" % (name, " · ".join(said)))
    return [TITLE] + out + ([MORE] if more else []) if out else []


def unwalled_lines(tools):
    return [UNWALLED % (t, READS[t]) for t in tools]


def names(db):
    from hayfind import collect as CO
    from hayfind import common as C
    from hayfind import estimate as E
    from hayfind.readers import files as F
    out, have, told = collections.defaultdict(list), {}, _told(db)
    keys = set(_meta(db, F._Waits.KEYS, []))
    for d, path, group, what, beside, alone in _files(db):
        have[d] = True
        out["members_name"] += alone
        if beside.get("again") or told.get(F._Waits._of(d)) == "again" and (group, what) != ("archive", "left"):
            out["again"].append(path)
        if what != "searchable":
            out[what].append(path)
        if beside["cut"]:
            out["cut"].append(path)
    ctx = C.ScanCtx(full=False, known=have, stats=collections.Counter(), staging=C.HOME)
    ctx.packages = set()                                 # the folders that are one document, as in a run
    kept = CO.forgot(db, F, ctx)
    with E._no_downloads(), E._nothing_logged():
        for rel, _p, st, _target in F._candidates(ctx):
            d, kind = "file:" + rel, F.kind_of(rel)
            if stat.S_ISDIR(st.st_mode):
                ctx.packages.add(d)
            if kind == F.K.ARCHIVE and not F._rules(ctx).s.archives or kept(d, rel):
                continue                                 # what the person doesn't want isn't said to be missing
            if d in have or kind is None or keys and F._Waits._of("%s\0%s" % (d, F._key(st))) in keys:
                continue                                 # one of `keys` is a private key or the like, and no document
            out[told.get(F._Waits._of(d)) or ("icloud" if C.is_dataless(st) else "too_big" if F._too_big(
                kind, st.st_size) else "new")].append(rel)
    return {w: sorted(p) for w, p in sorted(out.items()) if p}


def name_lines(found, held=()):
    """`held`: the lines about files that are left out and still in the index, which hayfind doesn't read."""
    from hayfind.overview import shown
    out = []
    for why, title in WHY.items():
        paths = found.get(why) or ()
        if paths:
            out += ([""] if out else []) + ["%s (%s):" % (title, _n(len(paths)))]
            out += ["  " + shown(p) for p in paths[:SHOWN]]
            if len(paths) > SHOWN:
                out.append(AND_MORE % _n(len(paths) - SHOWN))
    return out + ([""] if out and held else []) + list(held) or [NONE]
