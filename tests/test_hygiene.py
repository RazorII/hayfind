"""Repo hygiene, checked on the tree beside this file. Generic patterns only: names and terms that must never be
published are checked by a scanner outside this repository.

* **No home folder but a placeholder.** No file holds a ``/Users/<name>/`` path except the placeholders
  (``/Users/example/``, and ``/Users/me/`` in a docstring's example), and in a Markdown document also the account
  ``you`` (``DOC_PLACEHOLDER_HOMES``), where a page shows a path as hayfind prints it for the reader; code and tests
  never use that one: a real account's name never lands in the tree.
* **No other engine's state folder, no vault-style folder names.** No path names a dot-folder under a home with
  an engine's state in it (``~/.<name>/run``, ``/venv``, ``/index`` and the like) but the package's own
  (``~/.hayfind*``), the general ones every Mac or toolchain has (``~/.config``, ``~/.cache``, ``~/.local``,
  ``~/.cargo``), and the old state folder of the engine this package grew from (``_harness.LEGACY_STATE``), whose
  mentions leave with the old names. ``KNOWN_STATE_PATHS`` would count any left in the code and is empty: a command
  that reads another tool's files takes them as options, never from a folder it assumes. And no name carries the
  same emoji three times running.
* **No state, index or vector files.** Nothing the package makes at run time is committed: no SQLite database or
  its ``-wal``/``-shm``, no vector or model weight files (by name, and SQLite and numpy files by their first
  bytes), and no JSON or JSON lines shaped like a search log (a query with its results).
* **No real documents.** Fixtures are made at test time, never committed: no PDF, office, mail, image, audio or
  video file, by name or by its first bytes.
* **Processes start in known modules only.** The modules in ``src/`` that start a process (``subprocess``,
  ``pty``, ``multiprocessing``, ``webbrowser``, ``os.system``, ``os.popen``, ``os.exec*``, ``os.spawn*``,
  ``os.posix_spawn*``, ``os.fork*``) are exactly ``PROCESS_MODULES``, read statically with ``ast``. The aim is one
  such module; until the code gets there, a new module that starts processes fails here, and so does a listed one
  that stopped (shrink the list).
* **Every module imports anywhere, and touches no network doing it.** Each module in ``src/`` is imported in a
  fresh interpreter where a socket connect, bind or name lookup raises, and where the model libraries (torch,
  transformers, sentence-transformers, huggingface_hub, peft, einops) can't be imported at module level: they
  belong inside the function that uses them. A module that needs the store extra (numpy, sqlite-vec) at import is
  passed over on an interpreter without it, and must import where it is installed.
* **Telemetry and the model hub stay off.** Importing ``hayfind.models`` sets the hub offline and telemetry off
  (``TELEMETRY_OFF``) in its own process, and every environment the package hands a child that may load a model
  (the server, the venv commands, setup's hub runs) turns telemetry off.

Set HAYFIND_RELEASE_STRICT=1 (scripts/release.sh does) to fail instead of passing a module over.
Standard library only.
"""
from __future__ import annotations

import ast
import json
import os
import re
import subprocess
import sys
import unittest
from pathlib import Path

import _harness  # (refuses a real HOME before anything here imports the package)

SUITE = "stdlib"

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
PKG = SRC / "hayfind"
STRICT = os.environ.get("HAYFIND_RELEASE_STRICT") == "1"

PLACEHOLDER_HOMES = ("example", "me")
# A placeholder account a Markdown document may use, as in a settings block hayfind prints for the reader's own
# account; never in code or tests.
DOC_PLACEHOLDER_HOMES = ("you",)
SKIP_DIRS = {".git", "__pycache__", ".pytest_cache", "build", "dist", ".venv", "venv", "node_modules"}

STATE_NAMES = re.compile(r"(\.(db|sqlite|sqlite3|db3|npy|npz|safetensors|onnx|parquet|gguf|pt|bin|faiss|index)"
                         r"|-wal|-shm|\.mlmodelc|\.mlpackage)$", re.I)
DOC_NAMES = re.compile(r"\.(pdf|docx?|rtf|odt|pages|numbers|key|xlsx?|pptx?|eml|emlx|mbox|msg|vcf|ics|heic|jpe?g|"
                       r"png|gif|tiff?|webp|mp3|m4a|wav|aiff?|flac|mov|mp4|m4v|webarchive|zip|gz|tar|7z)$", re.I)
# The plugin's icon is the one image the tree carries: the README's title and the plugin directory show it. It is
# let through by its exact path, and only while it stays a plain PNG (test_the_icon_is_a_plain_png).
ICON = "claude-plugin/.claude-plugin/icon.png"
# Chunks that hold pixels and how to show them. Anything else (tEXt, iTXt and zTXt above all) could carry text.
ICON_CHUNKS = {b"IHDR", b"PLTE", b"IDAT", b"IEND", b"sRGB", b"gAMA", b"cHRM", b"pHYs", b"eXIf"}
MAGIC = ((b"SQLite format 3\x00", "a SQLite database"), (b"\x93NUMPY", "a numpy array"), (b"%PDF-", "a PDF"),
         (b"PK\x03\x04", "a zip archive (an office document?)"), (b"{\\rtf", "an RTF document"),
         (b"\xff\xd8\xff", "a JPEG"), (b"\x89PNG", "a PNG"), (b"GIF8", "a GIF"), (b"ID3", "an MP3"),
         (b"bplist00", "a binary plist"))
MAIL_HEAD = re.compile(rb"\A(?:(?:Received|Return-Path|Delivered-To|Message-ID|From|Date|Subject|To|"
                       rb"MIME-Version): [^\r\n]*\r?\n){3,}", re.I)
LOG_KEYS = {"query"}
LOG_RESULT_KEYS = {"results", "vec_top", "shown", "hits"}

PROCESS_IMPORTS = {"subprocess", "pty", "multiprocessing", "_multiprocessing", "_posixsubprocess", "webbrowser",
                   "concurrent.futures.process", "asyncio.subprocess"}
PROCESS_OS = re.compile(r"^(system|popen|exec\w*|spawn\w*|posix_spawn\w*|fork\w*)$")
# The modules that start processes today. The aim is one; the list only ever shrinks. (cmd_mcp_setup came with 0.1.7:
# each call of the setup server runs in a child, which is what keeps a call away from the server's own state.)
PROCESS_MODULES = {
    "hayfind.cli", "hayfind.client", "hayfind.cmd_admin", "hayfind.cmd_mcp_setup", "hayfind.common", "hayfind.derived",
    "hayfind.fetch", "hayfind.notify", "hayfind.scanner", "hayfind.scheduler", "hayfind.server", "hayfind.setup",
    "hayfind.tiers", "hayfind.readers.apple", "hayfind.readers.runner",
}
MODEL_LIBS = ("torch", "transformers", "sentence_transformers", "huggingface_hub", "peft", "einops", "mlx")
STORE_LIBS = ("numpy", "sqlite_vec")
TELEMETRY_OFF = {"HF_HUB_DISABLE_TELEMETRY": "1", "DO_NOT_TRACK": "1"}
IMPORT_TELEMETRY_OFF = dict(TELEMETRY_OFF, ORT_DISABLE_TELEMETRY="1")

# A dot-folder under a home (~/, $HOME/, a placeholder account's), with what an engine keeps in it below.
STATE_PATH = re.compile(r"(?:~|\$HOME|\$\{HOME\}|/Users/(?:%s))/(\.[A-Za-z0-9_][A-Za-z0-9_.-]*)/"
                        r"(?:run|state|logs?|staging|venv|code|index|stores|vec|bin|data|db|tmp|cache|snap|pages|a2)\b"
                        % "|".join(PLACEHOLDER_HOMES + DOC_PLACEHOLDER_HOMES))
# A dot-folder under a home named as a scratch or staging area, whatever is below it.
HOME_DOT = re.compile(r"(?:~|\$HOME|\$\{HOME\}|/Users/(?:%s))/(\.[A-Za-z0-9_][A-Za-z0-9_.-]*)"
                      % "|".join(PLACEHOLDER_HOMES + DOC_PLACEHOLDER_HOMES))
SCRATCH_NAME = re.compile(r"^\.(?:scratch|tmp|temp|staging|sandbox|work|runs?)(?:[-_.][A-Za-z0-9_.-]*)?$", re.I)
OWN_STATE_PREFIX = ".hayfind"
GENERAL_DOT_FOLDERS = {".config", ".cache", ".local", ".cargo"}
LEGACY_DOT_FOLDER = os.path.basename(_harness.LEGACY_STATE)
# Files whose code still names another engine's state folder, and how many times: none since calibrate-reword
# takes the benchmark's files as options. Kept as a table, so both directions of the check below still read it.
KNOWN_STATE_PATHS = {}


def _emoji_run():
    """A pattern for one emoji (a ZWJ sequence counts as one, a variation selector may follow) written three times
    running, with at most a space between. Built from code points, so this file holds no emoji itself."""
    one = "[%s-%s%s-%s%s-%s%s-%s]" % (chr(0x1F000), chr(0x1FAFF), chr(0x2600), chr(0x27BF), chr(0x2B00), chr(0x2BFF),
                                      chr(0x2300), chr(0x23FF))
    cluster = "(%s%s?(?:%s%s%s?)*)" % (one, chr(0xFE0F), chr(0x200D), one, chr(0xFE0F))
    return re.compile(cluster + "(?: ?\\1){2}")


EMOJI_RUN = _emoji_run()


def repo_files():
    """Every file a commit would carry: git's tracked and not-ignored files when this is a checkout, else every
    file under the tree but the folders a build or a run makes."""
    try:
        out = subprocess.run(["git", "-C", str(ROOT), "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
                             capture_output=True, timeout=60)
        if out.returncode == 0 and out.stdout:
            return sorted({ROOT / p.decode("utf-8", "surrogateescape") for p in out.stdout.split(b"\0") if p}
                          - {ROOT / ".git"})
    except (OSError, subprocess.SubprocessError):
        pass
    found = []
    for dp, dns, fns in os.walk(str(ROOT)):
        dns[:] = [d for d in dns if d not in SKIP_DIRS and not d.endswith(".egg-info")]
        found += [Path(dp) / f for f in fns if f != ".git"]
    return sorted(found)


def head(path, n=4096):
    try:
        with open(str(path), "rb") as f:
            return f.read(n)
    except OSError:
        return b""


def text_of(path):
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None


def state_paths(text):
    """The dot-folders of every engine-state path in a text that belongs to neither the package nor the system."""
    out = []
    for name in STATE_PATH.findall(text):
        if (name.startswith(OWN_STATE_PREFIX) or name in GENERAL_DOT_FOLDERS or name == LEGACY_DOT_FOLDER):
            continue
        out.append(name)
    return out + [name for name in HOME_DOT.findall(text) if SCRATCH_NAME.match(name) and name not in out]


def home_folders(text):
    """The account names of every /Users/<name>/ path in a text."""
    return set(re.findall(r"(?<![A-Za-z0-9_.-])/Users/([^/\s\"'`$<>{}()\[\],;:*|\\]+)", text))


def placeholder_homes(path):
    """The placeholder accounts a file may name: a Markdown document's one besides everyone's."""
    return set(PLACEHOLDER_HOMES) | (set(DOC_PLACEHOLDER_HOMES) if path.suffix == ".md" else set())


def looks_like_a_search_log(text):
    """True for JSON, or JSON lines, holding an object with a query and its results."""
    def objects():
        try:
            yield json.loads(text)
        except ValueError:
            for ln in text.splitlines():
                ln = ln.strip()
                if ln.startswith("{"):
                    try:
                        yield json.loads(ln)
                    except ValueError:
                        pass

    def walk(o):
        if isinstance(o, dict):
            if LOG_KEYS <= set(o) and LOG_RESULT_KEYS & set(o):
                return True
            return any(walk(v) for v in o.values())
        if isinstance(o, list):
            return any(walk(v) for v in o)
        return False
    return any(walk(o) for o in objects())


def package_modules():
    out = {}
    for p in sorted(PKG.rglob("*.py")):
        rel = p.relative_to(SRC).with_suffix("")
        parts = list(rel.parts)
        if parts[-1] == "__init__":
            parts = parts[:-1]
        out[".".join(parts)] = p
    return out


def starts_processes(path):
    """The ways a module's source starts a process (empty when none), read with ast."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found += ["import " + a.name for a in node.names
                      if a.name in PROCESS_IMPORTS or a.name.split(".")[0] in PROCESS_IMPORTS]
        elif isinstance(node, ast.ImportFrom) and node.module:
            if node.module in PROCESS_IMPORTS or node.module.split(".")[0] in PROCESS_IMPORTS:
                found.append("from " + node.module)
            elif node.module == "os":
                found += ["from os import " + a.name for a in node.names if PROCESS_OS.match(a.name)]
        elif isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id == "os" \
                and PROCESS_OS.match(node.attr):
            found.append("os." + node.attr)
    return found


IMPORT_PROBE = r"""
import importlib, importlib.abc, json, sys
name, model_libs = sys.argv[1], sys.argv[2].split(",")

def hook(event, args):
    if event in ("socket.connect", "socket.bind", "socket.getaddrinfo", "socket.gethostbyname",
                 "socket.gethostbyname_ex", "socket.gethostbyaddr", "socket.sendto", "socket.sendmsg"):
        raise OSError("network at import: %s" % event)
sys.addaudithook(hook)

class NoModels(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname.split(".")[0] in model_libs:
            raise ImportError("a model library at import: %s" % fullname)
        return None
sys.meta_path.insert(0, NoModels())
try:
    importlib.import_module(name)
except ImportError as e:
    print(json.dumps({"ok": False, "kind": "import", "missing": getattr(e, "name", None), "error": str(e)}))
except BaseException as e:
    print(json.dumps({"ok": False, "kind": type(e).__name__, "error": str(e)[:300]}))
else:
    print(json.dumps({"ok": True}))
"""


def import_in_a_child(name, extra_env=None):
    env = dict(os.environ)
    env["PYTHONPATH"] = str(SRC)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env.update(extra_env or {})
    r = subprocess.run([sys.executable, "-B", "-c", IMPORT_PROBE, name, ",".join(MODEL_LIBS)], env=env,
                       capture_output=True, text=True, timeout=120, cwd=str(ROOT))
    lines = [ln for ln in r.stdout.splitlines() if ln.startswith("{")]
    if not lines:
        return {"ok": False, "kind": "crash", "error": (r.stderr or "no output")[-400:]}
    return json.loads(lines[-1])


def store_extra_here():
    import importlib.util
    return all(importlib.util.find_spec(m) is not None for m in STORE_LIBS)


class TestTreeContents(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.files = [p for p in repo_files() if p.is_file() and not p.is_symlink()]

    def rel(self, p):
        return str(p.relative_to(ROOT))

    def test_the_tree_is_read(self):
        names = {self.rel(p) for p in self.files}
        self.assertIn("pyproject.toml", names)
        self.assertIn("tests/test_hygiene.py", names)

    def test_no_home_folder_but_a_placeholder(self):
        bad = {}
        for p in self.files:
            t = text_of(p)
            if t is None:
                continue
            names = home_folders(t) - placeholder_homes(p)
            if names:
                bad[self.rel(p)] = len(names)
        self.assertEqual(bad, {}, "home folders other than a placeholder (file: how many names)")

    def test_the_home_folder_rule_catches_what_it_is_for(self):
        users = "/" + "Users/"                       # written apart, so this file holds no such path itself
        self.assertEqual(home_folders('x = "%ssomeone/Documents"; y = "%sexample/a"' % (users, users)),
                         {"someone", "example"})
        self.assertEqual(home_folders("-Users-someone-x and C:/Users not a path"), set())
        text = '"command": "%syou/.local/bin/hayfind"' % users
        self.assertEqual(home_folders(text) - placeholder_homes(Path("docs/a-page.md")), set())
        self.assertEqual(home_folders(text) - placeholder_homes(Path("src/hayfind/a_module.py")), {"you"})
        self.assertEqual(home_folders(text) - placeholder_homes(Path("tests/test_a_file.py")), {"you"})

    def test_no_other_engines_state_folder(self):
        found = {}
        for p in self.files:
            t = text_of(p)
            if t is None:
                continue
            n = len(state_paths(t))
            if n:
                found[self.rel(p)] = n
        self.assertEqual({k: v for k, v in found.items() if v > KNOWN_STATE_PATHS.get(k, 0)}, {},
                         "another engine's state folder (file: how many)")
        self.assertEqual({k: v for k, v in KNOWN_STATE_PATHS.items() if found.get(k, 0) < v}, {},
                         "fewer than KNOWN_STATE_PATHS lists: lower it")

    def test_the_state_folder_rule_catches_what_it_is_for(self):
        h, users = "~" + "/", "/" + "Users/"         # written apart, so this file holds no such path itself
        self.assertEqual(state_paths("%s.tmp-work/notes/a %s.some-engine/venv/bin/python %s.cfg/state/x"
                                     % (h, h, "$" + "HOME/")), [".some-engine", ".cfg", ".tmp-work"])
        self.assertEqual(state_paths("{h}.hayfind/run/x {h}.hayfind-tests/venv {h}.config/hayfind {h}.local/bin/uv "
                                     "{h}{legacy}/run/gpu.lock {h}.ssh/id".format(h=h, legacy=LEGACY_DOT_FOLDER)), [])
        self.assertEqual(state_paths("%sexample/.tool/logs/x" % users), [".tool"])

    def test_no_name_carries_one_emoji_three_times(self):
        bad = []
        for p in self.files:
            t = text_of(p)
            if EMOJI_RUN.search(self.rel(p)) or (t is not None and EMOJI_RUN.search(t)):
                bad.append(self.rel(p))
        self.assertEqual(bad, [])

    def test_the_emoji_rule_catches_what_it_is_for(self):
        folder, scientist = chr(0x1F4C1), chr(0x1F469) + chr(0x200D) + chr(0x1F52C)
        sun = chr(0x2600) + chr(0xFE0F)
        for name in ("Notes %s %s %s" % ((folder,) * 3), "Lab" + scientist * 3, "Sky %s %s %s" % ((sun,) * 3)):
            self.assertTrue(EMOJI_RUN.search(name), name)
        for name in ("Notes %s" % folder, "Two %s %s" % (folder, folder), "%s %s %s" % (folder, sun, folder)):
            self.assertFalse(EMOJI_RUN.search(name), name)

    def test_no_state_index_or_vector_files(self):
        bad = []
        for p in self.files:
            if STATE_NAMES.search(p.name):
                bad.append(self.rel(p) + " (by name)")
                continue
            h = head(p, 16)
            for magic, what in MAGIC[:2]:
                if h.startswith(magic):
                    bad.append("%s (%s)" % (self.rel(p), what))
        self.assertEqual(bad, [])

    def test_no_search_log_shaped_data(self):
        bad = []
        for p in self.files:
            if p.suffix.lower() not in (".json", ".jsonl", ".ndjson", ".txt", ".log"):
                continue
            t = text_of(p)
            if t is not None and looks_like_a_search_log(t):
                bad.append(self.rel(p))
        self.assertEqual(bad, [])

    def test_the_search_log_rule_catches_what_it_is_for(self):
        self.assertTrue(looks_like_a_search_log('{"query": "q", "results": [1]}\n'))
        self.assertTrue(looks_like_a_search_log('{"a": 1}\n{"query": "q", "vec_top": []}\n'))
        self.assertFalse(looks_like_a_search_log('{"query": "q"}'))

    def test_no_real_documents(self):
        bad = []
        for p in self.files:
            if self.rel(p) == ICON:
                continue
            if DOC_NAMES.search(p.name):
                bad.append(self.rel(p) + " (by name)")
                continue
            h = head(p)
            for magic, what in MAGIC[2:]:
                if h.startswith(magic):
                    bad.append("%s (%s)" % (self.rel(p), what))
            if MAIL_HEAD.match(h):
                bad.append("%s (a mail message)" % self.rel(p))
        self.assertEqual(bad, [], "fixtures are made at test time, never committed")

    def test_the_icon_is_a_plain_png(self):
        data = (ROOT / ICON).read_bytes()
        self.assertTrue(data.startswith(b"\x89PNG\r\n\x1a\n"), ICON + " isn't a PNG")
        chunks, i = [], 8
        while i + 8 <= len(data):
            n = int.from_bytes(data[i:i + 4], "big")
            chunks.append((data[i + 4:i + 8], n))
            i += 12 + n
        self.assertEqual(i, len(data), ICON + " doesn't end where its last chunk does")
        self.assertEqual(chunks[-1][0], b"IEND")
        self.assertEqual(sorted({c for c, _ in chunks} - ICON_CHUNKS), [],
                         ICON + " carries chunks that could hold text")
        # Quick Look's eXIf holds the image's size alone (56 bytes); a longer one could hold more.
        self.assertTrue(all(n <= 128 for c, n in chunks if c == b"eXIf"), ICON + " has a long eXIf chunk")
        self.assertLess(len(data), 2 * 1024 * 1024)


class TestModules(unittest.TestCase):
    def test_processes_start_only_in_the_known_modules(self):
        found = {name: how for name, path in package_modules().items() for how in [starts_processes(path)] if how}
        self.assertEqual(sorted(set(found) - PROCESS_MODULES), [], "a new module starts processes")
        self.assertEqual(sorted(PROCESS_MODULES - set(found)), [], "a listed module no longer starts processes: "
                                                                   "take it off PROCESS_MODULES")

    def test_the_process_rule_catches_what_it_is_for(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "m.py"
            p.write_text("import os\nfrom concurrent.futures import process\nos.execv('x', [])\n"
                         "from os import posix_spawn\nimport subprocess as sp\n", encoding="utf-8")
            self.assertEqual(sorted(starts_processes(p)), sorted(["os.execv", "from os import posix_spawn",
                                                                  "import subprocess"]))

    def test_every_module_imports_with_no_network_and_no_model_library(self):
        store = store_extra_here()
        passed_over, bad = [], {}
        for name in sorted(package_modules()):
            with self.subTest(module=name):
                r = import_in_a_child(name)
                if r["ok"]:
                    continue
                if (r["kind"] == "import" and r.get("missing") in STORE_LIBS and not store and not STRICT):
                    passed_over.append(name)
                    continue
                bad[name] = r.get("error", r["kind"])
        self.assertEqual(bad, {})
        if passed_over:
            sys.stderr.write("test_hygiene: needs the store extra, not here: %s\n" % ", ".join(passed_over))

    def test_the_import_probe_refuses_a_model_library_and_the_network(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "uses_model.py").write_text("import torch\n", encoding="utf-8")
            (Path(d) / "uses_net.py").write_text("import socket\nsocket.getaddrinfo('example.com', 80)\n",
                                                 encoding="utf-8")
            env = {"PYTHONPATH": d}
            r = import_in_a_child("uses_model", env)
            self.assertFalse(r["ok"])
            self.assertIn("a model library at import", r["error"])
            r = import_in_a_child("uses_net", env)
            self.assertFalse(r["ok"])
            self.assertIn("network at import", r["error"])


class TestTelemetry(unittest.TestCase):
    def test_importing_the_models_module_turns_telemetry_off(self):
        keys = sorted(IMPORT_TELEMETRY_OFF)
        code = ("import os, json\nfor k in %r:\n    os.environ.pop(k, None)\nimport hayfind.models\n"
                "print(json.dumps({k: os.environ.get(k) for k in %r}))\n" % (keys, keys))
        env = dict(os.environ, PYTHONPATH=str(SRC), PYTHONDONTWRITEBYTECODE="1")
        r = subprocess.run([sys.executable, "-B", "-c", code], env=env, capture_output=True, text=True, timeout=120)
        self.assertEqual(r.returncode, 0, r.stderr[-400:])
        self.assertEqual(json.loads(r.stdout.strip().splitlines()[-1]), IMPORT_TELEMETRY_OFF)

    def test_importing_the_models_module_turns_the_hub_offline(self):
        code = ("import os, json\nfor k in ('HF_HUB_OFFLINE', 'TRANSFORMERS_OFFLINE'):\n    os.environ.pop(k, None)\n"
                "import hayfind.models\nprint(json.dumps({k: os.environ.get(k) for k in "
                "('HF_HUB_OFFLINE', 'TRANSFORMERS_OFFLINE')}))\n")
        env = dict(os.environ, PYTHONPATH=str(SRC), PYTHONDONTWRITEBYTECODE="1")
        r = subprocess.run([sys.executable, "-B", "-c", code], env=env, capture_output=True, text=True, timeout=120)
        self.assertEqual(r.returncode, 0, r.stderr[-400:])
        self.assertEqual(json.loads(r.stdout.strip().splitlines()[-1]),
                         {"HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1"})

    def test_the_server_children_run_offline_with_telemetry_off(self):
        from hayfind import client
        for k, v in dict(TELEMETRY_OFF, HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1",
                         ORT_DISABLE_TELEMETRY="1").items():
            self.assertEqual(client.OFFLINE_ENV.get(k), v, k)

    def test_setup_hub_runs_turn_telemetry_off(self):
        from hayfind import setup
        for online in (False, True):
            e = setup.hub_env({"HOME": os.environ["HOME"]}, online)
            for k, v in TELEMETRY_OFF.items():
                self.assertEqual(e.get(k), v, "%s (online=%s)" % (k, online))
            self.assertEqual(e.get("HF_HUB_OFFLINE") == "1", not online)

    def test_the_venv_commands_run_with_telemetry_off(self):
        tree = ast.parse((PKG / "cli.py").read_text(encoding="utf-8"))
        fn = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "exec_venv")
        keys = {}
        for node in ast.walk(fn):
            if isinstance(node, ast.Dict):
                for k, v in zip(node.keys, node.values):
                    if isinstance(k, ast.Constant) and isinstance(v, ast.Constant):
                        keys[k.value] = v.value
        for k, v in dict(TELEMETRY_OFF, HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1").items():
            self.assertEqual(keys.get(k), v, k)


if __name__ == "__main__":
    unittest.main()
