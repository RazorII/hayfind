"""test_s_model_folders.py: on /usr/bin/python3, the model loaders read the pinned revision's own folder in the
model cache, never a folder named like the model's repository in the working folder.

    scripts/run-tests.sh test_s_model_folders

The checks are in _model_folder_checks.py; test_v_model_folders runs them on the venv's Python.
The library and torch are stand-ins; no model loads.
"""
from __future__ import annotations

import unittest

from _harness import SRC as _SRC            # noqa: E402,F401  (puts the package on sys.path)
import _model_folder_checks as F            # noqa: E402


class TestModelFolders(F.ModelFolderChecks, unittest.TestCase):
    pass


if __name__ == "__main__":
    unittest.main()
