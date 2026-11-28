"""test_v_setup.py: setup, doctor, the client's launchd check and the selftest's profile on the venv's Python.

A package installed with pip or uv runs `hayfind setup` and `hayfind doctor` on its own Python, not the system's,
so the same tests run here: those of test_s_setup, test_s_doctor, test_s_client_home and test_s_selftest_profile,
whose subprocesses run on the interpreter running them. Each class is a subclass of its stdlib twin, so its
tests carry this module's name.

    scripts/run-tests.sh test_v_setup
"""
from __future__ import annotations

import unittest

from _harness import SRC as _SRC          # noqa: E402,F401  (puts the package on sys.path)
import test_s_client_home as _client      # noqa: E402
import test_s_doctor as _doctor           # noqa: E402
import test_s_selftest_profile as _selftest   # noqa: E402
import test_s_setup as _setup             # noqa: E402


class TestStateFolder(_setup.TestStateFolder):
    pass


class TestProfile(_setup.TestProfile):
    pass


class TestTier(_setup.TestTier):
    pass


class TestRendered(_setup.TestRendered):
    pass


class TestLoading(_setup.TestLoading):
    pass


class TestDeployStep(_setup.TestDeployStep):
    pass


class TestDoctor(_doctor.TestDoctor):
    pass


class TestServesThisHome(_client.TestServesThisHome):
    pass


class TestSelftestProfile(_selftest.TestSelftestProfile):
    pass


if __name__ == "__main__":
    unittest.main()
