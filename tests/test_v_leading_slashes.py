"""test_v_leading_slashes.py: a path with two or more leading slashes, in the profile and in a request, on
the venv's Python. The checks are in _leading_slash_checks.py."""
from __future__ import annotations

import unittest

from _harness import SRC as _SRC          # noqa: E402,F401  (puts the package on sys.path)
from _leading_slash_checks import FunctionChecks, ProfileChecks, RequestChecks   # noqa: E402


class TestTheProfile(ProfileChecks, unittest.TestCase):
    pass


class TestRequests(RequestChecks, unittest.TestCase):
    pass


class TestFunctions(FunctionChecks, unittest.TestCase):
    pass


if __name__ == "__main__":
    unittest.main()
