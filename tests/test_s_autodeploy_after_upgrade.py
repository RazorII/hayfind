"""test_s_autodeploy_after_upgrade.py: from an installed wheel, the command line deploys only toward a newer
version, tries once an hour at most and never before mcp, on /usr/bin/python3.

    scripts/run-tests.sh test_s_autodeploy_after_upgrade

The checks are in _autodeploy_upgrade_checks.py; test_v_autodeploy_after_upgrade runs them on the venv's Python.
"""
from __future__ import annotations

import unittest

import _autodeploy_upgrade_checks as U


class TestOnlyTowardANewerVersion(U.OnlyTowardANewerVersion, unittest.TestCase):
    pass


class TestOneTryAnHour(U.OneTryAnHour, unittest.TestCase):
    pass


class TestTheMcpServerStartsAtOnce(U.TheMcpServerStartsAtOnce, unittest.TestCase):
    pass


class TestEndToEnd(U.EndToEnd, unittest.TestCase):
    pass


class TestWithTheRealDeploy(U.WithTheRealDeploy, unittest.TestCase):
    pass


if __name__ == "__main__":
    unittest.main()
