"""test_s_spawn_env.py: the environment a spawned server gets, and the owner's earlier installer leaving the
old agents alone.

    scripts/run-tests.sh test_s_spawn_env

TestSpawnEnv: a server the client spawns gets the HAYFIND_* variables, the model cache's overrides and nothing
else of the caller's environment: no test hook (_HAYFIND_*), whatever its name. TestOldAgentsAreLeftAlone runs
the owner's earlier installer from the private folder (skipped without it). Every child runs with a temp state
home, a fake $HOME and stubbed tools, so it touches nothing outside its temp tree.

stdlib only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import atexit
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from _harness import require_temp_home  # noqa: E402
import _owner  # noqa: E402

if not os.environ.get("HAYFIND_HOME"):
    _T = os.path.realpath(tempfile.mkdtemp(prefix="hf-se-", dir="/tmp"))
    atexit.register(shutil.rmtree, _T, True)
    for var, sub in (("HAYFIND_HOME", "home"), ("HAYFIND_PROJECTS", "projects"), ("HAYFIND_REM_DIR", "rem"),
                     ("HAYFIND_GPU_DIR", "gpu")):
        os.makedirs(os.path.join(_T, sub), mode=0o700)
        os.environ[var] = os.path.join(_T, sub)
    os.environ["HAYFIND_NOTES_DB"] = os.path.join(_T, "notes", "NoteStore.sqlite")
os.environ.setdefault("HAYFIND_FAKE_MODELS", "1")
os.environ.setdefault("HAYFIND_DRY_MAIL", "1")
os.environ["HAYFIND_NO_AUTODEPLOY"] = "1"
os.environ["HAYFIND_NO_LAUNCHD"] = "1"
require_temp_home("test_s_spawn_env")

from hayfind import client  # noqa: E402

# The owner's earlier installer is in the private folder: its own tests reach it through _owner.


def listing(root):
    out = []
    for dp, dns, fns in os.walk(str(root)):
        for n in sorted(dns + fns):
            out.append(os.path.relpath(os.path.join(dp, n), str(root)))
    return sorted(out)


class Tree(object):
    """A temp tree under /tmp: a fake $HOME and a state home."""

    def __init__(self, case):
        self.root = Path(os.path.realpath(tempfile.mkdtemp(prefix="hf-se-", dir="/tmp")))
        case.addCleanup(shutil.rmtree, str(self.root), True)
        for sub in ("fake-account", "state"):
            (self.root / sub).mkdir()
        self.before = listing(self.root)

    def env(self, **kw):
        e = {"PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "LANG": "en_US.UTF-8", "PYTHONDONTWRITEBYTECODE": "1",
             "HOME": str(self.root / "fake-account"), "HAYFIND_HOME": str(self.root / "state"),
             "HAYFIND_FAKE_MODELS": "1", "HAYFIND_DRY_MAIL": "1",
             "HAYFIND_NO_AUTODEPLOY": "1", "HAYFIND_NO_LAUNCHD": "1", "HAYFIND_VENV_PYTHON": "/usr/bin/false",
             "_HAYFIND_TMUTIL": "/usr/bin/false", "_HAYFIND_LAUNCHCTL": "/usr/bin/false",
             "_HAYFIND_INSTALL_AGENT": "/usr/bin/false", "_HAYFIND_UV": "/usr/bin/false",
             "_HAYFIND_OWNER_FILE": str(self.root / "no-owner"), "_HAYFIND_LOCALHOSTNAME": "test",
             "_HAYFIND_SELFHEAL_TRIES": "1"}
        e.update(kw)
        return {k: v for k, v in e.items() if v is not None}

    def unchanged(self):
        return listing(self.root) == self.before


def run(cmd, env, timeout=60):
    return subprocess.run(cmd, env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=timeout)

# ------------------------------------------------------------------ the old engine's agents and launcher


@_owner.needs_owner
class TestOldAgentsAreLeftAlone(unittest.TestCase):
    """Outside the test hooks, the owner's install.sh (private since the split, run from a copy of the package:
    _owner.install_sh) refuses --agent and --remove: the old plists carry the old engine's labels and state
    folder. Each probe stays safe if the refusal were missing: --agent stops at the missing OWNER file of the fake
    account (exit 3), and --remove is only ever asked together with --agent, which the combination check refuses
    (exit 2, with another message)."""

    def setUp(self):
        self.INSTALL = _owner.install_sh()

    def test_agent_is_refused(self):
        for args in (["--agent"], ["--agent", "server"], ["--agent", "all"]):
            with self.subTest(args=args):
                t = Tree(self)
                r = run(["/bin/bash", self.INSTALL] + args, t.env(HAYFIND_FAKE_MODELS=None))
                self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
                self.assertIn("refused: --agent would load the old engine's agents", r.stderr)
                self.assertTrue(t.unchanged(), listing(t.root))

    def test_remove_is_refused(self):
        t = Tree(self)
        r = run(["/bin/bash", self.INSTALL, "--remove", "--agent", "server"], t.env(HAYFIND_FAKE_MODELS=None))
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("refused: --remove would act on the old engine's agents", r.stderr)
        self.assertTrue(t.unchanged(), listing(t.root))

    def test_the_test_hooks_still_reach_them(self):
        t = Tree(self)
        r = run(["/bin/bash", self.INSTALL, "--remove", "--agent", "server"], t.env())
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertNotIn("refused:", r.stderr)
        self.assertIn("--remove and --agent together make no sense", r.stderr)

    def test_a_launcher_for_another_state_home_is_left_alone(self):
        t = Tree(self)
        launcher = t.root / "fake-account" / ".local" / "bin" / "hq"
        run(["/bin/bash", self.INSTALL, "--hq"], t.env())            # written for state/ (nothing deployed: exit 1)
        before = launcher.read_text()
        self.assertIn(str(t.root / "state" / "code"), before)
        other = t.root / "state-b"
        other.mkdir()
        for fake in ("1", None):
            with self.subTest(test_hooks=fake):
                r = run(["/bin/bash", self.INSTALL, "--hq"], t.env(HAYFIND_HOME=str(other), HAYFIND_FAKE_MODELS=fake))
                self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
                self.assertIn("runs another state home's code: left alone", r.stderr)
                self.assertEqual(launcher.read_text(), before)
        r = run(["/bin/bash", self.INSTALL, "--hq"], t.env())         # its own home's launcher is rewritten
        self.assertNotIn("left alone", r.stderr)
        self.assertEqual(launcher.read_text(), before)

# ------------------------------------------------------------------ what a spawned server gets


class TestSpawnEnv(unittest.TestCase):
    def test_hooks_never_reach_a_spawned_server(self):
        extra = {"_HAYFIND_LAUNCHCTL": "/x", "_HAYFIND_STUB_MODE": "die", "HAYFIND_FAKE_FREE_GB": "9",
                 "UNRELATED": "1"}
        with mock.patch.dict(os.environ, extra):
            env = client.spawn_env()
        self.assertEqual(env["HAYFIND_FAKE_FREE_GB"], "9")
        self.assertEqual(env["HAYFIND_HOME"], os.environ["HAYFIND_HOME"])
        self.assertEqual([k for k in env if k.startswith("_HAYFIND_") or k == "UNRELATED"], [])

    def test_no_hook_reaches_it_whatever_its_name(self):
        # Every _HAYFIND_* variable is a test hook, the one that once lifted a build-time check included.
        with mock.patch.dict(os.environ, {"_HAYFIND_ALLOW_LIVE_HOME": "1", "_HAYFIND_ANY": "1"}):
            env = client.spawn_env()
        self.assertEqual([k for k in env if k.startswith("_HAYFIND_")], [])


if __name__ == "__main__":
    unittest.main()
