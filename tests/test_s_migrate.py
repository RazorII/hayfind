"""test_s_migrate.py: schema version 2 and `migrate` on /usr/bin/python3 and the SQLite it links.

The checks are in _migrate_checks.py; test_v_migrate runs them on the venv's Python.
"""
from __future__ import annotations

import unittest

from _harness import SRC as _SRC            # noqa: E402,F401  (puts the package on sys.path)
from _migrate_checks import MigrateChecks   # noqa: E402


class TestMigrate(MigrateChecks, unittest.TestCase):
    pass


if __name__ == "__main__":
    unittest.main()
