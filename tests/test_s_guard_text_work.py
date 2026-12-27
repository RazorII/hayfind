"""test_s_guard_text_work.py: the guard's short ways of comparing a path give the long ways' answers, on
/usr/bin/python3, the interpreter the index job runs on.

    scripts/run-tests.sh test_s_guard_text_work

The checks are in _guard_text_work_checks.py; test_v_guard_text_work runs them on the venv's Python.
"""
from __future__ import annotations

import unittest

from _harness import SRC as _SRC                  # noqa: E402,F401  (puts the package on sys.path)
import _guard_text_work_checks as K               # noqa: E402


class TestRealPath(K.RealPathChecks, unittest.TestCase):
    pass


class TestDenyList(K.DenyListChecks, unittest.TestCase):
    pass


class TestClear(K.ClearChecks, unittest.TestCase):
    pass


class TestNormalForm(K.NormalFormChecks, unittest.TestCase):
    pass
