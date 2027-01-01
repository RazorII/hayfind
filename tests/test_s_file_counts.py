"""test_s_file_counts.py: what `status` says became of the files: the numbers add up to the files on the disk, they name
none, and `status --files` names them.

Every file is invented. stdlib only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import argparse
import collections
import contextlib
import io
import json
import os
import stat
import unittest
from unittest import mock

import _kinds_tree as T
from test_s_collect import C, fts_hits
from test_s_logged_files import KEY
from test_s_reader_waits import DOWN, SLOW

from hayfind import cmd_status, file_counts as FC
from hayfind.readers import files as F, names as N, runner as R

NOTE = "# Beds\n\nThe quincewort corner gets its compost in March.\n"
SHEET = "Name | Remark\nBed %d | the quincewort corner"


class Counts(unittest.TestCase):
    def setUp(self):
        self.t = T.Tree()
        self.t.__enter__()
        self.addCleanup(self.t.__exit__, None, None, None)
        p = mock.patch.dict(os.environ, HAYFIND_HOME=str(C.HOME))
        p.start()
        self.addCleanup(p.stop)

    def files(self):
        return cmd_status.gather_status(scan=True).get("files")

    def text(self):
        return cmd_status.render_status(cmd_status.gather_status(scan=True))

    def names(self, as_json=True):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(cmd_status.cmd_status(argparse.Namespace(files=True, json=as_json, no_scan=False)), 0)
        return json.loads(out.getvalue()) if as_json else out.getvalue()

    def some(self):
        t = self.t
        t.write("a/one.md", NOTE)
        t.zip("a/two.xlsx", SHEET % 2)
        t.zip("a/cut.xlsx", "!cut\n" + SHEET % 3)
        t.zip("a/shut.xlsx", "!locked")
        t.zip("a/torn.pptx", "!unreadable")
        t.zip("a/logins.xlsx", SHEET % 4)
        t.zip("a/slow.xlsx", SHEET % 5)
        t.zip("a/down.xlsx", SHEET % 6)
        t.reader.raises.update({"slow.xlsx": SLOW, "down.xlsx": DOWN})
        big = t.write("a/big.md", NOTE)
        os.truncate(str(big), F.MAX_TEXT_BYTES + 1)

    def test_they_add_up_to_the_files_on_the_disk(self):
        self.some()
        for _ in range(2):                               # the same once the index knows them
            self.t.run()
            got = self.files()
            self.assertEqual(got["text"], {"searchable": 1, "too_big": 1})
            self.assertEqual(got["slides"], {"damaged": 1})
            got["table"].pop("again", None)              # the slow one, when the other one came first
            self.assertEqual(got["table"], {"searchable": 2, "cut": 1, "locked": 1, "password_name": 1, "no_answer": 1,
                                            "not_looked": 1})
            disk = sum(len(names) for _d, _s, names in os.walk(str(self.t.files_root)))
            self.assertEqual(sum(n for c in got.values() for k, n in c.items() if k not in FC.BESIDE),
                             disk)
        shown = self.text()
        self.assertIn("  Spreadsheets         2 searchable · 1 only in part · ", shown)
        self.assertIn(" · 1 not looked at, see `hayfind doctor` · 1 couldn't be read within the limits · 1 with a password · "
                      "1 named like a password list, never opened\n", shown)
        for text in (shown, json.dumps(cmd_status.gather_status(scan=True))):
            for name in ("shut", "torn", "slow", "logins", "big.md"):
                self.assertNotIn(name, text)

    def test_the_names_for_a_person(self):
        self.some()
        self.t.run()
        got = self.names()
        self.assertEqual({w: [os.path.basename(p) for p in v] for w, v in got.items()}, {
            "cut": ["cut.xlsx"], "locked": ["shut.xlsx"], "damaged": ["torn.pptx"], "password_name": ["logins.xlsx"],
            "no_answer": ["slow.xlsx"], "not_looked": ["down.xlsx"], "too_big": ["big.md"]})
        self.agree()
        self.assertIn("With a password (1):\n  ", self.names(False))

    def test_the_line_about_the_names_is_there_when_there_are_some(self):
        """`status --files` has no list of the files of a kind that isn't read."""
        for more, there in (({"not_read": 3}, False), ({"members_left": 2}, False), ({"members_left": 2, "not_read": 3}, False),
                            ({"not_read": 3, "aside": 1}, True), ({"members": 2, "members_name": 1}, True), ({}, False)):
            with self.subTest(more=more):
                self.assertEqual(FC.MORE in FC.lines({"table": dict({"searchable": 1}, **more)}), there)
        self.assertEqual(FC.lines({"table": {"searchable": 1, "aside": 1}})[1],
                         "  Spreadsheets         1 searchable · 1 couldn't be checked for keys and passwords")

    def test_a_file_with_an_older_text_is_counted_once(self):
        self.t.zip("a/two.xlsx", SHEET % 2)
        self.t.run()
        self.t.zip("a/two.xlsx", SHEET % 3)
        self.t.reader.raises["two.xlsx"] = DOWN
        self.t.run()
        self.assertEqual(self.files(), {"table": {"searchable": 1, "again": 1}})
        self.assertEqual({w: len(v) for w, v in self.names().items()}, {"again": 1})

    def test_a_file_too_big_now_has_no_text_anymore(self):
        self.t.write("a/one.md", NOTE)
        self.t.run()
        os.truncate(str(self.t.files_root / "a/one.md"), F.MAX_TEXT_BYTES + 1)
        self.t.run()
        self.assertEqual(self.files(), {"text": {"too_big": 1}})

    def agree(self):
        """`status --files` names as many files for each reason as `status` counts, but for those no run came to."""
        numbers = collections.Counter()
        for c in self.files().values():
            numbers.update({k: n for k, n in c.items() if k not in ("searchable", "members", "members_left", "not_read")})
        self.assertEqual({w: len(v) for w, v in self.names().items() if w != "new"}, dict(numbers))

    def test_a_run_that_does_not_come_to_every_file(self):
        """What a run over every folder left, and a run over one of them read; and a run that had to stop."""
        for i in range(3):
            self.t.zip("a/%d.xlsx" % i, SHEET % i)
            self.t.zip("b/%d.xlsx" % i, SHEET % (10 + i))
        big = self.t.write("b/big.md", NOTE)
        os.truncate(str(big), F.MAX_TEXT_BYTES + 1)
        with mock.patch.object(F, "BUDGET_S", -1):
            self.t.run()
        self.assertEqual(self.files(), {"text": {"too_big": 1}, "table": {"left": 6}})
        self.agree()
        one = {"folder": str(self.t.files_root / "b")}
        self.t.run(**one)
        self.assertEqual(self.files(), {"text": {"too_big": 1}, "table": {"searchable": 3, "left": 3}})
        self.agree()
        os.truncate(str(big), 0)
        self.t.zip("b/1.xlsx", SHEET % 20)
        self.t.reader.raises["1.xlsx"] = DOWN
        self.t.run(**one)
        self.assertEqual(self.files(), {"text": {"no_text": 1}, "table": {"searchable": 3, "left": 3, "again": 1}})
        self.agree()
        self.t.write("c/new.md", NOTE)
        self.assertEqual([os.path.basename(p) for p in self.names()["new"]], ["new.md"])
        self.t.reader.raises.clear()
        self.t.run()
        self.assertEqual(self.files(), {"text": {"searchable": 1, "no_text": 1}, "table": {"searchable": 6}})
        self.agree()

    def test_more_files_than_it_keeps_the_names_of(self):
        """Then a run over some folders leaves the number as it is, and the next one over all counts anew."""
        for i in range(4):
            self.t.zip("a/%d.xlsx" % i, SHEET % i)
        with mock.patch.object(F._Waits, "MOST", 3):
            for most, want in ((-1, {"left": 4}), (F.BUDGET_S, {"searchable": 4})):
                with mock.patch.object(F, "BUDGET_S", most):
                    self.t.run()
                self.assertEqual(self.files(), {"table": want})
                if most == -1:
                    ctx = mock.Mock(meta=self.rows(), meta_out={}, limit=None, walks=[], all_seen=True, known={})
                    waits = F._Waits(ctx)
                    waits.come("file:a/1.xlsx")
                    waits.store()
                    self.assertEqual(ctx.meta_out, {})

    def rows(self):
        return dict(self.t.q("SELECT key, value FROM meta WHERE key LIKE 'file:%'"))

    def test_a_key_in_a_name(self):
        """The file isn't stored, and what the index had of it goes; it's counted all the same, also in a run over some
        folders, and beside the last file of all."""
        self.t.write("a/one.md", NOTE)
        self.t.write("a/x %s.md" % KEY, NOTE.replace("March", "May"))
        for one in ({}, {"folder": str(self.t.files_root / "a")}):
            r = self.t.run(**one)
            self.assertEqual(r.get("refused_secret_path"), 1, r)
            self.assertEqual(self.files(), {"text": {"searchable": 1, "refused": 1}})
            self.agree()
        self.assertEqual(len(self.names()["refused"]), 1)
        self.assertNotIn(KEY, self.text() + json.dumps(self.rows()))

    def test_a_short_note(self):
        """No search finds it, by its words or its name; an empty one has no text, and one with zero bytes neither."""
        self.t.write("a/quincewort.md", "# Larkspur\n\nBuy it.\n")
        self.t.write("a/empty.txt", "")
        self.t.write("a/zero.txt", "\0\0\0\0\0".join("the larkspur stands by the wall, all summer long").encode())
        self.t.run()
        self.assertEqual((fts_hits(self.t, "larkspur"), fts_hits(self.t, "quincewort")), (0, 0))
        self.assertEqual(self.files(), {"text": {"no_text": 2, "short": 1}})
        self.agree()
        self.assertIn("  Text and Markdown    0 searchable · 2 without text, like a scan · 1 too short to be searchable\n", self.text())

    def test_a_file_only_in_icloud(self):
        """A new one is counted; one the index knows is searchable as before."""
        self.t.write("a/one.md", NOTE)
        self.t.run()
        self.t.write("a/two.md", NOTE.replace("March", "May"))
        with mock.patch.object(C, "is_dataless", lambda st: stat.S_ISREG(st.st_mode)):
            self.t.run()
            self.assertEqual(self.files(), {"text": {"searchable": 1, "icloud": 1}})
            self.agree()

    def test_odd_rows(self):
        """Whatever else stands in the rows is left out, and the next run writes them anew."""
        self.t.write("a/one.md", NOTE)
        self.t.run()
        for odd in ("[]", "{", "null", '{"left": 3, "x": {"md": 4}, "locked": {"md": true, "txt": "5", "pdf": -1}}',
                    '{"left": {"md": [1, null]}, "again": {"md": {}}}'):
            db = C.open_index()
            try:
                for k in (F._Waits.COUNTS, F._Waits.TOLD):
                    db.execute("INSERT OR REPLACE INTO meta(key, value) VALUES (?, ?)", (k, odd))
                db.commit()
            finally:
                db.close()
            self.assertEqual((self.files(), self.names()), ({"text": {"searchable": 1}}, {}), odd)
            self.t.run()
            self.assertEqual((self.files(), self.names()), ({"text": {"searchable": 1}}, {}), odd)

    def test_the_line_about_archives(self):
        """With real ones: test_s_archives_counted.py."""
        for n, words in ((1, "1 file"), (1200, "1,200 files")):
            self.assertEqual(FC.lines({"archive": {"searchable": 1, "members": n}})[1],
                             "  Archives             1 searchable, with %s in them" % words)

    def test_a_kind_nobody_reads(self):
        """While files are found by their name; otherwise the list has only those a document mentions."""
        self.t.write("a/photo.jpg", b"not looked at")
        self.t.run()
        self.assertEqual(self.files(), {})
        was = N.Listed.__init__

        def on(listed, *a):
            was(listed, *a)
            listed.on = True
        with mock.patch.object(N.Listed, "__init__", on):
            self.t.run()
            self.assertEqual(self.files(), {"other": {"not_read": 1}})

    def test_a_key_that_is_no_presentation(self):
        """It's a file of a kind that isn't read, and not one that waits for its turn. A newer one might be."""
        self.t.on.update((".pages", ".numbers"))
        self.t.zip("a/talk.key", "# One\nmarrowfat\n")
        self.t.zip("a/plan.pages", "# Beds\nquincewort\n")
        self.t.zip("a/beds.numbers", SHEET % 1)
        self.t.write("a/other.key", b"0\x82\x04\xa3 not a presentation")
        self.t.run()
        self.assertEqual(self.names(), {})
        got, three = self.files(), ("slides", "word", "table")
        self.assertEqual({g: got.get(g) for g in three}, dict.fromkeys(three, {"searchable": 1}))
        self.assertLessEqual(set(got), {"slides", "word", "table", "other"})
        self.t.write("a/other.key", b"0\x82\x04\xa3 not a presentation, either")
        self.assertEqual(self.names(), {"new": ["a/other.key"]})

    def test_control_characters_in_a_name(self):
        """None reaches the terminal raw, and a program that reads the JSON gets the name as it is."""
        name = "a/one\x9b2J \x7f \u202e.xlsx"
        self.t.zip(name, "!locked")
        self.t.run()
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            cmd_status.cmd_status(argparse.Namespace(files=True, json=True, no_scan=False))
        for c in "\x9b\x7f\u202e":
            self.assertNotIn(c, out.getvalue())
        self.assertEqual([os.path.basename(p) for p in json.loads(out.getvalue())["locked"]], [os.path.basename(name)])

    def test_a_program_that_reads_without_the_wall(self):
        """Said until a run uses it behind the wall again; a run that doesn't use it knows nothing new."""
        self.t.write("a/one.md", NOTE)
        for states, want in (({"pdftotext": R.BARE, "textutil": R.WALL}, ["pdftotext"]), ({}, ["pdftotext"]),
                             ({"textutil": R.BARE}, ["pdftotext", "textutil"]), ({"pdftotext": R.WALL}, ["textutil"]),
                             ({"textutil": R.DOWN}, None)):
            with mock.patch.object(R, "states", lambda: dict(states)):
                self.t.run()
            self.assertEqual(cmd_status.gather_status(scan=True).get("unwalled"), want)
            self.assertEqual([x for x in self.text().split("\n") if "shut off" in x],
                             [FC.UNWALLED % (t, FC.READS[t]) for t in want or ()])

    def test_nothing_to_say(self):
        self.t.run()
        self.assertEqual((self.files(), self.names(), self.names(False)), ({}, {}, FC.NONE + "\n"))
        self.assertNotIn("files", cmd_status.gather_status(scan=False))
        self.assertNotIn("files", cmd_status.gather_status(server=False))        # the server's own answer, for Claude too


if __name__ == "__main__":
    unittest.main()
