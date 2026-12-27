"""test_s_locations.py: hayfind.locations, the rules that say which files are read and which places are left out, on
/usr/bin/python3: the table of the rules, older profiles against what 0.1.6 read, random rows against a plain second telling,
the move to rows and the way back, spellings, links, ids and profiles that are refused.

    scripts/run-tests.sh test_s_locations

The checks are in _locations_checks.py; test_v_locations runs them on the other interpreter.
"""
from __future__ import annotations

import unittest

from _harness import SRC as _SRC                  # noqa: E402,F401  (puts the package on sys.path)
import _locations_checks as K             # noqa: E402


class TestLocations(K.LocationsChecks, unittest.TestCase):
    pass


if __name__ == "__main__":
    unittest.main()
