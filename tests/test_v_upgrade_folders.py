"""test_v_upgrade_folders.py: going back to 0.1.6 as docs/upgrading.md says it, with folders of every kind, and forward.

The steps about the folders of _upgrade_harness.STEPS; test_v_upgrade_and_back says how to run them.
"""
from __future__ import annotations

import unittest

from _harness import require_temp_home   # noqa: E402

require_temp_home("test_v_upgrade_folders")

import _upgrade_harness as H   # noqa: E402

TestUpgradeFolders = H.test_case(H.FOLDERS, "TestUpgradeFolders", __name__)


if __name__ == "__main__":
    unittest.main()
