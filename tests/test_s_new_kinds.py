#!/usr/bin/python3
"""test_s_new_kinds.py: the kinds with a reader module of their own in the index job (readers/formats.py, files.py).

- One is a document like any other: marked as a table or not, a piece per place, its producer kept, read again when its
  rules move, and the files it mentions shown. What says "locked" or can't be read is found by its name.
- A kind whose reader or guard isn't there now keeps what was read, and nothing new of it is.

Every file is invented, and the readers are stand-ins (_kinds_tree.py). stdlib only; runs on /usr/bin/python3 3.9."""
from __future__ import annotations

import contextlib
import io
import json
import os
import runpy
import sys
import unittest
from unittest import mock

import _kinds_tree as T
import _reader_process as RP
from _kinds_tree import C, F, FM, K, L
from hayfind import derived as D
from hayfind import mentions as M
from hayfind import order

SHEET = "# Garden\nplant | bed\nquincewort | north\n"


class Documents(unittest.TestCase):
    def test_marked_and_cut_by_place(self):
        with T.Tree() as t:
            t.zip("a/beds.xlsx", "title: Beds\n" + SHEET + "# Shed\ntool | where\nbillhook | wall\n")
            t.zip("a/talk.pptx", "# One\nmarrowfat peas\n# Two\nsecond slide\n")
            t.write("a/list.csv", "plant | bed\nsalsify | south\n")
            t.write("a/note.md", "# Note\n\nJust words about the garden and nothing else at all here.\n")
            r = t.run()
            self.assertEqual(r["docs_changed"], 4)
            kinds = {n: t.doc("file:a/" + n)["extra"]["kind"] for n in ("beds.xlsx", "talk.pptx", "list.csv", "note.md")}
            self.assertEqual(kinds, {"beds.xlsx": "table", "talk.pptx": "other", "list.csv": "table",
                                     "note.md": "other"})
            self.assertEqual(kinds["beds.xlsx"], order.TABLE)
            beds = t.texts("file:a/beds.xlsx")
            self.assertEqual(len(beds), 2)               # a sheet each
            self.assertTrue(beds[0].startswith("File: a/beds.xlsx › Beds\nGarden\n"))
            self.assertNotIn("billhook", beds[0])
            self.assertEqual(len(t.texts("file:a/talk.pptx")), 2)
            self.assertEqual(t.doc("file:a/beds.xlsx")["title"], "Beds")
            r = t.run()
            self.assertEqual((r.get("docs_changed", 0), t.reader.calls), (0, []))

    def test_pieces_keep_their_place(self):
        rec = T.record("# Garden\n" + "".join("p%d | b\n" % i for i in range(25)) + "# Words\none\ntwo\n")
        with T.Tree():
            got = FM.pieces(rec)
        self.assertEqual([p.place for p in got], [
            FM.Place("sheet", 1, "Garden", 1, 10, False), FM.Place("sheet", 1, "Garden", 11, 20, False),
            FM.Place("sheet", 1, "Garden", 21, 25, False), FM.Place("page", 2, "Words", None, None, False)])
        self.assertEqual(got[3].text, "one\ntwo")
        doc = F.chunks_for("a.xlsx", "sheet", "", "", None, got)
        self.assertEqual([c.text.split("\n", 1)[1] for c in doc], [p.text for p in got])

    def test_locked_and_unreadable_are_found_by_name(self):
        with T.Tree() as t:
            t.zip("bank.xlsx", "!locked")
            t.zip("torn.pptx", "!unreadable")
            r = t.run()
            self.assertEqual(t.text("bank.xlsx"), "File: bank.xlsx")
            self.assertEqual(t.text("torn.pptx"), "File: torn.pptx")
            self.assertEqual(r["errors"], 1)             # a password isn't an error
            t.run()
            self.assertEqual(t.reader.calls, [])

    def test_a_password_takes_the_text_away(self):
        with T.Tree() as t:
            t.zip("beds.xlsx", SHEET)
            t.run()
            self.assertIn("quincewort", t.text("beds.xlsx"))
            t.zip("beds.xlsx", "!locked now")
            t.run()
            self.assertNotIn("quincewort", t.text("beds.xlsx"))

    def test_cut_is_marked_and_counted(self):
        with T.Tree() as t:
            t.zip("beds.xlsx", SHEET + "!cut | x\n")
            r = t.run()
            self.assertEqual(r["truncated"], 1)
            self.assertIs(t.doc("file:beds.xlsx")["extra"]["truncated"], True)

    def test_a_key_is_no_presentation(self):
        with T.Tree() as t:
            t.write("server.key", b"0\x82\x04\xa3 not a presentation")
            t.zip("talk.key", "# One\nmarrowfat\n")
            t.run()
            self.assertEqual(t.docs("file"), {"file:talk.key"})
            self.assertEqual(t.reader.calls, ["talk.key"])
            t.write("talk.key", b"0\x82\x04\xa3 another")
            t.run()
            self.assertEqual(t.docs("file"), set())

    def looked_at(self, t, **kw):
        """The files named .key that a run opened to see what they are."""
        seen, real = [], F._is_key
        with mock.patch.object(F, "_is_key", lambda p, rel, *a: seen.append(rel) or real(p, rel, *a)):
            r = t.run(**kw)
        self.assertEqual((r["ok"], r.get("errors", 0)), (True, 0))
        return sorted(n for n in seen if n.endswith(".key"))

    def test_a_key_is_looked_at_once(self):
        """Until it is another file, by its size or its time; and in a run that looks at everything again."""
        with T.Tree() as t:
            names = ["Passwords.key", "a/other.key"] + ["a/%02d.key" % i for i in range(20)]
            for n in names:
                t.write(n, b"0\x82\x04\xa3 not a presentation")
            t.zip("talk.key", "# One\nmarrowfat\n")
            self.assertEqual(self.looked_at(t), sorted(names + ["talk.key"]))
            row = t.q("SELECT value FROM meta WHERE key='file:keys'")[0][0]
            self.assertEqual((len(json.loads(row)), "other" in row), (22, False))
            for _ in range(2):
                self.assertEqual((self.looked_at(t), t.docs("file")), ([], {"file:talk.key"}))
            self.assertEqual(self.looked_at(t, full=True), sorted(names + ["talk.key"]))
            self.assertEqual(self.looked_at(t), [])
            t.write("a/00.key", b"0\x82\x04\xa3 not a presentation, either")
            os.utime(str(t.files_root / "a/01.key"), (1.7e9, 1.7e9))
            t.zip("a/02.key", "# Two\nlarkspur\n")
            os.unlink(str(t.files_root / "a/03.key"))
            self.assertEqual(self.looked_at(t), ["a/00.key", "a/01.key", "a/02.key"])
            self.assertEqual((self.looked_at(t), t.docs("file")), ([], {"file:talk.key", "file:a/02.key"}))
            self.assertEqual(len(json.loads(t.q("SELECT value FROM meta WHERE key='file:keys'")[0][0])), 20)

    def test_a_key_in_a_run_of_a_part(self):
        """Such a run forgets none of the others."""
        with T.Tree() as t:
            for n in ("a/one.key", "b/two.key"):
                t.write(n, b"0\x82\x04\xa3 not a presentation")
            t.run()
            t.write("a/three.key", b"0\x82\x04\xa3 not a presentation")
            self.assertEqual(self.looked_at(t, folder=str(t.files_root / "a")), ["a/three.key"])
            self.assertEqual(self.looked_at(t), [])

    def test_a_key_that_becomes_a_presentation_at_the_same_time(self):
        """A run with --all finds it, also one of a part, and what an earlier one noted is gone."""
        for part in (False, True):
            with self.subTest(part=part), T.Tree() as t:
                self.becomes(t, folder=str(t.files_root / "a") if part else None)

    def becomes(self, t, folder):
        data = T.ZIP + b"# One\nmarrowfat\n"
        p = str(t.write("a/talk.key", bytes(len(data))))
        os.utime(p, (1.7e9, 1.7e9))
        t.run()
        t.write("a/talk.key", data)
        os.utime(p, (1.7e9, 1.7e9))
        self.assertEqual((self.looked_at(t), t.docs("file")), ([], set()))
        self.looked_at(t, full=True, folder=folder)
        for _ in range(2):
            self.assertEqual(t.docs("file"), {"file:a/talk.key"})
            self.looked_at(t)

    def test_off_keeps_what_was_read(self):
        with T.Tree() as t:
            t.zip("beds.xlsx", SHEET)
            t.run()
            t.on.clear()
            t.zip("other.xlsx", SHEET)
            t.zip("beds.xlsx", "changed | since\n")
            t.run()
            self.assertEqual((t.docs("file"), t.reader.calls), ({"file:beds.xlsx"}, []))
            self.assertIn("quincewort", t.text("beds.xlsx"))

    def test_a_table_needs_the_rows_cut(self):
        with T.Tree(on=(".xls", ".numbers", ".pptx")):
            self.assertEqual({k.kind for k in FM.on().values()}, {"slides"})

    def test_the_mark_alone_rewrites_nothing(self):
        """An index from before the mark: a file read once more for its names is not written for it."""
        with T.Tree() as t:
            t.write("note.md", "# Note\n\nThe plan is in budget.xlsx and nothing else is said here at all.\n")
            t.run()
            db = t.db()
            d = db.execute("SELECT extra FROM documents").fetchone()[0]
            extra = {k: v for k, v in json.loads(d).items() if k != "kind"}
            db.execute("UPDATE documents SET extra=?", (json.dumps(extra),))
            db.commit()
            p = t.files_root / "note.md"
            doc = F.read_doc(str(p), "note.md", p.stat(), T.SC.C.ScanCtx(
                full=True, known={}, stats=T.SC.L.collections.Counter(), staging=C.P.staging))
            self.assertEqual(doc.extra["kind"], "other")
            self.assertTrue(L._as_stored(db, doc))


class Again(unittest.TestCase):
    def test_every_place_knows_every_kind(self):
        new = {k.kind for k in K.KINDS.values()} - {K.ARCHIVE}
        self.assertTrue(new <= set(D.REDERIVERS))
        self.assertEqual(new - M.KINDS, {"emlx"})                       # as a mail in an .eml file
        self.assertNotIn(K.ARCHIVE, D.REDERIVERS)
        self.assertEqual(set(F.KIND) & set(K.KINDS), set())              # F.kind_of asks F.KIND alone first
        with T.Tree() as t:
            self.assertEqual(set(F.current_producers()) - {"pdf", "office", "eml"}, {"sheet", "csv", "slides"} | {
                K.KINDS[".key"].kind})
            self.assertEqual(F.producer("sheet")["engines"]["sheet_rules"], "1")
            t.zip("a.xlsx", SHEET), t.zip("b.xlsm", SHEET)
            t.on.add(".xlsm")
            t.run()
            self.assertEqual(sorted(F.documents_of(t.db(), "sheet")), ["file:a.xlsx", "file:b.xlsm"])

    def test_new_rules_read_it_again(self):
        with T.Tree() as t:
            t.zip("beds.xlsx", SHEET)
            t.run()
            doc = F.rederive("file:beds.xlsx", C.P.staging)
            self.assertIn("quincewort", doc.chunks[0].text)
            self.assertEqual(D.take("file:beds.xlsx", doc.content_hash)[0], "sheet")
            before = D.producer_key(F.producer("sheet"))
            t.sheets.RULES = "2"
            self.assertNotEqual(before, D.producer_key(F.producer("sheet")))
            t.on.clear()
            FM.fresh()
            self.assertIsNone(F.rederive("file:beds.xlsx", C.P.staging))

    def test_as_a_program(self):
        """The index job starts derived.py by its name: it has to find the producers the reader hands over."""
        RP.open_wall(self)
        with T.Tree() as t:
            t.write("mail/note.eml", "From: a@example.com\nSubject: Beds\n\nThe quincewort goes north this year.\n")
            with mock.patch.object(F, "EML_RULES", "0"):
                t.run()
            for cmd in ("check", "sample"):
                out = io.StringIO()
                with mock.patch.object(sys, "argv", ["derived", cmd]), contextlib.redirect_stdout(out):
                    with self.assertRaises(SystemExit) as done:
                        runpy.run_module("hayfind.derived", run_name="__main__", alter_sys=True)
                self.assertEqual(done.exception.code, 0)
            self.assertIn("eml: 1 documents re-derived", out.getvalue())

    def test_a_worse_version_is_held_back(self):
        with T.Tree() as t:
            for i in range(4):
                t.zip("s%d.xlsx" % i, "# G%d\n" % i + "".join("quincewort %d %d | bed of the north wall\n" % (i, n)
                                                              for n in range(8)))
            t.run()
            D.check(out=lambda *a: None)
            t.sheets.RULES = "2"
            t.reader.answer = "x | y\n"
            D.check(out=lambda *a: None)
            D.gate("sheet", out=lambda *a: None)
            D.apply(out=lambda *a: None)
            for i in range(4):
                self.assertIn("quincewort %d 7" % i, t.text("s%d.xlsx" % i))
            self.assertEqual(t_verdict(), [("sheet", "skip", "worse")])

    def test_a_sheet_that_names_a_file_shows_it(self):
        with T.Tree() as t:
            t.write("maps/orchard.smmx", b"\x00\x01mind map")
            t.zip("beds.xlsx", "# G\nwhat | where\norchard.smmx | the plan of it\n")
            t.run()
            shown = M.of(t.db(), "file:beds.xlsx", "file", "beds.xlsx")
            self.assertIn("orchard.smmx", repr(shown))


def t_verdict():
    import sqlite3
    con = sqlite3.connect(str(D.path()))
    try:
        return con.execute("SELECT source_kind, verdict, reason FROM rederive_verdict").fetchall()
    finally:
        con.close()


if __name__ == "__main__":
    unittest.main()
