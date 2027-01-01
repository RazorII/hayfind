"""_dead_drive_checks.py: a drive that stopped answering, asked about end to end; test_s_dead_drive (/usr/bin/python3)
and test_v_dead_drive (the venv) run these, each on its own interpreter.

Every world is invented, in a temp folder, with a temp home. The files are collected while every folder answers; then a
child process runs hayfind's own code with the folder `Dead` held: every call that would look at it, or at anything
below it, waits in the kernel (an open of a pipe nobody writes to), as one on a network drive that is gone does, and
says what it was asked for. os.pathconf raises there, since in the real thing it would hold every thread up.
Nothing here mounts anything.

What they hold the code to:
  * one dead folder never makes a healthy one unreadable: a search in the healthy one is answered, and at once the
    second time, in a profile with `locations` rows as in one with `roots`;
  * what is left out is told by the text, before anything waits, and a folder that only didn't answer is never
    called left out, nor searched when a link leads from it into a left-out place;
  * show, forget and mark by a path wait no longer than the limit, and what only the disk could have told is said to be
    unknown: nothing is forgotten;
  * the list of folders is shown at once, the silent one as what it is, and changes only when every drive answers;
  * the index job deletes nothing because a folder fails with a timeout, an i/o error or a stale handle, at its top,
    below it, or while it is listed;
  * nor because macOS took the drive away and left an empty folder where it was, before a run or during one, a
    plug-in's place included; the folder is called missing;
  * a folder that may be a browser's profile, when the disk doesn't say, isn't read, and its documents stay;
  * the threads left waiting are bounded, and a server that has some still ends when it is told to;
  * the guard gives several threads at once the answers it gives one.

stdlib only; runs on /usr/bin/python3 3.9 and the venv.
"""
from __future__ import annotations

import errno
import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unicodedata
import unittest
from pathlib import Path
from unittest import mock

from _harness import PKG, SRC, WORK_TREE, require_temp_home   # noqa: E402

require_temp_home("_dead_drive_checks")

from _collection_controls import CLI, TEXT, World, transcript   # noqa: E402
from _reader_plugin import write_plugin        # noqa: E402
from hayfind import denylist                   # noqa: E402

# A child's first lines: `dead` is the folder that doesn't answer, `asked` what was asked of it, `at_once` runs a
# question and gives (its answer, whole seconds it took). The calls are wrapped after hayfind's modules are loaded.
HEAD = '''
import builtins, errno, json, os, sys, threading, time
sys.path.insert(0, %(src)r)
from hayfind import common as C, guard as G, infolder as I, locations as L, profile_store as P, removal, setup as U
from hayfind import collect, results, searchlog, server
dead, pipe, asked, failing = %(dead)r, %(pipe)r, [], []
real = {n: getattr(os, n) for n in ("open", "stat", "lstat", "readlink", "listdir", "scandir", "close")}
os.mkfifo(pipe)


def reached(p):
    if isinstance(p, bytes):
        p = os.fsdecode(p)
    if isinstance(p, int) or p is None:
        return
    p = os.fspath(p)
    if p == dead or p.startswith(dead + "/"):
        asked.append(p)
        if failing:
            raise OSError(failing[0], os.strerror(failing[0]), p)
        real["close"](real["open"](pipe, os.O_RDONLY))      # waits in the kernel, for good


def wrapped(f):
    def call(p=".", *a, **k):
        reached(p)
        return f(p, *a, **k)
    return call


def holds_every_thread(*a):
    raise AssertionError("os.pathconf holds every thread up while it waits")


for n in ("open", "stat", "lstat", "readlink", "listdir", "scandir"):
    setattr(os, n, wrapped(real[n]))
U._pathconf = wrapped(U._pathconf)
os.pathconf = holds_every_thread
I.DISK_WAIT_S, I.DISK_BUDGET_S = 0.7, 2.0
srv = server.Server("bind", None, None, 600, 5, 0, 0)
ME = os.getuid()


def ask(op, peer=None, **req):
    return srv.dispatch(dict({"v": 1, "op": op, "asker": "test"}, **req), ME if peer is None else peer)


def search(*folders, **more):
    r = ask("search", query="firewood", mode="exact", k=20, initiator="unknown",
            scope={"sources": ["file"], "paths": list(folders)}, **more)
    return sorted(x["doc_id"] for x in r["results"]) if r["ok"] else [r["error"], r["detail"]]


def at_once(f):
    t0 = time.monotonic()
    got = f()
    return got, time.monotonic() - t0


def say(**what):
    real_out = json.dumps(dict(what, asked=asked, threads=sum(t.name == "hayfind-disk" for t in threading.enumerate())))
    sys.stdout.write(real_out + "\\n")
    sys.stdout.flush()
    os._exit(0)
'''
UNREADABLE = "can't be read now"


def yes(p):
    return {"path": str(p), "index": True}


def no(p):
    return {"path": str(p), "index": False}


class Drive(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="hf-dd-", dir="/private/tmp"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.w = World(self.tmp)
        self.addCleanup(self.w.stop_server)
        self.home = self.w.home
        self.live, self.dead = self.home / "Live", self.home / "Dead"
        self.write("Live/a.md", "Live/Sub/b.md", "Dead/c.md", "Dead/Sub/d.md", "Dead/Out/e.md")
        os.symlink(str(self.dead / "Out"), str(self.live / "to-out"))
        os.symlink(str(self.dead / "Sub"), str(self.live / "to-sub"))

    def write(self, *rels):
        for rel in rels:
            p = self.home / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(TEXT + rel + "\n", encoding="utf-8")

    def rows(self, *extra):
        self.w.profile({"contract_version": 2, "id_roots": [str(self.live)],
                        "locations": [yes(self.live), yes(self.dead), no(self.dead / "Out")] + list(extra)})
        self.collect()

    def roots(self):
        self.w.profile({"roots": [str(self.live), str(self.dead)], "exclude": {"paths": [str(self.dead / "Out")]}})
        self.collect()

    def collect(self):
        rc, res, err = self.w.collect("--all")
        self.assertEqual(rc, 0, (res, err[-2000:]))
        self.assertEqual(self.files(), [str(self.dead / "Sub/d.md"), str(self.dead / "c.md"), "Sub/b.md", "a.md"])

    def files(self):
        return sorted(d[len("file:"):] for d in self.w.docs() if d.startswith("file:"))

    def script(self, code):
        p = Path(self.tmp) / "child.py"
        shutil.rmtree(str(p), True)
        pipe = os.path.join(tempfile.mkdtemp(dir=self.tmp), "never")
        p.write_text(HEAD % {"src": str(SRC), "dead": str(self.dead), "pipe": pipe} + code, encoding="utf-8")
        return str(p)

    def child(self, code):
        """What `say` in a child said. The child has 60 seconds: a question that waits on the drive fails here."""
        rc, out, err = self.w.run(self.script(code))
        self.assertEqual(rc, 0, err[-3000:])
        return json.loads(out.splitlines()[-1])


class ASearch(Drive):
    ONE = '''
live = %r
first = at_once(lambda: search(live + "/Sub"))
again = at_once(lambda: search(live + "/Sub"))
whole = at_once(lambda: search(live))
gone = at_once(lambda: search(dead + "/Sub"))
say(first=first, again=again, whole=whole, gone=gone)
'''

    def check(self, r):
        self.assertEqual(r["first"][0], ["file:Sub/b.md"], r)
        self.assertEqual(r["again"][0], ["file:Sub/b.md"], r)
        self.assertEqual(r["whole"][0], ["file:Sub/b.md", "file:a.md"], r)
        self.assertLess(r["first"][1], 10)
        self.assertLess(r["again"][1], 3)
        self.assertEqual(r["gone"][0][0], "refused", r)
        self.assertIn(UNREADABLE, r["gone"][0][1])

    def test_beside_a_dead_row(self):
        self.rows()
        self.check(self.child(self.ONE % str(self.live)))

    def test_beside_a_dead_root(self):
        self.roots()
        self.check(self.child(self.ONE % str(self.live)))

    def test_a_healthy_row_of_its_own_name(self):
        """A row that isn't among the folders documents are named by is looked up on the disk (named_by): that row
        alone, never the dead one beside it."""
        self.write("Third/f.md")
        third = self.home / "Third"
        self.w.profile({"contract_version": 2, "id_roots": [str(self.live)],
                        "locations": [yes(self.live), yes(third), yes(self.dead)]})
        self.assertEqual(self.w.collect("--all")[0], 0)
        r = self.child('''
got = [at_once(lambda: search(%r)) for _ in range(2)]
say(got=got)
''' % str(third))
        for got, took in r["got"]:
            self.assertEqual(got, ["file:" + str(third / "f.md")], r)
            self.assertLess(took, 10)

    def test_a_folder_that_holds_a_dead_row_is_not_answered_in_part(self):
        self.rows()
        r = self.child("say(got=search(%r))" % str(self.home))
        self.assertEqual(r["got"][0], "refused", r)
        self.assertIn(UNREADABLE, r["got"][1])

    def test_only_the_owner_is_told_which_folder_may_be_missing(self):
        self.rows()
        r = self.child('''
def one(peer):
    return ask("search", peer=peer, query="firewood", mode="exact", k=20, initiator="unknown",
               scope={"sources": ["file"], "paths": [%r]})
mine, other = one(ME), one(ME + 1)
say(mine=mine["notes"], other=other, note=I.ROOT_NOTE %% dead, others=I.ROOT_NOTE_OTHERS)
''' % str(self.live))
        self.assertEqual(r["mine"], [r["note"]], r)
        self.assertEqual(r["other"]["notes"], [r["others"]], r)
        self.assertNotIn(str(self.dead), json.dumps(r["other"]))
        self.assertTrue(r["note"].startswith(r["others"]) and "missing" in r["others"])

    def links(self):
        """A place on the deny list that is a link into the drive."""
        (self.dead / "keys").mkdir()
        os.symlink(str(self.dead / "keys"), str(self.home / ".ssh"))

    def test_a_deny_list_place_that_links_into_it(self):
        """Where it leads can't be told, so whether the folder is that place can't either."""
        for prof in ("rows", "roots"):
            with self.subTest(profile=prof):
                getattr(self, prof)()
                self.links()
                r = self.child('''
box = []
def go():
    for _ in range(3):
        box.append(at_once(lambda: search(%r)))
        time.sleep(1.1)                              # longer than what the links led to is kept
    box.append(at_once(lambda: ask("show", doc_id=%r)))
t = threading.Thread(target=go, daemon=True)
t.start()
t.join(40)
say(box=box)
''' % (str(self.live), str(self.live) + "/SUB/B.md"))
                self.assertEqual(len(r["box"]), 4, "a search still waits after 40 s: %s" % r)
                for got, took in r["box"][:3]:
                    self.assertEqual(got[0], "refused", r)
                    self.assertIn(UNREADABLE, got[1])
                    self.assertLess(took, 10)
                self.assertLessEqual(r["threads"], 3, r)
                os.unlink(str(self.home / ".ssh"))
                shutil.rmtree(str(self.dead / "keys"))

    def test_a_deny_list_place_that_links_to_a_slow_drive(self):
        """1.1 s a look, which every look takes: a search beside it is answered, with the limits a server has."""
        self.rows()
        self.links()
        r = self.child('''
I.DISK_WAIT_S, I.DISK_BUDGET_S = 2.0, 6.0
slow, dead = dead + "/keys", "/nowhere-to-be-asked"
def readlink(p, *a, **k):
    if str(p).startswith(slow):
        time.sleep(1.1)
    return real["readlink"](p, *a, **k)
os.readlink = readlink
say(got=[search(%r) for _ in range(2)])
''' % str(self.live))
        self.assertEqual(r["got"][1], ["file:Sub/b.md", "file:a.md"], r)


class TheEmbed(Drive):
    def test_its_order_never_waits(self):
        """It is asked with the GPU lock held, so while it waits every search by meaning is busy. A chosen folder counts
        all the same, by its name."""
        self.rows()
        r = self.child('''
from hayfind import order
ix = C.open_index(readonly=True)
texts = {h: 9 for (h,) in ix.execute("SELECT text_hash FROM chunks")}
def of(folder):
    p = order.arrange(ix, texts, [folder], 20261201, 20261223, C.rules)
    return [len(p.hashes), p.facts(0)["first"][0] is not None]
say(live=at_once(lambda: of(%r)), dead=at_once(lambda: of(dead)), none=at_once(lambda: of("/nowhere")), all=len(texts))
''' % str(self.live))
        for name, holds in (("live", True), ("dead", True), ("none", False)):
            self.assertEqual(r[name][0], [r["all"], holds], r)
            self.assertLess(r[name][1], 10)


class WhatIsLeftOut(Drive):
    def test_a_search_in_it_never_waits(self):
        """Left out inside a folder that is read, so nothing but the folder itself could be waited for."""
        self.w.profile({"contract_version": 2, "id_roots": [str(self.home)],
                        "locations": [yes(self.home), no(self.dead)]})
        self.assertEqual(self.w.collect("--all")[0], 0)
        r = self.child("say(got=at_once(lambda: search(dead)), in_it=at_once(lambda: search(dead + '/Sub')))")
        self.assertEqual((r["got"][0], r["in_it"][0], r["asked"]), ([], [], []), r)
        self.assertLess(max(r["got"][1], r["in_it"][1]), 2)              # one wait for a drive takes 2 s

    def test_told_by_the_text_before_anything_waits(self):
        self.rows()
        r = self.child('''
got = at_once(lambda: search(dead + "/Out"))
doc = at_once(lambda: ask("show", doc_id=dead + "/Out/e.md"))
gone = at_once(lambda: ask("forget", doc_id=dead + "/Out/e.md"))
read = ask("show", doc_id=dead + "/Sub/nothing.md")
other = ask("show", peer=ME + 1, doc_id=dead + "/Out/e.md")
outside = at_once(lambda: ask("show", doc_id=dead + "-not-listed/x.md"))
rules = C.rules(disk=False).read(dead + "/Out", is_dir=True).rule
say(got=got, doc=doc, gone=gone, rules=rules, read=read, other=other, outside=outside,
     looked=[p for p in asked if p.startswith(dead + "/Out")])
''')
        self.assertEqual(r["rules"], "left_out")
        self.assertEqual(r["looked"], [], r)             # nobody looks at the place itself, whatever the drive does
        self.assertNotIn("e.md", json.dumps(r["got"][0]))
        self.assertLess(r["got"][1], 5)
        # by a path: the same answer as for a place that is read, so it doesn't tell which one is left out
        self.assertEqual((r["doc"][0]["ok"], r["doc"][0]["error"], r["gone"][0]["error"]), (False, "busy", "busy"), r)
        self.assertEqual(r["doc"][0], r["read"], r)
        self.assertEqual(r["other"], {"ok": True, "doc": None})
        self.assertLess(r["doc"][1] + r["gone"][1], 8)
        self.assertEqual(r["outside"][0], {"ok": True, "doc": None}, r)
        self.assertLess(r["outside"][1], 2)

    def test_a_link_into_it_is_refused_and_so_is_one_to_a_folder_that_doesnt_answer(self):
        """The index holds documents under the left-out place (as before the row was made): none is shown."""
        for prof in ("rows", "roots"):
            getattr(self, prof)()
            db = self.w.db()
            with db:
                db.execute("UPDATE documents SET path=?, doc_id=? WHERE doc_id LIKE '%/c.md'",
                           (str(self.dead / "Out/c.md"), "file:" + str(self.dead / "Out/c.md")))
            db.close()
            for fails in ("", "failing.append(errno.ETIMEDOUT)\n", "failing.append(errno.ESTALE)\n"):
                r = self.child(fails + "live = %r\nsay(out=search(live + '/to-out'), sub=search(live + '/to-sub'))"
                               % str(self.live))
                with self.subTest(profile=prof, fails=fails):
                    self.assertNotIn("Out/c.md", json.dumps([r["out"], r["sub"]]))
                    self.assertNotIn("left out", json.dumps(r["sub"]))
                    if not fails:
                        self.assertEqual((r["out"][0], r["sub"][0]), ("refused", "refused"), r)
                        self.assertIn(UNREADABLE, r["sub"][1])

    def test_a_folder_that_doesnt_answer_isnt_called_left_out(self):
        self.rows()
        r = self.child('''
def judge(p):
    try:
        a = I.in_time("one", lambda: C.rules().read(p))
        return [a.known, a.yes]
    except C.NoAnswer:
        return "no answer"
say(got=judge(dead + "/Sub/d.md"), name=C.rules(disk=False).read(dead + "/Sub/d.md").yes)
''')
        self.assertEqual((r["got"], r["name"]), ("no answer", True), r)


class ByAPath(Drive):
    ODD = "/Sub/../Sub/x/../d.md"

    def before(self):
        db = self.w.db()
        try:
            return [db.execute("SELECT * FROM %s ORDER BY 1" % t).fetchall()
                    for t in ("documents", "chunks", "forgotten")]
        finally:
            db.close()

    def test_show(self):
        self.rows()
        r = self.child('''
odd = "/" + dead[1:].upper() + "/sub/D.md"
exact = at_once(lambda: ask("show", doc_id=dead + "/Sub/d.md")["doc"]["doc_id"])
first, again = [at_once(lambda: ask("show", doc_id=odd)) for _ in range(2)]
other = at_once(lambda: ask("show", peer=ME + 1, doc_id=odd))
say(exact=exact, first=first, again=again, other=other)
''')
        self.assertEqual(r["exact"][0], "file:" + str(self.dead / "Sub/d.md"))
        self.assertLess(r["exact"][1], 2)
        self.assertEqual((r["first"][0]["ok"], r["first"][0]["error"]), (False, "busy"), r)
        self.assertIn("a drive isn't answering", r["first"][0]["detail"])
        self.assertLess(r["first"][1], 10)
        self.assertEqual(r["again"][0], r["first"][0])
        self.assertLess(r["again"][1], 3)
        self.assertEqual(r["other"][0], {"ok": True, "doc": None})      # nobody else learns that a folder is read
        self.assertLessEqual(r["threads"], 1)

    def test_forget_and_mark(self):
        self.rows()
        before = self.before()
        r = self.child('''
odd = "/" + dead[1:].upper() + "/sub/D.md"
got = [at_once(lambda: ask("forget", doc_id=odd)) for _ in range(2)]
search(%r)
mark = at_once(lambda: ask("mark", search_id="last", outcome="used", found=odd))
log = searchlog.recent()
say(got=got, mark=mark, log=[len(s["outcomes"]) for s in log])
''' % str(self.live))
        for got, took in r["got"]:
            self.assertEqual((got["ok"], got["error"]), (False, "busy"), r)
            self.assertIn("Nothing was forgotten", got["detail"])
            self.assertLess(took, 10)
        self.assertEqual(self.before(), before)
        self.assertEqual((r["mark"][0]["ok"], r["mark"][0]["error"]), (False, "bad-request"), r)
        self.assertIn("a drive isn't answering", r["mark"][0]["detail"])
        self.assertEqual(sum(r["log"]), 0, r)

    def test_the_drive_goes_between_the_two_looks_of_a_forget(self):
        """The first look is before the locks, the second inside the transaction: that one gives nothing up either."""
        self.rows()
        before = self.before()
        r = self.child('''
srv._is_page = lambda ref: False
got = at_once(lambda: ask("forget", doc_id="/" + dead[1:].upper() + "/sub/D.md"))
free = at_once(lambda: ask("forget", doc_id="no such document"))
say(got=got, free=free)
''')
        self.assertEqual(r["got"][0]["error"], "busy", r)
        self.assertLess(r["got"][1], 10)
        self.assertEqual(r["free"][0], {"ok": True, "doc_id": None})     # its locks and its transaction are given back
        self.assertEqual(self.before(), before)

    def test_a_forget_never_keeps_the_settings_locked(self):
        """A forgotten file of a folder that was taken out of the list since lies on the drive: the file for 0.1.6 asks
        for it, and whatever that waits for, the next forget and the next change of the settings go through."""
        self.rows()
        self.forgotten(self.dead / "c.md")
        self.w.profile({"contract_version": 2, "id_roots": [str(self.live)], "locations": [yes(self.live)]})
        self.assertEqual(self.w.collect("--all")[0], 0)
        r = self.child('''
P.LOCK_WAIT = 1.0
first = ask("forget", doc_id="a.md")
then = ask("forget", doc_id="Sub/b.md")
say(first=first, then=then, waited=len(I._WAITING))
''')
        self.assertTrue(r["first"]["ok"], r)
        self.assertTrue(r["then"]["ok"], r)
        self.assertEqual(r["waited"], 1)                 # it did ask the drive

    def test_coming_back_from_016_never_keeps_the_settings_locked(self):
        """What was forgotten there gets its name of here from where the folders lead, on the drive too."""
        self.rows()
        old = json.loads((self.w.state / "profile-for-0.1.6.json").read_text(encoding="utf-8"))
        self.w.profile(old)
        self.forgotten(self.dead / "c.md")
        r = self.child('''
P.LOCK_WAIT = 1.0
first = ask("forget", doc_id="a.md")
with P._locked(P.read.__globals__["config"].read_bytes(None, None)[1]):
    free = True
say(first=first, free=free, held=[k[0] for k in I._WAITING])
''')
        self.assertEqual((r["first"]["ok"], r["first"]["error"]), (False, "busy"), r)
        self.assertEqual((r["free"], r["held"]), (True, ["what 0.1.6 forgot"]), r)

    def test_what_changed_meanwhile_is_in_the_form_for_016(self):
        """It's worked out before the lock: when the settings, or what is forgotten, change, it's done over."""
        self.rows()
        r = self.child('''
from hayfind import config
plain, turns = P._old_form, []
def slow(*a):
    text = plain(*a)
    turns.append(1)
    if len(turns) == 1:
        path = P.read().path
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        data["locations"].append({"path": dead + "/Sub", "index": False})
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f)
    elif len(turns) == 2:
        db = C.open_index()
        db.execute("INSERT INTO forgotten(path, doc_id, at) VALUES ('Sub/z.md', 'file:Sub/z.md', '2026-12-01')")
        db.commit()
        db.close()
    return text
P._old_form = slow
failing.append(errno.EIO)
told = P.renew_old_form()
with open(os.path.join(config.state_home(), P.OLD_FORM), encoding="utf-8") as f:
    form = json.load(f)
say(turns=len(turns), written=told.written, out=form["exclude"]["paths"], forgotten=len(form[P.MARK]["forgotten"]))
''')
        self.assertEqual((r["turns"], r["written"], r["forgotten"]), (3, True, 1), r)
        self.assertIn(str(self.dead / "Sub"), r["out"], r)

    def test_the_settings_are_read_though_a_folder_doesnt_answer(self):
        """Back from 0.1.6 each reading of the settings compares the folders of the profile with those hayfind wrote
        for it: the same rows come out, by the folders' texts."""
        self.rows()
        old = json.loads((self.w.state / "profile-for-0.1.6.json").read_text(encoding="utf-8"))
        rows = json.loads(self.w.profile_path.read_text(encoding="utf-8"))["locations"]
        self.w.profile(old)
        r = self.child('''
got = [at_once(lambda: P.read().data["locations"]) for _ in range(2)]
now = at_once(P.rules_now)
P.LOCK_WAIT = 1.0
def write(d):
    return dict(d, exclude=dict(d.get("exclude") or {}, dir_names=["Odd"]))
done = at_once(lambda: P.mutate(write, "test") and None)
after = P.read().data
say(got=got, now=now[1], done=done[1], after=[after["locations"], after["exclude"]["dir_names"]])
''')
        for got, took in r["got"]:
            self.assertEqual(got, rows, r)
            self.assertLess(took, 8)
        self.assertLess(r["now"], 8)
        self.assertLess(r["done"], 30)
        self.assertEqual(r["after"], [rows, ["Odd"]], r)

    def forgotten(self, p):
        db = self.w.db()
        with db:
            db.execute("INSERT INTO forgotten(path, doc_id, at) VALUES (?, ?, ?)",
                       (str(p), "file:" + str(p), "2026-12-01T00:00:00+00:00"))
        db.close()

    def test_forget_by_its_exact_name(self):
        """It needs no disk; only the file 0.1.6 would read waits for the next collect, and the settings aren't held."""
        self.rows()
        r = self.child('''
P._has_old_form = lambda *a, **k: False
got = at_once(lambda: ask("forget", doc_id=dead + "/Sub/d.md"))
P.LOCK_WAIT = 1.0
with P._locked(P.read().path):                   # free, though a thread still waits
    held = [k[0] for k in I._WAITING]
say(got=got, held=held)
''')
        self.assertEqual((r["got"][0]["ok"], r["got"][0]["path"]), (True, str(self.dead / "Sub/d.md")), r)
        self.assertLess(r["got"][1], 20)
        self.assertEqual(r["held"], ["the settings for 0.1.6"])
        self.assertNotIn(str(self.dead / "Sub/d.md"), self.files())
        self.assertEqual([e["what"] for e in self.w.events("old_form_waits")], ["the settings for 0.1.6"])
        self.assertEqual(self.w.collect()[0], 0)


class TheFolderList(Drive):
    """The commands that show the list of folders, and the ones that change it."""
    HF = '''
import contextlib, io
from hayfind import cli, plan


def late():
    time.sleep(60)
    sys.__stderr__.write("still waiting after 60 s; asked %s" % asked)
    sys.__stderr__.flush()
    os._exit(97)


def hf(*args):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            rc = cli.main([str(a) for a in args])
        except SystemExit as e:
            rc = e.code
    return [rc, out.getvalue(), err.getvalue()]


def listed():
    """The folders as `locations` has them, before it writes its lines."""
    from hayfind import config, overview
    db = overview._index()
    r, there = overview.looked(config.load(), db)
    return overview.folders(r, db, there)


threading.Thread(target=late, daemon=True).start()
'''

    def shown(self):
        """`locations` and `status` in one child: (its lines, the folders by path, its lines, its facts, all)."""
        r = self.child(self.HF + '''
got = [hf("locations"), hf("status"), hf("status", "--json"), hf("status", "--no-scan")]
say(got=got, folders=listed())
''')
        self.assertEqual([(rc, err) for rc, _out, err in r["got"]], [(0, "")] * 4, r)
        outs = [out for _rc, out, _err in r["got"]]
        self.assertEqual(outs[1].count("can't be looked at now"), outs[3].count("can't be looked at now"))
        folders = {f["path"]: (f["state"], f["why"], f["count"]) for f in r["folders"]}
        return outs[0], folders, outs[1], json.loads(outs[2]), r

    def test_what_is_shown(self):
        """Each folder is asked about once. The silent one is said to be so, and nothing in it is looked at."""
        dead, out, live = str(self.dead), str(self.dead / "Out"), str(self.live)
        gone = str(self.home / "Gone")
        for prof, more in (("rows", (no(gone),)), ("roots", ())):
            with self.subTest(profile=prof):
                getattr(self, prof)(*more)
                text, folders, status, facts, r = self.shown()
                self.assertEqual(r["asked"], [dead])
                self.assertRegex(text, r"(?m)^  waiting +~/Dead +can't be looked at now\. "
                                       r"2 documents kept, not updated$")
                self.assertRegex(text, r"(?m)^  left out +~/Dead/Out +can't be looked at now$")
                self.assertRegex(text, r"(?m)^  indexed +~/Live +2 documents$")
                want = {live: ("indexed", None, 2), dead: ("waiting", "cant_tell", 2),
                        out: ("left_out", "cant_tell", None)}
                if more:
                    want[gone] = ("left_out", "gone", None)
                self.assertEqual(folders, want)
                self.assertEqual(facts["no_answer"], [dead, out])
                self.assertIn("\n~/Dead can't be looked at now, because a drive isn't answering. It stays as it is.\n",
                              status)
                self.assertEqual(facts.get("left_out_gone"), [gone] if more else None)
                self.assertEqual(facts.get("to_be_removed"), "unknown" if more else None)

    def test_a_folder_that_only_skips_or_names_is_named_too(self):
        """A drive holds every change of the list up when it has a folder the list only skips something in, or one that
        only names documents. So `status` says which one it is."""
        for more in ({"id_roots": [str(self.live)],
                      "locations": [yes(self.live), {"path": str(self.dead), "skip": ["*.x"]}]},
                     {"id_roots": [str(self.live), str(self.dead)], "locations": [yes(self.live)]}):
            with self.subTest(profile=more):
                self.w.profile(dict(more, contract_version=2))
                rc, res, err = self.w.collect("--all")
                self.assertEqual(rc, 0, (res, err[-2000:]))
                r = self.child(self.HF + "say(got=[hf('status'), hf('status', '--json')])")
                self.assertEqual([(rc, err) for rc, _out, err in r["got"]], [(0, "")] * 2, r)
                self.assertEqual(json.loads(r["got"][1][1])["no_answer"], [str(self.dead)])
                self.assertRegex(r["got"][0][1], r"(?m)^~/Dead can't be looked at now, because a drive isn't "
                                                 r"answering\. It stays as it is\.$")

    def test_the_settings_page(self):
        """`config` ends, asks once, and has the folders as `locations` has them."""
        for prof in ("rows", "roots"):
            with self.subTest(profile=prof):
                getattr(self, prof)()
                r = self.child(self.HF + '''
say(got=[hf("config"), hf("config", "--json", "--advanced")], listed=listed())
''')
                self.assertEqual([(rc, err) for rc, _out, err in r["got"]], [(0, "")] * 2, r)
                self.assertEqual(r["asked"], [str(self.dead)])
                page, facts = r["got"][0][1], json.loads(r["got"][1][1])
                self.assertRegex(page, r"(?m)^  waiting +~/Dead +can't be looked at now\. "
                                       r"2 documents kept, not updated$")
                self.assertRegex(page, r"(?m)^  left out +~/Dead/Out +can't be looked at now$")
                self.assertRegex(page, r"(?m)^  indexed +~/Live +2 documents$")
                self.assertEqual(facts["folders"], r["listed"])

    def why(self, *paths):
        """{path: (its answer, its rule, its reason, the second half of what is said)} of `config why`, and the child's
        whole answer."""
        r = self.child(self.HF + "say(got=[[hf('config', 'why', p, '--json'), hf('config', 'why', p)] for p in %r])"
                       % [str(p) for p in paths])
        out = {}
        for p, ((rc, facts, err), (rc2, text, err2)) in zip(paths, r["got"]):
            self.assertEqual((rc, err, rc2, err2), (0, "", 0, ""), p)
            facts = json.loads(facts)
            out[str(p)] = facts["answer"], facts["rule"], facts["reason"], " ".join(text.split()).split(": ", 1)[1]
        return out, r

    def test_why_a_place(self):
        """One on the silent drive, or whose link leads there, can't be told, whatever the text of the list says. Any
        other one is told as ever, and nothing on the silent drive is looked at for it."""
        self.write("Live/Marked/.hayfind-ignore", "Live/Marked/f.md", "Other/g.md", "Live/.hidden/h.md")
        silent = ("cant_tell", "cant_tell", "a drive isn't answering", "can't tell now. It can't be looked at now, "
                  "because a drive isn't answering. What hayfind has of it stays.")
        lost = [self.dead, self.dead / "c.md", self.dead / "Out", self.dead / "Out/e.md", self.live / "to-out",
                self.live / "to-out/e.md"]
        told = [self.live, self.live / "a.md", self.live / "Marked/f.md", self.live / ".hidden/h.md",
                self.home / "Other", self.home / ".ssh/id"]
        for prof in ("rows", "roots"):
            with self.subTest(profile=prof):
                getattr(self, prof)()
                before = {}                              # the same with the drive answering
                for p in told:
                    rc, out, err = self.w.run(CLI, "config", "why", str(p), "--json")
                    self.assertEqual((rc, err), (0, ""), p)
                    before[str(p)] = json.loads(out)
                self.assertEqual([before[str(p)]["rule"] for p in told],
                                 ["indexed", "indexed", "marker", "hidden", "no_row", "denied"])
                got, r = self.why(*lost + told)
                for p in lost:
                    self.assertEqual(got[str(p)], silent, p)
                for i, p in enumerate(told, len(lost)):
                    self.assertEqual(json.loads(r["got"][i][0][1]), before[str(p)], p)
                self.assertLessEqual(set(r["asked"]), {str(self.dead)})

    def test_why_a_place_that_a_silent_folder_may_decide_about(self):
        """A left-out folder that no index run has seen may be a link to anywhere, and one that a run has seen may lead
        to the very place."""
        later = "can't tell now. hayfind can't tell before the next index run whether it's left out."
        self.rows()
        self.w.profile({"contract_version": 2, "id_roots": [str(self.live)],
                        "locations": [yes(self.live), no(self.dead / "New")]})
        got, _r = self.why(self.live / "a.md", self.home / "Other", self.home / ".ssh/id")
        self.assertEqual(got[str(self.live / "a.md")][:2] + got[str(self.live / "a.md")][3:],
                         ("cant_tell", "cant_tell", later))
        self.assertEqual([got[str(self.home / x)][1] for x in ("Other", ".ssh/id")], ["no_row", "denied"])
        self.w.profile({"contract_version": 2, "id_roots": [str(self.live)],
                        "locations": [yes(self.live), yes(self.dead / "New")]})
        got, _r = self.why(self.home / "Other", self.home / ".ssh/id")        # what it may bring in, but not that
        self.assertEqual((got[str(self.home / "Other")][0], got[str(self.home / ".ssh/id")][1]),
                         ("cant_tell", "denied"))
        os.symlink(str(self.live / "Sub"), str(self.dead / "Way"))
        self.w.profile({"contract_version": 2, "id_roots": [str(self.live)],
                        "locations": [yes(self.live), no(self.dead / "Way")]})
        rc, res, err = self.w.collect("--all")
        self.assertEqual(rc, 0, (res, err[-2000:]))
        got, _r = self.why(self.live / "a.md", self.live / "Sub/b.md")
        self.assertEqual(got[str(self.live / "a.md")][0], "indexed")
        self.assertEqual(got[str(self.live / "Sub/b.md")][3], later)

    def test_doctor(self):
        """It ends, and with the code it had before: a silent folder is a finding. Each one has a row, hayfind's own
        readers aren't probed, and every other row is as it was."""
        step = "run `hayfind doctor` again when the drive answers, or after you've ejected it"
        for prof in ("rows", "roots"):
            with self.subTest(profile=prof):
                getattr(self, prof)()
                rc, out, err = self.w.run(CLI, "doctor", "--json")
                self.assertEqual(err, "")
                before = json.loads(out)["checks"]
                r = self.child(self.HF + "say(got=hf('doctor', '--json'))")
                self.assertEqual([r["got"][0], r["got"][2]], [rc, ""], r)
                self.assertEqual(r["asked"], [str(self.dead)])
                rows = json.loads(r["got"][1])["checks"]
                self.assertEqual([x for x in rows if x["id"] == "folders"], [
                    {"level": "warn", "id": "folders", "hint": step, "message":
                     "%s can't be looked at now, because a drive isn't answering. It stays as it is." % p}
                    for p in (self.dead, self.dead / "Out")])
                self.assertEqual([x for x in before if x["id"] == "folders"], [])
                readers = {x["id"]: x for x in rows if x["id"].startswith("reader.")}
                self.assertLessEqual({"reader." + n for n in ("file", "note", "reminder", "convo")}, set(readers))
                for x in readers.values():
                    if x["message"].startswith(("off in the profile", "no probe")):
                        continue
                    self.assertRegex(x["message"], r"\Anot probed: the drive of one of your folders isn't answering "
                                                   r"\(needs [^()]+\)\Z")
                    self.assertEqual((x["level"], x["hint"]), ("warn", step))
                self.assertTrue(readers["reader.file"]["message"].startswith("not probed"))

                def rest(checks):
                    return [x for x in checks if x["id"] != "folders" and not x["id"].startswith("reader.")]
                self.assertEqual(rest(rows), rest(before))

    # A volume of macOS's knows no letter case, so the silent folder in capitals doesn't answer either.
    ANY_LETTERS = '''
import unicodedata
as_written = reached


def plain(p):
    return unicodedata.normalize("NFC", os.fsdecode(p)).casefold()


def reached(p):
    if isinstance(p, (str, bytes, os.PathLike)) and (plain(p) + "/").startswith(plain(dead) + "/"):
        p = dead
    return as_written(p)
'''

    def links(self):
        """Two links to a silent drive with invented names, one listed and one left out: (the first, the second, a
        profile in each list form)."""
        way, self.dead = self.home / "Zephyr\u00fcn. Kiste", Path(self.tmp) / "Brombeer. Fach"
        self.write("Live/a.md")
        for p in (self.dead / "c.md", self.dead / "Moosgr\u00fcn. Heft/d.md"):
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(TEXT, encoding="utf-8")
        os.symlink(str(self.dead), str(way))
        aside = self.home / "Pflaum\u00e9. Zwick"        # left out: a link to another folder on the drive
        os.symlink(str(self.dead / "Moosgr\u00fcn. Heft"), str(aside))
        return way, aside, ({"contract_version": 2, "id_roots": [str(self.live)],
                             "locations": [yes(self.live), yes(way), no(aside)]},
                            {"roots": [str(self.live), str(way)], "exclude": {"paths": [str(aside)]}})

    def shared(self, lines, *more):
        """`doctor --share` beside the silent drive, with these alerts in the log. Written past sys.stdout, which is
        closed afterwards."""
        logs = self.w.state / "logs"
        logs.mkdir(exist_ok=True)
        (logs / "events-2026-11.jsonl").write_text("".join(json.dumps(x) + "\n" for x in lines))
        rc, out, err = self.w.run(self.script(self.HF + self.ANY_LETTERS + "os._exit(cli.main(%r))"
                                              % (["doctor", "--share"] + list(more))))
        self.assertIn(rc, (0, 3), err[-2000:])
        self.assertEqual(err, "")
        plain = unicodedata.normalize("NFC", out).casefold()
        self.assertEqual([n for n in ("zephyr", "kiste", "brombeer", "fach", "moos", "heft", "pflaum", "zwick")
                          if n in plain], [], out)
        self.assertNotIn("the report couldn't be cleaned", out)
        return out

    def test_a_shared_report_never_names_a_silent_folder(self):
        """Neither as the list has it nor as the last index run found that it leads, in capitals or not, composed or
        not; and where a name with a space may go on, or may not, nobody can say it now, so the text is left out."""
        way, aside, profiles = self.links()
        inside = "Moosgr\u00fcn. Heft/d.md"
        said = ("%s can't be read", "it failed at %s", "%s: no answer. Try later", "'%s' can't be read",
                # The last three go on in the folder; what ends at a quote may be the start of a longer name.
                "%s/{} can't be read", 'no answer from %s/{}"x" today', 'no answer from %s/zwick"heft" today')
        for prof in profiles:
            with self.subTest(profile=sorted(prof)):
                self.w.profile(prof)
                rc, res, err = self.w.collect("--all")
                self.assertEqual(rc, 0, (res, err[-2000:]))
                lines = []
                for folder in (str(way), "~/" + way.name, str(self.dead), str(aside), "~/" + aside.name):
                    head, name = os.path.split(folder)
                    for spelt in (folder, unicodedata.normalize("NFD", folder), head + "/" + name.upper()):
                        for form in said:
                            text = (form % spelt).replace("{}", inside)
                            lines += [{"kind": "alert", "backend": "log", "subject": "hayfind: " + a, "result": b}
                                      for a, b in ((text, "sent"), ("no index", text))]
                for more in ([], ["--json"]):
                    out = self.shared(lines, *more)
                    self.assertIn("~/<path> can't be looked at now, because a drive isn't answering. It stays as it "
                                  "is.", out)
                    self.assertIn("not probed: the drive of one of your folders isn't answering (needs ", out)
                got = json.loads(out)
                subjects = {x["subject"] for x in got["alerts"]["subjects"]}
                self.assertIn("hayfind: ~/<path> can't be read", subjects)       # the text stays where it is settled
                self.assertIn("hayfind: <text>", subjects)
                self.assertEqual("page" in got, "locations" in prof)

    def test_a_shared_report_keeps_what_is_said_of_a_silent_folder(self):
        """The folder's own name, whole, is known in any letters, and so is the place it leads to. What stands after it
        stays then, and nothing has to be asked."""
        way, aside, profiles = self.links()
        leads = self.dead / "Moosgr\u00fcn. Heft"
        for prof in profiles:
            self.w.profile(prof)
            rc, res, err = self.w.collect("--all")
            self.assertEqual(rc, 0, (res, err[-2000:]))
            here, there = (str(way), "~/" + way.name, str(aside), "~/" + aside.name), (str(self.dead), str(leads))
            lines = [{"kind": "alert", "backend": "log", "result": "sent", "subject": "hayfind: '%s' can't be read" % p}
                     for folder in here + there
                     for p in (folder, "/".join([os.path.dirname(folder), os.path.basename(folder).upper()]))]
            with self.subTest(profile=sorted(prof)):
                said = json.loads(self.shared(lines, "--json"))["alerts"]["subjects"]
                self.assertEqual({x["subject"]: x["count"] for x in said},
                                 {"hayfind: '~/<path>' can't be read": 8, "hayfind: '<path>' can't be read": 4})

    def test_with_every_drive_answering(self):
        """What the rules that ask the disk say, and no word of a drive."""
        for prof in ("rows", "roots"):
            with self.subTest(profile=prof):
                getattr(self, prof)()
                r = self.child(self.HF + '''
dead = "/nowhere"
from hayfind import config, overview
db = C.open_index(readonly=True)
want = overview.folders(overview.rules(config.load()), db)
db.close()
say(want=want, listed=listed(), got=[hf("locations"), hf("status", "--json"), hf("status")])
''')
                self.assertEqual([(rc, err) for rc, _out, err in r["got"]], [(0, "")] * 3, r)
                self.assertEqual(r["listed"], r["want"])
                self.assertEqual({f["state"] for f in r["want"] if f["path"] != str(self.dead / "Out")}, {"indexed"})
                self.assertNotIn("no_answer", json.loads(r["got"][1][1]))
                self.assertNotIn("looked at now", r["got"][0][1] + r["got"][2][1])

    def test_nothing_is_called_indexed_that_the_disk_could_refuse(self):
        """Beside a silent drive the list is told by the text. A link, a silent folder or a marker file no index run
        has seen would read as indexed then."""
        self.rows()
        link, new = self.home / "Link", self.home / "New"
        os.symlink(str(self.dead), str(link))
        self.write("New/a.md", "New/.hayfind-ignore")
        self.w.profile({"contract_version": 2, "id_roots": [str(self.live)],
                        "locations": [yes(self.live), yes(link), yes(new), yes(self.home / "Away"), yes(self.dead)]})
        text, folders, _status, facts, _r = self.shown()
        self.assertEqual({p[len(str(self.home)) + 1:]: f[:2] for p, f in folders.items()},
                         {"Live": ("indexed", None), "Link": ("waiting", "cant_tell"), "New": ("waiting", "not_looked"),
                          "Away": ("not_found", None), "Dead": ("waiting", "cant_tell")})
        self.assertRegex(text, r"(?m)^  waiting +~/New +hayfind can't tell before the next index run "
                               r"whether it's left out$")
        self.assertEqual(facts["no_answer"], [str(link), str(self.dead)])

    def test_the_list_cant_change(self):
        fresh = self.home / "Fresh"
        fresh.mkdir()
        for prof in ("rows", "roots"):
            with self.subTest(profile=prof):
                getattr(self, prof)()
                commands = [("locations", "add", fresh), ("locations", "add", fresh, "--apply"),
                            ("locations", "add", self.dead), ("locations", "include", fresh),
                            ("locations", "remove", self.dead),
                            ("locations", "set", self.dead, "skip=*.x"), ("locations", "move", self.live, fresh),
                            ("exclude", fresh), ("exclude", "--name", "*.tmp"),
                            ("exclude", "--name", "*.tmp", "--apply")]
                if prof == "rows":                       # a change to take back, and a prepared one
                    rc, _out, err = self.w.run(CLI, "exclude", "--name", "*.bak", "--apply")
                    self.assertEqual(rc, 0, err)
                    p = Path(self.tmp) / "prepare.py"
                    p.write_text("import sys\nsys.path.insert(0, %r)\nfrom hayfind import plan\n"
                                 "print(plan.prepare([plan.put_row(%r, True)], 'Claude')[0])\n"
                                 % (str(SRC), str(fresh)))
                    rc, ident, err = self.w.run(str(p))
                    self.assertEqual(rc, 0, err)
                    commands += [("config", "undo"), ("config", "apply", ident.strip())]
                before = self.w.profile_path.read_bytes()
                r = self.child(self.HF + "say(later=plan.LATER, got=[hf(*a) for a in %r])" % [
                    [str(a) for a in args] for args in commands])
                for args, (rc, out, err) in zip(commands, r["got"]):
                    self.assertEqual((rc, out, err), (5, "", "hayfind: %s\n" % r["later"]), args)
                self.assertEqual(r["asked"], [str(self.dead)])
                self.assertEqual(self.w.profile_path.read_bytes(), before)

    def test_setup_with_a_folder(self):
        """`setup --root` ends, with the drive of a listed folder silent, or of a left-out one, or of the folder
        itself, also with no settings yet. Nothing is made or changed."""
        fresh = self.home / "Fresh"
        fresh.mkdir()
        for prof in ("rows", "roots", None):
            with self.subTest(profile=prof):
                if prof:
                    getattr(self, prof)()
                before, there = self.w.profile_path.read_bytes(), sorted(os.listdir(str(self.w.state)))
                r = self.child(self.HF + """
os.chdir(%r)
if not %r:                                               # setup looks for them at their usual place, and finds none
    del os.environ["HAYFIND_PROFILE"]
say(later=plan.LATER, now=plan.NOT_NOW %% "~/Dead/Sub", got=[hf("setup", "--root", p, *more) for p, *more in (
    [%r, "--plan"], [%r, "--plan"], [dead + "/Sub", "--plan"], [dead + "/Sub"], ["Dead/Sub"])])
""" % (str(self.home), prof, str(fresh), str(self.live)))
                no_ = [3, "", "hayfind setup: %s\n" % r["later" if prof else "now"]]
                self.assertEqual(r["got"][2:], [no_] * 3, r)
                if prof:
                    self.assertEqual(r["got"][:2], [no_] * 2, r)
                else:
                    self.assertEqual([(rc, err) for rc, _out, err in r["got"][:2]], [(0, "")] * 2, r)
                self.assertEqual(self.w.profile_path.read_bytes(), before)
                self.assertEqual(sorted(os.listdir(str(self.w.state))), there)

    def test_what_can_change_beside_it(self):
        """The list, when the silent drive holds none of its folders, but not to take one in; and a setting that has
        nothing to do with folders, without a look."""
        self.w.profile({"contract_version": 2, "id_roots": [str(self.live)], "locations": [yes(self.live)]})
        rc, res, err = self.w.collect("--all")
        self.assertEqual(rc, 0, (res, err[-2000:]))
        (self.home / "Fresh").mkdir()
        r = self.child(self.HF + "say(got=[hf('locations', 'add', %r), hf('locations', 'add', dead + '/Sub'), "
                                 "hf('exclude', dead + '/Sub')])" % str(self.home / "Fresh"))
        self.assertEqual((r["got"][0][0], r["got"][0][2]), (0, ""), r)
        for rc, _out, err in r["got"][1:]:
            self.assertEqual((rc, err), (5, "hayfind: hayfind can't look at ~/Dead/Sub now. Nothing was changed.\n"), r)
        self.rows()
        r = self.child(self.HF + "say(got=hf('config', 'set', 'schedule.night=01:00-02:00'))")
        self.assertEqual((r["got"][0], r["got"][2], r["asked"]), (0, "", []), r)

    def chats(self, prof):
        """The folders, and three conversations, one of them expired."""
        projects = Path(self.tmp) / "projects"
        for i in range(1, 4):
            transcript(projects, "-garden", "%d1111111-bbbb-4c2d-9e3f-000000000001" % i, "quokkalantern")
        readers = {"readers": {"convo": {"projects": str(projects)}}}
        plain = self.w.profile
        with mock.patch.object(self.w, "profile", lambda d: plain(dict(d, **readers))):
            getattr(self, prof)()
        os.unlink(str(projects / "-garden/11111111-bbbb-4c2d-9e3f-000000000001.jsonl"))

    def test_an_app_is_switched_beside_it(self):
        """Nobody waits for a drive to switch off the reading of conversations. The count is the whole one, deleting is
        still a question of its own, and a yes to it is carried out by the next index run that finds the drive."""
        for prof in ("rows", "roots"):
            with self.subTest(profile=prof):
                self.chats(prof)
                had = self.w.docs()
                self.assertEqual(sum(d.startswith("convo:") for d in had), 3, had)
                r = self.child(self.HF + """
took, got = [], []
for a in (["apps"], ["apps", "off", "chats"], ["apps", "off", "chats", "--apply"], ["apps", "off", "chats"],
          ["apps", "on", "chats"], ["apps", "on", "chats", "--apply"], ["apps", "on", "notes", "--apply"]):
    g, t = at_once(lambda: hf(*a))
    got.append(g)
    took.append(t)
say(got=got, took=took)
""")
                self.assertEqual([(rc, err) for rc, _out, err in r["got"]], [(0, "")] * 7, r)
                self.assertLess(max(r["took"]), 12, r)
                out = [out for _rc, out, _err in r["got"]]
                self.assertIn("searches stop finding 3 conversations", out[1])
                self.assertIn("Done.", out[2])
                self.assertIn("Nothing was deleted, because there is no terminal to ask in.", out[2])
                self.assertIn("hayfind keeps the 3 conversations, hidden.", out[3])
                self.assertIn("3 conversations", out[4])
                self.assertIn("Done.", out[5])
                data = json.loads(self.w.profile_path.read_text(encoding="utf-8"))
                self.assertEqual(data["sources"], {"claude_transcripts": True, "apple_notes": True})
                self.assertEqual(self.w.docs(), had)
                r = self.child(self.HF + """
class Yes(object):
    def __init__(self, refusal):
        pass

    __enter__ = lambda self: self
    __exit__ = lambda self, *a: None
    show = lambda self, text: None
    ask = lambda self, text, stop=False: True


plan.Terminal = Yes
got, took = at_once(lambda: hf("apps", "off", "chats", "--apply"))
say(got=got, took=took)
""")
                self.assertEqual((r["got"][0], r["got"][2]), (0, ""), r)
                self.assertLess(r["took"], 12, r)
                self.assertIn("They aren't deleted yet. The next index run does it, and until then they stay hidden.",
                              r["got"][1])
                self.assertEqual(self.w.docs(), had)
                self.w.collect("--all")
                self.assertEqual(self.w.docs(), [d for d in had if not d.startswith("convo:")])

    def test_the_conversations_on_the_silent_drive(self):
        """Then nobody can say which of them exist only in the index: the app is off all the same, and nothing is
        asked."""
        self.chats("rows")
        data = json.loads(self.w.profile_path.read_text(encoding="utf-8"))
        shutil.move(str(Path(self.tmp) / "projects"), str(self.dead / "projects"))
        data["readers"]["convo"]["projects"] = str(self.dead / "projects")
        self.w.profile(data)
        r = self.child(self.HF + "say(got=hf('apps', 'off', 'chats', '--apply'))")
        self.assertEqual(r["got"][0], 5, r)
        said = r["got"][2]
        self.assertIn(" are off. hayfind can't ask about deleting what it has from there now, because the drive with "
                      "%s isn't answering. Run this again when it answers: hayfind apps off chats" % (
                          "~/Dead/projects"), said)
        self.assertNotIn("The index can't be read", said)
        data = json.loads(self.w.profile_path.read_text(encoding="utf-8"))
        self.assertIs(data["sources"]["claude_transcripts"], False)
        self.assertEqual(sum(d.startswith("convo:") for d in self.w.docs()), 3)

    def test_the_file_for_016_beside_it(self):
        """A change of another setting is in it at once, with the folders as they were written there last. One that was
        made from another list, or from another key that may say where documents are, one that can't be read as a whole
        and none at all stay as they are. The next index run that finds the drive makes it whole."""
        self.rows()
        form, of = self.w.state / "profile-for-0.1.6.json", self.w.state / "settings" / "for-0.1.6.json"
        whole, profile = form.read_bytes(), self.w.profile_path.read_bytes()
        was = json.loads(whole)
        off = ["config", "set", "sources.claude_transcripts=off", "--apply"]
        never = ["config", "set", "schedule.big=never", "--apply"]
        night = ["config", "set", "schedule.big=night", "--apply"]

        def change(*commands):
            r = self.child(self.HF + "say(got=[hf(*a) for a in %r])" % (list(commands),))
            self.assertEqual([(rc, err) for rc, _out, err in r["got"]], [(0, "")] * len(commands), r)
        change(off, night, never, ["config", "set", "sources.apple_notes=on", "--apply"])
        now = json.loads(form.read_bytes())
        self.assertEqual((now["roots"], now["exclude"]), (was["roots"], was["exclude"]))    # Notes: only the disk knows
        self.assertEqual((now["contract_version"], now["schedule"]["policy"]), (1, "light"))
        self.assertEqual(now["sources"], {"claude_transcripts": False, "apple_notes": False})
        mark, had = now["going_back"], was["going_back"]
        self.assertEqual(mark["only_old"], dict(had["only_old"], **{"sources.apple_notes": False}))
        self.assertEqual(mark["wrote"], dict(had["wrote"], **{
            "schedule.policy": "light", "sources.apple_notes": False}))
        self.assertEqual(mark["back"], dict(had["back"], **{"sources.apple_notes": True}))
        self.assertEqual(mark["forgotten"], had["forgotten"])
        self.assertNotEqual(mark["id"], had["id"])
        self.assertIsNone(json.loads(of.read_bytes())["profile"])
        self.w.collect()
        made = json.loads(form.read_bytes())
        self.assertIs(made["sources"]["apple_notes"], True)
        self.assertNotIn("sources.apple_notes", made["going_back"]["wrote"])
        self.assertIsNotNone(json.loads(of.read_bytes())["profile"])

        def other(**mark):
            return json.dumps(dict(was, going_back=dict(was["going_back"], **mark))).encode("utf-8")
        back = was["going_back"]["back"]

        def keys(**more):
            return json.dumps(dict(was, **more)).encode("utf-8")
        for name, blob in (
                ("another list", other(back=dict(back, locations=back["locations"][:2]))),
                ("another naming list", other(back=dict(back, id_roots=[str(self.dead)]))),
                ("other patterns", other(back=dict(back, **{"exclude.patterns": ["*.log"]}))),
                ("the older folders", other(back=dict(back, roots=[str(self.dead)]))),
                ("the older exclusions", other(back=dict(back, **{"exclude.paths": [str(self.live / "Sub")]}))),
                ("another place of the conversations", keys(readers={"convo": {"projects": "~/Chats"}})),
                ("another plug-in", keys(plugin_paths=["~/Plug-ins"])),
                ("a key nobody knows", keys(kept_by_me=1)),
                ("other folder names", keys(exclude=dict(was["exclude"], dir_names=["scrap"]))),
                ("cut off", whole[:-40]), ("not an object", b"[]"),
                ("no mark", json.dumps({k: v for k, v in was.items() if k != "going_back"}).encode("utf-8")),
                ("half a mark", other(wrote={"roots": was["roots"]})),
                ("changed by hand", json.dumps(dict(was, roots=was["roots"][:1])).encode("utf-8")),
                ("another marker file", keys(exclude=dict(was["exclude"], marker_file=".x"))),
                ("none", None)):
            with self.subTest(in_place=name):
                self.w.profile_path.write_bytes(profile)
                if blob is None:
                    form.unlink()
                else:
                    form.write_bytes(blob)
                change(never)
                self.assertEqual(form.read_bytes() if form.exists() else None, blob)

    def test_a_drive_that_was_ejected_is_in_nobodys_way(self):
        fresh = self.home / "Fresh"
        fresh.mkdir()
        for prof in ("rows", "roots"):
            with self.subTest(profile=prof):
                self.write("Dead/c.md", "Dead/Sub/d.md", "Dead/Out/e.md")
                getattr(self, prof)()
                shutil.rmtree(str(self.dead))
                for args in (("locations", "add", fresh), ("exclude", fresh)):
                    rc, out, err = self.w.run(CLI, *args)
                    self.assertEqual((rc, err), (0, ""), args)
                    self.assertTrue(out.startswith("Nothing has changed yet."), out)

    def test_a_place_the_guard_refuses_by_its_name_isnt_looked_at(self):
        r = self.child('''
seen = []
P._there = lambda p: seen.append(p) or False
home = os.path.dirname(dead)
got = [P.Looks().there(home + x) for x in ("/.ssh", "/.ssh/more/deep", "/Gone")]
say(got=got, seen=seen, home=home)
''')
        self.assertEqual((r["got"], r["seen"]), ([True, True, False], [r["home"], r["home"], r["home"] + "/Gone"]))


class TheIndexJob(Drive):
    """A collect in the child, with the folder failing as the system says it when it gives up on a drive."""

    def run_it(self, code):
        return self.child(code + '''
import contextlib, io
out = io.StringIO()
with contextlib.redirect_stdout(out):
    rc = collect.main(["--json", "--all"])
res = json.loads([l for l in out.getvalue().splitlines() if l.startswith("{")][-1])
say(rc=rc, deleted=res.get("docs_deleted", 0))
''')

    def check(self, code):
        for prof in ("rows", "roots"):
            getattr(self, prof)()
            before = self.files()
            for no_ in (errno.ETIMEDOUT, errno.EIO, errno.ESTALE, errno.EHOSTDOWN):
                with self.subTest(profile=prof, error=os.strerror(no_)):
                    r = self.run_it(code % no_)
                    self.assertTrue(r["asked"], "the folder was never asked for")
                    self.assertEqual((r["deleted"], self.files()), (0, before), r)

    def test_a_folder_that_fails_at_its_top(self):
        self.check("failing.append(%d)\n")

    def test_a_folder_that_fails_below_its_top(self):
        self.check("failing.append(%d)\ndead += '/Sub'\n")

    def test_a_folder_that_fails_while_it_is_listed(self):
        self.check('''
no_ = %d
inner = os.scandir


class Half(object):
    def __init__(self, it):
        self.it, self.n = it, 0

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.it.close()

    def close(self):
        self.it.close()

    def __iter__(self):
        return self

    def __next__(self):
        self.n += 1
        if self.n > 1:
            raise OSError(no_, os.strerror(no_))
        return next(self.it)


def half(p="."):
    where = p
    if isinstance(p, int):
        import fcntl
        where = fcntl.fcntl(p, 50, bytes(1024)).split(b"\\0")[0].decode()
    if where.startswith(dead):
        asked.append(where)
        return Half(real["scandir"](p))
    return inner(p)


os.scandir = half
half_list = os.listdir
def listed(p="."):
    if not isinstance(p, int) and str(p).startswith(dead):
        asked.append(str(p))
        raise OSError(no_, os.strerror(no_))
    return half_list(p)
os.listdir = listed
dead_was, reached_was = dead, reached
reached.__globals__["reached"] = lambda p: None
''')

    # The disk doesn't say whether the folder below(p) holds a browser's profile: for `times` looks, or ever, after
    # `first` that it answered.
    MARKERS = '''
names, below, no_, times, first, plain, looks = %r, %r, %d, %r, %d, os.lstat, [0]
def lstat(p, *a, **k):
    if isinstance(p, str) and os.path.basename(p) in names and (os.path.dirname(p) + "/").startswith(below + "/"):
        looks[0] += 1
        asked.append(p)
        if looks[0] > first and (times is None or looks[0] <= first + times):
            raise OSError(no_, os.strerror(no_), p)
    return plain(p, *a, **k)
os.lstat = lstat
'''

    def test_when_the_disk_doesnt_say_whether_it_is_a_browser_profile(self):
        """Nothing in such a folder is read, a link into it included, and what is in the index already stays as it was,
        until a run that can tell."""
        names = sorted(denylist.BROWSER_PROFILE_MARKERS)
        self.write("Live/Prof/in/f.md", "Live/Prof/g.md")
        (self.live / "Prof" / names[0]).write_text("x")
        os.symlink("Prof/in/f.md", str(self.live / "f-link.md"))
        shutil.rmtree(str(self.dead))
        self.dead.mkdir()
        known = ["Sub/b.md", "a.md"]
        told = "SELECT doc_id, content_hash FROM documents ORDER BY doc_id"
        for prof, data in (("rows", {"contract_version": 2, "id_roots": [str(self.live)],
                                     "locations": [yes(self.live)]}), ("roots", {"roots": [str(self.live)]})):
            self.w.profile(data)
            self.assertEqual(self.w.collect("--all")[0], 0)
            for no_ in (errno.EIO, errno.ETIMEDOUT, errno.EACCES, errno.EDEADLK):
                for times in (None, 1, 2, 5):
                    with self.subTest(profile=prof, error=os.strerror(no_), times=times):
                        r = self.run_it(self.MARKERS % (names, str(self.live / "Prof"), no_, times, 0))
                        self.assertTrue(r["asked"])
                        self.assertEqual((r["deleted"], self.files()), (0, known), r)
                with self.subTest("in the index", profile=prof, error=os.strerror(no_)):
                    (self.live / "Sub/b.md").write_text("Another text, " + os.strerror(no_) + prof + "\n")
                    before = self.w.db().execute(told).fetchall()
                    r = self.run_it(self.MARKERS % (names, str(self.live / "Sub"), no_, None, 0))
                    self.assertTrue(r["asked"])
                    self.assertEqual((r["deleted"], self.w.db().execute(told).fetchall()), (0, before), r)
                    self.assertEqual((self.run_it("")["deleted"], self.files()), (0, known))
                    self.assertNotEqual(self.w.db().execute(told).fetchall(), before)

    def test_a_document_stays_whichever_look_for_a_browser_profile_fails(self):
        """One failure at a time, at every look a run takes: in a folder, in one that a link leads to, and in the
        folder of the settings itself."""
        names = sorted(denylist.BROWSER_PROFILE_MARKERS)
        self.write("Live/notes/n.md")
        os.symlink("notes/n.md", str(self.live / "n-link.md"))
        shutil.rmtree(str(self.dead))
        self.dead.mkdir()
        for prof, data in (("rows", {"contract_version": 2, "id_roots": [str(self.live)],
                                     "locations": [yes(self.live)]}), ("roots", {"roots": [str(self.live)]})):
            self.w.profile(data)
            self.assertEqual(self.w.collect("--all")[0], 0)
            known = self.files()
            self.assertIn("n-link.md", known)
            for below in ("Sub", "notes", ""):
                where = str(self.live / below) if below else str(self.live)
                first = 0
                while first < 200:
                    r = self.run_it(self.MARKERS % (names, where, errno.EIO, len(names), first))
                    with self.subTest(profile=prof, below=below, first=first):
                        self.assertEqual((r["deleted"], self.files()), (0, known), r)
                        self.assertIn(r["rc"], (0,) if below else (0, 6), r)     # 6: its only folder can't be read
                    if len(r["asked"]) <= first:
                        break
                    first += len(names)
                self.assertGreater(first, 0)

    # A folder that is a drive's own top, as far as the files reader can tell: `there` while it's mounted.
    MOUNTED = '''
from hayfind.readers import files
there, plain = %r, files._Drives.drive
files._Drives.drive = staticmethod(lambda p: (77 if there else 0) if p == dead and os.path.isdir(p) else plain(p))
real["open"] = lambda *a, **k: None
real["close"] = lambda fd: None
'''

    def test_a_drive_that_was_taken_away(self):
        """An empty folder where it was, for as many runs as it takes; a folder that never was a drive's, or the drive
        itself once it's empty, loses its documents as ever."""
        for prof in ("rows", "roots"):
            for was, now, inside, stays in ((True, False, None, True), (True, False, ".DS_Store", True),
                                            (True, False, "new.md", False), (True, True, None, False),
                                            (False, False, None, False)):
                with self.subTest(profile=prof, was=was, now=now, inside=inside):
                    self.write("Dead/c.md", "Dead/Sub/d.md", "Dead/Out/e.md")
                    getattr(self, prof)()
                    before = self.files()
                    self.assertEqual(self.run_it(self.MOUNTED % was)["deleted"], 0)
                    shutil.rmtree(str(self.dead))
                    self.dead.mkdir()
                    if inside:
                        self.write("Dead/" + inside)
                    for _ in range(3):
                        r = self.run_it(self.MOUNTED % now)
                        gone = [f for f in before if f not in self.files()]
                        self.assertEqual(gone, [] if stays else before[:2], r)
                    shutil.rmtree(str(self.dead))

    def test_a_folder_that_was_gone_and_is_back_empty(self):
        """macOS may take the folder it was mounted on away too, and somebody makes an empty one there."""
        for prof in ("rows", "roots"):
            with self.subTest(profile=prof):
                self.write("Dead/c.md", "Dead/Sub/d.md", "Dead/Out/e.md")
                getattr(self, prof)()
                before = self.files()
                self.run_it(self.MOUNTED % True)
                shutil.rmtree(str(self.dead))
                for step in ("gone", "gone", "empty", "empty"):
                    if step == "empty":
                        self.dead.mkdir(exist_ok=True)
                    self.assertEqual((self.run_it(self.MOUNTED % False)["deleted"], self.files()), (0, before), step)
                self.dead.rmdir()

    def test_a_folder_whose_drive_was_taken_away_is_called_missing(self):
        """An empty one as one that is gone: by the alert, `status`, the folder list and doctor. Not once it's a folder
        in use again, or the drive is back."""
        live, dead = str(self.live), str(self.dead)
        rows = {"contract_version": 2, "id_roots": [live], "locations": [yes(live), yes(dead)]}
        inside = {"contract_version": 2, "id_roots": [live], "locations": [yes(str(self.home)), yes(dead)]}
        for name, prof, alone in (("rows", rows, False), ("roots", {"roots": [live, dead]}, False),
                                  ("the only root", {"roots": [dead]}, True), ("in a listed one", inside, False)):
            with self.subTest(name):
                shutil.rmtree(dead, True)                # with setUp's left-out folder
                self.write("Dead/c.md", "Dead/Sub/d.md")
                self.w.profile(prof)
                self.assertEqual(self.w.collect("--all")[0], 0)
                before = self.files()
                self.run_it(self.MOUNTED % True)
                shutil.rmtree(dead)
                self.dead.mkdir()
                for there, words in ((False, True), (True, False)):
                    if there:
                        self.write("Dead/c.md", "Dead/Sub/d.md")
                    n = len(self.w.events("alert"))
                    r = self.child(self.MOUNTED % there + self.STATES)
                    self.assertEqual((r["deleted"], self.files()), (0, before), r)
                    self.assertEqual(r["states"][dead], "missing" if words else "ok", r)
                    self.assertEqual(r["shown"][dead], "not_found" if words else "indexed", r)
                    self.assertEqual("isn't there" in r["doctor"] or "none of your folders is there" in r["doctor"],
                                     words, r)
                    said = [e["alert"] for e in self.w.events("alert")[n:] if "alert" in e]
                    self.assertEqual(said, ([] if not words else ["permission"] if alone else ["root-missing"]), r)
                shutil.rmtree(dead)

    STATES = '''
import contextlib, io
from hayfind import doctor, overview
out = io.StringIO()
with contextlib.redirect_stdout(out):
    rc = collect.main(["--json", "--all"])
res = json.loads([l for l in out.getvalue().splitlines() if l.startswith("{")][-1])
db = C.open_index(readonly=True)
rep = doctor.Report()
doctor.check_readers(rep, C, True, str(C.P.index_db))
say(rc=rc, deleted=res.get("docs_deleted", 0),
    states=dict(db.execute("SELECT path, state FROM folder_states").fetchall()),
    shown={f["path"]: f["state"] for f in overview.folders(C.rules(), db)},
    doctor=json.dumps([x for x in rep.rows if "file" in str(x)], default=str))
'''

    def test_a_plug_ins_folder(self):
        """The same for the places a plug-in names: an empty folder where a drive was, or none, takes none of its
        documents but what the person leaves out meanwhile, and an alert says so after three runs."""
        plugin = self.w.base / "plug-ins"
        write_plugin(plugin)
        out = str(self.dead / "Sub")
        for was, now, there, stays in ((True, False, True, True), (True, None, False, True),
                                       (False, False, True, False), (True, True, True, False)):
            with self.subTest(was=was, now=now, there=there):
                self.write("Dead/x.txt", "Dead/Sub/y.txt")
                prof = {"roots": [str(self.live)], "plugin_paths": [str(plugin)],
                        "readers": {"textdir": {"root": str(self.dead)}}}
                self.w.profile(prof)
                self.run_it(self.MOUNTED % was)
                held = [d for d in self.w.docs() if d.startswith("textdir:")]
                self.assertEqual(held, ["textdir:Sub/y.txt", "textdir:x.txt"])
                shutil.rmtree(str(self.dead))
                if there:
                    self.dead.mkdir()
                n = len(self.w.events("alert"))
                for _ in range(3):
                    r = self.run_it(self.MOUNTED % now)
                    self.assertEqual([d for d in self.w.docs() if d.startswith("textdir:")], held if stays else [], r)
                said = [e.get("alert") for e in self.w.events("alert")[n:]]
                self.assertEqual("unlisted" in said, stays, said)
                self.w.profile(dict(prof, exclude={"paths": [out]}))
                r = self.run_it(self.MOUNTED % now)
                self.assertEqual([d for d in self.w.docs() if d.startswith("textdir:")], held[1:] if stays else [], r)
                shutil.rmtree(str(self.dead), True)

    def test_a_plug_ins_folder_whose_disk_doesnt_say_what_it_is(self):
        """Whether it's a browser's profile: the other sources are read all the same, and its documents stay."""
        plugin = self.w.base / "plug-ins"
        write_plugin(plugin)
        self.write("Texts/x.txt")
        self.w.profile({"roots": [str(self.live)], "plugin_paths": [str(plugin)],
                        "readers": {"textdir": {"root": str(self.home / "Texts")}}})
        self.assertEqual(self.w.collect("--all")[0], 0)
        self.write("Live/new.md")
        names = sorted(denylist.BROWSER_PROFILE_MARKERS)
        r = self.run_it(self.MARKERS % (names, str(self.home / "Texts"), errno.EIO, None, 0))
        docs = self.w.docs()
        self.assertTrue({"file:new.md", "textdir:x.txt"} <= set(docs), (r, docs))

    def test_a_plug_ins_drive_taken_away_while_it_is_read(self):
        plugin = self.w.base / "plug-ins"
        write_plugin(plugin)
        self.write("Dead/x.txt")
        self.w.profile({"roots": [str(self.live)], "plugin_paths": [str(plugin)],
                        "readers": {"textdir": {"root": str(self.dead)}}})
        self.run_it(self.MOUNTED % True)
        r = self.run_it(self.MOUNTED % True + '''
import shutil
scan = collect._scan_module
def gone(db, mod, srcs, *a):
    global there
    if there and "textdir" in srcs:
        shutil.rmtree(dead)
        os.mkdir(dead)
        there = False
    return scan(db, mod, srcs, *a)
collect._scan_module = gone
''')
        self.assertFalse(os.listdir(str(self.dead)))
        self.assertEqual([d for d in self.w.docs() if d.startswith("textdir:")], ["textdir:x.txt"], r)

    def test_the_folder_of_the_conversations(self):
        """An empty one is a missing one: they stay, drive or not."""
        projects = self.w.base / "projects"
        ids = ["11111111-aaaa-48fd-8259-cff8cfb74f00", "22222222-aaaa-4a1c-868d-b10f2f2678dc"]
        for sid in ids:
            transcript(projects, "-proj-a", sid, "compost heaps")
        self.w.profile({"readers": {"convo": {"projects": str(projects)}}})
        self.assertEqual(self.w.collect("--source", "convo")[0], 0)
        shutil.rmtree(str(projects))
        projects.mkdir()
        rc, res, _err = self.w.collect("--source", "convo")
        self.assertEqual((rc, res["access.convo"], self.w.docs()), (6, "missing", ["convo:" + s for s in ids]))

    def test_what_is_left_out_while_it_is_away_goes(self):
        """Its documents stay, but for those the person leaves out meanwhile: by a folder, a folder name or a pattern,
        whether the folder it was mounted on is still there, empty, or not."""
        live, dead = str(self.live), str(self.dead)
        rows = {"contract_version": 2, "id_roots": [live], "locations": [yes(live), yes(dead), no(dead + "/Out")]}
        roots = {"roots": [live, dead], "exclude": {"paths": [dead + "/Out"]}}
        only = {"roots": [dead], "exclude": {"paths": [dead + "/Out"]}}
        sub, c = dead + "/Sub/d.md", dead + "/c.md"
        for name, before, after, left in (
                ("rows", rows, dict(rows, locations=rows["locations"] + [no(dead + "/Sub")]), [c, "Sub/b.md", "a.md"]),
                ("rows, a name", rows, dict(rows, exclude={"dir_names": ["Sub"]}), [c, "a.md"]),
                ("rows, a pattern", rows, dict(rows, exclude={"patterns": ["c.*"]}), [sub, "Sub/b.md", "a.md"]),
                ("roots", roots, dict(roots, exclude={"paths": [dead + "/Out", dead + "/Sub"]}),
                 [c, "Sub/b.md", "a.md"]),
                ("roots, a name", roots, dict(roots, exclude={"paths": [dead + "/Out"], "dir_names": ["Sub"]}),
                 [c, "a.md"]),
                ("the only root", only, dict(only, exclude={"paths": [dead + "/Out", dead + "/Sub"]}), ["c.md"]),
                ("no change", only, only, ["Sub/d.md", "c.md"])):
            for folder in ("empty", "gone"):
                with self.subTest(name, folder=folder):
                    self.write("Dead/c.md", "Dead/Sub/d.md", "Dead/Out/e.md")
                    self.w.profile(before)
                    self.assertEqual(self.w.collect("--all")[0], 0)
                    self.run_it(self.MOUNTED % True)
                    shutil.rmtree(dead)
                    if folder == "empty":
                        self.dead.mkdir()
                    self.w.profile(after)
                    r = self.run_it(self.MOUNTED % False)
                    self.assertEqual(self.files(), left, r)
                    shutil.rmtree(dead, True)

    def test_a_drive_taken_away_while_it_is_read(self):
        for prof in ("rows", "roots"):
            with self.subTest(profile=prof):
                getattr(self, prof)()
                before = self.files()
                away = str(self.dead) + "-away"
                r = self.run_it(self.MOUNTED % True + '''
walk = files.G.walk_files
def walked(rules, start, ctx, **k):
    global there
    if there and hasattr(ctx, "meta_out") and start.real == dead:
        there = False
        os.rename(dead, %r)
        os.mkdir(dead)
    return walk(rules, start, ctx, **k)
files.G.walk_files = walked
''' % away)
                self.assertTrue(os.path.isdir(away), r)
                self.assertEqual((r["deleted"], self.files()), (0, before), r)
                self.dead.rmdir()
                os.rename(away, str(self.dead))


class Threads(Drive):
    def test_they_are_bounded(self):
        self.rows(yes(self.home / "Dead/More"))
        r = self.child('''
odd = "/" + dead[1:].upper() + "/sub/D.md"
def every():
    for i in range(12):
        search(dead + "/f%%d" %% i)
        search("%s/to-sub/g%%d" %% i)
        ask("show", doc_id=odd)
        ask("forget", doc_id=odd)
t = at_once(every)
say(took=t[1])
''' % str(self.live))
        self.assertLessEqual(r["threads"], 10, r)
        self.assertGreaterEqual(r["threads"], 2, r)

    def test_a_server_with_threads_in_the_kernel_ends_when_told(self):
        self.rows()
        sock = os.path.join(self.tmp, "s")
        prog = self.script('''
sys.exit(server.main(["serve", "--bind", %r, "--idle", "600"]))
''' % sock)
        with open(os.path.join(self.tmp, "server.log"), "w") as log:
            p = subprocess.Popen([sys.executable, "-I", "-B", prog], env=self.w.env(), stdin=subprocess.DEVNULL,
                                 stdout=log, stderr=log, cwd=self.tmp)
        self.addCleanup(p.wait)
        self.addCleanup(p.kill)
        end = time.monotonic() + 60
        while not os.path.exists(sock) and p.poll() is None and time.monotonic() < end:
            time.sleep(0.05)
        for i in range(3):
            r = self.asked_over(sock, {"v": 1, "op": "search", "query": "firewood", "mode": "exact", "k": 5,
                                       "asker": "test", "initiator": "unknown",
                                       "scope": {"sources": ["file"], "paths": [str(self.dead / ("f%d" % i))]}})
            self.assertEqual(r["error"], "refused", r)
        r = self.asked_over(sock, {"v": 1, "op": "show", "doc_id": str(self.dead).upper() + "/sub/D.md"})
        self.assertEqual(r["error"], "busy", r)
        t0 = time.monotonic()
        p.send_signal(signal.SIGTERM)
        p.wait(30)
        self.assertLess(time.monotonic() - t0, 15)

    @staticmethod
    def asked_over(sock, req):
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.settimeout(30)
        try:
            s.connect(sock)
            s.sendall((json.dumps(req) + "\n").encode())
            buf = b""
            while b"\n" not in buf:
                part = s.recv(65536)
                if not part:
                    break
                buf += part
        finally:
            s.close()
        return json.loads(buf.split(b"\n", 1)[0].decode())


class TheGuard(unittest.TestCase):
    def setUp(self):
        from hayfind import guard
        self.G = guard
        self.tmp = Path(os.path.realpath(tempfile.mkdtemp(prefix="hf-dg-", dir="/private/tmp")))
        self.addCleanup(shutil.rmtree, str(self.tmp), True)
        self.addCleanup(setattr, guard, "_LINKED", None)
        guard._LINKED = None

    def test_a_late_look_at_the_links_isnt_kept(self):
        """What the deny-list's links led to when a held-up thread began must not stand in for what they lead to when
        it comes back."""
        old, new = self.tmp / "old", self.tmp / "new"
        for d in (old, new):
            d.mkdir()
        link = self.tmp / "store"
        link.symlink_to(old)
        G, real, began, go = self.G, self.G._spelled_real, threading.Event(), threading.Event()

        def slow(c, homes, links):
            got = real(c, homes, links)
            if threading.current_thread().name == "late":
                began.set()
                go.wait(30)
            return got
        with mock.patch.object(G, "CRED_PATHS", [str(link)]), mock.patch.object(G, "_spelled_real", slow), \
                mock.patch.object(G, "_untouched", lambda p, homes: False):
            t = threading.Thread(target=G._linked_paths, name="late")
            t.start()
            self.assertTrue(began.wait(30))
            link.unlink()
            link.symlink_to(new)
            self.assertIn(str(new), G._linked_paths(fresh=True))
            time.sleep(G._LINKS_KEPT + 0.2)
            go.set()
            t.join(30)
            self.assertIn(str(new), G._linked_paths())
            self.assertTrue(G.refuse(str(new / "x.md"), is_dir=False))

    def test_a_look_that_took_long_isnt_kept(self):
        """No other look came in between: what a drive held up for longer than _LINKS_SLOW is asked again at once."""
        old, new, link = self.tmp / "old", self.tmp / "new", self.tmp / "store"
        for d in (old, new):
            d.mkdir()
        link.symlink_to(old)
        G, real, turns = self.G, self.G._spelled_real, []

        def slow(c, homes, links):
            got = real(c, homes, links)
            turns.append(1)
            if len(turns) == 1:
                link.unlink()
                link.symlink_to(new)
                time.sleep(G._LINKS_KEPT + 0.2)
            return got
        with mock.patch.object(G, "CRED_PATHS", [str(link)]), mock.patch.object(G, "_spelled_real", slow), \
                mock.patch.object(G, "_untouched", lambda p, homes: False), mock.patch.object(G, "_LINKS_SLOW", 0.5):
            self.assertIn(str(old), G._linked_paths())
            self.assertIn(str(new), G._linked_paths())

    def test_many_threads_get_what_one_gets(self):
        G = self.G
        places = []
        for i in range(90):                              # more than _KEPT_MAX, so that the kept listings are let go
            d = self.tmp / ("d%02d" % i)
            for name in ("Databases", "WebKit", "plain"):
                (d / name).mkdir(parents=True)
                (d / name / "x.md").write_text("x", encoding="utf-8")
            (d / "lnk").symlink_to(d / ("WebKit" if i % 2 else "plain"))
            places += [str(d / n) for n in ("databases", "webkit", "plain", "lnk", "gone")]
        for d, _dirs, _files in os.walk(str(self.tmp)):
            os.utime(d, (1, 1))

        def answer(p):
            why = G.refuse(p, is_dir=True, on_disk=True)
            try:
                return why, G._resolve(p, is_dir=True)
            except G.Refused as e:
                return why, "refused: %s" % e.why if hasattr(e, "why") else "refused"
        want = {p: answer(p) for p in places}
        self.assertGreater(len(set(w[0] for w in want.values())), 1)
        wrong, stop = [], time.monotonic() + 6

        def work(n):
            mine = places[n * 37 % len(places):] + places[:n * 37 % len(places)]
            while time.monotonic() < stop and not wrong:
                for p in mine:
                    try:
                        got = answer(p)
                    except Exception as e:               # noqa: BLE001: any error is a wrong answer
                        got = repr(e)
                    if got != want[p]:
                        wrong.append((p, got, want[p]))
                        return
                    if n == 0:
                        G._KEPT.clear()
                    if n == 1:
                        G._LINKED = None
        was = sys.getswitchinterval()
        sys.setswitchinterval(1e-5)
        try:
            threads = [threading.Thread(target=work, args=(n,)) for n in range(8)]
            for t in threads:
                t.start()
            for t in threads:
                t.join(60)
        finally:
            sys.setswitchinterval(was)
        self.assertEqual(wrong, [])


class TheCode(unittest.TestCase):
    @unittest.skipUnless(WORK_TREE, "the source tree")
    def test_nothing_asks_os_pathconf(self):
        """It keeps the interpreter's lock while it waits, so no time limit would work around it."""
        import ast
        found = []
        for p in sorted(PKG.rglob("*.py")):
            for n in ast.walk(ast.parse(p.read_text(encoding="utf-8"))):
                if isinstance(n, ast.Attribute) and n.attr in ("pathconf", "fpathconf") and \
                        isinstance(n.value, ast.Name) and n.value.id == "os":
                    found.append("%s:%d" % (p.name, n.lineno))
        self.assertEqual(found, [])
