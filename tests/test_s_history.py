"""test_s_history.py: search history, the owner's initiator from the profile and the search log's initiator check, on
/usr/bin/python3 and the SQLite it links: `history` newest first through the server and the owner's alone, a
stranger's searches under the neutral initiator, a new log with no CHECK and an existing one that keeps its CHECK
and still takes the owner's inserts, `--initiator owner` and the owner's askers, and the report's group, caveat, verdicts, mail and PDF after the profile's models.

The checks are in _history_checks.py; test_v_history runs them on the venv's Python. Its servers run in this
process, and a stranger's install in a child process on this interpreter.
"""
from __future__ import annotations

import unittest

from _harness import SRC as _SRC            # noqa: E402,F401  (puts the package on sys.path)
import _history_checks as H                 # noqa: E402


class TestHistory(H.HistoryChecks, unittest.TestCase):
    pass


class TestInitiator(H.InitiatorChecks, unittest.TestCase):
    pass


class TestStranger(H.StrangerChecks, unittest.TestCase):
    pass


class TestReport(H.ReportChecks, unittest.TestCase):
    pass


class TestReportPdf(H.ReportPdfChecks, unittest.TestCase):
    pass


if __name__ == "__main__":
    unittest.main()
