"""test_s_status_off_over_socket.py: the owner's `status` over the server's socket names the sources the profile
switches off, as the command line's status does.

The server's owner status carries cmd_status.gather_status(scan=False, server=False), whose readers block lists
`off` and `missing` (sources.switch_state); nothing else wires them through, so a socket front end sees exactly
what `status --json` shows. A stranger's default profile leaves Notes and Reminders off; a switch that turns on a
source no reader serves shows as missing.

A damaged search log costs `status` the log's counts alone, with a warning.

Each world is invented, in a temp folder, with a temp HOME and state home (_collection_controls.World); the
direct server runs on /usr/bin/python3 (no venv).
"""
from __future__ import annotations

import json
import os
import shutil
import signal
import tempfile
import time
import unittest

from _harness import require_temp_home   # noqa: E402

require_temp_home("test_s_status_off_over_socket")

from _collection_controls import CLI, TEXT, World   # noqa: E402


class TestStatusOffOverSocket(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="hf-so-", dir="/tmp"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.w = World(self.tmp)
        self.addCleanup(self.stop_server)

    def stop_server(self):
        """The direct server a search started (in its own session) stops with the test."""
        try:
            pid = int(json.loads((self.w.state / "run" / "server.json").read_text())["pid"])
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

    def test_a_damaged_log_costs_only_its_own_counts(self):
        root = self.w.root("garden-notes", {"garden/compost.md": "# Compost\n\n" + TEXT})
        self.w.profile({"roots": [str(root)]})
        self.assertEqual(self.w.collect("--all")[0], 0)
        rc, out, err = self.w.run(CLI, "search", "--exact", "--json", "sourdough starters")
        self.assertEqual(rc, 0, err[-2000:])
        self.assertEqual(self.w.status_json()["log"]["searches"], 1)
        self.stop_server()
        log = self.w.state / "log.db"
        whole = log.read_bytes()
        for name, data in (("no database", b"not a database " * 300), ("damaged pages", whole[:4096] + b"\xff" * 90000)):
            with self.subTest(name):
                for f in self.w.state.glob("log.db*"):
                    f.unlink()
                log.write_bytes(data)
                st = self.w.status_json()
                self.assertIsNone(st["log"])
                self.assertEqual(st["index"]["documents"]["file"], {"live": 1})
                self.assertIn("the search log can't be read (", " ".join(st["warnings"]))
                rc, out, err = self.w.run(CLI, "status")
                self.assertEqual((rc, "Traceback" in err), (0, False), err)
                self.assertIn("WARNING: the search log can't be read (", out)
                self.assertEqual(log.read_bytes(), data)

    def test_the_owners_status_over_the_socket_names_what_is_off(self):
        root = self.w.root("garden-notes", {"garden/compost.md": "# Compost\n\n" + TEXT})
        self.w.profile({"roots": [str(root)], "sources": {"ghost_reader": True}})
        rc, res, err = self.w.collect("--all")
        self.assertEqual(rc, 0, err[-2000:])
        self.assertEqual(res.get("off"), ["note", "reminder"])
        rc, out, err = self.w.run(CLI, "search", "--exact", "--json", "--no-log", "sourdough starters")
        self.assertEqual(rc, 0, err[-2000:])                 # the direct server is up now
        st = self.w.status_json()
        direct = st["server"].get("direct") or {}
        self.assertTrue(direct.get("ok"), direct)
        over = (direct.get("status") or {}).get("readers") or {}
        self.assertEqual(over.get("off"), ["note", "reminder"], direct)
        self.assertEqual(over.get("missing"), ["ghost_reader"])
        self.assertEqual((over["off"], over["missing"]), (st["readers"]["off"], st["readers"]["missing"]))


if __name__ == "__main__":
    unittest.main()
