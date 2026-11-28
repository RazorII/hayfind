"""test_s_index_zone.py: a new index records the zone the profile gives, and an index's recorded zone wins at open.

    scripts/run-tests.sh test_s_index_zone

- The zone is set when common is imported, before schema.on_open can create an index, so a first writer never
  gets SchemaError no_zone. Under a stranger's profile (no timezone) a new index records the system's IANA zone,
  TZ's when it names one; under the legacy test profile it records that profile's zone (the fixture names none:
  the run's overlay gives it, _legacy_zone). Its created time carries that zone's offset, so the two agree.
- An existing index's recorded zone wins at open, for a writer and a reader alike, even when the profile names
  a zone with another UTC offset: nothing is refused, the index's meta stays as it was, and every date the
  process writes carries the index's offset.

Each profile is loaded in a child process (common reads it at import), with a temp HOME and HAYFIND_HOME.
Standard library only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from datetime import datetime

from _harness import SRC, require_temp_home   # noqa: E402
from _legacy_zone import legacy_profile, run_zone   # noqa: E402

PY = "/usr/bin/python3"
STRANGER = {"contract": "profile", "contract_version": 1}
LEGACY_ZONE = run_zone()       # the legacy test profile's zone: the run's overlay gives it, never the fixture
DAY = "2026-07-01"

CODE = r"""
import json, sys
sys.path.insert(0, sys.argv[1])
from hayfind import common as C
from hayfind import config, schema
readonly = sys.argv[2] == "read"
out = {"profile_zone": C.parse_ts("2000-01-01").tzinfo.key, "system_zone": config.system_zone()}
try:
    db = C.open_index(readonly=readonly)
except Exception as e:
    out["error"] = "%s: %s" % (type(e).__name__, e)
else:
    out["meta"] = dict(db.execute("SELECT key, value FROM meta").fetchall())
    out["version"] = schema.version(db)
    db.close()
    m = out["meta"]
    out["problem"] = schema.zone_problem(m["created"], m["timezone"]) if "timezone" in m else "no timezone row"
out["zone"] = C.parse_ts("2000-01-01").tzinfo.key
out["now"] = C.now_iso()
out["day"] = C.day_start_iso(sys.argv[3])
print(json.dumps(out))
"""


def _offset(zone, when=None):
    """The UTC offset of `zone` (an IANA name) at `when` (now when None), as +hh:mm."""
    from zoneinfo import ZoneInfo
    z = (when or datetime.now(ZoneInfo(zone))).astimezone(ZoneInfo(zone)).strftime("%z")
    return z[:3] + ":" + z[3:]


class _Child(unittest.TestCase):
    def setUp(self):
        require_temp_home("test_s_index_zone")
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="hf-iz-", dir="/tmp"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.home = os.path.join(self.tmp, "home")
        self.state = os.path.join(self.tmp, "state")
        for d in (self.home, self.state):
            os.makedirs(d)
        self.n = 0

    def profile(self, data):
        self.n += 1
        path = os.path.join(self.tmp, "profile-%d.json" % self.n)
        with open(path, "w", encoding="utf-8") as f:
            f.write(data if isinstance(data, str) else json.dumps(data))
        return path

    def legacy(self):
        folders = []
        for sub in ("root", "transcripts"):
            folders.append(os.path.join(self.tmp, sub))
            os.makedirs(folders[-1], exist_ok=True)
        return legacy_profile(*folders)

    def open(self, profile, readonly=False, **extra):
        env = {"HOME": self.home, "HAYFIND_HOME": self.state, "PATH": "/usr/bin:/bin:/usr/sbin:/sbin",
               "LANG": "en_US.UTF-8", "HAYFIND_FAKE_MODELS": "1", "HAYFIND_NO_AUTODEPLOY": "1",
               "PYTHONDONTWRITEBYTECODE": "1", "HAYFIND_PROFILE": self.profile(profile)}
        env.update(extra)
        env = {k: v for k, v in env.items() if v is not None}
        r = subprocess.run([PY, "-I", "-B", "-c", CODE, str(SRC), "read" if readonly else "write", DAY],
                           env=env, capture_output=True, text=True, timeout=120, cwd=self.tmp)
        self.assertEqual(r.returncode, 0, r.stderr[-3000:])
        return json.loads(r.stdout.strip().splitlines()[-1])

    def assert_new_index(self, got, zone):
        self.assertNotIn("error", got)
        self.assertEqual(got["version"], 2)
        self.assertEqual(got["meta"]["timezone"], zone)
        self.assertIsNone(got["problem"])
        self.assertTrue(got["meta"]["created"].endswith(_offset(zone)), got["meta"]["created"])
        self.assertEqual(got["zone"], zone)
        self.assertTrue(got["now"].endswith(_offset(zone)), got["now"])


class TestNewIndexZone(_Child):
    def test_a_stranger_profile_records_the_system_zone(self):
        got = self.open(STRANGER, TZ=None)
        self.assertEqual(got["profile_zone"], got["system_zone"])
        self.assert_new_index(got, got["system_zone"])

    def test_a_stranger_profile_records_the_zone_tz_names(self):
        got = self.open(STRANGER, TZ="Pacific/Auckland")
        self.assertEqual(got["system_zone"], "Pacific/Auckland")
        self.assert_new_index(got, "Pacific/Auckland")

    def test_the_legacy_fixture_records_its_zone(self):
        got = self.open(self.legacy(), TZ="America/New_York")
        self.assertEqual(got["profile_zone"], LEGACY_ZONE)
        self.assert_new_index(got, LEGACY_ZONE)
        self.assertEqual(got["day"], DAY + "T00:00:00" + _offset(LEGACY_ZONE))

    def test_a_reader_creates_nothing(self):
        r = subprocess.run([PY, "-I", "-B", "-c", CODE, str(SRC), "read", DAY],
                           env={"HOME": self.home, "HAYFIND_HOME": self.state, "PATH": "/usr/bin:/bin",
                                "HAYFIND_FAKE_MODELS": "1", "HAYFIND_NO_AUTODEPLOY": "1",
                                "HAYFIND_PROFILE": self.profile(STRANGER)},
                           capture_output=True, text=True, timeout=120, cwd=self.tmp)
        self.assertEqual(r.returncode, 0, r.stderr[-3000:])
        got = json.loads(r.stdout.strip().splitlines()[-1])
        self.assertIn("FileNotFoundError", got.get("error", ""))
        self.assertFalse(os.path.exists(os.path.join(self.state, "index.db")))


class TestRecordedZoneWins(_Child):
    def check_wins(self, made_with, opened_with, recorded, profile_zone, **extra):
        made = self.open(made_with)
        self.assert_new_index(made, recorded)
        for readonly in (False, True):
            with self.subTest(readonly=readonly):
                got = self.open(opened_with, readonly=readonly, **extra)
                self.assertEqual(got["profile_zone"], profile_zone)
                self.assertNotEqual(_offset(profile_zone), _offset(recorded))   # a real mismatch: no refusal
                self.assertNotIn("error", got)
                self.assertEqual(got["meta"], made["meta"])                     # the recorded zone is kept
                self.assertEqual(got["zone"], recorded)
                self.assertTrue(got["now"].endswith(_offset(recorded)), got["now"])
                self.assertEqual(got["day"], DAY + "T00:00:00" + _offset(recorded, datetime(2026, 7, 1, 12)))

    def test_a_profile_with_another_offset_takes_the_index_zone(self):
        self.check_wins(dict(STRANGER, timezone="Europe/Paris"), dict(STRANGER, timezone="Asia/Tokyo"),
                        "Europe/Paris", "Asia/Tokyo")

    def test_the_system_zone_gives_way_to_the_legacy_index_zone(self):
        self.check_wins(self.legacy(), STRANGER, LEGACY_ZONE, "America/New_York", TZ="America/New_York")

    def test_the_legacy_fixture_gives_way_to_a_stranger_index_zone(self):
        self.check_wins(dict(STRANGER, timezone="America/Chicago"), self.legacy(), "America/Chicago", LEGACY_ZONE)


if __name__ == "__main__":
    unittest.main()
