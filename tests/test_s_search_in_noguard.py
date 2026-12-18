"""test_s_search_in_noguard.py: `hayfind search` in a process whose guard can't load its deny lists, on the standard
library.

    scripts/run-tests.sh test_s_search_in_noguard

A search without --in never imports the guard (sources._discover lets such a process search); one with --in is
refused (C.FolderRefused, exit 5) with the guard named, never a traceback.

Standard library only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from _harness import require_temp_home   # noqa: E402

require_temp_home("test_s_search_in_noguard")

PKG = Path(__file__).resolve().parent.parent / "src" / "hayfind"

CHILD = r'''
import contextlib, importlib.abc, io, json, sys
sys.path[0:0] = [sys.argv[1]]
folder = sys.argv[2]


class NoGuard(importlib.abc.MetaPathFinder):
    def find_spec(self, name, path=None, target=None):
        if name == "hayfind.guard":
            raise ImportError("the guard's deny lists can't be loaded here")
        return None


sys.meta_path.insert(0, NoGuard())
from hayfind import cli, cmd_search
from hayfind import common as C
out = {}
out["empty"] = cmd_search.resolve_in([])
out["guard_loaded"] = "hayfind.guard" in sys.modules
try:
    cmd_search.resolve_in([folder])
    out["folder"] = "accepted"
except C.FolderRefused as e:
    out["folder"] = "FolderRefused"
    out["folder_msg"] = str(e)
except ImportError as e:
    out["folder"] = "ImportError"


def run(argv):
    handlers = {}
    a = cli.parser(handlers).parse_args(argv)
    err = io.StringIO()
    with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
        try:
            rc = handlers["search"](a)
        except SystemExit as e:
            rc = e.code
    return rc, err.getvalue()


out["plain"] = run(["search", "quokka", "--exact", "--no-log"])
out["scoped"] = run(["search", "quokka", "--exact", "--no-log", "--in", folder])
print(json.dumps(out))
'''


class TestWithoutTheGuard(unittest.TestCase):
    def test_a_search_without_in_never_needs_the_guard_and_one_with_in_is_refused(self):
        base = tempfile.mkdtemp(prefix="hf-noguard-", dir="/tmp")
        self.addCleanup(shutil.rmtree, base, True)
        home = os.path.join(base, "home")
        folder = os.path.join(base, "folder")
        os.makedirs(home)
        os.makedirs(folder)
        env = {k: v for k, v in os.environ.items() if k.startswith("HAYFIND_")}
        env.update({"PATH": "/usr/bin:/bin", "HOME": home, "TMPDIR": base, "PYTHONDONTWRITEBYTECODE": "1"})
        env.pop("HAYFIND_HOME", None)
        r = subprocess.run(["/usr/bin/python3", "-I", "-B", "-c", CHILD, str(PKG.parent), folder], env=env,
                           stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=120)
        self.assertEqual(r.returncode, 0, r.stderr[-2000:])
        got = json.loads(r.stdout.strip().splitlines()[-1])
        self.assertEqual(got["empty"], [])
        self.assertFalse(got["guard_loaded"])          # no --in: nothing imported the guard (a failed import leaves none)
        self.assertEqual(got["folder"], "FolderRefused")
        self.assertIn("guard", got["folder_msg"])
        self.assertIn("--in " + folder, got["folder_msg"])
        rc, err = got["plain"]
        self.assertEqual(rc, 3, err)                    # EXIT_NO_INDEX, as on main
        self.assertNotIn("Traceback", err)
        rc, err = got["scoped"]
        self.assertEqual(rc, 5, err)                    # EXIT_REFUSED
        self.assertIn("guard", err)
        self.assertNotIn("Traceback", err)


if __name__ == "__main__":
    unittest.main()
