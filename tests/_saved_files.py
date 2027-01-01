"""_saved_files.py: a mail as Apple Mail saves it and a page as Safari does, for the tests.

  emlx(mail, length)      the bytes of an .emlx file; `length` instead of the right one, None for no such line at all
  webarchive(page, ...)   the bytes of a .webarchive

Every file is invented. stdlib only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import plistlib

MARKS = {"date-last-viewed": 1764579600, "date-received": 1764576000, "flags": 1234567891, "remote-id": "4837"}
TRAILER = plistlib.dumps(MARKS)
IN_TRAILER = ("date-last-viewed", "remote-id", "1234567891", "plist")
RIGHT = object()


def mail(words, subject="Garden", kind="text/plain; charset=utf-8", more=""):
    return ("From: Ada <ada@example.org>\r\nTo: Ben <ben@example.org>\r\nDate: Mon, 01 Dec 2025 10:00:00 +0100\r\n"
            "Subject: %s\r\n%sMIME-Version: 1.0\r\nContent-Type: %s\r\n\r\n%s\r\n"
            % (subject, more, kind, words)).encode("utf-8")


def emlx(raw, length=RIGHT, trailer=TRAILER):
    first = b"" if length is None else b"%-10s\n" % str(len(raw) if length is RIGHT else length).encode("ascii")
    return first + raw + trailer


def resource(data, mime="text/html", charset="UTF-8", **more):
    out = {"WebResourceData": data, "WebResourceMIMEType": mime, "WebResourceURL": "https://example.org/garden",
           "WebResourceFrameName": "", "WebResourceTextEncodingName": charset}
    out.update(more)
    return {k: v for k, v in out.items() if v is not None}


def webarchive(page, mime="text/html", charset="UTF-8", binary=True, others=(), **more):
    if isinstance(page, str):
        page = page.encode("utf-8")
    whole = {"WebMainResource": resource(page, mime, charset), "WebSubresources": list(others)}
    whole.update(more)
    return plistlib.dumps(whole, fmt=plistlib.FMT_BINARY if binary else plistlib.FMT_XML)
