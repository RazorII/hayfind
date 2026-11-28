"""test_v_cli_golden.py: test_s_cli_golden's checks on the venv's Python (the golden keeps a help-text set per
Python version, so both interpreters the package runs on are compared).

    scripts/run-tests.sh test_v_cli_golden
"""
from __future__ import annotations

import sys
import unittest

from test_s_cli_golden import GoldenChecks  # noqa: E402  (sets up the temp state folder test_s_cli_golden needs)


class TestCliGoldenVenv(GoldenChecks, unittest.TestCase):
    def test_this_is_a_newer_python(self):
        self.assertGreaterEqual(sys.version_info[:2], (3, 10))


if __name__ == "__main__":
    unittest.main()
