"""test_s_mcp_links.py: the open link and the place a plug-in's link hook gives a result in `hayfind mcp`, on
/usr/bin/python3, the interpreter the deployed copy runs on: what prints and when the plain-path sentence does, the
checks on a hook's answer, a hook that raises, hangs or is declared wrong, the hit a hook gets, the one plug-in
loader and its wait, the call log, and the deploy's copies it reads the plug-ins from.

    scripts/run-tests.sh test_s_mcp_links

The checks are in _mcp_link_checks.py; test_v_mcp_links runs them on the venv's Python, the one the installed
command runs on.
"""
from __future__ import annotations

import unittest

from _harness import SRC as _SRC            # noqa: E402,F401  (puts the package on sys.path)
import _mcp_link_checks as K                # noqa: E402


class TestMcpLinkPrint(K.PrintChecks, unittest.TestCase):
    pass


class TestMcpLinkCheck(K.CheckChecks, unittest.TestCase):
    pass


class TestMcpLinkContain(K.ContainChecks, unittest.TestCase):
    pass


class TestMcpLinkHit(K.HitChecks, unittest.TestCase):
    pass


class TestMcpLinkLog(K.LogChecks, unittest.TestCase):
    pass


class TestMcpLinkProcess(K.ProcessChecks, unittest.TestCase):
    pass


class TestMcpLinkDeployCopy(K.DeployCopyChecks, unittest.TestCase):
    pass


if __name__ == "__main__":
    unittest.main()
