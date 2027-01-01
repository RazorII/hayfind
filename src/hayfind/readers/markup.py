"""markup.py: the text of a web page and of a mail.

Apart from the files reader, so that a reader's child process can use them (page.py, mail.py): nothing here loads common,
which reads the profile. They call these with limits of their own.

The email package is loaded by the first mail, never for a page: it takes longer than most pages do.

stdlib only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import base64
import re
import time
from html.parser import HTMLParser

from hayfind.readers.decode import decode_text

HTML_SECONDS = 10                   # an HTML conversion stops here; a real 2 MB page takes about 0.1 s
MAX_HEADER = 10_000                 # a longer mail header is left as the email package reads it
_ENCODED_WORD = re.compile(r"=\?([^?\s]+)\?[bq]\?[^?]*\?=", re.I)
_ENCODED_WORDS = re.compile(_ENCODED_WORD.pattern + r"(?:\s+=\?\1\?[bq]\?[^?]*\?=)*", re.I)   # one charset's, in a row


def _lines(text):
    return [" ".join(x.split()) for x in text.split("\n")]


class _Enough(Exception):
    """As many letters as the caller keeps."""


class _HTMLText(HTMLParser):
    SKIP = {"script", "style"}
    BLOCK = {"p", "div", "br", "li", "tr", "td", "th", "h1", "h2", "h3", "h4", "h5", "h6", "section",
             "article", "header", "footer", "table", "ul", "ol", "pre", "blockquote", "hr", "dt", "dd"}

    PIECE = 65_536                                       # characters looked at in one go when `most` is given

    def __init__(self, seconds, clock, most=None):
        super().__init__(convert_charrefs=True)
        self.out, self.title, self.skip, self.in_title = [], [], 0, False
        self.links, self.shown = [], []                  # href values, and the words links show: for mentions
        self._from = None                                # where in `out` the words of the link it is in begin
        self.seconds, self.clock = seconds, clock
        self.deadline = clock() + seconds
        self.most = most

    def _tick(self):
        # The parser calls back at least once per step, so this bounds a document whatever its shape.
        if self.clock() > self.deadline:
            raise TimeoutError("timed out after %d seconds" % self.seconds)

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
        if self.in_title:
            self.title.append(data)
        elif self.most is None:
            self.out.append(data)
        else:
            for i in range(0, len(data), self.PIECE):
                piece = data[i:i + self.PIECE]
                self.out.append(piece)
                self.most -= sum(map(len, piece.split()))    # spaces may go, so only the letters count
                if self.most <= 0:
                    raise _Enough()

    def handle_comment(self, data):
        self._tick()

    def handle_decl(self, decl):
        self._tick()

    def handle_pi(self, data):
        self._tick()

    def unknown_decl(self, data):
        self._tick()


def html_text(html, links=None, shown=None, seconds=HTML_SECONDS, clock=time.monotonic, most=None):
    """(text, title) from HTML, script and style dropped, one line per block; its href values go to the list `links`,
    the words its links show to `shown`, as they stand in the text. Given `most`, it stops once the text has so many
    letters: the first `most` characters are the ones the whole page would give.
    Raises TimeoutError when the parse takes longer than `seconds`: the standard parser takes time growing with the
    square of the length on some broken input on Python 3.9 (a crafted 2 MB page would take hours), so no page holds the
    job up longer."""
    p = _HTMLText(seconds, clock, most)
    try:
        p.feed(html)
        p.close()
    except TimeoutError:
        raise
    except Exception:                                    # a broken page still gives what was parsed; or _Enough
        pass
    if links is not None:
        links += p.links
    if shown is not None:
        shown += p.shown
    text = re.sub(r"\n{3,}", "\n\n", "\n".join(_lines("".join(p.out)))).strip()
    return text, " ".join("".join(p.title).split())


def _words(m):
    """One charset's encoded words in a row: ([(bytes, charset)], the charset, the text decode_text reads in them)."""
    from email.header import decode_header
    parts = [decode_header(w.group(0))[0] for w in _ENCODED_WORD.finditer(m.group(0))]
    charset = parts[0][1].split("*")[0]                  # RFC 2231 lets a language follow it: windows-874*th
    return parts, charset, decode_text(b"".join(raw for raw, _ in parts), charset)


def _reread(m):
    """One charset's encoded words in a row, as one UTF-8 word of what decode_text reads in them together: a
    letter may be split between two, and the email package decodes each alone, under the names Python knows. As they
    are where that gives the same letters: Python 3.9 keeps the space between two words of a sender's name."""
    parts, charset, text = _words(m)
    try:
        if "".join(raw.decode(charset) for raw, _ in parts) == text:
            return m.group(0)
    except (LookupError, ValueError):
        pass
    return "=?utf-8?B?%s?=" % base64.b64encode(text.encode("utf-8")).decode("ascii")


def _header(msg, name, longest):
    """A header as the email package reads it, its encoded words read by _reread first: the package still parses it,
    so a sender's name keeps the quotes it needs."""
    raw = next((v for k, v in msg.raw_items() if k.lower() == name.lower()), "")
    try:
        if len(raw) <= longest:
            return str(msg.policy.header_fetch_parse(name, _ENCODED_WORDS.sub(_reread, raw)))
    except Exception:                                    # a broken encoded word: what the package makes of it
        pass
    try:
        return str(msg.get(name, "") or "")
    except Exception:
        return ""


class PlainHeader(str):
    """A header the email package doesn't read, as a text in one line, its encoded words read. The package asks a
    Content-Disposition for `content_disposition`; everything else it finds in the text itself."""

    def __new__(cls, value):
        def said(m):
            try:
                return _words(m)[2]
            except RecursionError:                       # not over a word: over all that stands open (mail.py's _deep)
                raise
            except Exception:                            # a broken encoded word stays as it is written
                return m.group(0)
        value = value.encode("utf-8", "surrogateescape").decode("utf-8", "replace")
        return super().__new__(cls, " ".join(_ENCODED_WORDS.sub(said, " ".join(value.split())).split()))

    @property
    def content_disposition(self):
        return self.split(";")[0].strip().lower()


def _parsed(raw):
    import email.policy
    return email.message_from_bytes(raw, policy=email.policy.default)


def _content(part):
    """The text of a mail's part, "" when the package can't undo its encoding."""
    try:
        charset = part.get_content_charset("ascii")
    except Exception:
        charset = "ascii"
    try:
        raw = part.get_payload(decode=True) or b""
    except Exception:
        return ""
    return decode_text(raw, charset)


def eml_text(raw, on_timeout=None, html=html_text, longest=MAX_HEADER, parsed=_parsed):
    """(text with lead lines, {from, to, subject}) from an .eml's bytes; attachments are never read. An HTML body
    whose conversion (`html`) takes too long raises TimeoutError, or, given on_timeout, is handed to it and left out:
    the lead lines and the headers stay. A header over `longest` characters is left as the email package reads it.
    `parsed` makes the package's message of `raw`, which can then be anything it knows the mail by."""
    msg = parsed(raw)

    def hdr(name):
        return " ".join(_header(msg, name, longest).split())

    body = ""
    for pref in (("plain",), ("html",)):
        try:
            part = msg.get_body(preferencelist=pref)
        except Exception:
            part = None
        if part is None:
            continue
        content = _content(part)
        if pref == ("html",):
            try:
                content = html(content)[0]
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
