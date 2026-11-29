"""test_s_autodeploy_work_tree.py: the command line redeploys only from a git work tree of hayfind, never from an
installed wheel or the deployed copy, on /usr/bin/python3.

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


if __name__ == "__main__":
    unittest.main()
