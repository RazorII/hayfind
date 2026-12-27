"""file_links.py: where a file is, in words, and the link that opens it in the Files app on an iPhone or iPad.

One function, of(): an absolute path in, {"where", "link", "folder_link"} out. It asks the disk for nothing. Whether
a folder is in iCloud Drive is a fact the index job found and stored (syncs.py, the index's `synced` table); synced()
reads it, and a folder it says nothing about has no link. A wrong link is worse than none:

  * a link is whole or it isn't given: one over URL_MOST characters is left out, never cut;
  * everything but ASCII letters, digits and `-._~/` is percent-encoded, a bracket and a quote too, so a link can't end
    early in a markdown link;
  * a file that is gone has no link, and neither has one whose path holds a control character. One named *.nosync or
    *.tmp, or below such a folder, has none, as iCloud Drive leaves those out;
  * a folder's name can't pass for something else in `where`: a control or format character, a line separator and a `›`
    are written as escapes (\\u203a).

lines() writes the fields for a person or a model, and every link it writes says where it opens. checked() takes them
from an answer: an older server sends none, and only hayfind's own two kinds of link are let through.

stdlib only, and nothing of the guard's: the search server and `hayfind mcp` both load it.
"""
from __future__ import annotations

import json
import os
import unicodedata
from urllib.parse import quote, unquote

from hayfind import config

URL_MOST = 2048                          # characters of a link
WHERE_MOST = 2048                        # characters of a place as a front end writes it
FIELDS = ("full_path", "where", "link", "folder_link")       # what a result and a document have from here
NOTHING = dict.fromkeys(FIELDS)
CALLED = "called"                        # beside them only where folder_link stands alone and `path` has another name

# A `file:` link for a file that is only on this Mac. Off until a click on one is known to work in the apps hayfind
# names (Claude Desktop and Osaurus): with False such a file has its place and no link. The one switch for it.
MAC_LINK = False

CLOUD = "Library/Mobile Documents/com~apple~CloudDocs"       # iCloud Drive on a Mac, below the home folder
TOPS = ("Documents", "Desktop")                              # the home's two folders macOS can keep in iCloud Drive
IOS = "/private/var/mobile/Library/Mobile Documents/com~apple~CloudDocs"
FILES, MAC = "shareddocuments://", "file://"
SEP = " › "
IN_CLOUD = "iCloud Drive"
IN_HOME = "Home folder"
OPENS = {FILES: "opens in the Files app on an iPhone or iPad", MAC: "opens on this Mac only"}
PASS_ON = "; pass it on exactly as it stands"               # markdown() makes the link a model gets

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
    it isn't there}, as the last whole run of the index job found it. {} before one ran, or without the table."""
    from hayfind import schema
    return {p: place for p, place in schema.extra_rows(db, "synced")}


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
    requests, as long as the profile and leads(db) are the same."""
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
    in words, the link that opens it, and the one that opens that folder. Either link is None when there is none:
    outside iCloud Drive (but see MAC_LINK), too long, or the file is `gone`. A `path` that isn't a whole, plain path
    has none of the three."""
    out = {"where": None, "link": None, "folder_link": None}
    if not isinstance(path, str) or "\0" in path or _parts(path) is None:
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
    if MAC_LINK and not gone:
        out["link"], out["folder_link"] = _url(MAC, path), _url(MAC, os.path.dirname(path))
    return out


def fields(db, doc_id, source, path, state):
    """FIELDS for one document of the index: the one place a search and a show get them from. Only a document of the
    files reader has a file to name. A file that was read through a link is where the link leads; CALLED is its name
    there, when only the link to its folder is given."""
    from hayfind import common as C
    from hayfind import sources as S
    if source != "file" or not path or not S.is_builtin("file"):
        return dict(NOTHING)
    if not path.startswith("/"):
        if str(C.FIRST_ROOT) == str(C.NO_ROOT):
            return dict(NOTHING)
        path = os.path.join(C.nfc(str(C.FIRST_ROOT)), path)
    target = None
    if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='link_targets'").fetchone():
        target = db.execute("SELECT target FROM link_targets WHERE doc_id=?", (doc_id,)).fetchone()
    at = target[0] if target else path
    got = of(at, synced(db), gone=state == "missing")
    if got["folder_link"] and not got["link"] and os.path.basename(at) != os.path.basename(path):
        got[CALLED] = os.path.basename(at)
    return dict({"full_path": path}, **got)

# ------------------------------------------------------------------ what a front end writes


def opens(url):
    """Where hayfind's own link `url` opens, in words; None for any other link: one that _url() wouldn't have written
    for the path it names, or that names nothing of iCloud Drive's."""
    if not isinstance(url, str) or len(url) > URL_MOST:
        return None
    scheme = FILES if url.startswith(FILES) else MAC if MAC_LINK and url.startswith(MAC) else None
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
    for k in ("link", "folder_link"):
        if opens(r.get(k)):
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


def lines(r, pass_on=True, folder=True):
    """The lines for the place and the links of a result or document (MCP-6). With `pass_on` a link is markdown(), for a
    model to hand on; the command line prints the bare address. Without `folder` the folder's link comes only where the
    file has none of its own."""
    f, tail, shown = checked(r), PASS_ON if pass_on else "", markdown if pass_on else str
    out = ["where: " + f["where"]] if f["where"] else []
    if f["link"]:
        out.append("link (%s%s): %s" % (opens(f["link"]), tail, shown(f["link"])))
        if f["folder_link"] and folder:
            out.append("link to its folder (the same): " + shown(f["folder_link"]))
    elif f["folder_link"]:
        path = r.get(CALLED) or f["full_path"] or r.get("path")
        called = _cut(name(os.path.basename(path))) if isinstance(path, str) else ""
        out.append("link to its folder (%s): %s%s" % (opens(f["folder_link"]), shown(f["folder_link"]),
                                                      "   the file is called " + called if called else ""))
    return out
