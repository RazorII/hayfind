"""guard.py: credential refusal, and the only way readers list folders and open files.

The deny-list is denylist.py's: its core lists (credential stores, browser profiles and their storage,
password managers, token caches) plus the entries plug-ins in the profile's plugin_paths add (DENYLIST_EXTRA,
read as a literal, never run). refuse()/refuse_deep() apply them: deny-list prefixes, password-manager names
in any parent folder, browser-store folder names anywhere, credential-like file names unless the extension is
a document, media or code type, browser-profile marker files in any parent up to the home, and, anywhere, the
names that hold logins and keys: of a folder or a file (.ssh, .aws, .gnupg, *.opvault), and of a file alone (*.kdbx,
*.env, server.key ...): a folder called research.env is one like any other. The guard adds one
deny entry, ~/.claude/sessions (it holds *.key files), one restriction (<state>/stores/ is opened only by the apple
reader), and one boundary: safe_open refuses any path outside common.ROOTS, the named places the collector reads.

Every reader opens files only through safe_open/safe_read_bytes and lists folders only through walk.
Symlinked folders are never followed; a symlinked file is read only when its target stays inside the
same root and passes the refusals too, and when the walk would read the target where it is: its path below the
root goes through no skipped folder and, unless the walk reads hidden ones, no dot-folder, and isn't a dotfile;
and through no folder the walk wouldn't enter: deeper than its max_depth, evicted, on another volume, or one it
may not search or list, whose link keeps its document as the walk keeps an unlisted folder's.
Nothing inside a credential store (deny-list, password-manager or browser-store names) is ever listed, stat'ed
or opened: _resolve() checks each path component by name before it lstat()s it. The deny-list's paths are found
however a path spells them: in any letter case, through the data volume (/System/Volumes/Data/...), and, in the
walk, under a root reached through a link (each entry is also checked as the resolved root spells it); and so is
the store copies' folder. When the path to the home folder runs through a link (a home under /tmp is under
/private/tmp), the deny-list's paths under the home, and Safari's folder, are found under the home's real path too:
_resolve() follows every link, so a path reaches the rules spelled from the real path (_home_spellings). A home
or a deny-list path that is itself spelled through the data volume is compared without it, as the path asked for is
(_deny_key). The store copies' folder is found under its real path too when the home, the state folder or stores/
itself is reached through a link (_stores_spellings), and its owners are found under either spelling alike. What a link
inside that folder leads to, and a copy under another name of its own (a hard link), count as in it too
(_stores_inside): the walk leaves them out, and safe_open asks once more about the file it opened. Such a copy is known
by its inode while the one in the folder has it: once hayfind writes that one anew, as a new file, the other name is a
file like any other. With more than _FOLDERS_ASKED folders in there, what they hold is looked up once a second, and a
link or a name made since counts from the next look on.
A deny-list path that is itself a link, or is reached through one (~/.ssh linked to ~/dotfiles/ssh, or ~/.claude to
~/dotfiles/claude), is refused under its real path as well, and so is everything below that (_linked_paths). Its own
spelling always counts, whatever the lookup finds. What this doesn't find:
- a link in a place macOS may guard with a permission question (_untouched): ~/Library, ~/Documents, ~/Desktop and
  ~/Downloads, and other volumes. Nothing in them is looked up, so a deny-list path in ~/Library that is a link is
  refused as spelled only. Where a link leads into such a place, that path is refused as the link spells it, and a
  further link past that point isn't followed;
- a link inside a deny-list folder (~/.ssh a real folder, ~/.ssh/config a link): finding it would mean listing the
  folder. The file it leads to is refused through ~/.ssh and judged by its own name where it is;
- a real path that is the home folder, holds it, or is "/": refusing that would refuse everything, so the deny-list
  path is refused as spelled only.
The name rules (store folders, manager and keychain names, credential file names) match
a name as the volume holds it: a path may spell one another way and still reach it on a case-insensitive volume
(a link may write 'webkit' for 'WebKit'; a long s is an s, a sharp s is "ss"), so such a spelling is matched by
the name its folder's listing holds for it. A user's own folder named like a store in another letter case is read;
a spelling a listing can't settle, or one checked by name only, is matched folded and refused wherever it may
reach a store. The names that hold logins and keys (_secret_name) are matched folded always, however the volume holds
them, so nothing is looked up for them. Every case-insensitive name compare here and in the readers folds a name with
folded(), a canonical caseless match that a second fold never changes, and keeps the casefolded compare it replaced
beside it where a name could otherwise stop matching; the files reader's extension checks use plain lower case, which
gives the same result for its list of extensions. Listing a folder to learn how the volume spells a name in it judges that folder
as a folder (never by the file rules) and decides nothing about reading it. The walk lists each folder once itself
and its listing serves the lookups in it; a link's lookup in a folder the walk hasn't reached yet lists that folder
at most once more for each spelling of it the links use, a walk (none when a kept listing serves), so a walk stays
linear; and a listing is kept across safe_opens while its folder is unchanged, only on the home folder's own volume
and only when that is the Mac's data volume (on another, a change can leave a folder's times and inode as they
were). A folder name the walk skips matches in any letter case and Unicode form, directly and through a link alike.
A browser profile, found by its marker file, is never listed or opened; following a symlink into one may lstat the
path on the way (metadata only) before the target is refused. The look upwards for a marker ends below the home
folder, as spelled or by its real path (_profile_above): a marker in the home itself, or above it, doesn't count.

Each refusal rule is one line tagged `# RULE <name>`. test_s_foundation.py removes them one at a time
and proves the credential test then fails, so no rule is dead weight and none can quietly go missing.

stdlib only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import errno
import functools
import os
import stat
import sys
import time

from hayfind import common as C
from hayfind import denylist

# ------------------------------------------------------------------ the one name fold

folded = denylist.folded          # kept there, so that a program whose guard can't load has it too


# An ASCII name needs no second compare: its earlier form (_low, _nfc_casefold) is its folded form, and a list
# entry whose casefold is ASCII folds to that same casefold (the tests sweep every code point for it), so every match
# the earlier compare finds in an ASCII name the fold finds too. The name rules and _deny_listed skip it there.


def _nfc_casefold(name):
    """The key names were compared by before folded(): NFC, then casefold. It is no canonical caseless match and
    taking it twice can change it, so it never decides alone; it is kept beside folded() wherever a name it matched
    could stop matching, so a refusal or a skip can only gain names."""
    return C.nfc(name).casefold()


_path_key = functools.lru_cache(maxsize=1024)(folded)  # folded() of the deny-list's paths and other fixed paths
_name_key = functools.lru_cache(maxsize=4096)(folded)  # folded() of the names the rules meet (each parent many times)


def _under_folded(p, base):
    """_under(p, base) compared folded, part by part: in any letter case and Unicode form. A path _under() finds
    is found so too (each part folds alone)."""
    return _under(folded(p), _path_key(base))


def _under_either(p, base):
    """_under_folded(p, base), or _under() casefolded as before folded() (kept beside it: a path that matched so
    still matches)."""
    return _under_folded(p, base) or _under(p.casefold(), base.casefold())

# ------------------------------------------------------------------ the deny-list

def _load_deny_lists():
    """denylist.py's core lists plus the extras of the plug-in folders the profile names (plugin_paths). A plug-in
    folder or file that can't be read raises DenyListError, an ImportError: no guard, no collector."""
    return denylist.load(C.SETTINGS.get("plugin_paths") or ())


S = _load_deny_lists()
for _a in denylist.NAMES:
    if not getattr(S, _a, None):
        raise ImportError("the deny-list lacks %s: refusing to run" % _a)

HOME_DIR = os.path.expanduser("~")
LOCAL_DENY = ["~/.claude/sessions"]                     # *.key files
_SAFE_EXT = set(S.DOC_EXT) | set(S.IMAGE_EXT) | set(S.AV_EXT) | set(S.CODE_EXT)
_FILE_PARTS = tuple(list(S.CREDENTIAL_FILE_PARTS) + list(S.CREDENTIAL_NAME_PARTS))
# The name lists as the name rules compare a name folded (folded(): APFS's default, case-insensitive volume takes a
# long s for an s, a sharp s for "ss" and a name in NFD for the same name in NFC, so 'LOCAL STORAGE', 'webkit' or a
# manager's name spelled with long s's open the folders they name there), against the name folded the same way;
# and, kept beside them, the lists casefolded, as a _Spelled name was compared before (_low).
_FOLDED_NAME_PARTS = tuple(folded(x) for x in S.CREDENTIAL_NAME_PARTS)
_FOLDED_STORE_DIRS = frozenset(folded(x) for x in S.BROWSER_STORE_DIRS)
_FOLDED_FILES = frozenset(folded(x) for x in S.CREDENTIAL_FILES)
_FOLDED_FILE_PARTS = tuple(folded(x) for x in _FILE_PARTS)
_FOLDED_SECRET_NAMES = frozenset(folded(x) for x in S.SECRET_NAMES)
_FOLDED_SECRET_ENDINGS = tuple(folded(x) for x in S.SECRET_ENDINGS)
_FOLDED_SECRET_FILES = _FOLDED_SECRET_NAMES.union(folded(x) for x in S.SECRET_FILES)
_FOLDED_SECRET_FILE_ENDINGS = _FOLDED_SECRET_ENDINGS + tuple(folded(x) for x in S.SECRET_FILE_ENDINGS)
_FOLD_NAME_PARTS = tuple(x.casefold() for x in S.CREDENTIAL_NAME_PARTS)
_FOLD_STORE_DIRS = frozenset(x.casefold() for x in S.BROWSER_STORE_DIRS)
_FOLD_FILES = frozenset(x.casefold() for x in S.CREDENTIAL_FILES)
_FOLD_FILE_PARTS = tuple(x.casefold() for x in _FILE_PARTS)
_DEPTH = "depth"                                        # in a lookup cache: how many lookups are in hand
_MAX_DEPTH = 8
_LISTING = "listing"                                    # in a lookup cache: (_LISTING, folder) -> what _listing found
_HOMES = "homes"                                        # in the walk's: _home_spellings() as it listed the folder in hand
_WALKED = "walked"                                      # (_WALKED, folder) -> the walk's own entries of that folder
_CLEAR = "clear"                                        # (_CLEAR, folder + "/") -> no name in it meets a rule (_clear)
_NO_FOLDER = "no folder"                                # _listing: no such folder, so no name in it reaches anything
_KEPT = {}                                              # resolved folder -> (its identity, its listing): _kept_listing
_KEPT_MAX = 64                                          # folders whose listing is kept (then all are let go)
_GUARDED = frozenset(("library", "documents", "desktop", "downloads"))  # folders of a home: _untouched
_ELSEWHERE = frozenset(("library", "volumes", "network", "net", "home"))  # folders of "/": _untouched
_LINKS_KEPT = 1.0                                       # seconds what _linked_paths found is kept
_LINKS_SLOW = 5.0                                       # seconds: a look that took longer isn't kept
_LINKED = None                                          # (kept until, CRED_PATHS, _home_spellings(), paths)
_INSIDE = None                                          # (stores, kept until, HOME_DIR, its folders, what they hold)
_FOLDERS_ASKED = 64                                     # folders in stores/ that are asked every time (_stores_inside)
STORE_COPY = "a store copy of hayfind's (the apple reader only)"
_SETTLED = 3.0                                          # seconds: a folder changed more recently is listed every time


DATA_VOLUME = "/System/Volumes/Data"                    # every path on the data volume has a second spelling here
_DATA_PARTS = tuple(folded(x) for x in DATA_VOLUME.split("/"))
_DATA_CASEFOLDED = tuple(x.casefold() for x in DATA_VOLUME.split("/"))
_DATA_LOWER = DATA_VOLUME.lower()


def _under(p, base):
    return p == base or p.startswith(base.rstrip("/") + "/")


def _without_data_volume(p):
    """`p` without a leading /System/Volumes/Data (in any letter case and Unicode form, its parts compared folded or
    casefolded: a part that folds to more or fewer letters, such as an "st" ligature, is still found): the same
    place, as the deny-list spells it (/System/Volumes/Data/Users/me/.ssh is /Users/me/.ssh). Of two leading slashes,
    which os.path.normpath keeps, one goes too. Every compare of a path with a place takes it off both (_deny_key,
    _home_forms, _linked_paths, _untouched, _in_stores): the home, and so a place in it, may be spelled this way."""
    if p.startswith("//"):
        p = p[1:]
    if p.isascii():                                      # an ASCII part folds letter for letter: compared in place
        n = len(DATA_VOLUME)
        while p[:n].lower() == _DATA_LOWER and p[n:n + 1] in ("", "/"):
            p = p[n:] or "/"
        return p
    n = len(_DATA_PARTS)
    while True:
        parts = p.split("/", n)                          # the first n parts, then the rest
        if len(parts) < n:
            return p
        for a, b, c in zip(parts, _DATA_PARTS, _DATA_CASEFOLDED):
            if folded(a) != b and a.casefold() != c:
                return p
        p = "/" + parts[n] if len(parts) > n else "/"


def _normpath(p):
    """os.path.normpath(p) with one leading slash, which a path in its normal form is spared. normpath keeps two, and
    macOS reads them as one."""
    if denylist.is_normal(p):
        return p
    p = os.path.normpath(p)
    return p[1:] if p.startswith("//") else p


def _abspath(path):
    """os.path.normpath(os.path.abspath()) of a path in NFC, which one in its normal form is spared."""
    p = C.nfc(str(path))
    return p if denylist.is_normal(p) else os.path.normpath(os.path.abspath(p))


def _realpath(path):
    """os.path.realpath(path), for the few places the guard looks up again for every file. realpath looks at each folder
    on the way in turn. macOS answers for all of them in one look: under "/.nofollow" a path is found only when no
    link is on the way to it, so what is found there and is no link itself is its own real path. So is a path at which
    nothing is, in a folder that is its own real path (the folder of the stores, before a store is in it). Everything
    else (a link, a folder that can't be looked at, a macOS without "/.nofollow") is realpath's to say, as it was."""
    if denylist.is_normal(path) and not path.startswith("/."):
        try:
            if not stat.S_ISLNK(os.lstat("/.nofollow" + path).st_mode):
                return path
        except FileNotFoundError:
            try:
                if stat.S_ISDIR(os.lstat("/.nofollow" + os.path.dirname(path)).st_mode):
                    return path
            except (OSError, ValueError):
                pass
        except (OSError, ValueError):
            pass
    return os.path.realpath(path)


def _home_spellings(home=None):
    """The home folder `home` (default HOME_DIR) as spelled, normalised, and, when the path to it runs through a
    link (a home under /tmp is under /private/tmp), its real path too. _resolve follows every link before a path
    is judged, so a place under the home must be found under either spelling. A home with no link on its path (as a
    home under /Users usually is) has one spelling. Only the folders on the home's own path are looked at (_realpath),
    never anything inside the home."""
    spelled = _normpath(os.fspath(home or HOME_DIR))
    real = _normpath(_realpath(spelled))
    return (spelled,) if real == spelled else (spelled, real)


def _home_forms(path, homes):
    """`path`, and, when it is at or under the home as spelled (homes[0]; either may be spelled through the data
    volume), the same place under each other spelling of the home (_home_spellings)."""
    out, p, first = [path], _without_data_volume(path), _without_data_volume(homes[0])
    if _under(p, first):
        out += [os.path.normpath(h + p[len(first):]) for h in homes[1:]]
    return out


def deny_paths(home=None):
    """The deny-list's CREDENTIAL_PATHS plus LOCAL_DENY, expanded against `home` (default: HOME_DIR), each
    under both spellings of the home when the path to it runs through a link (_home_spellings), so an entry is
    found as _resolve spells it too. Only adds: the entries as spelled are all there, as before.
    The tests add a fake home's copy to CRED_PATHS, as the sweep's selftest does."""
    homes = _home_spellings(home)
    out = []
    for p in list(S.CREDENTIAL_PATHS) + LOCAL_DENY:
        out += _home_forms(os.path.normpath(homes[0] + p[1:]) if p.startswith("~") else os.path.normpath(p), homes)
    return out


_first_spellings = functools.lru_cache(maxsize=16)(_home_spellings)     # as a home was found when first asked for


@functools.lru_cache(maxsize=16)
def _safari_dirs(safari, home, homes):
    """Safari's folder `safari` (SAFARI) and, when it is under the home folder `home` (HOME_DIR) and the path to the
    home runs through a link, the same folder under the home's real path, as deny_paths spells the deny-list's
    paths: under `homes`, the home's spellings now (_home_spellings), and those it had when first asked for, as
    CRED_PATHS keeps the ones it was made with. So once the home's link is moved, both places count."""
    safari = os.path.normpath(safari)
    return tuple(dict.fromkeys(_home_forms(safari, homes) + _home_forms(safari, _first_spellings(home))))


CRED_PATHS = deny_paths()
SAFARI = os.path.normpath(os.path.expanduser(S.SAFARI_DIR))


class Refused(Exception):
    """`sure`: the refusal isn't a guess (refused_for_sure)."""

    def __init__(self, path, reason, sure=False):
        super().__init__("%s: %s" % (reason, path))
        self.path, self.reason, self.sure = str(path), reason, sure


class Evicted(Exception):
    """The file is an iCloud placeholder (SF_DATALESS), or opening it said EDEADLK: counted and skipped,
    never downloaded."""
    def __init__(self, path):
        super().__init__("evicted from iCloud: %s" % path)
        self.path = str(path)

# ------------------------------------------------------------------ refusals (sweep.py's semantics)

def refuse(path, is_dir=None, on_disk=False, _seen=None, _root=False):
    """A reason string if `path` must not be listed, stat'ed or opened, else None. Names are inspected (and, with
    is_dir None, the path's own lstat, as in the sweep: callers here always pass is_dir). The deny-list's paths and
    Safari's folder are compared folded (folded(), or casefolded as before), as a case-insensitive volume (APFS's
    default) finds them: ~/.SSH/config is ~/.ssh/config there; and without a leading /System/Volumes/Data, the data
    volume's own spelling of the same path. Both are listed under the home folder as spelled and, when the path to it
    runs through a link, under its real path too (deny_paths, _safari_dirs), as the home is found at
    each call, or, for the walk, at each folder it lists (_HOMES in _seen); and a place spelled through the data volume is compared without it, as the path is (_deny_key). Where a
    deny-list path is a link or is reached through one, its real path is refused as well (_linked_paths): that reads
    the links on the deny-list's own paths, at most once in _LINKS_KEPT seconds, and never touches `path`.

    The name rules match a name as the volume holds it: the browser-store folders as written, the manager and
    keychain names and the credential file names folded or lower-cased. A path may spell a name another way and
    still reach it on such a volume ('webkit' opens 'WebKit', a long s is an s). So a name some spelling of which a
    rule meets is, with on_disk, matched as its folder's listing holds it (_held, _on_disk): a user's own
    'Databases' folder is read, and 'webkit' for a store's 'WebKit' folder is refused. Without on_disk (by name
    only: nothing is stat'ed or listed), or where the listing can't tell, it is matched folded (_Spelled), so it is
    refused wherever it may reach a store. _seen is a lookup cache the caller may share across calls. _root: `path` is a
    root, which is judged by the file rules too; the names that hold logins and keys only as a file's don't count for
    it, since a root is read only when it is a folder."""
    p = _normpath(C.nfc(str(path)))
    q = _without_data_volume(p)
    qn = folded(q)                                       # folded, and casefolded as before (kept beside it)
    qf = None if q.isascii() else q.casefold()           # (an ASCII path: the fold alone, the note at folded())
    if _deny_listed(q, p, qn, qf): return "credential store (deny-list)"  # RULE deny-list
    homes = (_seen or {}).get(_HOMES) or _home_spellings()
    linked = _linked_paths(homes=homes)
    if linked and _deny_listed(q, p, qn, qf, linked): return "credential store (a deny-list path is a link to it)"  # RULE deny-list-link
    for safari in _safari_dirs(SAFARI, HOME_DIR, homes):    # as spelled, and under the home's real path
        k, cf = _deny_key(safari)
        if qn.startswith(k + "/") or (qf is not None and qf.startswith((cf or k) + "/")):
            first = q.split("/")[k.count("/") + 1]       # neither fold adds or drops a "/"
            if first not in S.SAFARI_ALLOWED:
                return "browser profile (Safari, not one of the three allowed items)"
    if on_disk and _seen is None:
        _seen = {}
    parts = p.split("/")
    for i in () if _clear(p, parts, _seen) else range(len(parts) - 1):      # every parent folder
        if _secret_name(parts[i], True): return SECRET_FOLDER  # RULE parent-secret
        comp = _held(parts, i, True, on_disk, _seen)
        if _manager(comp): return "credential store (password manager / keychain name)"  # RULE parent-manager
        if _store_dir(comp): return "browser storage (%s)" % comp  # RULE parent-browser-store
    if is_dir is None:
        try:
            is_dir = stat.S_ISDIR(os.lstat(p).st_mode)
        except OSError:
            is_dir = False
    if is_dir and _secret_name(parts[-1], True): return SECRET_FOLDER  # RULE dir-secret
    if not is_dir and _secret_name(parts[-1], _root): return "credential-like file name"  # RULE file-secret
    name = _held(parts, len(parts) - 1, is_dir, on_disk, _seen)
    if is_dir:
        if _manager(name): return "credential store (password manager / keychain name)"  # RULE dir-manager
        if _store_dir(name): return "browser storage (%s)" % name  # RULE dir-browser-store
        return None
    if _file_name(name): return "credential-like file name"  # RULE file-exact
    if _safe_ext(name):
        return None                                     # a document, picture or script, whatever its name says
    if _file_part(name): return "credential-like file name"  # RULE file-parts
    return None


def _deny_listed(q, p, qn, qf, paths=None):
    """True when a path is at or under one of `paths` (default: the deny-list's, CRED_PATHS): `q` the path without the
    data volume, compared folded and, kept beside that, casefolded as before folded(); and `p`, the path as written,
    where taking the data volume off changed it, compared the same two ways (a spelling of the data volume only the
    fold takes off was compared as written before, and still is). `qn` is q folded and `qf` q casefolded, None for an
    ASCII path, which needs only the folded compare (see the note at folded())."""
    keys, before = [qn], ([] if qf is None else [qf])
    if q != p:
        keys.append(folded(p))
        if not p.isascii():
            before.append(p.casefold())
    at, below, cf_at, cf_below = _deny_keys(tuple(CRED_PATHS if paths is None else paths))
    if any(x in at or x.startswith(below) for x in keys):
        return True
    return any(x in cf_at or x.startswith(cf_below) for x in before)


@functools.lru_cache(maxsize=16)
def _deny_keys(paths):
    """The keys (_deny_key) of all of `paths`, to compare a path with them in one step: the folded ones, what a path
    below one of them begins with, and the same two of the casefolded ones. A path is in the first or begins with one
    of the second just when _under() finds it at or under one of them."""
    folds = [_deny_key(c)[0] for c in paths]
    before = [cf for _k, cf in map(_deny_key, paths) if cf is not None]
    return (frozenset(folds), tuple(k.rstrip("/") + "/" for k in folds),
            frozenset(before), tuple(k.rstrip("/") + "/" for k in before))


@functools.lru_cache(maxsize=1024)
def _deny_key(c):
    """The keys every path rule compares a protected place by, a deny-list path, what one leads to through a link
    (_linked_paths) and Safari's folder alike: without the data volume, as the path asked for is compared, then folded,
    and casefolded as before, None for an ASCII path (a path whose casefold is ASCII folds to that same casefold, the
    note at folded(), so the folded compare finds all the casefolded one would). An entry that is the data volume
    itself is kept: without it, it would be "/" and refuse everything."""
    if c.startswith("//"):
        c = "/" + c.lstrip("/")                          # one leading slash, as the path asked for has (refuse)
    rest = _without_data_volume(c)
    c = c if rest == "/" else rest
    return folded(c), (None if c.isascii() else c.casefold())


def _untouched(p, homes):
    """True when `p` is a place _linked_paths never looks up: one macOS may guard with a permission question, which a
    background job must neither raise nor wait on. Apple documents no list of those places, says it changes, and says
    a guarded one may raise the question, so these are left out whole: ~/Library, ~/Documents, ~/Desktop and
    ~/Downloads (in the home, and in any folder of /Users), /Library, and other volumes and network mounts (a home
    folder on one is looked up)."""
    k = folded(_without_data_volume(p))
    parts = k.split("/")
    for h in homes:
        if _under(k, h):
            return k[len(h.rstrip("/")) + 1:].split("/", 1)[0] in _GUARDED
        if _under(h, k):
            return False                                 # on the way to the home
    return parts[1] in _ELSEWHERE or (parts[1] == "users" and parts[3:4] and parts[3] in _GUARDED)


def _spelled_real(path, homes, links):
    """Every path the links on the way to `path` spell for it, one after the other, the real path last; [] when no
    link is met or they loop. `homes` as for _untouched; `links` keeps what each place was found to be, for one
    lookup of the whole list. Each part is read with os.readlink alone, which says whether it is a link and where it
    leads: nothing is listed, opened or stat'ed. From the first part that can't be read (missing, or refused by the
    system) or mustn't be (_untouched), the rest is taken as spelled."""
    todo, out, found, hops = path.split("/")[1:], "/", [], 0
    while todo:
        name = todo.pop(0)
        if name in ("", "."):
            continue
        if name == "..":
            out = os.path.dirname(out)
            continue
        out = os.path.join(out, name)
        if out not in links:
            links[out] = _link_at(out, homes)
        target = links[out]
        if target is False:
            continue                                     # no link
        if target is None:
            break
        hops += 1
        if hops > 40:
            return []
        out = "/" if target.startswith("/") else os.path.dirname(out)
        todo = target.split("/") + todo
        found.append(os.path.normpath(C.nfc("/".join([out] + todo))))
    return found


def _link_at(p, homes):
    """Where the link `p` leads; False when it is no link; None when that can't be read or mustn't be (_untouched)."""
    if _untouched(p, homes):
        return None
    try:
        return os.readlink(p)
    except OSError as e:
        return False if e.errno == errno.EINVAL else None
    except ValueError:                                   # no path at all (a NUL in a plug-in's entry)
        return None


def _linked_paths(fresh=False, homes=None):
    """The paths CRED_PATHS leads to through links (_spelled_real), refused beside it; () when none of its paths runs
    through one. A path under the home is given under both spellings of the home, as deny_paths does. One that is the
    home folder, holds it, or is "/" is left out: refusing it would refuse everything. Kept for _LINKS_KEPT seconds
    and looked up again when the list or a spelling of the home changes (`homes`: _home_spellings(), when the caller
    has it), so a link moved while a process runs is followed within that time, and the home's own at once;
    `fresh` looks it up now, as each check of a root, so the start of each walk, does (check_root), and each path a
    caller has in hand (_resolve: an --in folder, an exclude.paths entry)."""
    global _LINKED
    now, kept, spelled = time.monotonic(), _LINKED, homes or _home_spellings()
    if not fresh and kept is not None and now < kept[0] and kept[1] == CRED_PATHS and kept[2] == spelled:
        return kept[3]
    homes = tuple(folded(_without_data_volume(C.nfc(h))) for h in spelled)
    links, out = {}, []
    for c in CRED_PATHS:
        for real in _spelled_real(c, homes, links):
            r = _without_data_volume(real)
            k = folded(r)
            if any(_under(h, k) for h in homes):
                continue
            out.append(real)
            for h in spelled:
                h = _without_data_volume(C.nfc(h))
                if _under(r, h):
                    out += [os.path.normpath(o + r[len(h):]) for o in spelled]
                    break
    have = set(CRED_PATHS)
    linked = tuple(p for p in dict.fromkeys(out) if p not in have)
    kept = _LINKED                                       # once: another thread may take it away meanwhile
    if kept is not None and kept[4] > now:               # its look, begun later, is back already
        return linked
    done = time.monotonic()
    # counted from the look's end, so that a slow drive's answer serves the questions right after it; from its start
    # when it took longer than _LINKS_SLOW: one that a dead drive held up says what was true back then
    _LINKED = ((done if done - now < _LINKS_SLOW else now) + _LINKS_KEPT, list(CRED_PATHS), spelled, linked,
               now)
    return linked


class _Spelled(str):
    """A name as a path spells it, where the name the volume holds for it isn't known: the name rules match it
    folded (folded(): in any letter case and Unicode form), as a case-insensitive volume finds a name, or, kept
    beside that, casefolded as before (_low)."""


def _low(name):
    """`name` as the name rules compared it before folded(): a _Spelled name casefolded, a held name lower-cased."""
    return name.casefold() if isinstance(name, _Spelled) else name.lower()


def _holds_part(key, parts):
    for part in parts:                                   # (any() over a generator costs three times this)
        if part in key:
            return True
    return False


def _manager(name):
    """A password manager's or keychain's name (CREDENTIAL_NAME_PARTS) is part of `name`: folded, or as before."""
    if _holds_part(_name_key(name), _FOLDED_NAME_PARTS):
        return True
    if name.isascii():
        return False                                     # nothing more as before (the note at folded())
    low = _low(name)
    return any(part in low for part in (_FOLD_NAME_PARTS if isinstance(name, _Spelled) else S.CREDENTIAL_NAME_PARTS))


SECRET_FOLDER = "credential store (a folder name that holds logins or keys anywhere)"     # by the name alone


def _secret_name(name, is_dir):
    """`name`, a folder's (is_dir) or a file's, holds logins or keys wherever it sits (SECRET_NAMES, SECRET_ENDINGS;
    a file's: SECRET_FILES and SECRET_FILE_ENDINGS too): folded whether the disk holds it or a path spells it, so no
    letter case, Unicode form or listing changes the answer, and nothing is looked up for it."""
    k = _name_key(name)
    if is_dir:
        return k in _FOLDED_SECRET_NAMES or k.endswith(_FOLDED_SECRET_ENDINGS)
    return k in _FOLDED_SECRET_FILES or k.endswith(_FOLDED_SECRET_FILE_ENDINGS)


def _store_dir(name):
    """`name` is a browser store's folder (BROWSER_STORE_DIRS): a _Spelled name folded, or casefolded as before; a
    name the volume holds, as written (a user's own 'Databases' folder is no store's)."""
    if isinstance(name, _Spelled):
        return _name_key(name) in _FOLDED_STORE_DIRS or (not name.isascii() and name.casefold() in _FOLD_STORE_DIRS)
    return name in S.BROWSER_STORE_DIRS


def _file_name(name):
    """`name` is a credential file's whole name (CREDENTIAL_FILES): folded, or as before."""
    if _name_key(name) in _FOLDED_FILES:
        return True
    return not name.isascii() and _low(name) in (_FOLD_FILES if isinstance(name, _Spelled) else S.CREDENTIAL_FILES)


def _safe_ext(name):
    """`name` ends in a document's, picture's, sound's or script's extension, folded and as before alike: this lets
    a name past the file-part rule, so it holds only where both readings agree and never for more names than
    either."""
    forms = (_name_key(name),) if name.isascii() else (_name_key(name), _low(name))
    for k in forms:
        head, _dot, ext = k.rpartition(".")              # os.path.splitext's: none for a name that begins with its dots
        if ext not in _SAFE_EXT or not head.strip("."):
            return False
    return True


def _file_part(name):
    """A credential file's or a manager's name is part of `name` (CREDENTIAL_FILE_PARTS, CREDENTIAL_NAME_PARTS):
    folded, or as before."""
    if _holds_part(_name_key(name), _FOLDED_FILE_PARTS):
        return True
    if name.isascii():
        return False                                     # nothing more as before (the note at folded())
    low = _low(name)
    return any(part in low for part in (_FOLD_FILE_PARTS if isinstance(name, _Spelled) else _FILE_PARTS))


def _meets(name, is_dir):
    """Whether a name rule of refuse()'s that needs the name as the volume holds it meets `name`: a folder's (is_dir)
    or a file's. (The others, _secret_name's, it asks first.)"""
    if is_dir:
        return _manager(name) or _store_dir(name)
    return _file_name(name) or (not _safe_ext(name) and _file_part(name))


def inside(name, is_dir):
    """refuse() for one name in an archive's file, a folder's (is_dir) or a file's: the reason, or None. An archive says
    how each name is written, so it is compared as the names in a listing are; the deny list's paths aren't in one."""
    if _secret_name(name, is_dir):
        return SECRET_FOLDER if is_dir else "credential-like file name"
    if not _meets(name, is_dir):
        return None
    return "credential store or browser storage (%s)" % name if is_dir else "credential-like file name"


def _clear(p, parts, seen):
    """True when no spelling of any parent folder's name in `p` meets a name rule, so there is none to look up or
    refuse: a fact about the text alone, found once for each folder in `seen` (a walk asks for every file in it)."""
    if seen is None:
        return False
    key = (_CLEAR, p[:p.rfind("/") + 1])
    if key not in seen:
        clear, d = True, ""
        for x in parts[:-1]:                             # each folder on the way too: _resolve() asks for it next
            d += x + "/"
            on = (_CLEAR, d)
            if on not in seen:
                seen[on] = clear and not (_secret_name(x, True) or _meets(_Spelled(x), True) or _meets(x, True))
            clear = seen[on]
        seen[key] = clear
    return seen[key]


def refused_for_sure(path, is_dir=False, _seen=None):
    """Whether refuse(on_disk=True) says no to `path` for what it knows, and not because it couldn't look: a place the
    deny-list or Safari's rule names, or a name a rule meets as its folder holds it or, where the disk doesn't say, as
    it is written. Else a no of refuse() is a guess, right for what is about to be opened, and no reason to delete
    what was read before (hayfind.removal)."""
    return refuse(path, is_dir=is_dir, on_disk=_NO_GUESS, _seen=_seen) is not None


_NO_GUESS = "no guess"                 # refuse()'s on_disk, for refused_for_sure()


def _held(parts, i, is_dir, on_disk, seen):
    """parts[i] as refuse()'s name rules match it: as written when no spelling of it meets a rule; else, with
    on_disk, the name the volume holds for it (_on_disk); else, or when that can't be told, a _Spelled (as written
    with _NO_GUESS)."""
    name = parts[i]
    if not _meets(_Spelled(name), is_dir):
        return name
    if on_disk:
        folder = "/".join(parts[:i]) or ("/" if parts[0] == "" else ".")
        held = _on_disk(folder, name, is_dir, seen)
        if held is not None:
            return held
    return name if on_disk == _NO_GUESS else _Spelled(name)


def _on_disk(folder, name, is_dir, seen):
    """The name `folder` holds for `name` (_look), once per folder and name in `seen`. A lookup that comes back to
    one still in hand (links in a loop), or that would nest deeper than _MAX_DEPTH, can't tell: None."""
    key = (folder, name, bool(is_dir))
    if key in seen:
        return seen[key]
    depth = seen.get(_DEPTH, 0)
    if depth >= _MAX_DEPTH:
        return None
    seen[key] = None
    seen[_DEPTH] = depth + 1
    try:
        held = _look(folder, name, is_dir, seen)
    finally:
        seen[_DEPTH] = depth
    seen[key] = held
    return held


def _look(folder, name, is_dir, seen):
    """The name `folder` holds for `name`: `name` itself when its listing holds it as written, or when nothing there
    answers to it (no entry folds to it and it can't be lstat'ed: nothing to reach); else the entry a
    case-insensitive volume opens for it (folded alike, or casefolded alike as before; of two, the one a rule
    meets). An entry found only by the fold and met by no rule settles nothing the casefolded compare didn't: the
    answer is then what it was before (None when the name can be lstat'ed), so a name refused before is still
    refused. None when it can't be told: the folder resolves into a refused place, is or sits in a browser
    profile, or can't be listed (_listing, which lists each folder once per lookup cache, and keeps a listing while
    its folder is unchanged). It opens no file, and a folder only to list it (_kept_listing)."""
    listing = _listing(folder, seen)
    if listing is None:
        return None
    if listing is _NO_FOLDER:
        return name                                      # no such folder: nothing to reach
    if name in listing.names:
        return name
    held = next((n for n in listing.matches(name) if _meets(n, is_dir)), None)
    if held is not None:
        return held
    hits = listing.matches(name, folded_too=False)
    if not hits:
        return None if os.path.lexists(os.path.join(listing.real, name)) else name
    return hits[0]


def _listing(folder, seen):
    """What `folder` holds, for _look (_Names); _NO_FOLDER when there is no such folder; None when it can't be
    told: the folder resolves into a refused place, is or sits in a browser profile, or can't be listed. Found once
    per folder as spelled in `seen`, and from the walk's own listing of it when the walk has one in hand (_WALKED),
    else from a listing kept while the folder is unchanged (_kept_listing), so however many of its names are looked
    up in one call, a folder is listed once for each way it is spelled; across calls it is listed again only when
    no kept listing serves: on a volume other than the home folder's, and on every volume when the home folder is
    not on the Mac's data volume; once it changed; when its identity after it was listed differs from before; while
    it changed in the last _SETTLED seconds; or once the kept listings were let go (_KEPT_MAX). Listing a folder
    only to learn how the volume spells a name in it is no decision to read the folder: it is resolved and judged
    as a folder (never by the file rules), and whether it may be read is decided where the walk, safe_open,
    rederive or check_root reach it. It lists only a folder every folder rule lets through, opens it only to list
    it (_kept_listing), and opens no file. A lookup that comes back to this folder while it is in hand can't
    tell."""
    key = (_LISTING, folder)
    if key in seen:
        return seen[key]
    seen[key] = None
    walked = seen.pop((_WALKED, folder), None)
    try:
        real = _resolve(folder, seen, is_dir=True)
    except Refused:
        return None
    try:
        if _profile_above(real):                         # never a browser profile's folder or one inside it
            return None
    except CantTell:
        return None
    if walked is not None:
        seen[key] = _Names(real, [C.nfc(e.name) for e in walked])
    else:
        seen[key] = _kept_listing(real)
    return seen[key]


class _Names(object):
    """What _listing found in a folder: `real` its resolved path, `names` its names (NFC); folds() those names by
    their key, folded() and, kept beside it, casefold (as before), each list sorted, made the first time a lookup
    needs it (a name the listing holds as written needs none)."""
    __slots__ = ("real", "names", "_folds")

    def __init__(self, real, names):
        self.real, self.names, self._folds = real, frozenset(names), None

    def folds(self):
        if self._folds is None:
            folds = {}
            for n in sorted(self.names):
                for key in ((True, folded(n)), (False, n.casefold())):
                    folds.setdefault(key, []).append(n)
            self._folds = folds
        return self._folds

    def matches(self, name, folded_too=True):
        """The names here a case-insensitive volume may open for `name`, sorted: those casefolded alike (as before)
        and, with folded_too, those folded alike."""
        folds = self.folds()
        found = set(folds.get((False, name.casefold()), ()))
        if folded_too:
            found.update(folds.get((True, folded(name)), ()))
        return sorted(found)


def _identity(st):
    return st.st_dev, st.st_ino, st.st_mtime_ns, st.st_ctime_ns


@functools.lru_cache(maxsize=None)
def _home_volume():
    """The device (st_dev) of the volume the account's home folder is on, as the password database names that
    folder (not HOME, which a caller can point anywhere), when it is the Mac's own data volume (DATA_VOLUME); None
    when the home folder is on another volume, as one on a network share is, or when it can't be told. A listing is
    kept only for a folder on this device (_kept_listing). Found once a process."""
    import pwd                                           # here: only a lookup that may keep a listing needs it
    try:
        dev = os.stat(pwd.getpwuid(os.getuid()).pw_dir).st_dev
        if dev == os.stat(DATA_VOLUME).st_dev:
            return dev
    except (KeyError, OSError):
        pass
    return None


class _OpenFolder(int):
    """A folder's descriptor, open for _kept_listing, that also names the path it was opened by. os.stat and
    os.scandir take it as the descriptor it is (an int: a descriptor is taken before a path), so the folder's identity
    and its listing both come from the one folder that was opened, wherever its path leads by then; os.fspath gives
    the path, so whatever wraps os.stat or os.scandir to see which folder they reach is given the folder's path."""

    def __new__(cls, fd, path):
        self = int.__new__(cls, fd)
        self.path = path
        return self

    def __fspath__(self):
        return self.path


def _kept_listing(real):
    """The listing of the resolved folder `real` (_Names), _NO_FOLDER or None, as _listing says, kept across lookups
    (and so across safe_opens) while the folder is unchanged, so reads under one folder list its parent once for
    each way it is spelled rather than once a read. A listing is kept only for a folder on the home folder's own
    volume, and only when that is the Mac's data volume (_home_volume): there this Mac's clock stamps a folder's
    times in nanoseconds and the system sets its ctime itself, so adding, removing or renaming a name in it changes
    its mtime and ctime, and a folder made again gets a new inode. A folder on any other volume (an external disk, a
    memory card, a share) is listed on every lookup: there a change can leave its device, inode, mtime and ctime as
    they were (times kept in coarse steps by a clock behind this one, or put back by a program where ctime is a copy
    of mtime, as on FAT and exFAT, and FAT gives a folder made again its old inode). A kept listing serves while a
    stat of `real` gives the identity it was kept with: the device, inode, mtime and ctime of the folder it lists.
    Otherwise the folder is opened (as a folder, and not through a link in its own place: a link found there since
    it was resolved can't be told) and listed through that descriptor; when the path's stat lets its listing be kept
    (on that volume, and settled), the folder's identity is read from the same descriptor before it is listed and
    again after, and the listing is kept, with that identity, only when both reads give the same and let it be kept
    too. So a kept listing is always the listing of the folder whose identity it is kept with, whatever a swap
    of the folder or of a parent, made and undone at any step, put at the path meanwhile: another folder's listing
    is kept under that other folder's identity, which a stat of the path no longer gives once the swap is undone,
    so it serves nothing. A folder changed while it was listed, or within the last _SETTLED seconds, is listed and
    not kept, so a change in the same step of its times can't be hidden. At most _KEPT_MAX folders are kept (each
    step on _KEPT is one dict operation, so threads need no lock); the guard rules that let _listing reach the
    folder are applied on every lookup, kept or not."""
    try:
        st = os.stat(real)
    except OSError as e:
        return _NO_FOLDER if e.errno in (errno.ENOENT, errno.ENOTDIR) else None
    kept = _KEPT.get(real)
    if kept is not None and kept[0] == _identity(st):
        return kept[1]
    keep = st.st_dev == _home_volume() and time.time() - max(st.st_mtime, st.st_ctime) > _SETTLED
    try:
        fd = os.open(real, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    except OSError as e:
        if e.errno == errno.ENOENT or (e.errno == errno.ENOTDIR and not stat.S_ISDIR(st.st_mode)):
            return _NO_FOLDER
        return None                                      # a link in its place now, or it can't be opened
    try:                                                 # straight after the open: closed whatever stops the listing
        folder = _OpenFolder(fd, real)
        try:
            if keep:                                     # else nothing is kept, and no identity is needed
                st = os.stat(folder)                     # the folder opened, by its descriptor
                ident = _identity(st)
                keep = st.st_dev == _home_volume() and time.time() - max(st.st_mtime, st.st_ctime) > _SETTLED
            with os.scandir(folder) as it:               # listed through the same descriptor
                names = [C.nfc(e.name) for e in it]
        except OSError as e:
            return _NO_FOLDER if e.errno in (errno.ENOENT, errno.ENOTDIR) else None
        if keep:
            try:
                keep = _identity(os.stat(folder)) == ident   # unchanged while it was listed
            except OSError:
                keep = False
    finally:
        os.close(fd)
    listing = _Names(real, names)
    if not keep:
        _KEPT.pop(real, None)
        return listing
    if len(_KEPT) >= _KEPT_MAX:
        _KEPT.clear()
    _KEPT[real] = (ident, listing)
    return listing


def _profile_marker(d):
    """The name of a browser-profile marker file inside folder d, else None (lstat: no follow, no open). Only "no such
    file" and "not a folder" say that there is none: raises CantTell when the disk answers anything else."""
    d, error = os.path.join(d, ""), None
    for m in sorted(S.BROWSER_PROFILE_MARKERS):
        try:
            os.lstat(d + m)
            return m
        except OSError as e:
            if e.errno not in (errno.ENOENT, errno.ENOTDIR):
                error = e.errno or errno.EIO
        except ValueError:                               # a NUL: no path at all
            return None
    if error is not None:
        raise CantTell(d, error)
    return None


def _profile_above(d):
    """(folder, marker file name) for the first folder that holds a browser-profile marker, from folder `d` upwards;
    None when none does. The look ends at the home folder, which isn't looked at itself, nor is anything above it:
    a file named like a marker there would refuse the whole home. The home counts under each of its spellings
    (_home_spellings, looked up once a call), so a home reached through a link ends the look as any other does. They
    are compared as written but for the Unicode form: in another letter case, or through another link, the home is a
    folder like any other, and the look goes on past it. "//" is an end as "/" is
    (os.path.dirname never gets past either). Raises CantTell when a folder on the way can't be asked and none above it
    holds a marker."""
    unsure = None
    ends = {"/", "//", ""}.union(C.nfc(h) for h in _home_spellings())
    while C.nfc(d) not in ends:
        try:
            m = _profile_marker(d)
        except CantTell as e:
            m, unsure = None, unsure or e
        if m:
            return d, m
        d = os.path.dirname(d)
    if unsure is not None:
        raise unsure
    return None


def _stores_spellings():
    """The store copies' folder as spelled, normalised, and, when the path to it runs through a link (a home folder or
    a state folder reached through one, or stores/ itself a link), its real path too: _resolve follows every link
    before a path is judged, so a copy must be found under either, as _home_spellings has it for the home. Looked up
    on every call, never kept, so a link moved while a process runs is followed to where it leads now."""
    spelled = _normpath(C.nfc(str(C.P.stores)))
    real = _normpath(C.nfc(_realpath(str(C.P.stores))))
    return (spelled,) if real == spelled else (spelled, real)


def _stores_inside():
    """What lies in the store copies' folder now: (links, copies, blind). `links` gives, for each real path a link in
    there leads to (and each path on the way, _spelled_real), the link's own place; `copies` gives a file's place by its
    device and inode, which every other name of the file shares; `blind` is the error when a folder in there couldn't
    be listed, else None. A link is read, never followed here, so nothing outside the folder is looked at. A link that
    leads into the folder itself is left out (what it reaches is judged where it is), and so is one to the home, to the
    stores or to a folder that holds one of them: refusing that would refuse everything. Kept while every folder in
    there is unchanged; with more than _FOLDERS_ASKED of them, for a second."""
    global _INSIDE
    top, kept = str(C.P.stores), _INSIDE
    if kept is not None and kept[0] == top and kept[2] == HOME_DIR:
        if time.monotonic() < kept[1] if len(kept[3]) > _FOLDERS_ASKED else all(_mark(d) == m for d, m in kept[3]):
            return kept[4]
    homes = tuple(folded(_without_data_volume(C.nfc(h))) for h in _home_spellings())
    spellings = _stores_spellings()
    stores = tuple(folded(_without_data_volume(s)) for s in spellings)
    links, copies, blind, looked = {}, {}, None, {}
    marks, todo = [(top, _mark(top))], [spellings[-1]]   # its real path: the disk's word for one spelled with a ".."
    while todo:
        d = todo.pop()
        marks.append((d, _mark(d)))                      # before the listing: a change during it is seen next time
        try:
            with os.scandir(d) as it:
                entries = sorted(it, key=lambda e: e.name)
        except (FileNotFoundError, NotADirectoryError):
            continue
        except OSError as e:
            blind = e.errno
            continue
        for e in entries:
            p = os.path.join(d, e.name)
            try:
                if e.is_symlink():
                    for real in _spelled_real(p, homes, looked):
                        k = folded(_without_data_volume(real))
                        if not (any(_under(h, k) for h in homes + stores) or any(_under(k, s) for s in stores)):
                            links.setdefault(real, p)
                elif e.is_dir(follow_symlinks=False):
                    todo.append(p)
                else:
                    st = e.stat(follow_symlinks=False)
                    copies.setdefault((st.st_dev, st.st_ino), p)
            except FileNotFoundError:
                continue
            except OSError as x:
                blind = x.errno
    _INSIDE = (top, time.monotonic() + _LINKS_KEPT, HOME_DIR, marks, (links, copies, blind))
    return _INSIDE[4]


def _mark(d):
    """What changes when an entry of the folder `d` does (made, removed, renamed); None when it isn't there."""
    try:
        st = os.stat(d)
    except OSError:
        return None
    return st.st_dev, st.st_ino, st.st_mtime_ns, st.st_ctime_ns


def _linked_place(p, links):
    """`p` as a place in the store copies' folder, when it is at or under a real path a link in there leads to
    (_stores_inside), in any letter case and Unicode form; else None."""
    if not links:
        return None
    q = _without_data_volume(p)
    for real, place in links.items():
        r = _without_data_volume(real)
        if _under(q, r):
            return os.path.normpath(place + q[len(r.rstrip("/")):])
        if _under_either(q, r):
            return place
    return None


def _another_name(p, st, inside):
    """Why the walk leaves out `p`, a folder (`st` None) or a file with its own stat: it's in the store copies' folder
    by a link in there, or it's another name of a file in there (_stores_inside, as `inside` had it), and the caller
    isn't the copy's owner; else None. safe_open asks the same again of the file it opened."""
    links, copies, _ = inside
    place = _linked_place(C.nfc(p), links)
    if place is None and st is not None and st.st_nlink > 1:
        place = copies.get((st.st_dev, st.st_ino))
        if place is not None and _in_stores(C.nfc(p)):   # judged by its path
            return None
    return STORE_COPY if place is not None and not _called_by(_store_owners(place)) else None


def _as_spelled(p, spellings):
    """`p`, or, when it is at or under one of `spellings` (one folder's, _stores_spellings), the same place under the
    first of them."""
    for s in spellings:
        if _under(p, s):
            return os.path.normpath(os.path.join(spellings[0], os.path.relpath(p, s)))
    return p


def _store_owners(p):
    """The modules of the readers whose named places (C.ROOTS) put p in stores/: a root at or inside stores/
    that holds p; and, for a copy in a plug-in reader's own folder (stores/readers/<name>/, its ctx.stores),
    that reader. Only they open a copy there. None found, or a registry that can't answer: no owner. p and each root
    are compared as the stores folder is spelled, whichever of its spellings they come in (_stores_spellings), so a
    copy has the same owners under each; and p, where a link in stores/ leads, as the link's place (_linked_place)."""
    try:
        spellings = _stores_spellings()
        stores = spellings[0]
        p = _as_spelled(_linked_place(p, _stores_inside()[0]) or p, spellings)
        names = []
        for name, roots in C.ROOTS.items():
            for r in roots:
                r = _as_spelled(_normpath(C.nfc(str(r))), spellings)
                if _under(r, stores) and _under(p, r) and name not in names:
                    names.append(name)
            if _under(p, os.path.join(stores, "readers", name)) and name not in names:
                names.append(name)
        if not names:
            return set()
        from hayfind import sources
        return {m for m in (sources.module_of(n) for n in names) if m}
    except Exception:                                    # noqa: BLE001 (fail closed)
        return set()


def _called_by(modules):
    f = sys._getframe(1)
    while f is not None and modules:
        if str(f.f_globals.get("__name__", "")) in modules:
            return True
        f = f.f_back
    return False


def _system_spelling(p):
    """Why a path in one of macOS's own spellings is refused (denylist.system_prefix), else None: no rule here would
    find what it names. refuse_deep asks it: for a root (check_root), a file before it is opened, a link's target."""
    prefix = denylist.system_prefix(p)
    return prefix and "it begins with %s, a prefix of macOS's own; write the folder's usual path" % prefix  # RULE system-prefix


def refuse_deep(path, _owner_check=True, on_disk=False, _seen=None, _root=False):
    """refuse() plus a look at every parent folder, up to the home folder, for a browser-profile marker file
    (_profile_above), so a direct call can't reach inside a profile the walk would have skipped; plus the stores
    restriction (which check_root, run by the collector on every root, leaves out: stores/ is a root, it is only
    opened by the apple reader). on_disk, _seen and _root as for refuse(). Raises CantTell (_profile_above)."""
    p = _normpath(C.nfc(str(path)))
    why = _system_spelling(p) or refuse(p, is_dir=False, on_disk=on_disk, _seen=_seen, _root=_root)
    if why:
        return why
    above = _profile_above(os.path.dirname(p))
    if above: return "inside a browser profile (%s has %s)" % above  # RULE profile-marker
    if _owner_check and _in_stores(p) and not _called_by(_store_owners(p)): return STORE_COPY  # RULE stores-owner
    return None


def _in_stores(p):
    """True when `p` is in the store copies' folder however it spells it: in any letter case and Unicode form, or
    through the data volume, as refuse() finds the deny-list's paths; and under the folder's real path as well as
    its own spelling when the way to it runs through a link (_stores_spellings); and where a link in there leads."""
    q = _without_data_volume(p)
    if _linked_place(p, _stores_inside()[0]) is not None:
        return True
    return any(_under_either(q, _without_data_volume(s)) for s in _stores_spellings())


def check_root(path):
    """Raises Refused if a configured root is, or sits inside, a credential store (by either reading of it,
    folder or file), inside a browser profile, or resolves through a symlink into one; or if it begins with a prefix of
    macOS's own (_system_spelling), or a place the rules protect does, through HOME, HAYFIND_HOME or a link on the way
    to a deny-list path: such a place isn't found under its usual path. Raises CantTell when the disk doesn't say
    whether it's in a browser profile."""
    p = _abspath(path)
    seen = {}
    homes = _home_spellings()
    for place in homes + _linked_paths(fresh=True, homes=homes) + _stores_spellings():
        if denylist.system_prefix(place): raise Refused(p, "%s, which the guard protects, begins with a prefix of macOS's own" % place)  # RULE root-system-prefix
    why = (_system_spelling(p) or refuse(p, is_dir=True, on_disk=True, _seen=seen)
           or refuse(p, is_dir=False, on_disk=True, _seen=seen, _root=True)
           or refuse_deep(p, _owner_check=False, on_disk=True, _seen=seen, _root=True))
    if not why and os.path.isdir(p):
        m = _profile_marker(p)
        why = "a browser profile (contains %s)" % m if m else None
    if why: raise Refused(p, why)  # RULE root
    real = _resolve(p, seen, _root=True)
    if real != p:
        why = (refuse(real, is_dir=True, on_disk=True, _seen=seen)
               or refuse(real, is_dir=False, on_disk=True, _seen=seen, _root=True)
               or refuse_deep(real, _owner_check=False, on_disk=True, _seen=seen, _root=True))
        if why:
            raise Refused(p, "resolves to %s: %s" % (real, why))

# ------------------------------------------------------------------ paths

_CHANGED_LINK = (errno.EINVAL, errno.ENOENT, errno.ENOTDIR)   # readlink's word that the link it was is gone


def _resolve(path, _seen=None, is_dir=False, _root=False):
    """os.path.realpath, except that every component is checked with refuse() (on_disk) before it is
    lstat()'ed, so resolving a symlink never touches anything inside a credential store. Raises Refused.
    Every component with another one after it is a folder and is judged as one; the last is judged as `is_dir`
    says: as a file (False, the default: a file's path, and a root, which check_root judges by either reading), as
    a folder (True: a folder _listing lists), or as its own lstat finds it (None: an exclude.paths entry or a path a
    caller has in hand, either of which may be a folder or a file). With None, a last component that is a symlink
    is judged as what it reaches: refused by the file rules (refuse()'s lstat found no folder) but let through by
    the folder rules (so by no deny-list path or parent, which both readings share), it is followed, and its target
    is then judged, part by part, as the kind it is. _root as for refuse()."""
    if _seen is None:
        _seen = {}
        _linked_paths(fresh=True)
    p = str(path)
    todo = (p if denylist.is_normal(p) else os.path.abspath(p)).split("/")[1:]
    out, hops = "/", 0
    while todo:
        name = todo.pop(0)
        if name in ("", "."):
            continue
        if name == "..":
            out = os.path.dirname(out) or "/"
            continue
        cand = os.path.join(out, name)
        kind = True if todo else is_dir
        why = refuse(cand, is_dir=kind, on_disk=True, _seen=_seen, _root=_root and not todo)
        if why and kind is None and not refuse(cand, is_dir=True, on_disk=True, _seen=_seen) and os.path.islink(cand):
            why = None                                   # a link: judged as what it reaches (its target, below)
        spelled = why and _system_spelling(cand)         # said first, as refuse_deep does: a link led here
        if spelled: why = "resolves to %s: %s" % (cand, spelled)
        if why: raise Refused(cand, why, refused_for_sure(cand, kind, _seen))  # RULE resolve
        try:
            st = os.lstat(cand)
        except OSError:
            out = cand                                   # missing: the open that follows says so
            continue
        if stat.S_ISLNK(st.st_mode):
            hops += 1
            if hops > 40:
                raise Refused(path, "symlink loop")
            try:
                target = os.readlink(cand)
            except OSError as e:
                if e.errno not in _CHANGED_LINK:
                    raise
                todo.insert(0, name)                     # no link any more since the look at it: looked at again
                continue
            if target.startswith("/"):
                out = "/"
            todo = target.split("/") + todo
            continue
        out = cand
    return out


def _root_of(p):
    best = None
    for roots in C.ROOTS.values():
        for r in roots:
            r = os.path.normpath(C.nfc(str(r)))
            if _under(p, r) and (best is None or len(r) > len(best)):
                best = r
    return best


class Changed(OSError):
    """The file isn't the one the rules were asked about any more, or the disk doesn't say now whether it may be
    read: not read this time, and nothing said about its document."""

    def __init__(self, path, why):
        super().__init__(errno.EAGAIN, why, str(path))


class CantTell(Changed):
    """The disk answers `error` (an errno) when it's asked whether a folder is a browser's profile."""

    def __init__(self, path, error):
        super().__init__(path, "can't tell now whether it's in a browser profile: %s" % os.strerror(error))
        self.error = error


def _checked(path, rules=None, out=None):
    """The resolved path safe_open may open, after every rule; raises Refused, or Changed. `rules` (locations.Rules)
    decides about a file of the files reader: alone beside `locations`, since a folder brought back inside a left-out
    one is no plain list of places, else after the named places. `out` (rules too) says whether another reader's file
    is left out."""
    p = _abspath(path)
    seen = {}
    why = refuse_deep(p, on_disk=True, _seen=seen)
    if why: raise Refused(p, why)  # RULE open-deep
    if rules is not None and not rules.old:
        why = link_refused(p, seen)                      # before the rules look at where a link leads
        if why: raise Refused(p, "resolves to a place hayfind never reads: %s" % why)
        return _judged(p, rules)
    root = _root_of(p)
    if root is None: raise Refused(p, "outside the named places")  # RULE outside-roots
    real = _resolve(p, seen)
    rroot = _resolve(root, seen, _root=True) if root is not None else None
    if rroot is not None and not _under(real, rroot): raise Refused(p, "resolves outside its root, to %s" % real)  # RULE symlink-root
    if real != p:
        why = refuse_deep(C.nfc(real), on_disk=True, _seen=seen)
        if why: raise Refused(p, "resolves to %s: %s" % (real, why))  # RULE symlink-target
    if rules is not None:
        _judged(p, rules)
    if out is not None and excluded(p, out):
        raise Refused(p, "left out by the profile")
    return real


def _is_files(p):
    """True when the closest named place above the path is the files reader's, and no other reader's."""
    root, folder = _root_of(p), None
    for name, roots in C.ROOTS.items():
        for r in roots:
            if os.path.normpath(C.nfc(str(r))) == root:
                if name != "file":
                    return False
                folder = root
    return folder is not None


def _judged(p, rules):
    """The resolved path of the file `p` when the rules read it, asked by its path, so that every folder on the way
    is looked at again; raises Refused, or Changed when they can't tell. When that is another path than `p`, the rules
    have said yes to it as well."""
    a = rules.read(p)
    if not a.known:
        raise Changed(p, "can't tell now whether it may be read: %s" % a.reason)
    if not a.yes:
        t = a.target if a.target is not None else a
        raise Refused(p, t.reason or "the profile's folders don't include it (%s)" % a.rule)
    pl = rules.place(p)
    real = pl.real if pl.kind != "link" else rules.follow(p).real
    if real != p:                                        # looked up after the answer: the way may lead elsewhere by now
        a = rules.read(real)
        if not a.known or not a.yes:
            raise Changed(p, "it, or a folder above it, became a link while it was looked at")
    return real


# open(2): no link anywhere on the way to the file. The path is resolved by then, so a link there took a folder's place
# since, and one swapped back before the second look would tell nothing else. EINVAL together with O_NOFOLLOW. A system
# before macOS 11 (Darwin 20) would ignore it, so there only the last name is checked, as before.
_NOFOLLOW = 0x20000000 if sys.platform == "darwin" and int(os.uname().release.split(".")[0]) >= 20 else os.O_NOFOLLOW


def _judge_names(path, real, st):
    """Raises Refused when the file at `real` (`st`: its stat) has more than one name and is one of the store copies,
    unless its owner opens it; Changed when that folder can't be looked into, so that nobody can say. Asked before the
    file is opened and of the open file."""
    if st.st_nlink < 2:
        return
    inside = _stores_inside()
    why = _another_name(real, st, inside)
    if why: raise Refused(path, why)  # RULE open-copy
    if inside[2] is not None and not _in_stores(C.nfc(real)):
        raise Changed(path, "can't tell now whether it's a copy hayfind keeps: %s" % os.strerror(inside[2]))


def safe_open(path, mode="rb", rules=None, out=None):
    """Open a file for reading after every refusal: NFC → refuse_deep → inside a named root → resolved
    (a symlink's target must stay inside the same root and pass refuse_deep) → lstat (dataless → Evicted)
    → no store copy under another name (_judge_names), asked again of the open file → open with _NOFOLLOW on the
    resolved path (EDEADLK → Evicted). Text mode is UTF-8 with errors replaced.
    With `rules` (locations.Rules; _checked) the path has to be one they read, and once the file is open they are
    asked again and the open file has to be the one at that path, before they are asked and after: a folder on the way
    that was swapped for a link or for another folder, put back meanwhile or not, or a file left out meanwhile, raises
    Changed or Refused and nothing of it is read. Beside `locations` a file below a folder of the files reader gets the
    profile's rules without being handed any. `out` does the same for a file of another reader, which only has to be
    one that isn't left out."""
    if mode not in ("rb", "r"):
        raise ValueError("safe_open is read-only (rb or r), got %r" % mode)
    if rules is None and C.has_rows() and _is_files(os.path.normpath(os.path.abspath(C.nfc(str(path))))):
        rules = C.rules()
    try:
        real = _checked(path, rules, out)
    except CantTell as e:
        if e.error == errno.EDEADLK:                     # its folder is an iCloud placeholder
            raise Evicted(path) from None
        raise
    try:
        st = os.lstat(real)
    except OSError as e:
        if e.errno == errno.EDEADLK:
            raise Evicted(path)
        raise
    if C.is_dataless(st):
        raise Evicted(path)
    if not stat.S_ISREG(st.st_mode):
        raise Refused(path, "not a regular file")
    _judge_names(path, real, st)
    try:
        fd = os.open(real, os.O_RDONLY | _NOFOLLOW)
    except OSError as e:
        if e.errno == errno.EDEADLK:
            raise Evicted(path)
        if e.errno == errno.ELOOP:
            raise Changed(path, "it, or a folder above it, became a link while it was opened")
        raise
    try:
        _judge_names(path, real, os.fstat(fd))
    except BaseException:
        os.close(fd)
        raise
    if rules is not None or out is not None:
        try:
            held, there = os.fstat(fd), os.lstat(real)
            (rules or out).look_again(real)
            same = _checked(path, rules, out) == real
            last = os.lstat(real)                        # once more: a folder on the way may be put back meanwhile
            if not same or any((held.st_dev, held.st_ino) != (x.st_dev, x.st_ino) for x in (there, last)):
                raise Changed(path, "it changed while it was opened")
        except BaseException:
            os.close(fd)
            raise
    if mode == "rb":
        return os.fdopen(fd, "rb")
    return os.fdopen(fd, "r", encoding="utf-8", errors="replace")


def safe_read_bytes(path, limit=None, rules=None):
    with safe_open(path, "rb", rules) as fh:
        return fh.read() if limit is None else fh.read(limit)

# ------------------------------------------------------------------ the user's exclusions

def rules_of(ctx):
    """The run's one locations.Rules: the scan context's, made and kept on it when it has none (a reader's own
    ScanCtx, a test's)."""
    rules = getattr(ctx, "rules", None)
    if rules is None:
        rules = C.rules()
        try:
            ctx.rules = rules
        except AttributeError:
            pass
    return rules


def excluded(path, rules=None):
    """True when the profile leaves `path` out, for a single path a caller has in hand that is no file of the files
    reader's: hayfind.locations' second question, left_out(), which says what counts. Raises Changed (an OSError) when
    the disk doesn't say now, so that a reader neither reads the place nor takes its documents for gone."""
    a = (rules if rules is not None else C.rules()).left_out(path)
    if not a.known:
        raise Changed(path, "can't tell now whether it's left out: %s" % a.reason)
    return a.yes


class _LeftOut(object):
    """left_out() for what one walk meets: a folder is asked about once, and a plain file in it gets the folder's
    answer unless a place the profile names lies in that folder or is that file."""

    def __init__(self, rules):
        self.rules = rules
        s = rules.s
        places = [rules.follow(x) for x in (s.exclude if rules.old else [row.path for row in s.rows])]
        self.keys = {pl.key for pl in places if pl.key is not None}
        self.ups = {folded(os.path.dirname(x)) for pl in places for x in (pl.stored, pl.real, pl.path)}

    def folder(self, d):
        """(the folder's Answer, True when every file in it has to be asked about by itself)."""
        a = self.rules.left_out(d)
        held = self.rules.follow(d)
        return a, bool({folded(d), folded(held.real), folded(held.stored)} & self.ups)

    def file(self, p, st, here, each):
        """The Answer for the file `p` in a folder whose folder() was (here, each); `st` None: a link."""
        if st is not None and not each and (st.st_dev, st.st_ino) not in self.keys:
            return here
        return self.rules.left_out(p)

# ------------------------------------------------------------------ the walker

class SkipNames(object):
    """Folder names a walk never enters (skip_dirs), as every skip compare matches them: `name in skip` is True
    when `name` folds (folded()) to one of them, in any letter case and Unicode form, or matches one as the compare
    before folded() did (NFC then casefold; one name's key and that key taken again, which a link's target was
    compared by), so no folder that was skipped stops being skipped. The user's names are folded here, once, when
    it is made (skip_names); a compare folds only the name it meets."""
    __slots__ = ("_keys", "_before")

    def __init__(self, names):
        names = tuple(names)
        self._keys = frozenset(folded(n) for n in names)
        before = set()
        for n in names:
            k = _nfc_casefold(n)
            before.update((k, _nfc_casefold(k)))
        self._before = frozenset(before)

    def __contains__(self, name):
        if name.isascii():                               # both keys are its lower case
            low = name.lower()
            return low in self._keys or low in self._before
        return _name_key(name) in self._keys or _nfc_casefold(name) in self._before


def skip_names(names):
    """`names` (skip_dirs, the files reader's SKIP_DIRS, SKIP_PROJECTS) as SkipNames: the one place the user's skip
    names are folded. SkipNames are handed back as they are, never folded again, so the walk, a link's target and
    rederive compare a name against the same keys."""
    return names if isinstance(names, SkipNames) else SkipNames(names)


def link_target_skipped(real, rroot, skip_dirs=(), hidden=False):
    """True when a symlinked file's resolved target `real` sits where a walk of the resolved root `rroot` never
    reads it: below a skip_dirs folder (in any letter case and Unicode form, by the same keys as the walk: skip_names,
    which takes the walk's SkipNames as they are) or, without `hidden`, in a dot-folder or as a dotfile. Only the
    part below the root counts. walk() asks it for every link it meets, and a reader that makes a document again
    outside the walk asks it too."""
    parts = os.path.relpath(C.nfc(real), C.nfc(rroot)).split("/")
    if not hidden and any(x.startswith(".") for x in parts):
        return True
    skip = skip_names(skip_dirs)
    return any(x in skip for x in parts[:-1])


_LSTAT_STOPS = {errno.EDEADLK: "evicted", errno.ENOENT: "missing", errno.ENOTDIR: "missing", errno.ELOOP: "missing"}


def _lstat_stop(e):
    """What a failed lstat on a link's way, or of its target, stops the walk as (link_target_stop, walk): "missing" when
    it says that nothing is there, so the link dangles; else the disk can't tell now, and the document stays."""
    return _LSTAT_STOPS.get(e.errno, "unlisted")


def link_target_stop(real, rroot, rdev, max_depth=None):
    """Where a walk of the resolved root `rroot` stops before the folder a symlinked file's resolved target `real`
    sits in, by the rules it applies to each folder it enters once its name has passed (link_target_skipped has the
    names): None when the walk enters every folder on the way. Else the first folder below the root that stops it,
    taken from the root down and judged in the walk's order: "evicted" when its lstat says EDEADLK, "unlisted" when
    its lstat says EACCES or EPERM (the walk may not search the folder above it), "depth" when it lies deeper than
    max_depth lets the walk go (1 = only the root's own files), "evicted" when it is dataless, "other-volume" when
    its device isn't `rdev` (the resolved root's: the walk never crosses a volume), and "unlisted" when it can't be
    opened for listing ("evicted" for EDEADLK), as the walk's listing of it would say; "missing" when it can't be
    lstat'ed for another reason, or opened because it is gone or no folder (gone since the link was resolved: its
    target is gone with it, as an lstat would say, though the walk's own listing would call such a folder unlisted).
    Nothing below that folder is looked at; a folder on the way is opened only as a folder, not through a link, and
    closed at once, with nothing read. walk() asks it for every link it meets, and rederive asks it too."""
    folder = rroot
    for i, name in enumerate(os.path.relpath(real, rroot).split("/")[:-1]):
        folder = os.path.join(folder, name)
        try:
            st = os.lstat(folder)
        except OSError as e:
            return _lstat_stop(e)
        if max_depth is not None and i + 1 >= max_depth:
            return "depth"
        if C.is_dataless(st):
            return "evicted"
        if st.st_dev != rdev:
            return "other-volume"
        try:
            os.close(os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW))   # may the walk list it?
        except OSError as e:
            if e.errno == errno.EDEADLK:
                return "evicted"
            return "missing" if e.errno in (errno.ENOENT, errno.ENOTDIR) else "unlisted"
    return None


def walk(root, ctx, *, skip_dirs=(), max_depth=None, hidden=False, want=None, on_refuse=None):
    """The only directory walker readers use. Its own os.scandir recursion, never os.walk (whose
    default onerror=None makes a TCC refusal look like an empty folder). Yields (path, stat) for regular
    files, sorted by name within a folder; `path` is absolute as listed, so the reader takes
    nfc(os.path.relpath(path, root)) for its id. A dataless file is yielded too, with its flag set
    (is_dataless(st)): the reader keeps that document as evicted and counts evicted_skipped.

    Folders: a dataless one, or one whose listing fails with EDEADLK, goes into ctx.evicted_dirs (counted
    evicted_dirs) and is not descended; a listing that fails any other way (EPERM, EACCES, EIO) goes into
    ctx.unlisted (counted unlisted_dirs, logged with its path), so nothing under it is ever deleted.
    Prefixes are root-relative and NFC; "" means the whole root.

    Refused entries (credential stores, browser storage, profile folders, symlinked folders, symlinks that
    leave the root or land on a refused file) are never listed or opened and count `refused`; a root reached
    through a link has each entry checked as listed and as the resolved root spells it. A symlinked file whose
    target, below the root, sits in a skip_dirs folder or, without `hidden`, in a dot-folder or is a dotfile, is
    skipped as the target itself would be (link_target_skipped); so is one whose target sits below a folder the
    walk wouldn't enter (link_target_stop), recorded as the walk records that folder: deeper than max_depth,
    nothing; evicted, or the target's own lstat says EDEADLK, the link's path into ctx.evicted_dirs, uncounted, as
    the walk records an entry whose stat says EDEADLK (a dataless folder on the way is counted once, by the walk
    itself when it meets the folder; an lstat that says EDEADLK is counted by neither); on another volume, the
    link's path into ctx.unlisted with an other-volume event; one the walk may not search or list, or the target's
    own lstat says EACCES or EPERM, the link's path into ctx.unlisted with an unlisted event, uncounted as an
    other-volume link is, so the link's document is kept and its target never read. A link whose target's own
    lstat fails any other way dangles, and is dropped.
    skip_dirs: folder names never entered (SKIP_DIRS, SKIP_PROJECTS), folded once (skip_names) and matched
    against each name met folded (folded(): a canonical caseless match), as a case-insensitive volume finds a name,
    so 'private' skips the folder 'Private' and a name written in one Unicode form, or in another form the volume
    opens as the same name, skips the folder stored in the other, directly and through a link by the same keys;
    max_depth: 1 = only the root's own files; hidden: also enter dot-folders and yield dotfiles; want(name) -> bool
    filters file names before any check (so files a reader would never read aren't counted); on_refuse(rel,
    reason) replaces the default, which logs each refusal. The walk lists each folder once itself, and a name in it
    the rules look up is found in that listing (_listing). When a link's target needs a name looked up in a folder
    the walk hasn't reached yet, that folder is listed for the lookup first, unless a kept listing serves
    (_kept_listing: only on the home folder's own volume when that is the Mac's data volume, and never one changed
    in the last _SETTLED seconds), and then by the walk itself: at most one more listing for each spelling of it, a
    walk, so a walk stays linear.

    What the person leaves out is skipped here, once for every reader that lists through this walk, by
    hayfind.locations' second question (left_out(); the ctx's `rules`, or new ones): nothing left out is entered or
    yielded, and a root that is left out yields nothing. Each place skipped so goes, root-relative and NFC like the
    other prefixes ("" for the whole root), into ctx.excluded for a profile from before 0.1.7, so collect deletes
    what was indexed under it, whatever the reader's on_gone says (under the delete cap), or into ctx.left_out beside
    `locations`, whose documents only a removal takes away; a probe can tell "left out" from "missing" by them. A
    place about which the disk doesn't say it goes into ctx.unlisted: not read now, and nothing deleted. (The files
    reader's folders have a walk of their own, walk_files().)"""
    root = os.path.normpath(os.path.abspath(C.nfc(str(root))))
    try:
        check_root(root)
    except CantTell as e:
        return _unsure_folder(ctx, "", root, e.strerror)
    rules = rules_of(ctx)
    seen = rules._seen           # the names the volume holds, found at most once more for each spelling (_listing)
    rroot = _resolve(root, seen, _root=True)
    skip = skip_names(skip_dirs)                         # folded once; a link's target is compared by the same keys
    judge, by_name = _LeftOut(rules), type(rules)(rules.s, False)
    nroot = C.nfc(rroot)

    def refuse_here(p, is_dir):
        # An entry as listed and, for a root reached through a link, as the resolved root spells it, so the
        # deny-list finds its paths whichever way the root was spelled.
        why = refuse(p, is_dir, on_disk=True, _seen=seen)
        if why or nroot == root:
            return why
        return refuse(nroot + p[len(root):], is_dir, on_disk=True, _seen=seen)

    def rel(p):
        r = os.path.relpath(p, root)
        return "" if r == "." else C.nfc(r)

    def out(a, p):
        # True when the Answer `a` of left_out() keeps the walk from `p`, recorded.
        if a.known and not a.yes:
            return False
        if a.known:
            _note_excluded(ctx, rel(p), rules)
        else:
            _unsure(ctx, rel(p), a.reason, p == root)
        return True

    def refused(p, why):
        ctx.stats["refused"] += 1
        if on_refuse is not None:
            on_refuse(rel(p), why)
        else:
            C.log_event("refused", path=rel(p), reason=why)

    def link_stopped(p, real, own):
        # True when the walk stops before a link's target (link_target_stop), or the target's own lstat failed (`own`:
        # "evicted" for EDEADLK, "unlisted" when it can't tell now), recorded for the link as the walk records the place
        # that stops it.
        why = link_target_stop(real, rroot, rdev, max_depth) or own
        if why == "evicted":
            ctx.evicted_dirs.add(rel(p))                 # kept as evicted, like an entry whose stat says EDEADLK
        elif why in ("other-volume", "unlisted"):
            ctx.unlisted.add(rel(p))                     # not crossed or not read, and nothing deleted
            _note_unlisted_link(ctx, rel(p))             # a link, not a folder: the folder that stops it is the walk's
            C.log_event(why, path=rel(p), one=True)
        return why is not None

    try:
        rdev = os.lstat(rroot).st_dev                    # the volume of the folder judged above, not of a link to it
    except OSError as e:
        _unlistable(ctx, "", e)
        return
    here_out, each = judge.folder(root)
    if out(here_out, root):                              # the whole root is left out by the user
        return
    stack = [(root, 0, here_out, each)]
    while stack:
        d, depth, here_out, each = stack.pop()
        inside = _stores_inside()
        why = _another_name(d, None, inside)
        if why:
            refused(d, why); continue  # RULE walk-copies
        try:
            with os.scandir(d) as it:
                entries = sorted(it, key=lambda e: e.name)
        except OSError as e:
            _unlistable(ctx, rel(d), e)
            continue
        seen[_HOMES] = _home_spellings()                 # once a folder; opening a file asks again (safe_open)
        # This listing is the one a name lookup in d needs (_listing), as d and as the resolved root spells it.
        here = {os.path.normpath(C.nfc(d))}
        if nroot != root:
            here.add(os.path.normpath(C.nfc(nroot + d[len(root):])))
        for f in here:
            if (_LISTING, f) not in seen:
                seen[(_WALKED, f)] = entries
        subdirs = []
        for e in entries:
            name = e.name
            if not hidden and name.startswith("."):
                continue
            p = os.path.join(d, name)
            try:
                is_link = e.is_symlink()
                is_dir = (not is_link) and e.is_dir(follow_symlinks=False)
            except OSError:
                is_link = is_dir = False
            if not is_dir and want is not None and not want(name):
                continue
            why = refuse_here(p, is_dir)
            if why:
                refused(p, why); continue  # RULE walk-refuse
            if is_link:
                if out(by_name.left_out(p), p):          # the link's own place; its target only after the guard
                    continue
                try:
                    real = _resolve(p, seen)
                except Refused as x:
                    refused(p, x.reason)
                    continue
                if not _under(real, rroot):
                    refused(p, "symlink leaves its root"); continue  # RULE walk-symlink-root
                try:
                    why = refuse_deep(C.nfc(real), on_disk=True, _seen=seen)
                except CantTell as x:                    # what's left out by name was asked above
                    if x.error == errno.EDEADLK:         # its folder is an iCloud placeholder (link_stopped)
                        ctx.evicted_dirs.add(rel(p))
                    else:
                        _unsure(ctx, rel(p), x.strerror)
                    continue
                if why:
                    refused(p, why); continue  # RULE walk-symlink-target
                try:
                    st, own = os.lstat(real), None
                except OSError as x:
                    own = _lstat_stop(x)
                    if own == "missing":
                        continue                         # a dangling link
                    st = None                            # evicted, or in a folder it may not search (link_stopped)
                if st is not None and stat.S_ISDIR(st.st_mode):
                    refused(p, "symlinked folder (never followed)"); continue  # RULE walk-symlink-dir
                why = None if st is None else _another_name(real, st, inside)
                if why:
                    refused(p, why); continue  # RULE walk-symlink-copy
                a = rules.left_out(p)
                if a.known and out(a, p):                # its target is in a place that is left out
                    continue
                if link_target_skipped(real, nroot, skip, hidden):
                    continue                             # its target is in a skipped or hidden place
                if link_stopped(p, real, own):
                    continue                             # its target is too deep, evicted, elsewhere or unlisted
                if out(a, p):
                    continue                             # the disk doesn't say whether it's left out
                if stat.S_ISREG(st.st_mode):
                    yield p, st
                continue
            try:
                st = e.stat(follow_symlinks=False)
            except OSError as x:
                a = rules.left_out(p)
                if a.known and out(a, p):
                    continue
                if x.errno == errno.EDEADLK:
                    ctx.evicted_dirs.add(rel(p))         # kept as evicted, like a dataless folder's files
                else:
                    ctx.unlisted.add(rel(p))
                    ctx.stats["errors"] += 1
                    C.log_event("unstatable", path=rel(p), errno=x.errno, error=os.strerror(x.errno))
                continue
            if is_dir:
                # A browser's profile is known by what lies in it, before the rules open the folder to learn its name.
                m, unsure = None, None
                try:
                    m = None if C.is_dataless(st) or st.st_dev != rdev else _profile_marker(p)
                except CantTell as x:                    # kept, below, unless the person leaves it out
                    unsure = x
                if m and (out(by_name.left_out(p), p) or name in skip or
                          (max_depth is not None and depth + 1 >= max_depth)):
                    continue
                if m:
                    refused(p, "browser profile (contains %s)" % m); continue  # RULE walk-profile
                a, deeper = judge.folder(p)
                marked = a.known and a.yes and a.rule == "marker"
                if a.known and not marked and out(a, p):
                    continue
                if name in skip:
                    continue
                if max_depth is not None and depth + 1 >= max_depth:
                    continue
                if C.is_dataless(st):
                    ctx.evicted_dirs.add(rel(p))
                    ctx.stats["evicted_dirs"] += 1
                    continue
                if st.st_dev != rdev:
                    ctx.unlisted.add(rel(p))             # another volume: not crossed, and nothing deleted
                    C.log_event("other-volume", path=rel(p))
                    continue
                if marked and out(a, p):                 # the user's marker: never entered
                    continue
                if not a.known or unsure:                # it can't be listed, or its marker can't be looked for
                    _unsure_folder(ctx, rel(p), p, unsure.strerror if unsure else a.reason)
                    continue
                subdirs.append((p, depth + 1, a, deeper))
                continue
            if out(judge.file(p, st, here_out, each), p):
                continue
            if stat.S_ISREG(st.st_mode):
                why = _another_name(p, st, inside)
                if why:
                    refused(p, why); continue  # RULE walk-copy
                yield p, st
        for f in here:
            seen.pop((_WALKED, f), None)
        stack.extend(reversed(subdirs))


def walk_bases(rules, start=None):
    """The resolved folders link_read() may start from: an older profile's own root `start`, else every folder a walk
    begins at."""
    return [start.real] if rules.old else [s.real for s in rules.starts() if not s.missing]


def link_refused(path, seen=None):
    """The guard's reason against where the link at `path` leads, or None: asked before anything there is opened. Raises
    CantTell."""
    try:
        real = _resolve(path, seen, is_dir=False)
    except Refused as e:
        return e.reason
    return refuse_deep(C.nfc(real), on_disk=True, _seen=seen)


def link_read(rules, a, pl, bases, rdev=None):
    """(the target's lstat, None) of the link `pl` (a Place) that read() answered `a` for, yes or can't tell; or
    (None, why) when a walk stops before its target (link_target_stop, from the closest of `bases` above it, on the
    volume `rdev`, None: that folder's own), its own lstat fails, or the disk doesn't say now what `a` needs: then
    "unlisted" (or "evicted"), so that the link's document stays."""
    real = rules.follow(pl.real).real
    try:
        st, own = os.lstat(real), None
    except OSError as x:
        st, own = None, _lstat_stop(x)
    base = max((b for b in bases if _under(real, b)), key=len, default=os.path.dirname(real))
    try:
        why = link_target_stop(real, base, os.lstat(base).st_dev if rdev is None else rdev) or own
    except OSError as x:
        why = own or _lstat_stop(x)
    if not a.known and why in (None, "missing", "depth"):
        why = "unlisted"                                 # it may only be away for now
    return (st, None) if why is None else (None, why)


def walk_files(rules, start, ctx, *, want=None, on_refuse=None, on_skip=None, begin=None, other=None, package=None):
    """The files reader's walk below one of `rules`' starts() (locations.Rules, Start), which decide about every
    folder and file: yields (names, path, stat, target), `names` a function that gives the documents.path values the
    file has under the rules (one; two when an older profile lists a folder in two spellings). Files come as walk()
    gives them: regular ones, a folder's sorted by name, a dataless one too, with its flag set; `target` is the path a
    link leads to, as the disk stores it (None for a file that is no link), and `stat` that file's. `want(name)` picks
    file names before anything else is asked. `path` begins as the profile spells an older one's root, else it's the
    resolved path.

    What walk() says about refused entries, links, evicted folders, failed listings, other volumes and browser
    profiles counts here as well, and is counted and logged the same way. The prefixes go into the ctx's sets in the
    form the documents' names have: relative to the start for an older profile's first root, absolute for a later
    one's, else by id() and every other form names_below() gives (those also in ctx.unlisted_links, so a folder is
    counted once). What the disk doesn't say now goes into ctx.unlisted, so its documents stay.

    What the person leaves out is neither entered nor named in a log. For an older profile it's in ctx.excluded, which
    has collect delete what was indexed there; beside `locations` nothing is recorded, since only a removal deletes.
    on_skip(answer, name) hears of each folder a name rule stops (locations' HIDDEN, TOOL_FOLDER, DIR_NAME, PATTERN and
    DEFAULT_SKIP). `begin` is a folder below the start (below its `path` for an older profile, else its `real`): only
    what's in there is walked, by the same names. A hidden entry is asked about too beside `locations`, where a row may
    bring it back.

    `other` hears of what `want` turns down, from its stat alone (readers.names.Gather): other(names, stat, package)
    for each regular file the rules read, with a stat of None when the disk doesn't say, and for each folder that
    other.package(name) says is one document, which is walked all the same; nothing inside one is handed on, nor inside
    a folder that other.shut(name) names (other.within(path): is the start in such a place?). No link is, and what the
    rules don't read is neither logged nor counted.

    A folder that `package(name, path)` says yes to is one document: it is handed over like a file, with its own stat
    (S_ISDIR), after all that is asked of a folder before it's entered, and nothing in it is walked. With a path of None
    only the name is asked about; with the path it may look into the folder, and raise OSError. One of such a name
    that is only in iCloud is handed over as well, and counted as an evicted folder."""
    old, root = rules.old, start.path if rules.old else start.real
    first = old and bool(rules.s.roots) and root == rules.s.roots[0]
    seen, nroot = rules._seen, C.nfc(start.real)
    bases, by_name = None, type(rules)(rules.s, False)

    def names(p, pl):
        # The forms the documents at or below `p` are named in, the one id() gives first.
        if old:
            r = os.path.relpath(p, root)
            return ("" if r == "." else C.nfc(r),) if first else (C.nfc(os.path.normpath(p)),)
        own = rules.id(pl)
        return (own,) + tuple(n for n in rules.names_below(pl.path) if n != own)

    def keep(p, pl, held, one=False):
        # Its documents stay: into ctx.unlisted or ctx.evicted_dirs. `one`: a file, not a folder.
        ns = names(p, pl)
        held.update(ns)
        for n in ns if one else ns[1:]:
            _note_unlisted_link(ctx, n)
        return ns[0]

    def failed(p, pl, e):
        r = keep(p, pl, ctx.evicted_dirs if e.errno == errno.EDEADLK else ctx.unlisted)
        _unlistable(ctx, r, e)

    def unsure(p, pl, why):
        # A folder about which the disk doesn't say it: as a failed listing when it can't be listed either.
        try:
            os.scandir(p).close()
        except OSError as e:
            return failed(p, pl, e)
        r = keep(p, pl, ctx.unlisted)
        ctx.stats["unlisted_dirs"] += 1
        C.log_event("unlisted", path=r, error=why)

    def refused(p, pl, why):
        ctx.stats["refused"] += 1
        if on_refuse is not None:
            on_refuse(names(p, pl)[0], why)
        else:
            C.log_event("refused", path=names(p, pl)[0], reason=why)

    def said_no(a, p, pl, is_dir):
        t = a.target if a.rule == "link_target" and a.target is not None else a
        if t.rule == "denied":
            refused(p, pl, t.reason)
        elif t.rule in ("link_folder", "link_outside"):
            refused(p, pl, _LINK_SAID[t.rule])
        elif t.rule in ("left_out", "marker"):
            if old:
                _note_excluded(ctx, names(p, pl)[0])
        elif is_dir and on_skip is not None and a.rule not in ("no_row", "own_folder"):
            on_skip(a, os.path.basename(pl.stored))

    def link_stopped(p, pl, a):
        # The target's stat, or None when the walk stops before it: recorded as walk() records it.
        nonlocal bases
        if old and a.known and not _under(rules.follow(pl.real).real, start.real):
            return refused(p, pl, _LINK_SAID["link_outside"])    # another root's walk may come to it, under its name
        if bases is None:
            bases = walk_bases(rules, start)
        st, why = link_read(rules, a, pl, bases, None if not old else rdev)
        if why == "evicted":
            keep(p, pl, ctx.evicted_dirs, True)
        elif why in ("other-volume", "unlisted"):
            C.log_event(why, path=keep(p, pl, ctx.unlisted, True), one=True)
        return st

    def unread(e, d, folder, now=False):
        # A file `want` turned down: nothing here opens it, or says a word about one that isn't read. `other` may let it
        # wait and ask again with `now`, once it knows which names it needs (readers.names.Gather.settle).
        name = e.name
        if old and name.startswith(".") or not now and other.waits(unread, e, d, folder):
            return
        try:
            st = e.stat(follow_symlinks=False)
        except OSError:
            st = None
        if st is not None and not stat.S_ISREG(st.st_mode):
            return
        pl = rules.child(folder, name, st or _NOT_LOOKED)
        a, told = rules._read_names(pl, pl, False)       # refuse() too, and a folder swapped for a link since
        if not a.known or a.yes:
            other(told, st if a.known else None, False)

    d = root if begin is None else begin
    top = rules.place(d if begin is not None else start.real)
    try:
        rdev = os.lstat(start.real).st_dev               # as walk()'s: the folder's own volume, not its link's
        own = None if begin is None else os.lstat(d)
    except OSError as e:
        return failed(d, top, e)
    a = rules.read(top, is_dir=True)
    if a.known and not a.yes:
        if old:
            said_no(a, d, top, True)                     # the whole root is left out, or refused
        if not old or a.rule not in ("left_out", "marker"):
            unsure(d, top, "it changed since the run began")     # kept too: no folder now, or refused
        return
    if start.reason or not a.known:
        return unsure(d, top, start.reason or a.reason)
    if package is not None and begin is not None and package(os.path.basename(top.stored), None):
        try:
            one = C.is_dataless(own) or package(os.path.basename(top.stored), d)
        except OSError as e:
            return failed(d, top, e)
        if one:
            yield (lambda: names(d, top)), d, own, None
            return
    inside = other is None or other.within(top.stored)
    stack = [(d, top, inside)]
    while stack:
        d, folder, inside = stack.pop()                  # `inside`: nothing below is a file of its own for `other`
        kept = _stores_inside()
        why = _another_name(d, None, kept)
        if why:
            refused(d, folder, why); continue
        try:
            with os.scandir(d) as it:
                entries = sorted(it, key=lambda e: e.name)
        except OSError as e:
            failed(d, folder, e)
            continue
        seen[_HOMES] = _home_spellings()                 # once a folder; opening a file asks again (safe_open)
        here = {os.path.normpath(C.nfc(d)), os.path.normpath(C.nfc(nroot + d[len(root):]))}
        for f in here:                                   # this listing is the one a name lookup in d needs (_listing)
            if (_LISTING, f) not in seen:
                seen[(_WALKED, f)] = entries
        subdirs = []
        for e in entries:
            name = e.name
            hidden = name.startswith(".")
            try:
                is_link = e.is_symlink()
                is_dir = (not is_link) and e.is_dir(follow_symlinks=False)
            except OSError:
                is_link = is_dir = False
            if not is_dir and want is not None and not want(name):
                if not inside and not is_link:
                    unread(e, d, folder)
                continue
            if hidden and old:
                if is_dir and on_skip is not None:
                    on_skip(None, name)
                continue
            p = os.path.join(d, name)
            pl = None
            why = refuse(C.nfc(os.path.join(folder.stored, name)), is_dir, on_disk=True, _seen=seen)
            if why:                                      # before it is stat'ed
                if hidden:
                    continue                             # as every hidden entry without a row of its own
                refused(p, rules.child(folder, name, _NOT_LOOKED), why); continue
            if is_link:
                pl = rules.child(folder, name)
                try:
                    why = link_refused(pl.real, seen)
                except CantTell as x:
                    a = by_name.read(pl.stored)
                    if a.known and not a.yes:
                        said_no(a, p, pl, False)
                    elif x.error == errno.EDEADLK:       # its folder is an iCloud placeholder (link_stopped)
                        keep(p, pl, ctx.evicted_dirs, True)
                    else:
                        ctx.stats["cant_tell"] += 1
                        C.log_event("unlisted", path=keep(p, pl, ctx.unlisted, True), one=True, error=x.strerror)
                    continue
                if why:                                  # before the rules look at where it leads
                    a = by_name.read(pl.stored)
                    if a.yes or a.rule not in ("left_out", "marker"):
                        refused(p, pl, why)
                    elif old:
                        _note_excluded(ctx, names(p, pl)[0])
                    continue
                a, told = rules._read_names(pl, pl, False)
                if a.known and not a.yes:
                    said_no(a, p, pl, False)
                    continue
                st = link_stopped(p, pl, a)
                if st is not None and stat.S_ISREG(st.st_mode):
                    to = rules.follow(pl.real)
                    why = _another_name(to.stored, st, kept)
                    if why:
                        refused(p, pl, why); continue
                    yield told, p, st, to.stored
                continue
            try:
                st = e.stat(follow_symlinks=False)
            except OSError as x:
                pl = rules.child(folder, name)
                a = rules.read(pl, is_dir=is_dir)
                if a.known and not a.yes:
                    said_no(a, p, pl, is_dir)
                elif x.errno == errno.EDEADLK:
                    keep(p, pl, ctx.evicted_dirs, True)  # kept as evicted, like a dataless folder's files
                else:
                    r = keep(p, pl, ctx.unlisted, not is_dir)
                    ctx.stats["errors"] += 1
                    C.log_event("unstatable", path=r, errno=x.errno, error=os.strerror(x.errno))
                continue
            pl = rules.child(folder, name, st)
            if not is_dir:
                if not stat.S_ISREG(st.st_mode):
                    continue
                a, told = rules._read_names(pl, pl, False)
                if not a.known:
                    r = keep(p, pl, ctx.unlisted, True)
                    ctx.stats["cant_tell"] += 1
                    C.log_event("unlisted", path=r, one=True, error=a.reason)
                elif a.yes:
                    why = _another_name(p, st, kept)
                    if why:
                        refused(p, pl, why); continue
                    yield told, p, st, None
                else:
                    said_no(a, p, pl, False)
                continue
            a, told = rules._read_names(pl, pl, True)
            if a.known and not a.yes and a.rule != "marker":
                said_no(a, p, pl, True)
                continue
            mine = package is not None and package(name, None)
            whole = not inside and other.package(name)
            if C.is_dataless(st):
                keep(p, pl, ctx.evicted_dirs)
                ctx.stats["evicted_dirs"] += 1
                if mine and a.known and a.yes:
                    yield told, p, st, None
                elif whole and not mine and a.known and a.yes:
                    other(told, st, True)
                continue
            if st.st_dev != rdev:                        # another volume: not crossed, and nothing deleted
                C.log_event("other-volume", path=keep(p, pl, ctx.unlisted))
                continue
            if a.known and not a.yes:
                said_no(a, p, pl, True)                  # the user's marker: never entered
                continue
            if not a.known:
                unsure(p, pl, a.reason)
                continue
            try:
                m = _profile_marker(p)
            except CantTell as x:
                unsure(p, pl, x.strerror)
                continue
            if m:
                refused(p, pl, "browser profile (contains %s)" % m); continue
            try:
                mine = mine and package(name, p)
            except OSError as x:
                failed(p, pl, x)
                continue
            if mine:
                yield told, p, st, None
                continue
            if whole:
                other(told, st, True)
            subdirs.append((p, pl, inside or whole or other.shut(name)))
        for f in here:
            seen.pop((_WALKED, f), None)
        stack.extend(reversed(subdirs))


_NOT_LOOKED = os.stat_result((0,) * 10)                   # stands for an entry that is refused before it's looked at
_LINK_SAID = {"link_folder": "symlinked folder (never followed)", "link_outside": "symlink leaves its root"}


def _kept_set(ctx, name):
    """The set `name` of a scan context, made when it has none; None for a ctx that takes no new attribute."""
    held = getattr(ctx, name, None)
    if held is None:
        try:
            held = set()
            setattr(ctx, name, held)
        except AttributeError:
            return None
    return held


def _note_excluded(ctx, r, rules=None):
    """Record a place a walk skipped because the person leaves it out: in ctx.excluded for a profile from before
    0.1.7, in ctx.left_out beside `locations` (walk())."""
    held = _kept_set(ctx, "excluded" if rules is None or rules.old else "left_out")
    if held is not None:
        held.add(r)


def _unsure(ctx, r, why, folder=False):
    """Record a place about which the disk doesn't say now whether it's left out: not read, and kept."""
    ctx.unlisted.add(r)
    ctx.stats["unlisted_dirs" if folder else "cant_tell"] += 1
    if not folder:
        _note_unlisted_link(ctx, r)
    C.log_event("unlisted", path=r, one=not folder, error=why)


def _unsure_folder(ctx, r, p, why):
    """The same for the folder at `p`, recorded as a failed listing of it when it can't be listed either."""
    try:
        os.scandir(p).close()
    except OSError as e:
        return _unlistable(ctx, r, e)
    _unsure(ctx, r, why, True)


def _note_unlisted_link(ctx, r):
    # The link's own entry in ctx.unlisted, also kept in ctx.unlisted_links (made when the ctx has none), so a
    # count of unlisted folders can leave it out. A ctx that takes no new attribute is left as it is.
    links = _kept_set(ctx, "unlisted_links")
    if links is not None:
        links.add(r)


def _unlistable(ctx, r, e):
    if e.errno == errno.EDEADLK:
        ctx.evicted_dirs.add(r)
        ctx.stats["evicted_dirs"] += 1
    else:
        ctx.unlisted.add(r)
        ctx.stats["unlisted_dirs"] += 1
        C.log_event("unlisted", path=r, errno=e.errno, error=os.strerror(e.errno or 0))
