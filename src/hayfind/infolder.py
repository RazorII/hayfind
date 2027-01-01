"""infolder.py: the folders of a search's `scope.paths`, judged by the server, as `documents.path` spells the files
under them.

A caller (the command line, replay, an LLM through MCP) sends absolute folders; the server can see more than any of
them, so a folder is judged by its text against the profile's roots before the disk is touched, the guard's deny
list and Safari's folder by the text, then the disk (the name rules as the volume holds each name, links, browser
profiles; an error there refuses the folder), and names are respelled against the paths the index
already holds, never by listing a folder (a dead network volume would hang a listing). A refusal never says what is
in a folder the caller can't read: a folder's link target, a store's path and a marker's name stay out of it. Which
folders are refused can tell a caller where a root's link target lies, since a root is read as named and resolved.

A profile that keeps its folders in `locations` names its documents by `id_roots`, and every other document by its path
as the disk stores it. "Roots" are then the folders of `id_roots`, in order, and the folders of the indexed rows: the
first say what a document is called, both that a folder may be asked for.

    resolve(folders, known) -> the documents.path forms (the first root's relative, a later root's absolute)

The server answers one client at a time, so each step here that asks the disk (a root's links, its volume's case
rule, the folder itself) runs in a thread and is waited for only so long (_disk): DISK_WAIT_S a step, DISK_BUDGET_S
in one call (past it, DISK_GRACE_S a step, so a volume that does answer is still asked). A step that doesn't come
back is left behind, and until it does it isn't started again. A root's own steps (links, case rule) share one key,
and while one is out no folder step starts under that root: a root on a dead network volume costs one wait, not one
a search. A folder's step has a key of its own, so one that hangs below a root that answers leaves the rest of the
root searchable, with at most MAX_STUCK_FOLDERS such steps out under one root. Nothing is answered from less than
was asked for: when the result depends on a case rule that isn't known, or on a link root's target that can't be
read again, the folder is refused as one that can't be read now. A link root this process never read can't be judged
so: the search is answered without it, with a note (ROOT_NOTE).

Standard library only (Python 3.9, the system Python): hayfind.guard and hayfind.setup are imported inside resolve,
and only when there are folders.
"""
from __future__ import annotations

import os
import threading
import time

from hayfind import common as C

_GUARD_SENTENCE = "--in %s is refused: it leads into a place the guard refuses"
_UNREADABLE = "--in %s is refused: it can't be read now"
# For a search's answer (resolve's `notes`): a root that didn't answer and was never read, so where it links isn't
# known. The root comes last, so that a client that cuts a long note cuts the path.
ROOT_NOTE = ("documents may be missing: a root of the profile didn't answer; if it links into a searched folder, "
             "its documents are not in these results: %s")
ROOT_NOTE_OTHERS = ROOT_NOTE.split(": %s")[0]
# guard.refuse() asks the deny list and Safari's folder first, by the path's text; these are their reasons, and that of
# a folder name that is refused in every spelling (.ssh, .aws, .gnupg, *.opvault: guard.SECRET_FOLDER). Any other
# reason is a name rule's, matched folded when nothing is read, which would refuse a user's own `Databases`: step 3
# leaves those to the guard on the disk, where a name is matched as the volume holds it, as the collector does.
_BY_TEXT = ("credential store (deny-list)", "credential store (a folder name", "browser profile (Safari")
MAX_FOLDER = 1024             # characters in one folder, NFC: the guard's resolve is quadratic in its parts
MAX_FOLDERS_ALL = 8192        # characters in all of a search's folders (MCP's 8 of 1024): each costs that resolve
DISK_WAIT_S = 2.0             # seconds one step on the disk is waited for (_disk)
DISK_BUDGET_S = 6.0           # seconds of such waits in one resolve(): three dead roots' full waits
DISK_GRACE_S = 0.1            # a step's wait once that is spent: enough for a volume that answers
LINKS = "the deny list"       # the key of whatever asks the guard by a path's text (resolve, common, order)
MAX_STUCK_FOLDERS = 4         # folder steps of one root that may be out at once, each a thread


class Refused(ValueError):
    """A folder the server won't search; str(e) is the detail it sends the owner, and `others` the one anyone else
    gets, the same unless str(e) names a root."""

    def __init__(self, detail, others=None):
        ValueError.__init__(self, detail)
        self.others = others or detail


# Each root as the guard resolves its links, kept for the process: a later root on a slow volume would otherwise
# make every --in search wait on it (the first search a process answers still resolves every root). A root is
# resolved again when the target it kept may place a folder, and every root kept as a link when nothing kept places
# the folder, before it is refused (that search waits on those roots, accepted or not), so a link moved while a
# server runs never places a folder its old target held, nor refuses one its new target holds. What is left only narrows: a folder another root places gets no form from a link root's new target,
# and a root that was no link and became one isn't read again, until the next server.
# A root that doesn't answer in time (_disk) is kept for no later call, and only resolve()'s own thread writes here:
# what a step left behind finds later, maybe a target from before its link moved, is dropped. _LAST keeps what each
# root was last read as, only to refuse a folder that target relates to while the root can't be read: it places none.
_REAL_ROOTS = {}
_LAST = {}
_STORED = {}                  # (an indexed row's folder, what _REAL_ROOTS holds of it) -> its path as the disk has it
_WAITING = {}                 # (root, folder; None: the root's own steps) -> Event, set when the step comes back


class _NoAnswer(OSError):
    """A step on the disk that didn't come back in time, or one under its key that still hasn't."""


def _disk(key, step, left, wait=None):
    """step()'s result, or what it raised, from a daemon thread waited for at most `wait` seconds (DISK_WAIT_S) and no
    more than `left` ([seconds], reduced by the wait; never under DISK_GRACE_S). `key` is (root, folder), the folder
    None for a root's own step. Raises _NoAnswer when the wait ends first or no thread can start, and at once,
    starting nothing, while the step of `key` is still out; for a folder's step also while its root's own is, or
    MAX_STUCK_FOLDERS folder steps of that root are. The step's calls must release the GIL, or the wait can't end
    while one blocks (os.pathconf keeps it: setup._pathconf). Call from one thread."""
    root, folder = key
    out = list(_WAITING.items())
    for k, done in out:
        if done.is_set():
            _WAITING.pop(k, None)
    out = [k for k, done in out if not done.is_set()]
    if key in out or (folder is not None and (
            (root, None) in out or sum(1 for r, f in out if r == root and f is not None) >= MAX_STUCK_FOLDERS)):
        raise _NoAnswer("no answer from %s" % root)
    done, got = threading.Event(), []

    def run():
        try:
            got.append((step(), None))
        except BaseException as e:                       # noqa: B036: raised again in the caller
            got.append((None, e))
        finally:
            done.set()
    try:
        threading.Thread(target=run, name="hayfind-disk", daemon=True).start()
    except RuntimeError:                                 # the system gives no more threads
        raise _NoAnswer("no thread to ask %s" % root) from None
    start = time.monotonic()
    answered = done.wait(min(DISK_WAIT_S if wait is None else wait, max(DISK_GRACE_S, left[0])))
    left[0] -= time.monotonic() - start
    if not answered:
        _WAITING[key] = done
        raise _NoAnswer("no answer from %s" % root)
    value, error = got[0]
    if error is not None:
        raise error
    return value


def in_time(what, step, wait=None):
    """step()'s result, or what it raised, for anything else a request asks the disk: within `wait` seconds
    (DISK_WAIT_S), else common.NoAnswer. `what` names the question: while one of that name is out, the next is
    answered so at once, and no second thread starts."""
    wait = DISK_WAIT_S if wait is None else wait
    try:
        return _disk((what, None), step, [wait], wait)
    except _NoAnswer:
        raise C.NoAnswer(what) from None


def normalise(p):
    """`p` as text only: NFC, normpath, a leading // made /, no trailing slash. No ~, no abspath, no disk. ValueError
    for a folder that isn't absolute, holds a NUL or can't be written as UTF-8 (a lone surrogate)."""
    p = str(p)
    if not p.startswith("/"):
        raise ValueError("scope.paths takes absolute folders")
    if "\x00" in p:
        raise ValueError("scope.paths takes folders without a NUL")
    try:
        p.encode("utf-8")
    except UnicodeEncodeError:
        raise ValueError("scope.paths takes folders that can be written as UTF-8") from None
    p = C.nfc(p)
    if len(p) > MAX_FOLDER:                              # after NFC, which can make a folder longer
        raise ValueError("scope.paths takes folders of at most %d characters" % MAX_FOLDER)
    p = os.path.normpath(p)
    if p.startswith("//"):
        p = "/" + p.lstrip("/")
    return p


def roots():
    """The profile's roots, normalised, first root first, without C.NO_ROOT and duplicates; beside `locations` its
    `id_roots`, then the folders of the indexed rows."""
    no_root = os.path.normpath(str(C.NO_ROOT))
    out = []
    for r in [C.FIRST_ROOT] + list(C.ROOT_PATHS[1:]) + _rows():
        try:
            r = normalise(str(r))
        except ValueError:
            continue
        if r != no_root and r not in out:
            out.append(r)
    return out


def _rows():
    """The indexed rows' folders of a profile with `locations`; [] for an older one."""
    return [r.path for r in C.rules(disk=False).s.rows if r.index] if C.has_rows() else []


def _shown(f):
    """A folder as the caller sent it, escaped so a NUL or a lone surrogate is not carried into a detail."""
    return repr(f) if isinstance(f, str) else repr(str(f))


def _first_root(folder):
    """The profile's first root, normalised, None when it names none; Refused when it isn't absolute."""
    if os.path.normpath(str(C.FIRST_ROOT)) == os.path.normpath(str(C.NO_ROOT)):
        return None
    try:
        return normalise(str(C.FIRST_ROOT))
    except ValueError:
        raise Refused("--in %s is refused: the first root %s is not an absolute path"
                      % (folder, C.FIRST_ROOT),
                      "--in %s is refused: the first root is not an absolute path" % folder) from None


def _alone():
    """Rules that hold no row: asked where one folder is, they look at no other row's disk."""
    from hayfind import locations
    return locations.Rules(C.rules(disk=False).s._replace(rows=(), own=(), id_roots=()))


def _parts(p):
    return [x for x in p.split("/") if x]


def _index(known, root, first, fold, G, head):
    """{spelled parent parts: {names}} of the folders the index's paths imply below `root` whose first part below it
    folds to `head` (all the respelling a folder needs): a first root's relative paths, a later root's absolute
    ones below it (compared folded by prefix when the volume ignores case). Linear in `known`."""
    out = {}
    rparts = _parts(root)
    n = len(rparts)
    key = (lambda s: G.folded(s)) if fold else (lambda s: s)
    rkeys = [key(x) for x in rparts]
    for k in known:
        k = C.nfc(str(k))
        if first:
            if k.startswith("/"):
                continue
            parts = _parts(k)
        else:
            if not k.startswith("/"):
                continue
            parts = _parts(k)
            if len(parts) <= n or [key(x) for x in parts[:n]] != rkeys:
                continue
            parts = parts[n:]
        if not parts or key(parts[0]) != head:
            continue
        for i in range(len(parts)):                       # the folders above the file, and the file (--in may name it)
            out.setdefault(tuple(parts[:i]), {})[parts[i]] = None
    return out


def _respell(below, index, G):
    """`below` (parts as typed) as the index spells them, part by part folded: every distinct spelled prefix found
    at the deepest part it reaches, then the rest as typed. None found: the parts as typed."""
    level = [()]
    depth = 0
    for name in below:
        want = G.folded(name)
        nxt = {}
        for pre in level:
            for sp in index.get(pre, ()):
                if G.folded(sp) == want:
                    nxt[pre + (sp,)] = None
        if not nxt:
            break
        level = list(nxt)
        depth += 1
    return ["/".join(list(pre) + list(below[depth:])) for pre in level]


def resolve(folders, known, root_list=None, notes=None, leads=None):
    """`folders` -> the documents.path forms, in order, without repeats. Each folder is normalised here first (a
    folder that can't be, or leads nowhere a root is, is Refused). See the module docstring; raises Refused. A list
    given as `notes` gets ROOT_NOTE once for each root the forms may be missing: one that couldn't be read in this
    call, was never read, and that no folder holds by its name. `leads` (file_links.leads()) is where the profile's
    folders were last seen to lead, so that one left out by its other path isn't looked at either."""
    if not folders:
        return []
    clean = []
    for f in folders:
        try:
            clean.append(normalise(f))
        except ValueError as e:
            raise Refused("--in %s is refused: %s" % (_shown(f), e)) from None
    folders = clean
    left = [DISK_BUDGET_S]                           # seconds of waiting on the disk left to this call
    folder = folders[0]

    def by_text(step):
        """step()'s result. It asks the guard by a path's text, and so where the deny list's own places lead, which may
        be a drive that doesn't answer. Then nobody can tell whether the folder is one of them: it is refused."""
        try:
            return _disk((LINKS, None), step, left)
        except _NoAnswer:
            raise Refused(_UNREADABLE % folder) from None
    if root_list is None:
        root_list = by_text(roots) if C.has_rows() else roots()
        first_root = _first_root(folders[0])
        naming = [os.path.normpath(C.nfc(str(r))) for r in [C.FIRST_ROOT] + list(C.ROOT_PATHS[1:])]
        rows = [r for r in root_list if r not in naming] if C.has_rows() else []
    else:
        rows = []
        root_list = list(root_list)
        first_root = root_list[0] if root_list else None
    try:
        from hayfind import guard as G
        from hayfind.setup import ignores_case
    except ImportError as e:
        # The import error may name a plug-in folder or quote a deny-list entry: what the disk told this process.
        # It goes to the owner's event log; the refusal, which a server sends to any caller, says where to look.
        C.log_event("infolder-guard", error="%s: %s" % (type(e).__name__, str(e)[:300]))
        raise Refused("--in %s is refused: the guard can't load here (`hayfind doctor` says why)"
                      % folders[0]) from None
    case = {}

    def owner(base):
        """The root whose own step a question about `base` is: `base`, or the link root it is the target of."""
        if base in root_list:
            return base
        return next((r for r in root_list if _LAST.get(r) == base), base)

    def fold_of(base):
        """The case rule of `base`'s volume; None when it didn't answer (sure refuses what depends on it)."""
        if base not in case:
            try:
                case[base] = bool(_disk((owner(base), None), lambda: ignores_case(base), left))
            except _NoAnswer:
                case[base] = None
        return case[base]

    def sure(fold):
        if fold is None:
            raise Refused(_UNREADABLE % folder)
        return fold

    def under(p, base, of=None):
        """p is base or under it, by the case rule of `of` (default: base's volume), which is asked also when the
        names are the same: a root that doesn't answer is found out here, before the folder's step."""
        if not G._under_folded(p, base):              # only the cheap filter first
            return False
        fold = fold_of(of or base)
        return G._under(p, base) or sure(fold)

    def holds(base, p):                               # the root's volume decides, never the folder's
        return under(base, p, of=base)

    fresh = set()                                   # the roots resolved on the disk in this call

    def real_root(r, again=False):
        if again and r not in fresh:
            _REAL_ROOTS.pop(r, None)
        if r not in _REAL_ROOTS:
            fresh.add(r)
            try:
                _REAL_ROOTS[r] = _disk((r, None), lambda: C.nfc(G._resolve(r, is_dir=True)), left)
            except G.Refused:
                _REAL_ROOTS[r] = r
            except OSError:                               # can't be read now: as named, and kept for no later call
                return r
            _LAST[r] = _REAL_ROOTS[r]
        return _REAL_ROOTS[r]

    def named_by(r):
        """The folder the documents of the root `r` are named by: a row's as the disk stores it, or, when it isn't
        there now, as the index spells it. Looked up only for a row the asked folder relates to, and by rules that
        hold no row: those of the profile look at every row's folder, so one on a dead drive would answer for all."""
        if r not in rows:
            return [r]
        at = (r, real_root(r))
        if at not in _STORED:
            try:
                pl = _disk((r, None), lambda: _alone().follow(r), left)
            except _NoAnswer:                            # what its documents are called can't be told now
                raise Refused(_UNREADABLE % folder) from None
            if pl.kind is None:
                n, key = len(_parts(pl.stored)), G.folded(pl.stored)
                held = {"/" + "/".join(_parts(C.nfc(str(k)))[:n]) for k in known if str(k).startswith("/")}
                return sorted({h for h in held if G.folded(h) == key} | {pl.stored})
            _STORED[at] = pl.stored
        return [_STORED[at]]

    def again_where_kept_places(ws):
        """Resolve again each root whose kept target may place one of `ws` (by folded text alone: a kept target may
        be a volume that died, so its case rule isn't asked), since a link moved since must not place it."""
        for r in root_list:
            rr = real_root(r)
            if r not in fresh and rr != r and any(G._under_folded(w, rr) or G._under_folded(rr, w) for w in ws):
                real_root(r, again=True)

    def lost(ws):
        """True when a link root that can't be read now was last read as a target one of `ws` relates to, and no
        `ws` holds the root by its name (that takes it whole): its forms would be missing. Ask after the roots."""
        for r in root_list:
            old = _LAST.get(r, r)
            if r in _REAL_ROOTS or old == r or any(G._under(r, w) for w in ws):
                continue
            if any(G._under_folded(w, old) or G._under_folded(old, w) for w in ws):
                return True
        return False

    def placed_named(p):
        return any(under(p, r) or holds(r, p) for r in root_list)

    def placed_real(p):
        return any(under(p, real_root(r)) or holds(real_root(r), p) for r in root_list)

    def on_disk(folder):
        """(the folder with its links resolved, whether a browser profile's folder is it or holds it)."""
        real = C.nfc(G._resolve(folder, is_dir=True))
        return real, bool(G._profile_above(real))

    def root_of(folder):
        """The root the folder's step counts under: the deepest that holds it, as named or as last read; "/" for
        every folder under none, so that one cap bounds them all however they are spelled."""
        near = [(len(b), r) for r in root_list for b in (r, _LAST.get(r, r)) if G._under_folded(folder, b)]
        return max(near)[1] if near else "/"

    known = list(known)
    indexes = {}
    out = []
    searched, unread = [], set()                     # for `notes`
    for folder in folders:
        # 0. what the rows leave out (used in step 3), and what the guard says (step 2), by the text: known before
        # anything waits on a root's disk
        listed, why = by_text(lambda: (C.rules(disk=False, leads=leads), G.refuse(folder, is_dir=True, on_disk=False)))
        left_out = by_text(lambda: listed.read(folder, is_dir=True).rule == "left_out")
        # 1. the text, against each root as named, then resolved: no disk call on the folder. A root's link may have
        # moved since this process resolved it: a kept target that may place the folder is read again, and so is
        # every root kept as a link before a refusal (a root that was no link is not: it may be on a dead volume).
        if not placed_named(folder):
            again_where_kept_places([folder])
            if not placed_real(folder):
                for r in root_list:
                    if real_root(r) != r:
                        real_root(r, again=True)
                if not placed_real(folder):
                    if any(r not in _REAL_ROOTS for r in root_list):    # one couldn't be read in this call
                        raise Refused(_UNREADABLE % folder)    # not known to be outside the roots
                    raise Refused("--in %s is not a root, not inside one and holds none (roots: %s)"
                                  % (folder, ", ".join(root_list) or "none in the profile"),
                                  "--in %s is not a root, not inside one and holds none" % folder)
        # 2. the deny list and Safari's folder by the text (_BY_TEXT): the reason is said
        if why and why.startswith(_BY_TEXT):
            raise Refused("--in %s is refused: %s" % (folder, why))
        # 3. the disk: the name rules as the volume holds each name, links, then a browser profile above the resolved
        # folder; what the disk says is never repeated
        if left_out and placed_named(folder):
            real = listed._lies(folder)                  # by `leads`; nothing in it is looked at
        else:
            try:
                real, profile = _disk((root_of(folder), folder), lambda: on_disk(folder), left)
            except G.Refused:
                raise Refused(_GUARD_SENTENCE % folder) from None
            except OSError:
                raise Refused(_UNREADABLE % folder) from None
            if profile:
                raise Refused(_GUARD_SENTENCE % folder)
        mine = [folder] if real == folder else [folder, real]
        # 4. the forms, after the kept targets that place the folder or its resolved path are read again (the
        # folder is placed by now, so only roots that relate to it are read)
        again_where_kept_places(mine)
        if lost(mine):
            raise Refused(_UNREADABLE % folder)
        searched += mine
        forms = []
        for root in root_list:
            first, target = root == first_root, real_root(root)     # read once, so the forms and the note agree
            if root not in _REAL_ROOTS and root not in _LAST:
                unread.add(root)
            if root not in rows:
                named = [root]
            elif any(under(w, b) or holds(b, w) for w in mine for b in (root, target)):
                named = named_by(root)
            else:
                continue
            rels = []
            for want in mine:
                for base in (root, target):   # a link root files its documents under its own name
                    if under(want, base):
                        below = _parts(want)[len(_parts(base)):]
                        if below and sure(fold_of(base)):
                            ikey = (root, G.folded(below[0]))
                            if ikey not in indexes:
                                indexes[ikey] = _index(known, named[0], first, True, G, ikey[1])
                            spelled = _respell(below, indexes[ikey], G)
                        else:
                            spelled = ["/".join(below)]
                        for rel in spelled:
                            if rel not in rels:
                                rels.append(rel)
                        break
            if not rels and any(holds(b, w) for b in (root, target) for w in mine):
                rels = [""]
            for base in named:
                for rel in rels:
                    form = (rel or C.IN_FIRST_ROOT) if first else (base.rstrip("/") + "/" + rel if rel else base)
                    if form not in forms:
                        forms.append(form)
        out += [f for f in forms if f not in out]
    if notes is not None:
        notes += [ROOT_NOTE % r for r in root_list if r in unread and not any(G._under(r, w) for w in searched)]
    return out
