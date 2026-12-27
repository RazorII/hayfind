"""test_s_found_names.py: files found by their name in a search's answer, on the system's
Python.

    scripts/run-tests.sh test_s_found_names

The checks are in _found_names_checks.py; the other file of the pair runs them on the other interpreter.
"""
from __future__ import annotations

import unittest

from _harness import SRC as _SRC                  # noqa: E402,F401  (puts the package on sys.path)
from _found_names_checks import *                # noqa: E402,F401,F403

del NamesBase, FoundBase                         # noqa: F821

if __name__ == "__main__":
    unittest.main()
