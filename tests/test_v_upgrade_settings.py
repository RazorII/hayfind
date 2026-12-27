"""test_v_upgrade_settings.py: what becomes of the profile when 0.1.6 is upgraded, taken back to and left again.

The steps about the profile of _upgrade_harness.STEPS; test_v_upgrade_and_back has the others, and says how to run both.
"""
from __future__ import annotations

import unittest

from _harness import require_temp_home   # noqa: E402

require_temp_home("test_v_upgrade_settings")

import _upgrade_harness as H   # noqa: E402

TestUpgradeSettings = H.test_case(H.SETTINGS, "TestUpgradeSettings", __name__)


if __name__ == "__main__":
    unittest.main()
