"""test_v_facts.py: what an app connected to the setup server is told (hayfind/facts.py), on the venv's Python. The checks
are in _facts_checks.py."""
from __future__ import annotations

import os
import unittest

from _harness import require_temp_home

os.environ.setdefault("HAYFIND_FAKE_MODELS", "1")
require_temp_home("test_v_facts")

from _facts_checks import LeakChecks, RenderChecks   # noqa: E402


class TestRender(RenderChecks, unittest.TestCase):
    pass


class TestLeaks(LeakChecks, unittest.TestCase):
    pass


if __name__ == "__main__":
    unittest.main()
