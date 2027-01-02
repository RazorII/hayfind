"""readers/names.py: the list of names, for files hayfind can't read (photos, recordings, app files) and files that are
only in iCloud. They are found by their name, folder, type, size and date, from the stat the files reader's walk takes
anyway: nothing here opens a file, lists a folder or asks iCloud for anything.

The list has two tables of its own (schema.EXTRA): `names`, and its word index `names_fts`. Nothing of it is in
`documents`, `chunks` or `fts`, no trigger ties it to them, and hayfind 0.1.6 passes it by. A reader takes a missing
table for an empty list.

- What is listed: a file whose ending no reader takes; a file of any kind that is only in iCloud and that the index has
  no document of; a document package (PACKAGES: a folder macOS shows as one file) as one entry, with nothing inside it.
  A file that could be read but wasn't (too large, damaged) is not. No link is: its target is listed where it lies.
- Whether a name belongs in the list at all is decided in one place, Listed. While finding files by name is off, only
  a file some document mentions does; the walk then notes the other names and looks at none of those files
  (Gather.waits), and a run that finds nothing new doesn't ask again which ones are mentioned (_Settled).
- The rules are the documents' (locations.Rules): what they leave out, what the guard refuses and what the person
  forgot, a package that holds a forgotten file included, has no entry, and an entry goes with the first run, or the
  first command, that finds it so (_out, forget).
- Every name is scanned for secrets with its folder, as a document's path is, before it is stored (_cleaned). One with
  a finding is kept as the scan left it, marked `withheld`, without its path; one the scan can't clean keeps only its
  key. A key is a hash of the path (key_of), so neither says what was found.

A name of a folder that can't be looked at now stays (ctx.unlisted, ctx.evicted_dirs); one that is gone goes with a
finished run. An unchanged list isn't written to.

What goes is overwritten in the index's file at once (_overwrite, _drop), and the next clean-up only has to empty the
log file. The list is an extra: when it can't be read, it's made anew and filled again from the disk, and no run, no
removal and no search ends for it (_broken, _anew, _taken_out). The stdlib only."""
from __future__ import annotations

import errno
import functools
import hashlib
import json
import os
import re
import sqlite3
import stat
import unicodedata
from collections import namedtuple

from hayfind import common as C
from hayfind import file_links
from hayfind import locations as L
from hayfind.denylist import DENY_LISTS, folded  # not from the guard: the server starts and forgets without it

# Folders macOS shows as one file, by their endings (a file with such an ending is a file like any other). An app and
# a photo or music library are packages too, but they are never listed, nor anything in them (Gather.shut).
PACKAGES = frozenset({
    ".pages", ".key", ".numbers", ".rtfd", ".textbundle", ".sparsebundle", ".logicx", ".band", ".fcpbundle",
    ".imovielibrary", ".imovieproj", ".theater", ".tvlibrary", ".aplibrary", ".lrlibrary", ".lrdata", ".xcodeproj",
    ".xcworkspace", ".xcarchive", ".xcdatamodeld", ".playground", ".dsym", ".docset", ".framework", ".bundle",
    ".plugin", ".component", ".vst", ".vst3", ".kext", ".prefpane", ".qlgenerator", ".saver", ".wdgt", ".workflow",
    ".scptd", ".mpkg", ".pkg", ".download", ".graffle", ".oo3", ".ooutline", ".ulysses", ".scriv", ".dtbase2",
    ".pvm", ".vmwarevm", ".utm", ".photolibrary", ".migratedphotolibrary"})

# A file's type by its ending, and the words it is found by. Any other file is found by its ending alone.
TYPES = {
    "image": ("image photo picture", "jpg jpeg png heic heif gif tif tiff bmp webp avif raw dng cr2 cr3 nef arw orf "
                                     "rw2 raf svg psd ai ico icns"),
    "video": ("video movie recording", "mov mp4 m4v avi mkv webm mpg mpeg wmv 3gp mts"),
    "audio": ("audio recording sound", "m4a mp3 wav aif aiff aac flac ogg opus caf amr wma"),
    "archive": ("archive", "zip gz tgz bz2 xz 7z rar tar dmg iso sparsebundle"),
    "spreadsheet": ("spreadsheet table", "xlsx xls xlsm numbers ods csv tsv"),
    "presentation": ("presentation slides", "pptx ppt key odp"),
    "document": ("document", "pdf doc docx rtf rtfd odt pages txt md markdown html htm epub"),
    "email": ("email mail", "eml emlx msg mbox")}
# The words that ask for a type in Norwegian (Bokmal and Nynorsk) and German. search() looks them up as the type, so the
# list needs no word of them. Words that often mean something else aren't here: opptak and film, for two.
_ASKED_AS = {
    "image": "bilde bildet bilder bildene bilda bilete biletet bileta foto fotoet fotoer fotoene fotoa fotografi "
             "fotografiet fotografier fotografiene fotografia skjermbilde skjermbildet skjermbilder skjermbildene "
             "skjermbilete skjermdump skjermdumper skjermskudd bild bildern fotos fotografie fotografien "
             "bildschirmfoto bildschirmfotos",
    "video": "videoen videoer videoene videoar videoane videoklipp videosnutt filmklipp filmsnutt skjermopptak skjermopptaket "
             "videoopptak videoopptaket innspilling innspillingen innspillinger innspeling innspelinga innspelingar "
             "videos videoaufnahme videoaufnahmen bildschirmaufnahme bildschirmaufnahmen",
    "audio": "innspilling innspillingen innspillinger innspeling innspelinga innspelingar lydopptak lydopptaket lydfil "
             "lydfilen lydfila lydfiler lydfilar lydklipp taleopptak talememo talemelding lydmelding lydnotat diktat "
             "tonaufnahme tonaufnahmen sprachaufnahme sprachaufnahmen sprachmemo sprachmemos sprachnachricht "
             "sprachnachrichten"}
_ASKED = {}                                # {word: its types}
for _t, _w in _ASKED_AS.items():
    for _word in _w.split():
        _ASKED[_word] = _ASKED.get(_word, ()) + (_t,)
# ... and those that a longer word may end with, "video" too: feriebilder, Urlaubsbild, bryllupsvideo
_ENDS = re.compile(r"(\w{4,}?)s?(bild|bilder|bildern|bilde|bildet|bildene|bileta?|fotos?|fotoer|videos?|videoer|videoar)\Z")
_TYPE_OF = {"." + e: t for t, (_words, ends) in TYPES.items() for e in ends.split()}

CLEAN, WITHHELD, KEY_ONLY = 0, 1, 2        # names.withheld
ASKED = "names_asked"                      # meta: the rules every entry was asked about under (_step)
SETTLED = "names_settled"                  # meta: all that says which files documents mention, as it was (_Settled)
JUDGED = "names_judged"                    # meta: what the entries without a path were listed under (_judged)
SCAN_AGAIN = "names_scan_again"            # meta: the id up to which today's scanner has read the entries (scan_again)
MOST_ASKED = 2000                          # entries one search asks about
MOST_RANKED = 5000                         # entries one search ranks, of those that fit in any way and by the name
MOST_WORDS = 64                            # different words of a search; one with more is a text, not a name
WRITE_BATCH = 20000                        # names scanned in one start of the scanner and written in one transaction
MOST_NAME = 255                            # characters in a file's name, on any volume a Mac writes
SCAN_BYTES = 50000                         # names read together as one item of the scan, well under a slice
_APART = "\n" * 9                          # between them, more than a rule spans from a keyword to its value
_LEAD = "path: "                           # a document's path line (redact._meta_lines)
_A_FILE = os.stat_result((stat.S_IFREG,) + (0,) * 9)      # stands for a listed file, which isn't looked at again
_ANY = "any file of this folder"           # a name no file has, for a question about all of them
_JOINS = re.compile(r"(?<=[^\W\d_])(?=\d)|(?<=\d)(?=[^\W\d_])|(?<=[a-z])(?=[A-Z])")

Entry = namedtuple("Entry", "kind size date evicted")
Row = namedtuple("Row", "name_id key folder name kind size date evicted withheld")
Name = namedtuple("Name", "id name path where kind type size date evicted")
_COLS = "n.name_id, n.key, n.folder, n.name, n.kind, n.size, n.date, n.evicted, n.withheld"

_FIELDS = ("name_id", "key", "folder", "name", "kind", "type", "size", "date", "evicted", "withheld")

# An entry's path, as documents.path spells it, in SQL (alias n); NULL for one that keeps none.
PATH_SQL = "CASE WHEN n.withheld THEN NULL WHEN n.folder IN ('', '/') THEN n.folder || n.name ELSE " \
           "n.folder || '/' || n.name END"


# ---------------------------------------------------------------- what belongs in the list

class Listed(object):
    """Whether a name belongs in the list: the one place that says so. While finding files by name is on
    (names.search), every one; while it's off, those some document mentions (hayfind.mentions), so that the document can
    show them, and no search finds them. None while the files are switched off as a source. `path` is the entry's, as
    documents.path spells it."""

    def __init__(self, profile=None):
        from hayfind import sources
        if profile is None:
            from hayfind import config
            profile = config.load()
        self._files = "file" not in sources.off_sources(profile)
        self.on = profile.get("names.search") is True and self._files         # whether a search may find them
        self._mentioned = frozenset()

    def any(self):
        """False when no name can belong, so none is gathered."""
        return self._files

    def keep(self, paths):
        """These are the mentioned ones."""
        self._mentioned = frozenset(paths)

    def ask(self, db, paths, also=()):
        """Looks up which of `paths` some document mentions, before they are asked about; `also` count as well."""
        if self._files and not self.on:
            from hayfind import mentions
            self._mentioned = mentions.among(db, paths) | set(also)
        return self

    def __call__(self, path):
        return self.on or path in self._mentioned


def type_of(name):
    return _TYPE_OF.get(os.path.splitext(name)[1].lower())


def is_package(name):
    return os.path.splitext(name)[1].lower() in PACKAGES


def key_of(path, withheld=False):
    """An entry's key: a hash of its path. One that keeps no path has a hash too short to tell the path from (many
    numbers of a card's length share it)."""
    h = hashlib.sha256(C.nfc(path).encode("utf-8", "surrogatepass")).hexdigest()
    return "w" + h[:10] if withheld else h[:16]


class Gather(object):
    """What one walk finds for the list: guard.walk_files' `other`, and the files reader's for what is only in iCloud.
    `found` holds {path: Entry}, `unsure` the paths the disk said nothing about."""

    def __init__(self, listed):
        self.listed, self.found, self.unsure, self.spelled = listed, {}, set(), {}
        self._shut, self._days, self._whole = {}, {}, {}
        self._waiting = []

    def waits(self, look, *entry):
        """Whether a file isn't looked at yet: while finding files by name is off, only one that some document mentions
        belongs in the list, and that is known once the run has read them all."""
        if self.listed.on:
            return False
        self._waiting.append((look,) + entry)
        return True

    def waiting(self):
        """The files that wait, as text."""
        return "\0".join(["\0".join((d, folder.stored, e.name)) for _look, e, d, folder in self._waiting])

    def settle(self, db, known=None):
        """Looks at those that waited whose name some document may mean, or whose name is among `known` when that is
        given. Whether each of them is one of `found` now."""
        waiting, self._waiting, n = self._waiting, [], len(self.found)
        if known is None and waiting:
            from hayfind import mentions
            words = mentions.last_words(db)
            waiting = [w for w in waiting if mentions.last_word(w[1].name) in words] if words else []
        elif waiting:
            waiting = [w for w in waiting if C.nfc(w[1].name) in known]
        for look, e, d, folder in waiting:
            look(e, d, folder, True)
        return len(self.found) - n == len(waiting)

    def package(self, name):
        return is_package(name)

    def shut(self, name):
        """Whether nothing in the folder `name` is listed even where its documents are read: an app or a library."""
        if "." not in name:
            return False
        v = self._shut.get(name)
        if v is None:
            x = folded(name)
            v = self._shut[name] = any(L._glob(folded(p))(x) for p in L.DEFAULT_FOLDER_NAMES)
        return v

    def within(self, folder):
        """Whether `folder`, a path as the disk stores it, is or lies in a package, an app or a library."""
        return any(self.package(x) or self.shut(x) for x in folder.split("/"))

    def __call__(self, names, st, package):
        from hayfind.readers import files
        forms = names()
        if not forms:
            return
        path = forms[0]
        name = os.path.basename(path)
        if name.startswith("~$") or name == "Icon\r":       # Office's locks, Finder's icons
            return
        try:
            path.encode("utf-8")
        except UnicodeError:                             # a name no table can hold
            return
        if st is None:
            self.unsure.add(path)
        elif not files.claimed(path):
            self.found[path] = Entry("package" if package else "file", None if package else st.st_size,
                                     self._day(st.st_mtime), int(C.is_dataless(st)))
            if len(forms) > 1:
                self.spelled[path] = forms

    def evicted(self, path, p, st):
        """A file or a package a reader takes, only in iCloud or not read for now, of which the index has no document.
        `p` is where it lies: in a package it's a part of that entry."""
        up = os.path.dirname(p)
        whole = self._whole.get(up)
        if whole is None:
            whole = self._whole[up] = self.within(C.nfc(os.path.realpath(up)))
        if not whole:
            self(lambda: (path,), st, stat.S_ISDIR(st.st_mode))

    def _day(self, ts):
        hour = int(ts // 900)                            # no zone's day begins off a quarter of an hour
        v = self._days.get(hour)
        if v is None:
            v = self._days[hour] = C.zone_date(ts) or ""
        return v

# ---------------------------------------------------------------- the tables


def _there(db):
    return db.execute("SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name IN ('names', 'names_fts')"
                      ).fetchone()[0] == 2 and not given_up(db)


def given_up(db):
    """Whether this connection goes on as if there were no list (_give_up)."""
    return bool(db.execute("SELECT 1 FROM sqlite_temp_master WHERE name='names_given_up'").fetchone())


def _give_up(db):
    """For a list that can't even be emptied. After an error of a damaged page, met while reading or writing, SQLite
    keeps nothing of a transaction, also not with a savepoint: from here on this connection doesn't ask the list."""
    db.execute("CREATE TEMP TABLE IF NOT EXISTS names_given_up(x)")
    db.commit()


def mended(db, why):
    """After the error `why` ended a transaction that also uses the list: whether the list was at fault, and the caller
    can do all of it again. The list was made anew then, or this connection goes on without it (given_up). Commits."""
    if db.in_transaction:
        db.rollback()
    return _broken(why) and _there(db) and not _sound(db)


def _sound(db):
    """Whether the list can be read all through. One that can't is made anew, or given up. Commits."""
    try:
        _check(db, True)
        return True
    except sqlite3.Error as e:
        if not _broken(e):
            raise
        _anew(db, e)
        return False


def usable(db):
    """False when the list is damaged and can't be made anew. Commits."""
    if _there(db):
        _sound(db)
    return not given_up(db)


def any_listed(db):
    """Whether the list holds a file. A list that can't be read, or that this connection gave up, may."""
    try:
        return given_up(db) or _there(db) and db.execute("SELECT 1 FROM names LIMIT 1").fetchone() is not None
    except sqlite3.DatabaseError:
        return True


_BROKEN = re.compile(r"no such (table|column)|constructor failed|logic error|invalid fts5|malformed|corrupt", re.I)


def _broken(e):
    """Whether the sqlite3 error says that the list can't be read, and not that another program is writing, the disk is
    full or the work was stopped."""
    return isinstance(e, sqlite3.DatabaseError) and not isinstance(e, sqlite3.ProgrammingError) and (
        not isinstance(e, sqlite3.OperationalError) or bool(_BROKEN.search(str(e))))


def _else(empty):
    """For a function that only reads the list: `empty()` when it can't be read."""
    def reads(fn):
        @functools.wraps(fn)
        def asked(*args, **kw):
            try:
                return fn(*args, **kw)
            except sqlite3.Error as e:
                if not _broken(e):
                    raise
                C.log_event("names-unreadable", error=str(e)[:100])
                return empty()
        return asked
    return reads


def _overwrite(db):
    """A page this connection lets go of from here on is overwritten in the file. Also set before anything is written:
    the word index lets go of pages as it grows, with names in them that may have to go later."""
    db.execute("PRAGMA secure_delete=ON").fetchall()


def _empty(db):
    """Both tables made anew, inside the caller's transaction."""
    from hayfind import schema
    for t in ("names", "names_fts"):
        db.execute("DROP TABLE IF EXISTS " + t)
        db.execute(schema.EXTRA[t])


SQLITE3 = "/usr/bin/sqlite3"


def _taken_out(db):
    """Takes out a word index that SQLite can't even open, which it then doesn't drop either (macOS 15's with lost words,
    a newer one with spoiled settings). The five tables it keeps its words in get what those of an empty one hold, and
    then it opens and goes. macOS's SQLite lets nobody write to them unless a connection asks for it: Python's can't,
    its `sqlite3` program can. Outside a transaction."""
    from hayfind import schema
    path = db.execute("PRAGMA database_list").fetchone()[2]
    parts = ("data", "idx", "content", "docsize", "config")
    work = [schema.EXTRA["names_fts"].replace(" names_fts ", " names_fts_new ", 1)]
    # `data` with its key, by which the word index looks its blocks up: without them macOS 15's SQLite doesn't open it.
    work += ["CREATE TABLE IF NOT EXISTS names_fts_data(id INTEGER PRIMARY KEY, block BLOB)"]
    work += ["CREATE TABLE IF NOT EXISTS names_fts_%s AS SELECT * FROM names_fts_new_%s WHERE 0" % (t, t)
             for t in parts[1:]]
    work += ["DELETE FROM names_fts_%s; INSERT INTO names_fts_%s SELECT * FROM names_fts_new_%s" % (t, t, t) for t in parts]
    work += ["DROP TABLE names_fts_new", "DROP TABLE names_fts"]
    argv = [SQLITE3, "-init", "/dev/null", "-batch", "-bail", path, ".timeout 30000", ".dbconfig defensive off",
            "PRAGMA secure_delete=ON", "BEGIN IMMEDIATE; %s; COMMIT;" % "; ".join(work)]
    why = C.start_test(argv, {}, 300)
    if why is not None:
        C.log_event("names-unreadable", error="sqlite3: " + why)


def _anew(db, why):
    """The list can't be read (the error `why`): it's emptied, and the next run of the files reader fills it from the
    disk. False when even that can't be done, and then the list counts as empty, for this connection as gone. Commits."""
    from hayfind import removal
    if db.in_transaction:
        db.rollback()
    _overwrite(db)
    db.execute("BEGIN IMMEDIATE")
    done = _emptied(db, why)
    if not done:
        db.rollback()
        _taken_out(db)
        db.execute("BEGIN IMMEDIATE")
        done = _emptied(db, why)
    if done:
        C.meta_set(db, removal.DUE, "full")              # what it held may lie in pages nothing leads to any more
    try:
        db.commit()
    except sqlite3.Error as e:
        if done or not _broken(e):
            raise
        db.rollback()                                    # a page of it is damaged: nothing of it could be changed
    if not done:
        _give_up(db)
    return done


def _emptied(db, why):
    """_empty() for a list that can't be read: whether it could be done."""
    try:
        _empty(db)
    except sqlite3.Error as e:
        if not _broken(e):
            raise
        C.log_event("names-unreadable", error=str(e)[:100])
        return False
    C.log_event("names-anew", error=str(why)[:100])
    return True


def _check(db, deep):
    """Raises when the list and its word index differ or, `deep`, when a word of it isn't where it should be: a search
    would find too little and say nothing. (6 ms with 100,000 names, 0.1 s with `deep`.)"""
    held = db.execute("SELECT COUNT(*) FROM names").fetchone()[0] - db.execute(
        "SELECT COUNT(*) FROM names WHERE withheld=?", (KEY_ONLY,)).fetchone()[0]
    db.execute("SELECT rowid FROM names_fts LIMIT 1").fetchall()
    if held != db.execute("SELECT COUNT(*) FROM names_fts_docsize").fetchone()[0]:
        raise sqlite3.DatabaseError("the list and its word index differ")
    if deep and held:
        db.execute("INSERT INTO names_fts(names_fts) VALUES ('integrity-check')")
        db.rollback()                                    # Python began a transaction for it; nothing was written


def _judged(rules):
    """What JUDGED holds for `rules`: the profile's rows as written and the deny lists, for a run and for a search
    alike. The disk isn't asked."""
    from hayfind import __version__
    return " ".join((__version__, L.fingerprint(rules.s), _denied(rules)))


def _denied(rules):
    """The guard's deny lists, with what the plug-ins add to them, and the names that hold logins and keys anywhere, as
    one SHA-256. `rules` brought the guard along."""
    lists = DENY_LISTS + ("SECRET_NAMES", "SECRET_ENDINGS", "SECRET_FILES", "SECRET_FILE_ENDINGS")
    return hashlib.sha256(json.dumps([sorted(getattr(rules.G.S, n)) for n in lists]).encode()).hexdigest()


def _path(row):
    return None if row.withheld else _told(row)


def _told(row):
    """The path as far as the entry tells it: with the scan's marks in it where something was found."""
    return os.path.join(row.folder, row.name)


def _words(name):
    """A name as the word index holds it: also with a space where letters meet digits or a capital, so that
    `BoardingPass2026` is found by each of its words and as it's written."""
    apart = _JOINS.sub(" ", name)
    return C.fts_text(name if apart == name else name + " " + apart)


def _drop(db, ids):
    """Takes these entries out, inside the caller's transaction, after _overwrite(). Both tables are written anew
    without them (0.9 s with 100,000 names). A plain DELETE isn't enough, whatever secure_delete says: SQLite moves rows
    from page to page as it goes and leaves copies of them behind, in the unused part of a page that is still in use. A
    page that is let go is overwritten whole."""
    if not ids:
        return
    from hayfind import removal
    gone = set(ids)
    rest = [r for r in db.execute("SELECT %s FROM names" % ", ".join(_FIELDS)) if r[0] not in gone]
    _empty(db)
    _store(db, rest)
    removal.log_due(db)


def clear(db):
    """Empties the list, when it isn't. How many entries went. Commits."""
    n = db.execute("SELECT COUNT(*) FROM names").fetchone()[0]
    if n:
        from hayfind import removal
        _overwrite(db)
        db.execute("BEGIN IMMEDIATE")
        _empty(db)
        removal.log_due(db)
        db.commit()
    return n


def _store(db, body):
    """Writes rows of `names` (_FIELDS) and their words, inside the caller's transaction."""
    db.executemany("INSERT INTO names(%s) VALUES (?,?,?,?,?,?,?,?,?,?)" % ", ".join(_FIELDS), body)
    db.executemany("INSERT INTO names_fts(rowid, name, folder, type) VALUES (?,?,?,?)",
                   [(b[0], _words(b[3]), C.fts_text(b[2]), TYPES[b[5]][0] if b[5] else "") for b in body
                    if b[9] != KEY_ONLY])


def _add(db, rows):
    """Stores [(key, folder, name, Entry, withheld)] inside the caller's transaction."""
    top = db.execute("SELECT COALESCE(MAX(name_id), 0) FROM names").fetchone()[0]
    _store(db, [(i, key, folder, name, e.kind, type_of(name), e.size, e.date, e.evicted, withheld)
                for i, (key, folder, name, e, withheld) in enumerate(rows, top + 1)])

# ---------------------------------------------------------------- the scan for secrets


def _cleaned(paths, staging):
    """{path: (folder, name, withheld)} of these paths, each read by the secret scan and the card rule as a document's
    path is. Many are read together first; each of a lot with any finding is then read alone, all in one more start.
    Raises redact.SecretScanError, and nothing may be stored then."""
    from hayfind import redact as X
    lots, size = [[]], 0
    for p in paths:
        n = len(p.encode("utf-8")) + len(_LEAD) + len(_APART)
        if lots[-1] and size + n > SCAN_BYTES:
            lots.append([])
            size = 0
        lots[-1].append(p)
        size += n
    texts = [_APART.join(_LEAD + X._esc(p) for p in lot) + "\n" for lot in lots if lot]
    res = X.scan_and_redact(list(enumerate(texts)), staging)
    out, alone = {}, []
    for i, text in enumerate(texts):
        if res[i][0] is None or res[i][1] or X.redact_cards(text)[1]:
            alone += lots[i]
        else:
            for p in lots[i]:
                out[p] = os.path.split(p) + (CLEAN,)
    res = X.scan_and_redact([(i, _LEAD + X._esc(p) + "\n") for i, p in enumerate(alone)], staging) if alone else {}
    for i, p in enumerate(alone):
        text, n, _rules = res[i]
        if text is not None and text.startswith(_LEAD):
            text, cards = X.redact_cards(X._unesc(text[len(_LEAD):].rstrip("\n") if n else X._esc(p)))
            if not n and not cards:
                out[p] = os.path.split(p) + (CLEAN,)
                continue
            if text.count("/") == p.count("/"):          # every folder is still told from the next
                out[p] = os.path.split(text) + (WITHHELD,)
                continue
        out[p] = ("", "", KEY_ONLY)
    return out


def scan_again(db, staging, stop):
    """After another scanner came (collect._other_scanner): every entry with a path goes through it, WRITE_BATCH at a
    time in the order of their ids. The meta row keeps the last id, so a run that ends (`stop()`) goes on there in the
    next. One with a finding is kept as _step keeps a new one. Where the scan can't finish, the rest waits for the next
    run."""
    from hayfind import redact as X
    try:
        while C.meta_get(db, SCAN_AGAIN) is not None and _there(db) and not stop():
            at = C.meta_get(db, SCAN_AGAIN)
            rows = [Row._make(r) for r in db.execute(
                "SELECT %s FROM names n WHERE n.withheld=? AND n.name_id>? ORDER BY n.name_id LIMIT ?" % _COLS,
                (CLEAN, int(at) if at.isdigit() else 0, WRITE_BATCH))]
            clean = _cleaned([_told(r) for r in rows], staging) if rows else {}
            _overwrite(db)
            db.execute("BEGIN IMMEDIATE")
            # those not forgotten since
            found = [r for r in rows if clean[_told(r)][2] and db.execute(
                "SELECT 1 FROM names WHERE name_id=? AND key=?", (r.name_id, r.key)).fetchone()]
            _drop(db, [r.name_id for r in found])
            new = {}
            for r in found:
                folder, name, withheld = clean[_told(r)]
                size, date = (r.size, r.date) if withheld != KEY_ONLY else (None, None)
                key = key_of(_told(r), True)
                if not db.execute("SELECT 1 FROM names WHERE key=?", (key,)).fetchone():
                    new[key] = (key, folder, name, Entry(r.kind, size, date, r.evicted), withheld)
            _add(db, list(new.values()))
            if rows:
                C.meta_set(db, SCAN_AGAIN, str(rows[-1].name_id))
            else:
                db.execute("DELETE FROM meta WHERE key=?", (SCAN_AGAIN,))
            db.commit()
    except X.SecretScanError:
        C.log_event("secret-scan-left", names=True)
    except sqlite3.Error as e:
        if not _broken(e):
            raise
        _anew(db, e)

# ---------------------------------------------------------------- what may not be listed


class _Forgotten(object):
    """What the person forgot, as the list asks for it: a path, in any letter case or Unicode form; a package that
    holds a forgotten file; an entry forgotten by its id because it has no path."""

    def __init__(self, db):
        self.paths, self.keys, self.earlier = set(), set(), []
        for path, doc_id in db.execute("SELECT path, doc_id FROM forgotten"):
            if path:
                self.paths.update(folded(p) for p in [C.nfc(path)] + packages_above(path))
            elif doc_id and doc_id.startswith("name:"):
                self.keys.add(doc_id[len("name:"):])
        if self.keys:                                    # a key is a hash of the path of that time
            from hayfind import moving
            self.earlier = moving.earlier(db)

    def __call__(self, forms):
        if self.paths and any(folded(f) in self.paths for f in forms):
            return True
        if not self.keys:
            return False
        for name in self._before(forms):
            if key_of(name, True) in self.keys:
                return True
        return False

    def _before(self, forms):
        """The entry's paths, and those it had before its folder was moved."""
        for f in forms:
            yield f
            for back in self.earlier:
                f = back(f)
                yield f


def packages_above(path):
    """The paths of the packages `path` lies in, the closest first."""
    out, up = [], os.path.dirname(C.nfc(path))
    while up and up != "/":
        if is_package(os.path.basename(up)):
            out.append(up)
        up = os.path.dirname(up)
    return out


def _out(db, rules, rows, asked, agreed):
    """(The name_ids among `rows` that `rules` leave out, whether the next run may ask only once a folder, the name_ids
    the disk doesn't say enough of for an answer.) Only folders are looked at, each once. What the disk doesn't say of
    a name now is no answer, nor is what the guard refuses only because it can't look (removal.Judge), and the name
    stays. An entry without its path is asked about by what it tells, and only a yes keeps it: a run finds it again.
    `agreed`: what only something on the disk leaves out, such as a marker file, stays too.

    `asked`: every entry was asked about before, under the rules as they are. Then only its folder can have changed (a
    marker file, a link in its place, a folder that was moved), and one question about a file with a made-up name in it
    says so. After anything but a yes, each name is asked about."""
    from hayfind import removal
    out, sure, untold, by_folder, judge = [], True, set(), {}, None
    for r in rows:
        if r.withheld != KEY_ONLY:                       # which says nothing of the file at all
            by_folder.setdefault(r.folder, []).append(r)
    for folder, held in by_folder.items():
        where = rules.where(_told(held[0]))
        if where is None:
            out += [r.name_id for r in held]
            continue
        try:
            up = rules.place(os.path.dirname(where))
            if asked and up.kind == "dir":
                pl = rules.child(up, _ANY, _A_FILE)
                a, ids = rules._read_names(pl, pl, False)
                if a.known and a.yes and ids()[:1] == (os.path.join(folder, _ANY),):       # it's still that folder
                    held = [r for r in held if r.withheld or r.kind == "package"]
            for r in held:
                p, whole = os.path.join(os.path.dirname(where), r.name), r.kind == "package"
                if whole:
                    a = rules.read(p, is_dir=True)
                elif up.kind == "dir":
                    pl = rules.child(up, r.name, _A_FILE)
                    a = rules._read_names(pl, pl, False)[0]
                else:
                    p, whole = up.path, True
                    a = rules.read(up, is_dir=True)
                no = a.known and not a.yes
                if no:
                    judge = judge or removal.Judge(db, rules)
                    why = judge.name(p, a, whole)
                    no = why not in (removal.UNSURE, agreed and removal.DISK)
                    # a folder that isn't there says no to any name in it, so each is asked about again next time
                    sure = sure and (no or judge.sign == L.MISSING)
                if not a.known or not a.yes and why == removal.UNSURE:
                    untold.add(r.name_id)
                sure = sure and a.known
                if no or r.withheld and not (a.known and a.yes):
                    out.append(r.name_id)
        except (OSError, ValueError, RecursionError) as e:
            sure = False
            untold.update(r.name_id for r in held)
            C.log_event("names-unsure", error=errno.errorcode.get(getattr(e, "errno", None), type(e).__name__))
    return out, sure, untold

# ---------------------------------------------------------------- one run's step


def step(db, rules, staging=None, stats=None, ctx=None, seen=(), finished=False, within=None, stop=None, listed=None,
         agreed=False):
    """_step(), which a list that can't be read never ends: it's made anew and filled again."""
    for last in (False, True):
        try:
            return _step(db, rules, staging, stats, ctx, seen, finished, within, stop, listed, agreed)
        except sqlite3.Error as e:
            if not _broken(e):
                raise
            if last or not _anew(db, e):
                if db.in_transaction:
                    db.rollback()
                C.log_event("names-unreadable", error=str(e)[:100])
                return True


def _step(db, rules, staging, stats, ctx, seen, finished, within, stop, listed, agreed):
    """Brings the list up to date. False when it had to stop, or the disk didn't say of every name whether it's left
    out. After a run's readers: `ctx` is the files reader's, whose Gather holds what its walk found, `seen` the
    documents it saw, `finished` says that it saw everything, or everything in the folder whose names begin with one of
    `within`. Without a `ctx` nothing is added, and only what may not be listed goes; `agreed`: only what the person
    said yes to, as removal.step() means it. Commits; `stop()` is asked before anything goes and before every batch.
    Raises redact.SecretScanError with nothing of that batch stored."""
    from hayfind import collect
    stats = {} if stats is None else stats
    if not _there(db):
        return True
    gather = getattr(ctx, "names", None)
    listed = listed or (gather.listed if gather is not None else Listed())
    if not listed.any():
        clear(db)
        return True
    _overwrite(db)
    _check(db, gather is not None)
    held = {r.key: r for r in map(Row._make, db.execute("SELECT %s FROM names n" % _COLS))}
    from hayfind import __version__
    now, then = " ".join((__version__, rules.state(), _denied(rules))), C.meta_get(db, ASKED)
    settled = _Settled(db, gather, now) if (
        gather is not None and not listed.on and finished and within is None and not ctx.full) else None
    same = settled is not None and settled.holds(held.values())
    if gather is not None and not gather.settle(db, {r.name for r in held.values()} if same else None):
        settled = None                                   # one of them said nothing, and may another time
    found = gather.found if gather is not None else {}
    if not held and not found:
        if settled is not None and not same:
            settled.keep(set())
        return True
    judged = _judged(rules)
    if C.meta_get(db, JUDGED) not in (None, judged):     # until the entries without a path were gone through
        db.execute("DELETE FROM meta WHERE key=?", (JUDGED,))
        db.commit()
    if then not in (None, now):                          # what is added from here on is judged by other rules
        db.execute("DELETE FROM meta WHERE key=?", (ASKED,))
        db.commit()
    forgotten = _Forgotten(db)

    def went(told):
        """The run would have come to this file, and didn't."""
        return finished and gather is not None and told not in found and told not in gather.unsure and (
            within is None or collect._under("file", told, within)) and not (
            collect._under("file", told, ctx.unlisted) or collect._under("file", told, ctx.evicted_dirs))
    if same:
        listed.keep(_told(r) for r in held.values())
    else:                                                # what went or is forgotten stands in no other file's way
        spelled = gather.spelled if gather is not None else {}
        told = [_told(r) for r in held.values()]
        left = {p for p in told if went(p)}
        listed.ask(db, [p for p in list(found) + told if p not in left and not forgotten(spelled.get(p, (p,)))], left)
    private, gone, changed, new, met = [], [], [], [], set()
    for path, e in found.items():
        if not listed(path):
            continue                                     # nor is this one's
        r = held.get(key_of(path)) or held.get(key_of(path, True))
        if forgotten(gather.spelled.get(path, (path,))):
            continue                                     # its entry, if it has one, isn't met
        if r is None:
            new.append(path)
            continue
        if r.key in met:                                 # two names with one short key: the first stands for both
            continue
        met.add(r.key)
        if ctx.full or r.withheld == WITHHELD and finished and within is None and r[4:8] != tuple(e):
            new.append(path)                             # (it may be the second one, when the first is gone)
        elif not r.withheld and r[4:8] != tuple(e):
            changed.append((e.kind, e.size, e.date, e.evicted, r.name_id))
    ask, away = [], []
    for r in held.values():
        path, told = _path(r), _told(r)
        if r.key in met or within is not None and (r.withheld == KEY_ONLY or not collect._under("file", told, within)):
            continue
        if path is not None and (forgotten((path,)) or not listed(path)) or \
                path is None and (r.key in forgotten.keys or then != now or not listed(told)):     # nobody can ask
            private.append(r.name_id)
        elif path is not None and "file:" + path in seen:
            gone.append(r.name_id)                       # it can be read now
        else:
            ask.append(r)
            if went(told):
                away.append(r.name_id)
    no, sure, untold = _out(db, rules, ask, then == now, agreed)
    if stop is not None and stop():
        return False
    private += no
    out = set(private) | untold                          # what the disk says nothing of isn't gone, as for a document
    gone += [i for i in away if i not in out]
    if private or gone or changed:
        _drop(db, private + gone)
        db.executemany("UPDATE names SET kind=?, size=?, date=?, evicted=? WHERE name_id=?", changed)
        db.commit()
    if within is None and C.meta_get(db, JUDGED) != judged:
        C.meta_set(db, JUDGED, judged)
        db.commit()
    if sure and within is None and then != now:
        C.meta_set(db, ASKED, now)
        db.commit()
    stats["names_removed"] = stats.get("names_removed", 0) + len(private) + len(gone)
    done = set()
    for part in collect._batched(new, WRITE_BATCH):
        if stop is not None and stop():
            return False
        clean = _cleaned(part, staging)
        if stop is not None and stop():                  # somebody may have forgotten one of them meanwhile
            return False
        db.execute("BEGIN IMMEDIATE")                    # a forget comes before this batch, or after it
        forgotten, rows, old = _Forgotten(db), [], []
        for path in part:
            if forgotten(gather.spelled.get(path, (path,))):
                continue
            folder, name, withheld = clean[path]
            key = key_of(path, bool(withheld))
            if key in done:
                continue                                 # as above
            done.add(key)
            r = held.get(key_of(path)) or held.get(key_of(path, True))
            if r is not None and (r.folder, r.name, r.withheld) == (folder, name, withheld) and (
                    r.kind, r.size, r.date, r.evicted) == tuple(found[path]):
                continue                                 # --full read it again and found it as it was
            if r is not None:
                old.append(r.name_id)
            e = found[path] if withheld != KEY_ONLY else Entry(found[path].kind, None, None, found[path].evicted)
            rows.append((key, folder, name, e, withheld))
        if rows:
            _drop(db, old)
            _add(db, rows)
            stats["names_added"] = stats.get("names_added", 0) + len(rows) - len(old)
            stats["names_withheld"] = stats.get("names_withheld", 0) + sum(1 for r in rows if r[4])
        db.commit()
    if settled is not None and not same and not (private or gone or untold or gather.unsure):
        settled.keep({p for p in found if listed(p) and not forgotten(gather.spelled.get(p, (p,)))})
    return not untold


class _Settled(object):
    """Lets a run that finds nothing new skip the two steps that ask which files are mentioned, while finding files by
    name is off: looking through every name the walk came to, and matching those with every mention.

    What they give is settled by the mentions, the documents' paths, the names the walk came to, the rules, what is
    forgotten and the list itself. One SHA-256 over all of that is kept (SETTLED), and only of a whole run after which
    the list held exactly the files they gave. It is always worked out from what the index and the walk hold now, so
    whatever changed any of it since, an older hayfind too, makes it another, and the steps are taken. A run that
    took an entry out keeps none, for that entry was part of what it asked about. What a listed file is like (its size,
    its date, whether it's only in iCloud) isn't in it: that is looked up in every run."""

    def __init__(self, db, gather, now):
        from hayfind import mentions
        self.db, h = db, hashlib.sha256()
        for part in mentions.basis(db) + ["\0".join(x).encode("utf-8", "surrogatepass") for x in (
                [now, unicodedata.unidata_version], [gather.waiting()], gather.found,
                [str(v) for r in db.execute("SELECT path, doc_id FROM forgotten") for v in r])]:
            h.update(b"%d:" % len(part) + part)
        self._basis = h

    def _sum(self, rows):
        h = self._basis.copy()
        h.update("\0".join([x for r in rows for x in (r.key, r.folder, r.name)]).encode("utf-8", "surrogatepass"))
        return h.hexdigest()

    def holds(self, rows):
        """Whether everything is as it was. Never with an entry that has no path: what it stands for can't be told."""
        return not any(r.withheld for r in rows) and C.meta_get(self.db, SETTLED) == self._sum(rows)

    def keep(self, listed):
        """The list is up to date and holds `listed`, the paths that belong in it. Commits."""
        rows = list(map(Row._make, self.db.execute("SELECT %s FROM names n" % _COLS)))
        if any(r.withheld for r in rows) or not listed <= {_path(r) for r in rows}:
            return
        now = self._sum(rows)
        if C.meta_get(self.db, SETTLED) != now:
            C.meta_set(self.db, SETTLED, now)
            self.db.commit()


def forget(db, path=None, key=None):
    """Takes the entry of `path`, and of every package it lies in, or the entry `key`, out of the list, inside the
    caller's transaction, which also writes the row in `forgotten`. How many went."""
    if not _there(db):
        return 0
    _overwrite(db)
    try:
        return _forget(db, path, key)
    except sqlite3.Error as e:                           # what else the caller forgets goes all the same
        if not _broken(e):
            raise
        from hayfind import removal
        if not _emptied(db, e):
            raise                                        # the caller asks mended()
        C.meta_set(db, removal.DUE, "full")
        return 0


def _forget(db, path, key):
    if key is not None:
        ids = [i for (i,) in db.execute("SELECT name_id FROM names WHERE key=?", (key,))]
    else:
        want = {folded(p) for p in [C.nfc(path)] + packages_above(path)}
        names = {folded(os.path.basename(p)) for p in want}
        ids = [r.name_id for r in map(Row._make, db.execute("SELECT %s FROM names n" % _COLS))
               if folded(r.name) in names and not r.withheld and folded(_path(r)) in want]
        for p in [path] + packages_above(path):
            ids += [i for (i,) in db.execute("SELECT name_id FROM names WHERE key=?", (key_of(p, True),))]
    _drop(db, ids)
    return len(ids)

# ---------------------------------------------------------------- what others ask


@_else(int)
def count(db):
    """How many files the list holds that a search may find; 0 without one."""
    return db.execute("SELECT COUNT(*) FROM names WHERE withheld != ?", (KEY_ONLY,)).fetchone()[0] if _there(db) else 0


def overview(profile, db):
    """{"on", "count"} for `config` and `status`: the profile's setting, and the entries held (None without an
    index)."""
    on = Listed(profile).on
    return {"on": on, "count": None if db is None else count(db) if on else 0}


@_else(list)
def folders(db, profile=None):
    """Every folder the list names, as documents.path spells it: a scope may name one that holds no document. None while
    finding files by name is off."""
    if not _there(db) or not Listed(profile).on:
        return []
    return [f for (f,) in db.execute("SELECT DISTINCT folder FROM names WHERE withheld=0")]


@_else(list)
def called(db, paths, profile=None):
    """The paths of the entries whose own name is the last part of one of `paths`, in any letter case: a scope may name
    the file itself. It says nothing of the folders above. Only a name with an ending is looked for: for a folder that
    would be a walk through the whole list each time. None while finding files by name is off."""
    if not _there(db) or not Listed(profile).on:
        return []
    names = {_like(n) for n in (os.path.basename(p.rstrip("/")) for p in paths) if os.path.splitext(n)[1]}
    return [f for n in names for (f,) in db.execute(
        "SELECT %s FROM names n WHERE n.withheld=0 AND n.name LIKE ? ESCAPE '\\'" % PATH_SQL, (n,))]


def _name(r):
    return Name("name:" + r.key, r.name, _path(r), r.folder, r.kind, type_of(r.name), r.size, r.date, bool(r.evicted))


@_else(list)
def every(db):
    """[(name_id, folder, name)] of the entries that have a name, for hayfind.mentions."""
    return db.execute("SELECT name_id, folder, name FROM names WHERE name != ''").fetchall() if _there(db) else []


@_else(list)
def places(db):
    """[(name_id, folder)], one entry of every folder that holds one with its whole path, for hayfind.asked_link."""
    return db.execute("SELECT MIN(name_id), folder FROM names WHERE withheld=0 GROUP BY folder").fetchall() \
        if _there(db) else []


@_else(lambda: None)
def place_of(db, name_id):
    """The path of the entry `name_id`, or None."""
    r = db.execute("SELECT %s FROM names n WHERE n.name_id=?" % _COLS, (name_id,)).fetchone() if _there(db) else None
    return _path(Row._make(r)) if r is not None else None


def below(db, form, some=500):
    """The entries at any depth of the folder `form` (as documents.path spells it, with a slash behind it; "" for the
    first folder), lists of at most `some` Names. The caller asks whether each may be shown (Listed)."""
    try:
        rows = db.execute("SELECT %s FROM names n WHERE n.withheld=0 AND substr(n.folder || '/', 1, ?) = ? AND "
                          "(? != '' OR substr(n.folder, 1, 1) != '/') ORDER BY n.name_id" % _COLS,
                          (len(form), form, form)) if _there(db) else None
        while rows is not None:
            got = [Row._make(r) for r in rows.fetchmany(some)]
            if not got:
                return
            yield _shown(db, got)
    except sqlite3.Error as e:
        if not _broken(e):
            raise


@_else(lambda: None)
def stamp(db):
    """What changes when an entry comes or goes."""
    return db.execute("SELECT COUNT(*), MAX(name_id) FROM names").fetchone() if _there(db) else None


@_else(lambda: None)
def shown(db, name_id, forgotten=None):
    """The entry `name_id` as a document that mentions it may show it, or None: whether finding files by name is on or
    off. The caller has asked whether the files are on as a source."""
    r = db.execute("SELECT %s FROM names n WHERE n.name_id=?" % _COLS, (name_id,)).fetchone() if _there(db) else None
    return next(iter(_shown(db, [Row._make(r)], None, forgotten)), None) if r is not None else None


def _shown(db, rows, listed=None, forgotten=None):
    """The entries among `rows` that may be shown now: by the profile (`listed`) and by what is forgotten as they are at
    this moment, and never one whose path is a document of the index. `forgotten`: a _Forgotten made for this search."""
    if listed is not None and not listed.any():
        return []
    forgotten, out = forgotten or _Forgotten(db), []
    for r in rows:
        path = _path(r)
        if r.withheld == KEY_ONLY or path is None and (r.key in forgotten.keys or
                                                       listed is not None and not listed(_told(r))):
            continue
        if path is not None and (listed is not None and not listed(path) or forgotten((path,)) or db.execute(
                "SELECT 1 FROM documents WHERE doc_id=?", ("file:" + path,)).fetchone()):
            continue
        out.append(_name(r))
    return out


@_else(lambda: None)
def by_path(db, path, profile=None):
    """The entry of the file at `path` (as documents.path spells it, or absolute, in any of the system's spellings of
    a folder), or None. It is looked up by its text alone; the disk isn't asked. One whose name held a secret is found
    by its real path too, and doesn't tell it."""
    if not path or not _there(db):
        return None
    path = os.path.normpath(C.nfc(path))
    keys = [path]
    # an older profile whose folders lead nowhere needs no rules, which need the guard
    if path.startswith("/") and (C.has_rows() or any(file_links.leads(db).values())):
        try:
            keys.append(file_links.rules(db).id(path))
        except (OSError, ValueError, RecursionError):
            pass
    elif path.startswith("/"):
        first = C.nfc(str(C.FIRST_ROOT))
        if path.startswith(first + "/"):
            keys.append(path[len(first) + 1:])
    for k in [key_of(p, held) for held in (False, True) for p in keys]:
        r = db.execute("SELECT %s FROM names n WHERE n.key=?" % _COLS, (k,)).fetchone()
        if r is not None:
            r = Row._make(r)
            return next(iter(_shown(db, [r], Listed(profile).ask(db, [_told(r)]))), None)
    return None


@_else(lambda: None)
def by_id(db, ref):
    """The Row of an entry's id ("name:…"), or None."""
    if not str(ref).startswith("name:") or not _there(db):
        return None
    r = db.execute("SELECT %s FROM names n WHERE n.key=?" % _COLS, (str(ref)[len("name:"):],)).fetchone()
    return Row._make(r) if r is not None else None


def _wanted(term, begins=False):
    """What one word of a search asks the list for, in FTS5's language: the word itself, or its beginning (`begins`);
    for a word that asks for a type (_ASKED), also the files of that type; and for a longer one that ends with such a
    word, those of them that hold a word beginning as it does."""
    ors, word = ['"%s"%s' % (term, "*" if begins else "")], term.lower()
    m = None if word in _ASKED else _ENDS.match(word)
    for t in _ASKED.get(word, ()) if m is None else _ASKED.get(m.group(2), ("video",)):
        ors.append("{type}: %s" % t if m is None else '("%s"* AND {type}: %s)' % (m.group(1), t))
    return ors[0] if len(ors) == 1 else "(%s)" % " OR ".join(ors)


def _like(name):
    """A LIKE pattern (ESCAPE '\\') for `name` in any letter case. LIKE folds the ASCII letters only, so any other
    character stands for whatever single one is there: the caller compares again."""
    return re.sub(r"[^\x00-\x7f]", "_", re.sub(r"([\\%_])", r"\\\1", C.nfc(name)))


def _few(db, words, match, scope, args):
    """The ids of the entries a search ranks: every one that fits, or, for words that fit MOST_RANKED or more, those
    listed last that fit in any way, those listed last whose name fits, and the files called exactly like the words,
    with an ending or without. The ids go into the text of the next statement: three times MOST_RANKED of them at most,
    each of 20 characters at most, are 0.3 MB, and SQLite takes 1 MB."""
    fits = ("SELECT names_fts.rowid FROM names_fts CROSS JOIN names n ON n.name_id = names_fts.rowid "
            "WHERE names_fts MATCH ?%s%s ORDER BY names_fts.rowid DESC LIMIT %d")
    ids = {i for (i,) in db.execute(fits % (scope, "", MOST_RANKED), [match] + args)}
    if len(ids) < MOST_RANKED:
        return ids
    match = "{name}: (%s)" % match
    named = [i for (i,) in db.execute(fits % (scope, "", MOST_RANKED), [match] + args)]
    ids.update(named)
    exact = _like((words or "").strip())
    if len(named) == MOST_RANKED and len(exact) <= 2 * MOST_NAME:
        ids.update(i for (i,) in db.execute(fits % (
            scope, " AND (n.name LIKE ? ESCAPE '\\' OR n.name LIKE ? ESCAPE '\\')", MOST_RANKED),
            [match] + args + [exact, exact + ".%"]))
    return ids


@_else(list)
def search(db, words, paths=(), after=None, before=None, limit=3, profile=None, may=None):
    """The best `limit` entries whose name, folder and type hold every one of `words` (the last may be a beginning),
    the name counting most. `paths`: only in or below these folders, as documents.path spells them; `after` and
    `before`: days, both included; a file without a date is in no such search. Nothing while the list is off, nor for
    more than MOST_WORDS different words. Words that fit very many entries are ranked among some of them (_few).

    `may(Name, forgotten)`: whether an entry may be shown under the rules in force, which the list doesn't know;
    `forgotten` is the search's _Forgotten, for what it asks. It's asked about
    the best MOST_ASKED at most: right after a folder with more of them was left out, a search may find too few names
    until the clean-up has run. An entry without its path can't be asked about; it's found only while the rules are the
    ones it was listed under."""
    listed = Listed(profile)
    terms = re.findall(r"\w+", C.fts_text(C.nfc(words or "")))
    # each word once, where it stands last: the ranking goes through every match again for each word it's given
    terms = list({t.lower(): t for t in reversed(terms)}.values())[::-1]
    if not terms or len(terms) > MOST_WORDS or not listed.on or not _there(db):
        return []
    match = " AND ".join(_wanted(t, t is terms[-1] and len(t) > 2) for t in terms)
    sql, args = [], []
    if paths:
        ors = []
        for p in paths:
            if p in ("", C.IN_FIRST_ROOT):
                ors.append("substr(n.folder, 1, 1) != '/'")
            else:
                ors.append("(n.folder = ? OR substr(n.folder, 1, ?) = ? OR (%s) = ?)" % PATH_SQL)
                args += [p, len(p) + 1, p.rstrip("/") + "/", p]
        sql.append("(%s)" % " OR ".join(ors))
    for op, day in ((">=", after), ("<=", before)):
        if day:
            sql.append("n.date != '' AND n.date %s ?" % op)
            args.append(day)
    few = _few(db, words, match, "".join(" AND " + s for s in sql), args)
    if not few:
        return []
    rows = db.execute("SELECT %s FROM names_fts CROSS JOIN names n ON n.name_id = names_fts.rowid WHERE names_fts "
                      "MATCH ? AND +names_fts.rowid IN (%s) ORDER BY bm25(names_fts, 10.0, 2.0, 1.0), n.date DESC, "
                      "n.key" % (_COLS, ",".join(map(str, few))), (match,))
    out, asked, same, forgotten = [], 0, None, _Forgotten(db)
    while len(out) < limit and asked < MOST_ASKED:
        part = rows.fetchmany(50)
        if not part:
            break
        asked += len(part)
        for n in _shown(db, map(Row._make, part), listed, forgotten):
            if n.path is None and same is None:
                same = C.meta_get(db, JUDGED) == _judged(C.rules(disk=False))
            if (same if n.path is None else may is None or may(n, forgotten)):
                out.append(n)
                if len(out) == limit:
                    break
    return out
