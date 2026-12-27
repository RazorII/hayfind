"""syncs.py: which of the folders hayfind reads are in iCloud Drive, found by the index job once in a whole run and
stored in the index's `synced` table. file_links.py makes links from it; nothing else looks.

A folder is in iCloud Drive when it lies in the iCloud Drive folder itself, or in the home folder's Documents or
Desktop while macOS keeps those two there. Two signs say that it does, each enough on its own:

  * the attribute com.apple.file-provider-domain-id on the folder or the nearest one above it, with iCloud Drive's
    provider in it: other services (Google Drive, Dropbox) mark their folders with the same attribute;
  * the link macOS puts into the iCloud Drive folder, `Documents` or `Desktop`, leading to the folder. Only those two
    names count: iCloud Drive keeps a link somebody made as a link, without what it leads to.

A folder marked to stay on this Mac (IGNORE) isn't in iCloud Drive, nor is anything in it. Every folder that holds a
document is asked for that mark, and each one above it. A single file with the mark isn't recognised: a call for each
file would make a run that finds nothing new a tenth slower.

"Can't look" isn't "no": such a folder keeps what was known of it. One that isn't there any more, renamed or moved,
gets no link until a run has read it at its new place, and neither does one nobody could say anything about. The
second sign needs a look into iCloud Drive, for which macOS could ask the person when a terminal runs hayfind, so only
the index job takes it.

stdlib only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import ctypes
import errno
import json
import os

from hayfind import common as C
from hayfind import config
from hayfind import file_links
from hayfind import schema
from hayfind.file_links import CLOUD, TOPS

ATTRIBUTE = "com.apple.file-provider-domain-id"
IGNORE = "com.apple.fileprovider.ignore#P"          # on a folder: iCloud Drive leaves it on this Mac
PROVIDER = "com.apple.CloudDocs."            # com.apple.CloudDocs.iCloudDriveFileProvider/<an id>
_CANT_LOOK = ("denied", "cant_tell")              # states of readers.files.rows_found
_NONE = (errno.ENOENT, errno.ENOTDIR, errno.EINVAL)          # EINVAL: there, and not a link
_ENOATTR = 93                                                # Darwin's, which errno names only on macOS builds
_LIBC = []


class CantTell(Exception):
    """The disk doesn't say now."""


def _libc():
    if not _LIBC:
        fn = ctypes.CDLL("/usr/lib/libSystem.B.dylib", use_errno=True).getxattr
        fn.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_void_p, ctypes.c_size_t, ctypes.c_uint32,
                       ctypes.c_int]
        fn.restype = ctypes.c_ssize_t
        _LIBC.append(fn)
    return _LIBC[0]


def _read(path, name, room):
    """Up to `room` bytes of an extended attribute of `path` itself, None when it has none (Python has no call for it
    on a Mac)."""
    buf = ctypes.create_string_buffer(room) if room else None
    n = _libc()(os.fsencode(path), name.encode(), buf, room, 0, 1)               # 1: XATTR_NOFOLLOW
    if n < 0:
        e = ctypes.get_errno()
        if e in (_ENOATTR, errno.ENOENT):
            return None
        raise CantTell(errno.errorcode.get(e, str(e)))
    return buf.raw[:n] if room else b""


def attribute(path, name=ATTRIBUTE):
    """The text of an extended attribute of `path` itself, None when it has none."""
    v = _read(path, name, 1024)
    return None if v is None else v.decode("utf-8", "replace")


def marked(path, name=IGNORE):
    """Whether `path` itself is marked to stay on this Mac, whatever the mark says."""
    return _read(path, name, 0) is not None


def _by_attribute(folder, top):
    """True or False by the nearest mark from `folder` up to `top`, None when there is none."""
    d = folder
    while True:
        v = attribute(d)
        if v:
            return v.startswith(PROVIDER)
        if d == top or len(d) <= len(top):
            return None
        d = os.path.dirname(d)


def _by_link(home, name):
    """Whether iCloud Drive holds macOS's own link to the home's folder `name`."""
    link = os.path.join(home, CLOUD, name)
    try:
        to = os.readlink(link)
    except OSError as e:
        if e.errno in _NONE:
            return False
        raise CantTell(e.strerror) from None
    return os.path.normpath(os.path.join(os.path.dirname(link), to)) in (
        os.path.join(home, name), os.path.join(config.expand("~"), name))


def _below(path, top):
    """What follows `top` in `path`, "" for `top` itself, None when it isn't in it."""
    return "" if path == top else path[len(top) + 1:] if path.startswith(top + "/") else None


def _left_here(folder, top):
    """Whether `folder` or one above it, up to `top`, is marked to stay on this Mac."""
    while not marked(folder):
        if folder == top:
            return False
        folder = os.path.dirname(folder)
    return True


def place(real, home, look):
    """The place inside iCloud Drive of the folder `real` (as the disk spells it, its links followed), or None."""
    top = os.path.join(home, CLOUD)
    rest = _below(real, top)
    if rest is not None:
        return None if _left_here(real, top) else rest
    for name in TOPS:
        top = os.path.join(home, name)
        rest = _below(real, top)
        if rest is None:
            continue
        if _left_here(real, top):
            return None
        yes = _by_attribute(real, top)
        if yes is None:
            if not look:
                raise CantTell("no mark, and the link is not looked at")
            yes = _by_link(home, name)
        return "/".join(x for x in (name, rest) if x) if yes else None
    return None


def _look(rules, path, home, look):
    """(the folder at `path` as the disk stores it, its place in iCloud Drive or None)."""
    pl = rules.follow(path)
    if pl.error is not None:
        raise CantTell(pl.error)
    if pl.refused or pl.kind is None:
        return pl.stored, None
    return pl.stored, place(pl.stored, home, look)


def decide(rules, found, held, look):
    """{path: place or None} for each folder of the profile, as written and as the disk stores it, and for Documents,
    Desktop and iCloud Drive when one of them lies in such a folder. `found` is readers.files.rows_found(), `held` what
    was known before, `look` whether iCloud Drive may be looked into."""
    home = C.nfc(os.path.realpath(config.expand("~")))
    if home == "/" or not home.startswith("/"):
        return {}
    out, untold = {}, []
    for f in found:
        if f.state in _CANT_LOOK:
            untold.append(f.path)
            continue
        if f.state not in ("ok", "evicted"):
            out[f.path] = None
            continue
        try:
            stored, out[f.path] = _look(rules, f.path, home, look)
        except (CantTell, OSError, ValueError):
            untold.append(f.path)
            continue
        out.setdefault(stored, out[f.path])
        for name in TOPS + (CLOUD,):
            top = os.path.join(home, name)
            rest = _below(top, stored.rstrip("/"))
            if not rest:
                continue
            try:
                at = "" if name == CLOUD else _look(rules, top, home, look)[1]
            except (CantTell, OSError, ValueError):
                at = held.get(top)
            for p in (top, os.path.join(f.path, rest)):          # as the disk stores it, and by the folder as written
                out.setdefault(p, at)
    rows = {f.path for f in found}
    for path in untold:
        out[path] = held.get(path)
        for p, at in held.items():
            if p not in rows and _below(p, path.rstrip("/")):
                out.setdefault(p, at)
    return out


def _kept_out(db, facts, held):
    """{folder: None} for each folder with a document, or with what a document's link leads to, that is marked to stay
    on this Mac although `facts` have it in iCloud Drive. What lies in it isn't asked: the nearest fact decides."""
    if all(at is None for at in facts.values()):
        return {}
    first = C.nfc(str(C.FIRST_ROOT))
    folders = {p.rpartition("/")[0] for (p,) in db.execute(
        "SELECT path FROM documents WHERE source='file' AND path IS NOT NULL")}
    folders = {os.path.join(first, d).rstrip("/") for d in folders}
    folders |= {os.path.dirname(t) for _d, t in schema.extra_rows(db, "link_targets")}
    out, there = {}, {p: at is not None for p, at in facts.items()}
    for d in folders:
        below = []
        while d not in there and len(d) > 1:
            below.append(d)
            d = os.path.dirname(d)
        yes = there.get(d, False)
        for d in reversed(below):
            if yes:
                try:
                    yes = not marked(d)
                except (CantTell, ValueError):
                    yes = held.get(d, "") is not None            # a mark that was seen before still counts
                if not yes:
                    out[d] = None
            there[d] = yes
    return out


def keep(db, rules, found, look):
    """decide() and _kept_out() for a whole run, stored in place of the last one's, and leads(). Commits what is open,
    asks the disk, and only then writes: a drive that takes its time holds up nobody who writes to the index."""
    db.commit()
    held = file_links.synced(db)
    now = decide(rules, found, held, look)
    now.update(_kept_out(db, now, held))
    leads(db, rules)                                 # asks the disk before it writes
    db.execute("DELETE FROM synced")
    db.executemany("INSERT INTO synced(path, place) VALUES (?, ?)", sorted(now.items()))
    db.commit()


def leads(db, rules):
    """Stores where the profile's folders lead by `rules`, which ask the disk (locations.Rules.leads): so a server that
    asks the disk for nothing knows a link's two ends as one place. Of a folder that left the profile nothing is kept.
    A whole run does it, and removal.apply_now() for a command that has just changed the profile: until one of them has
    looked at a row that leaves a folder out, no file is named beside the results. The caller commits."""
    store_leads(db, rules.leads(file_links.leads(db)))


def store_leads(db, said):
    """Stores `said`, an answer of locations.Rules.leads(). The caller commits."""
    schema.meta_set(db, "leads", json.dumps(said, ensure_ascii=False, sort_keys=True))
