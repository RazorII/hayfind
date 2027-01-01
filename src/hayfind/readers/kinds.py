"""kinds.py: the kinds of file that have a reader module of their own, by their ending.

One table, KINDS: ending -> Kind(kind, module, is_table, container, guarded)

  kind       the reader's name for it, and the name in a producer
  module     the module in hayfind.readers that reads it
  is_table   its text is rows: they rank behind everything else in a search and in the queue
  container  what the content has to be, one or more of ZIP, OLE, PACKAGE (a folder), PLIST, TEXT, MAIL, TAR and PACKED
             (gzip, bzip2 or xz)
  guarded    its files can hold tables, so none is read without the check for password tables (tables_guard.py)

A kind is on when its module is there, and a guarded one only when tables_guard is more than its stand-in
(tables_guard.READY). Archives have ARCHIVES_READY too: their reader hands out files, which the main process reads
(in_archive.py), and without that an archive is known by its name only. Nothing else switches a kind on; whether the
person wants archives read is asked in locations.py. An ending with a line here and no
module is a file hayfind doesn't read. Nobody imports a reader's module to find out: is_on() only looks for it.

stdlib only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import importlib
import importlib.util
import os
from collections import namedtuple

ZIP, OLE, PACKAGE, PLIST, TEXT, MAIL, TAR, PACKED = (
    "zip", "ole", "package", "plist", "text", "mail", "tar", "packed")
LOCK = ".iwpv2"                     # what a document of Pages, Numbers or Keynote holds that has a password
ARCHIVE = "archive"                 # the kind whose files hold files
ARCHIVES_READY = True               # whether the main process reads the files in them

Kind = namedtuple("Kind", "kind module is_table container guarded")

_SHEET = Kind("sheet", "sheets", True, (ZIP,), True)
_CSV = Kind("csv", "sheets", True, (TEXT,), True)
_SLIDES = Kind("slides", "slides", False, (ZIP,), True)
_OLD_SLIDES = Kind("old_slides", "legacy", False, (OLE, ZIP), True)        # some are newer files with the old ending

KINDS = {
    ".xlsx": _SHEET, ".xlsm": _SHEET, ".ods": _SHEET,
    ".csv": _CSV, ".tsv": _CSV,
    ".pptx": _SLIDES, ".pptm": _SLIDES, ".ppsx": _SLIDES, ".odp": _SLIDES,
    ".xls": Kind("old_sheet", "legacy", True, (OLE, TEXT, ZIP), True),  # many are a web page or tabs
    ".ppt": _OLD_SLIDES, ".pps": _OLD_SLIDES,
    ".numbers": Kind("numbers", "iwork", True, (ZIP, PACKAGE), True),
    ".pages": Kind("pages", "iwork", False, (ZIP, PACKAGE), True),
    ".key": Kind("keynote", "iwork", False, (ZIP, PACKAGE), True),      # any other .key may be a private key
    ".emlx": Kind("emlx", "saved", False, (MAIL,), False),
    ".webarchive": Kind("webarchive", "saved", False, (PLIST,), False),
    ".msg": Kind("msg", "msg", False, (OLE,), False),
    ".zip": Kind(ARCHIVE, "archive", False, (ZIP,), False),
    ".tar": Kind(ARCHIVE, "archive", False, (TAR,), False),
}
KINDS.update((e, Kind(ARCHIVE, "archive", False, (PACKED,), False)) for e in (
    ".tar.gz", ".tar.bz2", ".tar.xz", ".tgz", ".tbz", ".tbz2", ".txz", ".gz", ".bz2", ".xz"))


def ending(name):
    """The ending of a file's name as KINDS has it: in lower case, ".tar.gz" as one; "" for none."""
    low = os.path.basename(name).lower()
    rest, ext = os.path.splitext(low)
    return ".tar" + ext if ext and rest.endswith(".tar") and ".tar" + ext in KINDS else ext


def _there(module):
    try:
        return importlib.util.find_spec("hayfind.readers." + module) is not None
    except (ImportError, ValueError):
        return False


def _guard_ready():
    try:
        return getattr(importlib.import_module("hayfind.readers.tables_guard"), "READY", False) is True
    except Exception:                                    # a guard that can't load protects nothing
        return False


def is_on(kind):
    """Whether hayfind can read this Kind: its module is there, and the check for password tables where it needs it, or
    for an archive what reads its files."""
    if kind.kind == ARCHIVE and ARCHIVES_READY is not True:
        return False
    return _there(kind.module) and (not kind.guarded or _guard_ready())


def kind_of(name):
    """The Kind of a file by its name, None for a file no reader module takes, or none that is on."""
    k = KINDS.get(ending(name))
    return k if k is not None and is_on(k) else None


def endings():
    """Every ending in the table, on or not, without its dot, the longest first, so that a pattern made of them takes
    "tar.gz" before "tar"."""
    return tuple(sorted((e[1:] for e in KINDS), key=lambda e: (-len(e), e)))
