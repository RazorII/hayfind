"""test_v_doctor_share_routes.py: every route by which a name, a file or a folder of the owner's reached `hayfind
doctor --share`, on the venv's Python.

A package installed with pip or uv runs `hayfind doctor` on its own Python: test_s_doctor_share_routes's tests run
here too, their subprocesses on the interpreter running them. Each class is a subclass of its stdlib twin, so its
tests carry this module's name.

    scripts/run-tests.sh test_v_doctor_share_routes
"""
from __future__ import annotations

import unittest

from _harness import SRC as _SRC              # noqa: E402,F401  (puts the package on sys.path)
import test_s_doctor_share_routes as _routes  # noqa: E402


class TestPluginsThatCantImport(_routes.TestPluginsThatCantImport):
    pass


class TestProbeTexts(_routes.TestProbeTexts):
    pass


class TestAnUnusableProfile(_routes.TestAnUnusableProfile):
    pass


class TestBothAuditsAtOnce(_routes.TestBothAuditsAtOnce):
    pass


class TestOsErrorNames(_routes.TestOsErrorNames):
    pass


class TestGpuLockRow(_routes.TestGpuLockRow):
    pass


class TestPathsDoctorKnows(_routes.TestPathsDoctorKnows):
    pass


class TestPunctuationAndSpaces(_routes.TestPunctuationAndSpaces):
    pass


class TestHosts(_routes.TestHosts):
    pass


class TestRows(_routes.TestRows):
    pass


class TestLiteralTime(_routes.TestLiteralTime):
    pass


class TestOsErrorNamesHere(_routes.TestOsErrorNamesHere):
    pass


class TestDoctorsOwnBrackets(_routes.TestDoctorsOwnBrackets):
    pass


if __name__ == "__main__":
    unittest.main()
