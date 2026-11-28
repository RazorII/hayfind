"""test_v_derived_refusal.py: the re-derive commands that read originals refuse to start without their deny-lists, on
the venv's Python.

`derived decide --rank` runs on the venv, and a package installed with pip or uv runs every module on its own
Python, so test_s_derived_refusal's tests run here too, their subprocesses on the interpreter running them. The
class is a subclass of its stdlib twin, so its tests carry this module's name.

    scripts/run-tests.sh test_v_derived_refusal
"""
from __future__ import annotations

import unittest

from _harness import SRC as _SRC             # noqa: E402,F401  (puts the package on sys.path)
import test_s_derived_refusal as _refusal    # noqa: E402


class TestDerivedRefusal(_refusal.TestDerivedRefusal):
    pass


if __name__ == "__main__":
    unittest.main()
