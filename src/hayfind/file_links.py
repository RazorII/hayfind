"""file_links.py: where a file is, in words, and the links that open it: one on this Mac, and for a file in iCloud
Drive one in the Files app on an iPhone or iPad.

of(): an absolute path in, {"where", "link", "folder_link"} out, both links for the iPhone. on_mac(): the link for this
Mac, `mac_link` beside them. Neither asks the disk for anything. Whether
a folder is in iCloud Drive is a fact the index job found and stored (syncs.py, the index's `synced` table); synced()
reads it, and a folder it says nothing about has no link. A wrong link is worse than none:

  * a link is whole or it isn't given: one over URL_MOST characters is left out, never cut;
  * everything but ASCII letters, digits and `-._~/` is percent-encoded, a bracket and a quote too, so a link can't end
    early in a markdown link;
  * a file that is gone has no link, and neither has one whose path holds a control character. One named *.nosync or
    *.tmp, or below such a folder, has none, as iCloud Drive leaves those out;
  * a folder's name can't pass for something else in `where`: a control or format character, a line separator and a `›`
    are written as escapes (\\u203a).

A `file:` link runs whatever program its file belongs to, so it has rules of its own, each of which leaves it out:

  * the rules in force now have to read the file, at its own path and where a link leads (reads()), as they do before
    guard.safe_open opens one. A conversation, a note and a page have none, and a folder has none;
  * the file is on this Mac: neither gone nor only in iCloud;
  * its ending is one of names.TYPES or kinds.KINDS, a document, a picture, a recording: never a script or another
    thing that runs, and none hayfind doesn't know;
  * the path is the index's, in NFC. A file's name is found in either Unicode form, by safe_open and by the link.

lines() writes the fields for a person or a model, and every link it writes says where it opens. checked() takes them
from an answer: an older server sends none, and only hayfind's own two kinds of link are let through, each in its field.

stdlib only, and nothing of the guard's: the search server and `hayfind mcp` both load it.
"""
from __future__ import annotations

import json
import os
import sqlite3
import unicodedata
from urllib.parse import quote, unquote

from hayfind import config
from hayfind import members

URL_MOST = 2048                          # characters of a link
WHERE_MOST = 2048                        # characters of a place as a front end writes it
FIELDS = ("full_path", "where", "link", "folder_link", "mac_link")       # what a result and a document have from here
NOTHING = dict.fromkeys(FIELDS)
INSIDE = "inside"                        # beside them for a file in an archive: its name there. The links open the archive
CALLED = "called"                        # beside them only where folder_link stands alone and `path` has another name

CLOUD = "Library/Mobile Documents/com~apple~CloudDocs"       # iCloud Drive on a Mac, below the home folder
TOPS = ("Documents", "Desktop")                              # the home's two folders macOS can keep in iCloud Drive
IOS = "/private/var/mobile/Library/Mobile Documents/com~apple~CloudDocs"
FILES, MAC = "shareddocuments://", "file://"
SEP = " › "
IN_CLOUD = "iCloud Drive"
IN_HOME = "Home folder"
# Where a link opens, not where the file is: a file outside iCloud Drive can be in another service's folder or on a
# drive that other Macs use, so no link says "only".
OPENS = {FILES: "on iPhone or iPad", MAC: "on this Mac"}
LINKS = (("mac_link", MAC), ("link", FILES))                # a file's links in the order they're written

# A model gets a file's link for the device its call names, or both. Measured with a small model (4B): handed both when
# one was asked for, it mostly wrote the iPhone's down wrong.
DEVICES = {"both": ("mac_link", "link"), "iphone": ("link",), "mac": ("mac_link",)}
TO_MODEL = {"link": "link (opens in the Files app on an iPhone or iPad; pass it on exactly as it stands): ",
            "mac_link": "link (opens on this Mac; pass it on exactly as it stands): "}
ARCHIVE = "the archive "                                     # what the link of a file in one opens
NO_IOS = "link: none for iPhone or iPad"
NOT_CLOUD = ", because this file isn't in iCloud Drive"
NO_MAC = "link: none for this Mac"

_JOINERS = "\u200c\u200d"                                    # what an emoji and some scripts need inside a name


def _bad(c):
    return unicodedata.category(c) in ("Cc", "Cf", "Cs", "Zl", "Zp") and c not in _JOINERS


def plain(text, also=""):
    """`text` on one line and in the order it's stored: a control or format character, a line or paragraph separator
    and each character of `also` as an escape."""
    return "".join("\\u%04x" % ord(c) if _bad(c) or c in also else c for c in text)


def name(text):
    """One file's or folder's name as `where` writes it."""
    return plain(text, also="›")

# ------------------------------------------------------------------ the stored fact


def synced(db):
    """{folder as documents.path spells it: its place inside iCloud Drive ("" for iCloud Drive itself), or None when
    it isn't there}, as the last whole run of the index job found it. {} before one ran, or without the table; None for
    a damaged one, which says nothing of any place."""
    from hayfind import schema
    try:
        return {p: place for p, place in schema.extra_rows(db, "synced")}
    except sqlite3.Error:
        return None


def leads(db):
    """What syncs.leads() stored of the profile's folders, for locations.Rules without the disk (its leads() says what).
    {} before a run did."""
    from hayfind import schema
    try:
        kept = json.loads(schema.meta_get(db, "leads") or "{}")
    except ValueError:
        return {}
    return {p: to for p, to in kept.items() if to == "" or isinstance(to, str) and p.startswith("/")
            and to.startswith("/")} if isinstance(kept, dict) else {}


_kept = (None, None, 0)        # (what the rules were made from, the rules, how often they were asked for)
KEEPS = 1000                   # they keep the folders they were asked about, so not for ever


def rules(db):
    """The locations.Rules of this process's profile that ask the disk for nothing, with leads(db). One for many
    requests, as long as the profile and leads(db) are the same. A damaged meta table is an error (sqlite3.Error): then
    nobody knows where the folders lead, so nothing may be shown by these rules."""
    global _kept
    from hayfind import common as C, schema
    of = [C.PROFILE, C.SETTINGS, C.FIRST_ROOT, C.ROOT_PATHS]
    said = schema.meta_get(db, "leads")
    key, r, n = _kept
    if key is None or key[0] != said or n >= KEEPS or any(a is not b for a, b in zip(key[1], of)):
        key, r, n = (said, of), C.rules(disk=False, leads=leads(db)), 0
    _kept = (key, r, n + 1)
    return r


def _stays(part):
    """Whether iCloud Drive leaves a file or folder of this name on the Mac."""
    return part.lower().endswith((".nosync", ".tmp"))


def _place(path, facts):
    """The path of `path` inside iCloud Drive by the nearest folder the facts name, as its parts, or None."""
    parts = path.split("/")
    for n in range(len(parts), 0, -1):
        top = "/".join(parts[:n])
        if top in facts:
            place = facts[top]
            if place is None:
                return None
            out = (place.split("/") if place else []) + parts[n:]
            return None if any(_stays(x) for x in out[:-1]) else out
    return None

# ------------------------------------------------------------------ the one function


def _parts(path):
    """The names in a whole, plain path; None for any other text."""
    parts = path.split("/")
    return parts[1:] if parts[0] == "" and len(parts) > 1 and not {"", ".", ".."} & set(parts[1:]) else None


def _url(scheme, path):
    if any(unicodedata.category(c) == "Cc" for c in path):
        return None
    try:
        url = scheme + quote(path, safe="/~")
    except UnicodeEncodeError:                               # half of a UTF-16 pair: no such file on an iPhone
        return None
    return url if len(url) <= URL_MOST else None


def _words(path):
    """The folder of `path`, a file that isn't known to be in iCloud Drive."""
    home = _home()
    if home and path.startswith(home + "/"):
        rest = path[len(home) + 1:]
        if rest.startswith(CLOUD + "/"):                     # its folder says so; the link waits for the index job
            return SEP.join([IN_CLOUD] + [name(x) for x in rest[len(CLOUD) + 1:].split("/")[:-1]])
        parts = [name(x) for x in rest.split("/")[:-1]]
        if not parts or _looks(parts[0]) == _looks(IN_CLOUD):         # a folder that only has the name
            parts.insert(0, IN_HOME)
        return SEP.join(parts)
    return name(os.path.dirname(path))


def _looks(text):
    """`text` without what the eye doesn't see: letter case, joiners and the kind and number of spaces."""
    return " ".join("".join(c for c in unicodedata.normalize("NFKC", text) if c not in _JOINERS).split()).casefold()


def _home():
    home = unicodedata.normalize("NFC", config.expand("~"))
    return home.rstrip("/") if home.startswith("/") else ""


def of(path, facts, gone=False):
    """{"where", "link", "folder_link"} for the file or folder at `path`, by synced()'s `facts`: the folder it is in,
    in words, the link that opens it on an iPhone or iPad, and the one that opens that folder there. Either link is None
    when there is none: outside iCloud Drive, too long, or the file is `gone`. A `path` that isn't a whole, plain path
    has none of the three, and neither has any path when there are no `facts` (None)."""
    out = {"where": None, "link": None, "folder_link": None}
    if facts is None or not isinstance(path, str) or "\0" in path or _parts(path) is None:
        return out
    path = unicodedata.normalize("NFC", path)
    parts = _place(path, facts)
    if parts == []:                                          # iCloud Drive itself
        return dict(out, where=IN_CLOUD, link=_url(FILES, IOS))
    if parts:
        out["where"] = SEP.join([IN_CLOUD] + [name(x) for x in parts[:-1]])
        if not gone:
            if not _stays(parts[-1]):
                out["link"] = _url(FILES, "/".join([IOS] + parts))
            out["folder_link"] = _url(FILES, "/".join([IOS] + parts[:-1]))
        return out
    out["where"] = _words(path)
    return out


def on_mac(path):
    """The link that opens the file at `path` on this Mac, or None: for a path that isn't whole and plain, one that is
    too long or holds a control character, and an ending neither names.TYPES nor kinds.KINDS has. By the path alone:
    whether the file may be named, is there and is a file is the caller's to know."""
    from hayfind.readers import kinds, names
    if not isinstance(path, str) or "\0" in path or _parts(path) is None:
        return None
    if names.type_of(path) is None and kinds.ending(path) not in kinds.KINDS:
        return None
    return _url(MAC, unicodedata.normalize("NFC", path))


def named_on_mac(n, path):
    """on_mac() for an entry of the list of names (readers.names.Name) whose whole path is `path`: none for one that
    keeps no path, for a package, which is a folder, and for a file that is only in iCloud."""
    return on_mac(path) if n.path is not None and n.kind == "file" and not n.evicted else None


def reads(rules, path, folder=False):
    """Whether `rules`, which ask the disk for nothing (rules()), read the file or folder at `path` now, by every path
    of its place they know. What they can't tell is no yes."""
    from hayfind.locations import CantTell
    yes = []
    for p in rules.spellings(path):
        try:
            a = rules.read(p, is_dir=folder)
            yes.append(bool(a.known and a.yes))
        except (OSError, ValueError, RecursionError, rules.G.Refused, CantTell):
            yes.append(False)
    return all(yes)


def _may_open(db, *paths):
    """Whether the rules in force now read every one of `paths`."""
    try:
        now = rules(db)
    except (ImportError, sqlite3.Error):                     # no guard, no rules: the search still answers
        return False
    return all([reads(now, p) for p in dict.fromkeys(paths)])


def _opens_at(db, doc_id, path):
    """The path of the file that opens for a document of the files reader: the one place that says so for all its links.
    One read through a link opens where the link leads. No link reaches into an archive, so for a file in one it is the
    archive, and every line that gives the link says so (link_lines)."""
    doc_id = members.archive_of(doc_id)
    if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='link_targets'").fetchone():
        target = db.execute("SELECT target FROM link_targets WHERE doc_id=?", (doc_id,)).fetchone()
        if target:
            return target[0]
    return path


def fields(db, doc_id, source, path, state):
    """FIELDS for one document of the index: the one place a search and a show get them from. Only a document of the
    files reader has a file to name. Its links open what _opens_at() says; CALLED is the name there, when an iPhone has
    only the link to its folder."""
    from hayfind import common as C
    from hayfind import sources as S
    if source != "file" or not path or not S.is_builtin("file"):
        return dict(NOTHING)
    if not path.startswith("/"):
        if str(C.FIRST_ROOT) == str(C.NO_ROOT):
            return dict(NOTHING)
        path = os.path.join(C.nfc(str(C.FIRST_ROOT)), path)
    at = _opens_at(db, doc_id, path)
    got = of(at, synced(db), gone=state == "missing")
    got["mac_link"] = on_mac(at) if state == "live" else None
    if got["mac_link"] and not _may_open(db, path, at):
        got["mac_link"] = None
    if got["folder_link"] and not got["link"] and os.path.basename(at) != os.path.basename(path):
        got[CALLED] = os.path.basename(at)
    return dict({"full_path": path}, **got)

# ------------------------------------------------------------------ what a front end writes


def opens(url):
    """Where hayfind's own link `url` opens, in words; None for any other link: one that _url() wouldn't have written
    for the path it names, or one for an iPhone that names nothing of iCloud Drive's."""
    if not isinstance(url, str) or len(url) > URL_MOST:
        return None
    scheme = FILES if url.startswith(FILES) else MAC if url.startswith(MAC) else None
    if scheme is None:
        return None
    try:
        path = unquote(url[len(scheme):], errors="strict")
    except UnicodeDecodeError:
        return None
    if scheme == FILES and path != IOS and not path.startswith(IOS + "/"):
        return None
    if _parts(path) is None or unicodedata.normalize("NFC", path) != path or _url(scheme, path) != url:
        return None
    return OPENS[scheme]


def _cut(text):
    return text if len(text) <= WHERE_MOST else text[:WHERE_MOST - 1] + "…"


def checked(r):
    """FIELDS of a result or document as a front end may use them: what an older server doesn't send is None, and so
    is a link that isn't one of hayfind's own."""
    out = dict(NOTHING)
    for k in ("full_path", "where"):
        if isinstance(r.get(k), str) and r[k]:
            out[k] = r[k]
    if out["where"]:
        out["where"] = _cut(plain(out["where"]))
    if isinstance(r.get(INSIDE), str) and r[INSIDE]:
        out[INSIDE] = r[INSIDE]
    for k, scheme in LINKS + (("folder_link", FILES),):
        if opens(r.get(k)) and r[k].startswith(scheme):
            out[k] = r[k]
    return out


def markdown(url, called=None):
    """`url` as a whole markdown link for a model: handed a bare address, a small one wrote its %20 as a space, and the
    link was dead. Its text is `called`, or the name at the end of one of hayfind's own links. No character of a name
    ends the text early or starts a link of its own, and a link opens() or links.check() let through has none that
    ends it."""
    if called is None:
        path = unquote(url).split("://", 1)[-1]
        called = IN_CLOUD if path == IOS else os.path.basename(path)
    text = plain(called, also="\\`<>").replace("[", "(").replace("]", ")")
    return "[%s](%s)" % (_cut(text) or "open", url)


def link_lines(f, indent="", pass_on=True, device="both"):
    """The lines for the links of `f`, one of checked()'s. The command line prints both as bare addresses, as far as
    there are any. With `pass_on` a model gets those for `device` (DEVICES) as markdown(), to hand on, and a line that
    says so where the file has none for it. The link to a file that is only on this Mac isn't written when an iPhone was
    asked about: a small model handed it on as the iPhone's. given() says which links are written. For a file in an
    archive each says that it opens the archive."""
    if not pass_on:
        what = "to " + ARCHIVE if f.get(INSIDE) else ""
        return ["%slink %s%s: %s" % (indent, what, OPENS[scheme], f[k]) for k, scheme in LINKS if f[k]]
    if not (f["link"] or f["mac_link"]):
        return []
    out = [] if f["link"] or "link" not in DEVICES[device] else [NO_IOS + NOT_CLOUD * _outside(f["where"])]
    out += [] if f["mac_link"] or "mac_link" not in DEVICES[device] else [NO_MAC]
    return [indent + x for x in out + [opening(f, TO_MODEL[k]) + markdown(f[k]) for k in given(f, device)]]


def opening(f, label):
    """`label`, which says to a model where a link of `f` opens, for what it opens: the file, or the archive it's in."""
    return label.replace("(opens ", "(opens " + ARCHIVE, 1) if f.get(INSIDE) else label


def given(f, device):
    """The fields of the links of `f`, one of checked()'s, that a model gets for `device`: the iPhone's also for the Mac
    where the file has no other."""
    want = ("mac_link", "link") if device == "mac" and not f["mac_link"] else DEVICES[device]
    return [k for k in want if f[k]]


def _outside(where):
    """Whether the words of a place say that the file isn't in iCloud Drive."""
    return bool(where) and not (where + SEP).startswith(IN_CLOUD + SEP)


def lines(r, pass_on=True, folder=True, device="both"):
    """The lines for the place and the links of a result or document (MCP-6), `pass_on` and `device` as in link_lines().
    Without `folder` the folder's link comes only where the file has none for an iPhone or iPad. It opens there alone,
    so a model that asks for this Mac gets it only where the file has no link at all."""
    f, shown = checked(r), markdown if pass_on else str
    out = (["where: " + f["where"]] if f["where"] else []) + link_lines(f, pass_on=pass_on, device=device)
    if pass_on and device == "mac" and (f["link"] or f["mac_link"]):
        return out
    if f["link"] and f["folder_link"]:
        if folder:
            out.append("link to its folder %s: %s" % (opens(f["folder_link"]), shown(f["folder_link"])))
    elif f["folder_link"]:
        path = r.get(CALLED) or f["full_path"] or r.get("path")
        called = _cut(name(os.path.basename(path))) if isinstance(path, str) else ""
        out.append("link to its folder %s: %s%s" % (opens(f["folder_link"]), shown(f["folder_link"]),
                                                    "   the file is called " + called if called else ""))
    return out
