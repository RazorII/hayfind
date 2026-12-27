"""test_s_mcp_apply.py: `hayfind mcp connect osaurus --apply` against a stand-in for Osaurus, on /usr/bin/python3.

    scripts/run-tests.sh test_s_mcp_apply

The checks are in _mcp_apply_checks.py.
"""
from __future__ import annotations

import unittest

from _harness import SRC as _SRC            # noqa: E402,F401  (puts the package on sys.path)
import _mcp_apply_checks as K               # noqa: E402


class TestApply(K.ApplyChecks, unittest.TestCase):
    pass


class TestProvider(K.ProviderChecks, unittest.TestCase):
    pass


class TestOwnModel(K.OwnModelChecks, unittest.TestCase):
    pass


class TestFailures(K.FailureChecks, unittest.TestCase):
    pass


class TestQuestion(K.QuestionChecks, unittest.TestCase):
    pass


if __name__ == "__main__":
    unittest.main()
