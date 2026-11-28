"""test_s_readonly_open.py: an index whose -wal and -shm files are gone still opens read-only on /usr/bin/python3.

The venv's SQLite deletes index.db-wal and -shm on its last close, and a backup copy put back arrives without
them; Apple's SQLite (/usr/bin/python3) then can't open the index read-only. Every read-only open goes through
common.open_index(readonly=True), which falls back to a plain open (a reader writes nothing): status, an exact
search and show through the direct server (on /usr/bin/python3 when there is no venv) all answer.

Each world is invented, in a temp folder, with a temp HOME and state home (_collection_controls.World).
"""
from __future__ import annotations

import json
import os
import shutil
import signal
import sqlite3
import tempfile
import time
import unittest
import urllib.parse

from _harness import require_temp_home   # noqa: E402

require_temp_home("test_s_readonly_open")

from _collection_controls import CLI, TEXT, World   # noqa: E402


class TestReadonlyOpenWithoutShm(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="hf-ro-", dir="/tmp"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.w = World(self.tmp)
        self.addCleanup(self.stop_server)
        self.index = self.w.state / "index.db"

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

    def drop_wal_files(self):
        """Fold the WAL into index.db and remove -wal and -shm, as a venv writer's last close leaves it."""
        db = sqlite3.connect(str(self.index))
        try:
            db.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchall()
        finally:
            db.close()
        for suffix in ("-wal", "-shm"):
            try:
                os.unlink(str(self.index) + suffix)
            except FileNotFoundError:
                pass
        self.assertEqual(sorted(p for p in os.listdir(str(self.w.state)) if p.startswith("index.db")), ["index.db"])

    def plain_readonly_open_fails(self):
        """What Apple's SQLite does on its own: a mode=ro open of a WAL index without its -shm can't read."""
        db = sqlite3.connect("file:%s?mode=ro" % urllib.parse.quote(str(self.index)), uri=True)
        try:
            db.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchall()
            return False
        except sqlite3.OperationalError:
            return True
        finally:
            db.close()

    def test_status_search_and_show_answer_without_shm(self):
        root = self.w.root("garden-notes", {"garden/compost.md": "# Compost\n\n" + TEXT})
        self.w.profile({"roots": [str(root)]})
        rc, res, err = self.w.collect("--all")
        self.assertEqual(rc, 0, err[-2000:])
        self.assertEqual(self.w.docs(), ["file:garden/compost.md"])

        self.drop_wal_files()
        self.assertTrue(self.plain_readonly_open_fails(), "the case under test: a read-only open needs the -shm")
        self.drop_wal_files()
        st = self.w.status_json()
        self.assertEqual(st["index"]["documents"].get("file"), {"live": 1})

        self.drop_wal_files()
        rc, out, err = self.w.run(CLI, "search", "--exact", "--json", "--no-log", "sourdough starters")
        self.assertEqual(rc, 0, err[-2000:])
        self.assertIn("file:garden/compost.md", out)
        self.stop_server()

        self.drop_wal_files()
        rc, out, err = self.w.run(CLI, "show", "file:garden/compost.md")
        self.assertEqual(rc, 0, err[-2000:])
        self.assertIn("firewood", out)


if __name__ == "__main__":
    unittest.main()
