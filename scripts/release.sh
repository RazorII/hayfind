#!/usr/bin/env bash
# Publish a hayfind release: tag HEAD, push the tag, and publish an immutable GitHub release whose one asset is
# the wheel users install (`uv tool install` from the release's download URL), then prove it.
#
# usage: scripts/release.sh X.Y.Z --wheel FILE --notes-file FILE
#   --wheel FILE       hayfind-X.Y.Z-py3-none-any.whl, built from HEAD (and scanned) before this runs
#   --notes-file FILE  the release notes, the approved text, posted as they are
# Both paths may be relative to the folder this is started in: they are made absolute before anything else,
# since gh can be started in another folder (a wrapper on PATH may do that), and a relative path would then
# break the upload after the tag is pushed. The script works in its own checkout wherever it is started from, so
# run it by its path: it must be that checkout's scripts/release.sh, and a copy anywhere else (or a link to it on
# PATH) is refused before anything is read, since it would otherwise release whatever repository it was started in.
# Environment: PYTHON (default python3) is Python 3.11 or newer (the wheel check reads pyproject.toml with tomllib)
# and has pytest and the store extra installed (pip install -e '.[store,test]');
# HAYFIND_RELEASE_GPU_LOCK_DIR, when set, goes to the real-model gate and Gate 2b's runs as --gpu-lock-dir DIR
# --share-gpu-lock, so they share the GPU lock of a hayfind install already on this Mac;
# HAYFIND_RELEASE_BELEBELE_DIR names the Belebele data Gate 2b runs on (the folder `scripts/bench_belebele.py fetch`
# fills; the benchmark checks every file's SHA-256), and must be set;
# HAYFIND_RELEASE_BENCH_CONDITIONS names the shared copy of bench_conditions.py (RazorII/bench-conditions), which
# scripts/bench_conditions.py must equal byte for byte, and must be set.
#
# The checks come cheapest first, so a refusal late in a run never costs a second real-model run, but for the
# two checks Gate 2b's benchmark makes inside its runs: its data's SHA-256 and voyage-4-nano's weights in the
# account's Hugging Face hub. Nothing is tagged unless:
#   1. HEAD says X.Y.Z everywhere it writes the version: src/hayfind/__init__.py's __version__ line (pyproject.toml
#      reads the version from there), claude-plugin/.claude-plugin/plugin.json, and every hayfind install URL in
#      README.md, claude-plugin/README.md and claude-plugin/skills/hayfind/SKILL.md, each either the release's
#      wheel (.../releases/download/vX.Y.Z/hayfind-X.Y.Z-py3-none-any.whl) or the tag's archive
#      (.../archive/refs/tags/vX.Y.Z.tar.gz); README.md carries at least one, and the skill says "hayfind X.Y.Z or
#      newer". The wheel is named hayfind-X.Y.Z-py3-none-any.whl and holds only hayfind/ and
#      hayfind-X.Y.Z.dist-info/; every file under hayfind/ is HEAD's file under src/hayfind/, byte for byte and
#      executable bit for bit, none missing and none extra; and its dist-info is what the build backend
#      (hatchling) writes from HEAD's pyproject.toml at X.Y.Z: METADATA's name, version, Requires-Python,
#      Provides-Extra and Requires-Dist lines, entry_points.txt's scripts, each licence file byte for byte, a WHEEL
#      tagged py3-none-any, and no other file (all of it read from git, never from the work tree). The notes file
#      is there, isn't empty and holds no placeholder ("Release notes follow", TBD, TODO, [pending]); the wheel and
#      the notes are hashed here and must be the same files at the tag and before every change to the release.
#      The skill installs exactly this wheel, and only after checking it: every line of
#      claude-plugin/skills/hayfind/SKILL.md that installs anything downloads this release's wheel into
#      ~/.local/bin under its own name, checks it there with `shasum -a 256 -c` against the SHA-256 written on the
#      same line, and only then has `uv tool install` install that file: the line begins with that download, every
#      step up to the install is joined by ` && ` (so none can step around the check), and uv gets no option but
#      `--python 3.14` and, over an older copy, the force option (so it brings in nothing unchecked); the skill gives
#      at least one such line,
#      and every SHA-256 the three documents give beside a hayfind wheel is this wheel's (the Claude plugin
#      directory refuses a set-up step that fetches the publisher's code without pinning a version and a
#      checksum). The pin is written after the version bump, in a commit of its own: the wheel holds nothing of
#      claude-plugin/, so that commit builds the same wheel. scripts/models-local.sh and scripts/bench_belebele.py
#      are there, HAYFIND_RELEASE_BELEBELE_DIR names a folder, scripts/bench_conditions.py is the shared copy
#      HAYFIND_RELEASE_BENCH_CONDITIONS names, byte for byte (the benchmarks record the conditions they ran under
#      with it, and every tool's copy must be the same), and a release tag below X.Y.Z is merged into HEAD and
#      holds src/hayfind/;
#   2. the tree is clean and on main, and the name and email git will put on the tag are RazorII's, with RazorII's
#      GitHub noreply address. main itself reaches GitHub before this runs (Gate 4 below), so its commits'
#      identity is checked where they are pushed; a commit here that GitHub's main lacks is checked as well, though
#      Gate 4 refuses it anyway. This checkout must contain GitHub's main;
#   3. Gate 3: GitHub's immutable releases are on for the repo, so a published release, its tag and its asset can
#      never change. The setting applies only to releases published after it is turned on;
#   4. Gate 4: HEAD is GitHub's main and its check run named ci-ok concluded success, so CI passed on exactly what
#      is tagged: push, and wait for ci-ok, before running this;
#   5. Gate 1: the repo-level tests (the release, workflow and hygiene tests) pass in strict mode with nothing
#      skipped (a missing document, a left-over TBD marker or a module passed over fails instead of skipping);
#   6. Gate 2: scripts/models-local.sh passes on this Mac with this wheel at tier small: the real models end to
#      end, nothing skipped, a run with the network denied included. CI never runs real models, so this is the
#      only place they are tested; it and Gate 2b run last before the tag because they are the costly ones. Its
#      test home is kept for Gate 2b (under /tmp: a server socket's path must stay short) and removed after it;
#   7. Gate 2b: voyage-4-nano gives the same vectors with this release's code as with the last release's. The
#      last release is the newest vX.Y.Z tag merged into HEAD below X.Y.Z; its src/ comes from `git archive`.
#      scripts/bench_belebele.py runs Belebele twice on Gate 2's venv (this wheel's pins), at tier small, on the
#      data HAYFIND_RELEASE_BELEBELE_DIR names, once with that src/ and once with this checkout's. Both runs must
#      finish on real models with the same data, this one must load the model with hayfind's own class, and every
#      language's vector hashes must be equal; when voyage-4-nano's lock changed since the last release, the two
#      are a new space, and it says so and passes. Both runs share one venv, so a library's drift isn't caught
#      here: this compares hayfind's code only. Each run takes voyage-4-nano's weights from the account's hub at
#      the revision its own code pins, so after a lock change the hub must still hold the last release's revision.
# Then it makes the annotated tag (a rerun accepts this release's own annotated tag at HEAD), checks the tagger,
# pushes main and the tag in one --atomic push and checks the tag is on GitHub. Then the release: created as a
# draft with the notes file, the wheel uploaded as its one asset, read back (a draft with exactly that asset: its
# name, its size, state uploaded, and its sha256 when GitHub gives a digest), published with the title
# "hayfind X.Y.Z", the notes file's text and not as a pre-release (whatever the draft said before), and checked
# again (published, immutable, the same one asset, that title, those notes, not a pre-release). A rerun takes the
# release as it finds it: a published one is only checked, a draft holding exactly this wheel is published, an
# empty draft gets the wheel and is published, and a draft holding anything else is refused: delete that draft on
# GitHub and run this again. A published release whose title, notes or pre-release flag isn't the approved one is
# refused too; those three stay editable on GitHub after publishing.
#
# Why a draft first. Once a release is published as immutable, its tag is pinned to its commit and its assets are
# locked: none can be added, replaced or deleted (its title and notes stay editable). A release deleted after that
# leaves its tag name unusable for good, so a mistake in a published release is fixed by the next version, never by
# an edit. GitHub's own advice is to create the release as a draft, attach every asset, then publish. A draft is
# not found by its tag (that lookup answers published releases only), so the release is also looked for in the
# repo's release list, whose drafts only accounts with push access see. Uploading a name the release already has
# is refused, and an upload that fails upstream can leave an asset in state "starter", so the read-back checks the
# state as well as the name and size.
# Sources (read 2026-11-25):
#   https://docs.github.com/en/code-security/concepts/supply-chain-security/immutable-releases
#   https://docs.github.com/en/repositories/releasing-projects-on-github/managing-releases-in-a-repository
#   https://github.blog/changelog/2025-10-28-immutable-releases-are-now-generally-available/
#   https://docs.github.com/en/code-security/how-tos/secure-your-supply-chain/establish-provenance-and-integrity/prevent-release-changes
#   https://docs.github.com/en/rest/releases/releases
#   https://docs.github.com/en/rest/releases/assets
#   https://docs.github.com/en/rest/repos/repos (the immutable-releases setting: 200 with enabled true when on, 404 when off)
# After publishing, `gh release verify vX.Y.Z` and `gh release verify-asset vX.Y.Z FILE` check the release and the
# wheel against GitHub's release attestation (docs.github.com, "Verifying the integrity of a release").
set -euo pipefail

usage="usage: scripts/release.sh X.Y.Z --wheel FILE --notes-file FILE"
v=""
wheel=""
notes=""
while [ $# -gt 0 ]; do
  case "$1" in
    --wheel|--notes-file)
      [ $# -ge 2 ] && [ -n "$2" ] || { echo "$1 needs a file ($usage)" >&2; exit 1; }
      if [ "$1" = --wheel ]; then
        [ -z "$wheel" ] || { echo "--wheel given twice ($usage)" >&2; exit 1; }
        wheel="$2"
      else
        [ -z "$notes" ] || { echo "--notes-file given twice ($usage)" >&2; exit 1; }
        notes="$2"
      fi
      shift 2 ;;
    -*) echo "unknown option $1 ($usage)" >&2; exit 1 ;;
    *)
      [ -z "$v" ] || { echo "one version only ($usage)" >&2; exit 1; }
      v="$1"
      shift ;;
  esac
done
[ -n "$v" ] && [ -n "$wheel" ] && [ -n "$notes" ] || { echo "$usage" >&2; exit 1; }
[[ "$v" =~ ^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$ ]] || { echo "not a version: $v" >&2; exit 1; }

# Every path given relative to the folder this was started in is made absolute before the cd below.
start="$PWD"
absolute() { case "$1" in /*) printf '%s\n' "$1" ;; *) printf '%s/%s\n' "$start" "$1" ;; esac; }
wheel="$(absolute "$wheel")"
notes="$(absolute "$notes")"
py="${PYTHON:-python3}"
case "$py" in */*) py="$(absolute "$py")" ;; esac
gpu_lock_dir="${HAYFIND_RELEASE_GPU_LOCK_DIR:-}"
[ -z "$gpu_lock_dir" ] || gpu_lock_dir="$(absolute "$gpu_lock_dir")"
belebele_dir="${HAYFIND_RELEASE_BELEBELE_DIR:-}"
[ -z "$belebele_dir" ] || belebele_dir="$(absolute "$belebele_dir")"
bench_conditions="${HAYFIND_RELEASE_BENCH_CONDITIONS:-}"
[ -z "$bench_conditions" ] || bench_conditions="$(absolute "$bench_conditions")"

# Its own checkout: the one this script is scripts/release.sh of. Each step stops on its own, since a failed
# command inside `cd "$(...)"` would leave cd an empty folder name, and bash's cd takes that as "stay here".
here="$(dirname "$0")"
top="$(git -C "$here" rev-parse --show-toplevel 2>/dev/null)" || { echo "run scripts/release.sh by its path in a hayfind checkout: $here isn't in one" >&2; exit 1; }
[ -n "$top" ] && [ "$top/scripts/release.sh" -ef "$0" ] || { echo "run scripts/release.sh by its path in a hayfind checkout: $0 isn't ${top:-a checkout}/scripts/release.sh" >&2; exit 1; }
cd "$top"
slug="RazorII/hayfind"
tag="v$v"
publisher="RazorII"
noreply="1577315+RazorII@users.noreply.github.com"
export PYTHONDONTWRITEBYTECODE=1
work="$(mktemp -d)"
gate_home=""
trap 'rm -rf "$work"; [ -z "$gate_home" ] || rm -rf "$gate_home"' EXIT

cat > "$work/helper.py" <<'PY'
"""release.sh's helper: HEAD's versions and pins, the wheel and the notes, pytest's report and GitHub's answers.
Standard library only; the files compared with the wheel are read from git, never from the work tree."""
import configparser
import hashlib
import json
import os
import re
import stat
import subprocess
import sys
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

SLUG = "RazorII/hayfind"
REPO_URL = "https://github.com/" + SLUG
PIN_FILES = ("README.md", "claude-plugin/README.md", "claude-plugin/skills/hayfind/SKILL.md")
SKILL = "claude-plugin/skills/hayfind/SKILL.md"
PLUGIN_JSON = "claude-plugin/.claude-plugin/plugin.json"
# A URL ends at whitespace, a bracket or a quote; trailing punctuation and Markdown emphasis (**URL**, _URL_) are
# not part of it. An ssh or git URL counts as well as https (git+ssh://git@github.com/... installs too).
URL = re.compile(r"""(?:git\+)?(?:https?|ssh|git)://[^\s<>"'`()\[\]{}]+""")
URL_END = ".,;:!*_"
THIS_REPO = re.compile(r"^(?:git\+)?(?:https?|ssh|git)://(?:[^@/\s]+@)?(?:www\.|codeload\.)?github\.com(?::\d+)?[/:]"
                       r"razorii/hayfind(?:[/.#?@]|$)", re.I)
NAMED_VERSION = re.compile(r"hayfind (\d+\.\d+\.\d+) or newer")
# The skill's checked install: a hayfind wheel named on a line, a SHA-256 written there, anything that installs a
# package or runs one, and the check line itself, which the skill writes `echo "<sha256>  $HOME/.local/bin/<wheel>" | shasum ...`.
WHEEL_NAME = re.compile(r"hayfind-\d+\.\d+\.\d+-py3-none-any\.whl")
SHA256_HEX = re.compile(r"(?<![0-9A-Fa-f])[0-9A-Fa-f]{64}(?![0-9A-Fa-f])")
INSTALLS = re.compile(r"\b(?:uv\s+tool\s+install|uv\s+pip\s+install|pipx\s+install|pip3?\s+install|"
                      r"uvx|uv\s+tool\s+run|uv\s+run|pipx\s+run)\b")
CHECKED = re.compile(r'echo "([0-9a-f]{64})  \$HOME/\.local/bin/([^"\s/]+)" \| shasum -a 256 -c -')
SEPARATOR = re.compile(r"&&|\|\||[;|&]")
# A review mark ("[to confirm in the build: ...]", "[needs your OK]") is the review's, never the approved text's.
PLACEHOLDERS = ((re.compile(r"release notes follow", re.I), "Release notes follow"),
                (re.compile(r"\bTBD\b"), "TBD"), (re.compile(r"\bTODO\b"), "TODO"),
                (re.compile(r"\[pending\]", re.I), "[pending]"),
                (re.compile(r"\[(?:to confirm|needs [^\]\n]*?\bok)\b", re.I), "a review mark"))
SHOWN = 10


def die(msg):
    print(msg, file=sys.stderr)
    sys.exit(1)


def git(*args, **kw):
    r = subprocess.run(["git"] + list(args), input=kw.get("data"), stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if r.returncode != 0:
        said = r.stderr.decode("utf-8", "replace").strip().splitlines()
        die("git %s failed: %s" % (args[0], said[0] if said else "exit %d" % r.returncode))
    return r.stdout


def head_bytes(path):
    """A file's bytes as HEAD has it, or None when HEAD has no such file."""
    r = subprocess.run(["git", "cat-file", "blob", "HEAD:" + path], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    return r.stdout if r.returncode == 0 else None


def at_head(path):
    """A text file as HEAD has it, or None when HEAD has no such file."""
    data = head_bytes(path)
    if data is None:
        return None
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        die("HEAD's %s isn't UTF-8 text" % path)


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def wheel_url(v):
    return "%s/releases/download/v%s/hayfind-%s-py3-none-any.whl" % (REPO_URL, v, v)


def archive_url(v):
    return "%s/archive/refs/tags/v%s.tar.gz" % (REPO_URL, v)


def install_urls(text):
    """Every URL in text that installs hayfind from this repo: a release download, an archive, a git+ URL or a
    package file."""
    found = []
    for m in URL.finditer(text):
        u = m.group(0).rstrip(URL_END)
        if not THIS_REPO.match(u):
            continue
        low = u.lower()
        if (low.startswith("git+") or "codeload.github.com" in low or "/archive/" in low or "/releases/download/" in low
                or "/releases/latest" in low or low.endswith((".whl", ".tar.gz", ".tgz", ".zip"))):
            found.append(u)
    return found


def pins(v):
    """HEAD says version v everywhere it writes it."""
    init = at_head("src/hayfind/__init__.py")
    said = re.findall(r'^__version__ = "([^"]*)"', init or "", re.M)
    if not said or any(s != v for s in said):
        die("src/hayfind/__init__.py is not at %s" % v)
    pj = at_head(PLUGIN_JSON)
    try:
        plugin_version = json.loads(pj).get("version") if pj is not None else None
    except (ValueError, AttributeError):
        plugin_version = None
    if plugin_version != v:
        die("%s is not at %s" % (PLUGIN_JSON, v))
    allowed = (wheel_url(v), archive_url(v))
    problems = []
    texts = {}
    for path in PIN_FILES:
        text = at_head(path)
        if text is None:
            problems.append("HEAD has no %s" % path)
            continue
        texts[path] = text
        for u in install_urls(text):
            if u not in allowed:
                problems.append("%s installs from %s, not from v%s's wheel or archive" % (path, u, v))
    if "README.md" in texts and not any(a in texts["README.md"] for a in allowed):
        problems.append("README.md carries no install pinned to v%s (%s or %s)" % (v, allowed[0], allowed[1]))
    if SKILL in texts:
        named = NAMED_VERSION.findall(texts[SKILL])
        if not named:
            problems.append('%s doesn\'t say "hayfind %s or newer"' % (SKILL, v))
        problems.extend('%s says "hayfind %s or newer", not %s' % (SKILL, n, v) for n in sorted(set(named)) if n != v)
    if problems:
        die("the install pins aren't at %s:\n  %s" % (v, "\n  ".join(problems)))


# The one option the skill's line over an older copy adds before `--python 3.14`. This script forces nothing itself
# and never writes that flag out (TestTheScript holds it to that); it only reads it on the skill's line.
FORCE_WORD = "-" * 2 + "force"


def install_word_problem(words, local):
    """What is wrong with the words after `uv tool install`, or "": they must be `--python 3.14` and the file local,
    or the force option before them. Any other option (`--with`, say) could bring in something unchecked."""
    words = words.split()
    if words[-1:] != [local]:
        return "doesn't install the checked file %s" % local
    if words[:-1] not in (["--python", "3.14"], [FORCE_WORD, "--python", "3.14"]):
        return ("takes an option other than --python 3.14 and, over an older copy, the force option: %s"
                % (" ".join(words[:-1]) or "none"))
    return ""


def skill_pin(v, sha):
    """HEAD's skill installs this wheel (its SHA-256 is sha), and only after checking it: every line of the skill
    that installs anything begins `mkdir -p ~/.local/bin && ` and the download of v's wheel into ~/.local/bin under
    its own name, then (after ` && `) checks that file with `shasum -a 256 -c` against the SHA-256 written on the
    line, and only then (after ` && `) has `uv tool install` install it, with no option but `--python 3.14` and the
    force option; the skill gives at least one such line; and every SHA-256 that README.md, the plugin's README or
    the skill gives beside a hayfind wheel is this one."""
    name = "hayfind-%s-py3-none-any.whl" % v
    local = "~/.local/bin/" + name
    fetch = "curl -fsSL -o %s %s" % (local, wheel_url(v))
    start = "mkdir -p ~/.local/bin && %s && " % fetch
    problems, stale = [], {}
    for path in PIN_FILES:
        for n, line in enumerate((at_head(path) or "").splitlines(), 1):
            if WHEEL_NAME.search(line):
                for h in SHA256_HEX.findall(line):
                    if h != sha:
                        problems.append("%s:%d pins %s" % (path, n, h))
                        stale.setdefault(path, set()).add(h)
    pinned = len(problems)
    installs = 0
    for n, line in enumerate((at_head(SKILL) or "").splitlines(), 1):
        line = line.strip()
        found = list(INSTALLS.finditer(line))
        if not found:
            continue
        installs += 1
        where = "%s:%d" % (SKILL, n)
        got = line.find(fetch)
        check = CHECKED.search(line)
        if got < 0:
            problems.append("%s installs without first downloading %s to %s" % (where, wheel_url(v), local))
            continue
        if check is None or check.group(2) != name or check.start() < got:
            problems.append("%s doesn't check %s with shasum -a 256 -c after downloading it" % (where, local))
            continue
        if any(m.start() < check.end() for m in found):
            problems.append("%s installs before the SHA-256 check" % where)
            continue
        # `a && b || check && install` runs the install without the check when a and b pass: so the line must be
        # the download and its check, joined by &&, from its start
        if line[:check.start()] != start:
            problems.append("%s doesn't begin `%s` before its SHA-256 check, so a step could skip the check"
                            % (where, start))
            continue
        for m in found:
            if not m.group(0).startswith("uv tool install"):
                problems.append("%s installs with %s, not with uv tool install" % (where, m.group(0)))
            elif line[check.end():m.start()] != " && ":
                problems.append("%s: uv tool install doesn't follow the SHA-256 check with ` && `, so it could run "
                                "without it" % where)
            else:
                said = install_word_problem(SEPARATOR.split(line[m.end():], 1)[0], local)
                if said:
                    problems.append("%s: uv tool install %s" % (where, said))
    if not installs:
        problems.append("%s has no install of hayfind" % SKILL)
    if problems:
        # When the lines are right and only their SHA-256 is another wheel's, say the one command that writes it.
        fill = ""
        if len(problems) == pinned:
            old = sorted({h for hs in stale.values() for h in hs})
            fill = "\nIn the checkout, this writes it: /usr/bin/sed -i '' %s %s" % (
                " ".join("-e 's/%s/%s/g'" % (h, sha) for h in old), " ".join(sorted(stale)))
        die("the skill doesn't install %s (sha256 %s) only after checking it against that SHA-256:\n  %s\n"
            "Write this SHA-256 on the skill's install lines (the download, shasum -a 256 -c against it, then uv on "
            "the checked file) and beside the wheel wherever the READMEs give one, commit and push that, then run "
            "this again: the wheel holds nothing of claude-plugin/, so the commit builds the same wheel%s"
            % (name, sha, "\n  ".join(problems), fill))


def head_tree(prefix):
    """{path below prefix: (mode, blob id)} for HEAD's files under prefix, from git ls-tree."""
    files = {}
    for rec in git("ls-tree", "-r", "-z", "--full-tree", "HEAD", "--", prefix).split(b"\0"):
        if not rec:
            continue
        meta, name = rec.split(b"\t", 1)
        mode, kind, obj = meta.decode("ascii").split(" ")
        name = name.decode("utf-8", "surrogateescape")
        if mode not in ("100644", "100755") or kind != "blob":
            die("HEAD's %s is a %s (mode %s): a wheel carries plain files only" % (name, kind, mode))
        files[name[len(prefix):]] = (mode, obj)
    return files


def blobs(ids):
    """{blob id: bytes}, read with one git cat-file --batch."""
    out = git("cat-file", "--batch", data=b"".join(i.encode("ascii") + b"\n" for i in ids))
    got, at = {}, 0
    for i in ids:
        nl = out.index(b"\n", at)
        header = out[at:nl].decode("ascii", "replace").split(" ")
        if len(header) != 3 or header[1] != "blob":
            die("git couldn't read blob %s" % i)
        size = int(header[2])
        got[i] = out[nl + 1:nl + 1 + size]
        at = nl + 1 + size + 1
    return got


def wheel(v, path):
    """The wheel is HEAD's src/hayfind/ as version v, and nothing else; prints its sha256."""
    want = "hayfind-%s-py3-none-any.whl" % v
    if os.path.basename(path) != want:
        die("the wheel must be named %s, not %s" % (want, os.path.basename(path)))
    if not os.path.isfile(path):
        die("no wheel at %s" % path)
    distinfo = "hayfind-%s.dist-info" % v
    try:
        z = zipfile.ZipFile(path)
    except (zipfile.BadZipFile, OSError) as e:
        die("%s isn't a wheel: %s" % (path, e))
    with z:
        infos = z.infolist()
        names = [i.filename for i in infos]
        if len(set(names)) != len(names):
            die("%s names an entry twice" % want)
        tops, entries = set(), {}
        for info in infos:
            n = info.filename
            parts = n.split("/")
            if n.startswith("/") or "\\" in n or any(p in ("", ".", "..") for p in parts[:-1]) or parts[-1] in (".", ".."):
                die("%s holds an entry named %r" % (want, n))
            if len(parts) == 1:
                die("%s holds a file %r at its top: a wheel holds only hayfind/ and %s/" % (want, n, distinfo))
            tops.add(parts[0])
            if not n.endswith("/"):
                entries[n] = info
        if tops != {"hayfind", distinfo}:
            die("%s must hold only hayfind/ and %s/; it holds %s" % (want, distinfo, ", ".join(sorted(tops))))
        try:
            meta = z.read(distinfo + "/METADATA").decode("utf-8")
        except KeyError:
            die("%s has no %s/METADATA" % (want, distinfo))
        except UnicodeDecodeError:
            die("%s's METADATA isn't UTF-8" % want)
        fields = header_fields(meta)
        if field(fields, "Name") != ["hayfind"] or field(fields, "Version") != [v]:
            said = ["%s: %s" % f for f in fields if f[0] in ("Name", "Version")]
            die("%s's METADATA must say Name: hayfind and Version: %s; it says %s" % (want, v, "; ".join(said) or "neither"))
        head = head_tree("src/hayfind/")
        if not head:
            die("HEAD has no src/hayfind/")
        content = blobs(sorted({obj for _, obj in head.values()}))
        dirs = {"hayfind/"}
        for rel in head:
            parts = rel.split("/")[:-1]
            for k in range(1, len(parts) + 1):
                dirs.add("hayfind/" + "/".join(parts[:k]) + "/")
        problems = []
        for n in names:
            if n.endswith("/") and n.startswith("hayfind/") and n not in dirs:
                problems.append("an extra folder %s" % n)
        inside = {n[len("hayfind/"):]: info for n, info in entries.items() if n.startswith("hayfind/")}
        for rel in sorted(set(head) - set(inside)):
            problems.append("missing hayfind/%s" % rel)
        for rel in sorted(set(inside) - set(head)):
            problems.append("an extra file hayfind/%s, not in HEAD's src/hayfind/" % rel)
        for rel in sorted(set(head) & set(inside)):
            info = inside[rel]
            mode = info.external_attr >> 16
            if stat.S_IFMT(mode) not in (0, stat.S_IFREG):
                problems.append("hayfind/%s isn't a plain file (mode %o)" % (rel, mode))
                continue
            if z.read(info) != content[head[rel][1]]:
                problems.append("hayfind/%s differs from HEAD's" % rel)
            if bool(mode & 0o111) != (head[rel][0] == "100755"):
                problems.append("hayfind/%s's executable bit differs from HEAD's (mode %s there)" % (rel, head[rel][0]))
        problems.extend(dist_info(z, distinfo, names, fields))
        if problems:
            more = len(problems) - SHOWN
            die("%s isn't what HEAD's src/hayfind/ and pyproject.toml make at %s:\n  %s%s"
                % (want, v, "\n  ".join(problems[:SHOWN]), "\n  and %d more" % more if more > 0 else ""))
    print(sha256(path))


def header_fields(text):
    """The header fields of a METADATA or WHEEL file, as (name, value) pairs in order. A line starting with
    whitespace continues the field before it; the first blank line ends the headers."""
    fields = []
    for line in re.split(r"\r?\n\r?\n", text, maxsplit=1)[0].splitlines():
        if line[:1] in (" ", "\t") and fields:
            fields[-1] = (fields[-1][0], fields[-1][1] + "\n" + line.strip())
        elif ":" in line:
            name, _, value = line.partition(":")
            fields.append((name.strip(), value.strip()))
    return fields


def field(fields, name):
    return [value for key, value in fields if key == name]


def norm(name):
    """A project or extra name as PEP 503 normalises it."""
    return re.sub(r"[-_.]+", "-", name).lower()


def specifiers(text):
    """A version specifier set, sorted, without spaces: >=3.9,<3.15 and <3.15, >=3.9 compare equal."""
    return sorted(re.sub(r"\s+", "", p).lower() for p in text.split(",") if p.strip())


REQUIREMENT = re.compile(r"^\s*([A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?)\s*(?:\[([^\]]*)\])?\s*(.*?)\s*$", re.S)


def requirement(text, extra=None):
    """A requirement as a tuple that every spelling of it compares equal in, or None when it doesn't parse: the
    normalised name, its extras, its specifiers (or its URL) and its marker without spaces, with single quotes.
    Given an extra, the marker becomes the one hatchling writes for that extra's requirement in METADATA:
    `extra == '<extra>'`, or `(<marker>) and extra == '<extra>'` when the requirement has a marker of its own."""
    req, _, marker = text.partition(";")
    m = REQUIREMENT.match(req)
    if not m:
        return None
    name, extras, rest = m.groups()
    rest = rest.strip()
    if rest.startswith("@"):
        spec = ("@", rest[1:].strip())
    else:
        spec = tuple(specifiers(rest[1:-1] if rest.startswith("(") and rest.endswith(")") else rest))
    marker = marker.strip()
    if extra is not None:
        marker = "(%s) and extra == '%s'" % (marker, extra) if marker else "extra == '%s'" % extra
    marker = re.sub(r"\s+", "", marker.replace('"', "'"))
    marker = re.sub(r"extra=='([^']*)'", lambda e: "extra=='%s'" % norm(e.group(1)), marker)
    return (norm(name), tuple(sorted(norm(e) for e in (extras or "").split(",") if e.strip())), spec, marker)


def pyproject():
    """HEAD's pyproject.toml's [project] table."""
    text = at_head("pyproject.toml")
    if text is None:
        die("HEAD has no pyproject.toml")
    try:
        import tomllib
    except ImportError:
        die("the release Python must be 3.11 or newer: the wheel check reads pyproject.toml with tomllib "
            "(this is Python %d.%d)" % sys.version_info[:2])
    try:
        project = tomllib.loads(text).get("project")
    except ValueError as e:
        die("HEAD's pyproject.toml isn't TOML: %s" % e)
    if not isinstance(project, dict):
        die("HEAD's pyproject.toml has no [project] table")
    unread = sorted(set(project.get("dynamic") or ()) & {"requires-python", "dependencies", "optional-dependencies",
                                                         "scripts", "gui-scripts", "entry-points", "license-files"})
    if unread:
        die("HEAD's pyproject.toml leaves %s dynamic: the wheel check compares the wheel with what pyproject.toml "
            "says, so it can't check those" % ", ".join(unread))
    return project


def dist_info(z, distinfo, names, fields):
    """What is wrong with the wheel's dist-info, against what hatchling writes from HEAD's pyproject.toml:
    METADATA's Requires-Python, Provides-Extra and Requires-Dist, entry_points.txt, each licence file, a WHEEL
    tagged py3-none-any, and no other file."""
    project = pyproject()
    problems = []
    below = [n[len(distinfo) + 1:] for n in names if n.startswith(distinfo + "/") and n != distinfo + "/"]
    files = {n for n in below if not n.endswith("/")}
    folders = {n for n in below if n.endswith("/")}

    groups = {}
    for key, group in (("scripts", "console_scripts"), ("gui-scripts", "gui_scripts")):
        if project.get(key):
            groups[group] = dict(project[key])
    for group, table in sorted((project.get("entry-points") or {}).items()):
        if table:
            groups[group] = dict(table)
    licences = project.get("license-files")
    if not isinstance(licences, list) or not licences:
        die("HEAD's pyproject.toml names no license-files: the wheel check compares each licence file the wheel "
            "carries with HEAD's, so name them")
    for p in licences:
        if not isinstance(p, str) or any(c in p for c in "*?[") or p.startswith("/") or ".." in p.split("/"):
            die("HEAD's pyproject.toml's license-files holds %r: the wheel check takes plain paths only" % (p,))
    wanted = {"METADATA", "WHEEL", "RECORD"} | {"licenses/" + p for p in licences}
    if groups:
        wanted.add("entry_points.txt")
    wanted_folders = {"/".join(p.split("/")[:k]) + "/" for p in wanted for k in range(1, len(p.split("/")))}
    problems.extend("an extra file %s/%s" % (distinfo, n) for n in sorted(files - wanted))
    problems.extend("no %s/%s" % (distinfo, n) for n in sorted(wanted - files))
    problems.extend("an extra folder %s/%s" % (distinfo, n) for n in sorted(folders - wanted_folders))

    if "WHEEL" in files:
        wf = header_fields(z.read(distinfo + "/WHEEL").decode("utf-8", "replace"))
        for name, expect in (("Wheel-Version", "1.0"), ("Root-Is-Purelib", "true"), ("Tag", "py3-none-any")):
            if field(wf, name) != [expect]:
                problems.append("WHEEL says %s: %s, not %s" % (name, ", ".join(field(wf, name)) or "nothing", expect))

    rp = project.get("requires-python")
    got = field(fields, "Requires-Python")
    if rp is None:
        if got:
            problems.append("METADATA says Requires-Python: %s; pyproject.toml has none" % got[0])
    elif len(got) != 1 or specifiers(got[0]) != specifiers(rp):
        problems.append("METADATA says Requires-Python: %s, not pyproject.toml's %s"
                        % (", ".join(got) or "nothing", rp))

    optional = project.get("optional-dependencies") or {}
    want_extras = sorted(norm(k) for k in optional)
    got_extras = sorted(norm(x) for x in field(fields, "Provides-Extra"))
    if got_extras != want_extras:
        problems.append("METADATA provides the extras %s, not pyproject.toml's %s"
                        % (", ".join(got_extras) or "none", ", ".join(want_extras) or "none"))
    want = {}
    for d in project.get("dependencies") or []:
        want.setdefault(requirement(d), d)
    for extra, ds in sorted(optional.items()):
        for d in ds:
            c = requirement(d, norm(extra))
            if c is not None and c[0] == "hayfind":
                die("pyproject.toml's %s extra names hayfind itself, which hatchling folds into the other extras: the "
                    "wheel check doesn't, so compare the wheel's Requires-Dist by hand and teach it" % extra)
            want.setdefault(c, "%s (extra %s)" % (d, extra))
    if None in want:
        die("HEAD's pyproject.toml has a requirement the wheel check can't read: %s" % want[None])
    seen = set()
    for line in field(fields, "Requires-Dist"):
        c = requirement(line)
        if c is None or c not in want:
            problems.append("METADATA requires %s, which pyproject.toml doesn't" % line)
        elif c in seen:
            problems.append("METADATA requires %s twice" % line)
        seen.add(c)
    problems.extend("METADATA doesn't require %s, as pyproject.toml does" % want[c] for c in sorted(set(want) - seen))

    if "entry_points.txt" in files:
        parser = configparser.ConfigParser(interpolation=None, delimiters=("=",))
        parser.optionxform = str
        try:
            parser.read_string(z.read(distinfo + "/entry_points.txt").decode("utf-8"))
        except (configparser.Error, UnicodeDecodeError) as e:
            problems.append("entry_points.txt doesn't parse: %s" % str(e).splitlines()[0])
        else:
            got_groups = {s: {k: val.strip() for k, val in parser.items(s)} for s in parser.sections()}
            got_groups = {s: t for s, t in got_groups.items() if t}
            for group in sorted(set(got_groups) | set(groups)):
                have, need = got_groups.get(group, {}), groups.get(group, {})
                for name in sorted(set(have) | set(need)):
                    if have.get(name) != need.get(name):
                        problems.append("entry_points.txt's [%s] %s is %s, not pyproject.toml's %s"
                                        % (group, name, have.get(name, "missing"), need.get(name, "nothing")))

    for p in licences:
        if "licenses/" + p not in files:
            continue
        data = head_bytes(p)
        if data is None:
            problems.append("HEAD has no %s, which pyproject.toml's license-files names" % p)
        elif z.read("%s/licenses/%s" % (distinfo, p)) != data:
            problems.append("%s/licenses/%s differs from HEAD's %s" % (distinfo, p, p))
    return problems


def check_notes(path):
    """The notes file holds the approved text: there, not empty, no placeholder."""
    if not os.path.isfile(path):
        die("no notes file at %s: write the approved release notes there" % path)
    try:
        text = Path(path).read_text(encoding="utf-8")
    except UnicodeDecodeError:
        die("the notes file %s isn't UTF-8 text" % path)
    if not text.strip():
        die("the notes file %s is empty" % path)
    for pattern, what in PLACEHOLDERS:
        if pattern.search(text):
            die("the notes file %s still holds %s: the release notes must be the approved text" % (path, what))
    return text


def notes(path):
    """check_notes, then the notes file's sha256."""
    check_notes(path)
    print(sha256(path))


def same_text(a, b):
    """Two release texts are the same apart from line endings and trailing spaces."""
    def plain(t):
        lines = (t or "").replace("\r\n", "\n").replace("\r", "\n").split("\n")
        return "\n".join(line.rstrip() for line in lines).strip()
    return plain(a) == plain(b)


def no_skips(report, rc):
    root = ET.parse(report).getroot()
    suites = [root] if root.tag == "testsuite" else root.findall("testsuite")
    count = {k: sum(int(s.get(k, 0)) for s in suites) for k in ("tests", "skipped", "failures", "errors")}
    if int(rc) != 0 or count["skipped"] or count["failures"] or count["errors"] or not count["tests"]:
        die("the repo-level tests must all run and pass: %d tests, %d skipped, %d failed, %d errors (pytest exit %s)"
            % (count["tests"], count["skipped"], count["failures"], count["errors"], rc))


def gh_answer(path, err, rc, what):
    """The JSON gh api printed, or None for a 404. Any other failure (auth, network, rate limit) stops here with
    gh's own words, so a setting that is on is never reported as off."""
    try:
        body = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        body = None
    try:
        said = [ln.strip() for ln in Path(err).read_text(encoding="utf-8", errors="replace").splitlines() if ln.strip()]
    except OSError:
        said = []
    if int(rc) == 0:
        if body is None:
            die("couldn't read %s for %s: GitHub's answer isn't JSON" % (what, SLUG))
        return body
    if any("HTTP 404" in ln for ln in said) or (
            isinstance(body, dict) and (str(body.get("status")) == "404" or body.get("message") == "Not Found")):
        return None
    die("couldn't read %s for %s: %s" % (what, SLUG, said[0] if said else "gh api exited %s" % rc))


def immutable(path, err, rc):
    """The endpoint answers 404 while immutable releases are off, and 200 {enabled: false} too."""
    answer = gh_answer(path, err, rc, "the immutable-releases setting")
    if not (isinstance(answer, dict) and answer.get("enabled") is True):
        die("immutable releases are off for %s: turn them on in the repo's settings (Settings, General, Releases) "
            "before tagging" % SLUG)


def ci_ok(path, err, rc, head):
    """HEAD's check run named ci-ok, the latest one GitHub lists for it, concluded success."""
    answer = gh_answer(path, err, rc, "the check runs of %s" % head)
    if answer is None:
        die("GitHub has no commit %s: push and wait for ci-ok" % head)
    runs = answer.get("check_runs") if isinstance(answer, dict) else None
    if not isinstance(runs, list):
        die("couldn't read the check runs of %s: GitHub's answer has no check_runs list" % head)
    mine = [r for r in runs if isinstance(r, dict) and r.get("name") == "ci-ok" and r.get("head_sha") == head]
    if not mine:
        total = answer.get("total_count")
        if isinstance(total, int) and total > len(runs):
            die("GitHub lists %d check runs for %s, more than one page holds, and none on the page read is ci-ok: "
                "look at ci-ok on GitHub" % (total, head))
        die("no ci-ok check run on %s yet: push and wait for ci-ok" % head)
    latest = max(mine, key=lambda r: r.get("id") if isinstance(r.get("id"), int) else -1)
    if latest.get("status") != "completed":
        die("ci-ok on %s hasn't finished (%s): wait for ci-ok" % (head, latest.get("status")))
    if latest.get("conclusion") != "success":
        die("ci-ok on %s concluded %s: fix it, push and wait for ci-ok" % (head, latest.get("conclusion")))


def asset_problem(assets, name, size, digest):
    """None when the assets are exactly this wheel, uploaded; otherwise what they are instead."""
    if not isinstance(assets, list) or len(assets) != 1 or not isinstance(assets[0], dict):
        listed = [a.get("name") if isinstance(a, dict) else a for a in assets] if isinstance(assets, list) else assets
        return "%s asset(s) (%s)" % (len(assets) if isinstance(assets, list) else "no list of", listed)
    a = assets[0]
    if a.get("name") != name:
        return "the asset %r" % a.get("name")
    if a.get("state") != "uploaded":
        return "%s in state %r" % (name, a.get("state"))
    if a.get("size") != size:
        return "%s of %s bytes, not %d" % (name, a.get("size"), size)
    given = a.get("digest")
    if given is not None:
        if not (isinstance(given, str) and given.lower() == "sha256:" + digest):
            return "%s with digest %r, not sha256:%s" % (name, given, digest)
    return None


def unchanged(path, checked_sha):
    """The file is still the one that was checked."""
    if not os.path.isfile(path) or sha256(path) != checked_sha:
        die("%s changed since it was checked, so it isn't the file that passed the checks: run this again" % path)


RELEASE_TAG = re.compile(r"v(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)")
BENCH_CONTRACT = "hayfind-bench-belebele"
GATE_2B_EMBEDDER = "voyage-4-nano"


def prev_tag(v):
    """The last release, whose code Gate 2b compares this release's with: the newest vX.Y.Z tag merged into HEAD
    whose version is below v. A tag of another form (v1.2, v1.2.3-rc1) or on a branch HEAD doesn't hold is never
    it, and neither is this release's own tag (a rerun finds that one at HEAD)."""
    this = tuple(int(x) for x in v.split("."))
    found = []
    for name in git("tag", "--merged", "HEAD", "--list", "v*").decode("utf-8", "replace").split():
        m = RELEASE_TAG.fullmatch(name)
        if m and tuple(int(x) for x in m.groups()) < this:
            found.append((tuple(int(x) for x in m.groups()), name))
    if not found:
        die("no release tag below v%s is merged into HEAD (git tag --merged HEAD): Gate 2b compares voyage-4-nano's "
            "vectors with the last release's code, so this checkout needs the release tags (git fetch --tags)" % v)
    print(max(found)[1])


def account_hub():
    """The account's Hugging Face hub cache, as the real-model gate reads it: the home folder from the password
    database, never $HOME."""
    import pwd
    print(os.path.join(pwd.getpwuid(os.getuid()).pw_dir, ".cache", "huggingface", "hub"))


def bench_run(path, side):
    """A Belebele run's result.json, if it is a finished run with real models on Belebele's published files."""
    try:
        with open(path, encoding="utf-8") as f:
            run = json.load(f)
    except (OSError, ValueError):
        die("Gate 2b: %s left no result to compare (%s)" % (side, path))
    if not isinstance(run, dict) or run.get("contract") != BENCH_CONTRACT or "failed" in run:
        die("Gate 2b: %s isn't a finished Belebele run (%s)" % (side, path))
    if run.get("fake_models") is not False:
        die("Gate 2b: %s didn't run on real models" % side)
    dataset = run.get("dataset") if isinstance(run.get("dataset"), dict) else {}
    if dataset.get("hashes_match") != "match":
        die("Gate 2b: %s didn't run on Belebele's published files" % side)
    models = run.get("models") if isinstance(run.get("models"), dict) else {}
    if models.get("embedder") != GATE_2B_EMBEDDER:
        die("Gate 2b: %s ran %r, not %s" % (side, models.get("embedder"), GATE_2B_EMBEDDER))
    if not isinstance(run.get("vectors_sha256"), dict) or not run["vectors_sha256"]:
        die("Gate 2b: %s holds no vector hashes" % side)
    return run, dataset, models


def same_vectors(prev_path, this_path, prev):
    """Gate 2b's verdict on the two Belebele runs: the last release's code (prev, its tag) and this release's, on
    one venv. Both must be finished runs on real models with the same data; this one must have loaded voyage-4-nano
    with hayfind's own class. When the two embedder tags differ, voyage-4-nano's lock changed since prev, so the
    vectors are a new space and aren't compared; otherwise every language's passage and question hashes must be
    equal."""
    p_run, p_data, p_models = bench_run(prev_path, "the run on %s's code" % prev)
    t_run, t_data, t_models = bench_run(this_path, "the run on this release's code")
    if p_data.get("files") != t_data.get("files") or p_data.get("questions_sha256") != t_data.get("questions_sha256"):
        die("Gate 2b: the two runs didn't read the same Belebele data")
    cls = t_models.get("embedder_class")
    if not (isinstance(cls, str) and cls.startswith("hayfind.")):
        die("Gate 2b: this release's run loaded %s with %r, not hayfind's own class" % (GATE_2B_EMBEDDER, cls))
    p_tag, t_tag = p_models.get("embedder_tag"), t_models.get("embedder_tag")
    if not p_tag or not t_tag:
        die("Gate 2b: a run doesn't name %s's lock (embedder_tag)" % GATE_2B_EMBEDDER)
    if p_tag != t_tag:
        print("Gate 2b: %s's lock changed since %s: a new space, not compared" % (GATE_2B_EMBEDDER, prev))
        return
    p_vec, t_vec = p_run["vectors_sha256"], t_run["vectors_sha256"]
    differ = []
    for lang in sorted(set(p_vec) | set(t_vec)):
        a = p_vec.get(lang) if isinstance(p_vec.get(lang), dict) else {}
        b = t_vec.get(lang) if isinstance(t_vec.get(lang), dict) else {}
        sides = [k for k in ("passages", "questions") if not a.get(k) or a.get(k) != b.get(k)]
        if sides:
            differ.append("%s (%s)" % (lang, " and ".join(sides)))
    if differ:
        die("Gate 2b: %s's vectors with this release's code differ from %s's in %s"
            % (GATE_2B_EMBEDDER, prev, ", ".join(differ)))
    print("Gate 2b: %s gives the same vectors as %s's code in %d language%s (%s)"
          % (GATE_2B_EMBEDDER, prev, len(p_vec), "" if len(p_vec) == 1 else "s", ", ".join(sorted(p_vec))))


def release(tag, v, wheel_path, wheel_sha, notes_path, notes_sha, one, one_err, one_rc, listing, listing_err,
            listing_rc):
    """missing, draft-empty, draft-ours or published; anything else stops here.

    It runs before every change the script makes to the release, so the wheel and the notes are checked again
    each time: still the files that passed the checks. A published release is found by its tag; a draft only in
    the release list. A published one must carry the approved title and notes and not be a pre-release."""
    name = os.path.basename(wheel_path)
    unchanged(wheel_path, wheel_sha)
    text = check_notes(notes_path)
    unchanged(notes_path, notes_sha)
    checked_sha = wheel_sha
    size = os.path.getsize(wheel_path)
    rel = gh_answer(one, one_err, one_rc, "the %s release" % tag)
    if rel is not None:
        if not isinstance(rel, dict) or rel.get("tag_name") != tag:
            die("GitHub answered with the release for %r, not %s" % (rel.get("tag_name") if isinstance(rel, dict) else rel, tag))
    else:
        listed = gh_answer(listing, listing_err, listing_rc, "the release list")
        if not isinstance(listed, list):
            die("couldn't read the release list for %s: GitHub's answer isn't a list" % SLUG)
        matches = [r for r in listed if isinstance(r, dict) and r.get("tag_name") == tag]
        if len(matches) > 1:
            die("GitHub lists %d releases for %s: delete the extra drafts on GitHub, then run this again" % (len(matches), tag))
        if not matches:
            if len(listed) >= 100:
                die("GitHub's first page lists 100 releases and none is %s: look on GitHub for a draft of it" % tag)
            print("missing")
            return
        rel = matches[0]
    assets = rel.get("assets")
    if rel.get("draft") is True:
        if assets == []:
            print("draft-empty")
            return
        problem = asset_problem(assets, name, size, checked_sha)
        if problem:
            die("the %s draft on GitHub holds %s, not exactly %s: delete that draft on GitHub, then run this again"
                % (tag, problem, name))
        print("draft-ours")
        return
    if rel.get("draft") is not False:
        die("couldn't tell whether the %s release is a draft" % tag)
    if rel.get("immutable") is not True:
        die("the %s release isn't immutable" % tag)
    problem = asset_problem(assets, name, size, checked_sha)
    if problem:
        die("the published %s release holds %s, not exactly %s; a published release can't change, so the fix is "
            "the next version" % (tag, problem, name))
    wrong = []
    if rel.get("name") != "hayfind " + v:
        wrong.append("its title is %r, not 'hayfind %s'" % (rel.get("name"), v))
    if rel.get("prerelease") is not False:
        wrong.append("it is marked a pre-release" if rel.get("prerelease") else "couldn't tell whether it is a pre-release")
    if not same_text(rel.get("body"), text):
        wrong.append("its notes aren't the text of %s" % notes_path)
    if wrong:
        die("the published %s release isn't the approved one: %s. Its title, notes and pre-release flag stay editable "
            "after publishing: set them on GitHub (the title 'hayfind %s', the notes file's text, not a pre-release), "
            "then run this again" % (tag, "; ".join(wrong), v))
    print("published")


if __name__ == "__main__":
    cmd, args = sys.argv[1], sys.argv[2:]
    {"pins": pins, "skill-pin": skill_pin, "wheel": wheel, "notes": notes, "no-skips": no_skips,
     "immutable": immutable, "ci-ok": ci_ok, "unchanged": unchanged, "release": release, "prev-tag": prev_tag,
     "account-hub": account_hub, "same-vectors": same_vectors}[cmd](*args)
PY
helper() { "$py" -I -B "$work/helper.py" "$@"; }

# 1. The cheap checks: HEAD's versions and pins, the wheel against HEAD, the skill's SHA-256 pin against the wheel,
# the notes, the real-model gate's script, and what Gate 2b needs: its benchmark, its data and the last release's
# code.
helper pins "$v"
wheel_sha="$(helper wheel "$v" "$wheel")"
helper skill-pin "$v" "$wheel_sha"
notes_sha="$(helper notes "$notes")"
[ -x scripts/models-local.sh ] || { echo "scripts/models-local.sh is missing or not executable: the real-model gate must pass before a release" >&2; exit 1; }
[ -f scripts/bench_belebele.py ] || { echo "scripts/bench_belebele.py is missing: Gate 2b runs it" >&2; exit 1; }
[ -n "$belebele_dir" ] || { echo "HAYFIND_RELEASE_BELEBELE_DIR isn't set: name the Belebele data folder Gate 2b runs on (scripts/bench_belebele.py fetch --data DIR fills one)" >&2; exit 1; }
[ -d "$belebele_dir" ] || { echo "HAYFIND_RELEASE_BELEBELE_DIR ($belebele_dir) isn't a folder: name the Belebele data folder Gate 2b runs on" >&2; exit 1; }
[ -n "$bench_conditions" ] || { echo "HAYFIND_RELEASE_BENCH_CONDITIONS isn't set: name the shared bench_conditions.py that scripts/bench_conditions.py must equal" >&2; exit 1; }
[ -f "$bench_conditions" ] || { echo "HAYFIND_RELEASE_BENCH_CONDITIONS ($bench_conditions) isn't a file: name the shared bench_conditions.py" >&2; exit 1; }
cmp -s scripts/bench_conditions.py "$bench_conditions" || { echo "scripts/bench_conditions.py isn't the shared copy ($bench_conditions) byte for byte: copy it in again and commit it" >&2; exit 1; }
prev_tag="$(helper prev-tag "$v")"
mkdir "$work/prev"
git archive "refs/tags/$prev_tag" src | tar -x -C "$work/prev"
[ -d "$work/prev/src/hayfind" ] || { echo "$prev_tag holds no src/hayfind: Gate 2b has no last release's code to run" >&2; exit 1; }
hub="$(helper account-hub)"

# 2. A clean tree on main, and the identity. A release is cut from main: pushing HEAD from another branch would
# publish that branch and tag a commit main doesn't have.
[ -z "$(git status --porcelain)" ] || { echo "commit everything first" >&2; exit 1; }
branch="$(git symbolic-ref --short -q HEAD || true)"
[ "$branch" = main ] || { echo "release from main: this checkout is on ${branch:-a detached HEAD}" >&2; exit 1; }

# hayfind is published as RazorII. A fresh clone takes the global git identity, so check the identity the tag
# will carry before anything is tagged. main's commits reach GitHub before this runs (Gate 4 requires HEAD to be
# GitHub's main), so their identity is checked where they are pushed; a commit GitHub's main lacks is checked here
# too, for a clearer refusal than Gate 4's, but in a run that can pass there is none.
cfg_name="$(git config user.name || true)"
cfg_email="$(git config user.email || true)"
[ -n "$cfg_name" ] && [ -n "$cfg_email" ] || { echo "git config user.name and user.email must be set in this checkout ($publisher, $noreply); found: '${cfg_name}' '${cfg_email}'" >&2; exit 1; }
# ls-remote --exit-code: 0 means GitHub has a main, 2 means it has none; anything else is a failure to ask,
# which must never pass for "no main" (that would check a different set of commits).
range=HEAD
remote_main=""
rc=0
git ls-remote --exit-code --heads origin main > /dev/null 2> "$work/ls-remote.err" || rc=$?
case "$rc" in
  0)
    git fetch --quiet origin main
    git merge-base --is-ancestor FETCH_HEAD HEAD || { echo "GitHub's main has commits this checkout lacks (a merged pull request?): git pull --ff-only origin main first" >&2; exit 1; }
    remote_main="$(git rev-parse FETCH_HEAD)"
    range=FETCH_HEAD..HEAD ;;
  2) ;;
  *) echo "couldn't ask GitHub for its main branch (git ls-remote exit $rc): $(head -n 1 "$work/ls-remote.err")" >&2; exit 1 ;;
esac
names="$( { git log --format='%an%n%cn' "$range"; echo "$cfg_name"; } | sort -u)"
[ "$names" = "$publisher" ] || { echo "commits and the tag must be by $publisher (git config user.name $publisher); found: $(echo $names)" >&2; exit 1; }
emails="$( { git log --format='%ae%n%ce' "$range"; echo "$cfg_email"; } | sort -u)"
[ "$emails" = "$noreply" ] || { echo "commits and the tag must carry $noreply (git config user.email $noreply); found: $(echo $emails)" >&2; exit 1; }

# 3. Gate 3: immutable releases on. The endpoint answers 404 while they're off; any other gh failure is reported
# as itself.
rc=0
gh api "repos/$slug/immutable-releases" > "$work/immutable.json" 2> "$work/immutable.err" || rc=$?
helper immutable "$work/immutable.json" "$work/immutable.err" "$rc"

# 4. Gate 4: CI passed on exactly this commit, on GitHub's main.
head_sha="$(git rev-parse HEAD)"
[ "$remote_main" = "$head_sha" ] || { echo "HEAD ($head_sha) isn't GitHub's main: push and wait for ci-ok" >&2; exit 1; }
rc=0
gh api "repos/$slug/commits/$head_sha/check-runs?per_page=100" > "$work/checks.json" 2> "$work/checks.err" || rc=$?
helper ci-ok "$work/checks.json" "$work/checks.err" "$rc" "$head_sha"

# 5. Gate 1: the repo-level tests, strict. A missing document, a left-over TBD marker or a module the hygiene
# test would pass over fails instead of skipping.
rc=0
HAYFIND_RELEASE_STRICT=1 "$py" -B -m pytest -q -p no:cacheprovider -rs --junitxml "$work/repo.xml" \
  tests/test_release.py tests/test_workflows.py tests/test_hygiene.py || rc=$?
[ -f "$work/repo.xml" ] || { echo "the repo-level tests didn't run (pytest exit $rc)" >&2; exit 1; }
helper no-skips "$work/repo.xml" "$rc"

# 6. Gate 2: the real models on this Mac with this wheel, nothing skipped, the network-denied run included. It
# and Gate 2b come last before the tag. Its test home is kept for Gate 2b's venv. It lives under /tmp, not in
# $work: the server's socket sits in it, and a socket's path may be at most 103 bytes, which $work's folder under
# /var/folders leaves no room for.
gate_home="$(mktemp -d /tmp/hfr.XXXXXX)"
if [ -n "$gpu_lock_dir" ]; then
  PYTHON="$py" scripts/models-local.sh --wheel "$wheel" --tier small --keep --home "$gate_home" --gpu-lock-dir "$gpu_lock_dir" --share-gpu-lock
else
  PYTHON="$py" scripts/models-local.sh --wheel "$wheel" --tier small --keep --home "$gate_home"
fi

# 7. Gate 2b: voyage-4-nano's vectors on Belebele with the last release's code and with this checkout's, on Gate 2's
# venv, so only hayfind's code differs between the two runs. The tree is clean (step 2), so src/ is HEAD's. The runs
# compare vectors, not times, so they record no conditions.
venv_py="$gate_home/.hayfind/venv/bin/python"
[ -x "$venv_py" ] || { echo "Gate 2 left no venv at $venv_py: Gate 2b runs the benchmark on it" >&2; exit 1; }
for side in prev this; do
  if [ "$side" = prev ]; then src="$work/prev/src"; else src="$top/src"; fi
  if [ -n "$gpu_lock_dir" ]; then
    /usr/bin/python3 -I scripts/bench_belebele.py run --data "$belebele_dir" --tier small --embedder voyage-4-nano --hub "$hub" --test-home "$work/bench-$side" --out "$work/out-$side" --label "$side" --hayfind-src "$src" --venv-python "$venv_py" --no-conditions --gpu-lock-dir "$gpu_lock_dir" --share-gpu-lock
  else
    /usr/bin/python3 -I scripts/bench_belebele.py run --data "$belebele_dir" --tier small --embedder voyage-4-nano --hub "$hub" --test-home "$work/bench-$side" --out "$work/out-$side" --label "$side" --hayfind-src "$src" --venv-python "$venv_py" --no-conditions
  fi
done
helper same-vectors "$work/out-prev/result.json" "$work/out-this/result.json" "$prev_tag"
rm -rf "$gate_home"
gate_home=""
# The wheel and the notes are still the files the cheap checks passed: nothing the gates ran changed them.
helper unchanged "$wheel" "$wheel_sha"
helper unchanged "$notes" "$notes_sha"

# The tag. A rerun after a failed push finds its own annotated tag already at HEAD and pushes it again. A tag
# anywhere else, or a lightweight one, stops here, and git tag -a never replaces one.
tag_type="$(git cat-file -t "refs/tags/$tag" 2>/dev/null || true)"
if [ -n "$tag_type" ]; then
  if [ "$tag_type" != tag ] || [ "$(git rev-parse "refs/tags/$tag^{commit}")" != "$head_sha" ]; then
    echo "fatal: tag '$tag' already exists and isn't this release's annotated tag at HEAD; it is never replaced" >&2
    exit 1
  fi
else
  git tag -a "$tag" -m "hayfind $v"
fi
tagger="$(git for-each-ref --format='%(taggername)|%(taggeremail)' "refs/tags/$tag")"
tagger_name="${tagger%%|*}"; tagger_email="${tagger#*|}"; tagger_email="${tagger_email#<}"; tagger_email="${tagger_email%>}"
if [ "$tagger_name" != "$publisher" ] || [ "$tagger_email" != "$noreply" ]; then
  echo "the tag $tag must be by $publisher <$noreply>; it is by $tagger_name <$tagger_email>. Delete it (git tag -d $tag), fix the identity, and run this again" >&2
  exit 1
fi

# HEAD is GitHub's main already (Gate 4), so this push carries the tag; --atomic keeps a main that moved on
# GitHub meanwhile (a merged pull request) from taking the tag: the push of HEAD to main is refused, and the tag
# with it.
git push --atomic origin HEAD "refs/tags/$tag"
git ls-remote --exit-code --tags origin "refs/tags/$tag" >/dev/null || { echo "$tag did not reach GitHub" >&2; exit 1; }
echo "$tag is on GitHub"

# The release, as GitHub has it now: missing, draft-empty, draft-ours (a draft holding exactly this wheel) or
# published (immutable, holding exactly this wheel, with the approved title and notes, not a pre-release). The
# helper stops on anything else, and first checks again that the wheel and the notes are the files the cheap
# checks passed: it runs before every change made to the release below.
read_release() {
  local one_rc=0 list_rc=0
  gh api "repos/$slug/releases/tags/$tag" > "$work/release.json" 2> "$work/release.err" || one_rc=$?
  gh api "repos/$slug/releases?per_page=100" > "$work/releases.json" 2> "$work/releases.err" || list_rc=$?
  state="$(helper release "$tag" "$v" "$wheel" "$wheel_sha" "$notes" "$notes_sha" \
    "$work/release.json" "$work/release.err" "$one_rc" "$work/releases.json" "$work/releases.err" "$list_rc")"
}
# GitHub's release listing can lag a change by a few seconds, so look again before giving up.
read_release_past() {
  local _
  for _ in 1 2 3 4 5 6 7 8 9 10; do
    read_release
    [ "$state" = "$1" ] || return 0
    sleep 3
  done
}
state=""
read_release
if [ "$state" = missing ]; then
  gh release create "$tag" --repo "$slug" --verify-tag --draft --title "hayfind $v" --notes-file "$notes"
  read_release_past missing
  [ "$state" = draft-empty ] || { echo "the $tag draft didn't appear on GitHub (found: $state)" >&2; exit 1; }
fi
if [ "$state" = draft-empty ]; then
  gh release upload "$tag" "$wheel" --repo "$slug"
  read_release_past draft-empty
fi
# Publishing sets the title, the notes and the pre-release flag as well, so whatever a draft found on GitHub said
# (an earlier run's notes, a draft made by hand), only the approved text goes public.
if [ "$state" = draft-ours ]; then
  echo "the $tag draft holds exactly $(basename "$wheel"); publishing it"
  gh release edit "$tag" --repo "$slug" --draft=false --title "hayfind $v" --notes-file "$notes" --prerelease=false
  read_release_past draft-ours
fi
[ "$state" = published ] || { echo "the $tag release didn't publish (found: $state)" >&2; exit 1; }
echo "$tag is published as an immutable release holding $(basename "$wheel") (sha256 $wheel_sha)"
