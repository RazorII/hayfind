"""test_v_kept_compare_list.py: tests/kept_compares.py's check of its list against the code, on the venv's
Python, the interpreter the server runs on: a line naming an earlier key that repeats a line the list already
names, a place's or an accounted one, is refused as unlisted.

    scripts/run-tests.sh test_v_kept_compare_list

The checks are in _kept_compare_checks.py; test_s_kept_compare_list runs them on the other interpreter.
"""
from __future__ import annotations

import unittest

from _harness import SRC as _SRC                  # noqa: E402,F401  (puts the package on sys.path)
import _kept_compare_checks as K          # noqa: E402


class TestKeptCompareList(K.ListCheckChecks, unittest.TestCase):
    pass


if __name__ == "__main__":
    unittest.main()
