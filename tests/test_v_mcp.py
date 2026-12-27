"""test_v_mcp.py: `hayfind mcp` and `hayfind mcp connect` on the venv's Python (the
newer one): the protocol, the three read-only tools and that nothing else is reachable, the id cleaning, hayfind's errors as
tool errors, no server ever started, progress and the call's budget, a call log without text, and the settings
`connect` prints for each app.

    scripts/run-tests.sh test_v_mcp

The checks are in _mcp_checks.py; test_s_mcp runs them on /usr/bin/python3.
"""
from __future__ import annotations

import unittest

from _harness import SRC as _SRC            # noqa: E402,F401  (puts the package on sys.path)
import _mcp_checks as M                     # noqa: E402


class TestVenvMcpProtocol(M.ProtocolChecks, unittest.TestCase):
    pass


class TestVenvMcpTools(M.ToolListChecks, unittest.TestCase):
    pass


class TestVenvMcpSearch(M.SearchChecks, unittest.TestCase):
    pass


class TestVenvMcpRead(M.ReadChecks, unittest.TestCase):
    pass


class TestVenvMcpNoSpawn(M.NoSpawnChecks, unittest.TestCase):
    pass


class TestVenvMcpTiming(M.TimingChecks, unittest.TestCase):
    pass


class TestVenvMcpSlot(M.SlotChecks, unittest.TestCase):
    pass


class TestVenvMcpCallLog(M.CallLogChecks, unittest.TestCase):
    pass


class TestVenvMcpServer(M.ServerChecks, unittest.TestCase):
    pass


class TestVenvMcpConnect(M.ConnectChecks, unittest.TestCase):
    pass


if __name__ == "__main__":
    unittest.main()
