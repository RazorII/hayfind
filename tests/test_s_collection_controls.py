"""test_s_collection_controls.py: the profile's source switches, exclusions, roots, the files probe, the
index's zone and the refusal of an older index, on /usr/bin/python3.

The checks are in _collection_controls.py; test_v_collection_controls runs the same on the venv's Python.
Each child process runs on this file's interpreter.
"""
from __future__ import annotations

import unittest

from _harness import SRC as _SRC          # noqa: E402,F401  (puts the package on sys.path)
from _collection_controls import SwitchChecks, ExcludedChecks, CollectionChecks   # noqa: E402


class TestSwitches(SwitchChecks, unittest.TestCase):
    pass


class TestExcluded(ExcludedChecks, unittest.TestCase):
    pass


class TestCollection(CollectionChecks, unittest.TestCase):
    pass


if __name__ == "__main__":
    unittest.main()
