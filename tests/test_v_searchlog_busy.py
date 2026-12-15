"""test_v_searchlog_busy.py: on the venv's Python, the interpreter the server runs on, a read of a search log that
another writer holds is dropped within seconds rather than hold the server, whether the log is at version 2 or still
at version 1 (before its first writable open after the upgrade).

    scripts/run-tests.sh test_v_searchlog_busy

The cases are test_s_searchlog_opens's, which runs them on /usr/bin/python3. Every question and document is
invented.
"""
from __future__ import annotations

import unittest

import test_s_searchlog_opens as S         # noqa: E402  (its temp home, set up before the package loads)


class TestBusyLog(S._Base):
    test_a_busy_log_drops_the_read_rather_than_hold_the_server = (
        S.TestBrokenLog.test_a_busy_log_drops_the_read_rather_than_hold_the_server)
    test_a_busy_version_1_log_drops_the_read_rather_than_hold_the_server = (
        S.TestBrokenLog.test_a_busy_version_1_log_drops_the_read_rather_than_hold_the_server)


if __name__ == "__main__":
    unittest.main()
