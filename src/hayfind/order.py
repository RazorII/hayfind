"""order.py: what is prepared for search by meaning first, and how far that is; and how many places tables get.

    mark(source, extra)         TABLE, MEMBER or OTHERS: what a document is besides its source. Nothing else reads it
    places(rows, pool)          the best `pool` of a ranked list, few of them from tables: for both ways to search

    arrange(ix, missing, first, since, today, rules)    the texts still without a vector, in the order embed takes them
    Plan.facts(done)            what is ready once the first `done` of them are, for coverage.json
    progress(cov, gen, first)   the same as a person asks for it: {texts, ready, to_do, older}, or None
    words(progress)             `hayfind status`'s line
    wrong(value), check(profile)    what is wrong with the profile's order.first: for reading it, and for writing it
    parse(text), typed(value)   order.first as a person types it, and back: ~/Work, "~/Letters, old", notes
    said(value), comes(value)   the same in a list of changes, and what comes first and what follows, for a plan

A text goes into the first of these that fits, and one that several documents hold goes by its best one:

    1. new or changed since this backlog began (`since`: the day embed first found work, kept in the space's vec.db)
    2. what the person chose, order.first, in the order of their list
    3. to 5.  KINDS by their turn: notes and reminders, then files and chats and whatever KINDS doesn't name, then pages
    6. what lies in archives, new or not
    7. tables, new or not, those in archives too

A folder the person chose brings its tables and archives along: there they count as any other file, new ones too. The
word "files" doesn't bring them.

The texts of 1 follow 2 to 5 again. Inside each the newest go first, in blocks of BLOCK texts, and in a block the
shortest first, because texts of one length pad less. No date is the oldest; a date still to come counts as today, and
doesn't make a text new. Only the order depends on all this, never which texts there are.

"Ready" is said only of what is whole: a kind none of whose texts waits, or a kind back to a month when nothing from
that month on waits. A text counts for every document that holds it.

A chosen folder is compared as the files reader names its documents (locations.Rules.names_below), by whole names of
folders. Nothing in it is opened or listed, and it needn't be there or be indexed: then it has no effect.

stdlib only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import bisect
import hashlib
import json
import os
import re
import unicodedata
from datetime import date

from hayfind import config

# What a document is besides its source: `kind` in documents.extra, which the files reader writes. Tables are files.
MARK, TABLE, MEMBER, OTHERS = "kind", "table", "member", "other"
IN_ARCHIVES, TABLES = "file:member", "file:table"      # their names in KINDS and coverage.json; no source has a ":"
_KIND = {MEMBER: IN_ARCHIVES, TABLE: TABLES}

# (a document's source, its word in order.first or None, its turn when nobody chose). A new kind is one line here.
KINDS = (
    ("note", "notes", 1),
    ("reminder", "reminders", 1),
    ("file", "files", 2),
    ("convo", "chats", 2),
    ("page", "pages", 3),
    (IN_ARCHIVES, None, 4),
    (TABLES, None, 5),
)
OTHER = 2                                  # the turn of a source that isn't there: a plug-in's
LAST = (IN_ARCHIVES, TABLES)               # never go before the rest for being new
WORDS = {word: source for source, word, _turn in KINDS if word}
BLOCK = 1024                               # texts; two of embed's slices. Smaller blocks pad more
MOST = 20                                  # entries of order.first
FEW = 20000                                # so many texts are looked up one by one; more take one pass over the chunks
STATES = "('live','evicted','missing')"    # as embed.referenced: a missing transcript stays searchable
OF_ONE_TABLE, OF_ALL_TABLES = 10, 100      # places among the candidates of a search (common.POOL)

# ------------------------------------------------------------------ tables


def mark(source, extra):
    """TABLE, MEMBER or OTHERS for a document's source and its `extra` as the index stores it. OTHERS too for one that
    says nothing (every document before 0.2.0), something else, or can't be read, and for all that isn't a file."""
    if source != "file" or not isinstance(extra, str) or '"%s"' % MARK not in extra:
        return OTHERS
    try:
        said = json.loads(extra)
    except (ValueError, RecursionError):
        return OTHERS
    said = said.get(MARK) if isinstance(said, dict) else None
    return said if said in (TABLE, MEMBER) else OTHERS


def places(rows, pool):
    """The best `pool` of `rows`: (chunk, its document, whether that is a table), best first, read as far as needed.
    At most OF_ONE_TABLE of one table and OF_ALL_TABLES of all of them, so that rows leave room for what matches a
    little less. Places that nothing else is left to fill go to tables after all, behind the others: first to more
    tables, then to more rows of each."""
    taken, more_tables, more_rows, held, n = [], [], [], {}, 0
    for chunk, doc, table in rows:
        if table:
            held[doc] = held.get(doc, 0) + 1
            if held[doc] > OF_ONE_TABLE or n == OF_ALL_TABLES:
                spare = more_rows if held[doc] > OF_ONE_TABLE else more_tables
                if len(spare) < pool:
                    spare.append(chunk)
                continue
            n += 1
        taken.append(chunk)
        if len(taken) >= pool:
            break
    return (taken + more_tables + more_rows)[:pool]

# ------------------------------------------------------------------ the setting


def _key(x):
    return x if x in WORDS else os.path.normpath(config.expand(x))


def wrong(value):
    """What is wrong with an order.first, a list, or None. No entry is repeated: it may be a folder."""
    if len(value) > MOST:
        return "may have at most %d entries" % MOST
    seen = {}
    for i, x in enumerate(value, 1):
        if not isinstance(x, str) or "\0" in x or x not in WORDS and not (x == "~" or x.startswith(("/", "~/"))):
            return "entry %d must be %s, or a folder: an absolute path or one that starts with ~/" % (
                i, ", ".join(w for _s, w, _t in KINDS if w))
        key = _key(x)
        if key in seen:
            return "entry %d is the same as entry %d" % (i, seen[key])
        seen[key] = i
    return None


def check(profile):
    """For profile_store.CHECKS. A wrong order.first is only left out when a profile is read, so that no run stops for
    it; it's refused here, when one is written."""
    return next((w[:-len(config.NOT_FIRST)] for w in profile.warnings
                 if w.startswith("order") and w.endswith(config.NOT_FIRST)), None)


def once(value):
    """`value` without an entry that says what an earlier one does. For a request of an app: wrong()'s sentence would
    tell it that the name it guessed is the folder it was shown as F3."""
    out, seen = [], set()
    for x in value:
        key = _key(x) if isinstance(x, str) else None
        if key is None or key not in seen:
            out.append(x)
            seen.add(key)
    return out


_ENTRY = re.compile(r'\s*(?:("(?:[^"\\]|\\.)*")|([^",][^,]*)|)\s*(?:,|\Z)', re.S)


def parse(text):
    """The list `text` stands for: entries with commas between them, or a JSON list. One in quotation marks may hold a
    comma, and is read as JSON reads a text. ValueError for marks that don't close, or with something behind them."""
    text, out, at = text.strip(), [], 0
    if text.startswith("["):
        try:
            return json.loads(text)
        except RecursionError:
            raise ValueError("a list in a list in a list") from None
    while at < len(text):
        m = _ENTRY.match(text, at)
        if m is None:
            raise ValueError("quotation marks")
        got = json.loads(m.group(1), strict=False) if m.group(1) else (m.group(2) or "").strip()
        if got or m.group(1):
            out.append(got)
        at = m.end()
    return out


def _plain(value):
    """`value` as a list of texts, [] for none, or None for what order.first can't be: a history holds hand-made ones."""
    value = [] if value is None else value
    return value if isinstance(value, list) and all(isinstance(x, str) for x in value) else None


def typed(value, quote=False):
    """A list of texts as the person would type it. A folder stands in quotation marks when a comma or a character that
    can't be seen is in its name, or always with `quote`: no name reads as two then, or as hayfind's words."""
    def one(x):
        odd = [c for c in x if c in ',"\\' or c != " " and unicodedata.category(c)[0] in "CZ"]
        if x in WORDS or not (quote or odd or x != x.strip() or not x):
            return x
        return "".join(c if c == " " or unicodedata.category(c)[0] not in "CZ" else json.dumps(c)[1:-1]
                       for c in json.dumps(x, ensure_ascii=False))
    return ", ".join(one(x) for x in value)


def said(value, quote=False):
    """order.first after "set order.first to", in the history, an undo and on the settings page."""
    value = _plain(value)
    return typed(value, quote) or "the suggested order" if value is not None else "a value it can't have"


def comes(value, quote=False, names=None):
    """A plan's line: what comes first with this order.first, and what follows. `names` are the entries
    in other words, for an app that knows a folder as F3."""
    value = _plain(value)
    if value is None:
        return "Sets order.first to a value it can't have."
    turns = {}
    for _source, word, turn in KINDS:
        if word and word not in value:
            turns.setdefault(turn, []).append("web pages" if word == "pages" else word)
    rest = ", then ".join(" and ".join(turns[t]) for t in sorted(turns))
    if not value:
        return "Search by meaning gets everything ready in the suggested order: %s." % rest
    return "Search by meaning gets ready first: %s.%s What is new or changed always goes before that." % (
        ", ".join(names) if names is not None else typed(value, quote), " Then %s." % rest if rest else "")


def digest(first):
    """Tells one order.first from another without naming a folder: coverage.json is in what the server answers."""
    return hashlib.sha256(json.dumps(first, ensure_ascii=True).encode("ascii")).hexdigest()[:12]

# ------------------------------------------------------------------ the order


def day(s):
    """20261223 for "2026-12-23" and whatever begins so; 0 for no date."""
    try:
        return int(date(int(s[:4]), int(s[5:7]), int(s[8:10])).strftime("%Y%m%d")) if s else 0
    except (TypeError, ValueError):
        return 0


class _Folders(object):
    """Which of the chosen entries that are folders hold a file, by documents.path."""

    def __init__(self, first, rules):
        self.exact, self.folded, self.known, self.fold = {}, {}, {}, rules.G.folded
        for i, x in enumerate(first):
            if x in WORDS:
                continue
            path = config.expand(x)
            there = rules.follow(path).kind is not None
            for name in rules.names_below(path):
                self.exact.setdefault(name, []).append(i)
                if not there:                            # nobody can say how the disk writes it: in any letter case
                    self.folded.setdefault(self.fold(name), []).append(i)

    def _up(self, path, names):
        out = []
        while True:
            out += names.get(path, ())
            up = os.path.dirname(path)
            if up == path:
                return out
            path = up

    def holding(self, path):
        top = os.path.dirname(path)
        if top not in self.known:                        # files beside each other have the same folders above them
            got = set(self._up(top, self.exact))
            if self.folded:
                got.update(self._up(self.fold(top), self.folded))
            self.known[top] = tuple(sorted(got))
        own = self.exact.get(path, ())
        return tuple(sorted(set(self.known[top]) | set(own))) if own else self.known[top]


def _looked_up(first, rules, ix):
    """The _Folders of `first`. embed asks with the GPU lock held, and every search by meaning waits for that, so a
    drive gets a few seconds; when one doesn't answer, the names are as the person spelled them, and where the last run
    of the index job found the profile's folders to lie."""
    from hayfind import common, file_links, infolder
    try:
        return infolder.in_time("the order", lambda: _Folders(first, rules()))
    except common.NoAnswer:
        leads = file_links.leads(ix)
        return infolder.in_time(infolder.LINKS, lambda: _Folders(first, common.rules(disk=False, leads=leads)))


class Plan(object):
    """`hashes`: the texts in their order. facts() says what is ready after any number of them."""

    def __init__(self, hashes, pairs, docs, choice, today):
        self.hashes, self._pairs, self._docs, self._choice, self._today = hashes, pairs, docs, choice, today
        self._waits = None

    def _slots(self):
        """{kind or entry: ([-place in the list], [the newest day that waits from there on])}, places falling."""
        if self._waits is None:
            at = {h: i for i, h in enumerate(self.hashes)}
            held = {}
            for h, d in self._pairs:
                _key, day_, slots = self._docs[d]
                for s in slots:
                    held.setdefault(s, []).append((-at[h], day_))
            self._waits = {}
            for s, rows in held.items():
                places, days, newest = [], [], -1
                for place, day_ in sorted(rows):
                    if day_ > newest:
                        newest = day_
                        places.append(place)
                        days.append(day_)
                self._waits[s] = (places, days)
            self._pairs = None
        return self._waits

    def facts(self, done):
        """{texts, today, choice, kinds, first}: `texts` wait; for each kind in the index, and for each entry of
        order.first (None: it holds nothing), `newest`, the day of its newest document, and `waits`, that of the newest
        one with a text that waits (0: one without a date; None: nothing waits)."""
        waits, there = self._slots(), {}
        for _key, day_, slots in self._docs.values():
            for s in slots:
                there[s] = max(there.get(s, 0), day_)

        def slot(s):
            if s not in there:
                return None
            places, days = waits.get(s, ((), ()))
            n = bisect.bisect_right(places, -done)
            return {"newest": there[s], "waits": days[n - 1] if n else None}
        return {"texts": max(0, len(self.hashes) - done), "today": self._today, "choice": self._choice[0],
                "kinds": {s: slot(s) for s in sorted(x for x in there if isinstance(x, str))},
                "first": [slot(i) for i in range(self._choice[1])]}


def arrange(ix, missing, first=(), since=None, today=0, rules=None):
    """The Plan for `missing`, {text_hash: length}. `since` and `today` are days (day()); `rules()` makes the
    locations.Rules a chosen folder is looked up with. When that fails, the chosen folders don't count."""
    first, folders = list(first or ()), None
    if any(x not in WORDS for x in first):
        try:
            folders = _looked_up(first, rules, ix)
        except Exception:                                # noqa: BLE001  (an order is no reason to stop a run)
            first = [x for x in first if x in WORDS]     # and progress() keeps silent: it's not the profile's list
    words = {WORDS[x]: i for i, x in enumerate(first) if x in WORDS}
    turns = {source: turn for source, _word, turn in KINDS}
    since = today + 1 if since is None else since
    docs, days, rank = {}, {}, {}
    for d, source, last, born, path, extra in ix.execute(
            "SELECT doc_id, source, date_last, date, path, extra FROM documents WHERE state IN " + STATES):
        if (last, born) not in days:
            days[(last, born)] = day(last) or day(born)
        real = days[(last, born)]
        chosen = folders.holding(path or d[len("file:"):]) if folders is not None and source == "file" else ()
        source = _KIND.get(mark(source, extra), source)
        if source in words:
            chosen = tuple(sorted(chosen + (words[source],)))
        new = since <= real <= today and (bool(chosen) or source not in LAST)
        group = (0 if new else 1, chosen[0] if chosen else MOST + turns.get(source, OTHER))
        seen = min(real, today)
        docs[d] = ((group, -seen), seen, (source,) + chosen)
    pairs = _pairs(ix, missing, docs)
    for h, d in pairs:
        key = docs[d][0]
        if h not in rank or key < rank[h]:
            rank[h] = key
    groups = {}
    for h, (group, newest) in rank.items():
        groups.setdefault(group, []).append((newest, h))
    out = []
    for _group, texts in sorted(groups.items()):
        texts.sort()
        for i in range(0, len(texts), BLOCK):
            out += [h for _n, h in sorted((missing[h], h) for _newest, h in texts[i:i + BLOCK])]
    return Plan(out, pairs, docs, (digest(first), len(first)), today)


def _pairs(ix, missing, docs):
    """[(text_hash, doc_id)]: who holds each text."""
    if len(missing) > FEW:
        return [(h, d) for h, d in ix.execute("SELECT text_hash, doc_id FROM chunks") if h in missing and d in docs]
    out, hashes = [], sorted(missing)
    for i in range(0, len(hashes), 500):
        part = hashes[i:i + 500]
        out += [(h, d) for h, d in ix.execute("SELECT text_hash, doc_id FROM chunks WHERE text_hash IN (%s)"
                                              % ",".join("?" * len(part)), part) if d in docs]
    return out

# ------------------------------------------------------------------ how far it is


def progress(cov, gen, first=(), off=()):
    """What coverage.json (`cov`) says of a backlog of more than BLOCK texts, or None: {texts, ready, to_do, older}.
    `ready` holds {what, back_to}: kinds and chosen folders, with a month ("2026-06") when only what is from then on is
    ready; `older` says that something is. A kind goes by its source, a folder by its path. None too when it can't be
    told now: the index has moved on since (`gen`), or order.first has changed. `off`: the sources switched off, which
    nobody finds anyway."""
    try:
        o, first = cov["order"], list(first or ())
        if str(cov["index_gen"]) != str(gen) or o["choice"] != digest(first) or not o["texts"] > BLOCK:
            return None
        kinds = {s: v for s, v in o["kinds"].items() if s.partition(":")[0] not in off}
        rows = []
        for x, slot in zip(first, o["first"]):
            if x in WORDS:
                slot = kinds.pop(WORDS[x], None)
                x = WORDS[x]
            elif "file" in off:
                continue
            else:
                x = os.path.normpath(config.expand(x))
            rows.append((x, slot))
        turns = {source: (turn, i) for i, (source, _word, turn) in enumerate(KINDS)}
        rows += [(s, kinds[s]) for s in sorted(kinds, key=lambda s: turns.get(s, (OTHER, len(KINDS))) + (s,))]
        whole, months, to_do = [], {}, []
        for what, slot in rows:
            if slot is None:
                continue
            if slot["waits"] is None:
                whole.append({"what": [what], "back_to": None})
                continue
            y, m = divmod(slot["waits"] // 100, 100)
            y, m = (y, m + 1) if m < 12 else (y + 1, 1)
            if slot["waits"] and slot["newest"] // 100 >= y * 100 + m:
                months.setdefault("%04d-%02d" % (y, m), []).append(what)
            else:
                to_do.append(what)
        return {"texts": o["texts"], "ready": whole + [{"what": w, "back_to": m} for m, w in months.items()],
                "to_do": to_do, "older": bool(months)}
    except (AttributeError, KeyError, TypeError, ValueError):       # hand-made, half-written or another version's
        return None


def _and(items):
    if len(items) < 2:
        return "".join(items)
    return ", ".join(items[:-1]) + (", and " if len(items) > 2 or " and " in items[-1] else " and ") + items[-1]


def words(p, shown):
    """What follows "search by meaning: " for progress(). `shown` writes a folder or a plug-in's name."""
    called = {source: word for source, word, _turn in KINDS}
    called["page"] = "web pages"
    called[IN_ARCHIVES] = "files in archives"
    called[TABLES] = "spreadsheets"

    def name(x):
        return called.get(x) or shown(x)
    from hayfind.when import MONTHS
    ready = []
    for r in p["ready"]:
        what = " and ".join(name(x) for x in r["what"]) if len(r["what"]) < 3 else _and([name(x) for x in r["what"]])
        ready.append(what if r["back_to"] is None else
                     "%s back to %s %s" % (what, MONTHS[int(r["back_to"][5:]) - 1], r["back_to"][:4]))
    left = (["older ones"] if p["older"] else []) + [name(x) for x in p["to_do"]]
    return "%sstill to do: %s" % ("ready for %s; " % _and(ready) if ready else "", ", ".join(left))
