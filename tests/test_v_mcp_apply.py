"""test_v_mcp_apply.py: `hayfind mcp connect osaurus --apply` against a stand-in for Osaurus, on the venv's Python.

    scripts/run-tests.sh test_v_mcp_apply

The checks are in _mcp_apply_checks.py.
"""
from __future__ import annotations

import unittest

from _harness import SRC as _SRC            # noqa: E402,F401  (puts the package on sys.path)
import _mcp_apply_checks as K               # noqa: E402


class TestVenvApply(K.ApplyChecks, unittest.TestCase):
    pass


class TestVenvProvider(K.ProviderChecks, unittest.TestCase):
    pass


class TestVenvOwnModel(K.OwnModelChecks, unittest.TestCase):
    pass


class TestVenvFailures(K.FailureChecks, unittest.TestCase):
    pass


class TestVenvQuestion(K.QuestionChecks, unittest.TestCase):
    pass


if __name__ == "__main__":
    unittest.main()
