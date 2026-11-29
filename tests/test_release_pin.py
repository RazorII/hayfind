"""test_release_pin.py: scripts/release.sh tags nothing unless the skill pins the wheel it is about to release.

    scripts/run-tests.sh test_release_pin

The skill installs the release's wheel only after checking the download against the SHA-256 written into it, so a
release whose skill pins another SHA-256 would publish a wheel every install refuses, and one whose skill installs
unchecked would be refused by the Claude plugin directory. Right after the wheel check (the wheel is HEAD's
package), release.sh reads HEAD's skill and refuses unless every line that installs anything downloads this
version's wheel into ~/.local/bin, checks it with `shasum -a 256 -c` against this wheel's SHA-256 and only then has
`uv tool install` install that file (every step up to it joined by ` && `, so none can step around the check, and uv
given no option but `--python 3.14` and, over an older copy, the force option), unless the skill gives at least one
such line, and unless every SHA-256 that
README.md, the plugin's README or the skill gives beside a hayfind wheel is this wheel's. The pin is written after
the version moves, in a commit of its own, and that commit leaves the wheel as it was: claude-plugin/ isn't in it.

These run release.sh in test_release's scratch repository, with its stand-ins for the remote, GitHub's command line,
pytest and the real-model gate: nothing here reaches the network or a real remote.

Runs in the venv suite, as test_release does: the release script's helper needs Python 3.11 or newer.
"""
from __future__ import annotations

import hashlib
import subprocess
import unittest

import test_release as R  # noqa: E402  (its _harness import refuses a real HOME)

SUITE = "venv"

SKILL = "claude-plugin/skills/hayfind/SKILL.md"
CHEAP = ("git status", "git ls-remote", "gh ", "pytest", "models-local", "helper notes")
OTHER = hashlib.sha256(b"another wheel").hexdigest()
FILL = "In the checkout, this writes it: "


def checked(force=False):
    """One install line of the stand-in skill, as a write_pins template."""
    return ('    mkdir -p ~/.local/bin && curl -fsSL -o ~/.local/bin/{file} {wheel} && echo "{sha}  $HOME/.local/bin/{file}"'
            ' | shasum -a 256 -c - && uv tool install %s--python 3.14 ~/.local/bin/{file} && rm ~/.local/bin/{file}'
            ' || {{ rm -f ~/.local/bin/{file}; false; }}' % ("--force " if force else ""))


class TestThePin(R.Checks):
    def setUp(self):
        self.r = R.Repo()
        self.addCleanup(self.r.close)

    def refused(self, said, **pins):
        r = R.Repo()
        self.addCleanup(r.close)
        r.write_pins("1.2.3", **pins)
        r.commit("pins")
        res = r.release()
        self.assertRefused(r, res, said, not_reached=CHEAP)
        self.assertIn("hayfind-1.2.3-py3-none-any.whl (sha256 %s)" % r.sha, res.stderr)
        return res

    def test_the_stand_in_skill_is_the_checked_form(self):
        self.assertIn(checked(), R.SKILL_TEXT)
        self.assertIn(checked(force=True), R.SKILL_TEXT)

    def test_the_pin_is_checked_right_after_the_wheel(self):
        res = self.r.release()
        self.assertEqual(res.returncode, 0, res.stderr)
        calls = self.r.calls()
        at = [R.first(calls, step) for step in ("helper pins", "helper wheel", "helper skill-pin", "helper notes")]
        self.assertTrue(-1 not in at and at == sorted(at), "\n".join(calls))
        self.assertEqual(len([c for c in calls if c.startswith("helper skill-pin")]), 1)

    def test_a_stale_pin_is_refused(self):
        stale = R.SKILL_TEXT.replace("{sha}", OTHER)
        res = self.refused("%s:7 pins %s" % (SKILL, OTHER), skill=stale)
        self.assertIn("%s:8 pins %s" % (SKILL, OTHER), res.stderr)
        # one of the two lines left behind is enough
        lines = R.SKILL_TEXT.split("\n")
        lines[7] = lines[7].replace("{sha}", OTHER)
        self.refused("%s:8 pins %s" % (SKILL, OTHER), skill="\n".join(lines))

    def test_an_install_that_isnt_checked_is_refused(self):
        head = R.SKILL_TEXT.split("\n    mkdir")[0]
        local = "~/.local/bin/hayfind-1.2.3-py3-none-any.whl"
        cases = [
            ("no install at all", head + "\n", "%s has no install of hayfind" % SKILL),
            ("the wheel's URL, installed unchecked", head + "\n    uv tool install --python 3.14 {wheel}\n",
             "%s:7 installs without first downloading %s to %s" % (SKILL, R.wheel_url("1.2.3"), local)),
            ("this release's archive, installed unchecked", R.SKILL_TEXT + "    uv tool install --python 3.14 {archive}\n",
             "%s:9 installs without first downloading" % SKILL),
            ("no check", R.SKILL_TEXT.replace('echo "{sha}  $HOME/.local/bin/{file}" | shasum -a 256 -c - && ', ""),
             "%s:7 doesn't check %s with shasum -a 256 -c after downloading it" % (SKILL, local)),
            ("uv installs the URL", R.SKILL_TEXT.replace("--python 3.14 ~/.local/bin/{file}", "--python 3.14 {wheel}"),
             "%s:7: uv tool install doesn't install the checked file %s" % (SKILL, local)),
            ("pip installs it", R.SKILL_TEXT.replace("uv tool install --python 3.14", "pip install"),
             "%s:7 installs with pip install, not with uv tool install" % SKILL),
            ("a uvx run of the wheel's URL", R.SKILL_TEXT + "    uvx --from {wheel} hayfind doctor\n",
             "%s:9 installs without first downloading %s to %s" % (SKILL, R.wheel_url("1.2.3"), local)),
            # uv runs only when the check passed: `&&` and nothing else joins them, and the steps before the check
            # are joined the same way, so none of them can step around it
            ("a ; between the check and uv", R.SKILL_TEXT.replace("-c - && uv tool install --python",
                                                                 "-c - ; uv tool install --python"),
             "%s:7: uv tool install doesn't follow the SHA-256 check with ` && `" % SKILL),
            ("a || between the check and uv", R.SKILL_TEXT.replace("-c - && uv tool install --python",
                                                                  "-c - || uv tool install --python"),
             "%s:7: uv tool install doesn't follow the SHA-256 check with ` && `" % SKILL),
            ("a step that can skip the check", R.SKILL_TEXT.replace(' {wheel} && echo "{sha}', ' {wheel} || echo "{sha}'),
             "%s:7 doesn't begin `mkdir -p ~/.local/bin && curl -fsSL -o %s %s && ` before its SHA-256 check"
             % (SKILL, local, R.wheel_url("1.2.3"))),
            ("an option that brings in something unchecked", R.SKILL_TEXT.replace(
                "uv tool install --python 3.14 ~/.local/bin/{file}",
                "uv tool install --with=https://example.invalid/x-1.0-py3-none-any.whl --python 3.14 ~/.local/bin/{file}"),
             "%s:7: uv tool install takes an option other than --python 3.14 and, over an older copy, the force "
             "option: --with=https://example.invalid/x-1.0-py3-none-any.whl --python 3.14" % SKILL),
        ]
        for what, skill, said in cases:
            with self.subTest(what):
                res = self.refused(said, skill=skill)
                self.assertNotIn(FILL, res.stderr)            # a wrong line is rewritten by hand, never by sed

    def test_a_stale_sha256_beside_the_wheel_in_a_readme_is_refused(self):
        plugin_readme = R.PLUGIN_README_TEXT + "\n" + checked() + "\n"
        self.refused("claude-plugin/README.md:5 pins %s" % OTHER, plugin_readme=plugin_readme.replace("{sha}", OTHER))
        self.refused("README.md:6 pins %s" % OTHER,
                     readme=R.README_TEXT.replace("{wheel}\n", "{wheel}\n    (the wheel {file}: sha256 %s)\n" % OTHER, 1))
        # the README giving the skill's own SHA-256 is a release
        r = R.Repo()
        self.addCleanup(r.close)
        r.write_pins("1.2.3", plugin_readme=plugin_readme)
        r.commit("the README shows the checked command")
        res = r.release()
        self.assertEqual(res.returncode, 0, res.stderr)

    def test_the_pin_is_read_from_head_and_its_commit_keeps_the_wheel(self):
        # HEAD pins another wheel: a right pin in the work tree alone doesn't count, and the dirty tree is never
        # reached.
        stale = R.SKILL_TEXT.replace("{sha}", OTHER)
        self.r.write_pins("1.2.3", skill=stale)
        self.r.commit("an old pin")
        self.r.write_pins("1.2.3")
        self.assertRefused(self.r, self.r.release(), "%s:7 pins %s" % (SKILL, OTHER), not_reached=CHEAP)
        self.r.write_pins("1.2.3", skill=stale)
        self.r.forget_calls()
        res = self.r.release()
        self.assertRefused(self.r, res, "%s:7 pins %s" % (SKILL, OTHER), not_reached=CHEAP)
        # The refusal names the command that writes this wheel's SHA-256 in place of the old one, and only there.
        fill = [ln[ln.index(FILL) + len(FILL):] for ln in res.stderr.splitlines() if FILL in ln]
        self.assertEqual(fill, ["/usr/bin/sed -i '' -e 's/%s/%s/g' %s" % (OTHER, self.r.sha, SKILL)])
        ran = subprocess.run(["/bin/bash", "-c", fill[0]], cwd=str(self.r.repo), capture_output=True, text=True,
                             timeout=60)
        self.assertEqual(ran.returncode, 0, ran.stderr)
        self.assertEqual(self.r.g("status", "--porcelain"), "M %s" % SKILL)
        # The pin commit: the same wheel file, built before it, is now released.
        self.r.commit("pin the wheel")
        self.r.forget_calls()
        res = self.r.release()
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(self.r.state()["assets"][0]["digest"], "sha256:" + self.r.sha)


if __name__ == "__main__":
    unittest.main()
