"""places.py: where in its file a piece of a document is: the page of a PDF, the slide, the sheet and its rows.

A reader gives it with the piece (records.ChunkIn.place), the index keeps it in the table `places` (schema.EXTRA), one
row for each piece that has one, by the piece's id. A piece without a row has no place: it's a note, a mail or a web
page, or an older version stored it.

  of(db, chunk_ids)              {chunk_id: Place} of the pieces that have one
  of_document(db, doc_id)        a document's, one for each of its pieces in their order, None for one without
  add(db, rows)                  stores [(chunk_id, Place or None)] of new pieces
  rename(db, doc_id, old, new)   a name in all of a document's places
  named(db)                      [(doc_id, name)] of the whole index
  checked(place)                 the place, or None for one that can't be one
  still_named(place, old, new)   the place of a piece the secret scan made another text of
  on_page(place, text, words)    of a piece over several pages, the one page `words` stand on, where the text shows it
  field(place)                   what an answer carries, or None
  shown(r), line(r)              an answer's place in words and as its own line, or None

words() alone makes the words. A row somebody else's program left damaged is no place, and a table that isn't this one
holds none until the index is made anew: neither stops a search or a collect run. stdlib only, and it loads nothing of hayfind's: records.py takes Place from here, and the
search server and the front ends load it.
"""
from __future__ import annotations

import sqlite3
import unicodedata
from collections import namedtuple

# Where in its file a piece is. kind "page": first and last are pages, from the file's first; "slide": the slide in the
# presentation's order, name its title; "sheet": rows as the spreadsheet numbers them, name the sheet's; "row": rows from
# the file's first. hidden: the file's program doesn't show that slide or sheet by itself.
Place = namedtuple("Place", "kind first last name hidden", defaults=(None, None, None, False))

NAMED = ("slide", "sheet")                     # the kinds with a name of their own, a slide's title and a sheet's name,
                                               # and the only ones that can be hidden
NUMBERED = {"page": "page", "slide": "slide", "sheet": "row", "row": "row"}       # what first and last count
NAME_MAX = 200                                 # characters of a name: readers/child.py's MAX_LABEL
NAME_SHOWN = 80                                # of those in the words
READ = "SELECT chunk_id, kind, first, last, name, hidden FROM places WHERE chunk_id IN (%s)"
COLUMNS = [("chunk_id", 1), ("kind", 0), ("first", 0), ("last", 0), ("name", 0), ("hidden", 0)]    # schema.EXTRA, with the key
LEAD = ("Subject: ", "Keywords: ")             # the lines files.read_doc puts before a PDF's text, up to an empty one
AT_ONCE = 500                                  # ids in one query


def checked(place):
    """`place` when it can be one, else None: a row of the index, or what a reader gave (records.ChunkIn)."""
    if not isinstance(place, tuple) or len(place) != len(Place._fields):
        return None
    kind, first, last, name, hidden = place
    if last is None:
        last = first
    if not isinstance(kind, str) or not kind or (first is None) != (last is None):
        return None
    if first is not None and not (type(first) is type(last) is int and 1 <= first <= last < 1 << 31):
        return None
    if name is not None and (not isinstance(name, str) or len(name) > NAME_MAX or _broken(name)):
        return None
    if type(hidden) not in (bool, int) or hidden not in (0, 1):                  # the index keeps it as a number
        return None
    return Place(kind, first, last, name or None, bool(hidden) and kind in NAMED) if first is not None or name else None


def _broken(name):
    try:
        name.encode("utf-8")
        return False
    except UnicodeEncodeError:                           # half a character: the index can't store it
        return True


def named_as(place, name):
    """`place` with this name, or without one when it's empty or too long: the numbers stay."""
    return place._replace(name=name if name and len(name) <= NAME_MAX else None)

# ------------------------------------------------------------------ the table


def _there(db):
    """Whether the index has the table, and it is this one. One that no writer of this version has opened yet hasn't."""
    return [(c[1], c[5]) for c in db.execute("PRAGMA table_info(places)")][:len(COLUMNS)] == COLUMNS


def _read(db, sql, *params):
    """The rows of one query, None when they can't be read."""
    try:
        return db.execute(sql, params).fetchall()
    except sqlite3.DatabaseError:
        return None


def of(db, chunk_ids):
    ids, out = [i for i in chunk_ids if i is not None], {}
    if not ids or not _there(db):
        return out
    for k in range(0, len(ids), AT_ONCE):
        part = ids[k:k + AT_ONCE]
        rows = _read(db, READ % ",".join("?" * len(part)), *part)
        if rows is None:                                 # one of them can't be read: the others can
            rows = [row for i in part for row in _read(db, READ % "?", i) or ()]
        for row in rows:
            place = checked(row[1:])
            if place is not None:
                out[row[0]] = place
    return out


def of_document(db, doc_id):
    ids = [i for i, in db.execute("SELECT chunk_id FROM chunks WHERE doc_id=? ORDER BY seq", (doc_id,))]
    where = of(db, ids)
    return [where.get(i) for i in ids]


def add(db, rows):
    """A row that lies there under a new piece's id is of no piece: it goes, also when the new one has no place. Without
    the table the pieces are stored all the same, from no place."""
    if not rows or not _there(db):
        return
    rows = [(i, checked(place)) for i, place in rows]
    try:
        db.executemany("DELETE FROM places WHERE chunk_id=?", [(i,) for i, _ in rows])
        db.executemany("INSERT INTO places(chunk_id, kind, first, last, name, hidden) VALUES (?, ?, ?, ?, ?, ?)",
                       [(i,) + tuple(place) for i, place in rows if place is not None])
    except sqlite3.IntegrityError:                       # a rule of a table made elsewhere: the statement alone is undone
        pass


def rename(db, doc_id, old, new):
    """`new` is what the secret scan left of a name, None for nothing: the numbers stay."""
    if _there(db):
        db.execute("UPDATE places SET name=? WHERE name=? AND chunk_id IN (SELECT chunk_id FROM chunks WHERE doc_id=?)",
                   (new if new and len(new) <= NAME_MAX else None, old, doc_id))


def named(db):
    """As bytes from the index, so that one name that isn't text hides none of the others from the scan."""
    rows = _read(db, "SELECT c.doc_id, CAST(p.name AS BLOB) FROM places p JOIN chunks c ON c.chunk_id = p.chunk_id "
                     "WHERE p.name IS NOT NULL") if _there(db) else None
    return [(doc_id, name.decode("utf-8", "replace")) for doc_id, name in rows or ()]

# ------------------------------------------------------------------ the names and the secret scan


def names(places):
    """The names in a document's places, in their order, one for each piece that has one."""
    return [p.name for p in places if p is not None and p.name]


def still_named(place, old, new):
    """`place` without its name when the piece's text no longer says it: the secret scan read it there with what is
    around it, and took something out. The numbers stay. The name then goes from the document's other pieces too, whose
    text may not say it (dropped)."""
    def says(text):
        return place.name in text or place.name in " ".join(text.split())        # a name has no line break of its own
    return named_as(place, None) if place is not None and place.name and says(old) and not says(new) else place


def dropped(before, after):
    """The names some piece lost: `before` and `after` are a document's places, piece by piece."""
    return {a.name for a, b in zip(before, after) if a is not None and a.name and (b is None or not b.name)}


def without(place, gone):
    return named_as(place, None) if place is not None and place.name in gone else place

# ------------------------------------------------------------------ the answer


def _folded(s):
    return unicodedata.normalize("NFC", s).casefold()


def on_page(place, text, words):
    """`place` narrowed to the first page of the piece `text` that holds `words` (an exact search's). The pages are
    counted by the breaks left in the text, so only while there are as many as the place says: the secret scan may have
    taken one out. Else, and when no page holds the words (they are in the piece's first line, say), it stays as it is.
    So it does when the lines set aside as the file's own title data hold them: a page can begin like that itself."""
    if not words or place is None or place.kind != "page" or place.first == place.last:
        return place
    words, own = _folded(words), text.partition("\n")[2]   # without the header line
    if own.startswith(LEAD):                             # what the file says about itself is on no page
        lead, _, own = own.partition("\n\n")
        if words in _folded(lead):
            return place
    pages = own.strip().split("\f")                      # a break at an end is no page of it
    if len(pages) - 1 != place.last - place.first:
        return place
    for no, page in enumerate(pages, place.first):
        if words in _folded(page):
            return place._replace(first=no, last=no)
    return place


def _shown_name(name):
    """The name inside its quotes: it can't end them, nor the square brackets around the line, and no character of it
    moves the cursor or turns the line round."""
    name = " ".join(name.split())
    if len(name) > NAME_SHOWN:
        name = name[:NAME_SHOWN - 1].rstrip() + "…"
    return _quoted(name)


def _quoted(name):
    from hayfind import file_links                       # late: records.py loads this module
    return "“%s”" % file_links.plain(name, also="[]“”")


def words(place):
    """The place in words, or None. The numbers first, which are hayfind's; the name, which is the file's, last and in
    quotes: "page 12", "pages 12–13", "slide 7 “Costs”", "rows 2,001–2,060 of sheet “Orders”". One the file hides is
    "hidden slide 7 “Costs”", "rows 2–60 of hidden sheet “Orders”"."""
    place = checked(place)
    unit = place and NUMBERED.get(place.kind)
    if unit is None:                                     # of a later version
        return None
    numbers = ""
    if place.first is not None:
        numbers = "%s %s" % (unit, format(place.first, ","))
        if place.last != place.first:
            numbers = "%ss %s–%s" % (unit, format(place.first, ","), format(place.last, ","))
    name = _shown_name(place.name) if place.kind in NAMED and place.name and place.name.split() else ""
    if place.kind == "slide" and place.hidden and numbers:
        numbers = "hidden " + numbers
    if place.kind == "sheet" and (name or place.hidden):
        name = ("hidden sheet " if place.hidden else "sheet ") + name if name else "a hidden sheet"
        return "%s of %s" % (numbers, name) if numbers else name
    return " ".join(x for x in (numbers, name) if x) if numbers else None


def field(place):
    place = checked(place)
    text = words(place) if place is not None else None
    return dict(place._asdict(), text=text) if text else None


def shown(r):
    """The words of the place a result or a piece of a document carries (field), or None; an older server sends none."""
    place = r.get("place")
    text = place.get("text") if isinstance(place, dict) else None
    if not isinstance(text, str) or not text.strip():
        return None
    from hayfind import file_links
    return file_links.plain(" ".join(text.split()), also="[]")


def in_archive(r):
    """Which file of an archive a result or document is, in words, or None: 'in “x.zip”: “Letters/offer.docx”'."""
    inside, path = r.get("inside"), r.get("path")
    if not isinstance(inside, str) or not inside.strip() or not isinstance(path, str):
        return None
    return "in %s: %s" % (_quoted(path.rpartition("/")[2]), _quoted(inside))


def line(r):
    text = ", ".join(x for x in (in_archive(r), shown(r)) if x)
    return "place: " + text if text else None
