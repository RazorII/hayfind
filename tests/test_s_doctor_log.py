"""test_s_doctor_log.py: doctor's log_initiator check, on the system Python (3.9).

    scripts/run-tests.sh test_s_doctor_log

- no search log yet: info;
- a log made by this version (no initiator CHECK): ok, naming the profile's owner initiator;
- a log made before whose CHECK lists the profile's owner initiator: ok;
- one whose CHECK leaves it out: warn (the owner's searches are answered, unlogged), naming the profile key, and
  doctor still passes; the log is left as it was.
Every run is a subprocess with a temp HOME and temp state (test_s_doctor's harness). stdlib only.
"""
from __future__ import annotations

import os
import sqlite3
import unittest

from _harness import require_temp_home   # noqa: E402

require_temp_home("test_s_doctor_log")

from test_s_doctor import Doctor, tools   # noqa: E402


def make_log(path, check):
    db = sqlite3.connect(path)
    try:
        col = "initiator TEXT NOT NULL" + (" CHECK(initiator IN (%s))" % ",".join("'%s'" % i for i in check)
                                           if check else "")
        db.execute("CREATE TABLE searches(search_id INTEGER PRIMARY KEY, %s)" % col)
        db.commit()
    finally:
        db.close()


class TestDoctorLog(unittest.TestCase):
    def setUp(self):
        self.w = Doctor(self)
        data = tools()
        data["log"] = {"owner_initiator": "tester"}
        self.prof = self.w.profile(data)
        r = self.w.setup("--no-deploy", HAYFIND_PROFILE=self.prof)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.log = os.path.join(self.w.state, "log.db")

    def check(self):
        rc, c, out = self.w.doctor(HAYFIND_PROFILE=self.prof)
        return rc, c["log_initiator"], out

    def test_no_log_yet(self):
        rc, row, _ = self.check()
        self.assertEqual((rc, row["level"]), (0, "info"))

    def test_a_log_without_the_check(self):
        make_log(self.log, None)
        rc, row, _ = self.check()
        self.assertEqual((rc, row["level"]), (0, "ok"))
        self.assertIn("tester", row["message"])

    def test_an_old_log_listing_the_owner(self):
        make_log(self.log, ("tester", "claude", "unknown"))
        rc, row, _ = self.check()
        self.assertEqual((rc, row["level"]), (0, "ok"))

    def test_an_old_log_of_another_owner_is_a_warning(self):
        make_log(self.log, ("former", "claude", "unknown"))
        before = os.stat(self.log).st_mtime_ns
        rc, row, out = self.check()
        self.assertEqual((rc, row["level"], out["ok"]), (0, "warn", True))
        self.assertIn("former", row["message"])
        self.assertIn("log.owner_initiator", row["hint"])
        self.assertEqual(os.stat(self.log).st_mtime_ns, before)


if __name__ == "__main__":
    unittest.main()
