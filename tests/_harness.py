"""_harness.py: what every test file shares about where things are and what it may touch.

    from _harness import HERE, PKG, LIBEXEC, LEGACY, SWEEP_DIR, BENCH_DIR, legacy_file, require_temp_home, stub_module
    from _harness import FIRST_ROOT_VAR, TREE_VARS, ZONE_ATTR, temp_tree, first_root, patch_first_root, zone, zone_name, zoned

- Where the code is: PKG (the hayfind package), its libexec/ and readers/, legacy/ beside src/. The same
  names work in a work tree (src/hayfind, tests/) and in a deploy (code-<stamp>/hayfind, code-<stamp>/tests).
  SRC is put on sys.path when it isn't there yet, so a test file also runs by hand from tests/.
- WORK_TREE is True in a work tree (src/ beside tests/) and False in a deploy, which carries no src/, docs/ or
  legacy/. Checks of files only a work tree has skip in a deploy. legacy_file(name) finds a legacy/ script in
  both: deploy.sh copies legacy/*.sh to the code root.
- The two outside folders some tests compare against, from _HAYFIND_TEST_SWEEP_DIR (the guard's lists) and
  _HAYFIND_TEST_BENCH_DIR (the benchmark). Unset, each is a path that never exists, so the tests that need
  it skip (and the guard uses its vendored copy) as they do in a deploy.
- require_temp_home(): a state home outside the temp folders is refused before a test writes anything, and so is
  a HOME that is unset or resolves to the account's own home folder (its LaunchAgents, its hq launcher). It runs
  once on import (for a home the caller already set) and again in each test file after its own setup.
- The temp folders (TEMP_ROOTS, temp_roots()): the system's, tempfile.gettempdir()'s, and those the runner names in
  _HAYFIND_TEST_TEMP_ROOTS (os.pathsep-separated), so no folder of the account's own is spelled here. The import
  stops (SystemExit naming the variable) when the variable names a relative path, the root folder, the account's
  home or a folder above it, or a state folder no test may use; a tempfile folder like that isn't counted.
- stub_module(name, obj): a stand-in for a package module, in sys.modules and as the package's attribute,
  so both `importlib.import_module(name)` and `from package import leaf` find it. obj None: the module is
  missing for the duration.
- The folder variables: FIRST_ROOT_VAR (the files root's override, read from common.py with
  files_root_names(), with common's FIRST_ROOT_ATTR) and TREE_VARS;
  temp_tree(prefix) points them all into a fresh temp tree unless the runner (tools' run_suite.sh, or pytest's
  tests/conftest.py) set HAYFIND_HOME already; first_root() and patch_first_root(path) read and patch common's
  files root.
- zone() is the index's zone as the package holds it (common's ZONE_ATTR), zone_name() its IANA name, and zoned("2026-10-02T03:30:00")
  that local time with the zone's offset, so fixture times follow the test profile's zone instead of spelling one.

stdlib only; runs on /usr/bin/python3 3.9 and the venv.
"""
from __future__ import annotations

import contextlib
import importlib
import os
import pwd
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
WORK_TREE = (ROOT / "src" / "hayfind").is_dir()
SRC = ROOT / "src" if WORK_TREE else ROOT
PKG = SRC / "hayfind"
READERS = PKG / "readers"
LIBEXEC = PKG / "libexec"
LEGACY = ROOT / "legacy"
DOCS = ROOT / "docs"


def legacy_file(name):
    """legacy/<name> in a work tree; in a deploy, the copy deploy.sh puts at the code root."""
    p = LEGACY / name
    return p if p.exists() else ROOT / name


if not any(os.path.realpath(p or ".") == str(SRC) for p in sys.path):
    sys.path.insert(0, str(SRC))


def _outside_dir(var):
    v = os.environ.get(var)
    return Path(v) if v else Path("/nonexistent") / var


SWEEP_DIR = _outside_dir("_HAYFIND_TEST_SWEEP_DIR")
BENCH_DIR = _outside_dir("_HAYFIND_TEST_BENCH_DIR")

_ACCOUNT_HOME = pwd.getpwuid(os.getuid()).pw_dir
# The state folders no test may use: the package's default one, and those the runner names in
# _HAYFIND_TEST_LIVE_HOMES (os.pathsep-separated; the build's runner passes the state folder of the engine this
# package grew from, so its name is never spelled in the tree).
_NAMED_LIVE = tuple(p for p in os.environ.get("_HAYFIND_TEST_LIVE_HOMES", "").split(os.pathsep) if p)
LIVE_HOMES = _NAMED_LIVE + (os.path.join(_ACCOUNT_HOME, ".hayfind"),)
# The temp folders a test's state home must be in: the system's, tempfile's, and those the runner names in
# TEMP_ROOTS_VAR (os.pathsep-separated; the build's runner passes the folders its own work trees and runs sit in,
# so their names are never spelled in the tree).
SYSTEM_TEMP_ROOTS = ("/tmp", "/private/tmp", "/private/var/folders", "/var/folders")
TEMP_ROOTS_VAR = "_HAYFIND_TEST_TEMP_ROOTS"


def _within(path, folder):
    """True when `path` is `folder` or inside it (both resolved already)."""
    return path == folder or path.startswith(folder.rstrip(os.sep) + os.sep)


def unsafe_root(root, account_home=None, live_homes=None):
    """Why `root` can't count as a temp folder, or None: a relative path, the root folder, the account's home
    (pw_dir) or a folder above it, or a state folder no test may use (LIVE_HOMES), a folder inside one or above one."""
    if not os.path.isabs(root):
        return "a relative path"
    r = os.path.realpath(root)
    if r == os.sep or _within(os.path.realpath(account_home or _ACCOUNT_HOME), r):
        return "the root folder, the account's home or a folder above it"
    for h in (LIVE_HOMES if live_homes is None else live_homes):
        h = os.path.realpath(h)
        if _within(r, h) or _within(h, r):
            return "a state folder no test may use, a folder inside one or above one"
    return None


def temp_roots(env=None, tmpdir=None, account_home=None, live_homes=None):
    """The temp folders: SYSTEM_TEMP_ROOTS, tempfile.gettempdir() (or `tmpdir`) unless unsafe_root finds it isn't
    one, and every folder TEMP_ROOTS_VAR names in `env` (default os.environ). SystemExit naming the variable when
    unsafe_root refuses a folder it names."""
    env = os.environ if env is None else env
    roots = list(SYSTEM_TEMP_ROOTS)
    tmp = tempfile.gettempdir() if tmpdir is None else tmpdir
    if unsafe_root(tmp, account_home, live_homes) is None:
        roots.append(os.path.realpath(tmp))
    for raw in env.get(TEMP_ROOTS_VAR, "").split(os.pathsep):
        if raw:
            why = unsafe_root(raw, account_home, live_homes)
            if why:
                raise SystemExit("_harness refuses a folder %s names as a temp folder: %s" % (TEMP_ROOTS_VAR, why))
            roots.append(os.path.realpath(raw))
    return tuple(roots)


TEMP_ROOTS = temp_roots()


def is_temp(path, roots=None):
    """True when `path` is inside a temp folder (TEMP_ROOTS, or `roots`) and is no state folder of LIVE_HOMES."""
    p = os.path.realpath(str(path))
    if any(p == os.path.realpath(h) or p.startswith(os.path.realpath(h) + os.sep) for h in LIVE_HOMES):
        return False
    return any(p.startswith(os.path.realpath(r) + os.sep) for r in (TEMP_ROOTS if roots is None else roots))


def require_temp_home(who, variables=("HAYFIND_HOME",)):
    """SystemExit unless HOME is set and isn't the account's own home folder (pw_dir, from the password
    database), and every state-home variable that is set points into a temp folder."""
    home = os.environ.get("HOME")
    if not home or os.path.realpath(home) == os.path.realpath(_ACCOUNT_HOME):
        raise SystemExit("%s refuses to run with HOME %s: give HOME a temp folder (the account's own home holds "
                         "the real LaunchAgents and launcher)" % (who, "unset" if not home else "at the account's home"))
    for var in variables:
        v = os.environ.get(var)
        if v and not is_temp(v):
            raise SystemExit("%s refuses a state home outside the temp folders (%s)" % (who, var))


require_temp_home("_harness")


def files_root_names(common_py=None):
    """(variable, attribute) of the files root as the package names them: common.py binds the attribute to
    _env_path(<variable>, <the profile's first root>). Read with ast, so a rename in the package carries over."""
    import ast
    tree = ast.parse(Path(common_py or PKG / "common.py").read_text(encoding="utf-8"))
    for node in tree.body:
        v = getattr(node, "value", None)
        if (isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name)
                and isinstance(v, ast.Call) and getattr(v.func, "id", None) == "_env_path" and len(v.args) == 2
                and isinstance(v.args[0], ast.Constant) and "ROOT_PATHS" in ast.dump(v.args[1])):
            return v.args[0].value, node.targets[0].id
    raise LookupError("common.py binds no files root from _env_path(..., ROOT_PATHS...)")


FIRST_ROOT_VAR, FIRST_ROOT_ATTR = files_root_names()


def zone_attr(common_py=None):
    """common's attribute holding the index's zone: the first name common.set_zone declares global. Read with ast,
    so a rename in the package carries over (a test patches the zone through it)."""
    import ast
    tree = ast.parse(Path(common_py or PKG / "common.py").read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name == "set_zone":
            for sub in ast.walk(node):
                if isinstance(sub, ast.Global):
                    return sub.names[0]
    raise LookupError("common.py has no set_zone with a global zone")


ZONE_ATTR = zone_attr()
TREE_VARS = (("HAYFIND_HOME", "home"), (FIRST_ROOT_VAR, "root"), ("HAYFIND_PROJECTS", "projects"),
             ("HAYFIND_REM_DIR", "rem"), ("HAYFIND_GPU_DIR", "gpu"))
# The state folder of the engine this package grew from, as the runner names it; without it, a name nothing uses.
LEGACY_STATE = _NAMED_LIVE[0] if _NAMED_LIVE else os.path.join(_ACCOUNT_HOME, ".hayfind-no-older-engine")


def temp_tree(prefix):
    """Unless HAYFIND_HOME is set already (the runner's or pytest's scratch tree), point every folder variable
    into a fresh temp tree under /tmp, removed when the process exits. Returns the tree's path, or None."""
    if os.environ.get("HAYFIND_HOME"):
        return None
    import atexit
    import shutil
    import tempfile
    t = os.path.realpath(tempfile.mkdtemp(prefix=prefix, dir="/tmp"))
    atexit.register(shutil.rmtree, t, True)
    for var, sub in TREE_VARS:
        os.makedirs(os.path.join(t, sub), mode=0o700)
        os.environ[var] = os.path.join(t, sub)
    os.environ["HAYFIND_NOTES_DB"] = os.path.join(t, "notes", "NoteStore.sqlite")
    return t


def first_root():
    """common's files root (its first root), read when called, so a patch of it is seen."""
    from hayfind import common
    return getattr(common, FIRST_ROOT_ATTR)


def patch_first_root(value):
    """mock.patch.object of common's files root."""
    from unittest import mock
    from hayfind import common
    return mock.patch.object(common, FIRST_ROOT_ATTR, value)


def zone():
    """The index's zone as the package holds it, read when called (a bare date parses to midnight in it)."""
    from hayfind import common
    return common.parse_ts("2000-01-01").tzinfo


def zone_name():
    """The index's zone's IANA name."""
    return zone().key


def zoned(local):
    """An ISO time 'YYYY-MM-DDTHH:MM[:SS]' read in the index's zone (the profile's), with that zone's offset."""
    from datetime import datetime
    return datetime.fromisoformat(local).replace(tzinfo=zone()).isoformat()


_MISSING = object()


@contextlib.contextmanager
def stub_module(name, obj):
    parent, _, leaf = name.rpartition(".")
    pkg = importlib.import_module(parent) if parent else None
    old_mod = sys.modules.get(name, _MISSING)
    old_attr = pkg.__dict__.get(leaf, _MISSING) if pkg is not None else _MISSING
    sys.modules[name] = obj
    if pkg is not None:
        if obj is None:
            pkg.__dict__.pop(leaf, None)
        else:
            setattr(pkg, leaf, obj)
    try:
        yield obj
    finally:
        if old_mod is _MISSING:
            sys.modules.pop(name, None)
        else:
            sys.modules[name] = old_mod
        if pkg is not None:
            if old_attr is _MISSING:
                pkg.__dict__.pop(leaf, None)
            else:
                setattr(pkg, leaf, old_attr)
