"""test_v_alert_subjects.py: an alert's subject names the product once, in every backend, on the venv's Python.

A package installed with pip or uv runs `hayfind collect` and its alerts on its own Python, so
test_s_alert_subjects's tests run here too, their subprocesses on the interpreter running them. Each class is a
subclass of its stdlib twin, so its tests carry this module's name.

    scripts/run-tests.sh test_v_alert_subjects
"""
from __future__ import annotations

import unittest

from _harness import SRC as _SRC             # noqa: E402,F401  (puts the package on sys.path)
import test_s_alert_subjects as _subjects   # noqa: E402


class TestEveryCaller(_subjects.TestEveryCaller):
    pass


class TestEveryBackend(_subjects.TestEveryBackend):
    pass


if __name__ == "__main__":
    unittest.main()
