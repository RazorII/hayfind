"""_move_checks.py: `hayfind locations move OLD NEW` end to end (hayfind.moving). test_s_move.py runs these on the
system's Python, test_v_move.py on the venv's.

- The first folder: every document keeps its id and is found at once, one that is only in iCloud too, and nothing is
  read or embedded again. A later folder: its documents get new ids and are read again, and nothing stays of the old.
- Marks, opened documents and what was forgotten move along in both cases.
- Stopped at any step, the next index run leaves the same as a move nothing stopped: nothing lost, nothing twice, and
  no forgotten document back.
- What isn't a rename is refused, and changes nothing.

Invented folders under a temp HOME; every command is a child process on this interpreter. stdlib only.
"""
from __future__ import annotations

import contextlib
import hashlib
import json
import os
import random
import shutil
import sqlite3
import string
import subprocess
import unicodedata
import unittest

from _harness import SRC, require_temp_home     # noqa: E402

require_temp_home("_move_checks")

from _collection_controls import CLI, PY, RUN                               # noqa: E402
from _plan_checks import Base, no, yes                                   # noqa: E402

STEPS = ("journal", "profile", "index", "marks", "others", "end")

# `hayfind` that is gone right after one step of a move.
STOP = r'''
import os, sys
sys.path.insert(0, %r)
from hayfind import cli, moving
at = sys.argv.pop(1)
moving._step = lambda name: os._exit(9) if name == at else None
sys.argv[0] = "hayfind"
sys.exit(cli.main())
''' % str(SRC)


class Moves(Base):
    def setUp(self):
        super().setUp()
        (self.w.base / "stop.py").write_text(STOP, encoding="utf-8")

    # -------------------------------------------------------------- the world

    def table(self, sql, db="index.db"):
        c = sqlite3.connect(str(self.w.state / db))
        try:
            return c.execute(sql).fetchall()
        finally:
            c.close()

    def two(self):
        """Two folders, each with three documents and one that is forgotten, a mark on one of each."""
        for f in ("Documents", "Work"):
            self.write(f + "/a.md", f + "/sub/b.md", f + "/c.md", words="quokka" + f.lower())
            self.write(f + "/letter.md", words="secretletter")
        self.rows(yes(self.docs), yes(self.home / "Work"))
        self.collect()
        for d in ("file:letter.md", "file:%s/Work/letter.md" % self.home):
            rc, _out, err = self.w.run(CLI, "forget", d)
            self.assertEqual(rc, 0, err)
        for words, d in (("quokkadocuments", "file:sub/b.md"), ("quokkawork", "file:%s/Work/sub/b.md" % self.home)):
            self.mark(words, d)

    def mark(self, words, doc):
        rc, out, err = self.w.run(CLI, "search", words, "--exact", "--json")
        self.assertEqual(rc, 0, err)
        rc, _out, err = self.w.run(CLI, "mark", json.loads(out)["search_id"], "used", doc)
        self.assertEqual(rc, 0, err)

    def marks(self):
        return sorted(d for (v,) in self.table("SELECT doc_ids FROM outcomes", "log.db") for d in json.loads(v))

    def forgotten(self):
        return sorted(self.table("SELECT path, doc_id FROM forgotten"), key=str)

    def state(self):
        """What must be the same however a move came to its end."""
        self.assertFalse((self.w.state / "settings" / "move.json").exists())
        return {"files": self.files(), "marks": self.marks(), "forgotten": self.forgotten(),
                "shown": self.table("SELECT shown FROM searches ORDER BY search_id", "log.db"),
                "names": sorted(self.table("SELECT folder, name FROM names")), "profile": self.data(),
                "chunks": sorted(self.table("SELECT doc_id, text FROM chunks")),
                "tags": sorted(self.table("SELECT * FROM doc_tags"))}

    def move(self, old, new, *more):
        return self.ok("locations", "move", old, new, "--apply", *more)

    # -------------------------------------------------------------- the first folder

    def test_the_first_folder_keeps_every_id_and_is_read_no_second_time(self):
        self.two()
        before = self.table("SELECT * FROM documents ORDER BY doc_id"), self.table("SELECT * FROM chunks ORDER BY 1")
        os.rename(str(self.docs), str(self.home / "Papers"))
        kept = self.kept()
        out = self.ok("locations", "move", self.docs, self.home / "Papers")
        self.assertIn("~/Documents is now ~/Papers: its 3 documents stay in the index as they are.", out)
        self.assertEqual(self.kept(), kept)
        out = self.move(self.docs, self.home / "Papers")
        self.assertIn("Done.", out)
        self.assertEqual(self.data()["id_roots"], [str(self.home / "Papers")])
        self.assertIn(str(self.home / "Papers"), self.index())
        self.assertEqual(self.found("quokkadocuments"), ["file:a.md", "file:c.md", "file:sub/b.md"])
        self.assertEqual(self.table("SELECT * FROM documents ORDER BY doc_id"), before[0])
        res = self.collect()
        self.assertEqual((res.get("docs_changed", 0), res.get("docs_deleted", 0)), (0, 0), res)
        self.assertEqual(self.table("SELECT * FROM chunks ORDER BY 1"), before[1])
        self.assertIn("file:sub/b.md", self.marks())
        self.assertNotIn("file:letter.md", self.files())
        self.assertEqual(self.found("secretletter"), [])

    def test_a_document_that_is_not_there_yet_is_found_all_the_same(self):
        """As one that is only in iCloud: its text stays under its id until the disk says it's gone."""
        self.two()
        os.rename(str(self.docs), str(self.home / "Papers"))
        self.move(self.docs, self.home / "Papers")
        self.assertIn("file:sub/b.md", self.found("quokkadocuments"))
        path = str(self.home / "Papers" / "sub" / "b.md")
        self.assertTrue(self.ok("show", "file:sub/b.md", "--json"))
        self.assertTrue(os.path.exists(path))

    # -------------------------------------------------------------- a later folder

    def test_a_later_folder_is_read_again_and_its_marks_move_along(self):
        self.two()
        old, new = self.home / "Work", self.home / "Clients"
        os.rename(str(old), str(new))
        out = self.ok("locations", "move", old, new)
        self.assertIn("~/Work is now ~/Clients: hayfind reads its 3 documents again. Your marks and what you told it "
                      "to forget move along.", out)
        self.move(old, new)
        want = ["file:%s/%s" % (new, x) for x in ("a.md", "c.md", "sub/b.md")]
        self.assertEqual(self.found("quokkawork"), want)      # at once, before a run has read them
        res = self.collect()
        self.assertEqual((res["docs_changed"], res.get("docs_deleted", 0)), (3, 0), res)
        self.assertEqual(self.found("quokkawork"), want)
        self.assertEqual([f for f in self.files() if "/Work/" in f], [])
        self.assertIn(want[2], self.marks())
        self.assertEqual(self.found("secretletter"), [])
        for place in (old, new):
            self.assertIn((str(place / "letter.md"), "file:%s/letter.md" % place), self.forgotten())
        for db in ("index.db", "log.db"):
            for (t,) in self.table("SELECT name FROM sqlite_master WHERE type='table' AND sql LIKE 'CREATE "
                                      "TABLE%'", db):
                if t in ("runs", "meta", "forgotten"):
                    continue                             # what was forgotten stays forgotten at the old place as well:
                                                         # a folder renamed back in Finder would bring it back
                self.assertNotIn("/Work/", repr(self.table("SELECT * FROM %s" % t, db)), t)

    def test_a_run_before_the_command_loses_no_mark_and_the_letter_goes_again(self):
        """The folder was renamed and added by hand, and an index run has read it at its new place."""
        self.two()
        old, new = self.home / "Work", self.home / "Clients"
        os.rename(str(old), str(new))
        self.rows(yes(self.docs), yes(self.home))
        self.collect()
        self.assertTrue(self.found("secretletter"))
        self.ok("locations", "move", old, new, "--apply")
        self.assertEqual(self.found("secretletter"), [])
        self.collect()
        self.assertEqual(self.found("secretletter"), [])
        self.assertIn("file:%s/sub/b.md" % new, self.marks())
        self.assertEqual(len(self.found("quokkawork")), 3)

    # -------------------------------------------------------------- stopped on the way

    def stopped(self, old, new):
        os.rename(str(self.home / old), str(self.home / new))
        self.move(self.home / old, self.home / new)
        self.collect()
        whole = self.state()
        whole["home"] = str(self.home)
        return whole

    def check_stops(self, old, new):
        self.two()
        whole = self.stopped(old, new)
        for step in STEPS:
            with self.subTest(step=step):
                self.tearDown()
                self.doCleanups()
                self.setUp()
                self.two()
                os.rename(str(self.home / old), str(self.home / new))
                r = subprocess.run([PY, "-I", "-B", str(self.w.base / "stop.py"), step, "locations", "move",
                                    str(self.home / old), str(self.home / new), "--apply"], env=self.w.env(),
                                   capture_output=True, text=True, timeout=300, start_new_session=True, input="")
                self.assertEqual(r.returncode, 9, r.stderr)
                if step != "end":
                    self.assertTrue((self.w.state / "settings" / "move.json").exists())
                if step == "journal":                    # nothing has happened: the run keeps all, and it's said again
                    n = len(self.files())
                    self.w.collect()
                    self.assertFalse((self.w.state / "settings" / "move.json").exists())
                    self.assertEqual(len(self.files()), n)
                    self.move(self.home / old, self.home / new)
                self.collect()
                got = self.state()

                def plain(x):
                    return json.dumps(x, sort_keys=True).replace(whole["home"], "~").replace(str(self.home), "~")
                for k in got:
                    self.assertEqual(plain(got[k]), plain(whole[k]), k)
                self.assertEqual(self.found("secretletter"), [])

    def test_a_stop_at_every_step_of_the_first_folder(self):
        self.check_stops("Documents", "Papers")

    def test_a_stop_at_every_step_of_a_later_folder(self):
        self.check_stops("Work", "Clients")

    def test_forget_finishes_a_move_that_was_cut_off(self):
        self.finished_by(CLI, "forget", "file:a.md")

    def test_a_tick_that_indexes_nothing_finishes_it_too(self):
        self.finished_by(RUN, "removal", "tidy")

    def finished_by(self, *command):
        self.two()
        old, new = self.home / "Work", self.home / "Clients"
        os.rename(str(old), str(new))
        subprocess.run([PY, "-I", "-B", str(self.w.base / "stop.py"), "profile", "locations", "move", str(old),
                        str(new),
                        "--apply"], env=self.w.env(), capture_output=True, timeout=300, start_new_session=True)
        self.assertTrue((self.w.state / "settings" / "move.json").exists())
        rc, _out, err = self.w.run(*command)
        self.assertEqual(rc, 0, err)
        self.assertFalse((self.w.state / "settings" / "move.json").exists())
        self.assertIn("%s/a.md" % new, self.files())

    def test_a_journal_of_a_newer_version_stops_every_run_and_loses_nothing(self):
        self.two()
        have = self.files()
        (self.w.state / "settings").mkdir(exist_ok=True)
        (self.w.state / "settings" / "move.json").write_text('{"v": 2}', encoding="utf-8")
        self.rows(yes(self.docs))
        rc, _res, _err = self.w.collect()
        self.assertNotEqual(rc, 0)
        self.assertEqual(self.files(), have)

    # -------------------------------------------------------------- other spellings

    def test_another_letter_case_is_the_same_folder(self):
        self.two()
        os.rename(str(self.docs), str(self.home / "documents"))
        self.move(self.docs, self.home / "documents")
        res = self.collect()
        self.assertEqual((res.get("docs_changed", 0), res.get("docs_deleted", 0)), (0, 0), res)
        self.assertEqual(self.found("quokkadocuments"), ["file:a.md", "file:c.md", "file:sub/b.md"])

    def test_a_later_folder_in_another_letter_case(self):
        self.two()
        os.rename(str(self.home / "Work"), str(self.home / "work"))
        self.move(self.home / "Work", self.home / "work")
        self.collect()
        self.assertEqual(len(self.found("quokkawork")), 3)
        self.assertEqual(len([f for f in self.files() if "/work/" in f.lower()]), 3)
        self.assertTrue(any("ork/sub/b.md" in d and d[len("file:"):] in self.files() for d in self.marks()),
                        self.marks())
        self.assertEqual(self.found("secretletter"), [])

    def test_a_name_in_its_other_unicode_form_and_the_data_volume(self):
        self.two()
        new = self.home / unicodedata.normalize("NFD", "Entwürfe")
        os.rename(str(self.home / "Work"), str(new))
        self.move("/System/Volumes/Data" + str(self.home / "Work"), "/System/Volumes/Data" + str(new))
        self.collect()
        self.assertEqual(len(self.found("quokkawork")), 3)
        self.assertEqual(self.found("secretletter"), [])
        self.assertTrue(all(d[len("file:"):] in self.files() for d in self.marks()), self.marks())

    def test_the_way_through_a_link(self):
        self.two()
        os.symlink(str(self.home), str(self.home / "door"))
        os.rename(str(self.home / "Work"), str(self.home / "Clients"))
        self.move(self.home / "door" / "Work", self.home / "door" / "Clients")
        self.collect()
        self.assertEqual(len(self.found("quokkawork")), 3)
        self.assertTrue(all(d[len("file:"):] in self.files() for d in self.marks()), self.marks())
        self.assertEqual(self.found("secretletter"), [])

    # -------------------------------------------------------------- rows inside, and folders without a row

    def test_a_left_out_folder_inside_stays_left_out(self):
        self.write("Documents/a.md", "Documents/Private/p.md")
        self.rows(yes(self.docs), no(self.docs / "Private"))
        self.collect()
        os.rename(str(self.docs), str(self.home / "Papers"))
        self.move(self.docs, self.home / "Papers")
        self.assertEqual(self.index(), {str(self.home / "Papers"): True, str(self.home / "Papers" / "Private"): False})
        self.collect()
        self.assertEqual(self.files(), ["a.md"])

    def test_a_folder_inside_an_indexed_one(self):
        self.write("Documents/Letters/a.md", "Documents/b.md", words="quokka")
        self.rows(yes(self.docs))
        self.collect()
        self.mark("quokka", "file:Letters/a.md")
        os.rename(str(self.docs / "Letters"), str(self.docs / "Post"))
        profile = self.data()
        self.move(self.docs / "Letters", self.docs / "Post")
        self.assertEqual(self.data(), profile)
        self.assertEqual(self.files(), ["Post/a.md", "b.md"])
        self.assertEqual(self.marks(), ["file:Post/a.md"])
        self.collect()
        self.assertEqual(self.files(), ["Post/a.md", "b.md"])

    # -------------------------------------------------------------- what isn't a rename

    def test_what_is_refused(self):
        self.two()
        new = self.home / "Clients"
        self.assertIn("There's no folder", self.refused("locations", "move", self.home / "Work", new, "--apply"))
        new.mkdir()
        (new / "a.md").write_text("x", encoding="utf-8")
        self.assertIn("is still there", self.refused("locations", "move", self.home / "Work", new, "--apply"))
        self.assertIn("isn't in your list", self.refused("locations", "move", self.home / "Nowhere", new, "--apply"))
        os.rename(str(self.home / "Work"), str(self.docs / "Work"))
        self.assertIn("is in your list already", self.refused("locations", "move", self.home / "Work", self.docs,
                                                               "--apply"))
        os.unlink(str(new / "a.md"))
        self.assertIn("None of the 3 documents", self.refused("locations", "move", self.home / "Work", new, "--apply"))
        (self.home / ".ssh").mkdir()
        self.assertIn("hayfind never reads", self.refused("locations", "move", self.home / "Work", self.home / ".ssh",
                                                           "--apply"))
        os.symlink(str(self.docs), str(self.home / "alias"))
        self.assertIn("only a link", self.refused("locations", "move", self.docs, self.home / "alias", "--apply"))

    def test_undo_says_how_to_take_a_move_back(self):
        self.two()
        os.rename(str(self.home / "Work"), str(self.home / "Clients"))
        self.move(self.home / "Work", self.home / "Clients")
        self.assertIn("hayfind locations move ~/Clients ~/Work", self.refused("config", "undo"))
        os.rename(str(self.home / "Clients"), str(self.home / "Work"))
        self.move(self.home / "Clients", self.home / "Work")
        self.collect()
        self.assertEqual(len([f for f in self.files() if "/Work/" in f]), 3)
        self.assertIn("file:%s/Work/sub/b.md" % self.home, self.marks())

    def test_a_forgotten_name_that_is_kept_as_a_hash_only(self):
        """A file whose name looks like a key is listed without its path, and forgotten by a hash of that path."""
        secret = "ghp_" + "".join(random.choice(string.ascii_letters + string.digits) for _ in range(36))
        (self.home / "Work").mkdir()
        (self.home / "Work" / ("%s.jpg" % secret)).write_bytes(b"x")
        (self.home / "Work" / "open.jpg").write_bytes(b"x")
        self.write("Documents/a.md", words="plain")
        self.rows(yes(self.docs), yes(self.home / "Work"), names={"search": True})
        self.collect()
        listed = "SELECT COUNT(*) FROM names WHERE withheld"
        self.assertEqual(self.table(listed), [(1,)])
        rc, _out, err = self.w.run(CLI, "forget", str(self.home / "Work" / ("%s.jpg" % secret)))
        self.assertEqual(rc, 0, err)
        self.assertEqual(self.table("SELECT path FROM forgotten"), [(None,)])
        for a, b in (("Work", "Clients"), ("Clients", "Customers")):       # by way of two moves
            os.rename(str(self.home / a), str(self.home / b))
            self.move(self.home / a, self.home / b)
            self.collect()
            self.assertEqual(self.table(listed), [(0,)], b)
            self.assertEqual(self.table("SELECT COUNT(*) FROM names"), [(1,)], b)
        for _ in range(3):                                                 # to and fro says nothing new
            for a, b in (("Customers", "Clients"), ("Clients", "Customers")):
                os.rename(str(self.home / a), str(self.home / b))
                self.move(self.home / a, self.home / b)
        self.collect()
        self.assertEqual(self.table("SELECT COUNT(*) FROM names"), [(1,)])
        past = json.loads(self.table("SELECT value FROM meta WHERE key='moved_folders'")[0][0])
        self.assertLessEqual(len(past), 4)

    def test_the_chosen_order_names_the_new_folder(self):
        self.two()
        self.rows(yes(self.docs), yes(self.home / "Work"), order={"first": [str(self.home / "Work")]})
        os.rename(str(self.home / "Work"), str(self.home / "Clients"))
        self.assertIn("The order you chose", self.move(self.home / "Work", self.home / "Clients"))
        self.assertEqual(self.data()["order"]["first"], [str(self.home / "Clients")])

    # -------------------------------------------------------------- the edges the security review found

    def stop_at(self, step, *args):
        r = subprocess.run([PY, "-I", "-B", str(self.w.base / "stop.py"), step] + [str(a) for a in args],
                           env=self.w.env(), capture_output=True, text=True, timeout=300, start_new_session=True,
                           input="")
        self.assertEqual(r.returncode, 9, r.stderr)

    def journal(self):
        return self.w.state / "settings" / "move.json"

    def rename(self, a, b):
        os.rename(str(self.home / a), str(self.home / b))

    def two_as_before(self):
        """The two folders, in the form 0.1.6 writes a profile in."""
        self.write("Documents/Private/p.md", "Work/Private/p.md", "Work/skipme/s.md", words="hidden")
        for f in ("Documents", "Work"):
            self.write(f + "/a.md", f + "/letter.md", words="quokka" + f.lower())
        self.w.profile({"roots": [str(self.docs), str(self.home / "Work")],
                        "exclude": {"paths": [str(self.docs / "Private"), str(self.home / "Work" / "Private")],
                                    "dir_names": ["skipme"]}})
        self.collect()
        for d in ("file:letter.md", "file:%s/Work/letter.md" % self.home):
            self.assertEqual(self.w.run(CLI, "forget", d)[0], 0)

    def check_old_form(self, old, new):
        for step in STEPS:
            with self.subTest(step=step):
                self.tearDown()
                self.doCleanups()
                self.setUp()
                self.two_as_before()
                before, forgotten = self.files(), self.forgotten()
                self.assertEqual(len(before), 2)
                self.rename(old, new)
                command = ("locations", "move", self.home / old, self.home / new, "--apply")
                self.stop_at(step, *command)
                self.collect()
                self.assertFalse(self.journal().exists())
                if step == "journal":                    # nothing was written: the disk is as it was, and the index
                    self.assertEqual((self.files(), self.forgotten()), (before, forgotten))
                    self.ok(*command)
                    self.collect()
                want = before if old == "Documents" else [f.replace("/Work/", "/Clients/") for f in before]
                self.assertEqual(self.files(), want)
                self.assertEqual(self.found("hidden"), [])
                self.assertEqual(len(self.found("quokka" + old.lower())), 1)

    def test_a_stop_at_every_step_with_a_profile_of_0_1_6_first_folder(self):
        self.check_old_form("Documents", "Papers")

    def test_a_stop_at_every_step_with_a_profile_of_0_1_6_later_folder(self):
        self.check_old_form("Work", "Clients")

    def test_a_forgotten_letter_of_the_first_folder_goes_at_once(self):
        """An index run has read it at its new place, under the new place's id."""
        self.write("Documents/a.md", "Stuff/x.md")
        self.write("Documents/letter.md", words="secretletter")
        self.rows(yes(self.docs), yes(self.home / "Stuff"))
        self.collect()
        self.assertEqual(self.w.run(CLI, "forget", "file:letter.md")[0], 0)
        self.rename("Documents", "Stuff/Docs")
        self.collect("--allow-deletes")
        self.assertTrue(self.found("secretletter"))
        out = self.move(self.docs, self.home / "Stuff/Docs")
        self.assertIn("1 document in ~/Stuff/Docs can't be found any more: you had told hayfind to forget it.", out)
        self.assertEqual(self.found("secretletter"), [])

    def test_a_folder_renamed_back_without_a_word_brings_no_forgotten_letter_back(self):
        self.two()
        for _ in range(3):
            self.rename("Work", "Clients")
            self.move(self.home / "Work", self.home / "Clients")
            self.collect()
            self.rename("Clients", "Work")
            self.move(self.home / "Clients", self.home / "Work")
            self.collect()
        self.assertEqual(len(self.forgotten()), 3)        # one for each place it was at, however often it moves
        self.rename("Work", "Clients")
        self.move(self.home / "Work", self.home / "Clients")
        self.collect()
        self.rename("Clients", "Work")
        self.rows(yes(self.docs), yes(self.home / "Work"))
        self.collect("--allow-deletes")
        self.assertEqual(self.found("secretletter"), [])
        self.assertEqual(len(self.found("quokkawork")), 3)

    def test_the_first_folder_renamed_back_without_a_word_does_not_either(self):
        """Its documents are named without the folder, and they aren't any more once it's a later one."""
        self.two()
        self.rename("Documents", "Papers")
        self.move(self.docs, self.home / "Papers")
        self.rename("Papers", "Documents")
        self.rows(yes(self.home / "Papers"), yes(self.home / "Work"), yes(self.docs),
                  id_roots=[str(self.home / "Papers")])
        self.collect("--allow-deletes")
        self.assertEqual(self.found("secretletter"), [])
        self.assertIn(("%s/a.md" % self.docs,), self.table("SELECT path FROM documents"))         # it was read

    def test_a_left_out_row_through_a_link_stays_left_out(self):
        for link, to, inside in (("wl", "Work", "Private"), ("pl", "Work/Private", None)):    # above it, and at itself
            with self.subTest(link=link):
                self.tearDown()
                self.doCleanups()
                self.setUp()
                self.write("Documents/a.md")
                self.write("Work/a.md", "Work/Private/p.md", words="quokka")
                os.symlink(str(self.home / to), str(self.home / link))
                row = self.home / link / inside if inside else self.home / link
                self.rows(yes(self.docs), yes(self.home / "Work"), no(row))
                self.collect()
                self.rename("Work", "Clients")
                self.move(self.home / "Work", self.home / "Clients")
                self.assertIs(self.index()[str(self.home / "Clients" / "Private")], False)
                self.collect()
                self.assertEqual([f for f in self.files() if "Private" in f], [])
                self.assertEqual(self.found("quokka"), ["file:%s/Clients/a.md" % self.home])

    def test_a_left_out_row_in_another_letter_case_stays_left_out(self):
        self.write("Documents/a.md")
        self.write("Work/a.md", "Work/Private/p.md", words="quokka")
        self.rows(yes(self.docs), yes(self.home / "Work"), no(self.home / "WORK" / "private"))
        self.collect()
        self.assertEqual(len(self.found("quokka")), 1)
        self.rename("Work", "Clients")
        self.move(self.home / "Work", self.home / "Clients")
        self.collect()
        self.assertEqual(self.found("quokka"), ["file:%s/Clients/a.md" % self.home])

    def test_what_another_rule_left_out_is_asked_about(self):
        """The folder comes under rows that leave less out than those at its old place: no row of it can say so."""
        self.write("Documents/a.md", "Documents/In/x.md", "Documents/In/salary.md", "Other/o.md", words="quokka")
        self.rows(dict(yes(self.docs), skip=["salary*"]), yes(self.home / "Other"))
        self.collect()
        self.rename("Documents/In", "Other/In")
        ask = ("locations", "move", self.docs / "In", self.home / "Other/In")
        out = self.ok(*ask)
        self.assertIn("Reads files and folders named salary* in ~/Other/In again. You had left them out by name.", out)
        kept = self.kept()
        self.refused(*ask + ("--apply",))
        self.assertEqual(self.kept(), kept)
        rc, said = self.tty(*ask + ("--apply",), answers=["y\n"])
        self.assertEqual(rc, 0, said)
        self.assertIn("Done.", said)

    def test_a_left_out_folder_that_comes_into_an_indexed_one_is_asked_about(self):
        self.write("Documents/a.md", "Documents/Out/x.md", "Other/o.md")
        self.rows(yes(self.docs), no(self.docs / "Out"), yes(self.docs / "Out/In"), yes(self.home / "Other"))
        self.write("Documents/Out/In/i.md")
        self.collect()
        self.rename("Documents/Out", "Other/Out")
        self.move(self.docs / "Out", self.home / "Other/Out")          # its rows came along
        self.assertEqual(self.index()[str(self.home / "Other/Out")], False)
        self.collect()
        self.assertEqual([f for f in self.files() if f.endswith("x.md")], [])

    def test_a_log_that_is_damaged_or_shut_stops_nothing(self):
        for command in ((RUN, "collect"), (CLI, "forget", "file:a.md")):
            for shut in (False, True):
                with self.subTest(command=command[1], shut=shut):
                    self.tearDown()
                    self.doCleanups()
                    self.setUp()
                    self.two()
                    self.rename("Work", "Clients")
                    self.stop_at("index", "locations", "move", self.home / "Work", self.home / "Clients", "--apply")
                    log = self.w.state / "log.db"
                    for x in ("-wal", "-shm"):
                        with contextlib.suppress(FileNotFoundError):
                            os.unlink(str(log) + x)
                    if shut:
                        os.chmod(str(log), 0o400)
                        self.addCleanup(os.chmod, str(log), 0o600)
                    else:
                        log.write_bytes(b"x" * 8192)
                    if command[1] == "collect":
                        rc, _res, err = self.w.collect()
                    else:
                        rc, _out, err = self.w.run(*command)
                    self.assertEqual(rc, 0, err)
                    self.assertFalse(self.journal().exists())
                    self.assertIn("are lost for search", err)
                    self.assertNotIn("Clients", err)

    def test_one_document_whose_notes_cannot_be_read_stops_nothing(self):
        self.two()
        c = sqlite3.connect(str(self.w.state / "index.db"))
        c.execute("UPDATE documents SET extra='{' WHERE doc_id=?", ("file:%s/Work/a.md" % self.home,))
        c.commit()
        c.close()
        self.rename("Work", "Clients")
        self.move(self.home / "Work", self.home / "Clients")
        self.collect()
        self.assertEqual(len(self.found("quokkawork")), 3)

    def test_forget_by_the_old_name_while_a_move_waits(self):
        """By id and by path, stopped before and after the index knows the new names."""
        for step in ("profile", "index"):
            for old, new, tell in (("Work", "Clients", "file:%s/Work/a.md"), ("Work", "Clients", "%s/Work/a.md"),
                                   ("Documents", "Papers", "%s/Documents/a.md")):
                with self.subTest(step=step, tell=tell):
                    self.tearDown()
                    self.doCleanups()
                    self.setUp()
                    self.two()
                    self.rename(old, new)
                    self.stop_at(step, "locations", "move", self.home / old, self.home / new, "--apply")
                    rc, _out, err = self.w.run(CLI, "forget", tell % self.home)
                    self.assertEqual(rc, 0, err)
                    self.collect()
                    self.assertEqual(len(self.found("quokka" + old.lower())), 2)

    def test_forget_a_listed_name_by_its_old_place_while_a_move_waits(self):
        self.write("Documents/a.md")
        (self.home / "Work").mkdir()
        for name in ("one.jpg", "two.jpg"):
            (self.home / "Work" / name).write_bytes(b"x")
        self.rows(yes(self.docs), yes(self.home / "Work"), names={"search": True})
        self.collect()
        self.assertEqual(self.table("SELECT COUNT(*) FROM names"), [(2,)])
        self.rename("Work", "Clients")
        self.stop_at("profile", "locations", "move", self.home / "Work", self.home / "Clients", "--apply")
        rc, _out, err = self.w.run(CLI, "forget", str(self.home / "Work" / "one.jpg"))
        self.assertEqual(rc, 0, err)
        self.collect()
        self.assertEqual(self.table("SELECT name FROM names"), [("two.jpg",)])

    def test_an_app_that_takes_a_move_back_learns_no_name(self):
        self.two()
        self.rename("Work", "Clients")
        self.move(self.home / "Work", self.home / "Clients")
        said = self.driver(do="prepare_undo")["sorry"]
        self.assertIn("a folder was moved", said)
        self.assertNotIn("Work", said)
        self.assertNotIn("Clients", said)

    def test_a_folder_above_that_is_missing_is_asked_about(self):
        self.write("Documents/a.md")
        self.write("Disk/In/Work/a.md", "Disk/In/Work/b.md", words="quokka")
        self.rows(yes(self.docs), yes(self.home / "Disk/In/Work"))
        self.collect()
        self.rename("Disk/In/Work", "Clients")
        self.rename("Disk", "gone")                       # as a drive that isn't connected
        old, new = self.home / "Disk/In/Work", self.home / "Clients"
        self.assertIn("The folder ~/Disk, where ~/Disk/In/Work was, isn't there now.",
                      self.ok("locations", "move", old, new))
        kept = self.kept()
        self.refused("locations", "move", old, new, "--apply")
        self.assertEqual(self.kept(), kept)
        rc, said = self.tty("locations", "move", old, new, "--apply", answers=["y\n"])
        self.assertEqual(rc, 0, said)
        self.collect()
        self.assertEqual(len(self.found("quokka")), 2)

    def test_documents_that_are_not_there_and_ones_nobody_can_look_at(self):
        self.write("Documents/a.md")
        self.write("Work/a.md", "Work/b.md", "Work/shut/c.md", words="quokka")
        self.rows(yes(self.docs), yes(self.home / "Work"))
        self.collect()
        self.rename("Work", "Clients")
        os.unlink(str(self.home / "Clients" / "b.md"))
        shut = self.home / "Clients" / "shut"
        os.chmod(str(shut), 0)
        self.addCleanup(lambda: shut.exists() and os.chmod(str(shut), 0o700))
        out = self.move(self.home / "Work", self.home / "Clients")
        self.assertIn("1 of them isn't in ~/Clients: it goes like any file you delete.", out)
        self.assertIn("hayfind can't look at 1 of them now. It stays until it can.", out)
        self.collect()
        self.assertEqual(len(self.found("quokka")), 2)

    def test_a_journal_that_does_not_fit_is_put_aside(self):
        """Whatever stands there: nothing follows it, the next run goes on, and it's said."""
        self.two()
        self.rename("Work", "Clients")
        self.stop_at("journal", "locations", "move", self.home / "Work", self.home / "Clients", "--apply")
        self.rename("Clients", "Work")
        good = json.loads(self.journal().read_text(encoding="utf-8"))
        away = {k: json.loads(json.dumps(v).replace(str(self.home), "/Users/example")) for k, v in good.items()}
        away["stamp"] = "0" * 64
        bad = ["", "{", "[]", "7", '{"v": 1}', "[" * 100000] + [json.dumps(x) for x in (
            dict(good, old=str(self.home / "Work")), dict(good, old=["Work"]), dict(good, old=[]), dict(good, id=7),
            dict(good, old=[str(self.home)]), dict(good, new="/"), dict(good, before=[["/a"]]), dict(good, gone=None),
            dict(good, new=str(self.home / "Clients") + "/../x"), dict(good, fold="yes"), dict(good, stamp=3), away)]
        before = self.files(), self.data(), self.forgotten()
        for text in bad:
            with self.subTest(text=text[:200]):
                self.journal().write_text(text, encoding="utf-8")
                rc, _res, err = self.w.collect()
                self.assertEqual(rc, 0, err)
                self.assertIn("found a note about a moved folder that it can't use, and put it aside", err)
                self.assertNotIn("Nothing was changed", err)            # the settings may have the new path already
                self.assertFalse(self.journal().exists())
                self.assertTrue((self.w.state / "settings" / "move-set-aside.json").exists())
                self.assertEqual((self.files(), self.data(), self.forgotten()), before)

    def test_the_new_name_typed_through_a_link(self):
        self.two()
        os.symlink(str(self.home), str(self.home / "door"))
        self.rename("Work", "Clients")
        self.move(self.home / "Work", self.home / "door" / "Clients")
        self.assertIn(str(self.home / "Clients"), self.index())

    def test_the_chosen_order_through_a_link_and_below(self):
        self.write("Documents/a.md", "Work/s/a.md")
        os.symlink(str(self.home / "Work"), str(self.home / "wl"))
        self.rows(yes(self.docs), yes(self.home / "Work"), order={
            "first": [str(self.home / "wl" / "s"), "notes", str(self.home / "Work" / "s")]})
        self.collect()
        self.rename("Work", "Clients")
        self.move(self.home / "Work", self.home / "Clients")
        self.assertEqual(self.data()["order"]["first"], [str(self.home / "Clients" / "s"), "notes"])

    def test_a_place_hayfind_normally_skips_gets_the_answer_of_locations_add(self):
        for place in (".Trash/Work", "Library/Things/Work", "My.photoslibrary/Work", "node_modules/Work",
                      "Work.photoslibrary", ".ssh"):
            with self.subTest(place=place):
                self.tearDown()
                self.doCleanups()
                self.setUp()
                self.write("Documents/a.md", "Work/b.md")
                self.rows(yes(self.docs), yes(self.home / "Work"))
                self.collect()
                (self.home / place).parent.mkdir(parents=True, exist_ok=True)
                self.rename("Work", place)
                add = self.hf("locations", "add", self.home / place)
                move = self.hf("locations", "move", self.home / "Work", self.home / place)
                self.assertEqual(move[0], add[0], move)
                if add[0]:
                    self.assertEqual(move[2], add[2])

    # -------------------------------------------------------------- lines nothing noticed the loss of

    def test_a_stop_in_a_move_the_profile_has_no_row_of(self):
        self.write("Documents/Work/a.md", "Documents/Work/letter.md", "Other/o.md", words="quokka")
        self.rows(yes(self.home / "Other"), yes(self.docs))
        self.collect()
        self.assertEqual(self.w.run(CLI, "forget", str(self.docs / "Work/letter.md"))[0], 0)
        self.rename("Documents/Work", "Documents/Clients")
        self.stop_at("journal", "locations", "move", self.docs / "Work", self.docs / "Clients", "--apply")
        self.collect()
        self.assertEqual([f for f in self.files() if "letter" in f], [])

    def test_a_stop_in_a_move_that_only_the_chosen_order_names(self):
        self.write("Documents/Work/a.md", "Documents/Work/letter.md", "Other/o.md", words="quokka")
        self.rows(yes(self.home / "Other"), yes(self.docs), order={"first": [str(self.docs / "Work")]})
        self.collect()
        self.assertEqual(self.w.run(CLI, "forget", str(self.docs / "Work/letter.md"))[0], 0)
        self.rename("Documents/Work", "Documents/Clients")
        self.stop_at("profile", "locations", "move", self.docs / "Work", self.docs / "Clients", "--apply")
        self.assertEqual(self.data()["order"]["first"], [str(self.docs / "Clients")])
        self.collect()
        self.assertEqual([f for f in self.files() if "letter" in f], [])

    def test_one_that_stopped_before_the_settings_never_happened(self):
        """Nothing in the list of folders tells here whether the settings were written, only the file as a whole."""
        self.write("Documents/Work/a.md", "Documents/Work/b.md", "Other/o.md", words="quokka")
        self.rows(yes(self.home / "Other"), yes(self.docs), order={"first": [str(self.docs / "Work")]})
        self.collect()
        self.mark("quokka", "file:Work/a.md")
        before, marks = self.files(), self.marks()
        self.rename("Documents/Work", "Documents/Clients")
        self.stop_at("journal", "locations", "move", self.docs / "Work", self.docs / "Clients", "--apply")
        self.rename("Documents/Clients", "Documents/Work")
        self.collect()
        self.assertEqual((self.files(), self.marks()), (before, marks))

    def test_the_old_path_put_back_by_hand_after_the_index_step(self):
        self.two()
        before, keep, marks = self.files(), self.data(), self.marks()
        self.rename("Work", "Clients")
        self.stop_at("marks", "locations", "move", self.home / "Work", self.home / "Clients", "--apply")
        self.assertNotEqual(self.marks(), marks)
        self.rename("Clients", "Work")
        self.w.profile(keep)
        self.collect()
        self.assertEqual(self.files(), before)
        self.assertEqual(self.marks(), marks)
        self.assertEqual(self.found("secretletter"), [])

    def test_one_folder_inside_the_other_is_refused(self):
        self.two()
        self.rename("Work", "x")
        (self.home / "Work").mkdir()
        self.rename("x", "Work/Work")
        self.assertIn("is still there", self.refused("locations", "move", self.home / "Work", self.home / "Work/Work"))
        self.rename("Work/Work/sub", "up")
        shutil.rmtree(str(self.home / "Work"))
        self.rename("up", "Work")                         # ~/Work/sub is ~/Work now
        self.assertIn("inside the other", self.refused("locations", "move", self.home / "Work/sub", self.home / "Work"))

    def test_a_folder_whose_new_name_holds_a_key_is_refused(self):
        self.two()
        secret = "ghp_" + "".join(random.choice(string.ascii_letters + string.digits) for _ in range(36))
        self.rename("Work", secret)
        kept, files = self.kept(), self.files()
        self.refused("locations", "move", self.home / "Work", self.home / secret, "--apply")
        self.assertEqual((self.kept(), self.files()), (kept, files))
        self.assertFalse(self.journal().exists())

    def test_a_document_whose_new_name_would_hold_a_key_leaves_the_index(self):
        """A password by the folder's name: `kept` isn't one and is indexed as before."""
        password = " ".join("".join(random.sample("bcdfghjkmnpqrtvwxz", 4)) for _ in range(4))
        self.write("Documents/a.md", "Work/kept.md", "Work/%s.md" % password, words="quokka")
        self.rows(yes(self.docs), yes(self.home / "Work"))
        self.collect()
        self.assertEqual(len(self.found("quokka")), 3)
        self.rename("Work", "app password")
        self.move(self.home / "Work", self.home / "app password")
        self.assertEqual(self.files(), ["%s/app password/kept.md" % self.home, "a.md"])
        self.assertNotIn(password, repr(self.table("SELECT * FROM chunks") + self.table("SELECT * FROM documents")))

    def test_the_move_itself_brings_the_file_for_0_1_6_and_the_list_of_names_along(self):
        """Whatever runs after it, or never does."""
        self.two()
        (self.home / "Work" / "one.jpg").write_bytes(b"x")
        self.rows(yes(self.docs), yes(self.home / "Work"), names={"search": True})
        self.collect()
        self.assertEqual(self.table("SELECT COUNT(*) FROM names"), [(1,)])
        self.rename("Work", "Clients")
        self.stop_at("others", "locations", "move", self.home / "Work", self.home / "Clients", "--apply")
        self.assertEqual(self.table("SELECT COUNT(*) FROM names"), [(0,)])
        short = subprocess.run([PY, "-B", "-c", "import sys; sys.path.insert(0, %r)\nfrom hayfind import profile_store "
                                "as s; print(s._short(sys.argv[1]))" % str(SRC),
                                str(self.home / "Clients" / "letter.md")],
                               env=self.w.env(), check=True, timeout=60, capture_output=True, text=True).stdout.strip()
        self.assertTrue(short)
        self.assertIn(short, (self.w.state / "profile-for-0.1.6.json").read_text(encoding="utf-8"))

    def test_nothing_else_keeps_the_old_place(self):
        """The list of names, other tables with paths, the note of the last run and the folder's
        number, all right after the command, before another run could make them new."""
        self.two()
        (self.home / "Work" / "one.jpg").write_bytes(b"x")
        os.symlink(str(self.home / "Work" / "a.md"), str(self.docs / "to.md"))
        self.rows(yes(self.docs), yes(self.home / "Work"), names={"search": True})
        self.collect()
        c = sqlite3.connect(str(self.w.state / "index.db"))
        c.execute("INSERT OR REPLACE INTO folder_states(path, state, reason, seen) VALUES (?, 'x', 'x', '')",
                  (str(self.home / "Work" / "sub"),))
        c.commit()
        c.close()
        subprocess.run([PY, "-B", "-c", "import sys; sys.path.insert(0, %r)\nfrom hayfind import facts; facts.learn()"
                        % str(SRC)], env=self.w.env(), check=True, timeout=60)
        numbers = self.w.state / "settings" / "shared" / "folders.json"
        had = [k for k, v in json.loads(numbers.read_text(encoding="utf-8"))["folders"].items()
               if str(v["path"]).endswith("Work")] if numbers.exists() else None
        self.assertTrue(had)
        self.assertEqual(self.table("SELECT COUNT(*) FROM names"), [(1,)])
        self.assertEqual(self.table("SELECT COUNT(*) FROM meta WHERE key='nothing_left_out'"), [(1,)])
        self.rename("Work", "Clients")
        self.move(self.home / "Work", self.home / "Clients")
        for t in ("names", "folder_states", "link_targets", "documents"):
            self.assertNotIn("/Work", repr(self.table("SELECT * FROM %s" % t)), t)
        self.assertEqual(self.table("SELECT COUNT(*) FROM names"), [(0,)])
        self.assertEqual(self.table("SELECT COUNT(*) FROM meta WHERE key='nothing_left_out'"), [(0,)])
        folders = json.loads(numbers.read_text(encoding="utf-8"))["folders"]
        self.assertEqual([k for k, v in folders.items() if str(v["path"]).endswith("Clients")], had)

    # -------------------------------------------------------------- drives

    def with_stub(self, stub, *args):
        """`hayfind ARGS` without a terminal, after the Python lines `stub`: (exit code, all it said)."""
        (self.w.base / "stub.py").write_text("import errno, os, sys, time\nsys.path.insert(0, %r)\n%s\n"
                                             "from hayfind import cli\nsys.argv[0] = 'hayfind'\nsys.exit(cli.main())\n"
                                             % (str(SRC), stub), encoding="utf-8")
        r = subprocess.run([PY, "-I", "-B", str(self.w.base / "stub.py")] + [str(a) for a in args], env=self.w.env(),
                           capture_output=True, text=True, timeout=120, start_new_session=True, input="")
        return r.returncode, r.stdout + r.stderr

    # `at` is a drive's own top, as far as the files reader can tell.
    MOUNTED = """from hayfind.readers import files
at, plain = %r, files._Drives.drive
files._Drives.drive = staticmethod(lambda p: 77 if p == at else plain(p))"""

    def test_a_drive_taken_away_right_after_the_move_keeps_its_documents(self):
        """It leaves an empty folder. Any other folder that was emptied loses its documents as ever."""
        for old, new in (("Documents", "Papers"), ("Work", "Clients")):
            for drive in (True, False):
                with self.subTest(old=old, drive=drive):
                    self.tearDown()
                    self.doCleanups()
                    self.setUp()
                    self.two()
                    self.rename(old, new)
                    to = self.home / new
                    rc, said = self.with_stub(self.MOUNTED % str(to) if drive else "", "locations", "move",
                                              self.home / old, to, "--apply")
                    self.assertEqual(rc, 0, said)
                    before = self.files()
                    self.assertEqual(len(before), 6)
                    shutil.rmtree(str(to))
                    to.mkdir()
                    for _ in range(3):
                        self.w.collect()
                    self.assertEqual(len(self.files()), 6 if drive else 3)
                    if drive:
                        self.assertEqual(self.files(), before)

    def test_a_drive_that_was_renamed_is_asked_about(self):
        """macOS may leave an empty folder where it was: that isn't the folder. The drive may only be away, though."""
        self.two()
        old, new = self.home / "Work", self.home / "Clients"
        c = sqlite3.connect(str(self.w.state / "index.db"))
        c.execute("INSERT OR REPLACE INTO meta(key, value) VALUES ('file:drives', ?)",
                  (json.dumps([hashlib.sha256(str(old).encode()).hexdigest()[:16]]),))
        c.commit()
        c.close()
        self.rename("Work", "Clients")
        for left in ("nothing", "empty"):
            if left == "empty":
                old.mkdir()
            with self.subTest(left=left):
                self.assertIn("~/Work was a drive, and it isn't there now.", self.ok("locations", "move", old, new))
                kept = self.kept()
                self.refused("locations", "move", old, new, "--apply")
                self.assertEqual(self.kept(), kept)
        (old / "x.md").write_text("x")
        self.assertIn("is still there", self.refused("locations", "move", old, new))
        (old / "x.md").unlink()
        rc, said = self.tty("locations", "move", old, new, "--apply", answers=["y\n"])
        self.assertEqual(rc, 0, said)
        self.collect()
        self.assertEqual(len(self.found("quokkawork")), 3)
        self.assertEqual(self.found("secretletter"), [])

    # The disk doesn't say whether a folder below `at` is a browser's profile.
    UNSURE = """from hayfind import denylist
at, plain = %r, os.lstat
def lstat(p, *a, **k):
    if isinstance(p, str) and os.path.basename(p) in denylist.BROWSER_PROFILE_MARKERS and p.startswith(at + "/"):
        raise OSError(errno.EIO, "Input/output error", p)
    return plain(p, *a, **k)
os.lstat = lstat"""

    # The volume of `at` doesn't say whether it tells letter case apart.
    SHUT = """from hayfind import setup
at, plain = %r, setup._pathconf
def pathconf(p, n):
    if p == at:
        raise %s
    return plain(p, n)
setup._pathconf = pathconf"""

    def test_a_disk_that_does_not_say_is_neither_a_yes_nor_a_no(self):
        self.two()
        old, new = self.home / "Work", self.home / "Clients"
        self.rename("Work", "Clients")
        kept = self.kept()
        for stub in (self.UNSURE % str(new), self.SHUT % (str(new), "OSError(errno.EIO, 'x')"),
                     self.SHUT % (str(new), "ValueError('x')")):
            rc, said = self.with_stub(stub, "locations", "move", old, new, "--apply")
            self.assertNotEqual(rc, 0, said)
            self.assertIn("hayfind can't look at ~/Clients now. Nothing was changed.", said)
            self.assertNotIn("Traceback", said)
            self.assertEqual(self.kept(), kept)
        rc, said = self.with_stub(self.UNSURE % str(new / "sub"), "locations", "move", old, new, "--apply")
        self.assertEqual(rc, 0, said)
        self.assertNotIn("can't be found any more", said)
        self.assertIn("%s/sub/b.md" % new, self.files())
        self.collect()
        self.assertEqual(len(self.found("quokkawork")), 3)

    def test_a_drive_that_does_not_answer_keeps_no_lock(self):
        """What a move makes last asks the disk about every folder of the profile."""
        self.two()
        self.rename("Work", "Clients")
        rc, said = self.with_stub("from hayfind import infolder, profile_store\ninfolder.DISK_WAIT_S = 1\n"
                                  "profile_store.renew_old_form = lambda *a, **k: time.sleep(600)",
                                  "locations", "move", self.home / "Work", self.home / "Clients", "--apply")
        self.assertEqual(rc, 0, said)
        self.assertFalse((self.w.state / "settings" / "move.json").exists())
        self.collect()
        self.assertEqual(self.found("secretletter"), [])

    # -------------------------------------------------------------- where the profile's folders lead

    NAMED = r'''
import json, sys
sys.path.insert(0, %r)
from hayfind import common as C, file_links as FL
r = FL.rules(C.open_index(readonly=True))
print(json.dumps([a.yes if a.known else None for a in map(r.read, sys.argv[1:])]))
''' % str(SRC)

    def named(self, *paths):
        """What the rules say of each without the disk, as for a file named beside the results."""
        r = subprocess.run([PY, "-I", "-B", "-c", self.NAMED] + [str(self.home / p) for p in paths], env=self.w.env(),
                           capture_output=True, text=True, timeout=300)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def leads(self):
        """What is stored: {folder: where it lies}, and how many lead nowhere."""
        kept = json.loads(self.table("SELECT value FROM meta WHERE key='leads'")[0][0])
        return {p.replace(str(self.home), "~"): to.replace(str(self.home), "~") for p, to in kept.items() if to}, sum(
            not to for to in kept.values())

    def linked(self):
        """A folder of the profile that is a link, as a syncing app makes one, and in another folder a link that is left
        out: what it leads to lies in an indexed folder."""
        self.write("Documents/d.md", "Documents/Secret/s.md", "Work/w.md", "Store/Cloud/a.md", "Store/Cloud/Private/p.md")
        os.symlink(str(self.home / "Store" / "Cloud"), str(self.home / "Box"))
        os.symlink(str(self.docs / "Secret"), str(self.home / "Work" / "Inner"))
        self.rows(yes(self.docs), yes(self.home / "Work"), no(self.home / "Work" / "Inner"), yes(self.home / "Box"),
                  no(self.home / "Box" / "Private"))
        self.collect()
        self.assertEqual(self.leads(), (dict(self.BOX, **{"~/Work/Inner": "~/Documents/Secret"}), 2))
        self.assertEqual(self.named(*self.ASKED), [False, True, True, False])

    BOX = {"~/Box": "~/Store/Cloud", "~/Box/Private": "~/Store/Cloud/Private"}
    ASKED = "Documents/Secret/s.md", "Documents/d.md", "Store/Cloud/a.md", "Store/Cloud/Private/p.md"

    def all_of_it(self):
        return "".join(str(v) for (v,) in self.table("SELECT value FROM meta"))

    def test_where_the_folders_lead_after_a_move(self):
        self.linked()
        for old, new in (("Work", "Clients"), ("Clients", "Work")):                # there, and back
            self.rename(old, new)
            self.move(self.home / old, self.home / new)
            got = self.leads()
            self.assertEqual(got, (dict(self.BOX, **{"~/%s/Inner" % new: "~/Documents/Secret"}), 2))
            self.assertNotIn(str(self.home / old), self.all_of_it())
            self.assertEqual(self.named(*self.ASKED), [False, True, True, False])
            self.collect()
            self.assertEqual(self.leads(), got)
        self.rename("Box", "Case")                       # a link itself: the row is the folder it leads to from now on
        self.move(self.home / "Box", self.home / "Case")
        self.assertEqual(self.leads(), ({"~/Work/Inner": "~/Documents/Secret"}, 4))
        self.assertNotIn(str(self.home / "Box"), self.all_of_it())
        self.assertEqual(self.named(*self.ASKED), [False, True, True, False])

    def test_where_a_link_leads_whose_folder_was_moved(self):
        self.linked()
        self.rows(yes(self.docs), yes(self.home / "Store" / "Cloud"), no(self.home / "Box" / "Private"))
        self.collect()
        self.assertEqual(self.leads(), ({"~/Box/Private": "~/Store/Cloud/Private"}, 2))
        self.rename("Store/Cloud", "Store/New")
        os.unlink(str(self.home / "Box"))
        os.symlink(str(self.home / "Store" / "New"), str(self.home / "Box"))
        self.move(self.home / "Store" / "Cloud", self.home / "Store" / "New")
        self.assertEqual(self.leads(), ({"~/Box/Private": "~/Store/New/Private"}, 2))
        self.assertNotIn("Store/Cloud", self.all_of_it())
        self.assertEqual(self.named("Store/New/a.md", "Store/New/Private/p.md"), [True, False])

    def half_moved(self, step, old="Work", new="Clients"):
        """~/Work is ~/Clients now, and the move stopped after `step`."""
        if old == "Work":
            self.linked()
        self.rename(old, new)
        r = subprocess.run([PY, "-I", "-B", str(self.w.base / "stop.py"), step, "locations", "move",
                            str(self.home / old), str(self.home / new), "--apply"], env=self.w.env(),
                           capture_output=True, timeout=300, start_new_session=True)
        self.assertEqual(r.returncode, 9, r.stderr)

    def test_a_move_that_was_cut_off_looks_where_the_folders_lead(self):
        """No collect finishes it, which would look by itself."""
        self.half_moved("profile")
        rc, _out, err = self.w.run(RUN, "removal", "tidy")
        self.assertEqual(rc, 0, err)
        self.assertEqual(self.leads(), (dict(self.BOX, **{"~/Clients/Inner": "~/Documents/Secret"}), 2))
        self.assertNotIn(str(self.home / "Work"), self.all_of_it())
        self.assertEqual(self.named(*self.ASKED), [False, True, True, False])

    def test_one_transaction_holds_the_new_names_and_where_the_folders_lead(self):
        self.half_moved("index")
        self.assertEqual(self.leads(), (dict(self.BOX, **{"~/Clients/Inner": "~/Documents/Secret"}), 2))
        self.assertIn(str(self.home / "Clients" / "w.md"), self.files())

    def finish_blind(self):
        """The rest of the move, while no folder's disk answers."""
        rc, said = self.with_stub("""
from hayfind import infolder, locations, removal
infolder.DISK_WAIT_S = 1
locations.Rules.leads = lambda *a, **k: time.sleep(600)
removal.tidy()
sys.exit(0)""")
        self.assertEqual(rc, 0, said)
        self.assertFalse((self.w.state / "settings" / "move.json").exists())

    def test_a_drive_that_does_not_answer_leaves_the_moved_folder_as_new(self):
        self.half_moved("profile")
        self.finish_blind()
        self.assertEqual(self.leads(), (self.BOX, 1))                              # and ~/Documents, which didn't move
        self.assertNotIn(str(self.home / "Work"), self.all_of_it())
        self.assertEqual(self.named(*self.ASKED), [None, None, None, False])       # nothing is named: nobody knows
        self.collect()
        self.assertEqual(self.named(*self.ASKED), [False, True, True, False])

    def test_a_drive_that_does_not_answer_while_a_link_leads_to_the_moved_folder(self):
        """It was made to lead there before the move, so its row stays as it is, and the index has the old place."""
        self.linked()
        self.rows(yes(self.docs), yes(self.home / "Store" / "Cloud"), no(self.home / "Box" / "Private"))
        self.collect()
        os.unlink(str(self.home / "Box"))
        os.symlink(str(self.home / "Store" / "New"), str(self.home / "Box"))
        self.half_moved("profile", "Store/Cloud", "Store/New")
        self.finish_blind()
        self.assertEqual(self.leads()[0], {})
        self.assertNotIn("Store/Cloud", self.all_of_it())

    def test_a_left_out_folder_spelled_in_another_case_where_that_is_another_place(self):
        """The row isn't carried along then, though it left the folder out: what is read from now on is asked about."""
        self.write("Documents/a.md")
        self.write("Work/a.md", "Work/Private/p.md", words="quokka")
        self.rows(yes(self.docs), yes(self.home / "Work"), no(self.home / "work" / "private"))
        self.collect()
        self.rename("Work", "Clients")
        kept = self.kept()
        rc, said = self.with_stub("from hayfind import setup\nsetup._pathconf = lambda p, n: 1", "locations", "move",
                                  self.home / "Work", self.home / "Clients", "--apply")
        self.assertNotEqual(rc, 0, said)
        self.assertIn("~/Clients/private", said)
        self.assertEqual(self.kept(), kept)
