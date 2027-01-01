"""The release script and what a release ships beside the code.

* **scripts/release.sh**, run by its path in its own checkout, takes the version, the wheel and the notes file,
  and refuses to tag unless, cheapest check first: HEAD says the version everywhere it writes it (the package, the
  plugin and every install pin), the wheel is exactly HEAD's src/hayfind/ at that version with the dist-info
  hatchling writes from HEAD's pyproject.toml, the notes are there and hold no placeholder, the tree is clean on
  main, the benchmark history has this release and its chart and table are up to date, the tag will carry RazorII's name and noreply address, immutable releases are on, HEAD is GitHub's main
  (whose commits were checked where they were pushed) and ci-ok passed on it, the strict repo-level tests ran with
  nothing skipped, the maintainer's release scan passed the wheel and the notes, the real-model gate passed, voyage-4-nano gave the same Belebele vectors with this release's
  code as with the last release's on that gate's venv (Gate 2b, last), and the wheel and the notes are still the
  files checked. It pushes main and the tag in one ``--atomic`` push, creates the release as a draft with the notes
  file, uploads the wheel as its one asset, reads the draft back, publishes it with the approved title and notes,
  not as a pre-release, and checks it again; a rerun takes the release as it finds it. These are run here, in a
  scratch repository with stand-ins for the remote, GitHub's command line, pytest, the release scan, the real-model
  gate and the Belebele benchmark: nothing here reaches the network, a real remote or a real model.
* **The documents a stranger reads** are there (README, PRIVACY, SECURITY, CONTRIBUTING, SUPPORT, AGENTS.md,
  CLAUDE.md, LICENSE, the benchmark page and the other-apps page) and say what they must: how to install and upgrade
  (from PyPI by name with uv, or this release's wheel, the PATH step, then setup; never a checkout), the same uv
  lines and the same hosts wherever a document names one, the Full Disk Access choice, that nothing
  leaves the Mac, where to report a vulnerability, the README's one row of badges under its title, the MCP one
  leading to the section that introduces `hayfind mcp`, and CLAUDE.md only the import of AGENTS.md, which every
  coding agent reads. Under HAYFIND_RELEASE_STRICT=1 (release.sh sets it) a left-over TBD, TODO or [pending]
  marker or a review mark in them fails, and so does the other-apps page's "Tested on" line while it still holds a
  placeholder for a version, a build or a date (X.Y.Z, build N, macOS X.Y, YYYY-MM-DD); without it each is a skip.

Runs in the venv suite only: a release is made with the full development environment.
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

import _harness  # noqa: F401  (refuses a real HOME)

SUITE = "venv"

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "release.sh"
STRICT = os.environ.get("HAYFIND_RELEASE_STRICT") == "1"
PUBLISHER = "RazorII"
NOREPLY = "1577315+RazorII@users.noreply.github.com"
DOCS = ("README.md", "PRIVACY.md", "SECURITY.md", "CONTRIBUTING.md", "SUPPORT.md", "AGENTS.md", "CLAUDE.md", "LICENSE",
        "THIRD-PARTY.md", "docs/benchmarks.md", "docs/other-apps.md", "docs/usage.md", "docs/models.md",
        "docs/upgrading.md", "docs/planned.md")
# A marker that says a document isn't finished: a word, the benchmark page's placeholder for a measured value, or a
# review mark ("[to confirm in the acceptance run]", "[needs your OK]"), which is never part of an approved text.
UNFINISHED = ((re.compile(r"\bTBD\b"), "TBD"), (re.compile(r"\bTODO\b"), "TODO"), (re.compile(r"\bFIXME\b"), "FIXME"),
              (re.compile(r"\bXXX\b"), "XXX"), (re.compile(r"\[pending\]"), "[pending]"),
              (re.compile(r"\[(?:to confirm|needs [^\]\n]*?\bok)\b", re.I), "a review mark"))
# The other-apps page's stamp names the versions and the date its steps were tested on; the acceptance run fills it.
OTHER_APPS = "docs/other-apps.md"
STAMP_PLACEHOLDERS = ((re.compile(r"\bX\.Y\.Z\b"), "X.Y.Z"), (re.compile(r"\bbuild N\b"), "build N"),
                      (re.compile(r"\bmacOS X\.Y\b"), "macOS X.Y"), (re.compile(r"\bYYYY-MM-DD\b"), "YYYY-MM-DD"))
VERSION_LINE = re.compile(r'^__version__ = "(\d+\.\d+\.\d+)"$', re.M)
SLUG = "RazorII/hayfind"
REPO_URL = "https://github.com/" + SLUG


def real_git():
    found = shutil.which("git", path="/usr/bin:/bin:/usr/local/bin:/opt/homebrew/bin")
    if not found:
        raise unittest.SkipTest("no git here")
    return found


GIT_STUB = r"""#!/bin/bash
# git, as the release script meets it, with the remote played here: ls-remote, fetch and push never leave the
# machine; everything else is the real git. GitHub's main is the commit named in $STUB_DIR/remote-main (none while
# that file is missing). Every call is logged. STUB_PUSH_WRITES: a file the push appends a line to, as anything
# between the push and the release could change it.
log="$STUB_DIR/calls.log"
echo "git $*" >> "$log"
case "$1" in
  ls-remote)
    if [[ " $* " == *" --tags "* ]]; then
      grep -q "^git push" "$log" && exit 0
      exit 2
    fi
    [ -z "${STUB_REMOTE_RC:-}" ] || exit "$STUB_REMOTE_RC"
    [ -s "$STUB_DIR/remote-main" ] && exit 0
    exit 2 ;;
  fetch)
    [ -s "$STUB_DIR/remote-main" ] || { echo "the stand-in remote has no main" >&2; exit 1; }
    gitdir="$("$REAL_GIT" rev-parse --git-dir)" || exit 1
    printf '%s\t\tbranch main of the stand-in remote\n' "$(cat "$STUB_DIR/remote-main")" > "$gitdir/FETCH_HEAD"
    exit 0 ;;
  pull|remote)
    echo "the stand-in remote takes no $1" >&2
    exit 1 ;;
  push)
    [ -z "${STUB_PUSH_WRITES:-}" ] || printf 'changed after the push\n' >> "$STUB_PUSH_WRITES"
    exit "${STUB_PUSH_RC:-0}" ;;
esac
exec "$REAL_GIT" "$@"
"""

GH_STUB = r"""#!/bin/bash
# GitHub's command line, played by gh.py beside this.
exec "$REAL_PYTHON" -I -B "$(dirname "$0")/gh.py" "$@"
"""

GH_PY = r'''"""GitHub's command line as the release script meets it. The repository's one release (or none), with its draft,
immutable and pre-release flags, its title, its notes and its assets, is kept in $STUB_DIR/gh-state.json. Every
call is logged.

STUB_IMMUTABLE: the immutable-releases answer. STUB_CI: ci-ok's conclusion on any commit (success, failure,
in_progress, or missing). STUB_DIGEST: what an uploaded asset's digest is (sha256, null, or none for no field).
STUB_RELEASE_IMMUTABLE=0: a release published while immutable releases don't hold."""
import hashlib
import json
import os
import sys

D = os.environ["STUB_DIR"]
STATE = os.path.join(D, "gh-state.json")
args = sys.argv[1:]
with open(os.path.join(D, "calls.log"), "a", encoding="utf-8") as f:
    f.write("gh %s\n" % " ".join(args))


def load():
    if not os.path.exists(STATE):
        return None
    with open(STATE, encoding="utf-8") as f:
        return json.load(f)


def save(rel):
    with open(STATE, "w", encoding="utf-8") as f:
        json.dump(rel, f)


def answer(obj):
    print(json.dumps(obj))
    sys.exit(0)


def fail(msg, code=1, body=None):
    if body is not None:
        print(json.dumps(body))
    sys.stderr.write(msg + "\n")
    sys.exit(code)


def option(name):
    return args[args.index(name) + 1] if name in args else None


if args[:1] == ["api"]:
    path = args[1]
    if path.endswith("/immutable-releases"):
        print(os.environ.get("STUB_IMMUTABLE") or '{"enabled": true}')
        sys.exit(0)
    if "/check-runs" in path:
        sha = path.split("/commits/")[1].split("/")[0]
        ci = os.environ.get("STUB_CI", "success")
        runs = [{"id": 3, "name": "tests", "head_sha": sha, "status": "completed", "conclusion": "success"}]
        if ci != "missing":
            done = ci != "in_progress"
            runs.append({"id": 7, "name": "ci-ok", "head_sha": sha, "status": "completed" if done else "in_progress",
                         "conclusion": ci if done else None})
        answer({"total_count": len(runs), "check_runs": runs})
    rel = load()
    if "/releases/tags/" in path:
        if rel and rel["tag_name"] == path.rsplit("/", 1)[1] and not rel["draft"]:
            answer(rel)
        fail("gh: Not Found (HTTP 404)", body={"message": "Not Found", "status": "404"})
    if path.split("?")[0].endswith("/releases"):
        answer([rel] if rel else [])
if args[:2] == ["release", "create"]:
    notes = option("--notes-file")
    if "--draft" not in args or not notes or not os.path.isabs(notes):
        fail("the stand-in takes a draft with an absolute --notes-file", 4)
    with open(notes, encoding="utf-8") as f:
        body = f.read()
    save({"tag_name": args[2], "draft": True, "immutable": False, "name": option("--title"),
          "prerelease": "--prerelease" in args, "body": body, "assets": []})
    sys.exit(0)
if args[:2] == ["release", "upload"]:
    rel = load()
    path = args[3]
    if not os.path.isabs(path):
        fail("the stand-in takes an absolute path to upload", 4)
    if not rel or not rel["draft"]:
        fail("HTTP 422: a published immutable release takes no new asset")
    name = os.path.basename(path)
    if any(a["name"] == name for a in rel["assets"]):
        fail("HTTP 422: an asset named %s already exists" % name)
    with open(path, "rb") as f:
        data = f.read()
    asset = {"name": name, "size": len(data), "state": "uploaded", "content_type": "application/octet-stream"}
    digest = os.environ.get("STUB_DIGEST", "sha256")
    if digest == "sha256":
        asset["digest"] = "sha256:" + hashlib.sha256(data).hexdigest()
    elif digest == "null":
        asset["digest"] = None
    rel["assets"].append(asset)
    save(rel)
    sys.exit(0)
if args[:2] == ["release", "edit"]:
    rel = load()
    if not rel or rel["tag_name"] != args[2]:
        fail("HTTP 404: no release %s" % args[2])
    notes = option("--notes-file")
    if notes is not None:
        if not os.path.isabs(notes):
            fail("the stand-in takes an absolute --notes-file", 4)
        with open(notes, encoding="utf-8") as f:
            rel["body"] = f.read()
    if option("--title") is not None:
        rel["name"] = option("--title")
    if "--prerelease=false" in args:
        rel["prerelease"] = False
    elif "--prerelease" in args or "--prerelease=true" in args:
        rel["prerelease"] = True
    if "--draft=false" in args:
        rel["draft"] = False
        rel["immutable"] = os.environ.get("STUB_RELEASE_IMMUTABLE", "1") == "1"
    save(rel)
    sys.exit(0)
fail("unexpected gh call", 3)
'''

PY_STUB = r"""#!/bin/bash
# The release's Python: pytest is played here (its exit and its report); anything else is the real Python, and a
# call of the release script's helper or of scripts/bench_history.py is logged by its command.
log="$STUB_DIR/calls.log"
if [[ " $* " == *" -m pytest "* ]]; then
  echo "pytest strict=${HAYFIND_RELEASE_STRICT:-0} $*" >> "$log"
  prev=""
  for a in "$@"; do
    if [ "$prev" = --junitxml ]; then
      printf '<testsuites><testsuite tests="9" skipped="%s" failures="0" errors="0"/></testsuites>\n' \
        "${STUB_SKIPPED:-0}" > "$a"
    fi
    prev="$a"
  done
  exit "${STUB_PYTEST_RC:-0}"
fi
prev=""
for a in "$@"; do
  if [[ "$a" == */bench_history.py ]]; then
    echo "bench-history ${*##*/}" >> "$log"
    break
  fi
  if [[ "$prev" == */helper.py ]]; then
    echo "helper $a" >> "$log"
    break
  fi
  prev="$a"
done
exec "$REAL_PYTHON" "$@"
"""

# The maintainer's release scan as release.sh meets it: it logs its arguments and exits STUB_SCAN_RC.
SCAN_STUB = """#!/bin/bash
printf 'scan' >> "$STUB_DIR/calls.log"
printf ' [%s]' "$@" >> "$STUB_DIR/calls.log"
printf '\\n' >> "$STUB_DIR/calls.log"
[ "${STUB_SCAN_RC:-0}" = 0 ] || echo "a finding in the notes" >&2
exit "${STUB_SCAN_RC:-0}"
"""

MODELS_STUB = """#!/bin/bash
# The real-model gate. With --keep and --home it leaves a venv's Python in that home, as setup --venv does (none
# under STUB_NO_VENV=1), and writes where the home was to $STUB_DIR/gate-home.
echo "models-local $* PYTHON=${PYTHON:-}" >> "$STUB_DIR/calls.log"
home=""
keep=0
prev=""
for a in "$@"; do
  if [ "$prev" = --home ]; then home="$a"; fi
  if [ "$a" = --keep ]; then keep=1; fi
  prev="$a"
done
if [ -n "$home" ] && [ "$keep" = 1 ]; then
  echo "$home" > "$STUB_DIR/gate-home"
  if [ -z "${STUB_NO_VENV:-}" ]; then
    mkdir -p "$home/.hayfind/venv/bin"
    printf '#!/bin/sh\\n' > "$home/.hayfind/venv/bin/python"
    chmod +x "$home/.hayfind/venv/bin/python"
  fi
fi
exit "${STUB_MODELS_RC:-0}"
"""

BENCH_STUB = r'''"""The Belebele benchmark as Gate 2b meets it: each run is logged with the version its --hayfind-src says, and
writes a finished run on real models with voyage-4-nano's vector hashes into --out/result.json, for six made-up
languages xa to xf (Gate 2b never reads which they are). For the run labelled "this": STUB_BENCH_DIFFER (languages,
comma-separated) gives those languages other passage hashes, STUB_BENCH_TAG another embedder_tag, STUB_BENCH_CLASS
another embedder_class, STUB_BENCH_DATA other data files, STUB_BENCH_FAKE=1 fake models. STUB_BENCH_RC: every
run's exit, with no result."""
import json
import os
import re
import sys

args = sys.argv[1:]
D = os.environ["STUB_DIR"]


def option(name):
    return args[args.index(name) + 1] if name in args else None


try:
    with open(os.path.join(option("--hayfind-src"), "hayfind", "__init__.py"), encoding="utf-8") as f:
        code = re.search(r'__version__ = "([^"]*)"', f.read()).group(1)
except (OSError, TypeError, AttributeError):
    code = "none"
with open(os.path.join(D, "calls.log"), "a", encoding="utf-8") as f:
    f.write("bench %s code=%s\n" % (" ".join(args), code))
if os.environ.get("STUB_BENCH_RC"):
    sys.exit(int(os.environ["STUB_BENCH_RC"]))
this = option("--label") == "this"


def given(name, default):
    return os.environ.get(name) or default if this else default


langs = ("xa", "xb", "xc", "xd", "xe", "xf")
differ = given("STUB_BENCH_DIFFER", "").split(",")
result = {
    "contract": "hayfind-bench-belebele", "version": 2, "run": option("--label"),
    "fake_models": given("STUB_BENCH_FAKE", "") == "1",
    "dataset": {"repo": "facebook/belebele", "hashes_match": "match", "questions": 900, "passages": 488,
                "files": {x: given("STUB_BENCH_DATA", "f") + x for x in langs}, "questions_sha256": "q" * 64},
    "models": {"tier": option("--tier"), "embedder": option("--embedder"),
               "embedder_tag": given("STUB_BENCH_TAG", "voyage-4-nano@8b253594"), "dtype": "float16", "dim": 2048,
               "embedder_class": given("STUB_BENCH_CLASS",
                                       "hayfind.voyage_model.model_class.<locals>.Qwen3BidirectionalModel")},
    "vectors_sha256": {x: {"passages": ("b" if x in differ else "a") * 64, "questions": "c" * 64} for x in langs}}
os.makedirs(option("--out"))
with open(os.path.join(option("--out"), "result.json"), "w", encoding="utf-8") as f:
    json.dump(result, f)
'''

README_TEXT = """# hayfind

Install:

    uv tool install --python 3.14 {wheel}

The source is at https://github.com/RazorII/hayfind, and its security policy at
https://github.com/RazorII/hayfind/security/advisories/new.
"""
PLUGIN_README_TEXT = """# hayfind for Claude

    uv tool install --python 3.14 {archive}
"""
SKILL_TEXT = """---
name: hayfind
description: Search the Mac.
---
This skill needs **hayfind {v} or newer**.

This plugin doesn't install hayfind: when it's missing, point to https://github.com/RazorII/hayfind#install and stop.
"""
# The stand-in project, spelled unlike its METADATA (a name and extra in another case, spaces around ==,
# Requires-Python in the other order, markers in double quotes), so a wheel passes only when the check compares
# what hatchling makes of it, not the spelling.
PYPROJECT_TEXT = """[project]
name = "hayfind"
dynamic = ["version"]
requires-python = ">=3.9,<3.15"
license = "MIT"
license-files = ["LICENSE"]
dependencies = ['tomli>=1.1; python_version < "3.11"']

[project.optional-dependencies]
store = ["numpy==2.4.6", "sqlite-vec==0.1.9"]
models = [
  "numpy==2.4.6",
  "Sentence_Transformers[Image] == 6.1.0",
  'einops==0.8.2; python_version >= "3.11"',
]
test = ["pytest==8.4.2"]

[project.scripts]
hayfind = "hayfind.cli:main"

[tool.hatch.version]
path = "src/hayfind/__init__.py"
"""
LICENSE_TEXT = "MIT License\n\nCopyright (c) 2026 %s\n" % PUBLISHER
# What hatchling 1.33.0 writes for it (hatchling/metadata/spec.py, construct_metadata_file_2_5): normalised and
# sorted requirements in single quotes, and an extra's requirement with a marker of its own as
# `<req>; (<marker>) and extra == '<extra>'`.
METADATA_TEXT = """Metadata-Version: 2.5
Name: hayfind
Version: %s
License-Expression: MIT
License-File: LICENSE
Requires-Python: <3.15,>=3.9
Requires-Dist: tomli>=1.1; python_version < '3.11'
Provides-Extra: models
Requires-Dist: einops==0.8.2; (python_version >= '3.11') and extra == 'models'
Requires-Dist: numpy==2.4.6; extra == 'models'
Requires-Dist: sentence-transformers[image]==6.1.0; extra == 'models'
Provides-Extra: store
Requires-Dist: numpy==2.4.6; extra == 'store'
Requires-Dist: sqlite-vec==0.1.9; extra == 'store'
Provides-Extra: test
Requires-Dist: pytest==8.4.2; extra == 'test'

hayfind
"""
WHEEL_TEXT = "Wheel-Version: 1.0\nGenerator: hatchling 1.33.0\nRoot-Is-Purelib: true\nTag: py3-none-any\n"
ENTRY_POINTS_TEXT = "[console_scripts]\nhayfind = hayfind.cli:main\n"


def wheel_url(v):
    return "%s/releases/download/v%s/hayfind-%s-py3-none-any.whl" % (REPO_URL, v, v)


def archive_url(v):
    return "%s/archive/refs/tags/v%s.tar.gz" % (REPO_URL, v)


def write_exec(p, text):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")
    p.chmod(0o755)


def tree_files(top):
    """{path under top: (bytes, executable)} for the files on disk under top."""
    files = {}
    for p in sorted(Path(top).rglob("*")):
        if p.is_file():
            files[p.relative_to(top).as_posix()] = (p.read_bytes(), bool(p.stat().st_mode & stat.S_IXUSR))
    return files


def write_wheel(path, version, files, metadata=None, extra=(), dist=None):
    """A wheel holding files ({path under hayfind/: (bytes, executable)}) and the dist-info hatchling writes for
    the stand-in project at version (METADATA, WHEEL, entry_points.txt, licenses/LICENSE, RECORD), its METADATA
    text replaced by metadata when given; dist replaces (bytes) or leaves out (None) dist-info files by their name
    inside it; then the extra (name, bytes) entries."""
    path.parent.mkdir(parents=True, exist_ok=True)
    di = "hayfind-%s.dist-info/" % version
    meta = metadata if metadata is not None else METADATA_TEXT % version
    own = {"METADATA": meta.encode("utf-8"), "WHEEL": WHEEL_TEXT.encode("utf-8"),
           "entry_points.txt": ENTRY_POINTS_TEXT.encode("utf-8"), "licenses/LICENSE": LICENSE_TEXT.encode("utf-8"),
           "RECORD": b""}
    own.update(dist or {})
    with zipfile.ZipFile(str(path), "w", zipfile.ZIP_DEFLATED) as z:
        def put(name, data, mode=0o100644):
            zi = zipfile.ZipInfo(name, date_time=(2020, 2, 2, 0, 0, 0))
            zi.create_system = 3
            zi.external_attr = mode << 16
            zi.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(zi, data)
        for rel, (data, exe) in sorted(files.items()):
            put("hayfind/" + rel, data, 0o100755 if exe else 0o100644)
        for name, data in own.items():
            if data is not None:
                put(di + name, data)
        for name, data in extra:
            put(name, data)
    return path


# The shared bench_conditions.py as the release script meets it: a file it compares byte for byte, never runs.
CONDITIONS_TEXT = '"""bench_conditions.py, as shared."""\nVERSION = "0.1.4"\n'


HISTORY_PAGE = "# Benchmarks\n\n<!-- bench-history:start -->\n<!-- bench-history:end -->\n"


class Repo(object):
    """A scratch repository holding the release script, a package at `version` with its plugin and install pins,
    stand-ins on PATH, GitHub's main at HEAD, a wheel built from HEAD and approved notes. The last release, v<prev>,
    is tagged on the commit before HEAD, where the package says `prev`; Gate 2b's data folder is in the scratch
    folder."""

    def __init__(self, version="1.2.3", models=True, prev="1.2.2", bench=True):
        self.version = version
        self.base = Path(os.path.realpath(tempfile.mkdtemp(prefix="hf-rel-", dir="/tmp")))
        self.repo = self.base / "repo"
        self.stubs = self.base / "stubs"
        self.git = real_git()
        write_exec(self.repo / "scripts" / "release.sh", SCRIPT.read_text(encoding="utf-8"))
        if models:
            write_exec(self.repo / "scripts" / "models-local.sh", MODELS_STUB)
        if bench:
            (self.repo / "scripts" / "bench_belebele.py").write_text(BENCH_STUB, encoding="utf-8")
        (self.base / "belebele").mkdir()
        (self.base / "bench_conditions.py").write_text(CONDITIONS_TEXT, encoding="utf-8")   # the shared copy
        (self.repo / "scripts" / "bench_conditions.py").write_text(CONDITIONS_TEXT, encoding="utf-8")
        shutil.copyfile(str(ROOT / "scripts" / "bench_history.py"), str(self.repo / "scripts" / "bench_history.py"))
        (self.repo / "docs" / "benchmarks").mkdir(parents=True)
        (self.repo / "docs" / "benchmarks.md").write_text(HISTORY_PAGE, encoding="utf-8")
        self.write_history(version)
        pkg = self.repo / "src" / "hayfind"
        pkg.mkdir(parents=True)
        (pkg / "__init__.py").write_text('"""x"""\n__version__ = "%s"\n' % version)
        (pkg / "core.py").write_text("ANSWER = 42\n")
        (pkg / "data.json").write_text('{"a": 1}\n')
        write_exec(pkg / "libexec" / "run", "#!/bin/sh\necho run\n")
        (self.repo / "tests").mkdir()
        (self.repo / "tests" / "test_release.py").write_text("# played by the pytest stand-in\n")
        (self.repo / "pyproject.toml").write_text(PYPROJECT_TEXT)
        (self.repo / "LICENSE").write_text(LICENSE_TEXT)
        self.wheel = write_wheel(self.base / "dist" / ("hayfind-%s-py3-none-any.whl" % version), version,
                                 tree_files(pkg))
        self.write_pins(version)
        write_exec(self.stubs / "git", GIT_STUB)
        write_exec(self.stubs / "gh", GH_STUB)
        (self.stubs / "gh.py").write_text(GH_PY, encoding="utf-8")
        write_exec(self.stubs / "python", PY_STUB)
        write_exec(self.stubs / "release-scan", SCAN_STUB)
        (self.base / "home").mkdir()
        self.g("init", "-q", "-b", "main")
        self.g("config", "user.name", PUBLISHER)
        self.g("config", "user.email", NOREPLY)
        if prev:
            self.tag_release(prev, "the last release")
        self.g("add", "-A")
        self.g("commit", "-q", "-m", "first")
        self.pushed()
        self.tags_made = self.g("tag", "-l")
        if tree_files(pkg) != self.head_files():
            raise AssertionError("the wheel wasn't built from what HEAD holds")
        self.notes = self.base / "notes.md"
        self.notes.write_text("hayfind %s\n\nThe first release: search the Mac from Claude.\n" % version)

    def write_history(self, *versions, **kw):
        """The releases' benchmark history with an entry for each version, and unless draw=False its chart and
        table, uncommitted."""
        data = {"schema": 1, "tool": "hayfind",
                "entries": [{"version": v, "date": "2026-12-01", "no_run": "a stand-in"} for v in versions]}
        (self.repo / "docs" / "benchmarks" / "history.json").write_text(json.dumps(data), encoding="utf-8")
        if kw.get("draw", True):
            subprocess.run([sys.executable, "-I", "-B", str(self.repo / "scripts" / "bench_history.py"), "render",
                            "--root", str(self.repo)], check=True, capture_output=True, timeout=60)

    def write_pins(self, v, readme=None, plugin_readme=None, skill=None, plugin_version=None, entry=None):
        urls = {"v": v, "wheel": wheel_url(v), "archive": archive_url(v)}
        (self.repo / "README.md").write_text((README_TEXT if readme is None else readme).format(**urls))
        plugin = self.repo / "claude-plugin"
        (plugin / ".claude-plugin").mkdir(parents=True, exist_ok=True)
        (plugin / ".claude-plugin" / "plugin.json").write_text(
            json.dumps({"name": "hayfind", "version": plugin_version or v}, indent=2) + "\n")
        (self.repo / "server.json").write_text(json.dumps(
            {"version": v, "packages": [{"version": v}]} if entry is None else entry) + "\n")
        (plugin / "README.md").write_text((PLUGIN_README_TEXT if plugin_readme is None else plugin_readme).format(**urls))
        (plugin / "skills" / "hayfind").mkdir(parents=True, exist_ok=True)
        (plugin / "skills" / "hayfind" / "SKILL.md").write_text((SKILL_TEXT if skill is None else skill).format(**urls))

    def tag_release(self, v, message, tag=None):
        """A commit where the package says version v, tagged v<v> (or `tag`) as a release is; the package is put
        back to this repository's version after it, uncommitted."""
        init = self.repo / "src" / "hayfind" / "__init__.py"
        init.write_text('"""x"""\n__version__ = "%s"\n' % v)
        self.g("add", "-A")
        self.g("commit", "-q", "-m", message)
        self.g("tag", "-a", tag or "v" + v, "-m", "hayfind " + v)
        init.write_text('"""x"""\n__version__ = "%s"\n' % self.version)

    def env(self, **kw):
        e = {"PATH": "%s:/usr/bin:/bin" % self.stubs, "HOME": str(self.base / "home"), "LANG": "en_US.UTF-8",
             "GIT_CONFIG_NOSYSTEM": "1", "STUB_DIR": str(self.base), "REAL_GIT": self.git,
             "REAL_PYTHON": sys.executable, "PYTHON": str(self.stubs / "python"), "TMPDIR": str(self.base),
             "HAYFIND_RELEASE_BELEBELE_DIR": str(self.base / "belebele"),
             "HAYFIND_RELEASE_BENCH_CONDITIONS": str(self.base / "bench_conditions.py"),
             "RELEASE_SCAN": "release-scan"}
        e.update({k: str(v) for k, v in kw.items()})
        return e

    def g(self, *args):
        r = subprocess.run([self.git, "-C", str(self.repo)] + list(args), capture_output=True, text=True,
                           env=self.env(), timeout=60)
        if r.returncode != 0:
            raise AssertionError("git %s: %s" % (" ".join(args), r.stderr))
        return r.stdout.strip()

    def pushed(self):
        """GitHub's main is HEAD now."""
        (self.base / "remote-main").write_text(self.g("rev-parse", "HEAD") + "\n")

    def commit(self, message="more", pushed=True):
        self.g("add", "-A")
        self.g("commit", "-q", "-m", message)
        if pushed:
            self.pushed()

    def head_files(self):
        """{path under src/hayfind/: (bytes, executable)} as HEAD has them."""
        out = subprocess.run([self.git, "-C", str(self.repo), "ls-tree", "-r", "-z", "HEAD", "--", "src/hayfind/"],
                             capture_output=True, env=self.env(), timeout=60, check=True).stdout
        files = {}
        for rec in out.split(b"\0"):
            if not rec:
                continue
            meta, name = rec.split(b"\t", 1)
            mode, _, obj = meta.decode().split(" ")
            data = subprocess.run([self.git, "-C", str(self.repo), "cat-file", "blob", obj], capture_output=True,
                                  env=self.env(), timeout=60, check=True).stdout
            files[name.decode()[len("src/hayfind/"):]] = (data, mode == "100755")
        return files

    def asset(self, **change):
        data = self.wheel.read_bytes()
        a = {"name": self.wheel.name, "size": len(data), "state": "uploaded",
             "digest": "sha256:" + hashlib.sha256(data).hexdigest()}
        a.update(change)
        return a

    def seed(self, draft, assets, immutable=None, **change):
        """GitHub holds this release of v<version> already: with the approved title and notes, not a
        pre-release, unless change says otherwise."""
        rel = {"tag_name": "v" + self.version, "draft": draft, "assets": assets,
               "immutable": (not draft) if immutable is None else immutable, "name": "hayfind " + self.version,
               "prerelease": False, "body": self.notes.read_text()}
        rel.update(change)
        (self.base / "gh-state.json").write_text(json.dumps(rel))

    def state(self):
        p = self.base / "gh-state.json"
        return json.loads(p.read_text()) if p.exists() else None

    def run(self, args, cwd=None, **env):
        return subprocess.run(["/bin/bash"] + [str(a) for a in args], cwd=str(cwd or self.repo), capture_output=True,
                              text=True, env=self.env(**env), timeout=120)

    def release(self, version="1.2.3", wheel=None, notes=None, **env):
        return self.run(["scripts/release.sh", version, "--wheel", wheel or self.wheel,
                         "--notes-file", notes or self.notes], **env)

    def gate_home(self):
        """The test home the last run gave the real-model gate."""
        return (self.base / "gate-home").read_text(encoding="utf-8").strip()

    def calls(self):
        p = self.base / "calls.log"
        return p.read_text(encoding="utf-8").splitlines() if p.exists() else []

    def forget_calls(self):
        p = self.base / "calls.log"
        if p.exists():
            p.unlink()

    def close(self):
        shutil.rmtree(str(self.base), ignore_errors=True)


def first(calls, prefix, after=-1):
    """The index of the first call after `after` that starts with prefix, or -1."""
    for i, c in enumerate(calls):
        if i > after and c.startswith(prefix):
            return i
    return -1


class Checks(unittest.TestCase):
    def assertRefused(self, r, res, said, not_reached=()):
        """The run failed saying `said`, and nothing was tagged, pushed or released; nor was any call in
        not_reached made."""
        self.assertNotEqual(res.returncode, 0, res.stdout)
        self.assertIn(said, res.stderr)
        self.assertEqual(r.g("tag", "-l"), r.tags_made)
        calls = r.calls()
        self.assertEqual([c for c in calls if c.startswith(("git push", "gh release"))], [])
        for prefix in not_reached:
            self.assertEqual([c for c in calls if c.startswith(prefix)], [], prefix)


class TestTheScript(unittest.TestCase):
    def setUp(self):
        self.text = SCRIPT.read_text(encoding="utf-8")

    def test_it_is_an_executable_strict_bash_script(self):
        self.assertTrue(os.stat(str(SCRIPT)).st_mode & stat.S_IXUSR)
        self.assertTrue(self.text.startswith("#!/usr/bin/env bash\n"))
        self.assertIn("\nset -euo pipefail\n", self.text)

    def test_it_names_this_repo_and_its_publisher(self):
        self.assertIn('slug="RazorII/hayfind"', self.text)
        self.assertIn('publisher="%s"' % PUBLISHER, self.text)
        self.assertIn('noreply="%s"' % NOREPLY, self.text)
        self.assertIn("src/hayfind/__init__.py", self.text)

    def test_one_atomic_push_and_nothing_forced_or_unchecked(self):
        code = [ln.strip() for ln in self.text.splitlines() if not ln.lstrip().startswith("#")]
        pushes = [ln for ln in code if re.search(r"\bgit push\b", ln)]
        self.assertEqual(pushes, ['git push --atomic origin HEAD "refs/tags/$tag"'])
        # The one edit publishes the draft with the approved title and notes; nothing replaces, deletes or forces
        # anything.
        self.assertEqual([ln for ln in code if "gh release edit" in ln],
                         ['gh release edit "$tag" --repo "$slug" --draft=false --title "hayfind $v" --notes-file '
                          '"$notes" --prerelease=false'])
        for bad in ("--force", "push -f", "--no-verify", "/usr/bin/git", "--delete", "--clobber", "gh release delete",
                    "--notes "):
            self.assertNotIn(bad, self.text)

    def test_the_strict_gate_runs_the_repo_level_tests(self):
        m = re.search(r"HAYFIND_RELEASE_STRICT=1 .*?pytest(.*?)\|\| rc=\$\?", self.text, re.S)
        self.assertIsNotNone(m)
        for f in ("tests/test_release.py", "tests/test_workflows.py", "tests/test_hygiene.py"):
            self.assertIn(f, m.group(1))
        self.assertIn("--junitxml", m.group(1))

    def test_the_steps_come_in_order(self):
        body = self.text[self.text.index("\nset -euo pipefail\n"):]
        order = ['top="$(git -C "$here" rev-parse --show-toplevel 2>/dev/null)" ||', '-ef "$0" ]', 'cd "$top"',
                 'helper pins "$v"', 'helper wheel "$v" "$wheel"', 'helper notes "$notes"',
                 "[ -x scripts/models-local.sh ]", "git status --porcelain", "symbolic-ref",
                 'scripts/bench_history.py check --version "$v"', "scripts/bench_history.py render --check",
                 "git log --format='%an%n%cn'", "/immutable-releases", "/check-runs", "HAYFIND_RELEASE_STRICT=1",
                 '"${scan[@]}" "$wheel" "$notes"',
                 "scripts/models-local.sh --wheel", 'helper unchanged "$wheel" "$wheel_sha"',
                 'helper unchanged "$notes" "$notes_sha"', "git tag -a", "git push --atomic", "gh release create",
                 "gh release upload", "gh release edit"]
        for s in order:
            self.assertIn(s, body)
        at = [body.index(s) for s in order]
        self.assertEqual(at, sorted(at))

    def test_it_works_in_its_own_checkout_with_absolute_paths(self):
        body = self.text[self.text.index("\nset -euo pipefail\n"):]
        cd = body.index('cd "$top"')
        for made_absolute in ('wheel="$(absolute "$wheel")"', 'notes="$(absolute "$notes")"'):
            self.assertIn(made_absolute, body)
            self.assertLess(body.index(made_absolute), cd)
        # A failed command inside cd "$(...)" leaves cd an empty name, which bash takes as "stay here".
        code = [ln for ln in body.splitlines() if not ln.lstrip().startswith("#")]
        self.assertEqual([ln for ln in code if re.search(r"\bcd ", ln)], ['cd "$top"'])
        self.assertIn('--notes-file "$notes"', body)
        self.assertIn('gh release upload "$tag" "$wheel" --repo "$slug"', body)



class TestTheVersion(unittest.TestCase):
    def test_the_package_carries_one_x_y_z_version(self):
        found = VERSION_LINE.findall((ROOT / "src" / "hayfind" / "__init__.py").read_text(encoding="utf-8"))
        self.assertEqual(len(found), 1)

    def test_pyproject_reads_it_from_the_package(self):
        text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
        self.assertIn('dynamic = ["version", "readme"]', text)
        self.assertRegex(text, r'\[tool\.hatch\.version\]\npath = "src/hayfind/__init__\.py"')

    def test_the_registry_entry_is_this_package_at_this_version(self):
        entry = json.loads((ROOT / "server.json").read_text(encoding="utf-8"))
        version = VERSION_LINE.findall((ROOT / "src" / "hayfind" / "__init__.py").read_text(encoding="utf-8"))[0]
        self.assertEqual([entry["version"]] + [p["version"] for p in entry["packages"]], [version] * 2)
        self.assertEqual(entry["packages"][0]["identifier"], "hayfind")
        self.assertLessEqual(len(entry["description"]), 100)                         # the registry's limit
        # what proves to the registry that the package is this repository's
        self.assertIn("\n<!-- mcp-name: %s -->\n" % entry["name"], (ROOT / "pyproject.toml").read_text(encoding="utf-8"))

    def test_the_plugin_says_the_same_version_when_it_is_here(self):
        pj = ROOT / "claude-plugin" / ".claude-plugin" / "plugin.json"
        if not pj.is_file():
            if STRICT:
                self.fail("the release ships no plugin: %s is missing" % pj.relative_to(ROOT))
            self.skipTest("no plugin in this tree yet")
        version = VERSION_LINE.findall((ROOT / "src" / "hayfind" / "__init__.py").read_text(encoding="utf-8"))[0]
        self.assertEqual(json.loads(pj.read_text(encoding="utf-8")).get("version"), version)


class TestTheCommands(unittest.TestCase):
    def test_no_command_is_left_unfinished(self):
        spec = importlib.util.spec_from_file_location("_newcommands", ROOT / "src" / "hayfind" / "newcommands.py")
        mod = importlib.util.module_from_spec(spec)      # it imports nothing of the package
        spec.loader.exec_module(mod)
        left = sorted(mod.UNFINISHED)
        if left:
            what = "newcommands.UNFINISHED still lists %s" % ", ".join(left)
            if STRICT:
                self.fail(what)
            self.skipTest("%s (a release fails on it)" % what)


class TestTheDocuments(unittest.TestCase):
    def read(self, name):
        p = ROOT / name
        self.assertTrue(p.is_file(), "%s is missing" % name)
        return p.read_text(encoding="utf-8")

    def test_every_document_is_there(self):
        for name in DOCS:
            self.read(name)

    def test_no_document_is_left_unfinished(self):
        for name in DOCS:
            text = self.read(name)
            for pattern, marker in UNFINISHED:
                if pattern.search(text):
                    if STRICT:
                        self.fail("%s still says %s" % (name, marker))
                    self.skipTest("%s still says %s (a release fails on it)" % (name, marker))

    def test_the_other_apps_page_names_what_it_was_tested_on(self):
        # the one paragraph that says when each app was tested, whichever way it begins
        stamp = [ln for ln in self.read(OTHER_APPS).split("\n") if re.search(r"\b[Tt]ested on (?:\d{4}-\d\d|YYYY)", ln)]
        self.assertEqual(len(stamp), 1, "%s has no single 'Tested on' line" % OTHER_APPS)
        for app in ("hayfind", "Claude Desktop", "Osaurus", "Ollama"):
            self.assertRegex(stamp[0], r"\b%s (?:\d|X)" % app, "the 'Tested on' line doesn't give %s's version" % app)
        left = [what for pattern, what in STAMP_PLACEHOLDERS if pattern.search(stamp[0])]
        if left:
            if STRICT:
                self.fail("%s's 'Tested on' line still says %s" % (OTHER_APPS, ", ".join(left)))
            self.skipTest("%s's 'Tested on' line still says %s (a release fails on it)" % (OTHER_APPS, ", ".join(left)))

    def test_the_unfinished_rules_catch_what_they_are_for(self):
        marked = ("It works [to confirm in the acceptance run].", "It's set [to confirm in the build: how].",
                  "A choice [needs your OK].", "A choice [needs your OK: the zone].", "Left: TBD.", "[pending]")
        for line in marked:
            self.assertTrue(any(p.search(line) for p, _ in UNFINISHED), line)
        self.assertFalse(any(p.search("A [link](a.md) that needs a token.") for p, _ in UNFINISHED))
        stamp = "Tested on hayfind 1.2.3, An App X.Y.Z and its phone app's build N, on macOS X.Y, on YYYY-MM-DD."
        self.assertEqual([w for p, w in STAMP_PLACEHOLDERS if p.search(stamp)],
                         ["X.Y.Z", "build N", "macOS X.Y", "YYYY-MM-DD"])
        done = "Tested on hayfind 1.2.3, An App 4.5.6 and its phone app's build 78, on macOS 26.1, on 2026-01-02."
        self.assertEqual([w for p, w in STAMP_PLACEHOLDERS if p.search(done)], [])

    def test_claude_md_only_imports_agents_md(self):
        # Claude Code reads CLAUDE.md, and AGENTS.md beside it only through this import; other coding agents read
        # AGENTS.md
        self.assertEqual(self.read("CLAUDE.md"), "@AGENTS.md\n")
        self.assertTrue(self.read("AGENTS.md").startswith("# AGENTS.md\n"))

    def test_the_licence_is_mit_by_the_publisher(self):
        text = self.read("LICENSE")
        self.assertIn("MIT License", text)
        self.assertIn(PUBLISHER, text)
        self.assertIn('authors = [{ name = "%s" }]' % PUBLISHER, self.read("pyproject.toml"))

    def test_the_readme_tells_a_stranger_how_to_install_and_what_stays_on_the_mac(self):
        text = self.read("README.md")
        for needed in ("hayfind setup", "Full Disk Access", "/bin/bash", "tier", "nothing leaves"):
            self.assertIn(needed.lower(), text.lower())

    def test_the_readme_shows_one_row_of_badges_under_its_title(self):
        import _doc_links_checks as D       # GitHub's anchors, as the link checks slug them
        text = self.read("README.md")
        lines = text.split("\n")
        self.assertTrue(lines[0].startswith("# "), "the README opens with its title")
        row = lines[1]
        self.assertEqual(re.findall(r"!\[([^\]]+)\]\(", row),
                         ["PyPI", "Python", "platform", "test", "license", "Claude plugin", "MCP"])
        self.assertEqual(lines[2], "", "the badges are one row")
        self.assertIn("[![test](%s/actions/workflows/test.yml/badge.svg)](%s/actions/workflows/test.yml)"
                      % (REPO_URL, REPO_URL), row)
        self.assertTrue((ROOT / ".github" / "workflows" / "test.yml").is_file())
        # a badge that leads into the page leads to a section it has, the MCP one to where `hayfind mcp` is introduced
        anchors = dict(re.findall(r"\[!\[([^\]]+)\]\([^)\s]*(?:\([^)\s]*\)[^)\s]*)*\)\]\(#([^)\s]+)\)", row))
        self.assertEqual(sorted(anchors), ["Claude plugin", "MCP", "Python"])
        sections = {D.slug(m.group(1)): m.group(2) for m in
                    re.finditer(r"^## ([^\n]+)\n(.*?)(?=^## |\Z)", text, flags=re.S | re.M)}
        for anchor in anchors.values():
            self.assertIn(anchor, sections)
        self.assertIn("`hayfind mcp` is the MCP server", sections[anchors["MCP"]])

    def test_pypis_page_is_made_of_the_readmes_marked_parts_and_names_the_registry_entry_once(self):
        readme, project = self.read("README.md"), self.read("pyproject.toml")
        marks = re.findall(r"^<!-- (/?pypi:\d+) -->$", readme, flags=re.M)
        self.assertEqual(marks, [m for n in range(1, len(marks) // 2 + 1) for m in ("pypi:%d" % n, "/pypi:%d" % n)])
        starts = re.findall(r'^start-after = "<!-- (pypi:\d+) -->\\n"$', project, flags=re.M)
        ends = re.findall(r'^end-before = "<!-- (/pypi:\d+) -->"$', project, flags=re.M)
        self.assertEqual([starts, ends], [marks[::2], marks[1::2]])
        name = "<!-- mcp-name: io.github.RazorII/hayfind -->"
        self.assertEqual([project.count(name), readme.count("mcp-name")], [1, 0])
        self.assertIn("\nThis product includes software developed by David Giffin <david@giffin.org>.\n", project)   # xlrd's licence

    def version(self):
        return VERSION_LINE.findall(self.read("src/hayfind/__init__.py"))[0]

    def test_the_readme_installs_from_pypi_or_this_releases_wheel_then_puts_it_on_the_path(self):
        import _plugin_checks as P       # the README's install rule, kept with the plugin's checks
        text, version = self.read("README.md"), self.version()
        self.assertEqual(P.install_problems(text, version, "README.md"), [])
        guide = self.read("docs/upgrading.md")
        back = [ln for ln in P.fenced_lines(guide) if ln.startswith("uv ")]
        self.assertEqual(back, [P.BACK_TO_017, P.GOING_BACK])        # the ways back, on the page the README links
        self.assertIn("](docs/upgrading.md)", text)
        lines = [re.sub(r"\s+#.*$", "", ln) for ln in P.fenced_lines(text)]
        for line in P.uv_lines(version):              # Install's two ways, the PATH step, Upgrade's, the uninstall
            self.assertEqual(lines.count(line), int(line not in back), line)
        blocks = re.findall(r"^```\n(.*?)^```", text, flags=re.S | re.M)
        self.assertIn("brew install uv betterleaks poppler\n%s\nuv tool update-shell\n~/.local/bin/hayfind setup\n"
                      % P.BY_NAME, blocks)
        for line in (P.MOVE_TO_PYPI, P.UPGRADE):      # setup --load all copies the code to where the jobs run it
            self.assertIn("%s\nhayfind setup --load all\nhayfind doctor\n" % line, blocks)
        for needed in ("~/.local/bin", "PATH", "new Terminal window"):
            self.assertIn(needed, text)
        for line in text.splitlines():                                    # the checkout route is CONTRIBUTING's
            self.assertNotIn("git clone", line)
            self.assertNotIn("src/hayfind/libexec/hayfind", line)

    def test_the_readme_installs_in_no_other_way(self):
        import _plugin_checks as P
        text, version = self.read("README.md"), self.version()
        wheel = P.wheel_url(version)
        bad = [(wheel, "https://github.com/RazorII/hayfind/archive/refs/tags/v%s.tar.gz" % version),
               (wheel, "https://github.com/RazorII/hayfind/releases/latest/download/hayfind-%s-py3-none-any.whl" % version),
               (wheel, P.wheel_url("9.9.9")), ("--python 3.14 " + wheel, wheel),
               (wheel, wheel + " --index https://x.test")]
        guide = self.read("docs/upgrading.md")
        other = guide.replace(P.GOING_BACK, P.GOING_BACK.replace("0.1.6", "0.1.5"))
        self.assertNotEqual(P.uv_tool_problems(other, version, "docs/upgrading.md"), [])
        for line in (P.BY_NAME, P.MOVE_TO_PYPI):
            line += "\n"
            bad += [(line, line.replace("hayfind\n", new + "\n")) for new in
                    ("hayfind==0.1.5", "hayfind==" + version, "hayfind-mcp", "hayfind[store]", "hayfind@latest",
                     "git+https://github.com/RazorII/hayfind")]
            bad += [(line, line.replace(" --python 3.14", "")), (line, line.replace("3.14", "3.13")),
                    (line, line.replace("install ", "install --index https://x.test ")),
                    (line, line.replace("\n", " --index-url https://x.test\n"))]
        for old, new in bad:
            with self.subTest(new=new):
                self.assertIn(old, text)
                self.assertNotEqual(P.install_problems(text.replace(old, new), version, "README.md"), [])
        # the lines by name alone aren't enough: release.sh wants the release's file named too
        self.assertEqual(P.install_problems(text.replace(wheel, ""), version, "README.md")[0],
                         "README.md has no pinned install")

    def test_every_uv_tool_line_in_a_document_is_one_of_the_readmes(self):
        import _plugin_checks as P
        version = self.version()
        found = sorted(p for p in list(ROOT.glob("*.md")) + list((ROOT / "docs").rglob("*.md"))
                       + list((ROOT / "claude-plugin").rglob("*.md")) + list((ROOT / ".github").rglob("*.md"))
                       + list((ROOT / ".github" / "ISSUE_TEMPLATE").glob("*.yml")))
        for name in ("README.md", "PRIVACY.md", "SUPPORT.md", "docs/benchmarks.md", "claude-plugin/README.md",
                     "claude-plugin/skills/hayfind/SKILL.md", ".github/ISSUE_TEMPLATE/1-bug.yml"):
            self.assertIn(ROOT / name, found)
        for p in found:
            name = p.relative_to(ROOT).as_posix()
            self.assertEqual(P.uv_tool_problems(p.read_text(encoding="utf-8"), version, name), [])
        for form in ("Run `%s`.\n", "```\n%s\n```\n", "```sh\n%s   # again\n```\n", "Type %s\n", "    %s\n"):
            for good in P.uv_lines(version):
                self.assertEqual(P.uv_tool_problems(form % good, version, "a page"), [], form % good)
            for bad in ("uv tool install hayfind", "uv tool upgrade hayfind==0.1.6", "uv tool upgrade --all hayfind",
                        "uv tool install --python 3.14 hayfind-mcp", "uv tool install --force hayfind",
                        "uv tool install --python 3.14 --index https://x.test hayfind",
                        "uv tool install --python 3.14 " + P.wheel_url("9.9.9")):
                with self.subTest(form % bad):
                    self.assertEqual(P.uv_tool_problems(form % bad, version, "a page"),
                                     ["a page gives a uv line the README doesn't: " + bad])
        for words in ("Run `uv tool install`, as the README says.", "uv tool install, as the README says"):
            self.assertEqual(P.uv_tool_problems(words, version, "a page"), [])

    def test_the_documents_name_the_same_hosts_for_hayfinds_own_file(self):
        import _plugin_checks as P
        both = set(P.PYPI_HOSTS + P.RELEASE_HOSTS)
        says = {"README.md": ("Only installing, upgrading and setting up download anything: ", ", and a Python 3.14 from"),
                "PRIVACY.md": ("- **Installing and upgrading** (`uv tool install`, `uv tool upgrade`): ",
                               " When your Mac has no Python 3.14"),
                "claude-plugin/README.md": ("- Installing hayfind, as its README says: ",
                                            " When the Mac has no Python 3.14")}
        for name, (start, end) in says.items():
            text = self.read(name)
            self.assertEqual(P.hosts_between(text, start, end), both, name)
            self.assertNotEqual(P.hosts_between(text.replace(P.PYPI_HOSTS[1], "files.x.test"), start, end), both, name)
        readme = self.read("README.md")
        self.assertEqual(P.hosts_between(readme, "uv gets hayfind from PyPI: ", " The same wheel is attached to the GitHub"),
                         set(P.PYPI_HOSTS))
        self.assertTrue(P.wheel_url(self.version()).startswith("https://%s/" % P.RELEASE_HOSTS[0]))
        # SECURITY says where the file is, and SUPPORT leaves how to upgrade to the README
        self.assertIn("Each release is on PyPI and attaches the same wheel, `hayfind-X.Y.Z-py3-none-any.whl`, to the "
                      "GitHub release, whose page lists its SHA-256.", self.read("SECURITY.md"))
        self.assertIn("as the README's [Upgrade](README.md#upgrade) says", self.read("SUPPORT.md"))

    def test_the_readme_gives_the_search_servers_idle_time_as_the_code_has_it(self):
        common = self.read("src/hayfind/common.py")
        found = re.findall(r"^IDLE_EXIT_S = (\d+)$", common, flags=re.M)
        self.assertEqual(len(found), 1, "common.py's IDLE_EXIT_S isn't one plain number of seconds")
        idle = int(found[0])
        self.assertEqual(idle % 60, 0, "IDLE_EXIT_S is no whole number of minutes: reword the README's line")
        self.assertNotIn("--idle", self.read("src/hayfind/launchd/server.plist.in"))   # the default is what runs
        self.assertIn("%d minutes without a request" % (idle // 60), self.read("README.md"))

    def test_privacy_and_security_say_what_they_must(self):
        self.assertIn("never leaves", self.read("PRIVACY.md").lower())
        sec = self.read("SECURITY.md")
        self.assertIn("security/advisories/new", sec)
        self.assertIn("https://github.com/RazorII/hayfind", sec)

    def test_contributing_names_the_test_runner(self):
        text = self.read("CONTRIBUTING.md")
        self.assertIn("scripts/run-tests.sh", text)
        self.assertIn("scripts/test-constraints.txt", text)


class TestARelease(Checks):
    def setUp(self):
        self.r = Repo()
        self.addCleanup(self.r.close)

    def test_a_release_tags_pushes_once_and_publishes(self):
        res = self.r.release()
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(self.r.g("cat-file", "-t", "refs/tags/v1.2.3"), "tag")
        self.assertEqual(self.r.g("rev-parse", "v1.2.3^{commit}"), self.r.g("rev-parse", "HEAD"))
        self.assertEqual(self.r.g("for-each-ref", "--format=%(taggername) %(taggeremail)", "refs/tags/v1.2.3"),
                         "%s <%s>" % (PUBLISHER, NOREPLY))
        calls = self.r.calls()
        self.assertEqual([c for c in calls if c.startswith("git push")],
                         ["git push --atomic origin HEAD refs/tags/v1.2.3"])
        self.assertEqual([c for c in calls if c.startswith("gh release")], [
            "gh release create v1.2.3 --repo %s --verify-tag --draft --title hayfind 1.2.3 --notes-file %s"
            % (SLUG, self.r.notes),
            "gh release upload v1.2.3 %s --repo %s" % (self.r.wheel, SLUG),
            "gh release edit v1.2.3 --repo %s --draft=false --title hayfind 1.2.3 --notes-file %s --prerelease=false"
            % (SLUG, self.r.notes)])
        strict = [c for c in calls if c.startswith("pytest strict=1")]
        self.assertEqual(len(strict), 1)
        for f in ("tests/test_release.py", "tests/test_workflows.py", "tests/test_hygiene.py"):
            self.assertIn(f, strict[0])
        home = self.r.gate_home()
        self.assertEqual([c for c in calls if c.startswith("models-local")],
                         ["models-local --wheel %s --tier small --keep --home %s PYTHON=%s"
                          % (self.r.wheel, home, self.r.stubs / "python")])
        rel = self.r.state()
        self.assertEqual((rel["draft"], rel["immutable"]), (False, True))
        self.assertEqual(rel["assets"], [dict(self.r.asset(), content_type="application/octet-stream")])
        self.assertEqual((rel["body"], rel["name"], rel["prerelease"]), (self.r.notes.read_text(), "hayfind 1.2.3", False))
        self.assertIn("is published as an immutable release", res.stdout)

    def test_the_steps_come_in_this_order(self):
        res = self.r.release()
        self.assertEqual(res.returncode, 0, res.stderr)
        calls = self.r.calls()
        steps = ["helper pins", "helper wheel", "helper notes", "git status --porcelain", "bench-history ",
                 "git ls-remote --exit-code --heads origin main", "gh api %s/immutable-releases" % ("repos/" + SLUG),
                 "gh api repos/%s/commits/%s/check-runs" % (SLUG, self.r.g("rev-parse", "HEAD")),
                 "pytest strict=1", "scan ", "models-local --wheel", "git tag -a v1.2.3", "git push --atomic",
                 "gh release create v1.2.3", "gh release upload v1.2.3 %s " % self.r.wheel, "helper release",
                 "gh release edit v1.2.3", "helper release"]
        at = -1
        for step in steps:
            found = first(calls, step, at)
            self.assertGreater(found, at, "%s is missing or out of order in:\n%s" % (step, "\n".join(calls)))
            at = found
        # The upload carries exactly the wheel, once, and the draft is read back between the upload and the edit.
        self.assertEqual(len([c for c in calls if c.startswith("gh release upload")]), 1)
        upload, edit = first(calls, "gh release upload"), first(calls, "gh release edit")
        self.assertGreater(first(calls, "gh api repos/%s/releases" % SLUG, upload), upload)
        self.assertLess(first(calls, "gh api repos/%s/releases" % SLUG, upload), edit)

    def test_a_rerun_after_the_push_only_checks(self):
        self.assertEqual(self.r.release().returncode, 0)
        self.r.forget_calls()
        res = self.r.release()
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual([c for c in self.r.calls() if c.startswith("gh release")], [])
        self.assertIn("is published as an immutable release", res.stdout)

    def test_it_refuses_before_tagging(self):
        cases = [
            ("not a version", lambda: self.r.release("1.2"), "not a version"),
            ("another version", lambda: self.r.release("1.2.4"), "is not at 1.2.4"),
            ("no wheel named", lambda: self.r.run(["scripts/release.sh", "1.2.3", "--notes-file", self.r.notes]),
             "usage: scripts/release.sh X.Y.Z --wheel FILE --notes-file FILE"),
            ("no notes named", lambda: self.r.run(["scripts/release.sh", "1.2.3", "--wheel", self.r.wheel]),
             "usage: scripts/release.sh X.Y.Z --wheel FILE --notes-file FILE"),
            ("an unknown option", lambda: self.r.run(["scripts/release.sh", "1.2.3", "--wheel", self.r.wheel,
                                                       "--notes-file", self.r.notes, "--notes", "x"]),
             "unknown option --notes"),
            ("a skipped test", lambda: self.r.release(STUB_SKIPPED=1), "1 skipped"),
            ("a failed test", lambda: self.r.release(STUB_PYTEST_RC=1), ""),
            ("the real-model gate", lambda: self.r.release(STUB_MODELS_RC=4), ""),
            ("immutable releases off", lambda: self.r.release(STUB_IMMUTABLE='{"enabled": false}'),
             "immutable releases are off"),
            ("an unreadable remote", lambda: self.r.release(STUB_REMOTE_RC=128), "couldn't ask GitHub"),
            ("ci-ok failed", lambda: self.r.release(STUB_CI="failure"), "ci-ok on "),
        ]
        for what, run, said in cases:
            with self.subTest(what):
                self.r.forget_calls()
                self.assertRefused(self.r, run(), said)

    def test_it_refuses_a_dirty_tree_another_branch_and_another_name(self):
        (self.r.repo / "stray.txt").write_text("x")
        res = self.r.release()
        self.assertIn("commit everything first", res.stderr)
        (self.r.repo / "stray.txt").unlink()
        self.r.g("checkout", "-q", "-b", "side")
        res = self.r.release()
        self.assertIn("release from main", res.stderr)
        self.r.g("checkout", "-q", "main")
        (self.r.repo / "more.txt").write_text("y")
        self.r.g("add", "more.txt")
        self.r.g("-c", "user.name=Someone Else", "-c", "user.email=someone@example.com", "commit", "-q", "-m", "x")
        res = self.r.release()
        self.assertIn("must be by %s" % PUBLISHER, res.stderr)
        self.assertEqual(self.r.g("tag", "-l"), self.r.tags_made)
        self.assertEqual([c for c in self.r.calls() if c.startswith("git push")], [])

    def test_another_identity_for_the_tag_is_refused_with_head_on_githubs_main(self):
        # With HEAD already GitHub's main (Gate 4), the identity the tag will carry is what the check guards.
        for key, value, said in (("user.name", "Someone Else", "must be by %s" % PUBLISHER),
                                 ("user.email", "someone@example.com", "must carry %s" % NOREPLY)):
            with self.subTest(key):
                self.r.forget_calls()
                self.r.g("config", key, value)
                self.assertRefused(self.r, self.r.release(), said, not_reached=("gh ", "pytest", "models-local"))
                self.r.g("config", key, PUBLISHER if key == "user.name" else NOREPLY)

    def test_it_never_replaces_a_tag_that_is_not_its_own(self):
        self.r.g("tag", "v1.2.3")                           # lightweight
        res = self.r.release()
        self.assertIn("is never replaced", res.stderr)
        self.assertEqual([c for c in self.r.calls() if c.startswith("git push")], [])

    def test_it_refuses_without_the_releases_benchmarks_or_with_a_stale_chart(self):
        def committed(what, *versions, **kw):
            self.r.write_history(*versions, **kw)
            self.r.commit(what)
            return self.r.release()

        def stale():
            page = self.r.repo / "docs" / "benchmarks.md"
            page.write_text(page.read_text(encoding="utf-8").replace("a stand-in", "another reason"), encoding="utf-8")
            self.r.commit("stale")
            return self.r.release()

        cases = [
            ("no entry", lambda: committed("none", "1.2.2"), "has no entry for 1.2.3"),
            ("not drawn", lambda: committed("undrawn", "1.2.2", "1.2.3", draw=False), "out of date"),
            ("a broken file", lambda: committed("broken", "1.2.3", "x", draw=False), "must be X.Y.Z"),
            ("a stale table", lambda: (self.r.write_history("1.2.3"), stale())[1], "out of date"),
        ]
        for what, run, said in cases:
            with self.subTest(what):
                self.r.forget_calls()
                self.assertRefused(self.r, run(), said, not_reached=("gh ", "pytest", "scan", "models-local"))
        self.r.write_history("1.2.2", "1.2.3")
        self.r.commit("drawn")
        self.assertEqual(self.r.release().returncode, 0)

    def test_it_needs_the_real_model_gate(self):
        r = Repo(models=False)
        self.addCleanup(r.close)
        res = r.release()
        self.assertIn("scripts/models-local.sh is missing", res.stderr)
        self.assertEqual(r.g("tag", "-l"), r.tags_made)


class TestTheWheel(Checks):
    """The wheel is HEAD's src/hayfind/ at the version, read from git, or nothing is tagged."""

    CHEAP = ("git status", "git ls-remote", "gh ", "pytest", "models-local")

    def setUp(self):
        self.r = Repo()
        self.addCleanup(self.r.close)
        self.files = self.r.head_files()

    def other(self, name, **kw):
        files = {k: v for k, v in self.files.items()}
        change = kw.pop("change", None)
        if change:
            change(files)
        return write_wheel(self.r.base / name / "hayfind-1.2.3-py3-none-any.whl", kw.pop("version", "1.2.3"), files,
                           **kw)

    def test_the_test_package_has_a_plain_and_an_executable_file(self):
        self.assertFalse(self.files["core.py"][1])
        self.assertTrue(self.files["libexec/run"][1])

    def test_a_wheel_that_isnt_heads_package_is_refused(self):
        def flip_byte(files):
            data, exe = files["core.py"]
            files["core.py"] = (data[:-2] + bytes([data[-2] ^ 1]) + data[-1:], exe)

        def set_exec(files):
            files["core.py"] = (files["core.py"][0], True)

        def clear_exec(files):
            files["libexec/run"] = (files["libexec/run"][0], False)

        def drop(files):
            del files["data.json"]

        def add(files):
            files["extra.py"] = (b"x = 1\n", False)

        renamed = self.r.base / "renamed" / "hayfind-1.2.3-py3-none-macosx_11_0_arm64.whl"
        renamed.parent.mkdir()
        shutil.copyfile(str(self.r.wheel), str(renamed))
        not_zip = self.r.base / "notzip" / "hayfind-1.2.3-py3-none-any.whl"
        not_zip.parent.mkdir()
        not_zip.write_text("not a zip\n")
        meta = "Metadata-Version: 2.4\nName: hayfind\nVersion: %s\n"
        cases = [
            ("another name", renamed, "must be named hayfind-1.2.3-py3-none-any.whl"),
            ("not a zip", not_zip, "isn't a wheel"),
            ("METADATA's version", self.other("meta", metadata=meta % "1.2.4"), "it says Name: hayfind; Version: 1.2.4"),
            ("METADATA's name", self.other("name", metadata=meta.replace("hayfind", "hayfound") % "1.2.3"),
             "it says Name: hayfound; Version: 1.2.3"),
            ("one byte", self.other("byte", change=flip_byte), "hayfind/core.py differs from HEAD's"),
            ("an executable bit set", self.other("exec", change=set_exec),
             "hayfind/core.py's executable bit differs"),
            ("an executable bit cleared", self.other("noexec", change=clear_exec),
             "hayfind/libexec/run's executable bit differs"),
            ("a file missing", self.other("missing", change=drop), "missing hayfind/data.json"),
            ("an extra file", self.other("extra", change=add), "an extra file hayfind/extra.py"),
            ("an extra top-level entry", self.other("top", extra=[("hayfind-1.2.3.data/scripts/x", b"x")]),
             "must hold only hayfind/ and hayfind-1.2.3.dist-info/"),
            ("a file at the top", self.other("topfile", extra=[("setup.py", b"x")]), "holds a file 'setup.py' at its top"),
            ("an entry leading out", self.other("dotdot", extra=[("hayfind/../x", b"x")]), "holds an entry named"),
            ("another version's dist-info", self.other("distinfo", version="1.2.4"),
             "must hold only hayfind/ and hayfind-1.2.3.dist-info/"),
        ]
        for what, wheel, said in cases:
            with self.subTest(what):
                self.r.forget_calls()
                self.assertRefused(self.r, self.r.release(wheel=wheel), said, not_reached=self.CHEAP)

    def test_a_dist_info_that_isnt_what_heads_pyproject_makes_is_refused(self):
        di = "hayfind-1.2.3.dist-info/"

        def meta(old, new):
            text = METADATA_TEXT % "1.2.3"
            self.assertIn(old, text)
            return text.replace(old, new, 1)

        cases = [
            ("a moved pin", dict(metadata=meta("numpy==2.4.6; extra == 'store'", "numpy==2.4.5; extra == 'store'")),
             "METADATA requires numpy==2.4.5; extra == 'store', which pyproject.toml doesn't"),
            ("an extra requirement", dict(metadata=meta("Provides-Extra: test\n",
                                                        "Provides-Extra: test\nRequires-Dist: something-unpinned\n")),
             "METADATA requires something-unpinned, which pyproject.toml doesn't"),
            ("a requirement missing", dict(metadata=meta("Requires-Dist: pytest==8.4.2; extra == 'test'\n", "")),
             "METADATA doesn't require pytest==8.4.2 (extra test)"),
            ("a marker dropped", dict(metadata=meta("tomli>=1.1; python_version < '3.11'", "tomli>=1.1")),
             "METADATA requires tomli>=1.1, which pyproject.toml doesn't"),
            ("another Requires-Python", dict(metadata=meta("Requires-Python: <3.15,>=3.9", "Requires-Python: >=3.6")),
             "METADATA says Requires-Python: >=3.6, not pyproject.toml's >=3.9,<3.15"),
            ("an extra extra", dict(metadata=meta("Provides-Extra: test\n", "Provides-Extra: test\nProvides-Extra: all\n")),
             "METADATA provides the extras all, models, store, test"),
            ("an extra console script", dict(dist={"entry_points.txt": (ENTRY_POINTS_TEXT + "other-tool = os:system\n")
                                                   .encode()}),
             "entry_points.txt's [console_scripts] other-tool is os:system"),
            ("another console script", dict(dist={"entry_points.txt": b"[console_scripts]\nhayfind = os:system\n"}),
             "entry_points.txt's [console_scripts] hayfind is os:system, not pyproject.toml's hayfind.cli:main"),
            ("no entry points", dict(dist={"entry_points.txt": None}), "no %sentry_points.txt" % di),
            ("a stray dist-info file", dict(dist={"stray.txt": b"x"}), "an extra file %sstray.txt" % di),
            ("another wheel tag", dict(dist={"WHEEL": WHEEL_TEXT.replace("py3-none-any", "py3-none-macosx_11_0_arm64")
                                              .encode()}),
             "WHEEL says Tag: py3-none-macosx_11_0_arm64, not py3-none-any"),
            ("another licence", dict(dist={"licenses/LICENSE": (LICENSE_TEXT + "\n").encode()}),
             "%slicenses/LICENSE differs from HEAD's LICENSE" % di),
            ("no licence", dict(dist={"licenses/LICENSE": None}), "no %slicenses/LICENSE" % di),
        ]
        for what, kw, said in cases:
            with self.subTest(what):
                self.r.forget_calls()
                self.assertRefused(self.r, self.r.release(wheel=self.other(what.replace(" ", "-"), **kw)), said,
                                   not_reached=self.CHEAP)

    def test_hatchlings_spelling_of_heads_pyproject_passes(self):
        # The stand-in pyproject.toml and the METADATA hatchling writes for it spell the same requirements apart.
        for in_pyproject, in_metadata in (("Sentence_Transformers[Image] == 6.1.0", "sentence-transformers[image]==6.1.0"),
                                          ('>=3.9,<3.15', "<3.15,>=3.9"),
                                          ('einops==0.8.2; python_version >= "3.11"',
                                           "einops==0.8.2; (python_version >= '3.11') and extra == 'models'")):
            self.assertIn(in_pyproject, PYPROJECT_TEXT)
            self.assertNotIn(in_pyproject, METADATA_TEXT)
            self.assertIn(in_metadata, METADATA_TEXT)
        res = self.r.release()
        self.assertEqual(res.returncode, 0, res.stderr)

    def test_a_pyproject_the_check_cant_read_is_refused(self):
        (self.r.repo / "pyproject.toml").write_text(PYPROJECT_TEXT.replace('dynamic = ["version"]',
                                                                           'dynamic = ["version", "dependencies"]'))
        self.r.commit("dynamic dependencies")
        self.assertRefused(self.r, self.r.release(), "leaves dependencies dynamic", not_reached=self.CHEAP)

    def test_the_wheel_is_compared_with_head_not_the_work_tree(self):
        (self.r.repo / "src" / "hayfind" / "core.py").write_text("ANSWER = 43\n")
        files = dict(self.files, **{"core.py": (b"ANSWER = 43\n", False)})
        from_work_tree = write_wheel(self.r.base / "worktree" / "hayfind-1.2.3-py3-none-any.whl", "1.2.3", files)
        self.assertRefused(self.r, self.r.release(wheel=from_work_tree), "hayfind/core.py differs from HEAD's",
                           not_reached=self.CHEAP)
        # HEAD's own wheel passes the wheel check; the edit is then refused as a dirty tree.
        self.r.forget_calls()
        self.assertRefused(self.r, self.r.release(), "commit everything first", not_reached=("gh ", "pytest"))

    def test_a_wheel_changed_after_the_check_is_never_released(self):
        # The stand-in gate rewrites the wheel, as anything between the check and the upload could.
        write_exec(self.r.repo / "scripts" / "models-local.sh",
                   MODELS_STUB.replace("exit ", 'printf "x" >> "${2}"\nexit '))
        self.r.commit("a gate that writes")
        self.assertRefused(self.r, self.r.release(), "changed since it was checked")


class TestTheNotes(Checks):
    CHEAP = ("git status", "git ls-remote", "gh ", "pytest", "models-local")

    def setUp(self):
        self.r = Repo()
        self.addCleanup(self.r.close)

    def notes(self, name, text):
        p = self.r.base / name
        p.write_text(text, encoding="utf-8")
        return p

    def test_notes_that_arent_the_approved_text_are_refused(self):
        cases = [
            ("no file", self.r.base / "nowhere.md", "no notes file at"),
            ("empty", self.notes("empty.md", ""), "is empty"),
            ("blank", self.notes("blank.md", "\n  \n"), "is empty"),
            ("the old placeholder", self.notes("follow.md", "hayfind 1.2.3. Release notes follow.\n"),
             "Release notes follow"),
            ("TBD", self.notes("tbd.md", "hayfind 1.2.3\n\nTBD\n"), "still holds TBD"),
            ("TODO", self.notes("todo.md", "hayfind 1.2.3\n\nTODO: the list\n"), "still holds TODO"),
            ("pending", self.notes("pending.md", "Recall: [pending]\n"), "still holds [pending]"),
            ("a build mark", self.notes("build.md", "It applies from now on [to confirm in the build: how].\n"),
             "still holds a review mark"),
            ("an OK mark", self.notes("ok.md", "A choice [needs your OK].\n"), "still holds a review mark"),
        ]
        for what, notes, said in cases:
            with self.subTest(what):
                self.r.forget_calls()
                self.assertRefused(self.r, self.r.release(notes=notes), said, not_reached=self.CHEAP)

    def test_notes_changed_during_the_gates_are_refused_before_the_tag(self):
        # The stand-in gate writes the notes, as anything between the cheap checks and the tag could: a placeholder
        # or any other text, the notes are no longer the ones checked.
        for what, line in (("a placeholder", "TBD"), ("other text", "Also: something nobody approved.")):
            with self.subTest(what):
                r = Repo()
                self.addCleanup(r.close)
                write_exec(r.repo / "scripts" / "models-local.sh",
                           MODELS_STUB.replace("exit ", "printf '%%s\\n' '%s' >> '%s'\nexit " % (line, r.notes)))
                r.commit("a gate that writes the notes")
                self.assertRefused(r, r.release(), "changed since it was checked")

    def test_notes_changed_after_the_push_are_never_posted(self):
        # The release step checks the notes again before it creates the draft.
        res = self.r.release(STUB_PUSH_WRITES=self.r.notes)
        self.assertNotEqual(res.returncode, 0, res.stdout)
        self.assertIn("changed since it was checked", res.stderr)
        calls = self.r.calls()
        self.assertEqual([c for c in calls if c.startswith("git push")], ["git push --atomic origin HEAD refs/tags/v1.2.3"])
        self.assertEqual([c for c in calls if c.startswith("gh release")], [])
        self.assertIsNone(self.r.state())

    def test_notes_changed_before_publishing_are_never_posted(self):
        # A draft is found holding the wheel; the notes change after the push: the draft stays a draft.
        self.r.seed(draft=True, assets=[self.r.asset()])
        res = self.r.release(STUB_PUSH_WRITES=self.r.notes)
        self.assertNotEqual(res.returncode, 0, res.stdout)
        self.assertIn("changed since it was checked", res.stderr)
        self.assertEqual([c for c in self.r.calls() if c.startswith("gh release")], [])
        self.assertEqual(self.r.state()["draft"], True)


class TestThePins(Checks):
    """Every install pin HEAD carries names this release, in one of the two forms."""

    CHEAP = ("git status", "git ls-remote", "gh ", "pytest", "models-local")

    def refused_with(self, said, **pins):
        r = Repo()
        self.addCleanup(r.close)
        r.write_pins("1.2.3", **pins)
        r.commit("pins")
        self.assertRefused(r, r.release(), said, not_reached=self.CHEAP)

    def test_a_stale_or_unpinned_install_is_refused(self):
        stale_wheel = README_TEXT.replace("{wheel}", wheel_url("1.2.2"))
        cases = [
            ("a stale archive pin in the skill", "SKILL.md installs from %s" % archive_url("1.2.2"),
             {"skill": SKILL_TEXT + "    uv tool install --force --python 3.14 %s\n" % archive_url("1.2.2")}),
            ("a stale wheel pin in the skill", "SKILL.md installs from %s" % wheel_url("1.2.2"),
             {"skill": SKILL_TEXT + "    uv tool install --python 3.14 %s\n" % wheel_url("1.2.2")}),
            ("an older named version in the skill", 'says "hayfind 1.2.2 or newer", not 1.2.3',
             {"skill": SKILL_TEXT.replace("hayfind {v} or newer", "hayfind 1.2.2 or newer")}),
            ("no named version in the skill", "doesn't say \"hayfind 1.2.3 or newer\"",
             {"skill": SKILL_TEXT.replace("hayfind {v} or newer", "hayfind")}),
            ("a stale pin in the README", "README.md installs from %s" % wheel_url("1.2.2"), {"readme": stale_wheel}),
            ("no pin in the README", "README.md carries no install pinned to v1.2.3",
             {"readme": "# hayfind\n\nSee https://github.com/RazorII/hayfind.\n"}),
            ("a stale pin in the plugin's README", "claude-plugin/README.md installs from %s" % archive_url("1.2.2"),
             {"plugin_readme": PLUGIN_README_TEXT.replace("{archive}", archive_url("1.2.2"))}),
            ("the latest release in the plugin's README", "releases/latest/download",
             {"plugin_readme": PLUGIN_README_TEXT.replace(
                 "{archive}", REPO_URL + "/releases/latest/download/hayfind-1.2.3-py3-none-any.whl")}),
            ("a git install in the plugin's README", "git+https://github.com/RazorII/hayfind",
             {"plugin_readme": PLUGIN_README_TEXT.replace("{archive}", "git+https://github.com/RazorII/hayfind@v1.2.3")}),
            ("a stale ssh install in the plugin's README",
             "claude-plugin/README.md installs from git+ssh://git@github.com/RazorII/hayfind.git@v0.0.9,",
             {"plugin_readme": PLUGIN_README_TEXT.replace("{archive}",
                                                          "git+ssh://git@github.com/RazorII/hayfind.git@v0.0.9")}),
            ("a stale ssh install with a port", "installs from git+ssh://git@github.com:22/RazorII/hayfind@v0.0.9,",
             {"plugin_readme": PLUGIN_README_TEXT.replace("{archive}",
                                                          "git+ssh://git@github.com:22/RazorII/hayfind@v0.0.9")}),
            ("a stale pin in bold in the skill", "SKILL.md installs from %s," % wheel_url("1.2.2"),
             {"skill": SKILL_TEXT + "Or **%s**.\n" % wheel_url("1.2.2")}),
            ("the plugin's version", "plugin.json is not at 1.2.3", {"plugin_version": "1.2.2"}),
            ("the registry entry's version", "server.json is not at 1.2.3",
             {"entry": {"version": "1.2.2", "packages": [{"version": "1.2.3"}]}}),
            ("its package's version", "server.json is not at 1.2.3",
             {"entry": {"version": "1.2.3", "packages": [{"version": "1.2.2"}]}}),
            ("an entry without a package", "server.json is not at 1.2.3", {"entry": {"version": "1.2.3"}}),
        ]
        for what, said, pins in cases:
            with self.subTest(what):
                self.refused_with(said, **pins)

    def test_the_lines_that_install_by_name_need_the_releases_wheel_beside_them(self):
        by_name = README_TEXT.replace("Install:\n", "Install:\n\n    uv tool install --python 3.14 hayfind\n"
                                      "    uv tool install --force --python 3.14 hayfind\n    uv tool upgrade hayfind\n")
        r = Repo()
        self.addCleanup(r.close)
        r.write_pins("1.2.3", readme=by_name)
        r.commit("installs from PyPI, or the release's file")
        res = r.release()
        self.assertEqual(res.returncode, 0, res.stderr)
        self.refused_with("README.md carries no install pinned to v1.2.3",
                          readme=by_name.replace("    uv tool install --python 3.14 {wheel}\n", ""))

    def test_either_form_pins_the_release(self):
        r = Repo()
        self.addCleanup(r.close)
        r.write_pins("1.2.3", readme=README_TEXT.replace("{wheel}", "{archive}"),
                     plugin_readme=PLUGIN_README_TEXT.replace("{archive}", "{wheel}"))
        r.commit("the other forms")
        res = r.release()
        self.assertEqual(res.returncode, 0, res.stderr)

    def test_markdown_around_a_pin_is_not_part_of_it(self):
        r = Repo()
        self.addCleanup(r.close)
        forms = ["**{wheel}**", "_{wheel}_", "*{wheel}*", "__{wheel}__", "<{wheel}>", "[the wheel]({wheel})",
                 "| {wheel} |", "`{wheel}`", "**{wheel}**.", "({archive}),"]
        r.write_pins("1.2.3", readme=README_TEXT + "\n".join(forms) + "\n",
                     plugin_readme=PLUGIN_README_TEXT + "Or **{wheel}**.\n")
        r.commit("pins inside Markdown")
        res = r.release()
        self.assertEqual(res.returncode, 0, res.stderr)


class TestTheGates(Checks):
    def setUp(self):
        self.r = Repo()
        self.addCleanup(self.r.close)

    def test_gate_3_or_gate_4_failing_never_reaches_the_costly_gates(self):
        def not_on_main():
            (self.r.repo / "more.txt").write_text("y")
            self.r.commit("not pushed", pushed=False)
            return self.r.release()

        def no_main():
            (self.r.base / "remote-main").unlink()
            return self.r.release()

        cases = [
            ("immutable releases off", lambda: self.r.release(STUB_IMMUTABLE='{"enabled": false}'),
             "immutable releases are off"),
            ("ci-ok missing", lambda: self.r.release(STUB_CI="missing"), "no ci-ok check run on"),
            ("ci-ok failed", lambda: self.r.release(STUB_CI="failure"), "concluded failure"),
            ("ci-ok still running", lambda: self.r.release(STUB_CI="in_progress"), "hasn't finished"),
            ("HEAD not pushed", not_on_main, "isn't GitHub's main: push and wait for ci-ok"),
            ("no main on GitHub", no_main, "isn't GitHub's main: push and wait for ci-ok"),
        ]
        for what, run, said in cases:
            with self.subTest(what):
                self.r.forget_calls()
                self.assertRefused(self.r, run(), said, not_reached=("pytest", "models-local"))

    def test_gate_2_gets_the_wheel_the_tier_and_the_shared_gpu_lock(self):
        res = self.r.release(HAYFIND_RELEASE_GPU_LOCK_DIR="gpu-lock")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual([c for c in self.r.calls() if c.startswith("models-local")], [
            "models-local --wheel %s --tier small --keep --home %s --gpu-lock-dir %s --share-gpu-lock PYTHON=%s"
            % (self.r.wheel, self.r.gate_home(), self.r.repo / "gpu-lock", self.r.stubs / "python")])


class TestTheReleaseScan(Checks):
    """RELEASE_SCAN, the maintainer's scan of what becomes public: it must be there, it gets the wheel and the notes
    before the costly gates, and a finding stops the release with nothing tagged, pushed or released."""

    def setUp(self):
        self.r = Repo()
        self.addCleanup(self.r.close)

    def scans(self):
        return [c for c in self.r.calls() if c.startswith("scan")]

    def test_without_a_command_it_refuses_before_any_check(self):
        star = self.r.base / "release-scan"
        cases = [("empty", "", "RELEASE_SCAN is unset or empty."),
                 ("only spaces", "  \t ", "RELEASE_SCAN holds no command."),
                 ("two lines", "release-scan\nrelease-scan", "RELEASE_SCAN holds more than one line."),
                 ("not there", "no-such-scan --all", "RELEASE_SCAN's command isn't found: no-such-scan."),
                 ("a path that isn't there", star, "RELEASE_SCAN's command isn't found: %s." % star),
                 ("a pattern, never globbed", str(self.r.stubs / "release-sca*"), "RELEASE_SCAN's command isn't found")]
        for what, value, said in cases:
            with self.subTest(what):
                self.r.forget_calls()
                res = self.r.release(RELEASE_SCAN=value)
                self.assertRefused(self.r, res, said, not_reached=("helper", "git ", "gh ", "pytest", "scan", "models"))
                self.assertIn("refusing to release", res.stderr)

    def test_unset_is_refused_too(self):
        env = self.r.env()
        del env["RELEASE_SCAN"]
        res = subprocess.run(["/bin/bash", "scripts/release.sh", "1.2.3", "--wheel", str(self.r.wheel), "--notes-file",
                              str(self.r.notes)], cwd=str(self.r.repo), capture_output=True, text=True, env=env, timeout=120)
        self.assertRefused(self.r, res, "RELEASE_SCAN is unset or empty.", not_reached=("helper", "gh ", "models"))

    def test_it_gets_its_own_arguments_then_the_wheel_and_the_notes_once(self):
        res = self.r.release(RELEASE_SCAN="release-scan  --for  *.md")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(self.scans(), ["scan [--for] [*.md] [%s] [%s]" % (self.r.wheel, self.r.notes)])

    def test_a_finding_stops_the_release_before_the_real_models(self):
        for rc in (1, 2, 75):
            with self.subTest(rc):
                self.r.forget_calls()
                res = self.r.release(STUB_SCAN_RC=rc)
                self.assertRefused(self.r, res, "the release scan stopped the release (exit %d)" % rc,
                                   not_reached=("models-local", "bench run", "git tag -a"))
                self.assertIn("a finding in the notes", res.stderr)
                self.assertEqual(len(self.scans()), 1)

    def test_relative_paths_are_taken_from_the_starting_folder(self):
        elsewhere = self.r.base / "elsewhere"
        elsewhere.mkdir()
        res = self.r.run([self.r.repo / "scripts" / "release.sh", "1.2.3", "--wheel", "../dist/" + self.r.wheel.name,
                          "--notes-file", "../notes.md"], cwd=elsewhere, RELEASE_SCAN="../stubs/release-scan --all")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(self.scans(), ["scan [--all] [%s/../dist/%s] [%s/../notes.md]"
                                        % (elsewhere, self.r.wheel.name, elsewhere)])


class TestGate2b(Checks):
    """Gate 2b: voyage-4-nano's Belebele vectors with the last release's code and with this checkout's, both on Gate
    2's kept venv, must be the same, unless voyage-4-nano's lock changed since the last release."""

    CHEAP = ("git status", "git ls-remote", "gh ", "pytest", "models-local", "bench ")
    SAME = "Gate 2b: voyage-4-nano gives the same vectors as v1.2.2's code in 6 languages (xa, xb, xc, xd, xe, xf)"

    def setUp(self):
        self.r = Repo()
        self.addCleanup(self.r.close)

    def benches(self, r=None):
        return [c for c in (r or self.r).calls() if c.startswith("bench ")]

    def option(self, call, name):
        words = call.split(" ")
        return words[words.index(name) + 1]

    def assertHomeGone(self, r=None):
        home = (r or self.r).gate_home()
        self.assertTrue(home.startswith("/tmp/hfr."), home)
        self.assertFalse(os.path.lexists(home), "Gate 2's home was left: %s" % home)

    def test_it_refuses_without_the_data_folder(self):
        for what, value, said in (
                ("unset", "", "HAYFIND_RELEASE_BELEBELE_DIR isn't set"),
                ("no such folder", self.r.base / "nowhere", "HAYFIND_RELEASE_BELEBELE_DIR (%s) isn't a folder"
                 % (self.r.base / "nowhere")),
                ("a file", self.r.notes, "isn't a folder")):
            with self.subTest(what):
                self.r.forget_calls()
                self.assertRefused(self.r, self.r.release(HAYFIND_RELEASE_BELEBELE_DIR=value), said,
                                   not_reached=self.CHEAP)

    def test_it_refuses_without_the_shared_conditions_recorder(self):
        for what, value, said in (
                ("unset", "", "HAYFIND_RELEASE_BENCH_CONDITIONS isn't set"),
                ("no such file", self.r.base / "nowhere.py", "HAYFIND_RELEASE_BENCH_CONDITIONS (%s) isn't a file"
                 % (self.r.base / "nowhere.py")),
                ("a folder", self.r.base / "belebele", "isn't a file")):
            with self.subTest(what):
                self.r.forget_calls()
                self.assertRefused(self.r, self.r.release(HAYFIND_RELEASE_BENCH_CONDITIONS=value), said,
                                   not_reached=self.CHEAP)

    def test_it_refuses_a_vendored_recorder_that_isnt_the_shared_one(self):
        other = self.r.base / "other_conditions.py"
        other.write_text(CONDITIONS_TEXT.replace("0.1.4", "0.1.3"), encoding="utf-8")
        self.r.forget_calls()
        self.assertRefused(self.r, self.r.release(HAYFIND_RELEASE_BENCH_CONDITIONS=other),
                           "scripts/bench_conditions.py isn't the shared copy", not_reached=self.CHEAP)

    def test_gate_2b_records_no_conditions(self):
        res = self.r.release()
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(len(self.benches()), 2, self.r.calls())
        for call in self.benches():
            self.assertIn("--no-conditions", call)

    def test_a_relative_data_folder_is_made_absolute_against_the_starting_folder(self):
        elsewhere = self.r.base / "elsewhere"
        elsewhere.mkdir()
        res = self.r.run([self.r.repo / "scripts" / "release.sh", "1.2.3", "--wheel", self.r.wheel, "--notes-file",
                          self.r.notes], cwd=elsewhere, HAYFIND_RELEASE_BELEBELE_DIR="../belebele")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(len(self.benches()), 2, self.r.calls())
        for call in self.benches():
            self.assertEqual(self.option(call, "--data"), "%s/../belebele" % elsewhere)

    def test_it_needs_the_benchmark(self):
        r = Repo(bench=False)
        self.addCleanup(r.close)
        self.assertRefused(r, r.release(), "scripts/bench_belebele.py is missing", not_reached=self.CHEAP)

    def test_it_passes_on_equal_hashes_and_equal_tags(self):
        res = self.r.release()
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn(self.SAME, res.stdout)
        self.assertEqual(self.r.g("cat-file", "-t", "refs/tags/v1.2.3"), "tag")
        prev, this = self.benches()
        venv = self.r.gate_home() + "/.hayfind/venv/bin/python"
        import pwd
        hub = os.path.join(pwd.getpwuid(os.getuid()).pw_dir, ".cache", "huggingface", "hub")
        for call, label, code in ((prev, "prev", "1.2.2"), (this, "this", "1.2.3")):
            self.assertTrue(call.startswith("bench run --data %s --tier small --embedder voyage-4-nano --hub %s "
                                            % (self.r.base / "belebele", hub)), call)
            self.assertEqual((self.option(call, "--label"), self.option(call, "--venv-python")), (label, venv))
            self.assertTrue(call.endswith(" code=%s" % code), call)
            self.assertNotIn("--gpu-lock-dir", call)
        self.assertTrue(self.option(prev, "--hayfind-src").endswith("/prev/src"), prev)
        self.assertTrue(os.path.isabs(self.option(prev, "--hayfind-src")), prev)
        self.assertEqual(self.option(this, "--hayfind-src"), "%s/src" % self.r.repo)
        homes = [self.option(c, "--test-home") for c in (prev, this)] + [self.option(c, "--out") for c in (prev, this)]
        self.assertEqual(len(set(homes)), 4)
        self.assertHomeGone()

    def test_the_steps_come_in_this_order(self):
        res = self.r.release()
        self.assertEqual(res.returncode, 0, res.stderr)
        calls = self.r.calls()
        at = -1
        for step in ("helper pins", "helper notes", "git tag --merged HEAD --list v*", "git archive refs/tags/v1.2.2 src",
                     "helper account-hub", "git status --porcelain", "pytest strict=1", "models-local --wheel",
                     "bench run", "bench run", "helper same-vectors", "helper unchanged", "git tag -a v1.2.3"):
            found = first(calls, step, at)
            self.assertGreater(found, at, "%s is missing or out of order in:\n%s" % (step, "\n".join(calls)))
            at = found
        self.assertEqual([self.option(c, "--label") for c in self.benches()], ["prev", "this"])

    def test_it_fails_on_one_differing_language_naming_it(self):
        self.assertRefused(self.r, self.r.release(STUB_BENCH_DIFFER="xf"),
                           "Gate 2b: voyage-4-nano's vectors with this release's code differ from v1.2.2's in xf "
                           "(passages)")
        self.assertHomeGone()
        self.r.forget_calls()
        self.assertRefused(self.r, self.r.release(STUB_BENCH_DIFFER="xa,xe"), "differ from v1.2.2's in xa (passages), "
                           "xe (passages)")

    def test_it_passes_with_a_message_on_a_different_embedder_tag(self):
        # A changed lock makes a new space: its vectors aren't compared, even when every one differs.
        res = self.r.release(STUB_BENCH_TAG="voyage-4-nano@0123abcd", STUB_BENCH_DIFFER="xa,xb,xc,xd,xe,xf")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("Gate 2b: voyage-4-nano's lock changed since v1.2.2: a new space, not compared", res.stdout)
        self.assertNotIn(self.SAME, res.stdout)
        self.assertEqual(self.r.g("cat-file", "-t", "refs/tags/v1.2.3"), "tag")
        self.assertHomeGone()

    def test_it_fails_when_this_runs_class_isnt_hayfinds(self):
        cls = "transformers_modules._433ece5e.d3947215.modeling_qwen3_bidirectional.Qwen3BidirectionalModel"
        self.assertRefused(self.r, self.r.release(STUB_BENCH_CLASS=cls),
                           "Gate 2b: this release's run loaded voyage-4-nano with '%s', not hayfind's own class" % cls)
        self.assertHomeGone()

    def test_it_refuses_runs_that_arent_finished_on_real_models_with_the_same_data(self):
        for what, env, said in (
                ("fake models", {"STUB_BENCH_FAKE": "1"}, "Gate 2b: the run on this release's code didn't run on "
                                                           "real models"),
                ("other data", {"STUB_BENCH_DATA": "g"}, "Gate 2b: the two runs didn't read the same Belebele data"),
                ("a failed run", {"STUB_BENCH_RC": "1"}, ""),
                ("the lock stayed held", {"STUB_BENCH_RC": "5"}, ""),
                ("no venv", {"STUB_NO_VENV": "1"}, "Gate 2 left no venv at ")):
            with self.subTest(what):
                self.r.forget_calls()
                self.assertRefused(self.r, self.r.release(**env), said)
                self.assertHomeGone()

    def test_gate_2s_failure_never_runs_gate_2b_and_its_home_goes(self):
        self.assertRefused(self.r, self.r.release(STUB_MODELS_RC=1), "", not_reached=("bench ",))
        self.assertHomeGone()

    def test_it_picks_the_newest_earlier_v_tag(self):
        r = Repo(prev=None)
        self.addCleanup(r.close)
        # Merged into HEAD: v1.1.9 and v1.2.1, the newest below 1.2.3; v1.2.10 and v1.10.0, above it; three tags of
        # another form. On a branch HEAD doesn't hold: v1.2.2.
        for v, tag in (("1.1.9", None), ("1.2.10", None), ("1.2.1", None), ("1.10.0", None), ("1.2.2", "v1.2.2-rc1"),
                       ("1.2.2", "v01.2.2"), ("1.2.2", "v1.2")):
            r.tag_release(v, "release %s" % v, tag)
            r.commit("back to 1.2.3")
        r.g("checkout", "-q", "-b", "side")
        r.tag_release("1.2.2", "a release on another branch")
        r.g("checkout", "-q", "-f", "main")
        res = r.release()
        self.assertEqual(res.returncode, 0, res.stderr)
        prev, this = self.benches(r)
        self.assertTrue(prev.endswith(" code=1.2.1"), prev)
        self.assertIn("as v1.2.1's code", res.stdout)
        self.assertIn("git archive refs/tags/v1.2.1 src", r.calls())
        # A rerun finds this release's own tag at HEAD and still compares with the last release.
        r.forget_calls()
        res = r.release()
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertTrue(self.benches(r)[0].endswith(" code=1.2.1"), self.benches(r))

    def test_without_an_earlier_release_it_refuses_before_the_costly_gates(self):
        r = Repo(prev=None)
        self.addCleanup(r.close)
        self.assertRefused(r, r.release(), "no release tag below v1.2.3 is merged into HEAD", not_reached=self.CHEAP)
        # This release's own tag is never the last release.
        r.g("tag", "-a", "v1.2.3", "-m", "hayfind 1.2.3")
        r.tags_made = r.g("tag", "-l")
        r.forget_calls()
        self.assertRefused(r, r.release(), "no release tag below v1.2.3 is merged into HEAD", not_reached=self.CHEAP)

    def test_a_last_release_without_its_package_is_refused_before_the_costly_gates(self):
        # The last release's tag holds src/, but no src/hayfind: there is no code of it to run.
        r = Repo(prev=None)
        self.addCleanup(r.close)
        pkg, moved = r.repo / "src" / "hayfind", r.repo / "src" / "elsewhere"
        pkg.rename(moved)
        r.commit("the package elsewhere")
        r.g("tag", "-a", "v1.2.2", "-m", "hayfind 1.2.2")
        moved.rename(pkg)
        r.commit("the package back")
        r.tags_made = r.g("tag", "-l")
        self.assertRefused(r, r.release(), "v1.2.2 holds no src/hayfind: Gate 2b has no last release's code to run",
                           not_reached=self.CHEAP)

    def test_the_gpu_lock_reaches_both_runs(self):
        res = self.r.release(HAYFIND_RELEASE_GPU_LOCK_DIR="gpu-lock")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(len(self.benches()), 2, self.r.calls())
        for call in self.benches():
            self.assertIn(" --gpu-lock-dir %s --share-gpu-lock " % (self.r.repo / "gpu-lock"), call)

    def test_the_helper_reads_the_runs_as_the_bench_writes_them(self):
        # same-vectors on result files written directly: a hash missing on either side or on both is a difference,
        # a language one side lacks is named, a run without vector hashes or a tag is refused, and so is a class
        # outside hayfind's package, even one whose name starts with or holds "hayfind".
        out = self.r.base / "direct"
        out.mkdir()
        base = json.loads(json.dumps({
            "contract": "hayfind-bench-belebele", "version": 2, "run": "x", "fake_models": False,
            "dataset": {"hashes_match": "match", "files": {"xa": "f"}, "questions_sha256": "q"},
            "models": {"embedder": "voyage-4-nano", "embedder_tag": "voyage-4-nano@8b253594",
                       "embedder_class": "hayfind.voyage_model.X"},
            "vectors_sha256": {"xa": {"passages": "a", "questions": "c"}, "xb": {"passages": "a", "questions": "c"}}}))

        def helper(prev, this):
            for name, run in (("prev.json", prev), ("this.json", this)):
                (out / name).write_text(json.dumps(run))
            script = SCRIPT.read_text(encoding="utf-8")
            start = script.index("<<'PY'\n") + len("<<'PY'\n")
            (out / "helper.py").write_text(script[start:script.index("\nPY\n", start) + 1])
            return subprocess.run([sys.executable, "-I", "-B", str(out / "helper.py"), "same-vectors",
                                   str(out / "prev.json"), str(out / "this.json"), "v1.2.2"],
                                  capture_output=True, text=True, timeout=60)

        null = object()

        def changed(**kw):
            """base with each key path (parts joined by __) set to its value: None removes it, null makes it null."""
            run = json.loads(json.dumps(base))
            for path, value in kw.items():
                node = run
                keys = path.split("__")
                for k in keys[:-1]:
                    node = node[k]
                if value is None:
                    del node[keys[-1]]
                else:
                    node[keys[-1]] = None if value is null else value
            return run

        res = helper(base, base)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("Gate 2b: voyage-4-nano gives the same vectors as v1.2.2's code in 2 languages (xa, xb)",
                      res.stdout)
        one = changed(vectors_sha256__xb=None)
        res = helper(one, one)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("Gate 2b: voyage-4-nano gives the same vectors as v1.2.2's code in 1 language (xa)", res.stdout)
        gone, nulled = changed(vectors_sha256__xb__questions=None), changed(vectors_sha256__xb__passages=null)
        for what, prev, this, said in (
                ("a hash missing", base, gone, "in xb (questions)"),
                ("a hash missing before", changed(vectors_sha256__xa__passages=None), base, "in xa (passages)"),
                ("a hash missing on both sides", gone, gone, "in xb (questions)"),
                ("a hash null on both sides", nulled, nulled, "in xb (passages)"),
                ("a language missing", base, changed(vectors_sha256__xb=None), "in xb (passages and questions)"),
                ("no hashes", base, changed(vectors_sha256={}), "holds no vector hashes"),
                ("no tag", base, changed(models__embedder_tag=None), "doesn't name voyage-4-nano's lock"),
                ("another model", base, changed(models__embedder="f2llm-v2-0.6b"),
                 "ran 'f2llm-v2-0.6b', not voyage-4-nano"),
                ("a class beside hayfind's package", base, changed(models__embedder_class="hayfindx.voyage_model.X"),
                 "loaded voyage-4-nano with 'hayfindx.voyage_model.X', not hayfind's own class"),
                ("a class holding hayfind", base, changed(models__embedder_class="other.hayfind.voyage_model.X"),
                 "loaded voyage-4-nano with 'other.hayfind.voyage_model.X', not hayfind's own class"),
                ("a failed run", base, changed(failed="x"), "isn't a finished Belebele run"),
                ("other data", base, changed(dataset__hashes_match="mismatch"),
                 "didn't run on Belebele's published files"),
                ("other questions", base, changed(dataset__questions_sha256="r"), "didn't read the same Belebele data")):
            with self.subTest(what):
                res = helper(prev, this)
                self.assertEqual(res.returncode, 1, res.stdout)
                self.assertIn(said, res.stderr)

class TestARerun(Checks):
    """A rerun takes the release as it finds it on GitHub."""

    def setUp(self):
        self.r = Repo()
        self.addCleanup(self.r.close)

    def released(self, res, r=None):
        r = r or self.r
        self.assertEqual(res.returncode, 0, res.stderr)
        rel = r.state()
        self.assertEqual((rel["draft"], rel["immutable"]), (False, True))
        self.assertEqual([a["name"] for a in rel["assets"]], [r.wheel.name])
        self.assertEqual((rel["body"], rel["name"], rel["prerelease"]), (r.notes.read_text(), "hayfind 1.2.3", False))
        return [c for c in r.calls() if c.startswith("gh release")]

    def edit(self, r=None):
        return ("gh release edit v1.2.3 --repo %s --draft=false --title hayfind 1.2.3 --notes-file %s --prerelease=false"
                % (SLUG, (r or self.r).notes))

    def test_a_draft_holding_exactly_the_wheel_is_published(self):
        self.r.seed(draft=True, assets=[self.r.asset()])
        self.assertEqual(self.released(self.r.release()), [self.edit()])

    def test_an_empty_draft_gets_the_wheel_then_is_published(self):
        self.r.seed(draft=True, assets=[])
        self.assertEqual(self.released(self.r.release()), [
            "gh release upload v1.2.3 %s --repo %s" % (self.r.wheel, SLUG), self.edit()])

    def test_a_draft_is_published_with_the_approved_title_and_notes_whatever_it_said(self):
        other = {"another body": dict(body="UNAPPROVED TEXT FROM AN EARLIER DRAFT"),
                 "another title": dict(name="something else"),
                 "a pre-release": dict(prerelease=True),
                 "all three": dict(body="Release notes follow.", name="hayfind", prerelease=True)}
        for what, change in sorted(other.items()):
            for holding in ("empty", "the wheel"):
                with self.subTest("%s, %s" % (what, holding)):
                    r = Repo()
                    self.addCleanup(r.close)
                    r.seed(draft=True, assets=[] if holding == "empty" else [r.asset()], **change)
                    self.assertEqual(self.released(r.release(), r)[-1], self.edit(r))

    def test_a_published_release_that_isnt_the_approved_text_is_refused(self):
        cases = [("another body", dict(body="UNAPPROVED TEXT"), "its notes aren't the text of"),
                 ("no body", dict(body=None), "its notes aren't the text of"),
                 ("another title", dict(name="something else"), "its title is 'something else', not 'hayfind 1.2.3'"),
                 ("a pre-release", dict(prerelease=True), "it is marked a pre-release")]
        for what, change, said in cases:
            with self.subTest(what):
                self.r.forget_calls()
                self.r.seed(draft=False, assets=[self.r.asset()], **change)
                res = self.r.release()
                self.assertNotEqual(res.returncode, 0)
                self.assertIn("isn't the approved one: " + said, res.stderr)
                self.assertEqual([c for c in self.r.calls() if c.startswith("gh release")], [])

    def test_a_published_release_whose_notes_differ_in_line_endings_only_is_checked(self):
        text = self.r.notes.read_text()
        self.r.seed(draft=False, assets=[self.r.asset()], body=text.replace("\n", "  \r\n") + "\r\n")
        self.assertEqual(self.r.release().returncode, 0)
        self.assertEqual([c for c in self.r.calls() if c.startswith("gh release")], [])

    def test_a_published_release_is_only_checked(self):
        self.r.seed(draft=False, assets=[self.r.asset()])
        self.assertEqual(self.released(self.r.release()), [])

    def test_a_digest_is_checked_only_when_github_gives_one(self):
        for digest in ("none", "null"):
            with self.subTest(digest):
                r = Repo()
                self.addCleanup(r.close)
                res = r.release(STUB_DIGEST=digest)
                self.assertEqual(res.returncode, 0, res.stderr)

    def test_a_draft_holding_anything_else_is_refused(self):
        cases = [
            ("another asset", [self.r.asset(name="hayfind-1.2.3.tar.gz")]),
            ("the wheel and another", [self.r.asset(), self.r.asset(name="SHA256SUMS")]),
            ("another size", [self.r.asset(size=7)]),
            ("an unfinished upload", [self.r.asset(state="starter")]),
            ("another digest", [self.r.asset(digest="sha256:" + "0" * 64)]),
        ]
        for what, assets in cases:
            with self.subTest(what):
                self.r.forget_calls()
                self.r.seed(draft=True, assets=assets)
                res = self.r.release()
                self.assertNotEqual(res.returncode, 0)
                self.assertIn("delete that draft on GitHub", res.stderr)
                self.assertEqual([c for c in self.r.calls() if c.startswith(("gh release upload", "gh release edit",
                                                                                "gh release create"))], [])
                self.assertEqual(self.r.state()["draft"], True)

    def test_a_published_release_that_is_wrong_is_refused(self):
        cases = [
            ("not immutable", dict(draft=False, assets=[self.r.asset()], immutable=False), "isn't immutable"),
            ("another asset", dict(draft=False, assets=[self.r.asset(name="other.whl")]),
             "a published release can't change"),
            ("no asset", dict(draft=False, assets=[]), "a published release can't change"),
        ]
        for what, seed, said in cases:
            with self.subTest(what):
                self.r.forget_calls()
                self.r.seed(**seed)
                res = self.r.release()
                self.assertNotEqual(res.returncode, 0)
                self.assertIn(said, res.stderr)
                self.assertEqual([c for c in self.r.calls() if c.startswith("gh release")], [])

    def test_a_release_that_publishes_without_immutability_is_refused(self):
        res = self.r.release(STUB_RELEASE_IMMUTABLE=0)
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("isn't immutable", res.stderr)


class TestThePaths(Checks):
    def setUp(self):
        self.r = Repo()
        self.addCleanup(self.r.close)

    def test_relative_wheel_and_notes_reach_gh_as_absolute_paths(self):
        res = self.r.run(["scripts/release.sh", "1.2.3", "--wheel", "../dist/" + self.r.wheel.name,
                          "--notes-file", "../notes.md"])
        self.assertEqual(res.returncode, 0, res.stderr)
        calls = self.r.calls()
        self.assertIn("gh release upload v1.2.3 %s/../dist/%s --repo %s" % (self.r.repo, self.r.wheel.name, SLUG),
                      calls)
        self.assertIn("gh release create v1.2.3 --repo %s --verify-tag --draft --title hayfind 1.2.3 --notes-file "
                      "%s/../notes.md" % (SLUG, self.r.repo), calls)
        self.assertIn("gh release edit v1.2.3 --repo %s --draft=false --title hayfind 1.2.3 --notes-file "
                      "%s/../notes.md --prerelease=false" % (SLUG, self.r.repo), calls)
        self.assertEqual(self.r.state()["assets"][0]["name"], self.r.wheel.name)

    def test_a_run_from_another_folder_works(self):
        elsewhere = self.r.base / "elsewhere"
        elsewhere.mkdir()
        res = self.r.run([self.r.repo / "scripts" / "release.sh", "1.2.3", "--wheel", "../dist/" + self.r.wheel.name,
                          "--notes-file", "../notes.md"], cwd=elsewhere)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(self.r.g("rev-parse", "v1.2.3^{commit}"), self.r.g("rev-parse", "HEAD"))
        calls = self.r.calls()
        self.assertIn("gh release upload v1.2.3 %s/../dist/%s --repo %s" % (elsewhere, self.r.wheel.name, SLUG), calls)
        self.assertIn("gh release create v1.2.3 --repo %s --verify-tag --draft --title hayfind 1.2.3 --notes-file "
                      "%s/../notes.md" % (SLUG, elsewhere), calls)

    def test_a_copy_outside_its_checkout_is_refused_before_anything_is_read(self):
        # Started from inside a repository it could release, by a copy or a link that isn't that checkout's
        # scripts/release.sh: refused before any check reads anything.
        loose = self.r.base / "loose"
        loose.mkdir()
        shutil.copyfile(str(SCRIPT), str(loose / "release.sh"))
        linked = self.r.base / "bin"
        linked.mkdir()
        (linked / "release.sh").symlink_to(self.r.repo / "scripts" / "release.sh")
        at_top = self.r.repo / "release.sh"
        shutil.copyfile(str(SCRIPT), str(at_top))
        cases = [("a copy outside any checkout", loose / "release.sh", "isn't in one"),
                 ("a link on PATH", linked / "release.sh", "isn't in one"),
                 ("a copy elsewhere in the checkout", at_top, "isn't %s/scripts/release.sh" % self.r.repo)]
        for what, script, said in cases:
            with self.subTest(what):
                self.r.forget_calls()
                res = self.r.run([script, "1.2.3", "--wheel", self.r.wheel, "--notes-file", self.r.notes])
                self.assertRefused(self.r, res, said, not_reached=("helper", "git status", "gh ", "models-local"))


if __name__ == "__main__":
    unittest.main()
