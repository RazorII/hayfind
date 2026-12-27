"""test_s_profile_store.py: hayfind.profile_store, the profile's one writer, on /usr/bin/python3: writers at once,
a write cut off or refused by the disk at every step, the yes, the history and what an app may change.

    scripts/run-tests.sh test_s_profile_store

The checks are in _profile_store_checks.py; the other file of the pair runs them on the other interpreter.
"""
from __future__ import annotations

import unittest

from _harness import SRC as _SRC                  # noqa: E402,F401  (puts the package on sys.path)
from _profile_store_checks import *               # noqa: E402,F401,F403

if __name__ == "__main__":
    unittest.main()
