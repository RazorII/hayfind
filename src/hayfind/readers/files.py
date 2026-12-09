"""files.py: the files reader, for the folders the profile names under roots.

In: .md .markdown .txt .html .htm .docx .doc .rtf .odt .pdf .eml, walked with guard.walk over the
files root. Out: SKIP_DIRS (tool folders, plus the profile's exclude.dir_names), hidden files and folders,
every other extension, text files over 2 MB, and OWNED_BY_ROWS (files a rows reader indexes row by row
instead). The converters are found with common.tool (the profile's tools.<name>, else PATH).
Every root the profile names is walked, in its order: a file of the first root keeps the id file:<relative
path>, and a file of a later root is file:<absolute path>, so no two roots give one id; a root inside another
(as spelled or once its links are resolved) is read once, by the root listed first. A later root's folders
that can't be listed, are evicted or are excluded are recorded as absolute paths, in its documents' namespace,
so they never protect or remove another root's documents; only the first root's folders carry folder tags.
The probe reads under every root: a later root that is missing or can't be listed is left out (its documents
are kept, counted roots_unreachable, logged) while the others are read; the whole source is refused only when
the first root is denied or no root can be read.

Conversion:
  md, txt         UTF-8 (errors replaced); heading_chunks then windows (corpus.py's file_chunks)
  html            a stdlib HTMLParser extractor that drops script and style (no network), stopped after
                  HTML_SECONDS: a page past it is a failed conversion
  docx doc rtf odt  /usr/bin/textutil -convert txt -stdout, on a copy in staging/tmp (60 s)
  pdf             a copy in staging/tmp (size-checked), then pdftotext and pdfinfo on the copy (120 s);
                  under 40 characters of text → a header-only chunk, counted pdf_no_text
  eml             email.parser with policy.default: From/To/Date/Subject lead lines, then the text/plain
                  body (HTML through the extractor as the fallback); attachments are never read; an HTML body
                  past HTML_SECONDS is left out, the lead lines kept, and counted and logged as a failed conversion

Homebrew's poppler never touches ~/Documents: it reads only the staged copy, which is deleted at once.
A file whose converter fails (an encrypted PDF, a timeout) is stored as a header-only document, counted
in errors and logged, so it stays findable by name and isn't re-converted every hour; `collect --all`
retries it, as does any change to the file.
Incremental key "<mtime_ns>:<size>"; when only the key changed and the bytes hash the same, the reader
yields a KeyOnly and nothing is converted or re-chunked.

stdlib only; runs on /usr/bin/python3 3.9. Opens files only through guard.
"""
from __future__ import annotations

import email
import email.policy
import hashlib
import os
import re
import stat
import subprocess
import tempfile
import time
from dataclasses import dataclass
from html.parser import HTMLParser
from pathlib import Path

from hayfind import common as C
from hayfind import guard as G

EXTS = {".md", ".markdown", ".txt", ".html", ".htm", ".docx", ".doc", ".rtf", ".odt", ".pdf", ".eml"}
# Folder names never entered, wherever they sit: tool and app folders that are never documents, plus the
# profile's exclude.dir_names.
BUILTIN_SKIP_DIRS = frozenset({".git", ".claude", ".obsidian", ".Trash", "node_modules", "__pycache__", "venv",
                               ".venv"})
SKIP_DIRS = set(BUILTIN_SKIP_DIRS) | set(C.SETTINGS.get("exclude.dir_names") or ())

KIND = {".md": "md", ".markdown": "md", ".txt": "txt", ".html": "html", ".htm": "html", ".eml": "eml",
        ".pdf": "pdf", ".docx": "office", ".doc": "office", ".rtf": "office", ".odt": "office"}
MAX_TEXT_BYTES = 2_000_000          # md, txt, html (corpus.py's cap)
MAX_EML_BYTES = 25_000_000          # an email's attachments are skipped, so a big .eml is still mostly read
MAX_BINARY_BYTES = 300_000_000      # pdf and office files: copied to staging first
MAX_CHARS = 2_000_000               # extracted text is capped here
MIN_PDF_TEXT = 40
HTML_SECONDS = 10                   # an HTML conversion stops here; a real 2 MB page takes about 0.1 s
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

_mono = time.monotonic


class _HTMLText(HTMLParser):
    SKIP = {"script", "style"}
    BLOCK = {"p", "div", "br", "li", "tr", "td", "th", "h1", "h2", "h3", "h4", "h5", "h6", "section",
             "article", "header", "footer", "table", "ul", "ol", "pre", "blockquote", "hr", "dt", "dd"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out, self.title, self.skip, self.in_title = [], [], 0, False
        self.deadline = _mono() + HTML_SECONDS

    def _tick(self):
        # The parser calls back at least once per step, so this bounds a document whatever its shape.
        if _mono() > self.deadline:
            raise TimeoutError("timed out after %d seconds" % HTML_SECONDS)

    def handle_starttag(self, tag, attrs):
        self._tick()
        if tag in self.SKIP:
            self.skip += 1
        elif tag == "title":
            self.in_title = True
        if tag in self.BLOCK:
            self.out.append("\n")

    def handle_endtag(self, tag):
        self._tick()
        if tag in self.SKIP:
            self.skip = max(0, self.skip - 1)
        elif tag == "title":
            self.in_title = False
        if tag in self.BLOCK:
            self.out.append("\n")

    def handle_data(self, data):
        self._tick()
        if self.skip:
            return
        (self.title if self.in_title else self.out).append(data)

    def handle_comment(self, data):
        self._tick()

    def handle_decl(self, decl):
        self._tick()

    def handle_pi(self, data):
        self._tick()

    def unknown_decl(self, data):
        self._tick()


def html_text(html):
    """(text, title) from HTML, script and style dropped, one line per block. Raises TimeoutError when the parse
    takes longer than HTML_SECONDS: the standard parser takes time growing with the square of the length on some
    broken input on Python 3.9 (a crafted 2 MB page would take hours), so no page holds the job up longer."""
    p = _HTMLText()
    try:
        p.feed(html)
        p.close()
    except TimeoutError:
        raise
    except Exception:                                    # a broken page still gives what was parsed
        pass
    lines = [" ".join(l.split()) for l in "".join(p.out).split("\n")]
    text = re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()
    return text, " ".join("".join(p.title).split())


def _tmp_dir(ctx):
    d = Path(ctx.staging) / "tmp"
    d.mkdir(mode=0o700, parents=True, exist_ok=True)
    return d


def stage_copy(path, ctx, ext):
    """Copy a file through guard into staging/tmp (0600), hashing it on the way; the copy's size must
    equal what was read. Returns (copy path, sha256). The caller deletes the copy."""
    fd, dst = tempfile.mkstemp(suffix=ext, dir=str(_tmp_dir(ctx)))
    h, n = hashlib.sha256(), 0
    try:
        with G.safe_open(path, "rb") as src, os.fdopen(fd, "wb") as out:
            while True:
                b = src.read(1 << 20)
                if not b:
                    break
                h.update(b)
                out.write(b)
                n += len(b)
        if os.path.getsize(dst) != n:
            raise OSError("staged copy of %s is %d bytes, read %d" % (path, os.path.getsize(dst), n))
    except BaseException:
        _unlink(dst)
        raise
    return dst, h.hexdigest()


def _unlink(p):
    try:
        os.unlink(p)
    except OSError:
        pass


def _run(cmd, timeout):
    r = subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True, timeout=timeout)
    if r.returncode != 0:
        raise OSError("%s exited %d: %s" % (os.path.basename(cmd[0]), r.returncode,
                                            r.stderr.decode("utf-8", "replace").strip()[:200]))
    return r.stdout.decode("utf-8", "replace")


def office_text(copy):
    return _run([TEXTUTIL, "-convert", "txt", "-stdout", copy], 60)


def pdf_text(copy):
    """(text, info) from a staged PDF: pdftotext's text and pdfinfo's Title/Subject/Keywords."""
    text = _run([PDFTOTEXT, "-enc", "UTF-8", copy, "-"], 120)
    info = {}
    try:
        for line in _run([PDFINFO, "-enc", "UTF-8", copy], 120).split("\n"):
            k, sep, v = line.partition(":")
            if sep and k in ("Title", "Subject", "Keywords") and v.strip():
                info[k] = " ".join(v.split())
    except (OSError, subprocess.SubprocessError) as e:   # the text alone is still worth indexing
        C.log_event("pdfinfo-failed", error=str(e)[:200])
    return text, info


def producer(kind, ctx=None):
    """The producer of the text this reader makes for a kind, as a text record names one (docs/contracts.md 1.1):
    "pdf" is pdftotext, with pdfinfo's metadata lines as an engine; "office" is textutil. Each tool's version is read
    once per run (ctx.staging names the run; no ctx: on every call), never per file: pdftotext and pdfinfo print
    theirs for -v, and textutil, which prints none, has the system's (derived.system_version). A read that names no
    version is tried again, up to three times a run (derived.once_per_run). None for any other kind, and None while
    any of the kind's versions can't be read: a producer the run can't name isn't recorded, so one failed read never
    looks like a new version (check() reads the same way)."""
    from hayfind import derived as D
    run = str(ctx.staging) if ctx is not None and getattr(ctx, "staging", None) else None
    if kind == "pdf":
        p = {"tool": "pdftotext", "route": "layer", "packs": [],
             "tool_version": D.once_per_run(run, ("pdftotext", PDFTOTEXT), lambda: D.tool_version(PDFTOTEXT)),
             "engines": {"pdfinfo": D.once_per_run(run, ("pdfinfo", PDFINFO), lambda: D.tool_version(PDFINFO))}}
    elif kind == "office":
        p = {"tool": "textutil", "route": "layer", "packs": [], "engines": {},
             "tool_version": D.once_per_run(run, ("textutil", TEXTUTIL), D.system_version)}
    else:
        return None
    if p["tool_version"] is None or any(v is None for v in p["engines"].values()):
        return None
    return p


def current_producers():
    """{kind: producer} for the converters installed now whose versions can be read: what the next conversion of
    each kind would record (the re-derive gate's check reads it to see a new version before any file changes)."""
    out = {}
    for kind in ("pdf", "office"):
        p = producer(kind)
        if p is not None:
            out[kind] = p
    return out


def eml_text(raw, on_timeout=None):
    """(text with lead lines, {from, to, subject}) from an .eml's bytes; attachments are never read. An HTML body
    whose conversion passes HTML_SECONDS raises TimeoutError, or, given on_timeout, is handed to it and left out:
    the lead lines and the headers stay."""
    msg = email.message_from_bytes(raw, policy=email.policy.default)

    def hdr(name):
        try:
            return " ".join(str(msg.get(name, "") or "").split())
        except Exception:
            return ""

    body = ""
    for pref in (("plain",), ("html",)):
        try:
            part = msg.get_body(preferencelist=pref)
        except Exception:
            part = None
        if part is None:
            continue
        try:
            content = part.get_content()
        except Exception:                                # an unknown charset: decode the bytes ourselves
            payload = part.get_payload(decode=True) or b""
            content = payload.decode("utf-8", "replace")
        if pref == ("html",):
            try:
                content = html_text(content)[0]
            except TimeoutError as e:
                if on_timeout is None:
                    raise
                on_timeout(e)
                content = ""
        if content.strip():
            body = content
            break
    meta = {"from": hdr("From"), "to": hdr("To"), "subject": hdr("Subject")}
    lead = "From: %s\nTo: %s\nDate: %s\nSubject: %s" % (meta["from"], meta["to"], hdr("Date"), meta["subject"])
    return lead + "\n\n" + body.strip(), meta

# ------------------------------------------------------------------ chunks and docs

def _one_line(s, cap=200):
    return " ".join((s or "").split())[:cap]


def chunks_for(rel, kind, text, sub, date):
    """ChunkIns: md and txt split on headings then windows; everything else windows under one header."""
    out = []
    if kind in ("md", "txt"):
        for section, body in C.heading_chunks(text):
            header = "File: %s" % rel + (" › %s" % section if section else "")
            for piece in C.windows(body):
                out.append(header + "\n" + piece)
    else:
        header = "File: %s" % rel + (" › %s" % sub if sub else "")
        body = text.strip()
        out = [header + "\n" + p for p in C.windows(body)] if body else [header]
    return [C.ChunkIn(i, t, date) for i, t in enumerate(out)]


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


def read_doc(p, rel, st, ctx, known_hash=None):
    """A Doc (or KeyOnly when the bytes hash as before) for one file. Raises G.Evicted, G.Refused, OSError,
    subprocess errors; the caller decides what each means."""
    ext = os.path.splitext(rel)[1].lower()
    kind = KIND[ext]
    doc_id = "file:" + rel
    key = "%d:%d" % (st.st_mtime_ns, st.st_size)
    date = C.zone_date(st.st_mtime)
    born = C.parse_ts(min(getattr(st, "st_birthtime", st.st_mtime), st.st_mtime)).isoformat(timespec="seconds")
    extra = {"folder": C.nfc(os.path.dirname(rel)), "ext": ext[1:]}
    title, sub = "", ""
    if kind in ("pdf", "office"):
        copy, chash = stage_copy(p, ctx, ext)
        try:
            if known_hash and chash == known_hash:
                return KeyOnly(doc_id, key, date, date)
            try:
                if kind == "pdf":
                    text, info = pdf_text(copy)
                    if info.get("Title"):
                        extra["pdf_title"] = info["Title"]
                        title = sub = _one_line(info["Title"])
                    lead = "\n".join("%s: %s" % (k, info[k]) for k in ("Subject", "Keywords") if info.get(k))
                    if len(text.strip()) < MIN_PDF_TEXT:
                        ctx.stats["pdf_no_text"] += 1
                        text = ""
                    elif lead:
                        text = lead + "\n\n" + text
                else:
                    text = office_text(copy)
                from hayfind import derived as D
                D.made_by(doc_id, chash, kind, producer(kind, ctx))   # the collector records which tool made it
            except (OSError, subprocess.SubprocessError) as e:     # the converter, not the read, failed
                ctx.stats["errors"] += 1
                C.log_event("convert-failed", path=rel, error=str(e)[:300])
                text = ""
                from hayfind import derived as D
                D.failed(doc_id, chash, kind)                      # no producer made it: none is recorded
        finally:
            _unlink(copy)
    else:
        raw = G.safe_read_bytes(p)
        chash = C.sha256_bytes(raw)
        if known_hash and chash == known_hash:
            return KeyOnly(doc_id, key, date, date)

        def timed_out(e):                                # the HTML conversion ran out of time: counted and logged
            ctx.stats["errors"] += 1
            C.log_event("convert-failed", path=rel, error=str(e)[:300])
        try:
            if kind == "eml":
                text, meta = eml_text(raw, on_timeout=timed_out)   # an HTML body past the limit: the headers only
                for k in ("from", "to", "subject"):
                    if meta[k]:
                        extra["eml_" + k] = meta[k]
                title = sub = _one_line(meta["subject"])
            else:
                # Universal newlines, as corpus.py's read_text gives it: a CRLF or CR file must chunk exactly as
                # the model benchmark measured, without \r in the stored text.
                text = raw.decode("utf-8", "replace").replace("\r\n", "\n").replace("\r", "\n")
                if kind == "html":
                    text, t = html_text(text)
                    title = sub = _one_line(t)
                else:
                    title = _one_line(_first_heading(text))
        except TimeoutError as e:                        # an HTML file past the limit: the file's header only
            timed_out(e)
            text, title, sub = "", "", ""
    text = text[:MAX_CHARS]
    ws = [] if os.path.isabs(rel) else C.ws_tags_for(rel)     # folder tags are the first root's folders only
    return C.Doc(doc_id=doc_id, source="file", title=title or os.path.basename(rel), date=date,
                 date_last=date, path=rel, content_hash=chash, source_key=key,
                 chunks=chunks_for(rel, kind, text, sub, date), ws=ws, extra=extra, born=born,
                 gaps=heading_gaps(text) if kind in ("md", "txt") else [])


def documents_of(index, kind):
    """The doc_ids of this reader's documents of a kind ("pdf", "office"), by their extension: the re-derive queue
    takes the ones no doc_producer row names (made before producers were recorded, or whose conversion failed)."""
    exts = tuple(e for e, k in KIND.items() if k == kind)
    if not exts:
        return []
    return [d for (d,) in index.execute("SELECT doc_id FROM documents WHERE source='file'")
            if os.path.splitext(d)[1].lower() in exts]


def rederive(doc_id, staging):
    """The re-derive gate's way back to one document (derived.py): its file made again with the converters installed
    now, exactly as read_doc makes it and never a KeyOnly, its producer handed over with derived.made_by (or
    derived.failed). None when the file is gone or the walk wouldn't read it any more: another kind, claimed by
    another reader, hidden or under a hidden folder, under a SKIP_DIRS folder (with the profile's exclude.dir_names;
    in any letter case and Unicode form, by the keys walk() compares with: guard.skip_names), below a symlinked
    folder (the walk never goes through one, whatever it points to), a symlink whose target leaves the root or sits
    in such a place (guard.link_target_skipped) or on another volume than the root (guard.link_target_stop),
    excluded by guard.excluded where the guard has it, or refused by the guard;
    derived.Unavailable when it is there but can't be read now (a cloud placeholder, a symlink whose target sits in
    an evicted folder or in a folder the walk may not search or list, a failing read, a refused root). A symlink is
    judged by its target, as the walk judges it: refused before its way is looked at, and once the walk's stops let
    it through, the target's own lstat decides (gone, or no folder where one on its way was: None; EDEADLK or
    dataless: not on disk; any other failure, EACCES and EPERM among them: unavailable, as for a plain file), and
    its size and stat are the target's, so it is made with the key collect stores for it. A later root's document
    (its id an absolute path) is made under that root, as _walk_root names it (_root_of)."""
    from hayfind import derived as D
    import collections
    if not doc_id.startswith("file:"):
        return None
    rel = C.nfc(doc_id[len("file:"):])
    root, sub = _root_of(rel)
    if root is None:
        return None                                      # no root's walk names it so
    parts = sub.split("/")
    if not sub or sub.startswith("/") or ".." in parts or not _want(parts[-1]) or claimed(rel):
        return None
    skip = G.skip_names(SKIP_DIRS)                       # folded once, for this compare and a link's target alike
    if any(p.startswith(".") for p in parts) or any(p in skip for p in parts[:-1]):
        return None                                      # walk() never lists it
    path = os.path.join(root, sub)
    try:
        G.check_root(root)
    except G.Refused as e:
        raise D.Unavailable("refused root: %s" % e.reason)
    excluded = getattr(G, "excluded", None)              # the profile's exclude.paths and marker file, once walk has them
    if G.refuse_deep(path, on_disk=True) or (excluded is not None and excluded(path)):
        return None
    folder = root
    for name in parts[:-1]:                              # walk() never lists anything below a symlinked folder
        folder = os.path.join(folder, name)
        try:
            if stat.S_ISLNK(os.lstat(folder).st_mode):
                return None
        except FileNotFoundError:
            return None
        except OSError as e:
            raise D.Unavailable("%s: %s" % (type(e).__name__, e))
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        return None
    except OSError as e:
        raise D.Unavailable("%s: %s" % (type(e).__name__, e))
    if stat.S_ISLNK(st.st_mode):                         # a link: made again only where the walk reads its target
        try:
            real = C.nfc(G._resolve(path))
        except G.Refused:
            return None
        rroot = _resolved(root)
        if not G._under(real, rroot) or G.link_target_skipped(real, rroot, skip):
            return None
        if G.refuse_deep(real, on_disk=True):
            return None                                  # refused as the walk refuses it, before its way is looked at
        try:
            stop = G.link_target_stop(real, rroot, os.lstat(root).st_dev)   # the walk's root's volume
        except OSError as e:
            raise D.Unavailable("%s: %s" % (type(e).__name__, e))
        if stop == "evicted":
            raise D.Unavailable("not on disk")
        if stop == "unlisted":
            raise D.Unavailable(stop)                    # the walk keeps it, unread, as it keeps an unlisted folder
        if stop is not None:
            return None                                  # on another volume, or gone: the walk wouldn't read it
        try:
            st = os.lstat(real)                          # the target itself, as the walk judges it
        except (FileNotFoundError, NotADirectoryError):
            return None                                  # a dangling link: the walk drops it
        except OSError as e:
            if G._LSTAT_STOPS.get(e.errno) == "evicted":
                raise D.Unavailable("not on disk")
            raise D.Unavailable("%s: %s" % (type(e).__name__, e))   # as for a plain file whose lstat fails so
    if C.is_dataless(st):
        raise D.Unavailable("not on disk")
    if _too_big(KIND[os.path.splitext(rel)[1].lower()], st.st_size):
        return None                                      # scan() never reads it either
    ctx = C.ScanCtx(full=True, known={}, stats=collections.Counter(), staging=Path(staging))
    try:
        return read_doc(path, rel, st, ctx, None)
    except FileNotFoundError:
        return None
    except G.Evicted:
        raise D.Unavailable("not on disk")
    except G.Refused:
        return None                                      # the guard refuses this file now: the walk would too
    except (OSError, subprocess.SubprocessError, ValueError, LookupError) as e:
        raise D.Unavailable("%s: %s" % (type(e).__name__, str(e)[:200]))


def _root_of(rel):
    """(root, path below it) for a document's path as _walk_root names it: the first root for a relative path;
    for an absolute one, the later root whose walk yields it, as long as no earlier root reads it (the later root
    at or inside an earlier one, or the file under an earlier one, as spelled or once links are resolved).
    (None, None) when no root's walk would name it so."""
    if not rel.startswith("/"):
        return _root(), rel
    if os.path.normpath(rel) != rel:
        return None, None
    roots = _roots()
    for i in range(1, len(roots)):
        root = roots[i]
        if rel == root or not G._under(rel, root):
            continue
        rroot = _resolved(root)
        loc = os.path.join(rroot, os.path.relpath(rel, root))
        for a, b in [(r, _resolved(r)) for r in roots[:i]]:
            if G._under(root, a) or G._under(rroot, b) or G._under(rel, a) or G._under(loc, b):
                return None, None                        # an earlier root reads it, or the walk leaves it to one
        return root, C.nfc(os.path.relpath(rel, root))
    return None, None


def _too_big(kind, size):
    if kind in ("md", "txt", "html"):
        return size > MAX_TEXT_BYTES
    if kind == "eml":
        return size > MAX_EML_BYTES
    return size > MAX_BINARY_BYTES


def _want(name):
    return os.path.splitext(name)[1].lower() in EXTS and not name.startswith("~$")   # no Office lock files


def _resolved(path):
    """`path` with its links resolved by the guard (NFC); the path as it is when the guard refuses it (the walk
    refuses it again, and reads nothing)."""
    try:
        return C.nfc(G._resolve(path))
    except G.Refused:
        return path


def _walk_root(root, ctx, earlier=(), first=True):
    """(rel, path, stat) for every file this reader would take under one root, through guard.walk with its
    extensions and skip rules. A file of the first root is named by its path relative to it; a file of a later
    root by its absolute path, so two roots never give one id. A file at or below an earlier root, as spelled or
    once links are resolved (a root inside another, or one reached through a link), is left to that root; a
    later root that is, or lies inside, an earlier one yields nothing."""
    before = [(r, _resolved(r)) for r in earlier]
    rroot = _resolved(root) if before else root
    if before and any(G._under(root, a) or G._under(rroot, b) for a, b in before):
        return                                           # read whole by an earlier root
    for p, st in G.walk(root, ctx, skip_dirs=SKIP_DIRS, want=_want):
        if before:
            loc = os.path.join(rroot, os.path.relpath(p, root))   # where it is: the walk follows no folder link
            if any(G._under(p, a) or G._under(loc, b) for a, b in before):
                continue
        rel = C.nfc(os.path.relpath(p, root)) if first else C.nfc(os.path.normpath(p))
        if claimed(rel):
            continue
        yield rel, p, st


class _Absolute(object):
    """One of a ctx's prefix sets as a later root's walk adds to it: each root-relative prefix is stored as the
    absolute path it names ("" is the root itself), the namespace that root's documents are named in."""

    def __init__(self, target, root):
        self._target, self._root = target, root

    def _abs(self, r):
        return C.nfc(os.path.join(self._root, r)) if r else self._root

    def add(self, r):
        self._target.add(self._abs(r))

    def __contains__(self, r):
        return self._abs(r) in self._target


class _RootCtx(object):
    """What guard.walk is handed for a later root: the run's counters, and its prefix sets with every prefix
    stored absolute, so one root's unlisted, evicted or excluded folder never stands for another root's."""

    def __init__(self, ctx, root):
        self.stats = ctx.stats
        self.unlisted = _Absolute(ctx.unlisted, root)
        self.evicted_dirs = _Absolute(ctx.evicted_dirs, root)
        ex = getattr(ctx, "excluded", None)
        if ex is None:
            ex = set()
            try:
                ctx.excluded = ex
            except AttributeError:
                pass
        self.excluded = _Absolute(ex, root)
        links = getattr(ctx, "unlisted_links", None)
        if links is None:
            links = set()
            try:
                ctx.unlisted_links = links
            except AttributeError:
                pass
        self.unlisted_links = _Absolute(links, root)


def _candidates(ctx):
    roots = _roots()
    for i, root in enumerate(roots):
        for item in _walk_root(root, ctx if i == 0 else _RootCtx(ctx, root), roots[:i], i == 0):
            yield item


def _sample(items, limit):
    """--limit: a spread over the kinds (md/txt, html, pdf, office, eml) rather than the first N walked,
    so a smoke sample of 30 holds PDFs, a docx and an eml when the tree has them."""
    groups = {}
    for it in items:
        k = KIND[os.path.splitext(it[0])[1].lower()]
        groups.setdefault("md" if k == "txt" else k, []).append(it)
    out, order = [], [groups[k] for k in ("pdf", "office", "eml", "html", "md") if k in groups]
    i = 0
    while len(out) < limit and any(i < len(g) for g in order):
        for g in order:
            if i < len(g) and len(out) < limit:
                out.append(g[i])
        i += 1
    return out


def scan(ctx):
    known_hash = getattr(ctx, "known_hash", {}) or {}
    items = _candidates(ctx)
    if ctx.limit:
        items = _sample(list(items), ctx.limit)
    for rel, p, st in items:
        if C.deadline_passed(ctx.deadline):
            return
        doc_id = "file:" + rel
        kind = KIND[os.path.splitext(rel)[1].lower()]
        if C.is_dataless(st):
            yield C.EvictedDoc(doc_id, rel)
            continue
        if _too_big(kind, st.st_size):
            ctx.stats["too_big"] += 1
            continue
        key = "%d:%d" % (st.st_mtime_ns, st.st_size)
        if not ctx.full and ctx.known.get(doc_id) == key:
            yield C.Seen(doc_id)
            continue
        try:
            yield read_doc(p, rel, st, ctx, None if ctx.full else known_hash.get(doc_id))
        except G.Evicted:
            yield C.EvictedDoc(doc_id, rel)
        except G.Refused as e:
            ctx.stats["refused"] += 1
            C.log_event("refused", path=rel, reason=e.reason)
        except (OSError, subprocess.SubprocessError, ValueError, LookupError) as e:
            ctx.stats["errors"] += 1                     # kept as it was, never dropped for an error
            C.log_event("read-error", source="file", path=rel, error=str(e)[:300])
            if doc_id in ctx.known:
                yield C.Seen(doc_id)


# ------------------------------------------------------------------ the reader's spec

def _root():
    """The first folder this reader walks: the profile's first root as common reads it (its environment
    override when set, else roots[0], else a folder that never exists, so nothing is read or deleted). Read at
    call time, so a test that moves it is followed."""
    return str(C.FIRST_ROOT)


def _roots():
    """Every folder this reader walks, in the profile's order: _root(), then the profile's other roots, each
    once (absolute, normalised, NFC)."""
    out = []
    for r in [_root()] + [str(p) for p in C.ROOT_PATHS[1:]]:
        r = os.path.normpath(os.path.abspath(C.nfc(r)))
        if r not in out:
            out.append(r)
    return out


def configured():
    """True when the profile (or its environment override) names at least one root."""
    return os.path.normpath(_root()) != os.path.normpath(str(C.NO_ROOT))


PROBE_LOOKS = 50           # files the probe looks at before it settles (an evicted tree yields many it can't read)
_WORST = ("denied", "missing", "evicted", "ok")


def probe(source, fresh=False, stats=None):
    """The access check's real read, under every root. The first root decides alone when it is denied (a lost
    permission); when no root can be read, the worst answer (denied, then missing) is the answer. Otherwise a
    later root (or the first) that is missing or can't be listed is left out: counted roots_unreachable in stats,
    logged with its status, and the worst answer of the roots that could be read is the answer (evicted, else
    ok), so the others are collected and that root's documents are kept (the scan finds it unlisted). No root
    configured at all is "missing" (collect then skips the source: nothing to read, nothing deleted)."""
    roots = _roots()
    answers = [_probe_root(root, roots[:i], i == 0) for i, root in enumerate(roots)]
    bad = [i for i, a in enumerate(answers) if a in ("denied", "missing")]
    if answers[0] == "denied" or len(bad) == len(answers):
        return _worst(answers)
    for i in bad:
        C.log_event("root-unreachable", root=roots[i], status=answers[i], first=(i == 0))
    if bad and stats is not None:
        stats["roots_unreachable"] += len(bad)
    return _worst([a for i, a in enumerate(answers) if i not in bad])


def _worst(answers):
    worst = "ok"
    for a in answers:
        if _WORST.index(a) < _WORST.index(worst):
            worst = a
    return worst


def _probe_root(root, earlier, first):
    """One root: "missing" or "denied" when the folder itself isn't there or can't be listed; else one real
    read, of the profile's tags.marker_file at the root when it names one that is there, else of the first
    file this reader would take (its own walk: extensions, skip rules, exclusions, any depth). That read
    decides, ok or denied; a cloud placeholder (or a file gone since it was listed) is passed over for the
    next. A folder that lists but holds nothing readable is "ok" (there is nothing to read yet); one whose
    files are all placeholders is "evicted"."""
    import collections
    from hayfind import collect as L
    status = L.root_status(root)
    if status != "ok":
        return status
    evicted = False
    if C.TAG_MARKER:
        m = os.path.join(root, C.TAG_MARKER)
        if os.path.lexists(m) and not G.excluded(m):
            got = _read(L, m)
            if got in ("ok", "denied"):
                return got
            evicted = evicted or got == "evicted"
    ctx = C.ScanCtx(full=False, known={}, stats=collections.Counter(), staging=C.P.staging)
    looks = 0
    for _rel, p, st in _walk_root(root, ctx, earlier, first):
        looks += 1
        got = "evicted" if C.is_dataless(st) else _read(L, p)
        if got in ("ok", "denied"):
            return got
        evicted = evicted or got == "evicted"
        if looks >= PROBE_LOOKS:
            break
    if "" in ctx.unlisted:
        return "denied"
    if "" in ctx.evicted_dirs or evicted:
        return "evicted"
    return "ok"


def _read(L, path):
    """collect's one real read of a file; a file the guard refuses (a link that leaves the root, say) proves
    nothing either way."""
    try:
        return L._read_status(path)
    except G.Refused:
        return "refused"


from hayfind.registry import ReaderSpec  # noqa: E402

READER = ReaderSpec(
    name="file", scan=scan, aliases=("files",), label="File", header_prefix="File: ",
    extra_keys=("folder", "ext", "pdf_title", "eml_from", "eml_to", "eml_subject"), grouped=True, order=10,
    probe=probe, permissions=("full_disk_access",), others_words=True, named_places=tuple(_roots()),
    stat_keys=("pdf_no_text", "too_big"), withheld_title="path")
