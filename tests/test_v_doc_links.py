"""test_v_doc_links.py: the public documents' links lead somewhere, no review mark is left in them, and the
contracts count their own amendments, on the venv's Python.

    scripts/run-tests.sh test_v_doc_links

The checks, and what they don't cover, are in _doc_links_checks.py; test_s_doc_links runs them on /usr/bin/python3.
"""
from __future__ import annotations

import unittest

import _doc_links_checks as C


class TestVenvTheLinks(C.TheLinks, unittest.TestCase):
    pass


class TestVenvNoReviewMark(C.NoReviewMark, unittest.TestCase):
    pass


class TestVenvTheAmendments(C.TheAmendments, unittest.TestCase):
    pass


if __name__ == "__main__":
    unittest.main()
