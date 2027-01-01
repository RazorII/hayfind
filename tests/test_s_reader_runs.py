"""test_s_reader_runs.py: what a run of the files reader keeps and marks when a file or a converter fails.

    scripts/run-tests.sh test_s_reader_runs

A file that can't be read is marked and not opened again until it changes. "Couldn't look" is something else: a
converter that fails, runs out of time or has to stop marks nothing, what is indexed stays, and the next run reads it.
The converters are test_s_derived's stand-ins, and the files their plain text.
"""
from __future__ import annotations

import json
import os
import sqlite3
import time
import unittest
from unittest import mock

from _derived_checks import C, D, events, files_reader as F, fts_hits, world  # noqa: E402
import _reader_process as RP  # noqa: E402

from hayfind import redact as X  # noqa: E402
from hayfind.readers import child  # noqa: E402
from hayfind.readers import runner as R  # noqa: E402

TEN = {"docs/letter-%d.docx" % i: "The invented letter number %d about the garden gate" % i for i in range(10)}


def ids(names):
    return sorted("file:" + n for n in names)


class Case(unittest.TestCase):
    def setUp(self):
        w = world()
        self.t = w.__enter__()
        self.addCleanup(w.__exit__, None, None, None)

    def write(self, files, mtime=None):
        for rel, text in files.items():
            self.t.write(rel, text)
            if mtime:
                os.utime(str(self.t.files_root / rel), (mtime, mtime))

    def keys(self):
        return dict(self.t.db().execute("SELECT doc_id, source_key FROM documents WHERE state='live'"))

    def newest(self):
        return json.loads(self.t.db().execute("SELECT stats FROM runs ORDER BY rowid DESC LIMIT 1").fetchone()[0])


class TestAConverterThatFails(Case):
    def test_for_a_whole_run_ten_indexed_files_stay_and_none_is_marked(self):
        self.write(TEN)
        self.t.collect(["file"])
        self.assertEqual(fts_hits("gate"), ids(TEN))
        before = self.keys()
        changed = {k: v + " and the shed" for k, v in TEN.items()}
        self.write(changed)
        self.write({"docs/new.docx": "A new letter about the shed"})
        self.t.tools.set("textutil", "known", "fail")
        self.t.collect(["file"])
        self.assertEqual((fts_hits("gate"), fts_hits("shed")), (ids(TEN), []))
        self.assertEqual(self.keys(), before)
        self.assertIn("nothing read", self.newest()["reader.textutil"])
        self.t.tools.set("textutil", "known", "well")
        self.t.collect(["file"])
        self.assertEqual(fts_hits("shed"), ids(list(TEN) + ["docs/new.docx"]))
        self.assertNotIn("reader.textutil", self.newest())

    def test_from_the_third_file_on(self):
        self.write(TEN)
        n, real = [], R._run_tool

        def runs(state, cmd, copy, *a):
            n.append(1)
            if len(n) > 3:                               # the known file and two letters
                raise R._Died(3)
            return real(state, cmd, copy, *a)
        with mock.patch.object(R, "_run_tool", runs):
            self.t.collect(["file"])
        self.assertEqual(len(fts_hits("gate")), 2)
        self.assertEqual(len(self.keys()), 2)
        self.t.collect(["file"])
        self.assertEqual(fts_hits("gate"), ids(TEN))

    def test_without_the_wall_a_pdf_is_read(self):
        RP.patch(self, R, "SANDBOX_EXEC", "/usr/bin/false")
        self.write({"docs/a.pdf": "The kettle descaling guide: citric acid, one spoon per litre, boil and rinse."})
        self.t.collect(["file"])
        self.assertEqual(fts_hits("kettle"), ["file:docs/a.pdf"])
        self.assertIn("without the wall", self.newest()["reader.pdftotext"])

    def test_without_the_wall_a_text_with_a_word_ending_waits(self):
        RP.patch(self, R, "SANDBOX_EXEC", "/usr/bin/false")
        self.write({"docs/a.docx": "a text", "docs/b.docx": "<html><p>a page</p></html>",
                    "docs/c.docx": "{\\rtf1 a letter}"})
        self.t.collect(["file"])
        self.assertEqual(sorted(self.keys()), ["file:docs/c.docx"])

    def test_one_file_that_cant_be_read_is_marked_and_not_opened_again(self):
        self.write({"docs/a.docx": "a good letter", "docs/b.docx": "a poisoned letter"})
        self.t.tools.set("textutil", "failon", "poisoned")
        self.t.collect(["file"])
        self.assertEqual(sorted(self.keys()), ["file:docs/a.docx", "file:docs/b.docx"])
        self.t.collect(["file"])                         # once more for the files it mentions, like every file
        self.t.tools.clear_calls()
        self.t.collect(["file"])
        self.assertEqual(self.t.tools.calls(), [])


class TestTheClockAndTheLock(Case):
    def test_a_file_out_of_time_isnt_marked(self):
        self.write({"docs/a.docx": "a good letter"})
        self.t.collect(["file"])
        self.write({"docs/a.docx": "a slow letter", "docs/b.docx": "a slow one, too"})
        real = R._run_tool

        def runs(state, cmd, copy, *a):
            with open(copy, "rb") as f:
                if b"slow" in f.read():
                    raise R._Over("time")
            return real(state, cmd, copy, *a)
        with mock.patch.object(R, "_run_tool", runs):
            self.t.collect(["file"])
        self.assertEqual((fts_hits("good"), fts_hits("slow")), (["file:docs/a.docx"], []))
        self.assertEqual(sorted(self.keys()), ["file:docs/a.docx", "file:docs/b.docx"])       # a new one by its name
        self.t.collect(["file"])
        self.assertEqual((fts_hits("good"), fts_hits("slow")), ([], ["file:docs/a.docx", "file:docs/b.docx"]))

    def test_a_stop_in_the_middle_of_a_file(self):
        self.write({"docs/a.docx": "a good letter"})
        self.t.collect(["file"])
        self.write({"docs/a.docx": "a changed letter"})
        self.t.tools.set("textutil", "sleep", "20")
        t, asked = time.monotonic(), []

        def stop(now=False):
            if [c for c in self.t.tools.calls() if "changed" not in c]:
                asked.append(time.monotonic())
                return "way"
            return None
        self.t.tools.clear_calls()
        with mock.patch.object(C, "must_stop", stop):
            self.t.collect(["file"])
        self.assertTrue(asked)
        self.assertLess(time.monotonic() - asked[0], 2)
        self.assertLess(time.monotonic() - t, 15)
        self.assertEqual(fts_hits("good"), ["file:docs/a.docx"])
        self.assertEqual(events("convert-failed"), [])
        self.t.tools.set("textutil", "sleep", "0")
        self.t.collect(["file"])
        self.assertEqual(fts_hits("changed"), ["file:docs/a.docx"])


class TestAnyErrorOfOneFile(Case):
    """Whatever error one file ends in, the others are read. The index's own and the secret scan's end the run."""

    ERRORS = (KeyError("x"), AttributeError("x"), TypeError("x"), RecursionError("x"), MemoryError(), AssertionError(),
              IndexError("x"), ZeroDivisionError("x"), RuntimeError("x"), OSError("x"), ValueError("x"))
    THEIRS = (sqlite3.OperationalError("x"), X.SecretScanError("x"))
    FILES = {"a/one.eml": "Subject: Beds\n\nThe larkspur bed\n", "a/one.html": "<p>The larkspur bed</p>",
             "a/one.docx": "The larkspur bed", "a/one.pdf": "The larkspur bed gets its compost in March every year.",
             "a/one.md": "# Beds\n\nThe larkspur bed gets its compost in the first week of March, as every year.\n"}

    def setUp(self):
        super().setUp()
        RP.open_wall(self)
        self.write(self.FILES)
        self.t.collect(["file"])
        self.assertEqual(fts_hits("larkspur"), ids(self.FILES))

    def fails(self, name, error, at):
        """files.<name>, which raises `error` for the file `at`"""
        real = getattr(F, name)

        def read(p, rel, *a, **kw):
            if rel == at:
                raise error
            return real(p, rel, *a, **kw)
        return mock.patch.object(F, name, read)

    def test_while_it_is_read(self):
        for n, error in enumerate(self.ERRORS):
            word = "quincewort%s" % "abcdefghijklmnop"[n]
            self.write({k: v.replace("larkspur", "larkspur " + word) for k, v in self.FILES.items()})
            bad = sorted(self.FILES)[n % len(self.FILES)]
            with self.subTest(type(error).__name__, bad=bad), self.fails("read_doc", error, bad):
                r = self.t.collect(["file"])
                self.assertEqual((r["errors"], r["incomplete"]), (1, []))
                self.assertEqual(fts_hits(word), ids(set(self.FILES) - {bad}))
                self.assertEqual(fts_hits("larkspur"), ids(self.FILES))          # the text it had stays
            self.t.collect(["file"])
            self.assertEqual(fts_hits(word), ids(self.FILES))
        self.assertEqual({e["error"].split(":")[0] for e in events("read-error")} & {"KeyError", "MemoryError"},
                         {"KeyError", "MemoryError"})

    def marks(self):
        return {r[0] for r in self.t.db().execute("SELECT doc_id FROM mention_marks")}

    def test_while_its_names_are_taken(self):
        marks = self.marks()
        self.assertGreater(len(marks), 2)
        for error in self.ERRORS:
            db = C.open_index()
            db.execute("DELETE FROM mention_marks")
            db.commit()
            db.close()
            with self.subTest(type(error).__name__), self.fails("_names_again", error, "a/one.docx"):
                self.t.collect(["file"])
            self.assertEqual(self.marks(), marks - {"file:a/one.docx"})
            self.t.collect(["file"])
            self.assertEqual(self.marks(), marks)

    def test_while_it_is_read_once_more(self):
        for error in self.ERRORS:
            with self.subTest(type(error).__name__), self.fails("read_doc", error, "a/one.pdf"), \
                    self.assertRaises(D.Unavailable):
                F.rederive("file:a/one.pdf", str(RP.tmpdir(self)))
        for error in self.THEIRS:
            with self.subTest(type(error).__name__), self.fails("read_doc", error, "a/one.pdf"), \
                    self.assertRaises(type(error)):
                F.rederive("file:a/one.pdf", str(RP.tmpdir(self)))

    def test_an_error_of_the_index_ends_the_run(self):
        self.write({k: v.replace("larkspur", "larkspur quincewort") for k, v in self.FILES.items()})
        for name in ("read_doc", "_names_again"):
            for error in self.THEIRS:
                if name == "_names_again":
                    self.t.collect(["file"])
                    db = C.open_index()
                    db.execute("DELETE FROM mention_marks")
                    db.commit()
                    db.close()
                with self.subTest(name, error=type(error).__name__), self.fails(name, error, "a/one.docx"), \
                        self.assertRaises(type(error)):
                    self.t.collect(["file"])

    def test_a_mail_and_a_page_their_reader_fails_over(self):
        """Marked, found by their names, and not opened again until they change."""
        real = R._record

        def record(module, copy, *a):
            with open(copy, "rb") as f:
                if b"poisoned" in f.read():
                    raise R.NotRead("the file can't be read (KeyError)")
            return real(module, copy, *a)
        self.write({"a/bad.eml": "Subject: Oak\n\nThe poisoned bed\n", "a/bad.html": "<p>The poisoned bed</p>",
                    "a/good.eml": "Subject: Oak\n\nThe quincewort bed\n", "a/good.html": "<p>The quincewort bed</p>"})
        with mock.patch.object(R, "_record", record):
            r = self.t.collect(["file"])
            self.assertEqual((r["errors"], r["incomplete"]), (2, []))
            self.assertEqual(fts_hits("quincewort"), ["file:a/good.eml", "file:a/good.html"])
            self.assertEqual(fts_hits("bad"), ["file:a/bad.eml", "file:a/bad.html"])
        self.t.collect(["file"])
        with mock.patch.object(R, "_record", side_effect=AssertionError("opened")):
            self.assertEqual(self.t.collect(["file"]).get("errors", 0), 0)
        self.write({"a/bad.eml": "Subject: Oak\n\nThe quincewort bed\n", "a/bad.html": "<p>The quincewort bed</p>"})
        self.t.collect(["file"])
        self.assertEqual(len(fts_hits("quincewort")), 4)


class TestTheSniffInARun(Case):
    def test_a_file_of_another_kind_is_kept_by_its_name(self):
        self.t.write("docs/x.docx", "")
        (self.t.files_root / "docs" / "scan.docx").write_bytes(RP.pdf("telling"))
        self.t.collect(["file"])
        self.assertEqual(fts_hits("scan"), ["file:docs/scan.docx"])
        self.assertEqual(fts_hits("telling"), [])
        for e in events():
            self.assertNotIn("telling", str(e))


if __name__ == "__main__":
    unittest.main()
