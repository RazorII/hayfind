"""test_s_archives_counted.py: archives in the plan, in `status` and in the numbers of the commands, with real ones.

    scripts/run-tests.sh test_s_archives_counted

- Status: the numbers of `status` and the names of `status --files` agree with each other and with the files on the disk.
- Everywhere: an archive is one document in every number, and the files in archives are told apart beside it.
- TheSetting: `archives` switched off and on, before, during and after a run, end to end.

Every file is invented. stdlib only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import collections
import contextlib
import gzip
import json
import os
import signal
import unittest
from unittest import mock

from _harness import require_temp_home                                           # noqa: E402

require_temp_home("test_s_archives_counted")

import _removal_checks as RC                                                     # noqa: E402
import test_s_archive_members as TM                                              # noqa: E402
import test_s_archive_rules as AR                                                # noqa: E402
from test_s_archive_members import note                                          # noqa: E402
from test_s_collect import C                                                    # noqa: E402
import _reader_process as RP                                                     # noqa: E402
from test_s_places import token                                                  # noqa: E402
from test_s_reader_archive import made, zipped                                   # noqa: E402
from hayfind import file_counts as FC, members as MB, removal, scheduler         # noqa: E402
from hayfind.readers import formats as FM, in_archive as IN, runner as RUN       # noqa: E402

no, yes = RC.no, RC.yes
OFF, ON = {"archives": False}, {"archives": True}

# the question behind the number of the page's archives row, answered with yes
ASK = """import sys
sys.path.insert(0, %r)
from hayfind import whats_new as W


class Tty(object):
    def say(self, *lines):
        print("\\n".join(lines))

    def yes(self, _question, _default):
        return True


assert W._change_archives(Tty(), W.Look("0.1.7", plugin=False), "hayfind whats-new")
""" % str(RC.SRC)


class Status(TM.Case):
    clock = TM.InParts.clock

    def counted(self, gone=0):
        """{what: how many archives}, after the numbers were compared with the names and the disk. `gone`: files the person
        forgot, which are in no number."""
        with contextlib.closing(C.open_index(readonly=True)) as db:
            got, names = FC.gather(db), FC.names(db)
            self.assertEqual(got.get("archive", {}).get("members", 0), MB.counted(db)[1])
        numbers = collections.Counter()
        for c in got.values():
            numbers.update({k: n for k, n in c.items() if k not in ("searchable", "members", "members_left")})
        self.assertEqual({w: len(v) for w, v in names.items()}, dict(numbers))
        disk = sum(len(names) for _d, _s, names in os.walk(str(self.t.files_root)))
        self.assertEqual(sum(n for c in got.values() for k, n in c.items() if k not in FC.BESIDE), disk - gone)
        self.names, self.lines = names, FC.lines(got)
        return got.get("archive")

    def locked(self, name):
        data = bytearray(zipped([("a.txt", note("quincewort"))]))
        data[data.index(b"PK\x03\x04") + 6] |= 1
        data[data.index(b"PK\x01\x02") + 8] |= 1
        self.put(name, bytes(data))

    def some(self):
        self.put("whole.zip", [("leek.txt", note("leek")), ("offer.docx", RP.small_docx("The quincewort offer stands.")),
                               ("photo.jpg", b"no text"), ("shut.docx", b"PK\x03\x04 nothing")])
        self.put("tape.tar.gz", [("chard.txt", note("chard"))], lambda files: gzip.compress(made(files)))
        self.locked("shut.zip")
        self.put("bad.zip", b"PK\x03\x04 nothing")
        self.put("empty.zip", [])
        self.put("photos.zip", [("one.jpg", b"no text"), ("two.jpg", b"no text")])

    def test_what_archives_there_are(self):
        self.some()
        for _ in range(2):
            self.run_()
            self.assertEqual(self.counted(), {"searchable": 2, "members": 4, "members_name": 1, "members_left": 3,
                                              "locked": 1, "damaged": 1, "nothing": 2})
        self.assertEqual(self.names, {"members_name": ["whole.zip/shut.docx"], "locked": ["shut.zip"], "damaged": ["bad.zip"],
                                      "nothing": ["empty.zip", "photos.zip"]})
        self.assertIn("  Archives             2 searchable, with 4 files in them (1 of those by name alone) · 3 more in them not "
                      "read · 1 with a password · 1 damaged · 2 without a file hayfind reads", self.lines)

    def test_one_that_is_half_read(self):
        def stop(name):
            if name == "celery.txt":
                raise RUN.Stopped("this step has to end")
        self.put("x.zip", [("%s.txt" % b, note(b)) for b in TM.BEDS])
        self.spy.before = stop
        self.run_()
        half = {"searchable": 1, "members": 4, "again": 1}
        self.assertEqual((self.counted(), self.names), (half, {"again": ["x.zip"]}))
        self.assertEqual(self.build_now(), 1)
        db = C.open_index()                              # a run that was killed noted nothing: the index says it itself
        self.addCleanup(db.close)
        db.execute("DELETE FROM meta WHERE key LIKE 'file:%'")
        db.commit()
        self.assertEqual((self.counted(), self.names), (half, {"again": ["x.zip"]}))
        self.spy.before = None
        self.run_()
        self.assertEqual((self.counted(), self.names, self.build_now()), ({"searchable": 1, "members": 10}, {}, 0))

    def build_now(self):
        """How many files "Build it now" still has before it."""
        return scheduler.files_left({"state_home": str(C.HOME)})["n"]

    def test_one_of_which_nothing_is_there_yet(self):
        def stop(_name):
            raise RUN.Stopped("this step has to end")
        self.put("x.zip", [("leek.txt", note("leek"))])
        self.spy.before = stop
        for _ in range(2):                               # new, and known
            self.run_()
            self.assertEqual((self.counted(), self.names), ({"left": 1}, {"left": ["x.zip"]}))

    def test_one_whose_file_was_taken_out(self):
        """Its entry names none of the others until it's listed again."""
        self.put("x.zip", [("leek.txt", note("leek")), ("chard.txt", note("chard"))])
        self.run_()
        with contextlib.closing(C.open_index()) as db:
            removal.remove(db, ["file:x.zip//leek.txt"])
            db.commit()
        self.assertEqual((self.counted(), self.names), ({"searchable": 1, "members": 1, "again": 1}, {"again": ["x.zip"]}))

    def test_a_file_in_it_that_is_refused_for_its_name(self):
        self.put("x.zip", [("leek.txt", note("leek")), ("x %s.txt" % token(), note("chard"))])
        for _ in range(2):
            self.run_()
            self.assertEqual((self.counted(), self.names), ({"searchable": 1, "members": 1, "members_left": 1}, {}))
        self.assertEqual(self.extra("file:x.zip")["members_left"], 1)

    def test_one_that_is_forgotten(self):
        self.put("x.zip", [("leek.txt", note("leek"))])
        self.put("y.zip", [("chard.txt", note("chard"))])
        with open(self.path("a.md"), "wb") as f:
            f.write(note("fennel"))
        self.run_()
        with contextlib.closing(C.open_index()) as db:
            for name in ("x.zip", "a.md"):
                removal.remove(db, ["file:" + name])
                db.execute("INSERT INTO forgotten(path, doc_id, at) VALUES (?, ?, 'now')", (name, "file:" + name))
            db.commit()
        for _ in range(2):
            self.assertEqual((self.counted(gone=2), self.names), ({"searchable": 1, "members": 1}, {}))
            self.run_()

    def test_a_limit_over_the_archive(self):
        files = [("%s.txt" % b, note(b)) for b in TM.BEDS[:4]]
        size = sum(len(d) for _n, d in files)
        for limit, value in (("A.MAX_READ", 3), ("MAX_TEXT", 100), ("A.MAX_UNPACKED", size - 1)):
            where, _dot, name = limit.rpartition(".")
            with self.subTest(limit), mock.patch.object(getattr(IN, where) if where else IN, name, value):
                self.put("%s.zip" % name, files)
                self.run_()
                self.assertEqual(self.extra("file:%s.zip" % name).get("truncated"), True)
                self.assertIn("%s.zip" % name, (self.counted(), self.names["cut"])[1])
        self.put("whole.zip", files)
        with mock.patch.object(IN.A, "MAX_MEMBER", len(files[0][1]) - 1):       # one that is too big by itself is no such
            self.run_()
        self.assertNotIn("truncated", self.extra("file:whole.zip"))
        self.assertEqual(self.counted()["cut"], 3)

    def test_a_file_in_it_that_ends_at_a_limit(self):
        self.put("x.zip", [("beds.xlsx", TM.sheet([["leek", "North"]], self.t.dir))])
        with mock.patch.object(FM, "cut", lambda _record: True):
            self.run_()
        self.assertEqual((self.counted(), self.names), ({"searchable": 1, "members": 1, "cut": 1}, {"cut": ["x.zip"]}))

    def test_while_archives_are_off(self):
        """One is a file of a kind that isn't read then: `status --files` doesn't say that it's missing."""
        self.some()
        self.clock(700)                                  # so that the run notes some of them
        self.run_()
        self.assertIn("left", self.counted())
        with contextlib.closing(C.open_index()) as db:
            removal.remove(db, [d for d in self.t.docs("file") if ".zip" in d or ".tar" in d])
            db.commit()
        with mock.patch.dict(C.SETTINGS, OFF):
            with contextlib.closing(C.open_index(readonly=True)) as db:
                self.assertEqual((FC.gather(db), FC.names(db)), ({"text": {"searchable": 1}}, {}))


class TheSetting(AR.OnACopy):
    def members(self):
        return self.sql("SELECT count(*) FROM members")[0][0]

    def test_only_what_the_setting_leaves_out_is_its_own(self):
        """What a folder left out by hand still has in the index goes too, on a line of its own."""
        self.put("Papers/x.zip", [("n%d.md" % i, "larkspur n%d" % i) for i in range(3)])
        self.put("Private/y.zip", [("n%02d.md" % i, "quokkalantern n%d" % i) for i in range(40)])
        self.rows(yes(self.home))
        self.collect()
        self.rows(yes(self.home), no(self.home / "Private"))                     # no run since
        said = self.cli("config", "set", "archives=off")
        self.assertIn("  Stops looking into archives: 1 archive and 3 files in it can't be found any more once this is "
                      "applied. Nothing on your disk changes.\n", said)
        self.assertIn("Private left your list by hand earlier, and hayfind had kept its 1 document", said)
        self.cli("config", "set", "archives=off", "--apply")
        self.assertEqual((self.files(), self.members()), ([], 0))

    GOES = ("  Stops looking into archives: 27 archives and 32 files in them can't be found any more once this is "
            "applied. Nothing on your disk changes.\n")

    def off_by_hand(self):
        """`archives` switched off in the file itself: a run holds back what goes, being so many."""
        self.put("Papers/x.zip", [("n%d.md" % i, "larkspur n%d" % i) for i in range(3)])
        self.put("Papers/y.zip", [("m%d.md" % i, "chard m%d" % i) for i in range(4)])
        for i in range(25):
            self.put("Many/a%02d.zip" % i, [("k.md", "celery k%d" % i)])
        self.write("Papers/a.md")
        self.rows(yes(self.home / "Papers"), yes(self.home / "Many"))
        self.collect()
        self.assertRegex(self.cli("config"), r"\nArchives +on: 27 archives, with 32 files in them\n")
        self.assertIn(self.GOES, self.cli("config", "set", "archives=off"))
        self.w.profile_path.write_text(json.dumps(dict(json.loads(self.w.profile_path.read_text()), archives=False)))
        self.assertEqual(self.collect()["docs_kept_left_out"], 27)
        self.assertEqual(self.members(), 32)

    def test_off_by_hand_and_then_by_the_command(self):
        self.off_by_hand()
        said = self.cli("config", "set", "archives=off")
        self.assertIn(self.GOES, said)
        self.assertNotIn("Nothing to change", said)
        self.assertEqual(self.members(), 32)
        self.assertIn("Done. 27 documents and 32 files in archives can't be found any more.",
                      self.cli("config", "set", "archives=off", "--apply"))
        self.assertEqual((self.files(), self.members()), (["Papers/a.md"], 0))
        self.assertIn("Nothing to change.", self.cli("config", "set", "archives=off", "--apply"))
        self.collect()
        self.assertEqual(self.holding("celery", "larkspur"), [])
        self.assertNotIn("can still be found", self.cli("status"))

    def test_off_by_hand_with_a_folder_left_out_since(self):
        """The change has a line of its own for what the setting left behind: it wasn't the folder."""
        self.off_by_hand()
        said = self.cli("exclude", str(self.home / "Many"))
        self.assertIn("  You had switched off looking into archives, and hayfind had kept 27 archives and 32 files in them. "
                      "They go with this change.\n", said)
        self.assertNotIn("earlier", said)
        self.assertNotIn("were left out already", said)
        self.assertIn("Done. 27 documents and 32 files in archives can't be found any more.",
                      self.cli("exclude", str(self.home / "Many"), "--apply"))
        self.assertEqual(self.files(), ["Papers/a.md"])

    def test_no_line_says_all_is_searchable_while_files_are_held_back(self):
        self.off_by_hand()
        said = self.cli("status", "--files")
        self.assertNotIn(FC.NONE, said)
        self.assertIn("held: 27 files your changed settings leave out. They can still be found until you run hayfind collect "
                      "--allow-deletes", said)
        self.cli("config", "set", "archives=off", "--apply")
        self.assertEqual(self.cli("status", "--files"), FC.NONE + "\n")

    def test_whats_new_takes_out_what_the_setting_left_behind(self):
        self.off_by_hand()
        script = self.w.base / "ask.py"
        script.write_text(ASK)
        said = self.run_script(script)
        self.assertIn(self.GOES, said)
        self.assertTrue(said.endswith("Turned off.\n"), said)
        self.assertEqual((self.files(), self.members()), (["Papers/a.md"], 0))
        said = self.run_script(script)
        self.assertIn("  Looks into the archives in your folders.", said)
        self.assertNotIn("Stops looking", said)
        self.assertIs(json.loads(self.w.profile_path.read_text())["archives"], True)

    def run_script(self, script):
        rc, out, err = self.w.run(str(script))
        self.assertEqual((rc, err), (0, ""), out)
        return out

    def test_archives_without_a_file_that_is_read(self):
        """The plan names them, as they go from the index with their names."""
        self.put("Papers/x.zip", [("a.bin", "quincewort"), ("b.bin", "quincewort")])
        self.put("Papers/y.zip", [("c.bin", "quincewort")])
        self.write("Papers/a.md")
        self.rows(yes(self.home))
        self.collect()
        self.assertEqual((self.members(), len(self.files())), (0, 3))
        self.assertRegex(self.cli("config"), r"\nArchives +on: 2 archives\n")
        self.assertIn("  Stops looking into archives: 2 archives can't be found any more once this is applied. Nothing on "
                      "your disk changes.\n", self.cli("config", "set", "archives=off"))
        self.assertIn("Done. 2 documents can't be found any more.", self.cli("config", "set", "archives=off", "--apply"))

    def test_web_pages_that_go_with_a_conversation(self):
        url = "https://example.com/solar"
        RC.transcript(self.projects, "-garden", RC.SIDS[0], "see " + url)
        self.write("Papers/a.md")
        self.rows(yes(self.home))
        self.collect()
        self.page(url, "wombat solar panels", "wombat.md")
        self.collect()
        store = str(self.projects / "-garden")
        self.assertIn("1 web page only these conversations link to goes too.", self.cli("exclude", store))
        self.assertIn("Done. 1 document and 1 web page can't be found any more. A later index run also cleans their text",
                      self.cli("exclude", store, "--apply"))
        self.assertEqual(self.files(), ["Papers/a.md"])

    def copies(self):
        """Every file in the staging folder."""
        root = str(self.w.state / "staging")
        return sorted(os.path.relpath(os.path.join(d, n), root) for d, _s, names in os.walk(root) for n in names)

    def tidy(self):
        rc, _out, err = self.w.run(RC.RUN, "removal", "tidy")
        self.assertEqual(rc, 0, err[-2000:])

    def test_a_killed_runs_copies_go_with_what_is_taken_out(self):
        """The archive's copy and the files unpacked from it. The folder of a setup that is open stays."""
        for how in (("config", "set", "archives=off", "--apply"), ("removal", "tidy"), ("exclude", "Papers", "--apply")):
            with self.subTest(how=how):
                run = self.half_read()
                run.kill()
                run.communicate(timeout=60)
                self.assertTrue([p for p in self.copies() if p.endswith(".zip")], self.copies())
                mine = self.w.state / "staging" / "setup-1"
                mine.mkdir()
                (mine / "profile.json").write_text("{}")
                if how[0] == "removal":
                    self.command(set=OFF, yes=True)
                    self.tidy()
                else:
                    self.cli(*[str(self.home / a) if a == "Papers" else a for a in how])
                self.assertEqual(self.copies(), ["setup-1/profile.json"])
                self.assertEqual(self.members(), 0)

    def test_a_live_runs_copies_stay(self):
        run = self.half_read()
        had = self.copies()
        self.assertTrue(had)
        self.tidy()
        command = self.start(RC.CLI, "config", "set", "archives=off", "--apply")
        self.until(lambda: json.loads(self.w.profile_path.read_text()).get("archives") is False)
        self.assertTrue(self.locked())
        self.assertEqual(self.copies(), had)
        self.go_on(run)
        _out, err = command.communicate(timeout=120)
        self.assertEqual((command.returncode, self.copies()), (0, []), err[-2000:])

    def half_read(self):
        """A run held in the middle of an archive."""
        self.put("Papers/big.zip", [("n%03d.md" % i, "quokkalantern n%d" % i) for i in range(900)])
        self.write("Papers/a.md")
        self.rows(yes(self.home))
        run = self.start(RC.RUN, "collect", "--json")
        self.until(lambda: self.w.state.joinpath("index.db").exists() and self.sql(
            "SELECT count(*) FROM sqlite_master WHERE name='members'")[0][0] and self.members() > 0)
        run.send_signal(signal.SIGSTOP)
        self.addCleanup(lambda: run.poll() is None and run.send_signal(signal.SIGCONT))
        self.assertTrue(self.locked(), "the collect was over before it could be held")
        self.assertLess(self.members(), 900)
        return run

    def go_on(self, run):
        run.send_signal(signal.SIGCONT)
        _out, err = run.communicate(timeout=120)
        self.assertEqual(run.returncode, 0, err[-2000:])

    def none_of_it(self):
        self.assertEqual((self.files(), self.members(), self.found("quokkalantern")), (["Papers/a.md"], 0, []))

    def test_off_while_a_run_reads_one(self):
        run = self.half_read()
        command = self.start(RC.CLI, "config", "set", "archives=off", "--apply")
        self.until(lambda: json.loads(self.w.profile_path.read_text()).get("archives") is False)
        self.go_on(run)
        out, err = command.communicate(timeout=120)
        self.assertEqual(command.returncode, 0, err[-2000:])
        self.assertIn("can't be found any more", out)
        self.none_of_it()                                # and what the run had in hand isn't stored after it
        self.collect()
        self.none_of_it()
        self.assertEqual(self.holding("quokkalantern"), [])

    def test_a_run_that_goes_on_after_the_setting_was_written(self):
        """The command was stopped right after its write: the run ends by itself, and the next one takes the rest."""
        run = self.half_read()
        self.command(set=OFF, yes=True)
        self.go_on(run)
        self.assertLess(self.members(), 900)
        self.collect()
        self.none_of_it()

    def test_on_again_half_way(self):
        run = self.half_read()
        self.command(set=OFF, yes=True)
        self.go_on(run)
        had = self.members()
        self.command(set=ON, yes=True)
        self.collect()
        self.assertEqual((had > 0, self.members(), len(self.found("quokkalantern")) > 0), (True, 900, True))
        self.assertEqual(self.sql("SELECT count(*) FROM documents WHERE source_key LIKE 'part:%'"), [(0,)])

    def test_run_now_of_one_folder(self):
        self.put("Papers/x.zip", [("n%d.md" % i, "larkspur n%d" % i) for i in range(4)])
        self.put("Work/y.zip", [("m.md", "celery")])
        self.write("Papers/a.md")
        self.rows(yes(self.home), archives=False)
        self.cli("run", "now", str(self.home / "Papers"))
        self.assertEqual(self.files(), ["Papers/a.md"])
        self.command(set=ON, yes=True)
        self.cli("run", "now", str(self.home / "Papers"))
        self.assertEqual((len(self.files()), self.members(), self.found("celery")), (6, 4, []))
        os.unlink(str(self.home / "Papers/x.zip"))
        self.cli("run", "now", str(self.home / "Papers"))
        self.assertEqual((self.files(), self.members()), (["Papers/a.md"], 0))


class Everywhere(AR.OnACopy):
    BOTH = "3 documents and 41 files in archives"

    def some(self):
        """Two archives and a note in Papers, an archive and a note in Work."""
        self.put("Papers/x.zip", [("n%02d.md" % i, "quokkalantern n%d" % i) for i in range(40)])
        self.put("Papers/y.zip", [("one.md", "larkspur")])
        self.put("Work/z.zip", [("two.md", "celery")])
        self.write("Papers/a.md", "Work/b.md")
        self.rows(yes(self.home / "Papers"), yes(self.home / "Work"))

    def test_run_now(self):
        self.some()
        papers = str(self.home / "Papers")
        self.assertIn("Done. %s read.\n" % self.BOTH, self.cli("run", "now", papers))
        self.assertIn("Done. Nothing had changed.\n", self.cli("run", "now", papers))
        self.put("Papers/y.zip", [("one.md", "larkspur"), ("three.md", "chard")])
        self.assertIn("Done. 1 document and 1 file in an archive read.\n", self.cli("run", "now", papers))
        self.put("Papers/y.zip", [("three.md", "chard")])
        self.assertIn("Done. 1 document read, 1 file in an archive taken out.\n", self.cli("run", "now", papers))
        os.unlink(papers + "/x.zip")
        self.assertIn("Done. 1 document and 40 files in archives taken out.\n", self.cli("run", "now", papers))
        self.collect()
        kept = [json.loads(s) for (s,) in self.sql("SELECT stats FROM runs WHERE kind='collect'")]
        self.assertFalse(set(k for s in kept for k in s) & {"members_changed", "entries_twice", "members_deleted"})

    def test_the_folders(self):
        self.some()
        self.collect()
        said = self.cli("locations", "list")
        self.assertRegex(said, r"indexed +~/Papers +%s\n" % self.BOTH)
        self.assertRegex(said, r"indexed +~/Work +2 documents and 1 file in an archive")
        self.assertIn("%s in the index" % self.BOTH, self.cli("config", "facts"))
        self.assertIn("\n  file      live 5   (with 42 files in archives)\n", self.cli("status"))
        self.assertEqual(json.loads(self.cli("status", "--json"))["index"]["in_archives"], 42)
        os.unlink(str(self.home / "Papers/x.zip"))
        os.unlink(str(self.home / "Papers/y.zip"))
        self.collect()
        self.assertRegex(self.cli("locations", "list"), r"indexed +~/Papers +1 document\n")

    def test_leaving_a_folder_out(self):
        self.some()
        self.collect()
        papers = str(self.home / "Papers")
        self.assertIn("~/Papers: %s can't be found any more" % self.BOTH, self.cli("exclude", papers))
        self.assertIn("Done. %s can't be found any more" % self.BOTH, self.cli("exclude", papers, "--apply"))
        self.assertEqual(self.files(), ["Work/b.md", "Work/z.zip", "Work/z.zip//two.md"])

    def test_a_folder_left_out_by_hand(self):
        """What a run holds back for a yes is said the same way once there is one."""
        self.some()
        self.many("Papers", 30)
        self.collect()
        self.rows(no(self.home / "Papers"), yes(self.home / "Work"))
        self.assertIn("33 documents and 41 files in archives", self.cli("exclude", str(self.home / "Work")))

    def test_a_move(self):
        self.some()
        self.collect()
        os.rename(str(self.home / "Papers"), str(self.home / "Letters"))
        old, new = str(self.home / "Papers"), str(self.home / "Letters")
        self.assertIn("hayfind reads its %s again." % self.BOTH, self.cli("locations", "move", old, new))
        self.cli("locations", "move", old, new, "--apply")
        os.rename(new, str(self.home / "Work" / "Private"))
        self.assertIn("its 3 documents and 41 files in archives", self.cli("locations", "move", new, str(
            self.home / "Work" / "Private")))

    def test_a_move_to_a_place_where_some_of_it_is_left_out(self):
        self.some()
        self.rows(yes(self.home / "Papers"), yes(self.home / "Work"), no(self.home / "Letters" / "Old"))
        os.makedirs(str(self.home / "Papers" / "Old"))
        os.rename(str(self.home / "Papers/x.zip"), str(self.home / "Papers/Old/x.zip"))
        self.collect()
        os.rename(str(self.home / "Papers"), str(self.home / "Letters"))
        move = "locations", "move", str(self.home / "Papers"), str(self.home / "Letters")
        said = self.cli(*move)
        self.assertIn("its 2 documents and 1 file in an archive again.", said)
        self.assertIn("1 document and 40 files in archives", said)
        self.assertIn("1 document and 40 files in archives can't be found any more.", self.cli(*move + ("--apply",)))
        self.assertEqual(self.found("quokkalantern"), [])


if __name__ == "__main__":
    unittest.main()
