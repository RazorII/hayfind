"""test_s_question.py: the question in the app (hayfind/setup_question.py), on /usr/bin/python3. The checks are in
_question_checks.py."""
from __future__ import annotations

import os
import unittest

from _harness import require_temp_home

os.environ.setdefault("HAYFIND_FAKE_MODELS", "1")
require_temp_home("test_s_question")

from _question_checks import QuestionChecks   # noqa: E402


class TestQuestion(QuestionChecks, unittest.TestCase):
    pass


if __name__ == "__main__":
    unittest.main()
