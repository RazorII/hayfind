"""test_v_doctor_missing_root.py: doctor and collect on a required source whose probe finds nothing there, on the
venv's Python.

A package installed with pip or uv runs `hayfind doctor` and `hayfind collect` on its own Python, so
test_s_doctor_missing_root's tests run here too, their subprocesses on the interpreter running them. Each class is a
subclass of its stdlib twin, so its tests carry this module's name.

    scripts/run-tests.sh test_v_doctor_missing_root
"""
from __future__ import annotations

import unittest

from _harness import SRC as _SRC             # noqa: E402,F401  (puts the package on sys.path)
import test_s_doctor_missing_root as _root   # noqa: E402


class TestDoctorMissingRoot(_root.TestDoctorMissingRoot):
    pass


class TestCollectMissingAlert(_root.TestCollectMissingAlert):
    pass


if __name__ == "__main__":
    unittest.main()
