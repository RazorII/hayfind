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

import base64
import collections
import contextlib
import email
import email.header
import email.policy
import errno
import fnmatch
import hashlib
import json
import os
import re
import sqlite3
import stat
import subprocess
import tempfile
import time
from dataclasses import dataclass
from html.parser import HTMLParser
from pathlib import Path

from hayfind import common as C
from hayfind import guard as G
from hayfind import locations as L
from hayfind import statefolder as SF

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
MAX_HEADER = 10_000                 # a longer mail header is left as the email package reads it
_ENCODED_WORD = re.compile(r"=\?([^?\s]+)\?[bq]\?[^?]*\?=", re.I)
_ENCODED_WORDS = re.compile(_ENCODED_WORD.pattern + r"(?:\s+=\?\1\?[bq]\?[^?]*\?=)*", re.I)   # one charset's, in a row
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


def _lines(text):
    return [" ".join(x.split()) for x in text.split("\n")]


class _HTMLText(HTMLParser):
    SKIP = {"script", "style"}
    BLOCK = {"p", "div", "br", "li", "tr", "td", "th", "h1", "h2", "h3", "h4", "h5", "h6", "section",
             "article", "header", "footer", "table", "ul", "ol", "pre", "blockquote", "hr", "dt", "dd"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out, self.title, self.skip, self.in_title = [], [], 0, False
        self.links, self.shown = [], []                  # href values, and the words links show: for mentions
        self._from = None                                # where in `out` the words of the link it is in begin
        self.deadline = _mono() + HTML_SECONDS

    def _tick(self):
        # The parser calls back at least once per step, so this bounds a document whatever its shape.
        if _mono() > self.deadline:
            raise TimeoutError("timed out after %d seconds" % HTML_SECONDS)

    def handle_starttag(self, tag, attrs):
        self._tick()
        links = [v for k, v in attrs if k == "href" and v]
        self.links += links
        if tag == "a":
            self._from = len(self.out) if links else None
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
        elif tag == "a" and self._from is not None:
            self.shown += _lines("".join(self.out[self._from:]))
            self._from = None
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


def html_text(html, links=None, shown=None):
    """(text, title) from HTML, script and style dropped, one line per block; its href values go to the list `links`,
    the words its links show to `shown`, as they stand in the text.
    Raises TimeoutError when the parse takes longer than HTML_SECONDS: the standard parser takes time growing with the
    square of the length on some broken input on Python 3.9 (a crafted 2 MB page would take hours), so no page holds the
    job up longer."""
    p = _HTMLText()
    try:
        p.feed(html)
        p.close()
    except TimeoutError:
        raise
    except Exception:                                    # a broken page still gives what was parsed
        pass
    if links is not None:
        links += p.links
    if shown is not None:
        shown += p.shown
    text = re.sub(r"\n{3,}", "\n\n", "\n".join(_lines("".join(p.out)))).strip()
    return text, " ".join("".join(p.title).split())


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
    """textutil's text of a staged office file. textutil goes by content, not by name: a web page saved as a web
    archive and named .docx is read as a page, and without -noload its pictures and stylesheets are fetched."""
    return _run([TEXTUTIL, "-convert", "txt", "-stdout", "-noload", copy], 60)


# The versions of hayfind's own rules, whole numbers in the producers: raise one when its rules give another text, and
# every document of the kind is read again once (derived.py).
PDF_RULES = "1"          # common.pdf_clean
EML_RULES = "1"          # eml_text, with common.decode_text


def pdf_text(copy):
    """(text, info) from a staged PDF: pdftotext's text and pdfinfo's Title/Subject/Keywords, each through
    common.pdf_clean. No text for a PDF with under MIN_PDF_TEXT characters, counted before the cleaning, which can
    make a text shorter."""
    text = _run([PDFTOTEXT, "-enc", "UTF-8", copy, "-"], 120)
    text = C.pdf_clean(text[:MAX_CHARS]) if len(text.strip()) >= MIN_PDF_TEXT else ""
    info = {}
    try:
        for line in _run([PDFINFO, "-enc", "UTF-8", copy], 120).split("\n"):
            k, sep, v = line.partition(":")
            if sep and k in ("Title", "Subject", "Keywords") and v.strip():
                info[k] = " ".join(C.pdf_clean(v[:MAX_CHARS]).split())
    except (OSError, subprocess.SubprocessError) as e:   # the text alone is still worth indexing
        C.log_event("pdfinfo-failed", error=str(e)[:200])
    return text, info


def producer(kind, ctx=None):
    """The producer of the text this reader makes for a kind, as a text record names one (docs/contracts.md 1.1):
    "pdf" is pdftotext, with pdfinfo's metadata lines and common.pdf_clean's rules as engines; "office" is textutil;
    "eml" is hayfind itself, with no version of its own but its rules' (EML_RULES).
    Each tool's version is read once per run (ctx.staging names the run; no ctx: on every call), never per file:
    pdftotext and pdfinfo print theirs for -v, and textutil, which prints none, has the system's
    (derived.system_version). A read that names no version is tried again, up to three times a run
    (derived.once_per_run). None for any other kind, and None while any of the kind's versions can't be read: a
    producer the run can't name isn't recorded, so one failed read never looks like a new version (check() reads the
    same way)."""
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
        return None
    if p["tool_version"] is None or any(v is None for v in p["engines"].values()):
        return None
    return p


def current_producers():
    """{kind: producer} for the converters installed now whose versions can be read, and for mail: what the next
    conversion of each kind would record (the re-derive gate's check reads it to see a new version before any file
    changes)."""
    out = {}
    for kind in ("pdf", "office", "eml"):
        p = producer(kind)
        if p is not None:
            out[kind] = p
    return out


def _reread(m):
    """One charset's encoded words in a row, as one UTF-8 word of what common.decode_text reads in them together: a
    letter may be split between two, and the email package decodes each alone, under the names Python knows. As they
    are where that gives the same letters: Python 3.9 keeps the space between two words of a sender's name."""
    parts = [email.header.decode_header(w.group(0))[0] for w in _ENCODED_WORD.finditer(m.group(0))]
    charset = parts[0][1].split("*")[0]                  # RFC 2231 lets a language follow it: windows-874*th
    text = C.decode_text(b"".join(raw for raw, _ in parts), charset)
    try:
        if "".join(raw.decode(charset) for raw, _ in parts) == text:
            return m.group(0)
    except (LookupError, ValueError):
        pass
    return "=?utf-8?B?%s?=" % base64.b64encode(text.encode("utf-8")).decode("ascii")


def _header(msg, name):
    """A header as the email package reads it, its encoded words read by _reread first: the package still parses it,
    so a sender's name keeps the quotes it needs."""
    raw = next((v for k, v in msg.raw_items() if k.lower() == name.lower()), "")
    try:
        if len(raw) <= MAX_HEADER:
            return str(msg.policy.header_fetch_parse(name, _ENCODED_WORDS.sub(_reread, raw)))
    except Exception:                                    # a broken encoded word: what the package makes of it
        pass
    try:
        return str(msg.get(name, "") or "")
    except Exception:
        return ""


def eml_text(raw, on_timeout=None):
    """(text with lead lines, {from, to, subject}) from an .eml's bytes; attachments are never read. An HTML body
    whose conversion passes HTML_SECONDS raises TimeoutError, or, given on_timeout, is handed to it and left out:
    the lead lines and the headers stay."""
    msg = email.message_from_bytes(raw, policy=email.policy.default)

    def hdr(name):
        return " ".join(_header(msg, name).split())

    body = ""
    for pref in (("plain",), ("html",)):
        try:
            part = msg.get_body(preferencelist=pref)
        except Exception:
            part = None
        if part is None:
            continue
        content = C.decode_text(part.get_payload(decode=True) or b"", part.get_content_charset("ascii"))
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


def read_doc(p, rel, st, ctx, known_hash=None, rules=None):
    """A Doc (or KeyOnly when the bytes hash as before) for one file. Raises G.Evicted, G.Refused, OSError,
    subprocess errors; the caller decides what each means."""
    ext = os.path.splitext(rel)[1].lower()
    kind = KIND[ext]
    doc_id = "file:" + rel
    key = "%d:%d" % (st.st_mtime_ns, st.st_size)
    date = C.zone_date(st.st_mtime)
    born = C.parse_ts(min(getattr(st, "st_birthtime", st.st_mtime), st.st_mtime)).isoformat(timespec="seconds")
    extra = {"folder": C.nfc(os.path.dirname(rel)), "ext": ext[1:]}
    title, sub, links, shown, whole = "", "", [], [], True
    if kind in ("pdf", "office"):
        copy, chash = stage_copy(p, ctx, ext, rules)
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
                    if not text.strip():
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
                text, whole = "", False
                from hayfind import derived as D
                D.failed(doc_id, chash, kind)                      # no producer made it: none is recorded
        finally:
            _unlink(copy)
    else:
        raw = G.safe_read_bytes(p, rules=rules)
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
                from hayfind import derived as D
                D.made_by(doc_id, chash, kind, producer(kind, ctx))
            else:
                # Universal newlines, as corpus.py's read_text gives it: a CRLF or CR file must chunk exactly as
                # the model benchmark measured, without \r in the stored text.
                text = raw.decode("utf-8", "replace").replace("\r\n", "\n").replace("\r", "\n")
                if kind == "html":
                    text, t = html_text(text, links, shown)
                    title = sub = _one_line(t)
                else:
                    title = _one_line(_first_heading(text))
        except TimeoutError as e:                        # an HTML file past the limit: the file's header only
            timed_out(e)
            text, title, sub, whole = "", "", "", False
    text = text[:MAX_CHARS]
    if whole and getattr(ctx, "mentions", None) is not None:
        ctx.mentions.take(doc_id, kind, chash, text, links, shown)
    ws = [] if os.path.isabs(rel) else C.ws_tags_for(rel)     # folder tags are the first root's folders only
    return C.Doc(doc_id=doc_id, source="file", title=title or os.path.basename(rel), date=date,
                 date_last=date, path=rel, content_hash=chash, source_key=key,
                 chunks=chunks_for(rel, kind, text, sub, date), ws=ws, extra=extra, born=born,
                 gaps=heading_gaps(text) if kind in ("md", "txt") else [])


def kind_of(rel):
    return KIND.get(os.path.splitext(rel)[1].lower())


def _names_again(p, rel, kind, h, ctx, rules):
    """Reads an unchanged file of hash `h` once more for the files it mentions: no piece of its text is made, and no
    producer recorded. One that can't be converted has none until a converter makes its text (mentions.converted). A file
    that is another by now gives nothing: the next run reads it as changed. Raises as read_doc does. Returns whether the
    secret scan reads its text, title or path twice (redact.read_twice): an earlier version's may have read it only as it
    is written, so it has to be made anew (_made_anew)."""
    from hayfind import mentions as M
    from hayfind import redact as X
    text, title, links, shown, how = "", "", [], [], ""
    try:
        if kind == "office":
            copy, now = stage_copy(p, ctx, os.path.splitext(rel)[1].lower(), rules)
            try:
                if now != h:
                    return False
                text = office_text(copy)
            except (OSError, subprocess.SubprocessError) as e:
                raise TimeoutError(str(e))
            finally:
                _unlink(copy)
        else:
            raw = G.safe_read_bytes(p, rules=rules)
            if C.sha256_bytes(raw) != h:
                return False
            text = raw.decode("utf-8", "replace").replace("\r\n", "\n").replace("\r", "\n")
            if kind == "html":
                text, title = html_text(text, links, shown)
    except TimeoutError as e:
        C.log_event("convert-failed", path=rel, error=str(e)[:300])
        text, links, shown, how = "", [], [], M.FAILED
    text = text[:MAX_CHARS]
    ctx.mentions.take("file:" + rel, kind, h, text, links, shown, how)
    return not how and any(X.read_twice(t or "") for t in (rel, title, text))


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
    """The doc_ids of this reader's documents of a kind ("pdf", "office", "eml"), by their extension: the re-derive
    queue takes the ones no doc_producer row names (made before producers were recorded, or whose conversion failed)."""
    exts = tuple(e for e, k in KIND.items() if k == kind)
    if not exts:
        return []
    return [d for (d,) in index.execute("SELECT doc_id FROM documents WHERE source='file'")
            if os.path.splitext(d)[1].lower() in exts]


def rederive(doc_id, staging):
    """The re-derive gate's way back to one document (derived.py): its file made again with the converters installed
    now, exactly as read_doc makes it and never a KeyOnly, its producer handed over with derived.made_by (or
    derived.failed; a mail whose HTML body took too long comes without that body, and as failed, so that it never
    replaces a text that has it). None when the file is gone or the walk wouldn't read it any more under this name:
    another kind, claimed by another reader, or left out, refused or named otherwise by the rules (hayfind.locations),
    or a link whose target the walk stops before (guard.link_read). derived.Unavailable when it is there but can't be
    read now (a cloud placeholder, a link whose target sits in an evicted folder or in one the walk may not search or
    list, a failing read), or its folder is one the guard refuses or isn't there, such as an external disk's: collect
    keeps those documents, so theirs isn't gone. A link is judged by its target, as the walk judges it, and its size
    and stat are the target's, so it is made with the key collect stores for it."""
    from hayfind import derived as D
    if not doc_id.startswith("file:"):
        return None
    rel = C.nfc(doc_id[len("file:"):])
    if not rel or os.path.normpath(rel) != rel or rel.startswith("../") or not _want(os.path.basename(rel)) or (
            claimed(rel)):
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
    a, names = rules._read_names(path, pl, False)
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
    if C.is_dataless(st):
        raise D.Unavailable("not on disk")
    if _too_big(KIND[os.path.splitext(rel)[1].lower()], st.st_size):
        return None                                      # scan() never reads it either
    ctx = C.ScanCtx(full=True, known={}, stats=collections.Counter(), staging=Path(staging))
    try:
        doc = read_doc(path, rel, st, ctx, None, rules)
        if doc.extra["ext"] == "eml" and ctx.stats["errors"]:
            D.failed(doc_id, doc.content_hash, "eml")
        return doc
    except FileNotFoundError:
        return None
    except G.Evicted:
        raise D.Unavailable("not on disk")
    except G.Refused:
        return None                                      # the guard refuses this file now: the walk would too
    except (OSError, subprocess.SubprocessError, ValueError, LookupError) as e:
        raise D.Unavailable("%s: %s" % (type(e).__name__, str(e)[:200]))


def _too_big(kind, size):
    if kind in ("md", "txt", "html"):
        return size > MAX_TEXT_BYTES
    if kind == "eml":
        return size > MAX_EML_BYTES
    return size > MAX_BINARY_BYTES


def _want(name):
    return os.path.splitext(name)[1].lower() in EXTS and not name.startswith("~$")   # no Office lock files


def new_rules():
    """New rules (hayfind.locations) with this reader's SKIP_DIRS: for one run or one request."""
    return C.rules(dir_names=set(SKIP_DIRS) - BUILTIN_SKIP_DIRS)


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
    for start, begin in walks if walks is not None else [(s, None) for s in _starts(rules)]:
        for names, p, st, target in G.walk_files(rules, start, ctx, want=_want, on_skip=skipped, begin=begin,
                                                 other=getattr(ctx, "names", None)):
            for rel in names():
                if told is not None:
                    if rel in told:
                        continue
                    told.add(rel)
                if not claimed(rel):
                    yield rel, p, st, target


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


def _only_in_icloud(ctx, rel, p, st, target):
    """A file that isn't on this Mac is found by its name (readers.names), unless the index has its text from before,
    or it's a link, whose target is listed where it lies."""
    if getattr(ctx, "names", None) is not None and target is None and "file:" + rel not in ctx.known:
        ctx.names.evicted(rel, p, st)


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


def scan(ctx):
    drives = _Drives(ctx, _rules(ctx))
    yield from _scan(ctx)
    drives.after()


def _scan(ctx):
    known_hash = getattr(ctx, "known_hash", {}) or {}
    items = _candidates(ctx)
    if ctx.limit:
        items = _sample(list(items), ctx.limit)
    rules = _rules(ctx)
    targets = ctx.link_targets = {}                      # doc_id -> where its link leads, of unchanged files too
    named = getattr(ctx, "mentions", None)               # mentions.Taker
    again = []                                           # unchanged files nobody took the names out of yet: read last
    for rel, p, st, target in items:
        if C.deadline_passed(ctx.deadline):
            return
        doc_id = "file:" + rel
        if target is not None:
            targets[doc_id] = target
        kind = KIND[os.path.splitext(rel)[1].lower()]
        if C.is_dataless(st):
            _only_in_icloud(ctx, rel, p, st, target)
            yield C.EvictedDoc(doc_id, rel)
            continue
        if _too_big(kind, st.st_size):
            ctx.stats["too_big"] += 1
            continue
        key = "%d:%d" % (st.st_mtime_ns, st.st_size)
        if not ctx.full and ctx.known.get(doc_id) == key:
            yield C.Seen(doc_id)
            if named is not None and named.wants(doc_id, kind, known_hash.get(doc_id)):
                again.append((p, rel, kind, st))
            continue
        try:
            item = read_doc(p, rel, st, ctx, None if ctx.full else known_hash.get(doc_id), rules)
            yield item
            if named is not None:
                yield from named.give()
                if isinstance(item, KeyOnly) and named.wants(doc_id, kind, known_hash.get(doc_id)):
                    again.append((p, rel, kind, st))
        except G.Evicted:
            _only_in_icloud(ctx, rel, p, st, target)
            yield C.EvictedDoc(doc_id, rel)
        except G.Refused as e:
            ctx.stats["refused"] += 1
            C.log_event("refused", path=rel, reason=e.reason)
        except (OSError, subprocess.SubprocessError, ValueError, LookupError) as e:
            ctx.stats["errors"] += 1                     # kept as it was, never dropped for an error
            C.log_event("read-error", source="file", path=rel, error=str(e)[:300])
            if doc_id in ctx.known:
                yield C.Seen(doc_id)
    ctx.all_seen = True
    if ctx.no_more:                                      # not today (collect._Left)
        again = []
    failed = anew = 0
    for p, rel, kind, st in again:
        if C.deadline_passed(ctx.deadline) or ctx.no_more:
            break
        ctx.reread.add("file:" + rel)
        try:
            if _names_again(p, rel, kind, known_hash["file:" + rel], ctx, rules):
                doc = _made_anew(p, rel, kind, st, known_hash["file:" + rel], ctx, rules)
                if doc is None:
                    failed += 1
                else:
                    anew += 1
                    yield doc                            # before its names: they count once its text is stored
        except (G.Evicted, G.Refused, OSError, subprocess.SubprocessError, ValueError, LookupError):
            failed += 1                                  # not now: the next run tries again
            named.give()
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
    for names, p, st, _target in G.walk_files(rules, start, ctx, want=_want):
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
    extra_keys=("folder", "ext", "pdf_title", "eml_from", "eml_to", "eml_subject"), grouped=True, order=10,
    probe=probe, permissions=("full_disk_access",), others_words=True, named_places=_named_places(),
    stat_keys=("pdf_no_text", "too_big"), withheld_title="path", meta_prefix="file:")
