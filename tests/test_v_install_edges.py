"""test_v_install_edges.py: what a new user meets at install, on the venv's Python.

The tests of test_s_install_edges run here too, their subprocesses on this interpreter: the hub's download program
(which runs on the venv), the uv lookup, the venv's bytecode, the plan's models and sizes, the step numbers,
selftest from an install and doctor's telemetry check. Each class is a subclass of its stdlib twin, so its tests
carry this module's name.

    scripts/run-tests.sh test_v_install_edges
"""
from __future__ import annotations

import unittest

from _harness import SRC as _SRC                  # noqa: E402,F401  (puts the package on sys.path)
import test_s_install_edges as _edges             # noqa: E402


class TestTheLoaderFiles(_edges.TestTheLoaderFiles):
    pass


class TestTheDownload(_edges.TestTheDownload):
    pass


class TestTheUvLookup(_edges.TestTheUvLookup):
    pass


class TestTheVenvIsCompiled(_edges.TestTheVenvIsCompiled):
    pass


class TestThePlanNamesTheModels(_edges.TestThePlanNamesTheModels):
    pass


class TestTheStepNumbers(_edges.TestTheStepNumbers):
    pass


class TestSelftestFromAnInstall(_edges.TestSelftestFromAnInstall):
    pass


class TestDoctorJudgesTheTelemetryFolder(_edges.TestDoctorJudgesTheTelemetryFolder):
    pass


if __name__ == "__main__":
    unittest.main()
