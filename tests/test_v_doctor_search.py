"""test_v_doctor_search.py: doctor's real search for a word from the index, on the venv's Python. The checks are in
_doctor_search_checks.py; every document in them is invented.
"""
from __future__ import annotations

import unittest

from _harness import SRC as _SRC            # noqa: E402,F401  (puts the package on sys.path)
import _doctor_search_checks as K           # noqa: E402


class TestAnswer(K.AnswerChecks, unittest.TestCase):
    pass


class TestIndex(K.IndexChecks, unittest.TestCase):
    pass


class TestWord(K.WordChecks, unittest.TestCase):
    pass


class TestOutput(K.OutputChecks, unittest.TestCase):
    pass


if __name__ == "__main__":
    unittest.main()
