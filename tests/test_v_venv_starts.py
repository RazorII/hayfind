"""test_v_venv_starts.py: started with -I -B, the venv's Python runs the server and embed on the package and the venv
alone, on the venv.

    scripts/run-tests.sh test_v_venv_starts

Every start of the model environment's Python passes -I -B: test_s_venv_starts checks each start's arguments through
a stand-in. Here, on the venv itself, with a planted environment (PYTHONPATH and the working folder holding modules
named json, socket, argparse, numpy, sqlite_vec, hayfind and a sitecustomize, each of which fails at import; a user
site-packages folder under HOME that names that folder):
  - `hayfind embed check --json`, with the venv as HAYFIND_VENV_PYTHON, goes through the command line's own start of
    the venv (cli.exec_venv), which must give it -I: embed is imported on the package and the venv alone and
    answers;
  - the other tests give -I -B to the venv themselves, so they show what the flags do on this venv rather than
    guard one of hayfind's starts:
    - `<venv> -I -B <hayfind-run> server serve` imports the whole server and, with no state folder, says so in the
      one wording and exits 3; `<venv> -I -B <hayfind-run> embed check --json` imports embed and answers;
    - a probe that puts the package's folder first on sys.path, as hayfind-run does, imports the server, embed,
      the models, replay, numpy and sqlite_vec, and every module it loads comes from that folder, the venv or the
      interpreter's own library; sys.path holds nothing else, the user site is off and no bytecode is written;
    - the control: the same probe without -I -B imports the planted json and fails.
Fake models, no launchd; no model loads and no server listens. Runs on the venv (numpy and sqlite_vec).
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

from _harness import LIBEXEC, SRC, require_temp_home   # noqa: E402

require_temp_home("test_v_venv_starts")

FLAGS = ["-I", "-B"]
RUN = str(LIBEXEC / "hayfind-run")
TIMEOUT = 300
PLANTED = ("json", "socket", "argparse", "sqlite_vec", "sitecustomize")
PLANTED_PACKAGES = ("numpy", "hayfind")
SENTENCE = "%s doesn't exist: `hayfind setup --no-deploy` creates it, with its Time Machine exclusion"

PROBE = r'''
import json, os, site, sys
sys.path.insert(0, sys.argv[1])
import hayfind.server, hayfind.embed, hayfind.models, hayfind.replay
import numpy, sqlite_vec
files = {}
for name, m in list(sys.modules.items()):
    f = getattr(m, "__file__", None)
    if isinstance(f, str):
        files[name] = os.path.realpath(f)
print(json.dumps({"path": sys.path, "files": files, "prefix": os.path.realpath(sys.prefix),
                  "base": os.path.realpath(sys.base_prefix), "user_site": site.ENABLE_USER_SITE,
                  "flags": [sys.flags.isolated, sys.flags.ignore_environment, sys.flags.no_user_site,
                            sys.flags.dont_write_bytecode, getattr(sys.flags, "safe_path", True)]}))
'''


def under(path, folder):
    return path == folder or path.startswith(folder.rstrip(os.sep) + os.sep)


class TestTheVenvIsolated(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="hf-vi-", dir="/tmp"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.planted = os.path.join(self.tmp, "planted")
        os.mkdir(self.planted, 0o700)
        for name in PLANTED:
            self.plant(os.path.join(self.planted, name + ".py"), name)
        for name in PLANTED_PACKAGES:
            os.mkdir(os.path.join(self.planted, name), 0o700)
            self.plant(os.path.join(self.planted, name, "__init__.py"), name)
        self.user = os.path.join(self.tmp, "user")
        v = sys.version_info
        for site_dir in (os.path.join(self.user, ".local", "lib", "python%d.%d" % v[:2], "site-packages"),
                         os.path.join(self.user, "Library", "Python", "%d.%d" % v[:2], "lib", "python",
                                      "site-packages")):
            os.makedirs(site_dir, mode=0o700)
            with open(os.path.join(site_dir, "planted.pth"), "w", encoding="utf-8") as f:
                f.write(self.planted + "\n")
        self.state = os.path.join(self.tmp, "state")
        os.mkdir(self.state, 0o700)

    def plant(self, path, name):
        with open(path, "w", encoding="utf-8") as f:
            f.write("raise RuntimeError('planted module imported: %s')\n" % name)

    def env(self, home):
        e = dict(os.environ)
        e.update({"HOME": self.user, "HAYFIND_HOME": home, "HAYFIND_NO_LAUNCHD": "1", "HAYFIND_FAKE_MODELS": "1",
                  "PYTHONPATH": self.planted, "PYTHONSTARTUP": os.path.join(self.planted, "json.py"),
                  "PYTHONDONTWRITEBYTECODE": "1"})
        return e

    def run_venv(self, args, home, flags=FLAGS):
        return subprocess.run([sys.executable] + list(flags) + list(args), env=self.env(home), capture_output=True,
                              text=True, timeout=TIMEOUT, stdin=subprocess.DEVNULL, cwd=self.planted)

    def test_the_server_starts_on_the_package_and_the_venv_alone(self):
        home = os.path.join(self.tmp, "missing")
        r = self.run_venv([RUN, "server", "serve", "--bind", os.path.join(self.tmp, "s.sock")], home)
        self.assertNotIn("planted", r.stderr)
        self.assertEqual(r.returncode, 3, r.stdout + r.stderr)
        self.assertIn(SENTENCE % home, r.stderr)
        self.assertFalse(os.path.lexists(home))

    def test_the_command_line_starts_embed_on_the_package_and_the_venv_alone(self):
        env = self.env(self.state)
        env.update({"HAYFIND_VENV_PYTHON": sys.executable, "HAYFIND_NO_AUTODEPLOY": "1"})
        r = subprocess.run([sys.executable, "-I", "-B", str(LIBEXEC / "hayfind"), "embed", "check", "--json"],
                           env=env, capture_output=True, text=True, timeout=TIMEOUT, stdin=subprocess.DEVNULL,
                           cwd=self.planted)
        self.assertNotIn("planted", r.stderr)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIsInstance(json.loads(r.stdout), list)

    def test_embed_starts_on_the_package_and_the_venv_alone(self):
        r = self.run_venv([RUN, "embed", "check", "--json"], self.state)
        self.assertNotIn("planted", r.stderr)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIsInstance(json.loads(r.stdout), list)

    def test_every_module_comes_from_the_package_the_venv_or_the_interpreter(self):
        r = self.run_venv(["-c", PROBE, str(SRC)], self.state)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        out = json.loads(r.stdout.strip().splitlines()[-1])
        self.assertEqual(out["flags"], [1, True, 1, True, True])
        self.assertFalse(out["user_site"])
        src = os.path.realpath(str(SRC))
        allowed = (src, out["prefix"], out["base"])
        self.assertEqual(out["path"][0], str(SRC))
        for p in out["path"][1:]:
            self.assertTrue(any(under(os.path.realpath(p), a) for a in allowed[1:]), p)
        for name, f in sorted(out["files"].items()):
            self.assertFalse(under(f, self.planted) or under(f, self.user), (name, f))
            self.assertTrue(any(under(f, a) for a in allowed), (name, f))
        for name in ("hayfind", "hayfind.server", "hayfind.embed", "hayfind.models", "hayfind.replay"):
            self.assertTrue(under(out["files"][name], src), (name, out["files"][name]))
        for name in ("numpy", "sqlite_vec"):
            self.assertTrue(under(out["files"][name], out["prefix"]), (name, out["files"][name]))

    def test_the_control_without_the_flags_imports_the_planted_module(self):
        r = self.run_venv(["-c", PROBE, str(SRC)], self.state, flags=[])
        self.assertNotEqual(r.returncode, 0, r.stdout)
        self.assertIn("planted module imported", r.stderr)


if __name__ == "__main__":
    unittest.main()
