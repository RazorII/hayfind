"""test_s_link_limits.py: a symlinked file is read only where the walk would read its target, on
/usr/bin/python3, the interpreter the index job runs on: a target deeper than the walk goes, in an evicted folder
or on another volume than its root is skipped as the walk skips it, and rederive agrees.

    scripts/run-tests.sh test_s_link_limits

The checks are in _link_limits_checks.py; test_v_link_limits runs them on the venv's Python.
"""
from __future__ import annotations

import unittest

from _harness import SRC as _SRC                  # noqa: E402,F401  (puts the package on sys.path)
import _link_limits_checks as K                   # noqa: E402


class TestLinkDepth(K.LinkDepthChecks, unittest.TestCase):
    pass


class TestLinkEvicted(K.LinkEvictedChecks, unittest.TestCase):
    pass


class TestLinkVolume(K.LinkVolumeChecks, unittest.TestCase):
    pass


class TestLinkOrder(K.LinkOrderChecks, unittest.TestCase):
    pass


class TestRederiveLimits(K.RederiveLimitsChecks, unittest.TestCase):
    pass


if __name__ == "__main__":
    unittest.main()
