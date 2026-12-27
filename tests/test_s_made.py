"""test_s_made.py: what one guided setup made on this Mac, taken out on the system's Python. The tests are in _made_checks.py.

    scripts/run-tests.sh test_s_made
"""
from _made_checks import (TestAKilledSetup, TestModelFiles, TestPythonsOfUv, TestTheNotes, TestThePackages,   # noqa: F401
                          TestTheStateFolder)

if __name__ == "__main__":
    import unittest
    unittest.main()
