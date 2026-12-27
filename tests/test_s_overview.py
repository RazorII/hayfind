"""test_s_overview.py: the settings page, `config why` and status's share of them, on /usr/bin/python3. The checks are in
_overview_checks.py."""
from __future__ import annotations

import os
import unittest

from _harness import require_temp_home

os.environ.setdefault("HAYFIND_FAKE_MODELS", "1")
require_temp_home("test_s_overview")

from _overview_checks import CommandChecks, RenderChecks   # noqa: E402


class TestRender(RenderChecks, unittest.TestCase):
    pass


class TestCommands(CommandChecks, unittest.TestCase):
    pass


if __name__ == "__main__":
    unittest.main()
