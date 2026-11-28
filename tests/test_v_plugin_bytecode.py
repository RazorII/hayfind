"""test_v_plugin_bytecode.py: loading a plug-in folder writes no bytecode into it, on the venv's Python.

A package installed with pip or uv runs every command on its own Python, which writes bytecode wherever it can
unless told not to, so test_s_plugin_bytecode's tests run here too, the child on the interpreter running them.
Each class is a subclass of its stdlib twin, so its tests carry this module's name.

    scripts/run-tests.sh test_v_plugin_bytecode
"""
from __future__ import annotations

import unittest

from _harness import SRC as _SRC             # noqa: E402,F401  (puts the package on sys.path)
import test_s_plugin_bytecode as _pyc        # noqa: E402


class TestNoBytecodeBesidePlugins(_pyc.TestNoBytecodeBesidePlugins):
    pass


class TestTheFlagIsPutBack(_pyc.TestTheFlagIsPutBack):
    pass


class TestAChildWithoutB(_pyc.TestAChildWithoutB):
    pass


if __name__ == "__main__":
    unittest.main()
