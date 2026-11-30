"""test_v_doctor_share_quiet.py: nothing a plug-in writes reaches `hayfind doctor --share`, on the venv's Python.

A package installed with pip or uv runs `hayfind doctor` on its own Python, and Python 3.12 and later warn about an
invalid escape in a plug-in's source as they compile it: test_s_doctor_share_quiet's tests run here too, their
subprocesses on the interpreter running them. Each class is a subclass of its stdlib twin, so its tests carry this
module's name.

    scripts/run-tests.sh test_v_doctor_share_quiet
"""
from __future__ import annotations

import unittest

from _harness import SRC as _SRC             # noqa: E402,F401  (puts the package on sys.path)
import test_s_doctor_share_quiet as _quiet   # noqa: E402


class TestEveryPhase(_quiet.TestEveryPhase):
    pass


class TestAProbeThatExits(_quiet.TestAProbeThatExits):
    pass


class TestTheDrain(_quiet.TestTheDrain):
    pass


class TestTheCleanersEdges(_quiet.TestTheCleanersEdges):
    pass


if __name__ == "__main__":
    unittest.main()
