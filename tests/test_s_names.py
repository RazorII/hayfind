"""test_s_names.py: files hayfind can't read, and files only in iCloud, are found by their name, on
the system's Python.

    scripts/run-tests.sh test_s_names

The checks are in _names_checks.py; the other file of the pair runs them on the other interpreter.
"""
from __future__ import annotations

import unittest

from _harness import SRC as _SRC                  # noqa: E402,F401  (puts the package on sys.path)
from _names_checks import *                      # noqa: E402,F401,F403

del Base, NamesBase                               # noqa: F821

if __name__ == "__main__":
    unittest.main()
