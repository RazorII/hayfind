"""fetched.py: a page fetched from the web as markdown-ish text, with its title, in a reader's own process.

Pages that conversations linked, not the .html files in a folder: those are page.py's, and have other rules (every block
as a line, the links kept). The network is never this process's business: fetch.py writes what the site sent to a file,
and the file's "name" is the Content-Type the site gave it, which says the charset and whether it is HTML at all.

stdlib only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import re
from html.parser import HTMLParser

from hayfind.readers import child, watch
from hayfind.readers.decode import decode_text

HTML_SECONDS = 10                   # a page's conversion stops here; a real 2 MB page takes about 0.1 s


def decode(body, content_type):
    """The page's text: the charset the header names, else a <meta> one, else UTF-8 (decode.decode_text)."""
    m = re.search(r"charset=[\"']?([A-Za-z0-9._:-]+)", content_type or "", re.I)
    cs = m.group(1) if m else None
    if not cs:
        m = re.search(rb"<meta[^>]+charset=[\"']?([A-Za-z0-9._:-]+)", body[:4096], re.I)
        cs = m.group(1).decode("ascii", "replace") if m else "utf-8"
    return decode_text(body, cs)


class _HtmlText(HTMLParser):
    """HTML to markdown-ish text: headings as #, list items as -, one blank line between blocks; scripts, styles,
    the head, navigation, footers and the like left out."""

    SKIP = frozenset(("script", "style", "noscript", "template", "svg", "head", "nav", "footer", "aside", "button",
                      "select", "iframe", "canvas", "object"))
    BLOCK = frozenset(("p", "div", "section", "article", "main", "header", "br", "hr", "li", "ul", "ol", "tr", "table",
                       "pre", "blockquote", "dd", "dt", "dl", "figcaption", "figure", "h1", "h2", "h3", "h4", "h5",
                       "h6"))

    def __init__(self):
        HTMLParser.__init__(self, convert_charrefs=True)
        self.blocks, self.cur, self.prefix = [], [], ""
        self.skip, self.pre = 0, 0
        self.title, self.in_title, self.title_parts = None, False, []

    def handle_starttag(self, tag, attrs):
        if tag == "title":
            self.in_title = True
            return
        if tag == "body":
            self.skip = 0                        # an unclosed <head> never hides the page
            return
        if tag in self.SKIP:
            self.skip += 1
            return
        if self.skip:
            return
        if tag in self.BLOCK:
            self._flush()
        if len(tag) == 2 and tag[0] == "h" and tag[1] in "123456":
            self.prefix = "#" * int(tag[1]) + " "
        elif tag == "li":
            self.prefix = "- "
        elif tag == "pre":
            self.pre += 1

    def handle_startendtag(self, tag, attrs):
        if tag in ("br", "hr") and not self.skip:
            self._flush()

    def handle_endtag(self, tag):
        if tag == "title":
            if self.in_title and self.title is None:
                self.title = " ".join("".join(self.title_parts).split())
            self.in_title = False
            return
        if tag in self.SKIP:
            self.skip = max(0, self.skip - 1)
            return
        if self.skip:
            return
        if tag in self.BLOCK:
            self._flush()
        if tag == "pre":
            self.pre = max(0, self.pre - 1)

    def handle_data(self, data):
        if self.in_title:
            self.title_parts.append(data)
        elif not self.skip:
            self.cur.append(data)

    def _flush(self):
        text = "".join(self.cur)
        self.cur = []
        text = text.strip("\n") if self.pre else " ".join(text.split())
        if text.strip():
            self.blocks.append(self.prefix + text)
        self.prefix = ""

    def result(self):
        self._flush()
        body = "\n\n".join(self.blocks)
        title = self.title or next((b[2:] for b in self.blocks if b.startswith("# ")), "")
        return title, body


def html_to_text(html):
    """(title, markdown) of an HTML page."""
    p = _HtmlText()
    try:
        p.feed(html)
        p.close()
    except Exception:                          # a page too broken to parse to its end (3.9's parser raises
        pass                                   # NotImplementedError on some): keep what was read
    return p.result()


def _read(body, content_type):
    text = decode(body, content_type)
    if content_type.split(";")[0].strip().lower() == "text/plain":
        return "", text.strip()
    return html_to_text(text)


def text(path, content_type):
    with open(path, "rb") as f:
        body = f.read()
    with watch.Watch() as w:
        got, whole = w.within(HTML_SECONDS, _read, body, content_type)
    return child.Text(got[1], got[0]) if whole else child.Text(late=True)
