"""test_v_name_and_output.py: how a name is spelled never decides what the guard and the walk let through, and what the
command line prints never carries a terminal control character, on the venv's Python, the interpreter the server
runs on: the guard's name rules and the store copies' folder match in any spelling, a user's folder named like a
store in another letter case is read, a skipped folder's name matches in either Unicode form, an engine error of
pages prints no control character, and --json writes DEL and the C1 controls as escapes.

    scripts/run-tests.sh test_v_name_and_output

The checks are in _name_and_output_checks.py; test_s_name_and_output runs them on /usr/bin/python3.
"""
from __future__ import annotations

import unittest

from _harness import SRC as _SRC                  # noqa: E402,F401  (puts the package on sys.path)
import _name_and_output_checks as K               # noqa: E402


class TestNameRuleSpelling(K.NameRuleSpellingChecks, unittest.TestCase):
    pass


class TestFolderNameForm(K.FolderNameFormChecks, unittest.TestCase):
    pass


class TestHeldName(K.HeldNameChecks, unittest.TestCase):
    pass


class TestEngineErrorText(K.EngineErrorTextChecks, unittest.TestCase):
    pass


class TestJsonOutput(K.JsonOutputChecks, unittest.TestCase):
    pass


if __name__ == "__main__":
    unittest.main()
