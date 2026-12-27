"""test_s_never_read.py: what hayfind never reads for its name alone, and folders of another volume, on the
system's Python.

    scripts/run-tests.sh test_s_never_read

The checks are in _never_read_checks.py; the other file of the pair runs them on the other interpreter.
"""
from __future__ import annotations

import unittest

from _harness import SRC as _SRC                  # noqa: E402,F401  (puts the package on sys.path)
from _never_read_checks import *                  # noqa: E402,F401,F403

del NamesBase                                     # noqa: F821

if __name__ == "__main__":
    unittest.main()
