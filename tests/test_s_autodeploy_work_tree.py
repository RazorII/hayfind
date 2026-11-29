"""test_s_autodeploy_work_tree.py: the command line redeploys before a command from a git work tree of hayfind,
from an installed wheel only after an upgrade, and never from the deployed copy,
on /usr/bin/python3.

    scripts/run-tests.sh test_s_autodeploy_work_tree

The checks are in _autodeploy_checks.py; test_v_autodeploy_work_tree runs them on the venv's Python.
"""
from __future__ import annotations

import unittest

import _autodeploy_checks as A


class TestWhereItRuns(A.WhereItRuns, unittest.TestCase):
    pass


class TestTheAutomaticDeploy(A.TheAutomaticDeploy, unittest.TestCase):
    pass


class TestEachLayout(A.EachLayout, unittest.TestCase):
    pass


class TestWithTheRealDeploy(A.WithTheRealDeploy, unittest.TestCase):
    pass


class TestAfterAnUpgrade(A.AfterAnUpgrade, unittest.TestCase):
    pass


if __name__ == "__main__":
    unittest.main()
