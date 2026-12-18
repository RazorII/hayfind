"""infolder.py: the folders of a search's `scope.paths`, judged by the server, as `documents.path` spells the files
under them.

A caller (the command line, replay, an LLM through MCP) sends absolute folders; the server can see more than any of
them, so a folder is judged by its text against the profile's roots before the disk is touched, the guard's deny
list is asked by name, then the disk (links, browser profiles), and names are respelled against the paths the index
already holds, never by listing a folder (a dead network volume would hang a listing). A refusal never says what is
in a folder the caller can't read: a link's target, a store's path and a marker's name stay out of it.

    resolve(folders, known) -> the documents.path forms (the first root's relative, a later root's absolute)

Standard library only (Python 3.9, the system Python): hayfind.guard and hayfind.setup are imported inside resolve,
and only when there are folders.
"""
from __future__ import annotations

import os

from hayfind import common as C

_GUARD_SENTENCE = "--in %s is refused: it leads into a place the guard refuses"


class Refused(ValueError):
    """A folder the server won't search; str(e) is the detail it sends."""


def normalise(p):
    """`p` as text only: NFC, normpath, a leading // made /, no trailing slash. No ~, no abspath, no disk."""
    p = str(p)
    if not p.startswith("/"):
        raise ValueError("scope.paths takes absolute folders")
    p = os.path.normpath(C.nfc(p))
    if p.startswith("//"):
        p = "/" + p.lstrip("/")
    return p


def roots():
    """The profile's roots, normalised, first root first, without C.NO_ROOT and duplicates."""
    no_root = os.path.normpath(str(C.NO_ROOT))
    out = []
    for r in [C.FIRST_ROOT] + list(C.ROOT_PATHS[1:]):
        try:
            r = normalise(str(r))
        except ValueError:
            continue
        if r != no_root and r not in out:
            out.append(r)
    return out


def _parts(p):
    return [x for x in p.split("/") if x]


def _index(known, root, first, fold, G):
    """{spelled parent parts: [names]} of the folders the index's paths imply below `root`: a first root's relative
    paths, a later root's absolute ones below it (compared folded by prefix when the volume ignores case)."""
    out = {}
    rparts = _parts(root)
    key = (lambda s: G.folded(s)) if fold else (lambda s: s)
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
            if [key(x) for x in parts[:len(rparts)]] != [key(x) for x in rparts]:
                continue
            parts = parts[len(rparts):]
        for i in range(len(parts) - 1):                   # the folders above the file, not the file itself
            names = out.setdefault(tuple(parts[:i]), [])
            if parts[i] not in names:
                names.append(parts[i])
    return out


def _respell(below, index, G):
    """`below` (parts as typed) as the index spells them, part by part folded: every distinct spelled prefix found
    at the deepest part it reaches, then the rest as typed. None found: the parts as typed."""
    level = [()]
    depth = 0
    for name in below:
        want = G.folded(name)
        nxt = []
        for pre in level:
            for sp in index.get(pre, ()):
                if G.folded(sp) == want and pre + (sp,) not in nxt:
                    nxt.append(pre + (sp,))
        if not nxt:
            break
        level = nxt
        depth += 1
    return ["/".join(list(pre) + list(below[depth:])) for pre in level]


def resolve(folders, known, root_list=None):
    """`folders` (absolute, normalised) -> the documents.path forms, in order, without repeats. See the module
    docstring; raises Refused."""
    if not folders:
        return []
    try:
        from hayfind import guard as G
        from hayfind.setup import ignores_case
    except ImportError as e:
        raise Refused("--in %s is refused: the guard can't load here (%s)" % (folders[0], e)) from None
    root_list = roots() if root_list is None else list(root_list)
    case = {}

    def fold_of(base):
        if base not in case:
            case[base] = bool(ignores_case(base))
        return case[base]

    def under(p, base):
        return (G._under_folded if fold_of(base) else G._under)(p, base)

    def holds(base, p):                               # the root's volume decides, never the folder's
        return (G._under_folded if fold_of(base) else G._under)(base, p)

    def real_root(r):
        try:
            return C.nfc(G._resolve(r, is_dir=True))
        except G.Refused:
            return r

    pairs = [(r, real_root(r)) for r in root_list]
    known = list(known)
    indexes = {}
    out = []
    for folder in folders:
        # 1. the text, against each root as named and resolved: no disk call on the folder
        if not any(under(folder, b) or holds(b, folder) for r, rr in pairs for b in (r, rr)):
            raise Refused("--in %s is not a root, not inside one and holds none (roots: %s)"
                          % (folder, ", ".join(root_list) or "none in the profile"))
        # 2. the deny list by name
        why = G.refuse(folder, is_dir=True, on_disk=False)
        if why:
            raise Refused("--in %s is refused: %s" % (folder, why))
        # 3. the disk: links, then a browser profile above the resolved folder
        try:
            real = C.nfc(G._resolve(folder, is_dir=True))
        except G.Refused:
            raise Refused(_GUARD_SENTENCE % folder) from None
        d = real
        while d not in ("/", G.HOME_DIR, ""):
            if G._profile_marker(d):
                raise Refused(_GUARD_SENTENCE % folder)
            d = os.path.dirname(d)
        mine = [folder] if real == folder else [folder, real]
        # 4. the forms
        forms = []
        for i, (root, rroot) in enumerate(pairs):
            rels = []
            for want in mine:
                for base in (root, rroot):
                    if under(want, base):
                        below = _parts(want[len(base):]) if base != "/" else _parts(want)
                        if fold_of(base):
                            if i not in indexes:
                                indexes[i] = _index(known, root, i == 0, True, G)
                            spelled = _respell(below, indexes[i], G)
                        else:
                            spelled = ["/".join(below)]
                        for rel in spelled:
                            if rel not in rels:
                                rels.append(rel)
                        break
            if not rels and any(holds(b, w) for b in (root, rroot) for w in mine):
                rels = [""]
            for rel in rels:
                form = (rel or C.IN_FIRST_ROOT) if i == 0 else (root.rstrip("/") + "/" + rel if rel else root)
                if form not in forms:
                    forms.append(form)
        out += [f for f in forms if f not in out]
    return out
