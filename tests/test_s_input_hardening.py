"""test_s_input_hardening.py: what a document, a page or a link can't do to the reader that meets it, on
/usr/bin/python3, the interpreter the index job and the page fetcher run on: HTML conversion stops at its time
limit, curl never reads a .curlrc or globs a URL, the deny-list's paths match in any letter case, a symlinked file
never reaches a skipped or hidden place, and text output carries no control characters to the terminal.

    scripts/run-tests.sh test_s_input_hardening

The checks are in _input_hardening_checks.py; test_v_input_hardening runs them on the venv's Python.
"""
from __future__ import annotations

import unittest

from _harness import SRC as _SRC                  # noqa: E402,F401  (puts the package on sys.path)
import _input_hardening_checks as K               # noqa: E402


class TestHtmlTimeLimit(K.HtmlTimeLimitChecks, unittest.TestCase):
    pass


class TestCurlArgv(K.CurlArgvChecks, unittest.TestCase):
    pass


class TestDenyCase(K.DenyCaseChecks, unittest.TestCase):
    pass


class TestLinkTargets(K.LinkTargetChecks, unittest.TestCase):
    pass


class TestTerminalText(K.TerminalTextChecks, unittest.TestCase):
    pass


if __name__ == "__main__":
    unittest.main()
