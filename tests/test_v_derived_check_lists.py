"""test_v_derived_check_lists.py: `derived check` with the deny-lists broken, on the venv's Python.

A package installed with pip or uv runs every module on its own Python, so test_s_derived_check_lists's tests run
here too, their subprocesses on the interpreter running them. The class is a subclass of its stdlib twin, so its
tests carry this module's name.

    scripts/run-tests.sh test_v_derived_check_lists
"""
from __future__ import annotations

import unittest

from _harness import SRC as _SRC             # noqa: E402,F401  (puts the package on sys.path)
import test_s_derived_check_lists as _check   # noqa: E402


class TestCheckUnderBrokenLists(_check.TestCheckUnderBrokenLists):
    pass


if __name__ == "__main__":
    unittest.main()
