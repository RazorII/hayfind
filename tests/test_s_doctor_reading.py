"""test_s_doctor_reading.py: doctor tries the programs that read files, behind the wall, and says what a person can do
when one doesn't work (doctor.check_reading, readers/runner.check). Invented programs stand in for the real ones; the
real ones are tried where the wall can be put up at all. stdlib only.
"""
from __future__ import annotations

import os
import tempfile
import unittest
from unittest import mock

from _harness import require_temp_home

require_temp_home("test_s_doctor_reading")

from hayfind import common as C, doctor as D                                       # noqa: E402
from hayfind.readers import files as F, runner as R                                # noqa: E402


class Reading(unittest.TestCase):
    def setUp(self):
        self.addCleanup(R.begin)
        self.logged = []
        patched = mock.patch.object(C, "log_event", lambda kind, **f: self.logged.append(kind))
        patched.start()
        self.addCleanup(patched.stop)

    def rows(self, noted=None, walled=False):
        rep = D.Report()
        with mock.patch.object(R, "walled_already", lambda: walled), \
                mock.patch.object(D, "_with_index", lambda _db, _fn: (noted or {}, False)):
            D.check_reading(rep)
        return {r["id"]: (r["level"], r["message"], r.get("hint", "")) for r in rep.rows}

    def program(self, body):
        folder = tempfile.mkdtemp(dir="/tmp")
        self.addCleanup(lambda: (os.unlink(p), os.rmdir(folder)))
        p = os.path.join(folder, "tool")
        with open(p, "w") as f:
            f.write("#!/bin/bash\n" + body)
        os.chmod(p, 0o755)
        return p

    def ways(self, wall, bare):
        """Each program's way behind the wall and without it: the text it gives, or an exception."""
        def way(what):
            def run(_path):
                if isinstance(what, Exception):
                    raise what
                return what
            return run
        return [mock.patch.object(R, "_ways", lambda *_a: [(R.WALL, way(wall)), (R.BARE, way(bare))]),
                mock.patch.object(R, "_known_record", way(wall))]

    def tried(self, wall, bare, **kw):
        there = {t: self.program("exit 0") for t in ("textutil", "pdftotext", "pdfinfo")}
        patches = self.ways(wall, bare) + [mock.patch.object(C, "tool", lambda name, job=False: there[name])]
        for p in patches:
            p.start()
        try:
            return self.rows(**kw)
        finally:
            for p in patches:
                p.stop()

    def test_all_work(self):
        self.assertEqual(self.tried(R.WORD, R.WORD), {"reading": ("ok", D.READS_OK, "")})
        self.assertEqual(self.logged, [])

    def test_one_that_doesnt_work_says_which_files_wait(self):
        rows = self.tried(R._Died(6), R._Died(6))
        self.assertEqual(set(rows), {"reading." + t for t in ("python", "textutil", "pdftotext", "pdfinfo")})
        level, text, fix = rows["reading.pdftotext"]
        self.assertEqual((level, fix), ("warn", "brew reinstall poppler"))
        self.assertEqual(text, "pdftotext doesn't work, so PDFs aren't read until it does (its known file wasn't read (6))")
        self.assertEqual(self.logged, [])

    def test_one_that_only_works_without_the_wall_is_said(self):
        rows = self.tried(R._Died(6), R.WORD)
        self.assertIn("so hayfind runs it without that protection. Word and RTF files are still read",
                      rows["reading.textutil"][1])
        self.assertIn("aren't read until it does", rows["reading.python"][1])      # hayfind's own reader never runs so

    def test_it_tries_the_programs_the_job_uses(self):
        """Not those this terminal has first on its PATH, which the job never sees."""
        mine, job = self.program("exit 0"), self.program("exit 0")
        for p in (mine, job):
            for tool in ("pdftotext", "pdfinfo"):
                os.link(p, os.path.join(os.path.dirname(p), tool))
                self.addCleanup(os.unlink, os.path.join(os.path.dirname(p), tool))
        got = {}
        with mock.patch.object(os, "access", lambda p, _mode, **_kw: os.path.exists(p)), \
                mock.patch.dict(os.environ, PATH=os.path.dirname(mine) + ":/usr/bin"), \
                mock.patch.dict(C.SETTINGS, {"path": os.path.dirname(job) + ":/usr/bin", "tools.pdftotext": None,
                                             "tools.pdfinfo": None, "tools.textutil": None}), \
                mock.patch.object(R, "check", lambda cmds, *_a: got.update(cmds) or {}):
            self.assertEqual(C.tool("pdftotext"), os.path.join(os.path.dirname(mine), "pdftotext"))
            self.rows()
            rep = D.Report()
            D.check_tools(rep, C)
        for tool in ("pdftotext", "pdfinfo"):
            path = os.path.join(os.path.dirname(job), tool)
            self.assertEqual(got[tool][0], path)
            self.assertIn(("ok", path), [(r["level"], r["message"]) for r in rep.rows if r["id"] == "tool." + tool])
        self.assertEqual(got["textutil"][0], "/usr/bin/textutil")

    def test_in_a_sandbox_nothing_is_said_of_the_programs(self):
        rows = self.tried(R._Died(6), R._Died(6), walled=True)
        self.assertEqual(rows, {"reading": ("info", D.READS_NOT_CHECKED, D.READS_NOT_CHECKED_FIX)})

    def test_what_the_last_run_left_is_said(self):
        for noted, said in (({"not_looked": {"pdf": 1}}, "1 file wasn't looked at"),
                            ({"not_looked": {"pdf": 1200, "csv": 34}}, "1,234 files weren't looked at"),
                            ({"damaged": {"pdf": 3}}, None)):
            rows = self.tried(R.WORD, R.WORD, noted=noted)
            self.assertEqual("reading.left" in rows, said is not None)
            if said:
                self.assertIn(said, rows["reading.left"][1])

    def test_an_index_that_cant_be_read_stops_no_check(self):
        with tempfile.NamedTemporaryFile(suffix=".db") as f, mock.patch.object(R, "walled_already", lambda: True):
            f.write(b"no index at all" * 999)
            f.flush()
            rep = D.Report()
            D.check_reading(rep, f.name)
            self.assertEqual([r["id"] for r in rep.rows], ["reading"])

    def test_the_real_ones(self):
        if R.walled_already():
            self.skipTest("no wall can be put up in a sandbox")
        with tempfile.TemporaryDirectory(dir="/tmp") as folder:
            folder = os.path.realpath(folder)
            copy = os.path.join(folder, "known")
            self.assertEqual(R.check(F.commands(copy), copy, folder), {})
            self.assertEqual(os.listdir(folder), [])


if __name__ == "__main__":
    unittest.main()
