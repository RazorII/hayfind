"""test_v_watch_term.py: the heavy step's watcher and the job's TERM, on the venv's Python. The checks are in
_watch_term_checks.py; test_s_watch_term runs them on /usr/bin/python3, the interpreter the job runs the scheduler on.
"""
from __future__ import annotations

import os
import unittest

from _harness import require_temp_home
from _watch_term_checks import WatchTermChecks   # noqa: E402

os.environ.setdefault("HAYFIND_FAKE_MODELS", "1")
require_temp_home("test_v_watch_term")


class TestWatchTerm(WatchTermChecks, unittest.TestCase):
    pass


if __name__ == "__main__":
    unittest.main()
