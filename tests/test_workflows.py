"""The CI workflows and what they install (tests/test_release.py checks the release script).

* **Pinned actions.** Every action is pinned to a 40-hex commit SHA with its tag in a comment on the same line,
  so a moved tag can't change what runs; one action is pinned to one commit, and a commit always carries the same
  tag.
* **No expression in a script.** No ``run:`` script holds a ``${{ ... }}`` expression: a value reaches the shell
  only through ``env:``, so nothing a workflow is handed (a ref, a job's result) is ever pasted into a script.
* **No failure let off.** No job or step carries ``continue-on-error``, no step an ``if:`` or a ``shell:``, and no
  workflow or job a ``defaults:``, so every script runs under the runner's ``bash -e -o pipefail`` and a failing
  command fails its job; only ``ci-ok`` has an ``if:`` (``always()``). No job or step sets again a value the
  workflow's ``env:`` sets, and no script writes ``$GITHUB_ENV``, so the versions the tests read are the ones that
  run. Outside a script's Python documents, a line that could let a command fail without failing its step (``||``,
  ``&&``, ``if``, ``!``, ``set``, ``exit``, ``return``, ``trap``) either ends in ``|| { echo "..." >&2; exit 1; }``
  or is one of the lines listed here with the reason it is right; a ``&&`` line is its script's last.
* **A read-only token.** Every workflow's token is ``contents: read`` and no job asks for more, but the jobs
  ``WIDER_TOKENS`` lists, each reviewed and held to exactly what it lists: ``pypi-publish.yml``'s ``publish`` adds
  ``id-token: write``, the OIDC token PyPI's trusted publishing takes in place of a stored secret, and
  ``provenance.yml``'s ``attest`` adds exactly what an attestation needs (``id-token: write`` and
  ``attestations: write``). No workflow runs on ``pull_request_target``, reads a stored secret, or keeps the
  checkout's credentials.
* **macOS, both ends of the Python range.** Every test job runs on a macOS runner. The ``stdlib`` job runs the
  standard-library suite on ``/usr/bin/python3``, the interpreter the collector runs on; the ``venv`` job runs
  the venv suite on the newest Python ``pyproject.toml`` lists, as uv's own CPython build at the exact version
  ``hayfind setup`` gives the model venv (``setup.VENV_PYTHON_VERSION``), made with ``uv venv --managed-python``
  by a uv pinned to an exact version and filled with ``uv pip install`` under the constraints; the ``offline``
  job runs both suites under ``sandbox-exec`` with the network denied; ``ci-ok`` passes only when all three
  passed; it runs on ``ubuntu-latest``, as it checks nothing out and only compares their results. Each of the
  three runs its suite in parts, side by side (``strategy.matrix.part``, K/N for ``run-tests.sh --part``): all N of
  them, and one that fails stops no other.
* **The store check.** A venv test skips when the store extension can't load, and the runner counts a skip as a
  pass, so the ``venv`` and ``offline`` jobs prove right after their install that the venv loads sqlite-vec into
  SQLite, and on the exact version, before any test runs; the step is the two lines pinned here and nothing else.
* **The collector's programs come first, pinned.** Every job that runs tests installs Betterleaks and gitleaks (their
  release archives, checked against the SHA-256s the workflow pins, at the versions tests/conftest.py expects) and
  poppler (pdftotext, pdfinfo) before its tests, all in Homebrew's own folder, where hayfind finds them on a bare PATH
  too; the test profile's overlay names none of them, so tests/conftest.py writes in the ones the job installed.
* **gitleaks once more.** The ``gitleaks`` job runs every test file that takes its scanner from ``tests/_scanners.py``
  with gitleaks in Betterleaks' place (``_HAYFIND_TEST_SCANNER``), and only those; ``ci-ok`` waits for it too.
* **Every test file is in a suite**, by its name or its ``SUITE`` line, so a CI job runs it.
* **Exact versions.** ``scripts/test-constraints.txt`` pins every package the jobs install, exactly, and its pins
  for hayfind's own extras are ``pyproject.toml``'s.
* ``.gitattributes`` turns line-ending conversion off for every file, so a checkout is byte for byte the repo.
* **The install smoke test** (``install-smoke.yml``) runs only by hand, for a release tag that reaches the shell
  only through ``env:`` and is checked against ``vX.Y.Z`` before anything else runs. Its three jobs, each on
  ``macos-15`` and ``macos-latest`` with a timeout, check nothing out: two install the release's wheel from its
  GitHub release with ``uv tool install``, ``pypi`` installs hayfind by name from PyPI with README.md's own lines, uv
  from Homebrew included, then all take uv's PATH step (``uv tool update-shell``) as a new Terminal
  window would, check ``hayfind --version`` from a new login shell, then set up a temp home on the exact tier,
  run ``doctor``, collect one invented note and find it with an exact search, the same steps in all three. ``pinned``
  takes Betterleaks as the test jobs do (the same version and SHA-256) and their uv; ``homebrew`` takes
  ``brew install betterleaks poppler`` with Homebrew's formulae brought up to date, unpinned on purpose, and runs no
  test suite. The tag step, the version check and the two Python checks of doctor's and the search's output are
  pinned here by their exact text, and the tests run that text (never the workflow's) in a temp folder to show
  each one fails what it should.
* **The PyPI upload** (``pypi-publish.yml``) runs when a release is published, or by hand for a release tag, which
  reaches the shell only through ``env:`` and is checked against ``vX.Y.Z`` before anything else runs. Its one job,
  on ``ubuntu-24.04`` (the publish action runs only on Linux) in the environment ``pypi`` with a timeout, checks
  nothing out and builds nothing: it takes the wheel only from a published, immutable release that isn't a
  pre-release and carries that one asset, ``hayfind-X.Y.Z-py3-none-any.whl``, with a SHA-256 digest; downloads it
  alone into ``dist/`` and checks it against that digest; uploads ``dist/`` to PyPI itself with
  ``pypa/gh-action-pypi-publish``, by trusted publishing and with its attestation; then checks that PyPI lists that
  file alone for the version, with that SHA-256 and not yanked, and that PyPI's copy is byte for byte the
  release's. Its scripts are pinned here by their exact text, and the tests run their checks (never the
  workflow's text) in a temp folder to show each one fails what it should.
* **Build provenance** (``provenance.yml``) runs when a release is published, or by hand for a release tag, in two
  jobs, each with a timeout. ``rebuild``, on ``macos-15`` with a read-only token, checks the tag against ``vX.Y.Z``
  first (the tag reaches the shell only through ``env:``), checks out the tag, rebuilds the wheel there with
  ``uv build --wheel`` on uv's CPython at setup's exact version and with test.yml's uv, the build backend pinned
  exactly in ``pyproject.toml``, fetches the release's wheel from its download URL, prints the Python and zlib it ran
  on, and hands the wheel's name and SHA-256 on only when the two wheels have the same SHA-256. ``attest``, on
  ``ubuntu-24.04``, runs the attest action alone, on that name and SHA-256. The tag check, the build line, the
  download, the print and the comparison are pinned here by their exact text, and the tests run the tag check, the
  download (with a stand-in for curl) and the comparison in a temp folder to show each one fails what it should.
* **The runner's exits.** ``scripts/run-tests.sh`` refuses (exit 2) a file named outside ``--suite``, before it
  runs anything, and exits 1 when no file ran at all.

The workflows are read with a small reader of the YAML they are written in (block mappings and lists, plain and
quoted scalars, ``[a, b]`` lists and ``|`` scripts); it refuses anything else, so a workflow can't hide a step
from it. Standard library only: this file runs in both suites' interpreters.
"""
from __future__ import annotations

import ast
import hashlib
import json
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SUITE = "stdlib"

ROOT = Path(__file__).resolve().parents[1]
TESTS = ROOT / "tests"
WORKFLOWS = ROOT / ".github" / "workflows"
FILES = sorted(WORKFLOWS.glob("*.yml")) + sorted(WORKFLOWS.glob("*.yaml"))
CONSTRAINTS = ROOT / "scripts" / "test-constraints.txt"
RUNNER = ROOT / "scripts" / "run-tests.sh"

USES_LINE = re.compile(r"^\s*(?:-\s+)?uses:\s*(?P<ref>\S+)(?P<rest>.*)$")
PINNED = re.compile(r"^(?P<action>[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+(?:/[A-Za-z0-9_./-]+)?)@(?P<sha>[0-9a-f]{40})$")
TAG_COMMENT = re.compile(r"^\s+#\s*(?P<tag>v\d+(?:\.\d+){0,2})\s*$")
EXPECTED_JOBS = {"stdlib", "venv", "offline", "gitleaks", "ci-ok"}
SUITE_JOBS = ("stdlib", "venv", "offline")
VENV_JOBS = ("venv", "offline")
SMOKE = WORKFLOWS / "install-smoke.yml"
SMOKE_JOBS = {"pinned", "homebrew", "pypi"}
PYPI_JOB = "pypi"          # the one that installs from PyPI, with the README's own lines and Homebrew's uv
SMOKE_RUNNERS = ["macos-15", "macos-latest"]
PUBLISH = WORKFLOWS / "pypi-publish.yml"
PROVENANCE = WORKFLOWS / "provenance.yml"
# The jobs whose token may do more than read the repository, each with exactly what its token may do, reviewed:
# pypi-publish.yml's upload needs GitHub's OIDC token (id-token: write), which PyPI's trusted publishing takes in
# place of a stored secret; provenance.yml's attest job needs what signing and storing an attestation takes.
ATTEST_PERMISSIONS = {"contents": "read", "id-token": "write", "attestations": "write"}
WIDER_TOKENS = {("pypi-publish.yml", "publish"): {"contents": "read", "id-token": "write"},
                ("provenance.yml", "attest"): ATTEST_PERMISSIONS}

# install-smoke.yml's checks, by their exact text: a job's must equal these, and the tests run these, never the
# workflow's own text. The tag step's whole script:
TAG_LINE = (r'''[[ "$TAG" =~ ^v[0-9]+\.[0-9]+\.[0-9]+$ ]] || '''
            r'''{ echo "the tag input isn't a release tag (vX.Y.Z)" >&2; exit 1; }''')
# the PATH step's version check, on what a new login shell printed for `hayfind --version`:
PATH_CHECK = (r'''[ "$(printf '%s\n' "$out" | tail -n 1)" = "hayfind ${TAG#v}" ] || '''
              r'''{ echo "a new login shell doesn't run hayfind ${TAG#v}" >&2; exit 1; }''')
# the Python documents that judge doctor's output (argv: the JSON, the job's secret scanner, doctor's exit code) and the
# search's (argv: the JSON, the notes root, the note, the search's exit code):
DOCTOR_CHECK = '''import json, os, sys
d = json.load(open(sys.argv[1], encoding="utf-8"))
rows = d.get("checks") or []
for r in rows:
    if r.get("level") != "ok":
        print("%s %s: %s" % (r.get("level"), r.get("id"), (str(r.get("message")).splitlines() or [""])[0]))
failing = [str(r.get("id")) for r in rows if r.get("level") == "fail"]
if sys.argv[3] != "0" or d.get("ok") is not True or failing:
    sys.exit("doctor exited %s, ok %r, failing: %s" % (sys.argv[3], d.get("ok"), ", ".join(failing) or "none"))
tool = [r for r in rows if r.get("id") == "tool." + os.path.basename(sys.argv[2])]
if [(r.get("level"), r.get("message")) for r in tool] != [("ok", sys.argv[2])]:
    sys.exit("doctor's scanner isn't %s: %r" % (sys.argv[2], tool))
print("doctor: %d checks, none failing; %s" % (len(rows), sys.argv[2]))
'''
SEARCH_CHECK = '''import json, os, sys
d = json.load(open(sys.argv[1], encoding="utf-8"))
# a file's path is kept relative to its root
found = [os.path.realpath(os.path.join(sys.argv[2], r["path"])) for r in d.get("results") or [] if r.get("path")]
if sys.argv[4] != "0" or d.get("mode_used") != "exact" or os.path.realpath(sys.argv[3]) not in found:
    sys.exit("the exact search exited %s in mode %r and found %r" % (sys.argv[4], d.get("mode_used"), found))
print("the exact search found the note")
'''
# pypi-publish.yml's steps, by their exact text, which the tests run (never the workflow's): the tag step's whole
# script; the step that takes the release's wheel, the whole script, with its Python check of the release (argv: the
# release's JSON from GitHub's API, the tag), which prints the SHA-256 GitHub recorded for its one asset; and the
# step after the upload, the whole script, with its Python check of PyPI's JSON for the version (argv: the JSON, the
# wheel's name, its SHA-256), which prints where PyPI keeps the file.
PUBLISH_TAG = (r'''[[ "$TAG" =~ ^v[0-9]+\.[0-9]+\.[0-9]+$ ]] || '''
               r'''{ echo "the release's tag isn't vX.Y.Z" >&2; exit 1; }''')
RELEASE_CHECK = '''import json, re, sys
r = json.load(open(sys.argv[1], encoding="utf-8"))
tag = sys.argv[2]
wheel = "hayfind-%s-py3-none-any.whl" % tag[1:]
assets = r.get("assets") or []
names = [a.get("name") for a in assets]
problems = []
if r.get("tag_name") != tag:
    problems.append("the release's tag is %r, not %s" % (r.get("tag_name"), tag))
if r.get("draft") is not False or r.get("prerelease") is not False:
    problems.append("the release is a draft or a pre-release, or doesn't say")
if r.get("immutable") is not True:
    problems.append("the release isn't immutable")
if names != [wheel]:
    problems.append("the release carries %r, not %s alone" % (names, wheel))
asset = assets[0] if len(assets) == 1 else {}
digest = str(asset.get("digest"))
if asset.get("state") != "uploaded" or not re.fullmatch(r"sha256:[0-9a-f]{64}", digest):
    problems.append("the asset isn't uploaded with a SHA-256 digest (%r, %r)" % (asset.get("state"), digest))
if problems:
    sys.exit("; ".join(problems))
print(digest[len("sha256:"):])
'''
RELEASE_WHEEL = ('''wheel="hayfind-${TAG#v}-py3-none-any.whl"
gh api "repos/$GITHUB_REPOSITORY/releases/tags/$TAG" > "$RUNNER_TEMP/release.json"
/usr/bin/python3 -I - "$RUNNER_TEMP/release.json" "$TAG" > "$RUNNER_TEMP/release.sha256" <<'PY'
''' + RELEASE_CHECK + '''PY
want="$(cat "$RUNNER_TEMP/release.sha256")"
mkdir dist
curl -fsSL --retry 3 -o "dist/$wheel" "https://github.com/$GITHUB_REPOSITORY/releases/download/$TAG/$wheel"
[ "$(ls dist)" = "$wheel" ] || { echo "dist holds more than $wheel" >&2; exit 1; }
got="$(sha256sum "dist/$wheel" | cut -d ' ' -f 1)"
echo "the release records: $want"
echo "the downloaded wheel: $got"
[ "$got" = "$want" ] || { echo "the downloaded $wheel isn't the file the release records" >&2; exit 1; }
''')
PYPI_CHECK = '''import json, sys
d = json.load(open(sys.argv[1], encoding="utf-8"))
wheel, want = sys.argv[2], sys.argv[3]
files = d.get("urls") or []
names = [f.get("filename") for f in files]
if names != [wheel]:
    sys.exit("PyPI lists %r for this version, not %s alone" % (names, wheel))
f = files[0]
sha = (f.get("digests") or {}).get("sha256")
if sha != want:
    sys.exit("PyPI records %s with SHA-256 %r, not %s" % (wheel, sha, want))
url = str(f.get("url"))
if not (url.startswith("https://files.pythonhosted.org/") and url.endswith("/" + wheel)):
    sys.exit("PyPI's %s is at %r" % (wheel, url))
if f.get("yanked") is not False:
    sys.exit("PyPI's %s is yanked, or PyPI doesn't say" % wheel)
print(url)
'''
PYPI_COPY = ('''wheel="hayfind-${TAG#v}-py3-none-any.whl"
want="$(sha256sum "dist/$wheel" | cut -d ' ' -f 1)"
json_url="https://pypi.org/pypi/hayfind/${TAG#v}/json"
curl -fsS --retry 30 --retry-delay 10 --retry-all-errors -o "$RUNNER_TEMP/pypi.json" "$json_url"
/usr/bin/python3 -I - "$RUNNER_TEMP/pypi.json" "$wheel" "$want" > "$RUNNER_TEMP/pypi.url" <<'PY'
''' + PYPI_CHECK + '''PY
url="$(cat "$RUNNER_TEMP/pypi.url")"
mkdir "$RUNNER_TEMP/pypi"
curl -fsSL --retry 3 -o "$RUNNER_TEMP/pypi/$wheel" "$url"
echo "PyPI's copy: $(sha256sum "$RUNNER_TEMP/pypi/$wheel" | cut -d ' ' -f 1)"
cmp "dist/$wheel" "$RUNNER_TEMP/pypi/$wheel" || { echo "PyPI's $wheel isn't byte for byte the release's" >&2; exit 1; }
''')
# provenance.yml's checks, by their exact text, which the tests run (never the workflow's): the tag step's whole
# script; the rebuild's line, at the checked-out tag; the step that downloads the release's wheel, the whole script,
# so nothing puts the rebuilt wheel in its place; and the step that compares the rebuilt wheel with the
# release's, the whole script, which hands the wheel's name and SHA-256 on to the attest job only when they match;
# and the step before it, which prints the Python the rebuild ran on and the zlib its zipfile compressed with.
PROVENANCE_TAG = (r'''[[ "$TAG" =~ ^v[0-9]+\.[0-9]+\.[0-9]+$ ]] || '''
                  r'''{ echo "the release's tag isn't vX.Y.Z" >&2; exit 1; }''')
AT_THE_TAG = ('[ "$(git rev-parse HEAD)" = "$(git rev-parse "$TAG^{commit}")" ] || '
              '{ echo "the checkout isn\'t the release\'s tag" >&2; exit 1; }')
REBUILD = ('env -u SOURCE_DATE_EPOCH uv build --wheel --managed-python --python "$BUILD_PYTHON_VERSION" '
           '--out-dir "$REBUILT"')
FETCH_WHEEL = '''wheel="hayfind-${TAG#v}-py3-none-any.whl"
mkdir -p "$RELEASE"
curl -fsSL --retry 3 -o "$RELEASE/$wheel" "https://github.com/$GITHUB_REPOSITORY/releases/download/$TAG/$wheel"
'''
SAME_WHEEL = '''wheel="hayfind-${TAG#v}-py3-none-any.whl"
[ "$(ls "$REBUILT")" = "$wheel" ] || { echo "the rebuild didn't make $wheel alone" >&2; exit 1; }
rebuilt="$(shasum -a 256 "$REBUILT/$wheel" | cut -d ' ' -f 1)"
release="$(shasum -a 256 "$RELEASE/$wheel" | cut -d ' ' -f 1)"
echo "rebuilt at $TAG: $rebuilt"
echo "the release's: $release"
[ "$rebuilt" = "$release" ] || { echo "the wheel rebuilt at $TAG isn't the release's wheel" >&2; exit 1; }
[[ "$rebuilt" =~ ^[0-9a-f]{64}$ ]] || { echo "no SHA-256 to attest" >&2; exit 1; }
echo "wheel=$wheel" >> "$GITHUB_OUTPUT"
echo "digest=sha256:$rebuilt" >> "$GITHUB_OUTPUT"
'''
BUILT_ON = ('py="$(uv python find --managed-python "$BUILD_PYTHON_VERSION")"',
            '"$py" -I -c \'import platform, zlib; print("Python", platform.python_version(), "zlib", '
            'zlib.ZLIB_RUNTIME_VERSION)\'')
# test.yml's store check, the whole step: the store extension loaded into SQLite, then the exact version.
STORE_CHECK = (
    '"$VENV_PYTHON" -I -c \'import sys, sqlite3, numpy, sqlite_vec; c = sqlite3.connect(":memory:"); '
    'c.enable_load_extension(True); sqlite_vec.load(c); print(sys.version.split()[0], "sqlite", '
    'sqlite3.sqlite_version, "sqlite-vec", c.execute("select vec_version()").fetchone()[0], "numpy", '
    'numpy.__version__)\'',
    '[ "$("$VENV_PYTHON" -I -c \'import platform; print(platform.python_version())\')" = "$VENV_PYTHON_VERSION" ]')
# Script lines that let a command fail without failing their step, each with why that is right. Any other line
# that could (see MASKING) must end in `|| { echo "..." >&2; exit 1; }`, which fails the step.
HANDLED = {
    # the version check right after it judges what the new shell printed, error or not
    """out="$(fresh 'hayfind --version')" || true""",
    # only says whether hayfind was on a new shell's PATH before the PATH step; nothing depends on it
    """if fresh 'command -v hayfind' >/dev/null 2>&1; then echo "a new login shell finds hayfind before the PATH """
    """step"; fi""",
    # doctor's and the search's exit codes go to the Python checks after them, which fail on anything but 0
    'hayfind doctor --json > "$SMOKE/doctor.json" || rc=$?',
    '[ "$rc" = 0 ] || cat "$SMOKE/doctor.json"',
    'hayfind search --exact --json quillmarsh > "$SMOKE/search.json" || rc=$?',
    '[ "$rc" = 0 ] || cat "$SMOKE/search.json"',
    # stopping a server that isn't running is not a failure; the search's own check comes after it
    "hayfind server stop || true",
    # which of the two programs the job installed; none is an empty name, which the next line fails on
    'scanner="$(command -v betterleaks || command -v gitleaks)"',
    # ci-ok's verdict, its script's last line, so its status is the step's
    '[ "$STDLIB" = success ] && [ "$VENV" = success ] && [ "$OFFLINE" = success ] && [ "$GITLEAKS" = success ]',
}
MASKING = re.compile(r"\|\||&&|(?:^|[;{(]\s*)(?:if|while|until|set|exit|return|trap|!)(?:\s|$)")
FAILS_STEP = re.compile(r'^\{ echo "[^"]*" >&2; exit 1; \}$')
SETUP_PY = ROOT / "src" / "hayfind" / "setup.py"
CONFIG_PY = ROOT / "src" / "hayfind" / "config.py"
CONFTEST = TESTS / "conftest.py"
OVERLAY = TESTS / "fixtures" / "profile-test-overlay.json"
# What the step that installs the collector's programs must do, in its script's own words.
TOOL_STEP = ("https://github.com/$1/$1/releases/download/v$2/$1_$2_darwin_arm64.tar.gz",
             'echo "$3  $TOOLS/$1.tar.gz" | shasum -a 256 -c -',
             # where Homebrew puts them
             'install -m 0755 "$TOOLS/$1/$1" "/opt/homebrew/bin/$1"\n', '[ "$("/opt/homebrew/bin/$1" version)" = "$2" ]',
             'take betterleaks "$BETTERLEAKS_VERSION" "$BETTERLEAKS_SHA256"\n',
             'take gitleaks "$GITLEAKS_VERSION" "$GITLEAKS_SHA256"\n', "brew install poppler")
# install-smoke.yml's pinned job puts Betterleaks where only the PATH leads to it
SMOKE_TOOL_STEP = ('betterleaks_${BETTERLEAKS_VERSION}_darwin_arm64.tar.gz',
                   'echo "$BETTERLEAKS_SHA256  $archive" | shasum -a 256 -c -',
                   '[ "$("$TOOLS/bin/betterleaks" version)" = "$BETTERLEAKS_VERSION" ]', '>> "$GITHUB_PATH"',
                   "brew install poppler")


# --------------------------------------------------------------------------- a reader for the YAML written here
class Unsupported(ValueError):
    """YAML this reader doesn't take (anchors, aliases, tags, flow mappings, multi-line flow, other scalars)."""


_KEY = re.compile(r"""^(?P<key>[A-Za-z0-9_.-]+|"[^"]*"|'[^']*'):(?:\s+(?P<rest>.*))?$""")


def _strip_comment(s):
    """The scalar without a trailing ` # comment` (outside quotes)."""
    q = None
    for i, ch in enumerate(s):
        if q:
            if ch == q:
                q = None
        elif ch in "\"'":
            q = ch
        elif ch == "#" and (i == 0 or s[i - 1] in " \t"):
            return s[:i].rstrip()
    return s.rstrip()


def _scalar(raw):
    s = _strip_comment(raw.strip())
    if not s:
        return None
    if s[0] in "&*!" or s.startswith("{") or s in (">", ">-", "|+", ">+"):
        raise Unsupported("unsupported YAML: %r" % raw)
    if s[0] in "\"'":
        if len(s) < 2 or s[-1] != s[0]:
            raise Unsupported("an unclosed quote: %r" % raw)
        return s[1:-1]
    if s.startswith("["):
        if not s.endswith("]"):
            raise Unsupported("a flow list over more than one line: %r" % raw)
        inner = s[1:-1].strip()
        return [_scalar(x) for x in inner.split(",")] if inner else []
    return s


class _Reader(object):
    def __init__(self, text):
        if "\t" in text:
            raise Unsupported("a tab in YAML")
        self.raw = text.splitlines()
        self.i = 0

    def _cur(self):
        while self.i < len(self.raw):
            st = self.raw[self.i].strip()
            if st and not st.startswith("#"):
                if st == "---" or st.startswith(("%", "...")):
                    raise Unsupported("a document marker or directive")
                s = self.raw[self.i]
                return len(s) - len(s.lstrip(" ")), st
            self.i += 1
        return None

    def node(self, indent):
        cur = self._cur()
        if cur is None or cur[0] < indent:
            return None
        return self.seq(cur[0]) if cur[1] == "-" or cur[1].startswith("- ") else self.mapping(cur[0])

    def block_scalar(self, indent, style):
        self.i += 1
        lines, body_indent = [], None
        while self.i < len(self.raw):
            s = self.raw[self.i]
            if s.strip():
                ind = len(s) - len(s.lstrip(" "))
                if ind <= indent:
                    break
                body_indent = ind if body_indent is None else body_indent
                if ind < body_indent:
                    raise Unsupported("a script line indented less than its first line")
                lines.append(s[body_indent:])
            else:
                lines.append("")
            self.i += 1
        while lines and not lines[-1]:
            lines.pop()
        return "\n".join(lines) + ("" if style == "|-" else "\n")

    def mapping(self, indent):
        out = {}
        while True:
            cur = self._cur()
            if cur is None or cur[0] < indent:
                return out
            ind, content = cur
            if ind > indent or content.startswith("- ") or content == "-":
                raise Unsupported("line %d: a value where a key belongs" % (self.i + 1))
            m = _KEY.match(content)
            if not m:
                raise Unsupported("line %d: not a key: value line" % (self.i + 1))
            key = m.group("key").strip("\"'")
            if key in out:
                raise Unsupported("line %d: the key %r twice" % (self.i + 1, key))
            rest = _strip_comment(m.group("rest") or "")
            if rest in ("|", "|-"):
                out[key] = self.block_scalar(ind, rest)
                continue
            self.i += 1
            if rest:
                out[key] = _scalar(rest)
                continue
            nxt = self._cur()
            if nxt is not None and (nxt[0] > ind or (nxt[0] == ind and (nxt[1] == "-" or nxt[1].startswith("- ")))):
                out[key] = self.node(nxt[0])
            else:
                out[key] = None

    def seq(self, indent):
        out = []
        while True:
            cur = self._cur()
            if cur is None or cur[0] < indent:
                return out
            ind, content = cur
            if ind > indent:
                raise Unsupported("line %d: indented past its list" % (self.i + 1))
            if not (content == "-" or content.startswith("- ")):
                return out
            item = content[1:].strip()
            if not item:
                self.i += 1
                out.append(self.node(ind + 1))
            elif _KEY.match(_strip_comment(item)) or _KEY.match(item):
                self.raw[self.i] = " " * (ind + 2) + item          # the item's first key, where its others sit
                out.append(self.mapping(ind + 2))
            else:
                self.i += 1
                out.append(_scalar(item))


def load(text):
    """The workflow as dicts, lists and strings (every scalar stays a string; the key `on` stays "on")."""
    r = _Reader(text)
    data = r.node(0)
    if r._cur() is not None:
        raise Unsupported("line %d: left over after the document" % (r.i + 1))
    return data


def uses_lines(files=None):
    """(workflow, line number, ref, rest of the line) for every `uses:` line, read as text."""
    out = []
    for path in (FILES if files is None else files):
        for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            m = USES_LINE.match(line)
            if m:
                out.append((path.name, n, m.group("ref").strip("'\""), m.group("rest")))
    return out


def pin_problems(lines):
    problems = []
    for name, n, ref, rest in lines:
        if ref.startswith("./"):                          # an action in this repo: the checkout pins it
            continue
        if not PINNED.match(ref):
            problems.append("%s:%d: %s isn't pinned to a 40-hex commit SHA" % (name, n, ref))
        elif not TAG_COMMENT.match(rest):
            problems.append("%s:%d: %s needs its tag in a comment (# vX.Y.Z)" % (name, n, ref))
    return problems


def workflow(path):
    data = load(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("jobs"), dict):
        raise AssertionError("%s has no jobs" % path.name)
    return data


def steps(wf):
    return [s for job in wf["jobs"].values() for s in (job.get("steps") or [])]


def suite_of(path):
    """A test file's suite, by the rule tests/conftest.py and scripts/run-tests.sh share."""
    if path.name.startswith("test_s_"):
        return "stdlib"
    if path.name.startswith("test_v_"):
        return "venv"
    m = re.search(r'^SUITE = "(stdlib|venv)"[ \t]*(#.*)?$', path.read_text(encoding="utf-8"), re.M)
    return m.group(1) if m else ""


def newest_python():
    text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    found = re.findall(r'"Programming Language :: Python :: (3\.\d+)"', text)
    return max(found, key=lambda v: tuple(int(x) for x in v.split(".")))


def pinned_requirements(text):
    """{name: version} of every `name==version` line (markers allowed), and the lines that aren't exact pins."""
    pins, loose = {}, []
    for ln in text.splitlines():
        ln = ln.split("#", 1)[0].strip()
        if not ln:
            continue
        req = ln.split(";", 1)[0].strip()
        m = re.match(r"^([A-Za-z0-9_.-]+)(?:\[[^\]]*\])?==([0-9][0-9A-Za-z.+-]*)$", req)
        if not m:
            loose.append(ln)
            continue
        pins.setdefault(m.group(1).lower().replace("_", "-"), set()).add(m.group(2))
    return pins, loose


def extra_pins(name):
    text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    m = (re.search(r"^%s = \[([^\n]*)\]$" % re.escape(name), text, re.M)          # on one line
         or re.search(r"^%s = \[\n(.*?)^\]" % re.escape(name), text, re.S | re.M))   # one item a line
    items = re.findall(r'"([^"]+)"', m.group(1)) if m else []
    return pinned_requirements("\n".join(items))


def setup_python_version():
    """setup.py's VENV_PYTHON_VERSION, the CPython the model venv runs on (read as text: nothing is imported)."""
    m = re.search(r'^VENV_PYTHON_VERSION = "([0-9]+\.[0-9]+\.[0-9]+)"', SETUP_PY.read_text(encoding="utf-8"), re.M)
    return m.group(1) if m else None


def uses_of(step, action):
    return str(step.get("uses", "")).split("@", 1)[0] == action


def uv_versions(steps_):
    return [str((s.get("with") or {}).get("version")) for s in steps_ if uses_of(s, "astral-sh/setup-uv")]


def heredocs(run, tag="PY"):
    """The bodies of the `<<'PY'` documents in a run script."""
    return re.findall(r"<<'%s'\n(.*?)^%s$" % (tag, tag), run, re.S | re.M)


def shell_lines(run):
    """A run script's lines the shell reads, stripped: no blank or comment line, and no body of a Python document
    (a line running python that ends in `<<'TAG'`, up to the line `TAG`)."""
    out, end = [], None
    for ln in run.splitlines():
        st = ln.strip()
        if end is not None:
            end = None if st == end else end
            continue
        if st and not st.startswith("#"):
            out.append(st)
        m = re.search(r"(?<!<)<<'(\w+)'$", st)
        if m and "python" in st:
            end = m.group(1)
    return out


def masking_problems(run):
    """The lines of a run script that could let a command fail without failing the step, and aren't allowed to."""
    lines = shell_lines(run)
    last = len(lines) - 1
    problems = []
    for i, ln in enumerate(lines):
        if not MASKING.search(ln):
            continue
        if ln in HANDLED:
            if "&&" in ln and i != last:
                problems.append("not its script's last line: " + ln)
            continue
        head, sep, tail = ln.rpartition(" || ")
        if sep and FAILS_STEP.match(tail) and not MASKING.search(head) and ";" not in head:
            continue
        problems.append(ln)
    return problems


def token_problems(name, wf):
    """What the workflow `name` lets a token do beyond reading the repository, unless WIDER_TOKENS lists that job with
    exactly those permissions."""
    problems = []
    if wf.get("permissions") != {"contents": "read"}:
        problems.append("%s: the workflow's token isn't contents: read" % name)
    for job_id, job in (wf.get("jobs") or {}).items():
        perms = job.get("permissions")
        if (name, job_id) in WIDER_TOKENS:
            if perms != WIDER_TOKENS[(name, job_id)]:
                problems.append("%s job %s: its token isn't exactly %r" % (name, job_id, WIDER_TOKENS[(name, job_id)]))
            continue
        if perms is None:
            continue
        if not isinstance(perms, dict):
            problems.append("%s job %s: permissions wider than contents: read" % (name, job_id))
            continue
        wider = {k: v for k, v in perms.items() if v != "none" and not (k == "contents" and v == "read")}
        if wider:
            problems.append("%s job %s asks for more than contents: read: %r" % (name, job_id, wider))
    return problems


def run_bash(script, cwd, **env):
    """`script` as a step runs it (bash -e -o pipefail), in `cwd`, with `cwd` as HOME and only /usr/bin:/bin."""
    e = {"PATH": "/usr/bin:/bin", "HOME": cwd}
    e.update(env)
    return subprocess.run(["/bin/bash", "--noprofile", "--norc", "-e", "-o", "pipefail", "-c", script], cwd=cwd,
                          env=e, capture_output=True, text=True, timeout=30)


# --------------------------------------------------------------------------- the tests
class TestPins(unittest.TestCase):
    def test_the_workflows_are_the_tests_the_install_smoke_test_the_pypi_upload_and_build_provenance(self):
        self.assertEqual({p.name for p in FILES},
                         {"test.yml", "install-smoke.yml", "pypi-publish.yml", "provenance.yml"})

    def test_every_action_is_pinned_to_a_commit_with_its_tag_in_a_comment(self):
        lines = uses_lines()
        self.assertTrue(lines)
        self.assertEqual(pin_problems(lines), [])

    def test_one_commit_per_action_and_one_tag_per_commit(self):
        actions, tags = {}, {}
        for _name, _n, ref, rest in uses_lines():
            m, c = PINNED.match(ref), TAG_COMMENT.match(rest)
            if m and c:
                actions.setdefault(m.group("action"), set()).add(m.group("sha"))
                tags.setdefault(m.group("sha"), set()).add(c.group("tag"))
        self.assertEqual({a: s for a, s in actions.items() if len(s) > 1}, {}, "an action pinned to two commits")
        self.assertEqual({s: t for s, t in tags.items() if len(t) > 1}, {}, "a commit carrying two tags")

    def test_the_pin_rule_catches_what_it_is_for(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            wf = Path(d) / "x.yml"
            wf.write_text("steps:\n  - uses: actions/checkout@v7\n  - uses: actions/cache@" + "a" * 40 + "\n"
                          "  - uses: actions/cache@" + "a" * 40 + " # v4.3.0\n  - uses: ./local\n", encoding="utf-8")
            self.assertEqual(pin_problems(uses_lines([wf])), [
                "x.yml:2: actions/checkout@v7 isn't pinned to a 40-hex commit SHA",
                "x.yml:3: actions/cache@" + "a" * 40 + " needs its tag in a comment (# vX.Y.Z)"])

    def test_the_text_scan_sees_every_uses_the_reader_holds(self):
        for path in FILES:
            wf = workflow(path)
            parsed = [str(s["uses"]) for s in steps(wf) if "uses" in s]
            parsed += [str(j["uses"]) for j in wf["jobs"].values() if "uses" in j]
            scanned = [ref for name, _n, ref, _rest in uses_lines() if name == path.name]
            self.assertEqual(sorted(parsed), sorted(scanned), path.name)


class TestSafety(unittest.TestCase):
    def test_no_run_script_holds_an_expression(self):
        for path in FILES:
            for job_id, job in workflow(path)["jobs"].items():
                for step in job.get("steps") or []:
                    self.assertNotIn("${{", str(step.get("run", "")),
                                     "%s job %s, step %s: pass the value through env:" % (
                                         path.name, job_id, step.get("name") or step.get("uses")))

    def test_no_job_or_step_is_let_off_a_failure(self):
        for path in FILES:
            wf = workflow(path)
            code = "\n".join(l for l in path.read_text(encoding="utf-8").splitlines() if not l.lstrip().startswith("#"))
            self.assertNotIn("continue-on-error", code, path.name)
            self.assertNotIn("GITHUB_ENV", code, "%s: a script sets a value for the steps after it" % path.name)
            self.assertNotIn("defaults", wf, "%s: every script runs under the runner's bash -e" % path.name)
            top = set(wf.get("env") or {})
            for job_id, job in wf["jobs"].items():
                where = "%s job %s" % (path.name, job_id)
                self.assertNotIn("defaults", job, where)
                self.assertNotIn("continue-on-error", job, where)
                if "if" in job:
                    self.assertEqual((path.name, job_id, job["if"]), ("test.yml", "ci-ok", "always()"), where)
                self.assertEqual(sorted(top & set(job.get("env") or {})), [], "%s sets a workflow value again" % where)
                for step in job.get("steps") or []:
                    at = "%s, step %s" % (where, step.get("name") or step.get("uses"))
                    for key in ("if", "shell", "continue-on-error"):
                        self.assertNotIn(key, step, at)
                    self.assertEqual(sorted(top & set(step.get("env") or {})), [],
                                     "%s sets a workflow value again" % at)

    def test_no_script_line_lets_a_command_fail_unless_it_is_listed(self):
        seen = set()
        for path in FILES:
            for step in steps(workflow(path)):
                run = str(step.get("run", ""))
                self.assertEqual(masking_problems(run), [], "%s, step %s" % (path.name, step.get("name")))
                seen.update(ln for ln in shell_lines(run) if ln in HANDLED)
        self.assertEqual(sorted(HANDLED - seen), [], "a listed line no workflow has any more")

    def test_the_masking_rule_catches_what_it_is_for(self):
        for run in ("hayfind collect --json || true\n", "a\nfalse && true\nb\n", "if false; then :; fi\n", "set +e\n",
                    "exit 0\n", "! false\n", "x=$(false) || :\n", '[ 1 = 2 ] || { echo "no" >&2; }\n',
                    '[ 1 = 2 ] || true || { echo "no" >&2; exit 1; }\n', "trap 'exit 0' ERR\n",
                    "/usr/bin/python3 - <<'PY' || true\nprint(1)\nPY\n",
                    "a\n%s\nb\n" % [h for h in HANDLED if "&&" in h][0]):
            with self.subTest(run=run):
                self.assertNotEqual(masking_problems(run), [])
        for run in ('[ "$x" = y ] || { echo "not y" >&2; exit 1; }\n', "# a || b\necho ok\n",
                    "/usr/bin/python3 - a <<'PY'\nif x or y:\n    sys.exit(1)\nPY\necho done\n"):
            with self.subTest(run=run):
                self.assertEqual(masking_problems(run), [])

    def test_every_token_is_read_only_but_the_reviewed_exceptions(self):
        for path in FILES:
            self.assertEqual(token_problems(path.name, workflow(path)), [], path.name)
        for name, job_id in WIDER_TOKENS:
            self.assertIn(job_id, workflow(WORKFLOWS / name)["jobs"], "a listed job no workflow has any more")

    def test_the_token_rule_catches_what_it_is_for(self):
        job = {"permissions": {"contents": "read", "id-token": "write"}}
        self.assertEqual(token_problems("pypi-publish.yml", {"permissions": {"contents": "read"},
                                                             "jobs": {"publish": job}}), [])
        for why, name, wf in (
                ("the job in another workflow", "test.yml", {"permissions": {"contents": "read"},
                                                             "jobs": {"publish": job}}),
                ("another job of the workflow", "pypi-publish.yml", {"permissions": {"contents": "read"},
                                                                     "jobs": {"publish": job, "check": job}}),
                ("the whole workflow", "pypi-publish.yml", {"permissions": job["permissions"],
                                                            "jobs": {"publish": job}}),
                ("no workflow permissions", "test.yml", {"jobs": {}}),
                ("more than listed", "pypi-publish.yml", {"permissions": {"contents": "read"}, "jobs": {"publish": {
                    "permissions": dict(job["permissions"], attestations="write")}}}),
                ("contents: write", "pypi-publish.yml", {"permissions": {"contents": "read"}, "jobs": {"publish": {
                    "permissions": dict(job["permissions"], contents="write")}}}),
                ("write-all", "pypi-publish.yml", {"permissions": {"contents": "read"},
                                                   "jobs": {"publish": {"permissions": "write-all"}}}),
                ("less than listed", "pypi-publish.yml", {"permissions": {"contents": "read"},
                                                          "jobs": {"publish": {}}}),
                ("an unlisted job", "test.yml", {"permissions": {"contents": "read"},
                                                 "jobs": {"stdlib": {"permissions": {"id-token": "write"}}}})):
            with self.subTest(why=why):
                self.assertNotEqual(token_problems(name, wf), [])

    def test_no_pull_request_target_secrets_or_kept_credentials(self):
        for path in FILES:
            text = "\n".join(l for l in path.read_text(encoding="utf-8").splitlines()
                             if not l.lstrip().startswith("#"))
            self.assertNotIn("pull_request_target", text, path.name)
            self.assertNotIn("secrets.", text, "%s reads a stored secret" % path.name)
            for step in steps(workflow(path)):
                if str(step.get("uses", "")).startswith("actions/checkout"):
                    self.assertEqual((step.get("with") or {}).get("persist-credentials"), "false",
                                     "%s: the checkout keeps its token" % path.name)

    def test_every_file_checks_out_byte_for_byte(self):
        rules = [ln.split("#", 1)[0].split() for ln in
                 (ROOT / ".gitattributes").read_text(encoding="utf-8").splitlines()]
        self.assertIn(["*", "-text"], rules)


class TestJobs(unittest.TestCase):
    def setUp(self):
        self.wf = workflow(WORKFLOWS / "test.yml")
        self.jobs = self.wf["jobs"]

    def run_lines(self, job):
        return "\n".join(str(s.get("run", "")) for s in self.jobs[job].get("steps") or [])

    def env_of(self, job):
        out = {}
        for s in self.jobs[job].get("steps") or []:
            out.update(s.get("env") or {})
        return out

    def test_the_jobs(self):
        self.assertEqual(set(self.jobs), EXPECTED_JOBS)
        self.assertIn("push", self.wf["on"])
        self.assertIn("pull_request", self.wf["on"])

    def test_every_job_runs_on_macos(self):
        for job_id, job in self.jobs.items():
            if job_id == "ci-ok":
                # ci-ok only compares the other jobs' results: no checkout, no action, so any runner will do
                self.assertEqual(job.get("runs-on"), "ubuntu-latest", job_id)
                self.assertEqual([s for s in job.get("steps") or [] if "uses" in s], [], job_id)
            else:
                self.assertTrue(str(job.get("runs-on", "")).startswith("macos-"), job_id)
            self.assertTrue(str(job.get("timeout-minutes", "")).isdigit(), "%s has no timeout" % job_id)

    def test_the_suite_jobs_run_every_part_and_none_stops_another(self):
        for job in SUITE_JOBS:
            st = self.jobs[job].get("strategy") or {}
            self.assertEqual(sorted(st), ["fail-fast", "matrix"], job)
            self.assertEqual(str(st["fail-fast"]).lower(), "false", job)
            self.assertEqual(sorted(st["matrix"]), ["part"], job)
            parts = [str(p) for p in st["matrix"]["part"]]
            self.assertEqual(parts, ["%d/%d" % (k + 1, len(parts)) for k in range(len(parts))], job)
            self.assertEqual(self.env_of(job).get("PART"), "${{ matrix.part }}", job)

    def test_the_stdlib_job_runs_the_stdlib_suite_on_the_system_python(self):
        run = self.run_lines("stdlib")
        self.assertIn("/usr/bin/python3 -m venv", run)
        self.assertIn('bash scripts/run-tests.sh --suite stdlib --part "$PART"', run)
        self.assertTrue(self.env_of("stdlib")["STDLIB_PYTHON"].endswith("/stdlib/bin/python"))

    def test_the_venv_job_runs_the_venv_suite_on_the_newest_python(self):
        want = setup_python_version()
        self.assertIsNotNone(want, "src/hayfind/setup.py names no VENV_PYTHON_VERSION")
        self.assertEqual(self.wf["env"].get("VENV_PYTHON_VERSION"), want, "the model venv's CPython, exactly")
        self.assertEqual(".".join(want.split(".")[:2]), newest_python())
        run = self.run_lines("venv")
        self.assertIn('bash scripts/run-tests.sh --suite venv --part "$PART"', run)
        self.assertIn("numpy sqlite-vec", run)

    def test_the_venv_jobs_make_their_venv_with_uv_on_its_own_cpython(self):
        for job in VENV_JOBS:
            steps_ = self.jobs[job]["steps"]
            self.assertEqual([s for s in steps_ if str(s.get("uses", "")).startswith("actions/setup-python")], [], job)
            uv = [i for i, s in enumerate(steps_) if uses_of(s, "astral-sh/setup-uv")]
            install = [i for i, s in enumerate(steps_) if s.get("name") == "Install"]
            self.assertEqual((len(uv), len(install)), (1, 1), job)
            self.assertLess(uv[0], install[0], job)
            self.assertRegex(uv_versions(steps_)[0], r"^\d+\.\d+\.\d+$", "%s pins uv to an exact version" % job)
            step = steps_[install[0]]
            self.assertTrue(str((step.get("env") or {}).get("VENV", "")).endswith("/venv"), job)
            lines = str(step["run"]).splitlines()
            self.assertIn('uv venv --managed-python --python "$VENV_PYTHON_VERSION" "$VENV"', lines, job)
            self.assertIn('uv pip install --python "$VENV/bin/python" -c scripts/test-constraints.txt pytest numpy '
                          'sqlite-vec', lines, job)
            for ln in lines:                         # pip and venv only for the /usr/bin/python3 venv
                if " -m pip " in ln or " -m venv " in ln:
                    self.assertTrue(ln.startswith(("/usr/bin/python3 -m venv ", '"$STDLIB/bin/python" -m pip ')),
                                    "%s: %s" % (job, ln))

    def test_the_venv_jobs_prove_the_store_extension_loads_before_their_tests(self):
        for job in VENV_JOBS:
            steps_ = self.jobs[job]["steps"]
            install = [i for i, s in enumerate(steps_) if s.get("name") == "Install"][0]
            tests = [i for i, s in enumerate(steps_) if "scripts/run-tests.sh" in str(s.get("run", ""))]
            self.assertEqual(len(tests), 1, job)
            check = steps_[install + 1]
            self.assertLess(install + 1, tests[0], "%s: the store check comes right after Install" % job)
            py = str((check.get("env") or {}).get("VENV_PYTHON", ""))
            self.assertTrue(py.endswith("/venv/bin/python"), job)
            self.assertEqual((steps_[tests[0]].get("env") or {}).get("VENV_PYTHON"), py,
                             "%s: the check checks the interpreter the tests run on" % job)
            self.assertEqual(str(check["run"]).strip().splitlines(), list(STORE_CHECK),
                             "%s: the store check is its two lines and nothing else" % job)
        # What the two lines do: the venv's own Python, isolated, loads the extension into SQLite with nothing that
        # could skip a call; then the exact version, compared with the workflow's.
        words = shlex.split(STORE_CHECK[0])
        self.assertEqual(words[:3], ["$VENV_PYTHON", "-I", "-c"])
        self.assertEqual(len(words), 4)
        tree = ast.parse(words[3])
        imported = {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
        self.assertLessEqual({"sqlite3", "numpy", "sqlite_vec"}, imported)
        self.assertEqual([type(n).__name__ for n in ast.walk(tree) if isinstance(n, (ast.Try, ast.If, ast.IfExp))], [])
        for part in ('sqlite3.connect(":memory:")', "c.enable_load_extension(True)", "sqlite_vec.load(c)"):
            self.assertIn(part, words[3])
        self.assertTrue(STORE_CHECK[1].startswith('[ "$("$VENV_PYTHON" -I -c '))
        self.assertTrue(STORE_CHECK[1].endswith(' = "$VENV_PYTHON_VERSION" ]'))
        self.assertIn("VENV_PYTHON_VERSION", self.wf["env"], "the workflow's env sets it, and no job sets it again")

    def test_the_offline_job_runs_both_suites_with_the_network_denied(self):
        run = self.run_lines("offline")
        self.assertIn('bash scripts/run-tests.sh --suite all --offline --part "$PART"', run)
        env = self.env_of("offline")
        self.assertTrue(env["STDLIB_PYTHON"].endswith("/stdlib/bin/python"))
        self.assertTrue(env["VENV_PYTHON"].endswith("/venv/bin/python"))
        rules = RUNNER.read_text(encoding="utf-8")
        self.assertIn("(deny network*)", rules)
        self.assertIn('(path-literal "/private/var/run/mDNSResponder")', rules)
        self.assertIn('/usr/bin/sandbox-exec -p "$offline_rules"', rules)

    def test_every_install_takes_the_constraints(self):
        for job_id in EXPECTED_JOBS - {"ci-ok"}:
            for ln in self.run_lines(job_id).splitlines():
                if " pip install" in ln:
                    self.assertIn("-c scripts/test-constraints.txt", ln, job_id)

    def test_the_gitleaks_job_runs_the_redactions_tests_with_gitleaks(self):
        steps_ = self.jobs["gitleaks"]["steps"]
        words = shlex.split(str(steps_[-1]["run"]).replace("\\\n", " "))
        self.assertEqual(words[:4], ["bash", "scripts/run-tests.sh", "--suite", "stdlib"])
        # with no name _scanners.SCANNER is Betterleaks everywhere, so a file left out would never see gitleaks
        self.assertEqual(words[4:], sorted(p.stem for p in TESTS.glob("test_*.py")
                                           if re.search(r"^import _scanners\b", p.read_text(encoding="utf-8"), re.M)))
        self.assertEqual(steps_[-1].get("env"), {"STDLIB_PYTHON": "${{ runner.temp }}/stdlib/bin/python",
                                                 "_HAYFIND_TEST_SCANNER": "gitleaks"})
        self.assertIn("/usr/bin/python3 -m venv", self.run_lines("gitleaks"))

    def test_ci_ok_passes_only_when_every_other_job_passed(self):
        ok = self.jobs["ci-ok"]
        others = EXPECTED_JOBS - {"ci-ok"}
        self.assertEqual(ok.get("if"), "always()")
        self.assertEqual(set(ok.get("needs") or []), others)
        env = self.env_of("ci-ok")
        run = self.run_lines("ci-ok")
        for job in others:
            var = [k for k, v in env.items() if v == "${{ needs.%s.result }}" % job]
            self.assertEqual(len(var), 1, "ci-ok reads %s's result once" % job)
            self.assertIn('[ "$%s" = success ]' % var[0], run)


class TestInstallSmoke(unittest.TestCase):
    """install-smoke.yml: a published release installed from its wheel on GitHub's macOS runners."""

    def setUp(self):
        self.text = SMOKE.read_text(encoding="utf-8")
        self.wf = workflow(SMOKE)
        self.jobs = self.wf["jobs"]
        self.tests_wf = workflow(WORKFLOWS / "test.yml")

    def steps(self, job):
        return self.jobs[job].get("steps") or []

    def after_tools(self, job):
        """The job's steps from the install on; all jobs share those after it."""
        steps_ = self.steps(job)
        at = [i for i, s in enumerate(steps_) if "uv tool install" in str(s.get("run", ""))]
        self.assertEqual(len(at), 1, job)
        return steps_[at[0]:]

    def test_it_runs_only_by_hand_for_a_tag(self):
        self.assertEqual(set(self.wf["on"]), {"workflow_dispatch"})
        inputs = (self.wf["on"]["workflow_dispatch"] or {}).get("inputs") or {}
        self.assertEqual(set(inputs), {"tag"})
        self.assertEqual((inputs["tag"].get("required"), inputs["tag"].get("type")), ("true", "string"))

    def test_the_file_wide_rules_cover_it(self):
        self.assertIn(SMOKE, FILES)                  # TestPins and TestSafety read every file in FILES
        self.assertEqual(self.wf.get("permissions"), {"contents": "read"})
        self.assertEqual(sorted(j for j, job in self.jobs.items() if "permissions" in job), [])
        self.assertEqual((self.wf.get("env") or {}).get("HOMEBREW_NO_ANALYTICS"), "1")

    def test_the_tag_reaches_the_shell_only_through_env_after_its_pattern(self):
        code = [ln.strip() for ln in self.text.splitlines() if not ln.lstrip().startswith("#")]
        self.assertEqual([ln for ln in code if "inputs." in ln or "github.event" in ln],
                         ["TAG: ${{ inputs.tag }}"] * len(SMOKE_JOBS))
        for job in SMOKE_JOBS:
            self.assertEqual((self.jobs[job].get("env") or {}).get("TAG"), "${{ inputs.tag }}", job)
            first = self.steps(job)[0]
            self.assertNotIn("uses", first, "%s: nothing runs before the tag is checked" % job)
            self.assertEqual(str(first.get("run", "")).strip(), TAG_LINE,
                             "%s checks the tag first, and only that" % job)
            for s in self.steps(job):
                self.assertNotIn("TAG", s.get("env") or {}, "%s: TAG comes from the job's env only" % job)

    def test_the_tag_check_takes_release_tags_only(self):
        with tempfile.TemporaryDirectory(prefix="hf-wf-") as d:
            for tag, rc in (("v0.1.0", 0), ("v12.3.45", 0), ("v0.1", 1), ("0.1.0", 1), ("V0.1.0", 1),
                            ("v0.1.0-rc1", 1), ("v0.1.0;id", 1), ("v0.1.0 ", 1), ("v0.1.0\nv0.2.0", 1), ("", 1)):
                with self.subTest(tag=tag):
                    r = run_bash(TAG_LINE, d, TAG=tag)
                    self.assertEqual(r.returncode, rc, r.stderr)

    def test_the_version_check_takes_the_tags_version_only(self):
        for job in SMOKE_JOBS:
            self.assertIn(PATH_CHECK, str(self.after_tools(job)[1]["run"]).splitlines(), job)
        with tempfile.TemporaryDirectory(prefix="hf-wf-") as d:
            for out, rc in (("hayfind 0.1.0", 0), ("a shell warning\nhayfind 0.1.0", 0), ("hayfind 0.1.1", 1),
                            ("hayfind 0.1.0\na shell warning", 1), ("hayfind 0.1.0 ", 1), ("hayfind 10.1.0", 1),
                            ("", 1)):
                with self.subTest(out=out):
                    r = run_bash('out="$OUT"\n' + PATH_CHECK, d, TAG="v0.1.0", OUT=out)
                    self.assertEqual(r.returncode, rc, r.stderr)

    def test_its_jobs_run_on_both_macos_runners_with_a_timeout(self):
        self.assertEqual(set(self.jobs), SMOKE_JOBS)
        for job_id, job in self.jobs.items():
            self.assertEqual(job.get("runs-on"), "${{ matrix.os }}", job_id)
            st = job.get("strategy") or {}
            self.assertEqual(st.get("matrix"), {"os": SMOKE_RUNNERS}, job_id)
            self.assertEqual(st.get("fail-fast"), "false", "%s: one runner's failure doesn't stop the other" % job_id)
            t = str(job.get("timeout-minutes", ""))
            self.assertTrue(t.isdigit() and 0 < int(t) <= 60, "%s needs a timeout of an hour or less" % job_id)

    def test_it_checks_nothing_out_and_sets_uv_up_as_the_test_jobs_do(self):
        refs = [ref for _name, _n, ref, _rest in uses_lines([SMOKE])]
        self.assertEqual(len(refs), len(SMOKE_JOBS) - 1)
        self.assertEqual([r for r in refs if not r.startswith("astral-sh/setup-uv@")], [],
                         "no checkout and no other action: nothing of the repo runs")
        test_refs = {ref for _name, _n, ref, _rest in uses_lines([WORKFLOWS / "test.yml"])
                     if ref.startswith("astral-sh/setup-uv@")}
        self.assertEqual(set(refs), test_refs)
        for job_id, job in self.jobs.items():
            uv = [s for s in job.get("steps") or [] if uses_of(s, "astral-sh/setup-uv")]
            self.assertEqual([(s.get("with") or {}).get("enable-cache") for s in uv], ["false"] * (job_id != PYPI_JOB),
                             "%s: uv starts with no cache, as a stranger's does" % job_id)
            self.assertNotIn("scripts/", "\n".join(str(x.get("run", "")) for x in job.get("steps") or []), job_id)

    def test_both_jobs_install_the_releases_wheel_and_smoke_it_the_same_way(self):
        self.assertEqual(self.after_tools("pinned"), self.after_tools("homebrew"))
        install, path, smoke = self.after_tools("pinned")
        home = re.search(r'^Homepage = "(https://github\.com/[^"]+)"$',
                         (ROOT / "pyproject.toml").read_text(encoding="utf-8"), re.M).group(1)
        self.assertEqual(install["run"].strip(), 'uv tool install --python %s "%s/releases/download/$TAG/'
                         'hayfind-${TAG#v}-py3-none-any.whl"' % (newest_python(), home))
        run = path["run"]
        for part in ('env -i HOME="$HOME" USER="$USER" SHELL=/bin/zsh PATH=/usr/bin:/bin:/usr/sbin:/sbin '
                     'UV_TOOL_BIN_DIR="$bin" "$uv" tool update-shell',
                     "/bin/zsh -lic", "fresh 'hayfind --version'", '= "hayfind ${TAG#v}" ]',
                     'echo "$bin" >> "$GITHUB_PATH"'):
            self.assertIn(part, run)
        self.assertLess(run.index("tool update-shell"), run.index("fresh 'hayfind --version'"))

    def test_the_pypi_job_installs_with_the_readmes_own_lines(self):
        import _plugin_checks as P          # README.md's uv lines
        readme = P.fenced_lines((ROOT / "README.md").read_text(encoding="utf-8"))
        tools, install = self.steps(PYPI_JOB)[1], self.after_tools(PYPI_JOB)[0]
        self.assertEqual(install["run"].strip(), P.BY_NAME)
        first = str(tools["run"]).splitlines()[0]
        at = readme.index(first)
        self.assertEqual((first, readme[at + 1]), ("brew install uv betterleaks poppler", P.BY_NAME))
        self.assertEqual(self.after_tools(PYPI_JOB)[1:], self.after_tools("pinned")[1:])
        self.assertEqual(len(self.steps(PYPI_JOB)), 5, "the tag, the tools, the install, the PATH step and the smoke")

    def test_the_smoke_sets_up_the_exact_tier_then_checks_collects_and_searches(self):
        run = self.after_tools("pinned")[2]["run"]
        config = CONFIG_PY.read_text(encoding="utf-8")
        tier0 = re.search(r'^TIERS = \("(\w+)"', config, re.M).group(1)
        self.assertEqual(tier0, "exact", "config.TIERS starts with the tier that runs no model")
        prof = re.findall(r"""^echo '(\{.*\})' > "\$SMOKE/home/\.config/hayfind/profile\.json"$""", run, re.M)
        self.assertEqual(len(prof), 1)
        self.assertEqual(json.loads(prof[0]), {"contract": re.search(r'^CONTRACT = "(\w+)"', config, re.M).group(1),
                                               "contract_version": int(re.search(r"^CONTRACT_VERSION = (\d+)$",
                                                                                 config, re.M).group(1)),
                                               "tier": tier0})
        self.assertIn('export HOME="$SMOKE/home" HAYFIND_NO_LAUNCHD=1', run.splitlines())
        self.assertEqual([ln for ln in run.splitlines() if ln.startswith("hayfind setup")],
                         ['hayfind setup --root "$SMOKE/notes"'], "no --venv, --models or --load: nothing downloads")
        steps_ = ("export HOME=", "hayfind setup", "hayfind doctor --json", "hayfind collect", "hayfind search --exact",
                  "hayfind server stop")
        at = [run.index(x) for x in steps_]
        self.assertEqual(at, sorted(at), "home, setup, doctor, collect, search, then the server stopped")
        self.assertIn("quillmarsh", run.split("hayfind search --exact", 1)[1].splitlines()[0])

    def test_its_python_checks_are_the_pinned_ones(self):
        for job in SMOKE_JOBS:
            run = str(self.after_tools(job)[2]["run"])
            self.assertEqual(heredocs(run), [DOCTOR_CHECK, SEARCH_CHECK], job)
            self.assertEqual(len(re.findall(r"^/usr/bin/python3 - .*<<'PY'$", run, re.M)), 2, job)
        for doc in (DOCTOR_CHECK, SEARCH_CHECK):
            compile(doc, "install-smoke.yml", "exec")

    def check(self, d, doc, data, *args):
        """The exit code of a pinned Python check on `data` (its JSON), run in the temp folder `d`."""
        out = Path(d) / "out.json"
        out.write_text(json.dumps(data), encoding="utf-8")
        r = subprocess.run([sys.executable, "-I", "-B", "-", str(out)] + list(args), input=doc, cwd=d,
                           env={"PATH": "/usr/bin:/bin", "HOME": d}, capture_output=True, text=True, timeout=60)
        return r.returncode, r.stdout + r.stderr

    def test_the_doctor_check_fails_anything_but_a_clean_doctor_with_the_jobs_scanner(self):
        g = "/opt/tools/bin/betterleaks"
        ok = {"id": "tool.betterleaks", "level": "ok", "message": g}
        good = {"ok": True, "checks": [ok, {"id": "a", "level": "warn", "message": ""}, {"id": "b", "level": "ok"}]}
        with tempfile.TemporaryDirectory(prefix="hf-wf-") as d:
            for why, data, rc, want in (
                    ("clean", good, "0", 0),
                    ("doctor exited 1", good, "1", 1),
                    ("ok is false", dict(good, ok=False), "0", 1),
                    ("ok is missing", {"checks": good["checks"]}, "0", 1),
                    ("a failing check", dict(good, checks=good["checks"] + [{"id": "c", "level": "fail"}]), "0", 1),
                    ("another one", dict(good, checks=[dict(ok, message="/usr/local/bin/betterleaks")]), "0", 1),
                    ("it isn't ok", dict(good, checks=[dict(ok, level="warn")]), "0", 1),
                    ("no row", dict(good, checks=[]), "0", 1),
                    ("gitleaks' row", dict(good, checks=[dict(ok, id="tool.gitleaks")]), "0", 1),
                    ("two rows", dict(good, checks=[ok, ok]), "0", 1)):
                with self.subTest(why=why):
                    got, text = self.check(d, DOCTOR_CHECK, data, g, rc)
                    self.assertEqual(got, want, text)

    def test_the_search_check_fails_anything_but_an_exact_search_that_found_the_note(self):
        with tempfile.TemporaryDirectory(prefix="hf-wf-") as d:
            notes = Path(d) / "notes"
            notes.mkdir()
            note = notes / "smoke-note.md"
            note.write_text("x\n", encoding="utf-8")
            (notes / "other.md").write_text("y\n", encoding="utf-8")
            good = {"mode_used": "exact", "results": [{"path": "other.md"}, {"path": "smoke-note.md"}]}
            for why, data, rc, want in (
                    ("found", good, "0", 0),
                    ("search exited 1", good, "1", 1),
                    ("another mode", dict(good, mode_used="semantic"), "0", 1),
                    ("no mode", {"results": good["results"]}, "0", 1),
                    ("no results", dict(good, results=[]), "0", 1),
                    ("only another note", dict(good, results=[{"path": "other.md"}]), "0", 1)):
                with self.subTest(why=why):
                    got, text = self.check(d, SEARCH_CHECK, data, str(notes), str(note), rc)
                    self.assertEqual(got, want, text)

    def test_the_pinned_job_takes_betterleaks_and_uv_as_the_test_jobs_do(self):
        env, tenv = self.wf.get("env") or {}, self.tests_wf.get("env") or {}
        for k in ("BETTERLEAKS_VERSION", "BETTERLEAKS_SHA256"):
            self.assertEqual(env.get(k), tenv.get(k), k)
        runs = [str(s.get("run", "")) for s in self.steps("pinned")]
        self.assertEqual(len([r for r in runs if all(part in r for part in SMOKE_TOOL_STEP)]), 1)
        want = {v for j in VENV_JOBS for v in uv_versions(self.tests_wf["jobs"][j]["steps"])}
        self.assertEqual(len(want), 1, "the test jobs agree on uv's version")
        self.assertEqual(set(uv_versions(self.steps("pinned"))), want)
        self.assertEqual((self.jobs["pinned"].get("env") or {}).get("HOMEBREW_NO_AUTO_UPDATE"), "1")

    def test_the_homebrew_and_pypi_jobs_take_homebrews_current_tools_and_run_no_suite(self):
        for job, line in (("homebrew", "brew install betterleaks poppler"),
                          (PYPI_JOB, "brew install uv betterleaks poppler")):
            runs = [str(s.get("run", "")) for s in self.steps(job)]
            self.assertEqual(len([r for r in runs if line in r.splitlines()]), 1, job)
            for r in runs:
                for word in ("run-tests.sh", "pytest", "shasum", "LEAKS_SHA256", "releases/download/v$BETTERLEAKS"):
                    self.assertNotIn(word, r)
            # Homebrew brings its formulae up to date before it installs: the Betterleaks a stranger gets today.
            for where in (self.wf.get("env") or {}, self.jobs[job].get("env") or {}):
                self.assertNotIn("HOMEBREW_NO_AUTO_UPDATE", where)
            for s in self.steps(job):
                self.assertNotIn("HOMEBREW_NO_AUTO_UPDATE", s.get("env") or {})


class TestPyPIPublish(unittest.TestCase):
    """pypi-publish.yml: a published release's own wheel put on PyPI by trusted publishing, once it is checked against
    the SHA-256 GitHub recorded for it, and PyPI's copy checked against it afterwards."""

    STEPS = ["The tag", "The release's wheel", "pypa/gh-action-pypi-publish", "PyPI's copy is the release's wheel"]
    TAG_ENV = "${{ github.event.release.tag_name || inputs.tag }}"

    def setUp(self):
        self.text = PUBLISH.read_text(encoding="utf-8")
        self.wf = workflow(PUBLISH)
        self.jobs = self.wf["jobs"]

    def steps(self):
        return self.jobs["publish"].get("steps") or []

    def step(self, name):
        found = [s for s in self.steps() if s.get("name") == name]
        self.assertEqual(len(found), 1, name)
        return found[0]

    def check(self, d, doc, data, *args):
        """The exit code and output of a pinned Python check on `data` (its JSON), run in the temp folder `d`."""
        out = Path(d) / "in.json"
        out.write_text(json.dumps(data), encoding="utf-8")
        r = subprocess.run([sys.executable, "-I", "-B", "-", str(out)] + list(args), input=doc, cwd=d,
                           env={"PATH": "/usr/bin:/bin", "HOME": d}, capture_output=True, text=True, timeout=60)
        return r.returncode, r.stdout, r.stderr

    def test_it_runs_when_a_release_is_published_or_by_hand_for_a_tag(self):
        self.assertIn(PUBLISH, FILES)                # TestPins and TestSafety read every file in FILES
        self.assertEqual(set(self.wf["on"]), {"release", "workflow_dispatch"})
        self.assertEqual(self.wf["on"]["release"], {"types": ["published"]})
        inputs = (self.wf["on"]["workflow_dispatch"] or {}).get("inputs") or {}
        self.assertEqual(set(inputs), {"tag"})
        self.assertEqual((inputs["tag"].get("required"), inputs["tag"].get("type")), ("true", "string"))

    def test_one_job_on_linux_in_the_pypi_environment_with_the_listed_token(self):
        self.assertEqual(set(self.jobs), {"publish"})
        job = self.jobs["publish"]
        self.assertEqual(job.get("runs-on"), "ubuntu-24.04")        # the publish action runs only on Linux
        self.assertEqual(job.get("environment"), "pypi")             # the environment PyPI's trusted publisher names
        self.assertEqual(self.wf.get("permissions"), {"contents": "read"})
        self.assertEqual(job.get("permissions"), WIDER_TOKENS[(PUBLISH.name, "publish")])
        self.assertEqual(job.get("permissions"), {"contents": "read", "id-token": "write"})
        for key in ("needs", "strategy", "container", "services", "outputs"):
            self.assertNotIn(key, job)
        t = str(job.get("timeout-minutes", ""))
        self.assertTrue(t.isdigit() and 0 < int(t) <= 30, "the job needs a timeout of half an hour or less")

    def test_the_tag_reaches_the_shell_only_through_env_after_its_pattern(self):
        code = [ln.strip() for ln in self.text.splitlines() if not ln.lstrip().startswith("#")]
        self.assertEqual([ln for ln in code if "github.event" in ln or "inputs." in ln], ["TAG: " + self.TAG_ENV])
        self.assertEqual(self.jobs["publish"].get("env"), {"TAG": self.TAG_ENV})
        first = self.steps()[0]
        self.assertNotIn("uses", first, "nothing runs before the tag is checked")
        self.assertEqual(str(first.get("run", "")).strip(), PUBLISH_TAG, "the tag is checked first, and only that")
        for s in self.steps():
            self.assertNotIn("TAG", s.get("env") or {}, "TAG comes from the job's env only")
        with tempfile.TemporaryDirectory(prefix="hf-wf-") as d:
            for tag, rc in (("v0.1.6", 0), ("v12.3.45", 0), ("v0.1", 1), ("0.1.6", 1), ("V0.1.6", 1),
                            ("v0.1.6-rc1", 1), ("v0.1.6;id", 1), ("v0.1.6 ", 1), ("v0.1.6\nv0.2.0", 1), ("", 1)):
                with self.subTest(tag=tag):
                    r = run_bash(PUBLISH_TAG, d, TAG=tag)
                    self.assertEqual(r.returncode, rc, r.stderr)

    def test_it_uploads_the_releases_own_wheel_and_builds_nothing(self):
        self.assertEqual([s.get("name") or str(s.get("uses")).split("@")[0] for s in self.steps()], self.STEPS)
        # no checkout, no Python or uv set up, no build: the one action is the publish action
        self.assertEqual([ref.split("@")[0] for _name, _n, ref, _rest in uses_lines([PUBLISH])],
                         ["pypa/gh-action-pypi-publish"])
        self.assertEqual(str(self.step("The release's wheel")["run"]), RELEASE_WHEEL)
        self.assertEqual(self.step("The release's wheel").get("env"), {"GH_TOKEN": "${{ github.token }}"})
        self.assertEqual(str(self.step("PyPI's copy is the release's wheel")["run"]), PYPI_COPY)
        self.assertNotIn("env", self.step("PyPI's copy is the release's wheel"))
        upload = [s for s in self.steps() if uses_of(s, "pypa/gh-action-pypi-publish")]
        self.assertEqual(len(upload), 1)
        # dist/ holds the release's wheel alone (the step before checks it); no repository-url, so PyPI itself; no
        # user or password, so trusted publishing; a file PyPI already holds is skipped, and the step after the
        # upload still compares PyPI's copy with the release's
        self.assertEqual(upload[0].get("with"), {"packages-dir": "dist/", "skip-existing": "true",
                                                 "attestations": "true"})
        self.assertEqual(sorted(upload[0]), ["uses", "with"])

    def test_its_python_checks_are_the_pinned_ones(self):
        self.assertEqual(heredocs(RELEASE_WHEEL), [RELEASE_CHECK])
        self.assertEqual(heredocs(PYPI_COPY), [PYPI_CHECK])
        for doc in (RELEASE_CHECK, PYPI_CHECK):
            compile(doc, "pypi-publish.yml", "exec")

    def test_the_release_check_takes_only_a_published_immutable_release_with_its_wheel_alone(self):
        sha = "ab" * 32
        wheel = {"name": "hayfind-0.1.6-py3-none-any.whl", "state": "uploaded", "digest": "sha256:" + sha}
        good = {"tag_name": "v0.1.6", "draft": False, "prerelease": False, "immutable": True, "assets": [wheel]}

        def without(d, key):
            return {k: v for k, v in d.items() if k != key}

        with tempfile.TemporaryDirectory(prefix="hf-wf-") as d:
            for why, data, want in (
                    ("the release", good, 0),
                    ("another tag", dict(good, tag_name="v0.1.5"), 1),
                    ("a draft", dict(good, draft=True), 1),
                    ("a pre-release", dict(good, prerelease=True), 1),
                    ("draft not said", without(good, "draft"), 1),
                    ("not immutable", dict(good, immutable=False), 1),
                    ("immutable not said", without(good, "immutable"), 1),
                    ("no asset", dict(good, assets=[]), 1),
                    ("a second asset", dict(good, assets=[wheel, dict(wheel, name="hayfind-0.1.6.tar.gz")]), 1),
                    ("the wheel twice", dict(good, assets=[wheel, wheel]), 1),
                    ("an sdist alone", dict(good, assets=[dict(wheel, name="hayfind-0.1.6.tar.gz")]), 1),
                    ("another version's wheel", dict(good, assets=[dict(wheel, name="hayfind-0.1.5-py3-none-any.whl")]),
                     1),
                    ("a platform wheel",
                     dict(good, assets=[dict(wheel, name="hayfind-0.1.6-py3-none-macosx_11_0_arm64.whl")]), 1),
                    ("still uploading", dict(good, assets=[dict(wheel, state="starter")]), 1),
                    ("no digest", dict(good, assets=[without(wheel, "digest")]), 1),
                    ("another hash", dict(good, assets=[dict(wheel, digest="sha512:" + sha * 2)]), 1),
                    ("a short digest", dict(good, assets=[dict(wheel, digest="sha256:" + sha[1:])]), 1),
                    ("an upper-case digest", dict(good, assets=[dict(wheel, digest="sha256:" + sha.upper())]), 1),
                    ("no digest prefix", dict(good, assets=[dict(wheel, digest=sha)]), 1)):
                with self.subTest(why=why):
                    got, out, err = self.check(d, RELEASE_CHECK, data, "v0.1.6")
                    self.assertEqual(got, want, err)
                    self.assertEqual(out, sha + "\n" if want == 0 else "")

    def test_the_pypi_check_takes_only_the_releases_wheel_alone_with_its_sha256(self):
        sha, name = "cd" * 32, "hayfind-0.1.6-py3-none-any.whl"
        url = "https://files.pythonhosted.org/packages/ab/cd/" + name
        f = {"filename": name, "digests": {"md5": "0" * 32, "sha256": sha}, "url": url, "yanked": False}
        good = {"info": {"version": "0.1.6"}, "urls": [f]}

        def without(d, key):
            return {k: v for k, v in d.items() if k != key}

        with tempfile.TemporaryDirectory(prefix="hf-wf-") as d:
            for why, data, want in (
                    ("PyPI's file", good, 0),
                    ("no file", dict(good, urls=[]), 1),
                    ("no urls", {"info": good["info"]}, 1),
                    ("an sdist beside it", dict(good, urls=[f, dict(f, filename="hayfind-0.1.6.tar.gz")]), 1),
                    ("another file alone", dict(good, urls=[dict(f, filename="hayfind-0.1.5-py3-none-any.whl")]), 1),
                    ("another SHA-256", dict(good, urls=[dict(f, digests={"sha256": "ef" * 32})]), 1),
                    ("no digests", dict(good, urls=[without(f, "digests")]), 1),
                    ("another host", dict(good, urls=[dict(f, url="https://example.com/packages/" + name)]), 1),
                    ("a look-alike host", dict(good, urls=[dict(f, url="https://files.pythonhosted.org.example.com/"
                                                                       + name)]), 1),
                    ("plain http", dict(good, urls=[dict(f, url="http://files.pythonhosted.org/packages/" + name)]), 1),
                    ("another file at the url", dict(good, urls=[dict(f, url=url + ".zip")]), 1),
                    ("yanked", dict(good, urls=[dict(f, yanked=True)]), 1),
                    ("yanked not said", dict(good, urls=[without(f, "yanked")]), 1)):
                with self.subTest(why=why):
                    got, out, err = self.check(d, PYPI_CHECK, data, name, sha)
                    self.assertEqual(got, want, err)
                    self.assertEqual(out, url + "\n" if want == 0 else "")

    def test_the_download_is_the_wheel_alone_with_the_releases_sha256_and_pypis_copy_its_bytes(self):
        lines = RELEASE_WHEEL.splitlines() + PYPI_COPY.splitlines()
        alone = [ln for ln in lines if ln.startswith('[ "$(ls dist)" = "$wheel" ]')]
        same = [ln for ln in lines if ln.startswith('[ "$got" = "$want" ]')]
        cmp = [ln for ln in lines if ln.startswith('cmp "dist/$wheel" "$RUNNER_TEMP/pypi/$wheel"')]
        self.assertEqual((len(alone), len(same), len(cmp)), (1, 1, 1))
        name = "hayfind-0.1.6-py3-none-any.whl"
        with tempfile.TemporaryDirectory(prefix="hf-wf-") as d:
            dist, pypi = Path(d) / "dist", Path(d) / "pypi"
            for why, files, rc in (("the wheel alone", [name], 0), ("nothing", [], 1), ("another file", ["x.whl"], 1),
                                   ("the wheel and more", [name, "hayfind-0.1.6.tar.gz"], 1)):
                with self.subTest(why=why):
                    shutil.rmtree(dist, ignore_errors=True)
                    dist.mkdir()
                    for n in files:
                        (dist / n).write_bytes(b"w")
                    self.assertEqual(run_bash(alone[0], d, wheel=name).returncode, rc)
            for why, got, rc in (("the same", "ab" * 32, 0), ("another", "ef" * 32, 1), ("none", "", 1)):
                with self.subTest(why=why):
                    self.assertEqual(run_bash(same[0], d, wheel=name, got=got, want="ab" * 32).returncode, rc)
            shutil.rmtree(dist, ignore_errors=True)
            dist.mkdir()
            (dist / name).write_bytes(b"PK the wheel")
            for why, data, rc in (("the same bytes", b"PK the wheel", 0), ("one byte off", b"PK the wheeL", 1),
                                  ("longer", b"PK the wheel\n", 1), ("missing", None, 1)):
                with self.subTest(why=why):
                    shutil.rmtree(pypi, ignore_errors=True)
                    pypi.mkdir()
                    if data is not None:
                        (pypi / name).write_bytes(data)
                    self.assertEqual(run_bash(cmp[0], d, wheel=name, RUNNER_TEMP=d).returncode, rc)


class TestProvenance(unittest.TestCase):
    """provenance.yml: a published release's wheel rebuilt at its tag on a Mac and compared with the release's, then
    attested on its SHA-256 by a job that runs nothing else."""

    STEPS = ["The tag", "actions/checkout", "astral-sh/setup-uv", "Rebuild the wheel at the tag", "The release's wheel",
             "The Python and zlib the rebuild ran on", "The rebuilt wheel is the release's"]

    TAG_ENV = "${{ github.event.release.tag_name || inputs.tag }}"

    def setUp(self):
        self.text = PROVENANCE.read_text(encoding="utf-8")
        self.wf = workflow(PROVENANCE)
        self.jobs = self.wf["jobs"]

    def steps(self):
        return self.jobs["rebuild"].get("steps") or []

    def step(self, name):
        found = [s for s in self.steps() if s.get("name") == name]
        self.assertEqual(len(found), 1, name)
        return found[0]

    def test_a_published_release_starts_it_or_a_person_with_a_releases_tag(self):
        self.assertIn(PROVENANCE, FILES)             # TestPins and TestSafety read every file in FILES
        self.assertEqual(set(self.wf["on"]), {"release", "workflow_dispatch"})
        self.assertEqual(self.wf["on"]["release"], {"types": ["published"]})
        dispatch = self.wf["on"]["workflow_dispatch"]
        self.assertEqual((set(dispatch), set(dispatch["inputs"])), ({"inputs"}, {"tag"}))
        tag = dispatch["inputs"]["tag"]
        self.assertEqual((tag.get("required"), tag.get("type")), ("true", "string"))
        self.assertNotIn("default", tag, "a run by hand names its release")
        self.assertEqual(set(self.jobs), {"rebuild", "attest"})
        for job_id, job in self.jobs.items():
            t = str(job.get("timeout-minutes", ""))
            self.assertTrue(t.isdigit() and 0 < int(t) <= 60, "%s needs a timeout of an hour or less" % job_id)

    def test_the_rebuild_runs_on_a_mac_with_a_read_only_token(self):
        # The release's wheel is built on a Mac, where Python links Apple's zlib, and the bytes zlib compresses a
        # wheel to can differ between its versions, so the rebuild takes a Mac too.
        job = self.jobs["rebuild"]
        self.assertEqual(job.get("runs-on"), "macos-15")
        self.assertEqual(job.get("permissions"), {"contents": "read"})
        self.assertEqual(job.get("outputs"), {"wheel": "${{ steps.same.outputs.wheel }}",
                                              "digest": "${{ steps.same.outputs.digest }}"})
        self.assertEqual([s.get("name") or str(s.get("uses")).split("@")[0] for s in self.steps()], self.STEPS)
        self.assertEqual(self.step("The rebuilt wheel is the release's").get("id"), "same")
        self.assertEqual([s.get("id") for s in self.steps() if "id" in s], ["same"])

    def test_the_attest_job_runs_the_attest_action_alone_on_the_rebuilt_wheels_digest(self):
        job = self.jobs["attest"]
        self.assertEqual(job.get("needs"), "rebuild")
        self.assertEqual(job.get("runs-on"), "ubuntu-24.04")
        self.assertEqual(job.get("permissions"), ATTEST_PERMISSIONS)
        self.assertNotIn("env", job)
        steps_ = job.get("steps") or []
        self.assertEqual(len(steps_), 1, "the attest action and nothing else: no checkout, no script")
        self.assertTrue(uses_of(steps_[0], "actions/attest-build-provenance"))
        self.assertEqual(steps_[0].get("with"), {"subject-name": "${{ needs.rebuild.outputs.wheel }}",
                                                 "subject-digest": "${{ needs.rebuild.outputs.digest }}"})
        self.assertEqual([s for s in steps(self.wf) if uses_of(s, "actions/attest-build-provenance")], steps_)

    def test_the_tag_reaches_the_shell_only_through_env_after_its_pattern(self):
        code = [ln.strip() for ln in self.text.splitlines() if not ln.lstrip().startswith("#")]
        self.assertEqual([ln for ln in code if "github.event" in ln or "inputs." in ln],
                         ["TAG: " + self.TAG_ENV])
        self.assertEqual(self.jobs["rebuild"].get("env"), {"TAG": self.TAG_ENV})
        first = self.steps()[0]
        self.assertNotIn("uses", first, "nothing runs before the tag is checked")
        self.assertEqual(str(first.get("run", "")).strip(), PROVENANCE_TAG, "the tag is checked first, and only that")
        # the one expression that reads TAG is the checkout's ref; no script holds an expression at all
        self.assertEqual([ln for ln in code if "env.TAG" in ln], ["ref: refs/tags/${{ env.TAG }}"])
        for s in self.steps():
            self.assertNotIn("${{", str(s.get("run", "")))
        for s in self.steps():
            self.assertNotIn("TAG", s.get("env") or {}, "TAG comes from the job's env only")
        with tempfile.TemporaryDirectory(prefix="hf-wf-") as d:
            for tag, rc in (("v0.1.6", 0), ("v12.3.45", 0), ("v0.1", 1), ("0.1.6", 1), ("V0.1.6", 1),
                            ("v0.1.6-rc1", 1), ("v0.1.6;id", 1), ("v0.1.6 ", 1), ("v0.1.6\nv0.2.0", 1), ("main", 1),
                            ("refs/tags/v0.1.6", 1), ("$(id)", 1), ("", 1)):
                with self.subTest(tag=tag):
                    r = run_bash(PROVENANCE_TAG, d, TAG=tag)
                    self.assertEqual(r.returncode, rc, r.stderr)

    def test_it_rebuilds_the_wheel_at_the_tag_as_the_release_is_built(self):
        step = self.step("Rebuild the wheel at the tag")
        self.assertEqual(str(step["run"]).strip().splitlines(), [AT_THE_TAG, REBUILD])
        self.assertEqual(step.get("env"), {"REBUILT": "${{ runner.temp }}/rebuilt"})
        # on uv's CPython at the version setup gives the model venv, with the uv the test jobs use, and with every
        # package of the build backend pinned exactly, so the rebuild takes the backend the release's build took
        self.assertEqual(self.wf["env"].get("BUILD_PYTHON_VERSION"), setup_python_version())
        tests_wf = workflow(WORKFLOWS / "test.yml")
        want = {v for j in VENV_JOBS for v in uv_versions(tests_wf["jobs"][j]["steps"])}
        self.assertEqual(set(uv_versions(self.steps())), want)
        pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
        m = re.search(r"^\[build-system\]\n(?:#[^\n]*\n)*requires = \[\n(.*?)^\]", pyproject, re.S | re.M)
        self.assertIsNotNone(m, "pyproject.toml's [build-system] requires")
        pins, loose = pinned_requirements("\n".join(re.findall(r'"([^"]+)"', m.group(1))))
        self.assertEqual(loose, [])
        self.assertIn("hatchling", pins)
        self.assertIn('build-backend = "hatchling.build"', pyproject)

    def test_it_takes_the_releases_wheel_from_its_download_url(self):
        step = self.step("The release's wheel")
        # the whole script: a line more could put the rebuilt wheel in the release's place, compared with itself
        self.assertEqual(str(step["run"]), FETCH_WHEEL)
        self.assertEqual(step.get("env"), {"RELEASE": "${{ runner.temp }}/release"})
        self.assertEqual(sorted(step), ["env", "name", "run"])
        name = "hayfind-1.2.3-py3-none-any.whl"
        with tempfile.TemporaryDirectory(prefix="hf-wf-") as d:
            curl = Path(d, "curl")                     # writes its last argument, the URL, to the file after -o
            env = {"PATH": d + ":/usr/bin:/bin", "TAG": "v1.2.3", "RELEASE": str(Path(d, "release")),
                   "GITHUB_REPOSITORY": "example/hayfind"}
            curl.write_text('#!/bin/bash\n[ "$4" = -o ] && printf %s "$6" > "$5"\n', encoding="utf-8")
            curl.chmod(0o755)
            r = run_bash(FETCH_WHEEL, d, **env)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual({p.name: p.read_text(encoding="utf-8") for p in Path(d, "release").iterdir()},
                             {name: "https://github.com/example/hayfind/releases/download/v1.2.3/" + name})
            curl.write_text("#!/bin/bash\nexit 22\n", encoding="utf-8")        # curl -f's exit for a 404
            self.assertEqual(run_bash(FETCH_WHEEL, d, **env).returncode, 22)

    def test_it_prints_the_python_and_zlib_it_rebuilt_on_before_it_compares(self):
        step = self.step("The Python and zlib the rebuild ran on")
        self.assertEqual(str(step["run"]).strip().splitlines(), list(BUILT_ON))
        self.assertNotIn("env", step)
        words = shlex.split(BUILT_ON[1])
        self.assertEqual(words[:3], ["$py", "-I", "-c"])
        self.assertIn("zlib.ZLIB_RUNTIME_VERSION", words[3])
        ast.parse(words[3])

    def test_the_rebuilt_wheel_must_be_the_releases_byte_for_byte(self):
        step = self.step("The rebuilt wheel is the release's")
        self.assertEqual(str(step["run"]), SAME_WHEEL)
        self.assertEqual(step.get("env"), {"REBUILT": "${{ runner.temp }}/rebuilt",
                                           "RELEASE": "${{ runner.temp }}/release"})
        name = "hayfind-1.2.3-py3-none-any.whl"
        with tempfile.TemporaryDirectory(prefix="hf-wf-") as d:
            rebuilt, release, out = Path(d, "rebuilt"), Path(d, "release"), Path(d, "output")
            rebuilt.mkdir()
            release.mkdir()
            env = {"TAG": "v1.2.3", "REBUILT": str(rebuilt), "RELEASE": str(release), "GITHUB_OUTPUT": str(out)}
            (rebuilt / name).write_bytes(b"the wheel")
            (rebuilt / ".gitignore").write_text("*\n", encoding="utf-8")       # what uv build leaves beside it
            (release / name).write_bytes(b"the wheel")
            r = run_bash(SAME_WHEEL, d, **env)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(out.read_text(encoding="utf-8"),
                             "wheel=%s\ndigest=sha256:%s\n" % (name, hashlib.sha256(b"the wheel").hexdigest()))
            # a wheel that differs, or anything more than the wheel, fails, and nothing goes on to the attest job
            out.write_text("", encoding="utf-8")
            (release / name).write_bytes(b"the wheel, another build")
            r = run_bash(SAME_WHEEL, d, **env)
            self.assertEqual((r.returncode, r.stderr.strip(), out.read_text(encoding="utf-8")),
                             (1, "the wheel rebuilt at v1.2.3 isn't the release's wheel", ""))
            (release / name).write_bytes(b"the wheel")
            (rebuilt / "hayfind-1.2.3.tar.gz").write_bytes(b"more")
            r = run_bash(SAME_WHEEL, d, **env)
            self.assertEqual((r.returncode, r.stderr.strip(), out.read_text(encoding="utf-8")),
                             (1, "the rebuild didn't make %s alone" % name, ""))
            (rebuilt / "hayfind-1.2.3.tar.gz").unlink()
            (release / name).unlink()                                         # no release wheel: shasum fails
            self.assertNotEqual(run_bash(SAME_WHEEL, d, **env).returncode, 0)
            (release / name).write_bytes(b"the wheel")
            self.assertNotEqual(run_bash(SAME_WHEEL, d, **dict(env, TAG="v1.2.4")).returncode, 0)
            self.assertEqual(out.read_text(encoding="utf-8"), "")

    def test_the_checkout_takes_the_tag_and_keeps_no_credentials(self):
        # refs/tags/ in full: a run by hand starts on a branch, and a branch named like the tag isn't the tag
        checkout = [s for s in self.steps() if uses_of(s, "actions/checkout")]
        self.assertEqual([s.get("with") for s in checkout],
                         [{"ref": "refs/tags/${{ env.TAG }}", "persist-credentials": "false"}])

    def test_the_readme_says_how_to_check_a_wheel(self):
        self.assertIn("`gh attestation verify <wheel> --repo RazorII/hayfind`",
                      (ROOT / "README.md").read_text(encoding="utf-8"))


class TestSuitesAndPins(unittest.TestCase):
    def test_every_test_file_is_in_a_suite(self):
        files = sorted(TESTS.glob("test_*.py"))
        self.assertTrue(files)
        self.assertEqual([p.name for p in files if not suite_of(p)], [])

    def test_the_release_test_stays_off_the_stdlib_suite(self):
        self.assertEqual(suite_of(TESTS / "test_release.py"), "venv")

    def test_the_constraints_pin_everything_exactly_and_agree_with_the_extras(self):
        pins, loose = pinned_requirements(CONSTRAINTS.read_text(encoding="utf-8"))
        self.assertEqual(loose, [], "a line that isn't name==version")
        for extra in ("store", "test"):
            want, loose_extra = extra_pins(extra)
            self.assertTrue(want, "pyproject.toml has no %s extra" % extra)
            self.assertEqual(loose_extra, [], "the %s extra pins loosely" % extra)
            for name, versions in want.items():
                self.assertEqual(pins.get(name), versions, name)


class TestTools(unittest.TestCase):
    def setUp(self):
        self.wf = workflow(WORKFLOWS / "test.yml")

    def test_the_scanners_are_pinned_to_the_versions_the_tests_expect(self):
        env = self.wf.get("env") or {}
        for name in ("BETTERLEAKS", "GITLEAKS"):
            want = re.search(r'^%s_VERSION = "([0-9.]+)"' % name, CONFTEST.read_text(encoding="utf-8"), re.M)
            self.assertIsNotNone(want, "tests/conftest.py names no %s_VERSION" % name)
            self.assertEqual(env.get(name + "_VERSION"), want.group(1))
            self.assertRegex(str(env.get(name + "_SHA256")), r"^[0-9a-f]{64}$")
        self.assertEqual(env.get("HOMEBREW_NO_ANALYTICS"), "1")

    def test_every_suite_job_installs_the_collectors_programs_before_its_tests(self):
        suite_jobs = []
        for job_id, job in self.wf["jobs"].items():
            runs = [str(s.get("run", "")) for s in job.get("steps") or []]
            tests = [i for i, r in enumerate(runs) if "scripts/run-tests.sh" in r]
            if not tests:
                continue
            suite_jobs.append(job_id)
            tools = [i for i, r in enumerate(runs) if all(part in r for part in TOOL_STEP)]
            self.assertEqual(len(tools), 1, "%s installs the scanners and poppler in one step" % job_id)
            self.assertLess(tools[0], min(tests), "%s installs them before its tests" % job_id)
        self.assertEqual(sorted(suite_jobs), ["gitleaks", "offline", "stdlib", "venv"])

    def test_the_test_overlay_leaves_the_programs_to_the_conftest(self):
        import json
        tools = json.loads(OVERLAY.read_text(encoding="utf-8")).get("tools") or {}
        self.assertEqual(sorted(set(tools) & {"betterleaks", "gitleaks", "pdftotext", "pdfinfo", "extra_path"}), [])
        self.assertEqual({k: v for k, v in tools.items() if not str(v).startswith("/usr/bin/")}, {},
                         "the overlay names only programs every Mac has")


class TestRunner(unittest.TestCase):
    """scripts/run-tests.sh's exits, in a copy of it beside a made-up tests/ folder; no Python runs."""

    def setUp(self):
        self.d = Path(tempfile.mkdtemp(prefix="hf-runner-"))
        self.addCleanup(shutil.rmtree, str(self.d), True)
        (self.d / "scripts").mkdir()
        shutil.copy2(str(RUNNER), str(self.d / "scripts" / "run-tests.sh"))
        (self.d / "tests").mkdir()
        (self.d / "tests" / "test_s_one.py").write_text("", encoding="utf-8")

    def run_it(self, *args, **env):
        e = {"PATH": "/usr/bin:/bin", "HOME": str(self.d), "STDLIB_PYTHON": "/usr/bin/true",
             "VENV_PYTHON": "/usr/bin/true"}
        e.update(env)
        return subprocess.run(["/bin/bash", str(self.d / "scripts" / "run-tests.sh")] + list(args), env=e,
                              capture_output=True, text=True, timeout=60)

    def files_run(self, *args):
        return re.findall(r"^== (\S+)", self.run_it(*args).stdout, re.M)

    def test_a_named_file_outside_the_suite_is_a_usage_error(self):
        (self.d / "tests" / "test_v_two.py").write_text("", encoding="utf-8")
        r = self.run_it("--suite", "stdlib", "test_s_one", "test_v_two", STDLIB_PYTHON="/usr/bin/false")
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("tests/test_v_two.py is in the venv suite, not --suite stdlib", r.stderr)
        self.assertNotIn("== ", r.stdout, "nothing ran before the refusal")

    def test_no_file_run_is_a_failure(self):
        r = self.run_it("--suite", "venv")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("no test file ran", r.stderr)

    def test_the_parts_are_the_whole_suite_each_file_once(self):
        for n in range(2, 8):
            (self.d / "tests" / ("test_%s_%d.py" % ("sv"[n % 2], n))).write_text("", encoding="utf-8")
        for suite in ("stdlib", "venv", "all"):
            whole = self.files_run("--suite", suite)
            for n in (1, 2, 3):
                with self.subTest(suite=suite, parts=n):
                    got = [self.files_run("--suite", suite, "--part", "%d/%d" % (k, n)) for k in range(1, n + 1)]
                    self.assertEqual(sorted(sum(got, [])), sorted(whole))
                    self.assertLessEqual(max(map(len, got)) - min(map(len, got)), 1)
        self.assertEqual(len(whole), 7)

    def test_a_part_that_is_none_is_a_usage_error_and_an_empty_one_fails(self):
        for bad in ("0/3", "4/3", "1/0", "1", "a/b", "1/3 ", "", "1/300"):
            with self.subTest(part=bad):
                r = self.run_it("--part", bad)
                self.assertEqual((r.returncode, r.stdout), (2, ""), r.stderr)
        r = self.run_it("--part", "2/2")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("no test file ran", r.stderr)

    def test_a_file_that_passes(self):
        r = self.run_it("--suite", "stdlib", "test_s_one")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("1 file(s) passed, 0 failed", r.stdout)
        r = self.run_it("--suite", "stdlib", STDLIB_PYTHON="/usr/bin/false")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)


class TestReader(unittest.TestCase):
    def test_it_reads_what_the_workflow_uses(self):
        data = load("a: 1\nb:\n  - x\n  - k: v  # c\n    m: [p, q]\n  - run: |\n      echo $X\n      # kept\n"
                    "c: 'q # not a comment'\n")
        self.assertEqual(data, {"a": "1", "b": ["x", {"k": "v", "m": ["p", "q"]}, {"run": "echo $X\n# kept\n"}],
                                "c": "q # not a comment"})

    def test_it_refuses_what_it_does_not_read(self):
        for text in ("a: &x 1\n", "a: *x\n", "a: {b: 1}\n", "a: !!str 1\n", "a: >\n  x\n", "---\na: 1\n",
                     "a:\n\tb: 1\n", "a: 1\na: 2\n", "a: [1,\n  2]\n"):
            with self.subTest(text=text):
                with self.assertRaises(Unsupported):
                    load(text)


if __name__ == "__main__":
    unittest.main()
