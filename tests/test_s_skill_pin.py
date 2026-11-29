"""test_s_skill_pin.py: the plugin's skill installs hayfind only after checking the download against the SHA-256 it
pins.

    scripts/run-tests.sh test_s_skill_pin

The Claude plugin directory refuses a set-up step that fetches the publisher's code without pinning both a version
and a checksum, and the plugin catalog's own check fails a skill whose install of its code has no SHA-256 check on
the same line. So every install the skill gives is one command line: it downloads this release's wheel from its
GitHub release into ~/.local/bin under the wheel's own file name (uv reads the version from it), checks that file
with `shasum -a 256 -c` against the SHA-256 written on the line, installs the checked file with `uv tool install
--python 3.14` and deletes it; when the download fails, doesn't match or doesn't install, the file is deleted and
the command fails, so nothing unchecked is installed. The skill pins one SHA-256, and a README that gives one beside
the wheel gives the same.

The pin is filled at release time: the version moves first, the wheel is built from that commit, and its SHA-256 is
written into the skill in a commit of its own (the wheel holds nothing of claude-plugin/, so that commit builds the
same wheel); scripts/release.sh then refuses a wheel the skill doesn't pin (test_release_pin.py). RELEASED holds the
SHA-256 of each published release's wheel, as GitHub's asset digest gives it, so a pin left at an earlier release's
wheel after the version moves fails here at once, long before release time. TestTheCommand runs the skill's own
command lines with stand-ins for curl and uv: the checked file is what uv installs, and a bad download leaves
nothing installed and nothing behind.

stdlib only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import hashlib
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from _harness import ROOT, SRC, WORK_TREE  # noqa: E402,F401  (refuses a real HOME; puts the package on sys.path)

import hayfind                             # noqa: E402

PLUGIN = ROOT / "claude-plugin"
SKILL = PLUGIN / "skills" / "hayfind" / "SKILL.md"
README = PLUGIN / "README.md"
REPO_URL = "https://github.com/RazorII/hayfind"
# The SHA-256 of each published release's one asset, its wheel, as GitHub's release asset digest gives it. Add a
# release's here once it is published.
RELEASED = {
    "0.1.0": "c698c35fc95326cf5331bdd3d0b45c150811a1a956b49a78a927f3f80907037a",
}
SHA256 = re.compile(r"(?<![0-9A-Fa-f])[0-9A-Fa-f]{64}(?![0-9A-Fa-f])")
WHEEL_NAMED = re.compile(r"hayfind-\d+\.\d+\.\d+-py3-none-any\.whl")
INSTALLS = re.compile(r"\b(?:uv\s+tool\s+install|uv\s+pip\s+install|pipx\s+install|pip3?\s+install)\b")
CHECKED = re.compile(r'echo "([0-9a-f]{64})  \$HOME/\.local/bin/([^"\s/]+)" \| shasum -a 256 -c -')
SEPARATOR = re.compile(r"&&|\|\||[;|&]")
# The plugin catalog's check, as it reads a skill: a line that installs the publisher's code (it names the repo or
# a wheel) carries `"<sha256>  <file>" | shasum -a 256 -c` and downloads vX's release asset.
CATALOG_INSTALL = re.compile(r"\b(?:uv\s+tool\s+install|uv\s+pip\s+install|pipx\s+install|pip3?\s+install)\b[^\n`]*")
CATALOG_CHECK = re.compile(r'"([0-9a-f]{64})\s+[^"]+"\s*\|\s*shasum\s+-a\s+256\s+-c')


def wheel_name(version):
    return "hayfind-%s-py3-none-any.whl" % version


def wheel_url(version):
    return "%s/releases/download/v%s/%s" % (REPO_URL, version, wheel_name(version))


def command(version, sha, force=False):
    """The install command the skill gives for version, pinned to sha: the first install, or with force over an
    older one."""
    local = "~/.local/bin/" + wheel_name(version)
    return ('mkdir -p ~/.local/bin && curl -fsSL -o %s %s && echo "%s  $HOME/.local/bin/%s" | shasum -a 256 -c - '
            '&& uv tool install %s--python 3.14 %s && rm %s || { rm -f %s; echo "Nothing was installed."; false; }'
            % (local, wheel_url(version), sha, wheel_name(version), "--force " if force else "", local, local, local))


def fenced_lines(text):
    out = []
    for block in re.findall(r"^```[^\n]*\n(.*?)^```", text, flags=re.S | re.M):
        out += block.splitlines()
    return out


def pins(text):
    """Every SHA-256 the text gives on a line that names a hayfind wheel."""
    return {h for line in text.splitlines() if WHEEL_NAMED.search(line) for h in SHA256.findall(line)}


def installs_the_file(words, local):
    """The words after `uv tool install` name the file local last, and before it only options, among them
    `--python 3.14`."""
    words = words.split()
    options = words[:-1]
    return (words[-1:] == [local] and "--python 3.14" in " ".join(options)
            and all(w.startswith("-") or w == "3.14" for w in options))


def install_problems(text, version, name="SKILL.md"):
    """What keeps the text from installing hayfind only after checking the download: every line that installs
    anything downloads version's wheel into ~/.local/bin, checks it there with shasum -a 256 -c, then installs that
    file with uv tool install --python 3.14 and deletes it, deleting it and failing when any step fails; at least one
    line does; and the text pins one SHA-256."""
    local = "~/.local/bin/" + wheel_name(version)
    fetch = "curl -fsSL -o %s %s" % (local, wheel_url(version))
    problems, installs = [], 0
    for n, line in enumerate(text.splitlines(), 1):
        found = list(INSTALLS.finditer(line))
        if not found:
            continue
        installs += 1
        where = "%s:%d" % (name, n)
        got = line.find(fetch)
        check = CHECKED.search(line)
        if got < 0:
            problems.append("%s installs without first downloading %s to %s" % (where, wheel_url(version), local))
            continue
        if check is None or check.group(2) != wheel_name(version) or check.start() < got:
            problems.append("%s doesn't check %s with shasum -a 256 -c after downloading it" % (where, local))
            continue
        for m in found:
            if not m.group(0).startswith("uv tool install"):
                problems.append("%s installs with %s, not with uv tool install" % (where, m.group(0)))
            elif m.start() < check.end():
                problems.append("%s installs before the SHA-256 check" % where)
            elif not installs_the_file(SEPARATOR.split(line[m.end():], 1)[0], local):
                problems.append("%s: uv tool install doesn't install the checked file %s" % (where, local))
        tail = line.rsplit(" || ", 1)[1].strip() if " || " in line else ""
        if not (tail.startswith("{ rm -f %s;" % local) and tail.endswith("false; }")):
            problems.append("%s doesn't delete the download and fail when a step fails" % where)
    if not installs:
        problems.append("%s has no install of hayfind" % name)
    found = pins(text)
    if len(found) > 1:
        problems.append("%s pins %d SHA-256s: %s" % (name, len(found), ", ".join(sorted(found))))
    return problems


def catalog_problems(text, version):
    """The plugin catalog's check on the skill's text: every install of this repo's code carries its SHA-256 check
    and downloads version's release asset."""
    problems = []
    for line in text.splitlines():
        for m in CATALOG_INSTALL.finditer(line):
            if "RazorII/hayfind" not in line and not re.search(r"\.whl\b", m.group(0)):
                continue
            if not CATALOG_CHECK.search(line):
                problems.append("no SHA-256 check in: %s" % m.group(0)[:90])
            elif "releases/download/v%s/" % version not in line:
                problems.append("the checked download isn't v%s's release asset: %s" % (version, m.group(0)[:90]))
    return problems


def skill_pin():
    """The one SHA-256 the skill pins."""
    found = pins(SKILL.read_text(encoding="utf-8"))
    if len(found) != 1:
        raise AssertionError("the skill pins %d SHA-256s, not one: %s" % (len(found), sorted(found)))
    return found.pop()


class TestTheSkill(unittest.TestCase):
    def setUp(self):
        if not WORK_TREE:
            self.skipTest("a deploy carries no plugin folder")
        self.text = SKILL.read_text(encoding="utf-8")
        self.version = hayfind.__version__

    def test_every_install_downloads_the_wheel_checks_it_and_installs_the_checked_file(self):
        self.assertEqual(install_problems(self.text, self.version), [])
        installs = [ln for ln in fenced_lines(self.text) if INSTALLS.search(ln)]
        pin = skill_pin()
        # the first install, and the one over an older copy, word for word
        self.assertEqual(installs, [command(self.version, pin), command(self.version, pin, force=True)])

    def test_the_catalog_check_passes(self):
        self.assertEqual(catalog_problems(self.text, self.version), [])

    def test_the_pin_is_this_releases_wheel_and_never_an_earlier_ones(self):
        pin = skill_pin()
        if self.version in RELEASED:
            self.assertEqual(pin, RELEASED[self.version], "the skill doesn't pin v%s's released wheel" % self.version)
        for version, sha in sorted(RELEASED.items()):
            if version != self.version:
                self.assertNotEqual(pin, sha, "the skill pins v%s's wheel, not v%s's: build v%s's wheel and write "
                                              "its SHA-256 into the skill" % (version, self.version, self.version))

    def test_a_readme_that_gives_a_sha256_gives_the_skills(self):
        pin = skill_pin()
        for doc in (README, ROOT / "README.md"):
            self.assertLessEqual(pins(doc.read_text(encoding="utf-8")), {pin}, doc.name)

    def test_it_says_a_download_that_doesnt_match_is_never_installed(self):
        self.assertIn("A download that doesn't match the SHA-256 is deleted before anything is installed.", self.text)


class TestTheRule(unittest.TestCase):
    """install_problems and catalog_problems catch what they are for, on made-up texts."""

    V = "1.2.3"
    SHA = hashlib.sha256(b"a made-up wheel").hexdigest()

    def good(self):
        return "Install:\n\n```\n%s\n```\n\nOver an older one:\n\n```\n%s\n```\n" % (
            command(self.V, self.SHA), command(self.V, self.SHA, force=True))

    def test_the_skills_form_passes(self):
        self.assertEqual(install_problems(self.good(), self.V), [])
        self.assertEqual(catalog_problems(self.good(), self.V), [])

    def test_what_it_refuses(self):
        good, v, sha = self.good(), self.V, self.SHA
        first = command(v, sha)
        local = "~/.local/bin/" + wheel_name(v)
        check = 'echo "%s  $HOME/.local/bin/%s" | shasum -a 256 -c - && ' % (sha, wheel_name(v))
        cases = [
            ("no install", "Install hayfind.\n", ["SKILL.md has no install of hayfind"]),
            ("the URL installed unchecked", good.replace(first, "uv tool install --python 3.14 " + wheel_url(v)),
             ["SKILL.md:4 installs without first downloading %s to %s" % (wheel_url(v), local)]),
            ("another version's download", good.replace(first, command("1.2.2", sha)),
             ["SKILL.md:4 installs without first downloading %s to %s" % (wheel_url(v), local)]),
            ("no check", good.replace(first, first.replace(check, "")),
             ["SKILL.md:4 doesn't check %s with shasum -a 256 -c after downloading it" % local]),
            ("the check names another file", good.replace(first, first.replace(
                "$HOME/.local/bin/%s\"" % wheel_name(v), "$HOME/.local/bin/other.whl\"")),
             ["SKILL.md:4 doesn't check %s with shasum -a 256 -c after downloading it" % local]),
            ("uv before the check", good.replace(first, first.replace(check, "").replace(
                " && rm ", " && " + check.rstrip("& ").rstrip() + " && rm ")),
             ["SKILL.md:4 installs before the SHA-256 check"]),
            ("uv installs the URL", good.replace(first, first.replace("--python 3.14 " + local,
                                                                      "--python 3.14 " + wheel_url(v), 1)),
             ["SKILL.md:4: uv tool install doesn't install the checked file %s" % local]),
            ("uv without --python 3.14", good.replace(first, first.replace("--python 3.14 ", "")),
             ["SKILL.md:4: uv tool install doesn't install the checked file %s" % local]),
            ("pip installs it", good.replace(first, first.replace("uv tool install --python 3.14", "pip install")),
             ["SKILL.md:4 installs with pip install, not with uv tool install"]),
            ("a failure that leaves the file", good.replace(first, first.rsplit(" || ", 1)[0] + " || true"),
             ["SKILL.md:4 doesn't delete the download and fail when a step fails"]),
            ("two SHA-256s", good.replace(first, command(v, "ab" * 32)),
             ["SKILL.md pins 2 SHA-256s: %s" % ", ".join(sorted({"ab" * 32, sha}))]),
        ]
        for what, text, want in cases:
            with self.subTest(what):
                self.assertNotEqual(text, good)
                self.assertEqual(install_problems(text, v), want)

    def test_the_catalog_check_refuses_an_unchecked_or_stale_install(self):
        v, plain = self.V, "uv tool install --python 3.14 " + wheel_url(self.V)
        self.assertEqual(catalog_problems("```\n%s\n```\n" % plain, v), ["no SHA-256 check in: %s" % plain[:90]])
        stale = catalog_problems(self.good(), "1.2.4")             # the version moved, the lines didn't
        self.assertEqual(len(stale), 2, stale)
        self.assertTrue(all(p.startswith("the checked download isn't v1.2.4's release asset") for p in stale), stale)

    def test_pins_reads_only_lines_that_name_a_wheel(self):
        text = "%s\nCommit %s, nothing to do with a wheel.\n" % (command(self.V, self.SHA), "cd" * 32)
        self.assertEqual(pins(text), {self.SHA})


STUB_CURL = r"""#!/bin/bash
# curl as the skill runs it: `curl -fsSL -o FILE URL`. It writes $STUB_WHEEL's bytes to FILE (STUB_CURL_RC: fail
# after writing part of it, as an interrupted download does) and logs the URL.
out="" url=""
while [ $# -gt 0 ]; do
  case "$1" in
    -o) out="$2"; shift 2 ;;
    -*) shift ;;
    *) url="$1"; shift ;;
  esac
done
echo "curl $url" >> "$STUB_LOG"
if [ -n "${STUB_CURL_RC:-}" ]; then
  head -c 10 "$STUB_WHEEL" > "$out"
  exit "$STUB_CURL_RC"
fi
cat "$STUB_WHEEL" > "$out"
"""

STUB_UV = r"""#!/bin/bash
# uv: logs its arguments and the SHA-256 of the file it was given to install (its last argument).
echo "uv $*" >> "$STUB_LOG"
for a in "$@"; do last="$a"; done
/usr/bin/shasum -a 256 "$last" | cut -d ' ' -f 1 >> "$STUB_LOG"
exit "${STUB_UV_RC:-0}"
"""


class TestTheCommand(unittest.TestCase):
    """The skill's own command lines, run by bash with stand-ins for curl and uv in a made-up home."""

    def setUp(self):
        if not WORK_TREE:
            self.skipTest("a deploy carries no plugin folder")
        self.version = hayfind.__version__
        self.lines = [ln for ln in fenced_lines(SKILL.read_text(encoding="utf-8")) if INSTALLS.search(ln)]
        self.assertEqual(len(self.lines), 2)
        self.base = Path(os.path.realpath(tempfile.mkdtemp(prefix="hf-sp-", dir="/tmp")))
        self.addCleanup(shutil.rmtree, str(self.base), True)
        self.home = self.base / "home"
        self.home.mkdir()
        stubs = self.base / "stubs"
        stubs.mkdir()
        for name, text in (("curl", STUB_CURL), ("uv", STUB_UV)):
            (stubs / name).write_text(text, encoding="utf-8")
            (stubs / name).chmod(0o755)
        self.stubs = stubs
        self.wheel = self.base / "made-up.whl"
        self.wheel.write_bytes(b"PK\x03\x04 a made-up wheel, not a real one\n")
        self.sha = hashlib.sha256(self.wheel.read_bytes()).hexdigest()
        self.log = self.base / "calls.log"

    def run_line(self, line, pin=None, **env):
        """Run the line with its SHA-256 replaced by pin (the stand-in wheel's, unless given)."""
        line = line.replace(skill_pin(), pin or self.sha)
        e = {"HOME": str(self.home), "PATH": "%s:/usr/bin:/bin" % self.stubs, "LANG": "en_US.UTF-8",
             "STUB_WHEEL": str(self.wheel), "STUB_LOG": str(self.log)}
        e.update(env)
        if self.log.exists():
            self.log.unlink()
        return subprocess.run(["/bin/bash", "-c", line], capture_output=True, text=True, env=e, timeout=60)

    def calls(self):
        return self.log.read_text(encoding="utf-8").splitlines() if self.log.exists() else []

    def left(self):
        folder = self.home / ".local" / "bin"
        return sorted(p.name for p in folder.iterdir()) if folder.is_dir() else []

    def test_a_matching_download_is_installed_from_the_checked_file_then_deleted(self):
        local = self.home / ".local" / "bin" / wheel_name(self.version)
        for line, force in zip(self.lines, ("", "--force ")):
            with self.subTest(force=bool(force)):
                r = self.run_line(line)
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertEqual(self.calls(), ["curl " + wheel_url(self.version),
                                                "uv tool install %s--python 3.14 %s" % (force, local), self.sha])
                self.assertEqual(self.left(), [])

    def test_a_bad_download_installs_nothing_and_leaves_nothing(self):
        cases = [("another file's SHA-256", {"pin": "ab" * 32}), ("a failed download", {"STUB_CURL_RC": "22"}),
                 ("a failed install", {"STUB_UV_RC": "2"})]
        for line in self.lines:
            for what, kw in cases:
                with self.subTest(what, force="--force" in line):
                    r = self.run_line(line, **kw)
                    self.assertNotEqual(r.returncode, 0)
                    self.assertIn("Nothing was installed.", r.stdout)
                    self.assertEqual(self.left(), [])
                    installed = [c for c in self.calls() if c.startswith("uv ")]
                    self.assertEqual(len(installed), 1 if what == "a failed install" else 0, self.calls())


if __name__ == "__main__":
    unittest.main()
