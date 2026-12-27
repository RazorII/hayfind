"""test_v_mcp_osaurus.py: the keys of the document `hayfind mcp connect osaurus` prints, on the venv's Python (the
newer one): every capability one Osaurus 1.0.15 takes, the Apple apps' tools and memory off, the provider,
the models for all of Osaurus and thinking off only for a model in Ollama, and the one comment line that says to apply
it twice.

    scripts/run-tests.sh test_v_mcp_osaurus

The checks are in _mcp_osaurus_checks.py; test_s_mcp_osaurus runs them on /usr/bin/python3.
"""
from __future__ import annotations

import unittest

from _harness import SRC as _SRC            # noqa: E402,F401  (puts the package on sys.path)
import _mcp_osaurus_checks as O             # noqa: E402


class TestVenvMcpOsaurusKeys(O.OsaurusKeysChecks, unittest.TestCase):
    pass


if __name__ == "__main__":
    unittest.main()
