"""test_v_launchd_reload.py: test_s_launchd_reload's tests on the venv's Python.

A package installed with pip or uv runs `hayfind setup` and `hayfind doctor` on its own Python, so the reload's
wait, its retry, the direct server's rule (its command line's too) and doctor's job rows are checked here too.
Each class is a subclass of its stdlib twin, so its tests carry this module's name.

    scripts/run-tests.sh test_v_launchd_reload
"""
from __future__ import annotations

import unittest

from _harness import SRC as _SRC          # noqa: E402,F401  (puts the package on sys.path)
import test_s_launchd_reload as _reload   # noqa: E402


class TestTheReload(_reload.TestTheReload):
    pass


class TestNoAddedWait(_reload.TestNoAddedWait):
    pass


class TestTheDirectServer(_reload.TestTheDirectServer):
    pass


class TestADirectServerStillStarting(_reload.TestADirectServerStillStarting):
    pass


class TestTheCommandLineRule(_reload.TestTheCommandLineRule):
    pass


class TestDoctorJobRows(_reload.TestDoctorJobRows):
    pass


if __name__ == "__main__":
    unittest.main()
