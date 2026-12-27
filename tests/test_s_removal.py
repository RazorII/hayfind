"""test_s_removal.py: what the person takes out of hayfind leaves every search and every file of the state folder, on the
system's Python.

    scripts/run-tests.sh test_s_removal

The checks are in _removal_checks.py; the other file of the pair runs them on the other interpreter.
"""
from __future__ import annotations

import unittest

from _harness import SRC as _SRC                  # noqa: E402,F401  (puts the package on sys.path)
from _removal_checks import *                     # noqa: E402,F401,F403

del Base                                          # noqa: F821

if __name__ == "__main__":
    unittest.main()
