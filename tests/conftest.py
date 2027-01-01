"""Shared pytest setup. The test files are also plain unittest modules, and scripts/run-tests.sh runs each one in a
process of its own (they configure the package at import, so two files never share a process); this file is what
pytest adds around them.

* **Scratch homes.** Before collection, HOME, the state home and every folder the package reads (the files root,
  the transcripts, the reminders and notes stores, the GPU lock folder) point into one short temporary folder for
  the whole process, ``/tmp/hf-*`` (a unix socket path caps at 104 bytes), removed at the end. The caches go there
  too (``XDG_CACHE_HOME``, ``HF_HOME``, ``HF_HUB_CACHE``), and the package's own switches are set as a test needs
  them: fake models, a dry notifier, no deploy on use, no launchd, the model hub offline, and a machine that is the
  same everywhere (64 GiB of memory, 40 GiB of it free: ``HAYFIND_FAKE_MEMSIZE_GB``, ``HAYFIND_FAKE_FREE_GB``),
  so a search on a small CI runner takes the same road as on a big Mac. A test of the real memory probes takes
  those two away itself. Every other ``HAYFIND_*`` or ``_HAYFIND_*`` variable (but ``HAYFIND_TEST_OVERLAY``,
  ``HAYFIND_RELEASE_STRICT``, ``HAYFIND_TEST_OLD_WHEEL``, ``HAYFIND_TEST_WHEEL_017``,
  ``HAYFIND_TEST_KEEP_HOME`` and ``_HAYFIND_TEST_SCANNER``,
  which choose how the run itself goes) and Hugging Face tokens are removed first. The values from before are kept
  in ``REAL_ENV`` and put back at the end.
* **The test profile.** ``HAYFIND_PROFILE`` names a profile made from ``fixtures/profile-legacy.template.json``
  (the settings the tests were written against: the tier, the models, every reader on) with its two folders filled
  in, plus an overlay of invented values for the rest: ``fixtures/profile-test-overlay.json``, or the file
  ``HAYFIND_TEST_OVERLAY`` names (a maintainer who keeps other values in a file of their own). The fixture names
  no zone; the overlay does, and a maintainer's file that names none gets the invented overlay's, so no run takes
  the machine's own zone. Written 0600 into the scratch folder. The external programs the collector runs and the
  overlay doesn't name (``TOOLS``: Betterleaks, pdftotext, pdfinfo; gitleaks in Betterleaks' place where that isn't
  there, or with ``_HAYFIND_TEST_SCANNER=gitleaks``) are found where the package itself would look (this process's
  PATH, then common.py's ``TOOL_DIRS``) and written into the profile by their absolute paths, so every child finds the
  same ones whatever its PATH. One that isn't found stays missing, and the collector then
  refuses to store text it can't scan: the report's header and its summary say which, and how to install it
  (CONTRIBUTING.md).
* **No network.** From ``pytest_configure`` on (so while the test files are imported, in ``setUpModule`` and
  ``setUpClass``, in every test and every teardown) an audit hook refuses socket connects, binds and sends outside
  loopback and unix sockets, and every DNS lookup except ``localhost`` (``NetworkBlocked``, an OSError), and the
  proxy variables point at a closed loopback port, so a child process that tries the internet fails fast. Only
  around an item marked ``network`` (its setup, call and teardown) are the hook and the caller's proxy variables
  back. Each refused attempt in a test is recorded: the ``network_attempts`` fixture lists them.
  ``scripts/run-tests.sh --offline`` adds ``sandbox-exec`` rules that deny the network to every child as well.
* **Two suites, one file a process.** A test file runs on one interpreter: ``test_s_*`` files (and any file whose
  module sets ``SUITE = "stdlib"``) on the standard library alone, Python 3.9 and later, as ``/usr/bin/python3``
  runs the collector; ``test_v_*`` files (and ``SUITE = "venv"``) need the store extra (numpy, sqlite-vec) on the
  newest Python. Each item gets the marker ``stdlib`` or ``venv``, and ``-m`` narrows a run to one suite before
  anything is imported: a file the expression leaves out is never collected. Since every ``test_s_*`` and
  ``test_v_*`` file sets the package up when it is imported, a session takes at most one of them (beside the
  repo-level files, ``test_hygiene``, ``test_workflows``, ``test_release`` and ``test_conftest``, which may share a
  process: ``scripts/release.sh`` runs the first three in one): a plain ``pytest`` or ``pytest -m stdlib`` over the
  folder stops with a usage error that names ``scripts/run-tests.sh``, which runs each file in a process of its own.

This file never imports hayfind, so it also works where the package can't be imported.
"""
from __future__ import annotations

import ast
import errno
import ipaddress
import itertools
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import pytest

TESTS = Path(__file__).resolve().parent
REPO = TESTS.parent
COMMON = REPO / "src" / "hayfind" / "common.py"
FIXTURE = TESTS / "fixtures" / "profile-legacy.template.json"
OVERLAY = TESTS / "fixtures" / "profile-test-overlay.json"
OVERLAY_VAR = "HAYFIND_TEST_OVERLAY"
REAL_ENV: Dict[str, str] = dict(os.environ)
RUNNER = "scripts/run-tests.sh"

PROXY_VARS = ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy")
NO_PROXY_VARS = ("NO_PROXY", "no_proxy")
DEAD_PROXY = ("127.0.0.1", 9)                 # the discard port; nothing listens there, so a connect is refused
DEAD_PROXY_URL = "http://%s:%d" % DEAD_PROXY
LOOPBACK_ONLY = "127.0.0.1,localhost,::1"
REMOVED_VARS = ("HF_TOKEN", "HUGGING_FACE_HUB_TOKEN", "HF_ENDPOINT", "HUGGINGFACE_HUB_CACHE", "HAYFIND_PROFILE")
REMOVED_PREFIXES = ("HAYFIND_", "_HAYFIND_")
KEPT_HAYFIND = ("HAYFIND_TEST_OVERLAY", "HAYFIND_RELEASE_STRICT",     # the caller's choices for the run itself
                "HAYFIND_TEST_OLD_WHEEL", "HAYFIND_TEST_WHEEL_017", "HAYFIND_TEST_KEEP_HOME",
                "_HAYFIND_TEST_SCANNER")
SUITES = ("stdlib", "venv")
SUITE_PREFIXES = ("test_s_", "test_v_")
MARKERS = (
    "stdlib: the standard-library suite (test_s_* files, or SUITE = \"stdlib\"), Python 3.9 and later",
    "venv: the venv suite (test_v_* files, or SUITE = \"venv\"), which needs the store extra",
    "network: may open sockets beyond loopback; every other test runs with the network blocked",
    "models: needs the real models; never run in CI",
)
# The programs the collector runs that a test can't stand in for everywhere, and where to get them.
TOOLS = ("betterleaks", "pdftotext", "pdfinfo")
SCANNER_VAR = "_HAYFIND_TEST_SCANNER"          # betterleaks or gitleaks: the one that looks for secrets in this run
BETTERLEAKS_VERSION = "2.0.3"                  # the tests pin the finding positions of these two versions
GITLEAKS_VERSION = "8.30.1"
SCANNERS = {"betterleaks": BETTERLEAKS_VERSION, "gitleaks": GITLEAKS_VERSION}
INSTALL_HINT = {"betterleaks": "betterleaks %s (its release archive; CONTRIBUTING.md)" % BETTERLEAKS_VERSION,
                "gitleaks": "gitleaks %s (its release archive; CONTRIBUTING.md)" % GITLEAKS_VERSION,
                "pdftotext": "poppler (brew install poppler)", "pdfinfo": "poppler (brew install poppler)"}


# --------------------------------------------------------------------------- the network guard
class NetworkBlocked(OSError):
    """Raised for a socket operation outside loopback in a test not marked ``network``."""


_GUARD: Dict[str, Any] = {"on": False, "attempts": []}
_ADDRESS_EVENTS = {"socket.connect": 1, "socket.bind": 1, "socket.sendto": 1, "socket.sendmsg": 1}
_LOOKUP_EVENTS = {"socket.getaddrinfo", "socket.gethostbyname", "socket.gethostbyname_ex",
                  "socket.gethostbyaddr", "socket.getnameinfo"}


def _loopback_host(host: Any) -> bool:
    if host is None:
        return True
    if isinstance(host, bytes):
        host = host.decode("ascii", "replace")
    if not isinstance(host, str):
        return False
    h = host.strip().lower()
    if h in ("localhost", ""):
        return True
    try:
        return ipaddress.ip_address(h.split("%", 1)[0]).is_loopback
    except ValueError:
        return False


def _allowed_address(address: Any) -> bool:
    if address is None or isinstance(address, (str, bytes, bytearray)):
        return True                                   # a unix socket's path, or a send on a connected socket
    if isinstance(address, tuple) and address:
        if len(address) > 1 and (str(address[0]), address[1]) == DEAD_PROXY:
            return False                              # going through the dead proxy is reaching for the internet
        return _loopback_host(address[0])
    return False


def _network_hook(event: str, args: Tuple[Any, ...]) -> None:
    if not _GUARD["on"] or not event.startswith("socket."):
        return
    if event in _ADDRESS_EVENTS:
        address = args[_ADDRESS_EVENTS[event]] if len(args) > 1 else None
        if _allowed_address(address):
            return
    elif event in _LOOKUP_EVENTS:
        if event == "socket.getnameinfo":
            target = args[0][0] if args and isinstance(args[0], tuple) and args[0] else None
        else:
            target = args[0] if args else None
        if _loopback_host(target):
            return
    else:
        return
    _GUARD["attempts"].append((event, repr(args)[:200]))
    raise NetworkBlocked(errno.ENETUNREACH, "network blocked in tests (%s); mark the test 'network' if it needs it"
                         % event)


sys.addaudithook(_network_hook)


def _set_env(values: Dict[str, Optional[str]]) -> None:
    for name, value in values.items():
        if value is None:
            os.environ.pop(name, None)
        else:
            os.environ[name] = value


def _blocked_env() -> Dict[str, Optional[str]]:
    out: Dict[str, Optional[str]] = {name: DEAD_PROXY_URL for name in PROXY_VARS}
    out.update({name: LOOPBACK_ONLY for name in NO_PROXY_VARS})
    return out


def _callers_env() -> Dict[str, Optional[str]]:
    return {name: REAL_ENV.get(name) for name in PROXY_VARS + NO_PROXY_VARS}


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_protocol(item: pytest.Item, nextitem: Optional[pytest.Item]):
    """Each item starts with no refused attempts; one marked network runs (setup, call, teardown) with the guard off
    and the caller's proxy variables, and the guard is back on after it."""
    _GUARD["attempts"] = []
    if item.get_closest_marker("network") is None:
        yield
        return
    saved = {name: os.environ.get(name) for name in PROXY_VARS + NO_PROXY_VARS}
    was_on = _GUARD["on"]
    _set_env(_callers_env())
    _GUARD["on"] = False
    try:
        yield
    finally:
        _GUARD["on"] = was_on
        _set_env(saved)


@pytest.fixture
def network_attempts() -> List[Tuple[str, str]]:
    """The socket operations refused so far in this test: (audit event, its arguments)."""
    return _GUARD["attempts"]


# --------------------------------------------------------------------------- scratch homes and the test profile
_SESSION: Dict[str, Any] = {}
# (variable, folder under the scratch root); the files root's variable is read from common.py (first_root_var)
TREE = (("HAYFIND_HOME", "home"), ("HAYFIND_PROJECTS", "projects"), ("HAYFIND_REM_DIR", "rem"),
        ("HAYFIND_GPU_DIR", "gpu"))
FLAGS = (("HAYFIND_FAKE_MODELS", "1"), ("HAYFIND_DRY_MAIL", "1"), ("HAYFIND_NO_AUTODEPLOY", "1"),
         ("HAYFIND_NO_LAUNCHD", "1"), ("HAYFIND_FAKE_MEMSIZE_GB", "64"), ("HAYFIND_FAKE_FREE_GB", "40"),
         ("HF_HUB_OFFLINE", "1"), ("TRANSFORMERS_OFFLINE", "1"), ("TOKENIZERS_PARALLELISM", "false"),
         ("PYTHONDONTWRITEBYTECODE", "1"), ("LANG", "en_US.UTF-8"), ("USER", "tester"), ("LOGNAME", "tester"))


def _common_tree() -> ast.Module:
    return ast.parse(COMMON.read_text(encoding="utf-8"))


def first_root_var() -> str:
    """The files root's variable as the package names it (tests/_harness.py's files_root_names, which can't be
    imported before HOME is set: it checks HOME on import)."""
    for node in _common_tree().body:
        v = getattr(node, "value", None)
        if (isinstance(node, ast.Assign) and isinstance(v, ast.Call) and getattr(v.func, "id", None) == "_env_path"
                and len(v.args) == 2 and isinstance(v.args[0], ast.Constant) and "ROOT_PATHS" in ast.dump(v.args[1])):
            return v.args[0].value
    raise LookupError("common.py binds no files root from _env_path(..., ROOT_PATHS...)")


def tool_dirs() -> Tuple[str, ...]:
    """common.py's TOOL_DIRS: the package-manager folders the package looks in after PATH."""
    for node in _common_tree().body:
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "TOOL_DIRS"
                                                for t in node.targets):
            return tuple(ast.literal_eval(node.value))
    raise LookupError("common.py has no TOOL_DIRS")


def find_tool(name: str, path: Optional[str] = None) -> Optional[str]:
    """Where the package would find `name` with no profile entry: the PATH given (this process's by default), then
    TOOL_DIRS; absolute folders only."""
    dirs: List[str] = []
    for d in (REAL_ENV.get("PATH", "") if path is None else path).split(os.pathsep) + list(tool_dirs()):
        if d.startswith("/") and d not in dirs:
            dirs.append(d)
    return shutil.which(name, path=os.pathsep.join(dirs)) if dirs else None


def _version(path: str) -> str:
    try:
        r = subprocess.run([path, "version"], capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.SubprocessError):
        return "?"
    return (r.stdout or r.stderr).strip().splitlines()[0] if (r.stdout or r.stderr).strip() else "?"


def _merge(dst: Dict[str, Any], src: Dict[str, Any]) -> None:
    for k, v in src.items():
        if isinstance(v, dict) and isinstance(dst.get(k), dict):
            _merge(dst[k], v)
        else:
            dst[k] = json.loads(json.dumps(v))


def make_profile(root: Path, projects: Path, overlay_path: Path) -> Dict[str, Any]:
    """The test profile: the fixture with its folders filled in, the overlay on top, and the invented overlay's
    zone when neither names one (the fixture never does)."""
    text = FIXTURE.read_text(encoding="utf-8")
    for k, v in (("{ROOT}", root), ("{PROJECTS}", projects)):
        text = text.replace(k, json.dumps(str(v))[1:-1])
    prof = json.loads(text)
    overlay = json.loads(Path(overlay_path).read_text(encoding="utf-8"))
    if not isinstance(overlay, dict):
        raise pytest.UsageError("%s isn't a JSON object" % overlay_path)
    _merge(prof, overlay)
    if not prof.get("timezone"):
        invented = json.loads(OVERLAY.read_text(encoding="utf-8")).get("timezone")
        if not isinstance(invented, str) or not invented:
            raise pytest.UsageError("neither %s nor %s names a timezone" % (overlay_path, OVERLAY))
        prof["timezone"] = invented
    return prof


def scanner_of(tools: Dict[str, Any], path: Optional[str] = None) -> str:
    """The program that looks for secrets in this run: the one SCANNER_VAR names, else the one the profile's `tools`
    name, else Betterleaks, or gitleaks where only that is there; the package picks in the same order."""
    named = REAL_ENV.get(SCANNER_VAR)
    if named:
        if named not in SCANNERS:
            raise pytest.UsageError("%s is betterleaks or gitleaks, not %r" % (SCANNER_VAR, named))
        return named
    for there in (tools.get, lambda n: find_tool(n, path)):
        for name in SCANNERS:
            if there(name):
                return name
    return TOOLS[0]


def fill_tools(prof: Dict[str, Any], path: Optional[str] = None) -> Dict[str, Optional[str]]:
    """Each of TOOLS (scanner_of's scanner for the first) the profile doesn't name, by its absolute path where
    find_tool finds it (written into `prof`, which then names no other scanner); returns {name: path or None} for
    all of them."""
    tools = prof.setdefault("tools", {})
    scanner = scanner_of(tools, path)
    for name in SCANNERS:
        if name != scanner:
            tools.pop(name, None)
    out: Dict[str, Optional[str]] = {}
    for name in (scanner,) + TOOLS[1:]:
        given = tools.get(name)
        if isinstance(given, str) and given:
            out[name] = given if os.path.isfile(given) else None
            continue
        found = find_tool(name, path)
        if found:
            tools[name] = found
        out[name] = found
    return out


def session_root() -> Path:
    """This process's scratch folder."""
    return Path(_SESSION["root"])


def pytest_configure(config: pytest.Config) -> None:
    for line in MARKERS:
        config.addinivalue_line("markers", line)
    if "root" in _SESSION:
        return
    # Before collection, so a test module's import-time setup sees the scratch values and the guard too.
    root = Path(os.path.realpath(tempfile.mkdtemp(prefix="hf-", dir="/tmp")))
    _SESSION["root"] = str(root)
    _SESSION["saved"] = dict(os.environ)
    overlay = Path(REAL_ENV.get(OVERLAY_VAR) or OVERLAY)
    for name in list(os.environ):
        if name in REMOVED_VARS or (name.startswith(REMOVED_PREFIXES) and name not in KEPT_HAYFIND):
            del os.environ[name]
    dirs = dict(TREE)
    dirs[first_root_var()] = "root"
    for var, sub in sorted(dirs.items()):
        (root / sub).mkdir(mode=0o700)
        os.environ[var] = str(root / sub)
    for sub in ("user-home", "notes", "cache"):
        (root / sub).mkdir(mode=0o700)
    os.environ["HOME"] = str(root / "user-home")
    os.environ["HAYFIND_NOTES_DB"] = str(root / "notes" / "NoteStore.sqlite")
    os.environ["XDG_CACHE_HOME"] = str(root / "cache")
    os.environ["HF_HOME"] = str(root / "cache" / "huggingface")
    os.environ["HF_HUB_CACHE"] = str(root / "cache" / "huggingface" / "hub")
    os.environ["PYTHONPYCACHEPREFIX"] = str(root / "cache" / "pyc")
    os.environ["PYTHONPATH"] = os.pathsep.join([str(REPO / "src"), str(TESTS)])     # children import as we do
    for var, val in FLAGS:
        os.environ[var] = val
    prof = make_profile(root / "root", root / "projects", overlay)
    _SESSION["tools"] = fill_tools(prof)
    path = root / "profile.json"
    fd = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(prof, f, ensure_ascii=False, indent=1)
    os.environ["HAYFIND_PROFILE"] = str(path)
    _set_env(_blocked_env())
    _GUARD["on"] = True


def pytest_unconfigure(config: pytest.Config) -> None:
    _GUARD["on"] = False
    root = _SESSION.pop("root", None)
    saved = _SESSION.pop("saved", None)
    if saved is not None:
        for name in list(os.environ):
            if name not in saved:
                del os.environ[name]
        os.environ.update(saved)
    if root:
        shutil.rmtree(root, ignore_errors=True)


def _missing_tools() -> List[str]:
    return [name for name, p in sorted((_SESSION.get("tools") or {}).items()) if not p]


def pytest_report_header(config: pytest.Config) -> List[str]:
    tools = _SESSION.get("tools") or {}
    parts = []
    for name, p in tools.items():
        if not p:
            parts.append("%s MISSING" % name)
        elif name in SCANNERS:
            v = _version(p)
            parts.append("%s %s (%s)%s" % (name, p, v, "" if v == SCANNERS[name] else
                                           ", the tests expect %s" % SCANNERS[name]))
        else:
            parts.append("%s %s" % (name, p))
    lines = ["hayfind tests: scratch home %s; %s" % (_SESSION.get("root", "?"), "; ".join(parts))]
    for name in _missing_tools():
        lines.append("hayfind tests: %s is missing: install %s, or the tests that collect text fail" %
                     (name, INSTALL_HINT[name]))
    return lines


def pytest_terminal_summary(terminalreporter: Any, exitstatus: int, config: pytest.Config) -> None:
    missing = _missing_tools()
    if missing and (terminalreporter.stats.get("failed") or terminalreporter.stats.get("error")):
        terminalreporter.write_line("hayfind tests: %s missing; install %s (CONTRIBUTING.md)" % (
            ", ".join(missing), "; ".join(sorted({INSTALL_HINT[m] for m in missing}))), red=True)


# --------------------------------------------------------------------------- the two suites, one file a process
def suite_of(path: Path) -> str:
    """'stdlib' or 'venv' for a test file: by its name, else by a module-level SUITE = "..." (read with ast)."""
    name = path.name
    if name.startswith("test_s_"):
        return "stdlib"
    if name.startswith("test_v_"):
        return "venv"
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
    except (OSError, SyntaxError):
        return ""
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "SUITE" for t in node.targets):
            try:
                value = ast.literal_eval(node.value)
            except ValueError:
                return ""
            return value if value in SUITES else ""
    return ""


def rules_out(markexpr: str, suite: str) -> bool:
    """True when the -m expression `markexpr` selects no item of a file in `suite`, whatever markers its items
    carry beside the suite's (every assignment of the expression's other names is tried); False when it may select
    one, or when the expression can't be read here (pytest then judges each item itself)."""
    text = (markexpr or "").strip()
    if not text:
        return False
    try:
        from _pytest.mark.expression import Expression
        expr = Expression.compile(text)
    except Exception:
        return False
    names = sorted(set(re.findall(r"[A-Za-z_][A-Za-z0-9_]*", text)) - {"and", "or", "not"} - set(SUITES))
    if len(names) > 10:
        return False
    for bits in itertools.product((False, True), repeat=len(names)):
        given = dict(zip(names, bits))
        given.update({s: s == suite for s in SUITES})

        def match(name: str, **kwargs: Any) -> bool:
            return given.get(name, False)
        try:
            if expr.evaluate(match):
                return False
        except Exception:
            return False
    return True


_FILES: Dict[str, Any] = {"suite_file": None, "refused": []}


def _is_test_file(path: Path) -> bool:
    return path.suffix == ".py" and path.name.startswith("test_")


def _in_a_folder_asked_for(config: pytest.Config, path: Path) -> bool:
    """True when `path` lies in a folder the command line (or testpaths) names: a file pytest will collect from
    its walk. pytest also asks about the other files of the folders above a file named on its own, which it then
    leaves alone."""
    base = Path(str(config.invocation_params.dir))
    real = os.path.realpath(str(path))
    for arg in config.args:
        a = str(arg).split("::", 1)[0]
        folder = os.path.realpath(a if os.path.isabs(a) else str(base / a))
        if os.path.isdir(folder) and (real + os.sep).startswith(folder.rstrip(os.sep) + os.sep):
            return True
    return False


def pytest_ignore_collect(collection_path: Path, config: pytest.Config) -> Optional[bool]:
    """Called for the files pytest finds walking a folder (never for a file named on the command line): a file
    the -m expression rules out is passed over unimported, and so is every test_s_/test_v_ file after the first
    the walk would collect (pytest_collection_modifyitems then stops the run)."""
    p = Path(str(collection_path))
    if not _is_test_file(p):
        return None
    suite = suite_of(p)
    if suite and rules_out(config.getoption("markexpr", default="") or "", suite):
        return True
    if p.name.startswith(SUITE_PREFIXES) and _in_a_folder_asked_for(config, p):
        first = _FILES["suite_file"]
        if first is None:
            _FILES["suite_file"] = str(p)
        elif first != str(p):
            if str(p) not in _FILES["refused"]:
                _FILES["refused"].append(str(p))
            return True
    return None


def _unittest_order(items: List[pytest.Item]) -> List[pytest.Item]:
    """The items of each file in the order unittest runs them (the order the per-merge gate runs them in): its
    TestCase classes by name, and each class's methods by name. pytest would take them as written, and a test
    that leans on an earlier one (a module imported, a folder made) must meet the same past either way."""
    first = {}
    for n, item in enumerate(items):
        first.setdefault(str(item.fspath), n)

    def key(pair):
        n, item = pair
        cls = getattr(item, "cls", None)
        if cls is None or not issubclass(cls, __import__("unittest").TestCase):
            return (first[str(item.fspath)], 1, "", "", n)
        return (first[str(item.fspath)], 0, cls.__name__, getattr(item, "originalname", None) or item.name, n)
    return [item for _n, item in sorted(enumerate(items), key=key)]


@pytest.hookimpl(tryfirst=True)
def pytest_collection_modifyitems(config: pytest.Config, items: List[pytest.Item]) -> None:
    suite_files = sorted({str(item.fspath) for item in items if Path(str(item.fspath)).name.startswith(SUITE_PREFIXES)}
                         | set(_FILES["refused"]))
    if len(suite_files) > 1:
        raise pytest.UsageError(
            "one test_s_/test_v_ file a process: this run found %d (%s). Each sets the package up when it is "
            "imported, so they can't share a process: run them with %s (each file in a process of its own, "
            "--suite stdlib or venv for one suite), or name one file." % (
                len(suite_files), ", ".join(Path(f).name for f in suite_files[:4])
                + (", ..." if len(suite_files) > 4 else ""), RUNNER))
    items[:] = _unittest_order(items)
    for item in items:
        suite = suite_of(Path(str(item.fspath)))
        if not suite:
            raise pytest.UsageError("%s belongs to no suite: name it test_s_* or test_v_*, or set SUITE = "
                                    "\"stdlib\" or \"venv\" at module level" % item.fspath)
        item.add_marker(getattr(pytest.mark, suite))
