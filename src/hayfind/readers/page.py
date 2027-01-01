"""page.py: a web page's text, title and links (.html, .htm), in a reader's own process.

markup.html_text makes the text. The bytes are read as UTF-8 whatever the page says of itself, or as UTF-16
or UTF-32 when they are that (charset.plain), and every line break as a plain one, so that a page with Windows' line
breaks gives the same pieces.

stdlib only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

from hayfind import cuts
from hayfind.readers import charset, child, markup, watch

FOREVER = float("inf")


def text(path):
    with open(path, "rb") as f:
        return of(charset.plain(f.read()).replace("\r\n", "\n").replace("\r", "\n"))


def of(html):
    """The same of a page's text, for one that lies in another file (saved.py)."""
    links, shown = [], []
    with watch.Watch() as w:
        got, whole = w.within(markup.HTML_SECONDS, markup.html_text, html, links, shown, FOREVER)
    if not whole:
        return child.Text(late=True)
    return child.Text(cuts.text(got[0], child.MAX_TEXT), got[1], (), links, shown)
