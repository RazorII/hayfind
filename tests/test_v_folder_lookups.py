"""test_v_folder_lookups.py: a folder is judged as a folder, a walk stays linear in the listings it makes, and a
skipped folder's name matches in any letter case, on the venv's Python, the interpreter the server runs on: a user's
folder named like a store in another letter case is read under a parent or home folder named with a credential
file's word, while a store there is still refused; the walk lists a folder once itself, and a folder a link's lookup
needs before the walk reaches it at most once more for each spelling of it the links use; one safe_open lists a
folder once at most; skip names and an exclusion of such a folder match in any letter case.

    scripts/run-tests.sh test_v_folder_lookups

The checks are in _folder_lookup_checks.py; test_s_folder_lookups runs them on the other interpreter.
"""
from __future__ import annotations

import unittest

from _harness import SRC as _SRC                  # noqa: E402,F401  (puts the package on sys.path)
import _folder_lookup_checks as K                 # noqa: E402


class TestFolderKind(K.FolderKindChecks, unittest.TestCase):
    pass


class TestStoreUnderSuchParent(K.StoreUnderSuchParentChecks, unittest.TestCase):
    pass


class TestListingCount(K.ListingCountChecks, unittest.TestCase):
    pass


class TestSkipCase(K.SkipCaseChecks, unittest.TestCase):
    pass


class TestExclusionKind(K.ExclusionKindChecks, unittest.TestCase):
    pass


if __name__ == "__main__":
    unittest.main()
