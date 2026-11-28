"""test_s_derived.py: the derived-text store, producer capture and the re-derive gate on /usr/bin/python3.

The checks are in _derived_checks.py; test_v_derived runs the same ones on the venv's Python, with the rank
comparison (numpy) on top. A fake producer bump queues exactly its documents; a worse sample leaves the queue
unapplied and is logged once; recording producers changes no chunk, document id or full-text row.

    scripts/run-tests.sh test_s_derived
"""
from __future__ import annotations

import unittest

from _derived_checks import DerivedChecks   # noqa: E402


class TestDerived(DerivedChecks, unittest.TestCase):
    pass


if __name__ == "__main__":
    unittest.main()
