"""test_s_guided.py: `hayfind setup` in a terminal on the system's Python. The tests are in _guided_checks.py.

    scripts/run-tests.sh test_s_guided
"""
from _guided_checks import *                                             # noqa: F401,F403
from _guided_checks import (TestADriveThatDoesntAnswer, TestAMacThatIsSetUp, TestANewMac,             # noqa: F401
                            TestNothingOfThePersonsIsLost, TestScans, TestScansOnAMacThatIsSetUp, TestStopping,
                            TestSuggestedFolders, TestTheEnd, TestTheGrant, TestTheHours, TestWhenItAsks, TestYes)

if __name__ == "__main__":
    import unittest
    unittest.main()
