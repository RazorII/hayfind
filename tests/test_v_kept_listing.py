"""test_v_kept_listing.py: the kept folder listing where a folder's times are coarse or behind, and under many threads,
on the venv's Python, the interpreter the server runs on: a user's folder renamed to a browser store's right after a
read kept the listing is refused at once on an exFAT volume (an image the test makes and detaches), with times in
whole seconds, and with exact times 5 seconds behind the clock; many threads at once read as one does; and
threads reading a folder while it is renamed see each rename once it has landed.

    scripts/run-tests.sh test_v_kept_listing

The checks are in _kept_listing_checks.py; test_s_kept_listing runs them on the other interpreter.
"""
from __future__ import annotations

import unittest

from _harness import SRC as _SRC                  # noqa: E402,F401  (puts the package on sys.path)
import _kept_listing_checks as K          # noqa: E402


class TestKeptListing(K.KeptListingChecks, unittest.TestCase):
    pass


if __name__ == "__main__":
    unittest.main()
