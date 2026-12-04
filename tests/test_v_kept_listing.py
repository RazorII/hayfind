"""test_v_kept_listing.py: the kept folder listing where a folder's times are coarse or behind, on volumes other than
the home folder's, while a folder is swapped, and under many threads, on the venv's Python, the interpreter the server
runs on: a user's folder renamed to a browser store's right after a read kept the listing is refused at once on an exFAT
volume (an image the test makes and detaches), with times in whole seconds, and with exact times 5 seconds behind the
clock; many threads at once read as one does; threads reading a folder while it is renamed see each rename once it has
landed; the store is refused on a share with coarse times behind the clock, on exFAT after a program puts the folder's
old time back, on FAT32 in a folder made again with its old times, once a parent swapped while the folder was listed is
back, and once the folder or a parent swapped after its first stat is swapped back right after it is opened or listed; a
folder or its parent swapped and swapped back around any step of its listing leaves its next listing its own; and a
folder's listing is kept on the home folder's volume (where that is the Mac's data volume) and made for every read on
another, and on every volume when the account's home folder is off the Mac's data volume.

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
