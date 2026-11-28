"""test_s_registry_dists.py: entry-point discovery from real installed distributions, on /usr/bin/python3 3.9.

    scripts/run-tests.sh test_s_registry_dists

The checks are in _entry_point_dists.py; test_v_registry_dists runs them on the other interpreter, so both
must give the same load order, collision winner and origins. Nothing is mocked: two dist-info folders and a
shadowed copy of a third are written to a temp folder put first on sys.path, and removed afterwards.
"""
from __future__ import annotations

import unittest

from _harness import SRC as _SRC                 # noqa: E402,F401  (puts the package on sys.path)
from _entry_point_dists import EntryPointChecks  # noqa: E402


class TestEntryPointDists(EntryPointChecks, unittest.TestCase):
    pass


if __name__ == "__main__":
    unittest.main()
