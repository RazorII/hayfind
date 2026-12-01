"""test_v_name_and_output.py: how a name is spelled never decides what the guard and the walk let through, on the
venv's Python, the interpreter the server runs on: the guard's name rules and the store copies' folder match in any
spelling, and a skipped folder's name matches in either Unicode form.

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


if __name__ == "__main__":
    unittest.main()
