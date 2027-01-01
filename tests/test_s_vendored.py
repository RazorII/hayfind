"""test_s_vendored.py: the two libraries hayfind includes are the ones their projects published, and stay in their place.

    scripts/run-tests.sh test_s_vendored

src/hayfind/_vendor holds xlrd 2.0.2 and olefile 0.47, taken from the wheels on PyPI:

    xlrd-2.0.2-py2.py3-none-any.whl     ea762c3d29f4cca48d82df517b6d89fbce4db3107f9d78713e48cd321d5c9aa9
    olefile-0.47-py2.py3-none-any.whl   543c7da2a7adadf21214938bb79c83ea12b473a4b6ee4ad4bf854e7715e13d1f

without their tests, documentation and command lines, and with no byte changed: every import in them is relative or the
standard library's, so nothing had to be. FILES has each file's SHA-256, as it is in the wheel. The licences are the
wheels' own (dist-info), and pyproject.toml has them copied beside LICENSE in hayfind's wheel.

Nothing in them opens a connection, starts a program or runs text as code; nothing in the package imports them but the
reader that needs them, and nothing that starts loads that one. A deployed copy holds them. Every text that names .xls
carries the line xlrd's second licence asks for.

Checks of files only a work tree has skip in a deploy. stdlib only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import ast
import hashlib
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from _harness import PKG, ROOT, SRC, WORK_TREE, require_temp_home, temp_tree

temp_tree("ls-vendored-")
require_temp_home("test_s_vendored")

VENDOR = PKG / "_vendor"
FILES = {
    "olefile/LICENSE.txt":
        "cf1498d5b834b3758a89d06d224a1502c54a28b3a852f46130b761deaa4890d1",
    "olefile/__init__.py":
        "719e959251c94a8332354270e733ff8638781bf1ec6a9f921902a0b055692456",
    "olefile/olefile.py":
        "dcce514efdcbd04fa689bc920531a1985df0837c92b57fe3af0c45c46f1bbd87",
    "xlrd/LICENSE":
        "b5a5dbce60265e305a815a6cb83ed07f24519d8ba644f2a307994488bced8815",
    "xlrd/__init__.py":
        "926b88133f1cbad6ad1a38d6dc499a0294c481c1e672c628d027161ffb61d8fd",
    "xlrd/biffh.py":
        "1a3b41a08f4f34811d6d99864ef7c343c1ee85988b25dda87dda36aa6ba7ce60",
    "xlrd/book.py":
        "d4b1f1c9631be74641230525642e14b4815e9b9cbca3c337cc00dc74f085ffce",
    "xlrd/compdoc.py":
        "df191fb896cb44644c74f899541b160201a4b70ec99dafb0de9fe5713093e984",
    "xlrd/formatting.py":
        "e8c87a18e33b1594e3d1c2781474a5d02568fbc227603bf6288653332704c3a4",
    "xlrd/formula.py":
        "72011735609a6152b3219c1aec85b4b43702d485f352f86a25750e2fbe57a1ac",
    "xlrd/info.py":
        "030b2f2f9ed9fa598a0c368205f515a24c0cc0fbc92e7f638c6b6a3fd81ebcec",
    "xlrd/sheet.py":
        "9a1c04a84b5e508418f632b90b25fceecb6e9363265d444e35ff3a91940c858d",
    "xlrd/timemachine.py":
        "ec2b54ec563a9905bb1d23f91633352bda487cd7b1542b7f3c95c6d8cdc51007",
    "xlrd/xldate.py":
        "4beb9468b5fc91ab86cb64a45ff33e4be141aaa43a1fd11f4c0569bf914c5f42",
}
READER = "readers/legacy.py"                # the one module that may import them
LINE = "This product includes software developed by David Giffin <david@giffin.org>."
# What they import, all of it the standard library's. One more is a question to ask, not a line to add.
IMPORTS = {"xlrd": {"__future__", "array", "cStringIO", "copy", "datetime", "io", "mmap", "operator", "os", "pprint",
                    "re", "struct", "sys", "time", "zipfile"},
           "olefile": {"__future__", "array", "datetime", "io", "logging", "optparse", "os", "struct", "sys",
                       "traceback", "warnings"}}
# Calls that run text as code, start a program or load a module by its name.
RUNS = {"eval", "exec", "execfile", "compile", "__import__", "import_module", "system", "popen", "fork", "forkpty",
        "startfile", "posix_spawn", "posix_spawnp"}
RUNS_LIKE = re.compile(r"(?:exec|spawn)[lv]p?e?$")
LITTER = ("__pycache__", ".DS_Store")


def tree(path):
    return ast.parse(path.read_bytes(), str(path))


def imported(node):
    """The names an import statement takes, a relative one with its dots."""
    if isinstance(node, ast.Import):
        return [a.name for a in node.names]
    if isinstance(node, ast.ImportFrom):
        base = "." * node.level + (node.module or "")
        return [base] + [(base if base.endswith(".") else base + ".") + a.name for a in node.names]
    return []


def runs(node):
    """The name of the call when it runs code or a program, else None. re.compile is neither."""
    if not isinstance(node, ast.Call):
        return None
    f = node.func
    name = f.id if isinstance(f, ast.Name) else f.attr if isinstance(f, ast.Attribute) else ""
    if name == "compile" and isinstance(f, ast.Attribute) and getattr(f.value, "id", "") == "re":
        return None
    return name if name in RUNS or RUNS_LIKE.match(name) else None


class TestTheFiles(unittest.TestCase):
    def test_every_file_is_the_projects_own(self):
        here = {p.relative_to(VENDOR).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                for p in sorted(VENDOR.rglob("*"))
                if p.is_file() and p.parent != VENDOR and not set(LITTER) & set(p.parts)}
        self.assertEqual(here, FILES)

    def test_beside_them_is_only_the_note(self):
        self.assertEqual(sorted(p.name for p in VENDOR.iterdir() if p.name not in LITTER),
                         ["__init__.py", "olefile", "xlrd"])
        self.assertEqual([type(n).__name__ for n in tree(VENDOR / "__init__.py").body], ["Expr"], "it runs nothing")

    def test_no_connection_no_program_no_text_run_as_code(self):
        for lib, may in IMPORTS.items():
            found = set()
            for path in sorted((VENDOR / lib).glob("*.py")):
                for node in ast.walk(tree(path)):
                    self.assertIsNone(runs(node), "%s:%s" % (path.name, getattr(node, "lineno", 0)))
                    names = imported(node)
                    found |= {n.split(".")[0] for n in names if not n.startswith(".")}
                    self.assertFalse([n for n in names if n.startswith("..")], "%s looks outside" % path.name)
            self.assertEqual(found, may, lib)

    def test_the_check_sees_what_it_looks_for(self):
        for text in ("eval('1')", "exec('1')", "compile('1', '', 'eval')", "os.system('x')", "os.execv('x', [])",
                     "os.spawnlp(0, 'x')", "__import__('socket')", "importlib.import_module('x')"):
            self.assertTrue([n for n in ast.walk(ast.parse(text)) if runs(n)], text)
        self.assertFalse([n for n in ast.walk(ast.parse("re.compile('x')")) if runs(n)])
        self.assertEqual([imported(n) for n in ast.parse("from . import a\nfrom .b import c\nimport d.e").body],
                         [[".", ".a"], [".b", ".b.c"], ["d.e"]])


class TestWhoLoadsThem(unittest.TestCase):
    def test_only_the_reader_imports_them(self):
        found = set()
        for path in sorted(PKG.rglob("*.py")):
            if VENDOR in path.parents:
                continue
            for node in ast.walk(tree(path)):
                if any({"_vendor", "xlrd", "olefile"} & set(n.split(".")) for n in imported(node)):
                    found.add(path.relative_to(PKG).as_posix())
        self.assertEqual(found, {READER})

    def test_nothing_that_starts_loads_them(self):
        """The command line, the search server and its client, collect with its readers, and the child's own parts: the
        libraries come in with the one reader, when a file of its kind is read."""
        code = ("import importlib, sys\nsys.path.insert(0, sys.argv[1])\n"
                "for n in sys.argv[2:]:\n    importlib.import_module('hayfind.' + n)\n"
                "print(sorted(m for m in sys.modules if '_vendor' in m"
                " or m.split('.')[0] in ('xlrd', 'olefile')))")
        names = ["cli", "client", "cmd_mcp", "cmd_search", "collect", "guard", "server", "readers.child",
                 "readers.files", "readers.kinds", "readers.legacy", "readers.runner", "readers.sheets", "readers.slides",
                 "readers.sniff"]
        p = subprocess.run([sys.executable, "-B", "-c", code, str(SRC)] + names, capture_output=True, text=True,
                           timeout=300, stdin=subprocess.DEVNULL)
        self.assertEqual((p.returncode, p.stdout.strip()), (0, "[]"), p.stderr[-2000:])

    def test_a_deployed_copy_holds_them(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(os.path.realpath(d))
            pkg, state = d / "src" / "hayfind", d / "state"
            shutil.copytree(str(PKG), str(pkg), ignore=shutil.ignore_patterns(*LITTER))
            state.mkdir(mode=0o700)
            env = {"HOME": str(d), "PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "HAYFIND_HOME": str(state),
                   "HAYFIND_FAKE_MODELS": "1", "_HAYFIND_SELFHEAL_TRIES": "1", "LANG": "en_US.UTF-8"}
            r = subprocess.run(["/bin/bash", str(pkg / "libexec" / "deploy.sh")], env=env, capture_output=True,
                               text=True, timeout=300, stdin=subprocess.DEVNULL)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            there = state / "code" / "hayfind" / "_vendor"
            self.assertEqual({n: hashlib.sha256((there / n).read_bytes()).hexdigest() for n in FILES}, FILES)
            self.assertTrue((there / "__init__.py").is_file())


@unittest.skipUnless(WORK_TREE, "pyproject.toml and the documents are in a work tree only")
class TestWhatIsSaid(unittest.TestCase):
    def shipped(self):
        """The texts people read: the documents, the plug-ins' own texts, and pyproject.toml."""
        out = []
        for folder, folders, files in os.walk(str(ROOT)):
            rel = os.path.relpath(folder, str(ROOT))
            folders[:] = [d for d in folders if not d.startswith((".git", ".venv", "__pycache__"))
                          and (rel, d) != (".", "tests") and d not in ("_vendor", "dist", "build", "node_modules")]
            out += [os.path.normpath(os.path.join(rel, f)) for f in files
                    if f == "pyproject.toml" or f.endswith((".md", ".yml", ".html", ".json", ".txt"))]
        return sorted(out)

    def test_every_text_that_names_xls_carries_the_line(self):
        names, told = self.shipped(), []
        self.assertIn("README.md", names)
        for n in names:
            text = (ROOT / n).read_text(encoding="utf-8")
            if re.search(r"\.xls(?![a-z])", text, re.I):
                told.append(n)
                self.assertIn(LINE, " ".join(text.split()), n)
        self.assertLessEqual({"README.md", "THIRD-PARTY.md"}, set(told))

    def test_the_line_is_the_licences_own(self):
        text = (VENDOR / "xlrd" / "LICENSE").read_text(encoding="utf-8")
        self.assertEqual(" ".join(re.sub(r"\n\s*\* ?", " ", text).split()).count('"%s"' % LINE), 2)

    def test_the_notices_name_both_and_their_licences(self):
        text = (ROOT / "THIRD-PARTY.md").read_text(encoding="utf-8")
        for said in ("xlrd 2.0.2", "olefile 0.47", "`src/hayfind/_vendor/xlrd/LICENSE`",
                     "`src/hayfind/_vendor/olefile/LICENSE.txt`"):
            self.assertIn(said, text)
        self.assertIn('"2.0.2"', (VENDOR / "xlrd" / "info.py").read_text(encoding="utf-8").replace("'", '"'))
        self.assertIn("__version__ = '0.47'", (VENDOR / "olefile" / "olefile.py").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
