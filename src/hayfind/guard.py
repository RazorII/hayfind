"""guard.py: credential refusal, and the only way readers list folders and open files.

The deny-list is denylist.py's: its core lists (credential stores, browser profiles and their storage,
password managers, token caches) plus the entries plug-ins in the profile's plugin_paths add (DENYLIST_EXTRA,
read as a literal, never run). refuse()/refuse_deep() apply them: deny-list prefixes, password-manager names
in any parent folder, browser-store folder names anywhere, credential-like file names unless the extension is
a document, media or code type, browser-profile marker files in any parent. The guard adds one deny entry,
~/.claude/sessions (it holds *.key files), one restriction (<state>/stores/ is opened only by the apple reader),
and one boundary: safe_open refuses any path outside common.ROOTS, the named places the collector reads.

Every reader opens files only through safe_open/safe_read_bytes and lists folders only through walk.
Symlinked folders are never followed; a symlinked file is read only when its target stays inside the
same root and passes the refusals too, and when the walk would read the target where it is: its path below the
root goes through no skipped folder and, unless the walk reads hidden ones, no dot-folder, and isn't a dotfile.
Nothing inside a credential store (deny-list, password-manager or browser-store names) is ever listed, stat'ed
or opened: _resolve() checks each path component by name before it lstat()s it. The deny-list's paths are found
however a path spells them: in any letter case, through the data volume (/System/Volumes/Data/...), and, in the
walk, under a root reached through a link (each entry is also checked as the resolved root spells it); so are its
names (store folders, manager and keychain names, credential file names) and the store copies' folder, all
compared case-folded as a case-insensitive volume finds a name (a long s is an s, a sharp s is "ss"), since a
link may spell any of them another way. A folder name the walk skips matches in either Unicode form. A browser
profile, found by its marker file, is never listed or opened; following a symlink into one may lstat the path on
the way (metadata only) before the target is refused.

Each refusal rule is one line tagged `# RULE <name>`. test_s_foundation.py removes them one at a time
and proves the credential test then fails, so no rule is dead weight and none can quietly go missing.

stdlib only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import errno
import os
import stat
import sys

from hayfind import common as C
from hayfind import denylist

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
# The name lists as refuse() compares them: case-folded (casefold, not lower: APFS's default, case-insensitive
# volume takes a long s for an s and a sharp s for "ss", so 'LOCAL STORAGE', 'webkit' or a manager's name spelled
# with long s's open the folders they name there), against the name folded the same way.
_FOLD_NAME_PARTS = tuple(x.casefold() for x in S.CREDENTIAL_NAME_PARTS)
_FOLD_STORE_DIRS = frozenset(x.casefold() for x in S.BROWSER_STORE_DIRS)
_FOLD_FILES = frozenset(x.casefold() for x in S.CREDENTIAL_FILES)
_FOLD_FILE_PARTS = tuple(x.casefold() for x in list(S.CREDENTIAL_FILE_PARTS) + list(S.CREDENTIAL_NAME_PARTS))


def deny_paths(home=None):
    """The deny-list's CREDENTIAL_PATHS plus LOCAL_DENY, expanded against `home` (default: the real one).
    The tests add a fake home's copy to CRED_PATHS, as the sweep's selftest does."""
    home = os.path.normpath(home or HOME_DIR)
    out = []
    for p in list(S.CREDENTIAL_PATHS) + LOCAL_DENY:
        out.append(os.path.normpath(home + p[1:]) if p.startswith("~") else os.path.normpath(p))
    return out


CRED_PATHS = deny_paths()
SAFARI = os.path.normpath(os.path.expanduser(S.SAFARI_DIR))
DATA_VOLUME = "/System/Volumes/Data"                    # every path on the data volume has a second spelling here


class Refused(Exception):
    def __init__(self, path, reason):
        super().__init__("%s: %s" % (reason, path))
        self.path, self.reason = str(path), reason


class Evicted(Exception):
    """The file is an iCloud placeholder (SF_DATALESS), or opening it said EDEADLK: counted and skipped,
    never downloaded."""
    def __init__(self, path):
        super().__init__("evicted from iCloud: %s" % path)
        self.path = str(path)

# ------------------------------------------------------------------ refusals (sweep.py's semantics)

def _under(p, base):
    return p == base or p.startswith(base.rstrip("/") + "/")


def _without_data_volume(p):
    """`p` without a leading /System/Volumes/Data (in any letter case): the same place, as the deny-list spells it
    (/System/Volumes/Data/Users/me/.ssh is /Users/me/.ssh)."""
    n = len(DATA_VOLUME)
    while p[:n].casefold() == DATA_VOLUME.casefold() and p[n:n + 1] in ("", "/"):
        p = p[n:] or "/"
    return p


def refuse(path, is_dir=None):
    """A reason string if `path` must not be listed, stat'ed or opened, else None. Only names are inspected
    (and, with is_dir None, the path's own lstat, as in the sweep: callers here always pass is_dir). The
    deny-list's paths and Safari's folder are compared case-folded, as a case-insensitive volume (APFS's default)
    finds them: ~/.SSH/config is ~/.ssh/config there; and without a leading /System/Volumes/Data, the data
    volume's own spelling of the same path. The name rules compare case-folded too, since a link can spell a store
    'local storage' or 'webkit' and still reach it on such a volume."""
    p = os.path.normpath(C.nfc(str(path)))
    q = _without_data_volume(p)
    qf = q.casefold()
    for c in CRED_PATHS:
        if _under(qf, c.casefold()): return "credential store (deny-list)"  # RULE deny-list
    if qf.startswith(SAFARI.casefold() + "/"):
        first = q.split("/")[SAFARI.count("/") + 1]      # casefold never adds or drops a "/"
        if first not in S.SAFARI_ALLOWED:
            return "browser profile (Safari, not one of the three allowed items)"
    name = os.path.basename(p)
    low = name.casefold()
    for comp in p.split("/")[:-1]:                      # every parent folder
        fold = comp.casefold()
        if any(part in fold for part in _FOLD_NAME_PARTS): return "credential store (password manager / keychain name)"  # RULE parent-manager
        if fold in _FOLD_STORE_DIRS: return "browser storage (%s)" % comp  # RULE parent-browser-store
    if is_dir is None:
        try:
            is_dir = stat.S_ISDIR(os.lstat(p).st_mode)
        except OSError:
            is_dir = False
    if is_dir:
        if any(part in low for part in _FOLD_NAME_PARTS): return "credential store (password manager / keychain name)"  # RULE dir-manager
        if low in _FOLD_STORE_DIRS: return "browser storage (%s)" % name  # RULE dir-browser-store
        return None
    if low in _FOLD_FILES: return "credential-like file name"  # RULE file-exact
    ext = os.path.splitext(low)[1][1:]
    if ext in _SAFE_EXT:
        return None                                     # a document, picture or script, whatever its name says
    if any(part in low for part in _FOLD_FILE_PARTS): return "credential-like file name"  # RULE file-parts
    return None


def _profile_marker(d):
    """The name of a browser-profile marker file inside folder d, else None (lexists: no follow, no open)."""
    for m in sorted(S.BROWSER_PROFILE_MARKERS):
        if os.path.lexists(os.path.join(d, m)):
            return m
    return None


def _store_owners(p):
    """The modules of the readers whose named places (C.ROOTS) put p in stores/: a root at or inside stores/
    that holds p; and, for a copy in a plug-in reader's own folder (stores/readers/<name>/, its ctx.stores),
    that reader. Only they open a copy there. None found, or a registry that can't answer: no owner."""
    stores = os.path.normpath(C.nfc(str(C.P.stores)))
    try:
        names = []
        for name, roots in C.ROOTS.items():
            for r in roots:
                r = os.path.normpath(C.nfc(str(r)))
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


def refuse_deep(path, _owner_check=True):
    """refuse() plus a look at every parent folder for a browser-profile marker file, so a direct call can't
    reach inside a profile the walk would have skipped; plus the stores restriction (which check_root,
    run by the collector on every root, leaves out: stores/ is a root, it is only opened by the apple reader)."""
    p = os.path.normpath(C.nfc(str(path)))
    why = refuse(p, is_dir=False)
    if why:
        return why
    d = os.path.dirname(p)
    while d not in ("/", HOME_DIR, ""):
        m = _profile_marker(d)
        if m: return "inside a browser profile (%s has %s)" % (d, m)  # RULE profile-marker
        d = os.path.dirname(d)
    if _owner_check and _in_stores(p) and not _called_by(_store_owners(p)): return "a store copy of hayfind's (the apple reader only)"  # RULE stores-owner
    return None


def _in_stores(p):
    """True when `p` is in the store copies' folder however it spells it: in any letter case, or through the data
    volume, as refuse() finds the deny-list's paths."""
    stores = os.path.normpath(C.nfc(str(C.P.stores)))
    return _under(_without_data_volume(p).casefold(), _without_data_volume(stores).casefold())


def check_root(path):
    """Raises Refused if a configured root is, or sits inside, a credential store (by either reading of it,
    folder or file), inside a browser profile, or resolves through a symlink into one."""
    p = os.path.normpath(os.path.abspath(C.nfc(str(path))))
    why = refuse(p, is_dir=True) or refuse(p, is_dir=False) or refuse_deep(p, _owner_check=False)
    if not why and os.path.isdir(p):
        m = _profile_marker(p)
        why = "a browser profile (contains %s)" % m if m else None
    if why: raise Refused(p, why)  # RULE root
    real = _resolve(p)
    if real != p:
        why = refuse(real, is_dir=True) or refuse(real, is_dir=False) or refuse_deep(real, _owner_check=False)
        if why:
            raise Refused(p, "resolves to %s: %s" % (real, why))

# ------------------------------------------------------------------ paths

def _resolve(path):
    """os.path.realpath, except that every component is checked with refuse() before it is lstat()'ed,
    so resolving a symlink never touches anything inside a credential store. Raises Refused."""
    todo = os.path.abspath(str(path)).split("/")[1:]
    out, hops = "/", 0
    while todo:
        name = todo.pop(0)
        if name in ("", "."):
            continue
        if name == "..":
            out = os.path.dirname(out) or "/"
            continue
        cand = os.path.join(out, name)
        why = refuse(cand, is_dir=bool(todo))
        if why: raise Refused(cand, why)  # RULE resolve
        try:
            st = os.lstat(cand)
        except OSError:
            out = cand                                   # missing: the open that follows says so
            continue
        if stat.S_ISLNK(st.st_mode):
            hops += 1
            if hops > 40:
                raise Refused(path, "symlink loop")
            target = os.readlink(cand)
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


def _checked(path):
    """The resolved path safe_open may open, after every rule; raises Refused."""
    p = os.path.normpath(os.path.abspath(C.nfc(str(path))))
    why = refuse_deep(p)
    if why: raise Refused(p, why)  # RULE open-deep
    root = _root_of(p)
    if root is None: raise Refused(p, "outside the named places")  # RULE outside-roots
    real = _resolve(p)
    rroot = _resolve(root) if root is not None else None
    if rroot is not None and not _under(real, rroot): raise Refused(p, "resolves outside its root, to %s" % real)  # RULE symlink-root
    if real != p:
        why = refuse_deep(C.nfc(real))
        if why: raise Refused(p, "resolves to %s: %s" % (real, why))  # RULE symlink-target
    return real


def safe_open(path, mode="rb"):
    """Open a file for reading after every refusal: NFC → refuse_deep → inside a named root → resolved
    (a symlink's target must stay inside the same root and pass refuse_deep) → lstat (dataless → Evicted)
    → open(O_NOFOLLOW) on the resolved path (EDEADLK → Evicted). Text mode is UTF-8 with errors replaced."""
    if mode not in ("rb", "r"):
        raise ValueError("safe_open is read-only (rb or r), got %r" % mode)
    real = _checked(path)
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
    try:
        fd = os.open(real, os.O_RDONLY | os.O_NOFOLLOW)
    except OSError as e:
        if e.errno == errno.EDEADLK:
            raise Evicted(path)
        raise
    if mode == "rb":
        return os.fdopen(fd, "rb")
    return os.fdopen(fd, "r", encoding="utf-8", errors="replace")


def safe_read_bytes(path, limit=None):
    with safe_open(path, "rb") as fh:
        return fh.read() if limit is None else fh.read(limit)

# ------------------------------------------------------------------ the user's exclusions

def exclusions():
    """(paths, keys, marker) from the profile, read when called: `paths` the exclude.paths entries, each as
    written (NFC, normalised) and resolved through its symlinks; `keys` the (device, inode) of each entry that
    exists, so a spelling that differs only in case still matches on a case-insensitive volume; `marker` the
    exclude.marker_file name (None: no marker). An entry the guard refuses (inside a credential store) is kept
    as written and never resolved or stat'ed: nothing under it is ever walked anyway."""
    marker = C.SETTINGS.get("exclude.marker_file") or None
    paths, keys = [], set()
    for raw in C.SETTINGS.get("exclude.paths") or ():
        p = os.path.normpath(os.path.abspath(C.nfc(str(raw))))
        if p not in paths:
            paths.append(p)
        try:
            real = C.nfc(_resolve(p))
        except Refused:
            continue
        if real not in paths:
            paths.append(real)
        try:
            st = os.stat(real)
        except OSError:
            continue
        keys.add((st.st_dev, st.st_ino))
    return tuple(paths), frozenset(keys), marker


def excluded(path):
    """True when `path` is at or below an exclude.paths entry, compared after resolving its symlinks and NFC,
    with a trailing slash (an entry Shared/ never takes Shared-private/), or by device and inode, or is or sits
    in a folder holding the exclude.marker_file (looked for with lexists, never opened). What guard.walk skips,
    for a single path a caller has in hand. A path the guard refuses is only compared, never stat'ed."""
    paths, keys, marker = exclusions()
    p = os.path.normpath(os.path.abspath(C.nfc(str(path))))
    try:
        real = C.nfc(_resolve(p))
    except Refused:
        return any(_under(p, e) for e in paths)
    if any(_under(x, e) for e in paths for x in (p, real)):
        return True
    return _ancestor_excluded(real, keys, marker)


def _ancestor_excluded(real, keys, marker):
    """True when `real` (a resolved path the guard doesn't refuse) or a folder above it is an excluded entry by
    device and inode, or holds the exclude marker."""
    if not keys and not marker:
        return False
    d = real
    while True:
        if keys:
            try:
                st = os.stat(d)
            except OSError:
                st = None
            if st is not None and (st.st_dev, st.st_ino) in keys:
                return True
        if marker and os.path.lexists(os.path.join(d, marker)):
            return True
        up = os.path.dirname(d)
        if up == d:
            return False
        d = up

# ------------------------------------------------------------------ the walker

def link_target_skipped(real, rroot, skip_dirs=(), hidden=False):
    """True when a symlinked file's resolved target `real` sits where a walk of the resolved root `rroot` never
    reads it: below a skip_dirs folder (spelled in any case or Unicode form, as the link may spell it) or, without
    `hidden`, in a dot-folder or as a dotfile. Only the part below the root counts. walk() asks it for every link it
    meets, and a reader that makes a document again outside the walk asks it too."""
    parts = os.path.relpath(C.nfc(real), C.nfc(rroot)).split("/")
    if not hidden and any(x.startswith(".") for x in parts):
        return True
    folded = {C.nfc(n).casefold() for n in skip_dirs}
    return any(x.casefold() in folded for x in parts[:-1])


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
    target, below the root, sits in a skip_dirs folder (in any letter case) or, without `hidden`, in a
    dot-folder or is a dotfile, is skipped as the target itself would be (link_target_skipped).
    skip_dirs: folder names never entered (SKIP_DIRS, SKIP_PROJECTS), matched in NFC on both sides, so a name
    written in one Unicode form skips the folder stored in the other; max_depth: 1 = only the root's own
    files; hidden: also enter dot-folders and yield dotfiles; want(name) -> bool filters file names before
    any check (so files a reader would never read aren't counted); on_refuse(rel, reason) replaces the
    default, which logs each refusal.

    The user's exclusions (exclusions()) are skipped here, once for every reader that lists through this walk: a
    folder holding the exclude.marker_file (lexists, never opened) is not entered, and nothing at or below an
    exclude.paths entry is entered or yielded (resolved and NFC, trailing-slash compare, or the same device and
    inode); a root that is excluded, or sits below an excluded folder, yields nothing. Each place skipped so goes
    into ctx.excluded (root-relative and NFC like the other prefixes, "" for the whole root; the set is made on
    the ctx when it has none), so collect deletes what was indexed under it, whatever the reader's on_gone says
    (under the delete cap), and a probe can tell "excluded" from "missing"."""
    root = os.path.normpath(os.path.abspath(C.nfc(str(root))))
    check_root(root)
    rroot = _resolve(root)
    skip = {C.nfc(n) for n in skip_dirs}                # NFC, as the names it meets are compared
    ex_paths, ex_keys, marker = exclusions()
    nroot = C.nfc(rroot)

    def refuse_here(p, is_dir):
        # An entry as listed and, for a root reached through a link, as the resolved root spells it, so the
        # deny-list finds its paths whichever way the root was spelled.
        why = refuse(p, is_dir)
        if why or nroot == root:
            return why
        return refuse(nroot + p[len(root):], is_dir)

    def ex_path(p, real=None):
        if not ex_paths:
            return False
        rp = os.path.join(nroot, C.nfc(os.path.relpath(p, root))) if real is None else C.nfc(real)
        return any(_under(x, e) for e in ex_paths for x in (rp, C.nfc(p)))

    def ex_key(st):
        return bool(ex_keys) and (st.st_dev, st.st_ino) in ex_keys

    def rel(p):
        r = os.path.relpath(p, root)
        return "" if r == "." else C.nfc(r)

    def refused(p, why):
        ctx.stats["refused"] += 1
        if on_refuse is not None:
            on_refuse(rel(p), why)
        else:
            C.log_event("refused", path=rel(p), reason=why)

    try:
        rdev = os.lstat(root).st_dev
    except OSError as e:
        _unlistable(ctx, "", e)
        return
    if any(_under(x, e) for e in ex_paths for x in (root, nroot)) or _ancestor_excluded(nroot, ex_keys, marker):
        _note_excluded(ctx, "")                          # the whole root is excluded by the user
        return
    stack = [(root, 0)]
    while stack:
        d, depth = stack.pop()
        try:
            with os.scandir(d) as it:
                entries = sorted(it, key=lambda e: e.name)
        except OSError as e:
            _unlistable(ctx, rel(d), e)
            continue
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
            if ex_path(p):
                _note_excluded(ctx, rel(p))              # excluded by the user
                continue
            if is_link:
                try:
                    real = _resolve(p)
                except Refused as x:
                    refused(p, x.reason)
                    continue
                if not _under(real, rroot):
                    refused(p, "symlink leaves its root"); continue  # RULE walk-symlink-root
                why = refuse_deep(C.nfc(real))
                if why:
                    refused(p, why); continue  # RULE walk-symlink-target
                try:
                    st = os.lstat(real)
                except OSError:
                    continue                             # a dangling link
                if stat.S_ISDIR(st.st_mode):
                    refused(p, "symlinked folder (never followed)"); continue  # RULE walk-symlink-dir
                if ex_path(p, real) or ex_key(st) or _ancestor_excluded(os.path.dirname(C.nfc(real)), ex_keys,
                                                                       marker):
                    _note_excluded(ctx, rel(p))          # its target is in an excluded place
                    continue
                if link_target_skipped(real, nroot, skip, hidden):
                    continue                             # its target is in a skipped or hidden place
                if stat.S_ISREG(st.st_mode):
                    yield p, st
                continue
            try:
                st = e.stat(follow_symlinks=False)
            except OSError as x:
                if x.errno == errno.EDEADLK:
                    ctx.evicted_dirs.add(rel(p))         # kept as evicted, like a dataless folder's files
                else:
                    ctx.unlisted.add(rel(p))
                    ctx.stats["errors"] += 1
                    C.log_event("unstatable", path=rel(p), errno=x.errno, error=os.strerror(x.errno))
                continue
            if ex_key(st):
                _note_excluded(ctx, rel(p))              # an excluded entry spelled another way
                continue
            if is_dir:
                if C.nfc(name) in skip:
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
                if marker and os.path.lexists(os.path.join(p, marker)):
                    _note_excluded(ctx, rel(p))          # the user's marker: never entered
                    continue
                m = _profile_marker(p)
                if m:
                    refused(p, "browser profile (contains %s)" % m); continue  # RULE walk-profile
                subdirs.append((p, depth + 1))
                continue
            if stat.S_ISREG(st.st_mode):
                yield p, st
        stack.extend(reversed(subdirs))


def _note_excluded(ctx, r):
    """Record a place walk skipped for the user's exclusions in ctx.excluded, making the set when the ctx has
    none (a reader's own ScanCtx). A ctx that takes no new attribute is left as it is."""
    ex = getattr(ctx, "excluded", None)
    if ex is None:
        try:
            ex = ctx.excluded = set()
        except AttributeError:
            return
    ex.add(r)


def _unlistable(ctx, r, e):
    if e.errno == errno.EDEADLK:
        ctx.evicted_dirs.add(r)
        ctx.stats["evicted_dirs"] += 1
    else:
        ctx.unlisted.add(r)
        ctx.stats["unlisted_dirs"] += 1
        C.log_event("unlisted", path=r, errno=e.errno, error=os.strerror(e.errno or 0))
