"""test_v_autodeploy_work_tree.py: the command line redeploys before a command from a git work tree of hayfind,
from an installed wheel only after an upgrade, and never from the deployed copy,
on the venv's Python (the one a uv tool runs on).

    scripts/run-tests.sh test_v_autodeploy_work_tree

The checks are in _autodeploy_checks.py; test_s_autodeploy_work_tree runs them on /usr/bin/python3.
"""
from __future__ import annotations

import unittest

import _autodeploy_checks as A


class TestVenvWhereItRuns(A.WhereItRuns, unittest.TestCase):
    pass


class TestVenvTheAutomaticDeploy(A.TheAutomaticDeploy, unittest.TestCase):
    pass


class TestVenvEachLayout(A.EachLayout, unittest.TestCase):
    pass


class TestVenvWithTheRealDeploy(A.WithTheRealDeploy, unittest.TestCase):
    pass


class TestVenvAfterAnUpgrade(A.AfterAnUpgrade, unittest.TestCase):
    pass


if __name__ == "__main__":
    unittest.main()
