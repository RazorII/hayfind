"""test_v_doctor_share.py: `hayfind doctor --share` and doctor's row of the scanner's version, on the venv's Python.

A package installed with pip or uv runs `hayfind doctor` on its own Python: test_s_doctor_share's tests run here
too, their subprocesses on the interpreter running them. Each class is a subclass of its stdlib twin, so its tests
carry this module's name.

    scripts/run-tests.sh test_v_doctor_share
"""
from __future__ import annotations

import unittest

from _harness import SRC as _SRC             # noqa: E402,F401  (puts the package on sys.path)
import test_s_doctor_share as _share   # noqa: E402


class TestShare(_share.TestShare):
    pass


class TestShareEdges(_share.TestShareEdges):
    pass


class TestShareGonePaths(_share.TestShareGonePaths):
    pass


class TestSharerRules(_share.TestSharerRules):
    pass


class TestGitleaksVersion(_share.TestGitleaksVersion):
    pass


class TestBetterleaks(_share.TestBetterleaks):
    pass


if __name__ == "__main__":
    unittest.main()
