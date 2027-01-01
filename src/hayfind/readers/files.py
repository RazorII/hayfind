"""files.py: the files reader, for the folders the profile names under roots.

In: .md .markdown .txt .html .htm .docx .doc .rtf .odt .pdf .eml in the folders hayfind.locations says are read
(the profile's `locations`, or `roots` and exclude.paths in one from before 0.1.7), walked with guard.walk_files
from each of its starts(). Out: every other extension, text files over 2 MB, and OWNED_BY_ROWS (files a rows reader
indexes row by row instead). The converters are found with common.tool (the profile's tools.<name>, else PATH).
A document's name is the rules' answer too: file:<path relative to the first naming folder> or file:<absolute path>,
so no two folders give one id. A folder that can't be listed, is evicted or is excluded is recorded in its documents'
own form, so it never protects or removes others; only the first naming folder's folders carry folder tags.
The probe reads under every folder a walk starts at: one that is missing, that macOS denies or that the guard refuses
is passed over (its documents are kept) while the others are read; the whole source is refused only when none can be
read (rows_found() has each one's state). A folder whose drive was taken away keeps its documents (_Drives).

Conversion:
  md, txt         UTF-8 (errors replaced); heading_chunks then windows (corpus.py's file_chunks)
  html            a stdlib HTMLParser extractor that drops script and style (no network), stopped after
                  markup.HTML_SECONDS: a page past it is a failed conversion
  docx doc rtf odt  /usr/bin/textutil -convert txt -stdout, on a copy in staging/tmp (60 s), once the sniff
                  (sniff.py) knows its content
  pdf             a copy in staging/tmp (size-checked), then pdftotext and pdfinfo on the copy (120 s);
                  under 40 characters of text → a header-only chunk, counted pdf_no_text
  eml             email.parser with policy.default: From/To/Date/Subject lead lines, then the text/plain
                  body (HTML through the extractor as the fallback); attachments are never read; an HTML body
                  past markup.HTML_SECONDS is left out, the lead lines kept, and counted and logged as a failed conversion

  rtfd, and pages, numbers, key as a folder    one document each (Package): of an .rtfd its TXT.rtf, as a Word file; of
                  the others a copy of the folder. No file in it is a document of its own

Both run behind runner.py's wall and watch, and see nothing but the staged copy, which is deleted at once.
A file whose converter fails (an encrypted PDF, one that takes too much memory) is stored as a header-only document,
counted in errors and logged, so it stays findable by name and isn't re-converted every hour; `collect --all`
retries it, as does any change to the file. One whose converter ran out of time, or can't be used now, isn't marked: what
is indexed of it stays, and the next run reads it.
Incremental key "<mtime_ns>:<size>", a package's "p:" and a hash of those of every file in it;
when only the key changed and the bytes hash the same, the reader yields a KeyOnly and nothing is converted or
re-chunked.

stdlib only; runs on /usr/bin/python3 3.9. Opens files only through guard.
"""
from __future__ import annotations

import collections
import contextlib
import dataclasses
import email.policy  # noqa: F401  (files.email, for whoever takes it from here)
import errno
import fnmatch
import functools
import hashlib
import itertools
import json
import os
import re
import resource
import shutil
import sqlite3
import stat
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

from hayfind import common as C
from hayfind import cuts
from hayfind import guard as G
from hayfind import locations as L
from hayfind import members as MB
from hayfind import statefolder as SF
from hayfind import denylist
from hayfind.readers import charset
from hayfind.readers import formats as F
from hayfind.readers import in_archive
from hayfind.readers import kinds as K
from hayfind.readers import runner as RUN
from hayfind.readers import sniff

EXTS = {".md", ".markdown", ".txt", ".html", ".htm", ".docx", ".doc", ".rtf", ".odt", ".pdf", ".eml"}
# Folder names never entered, wherever they sit: tool and app folders that are never documents, plus the
# profile's exclude.dir_names.
BUILTIN_SKIP_DIRS = frozenset({".git", ".claude", ".obsidian", ".Trash", "node_modules", "__pycache__", "venv",
                               ".venv"})
SKIP_DIRS = set(BUILTIN_SKIP_DIRS) | set(C.SETTINGS.get("exclude.dir_names") or ())

RTFD = ".rtfd"             # a folder: its text is in the file TXT.rtf, and what is attached lies beside it
KIND = {".md": "md", ".markdown": "md", ".txt": "txt", ".html": "html", ".htm": "html", ".eml": "eml",
        ".pdf": "pdf", ".docx": "office", ".doc": "office", ".rtf": "office", ".odt": "office",
        RTFD: "office"}
MAX_TEXT_BYTES = 2_000_000          # md, txt, html (corpus.py's cap)
MAX_EML_BYTES = 25_000_000          # an email's attachments are skipped, so a big .eml is still mostly read
MAX_BINARY_BYTES = 300_000_000      # pdf and office files: copied to staging first
MAX_INSIDE = 20_000                 # files in one package
MAX_CHARS = 2_000_000               # extracted text is capped here
MIN_PDF_TEXT = 40
TEXTUTIL = C.tool("textutil")         # each: the profile's tools.<name>, else found on PATH (common.tool)
PDFTOTEXT = C.tool("pdftotext")
PDFINFO = C.tool("pdfinfo")

# ------------------------------------------------------------------ what a scan yields besides Doc and Seen

from hayfind.records import KeyOnly  # noqa: E402,F401  (the shared type: the collector updates key and dates)

# ------------------------------------------------------------------ claims: files another reader takes

def claimed(rel):
    """True when another installed reader claims the file (its spec's claims: a reader that reads a file's
    rows as documents of their own takes that file), so it is never read here as a whole file."""
    from hayfind import sources
    return sources.claimed(rel, besides=(READER.name,))

# ------------------------------------------------------------------ conversion

# The kinds whose text a reader's process makes as it stands, with no places in it (runner.text).
WALLED = {"eml": "mail", "html": "page", "emlx": "saved", "webarchive": "saved"}
MAILS = ("eml", "emlx")


def walled_text(kind, copy):
    """What a mail's or a page's reader makes of a staged copy, as a child.Text. NotRead for one that can't be read
    or, of a kind in kinds.py, holds something else than its ending says."""
    new = F.by_name(kind)
    why = new and RUN.sniff.takes(new, copy)
    if why:
        raise RUN.NotRead("not read: %s" % why, why)
    return RUN.text(WALLED[kind], copy)


def _tmp_dir(ctx):
    d = Path(ctx.staging) / "tmp"
    d.mkdir(mode=0o700, parents=True, exist_ok=True)
    return d


def stage_copy(path, ctx, ext, rules=None):
    """Copy a file through guard into staging/tmp (0600), hashing it on the way; the copy's size must
    equal what was read. Returns (copy path, sha256). The caller deletes the copy."""
    fd, dst = tempfile.mkstemp(suffix=ext, dir=str(_tmp_dir(ctx)))
    h, n = hashlib.sha256(), 0
    try:
        with G.safe_open(path, "rb", rules) as src, os.fdopen(fd, "wb") as out:
            while True:
                b = src.read(1 << 20)
                if not b:
                    break
                h.update(b)
                out.write(b)
                n += len(b)
        if os.path.getsize(dst) != n:
            raise OSError("the staged copy is %d bytes, read %d" % (os.path.getsize(dst), n))
    except BaseException:
        _unlink(dst)
        raise
    return dst, h.hexdigest()


def _stage(p, st, ctx, ext, rules=None):
    """stage_copy() of a file or a package. Of an .rtfd only its text is copied, of any other package every file, under
    the names they have in it; the hash is then one over all their names and hashes."""
    if not isinstance(st, Package):
        return stage_copy(p, ctx, ext, rules)
    if ext == RTFD:                                      # one whose text isn't read was told apart before (read_doc)
        return stage_copy(st.text, ctx, ".rtf", rules)
    dst, h = tempfile.mkdtemp(suffix=ext, dir=str(_tmp_dir(ctx))), hashlib.sha256()
    try:
        for name, path in st.files:
            to = os.path.join(dst, name)
            os.makedirs(os.path.dirname(to), mode=0o700, exist_ok=True)
            copy, one = stage_copy(path, ctx, "", rules)
            os.rename(copy, to)
            h.update(("%d:%s%s" % (len(name), name, one)).encode("utf-8", "surrogatepass"))
        if st.locked:                                    # an empty one says the same
            os.close(os.open(os.path.join(dst, K.LOCK), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600))
            h.update(b"locked")
    except BaseException:
        _unlink(dst)
        raise
    return dst, h.hexdigest()


def _unlink(p):
    try:
        os.unlink(p)
    except OSError:
        if os.path.isdir(p) and not os.path.islink(p):
            shutil.rmtree(p, ignore_errors=True)


# ------------------------------------------------------------------ packages

def is_package(name):
    """Whether a folder of this name can be one document of this reader: an .rtfd, and a file of Pages, Numbers or Keynote
    in its folder form while that kind can be read. Whether it is one, holds_text() says."""
    name = os.path.basename(name)
    kind = F.kind_of(name)
    return (_ending(name) == RTFD or kind is not None and K.PACKAGE in kind.container) and not name.startswith("~$")


_OF_IWORK, HEAD = b"//developer.apple.com/namespaces/", 8192        # in the first tag of Apple's own index.xml
_IWORK = frozenset(n + z for n in ("index.xml", "index.apxl") for z in ("", ".gz")) | {"index.zip"}


def _holds_it(ext, name):
    """Whether the file `name`, as Package.files has it, holds the text of a package with this ending."""
    name = G.folded(name)
    return name == "txt.rtf" if ext == RTFD else name in _IWORK or name.startswith("index/") and name.endswith(".iwa")


def _says_iwork(path, rules):
    """Whether an index.xml is one that Pages, Numbers or Keynote wrote: any website may have a file of that name. One that
    isn't read (left out, only in iCloud by now, no permission) counts, since nothing tells that it's another's."""
    try:
        with G.safe_open(path, "rb", rules) as f:
            return _OF_IWORK in f.read(HEAD)
    except (G.Evicted, G.Refused, PermissionError):
        return True


def holds_text(path, rules, look=True):
    """Whether the folder `path`, which is_package() names, is a package: it holds the file its text is in, on this Mac or
    in iCloud. Any other is a folder that only has such a name, with files of its own in it. Raises OSError when it
    can't be listed, or an index.xml in it can't be looked into. With `look` False no file is opened: a folder with an
    index.xml counts as one."""
    ext = _ending(path)
    with os.scandir(path) as it:
        entries = [e for e in it if not e.name.startswith(".") and not e.is_symlink()]
    marks = [e for e in entries if _holds_it(ext, e.name) and e.is_file(follow_symlinks=False)]
    plain = [e for e in marks if G.folded(e.name) == "index.xml"]
    if len(marks) > len(plain) or plain and not look or any(
            C.is_dataless(e.stat(follow_symlinks=False)) or _says_iwork(e.path, rules) for e in plain):
        return True
    for e in entries:                                    # a Pages file of before: Index.zip, unpacked
        if ext != RTFD and G.folded(e.name) == "index" and e.is_dir(follow_symlinks=False):
            if C.is_dataless(e.stat(follow_symlinks=False)):
                return True                              # it can't be told: nothing in it is taken for gone
            if any(_holds_it(ext, "index/" + n) for n in os.listdir(e.path)):
                return True
    return False


def _whole(path, rules):
    """Whether the folder `path` is handed over as one document (guard.walk_files): a package, and one of such a name that
    is only in iCloud, of which nothing more can be told. Raises OSError when the disk doesn't say."""
    st = os.lstat(path)
    return stat.S_ISDIR(st.st_mode) and (C.is_dataless(st) or holds_text(path, rules))


class Package(object):
    """What a stat says of a file, said of a package: its size is what is read of it, its time the newest one in it,
    and its key (`_key`) goes by the name, the size and the time of every file in it, since a word changed in place
    leaves the folder's own time alone. It is only in iCloud when any part of it is. Names that begin with a dot, and links,
    are no part of it (that K.LOCK is there is noted, never what it holds), nor is what `rules` don't read (a left-out
    pattern, a credential file): it's in no copy, and not in the key. One with more than MAX_INSIDE files and folders in
    it, read or not, is too big (`full`), and no more of it is looked at. Raises OSError when a folder in it can't be
    listed, the disk doesn't say whether a file in it is read, or nothing in it holds its text (any more).

    files   [(name below the package, path)]
    text    the path of the file its text is in, None when that one isn't read
    locked  whether it is one of Pages, Numbers or Keynote with a password"""

    def __init__(self, p, st, rules):
        self.st_mode, self.st_ino, self.st_birthtime = st.st_mode, st.st_ino, getattr(st, "st_birthtime", st.st_mtime)
        self.st_mtime, self.st_mtime_ns, self.st_size = st.st_mtime, st.st_mtime_ns, 0
        self.st_flags, self.files, self.text, self.full = C.SF_DATALESS if C.is_dataless(st) else 0, [], None, False
        self.locked = False
        h, ext, held, there, n = hashlib.sha256(), _ending(p), [], C.is_dataless(st), 0
        todo = [] if there else [(p, "", rules.place(p))]
        while todo and not self.full:
            d, below, folder = todo.pop()
            with os.scandir(d) as it:
                for e in it:
                    if e.name.startswith(".") or e.is_symlink():
                        self.locked = self.locked or (ext != RTFD and not below and G.folded(e.name) == K.LOCK
                                                      and e.is_file(follow_symlinks=False))
                        continue
                    n += 1
                    if n > MAX_INSIDE:
                        self.full = True
                        break
                    x, name = e.stat(follow_symlinks=False), below + e.name
                    is_dir = stat.S_ISDIR(x.st_mode)
                    there = there or _holds_it(ext, name) or is_dir and C.is_dataless(x)
                    pl = rules.child(folder, e.name, x)
                    a = rules.read(pl, is_dir=is_dir)
                    if not a.known:
                        raise OSError(errno.EAGAIN, a.reason or "not known", e.path)
                    if not a.yes:
                        continue
                    if C.is_dataless(x):
                        self.st_flags |= C.SF_DATALESS
                    if is_dir:
                        if not C.is_dataless(x):
                            todo.append((e.path, name + "/", pl))
                    elif stat.S_ISREG(x.st_mode):
                        held.append((name, e.path, x))
        if not there and not self.full:
            raise FileNotFoundError(errno.ENOENT, "nothing holds its text", p)
        for name, path, x in sorted(held, key=lambda f: f[0]):
            h.update(("%d:%s%d:%d;" % (len(name), name, x.st_mtime_ns, x.st_size)).encode("utf-8", "surrogatepass"))
            self.files.append((name, path))
            if x.st_mtime_ns > self.st_mtime_ns:
                self.st_mtime, self.st_mtime_ns = x.st_mtime, x.st_mtime_ns
            if _holds_it(ext, name):
                self.text = self.text or path
            if ext != RTFD or self.text == path:
                self.st_size += x.st_size
        if self.locked:
            h.update(b"locked")
        if self.full:
            self.st_size = MAX_BINARY_BYTES + 1
        self.key = "p:" + h.hexdigest()[:32]


def _key(st):
    """What tells a changed file: its time and its size, or a package's own key."""
    return st.key if isinstance(st, Package) else "%d:%d" % (st.st_mtime_ns, st.st_size)


def package_of(rules, pl):
    """The path of the package that the Place `pl` is or lies in, as the walk comes to it: the outermost one below the
    top of the indexed folder closest above it. None without one. Raises OSError when the disk doesn't say."""
    if not any(is_package(n) for n in pl.stored.split("/")):
        return None
    tops = [t for t in (rules.place(s.real) for s in _starts(rules)) if rules._holds(t, pl)]
    if not tops:
        return None
    top = max(tops, key=lambda t: len(t.stored))
    at = top.stored
    for name in rules._rest(pl, top).split("/"):
        at = os.path.join(at, name)
        if is_package(name) and os.path.lexists(at) and _whole(at, rules):
            return at
    return None


_FOLDERS = tuple(e for e, k in K.KINDS.items() if K.PACKAGE in k.container) + (RTFD,)
_IN_FOLDER = re.compile("(?:%s)/" % "|".join(map(re.escape, _FOLDERS)), re.I)


def _held_inside(known):
    """{a folder with a package's name, that folded: [the documents the index has of files in it]}. An older hayfind read
    each by itself, and so does this one while the folder is no package."""
    out = {}
    for d in known:
        if _IN_FOLDER.search(d) and not MB.is_member(d):
            up = os.path.dirname(d[len("file:"):])
            while up not in ("", "/"):
                if is_package(up):
                    out.setdefault(G.folded(up), []).append(d)
                up = os.path.dirname(up)
    return out


def _run(tool, cmd, copy, timeout, bare=True):
    """What one of the three programs prints for a staged copy (runner.convert)."""
    return RUN.convert(tool, cmd, copy, timeout, bare).decode("utf-8", "replace")


def commands(copy, find=None):
    """The three programs' command lines for a staged copy; `find(name)`: where else each is (doctor)."""
    text, pdf, info = map(find, ("textutil", "pdftotext", "pdfinfo")) if find else (TEXTUTIL, PDFTOTEXT, PDFINFO)
    return {"textutil": [text, "-convert", "txt", "-stdout", "-noload", copy],
            "pdftotext": [pdf, "-enc", "UTF-8", copy, "-"], "pdfinfo": [info, "-enc", "UTF-8", copy]}


def office_text(copy):
    """textutil's text of a staged office file. The sniff looks first, at the content: a web archive, a locked file
    and what textutil doesn't know are refused, and a page or a text under a Word ending is read behind the wall only."""
    content, why = sniff.word(copy)
    if why:
        raise RUN.NotRead("not read as a Word file: %s, %s" % (content, why), why)
    return _run("textutil", commands(copy)["textutil"], copy, 60,
                content not in (sniff.HTML, sniff.XML, sniff.TEXT))


# The versions of hayfind's own rules, whole numbers in the producers: raise one when its rules give another text, and
# every document of the kind is read again once (derived.py).
PDF_RULES = "2"          # common.pdf_clean; 2: the pages (_pages), the text is 1's
EML_RULES = "1"          # markup.eml_text, with decode.decode_text


def pdf_text(copy):
    """(text, info) from a staged PDF: pdftotext's text and pdfinfo's Title/Subject/Keywords, each through
    common.pdf_clean, and "paged" when pdfinfo counts as many pages as the text has breaks: only then is a page sure,
    so a PDF whose pages nobody counted has none, and its text is read all the same. No text for a PDF with
    under MIN_PDF_TEXT characters, counted before the cleaning, which can make a text shorter."""
    text = _run("pdftotext", commands(copy)["pdftotext"], copy, 120)
    breaks = text.count("\f")                            # one ends every page, unless a page's own text holds one
    text = C.pdf_clean(cuts.text(text, MAX_CHARS)) if len(text.strip()) >= MIN_PDF_TEXT else ""
    info, counted = {}, set()
    try:
        for line in _run("pdfinfo", commands(copy)["pdfinfo"], copy, 120).split("\n"):
            k, sep, v = line.partition(":")
            if k == "Pages":
                counted.add(v.strip())
            if sep and k in ("Title", "Subject", "Keywords") and v.strip():
                info[k] = " ".join(C.pdf_clean(cuts.text(v, MAX_CHARS)).split())
    except RUN.NotLooked:                                # nothing is known about its title: not this time
        raise
    except OSError as e:                                 # the text alone is still worth indexing
        C.log_event("pdfinfo-failed", error=str(e)[:200])
    if counted == {str(breaks)}:                         # a title with a line "Pages:" in it makes two of them
        info["paged"] = True
    return text, info


def producer(kind, ctx=None):
    """The producer of the text this reader makes for a kind, as a text record names one (docs/contracts.md 1.1):
    "pdf" is pdftotext, with pdfinfo's metadata lines and common.pdf_clean's rules as engines; "office" is textutil;
    "eml" is hayfind itself, with no version of its own but its rules' (EML_RULES).
    Each tool's version is read once per run (ctx.staging names the run; no ctx: on every call), never per file:
    pdftotext and pdfinfo print theirs for -v, and textutil, which prints none, has the system's
    (derived.system_version). A read that names no version is tried again, up to three times a run
    (derived.once_per_run). A kind with a reader module: formats.producer(). None for any other, and None while any of
    the kind's versions can't be read: a producer the run can't name isn't recorded, so one failed read never looks like
    a new version (check() reads the same way)."""
    from hayfind import derived as D
    run = str(ctx.staging) if ctx is not None and getattr(ctx, "staging", None) else None
    if kind == "pdf":
        p = {"tool": "pdftotext", "route": "layer", "packs": [],
             "tool_version": D.once_per_run(run, ("pdftotext", PDFTOTEXT), lambda: D.tool_version(PDFTOTEXT)),
             "engines": {"pdfinfo": D.once_per_run(run, ("pdfinfo", PDFINFO), lambda: D.tool_version(PDFINFO)),
                         "pdf_rules": PDF_RULES}}
    elif kind == "office":
        p = {"tool": "textutil", "route": "layer", "packs": [], "engines": {},
             "tool_version": D.once_per_run(run, ("textutil", TEXTUTIL), D.system_version)}
    elif kind == "eml":
        return {"tool": D.OWN_TOOL, "tool_version": None, "route": "layer", "packs": [],
                "engines": {"eml_rules": EML_RULES}}
    else:
        p = F.producer(kind)
        if p is not None and kind == "emlx":             # the mail in it is read as one in an .eml file is
            p["engines"]["eml_rules"] = EML_RULES
        return p
    if p["tool_version"] is None or any(v is None for v in p["engines"].values()):
        return None
    return p


def current_producers():
    """{kind: producer} for the converters installed now whose versions can be read, for mail and for the kinds that are
    on: what the next conversion of each kind would record (the re-derive gate's check reads it to see a new version
    before any file changes). An archive isn't one: its key says by which version it was listed (in_archive.rules_mark)."""
    out = {}
    F.fresh()
    RUN.begin()                                          # a re-derive run starts here, too (derived._installed)
    for kind in ["pdf", "office", "eml"] + sorted({k.kind for k in F.on().values()} - {K.ARCHIVE}):
        p = producer(kind)
        if p is not None:
            out[kind] = p
    return out


# ------------------------------------------------------------------ chunks and docs

def _one_line(s, cap=200):
    return cuts.text(" ".join((s or "").split()), cap)


def chunks_for(rel, kind, text, sub, date, pieces=None, about=0):
    """ChunkIns: md and txt split on headings then windows; everything else windows under one header. `pieces`
    (formats.Piece) are cut already: chunk n holds piece n, and is where it is. The pages of a PDF's are counted after
    its first `about` characters, the lines read_doc puts before its text; not at all when that is None."""
    out, places = [], []
    if kind in ("md", "txt"):
        for section, body in C.heading_chunks(text):
            header = "File: %s" % rel + (" › %s" % section if section else "")
            for piece in C.windows(body):
                out.append(header + "\n" + piece)
    else:
        header = "File: %s" % rel + (" › %s" % sub if sub else "")
        body = text.strip()
        cut = [x.text for x in pieces] if pieces is not None else C.windows(body) if body else []
        if pieces is not None:
            places = [F.stored(x.place) for x in pieces]
        elif kind == "pdf" and about is not None:
            places = _pages(text, cut, about)
        out = [header + "\n" + p for p in cut] or [header]
    return [C.ChunkIn(i, t, date, place=p) for i, (t, p) in enumerate(itertools.zip_longest(out, places))]


def _pages(text, cut, about=0):
    """The page each of `cut` begins and ends on: C.windows of a PDF's text, stripped. pdftotext ends every page with a
    form feed, so a page's number is the breaks before it and one: the file's own count, whatever is printed on it. The
    breaks before the first word are empty pages. One at either end of a piece isn't a page of it. The first `about`
    characters are on no page, and neither is a piece of nothing else; nor one after the first that begins among them,
    since its text doesn't show where they end (places.on_page)."""
    start = len(text) - len(text.lstrip())                 # where the first piece begins
    page, at, out = 1, 0, []                               # the page of the character `at`
    for n, w in enumerate(cut):
        begin = start + n * (C.WINDOW - C.OVERLAP)
        end = begin + len(w)
        own = text[max(begin, about):end]
        if not own.strip() or 0 < n and begin < about:
            out.append(None)
            continue
        first = end - len(own.lstrip())                    # the piece's first word on a page
        page, at = page + text.count("\f", at, first), first
        out.append(C.Place("page", page, page + own.strip().count("\f")))
    return out


def heading_gaps(text):
    """[(seq, block)]: each block of text that C.heading_chunks drops (under 40 characters: a heading right before
    another, say), stripped as it strips a block, with the seq of the chunk it comes before when every block it keeps
    is cut into C.windows, as chunks_for and the pages reader cut them (the number of chunks, after the last). A Doc
    carries them as gaps: the secret scan reads them between the chunks around them, so a rule's words in such a
    heading are read with its match under it; they are never stored or embedded."""
    out, seq = [], 0
    for b in re.split(r"\n(?=#{1,6} )", text):             # C.heading_chunks' blocks
        kept = C.heading_chunks(b)
        if kept:
            seq += len(C.windows(kept[0][1]))
        elif b.strip():
            out.append((seq, b.strip()))
    return out


def _first_heading(text):
    m = re.search(r"^#{1,6} (.+)$", text, re.M)
    return m.group(1).strip() if m else ""


@dataclass(frozen=True)
class Own:
    """What a document has from the file it is and not from its text. `name`: how its pieces call it. A file in an
    archive has the archive's path (readers/in_archive.py), and `log` says which one it is by its number, "" for others."""
    doc_id: str
    path: str
    name: str
    log: str
    key: str
    date: str | None
    born: str
    ws: list
    kind: str = "other"                                  # order.MARK's word for one that is no table

    def said(self):
        """What the log says of it (common.log_event)."""
        return {"path": self.path, "file": self.log} if self.log else {"path": self.path}


def _own(rel, st, key=None):
    """That of a file on the disk. Folder tags are the first root's folders only."""
    return Own("file:" + rel, rel, rel, "", _key(st) if key is None else key, C.zone_date(st.st_mtime),
               C.parse_ts(min(getattr(st, "st_birthtime", st.st_mtime), st.st_mtime)).isoformat(timespec="seconds"),
               [] if os.path.isabs(rel) else C.ws_tags_for(rel))


def _extra_of(own):
    new = F.kind_of(own.name)
    return {"folder": C.nfc(os.path.dirname(own.path)), "ext": _ending(own.name)[1:],
            "kind": "table" if new and new.is_table else own.kind}


def read_doc(p, rel, st, ctx, known_hash=None, rules=None):
    """A Doc (or KeyOnly when the bytes hash as before) for one file. Raises G.Evicted, G.Refused, OSError,
    runner.NotLooked (an OSError too: nothing is known about the file); the caller decides what each means."""
    kind, own, copy, raw = kind_of(rel), _own(rel, st), None, None
    if isinstance(st, Package) and st.text is None:      # the person leaves out what holds its text
        return _name_only(rel, st, kind, ctx, own.key)
    if F.kind_of(rel) or kind in ("pdf", "office") or kind in WALLED:
        copy, chash = _stage(p, st, ctx, _ending(rel), rules)
    else:
        raw = G.safe_read_bytes(p, rules=rules)
        chash = C.sha256_bytes(raw)
    try:
        if known_hash and chash == known_hash:
            return KeyOnly(own.doc_id, own.key, own.date, own.date)
        return make_doc(own, kind, ctx, chash, copy, raw)
    finally:
        if copy:
            _unlink(copy)


def make_doc(own, kind, ctx, chash, copy=None, raw=None, room=None):
    """The Doc of a file whose bytes have the hash `chash`: in `raw`, or in a staged copy for what a converter reads. One
    that can't be converted gets its header alone. `room`: formats.Room, of a file in an archive. Raises
    runner.NotLooked."""
    new, doc_id = F.kind_of(own.name), own.doc_id
    extra = _extra_of(own)
    title, sub, links, shown, whole, pieces = "", "", [], [], True, None
    unread, about = False, 0                             # how many characters of a PDF's text are on no page of it
    if raw is None:
        try:
            if kind == "pdf":
                text, info = pdf_text(copy)
                if not info.get("paged"):
                    about = None
                if info.get("Title"):
                    extra["pdf_title"] = info["Title"]
                    title = sub = _one_line(info["Title"])
                lead = "\n".join("%s: %s" % (k, info[k]) for k in ("Subject", "Keywords") if info.get(k))
                if not text.strip():
                    ctx.stats["pdf_no_text"] += 1
                    text = ""
                elif lead:
                    text = lead + "\n\n" + text
                    about = about if about is None else len(lead) + 2
            elif new and kind not in WALLED:
                rec = _record(new, copy, own.name)
                text, pieces = F.text_of(rec), F.pieces(rec, room)
                title = sub = _one_line(rec.title)
                if F.cut(rec):
                    extra["truncated"] = True
                    ctx.stats["truncated"] += 1
            elif kind in WALLED:
                t = walled_text(kind, copy)
                text, title = t.text, _one_line(t.title)
                links, shown, whole = list(t.links), list(t.shown), kind in MAILS or not t.late
                for k, head in zip(("from", "to", "subject"), t.heads):
                    if head:
                        extra["eml_" + k] = head
                sub = title = _one_line(extra.get("eml_subject", "")) or title
                if t.late:                               # a page's header only; a mail without its HTML body
                    ctx.stats["errors"] += 1
                    C.log_event("convert-failed", **own.said(), error="timed out")
            else:
                text = office_text(copy)
            if kind != "html":
                from hayfind import derived as D
                if whole:
                    D.made_by(doc_id, chash, kind, producer(kind, ctx))   # the collector records which tool made it
                else:                                    # a saved page whose time was up
                    D.failed(doc_id, chash, kind)
        except RUN.NotLooked:                            # nothing is known about it: the caller keeps it
            raise
        except OSError as e:                             # the converter, not the read, failed
            if RUN.lack(e):
                raise RUN.NotLooked("nothing can be converted now: %s" % type(e).__name__) from None
            if not (new and getattr(e, "why", None) == "locked"):          # one with a password isn't an error
                ctx.stats["errors"] += 1
            C.log_event("convert-failed", **own.said(), error=C.file_error(e))
            extra["unread"] = "locked" if getattr(e, "why", None) == "locked" else "damaged"      # file_counts.py
            text, whole = "", False
            if kind != "html":
                from hayfind import derived as D
                D.failed(doc_id, chash, kind)            # no producer made it: none is recorded
    else:
        # Universal newlines, as corpus.py's read_text gives it: a CRLF or CR file must chunk exactly as the model
        # benchmark measured, without \r in the stored text.
        text = charset.plain(raw).replace("\r\n", "\n").replace("\r", "\n")
        title = _one_line(_first_heading(text))
        unread = bool(raw) and not text                  # letters among zero bytes (charset.plain): by its name only
        if not text.strip():
            extra["unread"] = "no_text"                  # else file_counts.py says "short"
    text = cuts.text(text, MAX_CHARS)
    if getattr(ctx, "mentions", None) is not None:
        if whole:
            ctx.mentions.take(doc_id, kind, chash, text, links, shown)
        elif new:                                        # nothing is known of the files it mentions until a reader
            from hayfind import mentions as M            # makes its text (mentions.converted)
            ctx.mentions.take(doc_id, kind, chash, "", [], [], M.FAILED)
    return C.Doc(doc_id=doc_id, source="file", title=title or os.path.basename(own.name), date=own.date,
                 date_last=own.date, path=own.path, content_hash=chash, source_key=own.key,
                 chunks=chunks_for(own.name, "" if unread else kind, text, sub, own.date, pieces, about), ws=own.ws,
                 extra=extra, born=own.born, gaps=heading_gaps(text) if kind in ("md", "txt") else [])


def _ending(rel):
    """A file's ending as KIND or the table in kinds.py has it."""
    ext = os.path.splitext(rel)[1].lower()
    return ext if ext in KIND else K.ending(rel)


def kind_of(rel):
    """The kind of a file by its name, None for one that isn't read (now)."""
    kind = KIND.get(os.path.splitext(rel)[1].lower())    # asked of every file in every run; no ending is in both
    if kind:
        return kind
    new = F.kind_of(rel)
    return new.kind if new else None


def _record(kind, copy, rel):
    """What the reader of a kinds.Kind makes of a staged copy (runner.read). NotRead, with why it is so, for one that
    wants a password or can't be read."""
    rec = RUN.read(kind, copy, os.path.basename(rel))
    why = next((f for f in ("locked", "unreadable") if f in rec.flags), None)
    if why:
        raise RUN.NotRead("not read: %s" % why, why)
    return rec


_LISTS = ("sheet", "csv", "slides", "old_sheet", "old_slides", "numbers", "pages", "keynote", K.ARCHIVE)


@functools.lru_cache(maxsize=None)
def _more_words():
    """More words for denylist.just_passwords: tables_guard's FILE_NAMES and FILE_COPIES. Loaded when the first such file
    is met, never with this module."""
    from hayfind.readers import tables_guard
    return denylist.phrases((tables_guard.FILE_NAMES,)), denylist.phrases((tables_guard.FILE_COPIES,))


def _shut_by_name(rel, kind):
    """Whether a table, a presentation, a file of Pages, Numbers or Keynote or an archive is called just "Passwords" or
    the like (denylist.just_passwords), also with another ending before its own (Passwords.csv.xlsx): its text is never
    read, and the index has its name."""
    if kind not in _LISTS:
        return False
    name = os.path.basename(rel)
    stem = name[:len(name) - len(_ending(rel))]
    inner = _ending(stem)
    if inner in KIND or inner in K.KINDS or inner[1:] in denylist.DOC_EXT:
        stem = stem[:len(stem) - len(inner)]
    return denylist.just_passwords(stem, *_more_words())


def _is_key(p, rel, st, rules):
    """Whether a file named .key is a private key or the like and no Keynote file: a package, or a ZIP with the parts of
    a document. Whatever else begins as a ZIP does, or is one with a key in it, is never copied or named in a log."""
    if _ending(rel) != ".key" or isinstance(st, Package):
        return False
    with G.safe_open(p, rules=rules) as f:
        if f.read(4) != b"PK\x03\x04":
            return True
        from hayfind.readers import iwork
        return not iwork.is_document(f.fileno())


def _names_again(p, rel, kind, st, h, ctx, rules):
    """Reads an unchanged file of hash `h` once more for the files it mentions: no piece of its text is made, and no
    producer recorded. One that can't be converted has none until a converter makes its text (mentions.converted). A file
    that is another by now gives nothing: the next run reads it as changed. Raises as read_doc does. Returns whether the
    secret scan reads its text, title or path twice (redact.read_twice): an earlier version's may have read it only as it
    is written, so it has to be made anew (_made_anew). So has a text charset.misread tells (wide_again)."""
    from hayfind import mentions as M
    from hayfind import redact as X
    text, title, links, shown, how, wide = "", "", [], [], "", False
    try:
        new = F.kind_of(rel)
        if new or kind in ("office", "html"):
            copy, now = _stage(p, st, ctx, _ending(rel), rules)
            try:
                if now != h:
                    return False
                if new and kind not in WALLED:
                    rec = _record(new, copy, rel)
                    text, title = F.text_of(rec), rec.title
                elif kind in WALLED:
                    if kind == "html":
                        with open(copy, "rb") as f:
                            wide = charset.misread(f.read())
                    t = walled_text(kind, copy)
                    if t.late:
                        raise TimeoutError("timed out")
                    text, title, links, shown = t.text, t.title, list(t.links), list(t.shown)
                else:
                    text = office_text(copy)
            except RUN.NotLooked:
                raise
            except OSError as e:
                raise TimeoutError(str(e))
            finally:
                _unlink(copy)
        else:
            raw = G.safe_read_bytes(p, rules=rules)
            if C.sha256_bytes(raw) != h:
                return False
            wide = charset.misread(raw)
            text = charset.plain(raw).replace("\r\n", "\n").replace("\r", "\n")
    except TimeoutError as e:
        C.log_event("convert-failed", path=rel, error=C.file_error(e))
        text, links, shown, how = "", [], [], M.FAILED
    text = cuts.text(text, MAX_CHARS)
    ctx.mentions.take("file:" + rel, kind, h, text, links, shown, how)
    return not how and (wide or any(X.read_twice(t or "") for t in (rel, title, text)))


def wide_again(db):
    """Takes the mark that its names were taken from every file whose stored text is single letters with a blank
    between, or three: UTF-16 or UTF-32 read as UTF-8, where no rule knows a secret. The next look at the file reads it
    once more (_names_again), and one that charset.plain reads otherwise is made anew."""
    db.execute("DELETE FROM mention_marks WHERE doc_id IN (SELECT doc_id FROM chunks WHERE doc_id LIKE 'file:%' AND "
               "(text GLOB ? OR text GLOB ?))", ["*" + ("[^ ]" + " " * n) * 8 + "*" for n in (1, 3)])


def _made_anew(p, rel, kind, st, h, ctx, rules):
    """The Doc of an unchanged file of hash `h`, made as if it were new, for today's secret scan; its names, taken again,
    follow it (ctx.mentions). None, and no names, when its text can't be made now or the file is another by now: what the
    index holds stays, and the next run tries again. The collector writes it only where it differs (ctx.again)."""
    from hayfind import derived as D
    named = ctx.mentions
    named.give()                                         # not without its text
    doc = read_doc(p, rel, st, ctx, None, rules)
    if doc.content_hash != h or not named.held:
        named.give()
        D.take(doc.doc_id, doc.content_hash)
        return None
    ctx.again.add(doc.doc_id)
    return doc


def documents_of(index, kind):
    """The doc_ids of this reader's documents of a kind ("pdf", "office", "eml" or one of kinds.py's), by their ending:
    the re-derive queue takes the ones no doc_producer row names (made before producers were recorded, or whose
    conversion failed)."""
    exts = tuple(e for e, k in KIND.items() if k == kind) + F.endings_of(kind)
    if not exts:
        return []
    return [d for (d,) in index.execute("SELECT doc_id FROM documents WHERE source='file'")
            if _ending(MB.inner(d) or d) in exts]


def rederive(doc_id, staging):
    """The re-derive gate's way back to one document (derived.py): its file made again with the converters installed
    now, exactly as read_doc makes it and never a KeyOnly, its producer handed over with derived.made_by (or
    derived.failed; a mail whose HTML body took too long comes without that body, and as failed, so that it never
    replaces a text that has it; as failed, too, one whose time was up). A file in an archive is made from its archive,
    when that is as the last run listed it (in_archive.again). None when the file is gone or the walk wouldn't read it any
    more under this name: another kind, claimed by another reader, or left out, refused or named otherwise by the rules (hayfind.locations),
    or a link whose target the walk stops before (guard.link_read). derived.Unavailable when it is there but can't be
    read now (a cloud placeholder, a link whose target sits in an evicted folder or in one the walk may not search or
    list, a failing read), or its folder is one the guard refuses or isn't there, such as an external disk's: collect
    keeps those documents, so theirs isn't gone. A link is judged by its target, as the walk judges it, and its size
    and stat are the target's, so it is made with the key collect stores for it."""
    from hayfind import derived as D
    if not doc_id.startswith("file:"):
        return None
    inside = MB.is_member(doc_id)
    rel = C.nfc(MB.archive_of(doc_id)[len("file:"):])
    if not rel or os.path.normpath(rel) != rel or rel.startswith("../") or claimed(rel) or not (
            _takes(os.path.basename(rel)) or is_package(rel)):
        return None
    rules = new_rules()
    path = rules.where(rel)
    if path is None:
        return None                                      # no folder's walk names it so
    for row, why in refused_rows(rules):
        if G._under_folded(path, row.path):
            raise D.Unavailable("refused root: %s" % why)
    pl = rules.place(path)
    try:
        if pl.kind == "link" and G.link_refused(pl.real):
            return None
    except G.CantTell as e:
        raise D.Unavailable(e.strerror) from None
    try:
        up = package_of(rules, pl)
    except OSError as e:
        raise D.Unavailable("%s: %s" % (type(e).__name__, e)) from None
    if up not in (None, pl.stored):
        raise D.Unavailable("a part of a package")       # it stays until the package's text is stored (_scan)
    a, names = rules._read_names(path, pl, pl.kind == "dir")
    if a.known and not a.yes:
        return None
    if a.row is not None and rules.follow(a.row.path).kind is None:
        raise D.Unavailable("the root isn't there")
    if rel not in names():
        return None
    try:
        st = os.lstat(pl.real)
    except (FileNotFoundError, NotADirectoryError):
        return None
    except OSError as e:
        raise D.Unavailable("%s: %s" % (type(e).__name__, e))
    if stat.S_ISLNK(st.st_mode):                         # a link: made again only where the walk reads its target
        start = next((s for s in rules.starts() if s.row == a.row), None)
        if rules.old and start is None:
            return None
        st, stop = G.link_read(rules, a, pl, G.walk_bases(rules, start),
                               os.lstat(start.real).st_dev if rules.old else None)
        if stop == "evicted":
            raise D.Unavailable("not on disk")
        if stop == "unlisted":
            raise D.Unavailable(stop)                    # the walk keeps it, unread, as it keeps an unlisted folder
        if stop is not None:
            return None                                  # on another volume, or gone: the walk wouldn't read it
    elif not a.known:
        raise D.Unavailable(a.reason)
    if stat.S_ISDIR(st.st_mode) != is_package(rel) and not (F.kind_of(rel) and stat.S_ISREG(st.st_mode)):
        return None                                      # a folder with a file's ending, or the other way round
    if stat.S_ISDIR(st.st_mode):
        try:
            if not _whole(pl.real, rules):
                return None                              # no package (any more): the files in it are read
            st = Package(path, st, rules)
        except OSError as e:
            raise D.Unavailable("%s: %s" % (type(e).__name__, e))
    ctx = C.ScanCtx(full=True, known={}, stats=collections.Counter(), staging=Path(staging))
    shut = _shut_by_name(rel, kind_of(rel))
    if C.is_dataless(st) and not shut:
        raise D.Unavailable("not on disk")
    if _too_big(kind_of(rel), st.st_size) and not shut:
        return None                                      # scan() never reads it either
    try:
        if inside:
            from hayfind.readers import in_archive
            return None if shut or kind_of(rel) != K.ARCHIVE else in_archive.again(doc_id, path, rel, st, ctx, rules)
        if _is_key(path, rel, st, rules):
            return None
        if shut:
            return _name_only(rel, st, kind_of(rel), ctx, "name:" + _key(st))
        doc = read_doc(path, rel, st, ctx, None, rules)
        if doc.extra["ext"] in MAILS and ctx.stats["errors"]:
            D.failed(doc_id, doc.content_hash, doc.extra["ext"])
        return doc
    except FileNotFoundError:
        return None
    except G.Evicted:
        raise D.Unavailable("not on disk")
    except G.Refused:
        return None                                      # the guard refuses this file now: the walk would too
    except RUN.NotLooked as e:
        if inside or isinstance(e, RUN.Stopped) or not e.about_file:
            raise D.Unavailable("%s: %s" % (type(e).__name__, str(e)[:200]))
        return _name_only(rel, st, kind_of(rel), ctx, _key(st))
    except Exception as e:                               # noqa: BLE001: whatever one file does
        if _not_the_file(e):
            raise
        raise D.Unavailable("%s: %s" % (type(e).__name__, str(e)[:200]))


def _not_the_file(e):
    """Whether an error is the index's or the secret scan's own, which end the run: anything else is one file's."""
    from hayfind import redact as X
    return isinstance(e, (sqlite3.Error, X.SecretScanError))


def _too_big(kind, size):
    if kind in ("md", "txt", "html"):
        return size > MAX_TEXT_BYTES
    if kind in MAILS:
        return size > MAX_EML_BYTES
    return size > MAX_BINARY_BYTES


def _want(name):
    return os.path.splitext(name)[1].lower() in EXTS and not name.startswith("~$")   # no Office lock files


def _takes(name):
    """_want(), and the kinds with a reader module that are on."""
    return _want(name) or F.kind_of(name) is not None and not name.startswith("~$")


def new_rules():
    """New rules (hayfind.locations) with this reader's SKIP_DIRS: for one run or one request."""
    return C.rules(dir_names=set(SKIP_DIRS) - BUILTIN_SKIP_DIRS)


def closed_package(name, path):
    """What estimate.py tells guard.walk_files of a package: from the names in it, no file opened."""
    return is_package(name) and (path is None or holds_text(path, None, look=False))


def _rules(ctx):
    """The rules of the ctx's run, made and kept on it when it has none."""
    if getattr(ctx, "rules", None) is None:
        ctx.rules = new_rules()
    return ctx.rules


REFUSED_ROW = {L.OWN_FOLDER: "hayfind's own folder", L.FILE_ROW: "a file, not a folder"}


def refused_rows(rules):
    """[(row, reason)] of the folders the profile asks for that hayfind never reads (locations.problems()): inside a
    place on the deny list or in hayfind's own folder, or no folder. An older profile's root that is a file counts as
    missing, as before."""
    return [(p.row, p.reason or REFUSED_ROW[p.rule]) for p in rules.problems()
            if p.row.index and (p.rule in (L.DENIED, L.OWN_FOLDER) or (p.rule == L.FILE_ROW and not rules.old))]


def _starts(rules):
    refused = {row for row, _why in refused_rows(rules)}
    return [s for s in rules.starts() if s.row not in refused]


def _name_of(rules, start):
    """What the documents below a start are named by: "" for the first naming folder, else its absolute path (or its
    path below the first one)."""
    if rules.old:
        return "" if start.path == rules.s.roots[0] else start.path
    return rules.id(rules.place(start.real))


def _count_skip(ctx, rules):
    """For guard.walk_files: how many folders each name rule stopped, in ctx.name_skips by (rule, the name or pattern
    as the rule has it), so no folder's own name is kept."""
    held = ctx.name_skips = getattr(ctx, "name_skips", None) or collections.Counter()

    def spelled(names, name):
        return next((n for n in sorted(names) if name in G.skip_names((n,))), "")

    def skipped(a, name):
        rule = L.HIDDEN if a is None else a.rule
        said = ".*"
        if rule == L.TOOL_FOLDER:
            said = spelled(BUILTIN_SKIP_DIRS, name)
        elif rule == L.DIR_NAME:
            said = spelled(rules.s.dir_names, name)
        elif rule == L.PATTERN:
            said = a.pattern
        elif rule == L.DEFAULT_SKIP:
            said = next((p for p in L.DEFAULT_FOLDER_NAMES if fnmatch.fnmatch(G.folded(name), p)), None) or next(
                (p for p in L.DEFAULT_PLACES if G.folded(os.path.basename(p)) == G.folded(name)), "")
        held[(rule, said)] += 1
    return skipped


class NoFolder(ValueError):
    """The folder one run was asked for isn't one the profile's folders hold (one_folder)."""


def one_folder(rules, folder):
    """([(start, begin)], names) for a run over `folder` alone: the walks that cover it (guard.walk_files' `begin`, None
    for a whole start), and the forms the names of its documents begin with. Raises NoFolder when nothing in it is
    read, and guard.Changed when the disk doesn't say now."""
    pl = rules.follow(folder)
    try:
        up = package_of(rules, pl)
    except OSError as e:
        raise G.Changed(folder, e.strerror or "can't be read") from None
    if up:
        folder, pl = up, rules.follow(up)                # a package is read whole
    inner = [s for s in _starts(rules) if rules._holds(pl, rules.place(s.real)) or G._under_folded(s.path, pl.stored)]
    names = list(rules.names_below(folder))
    a = rules.read(pl.stored, is_dir=True)
    if not a.known:
        raise G.Changed(folder, a.reason)
    walks = []
    if a.yes and pl.stored not in [rules.place(s.real).stored for s in inner]:
        outer = [s for s in _starts(rules) if rules._holds(rules.place(s.real), pl)]
        if outer:
            s = max(outer, key=lambda x: len(x.real))
            rest = rules._rest(pl, rules.place(s.real))
            walks.append((s, os.path.join(s.path if rules.old else s.real, rest)))
    for s in inner:
        walks.append((s, None))
        names += [n for n in rules.names_below(s.path) if n not in names]
    if not walks:
        raise NoFolder(folder)
    return walks, names


def _candidates(ctx):
    """(name, path, stat, a link's target or None) of every file this reader takes, each name once; only those in the
    folder of the ctx's `walks` (one_folder) when it has them."""
    rules = _rules(ctx)
    told = set() if rules.old and len(rules.s.roots) > 1 else None      # two roots may both come to a file
    walks = getattr(ctx, "walks", None)
    for row, _why in refused_rows(rules) if walks is None else ():
        if rules.old:                                    # its documents stay until they are removed on purpose
            for n in rules.names_below(row.path):        # by every root's walk that may have come to them
                ctx.unlisted.add(n)
                G._note_unlisted_link(ctx, n)
    skipped = _count_skip(ctx, rules)
    off = {_ending(d) for d in ctx.known if MB.SEP not in d} - set(KIND) - set(F.on())      # read before, and not now: they stay

    def want(name):
        return _takes(name) or bool(off) and _ending(name) in off and not name.startswith("~$")

    def package(name, path):
        named = is_package(name) or bool(off) and _ending(name) in _FOLDERS and want(name)
        return named and (path is None or holds_text(path, rules))
    for start, begin in walks if walks is not None else [(s, None) for s in _starts(rules)]:
        for names, p, st, target in G.walk_files(rules, start, ctx, want=want, on_skip=skipped, begin=begin,
                                                 other=getattr(ctx, "names", None), package=package):
            for rel in names():
                if told is not None:
                    if rel in told:
                        continue
                    told.add(rel)
                if not claimed(rel):
                    yield rel, p, st, target


def _sample(items, limit):
    """--limit: a spread over the kinds (md/txt, html, pdf, office, eml, the new ones) rather than the first N walked,
    so a smoke sample of 30 holds PDFs, a docx and an eml when the tree has them."""
    groups = {}
    for it in items:
        k = kind_of(it[0])
        if k is None:
            continue
        groups.setdefault("md" if k == "txt" else k, []).append(it)
    out, order = [], [groups[k] for k in ["pdf", "office", "eml", "html", "md"] + sorted(
        set(groups) - {"pdf", "office", "eml", "html", "md"}) if k in groups]
    i = 0
    while len(out) < limit and any(i < len(g) for g in order):
        for g in order:
            if i < len(g) and len(out) < limit:
                out.append(g[i])
        i += 1
    return out


def _only_in_icloud(ctx, rel, p, st, target):
    """A file that isn't on this Mac is found by its name (readers.names), unless the index has its text from before,
    or it's a link, whose target is listed where it lies."""
    if getattr(ctx, "names", None) is not None and target is None and "file:" + rel not in ctx.known:
        ctx.names.evicted(rel, p, st)


def _by_name(ctx, rel, p, st, target):
    """For the list of names (readers.names): a file the walk took and nothing reads. It's listed the same way: not one
    with a document, and none inside a package."""
    _only_in_icloud(ctx, rel, p, st, target)


class _Drives(object):
    """The folders of the profile that are a drive's own top (a mounted share or disk). macOS takes such a drive away
    when it stops answering, and the folder it was mounted on may stay behind, empty: its documents are kept then, as an
    unlisted folder's are. `held` is what earlier runs saw, in the reader's own meta row, as hashes of the paths."""
    META = "file:drives"

    def __init__(self, ctx, rules):
        self.ctx, self.rules, self.on, now = ctx, rules, [], set()
        held = self.held((getattr(ctx, "meta", None) or {}).get(self.META))
        for row, real in self.folders(rules):
            h, dev, away = self.look(real, held)
            if h:
                now.add(h)
            if dev:
                self.on.append((row, real, dev))
            elif away:
                self.keep(row)
        if now != held and hasattr(ctx, "meta_out"):
            ctx.meta_out[self.META] = json.dumps(sorted(now))

    @staticmethod
    def folders(rules):
        return [(row, pl.real) for row, pl in (rules._roots if rules.old else rules._rows) if row.index]

    @staticmethod
    def held(text):
        """What a meta row holds; nothing for one that isn't there, or isn't ours."""
        try:
            return set(json.loads(text or "[]"))
        except (TypeError, ValueError):
            return set()

    @classmethod
    def look(cls, real, held):
        """(what to hold of the folder `real`, or None; the device of the drive mounted on it, or 0; whether its drive
        was taken away: an empty folder where a run before saw one)."""
        h, dev = hashlib.sha256(real.encode("utf-8", "surrogatepass")).hexdigest()[:16], cls.drive(real)
        if dev:
            return h, dev, False
        if h not in held or dev is not None and not cls.empty(real):
            return None, 0, False
        return h, 0, dev is not None                     # one that can't be looked at is the walk's to record

    @classmethod
    def away(cls, rules, db=None):
        """The rows whose drive was taken away, by what the index holds of earlier runs."""
        try:
            if db is not None:
                held = cls.held(C.meta_get(db, cls.META))
            else:
                db, _behind = SF.read_index(str(C.P.index_db))      # doctor asks too, and it writes nothing
                if db is None:
                    return set()
                with contextlib.closing(db):
                    held = cls.held(C.meta_get(db, cls.META))
        except (OSError, sqlite3.Error):
            return set()
        return {row for row, real in cls.folders(rules) if cls.look(real, held)[2]} if held else set()

    @staticmethod
    def drive(real):
        """The device of the drive mounted on `real`, 0 for a folder like any other, None when the disk doesn't say."""
        try:
            dev = os.lstat(real).st_dev
            return dev if dev != os.lstat(os.path.dirname(real)).st_dev else 0
        except OSError:
            return None

    @staticmethod
    def empty(real):
        try:
            return all(n.startswith(".") for n in os.listdir(real))
        except OSError:
            return True

    def keep(self, row):
        for n in self.rules.names_below(row.path):
            self.ctx.unlisted.add(n)
            G._note_unlisted_link(self.ctx, n)
        self.ctx.stats["unlisted_dirs"] += 1
        C.log_event("unlisted", path=row.path, error="its drive isn't there")

    def after(self):
        """Once the walk is over: a drive that went during it, or came back as another, may have been read as empty."""
        for row, real, dev in self.on:
            if self.drive(real) != dev:
                self.keep(row)


BUDGET_S = 600             # of one run for the kinds with a reader module and for files of any kind that were tried
                           # before without an answer, and once more for files that give none (or a mail or page that
                           # takes SLOW_S or longer): then their kinds wait; `run now PATH` has no such limit.
                           # The names taken out of unchanged files have that last time once more

SLOW_S, BUSY_S = 10, 2     # by the clock, as long as the HTML in one may take (markup.HTML_SECONDS), or of processor
                           # time: a busy Mac makes no file wait


def _used():
    """Processor time of the processes this one has started and seen end. A run reads one file at a time, so what is new
    after a file is the file's."""
    u = resource.getrusage(resource.RUSAGE_CHILDREN)
    return u.ru_utime + u.ru_stime


class _Waits(object):
    """The files a run couldn't read and an own meta row tells the next one of, by a hash of the document's id.

    LEFT    those there was no time for (BUDGET_S, or the step had to end), in order: the next run begins with them, and
            reads no other mail or page before. Those it doesn't come to stay in front, and the others go behind them:
            so each gets its turn, also beside slow ones that are read in every run since they're never stored.
            An archive that had a turn and needs more (HAD in its entry) goes behind all that had none, however often
            it's made anew, and behind the others like it
    UNREAD  those that were tried without an answer (NotLooked.about_file): [how often, the file's key, its kind's
            producer]. They're read last of all, or in their turn once they were left. After TRIES runs the file counts
            as one that can't be read: its name is all the index has of it, and it isn't opened again until it or the
            producer is another one
    COUNTS  how many files of each kind weren't read, and why (file_counts.REASONS). "again": those of them the index has a
            document of. A run over every folder counts anew; any other one changes it for the files it comes to
    TOLD    the same files, by the hash: MOST for each reason. A reason with more stays as it is until every folder is read
    BARE    the programs that read files without the wall when they were last used, by name
    KEYS    those named .key that aren't Keynote's (_is_key), each by a hash that its key is in, too. Such a file gets no
            document that would say it was looked at, so this does: it isn't opened again until it's another one, or in
            a run with --all. Should _is_key ever take more or less for Keynote's, this row needs another name"""
    LEFT, UNREAD, COUNTS, TOLD, BARE, KEYS = ROWS = (
        "file:left", "file:unread", "file:counts", "file:told", "file:bare", "file:keys")
    TRIES, MOST, HAD = 3, 20000, "+"

    def __init__(self, ctx):
        self.ctx, meta = ctx, getattr(ctx, "meta", None) or {}
        self.was = {k: meta.get(k) for k in self.ROWS}
        left, unread = self._held(self.LEFT, list), self._held(self.UNREAD, dict)
        self.first = {h.rstrip(self.HAD): (h.endswith(self.HAD), i) for i, h in enumerate(left) if isinstance(h, str)}
        self.unread = {h: v for h, v in unread.items() if isinstance(v, list) and len(v) == 3 and v[0] in range(1, 4)}
        self.old_keys, self.keys = {h for h in self._held(self.KEYS, list) if isinstance(h, str)}, set()
        self.any, self.met, self.left, self._made = bool(self.first or self.unread), set(), {}, {}
        self.count, self.told, self.here, self.stored = {}, {}, set(), False
        self.old = (self.numbers(self._held(self.COUNTS, dict)), self.lists(self._held(self.TOLD, dict)))
        self.old_told = {h for of in self.old[1].values() for hs in of.values() for h in hs}

    @staticmethod
    def numbers(v):
        """COUNTS as a row had it: {why: {kind: how many}}, without whatever else is in it."""
        return {w: {k: n for k, n in of.items() if type(n) is int and n > 0} for w, of in v.items() if isinstance(of, dict)}

    @staticmethod
    def lists(v):
        """TOLD as a row had it: {why: {kind: [hash]}}, without whatever else is in it."""
        return {w: {k: [h for h in hs if isinstance(h, str)] for k, hs in of.items() if isinstance(hs, list)}
                for w, of in v.items() if isinstance(of, dict)}

    def _held(self, key, kind):
        try:
            v = json.loads(self.was[key] or "")
        except (TypeError, ValueError, RecursionError):
            v = None
        return v if isinstance(v, kind) else kind()

    @staticmethod
    def _of(doc_id, names=False):
        """That of a file in an archive begins with the archive's: they are met with it."""
        def h(text):
            return hashlib.sha256(text.encode("utf-8", "surrogatepass")).hexdigest()[:16]
        if MB.is_member(doc_id):
            return h(MB.archive_of(doc_id)) + "m" + h(doc_id)
        return h(doc_id) + ("n" if names else "")

    def _producer(self, kind):
        """A mark of what reads the kind now; "" while that can't be told, which is no other one."""
        from hayfind import derived as D
        if kind not in self._made:
            p = producer(kind, self.ctx)
            self._made[kind] = "" if p is None else hashlib.sha256(D.producer_key(p).encode()).hexdigest()[:8]
        return self._made[kind]

    def meet(self, doc_id):
        """(whether it had a turn, its place) among those that were left, or None. Asked of every file that isn't shut
        out, once."""
        if not self.any:
            return None
        h = self._of(doc_id)
        self.met.add(h)
        return self.first.get(h)

    def tries(self, doc_id, key, kind, names=False):
        """In how many runs this very file was tried without an answer; -1 for one that was given up and may be tried
        again, since another producer reads it."""
        n, was, made = self.unread.get(self._of(doc_id, names)) or (0, None, None)
        if not n or was != key:
            return 0
        if "" not in (made, self._producer(kind)) and made != self._producer(kind):
            return -1 if n >= self.TRIES else 0
        return n

    def tried(self, doc_id, key, kind, names=False):
        """One more run without an answer. Whether that's enough."""
        h, n = self._of(doc_id, names), min(max(self.tries(doc_id, key, kind, names), 0) + 1, self.TRIES)
        self.met.add(h[:16])
        self.unread[h] = [n, key, self._producer(kind)]
        return n >= self.TRIES

    def read(self, doc_id, names=False):
        if self.unread:
            self.unread.pop(self._of(doc_id, names), None)

    def is_key(self, doc_id, key, yes):
        """Whether this very file, named .key, is no document of Keynote, as this run found."""
        h = self._of("%s\0%s" % (doc_id, key))
        self.old_keys.discard(h)
        if yes:
            self.keys.add(h)

    def was_key(self, doc_id, key):
        """Whether an earlier run said so. It counts for the next one, too."""
        h = self._of("%s\0%s" % (doc_id, key))
        if h not in self.old_keys:
            return False
        self.keys.add(h)
        return True

    def leave(self, doc_id, had=False):
        """`had`: it had a turn in this run."""
        self.left[self._of(doc_id)] = had

    def come(self, doc_id):
        """The run came to this file: what was told of it before is over. Asked of every file, first."""
        if self.old_told:
            h = self._of(doc_id)
            if h in self.old_told:
                self.here.add(h)

    def tell(self, why, doc_id):
        """One more file for COUNTS and TOLD. One that is only in iCloud keeps the text the index has of it."""
        if doc_id in self.ctx.known and why not in ("too_big", "refused"):
            if why == "icloud":
                return
            why = "again"
        kind = kind_of(doc_id) or "other"
        of, told = self.count.setdefault(why, {}), self.told.setdefault(why, {})
        of[kind] = of.get(kind, 0) + 1
        if sum(map(len, told.values())) < self.MOST:
            told.setdefault(kind, []).append(self._of(doc_id))

    def refused(self, docs, kept):
        """The collector says which files of a batch it stores: the others' names hold a key (redact.redact_docs)."""
        kept = {getattr(d, "doc_id", None) for d in kept}
        for d in docs:
            if isinstance(d, C.Doc) and d.source == "file" and d.doc_id not in kept and not MB.is_member(d.doc_id):
                self.tell("refused", d.doc_id)
        if self.stored:                                  # the last batch comes after the walk
            self.store()

    def _what(self, whole):
        """What COUNTS and TOLD say after this run."""
        if whole:
            return self.count, self.told
        count, told = dict(self.old[0]), dict(self.old[1])
        for why in set(count) | set(self.count):
            was, held = count.get(why, {}), told.get(why, {})
            if any(len(held.get(k, ())) != n for k, n in was.items()):       # more than TOLD has
                continue
            left = {k: [h for h in held[k] if h not in self.here] for k in was}
            new, now = self.count.get(why, {}), self.told.get(why, {})
            count[why] = {k: len(left.get(k, ())) + new.get(k, 0) for k in set(left) | set(new)}
            told[why] = {k: (left.get(k, []) + now.get(k, []))[:self.MOST] for k in set(left) | set(now)}
        return tuple({w: {k: n for k, n in of.items() if n} for w, of in d.items() if any(of.values())}
                     for d in (count, told))

    def store(self):
        """Into the rows. After a run that didn't come to every file those it didn't meet stay as they were."""
        whole = getattr(self.ctx, "all_seen", False) and not self.ctx.limit and getattr(self.ctx, "walks", None) is None
        left = [h + self.HAD * had for h, (had, _i) in self.first.items()
                if (not self.left[h] if h in self.left else not whole and h not in self.met)]
        left += [h + self.HAD * had for h, had in self.left.items() if had or h not in self.first]
        unread = {h: v for h, v in self.unread.items() if not whole or h[:16] in self.met}
        keys = sorted(self.keys if whole else self.keys | self.old_keys)[:5 * self.MOST]
        out, now = getattr(self.ctx, "meta_out", {}), RUN.states()
        bare = {t for t in self._held(self.BARE, list) if isinstance(t, str) and t not in now}
        bare = sorted(bare | {t for t, state in now.items() if state == RUN.BARE})
        for k, v in zip(self.ROWS, (left[:self.MOST], unread) + self._what(whole) + (bare, keys)):
            text = json.dumps(v, sort_keys=True)
            if k in out or text != self.was[k] and (v or self.was[k]):
                out[k] = text
        self.ctx.meta_kept, self.stored = self.ROWS, True             # a run that has to stop knows them as well


def _unread(doc_id, key):
    """The content hash of a file that is in the index by its name alone, since it couldn't be read."""
    return C.sha256_text("unread:%s:%s" % (doc_id, key))


def _name_only(rel, st, kind, ctx, key):
    """The Doc of a file nobody could read, not even its bytes' hash: its name, under `key`."""
    return name_doc(_own(rel, st, key), kind, ctx)


def name_doc(own, kind, ctx):
    from hayfind import derived as D
    from hayfind import mentions as M
    h = _unread(own.doc_id, own.key)
    D.failed(own.doc_id, h, kind)
    if getattr(ctx, "mentions", None) is not None:       # no producer, no names of other files (mentions.converted)
        ctx.mentions.take(own.doc_id, kind, h, "", [], [], M.FAILED)
    return C.Doc(doc_id=own.doc_id, source="file", title=os.path.basename(own.name), date=own.date, date_last=own.date,
                 path=own.path, content_hash=h, source_key=own.key, chunks=chunks_for(own.name, None, "", "", own.date),
                 ws=own.ws, extra=_extra_of(own), born=own.born, gaps=[])


def name_alone(doc, key=None):
    """The Doc of a file the secret scan can't finish: its name, under a key that no file has, or under `key`."""
    key, name = "aside:" + doc.source_key if key is None else key, MB.shown(doc.doc_id, doc.path)
    return dataclasses.replace(
        doc, title=os.path.basename(name), content_hash=_unread(doc.doc_id, key), source_key=key, gaps=[],
        chunks=[C.ChunkIn(0, "File: %s" % name, doc.date)],
        extra={k: doc.extra[k] for k in ("folder", "ext", "kind") if k in doc.extra})


def scan(ctx):
    drives, waits = _Drives(ctx, _rules(ctx)), _Waits(ctx)
    ctx.refused = waits.refused                          # the collector asks it (collect._flush)
    F.fresh()
    RUN.begin()
    try:
        yield from _scan(ctx, waits)
    finally:
        waits.store()
        for tool, why in RUN.troubles().items():         # the run's record says what couldn't be used, and why
            ctx.stats["reader." + tool] = why
    drives.after()


def _scan(ctx, waits):
    known_hash = getattr(ctx, "known_hash", {}) or {}
    items = _candidates(ctx)
    if ctx.limit:
        items = _sample(list(items), ctx.limit)
    rules = _rules(ctx)
    targets = ctx.link_targets = {}                      # doc_id -> where its link leads, of unchanged files too
    named = getattr(ctx, "mentions", None)               # mentions.Taker
    again = []                                           # unchanged files nobody took the names out of yet: read last
    later = []                                           # those read after the walk, each with its order
    budget = None if getattr(ctx, "walks", None) is not None else BUDGET_S
    held = _held_inside(ctx.known)
    inside = getattr(ctx, "inside", {})                  # the collector takes them out with the package's text
    packages = getattr(ctx, "packages", set())           # it asks which folders were one document (_Unforgotten)
    spent = [0.0]                                        # seconds for the kinds with a reader module, and for the files
                                                         # of any kind that were tried before without an answer
    lost, slow = [0.0], set()                            # seconds that gave no answer, and the kinds they went to
    counted = [None]                                     # the file whose time was added last, by when it began
    book = ctx.members = getattr(ctx, "members", None) or MB.Book()

    def key_of(p, st, kind):
        """The key a file has when it's read as it should be. An archive's names the rules that hold inside, too."""
        return _key(st) if kind != K.ARCHIVE else "%s/%s" % (_key(st), in_archive.rules_mark(rules.within(p)))

    def out_of_time(kind, tried):
        if budget is None:
            return False
        return spent[0] >= budget and (tried or F.by_name(kind) is not None) or lost[0] >= budget and kind in slow

    def no_answer(kind, began):
        if counted[0] != began:
            counted[0] = began
            lost[0] += time.monotonic() - began
            slow.add(kind)

    def late(kind, began, used):
        """Counts a mail or a page that took long, as one whose HTML or headers used up their time does: its answer is
        what could be read by then. `used`: _used() when it began."""
        if kind in WALLED and (time.monotonic() - began >= SLOW_S or _used() - used >= BUSY_S):
            no_answer(kind, began)

    def kept(doc_id, rel, p, st, target):
        """Nothing is known of the file as it is now: what the index has stays, and a new one is found by its name."""
        if doc_id in ctx.known:
            yield C.Seen(doc_id)
        else:
            _by_name(ctx, rel, p, st, target)

    def read(rel, p, st, target, kind, hash_, tried=False, shut=None):
        # `shut`: the key of one that only gets its name (_shut_by_name), unless it is a private key.
        doc_id, key, began, used = "file:" + rel, _key(st), time.monotonic(), _used()
        try:
            try:
                other = _is_key(p, rel, st, rules)
                if other or waits.old_keys:
                    waits.is_key(doc_id, key, other)
                if other:
                    _by_name(ctx, rel, p, st, target)
                    return
                item = _name_only(rel, st, kind, ctx, shut) if shut else read_doc(p, rel, st, ctx, hash_, rules)
            finally:
                late(kind, began, used)
                if tried or F.by_name(kind) is not None:
                    spent[0] += time.monotonic() - began
            waits.read(doc_id)
            yield item
            if named is not None:
                yield from named.give()
                if isinstance(item, KeyOnly) and named.wants(doc_id, kind, known_hash.get(doc_id)):
                    again.append((p, rel, kind, st))
        except Exception as e:                           # noqa: BLE001: whatever one file does, the next are read
            yield from failed(e, rel, p, st, target, kind, began)

    def failed(e, rel, p, st, target, kind, began, given_up=None):
        """What an error means for the file it came from. `given_up`: called before a file gets its name alone."""
        doc_id, key = "file:" + rel, key_of(p, st, kind)
        if isinstance(e, G.Evicted):
            waits.tell("icloud", doc_id)
            _only_in_icloud(ctx, rel, p, st, target)
            yield C.EvictedDoc(doc_id, rel)
        elif isinstance(e, G.Refused):
            ctx.stats["refused"] += 1
            C.log_event("refused", path=rel, reason=e.reason)
            if isinstance(st, Package) and doc_id in ctx.known:
                yield C.Seen(doc_id)                     # a file in it, since it was listed: the next run knows
            else:
                waits.tell("refused", doc_id)
        elif isinstance(e, RUN.Stopped):                 # deadline_passed ends the run
            waits.leave(doc_id, kind == K.ARCHIVE)
            waits.tell("left", doc_id)
            yield from kept(doc_id, rel, p, st, target)
        elif _not_the_file(e):
            raise e
        else:
            ctx.stats["errors"] += 1                     # kept as it was, never dropped for an error
            C.log_event("read-error", source="file", path=rel, error=C.file_error(e))
            if getattr(e, "about_file", False):
                no_answer(kind, began)
            if not isinstance(e, RUN.NotLooked):
                waits.tell("unopened", doc_id)
                if doc_id in ctx.known:
                    yield C.Seen(doc_id)
            elif ctx.known.get(doc_id) == key and known_hash.get(doc_id) != _unread(doc_id, key):
                yield C.Seen(doc_id)                     # read before as it is now: --all takes no text away
            elif e.about_file and waits.tried(doc_id, key, kind):
                if given_up is not None:
                    given_up()
                yield _name_only(rel, st, kind, ctx, key)
                if named is not None:
                    yield from named.give()
            elif e.about_file and doc_id not in ctx.known:
                yield _name_only(rel, st, kind, ctx, "wait:" + key)       # no file's key: it's read again
                if named is not None:
                    yield from named.give()
            else:
                waits.tell("not_looked", doc_id)
                yield from kept(doc_id, rel, p, st, target)

    @contextlib.contextmanager
    def clock(kind):
        """Around the reading of a part of an archive, never around what is done with it. Gives when it began."""
        began, used = time.monotonic(), _used()
        try:
            yield began
        finally:
            late(kind, began, used)
            spent[0] += time.monotonic() - began

    def over(kind):
        return out_of_time(K.ARCHIVE, False) or out_of_time(kind, False) or C.deadline_passed(ctx.deadline)

    def archive(rel, p, st, target, kind, hash_):
        """An archive and the files in it, each a document of its own (readers/in_archive.py)."""
        began, before = time.monotonic(), spent[0]
        with contextlib.closing(in_archive.Archive(
                ctx, book, waits, _own(rel, st, key_of(p, st, kind)), rules.within(p), clock, over, no_answer,
                lambda: spent[0] - before >= BUDGET_S / 2)) as a:
            try:
                yield from a.items(lambda: _stage(p, st, ctx, _ending(rel), rules), hash_)
            except Exception as e:                       # noqa: BLE001: as for any other file
                yield from failed(e, rel, p, st, target, kind, began, a.given_up)
    for rel, p, st, target in items:
        if C.deadline_passed(ctx.deadline):
            for job in later:
                waits.leave("file:" + job[1])
                waits.tell("left", "file:" + job[1])
            ctx.stats["left"] += len(later)
            return
        doc_id = "file:" + rel
        waits.come(doc_id)
        if target is not None:
            targets[doc_id] = target
        kind = kind_of(rel)
        if kind == K.ARCHIVE and not rules.s.archives:   # as one of a kind that isn't read; removal takes out what is there
            kind = None
        if stat.S_ISDIR(st.st_mode):
            old, cloud = held.get(G.folded(rel), []) if held else [], False
            if not C.is_dataless(st) or doc_id in ctx.known:
                packages.add(doc_id)
            elif kind is not None and _shut_by_name(rel, kind):
                kind = None                              # it may be a folder of files
            try:
                st = Package(p, st, rules)
                cloud = C.is_dataless(st)
            except OSError as e:
                cloud = e.errno == errno.EDEADLK
                if not cloud:
                    ctx.stats["errors"] += 1
                    C.log_event("read-error", source="file", path=rel, error=C.file_error(e))
            if kind is None or not _shut_by_name(rel, kind):       # else what was read of it goes, as what is gone does
                for d in old:                            # they stay until the package has a text of its own
                    yield C.EvictedDoc(d, d[len("file:"):]) if cloud else C.Seen(d)
                if old and kind is not None:
                    inside[doc_id] = old
            if not isinstance(st, Package):
                waits.tell("icloud" if cloud else "unopened", doc_id)
                _only_in_icloud(ctx, rel, p, st, target)
                if cloud:
                    yield C.EvictedDoc(doc_id, rel)
                elif doc_id in ctx.known:
                    yield C.Seen(doc_id)
                continue
        if kind is None:                                 # its reader isn't there now: its text stays
            _by_name(ctx, rel, p, st, target)
            if doc_id in ctx.known:
                yield C.Seen(doc_id)
            continue
        if waits.old_keys and not ctx.full and _ending(rel) == ".key" and waits.was_key(doc_id, _key(st)) and (
                not C.is_dataless(st)):
            _by_name(ctx, rel, p, st, target)
            continue
        if _shut_by_name(rel, kind):                     # under a key of its own: a name the list lets go is read
            key = "name:" + _key(st)
            if ctx.known.get(doc_id) == key:
                yield C.Seen(doc_id)
            else:
                book.done[doc_id] = frozenset()          # of an archive: what was read of it goes
                yield from read(rel, p, st, target, kind, None, shut=key)
            continue
        if C.is_dataless(st):
            waits.tell("icloud", doc_id)
            _only_in_icloud(ctx, rel, p, st, target)
            yield C.EvictedDoc(doc_id, rel)
            continue
        if _too_big(kind, st.st_size):
            ctx.stats["too_big"] += 1
            waits.tell("too_big", doc_id)
            continue
        if kind == K.ARCHIVE and book.forgot(doc_id, rel):               # the collector leaves out all others
            ctx.stats["forgotten_skipped"] += 1
            continue
        key, place = key_of(p, st, kind), waits.meet(doc_id)
        same = ctx.known.get(doc_id) == key
        tries = waits.tries(doc_id, key, kind) if waits.unread else 0
        if tries >= waits.TRIES and not ctx.full and not same and kind != K.ARCHIVE:
            yield _name_only(rel, st, kind, ctx, key)    # given up, and that wasn't stored
            if named is not None:
                yield from named.give()
            continue
        if not ctx.full and same and place is None and tries in (0, waits.TRIES):
            yield C.Seen(doc_id)
            if named is not None and named.wants(doc_id, kind, known_hash.get(doc_id)):
                again.append((p, rel, kind, st))
            continue
        hash_ = None if ctx.full or same else known_hash.get(doc_id)       # the same key: left by a run with --all
        rar = kind == K.ARCHIVE                          # archives behind the other files
        if place is not None:
            order = (4 if place[0] else 2 * rar, place[1], 0)
        elif tries > 0:
            order = (5, tries, len(later))
        elif F.by_name(kind) is None and not out_of_time(kind, False) and not (
                kind in WALLED and (waits.first or RUN.PYTHON in RUN.troubles())):
            yield from read(rel, p, st, target, kind, hash_)
            continue
        else:
            order = (1 + 2 * rar, 0, len(later))
        later.append((order, rel, p, st, target, kind, hash_, tries > 0))
    later.sort(key=lambda job: job[0])
    for _order, rel, p, st, target, kind, hash_, tried in later:
        doc_id, new = "file:" + rel, F.by_name(kind) is not None
        if (new or kind in WALLED) and RUN.PYTHON in RUN.troubles():       # no file of these kinds can be read now
            ctx.stats["not_looked"] += 1
            waits.tell("not_looked", doc_id)
        elif out_of_time(kind, tried) or C.deadline_passed(ctx.deadline):
            ctx.stats["left"] += 1
            waits.tell("left", doc_id)
        elif kind == K.ARCHIVE:
            yield from archive(rel, p, st, target, kind, hash_)
            continue
        else:
            yield from read(rel, p, st, target, kind, hash_, tried)
            continue
        waits.leave(doc_id)
        yield from kept(doc_id, rel, p, st, target)
    ctx.all_seen = True
    lost[0] = 0.0                                        # the names below have a time of their own: files that are slow
                                                         # in every run would leave them none
    if ctx.no_more:                                      # not today (collect._Left)
        again = []
    failed = anew = 0
    if waits.unread:
        again.sort(key=lambda x: waits.tries("file:" + x[1], known_hash["file:" + x[1]], x[2], True))      # in order else
    for p, rel, kind, st in again:
        if C.deadline_passed(ctx.deadline) or ctx.no_more:
            break
        tried = bool(waits.unread) and waits.tries("file:" + rel, known_hash["file:" + rel], kind, True) > 0
        if out_of_time(kind, tried):
            failed += 1
            continue
        ctx.reread.add("file:" + rel)
        began, used = time.monotonic(), _used()
        try:
            if _names_again(p, rel, kind, st, known_hash["file:" + rel], ctx, rules):
                doc = _made_anew(p, rel, kind, st, known_hash["file:" + rel], ctx, rules)
                if doc is None:
                    failed += 1
                else:
                    anew += 1
                    yield doc                            # before its names: they count once its text is stored
            waits.read("file:" + rel, True)
        except Exception as e:                           # noqa: BLE001: whatever one file does, the next are read
            if _not_the_file(e):
                raise
            failed += 1                                  # not now: the next run tries again
            named.give()
            h = known_hash["file:" + rel]
            if getattr(e, "about_file", False):
                no_answer(kind, began)
                if waits.tried("file:" + rel, h, kind, True):
                    from hayfind import mentions as M    # often enough: its text stays, without the names in it
                    named.take("file:" + rel, kind, h, "", [], [], M.FAILED)
        late(kind, began, used)
        if tried or F.by_name(kind) is not None:
            spent[0] += time.monotonic() - began
        yield from named.give()
    if again:
        C.log_event("mentions-read", files=len(again), unread=failed, anew=anew)


# ------------------------------------------------------------------ the reader's spec

def configured():
    """True when the profile (or its environment override) names at least one folder to index."""
    if C.has_rows():
        return any(isinstance(r, dict) and r.get("index") is True for r in C.folder_key("locations") or ())
    return os.path.normpath(str(C.FIRST_ROOT)) != os.path.normpath(str(C.NO_ROOT))


def _named_places():
    """What common.ROOTS holds for this reader: the folders to index as the profile spells them. Which file in them is
    read is the rules' answer (guard.safe_open). Each once: a list written by hand can name a folder twice."""
    if C.has_rows():
        return tuple(dict.fromkeys(r.path for r in C.rules(disk=False).s.rows if r.index))
    out = []
    for r in [str(C.FIRST_ROOT)] + [str(p) for p in C.ROOT_PATHS[1:]]:
        r = os.path.normpath(os.path.abspath(C.nfc(r)))
        if r not in out:
            out.append(r)
    return tuple(out)


PROBE_LOOKS = 50           # files the probe looks at before it settles (an evicted tree yields many it can't read)
_WORST = ("denied", "missing", "evicted", "ok")
# The states of a folder the profile asks for (rows_found), beside the probe's own answers: "refused" (the guard never
# reads it: its documents wait to be removed), "cant_tell" (the disk doesn't say now) and "left_out" (a marker file).
_BAD = ("denied", "missing", "cant_tell")

Found = collections.namedtuple("Found", "path state reason")


def rows_found(rules):
    """[Found] for each folder the profile asks for, in its order: its path as written and whether it can be read now,
    by a real read below every folder a walk starts at: "ok", "evicted", "missing" (an empty one whose drive was taken
    away too: _Drives), "denied" (macOS doesn't let this program read it), "cant_tell", "left_out" or "refused", the
    last with the reason. A folder another one's walk comes to is "ok"."""
    refused = dict(refused_rows(rules))
    starts = {s.row: s for s in _starts(rules)}
    marked, away = {p.row for p in rules.problems() if p.rule == L.MARKER}, _Drives.away(rules)
    out = []
    for row in dict.fromkeys(L.Row(p, True, (), p, "roots") for p in rules.s.roots) if rules.old else rules.s.rows:
        if not row.index:
            continue
        if row in refused:
            out.append(Found(row.path, "refused", refused[row]))
        elif row in away:
            out.append(Found(row.path, "missing", None))
        elif row in starts:
            out.append(Found(row.path, _probe_start(rules, starts[row]), starts[row].reason))
        else:
            out.append(Found(row.path, "left_out" if row in marked else "ok", None))
    return out


FOUND = []                 # rows_found() as the last probe() of this process had it: collect's alerts name the folders


def probe(source, fresh=False, stats=None):
    """The access check's real read, under every folder a walk starts at. One that is missing or that macOS denies, the
    first one too, is passed over: counted roots_unreachable in stats and logged with its state, its documents kept
    (the scan finds it unlisted), while the worst answer of the others is the answer (evicted, else ok). A folder the
    guard refuses is counted roots_refused and logged. Only when no folder can be read is the worst of their answers
    (denied, then missing) the answer. No folder configured at all is "missing" (collect then skips the source: nothing
    to read, nothing deleted)."""
    rules = new_rules()
    FOUND[:] = found = rows_found(rules)
    refused = [f for f in found if f.state == "refused"]
    bad = [f for f in found if f.state in _BAD]
    good = [f.state for f in found if f.state in ("ok", "evicted", "left_out")]
    for f in refused:
        C.log_event("root-refused", root=f.path, reason=f.reason)
    if stats is not None and refused:
        stats["roots_refused"] += len(refused)
    closed = sum(f.state in ("denied", "cant_tell") for f in bad)
    if stats is not None and closed:
        stats["roots_denied"] += closed
    if not good:
        return _worst(["denied" if f.state == "cant_tell" else f.state for f in bad]) if bad else (
            "denied" if refused else "missing")
    for f in bad:
        C.log_event("root-unreachable", root=f.path, status=f.state, first=(f is found[0]))
    if bad and stats is not None:
        stats["roots_unreachable"] += len(bad)
    return _worst(["ok" if g == "left_out" else g for g in good])


def _worst(answers):
    worst = "ok"
    for a in answers:
        if _WORST.index(a) < _WORST.index(worst):
            worst = a
    return worst


def _probe_start(rules, start):
    """One folder: "missing" or "denied" when the folder itself isn't there or can't be listed ("cant_tell" when the
    disk doesn't say); else one real read, of the profile's tags.marker_file in it when it names one that is there and
    read, else of the first file this reader would take (its own walk). That read decides, ok or denied; a cloud
    placeholder (or a file gone since it was listed) is passed over for the next. A folder that lists but holds
    nothing readable is "ok" (there is nothing to read yet); one whose files are all placeholders is "evicted"."""
    from hayfind import collect
    top = start.path if rules.old else start.real
    status = collect.root_status(top)
    if status != "ok":
        return status
    if start.reason:
        try:
            os.scandir(top).close()
        except OSError as e:
            return "denied" if e.errno in (errno.EPERM, errno.EACCES) else "cant_tell"
        return "cant_tell"
    evicted = False
    if C.TAG_MARKER:
        m = os.path.join(top, C.TAG_MARKER)
        if os.path.lexists(m):
            a = rules.read(m)
            got = _read(collect, m, rules) if a.known and a.yes else "refused"
            if got in ("ok", "denied"):
                return got
            evicted = evicted or got == "evicted"
    ctx = C.ScanCtx(full=False, known={}, stats=collections.Counter(), staging=C.P.staging)
    looks = 0
    for names, p, st, _target in G.walk_files(rules, start, ctx, want=lambda n: _takes(n) and not _shut_by_name(
            n, kind_of(n))):
        if all(claimed(n) for n in names()):
            continue
        looks += 1
        got = "evicted" if C.is_dataless(st) else _read(collect, p, rules)
        if got in ("ok", "denied"):
            return got
        evicted = evicted or got == "evicted"
        if looks >= PROBE_LOOKS:
            break
    name = _name_of(rules, start)
    if name in ctx.unlisted:
        return "denied"
    if name in ctx.evicted_dirs or evicted:
        return "evicted"
    return "ok"


def _read(collect, path, rules):
    """collect's one real read of a file; a file the guard refuses (a link that leaves the root, say) or that changes
    while it's opened proves nothing either way."""
    try:
        return collect._read_status(path, rules=rules)
    except (G.Refused, G.Changed):
        return "refused"


from hayfind.registry import ReaderSpec  # noqa: E402

READER = ReaderSpec(
    name="file", scan=scan, aliases=("files",), label="File", header_prefix="File: ",
    extra_keys=("folder", "ext", "kind", "truncated", "pdf_title", "eml_from", "eml_to", "eml_subject", "unread",
                "members", "members_left"),
    grouped=True, order=10,
    probe=probe, permissions=("full_disk_access",), others_words=True, named_places=_named_places(),
    stat_keys=("pdf_no_text", "too_big", "truncated", "left", "not_looked"), withheld_title="path", meta_prefix="file:")
