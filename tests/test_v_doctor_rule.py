"""test_v_doctor_rule.py: doctor warns whenever collect would alert, by collect's own rule, on the venv's Python.

A package installed with pip or uv runs `hayfind doctor` and `hayfind collect` on its own Python, and the writer
that holds the index open runs on it too, so its SQLite is the one doctor reads with: test_s_doctor_rule's tests run
here too, their subprocesses on the interpreter running them. Each class is a subclass of its stdlib twin, so its
tests carry this module's name.

    scripts/run-tests.sh test_v_doctor_rule
"""
from __future__ import annotations

import unittest

from _harness import SRC as _SRC             # noqa: E402,F401  (puts the package on sys.path)
import test_s_doctor_rule as _rule   # noqa: E402


class TestRootsLeftOut(_rule.TestRootsLeftOut):
    pass


class TestRawCopy(_rule.TestRawCopy):
    pass


class TestWalRead(_rule.TestWalRead):
    pass


if __name__ == "__main__":
    unittest.main()
