"""test_v_output_escapes.py: what the command line prints to a terminal never carries a character that turns the text
around or breaks it where it can't be seen, on the venv's Python, the interpreter the server
runs on: text output escapes the direction overrides and
isolates, the line and paragraph separators and a byte-order mark, leaves the zero-width characters and direction
marks as they are, and so do format_results, collect's refusals and other lines, the pages lines, the derived
lines and a failed automatic deploy's line.

    scripts/run-tests.sh test_v_output_escapes

The checks are in _output_escape_checks.py; test_s_output_escapes runs them on /usr/bin/python3.
"""
from __future__ import annotations

import unittest

from _harness import SRC as _SRC                  # noqa: E402,F401  (puts the package on sys.path)
import _output_escape_checks as K                 # noqa: E402


class TestTermText(K.TermTextChecks, unittest.TestCase):
    pass


class TestCommandText(K.CommandTextChecks, unittest.TestCase):
    pass


class TestFormatResults(K.FormatResultsChecks, unittest.TestCase):
    pass


class TestCollectLine(K.CollectLineChecks, unittest.TestCase):
    pass


class TestPagesLine(K.PagesLineChecks, unittest.TestCase):
    pass


class TestDerivedLine(K.DerivedLineChecks, unittest.TestCase):
    pass


class TestDeployLine(K.DeployLineChecks, unittest.TestCase):
    pass


if __name__ == "__main__":
    unittest.main()
