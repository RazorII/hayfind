"""test_v_models_local_script.py: the real-model gate's script under its test hooks, on the venv's Python.

scripts/models-local.sh runs its helper on the Python that PYTHON names, which a release gives as the venv's,
so test_s_models_local_script's tests run here too, the helper on the interpreter running them. Each class is a
subclass of its stdlib twin, so its tests carry this module's name.

    scripts/run-tests.sh test_v_models_local_script
"""
from __future__ import annotations

import unittest

from _harness import SRC as _SRC               # noqa: E402,F401  (puts the package on sys.path)
import test_s_models_local_script as _gate    # noqa: E402


class TestRefusals(_gate.TestRefusals):
    pass


class TestSealedHome(_gate.TestSealedHome):
    pass


class TestVerdicts(_gate.TestVerdicts):
    pass


class TestNetworkDeniedPass(_gate.TestNetworkDeniedPass):
    pass


class TestCleanup(_gate.TestCleanup):
    pass


class TestTheFiles(_gate.TestTheFiles):
    pass


if __name__ == "__main__":
    unittest.main()
