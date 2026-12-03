"""test_v_doctor_helper_python.py: `hayfind doctor` warns when pages.helper_python isn't a venv's Python, on the
venv's Python.

A package installed with pip or uv runs `hayfind doctor` on its own Python: test_s_doctor_helper_python's tests run
here too, their subprocesses on the interpreter running them, and the reality check makes its venv with that
interpreter. Each class is a subclass of its stdlib twin, so its tests carry this module's name.

    scripts/run-tests.sh test_v_doctor_helper_python
"""
from __future__ import annotations

import unittest

from _harness import SRC as _SRC                  # noqa: E402,F401  (puts the package on sys.path)
import test_s_doctor_helper_python as _helper     # noqa: E402


class TestHowPythonFindsAVenv(_helper.TestHowPythonFindsAVenv):
    pass


class TestMatchesPython(_helper.TestMatchesPython):
    pass


class TestDoctorRow(_helper.TestDoctorRow):
    pass


class TestShared(_helper.TestShared):
    pass


if __name__ == "__main__":
    unittest.main()
