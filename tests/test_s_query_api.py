"""test_s_query_api.py: the query API (docs/contracts.md 3) on /usr/bin/python3 and the SQLite it links: the
version check, the owner check by peer uid, exact, show, mark and forget behind the server, the forgotten filter
in collect, results' flags, and a command line that never opens the index for them.

The checks are in _query_api_checks.py; test_v_query_api runs them on the venv's Python. Its servers run on this
interpreter, in this process or spawned, and every one is stopped before the file ends.
"""
from __future__ import annotations

import unittest

from _harness import SRC as _SRC            # noqa: E402,F401  (puts the package on sys.path)
import _query_api_checks as Q               # noqa: E402


class TestProtocolAndOwner(Q.ProtocolAndOwnerChecks, unittest.TestCase):
    pass


class TestSearch(Q.SearchChecks, unittest.TestCase):
    pass


class TestShowAndMark(Q.ShowAndMarkChecks, unittest.TestCase):
    pass


class TestStatus(Q.StatusChecks, unittest.TestCase):
    pass


class TestForget(Q.ForgetChecks, unittest.TestCase):
    pass


class TestCollectAfterForget(Q.CollectAfterForgetChecks, unittest.TestCase):
    pass


class TestCommandLine(Q.CommandLineChecks, unittest.TestCase):
    pass


class TestSocket(Q.SocketChecks, unittest.TestCase):
    pass


if __name__ == "__main__":
    unittest.main()
