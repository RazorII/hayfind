"""test_v_mcp_docs.py: the public documents (README.md, PRIVACY.md, SUPPORT.md, docs/other-apps.md, docs/contracts.md
and the issue forms, whichever the tree holds) name only `hayfind` commands and options the command line has and
only tools `hayfind mcp` lists, on the venv's Python.

    scripts/run-tests.sh test_v_mcp_docs

The checks are in _mcp_docs_checks.py; test_s_mcp_docs runs them on /usr/bin/python3.
"""
from __future__ import annotations

import unittest

from _harness import SRC as _SRC            # noqa: E402,F401  (puts the package on sys.path)
import _mcp_checks as _M                    # noqa: E402,F401  (a scratch state home, as the package wants one)
import _mcp_docs_checks as D                # noqa: E402


class TestVenvMcpDocs(D.DocsChecks, unittest.TestCase):
    pass


if __name__ == "__main__":
    unittest.main()
