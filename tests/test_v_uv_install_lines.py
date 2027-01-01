"""test_v_uv_install_lines.py: the uv lines of README.md and docs/upgrading.md, run by the real uv against a small
package index in a folder.

    scripts/run-tests.sh test_v_uv_install_lines

The index is a folder of invented wheels named hayfind, a dozen lines each, which uv reads as it reads PyPI's (a
file:// address, so nothing of this touches a network and the offline run holds it too). The lines are the
pages' own, taken from there, but for the Python: this Mac's /usr/bin/python3 in place of 3.14, which uv would otherwise
look for or download. uv gets folders of its own for its tools, commands, cache and Pythons, so the account's are
neither read nor changed. Skipped where there's no uv: hayfind's own setup is tested elsewhere.

What it holds the pages to:
- a hayfind installed from a release's file stays at its version under `uv tool upgrade`, which is why Upgrade starts
  with the line that moves it to PyPI; after that line, `uv tool upgrade` gets each newer version;
- after "Going back to 0.1.6" `uv tool upgrade` stays there, as the page says, and the same first line comes forward.
"""
from __future__ import annotations

import base64
import hashlib
import os
import shutil
import subprocess
import tempfile
import unittest
import zipfile
from pathlib import Path

import _plugin_checks as P

UV = shutil.which("uv") or shutil.which("uv", path="/opt/homebrew/bin:/usr/local/bin")
PYTHON = "/usr/bin/python3"


def wheel(folder, version):
    """An invented hayfind: its one command prints its version."""
    info = "hayfind-%s.dist-info/" % version
    files = {"hayfind.py": "def main():\n    print('hayfind %s')\n" % version,
             info + "METADATA": "Metadata-Version: 2.1\nName: hayfind\nVersion: %s\n" % version,
             info + "WHEEL": "Wheel-Version: 1.0\nGenerator: a test\nRoot-Is-Purelib: true\nTag: py3-none-any\n",
             info + "entry_points.txt": "[console_scripts]\nhayfind = hayfind:main\n"}
    record = "".join("%s,sha256=%s,%d\n" % (n, base64.urlsafe_b64encode(hashlib.sha256(t.encode()).digest())
                                            .rstrip(b"=").decode(), len(t)) for n, t in files.items())
    p = folder / ("hayfind-%s-py3-none-any.whl" % version)
    with zipfile.ZipFile(p, "w") as z:
        for n, t in files.items():
            z.writestr(n, t)
        z.writestr(info + "RECORD", record + info + "RECORD,,\n")
    return p


@unittest.skipUnless(UV, "no uv on this Mac")
class TestTheReadmesUvLines(unittest.TestCase):
    def setUp(self):
        self.root = Path(os.path.realpath(tempfile.mkdtemp(prefix="hf-uv-")))
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        self.index = self.root / "simple" / "hayfind"
        for p in (self.index, self.root / "release", self.root / "home"):
            p.mkdir(parents=True)
        self.env = {"HOME": str(self.root / "home"), "PATH": "/usr/bin:/bin", "LANG": "en_US.UTF-8",
                    "PYTHONDONTWRITEBYTECODE": "1", "UV_NO_CONFIG": "1", "UV_PYTHON_DOWNLOADS": "never",
                    "UV_DEFAULT_INDEX": "file://%s" % self.index.parent}
        for name in ("TOOL", "TOOL_BIN", "CACHE", "PYTHON_INSTALL"):
            self.env["UV_%s_DIR" % name] = str(self.root / name.lower())
        self.given = [line for name in ("README.md", "docs/upgrading.md")
                      for line in P.fenced_lines((P.ROOT / name).read_text(encoding="utf-8"))]
        self.release("0.1.6")
        self.file = wheel(self.root / "release", "0.1.6")

    def release(self, version):
        """A new version in the index."""
        wheel(self.index, version)
        (self.index / "index.html").write_text("<!DOCTYPE html><html><body>%s</body></html>\n" % "".join(
            '<a href="%s">%s</a>' % (p.name, p.name) for p in sorted(self.index.glob("*.whl"))), encoding="utf-8")

    def run_line(self, line, but=None):
        """One of README.md's lines, `but` replacing its last word; what uv said."""
        self.assertIn(line, self.given)
        words = [PYTHON if w == "3.14" else w for w in line.split()]
        if but:
            words[-1] = str(but)
        r = subprocess.run([UV] + words[1:], env=self.env, cwd=self.root, capture_output=True, text=True, timeout=120)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return r.stdout + r.stderr

    def installed(self):
        r = subprocess.run([str(self.root / "tool_bin" / "hayfind")], env=self.env, capture_output=True, text=True,
                           timeout=60)
        return r.stdout.strip()

    def requirement(self):
        """What uv remembers of where hayfind came from."""
        text = (self.root / "tool" / "hayfind" / "uv-receipt.toml").read_text(encoding="utf-8")
        return [ln for ln in text.splitlines() if ln.startswith("requirements = ")]

    def test_the_first_upgrade_line_moves_a_file_install_to_the_index(self):
        self.run_line(P.BY_NAME, but=self.file)                          # as versions up to 0.1.6 were installed
        self.assertEqual(self.installed(), "hayfind 0.1.6")
        self.assertIn(str(self.file), self.requirement()[0])
        self.release("0.1.7")
        self.assertIn("Nothing to upgrade", self.run_line(P.UPGRADE))
        self.assertEqual(self.installed(), "hayfind 0.1.6")
        self.run_line(P.MOVE_TO_PYPI)
        self.assertEqual(self.installed(), "hayfind 0.1.7")
        self.assertEqual(self.requirement(), ['requirements = [{ name = "hayfind" }]'])
        self.release("0.1.8")
        self.run_line(P.UPGRADE)
        self.assertEqual(self.installed(), "hayfind 0.1.8")

    def test_a_new_install_gets_the_newest_and_upgrades(self):
        self.release("0.1.7")
        self.run_line(P.BY_NAME)
        self.assertEqual(self.installed(), "hayfind 0.1.7")
        self.release("0.1.8")
        self.run_line(P.UPGRADE)
        self.assertEqual(self.installed(), "hayfind 0.1.8")

    def test_after_going_back_only_the_first_upgrade_line_comes_forward(self):
        self.release("0.1.7")
        self.run_line(P.BY_NAME)
        self.run_line(P.GOING_BACK)
        self.assertEqual(self.installed(), "hayfind 0.1.6")
        self.run_line(P.UPGRADE)
        self.assertEqual(self.installed(), "hayfind 0.1.6",
                         "docs/upgrading.md: `uv tool upgrade` stays at 0.1.6 after this")
        self.run_line(P.MOVE_TO_PYPI)
        self.assertEqual(self.installed(), "hayfind 0.1.7")
        self.assertEqual(self.requirement(), ['requirements = [{ name = "hayfind" }]'])


if __name__ == "__main__":
    unittest.main()
