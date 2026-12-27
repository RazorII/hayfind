"""test_v_schedule.py: when hayfind works, on the venv's Python. The checks are in _schedule_checks.py."""
from __future__ import annotations

import os
import unittest

from _harness import require_temp_home

os.environ.setdefault("HAYFIND_FAKE_MODELS", "1")
require_temp_home("test_v_schedule")

from _schedule_checks import ScheduleChecks   # noqa: E402


class TestSchedule(ScheduleChecks, unittest.TestCase):
    pass


if __name__ == "__main__":
    unittest.main()
