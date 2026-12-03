"""test_s_model_workdir.py: on /usr/bin/python3, every model loads in a fresh, empty working folder of its own in the
state folder, never in the folder the process started in, and the folder is gone afterwards.

    scripts/run-tests.sh test_s_model_workdir

The checks are in _model_workdir_checks.py; test_v_model_workdir runs them on the venv's Python.
The library and torch are stand-ins; no model loads.
"""
from __future__ import annotations

import unittest

from _harness import SRC as _SRC            # noqa: E402,F401  (puts the package on sys.path)
import _model_workdir_checks as F           # noqa: E402


class TestModelWorkdir(F.ModelWorkdirChecks, unittest.TestCase):
    pass


if __name__ == "__main__":
    unittest.main()
