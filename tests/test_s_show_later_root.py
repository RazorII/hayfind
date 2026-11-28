"""test_s_show_later_root.py: a later root's document is found by its absolute path (show, mark --found)."""
from __future__ import annotations

import json
import os
import shutil
import signal
import tempfile
import time
import unittest

from _harness import require_temp_home   # noqa: E402

require_temp_home("test_s_show_later_root")

from _collection_controls import World, TEXT, CLI   # noqa: E402


class TestShowLaterRoot(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="hf-sl-", dir="/tmp"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.w = World(self.tmp)
        self.addCleanup(self.stop_server)

    def stop_server(self):
        """The direct server show started (in its own session) stops with the test."""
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

    def test_show_by_the_absolute_path_of_either_root(self):
        one = self.w.root("one", {"x/a.md": "# A\n\n" + TEXT})
        two = self.w.root("two", {"y/b.md": "# B\n\n" + TEXT})
        self.w.profile({"roots": [str(one), str(two)]})
        rc, res, err = self.w.collect("--all")
        self.assertEqual(rc, 0, err[-2000:])
        for ref in (str(one / "x" / "a.md"), str(two / "y" / "b.md"), "file:" + str(two / "y" / "b.md"),
                    str(two) + "/y/../y/b.md"):
            rc, out, err = self.w.run(CLI, "show", ref)
            self.assertEqual(rc, 0, (ref, err[-500:]))
        rc, out, err = self.w.run(CLI, "show", str(two / "y" / "none.md"))
        self.assertNotEqual(rc, 0)

    def test_forget_a_later_roots_document_by_its_path(self):
        """forget takes what show takes, and records a file by its path: a later root's absolute one, which the
        collect after it skips."""
        one = self.w.root("one", {"x/a.md": "# A\n\n" + TEXT})
        two = self.w.root("two", {"y/b.md": "# B\n\n" + TEXT, "y/c.md": "# C\n\n" + TEXT})
        self.w.profile({"roots": [str(one), str(two)]})
        self.assertEqual(self.w.collect("--all")[0], 0)
        b = str(two / "y" / "b.md")
        rc, out, err = self.w.run(CLI, "forget", "--json", b)
        self.assertEqual(rc, 0, err[-500:])
        got = json.loads(out)
        self.assertEqual((got["doc_id"], got["path"], got["skipped_by"]), ("file:" + b, b, "path"))
        rc, res, err = self.w.collect("--all")
        self.assertEqual((rc, res.get("forgotten_skipped")), (0, 1), err[-2000:])
        self.assertEqual(self.w.docs(), ["file:" + str(two / "y" / "c.md"), "file:x/a.md"])


if __name__ == "__main__":
    unittest.main()
