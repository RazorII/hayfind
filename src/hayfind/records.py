"""records.py: the shapes readers hand the collector (split from common.py).

stdlib only.
"""
from __future__ import annotations

import collections
import json
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path

from hayfind import sources as _sources
from hayfind.places import Place, checked


def _all_sources():
    """A scope's default: every installed source (sources.names()), read when the scope is made."""
    return _sources.names()


# ------------------------------------------------------------------ the shapes readers hand the collector

@dataclass
class ScanCtx:
    full: bool
    known: dict                               # doc_id → source_key for this source
    stats: collections.Counter
    staging: Path
    limit: int | None = None                  # smoke sampling: at most N docs per source
    since_run: str | None = None
    deadline: datetime | None = None          # readers stop between documents once it passes
    unlisted: set = field(default_factory=set)       # root-relative NFC prefixes whose listing failed ("" = all)
    evicted_dirs: set = field(default_factory=set)   # dataless folders (and files whose stat said EDEADLK)


# Scope's fields that are lists of strings, each with what a ValueError calls its entries
_SCOPE_LISTS = (("sources", "names"), ("ws", "tags"), ("exclude_sessions", "sessions"), ("paths", "folders"))


@dataclass
class Scope:
    sources: list = field(default_factory=_all_sources)
    ws: list = field(default_factory=list)            # resolved tags; empty = any
    since: str | None = None
    until: str | None = None
    exclude_sessions: list = field(default_factory=list)
    paths: list = field(default_factory=list)         # --in folders as asked; a mask's: infolder's forms; empty = any

    def to_json(self):
        d = asdict(self)
        if not d["paths"]:
            del d["paths"]                     # a search without --in is logged as before 0.1.6
        return json.dumps(d, ensure_ascii=False, sort_keys=True)

    @classmethod
    def from_json(cls, s, row=False):
        """A request's scope is read strictly: null is no scope, anything else that is no object is a ValueError, as
        is a `sources`, `ws`, `exclude_sessions` or `paths` that is neither null nor a list of strings. `row=True`
        reads a logged row as it finds it: what is no object is an empty scope, a value that is no list is none, and
        only the string entries of a list are kept."""
        d = json.loads(s) if isinstance(s, (str, bytes)) else s
        if row:
            d = d if isinstance(d, dict) else {}          # a row holding null or a list is an empty scope
        else:
            if d is None:
                d = {}
            if not isinstance(d, dict):
                raise ValueError("scope is a JSON object")
        lists = {}
        for name, what in _SCOPE_LISTS:
            v = d.get(name)
            if row:
                v = [x for x in v if isinstance(x, str)] if isinstance(v, list) else []
            elif v is None:
                v = []
            elif not isinstance(v, list) or not all(isinstance(x, str) for x in v):
                raise ValueError("scope.%s is a list of %s" % (name, what))
            lists[name] = list(v)
        lists["sources"] = lists["sources"] or _all_sources()
        return cls(since=d.get("since"), until=d.get("until"), **lists)


@dataclass
class ChunkIn:
    seq: int
    text: str                                 # starts with its header line
    date: str | None
    ts: str | None = None                     # convo only: ISO time of the exchange's first message (chunks.ts)
    redactions: int = 0                       # set by redact.redact_docs (chunks.redactions)
    place: Place | None = None                # where in its file it is, None for a file without such places

    def __post_init__(self):
        self.place = checked(self.place)


@dataclass
class Link:
    url_norm: str
    kind: str                                 # pasted | fetched | cited
    ts: str | None


@dataclass
class FileRef:
    path: str
    op: str                                   # read | edit | write
    ts: str | None
    n: int = 1                                # session_files.n: how many calls of that op on that path


@dataclass
class Doc:
    doc_id: str
    source: str
    title: str
    date: str | None
    date_last: str | None
    path: str
    content_hash: str
    source_key: str
    chunks: list
    ws: list = field(default_factory=list)
    sessions: list = field(default_factory=list)
    extra: dict = field(default_factory=dict)
    links: list = field(default_factory=list)        # convo only
    files: list = field(default_factory=list)        # convo only
    born: str | None = None                   # documents.born (NOT NULL): ISO, intrinsic to the content
    gaps: list = field(default_factory=list)  # [(seq, text)]: text in no chunk, before chunk seq; scanned, never
                                              # stored (readers.files.heading_gaps); redact_docs returns it empty


@dataclass
class Seen:
    doc_id: str                               # unchanged and still present


@dataclass
class EvictedDoc:
    doc_id: str
    path: str


@dataclass
class Written:
    """From the files reader alone, between the files of an archive and what is said of the archive: everything it gave so
    far is to be scanned and stored now, and then ctx.members says what was."""


@dataclass
class KeyOnly:
    """The file's mtime or size changed but its bytes didn't: the collector updates the key and dates only."""
    doc_id: str
    source_key: str
    date: str | None = None
    date_last: str | None = None
