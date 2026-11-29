"""test_v_doctor_share_clean.py: what `hayfind doctor --share` must never let through, on the venv's Python.

A package installed with pip or uv runs `hayfind doctor` on its own Python: test_s_doctor_share_clean's tests run
here too, their subprocesses on the interpreter running them. Each class is a subclass of its stdlib twin, so its
tests carry this module's name.

    scripts/run-tests.sh test_v_doctor_share_clean
"""
from __future__ import annotations

import unittest

from _harness import SRC as _SRC             # noqa: E402,F401  (puts the package on sys.path)
import test_s_doctor_share_clean as _clean   # noqa: E402


class TestHayfindsOwnPlaces(_clean.TestHayfindsOwnPlaces):
    pass


class TestQuotedValues(_clean.TestQuotedValues):
    pass


class TestFreeText(_clean.TestFreeText):
    pass


class TestWordFinalApostrophes(_clean.TestWordFinalApostrophes):
    pass


class TestOtherSpellingsAndHosts(_clean.TestOtherSpellingsAndHosts):
    pass


class TestSharerCleaning(_clean.TestSharerCleaning):
    pass


class TestRegisterLeavesDoctorUnloaded(_clean.TestRegisterLeavesDoctorUnloaded):
    pass


if __name__ == "__main__":
    unittest.main()
