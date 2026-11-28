"""test_v_gpu_owner_write.py: how the GPU lock's label files are written (gpu._write_json), on the venv's Python.

Every model process (the server, embed, replay) runs on the venv and writes gpu.owner.json and yield.request, so
test_s_gpu_owner_write's tests run here too. Each class is a subclass of its stdlib twin, so its tests carry this
module's name.

    scripts/run-tests.sh test_v_gpu_owner_write
"""
from __future__ import annotations

import unittest

import test_s_gpu_owner_write as _write   # noqa: E402


class TestNormalWrite(_write.TestNormalWrite):
    pass


class TestPlantedTemporaryName(_write.TestPlantedTemporaryName):
    pass


class TestLeftBehind(_write.TestLeftBehind):
    pass


class TestThroughTheLock(_write.TestThroughTheLock):
    pass


if __name__ == "__main__":
    unittest.main()
