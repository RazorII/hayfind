"""The legacy test profile's zone, for the tests that check it.

The legacy fixture (fixtures/profile-legacy.template.json) names no zone: the overlay a run puts over it does
(the invented test overlay, fixtures/profile-test-overlay.json, under pytest, which also gives its zone to a
maintainer's own file that names none, and under the selftest when _HAYFIND_SELFTEST_OVERLAY is unset; the
runner's overlay). A test that builds a legacy profile of its own puts in run_zone() with legacy_profile(): the
zone the run's profile (HAYFIND_PROFILE) names, else the invented overlay's. The else is only for a run whose
profile names no zone (the selftest under a _HAYFIND_SELFTEST_OVERLAY that names none, which wins whole): that
run's index is on the system's zone, and only the profiles such a test builds itself get the invented one. A test
that expects a fixture's UTC instant back in the index's zone asks in_zone() for it, rather than spelling the
local time one zone's offset gives it, so it holds whatever zone the run is on.

Standard library only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

FIXTURES = Path(__file__).resolve().parent / "fixtures"
FIXTURE = FIXTURES / "profile-legacy.template.json"
TEST_OVERLAY = FIXTURES / "profile-test-overlay.json"


def zone_of(path):
    """The timezone a profile or overlay file names, or None (no such file, not JSON, no zone)."""
    try:
        with open(os.path.expanduser(str(path)), encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return None
    zone = data.get("timezone") if isinstance(data, dict) else None
    return zone if isinstance(zone, str) and zone else None


def run_zone():
    """The zone a test puts into a legacy profile it builds itself: the one the run's profile (HAYFIND_PROFILE)
    names, else the invented overlay's. Not always the zone the run's index is on: a run whose profile names no
    zone indexes on the system's; ask _harness.zone() for that."""
    given = os.environ.get("HAYFIND_PROFILE")
    zone = (zone_of(given) if given else None) or zone_of(TEST_OVERLAY)
    if zone is None:
        raise AssertionError("neither the run's profile nor %s names a zone" % TEST_OVERLAY.name)
    return zone


def legacy_profile(root, projects, zone=None):
    """The fixture as a dict, with {ROOT} and {PROJECTS} filled in and the run's zone (or `zone`) put in."""
    text = FIXTURE.read_text(encoding="utf-8")
    for key, value in (("{ROOT}", root), ("{PROJECTS}", projects)):
        text = text.replace(key, json.dumps(str(value))[1:-1])
    prof = json.loads(text)
    prof["timezone"] = zone or run_zone()
    return prof


def in_zone(utc):
    """The UTC time `utc` (ISO, ending Z) as the package writes it: in the index's zone, with that zone's offset."""
    from datetime import datetime
    from _harness import zone
    return datetime.fromisoformat(utc.replace("Z", "+00:00")).astimezone(zone()).isoformat()
