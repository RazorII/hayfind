"""mail.py: a mail's text with its lead lines, and its From, To and Subject (.eml), in a reader's own process.

markup.eml_text makes the text with Python's email package. What the package can't do with one part of a mail costs that
part and nothing else:

  a header it takes over HEADER_SECONDS or HEADER_MEMORY for is kept as it is written, its encoded words read
  (markup.PlainHeader). All headers together have HEADERS_SECONDS; from then on each is kept so. A Content- header, which
  the body depends on, is also kept so when the package raises an error over it. A From, To, Date or Subject is empty
  then: a date in words, say, on Python 3.9
  a body it can't take apart (parts nested hundreds deep), or not in PARSE_SECONDS: the mail's own headers stay
  an HTML body that isn't converted in markup.HTML_SECONDS is left out, and Text.late says so
  a mail of over MOST_LINES lines, whose parsing takes far more memory than its size, is read as far as its first
  FEW bytes
  of a text only child.MAX_TEXT characters are kept, and an HTML body is converted no further than that

stdlib only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import email.parser
import email.policy
import sys
import time

from hayfind import cuts
from hayfind.readers import child, markup, watch

HEADER_SECONDS = 5                  # one with 4,000 people takes 0.6 s
HEADERS_SECONDS = 30                # a mail of 20,000 parts takes 4 s
PARSE_SECONDS = 40                  # with the headers it needs; a mail of 25 MB takes 0.2 s
HEADER_MEMORY = 150_000_000         # bytes all headers may add; one with 2,000 people in encoded words adds 110 MB
MOST_LINES = 2_000_000              # one of 25 MB in lines of 80 characters has 0.3 million
FEW = 8_000_000                     # MAX_TEXT characters of Thai in base64
LONG = 2_000                        # characters kept of a Content- header the package can't read
FOREVER = float("inf")


def _deep():
    """Whether the calls that stand open are many already: then an error over too many is the mail's, whose parts lie in
    one another, and no header's. It has to go all the way up: Python 3.9 ends the process over a call that goes on
    deeper after one."""
    frame, n = sys._getframe(), 0
    while frame is not None:
        frame, n = frame.f_back, n + 1
    return n > sys.getrecursionlimit() // 2


class _Policy(email.policy.EmailPolicy):
    """The package's default, but each header is read under the watch, or else as its plain text."""
    watch = None
    left = None                                          # [seconds, bytes] that all headers together still have
    slow = None                                          # those stopped once: the package asks for a header many times

    def header_fetch_parse(self, name, value):
        left, began, was, got, whole = self.left, time.process_time(), watch.size(), None, False
        content = name.lower().startswith("content-")
        if left[0] > 0 and (name, value) not in self.slow:
            try:
                got, whole = self.watch.within(min(HEADER_SECONDS, left[0]), super().header_fetch_parse, name, value,
                                               most=max(0, left[1]))
                if not whole:
                    self.slow.add((name, value))
            except Exception as e:                       # any error can come out of a header it doesn't expect
                if not content or isinstance(e, RecursionError) and _deep():
                    raise
        left[0] -= time.process_time() - began
        left[1] -= watch.size() - was
        if whole:
            return got
        return markup.PlainHeader(value[:LONG] if content else value)


def text(path):
    return of(path)


def of(path, message=None):
    """`message` finds the mail in the file's bytes, where they hold more than that (saved.py)."""
    late = []
    with watch.Watch() as w:
        policy = _Policy(watch=w, left=[HEADERS_SECONDS, HEADER_MEMORY], slow=set())

        def read(parser):                                # the file's bytes are gone before its body is decoded
            with open(path, "rb") as f:
                data = f.read()
            if message is not None:
                data = message(data)
            if data.count(b"\n") + data.count(b"\r") - data.count(b"\r\n") > MOST_LINES:
                data = data[:FEW]
            return parser(policy=policy).parsebytes(data)

        def parsed(_path):
            try:
                msg, whole = w.within(PARSE_SECONDS, read, email.parser.BytesParser)
            except OSError:
                raise
            except Exception:                            # RecursionError: parts in parts
                whole = False
            return msg if whole else read(email.parser.BytesHeaderParser)

        def html(content):
            got, whole = w.within(markup.HTML_SECONDS, markup.html_text, content, None, None, FOREVER,
                                  time.monotonic, child.MAX_TEXT)
            if not whole:
                raise TimeoutError("timed out after %d seconds" % markup.HTML_SECONDS)
            return got
        got, meta = markup.eml_text(path, late.append, html, parsed=parsed)
    return child.Text(cuts.text(got, child.MAX_TEXT), "", (meta["from"], meta["to"], meta["subject"]), late=bool(late))
