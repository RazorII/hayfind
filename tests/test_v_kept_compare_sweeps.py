"""test_v_kept_compare_sweeps.py: the three earlier compares the guard keeps beside its one name fold that never
decide, swept on the venv's Python, the interpreter the server runs on for a name where one would: a name part whose
casefold is ASCII has that casefold as its fold; an earlier skip key that is ASCII is its entry's fold; and a name's
lower case and its fold agree.

    scripts/run-tests.sh test_v_kept_compare_sweeps

The checks are in _kept_compare_checks.py; test_s_kept_compare_sweeps runs them on the other interpreter, and
tests/kept_compares.py names these sweeps for the places whose removal no test can notice.
"""
from __future__ import annotations

import unittest

from _harness import SRC as _SRC                  # noqa: E402,F401  (puts the package on sys.path)
import _kept_compare_checks as K          # noqa: E402


class TestNeverDecides(K.NeverDecidesChecks, unittest.TestCase):
    pass


if __name__ == "__main__":
    unittest.main()
