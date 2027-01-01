"""test_s_key_cleanup.py: what a newer secret rule takes out of a document that is indexed already, whole programs end to end.

    scripts/run-tests.sh test_s_key_cleanup

A child process whose scan doesn't know Markdown's escapes indexes a file, a conversation, a note, a reminder and a file
that is only in iCloud afterwards, each with an invented key of its own written with a backslash. The first run after the
update cleans them all: a file whose text holds an escape is made anew, and written where its text is another one now, and
the stored text of every other document goes through the scan where it lies, whatever its source, whether that is on, and
whether the original is still there. Later an ordinary run leaves an unchanged document as it is. `collect --all` reads
every document again, except a file whose text isn't on the disk; and once a key is taken out, the clean-up is due, so that it
stands in none of hayfind's files after that run, or after the first run 24 hours after the last clean-up. So it is when
an edit takes out of the file what the index still held of a key; one that takes no secret out makes no clean-up due.
An unchanged file the secret scan can't finish keeps its old text and stops nothing else in that run, and it's tried again
a day later.

Invented files under a temp HOME; every program is a child process on this interpreter; stdlib only.
"""
from __future__ import annotations

import json
import os
import re
import secrets
import sqlite3
import string
import subprocess
import unittest

from _harness import SRC, require_temp_home     # noqa: E402

require_temp_home("test_s_key_cleanup")

from _collection_controls import CLI, transcript          # noqa: E402
from _reader_plugin import write_plugin          # noqa: E402
from _removal_checks import Base, SIDS, yes          # noqa: E402
from test_s_collect import apple, note_blob, pdf_bytes          # noqa: E402

B = "\\"
ALNUM = string.ascii_letters.replace("l", "").replace("L", "") + string.digits
NOTES = "Library/Group Containers/group.com.apple.notes/NoteStore.sqlite"
REMINDERS = "Library/Group Containers/group.com.apple.reminders/Container_v1/Stores/Data-1.sqlite"

# One collect. "old": the secret scan doesn't know the escapes, nor punctuation right after a key. "cloud": files whose text isn't on this disk.
RUN = r'''
import json, os, re, sys
sys.path.insert(0, %r)
from hayfind import common as C
from hayfind import collect, redact as X, removal
req = json.loads(sys.argv[1])
if req["old"]:
    X._ESCAPES = re.compile("(?!)")
    X._closings = X._inner = lambda t: iter(())
    collect._marks_again = lambda db, stop: None
from hayfind.readers import files as F
if req["broken"] == "scan":
    X.SCANNER = X.scanner.Scanner(X.SCANNER.name, "/usr/bin/false")
if req["broken"].startswith(("one", "first")):            # the scan can't finish any text with this word
                                                         # ("first": only the first time)
    whole, missed = X.scan_and_redact, []
    def not_that(items, *a, **kw):
        if any("quokkalantern" in t for _k, t in items) and not (missed and req["broken"].startswith("first")):
            missed.append(1)
            raise X.SecretScanError("invented")
        return whole(items, *a, **kw)
    X.scan_and_redact = not_that
if "budget" in req["broken"]:                            # its time for scans that fail is over with the first one
    collect._Left.LOST_S, collect.BATCH_DOCS = -1, 2
scans, limits = X.scan_and_redact, []
def timed(items, *a, **kw):
    limits.append(X.TIMEOUT_S)
    return scans(items, *a, **kw)
X.scan_and_redact = timed
if "stop" in req["broken"]:                              # the run has to end when it comes to the unchanged files
    init = collect._Left.__init__
    def ends(self, ctx, staging, stop, *more):
        init(self, ctx, staging, lambda: req["broken"] == "stop" or bool(missed), *more)
    collect._Left.__init__ = ends
if req["broken"] == "html":
    scan = X.redact_docs
    def forgets(docs, staging):
        import sqlite3
        db = sqlite3.connect(str(C.P.index_db))
        db.execute("DELETE FROM documents WHERE doc_id LIKE '%%then.md'")
        db.execute("INSERT OR IGNORE INTO forgotten(path, doc_id, at) VALUES ('Docs/then.md', 'file:Docs/then.md', 'now')")
        db.commit()
        return scan(docs, staging)
    X.redact_docs = forgets
if req["broken"] == "half":                             # the run has to end after one document that is cleaned in place
    collect.BATCH_DOCS, rest, asked = 1, collect._clean_again, []
    collect._clean_again = lambda db, staging, stats, stop, *more: rest(
        db, staging, stats, lambda: bool(asked) or bool(asked.append(1)), *more)
if req["broken"] == "looking":                          # the run has to end while the texts are looked through
    look = collect._marks_again
    class Many(object):
        def __init__(self, db):
            self.db = db
        def execute(self, sql, *a):
            rows = self.db.execute(sql, *a)
            return (r for r in rows for _i in range(1000)) if sql.startswith("SELECT doc_id, text") else rows
        def __getattr__(self, name):
            return getattr(self.db, name)
    collect._marks_again = lambda db, stop: look(Many(db), lambda: True)
if req["broken"] in (X.UNSCANNED, X.UNSLICEABLE):       # the scan's answer about any text with this word
    answer = X.scan_and_redact
    def unread(items, *a, **kw):
        res = answer(items, *a, **kw)
        for k, t in items:
            if "quokkalantern" in t:
                res[k] = (None, 1, [req["broken"]])
        return res
    X.scan_and_redact = unread
if req["broken"] == "meanwhile":                        # another program writes while the scan goes on
    before = X.scan_and_redact
    def slowly(*a, **kw):
        import sqlite3
        db = sqlite3.connect(str(C.P.index_db))
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("UPDATE chunks SET text='Other words.', text_hash='h' WHERE doc_id LIKE 'convo:%%'")
        db.execute("DELETE FROM documents WHERE doc_id LIKE 'note:%%'")
        db.commit()
        db.close()
        return before(*a, **kw)
    X.scan_and_redact = slowly
from hayfind.readers import child, mail, page            # they read here: no wall can stand in the suite's own
made, make, left = [], F.read_doc, [2 if req["broken"] == "html" else 1000]
def noted_doc(p, rel, *a):
    made.append(rel)
    d = make(p, rel, *a)
    if req["broken"] == "late":                             # the file went away when its text and names were read
        raise FileNotFoundError(p)
    return d
def slow(kind, copy):
    left[0] -= 1
    return {"eml": mail, "html": page}[kind].text(copy) if left[0] else child.Text(late=True)
F.read_doc, F.walled_text = noted_doc, slow
real, cloud = C.is_dataless, {os.stat(p).st_ino for p in req["cloud"]}
C.is_dataless = lambda st: real(st) or st.st_ino in cloud
seen, clean = [], removal.clean
def noted(db):
    seen.append([C.meta_get(db, removal.LATER), clean(db)])
    return seen[-1][1]
removal.clean = noted
rc = collect.main(req["args"])
print(json.dumps({"rc": rc, "clean": seen, "made": sorted(made), "limits": limits}))
''' % str(SRC)


def key():
    """(the key as a document writes it, the part of it that says it is still there)"""
    k = "".join(secrets.choice(ALNUM) for _ in range(36))
    return "ghp" + B + "_" + k, k


def ended():
    """A key of a kind that gitleaks takes only before a blank or a quotation mark."""
    return "npm" + "_" + "".join(secrets.choice("abcdefghijkmnopqrstuvwxyz0123456789") for _ in range(36))


class KeyCleanUp(Base):
    def run_(self, *args, **kw):
        return self.more(*args, **kw)["clean"]

    def more(self, *args, old=False, cloud=(), broken="", rc_=0):
        p = self.w.base / "one_run.py"
        p.write_text(RUN, encoding="utf-8")
        rc, out, err = self.w.run(str(p), json.dumps({"old": old, "broken": broken, "args": list(args) + ["--json"],
                                                     "cloud": [str(self.home / c) for c in cloud]}))
        self.assertEqual(rc, 0, err[-3000:])
        self.assertNotIn("Traceback", err)
        got = json.loads(out.splitlines()[-1])
        self.assertEqual(got["rc"], rc_, (out[-1500:], err[-1500:]))
        got["stats"] = next((json.loads(x) for x in out.splitlines() if x.startswith('{"') and "docs_unchanged" in x), {})
        return got

    def indexed(self, k):
        """The documents whose text has it."""
        return sorted({d.split(":")[0] + ":" + os.path.basename(d.split(":", 1)[1]) for d, in self.sql(
            "SELECT doc_id FROM chunks WHERE instr(text, ?)", k)})

    def files_with(self, *ks):
        """hayfind's files that hold one of these, as it was written or as the word index spells it: in small letters,
        and without the first ones where the word before begins alike. The copies of the Notes and Reminders databases
        that every run makes anew hold what the apps hold, so they don't count."""
        ends = [k[6:] for k in ks]
        return sorted({f for f, _w in self.holding(*(ends + [k.lower() for k in ends])) if not f.startswith("stores/")})

    def last_clean_up(self, hours):
        """As if the index had been written anew that long ago."""
        import datetime as dt
        at = dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=hours)
        self.sql("INSERT OR REPLACE INTO meta(key, value) VALUES ('clean_done', ?)", at.isoformat(timespec="seconds"))

    def left_since(self, hours=None):
        """When a run last left files the secret scan couldn't finish; with `hours`, as if it had been that long ago."""
        import datetime as dt
        if hours is not None:
            at = dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=hours)
            self.sql("UPDATE meta SET value=? WHERE key='scan_left'", at.isoformat(timespec="seconds"))
        return [v for v, in self.sql("SELECT value FROM meta WHERE key='scan_left'")]

    def noted(self):
        """As if the stored texts had been looked through already."""
        self.sql("INSERT OR REPLACE INTO meta(key, value) VALUES ('scan_readings', '2')")

    def world(self):
        self.keys = {n: key() for n in ("file", "convo", "note", "reminder", "cloud")}
        say = lambda n: "The robot's word is %s, he said." % self.keys[n][0]
        self.write("Docs/plan.md", words=say("file") + " See photo.jpg.")
        self.write("Docs/away.md", words=say("cloud"))
        (self.home / "Docs/photo.jpg").write_bytes(b"\x89")
        transcript(self.projects, "-garden", SIDS[0], say("convo"))
        import sqlite3
        from test_s_collect import build_notes
        p = self.home / NOTES
        p.parent.mkdir(parents=True)
        build_notes(None, path=p, notes=False)
        db = sqlite3.connect(str(p))
        db.execute("INSERT INTO ZICNOTEDATA(Z_PK, ZDATA) VALUES (100, ?)", (note_blob("Robot\n" + say("note")),))
        db.execute("INSERT INTO ZICCLOUDSYNCINGOBJECT(Z_PK, ZIDENTIFIER, ZTITLE1, ZFOLDER, ZMODIFICATIONDATE1, "
                   "ZCREATIONDATE3, ZISPASSWORDPROTECTED, ZMARKEDFORDELETION, ZNOTEDATA) VALUES "
                   "(10, 'NOTE-1', 'Robot', 1, ?, ?, 0, 0, 100)", (apple(2026, 10, 6), apple(2026, 9, 1)))
        db.commit()
        db.close()
        p = self.home / REMINDERS
        p.parent.mkdir(parents=True)
        db = sqlite3.connect(str(p))
        db.execute("CREATE TABLE ZREMCDREMINDER (Z_PK INTEGER PRIMARY KEY, ZCKIDENTIFIER TEXT, ZTITLE TEXT, ZNOTES TEXT, "
                   "ZCOMPLETED INTEGER, ZCREATIONDATE REAL, ZLASTMODIFIEDDATE REAL, ZDUEDATE REAL, ZCOMPLETIONDATE REAL, "
                   "ZLIST INTEGER, ZMARKEDFORDELETION INTEGER)")
        db.execute("CREATE TABLE ZREMCDBASELIST (Z_PK INTEGER PRIMARY KEY, ZNAME TEXT)")
        db.execute("INSERT INTO ZREMCDBASELIST VALUES (1, 'Errands')")
        db.execute("INSERT INTO ZREMCDREMINDER VALUES (1, 'REM-A', 'Oil the robot', ?, 0, ?, ?, NULL, NULL, 1, 0)",
                   (say("reminder"), apple(2026, 9, 2), apple(2026, 9, 2)))
        db.commit()
        db.close()
        self.rows(yes(self.home / "Docs"), sources={"apple_notes": True, "apple_reminders": True},
                  names={"search": True})
        self.run_(old=True)
        for n in ("file", "convo", "note", "reminder", "cloud"):
            self.assertEqual(len(self.indexed(self.keys[n][1])), 1, n)

    def has(self):
        return [n for n in ("file", "convo", "note", "reminder", "cloud") if self.indexed(self.keys[n][1])]

    def test_all_reads_every_document_again(self):
        self.world()
        self.noted()
        self.run_()
        self.assertEqual(self.has(), ["file", "convo", "note", "reminder", "cloud"])     # nothing had changed

        self.last_clean_up(25)
        got = self.run_("--all", cloud=["Docs/away.md"])
        self.assertEqual(self.has(), ["cloud"])
        self.assertEqual(got, [["full", "done"]])
        words = [k for _w, k in self.keys.values()]
        self.assertEqual(self.files_with(*[k for k in words if k != self.keys["cloud"][1]]), [])

        self.run_()                                      # its text is on the disk again, with the date it had, and its
                                                         # names were taken before
        self.assertEqual(self.has(), ["cloud"])
        self.last_clean_up(25)
        self.run_("--all")
        self.assertEqual((self.has(), self.files_with(*words)), ([], []))

    def upgraded(self):
        """As an index an earlier version made: nobody took the names out of its documents."""
        self.sql("DELETE FROM mentions")
        self.sql("DELETE FROM mention_marks")

    def marked(self):
        return sorted(os.path.basename(d) for d, in self.sql("SELECT doc_id FROM mention_marks"))

    def test_an_ordinary_run_after_the_upgrade(self):
        """Every document, the file made anew and the others where they lie, the one only in iCloud too."""
        self.world()
        self.upgraded()
        doc = "SELECT doc_id, date, born, date_last, first_seen, source_key FROM documents WHERE doc_id LIKE '%plan.md'"
        was = self.sql(doc)
        self.last_clean_up(25)
        got = self.more(cloud=["Docs/away.md"])
        self.assertEqual((self.has(), got["clean"], got["made"]), ([], [["full", "done"]], ["Docs/plan.md"]))
        self.assertEqual(self.files_with(*[k for _w, k in self.keys.values()]), [])
        self.assertEqual(self.said("secret-scan-again"), [{"documents": 5, "files": 0}])
        self.assertEqual(self.sql(doc), was)
        self.assertGreater(self.sql("SELECT COUNT(*) FROM mentions WHERE doc_id LIKE '%plan.md'")[0][0], 0)
        self.last_clean_up(25)
        got = self.more()                                # its text is on the disk again, for the names in it
        self.assertEqual((got["made"], got["clean"], self.has()), (["Docs/away.md"], [[None, None]], []))
        self.assertEqual(self.more()["made"], [])        # once

    def test_what_is_made_anew(self):
        """Only a file whose text holds an escape, and it's written only where the text is another one now."""
        self.write("Docs/none.md", words="No escape in C:" + B + "Users, see photo.jpg.")
        self.write("Docs/same.md", words="It costs 3" + B + ".50 and no more.")
        self.write("Docs/page.html", words="<p>The robot's word is %s.</p>" % key()[0])
        word = key()
        subprocess.run(["/usr/bin/textutil", "-convert", "docx", "-stdin", "-inputencoding", "utf-8", "-format", "txt", "-output",
                        str(self.home / "Docs/word.docx")], input=("The robot's word is %s." % word[0]).encode(), check=True)
        self.rows(yes(self.home / "Docs"))
        self.run_(old=True)
        rows = "SELECT c.chunk_id, c.text FROM chunks c WHERE doc_id LIKE '%%%s'"
        was = [self.sql(rows % n) for n in ("none.md", "same.md", "page.html")]
        gen = "SELECT value FROM meta WHERE key='index_gen'"
        self.assertEqual(len(self.indexed(word[1])), 1)
        self.upgraded()
        got = self.more()
        self.assertEqual([os.path.basename(r) for r in got["made"]], ["page.html", "same.md", "word.docx"])
        self.assertEqual(self.indexed(word[1]), [])
        now = [self.sql(rows % n) for n in ("none.md", "same.md", "page.html")]
        self.assertEqual(now[:2], was[:2])
        self.assertIn("[redacted: ", now[2][0][1])
        self.assertEqual((got["stats"].get("docs_changed"), got["stats"].get("docs_unchanged")), (2, 2), got["stats"])
        self.upgraded()
        was = self.sql(gen)
        self.assertEqual(len(self.more()["made"]), 3)
        self.assertEqual(self.sql(gen), was)             # nothing was written

    def punctuated(self):
        """An index whose scan didn't know punctuation after a key: one file with such a key, one that is only in iCloud
        afterwards, one with a key of no kind, and one that only has a date and a link there."""
        k = [ended(), ended()]
        self.write("Docs/a.md", words="The robot's word is %s. See photo.jpg." % k[0])
        self.write("Docs/away.md", words="Its other word, %s, he said." % k[1])
        self.write("Docs/plain.md", words="On 2026-10-01, see https://example.com/robot-2026-10-01.html. No word.")
        self.rows(yes(self.home / "Docs"))
        self.run_(old=True)
        self.assertEqual([len(self.indexed(x)) for x in k], [1, 1])
        return k

    def test_a_key_before_punctuation_after_the_upgrade(self):
        """In an index of an earlier version every file is read for its names, and the one with the key made anew."""
        k = self.punctuated()
        self.upgraded()
        self.last_clean_up(25)
        got = self.more()
        self.assertEqual([os.path.basename(r) for r in got["made"]], ["a.md", "away.md"])
        self.assertEqual((got["clean"], self.files_with(*k)), ([["full", "done"]], []))
        (text,), = self.sql("SELECT text FROM chunks WHERE doc_id LIKE '%/a.md'")
        self.assertIn("The robot's word is [redacted: npm-access-token]. See photo.jpg.", text)
        self.assertEqual(self.said("secret-scan-again"), [{"documents": 2, "files": 0}])
        self.assertEqual(self.more()["made"], [])

    def test_a_key_before_punctuation_in_an_index_whose_names_are_taken(self):
        """The files whose indexed text may hold one are read once more, and no other; one only in iCloud is cleaned where
        it lies, and read when it's on the disk again."""
        k = self.punctuated()
        self.assertEqual(self.marked(), ["a.md", "away.md", "plain.md"])
        self.last_clean_up(25)
        reads = len(self.said("mentions-read"))
        got = self.more(cloud=["Docs/away.md"])
        self.assertEqual([os.path.basename(r) for r in got["made"]], ["a.md"])
        self.assertEqual((got["clean"], self.files_with(*k)), ([["full", "done"]], []))
        self.assertEqual((self.said("secret-scan-again"), len(self.said("mentions-read"))),
                         ([{"documents": 2, "files": 2}], reads + 1))
        self.last_clean_up(25)
        self.assertEqual([os.path.basename(r) for r in self.more()["made"]], ["away.md"])
        self.assertEqual(self.files_with(*k), [])
        self.assertEqual(self.more()["made"], [])
        self.assertEqual(len(self.said("secret-scan-again")), 1)     # asked once

    def test_a_file_edited_after_the_upgrade_makes_the_clean_up_due(self):
        """What the edit took out was indexed with the key (collect._still_held)."""
        k = self.punctuated()
        self.noted()                                     # no file is read again for its text
        self.last_clean_up(25)
        self.write("Docs/a.md", words="The robot has no word any more.")
        self.assertEqual(self.run_(), [["full", "done"]])
        self.assertEqual(self.files_with(k[0]), [])

    def said(self, event):
        """What the log holds of an event, without its time."""
        out = []
        for p in sorted((self.w.state / "logs").glob("events-*.jsonl")):
            out += [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines()]
        return [{k: v for k, v in e.items() if k not in ("ts", "kind", "pid")} for e in out if e["kind"] == event]

    def test_what_cant_be_finished_comes_up_again(self):
        """The secret scan fails, or a page can't be made: the old text stays, unmarked, and a later run cleans it. What was
        forgotten, before the run or while the scan went on, doesn't come back."""
        k = [key(), key(), key()]
        self.write("Docs/a.md", words="The robot's word is %s." % k[0][0])
        self.write("Docs/page.html", words="<p>The robot's word is %s.</p>" % k[1][0])
        self.write("Docs/gone.md", words="The robot's word is %s." % k[2][0])
        self.write("Docs/then.md", words="The robot's word is %s." % k[2][0])
        self.rows(yes(self.home / "Docs"))
        self.run_(old=True)
        self.upgraded()
        self.assertEqual(self.w.run(CLI, "forget", "file:Docs/gone.md")[0], 0)
        self.more(broken="scan")                         # for no file at all: the run is over all the same
        self.assertEqual((len(self.indexed(k[0][1])), len(self.indexed(k[1][1])), self.marked()), (1, 1, []))
        self.assertEqual(self.said("secret-scan-left"), [{"files": 3}])
        self.left_since(25)
        self.run_(broken="html")                         # and then.md is forgotten during the scan
        self.assertEqual((len(self.indexed(k[0][1])), len(self.indexed(k[1][1])), self.marked()), (0, 1, ["a.md"]))
        self.run_()
        self.assertEqual((len(self.indexed(k[1][1])), self.marked()), (0, ["a.md", "page.html"]))
        self.assertEqual([d for d, in self.sql("SELECT doc_id FROM documents WHERE doc_id LIKE '%.md'")], ["file:Docs/a.md"])

    def test_one_file_the_scan_cant_finish_stops_nothing_else(self):
        """Among seven others: its text and its missing mark stay, the others are made anew, what is gone from the disk
        goes, and the log has a number and no name. A run a day later tries it again."""
        k = [key() for _ in range(7)]
        for i, (word, _part) in enumerate(k):
            self.write("Docs/n%d.md" % i, words="The robot's word is %s%s." % (word, ", quokkalantern" * (i == 3)))
        self.write("Docs/plain.md", words="No key and no escape, quokkalantern. See photo.jpg.")
        self.write("Docs/away.md", words="It goes.")
        self.rows(yes(self.home / "Docs"))
        self.run_(old=True)
        self.upgraded()
        (self.home / "Docs/away.md").unlink()
        got = self.more(broken="one")
        self.assertEqual([len(self.indexed(part)) for _w, part in k], [0, 0, 0, 1, 0, 0, 0])
        self.assertEqual(self.marked(), ["n%d.md" % i for i in (0, 1, 2, 4, 5, 6)])
        docs = [os.path.basename(d) for d, in self.sql("SELECT doc_id FROM documents ORDER BY 1")]
        self.assertEqual(docs, ["n%d.md" % i for i in range(7)] + ["plain.md"])
        self.assertEqual((got["stats"].get("docs_changed"), got["stats"].get("docs_unchanged")), (6, 2), got["stats"])
        self.assertEqual(self.said("secret-scan-left"), [{"files": 2}])
        self.assertEqual(self.told(), (2, ["2 documents couldn't be scanned for keys and passwords. What hayfind had of them "
                                           "stays searchable; of new ones that's only the name. hayfind may try "
                                           "again by itself; `hayfind collect --all` tries again at once."]))
        self.left_since(25)
        self.more()
        self.assertEqual(self.indexed(k[3][1]), [])
        self.assertEqual(self.marked(), ["n%d.md" % i for i in range(7)] + ["plain.md"])
        self.assertEqual((len(self.said("secret-scan-left")), self.told()), (1, (None, [])))

    def told(self):
        """What status says of the files that were left: the number in --json, and the lines."""
        out = self.w.run(CLI, "status", "--no-scan")[1]
        got = json.loads(self.w.run(CLI, "status", "--no-scan", "--json")[1]).get("scan_left")
        if got:
            self.assertEqual((sorted(got), [got["since"]]), (["documents", "since"], self.left_since()))
        return got and got["documents"], [x for x in out.splitlines() if "be scanned for keys" in x]

    def test_when_the_time_for_failing_scans_is_over(self):
        """Two batches of two: the one the scan can't finish is left whole, without halves; the other still has its turn."""
        k = [key() for _ in range(4)]
        for i, (word, _part) in enumerate(k):
            self.write("Docs/n%d.md" % i, words="The robot's word is %s%s." % (word, ", quokkalantern" * (i == 0)))
        self.rows(yes(self.home / "Docs"))
        self.run_(old=True)
        self.upgraded()
        self.more(broken="one, no budget")
        still = [i for i in range(4) if self.indexed(k[i][1])]
        self.assertEqual((still[0], len(still), len(self.marked())), (0, 2, 2))
        self.assertEqual(self.said("secret-scan-left"), [{"files": 2}])

    def test_what_was_left_waits_a_day(self):
        """Until then no run reads an unchanged file once more, on this disk or only in iCloud, and a new file goes in as
        ever; `collect --all` doesn't wait, and a run that leaves nothing ends the wait."""
        k, away = key(), {"cloud": ["Docs/away.md"]}
        self.write("Docs/a.md", words="The robot's word is %s, quokkalantern." % k[0])
        self.write("Docs/away.md", words="No key, quokkalantern. See photo.jpg.")
        self.rows(yes(self.home / "Docs"))
        self.run_(old=True)
        self.upgraded()

        self.more(broken="one", **away)
        self.assertEqual((self.marked(), len(self.left_since()), self.said("secret-scan-left")), ([], 1, [{"files": 2}]))
        reads = len(self.said("mentions-read"))
        for hours in (None, 23):
            was = self.left_since(hours)
            self.write("Docs/new%s.md" % hours, words="A robot. See photo.jpg.")
            got = self.more(**away)                      # the scan would finish them now
            self.assertEqual([os.path.basename(r) for r in got["made"]], ["new%s.md" % hours])
            self.assertEqual((len(self.indexed(k[1])), self.left_since()), (1, was))
        self.assertEqual(self.marked(), ["new23.md", "newNone.md"])
        self.assertEqual((len(self.said("secret-scan-left")), len(self.said("mentions-read"))), (1, reads))
        for n, hours in enumerate((25, -5)):             # a day later, or a clock that was wrong
            was = self.left_since(hours)
            got = self.more(broken="one", **away)
            self.assertEqual([os.path.basename(r) for r in got["made"]], ["a.md"])
            self.assertEqual(len(self.said("secret-scan-left")), 2 + n)
            self.assertNotEqual(self.left_since(), was)
        self.more("--all")
        self.assertEqual((self.indexed(k[1]), self.left_since()), ([], []))
        self.assertEqual(self.marked(), ["a.md", "away.md", "new23.md", "newNone.md"])

    def test_a_stop_right_after_a_batch_with_a_new_file(self):
        """The scan of both failed, the new one went in by itself, and the run had to stop before the other's turn: it
        isn't tried any more and waits, or a run with a short time limit would come to it every time."""
        k = key()
        self.write("Docs/a.md", words="The robot's word is %s, quokkalantern." % k[0])
        self.rows(yes(self.home / "Docs"))
        self.run_(old=True)
        self.upgraded()
        self.write("Docs/new.md", words="A robot. See photo.jpg.")
        self.more(broken="first, then stop")
        self.assertEqual((len(self.indexed(k[1])), self.marked()), (1, ["new.md"]))
        self.assertEqual((self.said("secret-scan-left"), len(self.left_since())), ([{"files": 1}], 1))
        self.assertEqual(self.more()["made"], [])

    def test_a_run_that_has_to_stop_keeps_what_it_read(self):
        """Nothing was wrong with the scan, so nothing is left and nothing waits."""
        k = key()
        self.write("Docs/a.md", words="The robot's word is %s." % k[0])
        self.write("Docs/b.md", words="No key. See photo.jpg.")
        self.rows(yes(self.home / "Docs"))
        self.run_(old=True)
        self.upgraded()
        self.more(broken="stop")
        self.assertEqual((self.indexed(k[1]), self.marked()), ([], ["a.md", "b.md"]))
        self.assertEqual((self.said("secret-scan-left"), self.left_since()), ([], []))

    def test_a_file_whose_text_was_left_gets_no_mark(self):
        """Also when the scan of its names, right after, would do."""
        k = key()
        self.write("Docs/a.md", words="The robot's word is %s, quokkalantern. See photo.jpg." % k[0])
        self.rows(yes(self.home / "Docs"))
        self.run_(old=True)
        self.upgraded()
        self.more(broken="first")
        self.assertEqual((len(self.indexed(k[1])), self.marked()), (1, []))
        self.assertEqual(self.said("secret-scan-left"), [{"files": 1}])
        self.assertEqual(self.told(), (1, ["1 document couldn't be scanned for keys and passwords. What hayfind had of it stays "
                                           "searchable; if it's new, that's only its name. hayfind may try again by itself; "
                                           "`hayfind collect --all` tries again at once."]))

    def test_a_file_that_goes_away_while_its_made_anew_gets_no_mark(self):
        """What the index holds of it is cleaned where it lies all the same."""
        k = key()
        self.write("Docs/a.md", words="The robot's word is %s. See photo.jpg." % k[0])
        self.rows(yes(self.home / "Docs"))
        self.run_(old=True)
        self.upgraded()
        self.assertEqual(self.more(broken="late")["made"], ["Docs/a.md"])
        self.assertEqual((self.indexed(k[1]), self.marked(), self.left_since()), ([], [], []))
        self.more()
        self.assertEqual((self.indexed(k[1]), self.marked()), ([], ["a.md"]))

    def test_a_key_in_a_pages_title(self):
        k = key()
        self.write("Docs/page.html", words="<title>%s</title><p>A robot. See photo.jpg.</p>" % k[0])
        self.rows(yes(self.home / "Docs"))
        self.run_(old=True)
        self.assertEqual(self.sql("SELECT title FROM documents"), [(k[0],)])
        self.upgraded()
        self.last_clean_up(25)
        self.assertEqual(self.run_(), [["full", "done"]])
        self.assertEqual(self.files_with(k[1]), [])

    def test_a_key_in_the_path_of_a_conversations_file(self):
        """It stands in no text of the conversation, only beside it."""
        for how in (["--all"], []):                      # read again, and cleaned where it lies
            with self.subTest(how=how):
                self.path_of_a_file(*how)

    def path_of_a_file(self, *how):
        k = key()
        self.sql("DELETE FROM meta WHERE key='scan_readings'") if (self.w.state / "index.db").exists() else None
        self.write("Docs/a.md", words="A robot.")
        p = transcript(self.projects, "-garden", SIDS[0], "A robot in the garden")
        with open(str(p), "a", encoding="utf-8") as f:
            f.write(json.dumps({"type": "assistant", "message": {"role": "assistant", "content": [
                {"type": "tool_use", "name": "Write", "input": {"file_path": "/somewhere/%s.md" % k[0], "content": "x"}}]},
                "timestamp": "2026-10-01T20:32:00Z", "sessionId": SIDS[0], "cwd": "/somewhere", "isSidechain": False}) + "\n")
        self.rows(yes(self.home / "Docs"))
        self.run_(old=True)
        self.assertEqual((self.indexed(k[1]), self.sql("SELECT path FROM session_files")), ([], [("/somewhere/%s.md" % k[0],)]))
        self.last_clean_up(25)
        self.assertEqual(self.run_(*how), [["full", "done"]])
        self.assertEqual(self.files_with(k[1]), [])
        self.assertEqual(self.sql("SELECT path FROM session_files"), [("/somewhere/[redacted: github-pat].md",)])

    def test_a_new_file_the_scan_cant_finish_is_put_aside(self):
        """Also beside unchanged files that are read again: those are cleaned, and the next run tries it again."""
        old = key()
        self.write("Docs/a.md", words="The robot's word is %s." % old[0])
        self.rows(yes(self.home / "Docs"))
        self.run_(old=True)
        self.upgraded()
        self.write("Docs/new.md", words="quokkalantern")
        self.assertEqual(self.more(broken="one")["stats"]["put_aside"], 1)
        self.assertEqual(self.sql("SELECT text FROM chunks WHERE doc_id='file:Docs/new.md'"), [("File: Docs/new.md",)])
        self.assertEqual(self.indexed(old[1]), [])
        self.more()
        self.assertEqual((self.indexed(old[1]), self.marked()), ([], ["a.md", "new.md"]))

    def test_the_old_text_of_a_file_put_aside(self):
        """What the index keeps of it is cleaned where it lies, before the file's new text can be read."""
        k = key()
        self.write("Docs/a.md", words="The robot's word is %s." % k[0])
        self.rows(yes(self.home / "Docs"))
        self.run_(old=True)
        self.last_clean_up(25)
        self.assertEqual(len(self.indexed(k[1])), 1)
        self.write("Docs/a.md", words="Now it says quokkalantern and %s." % k[0])
        got = self.more(broken="one")
        self.assertEqual((got["stats"]["put_aside"], got["clean"]), (1, [["full", "done"]]))
        self.assertEqual((self.indexed(k[1]), self.files_with(k[1])), ([], []))
        self.assertEqual(len(self.sql("SELECT 1 FROM chunks WHERE text LIKE '%word is%'")), 1)

    def test_an_edit_that_takes_out_what_the_index_still_held(self):
        """A plain key was taken out when the file was indexed, one written with a backslash wasn't. The edit deletes
        the plain one, so that as many are taken out as before; or the one with the backslash, or the whole text."""
        for name, edit in (("plain", "The robot's word is {1}, he said."),
                           ("other", "The robot's word is {0}, he said."), ("both", "The robot said nothing.")):
            with self.subTest(gone=name):
                plain, other = key(), key()
                words = "The robot's word is {0}, he said."
                self.write("Docs/%s.md" % name, words=(words + "\n\nAnd then it was {1}, he said.").format(
                    plain[0].replace(B, ""), other[0]))
                self.rows(yes(self.home / "Docs"))
                self.run_(old=True)
                self.assertEqual((self.indexed(plain[1]), len(self.indexed(other[1]))), ([], 1))
                self.last_clean_up(25)
                self.write("Docs/%s.md" % name, words=edit.format(plain[0].replace(B, ""), other[0]))
                self.assertEqual(self.run_(), [["full", "done"]])
                self.assertEqual(self.files_with(plain[1], other[1]), [])

    def test_an_edit_of_a_text_the_scan_cant_finish(self):
        """What the index held of the file can't be judged, so the clean-up is due. That scan has the short time limit."""
        k = key()
        self.write("Docs/a.md", words="The robot's word is %s, quokkalantern." % k[0])
        self.rows(yes(self.home / "Docs"))
        self.run_(old=True)
        self.last_clean_up(25)
        self.write("Docs/a.md", words="The robot said nothing.")
        got = self.more(broken="one")
        self.assertEqual((got["clean"], got["limits"][1]), ([["full", "done"]], 120))
        self.assertLess(got["limits"][0], 41)            # the file as it is now, by itself
        self.assertEqual(self.files_with(k[1]), [])

    def test_an_edit_of_a_harmless_escape_makes_nothing_due(self):
        self.write("Docs/plan.md", words="It costs 3" + B + ".50 and no more.")
        self.rows(yes(self.home / "Docs"))
        self.run_()
        self.last_clean_up(25)
        self.write("Docs/plan.md", words="It costs 4" + B + ".50 and no more.")
        self.assertEqual(self.run_(), [[None, None]])

    def test_the_clean_up_waits_for_its_24_hours(self):
        self.world()
        k = self.keys["file"][1]
        self.last_clean_up(3)
        self.assertEqual(self.run_("--all"), [["full", None]])
        self.assertEqual(self.has(), [])
        self.assertIn("index.db", self.files_with(k))
        self.last_clean_up(25)
        self.assertEqual(self.run_(), [["full", "done"]])
        self.assertEqual(self.files_with(k), [])

    def test_a_changed_file(self):
        """Read again because it changed: the same, and an edit that has nothing to do with a secret makes nothing due."""
        self.world()
        self.last_clean_up(25)
        self.write("Docs/plan.md", words="The robot's word is %s, she said." % self.keys["file"][0])
        self.assertEqual(self.run_(), [["full", "done"]])
        self.assertEqual(self.files_with(self.keys["file"][1]), [])
        self.last_clean_up(25)
        self.write("Docs/plan.md", words="The robot's word is %s, they said." % self.keys["file"][0])
        self.assertEqual(self.run_(), [[None, None]])

    # -------------------------------------------------------------- the texts of every source, where they lie

    ALL = ("convo", "mail", "note", "reminder", "pdf", "plug-in")

    def sources(self, words="%s"):
        """One document of every source that no reader makes anew, each with an invented key and a full stop after it, as
        an earlier version stored them. `words` around the key."""
        self.keys = {n: ended() for n in self.ALL}
        say = lambda n: "The robot's word is %s. " % self.keys[n] + "It was said."
        transcript(self.projects, "-garden", SIDS[0], words % say("convo"))
        (self.home / "Docs").mkdir()
        (self.home / "Docs/order.eml").write_bytes(
            b"From: Shop <orders@shop.example>\r\nTo: Tester <tester@example.org>\r\nDate: Thu, 01 Oct 2026 10:00:00 +0100\r\n"
            b"Subject: The robot\r\nMIME-Version: 1.0\r\nContent-Type: text/plain; charset=utf-8\r\n\r\n"
            + say("mail").encode() + b"\r\n")
        (self.home / "Docs/robot.pdf").write_bytes(pdf_bytes(["The robot's word is", self.keys["pdf"] + ". It was said."]))
        import sqlite3
        from test_s_collect import build_notes
        p = self.home / NOTES
        p.parent.mkdir(parents=True)
        build_notes(None, path=p, notes=False)
        db = sqlite3.connect(str(p))
        db.execute("INSERT INTO ZICNOTEDATA(Z_PK, ZDATA) VALUES (100, ?)", (note_blob("Robot\n" + say("note")),))
        db.execute("INSERT INTO ZICCLOUDSYNCINGOBJECT(Z_PK, ZIDENTIFIER, ZTITLE1, ZFOLDER, ZMODIFICATIONDATE1, "
                   "ZCREATIONDATE3, ZISPASSWORDPROTECTED, ZMARKEDFORDELETION, ZNOTEDATA) VALUES "
                   "(10, 'NOTE-1', 'Robot', 1, ?, ?, 0, 0, 100)", (apple(2026, 10, 6), apple(2026, 9, 1)))
        db.commit()
        db.close()
        p = self.home / REMINDERS
        p.parent.mkdir(parents=True)
        db = sqlite3.connect(str(p))
        db.execute("CREATE TABLE ZREMCDREMINDER (Z_PK INTEGER PRIMARY KEY, ZCKIDENTIFIER TEXT, ZTITLE TEXT, ZNOTES TEXT, "
                   "ZCOMPLETED INTEGER, ZCREATIONDATE REAL, ZLASTMODIFIEDDATE REAL, ZDUEDATE REAL, ZCOMPLETIONDATE REAL, "
                   "ZLIST INTEGER, ZMARKEDFORDELETION INTEGER)")
        db.execute("CREATE TABLE ZREMCDBASELIST (Z_PK INTEGER PRIMARY KEY, ZNAME TEXT)")
        db.execute("INSERT INTO ZREMCDBASELIST VALUES (1, 'Errands')")
        db.execute("INSERT INTO ZREMCDREMINDER VALUES (1, 'REM-A', 'Oil the robot', ?, 0, ?, ?, NULL, NULL, 1, 0)",
                   (say("reminder"), apple(2026, 9, 2), apple(2026, 9, 2)))
        db.commit()
        db.close()
        texts = self.w.base / "texts"
        texts.mkdir()
        (texts / "robot.txt").write_text(say("plug-in"), encoding="utf-8")
        self.plug = {"plugin_paths": [str(write_plugin(self.w.base / "plugins"))], "readers": {"textdir": {"root": str(texts)}}}
        self.rows(yes(self.home / "Docs"), sources={"apple_notes": True, "apple_reminders": True}, **self.plug)
        self.run_(old=True)
        self.assertEqual(self.still(), list(self.ALL))

    def still(self):
        return [n for n in self.ALL if self.indexed(self.keys[n])]

    def whole(self):
        """The word index has a line for every chunk and no other, and every chunk the hash of its text."""
        from hayfind import common as C
        self.assertEqual(self.sql("SELECT rowid FROM fts ORDER BY 1"), self.sql("SELECT chunk_id FROM chunks ORDER BY 1"))
        for text, h in self.sql("SELECT text, text_hash FROM chunks"):
            self.assertEqual(C.sha256_text(text), h)

    ROWS = "SELECT doc_id, path, date, born, content_hash, source_key, state, n_chunks FROM documents ORDER BY 1"

    def test_every_source_is_cleaned_where_it_lies(self):
        """In the first run, without its reader reading it again; everything else of the documents stays, and it's done once."""
        self.sources()
        was, n = self.sql(self.ROWS), self.sql("SELECT COUNT(*) FROM chunks")
        self.last_clean_up(25)
        got = self.more()
        self.assertEqual((self.still(), got["clean"], got["made"]), ([], [["full", "done"]], []))
        self.assertEqual(self.files_with(*self.keys.values()), [])
        self.assertEqual((self.sql(self.ROWS), self.sql("SELECT COUNT(*) FROM chunks")), (was, n))
        self.assertEqual(len(self.sql("SELECT 1 FROM chunks WHERE instr(text, '[redacted: npm-access-token]. ')")), 6)
        self.whole()
        self.assertEqual((got["stats"].get("docs_changed"), self.sql("SELECT * FROM scan_again")), (6, []), got["stats"])
        self.assertEqual(self.said("secret-scan-again"), [{"documents": 6, "files": 0}])
        self.last_clean_up(25)
        self.assertEqual((self.run_(), len(self.said("secret-scan-again"))), ([[None, None]], 1))

    def test_the_old_texts_vectors_go(self):
        """Their hashes are noted for the next embedding step, which makes the new text's."""
        self.sources()
        old = {h for h, in self.sql("SELECT text_hash FROM chunks WHERE instr(text, 'npm')")}
        self.last_clean_up(3)
        self.run_()
        self.assertEqual({v for v, in self.sql("SELECT value FROM to_clean WHERE what='vector'")}, old)
        self.assertEqual(len(old), 6)

    def test_without_the_original_and_with_the_app_off(self):
        """No reader comes back to these: a conversation whose file is gone, a note and a reminder whose apps were turned
        off, a document of a plug-in that isn't installed any more."""
        self.sources()
        next(self.projects.rglob("*.jsonl")).unlink()
        transcript(self.projects, "-garden", SIDS[1], "The kettle stands beside the lamp")
        self.rows(yes(self.home / "Docs"), sources={"apple_notes": False, "apple_reminders": False})
        (n,), = self.sql("SELECT COUNT(*) FROM documents")
        self.last_clean_up(25)
        self.assertEqual((self.run_(), self.still()), ([["full", "done"]], []))
        self.assertEqual(self.sql("SELECT COUNT(*) FROM documents"), [(n + 1,)])        # and the other conversation
        self.assertEqual(self.files_with(*self.keys.values()), [])

    def test_a_run_that_ends_half_way_goes_on_in_the_next(self):
        self.sources()
        for n in (5, 4):
            self.more(broken="half")
            self.assertEqual((len(self.still()), len(self.sql("SELECT 1 FROM scan_again WHERE tried IS NULL"))), (n, n))
            self.whole()
        self.assertEqual((self.said("secret-scan-left"), self.told()), ([], (None, [])))      # not tried isn't left
        self.more()
        self.assertEqual((self.still(), self.sql("SELECT * FROM scan_again")), ([], []))
        self.assertEqual(len(self.said("secret-scan-again")), 1)         # looked through once

    def test_what_the_scan_cant_finish_stays_and_is_counted(self):
        """One conversation: the others are cleaned, status counts it, and it's tried again a day later, or at once by
        `collect --all`."""
        self.sources(words="%s quokkalantern")
        self.more(broken="one")
        self.assertEqual((self.still(), self.said("secret-scan-left")), (["convo"], [{"documents": 1}]))
        left = json.loads(self.w.run(CLI, "status", "--no-scan", "--json")[1])["scan_left"]
        self.assertEqual((left["documents"], sorted(left)), (1, ["documents", "since"]))
        self.assertEqual((self.more()["limits"], self.still()), ([], ["convo"]))
        self.more("--all", broken="one")
        self.assertEqual((self.still(), len(self.said("secret-scan-left"))), (["convo"], 2))
        db = self.w.state / "index.db"
        with sqlite3.connect(str(db)) as was, sqlite3.connect(":memory:") as kept:
            was.backup(kept)
            for how in ("later", "all"):
                kept.backup(was)
                if how == "later":
                    self.sql("UPDATE scan_again SET tried=tried-?", 25 * 3600)
                self.more(*["--all"] * (how == "all"))
                self.assertEqual((self.still(), self.told()), ([], (None, [])), how)

    def test_a_text_the_scan_gives_back_unread(self):
        """That text stays as it is, and its document is counted and tried again; the other documents are cleaned."""
        from hayfind import redact as X
        self.sources(words="%s quokkalantern")
        text = lambda: self.sql("SELECT chunk_id, text FROM chunks WHERE doc_id LIKE 'convo:%'")
        was = text()
        for rule in (X.UNSCANNED, X.UNSLICEABLE):
            self.more(broken=rule)
            left = json.loads(self.w.run(CLI, "status", "--no-scan", "--json")[1])["scan_left"]
            self.assertEqual((self.still(), text(), left["documents"]), (["convo"], was, 1))
            self.assertEqual(self.sql("SELECT tried IS NOT NULL, reader FROM scan_again"), [(1, 0)])
            self.sql("UPDATE scan_again SET tried=tried-?", 25 * 3600)
        self.more()
        self.assertEqual((self.still(), self.told()), ([], (None, [])))

    def test_a_stop_while_the_texts_are_looked_through(self):
        """Nothing counts as looked through then: the next run does all of it."""
        self.sources()
        self.more(broken="looking")
        self.assertEqual((self.still(), self.sql("SELECT * FROM scan_again")), (list(self.ALL), []))
        self.assertEqual((self.sql("SELECT value FROM meta WHERE key='scan_readings'"), self.said("secret-scan-again")), ([], []))
        self.more()
        self.assertEqual(self.still(), [])

    def test_dates_and_places_stay(self):
        """The new row of a chunk has the old one's place in the document, date and time."""
        self.sources()
        rows = lambda: self.sql("SELECT doc_id, seq, date, ts FROM chunks ORDER BY 1, 2")
        was = rows()
        self.assertTrue([1 for _d, _s, date, ts in was if date and ts])
        self.more()
        self.assertEqual((rows(), self.still()), (was, []))

    def test_only_in_the_extra_fields(self):
        """A document whose text and title hold no key; its other fields stay."""
        (self.home / "Docs").mkdir()
        (self.home / "Docs/robot.pdf").write_bytes(pdf_bytes(["The robot stands in the garden, between the lamp and the shed."],
                                                            title="A plan"))
        self.rows(yes(self.home / "Docs"))
        self.run_(old=True)
        k = ended()
        extra = json.loads(self.sql("SELECT extra FROM documents")[0][0])
        self.sql("UPDATE documents SET extra=?", json.dumps(dict(extra, pdf_title="Of %s, a plan" % k, pages=3)))
        self.last_clean_up(25)
        self.assertEqual(self.run_(), [["full", "done"]])
        self.assertEqual(json.loads(self.sql("SELECT extra FROM documents")[0][0]),
                         dict(extra, pdf_title="Of [redacted: npm-access-token], a plan", pages=3))
        self.assertEqual(self.files_with(k), [])

    def test_a_key_across_two_chunks(self):
        """The one beside a chunk that is read twice is scanned with it, so a key that is cut between them goes from both."""
        self.sources()
        pem = "-" * 5 + "%s RSA PRIVATE" + " KEY" + "-" * 5
        k = pem % "BEGIN" + "\n" + "\n".join(
            "".join(secrets.choice(ALNUM) for _ in range(64)) for _ in range(8)) + "\n" + pem % "END"
        (doc,), = self.sql("SELECT doc_id FROM chunks WHERE doc_id LIKE 'note:%'")
        from hayfind import common as C
        first, second = "Its word is %s.\n%s" % (self.keys["note"], k[:300]), k[300:] + "\nIt was said."
        self.sql("UPDATE chunks SET text=?, text_hash=? WHERE doc_id=?", first, C.sha256_text(first), doc)
        self.sql("INSERT INTO chunks(doc_id, seq, text, text_hash, redactions) VALUES (?, 1, ?, ?, 0)", doc, second,
                 C.sha256_text(second))
        self.sql("INSERT INTO fts(rowid, body) SELECT chunk_id, text FROM chunks WHERE doc_id=? AND seq=1", doc)
        self.last_clean_up(25)
        self.run_()
        (a,), (b,) = self.sql("SELECT text FROM chunks WHERE doc_id=? ORDER BY seq", doc)
        for line in k.split("\n")[1:-1]:
            self.assertNotIn(line[:20], a + b)
            self.assertNotIn(line[-20:], a + b)
        self.assertTrue(b.endswith("\nIt was said."), b)

    def pages_with_keys(self):
        """Two keys the scan doesn't know yet, each in the address of a page: (the keys, the addresses as they are stored).
        Two conversations link to the first page, one of them to the second."""
        k = [ended(), ended()]
        urls = ["https://example.com/a?page=%s&x=1" % x for x in k]
        for i, more in enumerate(("See %s and %s for a robot" % tuple(urls), "Also %s" % urls[0])):
            transcript(self.projects, "-garden", SIDS[i], more)
        self.write("Docs/plan.md", words="A robot.")
        self.rows(yes(self.home / "Docs"), sources={"page": True})
        self.run_(old=True)
        rows = [u for u, in self.sql("SELECT DISTINCT url_norm FROM links")]
        self.assertEqual(len(rows), 2)
        return k, [next(u for u in rows if x in u) for x in k]

    def no_page_left(self, k):
        """Nothing of the pages is there, nor queued to be fetched, and the conversations are whole but for the keys."""
        self.assertEqual(self.files_with(*k), [])
        self.assertEqual(self.sql("SELECT doc_id FROM documents WHERE source='page'"), [])
        self.assertEqual(os.listdir(str(self.w.state / "pages/snap")), [])
        self.assertEqual((self.w.state / "pages/manifest.jsonl").read_text(encoding="utf-8"), "")
        links = [u for u, in self.sql("SELECT url_norm FROM links")]
        self.assertTrue(links and all("[redacted" in u for u in links), links)
        texts = " ".join(t for t, in self.sql("SELECT text FROM chunks WHERE doc_id LIKE 'convo:%' ORDER BY doc_id, seq"))
        for words in ("See https://example.com/a?page=", "for a robot", "Also https://example.com/a?page="):
            self.assertIn(words, texts)
        rc, _out, err = self.w.run(CLI, "pages", "sync")
        self.assertEqual(rc, 0, err[-2000:])
        self.assertEqual({r for r in self.sql("SELECT status, reason FROM pages")}, {("skipped", "credentials")})

    def test_a_fetched_page_with_a_key_in_its_address(self):
        """It goes, with its copy, its row and the links to it, also when a conversation that named it is gone, and stays
        gone; nothing is fetched again."""
        k, urls = self.pages_with_keys()
        self.sql("INSERT INTO pages(url_norm, url, status, attempts) VALUES (?, ?, 'pending', 0)", urls[1], urls[1])
        self.page(urls[0], "quokkalantern", "p0.md")
        self.run_(old=True)
        self.assertEqual(self.sql("SELECT d.doc_id, d.state FROM fts JOIN chunks c ON c.chunk_id=fts.rowid JOIN documents d "
                                  "USING(doc_id) WHERE fts MATCH 'quokkalantern'"), [("page:" + urls[0], "live")])
        (self.projects / "-garden" / (SIDS[0] + ".jsonl")).unlink()
        for _i in range(2):
            self.last_clean_up(25)
            self.run_()
            self.no_page_left(k)

    def test_a_copy_of_a_page_that_was_never_indexed(self):
        """Its address has a key in it, so it isn't taken into the index, and the copy goes with the link."""
        k, urls = self.pages_with_keys()
        for i, u in enumerate(urls):
            self.page(u, "quokkalantern", "p%d.md" % i)
        for _i in range(2):
            self.last_clean_up(25)
            self.run_()
            self.no_page_left(k)

    def test_a_page_whose_address_has_a_word_of_the_conversation(self):
        """The scan finds nothing in the address by itself, where the key goes on from another word, but it finds the key in
        the conversation: the page stays, and so does its link, by which it's found. A link to a page that isn't in the
        index is cleaned."""
        word = ended()
        urls = ["https://example.com/%s%s" % (n, word) for n in ("beds", "sheds")]
        transcript(self.projects, "-garden", SIDS[0], "The robot's word is %s. See https://example.com/lamp" % word)
        self.write("Docs/plan.md", words="A robot.")
        self.rows(yes(self.home / "Docs"), sources={"page": True})
        self.more()
        self.assertEqual(self.indexed(word), [])
        text, = self.sql("SELECT chunk_id, text FROM chunks WHERE doc_id LIKE 'convo:%'")
        for u in urls:
            self.sql("INSERT INTO links SELECT ?, session_id, kind, first_ts FROM links LIMIT 1", u)
        self.page(urls[0], "quokkalantern", "beds.md")
        self.more()
        was = re.sub(r"\[redacted[^\]]*\]", word, text[1])
        self.sql("UPDATE chunks SET text=?, text_hash='h' WHERE chunk_id=?", was, text[0])
        self.assertEqual(len(self.indexed(word)), 2, was.replace(word, "KEY"))  # as if no scan had known it
        self.sql("INSERT INTO scan_again(doc_id) SELECT doc_id FROM documents")
        self.more()
        self.assertEqual(self.sql("SELECT doc_id FROM documents WHERE source='page'"), [("page:" + urls[0],)])
        links = [u for u, in self.sql("SELECT url_norm FROM links ORDER BY 1")]
        self.assertEqual([u for u in links if word in u], [urls[0]], links)

    def test_the_address_of_a_forgotten_page_stays(self):
        """Or it would be fetched again; another one goes with its link."""
        k = [ended(), ended()]
        transcript(self.projects, "-garden", SIDS[0], "See %s for a robot" % " and ".join(
            "https://example.com/a?page=%s&x=1" % x for x in k))
        self.write("Docs/plan.md", words="A robot.")
        self.rows(yes(self.home / "Docs"))
        self.run_(old=True)
        self.sql("INSERT OR IGNORE INTO pages(url_norm, url, status, attempts) SELECT DISTINCT url_norm, url_norm, 'pending', 0 "
                 "FROM links")
        self.sql("UPDATE pages SET status='skipped', reason='forgotten' WHERE instr(url_norm, ?)", k[0])
        self.run_()
        self.assertEqual([k[0] in u for u, in self.sql("SELECT url_norm FROM pages")], [True])

    # -------------------------------------------------------------- an earlier version in between

    def last_row(self):
        return self.sql("SELECT rowid, stats FROM runs WHERE kind LIKE 'collect%' ORDER BY rowid DESC LIMIT 1")[0]

    def test_a_run_of_an_earlier_version_in_between(self):
        """It stores a key as it reads, and its row says nothing of how. The next whole run looks through every text once
        more, also when a run with a limit or over one folder comes first, and when the original is gone."""
        transcript(self.projects, "-garden", SIDS[4], "The kettle stands beside the lamp")
        self.write("Docs/plan.md", words="A robot.")
        self.rows(yes(self.home / "Docs"))
        for n, first in enumerate((["--limit", "1"], ["--folder", str(self.home / "Docs")], None)):
            with self.subTest(first=first):
                self.more()
                self.assertEqual(json.loads(self.last_row()[1])["scan_readings"], "2")
                k = ended()
                p = transcript(self.projects, "-garden", SIDS[n], "The robot's word is %s. It was said." % k)
                self.run_(old=True)
                rowid, stats = self.last_row()
                stats = {x: v for x, v in json.loads(stats).items() if x != "scan_readings"}
                self.sql("UPDATE runs SET stats=? WHERE rowid=?", json.dumps(stats), rowid)
                self.assertEqual(self.sql("SELECT value FROM meta WHERE key='scan_readings'"), [("2",)])
                p.unlink()
                if first:
                    self.more(*first)
                    self.assertEqual(len(self.indexed(k)), 1)
                    self.assertEqual(self.sql("SELECT value FROM meta WHERE key='scan_readings'"), [])
                self.last_clean_up(25)
                self.assertEqual(self.run_(), [["full", "done"]])
                self.assertEqual(self.files_with(k), [])
        said = len(self.said("secret-scan-again"))
        self.more()
        self.assertEqual(len(self.said("secret-scan-again")), said)      # once

    def test_what_counts_as_a_row_of_an_earlier_version(self):
        """The newest collect row alone, whatever is in it; a run that put a file aside says how it read as well."""
        self.write("Docs/plan.md", words="A robot.")
        self.rows(yes(self.home / "Docs"))
        gone = lambda: self.sql("SELECT value FROM meta WHERE key='scan_readings'") == []
        self.more()
        for stats in ("{}", "", "[]", "nothing", None, "[1]", '"ab"'):
            self.sql("UPDATE runs SET stats=? WHERE rowid=?", stats, self.last_row()[0])
            self.more("--limit", "1")
            self.assertTrue(gone(), stats)
            self.more("--limit", "1")
            self.assertTrue(gone(), stats)
            self.more()
            self.assertFalse(gone(), stats)
        self.sql("UPDATE runs SET stats='{}' WHERE rowid < ?", self.last_row()[0])
        self.sql("INSERT INTO runs(run_id, kind, started, ok, stats) VALUES ('job-1', 'job', 'now', 1, '{}')")
        self.more("--limit", "1")
        self.assertFalse(gone())
        self.write("Docs/new.md", words="quokkalantern")
        self.more(broken="one")
        self.assertEqual(json.loads(self.last_row()[1])["scan_readings"], "2")
        self.sql("UPDATE runs SET stats='{}' WHERE rowid=?", self.last_row()[0])
        self.more("--limit", "5", broken="one")
        self.assertEqual((json.loads(self.last_row()[1])["scan_readings"], gone()), ("2", True))

    def test_without_gitleaks_everything_stays(self):
        self.sources()
        texts = self.sql("SELECT chunk_id, text FROM chunks ORDER BY 1")
        self.more(broken="scan")
        self.assertEqual(self.sql("SELECT chunk_id, text FROM chunks ORDER BY 1"), texts)
        self.assertEqual(len(self.sql("SELECT 1 FROM scan_again WHERE tried IS NOT NULL")), 6)

    def test_what_another_program_wrote_meanwhile_stays(self):
        self.sources()
        self.more(broken="meanwhile")
        self.assertEqual({t for t, in self.sql("SELECT text FROM chunks WHERE doc_id LIKE 'convo:%'")}, {"Other words."})
        self.assertEqual(self.sql("SELECT 1 FROM chunks WHERE doc_id LIKE 'note:%'"), [])
        self.assertEqual(self.still(), [])

    def test_two_links_that_become_one(self):
        """Two addresses of a conversation that differ only in the key are one afterwards, and neither key stays."""
        k = [ended(), ended()]
        transcript(self.projects, "-garden", SIDS[0], "See %s for a robot" % " and ".join(
            "https://example.com/a?page=%s&x=1" % x for x in k))
        self.run_(old=True)
        self.assertEqual(len(self.sql("SELECT DISTINCT url_norm FROM links")), 2)
        self.last_clean_up(25)
        self.assertEqual(self.run_(), [["full", "done"]])
        (url,), = self.sql("SELECT DISTINCT url_norm FROM links")
        self.assertIn("redacted", url)
        self.assertEqual(self.files_with(*k), [])

    def test_in_the_title_alone(self):
        """A document whose text holds no key, only its title."""
        transcript(self.projects, "-garden", SIDS[0], "The kettle stands beside the lamp")
        self.run_(old=True)
        k = ended()
        self.sql("UPDATE documents SET title=?", "Of %s, a plan" % k)
        self.last_clean_up(25)
        self.assertEqual(self.run_(), [["full", "done"]])
        self.assertEqual(self.sql("SELECT title FROM documents"), [("Of [redacted: npm-access-token], a plan",)])
        self.assertEqual(self.files_with(k), [])

    def test_beside_the_text(self):
        """A conversation's title and links, and a PDF's title, which is in its extra fields as well."""
        k = [ended(), ended(), ended()]
        p = transcript(self.projects, "-garden", SIDS[0], "See https://example.com/a?page=%s&x=1 for a robot" % k[0])
        p.write_text(p.read_text(encoding="utf-8").replace("Talk ", "Of %s, talk " % k[1]), encoding="utf-8")
        (self.home / "Docs").mkdir()
        (self.home / "Docs/robot.pdf").write_bytes(pdf_bytes(["The robot stands in the garden, between the lamp and the shed."],
                                                            title="Of %s, a plan" % k[2]))
        self.rows(yes(self.home / "Docs"))
        self.run_(old=True)
        everything = lambda: repr([self.sql("SELECT * FROM " + t) for t in ("documents", "chunks", "links", "pages")])
        self.assertEqual([x in everything() for x in k], [True] * 3)
        self.last_clean_up(25)
        self.assertEqual(self.run_(), [["full", "done"]])
        self.assertEqual([x in everything() for x in k], [False] * 3)
        self.assertEqual(self.files_with(*k), [])
        titles = sorted(t for t, in self.sql("SELECT title FROM documents"))
        self.assertEqual([t.split(",")[0] for t in titles], ["Of [redacted: npm-access-token]"] * 2)
        self.whole()


if __name__ == "__main__":
    unittest.main()
