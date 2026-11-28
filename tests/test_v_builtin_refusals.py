"""test_v_builtin_refusals.py: discover(builtin_errors=...) on the venv's Python: by default a built-in reader
that fails raises; with "refuse" it is refused and the rest load.

The checks are in _builtin_refusals.py; test_s_builtin_refusals runs them on /usr/bin/python3, with the
process's registry, status and collect on top.
"""
from __future__ import annotations

import unittest

from _harness import SRC as _SRC          # noqa: E402,F401  (puts the package on sys.path)
from _builtin_refusals import BuiltinRefusalChecks   # noqa: E402


class TestBuiltinRefusals(BuiltinRefusalChecks, unittest.TestCase):
    pass


if __name__ == "__main__":
    unittest.main()
