"""test_v_state_folder_sweep.py: no command but `hayfind setup` makes the state folder, on the venv's Python.

    scripts/run-tests.sh test_v_state_folder_sweep

Every command and option the command line's parsers hold runs with the state folder missing under a missing folder,
the venv running the tests standing in for the state folder's own, so embed, replay and gc's embed step run too;
none makes the state folder, anything in it or the folder above it. The checks are in _state_folder_sweep.py;
test_s_state_folder_sweep runs them on /usr/bin/python3.
"""
from __future__ import annotations

import unittest

from _harness import SRC as _SRC                  # noqa: E402,F401  (puts the package on sys.path)
import _state_folder_sweep as K                   # noqa: E402


class TestStateFolderSweep(K.StateFolderSweepChecks, unittest.TestCase):
    venv = True


if __name__ == "__main__":
    unittest.main()
