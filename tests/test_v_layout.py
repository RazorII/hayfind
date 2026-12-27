"""test_v_layout.py: the package layout on the venv.

- The layout checks of test_s_layout, on the venv's Python, and the command-line shim on both interpreters.
- The package as deploy.sh lays it out. A server started through the deployed hayfind-run shim runs from one
  resolved code-<stamp>/ folder and imports some modules only when the first search needs them. So it marks
  that folder in use (run/code-inuse/<folder>.<pid>) for as long as it runs: deploys made meanwhile keep the
  folder, a search after them still works, and once the server is gone the next deploy prunes it.
- The selftest, run from a deploy: the deployed code-<stamp>/ holds the package alone (no src/, docs/, legacy/
  or tests/), and `hayfind selftest --quick` from the deployed shim compiles it on /usr/bin/python3 and passes.

    scripts/run-tests.sh test_v_layout

Every subprocess gets a temp HOME and a temp HAYFIND_HOME; nothing is deployed outside a tree of its own
under /tmp, launchd is never called, and the models are fake.
"""
from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from _harness import PKG, require_temp_home                          # noqa: E402
import _owner                                                        # noqa: E402
from test_s_cli import World                                         # noqa: E402
from test_s_layout import LIBEXEC, LayoutChecks, clean_env, run      # noqa: E402

try:
    import numpy                                         # noqa: F401
    import sqlite_vec                                    # noqa: F401
    HAVE_VENV = True
except ImportError:                                      # run on /usr/bin/python3 by mistake
    HAVE_VENV = False

PY = sys.executable
SYSTEM_PYTHON = "/usr/bin/python3"


class TestLayoutVenv(LayoutChecks, unittest.TestCase):
    PYTHON = sys.executable

    def test_this_is_a_newer_python(self):
        self.assertGreaterEqual(sys.version_info[:2], (3, 10))
        self.assertTrue(hasattr(sys, "stdlib_module_names"))


class TestShim(unittest.TestCase):
    """libexec/hayfind starts the command line under -I on both interpreters, from any folder."""

    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="hf-shim-", dir="/tmp"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _help(self, python):
        r = run(python, [LIBEXEC / "hayfind", "--help"], clean_env(self.tmp), cwd=self.tmp)
        self.assertEqual(r.returncode, 0, r.stderr[-2000:])
        self.assertIn("usage:", r.stdout)
        self.assertFalse(os.listdir(os.path.join(self.tmp, "state")), "--help wrote into the state folder")

    def test_help_on_the_venv(self):
        self._help(sys.executable)

    def test_help_on_the_system_python(self):
        self._help(SYSTEM_PYTHON)


INDEX = r'''
import json, sys
sys.path.insert(0, sys.argv[1])
from hayfind import common as C
db = C.open_index()
with db:
    now = C.now_iso()
    for doc_id, title, text in json.loads(sys.argv[2]):
        db.execute("INSERT INTO documents(doc_id, source, title, date, born, date_last, path, content_hash,"
                   " source_key, state, first_seen, last_seen, n_chunks, extra)"
                   " VALUES (?,?,?,?,?,?,?,?,?,'live',?,?,1,'{}')",
                   (doc_id, "note", title, "2026-07-01", "2026-07-01T00:00:00Z", "2026-07-01", None,
                    C.sha256_text(text), "k", now, now))
        db.execute("INSERT INTO chunks(doc_id, seq, date, ts, text, text_hash) VALUES (?,?,?,?,?,?)",
                   (doc_id, 0, "2026-07-01", None, text, C.sha256_text(text)))
    C.bump(db, "index_gen")
db.close()
'''
DOCS = [("note:N1", "Garden", "Note: Garden · Notes · 2026-07-01\nwater the orchids every sunday morning"),
        ("note:N2", "Kettle", "Note: Kettle · Notes · 2026-07-01\ndescale the kettle with citric acid monthly"),
        ("note:N3", "Bikes", "Note: Bikes · Notes · 2026-07-01\npump the bicycle tyres before the long ride")]


class Layout(object):
    """test_s_cli's World (a fake HOME and work tree, the real libexec scripts, stub vendored files) with the
    whole package in the work tree, so deploy.sh lays out code that runs."""

    def __init__(self):
        self.w = World()
        shutil.rmtree(str(self.w.pkg))
        shutil.copytree(str(PKG), str(self.w.pkg), ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".DS_Store"))
        self.ls = self.w.ls
        prof = self.w.home / ".config" / "hayfind" / "profile.json"      # DOCS are notes, which are off until asked for
        prof.write_text(json.dumps(dict(json.loads(prof.read_text()), sources={"apple_notes": True})))
        self.sock = str(self.w.root / "s.sock")
        self.env = self.w.env(PYTHONDONTWRITEBYTECODE="1", HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1",
                              TOKENIZERS_PARALLELISM="false")
        self.procs = []

    def deploy(self, change=None):
        if change is not None:
            (self.w.pkg / "deploy-probe.txt").write_text(change)
        return subprocess.run(["/bin/bash", str(self.w.pkg / "libexec" / "deploy.sh")], env=self.env,
                              capture_output=True, text=True, timeout=120)

    def code_dirs(self):
        return self.w.code_dirs()

    def run(self, args, timeout=120):
        return subprocess.run(args, env=self.env, capture_output=True, text=True, timeout=timeout,
                              cwd=str(self.w.root))

    def server(self):
        err = open(str(self.w.root / "server.err"), "w")
        p = subprocess.Popen([PY, str(self.ls / "code" / "hayfind" / "libexec" / "hayfind-run"), "server", "serve",
                              "--bind", self.sock, "--idle", "120"],
                             env=self.env, stdout=err, stderr=subprocess.STDOUT, cwd=str(self.w.root))
        err.close()
        self.procs.append(p)
        t0 = time.monotonic()
        while time.monotonic() - t0 < 30:
            if p.poll() is not None:
                raise AssertionError("server exited %s: %s" % (p.returncode, self.server_err()))
            if os.path.exists(self.sock):
                try:
                    if self.ask({"v": 1, "op": "ping"}, timeout=5).get("ok"):
                        return p
                except OSError:
                    pass
            time.sleep(0.05)
        raise AssertionError("server never answered: %s" % self.server_err())

    def server_err(self):
        try:
            return (self.w.root / "server.err").read_text()
        except OSError:
            return ""

    def ask(self, req, timeout=60):
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.settimeout(timeout)
        try:
            s.connect(self.sock)
            s.sendall((json.dumps(req) + "\n").encode())
            buf = b""
            while b"\n" not in buf:
                part = s.recv(65536)
                if not part:
                    break
                buf += part
        finally:
            s.close()
        return json.loads(buf.split(b"\n", 1)[0].decode())

    def close(self):
        for p in self.procs:
            if p.poll() is None:
                p.kill()
            p.wait()
        self.w.close()


@unittest.skipUnless(HAVE_VENV, "needs the venv (numpy, sqlite-vec)")
class TestServerKeepsItsCode(unittest.TestCase):
    def setUp(self):
        require_temp_home("test_v_layout")
        self.w = Layout()
        self.addCleanup(self.w.close)

    def test_a_deploy_never_prunes_a_running_servers_code_and_the_search_after_it_works(self):
        w = self.w
        r = w.deploy()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        first = os.readlink(str(w.ls / "code"))
        self.assertTrue((w.ls / first / "hayfind" / "libexec" / "hayfind-run").is_file())
        r = w.run([PY, "-c", INDEX, str(w.ls / "code"), json.dumps(DOCS)])
        self.assertEqual(r.returncode, 0, r.stderr)
        r = w.run([PY, str(w.ls / "code" / "hayfind" / "libexec" / "hayfind-run"), "embed", "run", "--model", "main",
                   "--full", "--wait-gpu", "1"])
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        p = w.server()
        marker = w.ls / "run" / "code-inuse" / ("%s.%d" % (first, p.pid))
        self.assertTrue(marker.exists(), "the server marks the code folder it runs from")
        for i in range(2, 5):                                # three more deploys: four folders, three kept by age
            r = w.deploy("v%d\n" % i)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertIn("deployed code-", r.stdout)
        self.assertNotEqual(os.readlink(str(w.ls / "code")), first)
        self.assertIn(first, w.code_dirs())
        self.assertIn("kept %s: a running job still uses it" % first, r.stdout)
        r = w.ask({"v": 1, "op": "search", "query": "descale kettle citric", "mode": "fast", "k": 3, "scope": {},
                   "asker": "test", "initiator": "claude", "session_id": None})
        self.assertTrue(r.get("ok"), (r, w.server_err()))
        self.assertTrue(r["results"], r)
        self.assertIsInstance(r["search_id"], int, "the search log, imported late, comes from the kept folder")
        self.assertEqual(p.wait(30), 0, w.server_err())          # new code was deployed: it leaves after answering
        self.assertIn("exiting: new code deployed", w.server_err())
        self.assertFalse(marker.exists(), "the server removes its marker when it exits")
        r = w.deploy("v5\n")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertNotIn(first, w.code_dirs(), "no server uses it any more: pruned")
        self.assertEqual(len(w.code_dirs()), 3)


@unittest.skipUnless(HAVE_VENV, "needs the venv (numpy, sqlite-vec)")
class TestDeployedSelftest(unittest.TestCase):
    """deploy.sh lays out the package without src/, docs/, legacy/ or tests/ (and, until the private split, the
    owner's helpers beside it, less the sweep's list). The selftest run from that deploy compiles the deployed
    modules on /usr/bin/python3 and, finding no tests there, says so and passes."""

    def setUp(self):
        require_temp_home("test_v_layout")
        self.w = Layout()
        self.addCleanup(self.w.close)

    def test_the_quick_selftest_passes_from_a_deploy(self):
        w = self.w
        r = w.deploy()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        code = w.ls / "code"
        for name in ("src", "docs", "legacy", "tests"):
            self.assertFalse((code / name).exists(), name)
        vendored = {str(p.relative_to(code)) for p in (code / "vendor").rglob("*") if p.is_file()}
        allowed = set(_owner.deploy_sources()) if _owner.HAVE else set()          # what the plug-ins declare
        self.assertEqual(vendored - allowed, set(), "vendor/ holds only the plug-ins' DEPLOY_FILES")
        self.assertTrue((code / "hayfind" / "libexec" / "hayfind").is_file())
        r = subprocess.run(["/usr/bin/python3", "-I", "-B", str(code / "hayfind" / "libexec" / "hayfind"), "selftest",
                            "--quick"], env=dict(w.env), capture_output=True, text=True, timeout=900,
                           cwd=str(w.w.root))
        self.assertEqual(r.returncode, 0, r.stdout[-8000:] + r.stderr[-2000:])
        self.assertIn("py_compile (/usr/bin/python3", r.stdout)
        self.assertIn("no test files", r.stdout)
        self.assertRegex(r.stdout, r"selftest: compiled [0-9]+ modules; no tests in this install")
        self.assertNotIn("PASSED", r.stdout)


if __name__ == "__main__":
    unittest.main()
