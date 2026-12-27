"""test_s_removal_more.py: the edges of taking things out of hayfind, on the system's Python.

    scripts/run-tests.sh test_s_removal_more

The checks are in _removal_more_checks.py; the other file of the pair runs them on the other interpreter.
"""
from __future__ import annotations

import unittest

from _harness import SRC as _SRC                  # noqa: E402,F401  (puts the package on sys.path)
from _removal_more_checks import *                # noqa: E402,F401,F403

del Base, More                                     # noqa: F821

if __name__ == "__main__":
    unittest.main()
