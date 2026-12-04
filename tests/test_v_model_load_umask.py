"""test_v_model_load_umask.py: on the venv's Python, a model's load folder is 0700 whatever the umask.

    scripts/run-tests.sh test_v_model_load_umask

test_s_model_load_umask's cases, run on the interpreter running them; its class is a subclass of the stdlib twin's
checks, so its tests carry this module's name. No model loads, and every folder and file here is invented.
"""
from __future__ import annotations

import unittest

from _harness import SRC as _SRC                  # noqa: E402,F401  (puts the package on sys.path)
import test_s_model_load_umask as _umask          # noqa: E402


class TestModelLoadUmask(_umask.LoadUmaskChecks, unittest.TestCase):
    pass


if __name__ == "__main__":
    unittest.main()
