"""hooks.py: the status, setup and link hook points a plug-in can use (docs/contracts.md, part 2: plug-ins).

A module in one of the profile's plugin_paths (loaded with registry.load_plugin_modules, as readers, notify
backends and page routes are) may declare:

  STATUS_HOOK = StatusHook(...), or STATUS_HOOKS = [...]
      gather(scan) returns {key: value}: keys `status --json` shows besides the core's own (a key the core or an
      earlier hook already shows is refused). scan is False for `status --no-scan` and for the server's own status
      op, so a slow look can wait for a status that asks for it. render(st) returns the lines the text status
      prints for it, after the search log's line, from st as gathered (its keys in it). A hook that fails is named
      under `hook_problems` and in a WARNING line; the rest of status still shows.

  SETUP_HOOK = SetupHook(...), or SETUP_HOOKS = [...]
      before_load(kinds, state, env) is asked before `hayfind setup --load` installs or loads a job (kinds: the
      jobs it would load). None lets it go on; anything else is the reason it is refused (exit 3), and nothing is
      loaded. A hook that raises refuses too, and so does a plug-in folder whose setup hooks can't be read.
      job(kind, job, state, env) gets each rendered job (a dict, as plistlib reads it) before it is written, and
      returns the job to write instead, or None to keep it. It must keep the job's Label.

  LINK_HOOK = LinkHook(...), or LINK_HOOKS = [...]
      link(hit) gets a LinkHit (one result as a front end shows it: its source, doc_id and path, the first root
      a relative path is read against, and a copy of its source object) and returns None or an OpenLink: a url
      that opens the document where the answer is read, and where it is in words, either of them "". A front end
      checks every answer before it shows it, asks the hooks in profile order and then by file name, takes the
      first answer that isn't None, and never fails or waits on a hook (hayfind.links: `hayfind mcp` asks them).
      A hook answers from the hit alone: it prints nothing, opens no network connection and no credential
      store, and writes nothing.

A hook's name is lowercase (letters, digits, "_"; 64 at most) and taken once; api is 1.

stdlib only; runs on /usr/bin/python3 3.9. Importing it does no I/O.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Callable, Optional

API_VERSIONS = (1,)
NAME_RE = re.compile(r"[a-z][a-z0-9_]{0,63}\Z")
KINDS = {"status": ("STATUS_HOOK", "STATUS_HOOKS"), "setup": ("SETUP_HOOK", "SETUP_HOOKS"),
         "link": ("LINK_HOOK", "LINK_HOOKS")}


@dataclass(frozen=True)
class StatusHook:
    """What a plug-in adds to `status` (the module doc)."""
    name: str
    gather: Callable
    render: Optional[Callable] = None
    api: int = 1


@dataclass(frozen=True)
class SetupHook:
    """What a plug-in asks of `hayfind setup` (the module doc)."""
    name: str
    before_load: Optional[Callable] = None
    job: Optional[Callable] = None
    api: int = 1


@dataclass(frozen=True)
class LinkHit:
    """One result, as a link hook sees it (all text, NFC; None becomes ""). A later version adds fields only at
    the end, each with a default, so a hook written for this one keeps working."""
    source: str                  # the result's source, as the query API gives it
    doc_id: str
    path: str                    # "" when the result has none
    root: str                    # the folder a relative path is read against: the profile's first root, or the first
                                 # of its `id_roots` beside `locations` (HAYFIND_FIRST_ROOT counts); "" for none
    info: Optional[dict] = None  # a copy of the result's source object (its reader's result_field), or None


@dataclass(frozen=True)
class OpenLink:
    """What a link hook answers: a link that opens the document, and where it is in words; either may be ""."""
    url: str = ""
    where: str = ""


@dataclass(frozen=True)
class LinkHook:
    """What a plug-in adds to a result in a front end (the module doc)."""
    name: str
    link: Callable               # link(hit: LinkHit) -> OpenLink or None
    api: int = 1


_TYPES = {"status": StatusHook, "setup": SetupHook, "link": LinkHook}


def _problem(hook, origin):
    """Why `hook` can't be used, or None."""
    name = getattr(hook, "name", None)
    if not isinstance(name, str) or not NAME_RE.match(name):
        return "%s: a hook needs a lowercase name" % origin
    if getattr(hook, "api", None) not in API_VERSIONS:
        return "%s: hook %s wants api %r; this core speaks %s" % (origin, name, getattr(hook, "api", None),
                                                                ", ".join(map(str, API_VERSIONS)))
    if isinstance(hook, StatusHook):
        if not callable(hook.gather) or (hook.render is not None and not callable(hook.render)):
            return "%s: status hook %s needs a callable gather (and render, when it has one)" % (origin, name)
    elif isinstance(hook, LinkHook):
        if not callable(hook.link):
            return "%s: link hook %s needs a callable link" % (origin, name)
    elif (hook.before_load is not None and not callable(hook.before_load)) or \
            (hook.job is not None and not callable(hook.job)):
        return "%s: setup hook %s: before_load and job must be callable" % (origin, name)
    return None


def hooks_of(mod, kind, origin=""):
    """(the hooks of `kind` module `mod` declares, problems): its single and its list name (KINDS)."""
    one, many = KINDS[kind]
    found, problems = [], []
    if hasattr(mod, one):
        found.append(getattr(mod, one))
    v = getattr(mod, many, ())
    if isinstance(v, (list, tuple)):
        found.extend(v)
    else:
        problems.append("%s: %s must be a list" % (origin, many))
    out = []
    for h in found:
        if not isinstance(h, _TYPES[kind]):
            problems.append("%s: %r is not a %s" % (origin, type(h).__name__, _TYPES[kind].__name__))
            continue
        why = _problem(h, origin)
        if why:
            problems.append(why)
        else:
            out.append(h)
    return out, problems


def collect(kind, plugin_paths):
    """(the hooks of `kind` ("status", "setup" or "link") the modules in `plugin_paths` declare, in profile order
    and then by file name; the problems, as text). A module that fails to load, a malformed hook and a name
    declared twice are problems; the rest are kept."""
    if kind not in KINDS:
        raise ValueError("unknown hook kind %r" % kind)
    problems, hooks, names = [], [], {}
    if not plugin_paths:
        return hooks, problems
    from hayfind import registry
    try:
        mods = registry.load_plugin_modules(list(plugin_paths), on_error=lambda e: problems.append(str(e)))
    except (TypeError, ValueError) as e:
        return hooks, [str(e)]
    for mod, origin in mods:
        try:
            found, bad = hooks_of(mod, kind, origin)
        except Exception as e:                           # noqa: BLE001: a lazy attribute that fails to build
            problems.append("%s: its %s hooks can't be read: %s: %s" % (origin, kind, type(e).__name__, e))
            continue
        problems += bad
        for h in found:
            if h.name in names:
                problems.append("%s: refused %s hook %s: the name is taken by %s" % (origin, kind, h.name,
                                                                                     names[h.name]))
                continue
            names[h.name] = origin
            hooks.append(h)
    return hooks, problems
