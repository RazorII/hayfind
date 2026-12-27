"""test_s_error_text.py: no error in a log or an answer repeats a value of the index or of a query (stdlib Python). The
checks are in _error_text_checks.py; every text in them is invented.
"""
from __future__ import annotations

import unittest

from _harness import SRC as _SRC            # noqa: E402,F401  (puts the package on sys.path)
import _error_text_checks as K              # noqa: E402


class TestErrorText(K.ErrorTextChecks, unittest.TestCase):
    pass


class TestLogs(K.LogChecks, unittest.TestCase):
    pass


class TestAnswer(K.AnswerChecks, unittest.TestCase):
    pass


if __name__ == "__main__":
    unittest.main()
