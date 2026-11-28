"""test_v_doctor_deny_lists.py: doctor's deny_lists check and collect's refusal to start without its deny-lists, on
the venv's Python.

A package installed with pip or uv runs `hayfind doctor` and `hayfind collect` on its own Python, so
test_s_doctor_deny_lists's tests run here too, their subprocesses on the interpreter running them. Each class is a
subclass of its stdlib twin, so its tests carry this module's name.

    scripts/run-tests.sh test_v_doctor_deny_lists
"""
from __future__ import annotations

import unittest

from _harness import SRC as _SRC          # noqa: E402,F401  (puts the package on sys.path)
import test_s_doctor_deny_lists as _deny   # noqa: E402


class TestDoctorDenyLists(_deny.TestDoctorDenyLists):
    pass


class TestCollectRefusal(_deny.TestCollectRefusal):
    pass


if __name__ == "__main__":
    unittest.main()
