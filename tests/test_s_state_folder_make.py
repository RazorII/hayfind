"""test_s_state_folder_make.py: the folders hayfind makes inside the state folder, and its one wording for a missing
state folder, on /usr/bin/python3.

    scripts/run-tests.sh test_s_state_folder_make

Only `hayfind setup` makes the state folder. The commands off the search path and the job programs make most of their
folders inside it with make(), the job's shell programs with their state_dir function: each folder 0700 whatever the
umask, never the state folder itself. A known gap, not a contract: neither make() nor state_dir refuses a path with `..`
after the state folder (no caller passes one), and make() makes one as a folder outside, with its parents, the state
folder among them when it is missing. Every command that needs the state folder says the same when it is missing. The
checks are in _state_folder_make_checks.py; test_v_state_folder_make runs them on the venv's Python, all but the job's
shell programs, which run on neither.
"""
from __future__ import annotations

import unittest

from _harness import SRC as _SRC                  # noqa: E402,F401  (puts the package on sys.path)
import _state_folder_make_checks as K             # noqa: E402


class TestStateFolderHelper(K.HelperChecks, unittest.TestCase):
    pass


class TestStateFolderMakers(K.MakerChecks, unittest.TestCase):
    pass


class TestStateFolderRefusals(K.RefusalChecks, unittest.TestCase):
    pass


class TestStateFolderJobScripts(K.JobScriptChecks, unittest.TestCase):
    pass


if __name__ == "__main__":
    unittest.main()
