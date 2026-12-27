"""test_s_mcp_connect.py: what `hayfind mcp connect claude-desktop` gives for the setup server and as an extension
file, on /usr/bin/python3.

    scripts/run-tests.sh test_s_mcp_connect

The checks are in _mcp_connect_checks.py.
"""
from __future__ import annotations

import unittest

from _harness import SRC as _SRC            # noqa: E402,F401  (puts the package on sys.path)
import _mcp_connect_checks as K             # noqa: E402


class TestSetupBlock(K.SetupBlockChecks, unittest.TestCase):
    pass


class TestExtension(K.ExtensionChecks, unittest.TestCase):
    pass


class TestHelp(K.HelpChecks, unittest.TestCase):
    pass


if __name__ == "__main__":
    unittest.main()
