"""_owner.py: the owner's own plug-ins and old launchd files, for the tests of what moved out of the package.

    from _owner import PRIVATE, PLUGINS, LEGACY, HAVE, needs_owner, use_owner_plugins, plugin, owner_profile, cases, value

The package's owner keeps what no one else uses (a purchase-rows reader, page routes, a page fetcher and skip rules, a
mailer, status and setup hooks, the old launchd jobs, the terminal launcher and the earlier installer) in a private
folder outside this tree: plugins/, a plug-in folder, and legacy/. The tests that checked those pieces while they were built in still
do, against the private folder the runner names in _HAYFIND_TEST_PRIVATE_DIR. Unset (any checkout but the owner's),
it is a path that never exists, and every test that needs it skips, as the tests that need the sweep list do
(_harness.SWEEP_DIR).

- use_owner_plugins(stand_in_fetcher=False): call before the package is imported. Points HAYFIND_PROFILE at a copy
  of the profile the runner gave (a bare one when none) with the owner's plug-in folder added to plugin_paths, so
  this file's process reads the owner's readers, routes and hooks. Without the private folder it changes nothing,
  unless stand_in_fetcher asks for the tests' own batch fetcher plug-in (fetcher_plugin/) in its place.
- fetcher(): the batch page fetcher those tests run, as the package loads it: the owner's (the owner_pages plug-in)
  with the private folder, else the tests' stand-in (fetcher_plugin/batch_fetcher.py), which keeps the same helper protocol
  and names its parts alike (PF_PYTHON, pf_script(), fetch_live(), BATCH, LABEL; its one call is fetch_batch()).
- plugin(stem): the owner's plug-in module of that file name, as the package loads it (registry.load_plugin_modules),
  so it is the module object the registry, fetch and notify use: a test that patches it patches what runs.
- owner_profile(d): a copy of the profile dict `d` with the owner's plug-in folder added to plugin_paths.
- deploy_sources(): {path in code/: source as written} from the owner's DEPLOY_FILES (read with ast, never run).
- install_sh(): the owner's earlier installer (legacy/install.sh) as it runs: in the libexec folder of a copy of
  this package, since it reads the package two folders up. One copy per
  process, under /tmp, removed at exit; the package itself is never written.
- value(name, default): one of the owner's values a test needs (what a private piece calls a thing, or a fixture),
  from the same file; `default` without the private folder.
- cases(name): the owner's own test methods for one test class, kept with the private pieces in tests/owner_cases.py of
  the private folder: the mixin class `name` there, or an empty mixin without that folder. A test class here lists it
  first among its bases, so the methods run under this file's class (and keep its test ids) where the private folder is,
  and the class holds nothing else of the owner's. They are the owner's because they name the pieces' own values (the
  launchd labels and paths, launcher, mailer, routes and shops). Without the private folder such a class holds no
  test at all, so nothing of the owner's shows as skipped: it is simply not there.
- The owner's folder without tests/owner_cases.py, or a file that lacks the class or value asked for, is a broken private
  folder, never a stranger's checkout: cases() then gives a mixin whose one test fails naming what is missing
  (test_owner_cases_are_here), and value() raises LookupError, so the tests of the private pieces can't vanish silently.

stdlib only; runs on /usr/bin/python3 3.9 and the venv.
"""
from __future__ import annotations

import ast
import atexit
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path

VAR = "_HAYFIND_TEST_PRIVATE_DIR"


def _private():
    v = os.environ.get(VAR)
    return Path(v) if v else Path("/nonexistent") / VAR


PRIVATE = _private()
PLUGINS = PRIVATE / "plugins"
LEGACY = PRIVATE / "legacy"
HAVE = PLUGINS.is_dir()
WHY = "the owner's private folder isn't here (%s)" % VAR
needs_owner = unittest.skipUnless(HAVE, WHY)


def owner_profile(d):
    """A copy of the profile dict `d` with the owner's plug-in folder added to plugin_paths."""
    out = json.loads(json.dumps(d))
    paths = out.get("plugin_paths") or []
    if isinstance(paths, str):
        paths = [paths]
    if str(PLUGINS) not in paths:
        paths = list(paths) + [str(PLUGINS)]
    out["plugin_paths"] = paths
    return out


FETCHER_PLUGINS = Path(__file__).resolve().parent / "fetcher_plugin"     # the tests' stand-in batch fetcher


def _with_folder(d, folder):
    out = json.loads(json.dumps(d))
    paths = out.get("plugin_paths") or []
    if isinstance(paths, str):
        paths = [paths]
    if str(folder) not in paths:
        paths = list(paths) + [str(folder)]
    out["plugin_paths"] = paths
    return out


def use_owner_plugins(stand_in_fetcher=False):
    """HAYFIND_PROFILE at a copy of the runner's profile with the owner's plug-in folder in plugin_paths (the
    module doc); without that folder, the tests' batch fetcher's when stand_in_fetcher asks for it. Returns the path
    written, or None when nothing changed."""
    if HAVE:
        folder = PLUGINS
    elif stand_in_fetcher:
        folder = FETCHER_PLUGINS
    else:
        return None
    given = os.environ.get("HAYFIND_PROFILE")
    base = json.loads(Path(given).read_text(encoding="utf-8")) if given else {"contract": "profile",
                                                                                "contract_version": 1}
    if given and _with_folder(base, folder) == base:
        return given                                     # it names the folder already
    d = os.path.realpath(tempfile.mkdtemp(prefix="hf-own-", dir="/tmp"))
    atexit.register(shutil.rmtree, d, True)
    path = os.path.join(d, "profile.json")
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(_with_folder(base, folder), f, ensure_ascii=False)
    os.environ["HAYFIND_PROFILE"] = path
    return path


def fetcher():
    """The batch page fetcher's module (the module doc): the owner's, or the tests' stand-in."""
    if HAVE:
        return plugin("owner_pages")
    from hayfind import registry
    for mod, origin in registry.load_plugin_modules([str(FETCHER_PLUGINS)]):
        if os.path.basename(origin) == "batch_fetcher.py":
            return mod
    raise LookupError("the tests' fetcher plug-in folder has no batch_fetcher.py")


def plugin(stem):
    """The owner's plug-in module `stem`.py, as the package loads it."""
    from hayfind import registry
    for mod, origin in registry.load_plugin_modules([str(PLUGINS)]):
        if os.path.basename(origin) == stem + ".py":
            return mod
    raise LookupError("the owner's plug-in folder has no %s.py" % stem)


def deploy_sources():
    """{path in code/: source as written} from every DEPLOY_FILES literal in the owner's plug-in folder."""
    out = {}
    for n in sorted(os.listdir(str(PLUGINS))):
        if not n.endswith(".py") or n.startswith(("_", "test_")):
            continue
        tree = ast.parse((PLUGINS / n).read_text(encoding="utf-8"))
        for node in tree.body:
            if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "DEPLOY_FILES"
                                                    for t in node.targets):
                out.update(ast.literal_eval(node.value))
    return out


CASES = PRIVATE / "tests" / "owner_cases.py"
_CASES = []


def _cases_module():
    if not _CASES:
        import importlib.util
        spec = importlib.util.spec_from_file_location("_hayfind_owner_cases", str(CASES))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        _CASES.append(mod)
    return _CASES[0]


def _broken(what):
    return "the owner's private folder is here (%s) but %s" % (PRIVATE, what)


def _failing_mixin(name, why):
    def test_owner_cases_are_here(self):
        self.fail(why)
    return type("MissingOwnerCases" + name, (), {"__doc__": why, "test_owner_cases_are_here": test_owner_cases_are_here})


def cases(name):
    """The owner's mixin `name` from the private tests/owner_cases.py; an empty mixin without that folder; a mixin with one
    failing test when that folder is here and the file or the class isn't (the module doc). That module is loaded
    once, by its path, as its own module; it may import this folder's test modules lazily."""
    if not HAVE:
        return type("NoOwnerCases" + name, (), {"__doc__": WHY})
    if not CASES.is_file():
        return _failing_mixin(name, _broken("%s is missing" % CASES))
    mixin = getattr(_cases_module(), name, None)
    if mixin is None:
        return _failing_mixin(name, _broken("%s has no class %s" % (CASES, name)))
    return mixin


def value(name, default=None):
    """A value of the owner's that a test needs, as the private tests/owner_cases.py names it (what the private pieces call
    something, or a private fixture), or `default` without the private folder. LookupError when that folder is here and the
    file or the value isn't."""
    if not HAVE:
        return default
    if not CASES.is_file():
        raise LookupError(_broken("%s is missing" % CASES))
    mod = _cases_module()
    if not hasattr(mod, name):
        raise LookupError(_broken("%s has no %s" % (CASES, name)))
    return getattr(mod, name)


_INSTALL = []


def install_sh():
    """The path of the owner's install.sh in a copy of the package (the module doc)."""
    if not _INSTALL:
        from _harness import PKG
        d = os.path.realpath(tempfile.mkdtemp(prefix="hf-own-pkg-", dir="/tmp"))
        atexit.register(shutil.rmtree, d, True)
        shutil.copytree(str(PKG), os.path.join(d, "hayfind"),
                        ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".DS_Store"))
        dst = os.path.join(d, "hayfind", "libexec", "install.sh")
        shutil.copy2(str(LEGACY / "install.sh"), dst)
        _INSTALL.append(dst)
    return _INSTALL[0]
