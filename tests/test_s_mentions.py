"""test_s_mentions.py: the files a document mentions are listed with it, on
the system's Python.

    scripts/run-tests.sh test_s_mentions

The checks are in _mentions_checks.py; the other file of the pair runs them on the other interpreter.
"""
from __future__ import annotations

import unittest

from _harness import SRC as _SRC                  # noqa: E402,F401  (puts the package on sys.path)
from _mentions_checks import *                      # noqa: E402,F401,F403

del NamesBase, MentionsBase                               # noqa: F821

if __name__ == "__main__":
    unittest.main()
