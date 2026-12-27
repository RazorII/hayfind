"""test_v_suggest.py: the folders hayfind says could be left out (hayfind/suggest.py), on the venv's Python. The checks are in
_suggest_checks.py."""
from __future__ import annotations

import os
import unittest

from _harness import require_temp_home

os.environ.setdefault("HAYFIND_FAKE_MODELS", "1")
require_temp_home("test_v_suggest")

from _suggest_checks import RuleChecks, SuggestChecks   # noqa: E402


class TestRules(RuleChecks, unittest.TestCase):
    pass


class TestSuggest(SuggestChecks, unittest.TestCase):
    pass


if __name__ == "__main__":
    unittest.main()
