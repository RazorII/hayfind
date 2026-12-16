"""test_s_mcp_handover.py: `hayfind mcp` running a new install of hayfind in its own place after an upgrade, on
/usr/bin/python3, the interpreter the deployed copy runs on: the same process and pipes, nothing lost or answered
twice around the switch, a call in flight answered first, an install that keeps changing or doesn't start left
alone, the gap between two switches, the in-use marker, what the new version takes over (the protocol, the tool
list), the check's own rules, and no import during calls.

    scripts/run-tests.sh test_s_mcp_handover

The checks are in _mcp_handover_checks.py; test_v_mcp_handover runs them on the venv's Python, the one the installed
command runs on.
"""
from __future__ import annotations

import unittest

from _harness import SRC as _SRC            # noqa: E402,F401  (puts the package on sys.path)
import _mcp_handover_checks as H            # noqa: E402


class TestMcpHandoverSwitch(H.SwitchChecks, unittest.TestCase):
    pass


class TestMcpHandoverInProcess(H.InProcessChecks, unittest.TestCase):
    pass


class TestMcpHandoverRules(H.CheckRuleChecks, unittest.TestCase):
    pass


class TestMcpHandoverImports(H.ImportChecks, unittest.TestCase):
    pass


if __name__ == "__main__":
    unittest.main()
