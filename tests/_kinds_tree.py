"""_kinds_tree.py: a files root with readers of the test's own for the kinds in kinds.py.

Tree is test_s_collect's, with `on` as the endings that are on and RUN.read answered by `reader`, a stand-in that reads
the staged copy as text (of a package: its Index.zip): a line "# name" begins a part of that name, a line with "|" is
a row of cells. A file that holds
"!locked" or "!unreadable" says so; `reader.raises` {name: error} `reader.answer` (a text for every
file) and `reader.calls` do what they say. The rows are cut
by a stand-in for sheets.py: ten rows a piece. gitleaks really runs.

Every file is invented. stdlib only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import os
import sys
import types
from collections import namedtuple
from unittest import mock

import test_s_collect as SC
from test_s_collect import C, L, X, files_reader as F  # noqa: F401
from hayfind import readers
from hayfind.readers import child as CH
from hayfind.readers import formats as FM
from hayfind.readers import kinds as K
from hayfind.readers import runner as RUN

ZIP = b"PK\x03\x04"
Entry = namedtuple("Entry", "text kind name first last no hidden own")


def entries(parts, own=2000):
    for p in parts:
        for i in range(0, len(p.rows), 10):
            rows = p.rows[i:i + 10]
            yield Entry("\n".join([p.label] + [" | ".join(c) for _n, c in rows]), p.kind, p.label, rows[0][0],
                        rows[-1][0], p.no, p.hidden, False)


def record(text, kind="page"):
    title, parts = "", []
    for ln in text.split("\n"):
        if ln.startswith("title: "):
            title = ln[7:]
        elif ln.startswith("# "):
            parts.append([ln[2:], []])
        elif ln:
            if not parts:
                parts.append(["one", []])
            parts[-1][1].append(ln)
    out = []
    for no, (label, lines) in enumerate(parts, 1):
        rows = tuple((i, tuple(c.strip() for c in ln.split("|"))) for i, ln in enumerate(lines, 1))
        table = any("|" in ln for ln in lines)
        out.append(CH.Part("sheet" if table else kind, no, label, False, rows if table else None,
                           None if table else tuple(lines), "!cut" in text))
    return CH.Record(title, tuple(out), (), 0)


class Reader(object):
    def __init__(self):
        self.calls, self.raises, self.hook, self.answer = [], {}, None, None

    def __call__(self, kind, copy, name):
        self.calls.append(name)
        if self.hook:
            self.hook(kind, copy, name)
        if name in self.raises:
            raise self.raises[name]
        if self.answer is not None:
            return record(self.answer)
        with open(os.path.join(copy, "Index.zip") if os.path.isdir(copy) else copy, "rb") as f:
            data = f.read()
        text = (data[4:] if data.startswith(ZIP) else data).decode("utf-8")
        for flag in ("locked", "unreadable"):
            if "!" + flag in text:
                return CH.Record("", (), (flag,), 0)
        return record(text)


class Tree(SC.Tree):
    def __init__(self, on=(".xlsx", ".csv", ".pptx", ".key")):
        self.on, self.reader = set(on), Reader()

    def __enter__(self):
        super().__enter__()
        sheets = types.ModuleType("hayfind.readers.sheets")
        sheets.entries, sheets.RULES = entries, "1"
        slides = types.ModuleType("hayfind.readers.slides")
        slides.RULES = "1"
        iwork = types.ModuleType("hayfind.readers.iwork")
        iwork.is_document = lambda fd: True              # of one that begins as a ZIP does
        self.sheets, self.slides = sheets, slides
        more = [mock.patch.dict(sys.modules, {"hayfind.readers.sheets": sheets, "hayfind.readers.slides": slides,
                                              "hayfind.readers.iwork": iwork}),
                mock.patch.object(readers, "iwork", iwork, create=True),
                mock.patch.object(K, "is_on", lambda k: any(K.KINDS.get(e) == k for e in self.on)),
                mock.patch.object(RUN, "read", lambda *a: self.reader(*a))]
        for p in more:
            p.start()
        self.patches += more
        FM.fresh()
        return self

    def __exit__(self, *a):
        super().__exit__(*a)
        FM.fresh()

    def run(self, **kw):
        self.reader.calls = []
        FM.fresh()
        return self.collect(["file"], **kw)

    def zip(self, rel, text):
        return self.write(rel, ZIP + text.encode("utf-8"))

    def text(self, rel):
        return "\n".join(self.texts("file:" + rel))
