"""test_v_open_file.py: a file guard.safe_open hands over is the one its rules said yes to, on
the venv's Python, the interpreter the server runs on.

    scripts/run-tests.sh test_v_open_file

The checks are in _open_file_checks.py; test_s_open_file runs them on /usr/bin/python3.
"""
from __future__ import annotations

import unittest

from _harness import SRC as _SRC                  # noqa: E402,F401  (puts the package on sys.path)
import _open_file_checks as K                    # noqa: E402


class TestPutBack(K.PutBackChecks, unittest.TestCase):
    pass
