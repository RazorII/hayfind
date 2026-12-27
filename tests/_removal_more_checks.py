"""_removal_more_checks.py: the edges of taking things out of hayfind (hayfind.removal), beside _removal_checks.py,
whose world it uses. test_s_removal_more.py runs these on the system's Python, test_v_removal_more.py on the venv's.

- Only what the rules or the guard surely say goes. A disk that doesn't answer, a sign on the disk nobody was asked
  about and a rule that couldn't be judged keep the documents; what the person's own words leave out goes whatever else
  is true of the place.
- Two commands beside a page fetch don't wait for each other, a full disk leaves no lock behind, a run that had to stop
  says so, and one that was stopped too often comes to its end.
- A yes that was cut off is finished with the schedule off too, exactly that yes. An app's yes ends with that time of
  being off.
- What the clean-up couldn't do stays due, status says so, and once it's done no removed word is in any file.
- What is only gone from the disk makes the index written anew once in 24 hours, not in every run, and says nothing.

Invented folders under a temp HOME; every program is a child process on this interpreter. stdlib only.
"""
from __future__ import annotations

import fcntl
import json
import os
import random
import shutil
import sqlite3
import time
import unittest

from _harness import SRC, require_temp_home     # noqa: E402

require_temp_home("_removal_more_checks")

from _removal_checks import ADDRESS, CLI, RUN, SIDS, WORD, Base, no, transcript, yes        # noqa: E402

# A collect in a child process with something of its insides replaced: `%s` is the code that does it.
BROKEN = """import json, os, sqlite3, sys
sys.path.insert(0, %r)
from hayfind import collect, common as C, locations, profile_store, removal
%s
sys.exit(collect.main(['--json']))
"""
NO_ROOM = "removal._room = lambda size: False"
PLUG_IN = '''import os, time
from hayfind import common as C
from hayfind.registry import ReaderSpec


def scan(ctx):
    home = os.environ["HOME"]
    mark = top = int(ctx.meta.get("ledger:mark", "0"))
    with open(home + "/ledger-n") as f:
        n = int(f.read())
    for i in range(1, 1 + n):
        if i <= mark:
            yield C.Seen("ledger:%d" % i)
            continue
        yield C.Doc(doc_id="ledger:%d" % i, source="ledger", title=str(i), date="2026-11-01", date_last="2026-11-01",
                    path="", content_hash=C.sha256_text(str(i)), source_key="k",
                    chunks=[C.ChunkIn(0, "Ledger: %d\\nentry %d" % (i, i), "2026-11-01")],
                    born="2026-11-01T09:00:00+00:00")
        top = i
    end = time.monotonic() + 30
    if os.path.exists(home + "/slow"):
        open(home + "/reading", "w").close()
        while C.must_stop() is None and time.monotonic() < end:
            time.sleep(0.05)
    ctx.meta_out["ledger:mark"] = str(top)


READER = ReaderSpec(name="ledger", scan=scan, header_prefix="Ledger: ", meta_prefix="ledger:")
'''


class More(Base):
    def broken(self, how):
        p = self.w.base / "broken.py"
        p.write_text(BROKEN % (str(SRC), how), encoding="utf-8")
        rc, out, err = self.w.run(str(p))
        self.assertEqual(rc, 0, err[-2000:])
        return json.loads(out)

    def script(self, code, *args):
        p = self.w.base / "script.py"
        p.write_text("import sys\nsys.path.insert(0, %r)\n%s" % (str(SRC), code), encoding="utf-8")
        rc, out, err = self.w.run(str(p), *args)
        self.assertEqual(rc, 0, err[-2000:])
        return out

    def hold(self, name):
        fd = os.open(str(self.w.state / "run" / name), os.O_RDWR | os.O_CREAT, 0o600)
        fcntl.flock(fd, fcntl.LOCK_EX)
        end = [fd]
        self.addCleanup(lambda: end and os.close(end.pop()))
        return lambda: os.close(end.pop())

    def is_free(self, name):
        fd = os.open(str(self.w.state / "run" / name), os.O_RDWR | os.O_CREAT, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except OSError:
            return False
        finally:
            os.close(fd)

    def left_in(self, *words):
        return [f for f in self.holding(*words) if f[0].split("/")[0] != "logs"]

    def status(self):
        rc, out, err = self.w.run(CLI, "status")
        self.assertIn(rc, (0, 1), err[-2000:])
        return out

    def tidy(self):
        rc, out, err = self.w.run(RUN, "removal", "tidy")
        self.assertEqual(rc, 0, err[-2000:])
        return out


class OnlyWhatIsSure(More):
    def test_a_folder_that_cant_be_listed_keeps_what_its_name_only_might_mean(self):
        """`Databases` is a browser's name in another spelling: whether it is can't be told without the list."""
        self.many("Work/Databases", 25)
        self.many("Private", 25)
        self.rows(yes(self.home))
        self.collect()
        work = self.home / "Work"
        for mode in (0o300, 0o100):
            with self.subTest(oct(mode)):
                os.chmod(str(work), mode)
                try:
                    self.leave_out(yes(self.home), no(self.home / "Private"))
                    self.collect()
                finally:
                    os.chmod(str(work), 0o700)
                self.assertEqual(self.files(), ["Work/Databases/n%02d.md" % i for i in range(25)])

    def test_a_folder_that_is_a_link_to_itself_keeps_its_documents(self):
        self.many("Work", 25)
        self.write("Papers/a.md", "Private/b.md")
        self.rows(yes(self.home))
        self.collect()
        os.rename(str(self.home / "Work"), str(self.w.base / "aside"))
        os.symlink("Work", str(self.home / "Work"))
        self.leave_out(yes(self.home), no(self.home / "Private"))
        self.assertEqual(len(self.files()), 26)

    def test_an_error_while_judging_keeps_the_document(self):
        self.many("Work", 25)
        self.many("Private", 25)
        self.rows(yes(self.home))
        self.collect()
        self.command(set={"locations": [yes(self.home), no(self.home / "Private")]})
        for error in ("OSError(5, 'EIO')", "ValueError('x')", "locations.CantTell('x')"):
            with self.subTest(error):
                self.script("""
from hayfind import locations, removal
real, asked = locations.Rules.read, []
def read(self, p, *a, **k):
    if '/Work/' in str(p):
        asked.append(p)
        raise %s
    return real(self, p, *a, **k)
locations.Rules.read = read
r = removal.apply_now()
assert r.done and r.unsure == len(asked) == 25, (r, len(asked))
""" % error)
                self.assertEqual(self.files(), ["Work/n%02d.md" % i for i in range(25)])

    def test_nothing_is_fetched_from_icloud(self):
        """`Cloud` is only in iCloud now, by a stand-in: a look inside fails while downloads are off, and is noted as a
        fetch while they're on. What is there stays, and nothing makes macOS fetch it."""
        self.write("Cloud/a.md", "Cloud/deep/b.md", "Papers/c.md", "Private/d.md", "Later/e.md")
        self.rows(yes(self.home), schedule={"policy": "off"})
        self.collect()
        disk = """
import ctypes, errno, os
from hayfind import common as C
libc = ctypes.CDLL("/usr/lib/libSystem.B.dylib")
fetched, refused = [], []
def cloud(real):
    def look(p=".", *a, **k):
        if not isinstance(p, int) and "/Cloud/" in os.fsdecode(p) + ("/" if real is lists else ""):
            if libc.getiopolicy_np(C.IOPOL_TYPE_VFS_MATERIALIZE_DATALESS_FILES, C.IOPOL_SCOPE_PROCESS) != C.IOPOL_OFF:
                fetched.append(os.fsdecode(p))
            else:
                refused.append(p)
                raise OSError(errno.EDEADLK, "Resource deadlock avoided", p)
        return real(p, *a, **k)
    return look
lists = os.scandir
os.lstat, os.stat, os.scandir = cloud(os.lstat), cloud(os.stat), cloud(os.scandir)
"""
        end = "\nassert refused and not fetched, (len(refused), fetched)\n"
        left = ["Cloud/a.md", "Cloud/deep/b.md", "Later/e.md", "Papers/c.md"]
        self.command(set={"locations": [yes(self.home), no(self.home / "Private")]})
        with self.subTest("the count before a yes"):
            self.script(disk + """
from hayfind import config, removal
c = removal.count(config.load())
assert (c.docs, c.unsure) == ({"file": 1}, 2), c""" + end)
        with self.subTest("status"):
            self.script(disk + "from hayfind import overview\noverview.to_be_removed()" + end)
        with self.subTest("a command"):
            self.script(disk + """
from hayfind import removal
r = removal.apply_now()
assert (r.done, r.docs, r.unsure) == (True, 1, 2), r""" + end)
            self.assertEqual(self.files(), left)
        self.command(set={"locations": [yes(self.home), no(self.home / "Private"), no(self.home / "Later")]})
        with self.subTest("a tick with the schedule off"):
            self.script(disk + "from hayfind import removal\nassert removal.tidy() == 0" + end)
            self.assertEqual(self.files(), left[:2] + left[3:])
        with self.subTest("a collect"):
            self.script(disk + "from hayfind import collect\ncollect.run(sources=['file'])" + end)
            self.assertEqual(self.files(), left[:2] + left[3:])

    def test_a_browsers_file_in_a_folder_waits_for_a_yes(self):
        self.many("Old Mac", 25)
        self.write("Papers/a.md")
        self.rows(yes(self.home))
        self.collect()
        self.assertEqual(self.sql("SELECT count(*) FROM meta WHERE key='nothing_left_out'"), [(1,)])
        self.write("Old Mac/logins.json")
        self.assertIs(self.command(waiting=True)["waiting"], True)
        res = self.collect()
        self.assertEqual((len(self.files()), res["docs_kept_left_out"]), (26, 25))
        self.assertIn("held: 25 files a browser's file in the same folder leaves out. They can still be found until "
                      "you run hayfind collect --allow-deletes\n", self.status())
        self.leave_out(yes(self.home), no(self.home / "Old Mac"))       # the person's own word for it is enough
        self.assertEqual(self.files(), ["Papers/a.md"])

    def test_a_browsers_file_in_a_folder_of_an_older_profile(self):
        self.many("Docs/Inner", 25)
        self.write("Docs/a.md")
        inner = self.home / "Docs" / "Inner"
        self.w.profile({"roots": [str(self.home / "Docs"), str(inner)]})
        self.collect()
        before = self.files()
        self.assertEqual(len(before), 26)
        (inner / "Login Data").write_text("x", encoding="utf-8")
        self.assertEqual(self.collect().get("docs_kept_left_out"), 25)
        self.assertEqual(self.files(), before)
        self.assertIn("removal-cap-file", self.w.alerts())
        self.collect("--allow-deletes")
        self.assertEqual(self.files(), ["a.md"])

    def test_the_persons_word_goes_before_a_marker_file(self):
        self.many("Private", 25)
        self.many("Marked", 25)
        self.write("Papers/a.md")
        os.symlink(str(self.home / "Private" / "n00.md"), str(self.home / "Papers" / "link.md"))
        for i in range(21):
            transcript(self.projects, "-garden", "%08d-bbbb-4c2d-9e3f-000000000001" % i, WORD)
        self.rows(yes(self.home))
        self.collect()
        self.assertEqual(len(self.w.docs()), 73)
        for p in (self.home / "Private", self.home / "Marked", self.projects / "-garden"):
            (p / ".hayfind-ignore").write_text("")
        got = self.leave_out(yes(self.home), no(self.home / "Private"), no(self.projects / "-garden"))
        self.assertEqual(got["held"], {"file": 25})
        self.assertEqual(self.w.docs(), ["file:Marked/n%02d.md" % i for i in range(25)] + ["file:Papers/a.md"])
        self.assertIn("held: 25 files a .hayfind-ignore file leaves out. They can still be found until you run hayfind "
                      "collect --allow-deletes\n", self.status())
        self.collect("--allow-deletes")
        self.assertEqual(self.files(), ["Papers/a.md"])
        self.assertNotIn("held:", self.status())

    def test_a_link_to_a_place_with_a_skipped_name_isnt_the_persons_word(self):
        self.many("Work", 25)
        self.write("Papers/a.md", "Private/b.md")
        self.rows(yes(self.home))
        self.collect()
        self.leave_out(yes(self.home), no(self.home / "Private"))        # a standing yes, about something else
        (self.home / ".cloud").mkdir()
        os.rename(str(self.home / "Work"), str(self.home / ".cloud" / "Work"))
        os.symlink(str(self.home / ".cloud" / "Work"), str(self.home / "Work"))
        res = self.collect()
        self.assertEqual((len(self.files()), res["docs_kept_left_out"]), (26, 25))
        self.assertIn("held: 25 files a changed link leaves out. ", self.status())

    def test_a_command_goes_by_the_folder_names_it_has_just_written(self):
        self.many("Work/Build", 25)
        self.write("Papers/a.md")
        self.rows(yes(self.home))
        self.collect()
        got = self.command(set={"exclude": {"dir_names": ["Build"]}}, apply=True)
        self.assertEqual((got["applied"]["docs"], self.files()), (25, ["Papers/a.md"]))

    def test_a_change_by_hand_that_couldnt_be_noted_is_no_yes(self):
        self.many("Private", 25)
        self.rows(yes(self.home))
        self.collect()
        self.command(set={"locations": [yes(self.home), no(self.home / "Private")]})
        self.broken("""
def full(*a, **k):
    raise OSError(28, 'No space left on device')
profile_store.after_hand_edit = full
""")
        self.assertEqual(len(self.files()), 25)
        self.collect()
        self.assertEqual(self.files(), [])

    def test_a_forgotten_file_stays_away_in_another_letter_case_and_no_other_file_does(self):
        self.write("Papers/a.md", "Papers/b.md")
        self.rows(yes(self.home))
        self.collect()
        self.assertEqual(self.w.run(CLI, "forget", "file:Papers/b.md")[0], 0)
        os.rename(str(self.home / "Papers" / "b.md"), str(self.home / "Papers" / "B.MD"))
        if not (self.home / "Papers" / "b.md").exists():
            self.skipTest("this volume tells letter cases apart")
        self.assertEqual(self.collect()["forgotten_skipped"], 1)
        self.assertEqual(self.files(), ["Papers/a.md"])
        os.rename(str(self.home / "Papers"), str(self.home / "PAPERS"))
        self.collect()
        self.assertEqual([f.lower() for f in self.files()], ["papers/a.md"])
        os.rename(str(self.home / "PAPERS" / "B.MD"), str(self.home / "PAPERS" / "c.md"))     # really another name
        self.collect()
        self.assertEqual([f.lower() for f in self.files()], ["papers/a.md", "papers/c.md"])

    def test_another_file_whose_name_differs_in_letter_case_isnt_the_forgotten_one(self):
        """On a volume that tells them apart, for which a stand-in answers."""
        out = self.script("""
import collections
from hayfind import collect
Place = collections.namedtuple("Place", "kind stored")
class Volume(object):
    def __init__(self, same):
        self.same = same
    def where(self, p):
        return p
    def place(self, p):
        return Place("file", p.lower() if self.same else p)
for same in (True, False):
    u = collect._Unforgotten(collect, set(), {"/Users/example/b.md"}, {}, by_file=True)
    u._rules = Volume(same)
    print(u._respelled("/Users/example/B.md"), u._respelled("/Users/example/c.md"))
""")
        self.assertEqual(out, "True False\nFalse False\n")

    def test_random_folders_with_a_disk_that_doesnt_answer(self):
        """What goes is what a simple reading of the rows says, however the disk behaves meanwhile."""
        names = ["Work", "Papers", "Databases", "cookies", "Notes 1", "Private"]
        rnd = random.Random(17)
        self.write(*["%s/%s/n%d.md" % (a, b, i) for a in names for b in names for i in (1, 2)])
        folders = ["%s/%s" % (a, b) for a in names for b in names]
        for case in range(6):
            out = rnd.sample(folders, 5) + [rnd.choice(names)]
            self.command(set={"contract_version": 2, "id_roots": [str(self.home)], "locations": [yes(self.home)]})
            self.collect("--allow-deletes")
            before = self.files()
            self.assertEqual(len(before), 72)
            self.command(set={"locations": [yes(self.home)] + [no(self.home / d) for d in out]})
            d, how = rnd.choice(names), ("closed", "blind", "away", "a file", "loop", "empty")[case]
            p, aside = str(self.home / d), str(self.w.base / "aside")
            if how in ("closed", "blind"):
                os.chmod(p, 0 if how == "closed" else 0o300)
            else:
                os.rename(p, aside)
                if how == "a file":
                    self.write(d)
                elif how == "loop":
                    os.symlink(d, p)
                elif how == "empty":
                    os.mkdir(p)
            try:
                self.command(apply=True)
            finally:
                if how in ("closed", "blind"):
                    os.chmod(p, 0o700)
                else:
                    if os.path.lexists(p):
                        os.rmdir(p) if how == "empty" else os.unlink(p)
                    os.rename(aside, p)
            gone = set(before) - set(self.files())
            may = {f for f in before if any(f.startswith(x + "/") for x in out)}
            self.assertEqual(sorted(gone - may), [], (case, d, how, out))
            self.assertEqual(sorted(f for f in may - gone if not f.startswith(d + "/")), [], (case, d, how, out))


class Locks(More):
    def test_a_command_that_waits_for_one_lock_holds_no_later_one(self):
        self.write("Papers/a.md", "Private/b.md")
        self.rows(yes(self.home))
        self.collect()
        free = self.hold("collect.lock")
        command = self.start(self.driver, json.dumps({"set": {"locations": [yes(self.home), no(self.home / "Private")]},
                                                      "apply": True}))
        self.until(lambda: not self.is_free("make-way.lock"))            # it waits
        time.sleep(0.3)
        self.assertTrue(self.is_free("pages.lock"), "it holds the page lock while it waits for the other")
        free()
        _out, err = command.communicate(timeout=60)
        self.assertEqual((command.returncode, self.files()), (0, ["Papers/a.md"]), err[-2000:])

    def test_two_commands_beside_a_page_fetch(self):
        self.write("Papers/a.md", "Private/b.md")
        self.rows(yes(self.home))
        self.collect()
        self.command(set={"locations": [yes(self.home), no(self.home / "Private")]})
        for _ in range(3):
            free = self.hold("pages.lock")
            two = [self.start(self.driver, json.dumps({"apply": True})) for _ in range(2)]
            time.sleep(1)
            free()
            for p in two:
                _out, err = p.communicate(timeout=30)
                self.assertEqual(p.returncode, 0, err[-2000:])
        self.assertEqual(self.files(), ["Papers/a.md"])

    def test_a_full_disk_leaves_no_lock_behind(self):
        self.write("Papers/a.md")
        self.rows(yes(self.home))
        self.collect()
        out = self.script("""
import errno, fcntl, os
from hayfind import collect, common as C, fetch, removal
real, stamp = os.pwrite, C._profile_stamp
def full(*a):
    raise OSError(errno.ENOSPC, "No space left on device")
def held():
    for name in ("collect.lock", "pages.lock"):
        fd = os.open(str(C.P.run / name), os.O_RDWR | os.O_CREAT, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            print("held after", what, name)
        os.close(fd)
os.pwrite = full                                        # the lock is taken all the same
for what, take in (("collect", lambda: collect._unlock(collect._lock())), ("fetch", lambda: os.close(fetch._lock())),
                   ("tidy", removal.tidy)):
    take()
    C.heed_way(False)
    held()
what = "make_way"
with removal.make_way(1) as left:
    assert not left, left
held()
os.pwrite = real
C._profile_stamp = full                                 # and whatever fails after the lock was taken gives it back
for what, take in (("collect", collect._lock), ("fetch", fetch._lock), ("tidy", removal.tidy)):
    try:
        take()
    except OSError:
        pass
    held()
print("done")
""")
        self.assertEqual(out, "done\n")

    def test_a_run_that_had_to_stop_doesnt_say_it_read_to_the_end(self):
        folder = self.w.base / "plugins" / "ledger"
        folder.mkdir(parents=True)
        (folder / "ledger.py").write_text(PLUG_IN, encoding="utf-8")
        self.write("Papers/a.md", "Private/b.md")
        (self.home / "ledger-n").write_text("3")
        self.rows(yes(self.home), plugin_paths=[str(folder)])
        self.collect()
        ledger = lambda: [d for d in self.w.docs() if d.startswith("ledger:")]      # noqa: E731
        self.assertEqual(len(ledger()), 3)
        ok = self.sql("SELECT value FROM meta WHERE key='last_collect_ok'")
        (self.home / "ledger-n").write_text("6")
        (self.home / "slow").write_text("")
        time.sleep(1.1)                                  # last_collect_ok has whole seconds
        run = self.start(RUN, "collect", "--json")
        self.until(lambda: (self.home / "reading").exists())
        self.command(apply=True)                         # it only asks for the lock: no profile changes
        _out, err = run.communicate(timeout=60)
        self.assertEqual(run.returncode, 0, err[-2000:])
        self.assertEqual(self.sql("SELECT value FROM meta WHERE key='last_collect_ok'"), ok)
        os.unlink(str(self.home / "slow"))
        self.collect()
        self.assertEqual(ledger(), ["ledger:%d" % i for i in range(1, 7)])

    def test_a_run_that_was_stopped_too_often_goes_on(self):
        self.write("Papers/a.md")
        self.rows(yes(self.home))
        self.collect()
        stops = self.w.state / "run" / "way-stops"
        self.write("Papers/new.md")
        wait = self.hold("make-way.lock")                # somebody waits, all the time
        for n in (1, 2, 3):
            self.w.collect()
            self.assertEqual((stops.read_text(), self.files()), ("%d\n" % n, ["Papers/a.md"]))
        self.collect()
        self.assertEqual(self.files(), ["Papers/a.md", "Papers/new.md"])
        self.assertFalse(stops.exists())
        wait()

    def test_a_page_that_comes_while_a_forget_waits(self):
        self.write("Papers/a.md")
        transcript(self.projects, "-garden", SIDS[0], "see " + ADDRESS)
        self.rows(yes(self.home))
        self.collect()
        self.page(ADDRESS, WORD, "telltale-pantry.md")
        self.collect()
        self.w.stop_server()
        self.hold("pages.lock")
        out = json.loads(self.script("""
import json, sqlite3
from hayfind import common as C, server
kind = [c for c in vars(server).values() if isinstance(c, type) and "op_forget" in vars(c)][0]
def damaged(*a):
    raise sqlite3.OperationalError("database is locked")
server.FORGET_WAIT_S, one, real = 1, object.__new__(kind), C.resolve_doc
C.resolve_doc = damaged
out = [one._is_page("file:Papers/a.md")]
C.resolve_doc = real
kind._is_page = lambda self, ref: False                  # what it was when it asked
out.append(one.op_forget({"doc_id": sys.argv[1]}))
print(json.dumps(out))
""", "page:" + ADDRESS))
        self.assertIs(out[0], True)                      # can't tell: the page lock is taken as well
        self.assertEqual((out[1]["ok"], out[1]["error"]), (False, "busy"))
        self.assertIn("page:" + ADDRESS, self.w.docs())


class ScheduleOff(More):
    """`removal tidy`, on a tick of the job that does nothing else because the schedule is off."""

    def test_a_yes_that_was_cut_off_is_finished_and_nothing_else(self):
        self.write("Papers/a.md", "Private/b.md", "Marked/c.md", words=WORD)
        self.rows(yes(self.home), schedule={"policy": "off"})
        self.collect()
        self.write("Papers/new.md", "Marked/.hayfind-ignore")
        self.command(set={"locations": [yes(self.home), no(self.home / "Private")]})
        rc, _out, err = self.w.run(CLI, "pause", "2h")
        self.assertEqual(rc, 0, err)
        self.tidy()
        self.assertIn("Private/b.md", self.files())      # a pause holds
        self.assertEqual(self.w.run(CLI, "pause", "off")[0], 0)
        self.assertEqual(self.tidy(), "removal: 1 documents taken out\nremoval: clean-up done\n")
        self.assertEqual(self.found(WORD), ["file:Marked/c.md", "file:Papers/a.md"])
        self.assertEqual(self.tidy(), "")
        # the same rules once more, after others: a new yes
        self.command(set={"locations": [yes(self.home)]})
        self.collect()
        self.assertIn("Private/b.md", self.files())
        self.command(set={"locations": [yes(self.home), no(self.home / "Private")]})
        self.tidy()
        self.assertNotIn("Private/b.md", self.files())

    def test_a_change_by_hand_waits_for_a_collect(self):
        self.write("Papers/a.md", "Private/b.md")
        self.rows(yes(self.home), schedule={"policy": "off"})
        self.collect()
        self.command(set={"locations": [yes(self.home)]})                      # a yes to other rules
        self.rows(yes(self.home), no(self.home / "Private"), schedule={"policy": "off"})
        self.assertEqual(self.tidy(), "")
        self.assertEqual(self.files(), ["Papers/a.md", "Private/b.md"])

    def test_an_apps_entries_that_were_to_go(self):
        self.write("Papers/a.md", "Private/b.md")
        transcript(self.projects, "-garden", SIDS[0], WORD)
        self.rows(yes(self.home), schedule={"policy": "off"})
        self.collect()
        self.rows(yes(self.home), no(self.home / "Private"), schedule={"policy": "off"},
                  sources={"claude_transcripts": False})
        self.command(delete=["convo"])
        self.assertEqual(self.tidy(), "removal: 1 documents taken out\nremoval: clean-up done\n")
        self.assertEqual(self.w.docs(), ["file:Papers/a.md", "file:Private/b.md"])


class AnAppsYes(More):
    OFF, ON = {"sources": {"claude_transcripts": False}}, {"sources": {"claude_transcripts": True}}

    def world(self):
        self.write("Papers/a.md")
        transcript(self.projects, "-garden", SIDS[0], WORD)
        self.rows(yes(self.home), **self.ON)
        self.collect()

    def test_on_and_off_again_by_hand_ends_it_without_a_collect_between(self):
        self.world()
        self.command(set=self.OFF, delete=["convo"])                          # and there it was stopped
        off = self.w.profile_path.read_bytes()
        self.rows(yes(self.home), **self.ON)
        self.w.profile_path.write_bytes(off)
        self.assertEqual(self.command(apply=True)["applied"]["docs"], 0)
        self.collect()
        self.assertIn("convo:" + SIDS[0], self.w.docs())

    def test_another_change_by_a_command_carries_it_on_and_switching_on_ends_it(self):
        for on_between in (False, True):
            with self.subTest(on_between):
                self.world()
                self.command(set=self.OFF, delete=["convo"])
                if on_between:
                    self.command(set=self.ON)
                    self.command(set=self.OFF)
                self.command(set={"exclude": {"patterns": ["draft-*"]}})
                self.collect()
                self.assertEqual("convo:" + SIDS[0] in self.w.docs(), on_between)

    def test_no_yes_for_an_app_that_is_on(self):
        self.world()
        self.command(rc=1, delete=["convo"])
        self.collect()
        self.assertIn("convo:" + SIDS[0], self.w.docs())


class NothingIsLeft(More):
    def derived(self, n=1):
        """An index with the text a tool made of Private/b.md in the derived-text store."""
        self.write("Papers/a.md", "Private/b.md")
        self.rows(yes(self.home))
        self.collect()
        self.script("""
from hayfind import derived as D
con = D.open_store()
with con:
    D.see(con, sys.argv[1], "a" * 64, 1, 1)
    for i in range(int(sys.argv[3])):
        con.execute("INSERT OR REPLACE INTO derived_text(source_sha256, unit, anchor, producer_key, producer, text, "
                    "made_at) VALUES (?, ?, '', 'k', '{}', ?, '2026-10-02T10:00:00+00:00')",
                    ("a" * 64, "u%d" % i, (sys.argv[2] + " ") * 4000))
con.close()
""", str(self.home / "Private" / "b.md"), WORD, str(n))
        self.assertIn(("derived.db", WORD), self.holding(WORD))
        self.leave_out(yes(self.home), no(self.home / "Private"))

    def test_the_words_of_many_documents(self):
        """`optimize` leaves words in one segment below an empty level: from some hundred documents on."""
        for d in range(4):
            self.many("Private/%d" % d, 100, words=WORD)
        self.many("Papers", 5)
        self.rows(yes(self.home))
        self.collect()
        self.leave_out(yes(self.home), no(self.home / "Private"))
        self.assertEqual(self.collect().get("clean_up_due", 0), 0)
        self.assertEqual(self.left_in(WORD), [])
        self.assertEqual(self.sql("SELECT count(*) FROM fts"), self.sql("SELECT count(*) FROM chunks"))

    def test_derived_text_with_a_reader_in_the_way(self):
        self.derived()
        reader = sqlite3.connect(str(self.w.state / "derived.db"))
        try:
            reader.execute("BEGIN")
            reader.execute("SELECT count(*) FROM derived_text").fetchone()
            self.assertEqual(self.collect()["clean_up_due"], 1)
        finally:
            reader.close()
        self.assertEqual(self.collect().get("clean_up_due", 0), 0)
        self.assertEqual(self.left_in(WORD), [])

    def test_derived_text_without_room(self):
        self.derived(30)
        self.assertEqual(self.broken(NO_ROOM)["clean_up_due"], 1)
        self.assertEqual(self.collect().get("clean_up_due", 0), 0)
        self.assertEqual(self.left_in(WORD), [])

    def test_addresses_with_a_fetch_and_a_search_in_the_way(self):
        self.write("Papers/a.md")
        transcript(self.projects, "-garden", SIDS[0], " ".join("see %s/%d" % (ADDRESS, i) for i in range(900)))
        self.rows(yes(self.home))
        self.collect()
        self.script("import collections\nfrom hayfind import common as C, fetch\n"
                    "fetch.sync_queue(C.open_index(), collections.Counter())\n")
        self.leave_out(yes(self.home), no(self.projects / "-garden"))
        fetch, reader = self.hold("pages.lock"), self.w.db()
        try:
            reader.execute("BEGIN")
            reader.execute("SELECT count(*) FROM documents").fetchone()
            self.assertEqual(self.collect()["clean_up_due"], 1)
        finally:
            reader.close()
            fetch()
        self.assertEqual(self.collect().get("clean_up_due", 0), 0)
        self.assertEqual(self.left_in(ADDRESS), [])

    def test_a_clean_up_that_has_to_stop_is_done_by_the_next_run(self):
        self.many("Private", 100, words=WORD)
        self.many("Papers", 100)                         # SQLite asks between its steps: there have to be some
        self.rows(yes(self.home))
        self.collect()
        self.leave_out(yes(self.home), no(self.home / "Private"))
        for where in ("rebuild", "VACUUM"):
            with self.subTest(where):
                res = self.broken("""
real, whole = C.must_stop, removal._whole
def stopped(db, sql):
    if %r not in sql:
        return whole(db, sql)
    C.must_stop = lambda now=False: "way"
    try:
        return whole(db, sql)
    finally:
        C.must_stop = real
removal._whole = stopped
""" % where)
                self.assertEqual(res["clean_up_due"], 1)
                self.assertEqual(self.sql("PRAGMA integrity_check"), [("ok",)])
                self.assertEqual(self.sql("SELECT count(*) FROM meta WHERE key='nothing_left_out'"), [(0,)])
                self.assertEqual(self.found(WORD), [])
        self.assertEqual(self.collect().get("clean_up_due", 0), 0)
        self.assertEqual(self.left_in(WORD), [])

    def test_a_clean_up_that_waits_is_told(self):
        self.write("Papers/a.md", "Private/b.md", words=WORD)
        self.rows(yes(self.home))
        self.collect()
        self.leave_out(yes(self.home), no(self.home / "Private"))
        self.broken(NO_ROOM)
        row = self.sql("SELECT stats FROM runs WHERE kind LIKE 'collect%' ORDER BY rowid DESC LIMIT 1")[0][0]
        self.assertEqual(json.loads(row)["clean_up_due"], 1)
        self.assertIn("clean-up: due.", self.status())
        self.collect()
        self.assertNotIn("clean-up:", self.status())

    def test_a_forgotten_page_leaves_no_address_in_the_log(self):
        self.write("Papers/a.md")
        transcript(self.projects, "-garden", SIDS[0], "see " + ADDRESS)
        self.rows(yes(self.home))
        self.collect()
        self.page(ADDRESS, WORD, "telltale-pantry.md")
        self.collect()
        for ref in ("page:" + ADDRESS, "convo:" + SIDS[0]):
            self.assertEqual(self.w.run(CLI, "forget", ref)[0], 0)
        self.collect()
        self.assertEqual([f for f in self.holding(ADDRESS, WORD) if f[0].startswith("logs/")], [])
        self.assertEqual(self.left_in(WORD), [])         # the address itself stays in `forgotten`, or it would be back

    def test_the_files_a_conversation_touched_go_with_it(self):
        for sid, project in zip(SIDS, ("-garden", "-bakery")):
            transcript(self.projects, project, sid, "tulips")
        self.rows(yes(self.home))
        self.collect()
        for sid in SIDS[:2]:
            self.sql("INSERT INTO session_files(session_id, path, op, first_ts, n) VALUES (?, '/Users/example/x.md', "
                     "'read', '2026-10-02T10:00:00+00:00', 1)", sid)
        self.leave_out(yes(self.home), no(self.projects / "-garden"))
        self.assertEqual(self.sql("SELECT session_id FROM session_files"), [(SIDS[1],)])

    def test_a_page_that_came_back_keeps_its_lines(self):
        self.write("Papers/a.md")
        transcript(self.projects, "-garden", SIDS[0], "see " + ADDRESS)
        self.rows(yes(self.home))
        self.collect()
        self.page(ADDRESS, WORD, "telltale-pantry.md")
        self.collect()
        self.leave_out(yes(self.home), no(self.projects / "-garden"))
        self.assertEqual(self.w.docs(), ["file:Papers/a.md"])
        self.page(ADDRESS, WORD, "telltale-pantry.md")    # linked to and fetched again, before a run
        transcript(self.projects, "-bakery", SIDS[1], "see " + ADDRESS)
        self.collect()
        self.assertIn(ADDRESS, (self.w.state / "pages" / "manifest.jsonl").read_text())
        self.assertTrue((self.w.state / "pages" / "snap" / "telltale-pantry.md").exists())


class OnceADay(More):
    """What is only gone from the disk: the index is written anew for it once in 24 hours."""

    def world(self, n=12):
        self.write("Papers/a.md")
        self.many("Desk", n, words=WORD)
        self.many("Private", 3, words=WORD)
        self.rows(yes(self.home))
        self.collect()
        self.gone = 0

    def run_it(self, more=""):
        """A collect, and whether it wrote the index anew. What is only gone from the disk is never told."""
        log = self.w.base / "anew"
        log.write_text("", encoding="utf-8")
        res = self.broken("""
def anew(db, sql, whole=removal._whole):
    name = db.execute("PRAGMA database_list").fetchone()[2]
    if sql == "VACUUM" and os.path.basename(name) == "index.db":
        open(%r, "a").write("x")
    return whole(db, sql)
removal._whole = anew
%s""" % (str(log), more))
        return res, len(log.read_text())

    def delete(self):
        os.unlink(str(self.home / "Desk" / ("n%02d.md" % self.gone)))
        self.gone += 1

    def cleaned(self, hours):
        """The index was last written anew so many hours ago."""
        at = time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime(time.time() - hours * 3600))
        self.sql("INSERT OR REPLACE INTO meta(key, value) VALUES ('clean_done', ?)", at)

    def derived(self):
        """The text a tool made of the file that is deleted first."""
        self.script("""
from hayfind import derived as D
con = D.open_store()
with con:
    D.see(con, sys.argv[1], "a" * 64, 1, 1)
    con.execute("INSERT INTO derived_text(source_sha256, unit, anchor, producer_key, producer, text, made_at) "
                "VALUES (?, 'u', '', 'k', '{}', ?, '2026-10-02T10:00:00+00:00')", ("a" * 64, sys.argv[2]))
con.close()
""", str(self.home / "Desk" / "n00.md"), WORD)

    def marks(self):
        return dict(self.sql("SELECT key, value FROM meta WHERE key IN ('clean_due', 'clean_later')"))

    def noted(self):
        return self.sql("SELECT count(*) FROM meta WHERE key='nothing_left_out'") == [(1,)]

    def quiet(self, res):
        self.assertNotIn("clean_up_due", {k for k, v in res.items() if v})
        self.assertTrue(self.noted())
        self.assertNotIn("clean-up:", self.status())

    def test_ten_runs_with_a_deleted_file_each_write_the_index_once(self):
        self.world()
        n = []
        for _i in range(10):
            self.delete()
            res, anew = self.run_it()
            n.append(anew)
            self.assertEqual(res["docs_deleted"], 1)
            self.quiet(res)
        self.assertEqual(n, [1] + [0] * 9)
        self.assertEqual(self.marks(), {"clean_later": "full"})
        self.leave_out(yes(self.home), no(self.home / "Private"), no(self.home / "Desk"))
        res, anew = self.run_it()                        # what the person leaves out: with the next run, and all of it
        self.quiet(res)
        self.assertEqual((anew, self.marks(), self.left_in(WORD)), (1, {}, []))
        self.write("Papers/b.md")
        self.collect()
        os.unlink(str(self.home / "Papers" / "b.md"))
        self.assertEqual(self.run_it()[1], 0)            # the 24 hours started again
        self.cleaned(24)
        self.assertEqual(self.run_it()[1], 1)            # and nothing has to be deleted in that run
        self.assertEqual((self.run_it()[1], self.marks()), (0, {}))

    def test_a_folder_left_out_in_between_goes_with_the_next_run(self):
        self.world()
        self.cleaned(1)
        self.delete()
        self.assertEqual(self.run_it()[1], 0)
        self.assertIn(("index.db", WORD), self.left_in(WORD))
        shutil.rmtree(str(self.home / "Private"))        # left out, and gone from the disk as well
        self.command(set={"locations": [yes(self.home), no(self.home / "Private"), no(self.home / "Desk")]})
        res, anew = self.run_it()
        self.quiet(res)
        self.assertEqual((anew, self.left_in(WORD)), (1, []))

    def test_a_time_that_cant_be_right_doesnt_put_it_off(self):
        self.world()
        for hours, anew in ((23, 0), (24, 1), (-1, 1), (-24 * 400, 1)):
            with self.subTest(hours):
                self.cleaned(hours)
                self.delete()
                self.assertEqual(self.run_it()[1], anew)
        for text in ("", "yesterday", "2026-13-45T99:00:00", None):
            with self.subTest(text):
                self.sql("DELETE FROM meta WHERE key='clean_done'")
                if text is not None:
                    self.sql("INSERT INTO meta(key, value) VALUES ('clean_done', ?)", text)
                self.delete()
                self.assertEqual(self.run_it()[1], 1)
                self.delete()
                self.assertEqual(self.run_it()[1], 0)    # a good time is there now

    def test_with_the_schedule_off(self):
        self.world()
        self.cleaned(1)
        self.delete()
        self.collect()
        self.assertEqual((self.tidy(), self.marks()), ("", {"clean_later": "full"}))
        self.cleaned(25)
        self.assertEqual((self.tidy(), self.marks()), ("removal: clean-up done\n", {}))
        self.assertEqual(self.tidy(), "")

    def test_what_an_earlier_version_marked_is_done_at_once(self):
        self.world()
        for sql in ("INSERT INTO meta(key, value) VALUES ('clean_due', 'full')",
                    "INSERT INTO to_clean(what, value) VALUES ('path', '/Users/example/x.md')"):
            with self.subTest(sql):
                self.cleaned(1)
                self.sql(sql)
                self.assertEqual((self.run_it()[1], self.marks()), (1, {}))
                self.assertEqual(self.sql("SELECT count(*) FROM to_clean"), [(0,)])

    def test_with_a_search_open_it_is_written_once_and_not_told(self):
        self.world()
        self.delete()
        reader = self.w.db()
        try:
            reader.execute("BEGIN")
            reader.execute("SELECT count(*) FROM documents").fetchone()
            n = []
            for _i in range(3):
                res, anew = self.run_it()
                n.append(anew)
                self.assertNotIn("clean_up_due", {k for k, v in res.items() if v})
                self.assertTrue(self.noted())
            self.assertEqual((n, self.marks()), ([1, 0, 0], {"clean_later": "checkpoint"}))
        finally:
            reader.close()
        self.assertEqual((self.run_it()[1], self.marks()), (0, {}))

    def test_a_file_deleted_while_the_persons_clean_up_waits_for_a_search(self):
        self.world()
        self.derived()
        self.leave_out(yes(self.home), no(self.home / "Private"))
        reader = self.w.db()
        try:
            reader.execute("BEGIN")
            reader.execute("SELECT count(*) FROM documents").fetchone()
            self.assertEqual(self.run_it()[0]["clean_up_due"], 1)
            self.delete()
            res, anew = self.run_it()
            self.assertEqual((res["clean_up_due"], anew), (1, 0))
            self.assertEqual(self.marks(), {"clean_due": "checkpoint", "clean_later": "full"})
        finally:
            reader.close()
        res, anew = self.run_it()
        self.quiet(res)
        self.assertEqual((anew, self.marks()), (0, {"clean_later": "full"}))      # its text waits for its own turn

    def test_a_deleted_files_derived_text(self):
        self.world()
        self.cleaned(1)
        self.derived()
        self.delete()
        res, anew = self.run_it()
        self.quiet(res)
        self.assertEqual(anew, 0)
        self.assertNotEqual(self.sql("SELECT count(*) FROM to_clean"), [(0,)])
        self.cleaned(25)
        reader = sqlite3.connect(str(self.w.state / "derived.db"))
        try:
            reader.execute("BEGIN")
            reader.execute("SELECT count(*) FROM derived_text").fetchone()
            for anew in (1, 0):                          # the other file waits for the next turn, untold
                res, n = self.run_it()
                self.quiet(res)
                self.assertEqual(n, anew)
        finally:
            reader.close()
        self.cleaned(25)
        self.assertEqual((self.run_it()[1], self.marks()), (1, {}))
        self.assertNotIn(("derived.db", WORD), self.left_in(WORD))
        self.assertEqual(self.sql("SELECT count(*) FROM to_clean"), [(0,)])

    def test_an_older_profile(self):
        self.write("Docs/a.md", "Docs/b.md", "Docs/c/d.md", "Docs/e/f.md", "Other/g.md")
        old = {"roots": [str(self.home / "Docs"), str(self.home / "Other")]}
        self.w.profile(old)
        self.collect()
        self.cleaned(1)
        os.unlink(str(self.home / "Docs" / "a.md"))
        (self.home / "Docs" / "b.md").rename(self.home / "Docs" / "b2.md")
        self.assertEqual((self.run_it()[1], self.marks()), (0, {"clean_later": "full"}))
        out = dict(old, exclude={"dir_names": ["c"]})
        for name, new in (("a skipped name", out),
                          ("a place", dict(old, exclude={"dir_names": ["c"], "paths": [str(self.home / "Docs/e")]})),
                          ("a folder less", dict(old, roots=old["roots"][:1]))):
            with self.subTest(name):
                self.cleaned(1)
                self.w.profile(new)
                self.assertEqual((self.run_it()[1], self.marks()), (1, {}))

    def test_a_plug_ins_document(self):
        out = no(self.home / "Private")
        for name, profile in (("locations", {"contract_version": 2, "locations": [yes(self.home), out],
                                             "id_roots": [str(self.home)]}),
                              ("roots", {"roots": [str(self.home / "Papers")],
                                         "exclude": {"paths": [str(self.home / "Private")]}})):
            with self.subTest(name):
                self.w.profile(profile)
                got = self.script("""
from hayfind import common as C, removal
rules = C.rules()
print([removal.only_gone(rules, "ledger", p) for p in sys.argv[1:] + [None]])
""", *([str(self.home / p) for p in ("Papers/gone.x", "Private/gone.x", ".ssh/gone.x")] + ["https://example.com/a"]))
                self.assertEqual(got, "[True, False, False, True, True]\n")

    def test_an_edited_file_marks_nothing(self):
        self.world()
        self.cleaned(1)
        (self.home / "Desk" / "n00.md").write_text("Another text about bread.\n", encoding="utf-8")
        res, anew = self.run_it()
        self.assertEqual((res["docs_changed"], anew, self.marks()), (1, 0, {}))


class TheNote(More):
    """That nothing which is left out is in the index: only for the rules a whole run went by."""

    def test_a_run_over_one_folder_doesnt_carry_it_to_other_rules(self):
        self.write("Papers/a.md", "Private/secret.md")
        both = [yes(self.home / "Papers"), yes(self.home / "Private")]
        for name, new in (("a row less", {"set": {"locations": both[:1]}}),
                          ("a pattern", {"set": {"exclude": {"patterns": ["secret*"]}}}),
                          ("by hand", {"set": {"locations": both[:1]}, "yes": False})):
            with self.subTest(name):
                self.rows(*both)
                self.collect()
                self.assertEqual(self.sql("SELECT count(*) FROM meta WHERE key='nothing_left_out'"), [(1,)])
                self.command(**new)                      # written, and there it was stopped
                self.collect("--folder", str(self.home / "Papers"))
                self.assertIn("Private/secret.md", self.files())
                self.assertIs(self.command(waiting=True)["waiting"], True)

    def test_it_doesnt_count_after_a_run_that_left_none(self):
        self.write("Papers/a.md")
        self.rows(yes(self.home))
        self.collect()
        note = self.sql("SELECT value FROM meta WHERE key='nothing_left_out'")[0][0]
        self.broken("removal.settle = lambda db, run: None")
        self.sql("INSERT OR REPLACE INTO meta(key, value) VALUES ('nothing_left_out', ?)", note)
        self.collect("--folder", str(self.home / "Papers"))
        self.assertEqual(self.sql("SELECT count(*) FROM meta WHERE key='nothing_left_out'"), [(0,)])

    def test_status_says_a_chat_is_still_to_go(self):
        self.write("Papers/a.md")
        transcript(self.projects, "-garden", SIDS[0], WORD)
        self.rows(yes(self.home))
        self.collect()
        self.assertIn("to be removed: nothing\n", self.status())
        self.command(set={"locations": [yes(self.home), no(self.projects / "-garden")]})
        self.assertIn("to be removed: files you've left out, at the next run of the index job\n", self.status())
