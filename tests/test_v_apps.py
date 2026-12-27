"""test_v_apps.py: apps switched on and off, and one folder indexed now, on the
venv.

    scripts/run-tests.sh test_v_apps

The checks are in _apps_checks.py; the other file of the pair runs them on the other interpreter.
"""
from __future__ import annotations

import unittest

from _harness import SRC as _SRC                  # noqa: E402,F401  (puts the package on sys.path)
from _apps_checks import *                     # noqa: E402,F401,F403

del Base                                          # noqa: F821

if __name__ == "__main__":
    unittest.main()
