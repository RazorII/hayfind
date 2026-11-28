"""test_s_store_exclusions.py: the Notes and Reminders stores, which their reader opens at a fixed place, honour the
profile's exclusions (exclude.paths and exclude.marker_file), on /usr/bin/python3 3.9 and the venv.

    scripts/run-tests.sh test_s_store_exclusions

- An excluded Notes store probes "ok" (there is nothing to read), is never read or copied, and yields no note; notes
  the index held leave it through the collector's delete guards, and the run is ok.
- The same with the exclude marker in the store's folder.
- An excluded Reminders folder (guard.walk skips it) probes "ok", not "missing", and yields no reminder.
- Without an exclusion over them both stores are read as before.

Each tree is test_s_collect's: a temp state home, Notes and Reminders stores of its own.
"""
from __future__ import annotations

import os
import unittest
from unittest import mock

import test_s_collect as TC                 # noqa: E402  (its Tree and stores; sets the env up)
from test_s_collect import C, L, Tree, build_notes, build_reminders   # noqa: E402

apple = TC.apple_reader
NOTES = {"note:NOTE-0001", "note:NOTE-0006", "note:NOTE-0007"}
REMS = {"rem:ABCDEF12:REM-A", "rem:ABCDEF12:REM-B"}


def excluding(*paths, marker=None):
    return mock.patch.dict(C.SETTINGS, {"exclude.paths": [str(p) for p in paths], "exclude.marker_file": marker})


class TestNotesStore(unittest.TestCase):
    def test_an_excluded_store_is_never_read(self):
        with Tree() as t:
            build_notes(t)
            with excluding(t.notes.parent):
                self.assertEqual(apple.probe("note"), "ok")
                self.assertEqual(apple.probe("note", fresh=True), "ok")
                res = t.collect(["note"], verify_access=True)
            self.assertTrue(res["ok"], res)
            self.assertEqual(res["access.note"], "ok")
            self.assertEqual(t.docs("note"), set())
            self.assertEqual(res.get("stores_copied", 0), 0)
            self.assertFalse((C.P.stores / "NoteStore.sqlite").exists(), "an excluded store was copied")

    def test_notes_the_index_held_leave_it(self):
        with Tree() as t:
            build_notes(t)
            self.assertTrue(t.collect(["note"])["ok"])
            self.assertEqual(t.docs("note"), NOTES)
            with excluding(t.notes):                                         # the store file itself
                res = t.collect(["note"])
            self.assertTrue(res["ok"], res)
            self.assertEqual(t.docs("note"), set())
            self.assertEqual(res["docs_deleted"], len(NOTES))
            res = t.collect(["note"])                                        # the exclusion lifted: read again
            self.assertEqual(t.docs("note"), NOTES)

    def test_the_marker_file_excludes_it(self):
        with Tree() as t:
            build_notes(t)
            (t.notes.parent / ".hayfind-ignore").write_text("")
            with excluding(marker=".hayfind-ignore"):
                self.assertEqual(apple.probe("note"), "ok")
                res = t.collect(["note"])
            self.assertTrue(res["ok"], res)
            self.assertEqual(t.docs("note"), set())
            self.assertFalse((C.P.stores / "NoteStore.sqlite").exists())

    def test_an_exclusion_elsewhere_changes_nothing(self):
        with Tree() as t:
            build_notes(t)
            with excluding(t.dir / "elsewhere", marker=".hayfind-ignore"):
                self.assertEqual(apple.probe("note"), "ok")
                res = t.collect(["note"])
            self.assertTrue(res["ok"], res)
            self.assertEqual(t.docs("note"), NOTES)
            self.assertEqual(res["stores_copied"], 1)


class TestRemindersStores(unittest.TestCase):
    def test_an_excluded_folder_probes_ok_and_yields_nothing(self):
        with Tree() as t:
            build_reminders(t)
            self.assertTrue(t.collect(["reminder"])["ok"])
            self.assertEqual(t.docs("reminder"), REMS)
            with excluding(t.rem):
                self.assertEqual(apple.probe("reminder"), "ok")
                res = t.collect(["reminder"])
            self.assertTrue(res["ok"], res)
            self.assertEqual(t.docs("reminder"), set())
            self.assertEqual(res.get("stores_copied", 0), 0)

    def test_without_an_exclusion_a_missing_folder_is_missing(self):
        with Tree() as t:
            for n in os.listdir(str(t.rem)):
                os.remove(str(t.rem / n))
            self.assertEqual(apple.probe("reminder"), "missing")
            with excluding(t.dir / "elsewhere"):
                self.assertEqual(apple.probe("reminder"), "missing")


if __name__ == "__main__":
    unittest.main()
