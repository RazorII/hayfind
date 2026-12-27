"""test_s_whats_new.py: what's new after an upgrade, on the system's Python. The tests are in _whats_new_checks.py.

    scripts/run-tests.sh test_s_whats_new
"""
from _whats_new_checks import *                                          # noqa: F401,F403
from _whats_new_checks import (TestThePage, TestTheNeeds, TestEnterChangesNothing,
                               TestANumberChangesIt, TestWhoHasSeenIt, TestTheVersionSomebodyCameFrom,
                               TestTheNotification, TestTheTable)   # noqa: F401

if __name__ == "__main__":
    import unittest
    unittest.main()
