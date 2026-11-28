"""test_v_setup_steps.py: setup's models step, its roots, the server job's interpreter, doctor's check of it,
the floor and memory hook, and what a stranger reads, on the venv's Python.

A package installed with pip or uv runs `hayfind setup` and `hayfind doctor` on its own Python, so the tests of
test_s_setup_models, test_s_setup_roots, test_s_setup_server_job and test_s_stranger_messages run here too, their
subprocesses on this interpreter. Each class is a subclass of its stdlib twin, so its tests carry this module's
name.

    scripts/run-tests.sh test_v_setup_steps
"""
from __future__ import annotations

import unittest

from _harness import SRC as _SRC                  # noqa: E402,F401  (puts the package on sys.path)
import test_s_setup_models as _models             # noqa: E402
import test_s_setup_roots as _roots               # noqa: E402
import test_s_setup_server_job as _job            # noqa: E402
import test_s_stranger_messages as _messages      # noqa: E402


class TestTheModelsStep(_models.TestTheModelsStep):
    pass


class TestOutsideTheTestHooks(_models.TestOutsideTheTestHooks):
    pass


class TestTheHealthAlertNamesTheStep(_models.TestTheHealthAlertNamesTheStep):
    pass


class TestRoots(_roots.TestRoots):
    pass


class TestTheFloorAndTheMemoryHook(_roots.TestTheFloorAndTheMemoryHook):
    pass


class TestTheServerJobsInterpreter(_job.TestTheServerJobsInterpreter):
    pass


class TestDoctorOnTheServerJob(_job.TestDoctorOnTheServerJob):
    pass


class TestNoMessageNamesTheOldInstaller(_messages.TestNoMessageNamesTheOldInstaller):
    pass


class TestWhatAStrangerReads(_messages.TestWhatAStrangerReads):
    pass


if __name__ == "__main__":
    unittest.main()
