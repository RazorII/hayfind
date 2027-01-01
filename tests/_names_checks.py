"""_names_checks.py: the list of names (hayfind.readers.names), whole programs end to end. test_s_names.py runs these on
the system's Python, test_v_names.py on the venv's.

- Files no reader takes, files only in iCloud and document packages are listed from a stat: a run opens none of them,
  and lists no folder that isn't downloaded.
- What is left out, denied, forgotten or switched off is in no table, the word index's own included, and in no file of
  the state folder after the clean-up. A name with a secret in it is stored as the scan leaves it, without its path.
- A file that can be read now is a document and no name; one that was read and is only in iCloud now stays a document.
- An index without the tables, and 0.1.6 on an index with them, work; a list that can't be read ends nothing.
- A name goes from the file's bytes with its entry, and that rewrites no index. The rules are asked about every entry
  only when they changed.

Invented files under a temp HOME; every program is a child process on this interpreter. A file or folder that is only in
iCloud is stood in for by the dataless flag on its inode, in the child. stdlib only.
"""
from __future__ import annotations

import contextlib
import hashlib
import json
import os
import random
import secrets
import shutil
import sqlite3
import string
import subprocess
import unicodedata
import unittest
import zipfile

from _collection_controls import CLI, TEXT
from _removal_checks import DATA, OLD_WHEEL, RUN, SIDS, Base, no, transcript, yes
from _harness import SRC

WORD = "quokkalantern"

# `collect` (or a few calls on the index) with stand-ins: the inodes in "cloud" carry the dataless flag, and every path
# this process opens or lists is written down, as Python's own audit events give them.
RUNNER = r'''
import json, os, sys
sys.path.insert(0, %r)
req = json.loads(sys.argv[1])
said = []
swap = req.get("swap") or []
def hook(event, args):
    if swap and event == "os.scandir" and str(args[0]) == swap[0] and \
            sys._getframe(1).f_code.co_name == "walk_files" and \
            sys._getframe(1).f_locals["other"] is not None:            # just before the walk lists it
        a, b = swap
        del swap[:]
        os.rename(a, os.environ["HOME"] + "/was"); os.symlink(b, a)
    if event in ("open", "os.scandir", "os.listdir", "subprocess.Popen"):
        said.append([event, str(args[0]) if event != "subprocess.Popen" else " ".join(map(str, args[1]))])
cloud = {os.lstat(p).st_ino for p in req.get("cloud", ())}
from hayfind import common as C
real = C.is_dataless
C.is_dataless = lambda st: st.st_ino in cloud or real(st)
if req.get("wall"):                                                      # _reader_process.OPEN
    from hayfind.readers import runner
    runner.SANDBOX_EXEC = req["wall"]
sys.addaudithook(hook)
from hayfind import collect
from hayfind.readers import names
names.SQLITE3 = req.get("sqlite3") or names.SQLITE3
if "calls" in req:
    db = C.open_index(readonly=True)
    out = []
    for fn, args, kw in req["calls"]:
        got = getattr(names, fn)(db, *args, **kw)
        out.append([dict(n._asdict()) for n in got] if fn == "search" else
                   dict(got._asdict()) if hasattr(got, "_asdict") else got)
    print(json.dumps(out)); sys.exit(0)
from hayfind import locations as L
asked, sql = [0], []
child, opened = L.Rules.child, C.open_index
def counted(self, folder, name, st=None):
    asked[0] += st is names._A_FILE                                    # a name of the list, and no file of a walk
    return child(self, folder, name, st)
def traced(*args, **kw):
    db = opened(*args, **kw)
    db.set_trace_callback(lambda s: sql.append(s) if s.startswith("VACUUM") else None)
    return db
L.Rules.child, C.open_index = counted, traced
rc = 0
try:
    rc = collect.main(["--json"] + req.get("args", [])) or 0
except SystemExit as e:
    rc = e.code or 0
with open(req["log"], "w") as f:
    json.dump({"said": said, "asked": asked[0], "vacuum": len(sql)}, f)
sys.exit(rc)
''' % str(SRC)

# `collect`, in which another program forgets a document while the names are scanned.
RACE = r'''
import sqlite3, sys
sys.path.insert(0, %r)
from hayfind import collect, common as C
from hayfind.readers import names
real = names._cleaned
def slow(paths, staging):
    out = real(paths, staging)
    db = sqlite3.connect(str(C.P.index_db), timeout=5)
    with db:
        db.execute("INSERT INTO forgotten(path, doc_id, at) VALUES (?, ?, 'now')", (sys.argv[1], "file:" + sys.argv[1]))
    db.close()
    print("forgot meanwhile")
    return out
names._cleaned = slow
sys.exit(collect.main(["--json"]))
''' % str(SRC)


def token():
    """GitHub's token shape, random: never a real one."""
    return "ghp_" + "".join(secrets.choice(string.ascii_letters + string.digits) for _ in range(36))


class NamesBase(Base):
    on = {"names": {"search": True}}
    wall = None                                          # in the place of sandbox-exec: _reader_process.open_wall
    sqlite3 = None                                       # in the place of /usr/bin/sqlite3

    def setUp(self):
        Base.setUp(self)
        self.runner = self.w.base / "names_runner.py"
        self.runner.write_text(RUNNER, encoding="utf-8")
        self.log = self.w.base / "opened.json"

    def put(self, *rels):
        for rel in rels:
            p = self.home / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(b"\x89invented " + rel.encode("utf-8"))

    def settings(self, *rows, **more):
        self.rows(*rows, **dict(self.on, **more))

    def run_(self, *args, cloud=(), rc=0, swap=None):
        """One collect; what it opened and listed."""
        got, out, err = self.w.run(str(self.runner), json.dumps(
            {"cloud": [str(self.home / c) for c in cloud], "args": list(args), "log": str(self.log),
             "swap": [str(self.home / s) for s in swap or ()], "wall": self.wall, "sqlite3": self.sqlite3}))
        self.assertEqual(got, rc, (out[-1500:], err[-2500:]))
        self.res = json.loads([x for x in out.splitlines() if x.startswith("{")][-1])
        got = json.loads(self.log.read_text())
        self.asked, self.vacuums = got["asked"], got["vacuum"]
        return got["said"]

    def other(self):
        """A run that reads no file."""
        self.run_("--source", "conversations")

    def python(self, code):
        """What `code` prints as JSON, in a child process."""
        p = self.w.base / "script.py"
        p.write_text("import sys\nsys.path.insert(0, %r)\n%s" % (str(SRC), code), encoding="utf-8")
        got, out, err = self.w.run(str(p))
        self.assertEqual(got, 0, err[-2500:])
        return json.loads(out)

    def calls(self, *calls):
        got, out, err = self.w.run(str(self.runner), json.dumps({"calls": [list(c) for c in calls]}))
        self.assertEqual(got, 0, err[-2500:])
        return json.loads(out)

    def finds(self, words, **kw):
        return sorted(n["name"] for n in self.calls(("search", [words], dict({"limit": 50}, **kw)))[0])

    def listed(self):
        """Every path the list holds, relative to the home; a withheld one as (folder, name)."""
        rows = self.sql("SELECT folder, name, withheld FROM names")
        words = self.sql("SELECT COUNT(*) FROM names_fts")[0][0]
        self.assertEqual(words, sum(1 for r in rows if r[2] != 2), "the word index and the list differ")
        return sorted((os.path.join(f, n) if not w else (f, n) for f, n, w in rows), key=str)

    def forget(self, ref, rc=0, said=""):
        got, out, err = self.w.run(str(CLI), "forget", ref, "--json")
        self.assertEqual(got, rc, err[-2000:])
        self.assertIn(said, err)
        return json.loads(out) if out.strip() else None

    def nowhere(self, *words):
        """In no table, shadow tables included, and in no byte of the state folder."""
        db = self.w.db()
        try:
            for (t,) in db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall():
                try:
                    rows = db.execute('SELECT * FROM "%s"' % t).fetchall()
                except sqlite3.Error:
                    continue
                for w in words:
                    self.assertFalse([r for r in rows if w.lower() in repr(r).lower()], (t, w))
        finally:
            db.close()
        self.assertEqual(self.holding(*words), [])


class TheList(NamesBase):
    def test_what_is_listed_and_nothing_opened(self):
        self.write("Docs/plan.md", "Docs/Notes.textbundle/text.md")
        self.put("Docs/garland.jpg", "Docs/sub/walk.m4a", "Docs/Notes.textbundle/inside.png",
                 "Docs/Plan.graffle/data.plist", "Docs/Plan.graffle/Data/deep.jpg", "Docs/Tool.app/Contents/icon.icns", "Docs/away.pdf",
                 "Docs/deck.sketch", "Docs/cloudy/unseen.jpg", "Docs/~$plan.docx", "Docs/.hidden.jpg",
                 "Docs/Far.logicx/song")
        os.symlink(str(self.home / "Docs/garland.jpg"), str(self.home / "Docs/link.jpg"))
        self.settings(yes("~/Docs"))
        cloud = ("Docs/away.pdf", "Docs/garland.jpg", "Docs/cloudy", "Docs/Far.logicx")
        said = self.run_(cloud=cloud)
        want = ["Docs/Far.logicx", "Docs/Notes.textbundle", "Docs/Plan.graffle", "Docs/away.pdf", "Docs/deck.sketch",
                "Docs/garland.jpg", "Docs/sub/walk.m4a"]
        self.assertEqual(self.listed(), want)
        self.assertEqual(self.files(), ["Docs/Notes.textbundle/text.md", "Docs/plan.md"])
        self.assertIn(str(self.home / "Docs/plan.md"), [p for _e, p in said], "the recorder hears nothing")
        bad = [x for x in said for r in want[:1] + want[3:] + ["Docs/cloudy", "Docs/link.jpg"]
               if str(self.home / r) in x[1]]
        self.assertEqual(bad, [])
        got = dict((r[0], r[1:]) for r in self.sql("SELECT name, kind, type, size, evicted FROM names"))
        self.assertEqual(got["garland.jpg"], ("file", "image", len(b"\x89invented Docs/garland.jpg"), 1))
        self.assertEqual(got["Plan.graffle"], ("package", None, None, 0))
        self.assertEqual((got["Far.logicx"][3], got["deck.sketch"][0]), (1, "file"))
        for rows in ("documents", "chunks"):
            self.assertFalse([r for r in self.sql("SELECT * FROM " + rows) if "garland" in repr(r)])
        # nothing new: nothing written
        before = self.sql("SELECT * FROM names")
        self.run_(cloud=cloud)
        self.assertEqual((self.res.get("names_added", 0), self.res.get("names_removed", 0)), (0, 0))
        self.assertEqual(self.sql("SELECT * FROM names"), before)

    def test_a_package_that_is_one_document(self):
        """An .rtfd is listed, as a package, only while the index has no document of it."""
        self.write("Docs/Notes.rtfd/TXT.rtf", "Docs/plan.md")
        self.put("Docs/Notes.rtfd/inside.png")
        self.settings(yes("~/Docs"))
        for cloud in ("Docs/Notes.rtfd", "Docs/Notes.rtfd/TXT.rtf"):
            self.run_(cloud=(cloud,))
            self.assertEqual((self.listed(), self.files()), (["Docs/Notes.rtfd"], ["Docs/plan.md"]))
            self.assertEqual(self.sql("SELECT kind, type, evicted FROM names"), [("package", "document", 1)])
        self.run_()                                      # read now, where textutil may start
        self.assertEqual(len(self.listed()) + len(self.files()), 2)
        self.assertNotIn("Docs/Notes.rtfd/TXT.rtf", self.files())

    def test_a_kind_of_file_is_asked_for_in_norwegian_and_german_too(self):
        self.put("Docs/ferie 2025.jpg", "Docs/bryllup.mov", "Docs/bryllup.jpg", "Docs/bilder ferie.dmg",
                 "Docs/Urlaub.heic", "Docs/lesson.m4a", "Docs/lesson.mov", "Docs/lesson.jpg", "Docs/vorlage.jpg")
        self.settings(yes("~/Docs"))
        self.run_()
        for words, found in (("ferie bilder", ["bilder ferie.dmg", "ferie 2025.jpg"]),
                             ("feriebilder", ["ferie 2025.jpg"]),
                             ("bryllupsvideo", ["bryllup.mov"]),
                             ("Urlaubsbilder", ["Urlaub.heic"]),
                             ("lesson lydopptak", ["lesson.m4a"]),
                             ("lesson innspilling", ["lesson.m4a", "lesson.mov"]),
                             ("lesson Bildschirmaufnahme", ["lesson.mov"]),
                             ("lesson opptak", []), ("lesson film", []),        # both often mean something else
                             ("vorbild", [])):
            with self.subTest(words=words):
                self.assertEqual(sorted(self.finds(words)), found)

    def test_search_and_look_up(self):
        self.put("Docs/Trip/BoardingPass2026.jpg", "Docs/Trip/garland.jpg", "Docs/garland.mov", "Docs/w.dmg")
        os.utime(str(self.home / "Docs/w.dmg"), (1000000000, 1000000000))
        self.settings(yes("~/Docs"))
        self.run_()
        self.assertEqual(self.finds("garland"), ["garland.jpg", "garland.mov"])
        self.assertEqual(self.finds("garland photo"), ["garland.jpg"])
        self.assertEqual(self.finds("boarding pass"), ["BoardingPass2026.jpg"])
        self.assertEqual(self.finds("boardingpass2026"), ["BoardingPass2026.jpg"])
        self.assertEqual(self.finds("garland", paths=["Docs/Trip"]), ["garland.jpg"])
        self.assertEqual(self.finds("garland", paths=["Docs/Tri"]), [])
        self.assertEqual(self.finds("docs", before="2001-12-31"), ["w.dmg"])
        self.assertEqual(self.finds("docs", after="2001-12-31", paths=["Docs"]),
                         ["BoardingPass2026.jpg", "garland.jpg", "garland.mov"])
        self.assertEqual(self.finds('" OR NOT ('), [])
        there = str(self.home / "Docs/garland.mov")
        got = self.calls(("by_path", ["Docs/garland.mov"], {}), ("by_path", [there], {}),
                         ("by_path", [DATA + there], {}), ("by_path", ["Docs//./garland.mov"], {}),
                         ("by_path", ["Docs/none.mov"], {}), ("count", [], {}), ("folders", [], {}))
        self.assertEqual([g and g["path"] for g in got[:5]], ["Docs/garland.mov"] * 4 + [None])
        self.assertEqual((got[5], sorted(got[6])), (4, ["Docs", "Docs/Trip"]))
        self.settings(yes("~/Docs"), names={"search": False})
        self.assertEqual(self.finds("garland"), [], "off holds at once, before any run")

    def test_switched_off(self):
        self.put("Docs/%s.jpg" % WORD)
        self.rows(yes("~/Docs"))
        self.run_()
        self.assertEqual(self.listed(), [], "off is what no key means")
        self.settings(yes("~/Docs"))
        self.run_()
        self.assertEqual(self.listed(), ["Docs/%s.jpg" % WORD])
        self.settings(yes("~/Docs"), names={"search": False})
        self.run_("--source", "conversations")
        self.nowhere(WORD)
        self.settings(yes("~/Docs"))
        self.run_()
        self.settings(yes("~/Docs"), sources={"files": False})
        self.run_()
        self.nowhere(WORD)

    def test_what_changes_on_the_disk(self):
        self.put("Docs/a.jpg", "Docs/b.jpg", "Docs/away.md", "Docs/far/c.jpg", "Docs/shut/d.jpg", "Docs/off/e.jpg")
        self.write("Docs/kept.md")
        self.settings(yes("~/Docs"))
        self.run_(cloud=("Docs/away.md",))
        rest = ["Docs/away.md", "Docs/b.jpg", "Docs/far/c.jpg", "Docs/off/e.jpg", "Docs/shut/d.jpg"]
        self.assertEqual(self.listed(), ["Docs/a.jpg"] + rest)
        os.unlink(str(self.home / "Docs/a.jpg"))
        os.chmod(str(self.home / "Docs/shut"), 0)
        self.addCleanup(os.chmod, str(self.home / "Docs/shut"), 0o700)
        with open(str(self.home / "Docs/b.jpg"), "ab") as f:
            f.write(b"longer")
        self.run_(cloud=("Docs/away.md", "Docs/far", "Docs/kept.md"))
        self.assertEqual(self.listed(), rest)            # what can't be looked at now stays
        self.assertEqual(self.files(), ["Docs/kept.md"])  # read before, only in iCloud now: the document, no name
        self.assertEqual(self.sql("SELECT size FROM names WHERE name='b.jpg'"),
                         [((self.home / "Docs/b.jpg").stat().st_size,)])
        self.write("Docs/away.md")                       # downloaded
        self.run_()
        self.assertEqual(self.files(), ["Docs/away.md", "Docs/kept.md"])
        self.assertNotIn("Docs/away.md", self.listed())

    def test_one_folders_run_leaves_the_others(self):
        self.put("Docs/one/a.jpg", "Docs/two/b.jpg")
        self.settings(yes("~/Docs"))
        self.run_()
        for r in ("one/a", "two/b"):
            os.rename(str(self.home / ("Docs/%s.jpg" % r)), str(self.home / ("Docs/%sx.jpg" % r)))
        self.run_("--folder", str(self.home / "Docs/one"))
        self.assertEqual(self.listed(), ["Docs/one/ax.jpg", "Docs/two/b.jpg"])
        self.run_("--limit", "5")
        self.assertEqual(self.listed(), ["Docs/one/ax.jpg", "Docs/two/b.jpg"])
        self.run_()
        self.assertEqual(self.listed(), ["Docs/one/ax.jpg", "Docs/two/bx.jpg"])

    def test_an_index_without_the_tables(self):
        self.put("Docs/a.jpg")
        self.settings(yes("~/Docs"))
        self.run_()
        with self.w.db() as db:
            db.execute("DROP TABLE names")
            db.execute("DROP TABLE names_fts")
        db.close()
        self.assertEqual(self.calls(("search", ["a"], {}), ("by_path", ["Docs/a.jpg"], {}), ("count", [], {}),
                                    ("folders", [], {})), [[], None, 0, []])
        self.run_()
        self.assertEqual(self.listed(), ["Docs/a.jpg"])


    def test_what_lies_in_a_package_is_a_part_of_it(self):
        self.write("Docs/Note.textbundle/text.md", "Docs/Tool.app/Contents/readme.txt", "Docs/plan.md")
        self.put("Docs/Old.photolibrary/x.jpg", "Docs/Old.migratedphotolibrary/x.jpg")
        away = ("Docs/Note.textbundle/text.md", "Docs/Tool.app/Contents/readme.txt", "Docs/plan.md")
        self.settings(yes("~/Docs"), yes("~/Docs/Tool.app"))
        self.run_(cloud=away)
        self.assertEqual(self.listed(), ["Docs/Note.textbundle", "Docs/Old.migratedphotolibrary",
                                         "Docs/Old.photolibrary", "Docs/plan.md"])
        os.symlink(str(self.home / "Docs/Note.textbundle"), str(self.home / "way"))
        self.w.profile(dict(self.on, roots=[str(self.home / "way")]))     # a folder that lies in one itself
        self.run_(cloud=away)
        self.assertEqual(self.listed(), [])

    def test_a_package_two_roots_hold_is_listed_once(self):
        self.put("Documents/%s.pages/x" % WORD, "Documents/p.jpg", "q.jpg")
        self.w.profile(dict(self.on, roots=[str(self.home / "Documents"), str(self.home)]))
        self.run_()
        self.assertEqual(self.listed(), [str(self.home / "q.jpg"), "p.jpg", WORD + ".pages"])
        self.forget(str(self.home / ("Documents/%s.pages" % WORD)))
        self.assertEqual(self.finds(WORD), [])
        self.run_()
        self.assertEqual(self.finds(WORD), [])

    def test_a_forgotten_package_stays_forgotten_with_what_comes_later(self):
        """Its text as well, and while the list is off."""
        self.write("Docs/%s.textbundle/text.md" % WORD, "Docs/plan.md")
        self.settings(yes("~/Docs"))
        self.run_()
        self.forget("Docs/%s.textbundle" % WORD)
        self.write("Docs/%s.textbundle/more.md" % WORD, "Docs/%s.textbundle/deep/last.md" % WORD)
        self.put("Docs/%s.textbundle/new.jpg" % WORD)
        self.run_()
        self.assertEqual((self.files(), self.listed()), (["Docs/plan.md"], []))
        self.run_(cloud=("Docs/%s.textbundle/more.md" % WORD,))
        self.assertEqual((self.files(), self.listed()), (["Docs/plan.md"], []))
        self.settings(yes("~/Docs"), names={"search": False})
        self.run_("--all")
        self.assertEqual(self.files(), ["Docs/plan.md"])

    def test_a_forgotten_package_stays_forgotten_in_another_letter_case(self):
        """And what is only like it, or lies beside it, isn't forgotten."""
        self.write("Docs/%s.textbundle/text.md" % WORD, "Docs/plan.md")
        self.settings(yes("~/Docs"))
        self.run_()
        self.forget("Docs/%s.textbundle" % WORD)
        shouted = "Docs/%s.TextBundle" % WORD.upper()
        os.rename(str(self.home / ("Docs/%s.textbundle" % WORD)), str(self.home / shouted))
        if not (self.home / ("Docs/%s.textbundle" % WORD)).exists():
            self.skipTest("this volume tells letter cases apart")
        self.write(shouted + "/deep/more.md", "Docs/%s2.textbundle/text.md" % WORD)
        self.put(shouted + "/new.jpg")
        for names in (True, False):
            self.settings(yes("~/Docs"), names={"search": names})
            self.run_("--all")
            self.assertEqual(self.files(), ["Docs/plan.md", "Docs/%s2.textbundle/text.md" % WORD])
            self.assertEqual([n for n in self.listed() if WORD in n.lower()],
                             ["Docs/%s2.textbundle" % WORD] if names else [])
        self.assertEqual(self.holding(WORD.upper()), [])

    def test_an_app_is_told_how_many_and_never_which(self):
        self.put("Docs/%s.jpg" % WORD, "Docs/open.mov")
        self.settings(yes("~/Docs"))
        self.run_()
        page, facts, shared, off = self.python("""
import json
from hayfind import config, facts, overview, profile_store
got = [facts.hand_out("Chat", "overview", facts.overview_data), facts.hand_out("Chat", "facts", facts.facts_data),
       json.dumps(overview.share(overview.gather(advanced=True, disk=False)), default=str)]
off = config.loads(json.dumps(dict(profile_store.read().data, names={"search": False})))
print(json.dumps(got + [[overview._names(config.load(), None), overview._names(off, None)]]))
""")
        self.assertRegex(page, r"\b2 files\b[^\n]*\bname\b")
        self.assertNotIn(WORD, page + facts + shared)
        self.assertEqual(off, [None, {"on": False, "count": 0}])      # without an index: nobody counted, and nothing to


class Damaged(NamesBase):
    """The list is an extra: documents are read, left out and forgotten whatever is wrong with it."""

    def setUp(self):
        NamesBase.setUp(self)
        self.put("Docs/garland.jpg", "Docs/%s.jpg" % WORD)
        self.write("Docs/plan.md", "Docs/Private/secret.md", "Docs/other.md")
        self.settings(yes("~/Docs"))
        self.run_()
        self.w.stop_server()
        self.all = ["Docs/%s.jpg" % x for x in ("garland", WORD)]

    def spoil(self, table, change):
        """Changes the bytes of a table's first page in the file, as a bad disk would."""
        db = self.w.db()
        db.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchall()
        root = db.execute("SELECT rootpage FROM sqlite_master WHERE name=?", (table,)).fetchone()[0]
        size = db.execute("PRAGMA page_size").fetchone()[0]
        db.close()
        p = self.w.state / "index.db"
        d = p.read_bytes()
        page = d[(root - 1) * size:root * size]
        new = change(page)
        self.assertNotEqual(new, page, "nothing was changed")
        self.assertEqual(len(new), size)
        p.write_bytes(d[:(root - 1) * size] + new + d[root * size:])

    def test_a_damaged_page(self):
        """Nothing of the list can be changed then: a run goes on to its end all the same, and what is forgotten goes and
        stays away."""
        whole = (self.w.state / "index.db").read_bytes()
        for table in ("names", "names_fts_data", "names_fts_content", "names_fts_docsize", "names_fts_idx",
                      "names_fts_config"):
            with self.subTest(table):
                self.w.stop_server()
                for end in ("-wal", "-shm"):
                    with contextlib.suppress(OSError):
                        os.unlink(str(self.w.state / ("index.db" + end)))
                (self.w.state / "index.db").write_bytes(whole)
                self.write("Docs/later.md")
                self.spoil(table, lambda page: b"\0" * len(page))
                self.run_()
                self.assertEqual(self.files(), ["Docs/" + x for x in ("Private/secret.md", "later.md", "other.md",
                                                                      "plan.md")])
                damaged = "The list of file names is damaged and couldn't be changed."
                self.forget("Docs/plan.md", said=damaged if table == "names" else "")    # it's in no list
                self.forget("Docs/%s.jpg" % WORD, rc=1 if table == "names" else 0, said="" if table == "names" else damaged)
                for _i in range(2):
                    self.assertNotIn("Docs/plan.md", self.files())
                    self.assertEqual((self.finds("plan"), self.finds(WORD)), ([], []))
                    self.run_()
                self.leave_out(yes("~/Docs"), no("~/Docs/Private"))
                self.assertEqual(self.files(), ["Docs/later.md", "Docs/other.md"])
                self.settings(yes("~/Docs"))
        self.assertEqual(self.vacuums, 0)

    def words(self, first=0):
        """The word index's blocks, not the list itself: from the id `first` on (above 10 are only words)."""
        db = self.w.db()
        blocks = [bytes(b) for (b,) in db.execute("SELECT block FROM names_fts_data WHERE id>=?", (first,))
                  if len(b) > 4]
        db.close()

        def change(page):
            for b in blocks:
                page = page.replace(b, b"\xff" * len(b))
            return page
        self.spoil("names_fts_data", change)

    def can_go(self):
        """Whether this Mac's SQLite can drop the word index as it is now, tried on a copy."""
        copy = str(self.w.state / "copy.db")
        shutil.copyfile(str(self.w.state / "index.db"), copy)
        db = sqlite3.connect(copy)
        try:
            db.execute("DROP TABLE names_fts")
            return True
        except sqlite3.DatabaseError:
            return False
        finally:
            db.close()
            os.unlink(copy)

    def test_a_run_makes_it_anew(self):
        self.words()
        self.assertEqual(self.finds("garland"), [], "a search ends without an error")
        self.run_()                                      # nothing on the disk has changed
        self.assertEqual((self.listed(), self.finds("garland")), (self.all, ["garland.jpg"]))
        self.assertIn("names-anew", self.log_text())

    def test_a_run_notices_that_only_words_are_lost(self):
        self.words(11)
        self.run_()
        self.assertEqual((self.listed(), self.finds("garland")), (self.all, ["garland.jpg"]))

    def log_text(self):
        return "".join(p.read_text() for p in (self.w.state / "logs").glob("*") if p.is_file())

    def test_leaving_out_takes_the_documents_all_the_same(self):
        self.words()
        self.leave_out(yes("~/Docs"), no("~/Docs/Private"), no("~/Docs/%s.jpg" % WORD))
        self.assertEqual(self.files(), ["Docs/other.md", "Docs/plan.md"])
        self.assertEqual(self.finds(WORD), [])
        self.run_()
        self.assertEqual(self.listed(), self.all[:1])
        self.assertNotIn("index.db", [f for f, _w in self.holding(WORD)])

    def test_forgetting_works_all_the_same(self):
        self.words()
        self.forget("Docs/plan.md")
        self.assertEqual(self.files(), ["Docs/Private/secret.md", "Docs/other.md"])
        self.run_()
        self.assertEqual(self.listed(), self.all)
        self.w.stop_server()
        self.words()
        self.forget("Docs/%s.jpg" % WORD)
        self.run_()
        self.assertEqual(self.listed(), self.all[:1])
        self.assertEqual(self.finds(WORD), [])

    def test_the_two_tables_differ(self):
        for spoil in ("DELETE FROM names_fts WHERE rowid=1", "DROP TABLE names_fts", "DROP TABLE names",
                      "DELETE FROM names WHERE name_id=1"):
            self.sql(spoil)
            self.run_()
            self.assertEqual(self.listed(), self.all, spoil)

    def shut(self):
        """No SQLite opens or drops the word index now, whatever its version (macOS 15's one with lost words neither)."""
        self.spoil("names_fts_config", lambda page: page.replace(b"version\x04", b"version\x09"))
        self.assertFalse(self.can_go())

    def test_one_that_cant_be_dropped_is_taken_out(self):
        self.shut()
        self.assertEqual(self.finds("garland"), [])
        self.leave_out(yes("~/Docs"), no("~/Docs/%s.jpg" % WORD))
        self.run_()
        self.assertEqual((self.listed(), self.finds("garland")), (self.all[:1], ["garland.jpg"]))
        self.assertEqual([f for f, _w in self.holding(WORD) if f.startswith("index.db")], [])
        self.assertEqual(self.sql("PRAGMA integrity_check"), [("ok",)])
        self.shut()
        self.forget("Docs/garland.jpg")
        self.run_()
        self.assertEqual((self.listed(), self.files()), ([], ["Docs/Private/secret.md", "Docs/other.md", "Docs/plan.md"]))

    def test_one_with_a_table_missing_is_taken_out(self):
        """Without `config` nothing opens the index; without another one, once its settings are spoiled too."""
        whole = (self.w.state / "index.db").read_bytes()
        for table in ("config", "data", "idx", "content", "docsize"):
            with self.subTest(table):
                self.w.stop_server()
                for end in ("-wal", "-shm"):
                    with contextlib.suppress(OSError):
                        os.unlink(str(self.w.state / ("index.db" + end)))
                (self.w.state / "index.db").write_bytes(whole)
                if table != "config":
                    self.shut()
                subprocess.run(["/usr/bin/sqlite3", "-init", "/dev/null", "-batch", str(self.w.state / "index.db"),
                                ".dbconfig defensive off", "DROP TABLE names_fts_" + table], check=True,
                               stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL)
                self.run_()
                self.assertEqual((self.listed(), self.finds("garland")), (self.all, ["garland.jpg"]))
                self.assertEqual(self.sql("PRAGMA integrity_check"), [("ok",)])

    def test_one_that_cant_be_made_anew_counts_as_empty(self):
        self.sqlite3 = "/usr/bin/false"
        self.shut()
        self.assertEqual(self.finds("garland"), [])
        self.write("Docs/later.md")
        for _i in range(2):
            self.run_()
            self.assertIn("Docs/later.md", self.files())
            self.assertEqual(self.sql("SELECT COUNT(*) FROM names"), [(0,)])
        self.assertEqual(self.vacuums, 0, "the whole index is written anew with every run")
        self.leave_out(yes("~/Docs"), no("~/Docs/Private"))
        self.assertEqual(self.files(), ["Docs/later.md", "Docs/other.md", "Docs/plan.md"])
        self.assertEqual(self.calls(("count", [], {}), ("by_path", ["Docs/garland.jpg"], {}))[0], 0)

    def test_forgetting_makes_it_anew(self):
        """The search server does what a run would."""
        self.sqlite3 = "/usr/bin/false"
        self.shut()
        self.forget("Docs/garland.jpg")
        self.forget("Docs/plan.md")
        self.run_()
        self.assertEqual((self.listed(), self.files()), (["Docs/%s.jpg" % WORD],
                                                         ["Docs/Private/secret.md", "Docs/other.md"]))


class Asked(NamesBase):
    """A run that reads no file asks the rules about every name only when they changed, and no change slips by."""

    def setUp(self):
        NamesBase.setUp(self)
        self.put(*["Docs/%s/n%02d.jpg" % (d, i) for d in ("a", "b") for i in range(20)])
        self.put("Docs/a/%s.jpg" % WORD)
        self.settings(yes("~/Docs"))
        self.run_()

    def test_once_a_folder(self):
        self.other()
        self.assertEqual((len(self.listed()), self.asked), (41, 2))
        self.settings(yes("~/Docs"), exclude={"patterns": [WORD + "*"]})
        self.other()
        self.assertGreaterEqual(self.asked, 41)
        self.assertEqual(self.finds(WORD), [])
        self.other()
        self.assertEqual((len(self.listed()), self.asked), (40, 2))

    def test_what_changes_beside_the_rules(self):
        d = self.home / "Docs"
        for change, back in (
                (lambda: (d / "a/.hayfind-ignore").write_text(""), lambda: os.unlink(str(d / "a/.hayfind-ignore"))),
                (lambda: (os.rename(str(d / "a"), str(self.home / "Was")), os.symlink("../Was", str(d / "a"))),
                 lambda: (os.unlink(str(d / "a")), os.rename(str(self.home / "Was"), str(d / "a")))),
                (lambda: os.symlink("Docs/a", str(self.home / ".ssh")), lambda: os.unlink(str(self.home / ".ssh"))),
                (lambda: os.symlink("Docs/a/%s.jpg" % WORD, str(self.home / ".netrc")),
                 lambda: os.unlink(str(self.home / ".netrc"))),
                (lambda: self.sql("INSERT INTO forgotten(path, doc_id, at) VALUES (?, '', '')", "Docs/a/%s.jpg" % WORD),
                 lambda: self.sql("DELETE FROM forgotten"))):
            self.assertEqual(self.finds(WORD), [WORD + ".jpg"])
            change()
            self.other()
            self.assertEqual(self.sql("SELECT COUNT(*) FROM names WHERE name LIKE ?", WORD + "%"), [(0,)])
            back()
            self.run_()

    def test_a_folder_that_is_another_one_now(self):
        """A file with a plain name is read there too, but one row skips what fits a pattern."""
        self.put("Docs/c/in/%s.jpg" % WORD)
        os.rename(str(self.home / "Docs/a"), str(self.home / "Docs/b/in"))
        rows = (yes("~/Docs"), dict(yes("~/Docs/c"), skip=[WORD + "*"]))
        self.settings(*rows)
        self.run_()
        self.assertEqual(self.finds(WORD), [WORD + ".jpg"])
        os.rename(str(self.home / "Docs/b"), str(self.home / "Docs/was"))
        os.symlink("c", str(self.home / "Docs/b"))
        self.other()
        self.assertEqual(self.finds(WORD), [])

    def test_a_place_that_leads_elsewhere_now(self):
        way = self.home / "way"
        os.symlink("Docs/a/n00.jpg", str(way))
        self.settings(yes("~/Docs"), no("~/way"))
        self.run_()
        self.assertEqual((len(self.listed()), self.finds(WORD)), (40, [WORD + ".jpg"]))
        os.unlink(str(way))
        os.symlink("Docs/a/%s.jpg" % WORD, str(way))
        self.other()
        self.assertEqual((len(self.listed()), self.finds(WORD)), (39, []))

    def test_a_marker_file_in_a_package(self):
        self.put("Docs/a/%s.pages/x" % WORD)
        self.run_()
        self.assertEqual(len(self.finds(WORD)), 2)
        (self.home / ("Docs/a/%s.pages/.hayfind-ignore" % WORD)).write_text("")
        self.other()
        self.assertEqual(self.finds(WORD), [WORD + ".jpg"])

    def test_rules_that_were_others_for_a_while(self):
        """What a run of one folder adds under other rules is asked about when the first ones are back."""
        rows = (yes("~/Docs"), no("~/Docs/b/%s2.jpg" % WORD))
        self.put("Docs/b/%s2.jpg" % WORD)
        self.settings(*rows)
        self.run_()
        self.assertEqual(self.finds(WORD), [WORD + ".jpg"])
        self.settings(yes("~/Docs"))
        self.run_("--folder", str(self.home / "Docs/b"))
        self.assertEqual(self.finds(WORD + "2"), [WORD + "2.jpg"])
        self.settings(*rows)
        self.other()
        self.assertEqual(self.finds(WORD), [WORD + ".jpg"])

    def test_a_folder_that_said_nothing_when_the_rules_changed(self):
        top = self.home / "Docs"
        self.addCleanup(os.chmod, str(top), 0o700)
        self.settings(yes("~/Docs"), no("~/Docs/a/%s.jpg" % WORD))
        os.chmod(str(top), 0)
        for asked in ([], [(1,)]):                       # until it answers, every name is asked about each time
            self.other()
            self.assertEqual(self.sql("SELECT 1 FROM meta WHERE key='names_asked'"), asked)
            os.chmod(str(top), 0o700)
        self.assertEqual(self.finds(WORD), [])
        self.assertEqual(len(self.listed()), 40)


class Judged(NamesBase):
    """The list goes by the same yes and the same certainty as the documents do (removal.Judge)."""

    def names(self):
        return [n if isinstance(n, str) else n[1] for n in self.listed()]

    def tidy(self):
        rc, out, err = self.w.run(RUN, "removal", "tidy")
        self.assertEqual(rc, 0, err[-2000:])
        return out

    def test_a_guess_of_the_guards_takes_nothing(self):
        """`Databases` is a browser's name in another spelling: whether it is can't be told without the list. What the
        person left out goes, and a name with a secret in it, whose entry keeps no path, isn't kept on a guess."""
        self.put("Docs/in/Databases/%s.jpg" % WORD, "Docs/in/Databases/%s.pages/x" % WORD, "Docs/Private/a.jpg",
                 "Docs/in/Databases/%s.png" % token())
        self.settings(yes("~/Docs"))
        self.run_()
        self.assertEqual(len(self.listed()), 4)
        os.chmod(str(self.home / "Docs/in"), 0o300)
        self.addCleanup(os.chmod, str(self.home / "Docs/in"), 0o700)
        both = ["Docs/in/Databases/%s.jpg" % WORD, "Docs/in/Databases/%s.pages" % WORD]
        self.other()                                     # the rules are the same
        self.assertEqual(self.listed(), ["Docs/Private/a.jpg"] + both)
        self.leave_out(yes("~/Docs"), no("~/Docs/Private"))
        self.assertEqual(self.listed(), both)
        self.assertEqual(self.sql("SELECT 1 FROM meta WHERE key='names_asked'"), [])      # nobody knows it yet
        self.other()
        self.run_()
        self.assertEqual(self.listed(), both)

    def test_a_sure_no_of_the_guards_goes(self):
        self.put("Docs/a/%s.jpg" % WORD, "Docs/a/%s.pages/x" % WORD, "Docs/open.jpg")
        self.settings(yes("~/Docs"))
        self.run_()
        os.symlink("Docs/a", str(self.home / ".ssh"))
        self.other()
        self.assertEqual(self.listed(), ["Docs/open.jpg"])
        self.nowhere(WORD)

    def test_a_folder_that_isnt_there_keeps_its_names(self):
        """Its own row says so, inside a row that is left out; and what is left out in it goes all the same."""
        disk = self.home / "Disks" / "Trip"
        self.put("Disks/Trip/%s.jpg" % WORD, "Disks/Trip/%s.pages/x" % WORD, "Disks/Trip/Private/a.jpg", "Docs/b.jpg")
        self.write("Docs/plan.md")
        self.settings(yes("~/Docs"), no("~/Disks"), yes("~/Disks/Trip"))
        self.run_()
        self.assertEqual(len(self.listed()), 4)
        kept = ["Disks/Trip/%s.jpg" % WORD, "Disks/Trip/%s.pages" % WORD]
        os.rename(str(disk), str(self.home / "aside"))
        self.leave_out(yes("~/Docs"), no("~/Disks"), yes("~/Disks/Trip"), no("~/Disks/Trip/Private"))
        self.assertEqual(self.listed(), kept + ["Docs/b.jpg"])
        self.other()
        self.run_()
        self.assertEqual(self.listed(), kept + ["Docs/b.jpg"])
        self.put("Disks/Trip")                           # a file where it was: no folder, so its row doesn't count now
        for run in (self.other, self.run_):
            run()
            self.assertEqual(self.listed(), kept + ["Docs/b.jpg"])
        self.leave_out(yes("~/Docs"))                    # and without its row its names go
        self.assertEqual(self.listed(), ["Docs/b.jpg"])

    def test_a_command_looks_at_nothing_in_icloud(self):
        """`Cloud` is only in iCloud now, by a stand-in: a look inside fails while downloads are off, and is noted as a
        fetch while they're on."""
        self.put("Cloud/%s.jpg" % WORD, "Cloud/deep/%s.pages/x" % WORD, "Private/a.jpg", "Later/b.jpg")
        self.settings(yes("~"), schedule={"policy": "off"})
        self.run_()
        disk = """
import contextlib, ctypes, errno, io, json, os
from hayfind import common as C, removal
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
with contextlib.redirect_stdout(io.StringIO()):
    got = %s
print(json.dumps([got, len(refused) > 0, fetched]))
"""
        cloud = ["Cloud/deep/%s.pages" % WORD, "Cloud/%s.jpg" % WORD]
        self.command(set={"locations": [yes("~"), no("~/Private")]})
        self.assertEqual(self.python(disk % "removal.apply_now().done"), [True, True, []])
        self.assertEqual(self.listed(), cloud + ["Later/b.jpg"])
        self.command(set={"locations": [yes("~"), no("~/Private"), no("~/Later")]})
        self.assertEqual(self.python(disk % "removal.tidy()"), [0, True, []])
        self.assertEqual(self.listed(), cloud)

    def test_a_tick_with_the_schedule_off_takes_what_the_person_said_and_nothing_else(self):
        self.put("Docs/Private/%s.jpg" % WORD, "Docs/Marked/%s2.jpg" % WORD, "Docs/open.jpg", "Docs/gone.jpg")
        off = {"schedule": {"policy": "off"}}
        self.settings(yes("~/Docs"), **off)
        self.run_()
        rest = ["Docs/Marked/%s2.jpg" % WORD, "Docs/gone.jpg", "Docs/open.jpg"]
        (self.home / "Docs/Marked/.hayfind-ignore").write_text("")
        os.unlink(str(self.home / "Docs/gone.jpg"))
        self.put("Docs/new.jpg")
        self.settings(yes("~/Docs"), no("~/Docs/Private"), **off)              # by hand: waits for a collect
        self.assertEqual(self.tidy(), "")
        self.assertEqual(self.listed(), sorted(rest + ["Docs/Private/%s.jpg" % WORD]))
        self.settings(yes("~/Docs"), **off)
        self.command(set={"locations": [yes("~/Docs"), no("~/Docs/Private")]})
        self.assertEqual(self.w.run(CLI, "pause", "2h")[0], 0)
        self.tidy()
        self.assertEqual(len(self.listed()), 4)                                # a pause holds
        self.assertEqual(self.w.run(CLI, "pause", "off")[0], 0)
        self.assertEqual(self.tidy(), "removal: clean-up done\n")
        self.assertEqual(self.listed(), rest)
        self.assertEqual(self.holding(WORD + ".jpg"), [])
        self.assertEqual(self.tidy(), "")
        self.other()                                                           # a collect heeds the marker
        self.assertEqual(self.listed(), ["Docs/gone.jpg", "Docs/open.jpg"])

    def test_a_tick_asks_again_until_the_disk_answered(self):
        self.put("Docs/Private/%s.jpg" % WORD, "Docs/Databases/a.jpg")
        self.settings(yes("~/Docs"), schedule={"policy": "off"})
        self.run_()
        self.command(set={"locations": [yes("~/Docs"), no("~/Docs/Private")]})
        top = self.home / "Docs"
        self.addCleanup(os.chmod, str(top), 0o700)
        for mode, done in ((0o300, []), (0o700, [(1,)])):
            os.chmod(str(top), mode)
            self.tidy()
            self.assertEqual(self.listed(), ["Docs/Databases/a.jpg"])
            self.assertEqual(self.sql("SELECT 1 FROM meta WHERE key='finished_for'"), done)

    def test_a_yes_to_an_apps_entries_takes_no_name(self):
        transcript(self.projects, "-garden", SIDS[0], WORD)
        self.put("Docs/Private/a.jpg", "Docs/b.jpg")
        self.settings(yes("~/Docs"), schedule={"policy": "off"})
        self.run_()
        self.settings(yes("~/Docs"), no("~/Docs/Private"), schedule={"policy": "off"},
                      sources={"claude_transcripts": False})
        self.command(delete=["convo"])
        self.assertIn("removal: 1 documents taken out", self.tidy())
        self.assertEqual(self.listed(), ["Docs/Private/a.jpg", "Docs/b.jpg"])

    def test_what_is_due_is_never_made_less(self):
        """A name that goes asks for the log file to be emptied, and that alone rewrites no index and no other file."""
        got = self.python("""
import json
from hayfind import collect, common as C, removal
db = C.open_index()
ran = []
db.set_trace_callback(lambda s: ran.append(s.split()[0]) if s.startswith("VACUUM") or "rebuild" in s else None)
out = []
C.meta_set(db, "clean_done", "2026-12-01T00:00:00+00:00")
for due, note in ((None, 0), ("checkpoint", 0), ("files", 0), ("full", 0), (None, 1), ("checkpoint", 1)):
    db.execute("DELETE FROM meta WHERE key='clean_due'")
    if due:
        C.meta_set(db, "clean_due", due)
    if note:
        db.execute("INSERT INTO to_clean(what, value) VALUES ('doc', 'file:none')")
    removal.log_due(db)
    db.commit()
    del ran[:]
    out.append([C.meta_get(db, "clean_due"), removal.clean(db), len(ran), removal.due(db)])
print(json.dumps(out))
""")
        self.assertEqual([g[0] for g in got[:4]], ["checkpoint", "checkpoint", "files", "full"])
        self.assertEqual([g[1:] for g in got], [["done", n, None] for n in (0, 0, 2, 2, 2, 2)])


class NotInTheList(NamesBase):
    def test_a_name_leaves_the_file_with_its_entry(self):
        """Gone from the disk, renamed, readable now or left out: no byte of it stays, and the index isn't rewritten."""
        made = ["".join(secrets.choice(string.ascii_lowercase) for _ in range(14)) for _i in range(400)]
        self.put(*["Docs/%s.jpg" % w for w in made[:300]], *["Docs/Out/%s.jpg" % w for w in made[300:398]],
                 "Docs/%s.pages/x" % made[398], "Docs/%s.md" % made[399])
        self.settings(yes("~/Docs"))
        self.run_(cloud=("Docs/%s.md" % made[399],))
        self.assertEqual(len(self.listed()), 400)
        self.assertEqual(len(self.holding(*made[:1])), 1, "the control: a name that is held is found")
        os.unlink(str(self.home / ("Docs/%s.jpg" % made[0])))
        self.run_(cloud=("Docs/%s.md" % made[399],))
        self.assertEqual((self.holding(made[0]), self.vacuums), ([], 0))
        for w in made[1:120]:
            os.unlink(str(self.home / ("Docs/%s.jpg" % w)))
        for i, w in enumerate(made[120:140]):
            os.rename(str(self.home / ("Docs/%s.jpg" % w)), str(self.home / ("Docs/renamed%d.jpg" % i)))
        os.rename(str(self.home / ("Docs/%s.pages" % made[398])), str(self.home / "Docs/renamed.pages"))
        self.run_(cloud=("Docs/%s.md" % made[399],))
        self.assertEqual((self.holding(*made[:140], made[398]), self.vacuums), ([], 0))
        self.leave_out(yes("~/Docs"), no("~/Docs/Out"))
        self.run_("--source", "conversations")
        self.assertEqual((self.holding(*made[300:398]), self.vacuums), ([], 0))
        self.settings(yes("~/Docs"), names={"search": False})
        self.run_()
        self.assertEqual((self.holding(*made[140:300]), self.vacuums), ([], 0))
        self.assertEqual(self.files(), ["Docs/%s.md" % made[399]])

    def test_no_copy_of_a_row_stays_in_a_page(self):
        """SQLite moves rows from page to page and leaves copies behind, whatever secure_delete says: many rounds of the
        same made-up names, which a plain DELETE fails."""
        from hayfind.readers import names
        self.write("Docs/plan.md")
        self.settings(yes("~/Docs"))
        self.run_()
        self.w.stop_server()
        dice, held, gone = random.Random(23), {}, set()      # a DELETE leaves some of these in ten rounds of the 12
        db = self.w.db()
        names._overwrite(db)
        for _round in range(12):
            n = dice.choice((1, 5, 300, 900))
            sizes = [dice.choice((14, 40)) for _ in range(n)]
            made = ["".join(dice.choice(string.ascii_lowercase) for _ in range(size)) for size in sizes]
            db.execute("BEGIN IMMEDIATE")
            names._add(db, [(w, "Docs/" + w[:3], w + ".jpg", names.Entry("file", dice.choice((1, 10 ** 9)), "", 0), 0)
                            for w in made])
            db.commit()
            held = {w: i for i, w in db.execute("SELECT name_id, key FROM names")}
            out = dice.sample(sorted(held), min(len(held), dice.choice((1, 20, 98, 250))))
            names._drop(db, [held[w] for w in out])
            db.commit()
            db.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchall()
            gone.update(out)
            data = (self.w.state / "index.db").read_bytes()
            self.assertEqual([w for w in gone if w.encode() in data], [])
        self.assertEqual({w for (w,) in db.execute("SELECT key FROM names")}, set(held) - gone)
        db.close()

    def test_it_leaves_the_log_file_too(self):
        """SQLite's own (index.db-wal), which stays as it is while another program has the index open."""
        self.write("Docs/plan.md")
        self.settings(yes("~/Docs"))
        self.run_()
        other = self.w.db()
        self.addCleanup(other.close)
        other.execute("SELECT COUNT(*) FROM names").fetchall()
        self.put("Docs/%s.jpg" % WORD)
        self.run_()
        os.unlink(str(self.home / ("Docs/%s.jpg" % WORD)))
        self.run_()
        self.assertEqual((self.holding(WORD), self.vacuums), ([], 0))

    def test_two_names_with_one_short_key(self):
        """An entry that keeps no path has a key other paths have too, on purpose: here are two."""
        one, two = ("Docs/card 4111111111111111 no%d.jpg" % n for n in (472433, 908553))
        self.assertEqual(*[hashlib.sha256(p.encode()).hexdigest()[:10] for p in (one, two)])
        self.put(one, two, "Docs/z.jpg")
        os.utime(str(self.home / two), (1000000000, 1000000000))
        self.settings(yes("~/Docs"))
        name = [("Docs", "card [redacted: card-number] no%d.jpg" % n) for n in (472433, 908553)]
        for args in ((), (), ("--all",)):
            self.run_(*args)
            got = [x for x in self.listed() if isinstance(x, tuple)]
            self.assertEqual((got, len(self.listed())), (name[:1], 2), args)
        self.assertEqual(self.sql("SELECT COUNT(*) FROM names WHERE date LIKE '2001%'"), [(0,)])
        os.unlink(str(self.home / one))
        self.run_()
        self.assertEqual([x for x in self.listed() if isinstance(x, tuple)], name[1:])
        self.assertEqual(self.holding("no472433"), [])
        os.unlink(str(self.home / two))
        self.run_()
        self.assertEqual(self.listed(), ["Docs/z.jpg"])

    def test_a_name_the_scan_cant_clean_is_only_a_key(self):
        a, b, c = token(), token()[4:14], token()[4:14]
        self.put("Docs/curl -u bob:%s/%s.jpg" % (b, c), "Docs/open.jpg", "Docs/key %s.jpg" % a)
        self.settings(yes("~/Docs"))
        self.run_()
        self.nowhere(a, b, c)
        got = sorted(self.sql("SELECT withheld, folder, length(key), size, date FROM names WHERE withheld"))
        self.assertEqual([r[0] for r in got], [1, 2])
        self.assertEqual(got[1][1:], ("", 11, None, None))
        self.assertEqual(got[0][2], 11, "a key a secret could be worked out from")
        self.assertEqual(self.calls(("count", [], {}))[0], 2)
        os.unlink(str(self.home / ("Docs/key %s.jpg" % a)))
        os.unlink(str(self.home / "Docs/open.jpg"))
        self.run_()
        self.assertEqual(self.sql("SELECT withheld FROM names"), [(2,)])
        self.settings(yes("~/Docs"), names={"search": False})
        self.run_()
        self.assertEqual(self.sql("SELECT COUNT(*) FROM names"), [(0,)])

    def test_a_name_without_its_path_is_left_out_with_its_folder(self):
        t = token()
        self.put("Docs/Private/%s %s.jpg" % (WORD, t), "Docs/Private/curl -u bob:%s/%s.jpg" % (t[4:14], t[14:24]),
                 "Docs/open.jpg", "Docs/%s kept.jpg" % t)
        self.settings(yes("~/Docs"))
        self.run_()
        self.assertEqual(self.sql("SELECT COUNT(*) FROM names"), [(4,)])
        self.leave_out(yes("~/Docs"), no("~/Docs/Private/%s %s.jpg" % (WORD, t)), no("~/Docs/Private"))
        self.assertEqual((self.finds(WORD), self.listed()), ([], ["Docs/open.jpg"]))
        self.run_()                                      # what may be listed is back with the next run
        self.assertEqual(len(self.listed()), 2)

    def test_forgetting_a_file_inside_a_package_that_keeps_no_path(self):
        t = token()
        self.put("Docs/%s %s.pages/x.jpg" % (WORD, t), "Docs/open.jpg")
        self.settings(yes("~/Docs"))
        self.run_()
        self.assertEqual(len(self.listed()), 2)
        self.assertEqual(self.forget("Docs/%s %s.pages/x.jpg" % (WORD, t))["path"], None)
        for _i in range(2):
            self.assertEqual(self.listed(), ["Docs/open.jpg"])
            self.run_()
        self.nowhere(t)

    def test_forgotten_whatever_the_letter_case(self):
        self.put("Docs/Foto.jpg", "Docs/open.jpg")
        self.settings(yes("~/Docs"))
        self.run_()
        self.forget("Docs/Foto.jpg")
        os.rename(str(self.home / "Docs/Foto.jpg"), str(self.home / "Docs/FOTO.jpg"))
        self.run_()
        self.assertEqual(self.listed(), ["Docs/open.jpg"])

    def test_left_out_from_the_start(self):
        nfd = unicodedata.normalize("NFD", "Gärten")
        self.put("Docs/open.jpg", "Docs/Private/%s.jpg" % WORD, "Docs/%s/%s.jpg" % (nfd, WORD),
                 "Docs/marked/%s.jpg" % WORD, "Docs/marked/Deep.pages/x", "Docs/scrap-1/%s.jpg" % WORD,
                 "Docs/%s.tmp" % WORD, ".ssh/%s.jpg" % WORD, "Docs/.ssh/%s.jpg" % WORD, "Docs/Data/%s.jpg" % WORD)
        (self.home / "Docs/marked/.hayfind-ignore").write_text("")
        self.settings(yes("~/Docs"), no(str(self.home / "docs/PRIVATE")),
                      no(str(self.home / "Docs" / unicodedata.normalize("NFC", "gärten"))),
                      no(DATA + str(self.home / "Docs/Data")), exclude={"patterns": ["scrap-*", "*.tmp"]})
        self.run_()
        self.assertEqual(self.listed(), ["Docs/open.jpg"])
        self.nowhere(WORD)

    def test_a_link_lists_nothing(self):
        self.put("Private/%s.jpg" % WORD, "Docs/a.jpg")
        os.symlink(str(self.home / "Private"), str(self.home / "Docs/way"))
        os.symlink(str(self.home / "Private" / (WORD + ".jpg")), str(self.home / "Docs" / (WORD + "2.jpg")))
        self.settings(yes("~/Docs"), no("~/Private"))
        self.run_()
        self.assertEqual(self.listed(), ["Docs/a.jpg"])
        self.nowhere(WORD)

    def test_a_folder_swapped_for_a_link_while_the_walk_is_on(self):
        """No file is opened, so no check at an open would notice that these are the names of a private folder. A
        document read before stays."""
        self.put("Docs/far/open.jpg", "Docs/z.jpg", "Private/%s.jpg" % WORD, "Private/%s.pages/x" % WORD,
                 "Private/%s.md" % WORD, "Private/deep/%s.mov" % WORD)
        self.write("Docs/far/text.md")
        self.settings(yes("~/Docs"), no("~/Private"))
        self.run_()
        self.assertEqual(self.listed(), ["Docs/far/open.jpg", "Docs/z.jpg"])
        self.run_("--source", "files", cloud=("Private/%s.md" % WORD,), swap=["Docs/far", "Private"])
        self.assertTrue((self.home / "Docs/far").is_symlink(), "the folder wasn't swapped")
        self.assertEqual((self.listed(), self.files()), (["Docs/z.jpg"], ["Docs/far/text.md"]))
        self.nowhere(WORD)

    def test_a_folder_that_was_always_reached_another_way(self):
        self.put("Real/far/open.jpg")
        os.symlink(str(self.home / "Real"), str(self.home / "Way"))
        for top in (str(self.home / "Way"), DATA + str(self.home / "Real"), str(self.home / "real")):
            self.w.profile(dict(self.on, roots=[top]))
            self.run_()
            self.assertEqual(self.listed(), ["far/open.jpg"], top)

    def test_left_out_later_is_gone_when_the_command_returns(self):
        self.put("Docs/open.jpg", "Docs/Private/%s.jpg" % WORD, "Docs/Private/%s.pages/x" % WORD)
        self.settings(yes("~/Docs"))
        self.run_()
        self.assertEqual(len(self.listed()), 3)
        self.leave_out(yes("~/Docs"), no("~/docs/private"))
        self.assertEqual(self.listed(), ["Docs/open.jpg"])
        self.run_("--source", "conversations")           # any run does the clean-up
        self.nowhere(WORD)

    def test_left_out_by_hand_goes_with_a_run_that_reads_no_file(self):
        self.put("Docs/open.jpg", "Docs/Private/%s.jpg" % WORD)
        self.settings(yes("~/Docs"))
        self.run_()
        self.settings(yes("~/Docs"), no("~/Docs/Private"))
        self.run_("--source", "conversations")
        self.nowhere(WORD)
        self.assertEqual(self.listed(), ["Docs/open.jpg"])

    def test_left_out_while_its_folder_cant_be_looked_at(self):
        self.put("Docs/far/Private/%s.jpg" % WORD, "Docs/far/open.jpg")
        self.settings(yes("~/Docs"))
        self.run_()
        self.settings(yes("~/Docs"), no("~/Docs/far/Private"))
        self.run_(cloud=("Docs/far",))
        self.assertEqual(self.listed(), ["Docs/far/open.jpg"])
        self.nowhere(WORD)

    def test_forgotten_by_path_or_id(self):
        self.put("Docs/%s.jpg" % WORD, "Docs/%s.mov" % WORD, "Docs/open.jpg")
        self.settings(yes("~/Docs"))
        self.run_()
        key = self.sql("SELECT key FROM names WHERE name LIKE '%.mov'")[0][0]
        self.assertEqual(self.forget(str(self.home / "Docs" / (WORD + ".jpg")))["path"], "Docs/%s.jpg" % WORD)
        self.forget("name:" + key)
        self.assertEqual(self.listed(), ["Docs/open.jpg"])
        self.forget("Docs/none.jpg", rc=1)
        self.run_()
        self.assertEqual(self.listed(), ["Docs/open.jpg"])

    def test_a_package_with_a_forgotten_file(self):
        self.write("Docs/%s.textbundle/text.md" % WORD, "Docs/Second.textbundle/text.md",
                   "Docs/Third.textbundle/text.md")
        self.settings(yes("~/Docs"))
        self.run_()
        self.assertEqual(len(self.listed()), 3)
        self.forget("Docs/%s.textbundle/text.md" % WORD)       # after it was listed
        self.assertEqual(self.listed(), ["Docs/Second.textbundle", "Docs/Third.textbundle"])
        self.run_()
        self.assertEqual(self.listed(), ["Docs/Second.textbundle", "Docs/Third.textbundle"])
        self.forget("Docs/Second.textbundle")                  # the package itself: its text goes too
        self.assertEqual((self.listed(), self.files()), (["Docs/Third.textbundle"], ["Docs/Third.textbundle/text.md"]))
        self.settings(yes("~/Docs"), names={"search": False})
        self.run_()
        self.settings(yes("~/Docs"))
        self.forget("Docs/Third.textbundle/text.md")           # before it is listed
        self.run_()
        self.assertEqual((self.listed(), self.files()), ([], []))

    def test_a_forget_while_the_names_are_scanned(self):
        """The scan of many names takes a while, and the index isn't locked meanwhile."""
        self.write("Docs/%s.textbundle/text.md" % WORD)
        self.put("Docs/open.jpg")
        self.settings(yes("~/Docs"))
        script = self.w.base / "race.py"
        script.write_text(RACE, encoding="utf-8")
        rc, out, err = self.w.run(str(script), "Docs/%s.textbundle/text.md" % WORD)
        self.assertEqual(rc, 0, err[-2500:])
        self.assertIn("forgot meanwhile", out)
        self.assertEqual(self.listed(), ["Docs/open.jpg"])

    def test_forgotten_by_the_path_a_secret_is_in(self):
        t = token()
        self.put("Docs/key %s.jpg" % t)
        self.settings(yes("~/Docs"))
        self.run_()
        got = self.forget(str(self.home / ("Docs/key %s.jpg" % t)))
        self.assertEqual((got["path"], got["skipped_by"]), (None, "doc_id"))
        self.run_()
        self.assertEqual(self.listed(), [])
        self.nowhere(t)

    def test_a_secret_in_a_name(self):
        a, b, c = token(), token(), token()
        self.put("Docs/key %s end.jpg" % a, "Docs/dir %s/inner.jpg" % b, "Docs/card 4111 1111 1111 1111.jpg",
                 *["Docs/plain %d.jpg" % i for i in range(30)])
        (self.home / "Docs/away.pdf").write_bytes(b"x")
        os.rename(str(self.home / "Docs/away.pdf"), str(self.home / ("Docs/%s.pdf" % c)))
        self.settings(yes("~/Docs"))
        self.run_(cloud=("Docs/%s.pdf" % c,))
        self.nowhere(a, b, c, "4111 1111 1111 1111", "4111111111111111")
        held = [x for x in self.listed() if isinstance(x, tuple)]
        self.assertEqual(len(held), 4, held)
        self.assertEqual(len(self.listed()), 34)
        got = [n for n in self.calls(("search", ["key end"], {}))[0]]
        self.assertEqual([(n["path"], n["where"]) for n in got], [(None, "Docs")])
        before = self.sql("SELECT * FROM names")
        self.run_(cloud=("Docs/%s.pdf" % c,))
        self.assertEqual(self.sql("SELECT * FROM names"), before, "scanned and stored again")
        self.run_("--source", "conversations")
        self.assertIn("Docs", [f for f, _n in [x for x in self.listed() if isinstance(x, tuple)]])
        self.forget(got[0]["id"])
        self.run_(cloud=("Docs/%s.pdf" % c,))
        self.assertEqual(self.finds("key end"), [])
        self.nowhere(a)

    def test_a_card_number_and_no_other_secret(self):
        """The scan for secrets says nothing of it, only the rule for cards."""
        self.put("Docs/card 4111 1111 1111 1111.jpg", "Docs/open.jpg")
        self.settings(yes("~/Docs"))
        self.run_()
        self.nowhere("4111 1111 1111 1111", "4111111111111111")
        self.assertEqual(len(self.listed()), 2)

    def test_a_refused_name_is_in_no_log(self):
        self.put("Docs/id_rsa", "Docs/login.keychain-db", "Docs/open.jpg")
        self.settings(yes("~/Docs"))
        self.run_()
        self.assertEqual(self.listed(), ["Docs/open.jpg"])
        self.nowhere("id_rsa", "login.keychain-db")


@unittest.skipUnless(OLD_WHEEL, "HAYFIND_TEST_OLD_WHEEL names no 0.1.6 wheel")
class BackTo016(NamesBase):
    def test_016_works_on_an_index_with_the_list(self):
        self.put("Docs/garland.jpg")
        self.write("Docs/plan.md")
        self.w.profile(dict(self.on, roots=[str(self.home / "Docs")]))
        self.run_()
        self.assertEqual(self.listed(), ["garland.jpg"])
        old = self.w.base / "old"
        with zipfile.ZipFile(OLD_WHEEL) as z:
            z.extractall(str(old))
        self.write("Docs/later.md")
        self.w.profile({"roots": [str(self.home / "Docs")]})
        rc, _out, err = self.w.run(str(old / "hayfind" / "libexec" / "hayfind-run"), "collect", "--json")
        self.assertEqual(rc, 0, err[-2000:])
        rc, out, err = self.w.run(str(old / "hayfind" / "libexec" / "hayfind"), "search", "firewood", "--exact", "--json",
                                  "--no-log")
        self.assertEqual((rc, len(json.loads(out)["results"])), (0, 2), err[-2000:])
        self.w.stop_server()
        self.w.profile(dict(self.on, roots=[str(self.home / "Docs")]))
        self.run_()
        self.assertEqual((self.files(), self.listed()), (["later.md", "plan.md"], ["garland.jpg"]))


assert TEXT
