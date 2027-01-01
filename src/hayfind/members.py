"""members.py: the documents of the files in an archive, and what their reader and the collector tell each other.

A file in an archive is a document of its own. Its `path` is the archive's, since that is the file on the disk, and its
id is the archive's with "//" and its name inside behind it:

    file:Papers/2024.zip                             the archive
    file:Papers/2024.zip//Letters/offer.docx         a file in it
    file:Papers/2024.zip//old.zip//a.txt             a file in an archive in it
    file:Papers/2024.zip//a.txt/./2                  the second file of that name in it

No other document has "//" in its id, and no name inside has an empty part or one that is ".": judged() sees to it. The
numbers go by the archive's own list, names that differ only in how a letter is put together being one name.

    judged(name)   a name inside, or None for one that could mean something else than it says
    is_member(id)  archive_of(id)  inner(id)  name(id)  shown(id, path)  ids_of(before, names)  by_archive(ids)
    forgotten_id(id)  what `forgotten` has of one the person had hayfind forget: no name inside. It's the same for all
                   files of that name in the archive, in capitals or not
    called(db, name)  the files and the archives inside that a person may mean by it
    Book           a run's: what the index holds of an archive, and which of its files were written
    table          `members` (schema.EXTRA): whose a file is, its name inside, and what it took of the archive's limits

Its source key says for which content of the archive it was read (IN and the content's hash). Until all of them are
there, the archive's own key begins with PART, which no file's does, so the next run goes on.

stdlib only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import hashlib
import re
import unicodedata
from collections import namedtuple

SEP = "//"
IN, PART = "in:", "part:"
_AGAIN = re.compile(r"/\./[0-9]+(?=//|$)")
_OLD = unicodedata.ucd_3_2_0                             # one table in every Python
_SHARP_S = chr(0x1e9e)
_NOT_IN_A_NAME = re.compile(r"[\\\x00-\x1f\x7f-\x9f\xad\u061c\u200b\u200e\u200f\u2028-\u202e\u2060-\u2069\ufeff]"
                            "|[\ud800-\udfff]|^[A-Za-z]:(?=/)")

Row = namedtuple("Row", "archive name rows chars cut")           # `rows`, `chars`: of the archive's 5,000 and 64 million;
Held = namedtuple("Held", "key hash rows chars cut")             # `cut`: it got fewer rows of its own for the limit


def judged(name):
    """A name inside as the rules are asked about it and as the index has it (NFC), or None. The list comes from a
    process a hostile file may have taken over, so nothing it was to clean is taken for clean: a name that leads out of
    the archive, is a path of its own, or holds what nobody sees is no name, and its file is only counted."""
    if not name or _NOT_IN_A_NAME.search(name) or any(p in ("", ".", "..") for p in name.split("/")):
        return None
    return unicodedata.normalize("NFC", name)


def is_member(doc_id):
    return SEP in doc_id and doc_id.startswith("file:")


def archive_of(doc_id):
    """The id of the archive on the disk that a file is in; any other id as it is."""
    return doc_id.partition(SEP)[0] if is_member(doc_id) else doc_id


def inner(doc_id):
    """A file's name inside, that of an archive between them in front; "" for any other document."""
    return _AGAIN.sub("", doc_id.partition(SEP)[2]).replace(SEP, "/") if is_member(doc_id) else ""


def name(doc_id):
    """A file's name in the archive it lies in itself."""
    return _AGAIN.sub("", doc_id.rpartition(SEP)[2])


def ways(doc_id):
    """The names inside that the rules are asked about for a file: that of each archive it lies in, and its own, each
    with those before it in front."""
    levels = _AGAIN.sub("", doc_id.partition(SEP)[2]).split(SEP) if is_member(doc_id) else []
    return ["/".join(levels[:n + 1]) for n in range(len(levels))]


def shown(doc_id, path):
    """A document's path as it is written for a person: that of a file in an archive goes on inside. Never one to open."""
    name = inner(doc_id)
    return "%s/%s" % (path, name) if name else path


def beside(doc_id, path):
    """`path`, or for a file in an archive its place in it, as if that were a folder: what a name it mentions goes by."""
    return shown(doc_id, path) if is_member(doc_id) else path


def _one_case(text):
    """A name without its case, as it may be stored: the same in every Python, since only the letters are folded that the
    oldest table has, and the capital sharp s, which is newer. (guard.folded, for the disk, goes by the newest.)"""
    text = "".join("ss" if c == _SHARP_S else c if _OLD.category(c) == "Cn" else c.casefold()
                   for c in _OLD.normalize("NFD", text))
    return _OLD.normalize("NFC", text)


def forgotten_id(doc_id):
    """The archive's id, and a hash of the rest: files of this name in it stay forgotten, and the name is nowhere. All of
    them, since their numbers change with the archive, and its names may come back in another case. No file has an id
    like it."""
    archive, sep, rest = doc_id.partition(SEP)
    rest = _one_case(_AGAIN.sub("", rest))
    return archive + sep + "./" + hashlib.sha256(rest.encode("utf-8", "surrogatepass")).hexdigest()


def around(doc_id):
    """A file's id, and before it that of each archive inside that it lies in, the outermost first."""
    levels = doc_id.split(SEP)
    return [SEP.join(levels[:n]) for n in range(2, len(levels) + 1)]


def namesakes(db, doc_id):
    """The files the index has that are forgotten with this file or archive inside, itself among them: those of its name,
    and what is in them."""
    was = forgotten_id(doc_id)
    return [d for (d,) in db.execute("SELECT doc_id FROM documents WHERE doc_id >= ? AND doc_id < ? ORDER BY doc_id",
                                     span(archive_of(doc_id))) if any(forgotten_id(x) == was for x in around(d))]


def called(db, name):
    """The ids of what the index has in an archive and that is called so: by its id, or as shown() writes it, the archive
    being named as in its id. Files, and the archives inside that they lie in, which have no document."""
    if not db.execute("SELECT 1 FROM sqlite_master WHERE name='members'").fetchone():
        return []
    ends = [name.partition(SEP)[0]] if is_member(name) else [
        "file:" + name[:i] for i, c in enumerate(name) if c == "/" and 0 < i < len(name) - 1]
    for archive in ends:
        ids = [d for (d,) in db.execute("SELECT doc_id FROM members WHERE doc_id >= ? AND doc_id < ? ORDER BY doc_id",
                                        span(archive))]
        if ids:
            all_ = dict.fromkeys(x for d in ids for x in around(d))
            return [x for x in all_ if name in (x, shown(x, archive[len("file:"):]))]
    return []


def find(db, path):
    """The id of the one file in an archive that shown() writes as `path`, the archive being named as in its id; else
    None. Asks the index alone."""
    ends = [i for i, c in enumerate(path) if c == "/" and 0 < i < len(path) - 1]
    for i in ends if db.execute("SELECT 1 FROM sqlite_master WHERE name='members'").fetchone() else ():
        got = db.execute("SELECT doc_id FROM members WHERE doc_id >= ? AND doc_id < ? AND name=? LIMIT 2",
                         span("file:" + path[:i]) + (path[i + 1:],)).fetchall()
        if got:
            return got[0][0] if len(got) == 1 else None
    return None


def counted(db):
    """(how many archives have files in the index, how many documents those are)."""
    return db.execute("SELECT count(DISTINCT archive), count(*) FROM members").fetchone()


# In the place of doc_id where files are counted for a person: an archive and what is in it are one.
ONE_FILE = "CASE WHEN doc_id LIKE 'file:%//%' THEN substr(doc_id, 1, instr(doc_id, '//') - 1) ELSE doc_id END"


def ids_of(before, names):
    """The ids of all files of one archive, whose own id is `before`, in the order of its list; None for a name that is
    None."""
    out, times = [], {}
    for n in names:
        k = times[n] = times.get(n, 0) + 1
        out.append(None if n is None else before + SEP + n + ("/./%d" % k if k > 1 else ""))
    return out


def by_archive(ids):
    """{archive: [its files]} of the ids that are such."""
    out = {}
    for d in ids:
        if is_member(d):
            out.setdefault(archive_of(d), []).append(d)
    return out


def span(archive):
    """Between which ids those of its files lie."""
    return archive + SEP, archive + "/0"                 # "0" is the character behind "/"


AGAIN = {}                                               # {id: (rows, chars, cut)} of files the re-derive gate made again


def made_again(db, doc_id):
    """Once the new text of a file in an archive is stored, what it takes of the limits is, too."""
    row = AGAIN.pop(doc_id, None)
    if row is not None:
        db.execute("UPDATE members SET rows=?, chars=?, cut=? WHERE doc_id=?", row + (doc_id,))


class Book(object):
    """What the files reader and the collector tell each other about archives in a run (ctx.members). The reader says
    in `rows` what goes into the table with a document, and in `done`, right before an archive's own document, which of
    its files are there now: all others go with it. The collector says which documents it `wrote` and which stay `out`:
    those the secret scan refuses for their name, and those the person forgot. `forgot(doc_id, path)`: whether the person
    did, asked before an archive or a file in it is opened (`path`: None for the latter)."""

    def __init__(self, db=None):
        self.rows, self.done, self.wrote, self.out, self._db = {}, {}, set(), set(), db
        self.forgot = lambda doc_id, path: False
        self.entries = set()                             # archives whose entry was written in this run

    def held(self, archive):
        """{id: Held} of the files of an archive the index has. One without its row in the table isn't among them."""
        if self._db is None:
            return {}
        return {d: Held(*more) for d, *more in self._db.execute(
            "SELECT d.doc_id, d.source_key, d.content_hash, m.rows, m.chars, m.cut FROM documents d JOIN members m "
            "USING(doc_id) WHERE d.doc_id >= ? AND d.doc_id < ?", span(archive))}

    def stored(self, db, doc_id, key):
        """Beside the document, in the caller's transaction."""
        row = self.rows.pop(doc_id, None)
        if row is not None:
            db.execute("INSERT OR REPLACE INTO members(doc_id, archive, name, rows, chars, cut) VALUES (?,?,?,?,?,?)",
                       (doc_id,) + row)
        if key.startswith(IN):                           # not one that waits for its secret scan
            self.wrote.add(doc_id)

    def others(self, db, archive):
        """The files of the archive the index still has and that aren't in it any more, once (`done`)."""
        keep = self.done.pop(archive, None)
        if keep is None:
            return []
        return [d for (d,) in db.execute("SELECT doc_id FROM documents WHERE doc_id >= ? AND doc_id < ?", span(archive))
                if d not in keep]
