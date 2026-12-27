"""test_v_switched_off.py: an app that's switched off is hidden from every search, show, mark, read and page fetch, on
the venv's Python. The checks are in _switched_off_checks.py; every document in them is invented.
"""
from __future__ import annotations

import unittest

from _harness import SRC as _SRC            # noqa: E402,F401  (puts the package on sys.path)
import _switched_off_checks as K            # noqa: E402


class TestSearch(K.SearchChecks, unittest.TestCase):
    pass


class TestShowAndMark(K.ShowAndMarkChecks, unittest.TestCase):
    pass


class TestMcp(K.McpChecks, unittest.TestCase):
    pass


class TestPageQueue(K.PageQueueChecks, unittest.TestCase):
    pass


class TestCount(K.CountChecks, unittest.TestCase):
    pass


class TestMeaning(K.MeaningChecks, unittest.TestCase):
    pass


if __name__ == "__main__":
    unittest.main()
