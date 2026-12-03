"""test_v_kept_compares.py: every earlier compare the guard keeps beside its one name fold is held by a test, on the
venv's Python, the interpreter the server runs on: a folder the volume stores decomposed, a skip entry written
decomposed and a folder only an entry's earlier key matches are skipped; a path only the casefolded compare of the
path as written puts under a deny-list path spelled through the data volume is refused; a folder's lookup keeps its
last step to the casefolded compare.

    scripts/run-tests.sh test_v_kept_compares

The checks are in _kept_compare_checks.py; test_s_kept_compares runs them on the other interpreter,
test_v_kept_compare_sweeps sweeps the kept compares that never decide, and tests/kept_compares.py takes each kept
compare out in turn to show a test notices.
"""
from __future__ import annotations

import unittest

from _harness import SRC as _SRC                  # noqa: E402,F401  (puts the package on sys.path)
import _kept_compare_checks as K                  # noqa: E402


class TestSkipEarlierKey(K.SkipEarlierKeyChecks, unittest.TestCase):
    pass


class TestDenyListAsWritten(K.DenyListAsWrittenChecks, unittest.TestCase):
    pass


class TestLookupLastStep(K.LookupLastStepChecks, unittest.TestCase):
    pass


if __name__ == "__main__":
    unittest.main()
