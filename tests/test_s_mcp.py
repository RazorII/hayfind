"""test_s_mcp.py: `hayfind mcp` and `hayfind mcp connect` on /usr/bin/python3, the interpreter the deployed copy runs
on: the protocol, the three read-only tools and that nothing else is reachable, the id cleaning, hayfind's errors as
tool errors, no server ever started, progress and the call's budget, a call log without text, and the settings
`connect` prints for each app.

    scripts/run-tests.sh test_s_mcp

The checks are in _mcp_checks.py; test_v_mcp runs them on the venv's Python, the one the installed command runs on.
"""
from __future__ import annotations

import unittest

from _harness import SRC as _SRC            # noqa: E402,F401  (puts the package on sys.path)
import _mcp_checks as M                     # noqa: E402


class TestMcpProtocol(M.ProtocolChecks, unittest.TestCase):
    pass


class TestMcpTools(M.ToolListChecks, unittest.TestCase):
    pass


class TestMcpSearch(M.SearchChecks, unittest.TestCase):
    pass


class TestMcpRead(M.ReadChecks, unittest.TestCase):
    pass


class TestMcpNoSpawn(M.NoSpawnChecks, unittest.TestCase):
    pass


class TestMcpTiming(M.TimingChecks, unittest.TestCase):
    pass


class TestMcpSlot(M.SlotChecks, unittest.TestCase):
    pass


class TestMcpCallLog(M.CallLogChecks, unittest.TestCase):
    pass


class TestMcpServer(M.ServerChecks, unittest.TestCase):
    pass


class TestMcpConnect(M.ConnectChecks, unittest.TestCase):
    pass


if __name__ == "__main__":
    unittest.main()
