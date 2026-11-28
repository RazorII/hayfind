"""test_s_config_depth.py: a profile nested too deeply is not_json on /usr/bin/python3, never a raw RecursionError.

The checks are in _config_depth.py; test_v_config_depth runs them on the venv's Python.
"""
from __future__ import annotations

import unittest

from _harness import SRC as _SRC          # noqa: E402,F401  (puts the package on sys.path)
from _config_depth import DepthChecks     # noqa: E402


class TestConfigDepth(DepthChecks, unittest.TestCase):
    pass


if __name__ == "__main__":
    unittest.main()
