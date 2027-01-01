"""_scanners.py: the two programs that look for secrets, for the tests that run them.

SCANNER is the one the tests of the redaction use: the one the package picks, or the one _HAYFIND_TEST_SCANNER names
("gitleaks" or "betterleaks"), so the same tests hold for both. GITLEAKS and BETTERLEAKS are what is on this Mac;
have() says whether one is there, use() puts one in the package's place for a test.

stdlib only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import os
from unittest import mock

from hayfind import common as C
from hayfind import redact as X
from hayfind import scanner as S

GITLEAKS = S.Scanner(S.GITLEAKS, C.tool(S.GITLEAKS))
BETTERLEAKS = S.Scanner(S.BETTERLEAKS, C.tool(S.BETTERLEAKS))
_NAMED = os.environ.get("_HAYFIND_TEST_SCANNER")
if _NAMED:
    X.SCANNER = {S.GITLEAKS: GITLEAKS, S.BETTERLEAKS: BETTERLEAKS}[_NAMED]
SCANNER = X.SCANNER


def have(scanner):
    return os.path.isabs(scanner.path) and scanner.there()


def use(scanner):
    """The package runs `scanner` in this `with`, or from start() to stop()."""
    return mock.patch.object(X, "SCANNER", scanner)


def missing(path):
    """The package's scanner at a path where none is."""
    return use(S.Scanner(X.SCANNER.name, str(path)))
