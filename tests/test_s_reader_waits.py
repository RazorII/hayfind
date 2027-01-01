"""test_s_reader_waits.py: files a run has no time for, or that don't get done in their own time.

Two trees: _kinds_tree's for the kinds with a reader module, and test_s_derived's stand-ins for Word files and PDFs.
Every file is invented. stdlib only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import json
import os
import pathlib
import subprocess
import sys
import unittest
from unittest import mock

import _kinds_tree as T
import _reader_process as RP
from _derived_checks import D, events, world
from _derived_checks import fts_hits as hits
from hayfind.readers import child
from hayfind.readers import runner as R
from test_s_collect import C, X, fts_hits
from test_s_collect import files_reader as F

SLOW = R._about_file("the reader took over 120 s; the next run tries again")
DOWN = R.NotLooked("python: its known file can't be read now; the next run tries again")


class Budget(unittest.TestCase):
    """The clock is a stand-in: each file takes a minute of the ten."""

    def tree(self, n):
        t = T.Tree()
        t.__enter__()
        self.addCleanup(t.__exit__, None, None, None)
        self.now, real = [0.0], F.time.monotonic

        def passes(kind, copy, name):
            self.now[0] += 60
        t.reader.hook = passes
        p = mock.patch.object(F, "time", mock.Mock(monotonic=lambda: self.now[0] + real() / 1e6))
        p.start()
        self.addCleanup(p.stop)
        for i in range(n):
            t.zip("a/%02d.xlsx" % i, "Name | Remark\nBed %d | the quincewort corner" % i)
        t.write("b/note.md", "# Beds\n\nThe larkspur bed gets its compost in the first week of March, as every year.\n")
        return t

    def test_thirty_files_and_time_for_ten(self):
        t, read = self.tree(30), []
        for run, left in ((0, 20), (1, 10), (2, 0)):
            r = t.run()
            self.assertEqual((len(t.reader.calls), r.get("left", 0), r["incomplete"]), (10, left, []))
            self.assertEqual((fts_hits(t, "larkspur"), r.get("docs_deleted", 0)), (1, 0))
            read += t.reader.calls
            self.assertEqual(len(t.docs("file")), 1 + len(read))
        self.assertEqual(sorted(read), ["%02d.xlsx" % i for i in range(30)])
        t.run()
        self.assertEqual(t.reader.calls, [])
        self.assertEqual(t.q("SELECT value FROM meta WHERE key='file:left'"), [("[]",)])

    def test_in_the_step_for_names(self):
        """Files read once more for the names in them share the ten minutes."""
        t = self.tree(0)
        for i in range(12):
            t.zip("a/%02d.xlsx" % i, "Name | Remark\nBed %d | the quincewort corner" % i)
            if i == 5:
                t.run()
        t.run()
        for run, n in ((0, 10), (1, 2), (2, 0)):
            if run == 0:
                db = C.open_index()
                db.execute("DELETE FROM mention_marks WHERE doc_id LIKE '%.xlsx'")
                db.commit()
                db.close()
            t.run()
            self.assertEqual(len(t.reader.calls), n, run)

    def test_those_left_go_first(self):
        t = self.tree(12)
        t.run()
        for i in range(5):
            t.zip("a/%02d.xlsx" % i, "Name | Remark\nBed %d | changed since" % i)
        t.run()
        self.assertEqual(t.reader.calls, ["10.xlsx", "11.xlsx"] + ["%02d.xlsx" % i for i in range(5)])

    def test_indexed_ones_that_were_left_stay(self):
        t = self.tree(12)
        t.run()
        t.run()
        for i in range(12):
            t.zip("a/%02d.xlsx" % i, "Name | Remark\nBed %d | the rowanberry corner" % i)
        r = t.run()
        self.assertEqual((r["left"], r.get("docs_deleted", 0)), (2, 0))
        self.assertEqual((fts_hits(t, "rowanberry"), fts_hits(t, "quincewort")), (10, 2))

    def test_a_run_over_everything(self):
        """--all has the same ten minutes: the next run reads what it left, though nothing changed."""
        t = self.tree(12)
        t.run()
        t.run()
        self.assertEqual(t.run(full=True)["left"], 2)
        self.assertEqual(len(t.reader.calls), 10)
        t.run()
        self.assertEqual(t.reader.calls, ["10.xlsx", "11.xlsx"])

    def test_one_folder_has_no_limit(self):
        t = self.tree(12)
        r = t.collect(["file"], folder=str(t.files_root / "a"))
        self.assertEqual((len(t.reader.calls), r.get("left", 0)), (12, 0))

    def test_the_run_ends_among_them(self):
        t = self.tree(6)
        t.run()
        for i in range(6):
            t.zip("a/%02d.xlsx" % i, "Name | Remark\nBed %d | the rowanberry corner" % i)
        with mock.patch.object(C, "deadline_passed", lambda d: self.now[0] >= 360 + 120):
            r = t.run()
        self.assertEqual((len(t.reader.calls), r["left"], r.get("docs_deleted", 0)), (2, 4, 0))
        self.assertEqual((fts_hits(t, "rowanberry"), fts_hits(t, "quincewort")), (2, 4))
        t.run()
        self.assertEqual(t.reader.calls, ["%02d.xlsx" % i for i in range(2, 6)])


class NoAnswer(unittest.TestCase):
    def test_a_new_file(self):
        """Found by its name from the first run on, read last, and after three runs not opened until it or its reader
        is another one."""
        with T.Tree() as t:
            t.zip("a/rowanberry.xlsx", "Name | Remark\nBed | the quincewort corner")
            t.reader.raises["rowanberry.xlsx"] = SLOW
            for run in range(3):
                t.zip("b/%d.xlsx" % run, "Name | Remark\nBed | the larkspur corner")
                r = t.run()
                self.assertEqual((r["errors"], fts_hits(t, "rowanberry"), fts_hits(t, "larkspur")), (1, 1, run + 1))
                self.assertEqual(t.reader.calls, (["rowanberry.xlsx"] if run == 0 else []) + ["%d.xlsx" % run] +
                                 (["rowanberry.xlsx"] if run else []))
            self.assertEqual(t.text("a/rowanberry.xlsx"), "File: a/rowanberry.xlsx")
            for _ in range(2):
                r = t.run()
                self.assertEqual((t.reader.calls, r.get("errors", 0), r.get("docs_changed", 0)), ([], 0, 0))
            t.sheets.RULES = "2"
            for n in (1, 1, 1, 0):                       # with the new rules as often again
                t.run()
                self.assertEqual(t.reader.calls.count("rowanberry.xlsx"), n)
            t.sheets.RULES = "3"
            t.reader.raises.clear()
            t.run()
            self.assertEqual(fts_hits(t, "quincewort"), 1)
            self.assertEqual(t.q("SELECT value FROM meta WHERE key='file:unread'"), [("{}",)])

    def test_the_file_changes(self):
        with T.Tree() as t:
            t.zip("one.xlsx", "Name | Remark\nBed | the quincewort corner")
            t.reader.raises["one.xlsx"] = SLOW
            for _ in range(3):
                t.run()
            t.zip("one.xlsx", "Name | Remark\nBed | the larkspur corner, much longer")
            t.reader.raises.clear()
            t.run()
            self.assertEqual((t.reader.calls, fts_hits(t, "larkspur")), (["one.xlsx"], 1))

    def test_what_the_index_has_stays_until_then(self):
        with T.Tree() as t:
            t.zip("one.xlsx", "Name | Remark\nBed | the quincewort corner")
            t.run()
            t.zip("one.xlsx", "Name | Remark\nBed | something else by now")
            t.reader.raises["one.xlsx"] = SLOW
            for there in (1, 1, 0):
                t.run()
                self.assertEqual((fts_hits(t, "quincewort"), len(t.reader.calls)), (there, 1))
            self.assertEqual(t.text("one.xlsx"), "File: one.xlsx")

    def test_all_takes_no_text_away(self):
        """A run over everything, three times on a busy Mac: the file is as it was when it was read."""
        with T.Tree() as t:
            t.zip("one.xlsx", "Name | Remark\nBed | the quincewort corner")
            t.run()
            t.reader.raises["one.xlsx"] = SLOW
            for _ in range(4):
                t.run(full=True)
                self.assertEqual((len(t.reader.calls), fts_hits(t, "quincewort")), (1, 1))
            t.run()
            self.assertEqual(t.reader.calls, [])

    def test_a_reader_that_does_not_work_marks_nothing(self):
        """Ten indexed files and a new one, in five runs: not one is lost, tried one by one, or given up."""
        with T.Tree() as t:
            for i in range(10):
                t.zip("%d.xlsx" % i, "Name | Remark\nBed | the quincewort corner")
            t.run()
            for i in range(11):
                t.zip("%d.xlsx" % i, "Name | Remark\nBed | the larkspur corner")
            t.reader.raises = {"%d.xlsx" % i: DOWN for i in range(11)}
            for _ in range(5):
                with mock.patch.object(R, "troubles", lambda: {R.PYTHON: "nothing read"} if t.reader.calls else {}):
                    r = t.run()
                self.assertEqual((len(t.reader.calls), r["not_looked"], r.get("docs_deleted", 0)), (1, 10, 0))
                self.assertEqual((fts_hits(t, "quincewort"), len(t.docs("file"))), (10, 10))
            t.reader.raises = {}
            t.run()
            self.assertEqual(fts_hits(t, "larkspur"), 11)

    def test_a_run_that_makes_way_keeps_count(self):
        with T.Tree() as t:
            t.zip("one.xlsx", "Name | Remark\nBed | the quincewort corner")
            t.reader.raises["one.xlsx"] = SLOW
            with mock.patch.object(C, "must_stop", lambda now=False: "way" if t.reader.calls else None):
                t.run()
            self.assertEqual([v[0] for v in json.loads(
                t.q("SELECT value FROM meta WHERE key='file:unread'")[0][0]).values()], [1])

    def test_no_file_name_in_the_rows(self):
        with T.Tree() as t:
            t.zip("rowanberry.xlsx", "Name | Remark\nBed | the quincewort corner")
            t.reader.raises["rowanberry.xlsx"] = SLOW
            t.run()
            self.assertNotIn("rowanberry", str(t.q("SELECT key, value FROM meta")))

    def test_damaged_rows(self):
        for v in ("", "7", "{", '{"a": 1}', '["a", 5]', '{"a": ["x", 1, 2]}', "[" * 5000):
            with self.subTest(v[:20]), T.Tree() as t:
                t.zip("one.xlsx", "Name | Remark\nBed | the quincewort corner")
                db = C.open_index()
                for k in ("file:left", "file:unread"):
                    C.meta_set(db, k, v)
                db.commit()
                db.close()
                self.assertTrue(t.run()["ok"])
                self.assertEqual(fts_hits(t, "quincewort"), 1)


class Converters(unittest.TestCase):
    """The same for Word files and PDFs, in the places of the runner's own watch."""

    def setUp(self):
        w = world()
        self.t = w.__enter__()
        self.addCleanup(w.__exit__, None, None, None)
        real = R._run_tool
        self.end = R._Over("time")

        def runs(state, cmd, copy, *a):
            with open(copy, "rb") as f:
                if b"slow" in f.read():
                    self.tried.append(cmd[0])
                    raise self.end
            return real(state, cmd, copy, *a)
        self.tried = []
        p = mock.patch.object(R, "_run_tool", runs)
        p.start()
        self.addCleanup(p.stop)

    def run_(self):
        del self.tried[:]
        return self.t.collect(["file"])

    def test_three_runs(self):
        for rel in ("docs/letter.docx", "docs/paper.pdf"):
            with self.subTest(rel):
                self.t.write(rel, "a slow text about the quincewort bed, which is long enough for a page")
                self.t.write("z/other.docx", "a letter about the larkspur bed")
                for _ in range(3):
                    self.run_()
                    self.assertEqual((len(self.tried), hits("larkspur")), (1, ["file:z/other.docx"]))
                    self.assertIn("file:" + rel, hits(os.path.basename(rel).split(".")[0]))
                for _ in range(2):
                    self.run_()
                    self.assertEqual(self.tried, [])
                self.t.write(rel, "a quick text about the quincewort bed, which is long enough for a page")
                self.run_()
                self.assertIn("file:" + rel, hits("quincewort"))

    def test_the_ten_minutes_count_them(self):
        """A Word file takes a minute until its time is up. After ten the other Word files wait, not the notes. Files
        tried before share the ten minutes with the new kinds."""
        now, real, runs = [0.0], F.time.monotonic, R._run_tool

        def slow(state, cmd, copy, *a):
            try:
                return runs(state, cmd, copy, *a)
            except R._Over:
                now[0] += 60
                raise
        for i in range(24):
            self.t.write("a/%02d.docx" % i, "a slow text")
        self.t.write("0/one.docx", "a letter about the larkspur bed")
        self.t.write("b/note.md", "# Beds\n\nThe larkspur bed gets its compost in the first week of March, as every year.\n")
        with mock.patch.object(R, "_run_tool", slow), \
                mock.patch.object(F, "time", mock.Mock(monotonic=lambda: now[0] + real() / 1e6)):
            tried = []
            for _ in range(9):
                r = self.t.collect(["file"])
                tried.append((len(self.tried), r.get("left", 0)))
                del self.tried[:]
                self.assertEqual(sorted(hits("larkspur")), ["file:0/one.docx", "file:b/note.md"])
        self.assertEqual(tried[-1], (0, 0))
        self.assertEqual((max(n for n, _left in tried), sum(n for n, _left in tried)), (10, 72), tried)     # three each

    def test_the_ten_minutes_in_the_step_for_names(self):
        """Unchanged Word files that hang while their names are taken: after ten minutes the others wait."""
        now, real, runs = [0.0], F.time.monotonic, R._run_tool
        for i in range(24):
            self.t.write("a/%02d.docx" % i, "a letter about the slow larkspur bed %d" % i)
        with mock.patch.object(R, "_run_tool", lambda state, cmd, copy, *a: pathlib.Path(copy).read_bytes()):
            self.run_()
        db = C.open_index()
        db.execute("DELETE FROM mention_marks")
        db.commit()
        db.close()

        def hangs(*a):
            try:
                return runs(*a)
            except R._Over:
                now[0] += 60
                raise
        with mock.patch.object(R, "_run_tool", hangs), \
                mock.patch.object(F, "time", mock.Mock(monotonic=lambda: now[0] + real() / 1e6)):
            tried = []
            for _ in range(9):
                self.run_()
                tried.append(len(self.tried))
        self.assertEqual((tried[0], max(tried), sum(tried), tried[-1]), (10, 10, 72, 0), tried)      # three each
        self.assertEqual(len(hits("larkspur")), 24)

    def test_many_that_are_read(self):
        """Files that are read don't wait, however long all of them take."""
        now, real, runs = [0.0], F.time.monotonic, R._run_tool

        def takes(*a):
            now[0] += 60
            return runs(*a)
        for i in range(14):
            self.t.write("a/%02d.docx" % i, "a letter about the larkspur bed" if i else "a slow text")
        with mock.patch.object(R, "_run_tool", takes), \
                mock.patch.object(F, "time", mock.Mock(monotonic=lambda: now[0] + real() / 1e6)):
            r = self.run_()
        self.assertEqual((r.get("left", 0), len(hits("larkspur"))), (0, 13))

    def test_read_last(self):
        self.t.write("a/slow.docx", "a slow text")
        self.run_()
        order, real = [], F.read_doc

        def read(p, rel, *a):
            order.append(rel)
            return real(p, rel, *a)
        self.t.write("b/one.docx", "a letter about the larkspur bed")
        self.t.write("c/two.pdf", "a paper about the larkspur bed, which is long enough for a page")
        with mock.patch.object(F, "read_doc", read):
            self.run_()
        self.assertEqual(order, ["b/one.docx", "c/two.pdf", "a/slow.docx"])

    def test_made_again(self):
        """The re-derive gate counts it as a conversion that failed, so it isn't tried in every run for ever."""
        self.t.write("a/one.docx", "a letter about the larkspur bed")
        self.run_()
        self.t.write("a/one.docx", "a slow letter about the larkspur bed")
        staging = self.t.dir / "again"
        staging.mkdir()
        doc = F.rederive("file:a/one.docx", str(staging))
        self.assertEqual(D.take(doc.doc_id, doc.content_hash), ("office", None))
        self.assertEqual([c.text for c in doc.chunks], ["File: a/one.docx"])
        with mock.patch.object(R, "convert", mock.Mock(side_effect=DOWN)), self.assertRaises(D.Unavailable):
            F.rederive("file:a/one.docx", str(staging))

    def test_names_of_files_in_it(self):
        """An unchanged file read once more for the files it mentions: three times, and its text stays."""
        self.t.write("a/one.docx", "a letter about the slow larkspur bed")
        self.end = None
        with mock.patch.object(R, "_run_tool", lambda state, cmd, copy, *a: pathlib.Path(copy).read_bytes()):
            self.run_()
        db = C.open_index()
        db.execute("DELETE FROM mention_marks")
        db.commit()
        db.close()
        self.end = R._Over("time")
        for n in (1, 1, 1, 0, 0):
            self.run_()
            self.assertEqual((len(self.tried), hits("larkspur")), (n, ["file:a/one.docx"]))

class MailsAndPages(unittest.TestCase):
    """The same for mails and web pages. Their readers' own processes make the text; for one with "slow" in it the
    answer comes from here, in the place of the runner's watch: a minute has gone, and the time was up."""

    KINDS = {".eml": "Subject: Beds\n\n%s\n", ".html": "<p>%s</p>\n"}

    def setUp(self):
        w = world()
        self.t = w.__enter__()
        self.addCleanup(w.__exit__, None, None, None)
        RP.open_wall(self)
        self.now, self.tried, self.read, self.late = [0.0], [], [], False
        real, clock = R._record, F.time.monotonic

        def record(module, copy, *a):
            with open(copy, "rb") as f:
                slow = b"slow" in f.read()
            if not slow:
                self.read.append(copy)
                return real(module, copy, *a)
            if self.late is None:
                return child.Text("The larkspur bed")
            self.tried.append(copy)
            self.now[0] += 60
            if self.late:                                # the reader's own limit for the HTML in it
                return child.Text(late=True)
            raise R._Over("time")
        RP.patch(self, R, "_record", record)
        RP.patch(self, F, "time", mock.Mock(monotonic=lambda: self.now[0] + clock() / 1e6))

    def put(self, rel, words):
        self.t.write(rel, self.KINDS[os.path.splitext(rel)[1]] % words)

    def run_(self):
        del self.tried[:], self.read[:]
        return self.t.collect(["file"])

    def test_the_ten_minutes_count_them(self):
        """Ten go, then the others of that kind wait, what the index has of them stays, and the rest is read."""
        self.ten_minutes(".eml", ".html")

    def test_the_ten_minutes_count_pages(self):
        self.ten_minutes(".html", ".eml")

    def ten_minutes(self, ext, other):
        files = ["a%s/%02d%s" % (ext[1:], i, ext) for i in range(24)]
        for i, rel in enumerate(files):
            self.put(rel, "The larkspur bed %d" % i)
        self.run_()
        self.assertEqual(len(hits("larkspur")), 24)
        for i, rel in enumerate(files):
            self.put(rel, "The slow quincewort bed %d" % i)
        self.put("0/one" + ext, "The hellebore bed")         # read before one of its kind was slow
        self.put("z/one" + other, "The hellebore bed")       # after them, of a kind that isn't slow
        got = []
        for n in range(9):
            r = self.run_()
            got.append((len(self.tried), r.get("left", 0)))
            self.assertEqual((len(hits("hellebore")), r["incomplete"], r.get("docs_deleted", 0)), (2, [], 0))
            if n < 4:                            # none was tried three times yet
                self.assertEqual(len(hits("larkspur")), 24)
        self.assertEqual(got[0], (10, 14))
        self.assertEqual(got[-1], (0, 0))
        self.assertEqual((max(n for n, _left in got), sum(n for n, _left in got)), (10, 72), got)  # three each

    def test_those_whose_html_took_all_its_time(self):
        """Such a file has its answer, the header alone. Its minute counts all the same. A page is asked once more, for
        the names in it."""
        self.late = True
        for i in range(24):
            self.put("a/%02d%s" % (i, ".html" if i % 2 else ".eml"), "The slow quincewort bed %d" % i)
        got = [(self.run_().get("left", 0), len(self.tried)) for _ in range(5)]
        self.assertEqual(got, [(14, 10), (4, 15), (0, 9), (0, 2), (0, 0)])

    def test_those_that_take_long_for_other_reasons(self):
        """A mail whose headers took most of a minute is read, and its minute counts."""
        record = R._record

        def takes(module, *a):
            self.now[0] += 50 if module in ("mail", "page") else 0       # the runner's own file is read as well
            return record(module, *a)
        for i in range(30):
            self.put("a/%02d%s" % (i, ".html" if i % 2 else ".eml"), "The larkspur bed %d" % i)
        got = []
        with mock.patch.object(R, "_record", takes):
            for _ in range(4):
                got.append((self.run_().get("left", 0), len([p for p in self.read if p.endswith((".eml", ".html"))])))
        self.assertEqual(got, [(18, 12), (6, 12), (0, 6), (0, 0)])
        self.assertEqual(len(hits("larkspur")), 30)

    def test_the_step_for_names(self):
        """Unchanged pages that hang while their names are taken: after ten minutes the others wait."""
        self.names(72)                                   # three each

    def test_the_step_for_names_and_the_time_for_html(self):
        self.late = True
        self.names(24)

    def test_the_step_for_names_beside_slow_ones_that_are_never_stored(self):
        """Those take all of a run's time in every run; the names in unchanged pages get theirs."""
        redact, record = X.redact_docs, R._record
        for i in range(6):
            self.t.write("z/%02d.html" % i, '<p>The larkspur bed %d and <a href="plan%d.pdf">here</a></p>' % (i, i))
        self.run_()
        rows = "SELECT doc_id, name, whole FROM mentions ORDER BY 1, 2"
        first = self.t.db().execute(rows).fetchall()
        self.assertEqual(len(first), 6)
        db = C.open_index()
        db.execute("DELETE FROM mention_marks")
        db.execute("DELETE FROM mentions")
        db.commit()
        db.close()
        for i in range(12):
            self.put("a/odd%02d.html" % i, "The long quincewort bed %d" % i)

        def takes(module, copy, *a):
            with open(copy, "rb") as f:
                self.now[0] += 15 if b"long" in f.read() else 0
            return record(module, copy, *a)
        with mock.patch.object(R, "_record", takes), mock.patch.object(F, "BUDGET_S", 100), mock.patch.object(
                X, "redact_docs", lambda docs, staging: redact([d for d in docs if "/odd" not in d.path], staging)):
            self.assertEqual(self.run_()["left"], 5)
        self.assertEqual(self.t.db().execute(rows).fetchall(), first)

    def names(self, tries):
        for i in range(24):
            self.put("a/%02d.html" % i, "The slow larkspur bed %d" % i)
        self.late, late = None, self.late
        self.run_()
        self.assertEqual(len(hits("larkspur")), 24)
        self.late = late
        db = C.open_index()
        db.execute("DELETE FROM mention_marks")
        db.commit()
        db.close()
        got = []
        for _ in range(9):
            self.run_()
            got.append(len(self.tried))
        self.assertEqual((max(got), sum(got), got[-1]), (10, tries, 0), got)
        self.assertEqual(len(hits("larkspur")), 24)

    def test_many_that_are_read(self):
        """Files that are read don't wait, however long all of them take: 13 of nine seconds each, where a run has 100
        for the others."""
        record = R._record

        def takes(*a):
            self.now[0] += 9
            return record(*a)
        RP.patch(self, F, "BUDGET_S", 100)
        self.put("a/00.eml", "The slow bed")
        for i in range(1, 14):
            self.put("a/%02d.eml" % i, "The larkspur bed %d" % i)
        with mock.patch.object(R, "_record", takes):
            r = self.run_()
        self.assertEqual((r.get("left", 0), len(hits("larkspur"))), (0, 13))

    def test_slow_ones_that_are_never_stored(self):
        """One whose own name holds a key and one the scan can't finish are read in every run. Where they take more than
        a run's time, every other mail and page still gets its turn, and so do they."""
        for sort, ext, other in (("name", ".eml", ".html"), ("aside", ".html", ".eml")):
            with self.subTest(sort):
                self.never_stored(sort, ext, other)

    def never_stored(self, sort, ext, other):
        redact, record, base, read = X.redact_docs, R._record, sort + ext[1:], []

        def scan(docs, staging):
            if sort == "aside" and any("quincewort" in c.text for d in docs for c in d.chunks):
                raise X.SecretScanError("invented")
            return redact([d for d in docs if sort == "aside" or "/odd" not in d.path], staging)

        def takes(module, copy, *a):
            with open(copy, "rb") as f:
                text = f.read()
            if b"long" in text:
                read.append(text)
                self.now[0] += 15
            return record(module, copy, *a)
        never = [("%s/a/odd%02d%s" % (base, i, ext), "The long quincewort bed %d" % i) for i in range(12)]
        good = [("%s/m/%02d%s" % (base, i, ext), "The long larkspur%s bed %d" % (base, i)) for i in range(10)]
        good += [("%s/z/%02d%s" % (base, i, other), "The larkspur%s bed %d" % (base, i)) for i in range(3)]
        for rel, words in never + good:
            self.put(rel, words)
        self.put(base + "/0/one" + ext, "The slow bed")  # tried without an answer, three times in all
        words, tried, most = "larkspur" + base, 0, 0
        with mock.patch.object(R, "_record", takes), mock.patch.object(X, "redact_docs", scan), \
                mock.patch.object(F, "BUDGET_S", 100):
            for run in range(14):
                del read[:]
                self.assertEqual(self.run_()["incomplete"], [])
                tried, most = tried + len(self.tried), max(most, len(read))
                if run == 4:
                    self.assertEqual(len(hits(words)), 13)
                    self.put(base + "/m/new" + ext, "The long hellebore%s bed" % base)
                if run == 9:
                    self.assertEqual(len(hits("hellebore" + base)), 1)
            self.assertEqual((tried, most), (3, 7))
            odd = set()
            for _ in range(2):                           # two runs are enough for the twelve
                del read[:]
                self.run_()
                odd.update(read)
            self.assertEqual(len(odd), 12)
        for rel, _words in never + good:                 # the next sort begins with a tree of its own
            (self.t.files_root / rel).unlink()

    def test_the_order_of_those_that_were_left(self):
        ctx = mock.Mock(meta={F._Waits.LEFT: json.dumps([F._Waits._of(x) for x in "abcd"])}, meta_out={}, limit=None,
                        walks=None, all_seen=False)
        for whole, want in ((True, "bdxy"), (False, "bcdxy")):
            ctx.all_seen, waits = whole, F._Waits(ctx)
            for x in "abd":
                waits.meet(x)
            for x in "xdyb":
                waits.leave(x)
            waits.store()
            self.assertEqual(json.loads(ctx.meta_out[waits.LEFT]), [waits._of(x) for x in want])

    def test_processor_time(self):
        """Two seconds of it count, however short they were by the clock, and nine by the clock alone don't."""
        record, used = R._record, [0.0]

        def takes(module, *a):
            if module in ("mail", "page"):
                self.now[0] += 9
                used[0] += busy
            return record(module, *a)
        RP.patch(self, F, "BUDGET_S", 25)
        RP.patch(self, F, "_used", lambda: used[0])
        RP.patch(self, R, "_record", takes)
        for busy, left in ((1.9, 0), (2, 5)):
            for i in range(8):
                self.put("a/%02d%s" % (i, ".html" if i % 2 else ".eml"), "The larkspur bed %d of %s" % (i, busy))
            self.assertEqual(self.run_().get("left", 0), left)

    def test_what_a_reader_used(self):
        """The processor time of a mail's own process counts for it, in the run's own figures."""
        used = F._used()
        subprocess.run([sys.executable, "-c", "import time\nwhile time.process_time() < 0.3: pass"], check=True)
        self.assertGreater(F._used() - used, 0.25)

    def test_the_names_in_a_page_that_is_read_again(self):
        self.t.write("a/p.html", '<p>The <a href="../b/plan.smmx?x=1#y">here</a> and <a href="x">My Bed.key</a></p>')
        self.run_()
        rows = "SELECT name, whole FROM mentions ORDER BY 1"
        first = self.t.db().execute(rows).fetchall()
        self.assertEqual({n for n, _whole in first}, {"../b/plan.smmx", "My Bed.key"})
        db = C.open_index()
        db.execute("DELETE FROM mention_marks")
        db.execute("DELETE FROM mentions")
        db.commit()
        db.close()
        self.run_()
        self.assertEqual(self.t.db().execute(rows).fetchall(), first)

    def test_while_python_does_not_work(self):
        """Nothing is known of such a file then: it waits, what the index has stays, and no try is counted."""
        self.put("a/one.eml", "The larkspur bed")
        self.put("a/two.html", "The larkspur bed")
        self.run_()
        self.put("a/one.eml", "The quincewort bed")
        self.put("a/two.html", "The quincewort bed")
        self.t.write("b/note.md", "# Beds\n\nThe quincewort bed gets its compost in March, as it does every year.\n")
        with mock.patch.object(R, "SANDBOX_EXEC", "/usr/bin/false"):
            for _ in range(4):
                r = self.run_()
                # the first of them told that it doesn't work, the other wasn't tried
                self.assertEqual(([c for c in self.read if not c.endswith(".zip")], r["not_looked"], r["errors"]),
                                 (self.read[:0], 1, 1))
                self.assertEqual((sorted(hits("larkspur")), hits("quincewort")),
                                 (["file:a/one.eml", "file:a/two.html"], ["file:b/note.md"]))
        self.run_()
        self.assertEqual((hits("larkspur"), len(hits("quincewort"))), ([], 3))


class Told(unittest.TestCase):
    def test_which_errors_are_about_the_file(self):
        """A file's time that was up and a signal from outside are; a limit marks the file, the rest is the program's."""
        with world() as t:
            t.write("a/one.docx", "a letter")
            p = str(t.files_root / "a/one.docx")
            cmd = [F.TEXTUTIL, "-convert", "txt", "-stdout", "-noload", p]
            R.begin()
            for end, told in ((R._Over("time"), True), (R._Died(-15), True), (R._Over("memory"), None)):
                R.convert("textutil", cmd, p, 60)
                with mock.patch.object(R, "_run_tool", mock.Mock(side_effect=end)):
                    with self.assertRaises(OSError) as e:
                        R.convert("textutil", cmd, p, 60)
                if told is None:
                    self.assertIsInstance(e.exception, R.NotRead)
                else:
                    self.assertIs(e.exception.about_file, told)
            for end in (R._Over("time"), R._Died(-15)):  # one that is read by a module
                with self.assertRaises(R.NotLooked) as e, R._judged("tables", p):
                    raise end
                self.assertTrue(e.exception.about_file)
            for e in (R._waits("textutil", "it was ended by signal 15"), R.Stopped("this step has to end"), DOWN):
                self.assertFalse(e.about_file)
        self.assertEqual(events("nothing"), [])


if __name__ == "__main__":
    unittest.main()
