"""found_names.py: files by name in a search's answer: up to MOST files hayfind can't read (a photo, a recording, a file
that is only in iCloud) whose name, folder and type fit the words (readers.names holds the list).

find() is the search server's, and _search asks it once, after the texts, whatever way they were found:

  * A name takes no text's place, and it has no number and no id: there's nothing to read, and `mark` counts texts.
  * It's found inside the search's own scope: its folders, its dates and its sources. A search that names folder tags
    finds none, since only a document has tags.
  * The rules in force now decide, not the list: a file somebody has just left out or forgotten is still in the list
    until the clean-up has run. The disk is asked nothing, so while a folder is left out that no run has looked at,
    there are no names at all.
  * Only the owner gets names, and no log gets one: this module writes none.

checked() and lines() are for the front ends: an older server sends no `names`, and what one sends is looked at before
it's printed.

stdlib only. The guard is loaded with the first search, never at the server's start.
"""
from __future__ import annotations

import re

from hayfind import file_links as FL

MOST = 3
HEADING = "Files by name (hayfind can't read these; only the name fits):"
NOT_HERE = "not downloaded to this Mac"
FIELDS = ("name", "path", "where", "link", "size", "date", "evicted")
_DAY = re.compile(r"(\d{4})-(\d\d)-(\d\d)\Z")
_UNITS = ("KB", "MB", "GB", "TB")

# ------------------------------------------------------------------ the server's part


def find(db, query, scope, forms, off):
    """[{FIELDS}] for a search of `query` in `scope` (common.Scope), best first. `forms`: the scope's folders as
    documents.path spells them; `off`: the apps that are off (sources.off_sources)."""
    if "file" in off or scope.sources and "file" not in scope.sources or scope.ws or scope.paths and not forms:
        return []
    from hayfind import asked_link, mentions
    from hayfind.readers import names
    if not names.Listed().on:
        return []
    whole, may = mentions._Paths().whole, []

    def allowed(n, forgotten):
        if not may:                                      # made for the first name that fits
            may.append(asked_link._May(db, off, whole, forgotten))
        return may[0].file(mentions.File(n.path, None, n))
    got = names.search(db, query, paths=forms, after=scope.since, before=scope.until, limit=MOST, may=allowed)
    facts = FL.synced(db) if got else {}
    return [_entry(n, whole, facts) for n in got]


def _entry(n, whole, facts):
    """A readers.names.Name as an answer gives it. One whose name or folder held a secret has its folder, as the scan
    left it, and neither path nor link."""
    folder = whole(n.where) if n.where else whole("").rstrip("/")
    place = FL.of(folder.rstrip("/") + "/" + n.name, facts)
    return {"name": n.name, "path": n.path, "where": place["where"], "link": place["link"] if n.path else None,
            "size": n.size, "date": n.date or None, "evicted": n.evicted}

# ------------------------------------------------------------------ the front ends' part


def checked(resp):
    """The answer's names as a front end may use them: at most MOST, no link that isn't one of hayfind's own, and None
    for what isn't there or is something else."""
    out, got = [], resp.get("names")
    for n in got if isinstance(got, list) else ():
        if not isinstance(n, dict) or not isinstance(n.get("name"), str) or not n["name"]:
            continue
        f, size, date = FL.checked(n), n.get("size"), n.get("date")
        out.append({"name": n["name"], "where": f["where"], "link": f["link"],
                    "size": size if type(size) is int and size >= 0 else None,
                    "date": date if isinstance(date, str) and _day(date) else None,
                    "evicted": n.get("evicted") is True})
    return out[:MOST]


def _day(date):
    """`2025-03-12` as `12 March 2025`; None for no day."""
    from hayfind.when import MONTHS
    m = _DAY.match(date)
    if not m or not 1 <= int(m.group(2)) <= 12 or not 1 <= int(m.group(3)) <= 31:
        return None
    return "%d %s %s" % (int(m.group(3)), MONTHS[int(m.group(2)) - 1], m.group(1))


def _size(n):
    """A file's size as the Finder writes it, 1 KB being 1000 bytes: `48 MB`, `1.2 GB`."""
    if n < 1000:
        return "1 byte" if n == 1 else "%d bytes" % n
    v, unit = float(n), ""
    for unit in _UNITS:
        v /= 1000
        if round(v) < 1000:
            break
    tenths = "%.1f" % v
    return "%s %s" % (tenths if v < 9.95 and not tenths.endswith(".0") else "%d" % round(v), unit)


def lines(resp, link=True, pass_on=True):
    """The lines for the answer's names (MCP-6), [] without any. `link`: whether each has its link below it; `pass_on`
    asks a model to hand the link on."""
    out = []
    for n in checked(resp):
        # in quotation marks: a name neither begins a line as hayfind's own do nor goes on as its place
        said = ['  "' + FL.plain(n["name"], also='\u203a"') + '"' + (", in " + n["where"] if n["where"] else "")]
        said += [_day(n["date"])] if n["date"] else []
        said += [_size(n["size"])] if n["size"] is not None else []
        said += [NOT_HERE] if n["evicted"] else []
        out.append(", ".join(said))
        if link and n["link"]:
            out.append("    link (%s%s): %s" % (FL.opens(n["link"]), FL.PASS_ON if pass_on else "",
                                                FL.markdown(n["link"]) if pass_on else n["link"]))
    return [HEADING] + out if out else []
