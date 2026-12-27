"""test_v_newcommands.py: the command lines that are new in 0.1.7, on the venv's Python (_newcommands_checks.py says
what each class holds).

    scripts/run-tests.sh test_v_newcommands
"""
from __future__ import annotations

import unittest

import _newcommands_checks as K


class TestLines(K.Lines, unittest.TestCase):
    pass


class TestPaths(K.Paths, unittest.TestCase):
    pass


class TestUnfinished(K.Unfinished, unittest.TestCase):
    pass


class TestFinished(K.Finished, unittest.TestCase):
    pass


class TestOldLines(K.OldLines, unittest.TestCase):
    pass


if __name__ == "__main__":
    unittest.main()
