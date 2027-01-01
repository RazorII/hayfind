"""mentions.py: the files a document mentions. A note that says "see budget.numbers" leads to that file, also to one
hayfind can't read itself.

Two parts, and nothing in either opens, lists or stats a file that is only mentioned:

- While a document is read (readers.files), names_in() takes the file names out of its text: a name or a path with an
  ending, the target of a Markdown link or a wikilink, and an HTML page's relative and `file:` links. store() keeps
  them as the document wrote them, one row each (schema.EXTRA: `mentions`), after the secret scan has read the text
  they are from and the names themselves. A name the scan changed anything of isn't kept at all. `mention_marks` says
  from which text a document's names were taken, so a document without a mark is read once more, and one whose text
  is another by now shows none until it was.
- Which file is meant is decided when somebody asks, never stored (Lookup): the one in the document's own folder, else
  the only file in the index and the list of names (readers.names) whose path ends so. Two that fit are none.

A file in an archive is never the one that is meant: a link would open the archive, and nothing would say so. What it
mentions itself goes by its own folder in there and then by the name alone, as for every other document.

A name counts whole where the text shows its beginning: a link's target, the words a link shows, what stands between
two quotes, backticks or stars, a path from the top ("/…", "~/…"). It's that file or none, never the one its last words
happen to fit. In running text nobody could tell: "see My Budget 2026.numbers" is kept with up to WORDS words, and the
longest end of it that fits a file counts.

stdlib only, and nothing of the guard's: the search server loads it.
"""
from __future__ import annotations

import bisect
import os
import re
import sqlite3
from array import array
from collections import namedtuple
from urllib.parse import unquote

from hayfind import common as C
from hayfind import members
from hayfind.denylist import folded
from hayfind.readers import kinds

# The ones names are taken from: readers.files.KIND's but mail, and all with a reader module but a saved mail.
KINDS = frozenset({"md", "txt", "html", "office"} | {k.kind for k in kinds.KINDS.values()} - {kinds.ARCHIVE, "emlx"})
VERSION = "1"                  # raise it when names_in() finds other names: every document is read for them once more
MOST = 500                     # names kept of one document: links first, then in the text's order
SHOWN, SHOWN_WHOLE = 5, 50     # files listed with a search result, and with a whole document
WORDS = 8                      # words of running text kept as one name
LONGEST = 1000                 # characters of a name
MANY = 200                     # files read to find the one a name means; when that isn't enough to tell, it's none
BATCH_DOCS, BATCH_CHARS = 200, 4_000_000               # texts scanned and stored together

# ------------------------------------------------------------------ the names in a text

_REDACTED = re.compile(r"\[redacted: [^\]\n]{1,300}\]")          # redact._mark's
_ENDING = re.compile(r"(?<=[^\s/\\.\x00\"“”„«»<>|`*])\.(?=[0-9]{0,19}[A-Za-z])([A-Za-z0-9]{1,20})"
                     r"(?![A-Za-z0-9\u00c0-\u024f\x00(@]|[.\-_][A-Za-z0-9]|/\S)")
_HARD = re.compile(r"[\n\r\t\x00\"“”„«»<>|`*]")                    # no name in running text goes over one
_PAIRS = {'"': '"', "`": "`", "*": "*", "“": "”", "”": "”", "„": "“”", "«": "»", "»": "«"}      # a name stands between
_OPENS = re.compile(r"(?:^|(?<=[\s,;:=(\[{]))['‘‚](?=\S)")           # these are apostrophes elsewhere
_CLOSES = {"'": "'", "‘": "’", "‚": "‘’"}
_AROUND = "".join(sorted(set("".join(_PAIRS) + "".join(_PAIRS.values()) + "'‘’‚")))
_START = re.compile(r"[\s,;:=(\[{'’‘]+")                           # where one may begin
_MD_LINK = re.compile(r"\]\(\s{0,3}(?:<([^<>\n]{1,1000})>|([^()\s<>]{1,1000}(?:\([^()\s]{0,200}\)[^()\s]{0,200}){0,5}))"
                      r"(?:\s{1,3}[\"'][^\n)]{0,300})?\s{0,3}\)")
_WIKI = re.compile(r"\[\[([^\[\]\n]{1,1000})\]\]")
_URL = re.compile(r"[A-Za-z][A-Za-z0-9+.\-]{0,20}\Z")
_SCHEME = re.compile(r"[A-Za-z][A-Za-z0-9+.\-]{1,20}:")
_ESCAPED = re.compile(r"\\([\\`*_{}\[\]()#+\-.!~>|])")
_ROOTED = re.compile(r"(?:^|(?<=[\s,;:=(\[{'’‘]))~?/(?=[^\s/])")     # a path from the top begins here
_WHOLE_ENDING = re.compile(r"[^/.]\.(?=[0-9]*[A-Za-z])[A-Za-z0-9]{1,20}\Z")


def _target(link):
    """The path a link names, or None: only a relative one and a `file:` one name a file."""
    link = link.strip()
    if link[:5].lower() == "file:":
        link = link[5:]
        if link.startswith("//"):
            host, slash, rest = link[2:].partition("/")
            if not slash or host.lower() not in ("", "localhost"):
                return None
            link = "/" + rest
    elif link.startswith("//") or _SCHEME.match(link):
        return None
    try:
        return unquote(re.split(r"[?#]", link, maxsplit=1)[0], errors="strict")
    except UnicodeDecodeError:
        return None


def _kept(name):
    """A name as it's stored, or None for what can't be one."""
    name = C.nfc(name).strip()
    if not name or len(name) > LONGEST or any(ord(c) < 32 or 0x7f <= ord(c) < 0xa0 or 0xd800 <= ord(c) < 0xe000
                                              for c in name):
        return None
    return name if _WHOLE_ENDING.search(name) else None


def _blank(text, found):
    """`text` with each of the stretches `found` [(start, end)] as a line break."""
    out, at = [], 0
    for s, e in found:
        if s >= at:
            out.append(text[at:s])
            at = e
    out.append(text[at:])
    return "\n".join(out)


def _no_urls(text, out):
    """`text` without its web addresses; a `file:` address goes to `out`."""
    spans, at = [], 0
    while True:
        i = text.find("://", at)
        if i < 0:
            return _blank(text, spans)
        m = _URL.search(text[max(0, i - 21):i])
        e = i + 3
        while e < len(text) and not text[e].isspace() and text[e] not in "<>\"`\x00":
            e += 1
        if m:
            s = i - len(m.group())
            if m.group().lower().endswith("file"):
                out(_target("file" + text[i:e].rstrip(".,;:!?)]}'’*")))
            spans.append((s, e))
        at = e


def _shown_by(text, low, at):
    """Where the words a Markdown link shows begin, their `[` included, or None: `at` is the `]` behind them."""
    depth = 0
    for i in range(at - 1, max(low, at - LONGEST) - 1, -1):
        if text[i] == "]":
            depth += 1
        elif text[i] == "[":
            if not depth:
                return i
            depth -= 1
    return None


def _between(part, hard, after):
    """What stands between two marks of a kind, or None: `part` ends with a name, `hard` are _HARD's places in it, and
    the text goes on with `after`. Lines may break in it, a paragraph doesn't."""
    if not after:
        return None
    k = len(hard) - 1
    while k > 0 and part[hard[k]] in "\n\x00" and part[hard[k - 1] + 1:hard[k]].strip():
        k -= 1
    if k >= 0 and after in _PAIRS.get(part[hard[k]], ""):
        return re.sub(r"\s*\n\s*", " ", part[hard[k] + 1:])
    tail = part[hard[-1] + 1:] if hard else part
    opens = list(_OPENS.finditer(tail)) if after in "'’‘" else ()
    return tail[opens[-1].end():] if opens and after in _CLOSES[opens[-1].group()] else None


def _from_top(tail):
    """(the path from the top that ends `tail`, or None; the running text it ends with). Such a path may hold spaces, so
    it goes on to the end, unless a word before has a known file's ending and no folder comes after."""
    from hayfind.readers import names
    top = None
    for top in _ROOTED.finditer(tail):
        pass
    if top is None:
        return None, tail
    path = tail[top.start():]
    last = path.rfind("/") + 1
    for w in reversed(list(re.finditer(r"\S+", path[last:]))[:-1]):
        if names.type_of(w.group().rstrip(".,;:!?)]}'’")):
            return None, path[last + w.end():]
    return path, tail


def names_in(kind, text, links=(), shown=()):
    """[(name, whole)] of the files a text of this kind (readers.files.KIND) mentions, each once, at most MOST.
    `links`: an HTML page's href values; `shown`: the words its links show, line by line, as they stand in the text.
    `whole`: the text shows where the name begins, else it's the end of running text."""
    out = {}

    def add(name, whole=True):
        name = _kept(name) if name else None
        if name is not None:
            out.setdefault((name, whole))
        return len(out) >= MOST

    def add_shown(words):
        words = " ".join(words.split()).strip(_AROUND + " ")
        if not _WHOLE_ENDING.search(words):
            return False
        word = words.split()[-1]
        return add(_target(words) if "://" in words else None if _junk(word, word.rpartition(".")[2]) else words)
    for link in links:
        if add(_target(link)):
            return list(out)
    if "\\" in text and kind in ("md", "txt"):
        text = _ESCAPED.sub(r"\1", text)
    if "[redacted: " in text:
        text = _REDACTED.sub("\x00", text)
    spans, at = [], 0
    for words in shown:
        i = text.find(words, at) if words and len(spans) < MOST and _ENDING.search(words) else -1
        if i >= 0:
            at = i + len(words)
            spans.append((i, at))
            if add_shown(words):
                return list(out)
    if spans:
        text = _blank(text, spans)
    if kind in ("md", "txt") and "[" in text:
        spans, at = [], 0
        for m in _MD_LINK.finditer(text):
            if "\x00" not in m.group() and add(_target(m.group(1) or m.group(2))):
                return list(out)
            begin = _shown_by(text, at, m.start())
            if begin is not None and add_shown(text[begin + 1:m.start()]):
                return list(out)
            at = m.end()
            spans.append((m.start() if begin is None else begin, at))
        text = _blank(text, spans)
        spans = []
        for m in _WIKI.finditer(text):
            spans.append(m.span())
            name = re.split(r"[|#^]", m.group(1), maxsplit=1)[0].strip()
            if name and "\x00" not in name and add(name if _WHOLE_ENDING.search(name) else name + ".md"):
                return list(out)
        text = _blank(text, spans)
    if "://" in text:
        text = _no_urls(text, add)
    for m in _ENDING.finditer(text):
        low = max(0, m.end() - 300)
        part = text[low:m.end()]
        hard = [x.start() for x in _HARD.finditer(part)]
        if not hard and low and "/" in part:             # perhaps a long path: no name alone has that many characters
            low = max(0, m.end() - LONGEST)
            part = text[low:m.end()]
            hard = [x.start() for x in _HARD.finditer(part)]
        tail = part[hard[-1] + 1:] if hard else part
        if not hard and low or hard and part[hard[-1]] == "\x00":          # cut off in a word: that word isn't whole
            first = re.search(r"\s", tail)
            if first is None or hard and _ROOTED.search(part[:hard[-1]]):      # or in a path that held a secret
                continue
            tail = tail[first.end():]
        words = tail.split()
        if not words or _junk(words[-1], m.group(1)):
            continue
        path, tail = _from_top(tail)
        name = path or _between(part, hard, text[m.end():m.end() + 1])
        if name is None:
            words = [w.start() for w in re.finditer(r"\S+", tail)]
            tail = tail[words[-min(WORDS, len(words))]:]
        if add(name or tail, name is not None):
            break
    return list(out)


def _junk(word, ending):
    """A last word that looks like a name with an ending and isn't one: `e.g`, a web or mail address."""
    from hayfind.readers import names
    stem = word[:-len(ending) - 1]
    if len(ending) == 1 and len(stem) < 2:
        return True
    return word[:4].lower() == "www." or "@" in stem.strip("@") and names.type_of(word) is None


def index_text(chunks):
    """A document's text out of the pieces the index holds: each without its `File: …` line, joined where they
    overlap. Where the join can't be found, the next piece goes on after its first word, which may be half a one."""
    out = []
    for text in chunks:
        body = text.partition("\n")[2]
        if out:
            head = body[:C.OVERLAP]
            if len(head) == C.OVERLAP and out[-1].endswith(head):
                body = body[C.OVERLAP:]
            else:
                body = "\n" + (re.split(r"\s", body, maxsplit=1) + [""])[1] if len(out[-1]) >= C.WINDOW // 2 \
                    else "\n" + body
        out.append(body)
    return "".join(out)

# ------------------------------------------------------------------ taken by a run, and stored


Taken = namedtuple("Taken", "doc_id mark kind text links names shown")


INDEXED, FAILED = "i", "x"


def mark(content_hash, how=""):
    """What says from which text a document's names were taken. INDEXED: from the index's text, because the file is only
    in iCloud; it is read once more when it's here again. FAILED: from none, because it couldn't be converted; once a
    converter has made its text, it is read once more (converted)."""
    return "%s%s:%s" % (VERSION, how, (content_hash or "")[:16])


def converted(db, doc_id):
    """The document's text was made by a converter, inside the caller's transaction."""
    if _there(db):
        db.execute("DELETE FROM mention_marks WHERE doc_id=? AND mark LIKE ?", (doc_id, "%" + FAILED + ":%"))


class Batch(list):
    """Taken ones to be scanned and stored together."""
    chars = 0

    def add(self, t):
        self.append(t)
        self.chars += len(t.text)

    def full(self):
        return len(self) >= BATCH_DOCS or self.chars >= BATCH_CHARS

    def clear(self):
        del self[:]
        self.chars = 0


class Taker(object):
    """The files reader's side of a run (ctx.mentions): whose names were taken before, and those of the file it is at."""

    def __init__(self, marks):
        self.marks, self.held = marks, []

    def wants(self, doc_id, kind, content_hash):
        """Whether the unchanged document has to be read for its names."""
        return kind in KINDS and self.marks.get(doc_id) not in (mark(content_hash), mark(content_hash, FAILED))

    def take(self, doc_id, kind, content_hash, text, links=(), shown=(), how=""):
        if kind in KINDS:
            links, m = [x for x in links if _target(x)], mark(content_hash, how)
            names = names_in(kind, text, links, shown)
            self.held.append(Taken(doc_id, m, kind, text, links, names, shown) if names else
                             Taken(doc_id, m, kind, "", (), names, ()))

    def give(self):
        """The reader hands them on right behind the file's own item."""
        out, self.held = self.held, []
        return out


def taker(db):
    from hayfind import schema
    return Taker(dict(schema.extra_rows(db, "mention_marks")))


def _clean(batch, staging):
    """[[(name, whole)]] of the batch's documents, without any the secret scan or the card rule finds something of:
    in the text it stands in, or in the name by itself (a link spells one otherwise). Raises redact.SecretScanError."""
    from hayfind import redact as X
    apart = "\n" * 9                                     # more than a rule spans from a keyword to its value
    items = []
    for i, t in enumerate(batch):
        if t.names:
            items.append((("t", i), t.text))
            items.append((("l", i), apart.join(t.links)))
            items.append((("n", i), apart.join("path: " + n for n, _whole in t.names) + "\n"))
    res = X.scan_and_redact(items, staging) if items else {}

    def read(key):
        text = res[key][0]
        return None if text is None else X.redact_cards(text)[0]
    out = []
    for i, t in enumerate(batch):
        if not t.names:
            out.append([])
            continue
        text, links, own = read(("t", i)), read(("l", i)), read(("n", i))
        if text is None or links is None or own is None:
            out.append([])
            continue
        still = set(names_in(t.kind, text, [x for x in links.split(apart) if "[redacted: " not in x], t.shown))
        lines = set(own.split("\n"))
        out.append([n for n in t.names if n in still and "path: " + n[0] in lines])
    return out


def store(db, batch, staging):
    """Writes the names of these documents in the place of those they had, and commits. How many names. A document the
    index doesn't hold (refused, or forgotten meanwhile) gets none."""
    names = _clean(batch, staging)
    db.execute("BEGIN IMMEDIATE")
    n = 0
    for t, found in zip(batch, names):
        if db.execute("SELECT 1 FROM documents WHERE doc_id=?", (t.doc_id,)).fetchone() is None:
            continue
        db.execute("DELETE FROM mentions WHERE doc_id=?", (t.doc_id,))
        db.executemany("INSERT OR IGNORE INTO mentions(doc_id, name, whole) VALUES (?, ?, ?)",
                       [(t.doc_id, name, int(whole)) for name, whole in found])
        db.execute("INSERT OR REPLACE INTO mention_marks(doc_id, mark) VALUES (?, ?)", (t.doc_id, t.mark))
        n += len(found)
    db.commit()
    return n


def from_index(db, kind_of, marks):
    """Yields a Taken for each document that is only in iCloud and whose names nobody took: out of the text the index
    holds. `kind_of(path)`: its kind."""
    for doc_id, path, h in db.execute("SELECT doc_id, path, content_hash FROM documents WHERE source='file' AND "
                                      "state='evicted'").fetchall():
        kind = kind_of(path or "")
        if kind not in KINDS or marks.get(doc_id) in (mark(h), mark(h, INDEXED)):
            continue
        text = index_text(t for (t,) in db.execute("SELECT text FROM chunks WHERE doc_id=? ORDER BY seq", (doc_id,)))
        yield Taken(doc_id, mark(h, INDEXED), kind, text, (), names_in(kind, text), ())

# ------------------------------------------------------------------ which file is meant


# The names that count: those taken from the text the index holds of the document now.
_VALID = "substr(k.mark, instr(k.mark, ':') + 1) = substr(d.content_hash, 1, 16)"


_FILE = "source='file' AND path IS NOT NULL AND instr(doc_id, '%s') = 0" % members.SEP      # not one in an archive
_BESIDE = "CASE WHEN instr(d.doc_id, '%s') = 0 THEN d.path ELSE d.doc_id END" % members.SEP


def _there(db):
    return db.execute("SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name IN ('mentions', 'mention_marks')"
                      ).fetchone()[0] == 2


def _ends(name, whole):
    """The names `name` may stand for, the longest first."""
    if whole:
        yield name
        return
    told = set()
    for i in [0] + [m.end() for m in _START.finditer(name)]:
        v = name[i:]
        if v not in told and _WHOLE_ENDING.search(v):
            told.add(v)
            yield v


def last_word(name):
    """The last word of a file's name, folded: a mention may only mean a file whose last word is its own."""
    return folded(_START.split(name.rpartition("/")[2])[-1])


def last_words(db):
    """The last words of all names any document mentions."""
    return {last_word(n) for (n,) in db.execute("SELECT DISTINCT name FROM mentions")} if _there(db) else set()


def basis(db):
    """What among() goes by, as bytes: every name that counts with the document it is from, every document's path, the
    two folders a short path starts at and where the profile's folders lead. Each row's fields are apart by a NUL, which
    none of them holds; the order is the index's own."""
    out = ["%s\0%s" % (C.FIRST_ROOT, C.HOME), C.meta_get(db, "leads")]
    out += db.execute("SELECT group_concat(path, char(0)) FROM documents WHERE " + _FILE).fetchone()
    if _there(db):
        out += db.execute("SELECT group_concat(%s || char(0) || m.name || char(0) || m.whole, char(0)) FROM "
                          "mentions m JOIN mention_marks k ON k.doc_id = m.doc_id JOIN documents d ON d.doc_id = "
                          "m.doc_id WHERE %s" % (_BESIDE, _VALID)).fetchone()
    return [(x or "").encode("utf-8", "surrogatepass") for x in out]


def _two(path):
    """The last two parts of a folded path: its folder and its name."""
    return "/".join(path.rsplit("/", 2)[-2:])


class _Paths(object):
    """Paths as documents.path spells them, out of what a document wrote. By their text alone."""

    def __init__(self, rules=None):
        self._rules = rules                              # file_links.rules(): they know the profile's folders' links
        first = C.nfc(str(C.FIRST_ROOT))
        self.first = "" if first == C.nfc(str(C.NO_ROOT)) else first

    def id(self, path):
        """An absolute path's."""
        if C.has_rows() or self._rules is not None and self._rules.led:
            self._rules = self._rules or C.rules(disk=False)
            try:
                return self._rules.id(path)
            except (OSError, ValueError, RecursionError):
                return path
        return path[len(self.first) + 1:] if self.first and path.startswith(self.first + "/") else path

    def whole(self, path):
        return path if path.startswith("/") or not self.first else self.first + "/" + path

    def of(self, name, beside):
        """(the one path `name` can be, the end a path may have instead or None). `beside`: the document's path."""
        if name.startswith("~/"):
            from hayfind import config
            name = C.nfc(config.expand(name))
        if name.startswith("/"):
            return self.id(os.path.normpath("/" + name.lstrip("/"))), None
        end = os.path.normpath(name)
        if beside is None:
            return None, None if end.startswith("../") else end
        exact = os.path.normpath(os.path.join(os.path.dirname(beside), name))
        if not end.startswith("../"):
            return exact, end
        if exact.startswith("../"):                      # out of the first folder
            exact = self.id(os.path.normpath(self.whole(exact))) if self.first else None
        elif exact.startswith("/"):                      # perhaps into it
            exact = self.id(exact)
        return exact, None


def _fits(path, exact, end):
    """1 when the folded whole path fits by its place, 2 when only by its end, else 0."""
    if exact is not None and path == exact:
        return 1
    return 2 if end is not None and (path == end or path.endswith("/" + end)) else 0


_held = (None, None)           # (the state of the index they are from, (hashes, places, refs)): one server's


def _files(db):
    """Where a file's name leads: three arrays, sorted together: the hash of each file's folded name, that of its name
    with its folder's, and the rowid of its document, or -1 less the name_id of its entry in the list. Kept until the
    index moves on; every row it leads to is read and compared again, so an old one never names a file that went."""
    global _held
    from hayfind.readers import names
    state = (tuple(r[2] for r in db.execute("PRAGMA database_list")), os.getpid(),
             db.execute("PRAGMA schema_version").fetchone(), C.meta_get(db, "index_gen"),
             db.execute("SELECT COUNT(*), MAX(rowid) FROM documents").fetchone(),
             db.execute("SELECT MAX(rowid) FROM runs").fetchone(),
             names.stamp(db))
    kept = _held
    if kept[0] == state:
        return kept[1]
    whole, rows = _Paths().whole, []
    for i, p in db.execute("SELECT rowid, path FROM documents WHERE " + _FILE):
        p = folded(whole(p))
        rows.append((hash(p.rpartition("/")[2]), hash(_two(p)), i))
    for i, folder, n in names.every(db):
        p = folded(whole(os.path.join(folder, n)))
        rows.append((hash(p.rpartition("/")[2]), hash(_two(p)), -1 - i))
    rows.sort()
    got = tuple(array("q", [r[k] for r in rows]) for k in range(3))
    _held = (state, got)
    return got


File = namedtuple("File", "path doc_id name")            # doc_id of a document, else `name`: readers.names.Name


class Lookup(object):
    """Which file a name means: one file or none, out of the index and the list of names, as a search may show them now.
    Nothing says why there is none."""

    def __init__(self, db, profile=None):
        from hayfind import file_links as FL
        from hayfind import sources as S
        self.db, self.paths = db, _Paths(FL.rules(db))
        self.on = S.is_builtin("file") and "file" not in S.off_sources(profile)
        self._hashes, self._places, self._refs = _files(db) if self.on else ((), (), ())
        self._told, self._forgotten = {}, None

    def _read(self, ref):
        """(File, its whole folded path) of what a reference leads to now, or None."""
        from hayfind.readers import names
        if ref >= 0:
            r = self.db.execute("SELECT doc_id, path FROM documents WHERE rowid=? AND source='file'",
                                (ref,)).fetchone()
            return (File(r[1], r[0], None), folded(self.paths.whole(r[1]))) if r is not None and r[1] else None
        self._forgotten = self._forgotten or names._Forgotten(self.db)
        n = names.shown(self.db, -1 - ref, self._forgotten)
        return None if n is None else (File(n.path, None, n), folded(self.paths.whole(os.path.join(n.where, n.name))))

    def _fit(self, exact, end):
        """[File] that fit, two at most, for two are none already: the one at the place `exact`, else those whose path
        ends in `end`. Each is looked for once by one Lookup."""
        for told, whole in ((exact, True), (end, False)):
            if told is None:
                continue
            if (told, whole) not in self._told:
                self._told[(told, whole)] = self._find(told, whole)
            if self._told[(told, whole)]:
                return self._told[(told, whole)]
        return []

    def _find(self, told, whole, most=2):
        """[File] whose folded path is `told`, or ends so when it isn't `whole`: `most` at most. Where MANY read rows don't
        tell, [None, None]: that counts as two, so there is no guess, and no answer takes long."""
        h, out = hash(told.rpartition("/")[2]), []
        low, high = bisect.bisect_left(self._hashes, h), bisect.bisect_right(self._hashes, h)
        if "/" in told:
            t = hash(_two(told))
            low, high = [f(self._places, t, low, high) for f in (bisect.bisect_left, bisect.bisect_right)]
        for i in range(low, high):
            if i - low >= MANY:
                return [None, None]
            got = self._read(self._refs[i])
            if got is not None and (got[1] == told if whole else _fits(got[1], None, told)):
                out.append(got[0])
                if len(out) == most:
                    break
        return out

    def called(self, name, most):
        """[File] of this name alone, `most` at most, and [None, None] as _find has it."""
        return self._find(folded(C.nfc(name)), False, most) if self.on else []

    def one(self, name, beside=None, whole=True, by_end=True):
        """The File `name` means, or None. `beside`: the path of the document that has the name, whose folder counts
        first. `whole` False: `name` is the end of running text. `by_end` False: only a file at exactly this path."""
        if not self.on or not isinstance(name, str) or "\0" in name:
            return None
        for v in _ends(C.nfc(name), whole):
            exact, end = self.paths.of(v, beside)
            if not by_end:
                exact, end = exact or end, None
            exact = folded(self.paths.whole(exact)) if exact is not None else None
            end = folded(end) if end is not None else None
            if not (exact or end or "").rpartition("/")[2]:
                continue
            fit = self._fit(exact, end)
            if fit:
                return fit[0] if len(fit) == 1 else None
        return None

    def place(self, f):
        """{"path", "where", "link", "mac_link"} of a File. One whose name or folder held a secret has its cleaned name
        alone."""
        from hayfind import file_links as FL
        if f.path is None:
            return {"path": os.path.join(f.name.where, f.name.name), "where": None, "link": None, "mac_link": None}
        state = self.db.execute("SELECT state FROM documents WHERE doc_id=?", (f.doc_id,)).fetchone()
        got = FL.fields(self.db, f.doc_id or "file:" + f.path, "file", f.path, state[0] if state else "live")
        if f.name is not None and got["mac_link"]:
            got["mac_link"] = FL.named_on_mac(f.name, self.paths.whole(f.path))
        return {"path": f.path, "where": got["where"], "link": got["link"], "mac_link": got["mac_link"]}


def of(db, doc_id, source, path, most=SHOWN, profile=None):
    """[{"path", "where", "link", "mac_link"}] of the files a document mentions, each once, in its order, at most
    `most`. None that the rules in force now keep hayfind out of."""
    if source != "file" or not path or not _there(db):
        return []
    rows = db.execute("SELECT m.name, m.whole FROM mentions m JOIN mention_marks k ON k.doc_id = m.doc_id JOIN "
                      "documents d ON d.doc_id = m.doc_id WHERE m.doc_id=? AND %s ORDER BY m.rowid" % _VALID,
                      (doc_id,)).fetchall()
    if not rows:
        return []
    try:
        from hayfind import asked_link
        look = Lookup(db, profile)
    except (ImportError, sqlite3.Error):                 # no guard, no rules: the search still answers
        return []
    out, told, may, path = [], {folded(path)}, None, members.beside(doc_id, path)
    for name, whole in rows:
        f = look.one(name, path, bool(whole))
        if f is None or f.doc_id == doc_id:
            continue
        may = may or asked_link._May(db, (), look.paths.whole, look._forgotten)
        if not may.ends(f):
            continue
        got = look.place(f)
        if folded(got["path"]) not in told:
            told.add(folded(got["path"]))
            out.append(got)
            if len(out) >= most:
                break
    return out


def among(db, paths):
    """Those of `paths` (entries of the list of names, or files for it, as documents.path spells them) that some
    document mentions: what the list holds while finding files by name is off. Of two that fit one name both count, or
    nothing would tell that there are two."""
    paths = [p for p in paths if os.path.splitext(p)[1]]
    if not paths or not _there(db):
        return set()
    from hayfind import file_links as FL
    where, by, two, full, ends = _Paths(FL.rules(db)), {}, {}, {}, set()

    def put(p, told):
        f = folded(where.whole(p))
        by.setdefault(f.rpartition("/")[2], set()).add(told)
        two.setdefault(_two(f), []).append((f, told))
        full.setdefault(f, set()).add(told)
        return f
    for p in paths:
        ends.add(os.path.splitext(put(p, p))[1])
    asked = " OR ".join("m.name LIKE ?" for _e in ends) if len(ends) <= 10 and all(e.isascii() for e in ends) else "1"
    rows = db.execute("SELECT d.path, m.name, m.whole, d.doc_id "
                      "FROM mentions m JOIN mention_marks k ON k.doc_id = m.doc_id JOIN "
                      "documents d ON d.doc_id = m.doc_id WHERE %s AND (%s)" % (_VALID, asked),
                      ["%" + e for e in sorted(ends)] if asked != "1" else []).fetchall()
    rows = [r for r in rows if os.path.splitext(folded(r[1]))[1] in ends]
    if not rows:
        return set()
    for (p,) in db.execute("SELECT path FROM documents WHERE " + _FILE):
        if os.path.splitext(p)[1].lower() in ends:       # a document that fits a longer name counts first
            put(p, None)
    out, told = set(), {}

    def fit(exact, end):
        if exact in full:
            out.update(full[exact])
            return full[exact]
        if end is None:
            return ()
        if end not in told:                              # the same for every document that writes it
            told[end] = by.get(end, ()) if "/" not in end else {
                p for f, p in two.get(_two(end), ()) if _fits(f, None, end)}
            out.update(told[end])
        return told[end]
    for beside, name, whole, doc_id in rows:
        beside = members.beside(doc_id, beside)
        for v in _ends(name, bool(whole)):
            if folded(v.rpartition("/")[2]) not in by:
                continue
            exact, end = where.of(v, beside)
            got = fit(folded(where.whole(exact)) if exact is not None else None,
                      folded(end) if end is not None else None)
            if got:
                break
    out.discard(None)
    return out

# ------------------------------------------------------------------ what a front end writes


MORE = "mentions: %s%d more file%s"


def checked(r):
    """[{"path", "where", "link", "mac_link"}] of a result or document as a front end may use them: none from an older
    server, and no link that isn't one of hayfind's own."""
    from hayfind import file_links as FL
    out = []
    got = r.get("mentions")
    for m in got if isinstance(got, list) else ():
        if isinstance(m, dict) and isinstance(m.get("path"), str) and m["path"]:
            f = FL.checked(m)
            out.append({"path": m["path"], "where": f["where"], "link": f["link"], "mac_link": f["mac_link"]})
    return out


def lines(r, link=True, pass_on=True, room=None, device="both"):
    """The lines for the files a result or document mentions (MCP-6): the name, its place, and below it its links. With
    `room`, only as many files as fit so many characters, at least one, and then a line that says how many are left."""
    from hayfind import file_links as FL
    files, out, used = checked(r), [], 0
    if room is not None:
        room -= len(MORE % ("at least ", len(files), "s")) + 1
    for i, m in enumerate(files):
        got = ["mentions: " + FL.name(os.path.basename(m["path"])) + (", in " + m["where"] if m["where"] else "")]
        if link:
            got += FL.link_lines(m, "  ", pass_on, device)
        used += sum(len(x) + 1 for x in got)
        if room is not None and out and used > room:
            left = len(files) - i
            out.append(MORE % ("at least " if len(files) in (SHOWN, SHOWN_WHOLE) else "", left, "s" * (left > 1)))
            break
        out += got
    return out
