"""test_v_when.py: when hayfind works, in words, on the venv's Python. The checks are in _when_checks.py."""
from __future__ import annotations

import os
import unittest

from _harness import require_temp_home

os.environ.setdefault("HAYFIND_FAKE_MODELS", "1")
require_temp_home("test_v_when")

from _when_checks import WhenChecks   # noqa: E402


class TestWhen(WhenChecks, unittest.TestCase):
    pass


if __name__ == "__main__":
    unittest.main()
