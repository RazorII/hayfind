"""test_v_fetch_runner_env.py: everything page fetching starts runs without its interpreter's user site-packages, with
hayfind on the venv's Python.

A package installed with pip or uv fetches pages on its own Python: test_s_fetch_runner_env's tests run here too
(the processes RUNNER starts stay on /usr/bin/python3, the stand-in for a Python outside a venv). Each class is a
subclass of its stdlib twin, so its tests carry this module's name.

    scripts/run-tests.sh test_v_fetch_runner_env
"""
from __future__ import annotations

import unittest

from _harness import SRC as _SRC              # noqa: E402,F401  (puts the package on sys.path)
import test_s_fetch_runner_env as _env        # noqa: E402


class TestUserSiteOff(_env.TestUserSiteOff):
    pass


class TestTheCleanEnvironment(_env.TestTheCleanEnvironment):
    pass


if __name__ == "__main__":
    unittest.main()
