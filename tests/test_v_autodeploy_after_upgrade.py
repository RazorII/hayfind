"""test_v_autodeploy_after_upgrade.py: from an installed wheel, the command line deploys only toward a newer
version, tries once an hour at most and never before mcp, on the venv's Python (the one a uv tool runs on).

    scripts/run-tests.sh test_v_autodeploy_after_upgrade

The checks are in _autodeploy_upgrade_checks.py; test_s_autodeploy_after_upgrade runs them on /usr/bin/python3.
"""
from __future__ import annotations

import unittest

import _autodeploy_upgrade_checks as U


class TestVenvOnlyTowardANewerVersion(U.OnlyTowardANewerVersion, unittest.TestCase):
    pass


class TestVenvOneTryAnHour(U.OneTryAnHour, unittest.TestCase):
    pass


class TestVenvTheMcpServerStartsAtOnce(U.TheMcpServerStartsAtOnce, unittest.TestCase):
    pass


class TestVenvEndToEnd(U.EndToEnd, unittest.TestCase):
    pass


class TestVenvWithTheRealDeploy(U.WithTheRealDeploy, unittest.TestCase):
    pass


if __name__ == "__main__":
    unittest.main()
