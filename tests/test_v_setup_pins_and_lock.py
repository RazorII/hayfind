"""test_v_setup_pins_and_lock.py: the venv's exact Python and constraints, and the GPU lock folder setup makes and
doctor checks, on the venv's Python.

A package installed with pip or uv runs `hayfind setup` and `hayfind doctor` on its own Python, so the tests of
test_s_setup_venv_pins and test_s_gpu_lock_dir run here too, their subprocesses on this interpreter. Each class is
a subclass of its stdlib twin, so its tests carry this module's name.

    scripts/run-tests.sh test_v_setup_pins_and_lock
"""
from __future__ import annotations

import unittest

from _harness import SRC as _SRC                  # noqa: E402,F401  (puts the package on sys.path)
import test_s_gpu_lock_dir as _lock               # noqa: E402
import test_s_setup_venv_pins as _pins            # noqa: E402


class TestTheVenvIsExact(_pins.TestTheVenvIsExact):
    pass


class TestABrokenConstraintsFileStopsSetup(_pins.TestABrokenConstraintsFileStopsSetup):
    pass


class TestPlanAndTheFunction(_pins.TestPlanAndTheFunction):
    pass


class TestAVenvThatIsThere(_pins.TestAVenvThatIsThere):
    pass


class TestSetupMakesTheLockFolder(_lock.TestSetupMakesTheLockFolder):
    pass


class TestSetupRefusesALockFolder(_lock.TestSetupRefusesALockFolder):
    pass


class TestDoctorChecksTheLockFolder(_lock.TestDoctorChecksTheLockFolder):
    pass


class TestTheLocksMessage(_lock.TestTheLocksMessage):
    pass


class TestOnePathForTheLock(_lock.TestOnePathForTheLock):
    pass


class TestASharedLockFolder(_lock.TestASharedLockFolder):
    pass


if __name__ == "__main__":
    unittest.main()
