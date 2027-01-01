"""_removal_checks.py: what the person takes out of hayfind leaves every search at once and every file of the state
folder with the next run (hayfind.removal), whole programs end to end. test_s_removal.py runs these on the system's
Python, test_v_removal.py on the venv's.

- A command writes the settings and takes things out: no search finds them once it returns, whatever is running. One that
  was stopped right after its write, or couldn't get a lock, is finished by one collect.
- As many go as the rules in force leave out once the person said yes. Without a yes, for a marker file, and for files
  that are gone, the cap of a run holds.
- What stays: a conversation whose transcript is gone, an app that is only switched off, and what the disk can't tell.
- After the next collect the words and addresses are in no file of the state folder, byte for byte.

Invented folders under a temp HOME; every program is a child process on this interpreter. stdlib only.
"""
from __future__ import annotations

import fcntl
import json
import os
import shutil
import signal
import sqlite3
import subprocess
import tempfile
import time
import unicodedata
import unittest
import zipfile

from _harness import SRC, require_temp_home     # noqa: E402

require_temp_home("_removal_checks")

from _collection_controls import CLI, PY, RUN, TEXT, World, transcript        # noqa: E402

DATA = "/System/Volumes/Data"
WORD, ADDRESS = "quokkalantern", "https://example.com/telltale-pantry"
SIDS = ["%d1111111-bbbb-4c2d-9e3f-000000000001" % i for i in range(1, 6)]
OLD_WHEEL = os.environ.get("HAYFIND_TEST_OLD_WHEEL")

# What a command that changes the folders or the apps does: it writes the profile with the person's yes, then has what
# it leaves out taken away. It loaded the profile of before, as a command has.
DRIVER = r'''
import json, os, sys
sys.path.insert(0, %r)
from hayfind import removal
from hayfind import profile_store as PS
req, out = json.loads(sys.argv[1]), {}
if "count" in req:
    prof = PS.config.loads(json.dumps(dict(PS.read().data, **req["count"])))
    c = removal.count(prof, req.get("apps", ()))
    out["count"] = dict(c._asdict()) if c else None
if "set" in req:
    def change(d):
        d.update(req["set"])
        return {k: v for k, v in d.items() if v is not None}
    if req.get("yes", True):
        PS.mutate(change, "test", seen=PS.read(), yes=True)
    else:
        PS.mutate(change, "test")
for s in req.get("delete", ()):
    removal.app_delete(s)
for s in req.get("keep", ()):
    removal.app_keep(s)
if req.get("apply"):
    said = []
    out["applied"] = dict(removal.apply_now(req.get("wait"), said.append)._asdict())
    out["said"] = said
if req.get("waiting"):
    out["waiting"] = PS.waiting()
print(json.dumps(out))
''' % str(SRC)


def yes(p):
    return {"path": str(p), "index": True}


def no(p):
    return {"path": str(p), "index": False}


class Base(unittest.TestCase):
    maxDiff = None

    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="hf-rm-", dir="/private/tmp"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.w = World(self.tmp)
        self.home = self.w.home
        self.addCleanup(self.w.stop_server)
        self.driver = self.w.base / "driver.py"
        self.driver.write_text(DRIVER, encoding="utf-8")
        self.projects = self.home / ".claude" / "projects"

    # -------------------------------------------------------------- the world

    def write(self, *rels, **kw):
        for rel in rels:
            p = self.home / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(TEXT + kw.get("words", "") + "\n" + rel + "\n", encoding="utf-8")

    def many(self, folder, n, **kw):
        self.write(*["%s/n%02d.md" % (folder, i) for i in range(n)], **kw)

    def rows(self, *rows, **more):
        self.w.profile(dict({"contract_version": 2, "locations": list(rows), "id_roots": [str(self.home)]}, **more))

    def command(self, rc=0, **req):
        got, out, err = self.w.run(str(self.driver), json.dumps(req))
        self.assertEqual(got, rc, err[-3000:])
        return json.loads(out) if out.strip() else None

    def leave_out(self, *rows, **req):
        """`hayfind exclude … --apply`, or the like: these are the rows from now on."""
        out = self.command(set={"locations": list(rows)}, apply=True, **req)
        self.assertTrue(out["applied"]["done"], out)
        return out["applied"]

    def collect(self, *args, rc=0, **env):
        got, res, err = self.w.collect(*args, **env)
        self.assertEqual(got, rc, (res, err[-2000:]))
        return res

    def files(self):
        return [d[len("file:"):] for d in self.w.docs() if d.startswith("file:")]

    def found(self, words, kind="--exact"):
        rc, out, err = self.w.run(CLI, "search", words, kind, "--json", "--no-log")
        self.assertIn(rc, (0, 1), err[-2000:])
        return sorted(r["doc_id"] for r in json.loads(out)["results"])

    def sql(self, sql, *args):
        db = self.w.db()
        try:
            with db:
                return db.execute(sql, args).fetchall()
        finally:
            db.close()

    def holding(self, *words):
        """The files of the state folder in which one of these stands, byte for byte."""
        self.w.stop_server()
        out = []
        for top, _dirs, names in os.walk(str(self.w.state)):
            for n in names:
                p = os.path.join(top, n)
                if os.path.isfile(p) and not os.path.islink(p):
                    with open(p, "rb") as f:
                        blob = f.read()
                    out += [(os.path.relpath(p, str(self.w.state)), x) for x in words if x.encode() in blob]
        return sorted(set(out))

    def page(self, url, words, name):
        """What a fetch leaves of a page: its snapshot, its line in the manifest and its row."""
        pages = self.w.state / "pages"
        (pages / "snap").mkdir(parents=True, exist_ok=True)
        (pages / "snap" / name).write_text("---\nurl: %s\ntitle: t\n---\n%s %s\n" % (url, TEXT, words), encoding="utf-8")
        with open(str(pages / "manifest.jsonl"), "a", encoding="utf-8") as f:
            f.write(json.dumps({"url_norm": url, "url": url, "status": "ok", "snapshot": name}) + "\n")
        self.sql("INSERT INTO pages(url_norm, url, status, snapshot, fetched_at, attempts) VALUES (?, ?, 'ok', ?, "
                 "'2026-10-02T10:00:00+00:00', 1) ON CONFLICT(url_norm) DO UPDATE SET status='ok', "
                 "snapshot=excluded.snapshot, fetched_at=excluded.fetched_at, next_try=NULL", url, url, name)

    def locked(self):
        try:
            fd = os.open(str(self.w.state / "run" / "collect.lock"), os.O_RDONLY)
        except OSError:
            return False
        try:
            fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
            return False
        except OSError:
            return True
        finally:
            os.close(fd)

    def until(self, what, seconds=60):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if what():
                return
            time.sleep(0.01)
        self.fail("it didn't come to that in %d s" % seconds)

    def start(self, *argv):
        p = subprocess.Popen([PY, "-I", "-B"] + [str(a) for a in argv], env=self.w.env(), stdin=subprocess.DEVNULL,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True,
                             cwd=str(self.w.base))

        def end():
            if p.poll() is None:
                p.send_signal(signal.SIGCONT)
                p.kill()
            p.communicate()
        self.addCleanup(end)
        return p


class AtOnce(Base):
    """No collect runs in these: what a command does by itself."""

    def test_no_search_finds_it_once_the_command_returns(self):
        self.write("Papers/a.md", "Private/b.md", words=WORD)
        transcript(self.projects, "-garden", SIDS[0], WORD + " in the garden")
        transcript(self.projects, "-bakery", SIDS[1], WORD + " in the bakery")
        self.rows(yes(self.home))
        self.collect()
        self.assertEqual(self.found(WORD), ["convo:" + SIDS[0], "convo:" + SIDS[1], "file:Papers/a.md",
                                            "file:Private/b.md"])
        got = self.leave_out(yes(self.home), no(self.home / "Private"), no(self.projects / "-garden"))
        self.assertEqual((got["docs"], got["held"], got["unsure"]), (2, {}, 0))
        want = ["convo:" + SIDS[1], "file:Papers/a.md"]
        self.assertEqual(self.found(WORD), want)
        self.assertEqual(self.sql("SELECT count(*) FROM session_files WHERE session_id=?", SIDS[0]), [(0,)])
        self.assertEqual(self.w.docs(), want)
        self.assertEqual(self.sql("SELECT count(*) FROM chunks WHERE doc_id NOT IN (SELECT doc_id FROM documents)"),
                         [(0,)])

    def test_left_out_in_every_spelling(self):
        cafe = unicodedata.normalize("NFC", "Caf\u00e9")
        self.write("Papers/Tax/a.md", cafe + "/b.md", "Real/c.md", "Plain/d.md", "Stays/e.md")
        os.symlink(str(self.home / "Real"), str(self.home / "shortcut"))
        self.rows(yes(self.home))
        self.collect()
        self.assertEqual(len(self.files()), 5)
        self.leave_out(yes(self.home), no(self.home / "pAPERS" / "tAX"), no(self.home / "shortcut"),
                       no(self.home / unicodedata.normalize("NFD", cafe)), no(DATA + str(self.home / "Plain")))
        self.assertEqual(self.files(), ["Stays/e.md"])

    def test_a_link_into_the_folder_that_is_left_out_goes_with_it(self):
        self.write("Private/diary.md", "Documents/own.md")
        os.symlink(str(self.home / "Private" / "diary.md"), str(self.home / "Documents" / "current.md"))
        self.rows(yes(self.home))
        self.collect()
        self.assertIn("Documents/current.md", self.files())
        self.leave_out(yes(self.home), no(self.home / "Private"))
        self.assertEqual(self.files(), ["Documents/own.md"])

    def test_a_link_that_leads_elsewhere_now_goes_by_what_was_read_through_it(self):
        self.write("Private/diary.md", "Documents/own.md")
        link = self.home / "Documents" / "current.md"
        os.symlink(str(self.home / "Private" / "diary.md"), str(link))
        self.rows(yes(self.home))
        self.collect()
        self.assertIn("Documents/current.md", self.files())
        link.unlink()
        os.symlink(str(self.home / "Documents" / "own.md"), str(link))
        self.leave_out(yes(self.home), no(self.home / "Private"))
        self.assertNotIn("Documents/current.md", self.files())       # its text is the diary's until it's read again

    def test_a_folder_that_isnt_there_keeps_its_documents(self):
        self.write("Papers/a.md", "Disk/b.md")
        self.rows(yes(self.home / "Papers"), yes(self.home / "Disk"))
        self.collect()
        os.rename(str(self.home / "Disk"), str(self.home / "elsewhere"))
        self.leave_out(yes(self.home / "Disk"))
        self.assertEqual(self.files(), ["Disk/b.md"])

    def test_a_file_where_its_folder_was_keeps_its_documents_in_every_spelling(self):
        self.write("Papers/a.md", "Real/b.md")
        self.rows(yes(self.home / "Papers"), yes(self.home / "Real"))
        self.collect()
        os.rename(str(self.home / "Real"), str(self.home / "elsewhere"))
        self.write("Real")
        for spelled in (str(self.home / "Real"), DATA + str(self.home / "Real"), str(self.home / "rEAL")):
            with self.subTest(spelled):
                self.leave_out(yes(self.home / "Papers"), yes(spelled))
                self.assertEqual(len(self.files()), 2)

    def test_a_folder_that_cant_be_entered_keeps_its_documents(self):
        self.write("Papers/a.md", "Closed/in/b.md")
        self.rows(yes(self.home))
        self.collect()
        closed = self.home / "Closed"
        os.chmod(str(closed), 0)
        try:
            got = self.leave_out(yes(self.home), no(self.home / "Papers"))
        finally:
            os.chmod(str(closed), 0o700)
        self.assertEqual((self.files(), got["unsure"]), (["Closed/in/b.md"], 1))

    def test_the_count_before_is_what_goes(self):
        self.write("Papers/a.md", "Private/b.md", "Private/c.md", "Marked/d.md")
        for sid, project in zip(SIDS, ("-garden", "-garden", "-bakery")):
            transcript(self.projects, project, sid, "see " + ADDRESS + "/" + sid[0])
        self.rows(yes(self.home))
        self.collect()
        self.page(ADDRESS + "/1", "one", "one.md")
        self.collect()
        os.unlink(str(self.projects / "-garden" / (SIDS[1] + ".jsonl")))
        os.unlink(str(self.home / "Private" / "c.md"))
        self.write("Marked/.hayfind-ignore")
        rows = [yes(self.home), no(self.home / "Private"), no(self.projects / "-garden")]
        got = self.command(count={"locations": rows})["count"]
        before = len(self.w.docs())
        self.assertEqual(got["docs"], {"convo": 1, "file": 3})
        self.assertEqual((got["only_here"], got["kept_chats"], got["pages"], got["held"], got["unsure"]), (1, 1, 1, 1, 0))
        self.assertEqual(len(self.w.docs()), before)                  # it only counts
        did = self.leave_out(*rows)
        self.assertEqual((did["docs"], did["pages"], did["only_here"]), (4, 1, 1))
        self.assertEqual(self.w.docs(), ["convo:" + SIDS[1], "convo:" + SIDS[2], "file:Papers/a.md"])


class WhileSomethingRuns(Base):
    def test_a_collect_that_stands_still_with_the_lock(self):
        self.many("Papers", 5, words=WORD)
        self.rows(yes(self.home))
        self.collect()
        self.many("Private", 700, words=WORD)
        run = self.start(RUN, "collect", "--json")
        self.until(lambda: self.sql("SELECT count(*) FROM documents WHERE doc_id LIKE 'file:Private/%'")[0][0] > 0)
        run.send_signal(signal.SIGSTOP)
        self.assertTrue(self.locked(), "the collect was over before it could be held")
        command = self.start(self.driver, json.dumps({"set": {"locations": [yes(self.home), no(self.home / "Private")]},
                                                      "apply": True}))
        time.sleep(1.5)
        self.assertIsNone(command.poll(), "the command returned while a collect held the lock")
        run.send_signal(signal.SIGCONT)
        out, err = command.communicate(timeout=120)
        self.assertEqual(command.returncode, 0, err[-2000:])
        out = json.loads(out)
        self.assertEqual((out["said"], out["applied"]["done"]), (["busy"], True))
        self.assertEqual(self.found(WORD), ["file:Papers/n%02d.md" % i for i in range(5)])
        _o, err = run.communicate(timeout=120)
        self.assertEqual(run.returncode, 0, err[-2000:])
        self.assertEqual(len(self.files()), 5)                        # and what it had in hand isn't stored after
        res = self.collect()
        self.assertEqual((len(self.files()), res.get("docs_kept_left_out", 0)), (5, 0))

    def test_a_program_that_waited_with_the_old_settings_does_nothing(self):
        self.write("Papers/a.md", "Private/b.md")
        self.rows(yes(self.home))
        late = self.w.base / "late.py"
        late.write_text("import json, os, sys\nsys.path.insert(0, %r)\nfrom hayfind import collect\n"
                        "p = os.environ['HAYFIND_PROFILE']\nd = json.load(open(p))\n"
                        "d['locations'].append({'path': %r, 'index': False})\njson.dump(d, open(p, 'w'))\n"
                        "sys.exit(collect.main(['--json']))\n" % (str(SRC), str(self.home / "Private")), encoding="utf-8")
        rc, out, err = self.w.run(str(late))
        self.assertEqual((rc, out), (0, ""))
        self.assertIn("your settings were just changed", err)
        self.assertFalse((self.w.state / "index.db").exists() and self.w.docs())
        self.collect()
        self.assertEqual(self.files(), ["Papers/a.md"])

    def test_a_re_read_makes_way(self):
        self.write("Papers/a.md", "Private/b.md")
        self.rows(yes(self.home))
        self.collect()
        held = self.w.base / "held.py"
        held.write_text("import sys, time\nsys.path.insert(0, %r)\nfrom hayfind import common as C, derived as D\n"
                        "with D._Staging():\n    print('in', flush=True)\n    end = time.monotonic() + 60\n"
                        "    while not C.deadline_passed(None) and time.monotonic() < end:\n        time.sleep(0.05)\n"
                        "print(C.must_stop() is None and time.monotonic() < end, flush=True)\n" % str(SRC),
                        encoding="utf-8")
        re_read = self.start(held)
        self.assertEqual(re_read.stdout.readline(), "in\n")
        t = time.monotonic()
        self.leave_out(yes(self.home), no(self.home / "Private"))
        self.assertLess(time.monotonic() - t, 30)
        self.assertEqual(self.files(), ["Papers/a.md"])
        self.assertEqual(re_read.communicate(timeout=60)[0], "True\n")

    def test_a_run_from_before_cant_be_asked_and_one_collect_does_it_later(self):
        self.many("Private", 30)
        self.write("Papers/a.md")
        self.rows(yes(self.home))
        self.collect()
        with open(str(self.w.state / "run" / "collect.lock"), "r+") as f:
            f.truncate(0)                                             # 0.1.6 writes nothing into it
            fcntl.flock(f, fcntl.LOCK_EX)
            out = self.command(set={"locations": [yes(self.home), no(self.home / "Private")]}, apply=True, wait=0.4)
        self.assertEqual((out["said"], out["applied"]["done"]), (["old"], False))
        self.assertEqual(len(self.files()), 31)
        res = self.collect()
        self.assertEqual((self.files(), res["docs_removed"]), (["Papers/a.md"], 30))


class ByTheRules(Base):
    def test_stopped_right_after_the_write_one_collect_finishes_it(self):
        self.many("Private", 30)
        self.write("Papers/a.md")
        self.rows(yes(self.home))
        self.collect()
        self.command(set={"locations": [yes(self.home), no(self.home / "Private")]})
        self.assertEqual(len(self.files()), 31)
        self.collect()
        self.assertEqual(self.files(), ["Papers/a.md"])

    def test_and_for_the_last_folder_there_is(self):
        self.many("Private", 30)
        self.rows(yes(self.home / "Private"))
        self.collect()
        self.command(set={"locations": []})
        self.collect()
        self.assertEqual(self.files(), [])

    def test_what_came_in_after_the_plan_goes_too_and_another_mass_delete_is_still_refused(self):
        self.many("Private", 30)
        self.many("Work", 40)
        self.rows(yes(self.home))
        self.collect()
        self.write("Private/later.md")
        self.collect()
        self.command(set={"locations": [yes(self.home), no(self.home / "Private")]})
        for i in range(40):
            os.unlink(str(self.home / "Work" / ("n%02d.md" % i)))
        res = self.collect()
        self.assertEqual(self.files(), ["Work/n%02d.md" % i for i in range(40)])
        self.assertEqual((res["docs_removed"], res["deletes_refused_cap"]), (31, 40))

    def test_without_a_yes_the_cap_holds_and_a_few_go(self):
        for n, left in ((30, 31), (5, 1)):
            with self.subTest(n=n):
                shutil.rmtree(str(self.home / "Private"), ignore_errors=True)
                self.many("Private", n)
                self.write("Papers/a.md")
                self.rows(yes(self.home))
                self.collect("--allow-deletes")
                self.rows(yes(self.home), no(self.home / "Private"))   # by hand
                res = self.collect()
                self.assertEqual((len(self.files()), res.get("docs_kept_left_out", 0)), (left, 30 if n == 30 else 0))
                self.assertEqual("removal-cap-file" in self.w.alerts(), True)
                self.collect("--allow-deletes")
                self.assertEqual(self.files(), ["Papers/a.md"])

    def test_a_marker_file_stays_under_the_cap_even_with_a_yes(self):
        self.many("Marked", 30)
        self.many("Private", 30)
        self.rows(yes(self.home))
        self.collect()
        self.write("Marked/.hayfind-ignore")
        got = self.leave_out(yes(self.home), no(self.home / "Private"))
        self.assertEqual((got["docs"], got["held"]), (30, {"file": 30}))
        self.collect()
        self.assertEqual(self.files(), ["Marked/n%02d.md" % i for i in range(30)])

    def test_a_skipped_name_in_a_folder_with_a_marker_file(self):
        """A pattern leaves them out as well, and that is the person's own word: the cap doesn't hold them."""
        self.many("Marked/Old", 30)
        self.write("Papers/a.md", "Marked/b.md")
        self.rows(yes(self.home))
        self.collect()
        self.write("Marked/.hayfind-ignore")
        self.leave_out(dict(yes(self.home), skip=["old"]))
        self.collect()
        self.assertEqual(self.files(), ["Papers/a.md"])

    def test_what_hayfind_never_reads_goes_with_the_first_collect(self):
        self.many("Plain", 31)
        self.write("Papers/a.md")
        self.rows(yes(self.home))
        self.collect()
        refused = self.home / ".ssh"                                  # as an earlier version had indexed it
        os.rename(str(self.home / "Plain"), str(refused))
        for (d,) in self.sql("SELECT doc_id FROM documents WHERE doc_id LIKE 'file:Plain/%'"):
            new = d.replace("Plain/", ".ssh/")
            db = self.w.db()
            with db:
                db.execute("PRAGMA foreign_keys=OFF")
                db.execute("UPDATE documents SET doc_id=?, path=? WHERE doc_id=?", (new, new[5:], d))
                db.execute("UPDATE chunks SET doc_id=? WHERE doc_id=?", (new, d))
            db.close()
        res = self.collect()
        self.assertEqual((self.files(), res["docs_refused"]), (["Papers/a.md"], 31))


class Apps(Base):
    def chats(self, state):
        return {"sources": {"claude_transcripts": state}}

    def test_off_removes_nothing_and_a_folder_left_out_meanwhile_does(self):
        transcript(self.projects, "-garden", SIDS[0], WORD)
        transcript(self.projects, "-garden", SIDS[1], WORD)
        transcript(self.projects, "-bakery", SIDS[2], WORD)
        self.write("Papers/a.md", "Private/b.md")
        self.rows(yes(self.home))
        self.collect()
        os.unlink(str(self.projects / "-garden" / (SIDS[1] + ".jsonl")))      # expired
        self.collect()
        self.command(set=self.chats(False), apply=True)
        self.collect()
        chats = ["convo:" + s for s in SIDS[:3]]
        self.assertEqual([d for d in self.w.docs() if d.startswith("convo:")], chats)
        self.leave_out(yes(self.home), no(self.home / "Private"))
        self.collect()
        self.command(set=self.chats(True), keep=["convo"], apply=True)
        self.collect()
        self.assertEqual(self.w.docs(), chats + ["file:Papers/a.md"])
        self.leave_out(yes(self.home), no(self.projects / "-garden"))          # what is left out goes, the expired stays
        self.collect()
        self.assertEqual([d for d in self.w.docs() if d.startswith("convo:")], ["convo:" + SIDS[1], "convo:" + SIDS[2]])

    def test_a_folder_left_out_goes_from_an_app_that_is_off(self):
        transcript(self.projects, "-garden", SIDS[0], WORD)
        transcript(self.projects, "-bakery", SIDS[1], WORD)
        self.rows(yes(self.home), **self.chats(True))
        self.collect()
        self.command(set=self.chats(False), apply=True)
        self.leave_out(yes(self.home), no(self.projects / "-garden"))
        self.assertEqual(self.w.docs(), ["convo:" + SIDS[1]])

    def test_a_yes_to_deleting_that_was_cut_off_is_finished_and_takes_their_pages(self):
        for i, sid in enumerate(SIDS[:2]):
            transcript(self.projects, "-garden", sid, "see %s/%d" % (ADDRESS, i))
        self.write("Papers/a.md")
        self.rows(yes(self.home))
        self.collect()
        self.page(ADDRESS + "/0", WORD, "zero.md")
        self.collect()
        self.assertIn("page:" + ADDRESS + "/0", self.w.docs())
        self.command(set=self.chats(False), delete=["convo"])                 # and there it was stopped
        self.collect()
        self.assertEqual(self.w.docs(), ["file:Papers/a.md"])
        self.assertEqual(self.sql("SELECT count(*) FROM pages"), [(0,)])
        self.assertEqual(self.holding(WORD, ADDRESS), [])

    def test_the_yes_ends_when_the_app_is_switched_on(self):
        transcript(self.projects, "-garden", SIDS[0], WORD)
        self.rows(yes(self.home), **self.chats(False))
        older = self.w.profile_path.read_text(encoding="utf-8")
        self.rows(yes(self.home), **self.chats(True))
        self.collect()
        for how in ("the command", "a collect", "another command"):
            with self.subTest(how):
                self.command(set=self.chats(False), delete=["convo"])
                self.command(set=self.chats(True), keep=["convo"] if how == "the command" else [])
                if how == "a collect":
                    self.collect()
                elif how == "another command":           # one that applies its own change deletes nothing of it either
                    self.assertEqual(self.command(apply=True)["applied"]["docs"], 0)
                self.w.profile_path.write_text(older, encoding="utf-8")      # an older file copied over it
                self.collect()
                self.assertEqual(self.w.docs(), ["convo:" + SIDS[0]])

    def test_a_page_another_conversation_links_to_stays(self):
        transcript(self.projects, "-garden", SIDS[0], "see " + ADDRESS)
        transcript(self.projects, "-bakery", SIDS[1], "see " + ADDRESS)
        self.rows(yes(self.home))
        self.collect()
        self.page(ADDRESS, WORD, "both.md")
        self.collect()
        self.leave_out(yes(self.home), no(self.projects / "-garden"))
        self.collect()
        self.assertEqual(self.w.docs(), ["convo:" + SIDS[1], "page:" + ADDRESS])
        self.assertTrue((self.w.state / "pages" / "snap" / "both.md").exists())


class OtherPlaces(Base):
    """What isn't a file of the indexed folders: a page fetch, Notes, a plug-in's documents, the derived text."""

    def code(self, text, *args):
        p = self.w.base / "code.py"
        p.write_text("import json, os, sys, time\nsys.path.insert(0, %r)\n" % str(SRC) + text, encoding="utf-8")
        return self.w.run(str(p), *args)

    def test_a_page_fetch_makes_way(self):
        self.write("Papers/a.md", "Private/b.md")
        self.rows(yes(self.home))
        self.collect()
        held = self.w.base / "held.py"
        held.write_text("import os, sys, time\nsys.path.insert(0, %r)\nfrom hayfind import common as C, fetch\n"
                        "fd = fetch._lock()\nprint('in', flush=True)\nend = time.monotonic() + 60\n"
                        "while C.must_stop() is None and time.monotonic() < end:\n    time.sleep(0.05)\n"
                        "print(time.monotonic() < end, flush=True)\nos.close(fd)\n" % str(SRC), encoding="utf-8")
        fetch = self.start(held)
        self.assertEqual(fetch.stdout.readline(), "in\n")
        self.leave_out(yes(self.home), no(self.home / "Private"))
        self.assertEqual((self.files(), fetch.communicate(timeout=60)[0]), (["Papers/a.md"], "True\n"))

    def test_a_link_in_a_conversation_that_is_left_out_is_never_fetched(self):
        transcript(self.projects, "-garden", SIDS[0], "see " + ADDRESS)
        transcript(self.projects, "-bakery", SIDS[1], "see https://example.com/bread")
        self.rows(yes(self.home))
        self.collect()
        queue = ("import collections\nfrom hayfind import common as C, fetch\n"
                 "fetch.sync_queue(C.open_index(), collections.Counter())\n")
        self.assertEqual(self.code(queue)[0], 0)
        self.assertEqual(len(self.sql("SELECT 1 FROM pages")), 2)
        self.leave_out(yes(self.home), no(self.projects / "-garden"))
        self.collect()
        self.assertEqual(self.code(queue)[0], 0)
        self.assertEqual(self.sql("SELECT url_norm FROM pages"), [("https://example.com/bread",)])
        self.assertEqual(self.sql("SELECT DISTINCT session_id FROM links"), [(SIDS[1],)])

    def test_leaving_out_isnt_forgetting(self):
        self.write("Papers/a.md", "Private/b.md", "Private/c.md")
        self.rows(yes(self.home))
        self.collect()
        self.assertEqual(self.w.run(CLI, "forget", "file:Private/c.md")[0], 0)
        self.leave_out(yes(self.home), no(self.home / "Private"))
        self.collect()
        self.assertEqual([p for p, in self.sql("SELECT path FROM forgotten")], ["Private/c.md"])
        self.command(set={"locations": [yes(self.home)]}, apply=True)
        self.collect()
        self.assertEqual(self.files(), ["Papers/a.md", "Private/b.md"])        # what was only left out is back

    def test_notes_left_out(self):
        from test_s_collect import build_notes
        store = self.home / "Library" / "Group Containers" / "group.com.apple.notes" / "NoteStore.sqlite"
        store.parent.mkdir(parents=True)
        build_notes(None, path=store)
        self.write("Papers/a.md")
        self.rows(yes(self.home), sources={"apple_notes": True})
        self.collect()
        notes = [d for d in self.w.docs() if d.startswith("note:")]
        self.assertGreater(len(notes), 1)
        body = "secret diary"                                         # a locked note's: only in hayfind's copy
        self.command(set={"sources": {"apple_notes": False}}, apply=True)     # off keeps them, and hayfind's copy
        self.collect()
        self.assertEqual([d for d in self.w.docs() if d.startswith("note:")], notes)
        self.command(set={"sources": {"apple_notes": True}}, apply=True)
        got = self.leave_out(yes(self.home), no(store.parent))
        self.assertEqual((got["docs"], self.w.docs()), (len(notes), ["file:Papers/a.md"]))
        res = self.collect()
        self.assertEqual((res["ok"], res["incomplete"]), (True, []))
        self.assertEqual([f for f in self.holding("Sourdough", body)], [])
        self.assertEqual([n for _t, _d, names in os.walk(str(self.w.state / "stores")) for n in names
                          if n.startswith("NoteStore")], [])

    def test_the_jobs_own_copy_asks_first(self):
        group = self.home / "Library" / "Group Containers"
        note = str(group / "group.com.apple.notes" / "NoteStore.sqlite")
        rem = str(group / "group.com.apple.reminders" / "Container_v1" / "Stores" / "Data-1.sqlite")
        both = {"apple_notes": True, "apple_reminders": True}
        for rows, sources, want in (([yes(self.home)], both, "yes yes"), ([yes(self.home)], {"apple_notes": True}, "yes no"),
                                    ([yes(self.home), no(os.path.dirname(note))], both, "no yes"),
                                    ([yes(self.home), no(group)], both, "no no")):
            with self.subTest(want):
                self.rows(*rows, sources=sources)
                rc, out, err = self.w.run(RUN, "removal", "may-copy", note, rem)
                self.assertEqual((rc, out.split()), (0, want.split()), err)
        self.rows(yes(self.home), sources=both, contract_version="?")
        rc, out, _err = self.w.run(RUN, "removal", "may-copy", note, rem)
        self.assertNotEqual((rc, "yes" in out), (0, True))

    def test_a_plug_ins_documents_go_by_their_path(self):
        self.write("Papers/a.md", "Private/b.md")
        self.rows(yes(self.home))
        self.collect()
        for name in ("Papers", "Private"):
            self.sql("INSERT INTO documents(doc_id, source, path, born, content_hash, source_key, first_seen, last_seen) "
                     "SELECT ?, 'purchase', ?, born, content_hash, source_key, first_seen, last_seen FROM documents "
                     "LIMIT 1", "purchase:" + name, str(self.home / name / "x.bin"))
        self.leave_out(yes(self.home), no(self.home / "Private"))
        self.assertEqual(self.w.docs(), ["file:Papers/a.md", "purchase:Papers"])

    def test_the_derived_text_of_a_file_that_is_left_out(self):
        self.write("Papers/a.md", "Private/b.md", "Private/c.md")
        self.rows(yes(self.home))
        self.collect()
        rc, _out, err = self.code("""
from hayfind import derived as D
con = D.open_store()
with con:
    for path, sha, text in ((sys.argv[1], "a" * 64, %r), (sys.argv[2], "b" * 64, "shared text"),
                            (sys.argv[3], "b" * 64, "shared text")):
        D.see(con, path, sha, 1, 1)
        con.execute("INSERT OR REPLACE INTO derived_text(source_sha256, unit, anchor, producer_key, producer, text, "
                    "made_at) VALUES (?, 'whole', '', 'k', '{}', ?, '2026-10-02T10:00:00+00:00')", (sha, text))
con.close()
""" % WORD,
                                  *[str(self.home / r) for r in ("Private/b.md", "Private/c.md", "Papers/a.md")])
        self.assertEqual(rc, 0, err)
        self.assertIn(WORD, " ".join(w for _f, w in self.holding(WORD)))
        self.leave_out(yes(self.home), no(self.home / "Private"))
        self.assertEqual(self.collect().get("clean_up_due", 0), 0)
        self.assertEqual([f for f in self.holding(WORD) if f[0].startswith("derived")], [])
        db = sqlite3.connect(str(self.w.state / "derived.db"))
        self.assertEqual(db.execute("SELECT text FROM derived_text").fetchall(), [("shared text",)])
        self.assertEqual(db.execute("SELECT path FROM seen_paths").fetchall(), [(str(self.home / "Papers/a.md"),)])
        db.close()

    def test_a_forget_asks_a_running_step_to_stop(self):
        self.write("Papers/a.md", "Private/b.md")
        self.rows(yes(self.home))
        self.collect()
        held = self.w.base / "held.py"
        held.write_text("import os, sys, time\nsys.path.insert(0, %r)\nfrom hayfind import common as C, collect\n"
                        "fd = collect._lock()\nprint('in', flush=True)\nend = time.monotonic() + 60\n"
                        "while C.must_stop() is None and time.monotonic() < end:\n    time.sleep(0.05)\n"
                        "collect._unlock(fd)\n" % str(SRC), encoding="utf-8")
        run = self.start(held)
        self.assertEqual(run.stdout.readline(), "in\n", run)
        rc, _out, err = self.w.run(CLI, "forget", "file:Private/b.md")
        self.assertEqual((rc, self.files()), (0, ["Papers/a.md"]), err)
        with open(str(self.w.state / "run" / "collect.lock"), "r+") as f:      # one that doesn't stop
            fcntl.flock(f, fcntl.LOCK_EX)
            rc, _out, err = self.w.run(CLI, "forget", "file:Papers/a.md")
        self.assertEqual((rc, self.files()), (5, ["Papers/a.md"]), err)


class NoTrace(Base):
    def world(self):
        self.write("Papers/a.md")
        self.write("Private/b.md", "Private/%s.md" % WORD, words=WORD)
        transcript(self.projects, "-garden", SIDS[0], "%s, see %s" % (WORD, ADDRESS))
        transcript(self.projects, "-bakery", SIDS[1], "bread")
        self.rows(yes(self.home))
        self.collect()
        self.page(ADDRESS, WORD, "telltale-pantry.md")
        self.collect()
        self.assertEqual(self.found(WORD), ["convo:" + SIDS[0], "file:Private/b.md", "file:Private/%s.md" % WORD,
                                            "page:" + ADDRESS])
        self.assertIn(("index.db", WORD), self.holding(WORD))
        self.assertIn(("pages/manifest.jsonl", ADDRESS), self.holding(ADDRESS))

    def rows_out(self):
        return [yes(self.home), no(self.home / "Private"), no(self.projects / "-garden")]

    def test_the_word_and_the_address_are_in_no_file_after_the_next_run(self):
        self.world()
        self.leave_out(*self.rows_out())
        res = self.collect()
        self.assertEqual(res.get("clean_up_due", 0), 0)
        self.assertEqual([f for f in self.holding(WORD, ADDRESS) if f[0].split("/")[0] != "logs"], [])
        # the log names a document by its path, as every version did, and never a word of its text or an address
        self.assertEqual([f for f in self.holding(ADDRESS)], [])
        tables = [n for (n,) in self.sql("SELECT name FROM sqlite_master WHERE type='table'")]
        self.assertGreater(len(tables), 15)
        for t in tables:
            self.assertNotIn(WORD, repr(self.sql('SELECT * FROM "%s"' % t)), t)

    def test_with_a_search_open_the_first_try_waits_and_the_next_run_does_it(self):
        self.world()
        self.leave_out(*self.rows_out())
        reader = self.w.db()
        try:
            reader.execute("BEGIN")
            reader.execute("SELECT count(*) FROM documents").fetchone()
            self.assertEqual(self.collect()["clean_up_due"], 1)
        finally:
            reader.close()
        self.assertEqual(self.found(WORD), [])
        self.assertEqual(self.collect().get("clean_up_due", 0), 0)
        self.assertEqual([f for f in self.holding(WORD, ADDRESS) if f[0].split("/")[0] != "logs"], [])

    def test_without_room_it_stays_due(self):
        self.world()
        self.leave_out(*self.rows_out())
        tight = self.w.base / "tight.py"
        tight.write_text("import sys\nsys.path.insert(0, %r)\nfrom hayfind import collect, removal\n"
                         "removal._room = lambda size: False\nsys.exit(collect.main(['--json']))\n" % str(SRC),
                         encoding="utf-8")
        rc, out, err = self.w.run(str(tight))
        self.assertEqual((rc, json.loads(out)["clean_up_due"]), (0, 1), err)
        self.assertEqual(self.collect().get("clean_up_due", 0), 0)
        self.assertEqual([f for f in self.holding(WORD) if f[0].split("/")[0] != "logs"], [])

    def test_a_deleted_file_and_a_forgotten_page_leave_none_either(self):
        self.world()
        shutil.rmtree(str(self.home / "Private"))
        os.unlink(str(self.projects / "-garden" / (SIDS[0] + ".jsonl")))
        for ref in ("page:" + ADDRESS, "convo:" + SIDS[0]):
            rc, _out, err = self.w.run(CLI, "forget", ref)
            self.assertEqual(rc, 0, err[-1000:])
        self.assertEqual(self.found(WORD), ["file:Private/b.md", "file:Private/%s.md" % WORD])
        self.collect()
        self.assertEqual(self.found(WORD), [])
        self.assertEqual([f for f in self.holding(WORD) if f[0].split("/")[0] != "logs"], [])

    def test_the_schedule_off_tidies_up_without_reading(self):
        self.world()
        self.leave_out(*self.rows_out())
        self.write("Papers/new.md")
        rc, out, err = self.w.run(RUN, "removal", "tidy")
        self.assertEqual((rc, out), (0, "removal: clean-up done\n"), err)
        self.assertEqual([f for f in self.holding(WORD, ADDRESS) if f[0].split("/")[0] != "logs"], [])
        self.assertEqual(self.files(), ["Papers/a.md"])
        self.assertEqual(self.w.run(RUN, "removal", "tidy")[1], "")


class Waiting(Base):
    """profile_store.waiting(): whether going back to 0.1.6 has to wait for a collect."""

    def ask(self):
        return self.command(waiting=True)["waiting"]

    def world(self):
        self.write("Papers/a.md", "Papers/in/b.md", "Private/c.md")
        self.rows(yes(self.home))
        self.collect()
        self.command(set={"locations": [yes(self.home), no(self.home / "Private")]})

    def noted(self):
        return self.sql("SELECT count(*) FROM meta WHERE key='nothing_left_out'")[0][0] == 1

    def test_yes_until_a_collect_and_no_after_it(self):
        self.world()
        self.assertIs(self.ask(), True)
        self.collect()
        self.assertTrue(self.noted())
        self.assertIs(self.ask(), False)

    def test_what_happened_on_the_disk_since(self):
        self.world()
        self.collect()
        self.write("Papers/in/.hayfind-ignore")
        self.assertIs(self.ask(), True)
        os.unlink(str(self.home / "Papers" / "in" / ".hayfind-ignore"))
        self.assertIs(self.ask(), False)
        os.unlink(str(self.home / "Papers" / "a.md"))
        os.symlink(str(self.home / "Private" / "c.md"), str(self.home / "Papers" / "a.md"))
        self.assertIs(self.ask(), True)                               # it is what is left out now
        os.unlink(str(self.home / "Papers" / "a.md"))
        os.rename(str(self.home / "Papers"), str(self.home / "Moved"))
        os.rename(str(self.home / "Private"), str(self.home / "Papers"))
        self.assertIsNot(self.ask(), True)                            # nothing indexed is at a place that's left out

    def test_a_change_of_the_rules_ends_the_note(self):
        self.world()
        self.collect()
        self.command(set={"locations": [yes(self.home), no(self.home / "Private"), no(self.home / "Papers" / "in")]})
        self.assertIs(self.ask(), True)
        self.collect()
        self.assertIs(self.ask(), False)
        self.command(set={"exclude": {"patterns": ["a.m*"]}})             # by name: nothing on the disk tells
        self.assertIs(self.ask(), True)

    def test_a_run_that_didnt_end_well_leaves_no_note(self):
        self.world()
        self.collect()
        run = self.w.base / "cut.py"
        run.write_text("import os, sys\nsys.path.insert(0, %r)\nfrom hayfind import collect\n"
                       "collect._left_out_step = lambda *a: os._exit(9)\ncollect.main([])\n" % str(SRC), encoding="utf-8")
        self.assertEqual(self.w.run(str(run))[0], 9)
        self.assertFalse(self.noted())
        self.assertIs(self.ask(), False)                              # by asking about every document


@unittest.skipUnless(OLD_WHEEL, "HAYFIND_TEST_OLD_WHEEL names no 0.1.6 wheel")
class AnIndexOf016(Base):
    def setUp(self):
        Base.setUp(self)
        old = self.w.base / "old"
        with zipfile.ZipFile(OLD_WHEEL) as z:
            z.extractall(str(old))
        self.old_run = str(old / "hayfind" / "libexec" / "hayfind-run")

    def old_collect(self):
        rc, _out, err = self.w.run(self.old_run, "collect", "--json")
        self.assertEqual(rc, 0, err[-2000:])
        self.assertNotIn("link_targets", [n for (n,) in self.sql("SELECT name FROM sqlite_master")])

    def world(self):
        self.many("Private", 30, words=WORD)
        self.write("Papers/a.md")
        os.symlink(str(self.home / "Private" / "n00.md"), str(self.home / "Papers" / "copy.md"))
        transcript(self.projects, "-garden", SIDS[0], "%s, see %s" % (WORD, ADDRESS))
        transcript(self.projects, "-bakery", SIDS[1], "bread")
        self.w.profile({"roots": [str(self.home)]})
        self.old_collect()
        self.assertIn("file:Papers/copy.md", self.w.docs())

    def test_a_folder_left_out_goes_with_the_linked_copy(self):
        self.world()
        self.command(set={"roots": None, "id_roots": [str(self.home)], "contract_version": 2, "locations": [
            yes(self.home), no(self.home / "Private"), no(self.projects / "-garden")]}, apply=True)
        self.assertEqual(self.w.docs(), ["convo:" + SIDS[1], "file:Papers/a.md"])
        self.assertEqual(self.found(WORD), [])
        self.collect()
        self.assertEqual(self.w.docs(), ["convo:" + SIDS[1], "file:Papers/a.md"])
        self.assertEqual(self.holding(WORD, ADDRESS), [])

    def test_stopped_after_the_write_one_collect_finishes_it(self):
        self.world()
        self.command(set={"roots": None, "id_roots": [str(self.home)], "contract_version": 2, "locations": [
            yes(self.home), no(self.home / "Private")]})
        self.collect()
        self.assertEqual(self.w.docs(), ["convo:" + SIDS[0], "convo:" + SIDS[1], "file:Papers/a.md"])


CASES = [AtOnce, WhileSomethingRuns, ByTheRules, Apps, OtherPlaces, NoTrace, Waiting, AnIndexOf016]
__all__ = ["CASES", "Base", "WORD", "ADDRESS", "yes", "no", "transcript", "SIDS", "TEXT"] + [
    c.__name__ for c in CASES]
