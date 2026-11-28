"""test_v_scheduler.py: the scheduler on the venv's Python.

The checks are in _scheduler_checks.py; test_s_scheduler runs them on /usr/bin/python3, the interpreter the job
runs the scheduler on, with the package-wide checks on top.
"""
from __future__ import annotations

import os
import unittest

from _harness import require_temp_home
from _scheduler_checks import SchedulerChecks   # noqa: E402

os.environ.setdefault("HAYFIND_FAKE_MODELS", "1")
require_temp_home("test_v_scheduler")


class TestScheduler(SchedulerChecks, unittest.TestCase):
    pass


if __name__ == "__main__":
    unittest.main()
