"""test_v_name_fold.py: one fold for every name compare, on the venv's Python: folding a name twice gives the key
folding it once gave, for every code point alone and before a combining mark; canonically equivalent names get one
key; a skipped folder is left out by the walk directly, through a link and by rederive alike, whichever equivalent
form its skip entry is written in; no skip name matches fewer folders than before, by its earlier key or that key
taken twice; names and paths only the earlier compare of a name rule, a safe extension, the deny-list, Safari's
folder, the store copies' folder or a folder's lookup finds (a part's last letter before a mark that composes
with it, a long s or a ligature in an extension, a letter with ypogegrammeni before a mark below) are still
refused; an exclusion entry and the data volume's spelling are compared by the same fold.

    scripts/run-tests.sh test_v_name_fold

The checks are in _name_fold_checks.py; test_s_name_fold runs them on the other interpreter.
"""
from __future__ import annotations

import unittest

from _harness import SRC as _SRC                  # noqa: E402,F401  (puts the package on sys.path)
import _name_fold_checks as K                     # noqa: E402


class TestFold(K.FoldChecks, unittest.TestCase):
    pass


class TestSkipFold(K.SkipFoldChecks, unittest.TestCase):
    pass


class TestOtherCompares(K.OtherCompareChecks, unittest.TestCase):
    pass


class TestEarlierKeys(K.EarlierKeyChecks, unittest.TestCase):
    pass


if __name__ == "__main__":
    unittest.main()
