"""test_v_doctor_locations.py: `doctor --share` names no folder and no pattern of the folder list, on
the venv's Python. The checks are in _doctor_locations_checks.py; every name in them is invented.
"""
from __future__ import annotations

import unittest

from _harness import SRC as _SRC            # noqa: E402,F401  (puts the package on sys.path)
import _doctor_locations_checks as K        # noqa: E402


class TestShare(K.ShareChecks, unittest.TestCase):
    pass


if __name__ == "__main__":
    unittest.main()
