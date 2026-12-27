"""test_s_search_in_noguard.py: `hayfind search` in a process whose guard can't load its deny lists, on the standard
library.

    scripts/run-tests.sh test_s_search_in_noguard

The command line never asks the guard about an --in folder: it sends the folders and the server judges them, so a
search works here with or without --in until it reaches the server (test_s_search_in.py spies on the guard's calls
for that where the guard loads). A server whose guard can't load answers a search with folders `refused`, with a
fixed sentence that keeps the import error (which may name a plug-in folder or a deny-list entry) out of the answer
and in the server's event log, and the command line exits 5 with the detail, never a traceback. The child runs the command line against a server of its own in the same process (the
client's request is answered by Server.dispatch there), since a spawned server could not be made to lose the guard.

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
import contextlib, importlib.abc, io, json, os, sys
sys.path[0:0] = [sys.argv[1]]
folder = sys.argv[2]


class NoGuard(importlib.abc.MetaPathFinder):
    def find_spec(self, name, path=None, target=None):
        if name == "hayfind.guard":
            raise ImportError("the guard's deny lists can't be loaded here")
        return None


sys.meta_path.insert(0, NoGuard())
from hayfind import cli, client, cmd_search, server
from hayfind import common as C
out = {}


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


# 1. the command line alone (no index: exit 3): no guard, with or without --in (cli.parser registers every
# command, setup's among them, so hayfind.setup is loaded here by the parser, not by a search)
out["plain"] = run(["search", "quokka", "--exact", "--no-log"])
out["scoped_no_index"] = run(["search", "quokka", "--exact", "--no-log", "--in", folder])

# 2. with an index and a server in this process whose guard can't load
C.P.index_db.parent.mkdir(parents=True, exist_ok=True)
C.open_index().close()
srv = server.Server("bind", None, None, 600, 5, 0, 0)
sent = []


def request(op, **kw):
    sent.append(kw["scope"]["paths"])
    return srv.dispatch(dict(kw, v=1, op=op), os.geteuid())


client.request = request
out["scoped"] = run(["search", "quokka", "--exact", "--no-log", "--in", folder])
out["scoped_fast"] = run(["search", "quokka", "--no-log", "--in", folder])
out["unscoped"] = run(["search", "quokka", "--exact", "--no-log"])
out["sent"] = sent
out["answer"] = srv.dispatch({"v": 1, "op": "search", "query": "q", "mode": "exact", "scope": {"paths": [folder]}},
                             os.geteuid())
out["forgot"] = srv.dispatch({"v": 1, "op": "forget", "doc_id": folder + "/letter.md"}, os.geteuid())
out["events"] = "".join(f.read_text() for f in sorted(C.P.logs.glob("events-*.jsonl"))) if C.P.logs.is_dir() else ""
print(json.dumps(out))
'''


class TestWithoutTheGuard(unittest.TestCase):
    def test_a_search_works_until_the_server_and_a_server_without_the_guard_refuses_folders(self):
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
        rc, err = got["plain"]
        self.assertEqual(rc, 3, err)                    # EXIT_NO_INDEX, as on main
        self.assertNotIn("Traceback", err)
        rc, err = got["scoped_no_index"]
        self.assertEqual(rc, 3, err)                    # the folders are only sent: nothing judged them
        self.assertNotIn("Traceback", err)
        for key in ("scoped", "scoped_fast"):
            rc, err = got[key]
            self.assertEqual(rc, 5, (key, err))         # EXIT_REFUSED
            self.assertIn("the guard can't load here", err)
            self.assertNotIn("deny lists can't be loaded", err)     # the import error stays on the server
            self.assertIn("--in " + folder, err)
            self.assertNotIn("Traceback", err)
        self.assertEqual(got["sent"], [[folder], [folder], []])
        rc, err = got["unscoped"]
        self.assertNotEqual(rc, 5, err)                 # no folders: the guard is never asked
        self.assertEqual(got["answer"]["error"], "refused")
        self.assertIn("guard", got["answer"]["detail"])
        self.assertNotIn("deny lists can't be loaded", got["answer"]["detail"])
        self.assertEqual(got["forgot"], {"ok": True, "doc_id": None}, got["events"])   # it could look for it
        self.assertIn("deny lists can't be loaded", got["events"])     # said where the owner looks: the event log


if __name__ == "__main__":
    unittest.main()
