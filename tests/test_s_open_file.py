"""test_s_open_file.py: a file guard.safe_open hands over is the one its rules said yes to, on
/usr/bin/python3, the interpreter the index job runs on.

    scripts/run-tests.sh test_s_open_file

The checks are in _open_file_checks.py; test_v_open_file runs them on the venv's Python.
"""
from __future__ import annotations

import unittest

from _harness import SRC as _SRC                  # noqa: E402,F401  (puts the package on sys.path)
import _open_file_checks as K                    # noqa: E402


class TestPutBack(K.PutBackChecks, unittest.TestCase):
    pass
