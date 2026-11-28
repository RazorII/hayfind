"""test_s_tier_exact.py: tier 0 searches with no venv and no model process, end to end.

    scripts/run-tests.sh test_s_tier_exact

A profile whose tier is exact collects a folder of notes and answers `search` (no --exact, and with --fast) in
exact mode on /usr/bin/python3 alone: the venv it names doesn't exist, the server that answers runs on
/usr/bin/python3 and loads no model (every search runs behind the server, docs/contracts.md 3.2), the GPU lock
is never taken and no vector folder is made. The control: the same index under a tier-1 profile searches by
meaning, which that server refuses for want of the venv (no-vectors, naming it), which shows the test would see
a model being asked for. `embed` on the exact tier has nothing to do (`models show` says exact search only). On
a tier with an embedder, a profile that is exact only by mistake (an unknown models.embedder) still answers, and
says why (on stderr, or among the answer's notes). Each test stops the server its searches started.

Standard library only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import json
import os
import shutil
import signal
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

from _harness import LIBEXEC, require_temp_home   # noqa: E402

require_temp_home("test_s_tier_exact")

PY = "/usr/bin/python3"
NOTES = {"lanterns.md": "# Lanterns\n\nThe quokka lantern recipe uses beeswax and a cotton wick.\n",
         "garden.md": "# Garden\n\nWater the orchids every sunday morning.\n",
         "boats.md": "# Boats\n\nThe red kayak lives in the shed behind the garage.\n"}


class TierExact(unittest.TestCase):
    def setUp(self):
        self.base = Path(os.path.realpath(tempfile.mkdtemp(prefix="hf-te-", dir="/tmp")))
        self.addCleanup(shutil.rmtree, str(self.base), True)
        self.addCleanup(self.stop_server)                # runs before the folder goes
        self.home, self.state, self.root = self.base / "h", self.base / "s", self.base / "notes"
        self.projects, self.gpu = self.base / "p", self.base / "g"
        for d in (self.home, self.state, self.root, self.projects, self.gpu):
            d.mkdir()
        for name, text in NOTES.items():
            (self.root / name).write_text(text, encoding="utf-8")
        self.no_venv = self.base / "no-venv" / "bin" / "python"
        self.exact = self.profile("exact.json", "exact")
        self.small = self.profile("small.json", "small")

    def profile(self, name, tier):
        p = self.base / name
        p.write_text(json.dumps({"contract": "profile", "contract_version": 1, "tier": tier,
                                 "roots": [str(self.root)]}), encoding="utf-8")
        return p

    def run_cli(self, profile, *args):
        # A clean environment: nothing of the runner's paths, so the root read is the profile's.
        env = {k: os.environ[k] for k in ("PATH", "LANG", "TMPDIR") if k in os.environ}
        env.update(HOME=str(self.home), HAYFIND_HOME=str(self.state), HAYFIND_PROFILE=str(profile),
                   HAYFIND_PROJECTS=str(self.projects), HAYFIND_GPU_DIR=str(self.gpu),
                   HAYFIND_VENV_PYTHON=str(self.no_venv), HAYFIND_FAKE_MODELS="1", HAYFIND_NO_AUTODEPLOY="1",
                   HAYFIND_NO_LAUNCHD="1", HAYFIND_DRY_MAIL="1", PYTHONDONTWRITEBYTECODE="1",
                   HAYFIND_FAKE_MEMSIZE_GB="16")
        return subprocess.run([PY, "-I", "-B", str(LIBEXEC / "hayfind")] + list(args), env=env,
                              capture_output=True, text=True, timeout=180)

    def collect(self, profile):
        r = self.run_cli(profile, "collect", "--source", "file", "--json")
        self.assertEqual(r.returncode, 0, r.stdout[-1500:] + r.stderr[-1500:])
        return r

    def stop_server(self):
        """The server a search started (on /usr/bin/python3, in its own session) stops with the test."""
        try:
            pid = int(json.loads((self.state / "run" / "server.json").read_text())["pid"])
        except (OSError, ValueError, KeyError, TypeError):
            return
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            return
        t0 = time.monotonic()
        while time.monotonic() - t0 < 15:
            try:
                os.kill(pid, 0)
            except OSError:
                return
            time.sleep(0.1)
        os.kill(pid, signal.SIGKILL)

    def assert_no_model_process(self):
        log = self.state / "logs" / "server.log"
        self.assertNotIn("loaded", log.read_text() if log.exists() else "", "no model was loaded")
        self.assertFalse((self.state / "vec").exists(), "no vector folder")
        self.assertEqual(sorted(p.name for p in self.gpu.iterdir()), [], "the GPU lock was never taken")
        self.assertFalse(self.no_venv.exists())

    def test_search_answers_in_exact_mode_without_a_venv(self):
        self.collect(self.exact)
        for extra in ((), ("--fast",)):
            r = self.run_cli(self.exact, "search", "quokka", "lantern", "--json", "--no-log", *extra)
            self.assertEqual(r.returncode, 0, r.stderr)
            resp = json.loads(r.stdout)
            self.assertEqual(resp["mode_used"], "exact", extra)
            self.assertTrue(resp["results"], extra)
            self.assertIn("lanterns.md", json.dumps(resp["results"][0]), extra)
            self.assertNotIn("note:", r.stderr, "the exact tier is a choice: nothing to explain")
        self.assert_no_model_process()
        show = json.loads(self.run_cli(self.exact, "models", "show", "--json").stdout)
        self.assertEqual((show["tier"], show["exact_only"], show["main"]), (0, True, None))

    def test_the_control_a_model_tier_asks_for_the_venv(self):
        self.collect(self.small)
        r = self.run_cli(self.small, "search", "quokka", "lantern", "--json", "--no-log")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("no venv at %s" % self.no_venv, r.stderr)   # the server, on /usr/bin/python3: no-vectors
        r = self.run_cli(self.small, "search", "quokka", "lantern", "--json", "--no-log", "--exact")
        self.assertEqual(r.returncode, 0, r.stderr)               # --exact itself needs no venv on any tier
        self.assertEqual(json.loads(r.stdout)["mode_used"], "exact")

    def test_a_logged_search_says_exact(self):
        self.collect(self.exact)
        r = self.run_cli(self.exact, "search", "red", "kayak", "--json", "--initiator", "claude")
        self.assertEqual(r.returncode, 0, r.stderr)
        resp = json.loads(r.stdout)
        self.assertEqual(resp["mode_used"], "exact")
        self.assertIn("boats.md", json.dumps(resp["results"][0]))
        self.assert_no_model_process()

    def test_an_unknown_embedder_says_why_the_search_is_exact(self):
        p = self.base / "typo.json"
        p.write_text(json.dumps({"contract": "profile", "contract_version": 1, "tier": "large",
                                 "models": {"embedder": "nemotron3-8B"}, "roots": [str(self.root)]}), encoding="utf-8")
        self.collect(p)
        r = self.run_cli(p, "search", "quokka", "lantern", "--json", "--no-log")
        self.assertEqual(r.returncode, 0, r.stderr)
        resp = json.loads(r.stdout)
        self.assertEqual(resp["mode_used"], "exact")
        said = r.stderr + " ".join(resp.get("notes") or [])      # on stderr, or among the answer's notes
        self.assertIn("models.embedder 'nemotron3-8B' is no embedder this install knows", said)
        self.assertIn("exact search only", said)
        self.assert_no_model_process()


if __name__ == "__main__":
    unittest.main()
