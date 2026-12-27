"""test_s_dead_drive.py: a drive that stopped answering, on the system's Python.

    scripts/run-tests.sh test_s_dead_drive

The checks are in _dead_drive_checks.py; the other file of the pair runs them on the other interpreter.
"""
from __future__ import annotations

import unittest

from _harness import SRC as _SRC                  # noqa: E402,F401  (puts the package on sys.path)
from _dead_drive_checks import *                  # noqa: E402,F401,F403

del Drive                                          # noqa: F821

if __name__ == "__main__":
    unittest.main()
