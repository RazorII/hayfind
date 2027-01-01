"""test_s_scan_change.py: an index gitleaks read, once Betterleaks is there, whole programs end to end.

    scripts/run-tests.sh test_s_scan_change

A collect with gitleaks indexes files, a conversation and a list of file names, one of each with an invented key only
Betterleaks knows. The first whole run with Betterleaks takes the keys out, in as many runs as it needs, and leaves
the row, and with it the vector, of every text it finds nothing in. After that nothing is read again, until the scanner
is another one once more, or a version of hayfind that doesn't know Betterleaks has run. gitleaks alone reads nothing
again.

The two programs are the ones on this Mac; without both the file skips. Invented files under a temp HOME; every program
is a child process on this interpreter; stdlib only.
"""
from __future__ import annotations

import io
import json
import os
import secrets
import signal
import sqlite3
import string
import unittest
import zipfile

from _harness import SRC, require_temp_home     # noqa: E402

require_temp_home("test_s_scan_change")

import _reader_process as RP          # noqa: E402
import _scanners          # noqa: E402
from _collection_controls import CLI, transcript          # noqa: E402
from _removal_checks import Base, SIDS, yes          # noqa: E402
from hayfind import common as C, scanner as S          # noqa: E402
from hayfind.readers import names          # noqa: E402

# One collect with the scanner req["with"]. "batches": it has to end after so many batches of one document (or name)
# that are read where they lie. "sandbox": what this process is told of the sandbox it runs in. "wall": what stands in
# the place of sandbox-exec for the readers' processes, since no other sandbox starts in the suite's.
RUN = r'''
import json, os, sys
sys.path.insert(0, %r)
from hayfind import collect, common as C, redact as X, scanner as S
from hayfind.readers import names, runner
req = json.loads(sys.argv[1])
runner.SANDBOX_EXEC = req["wall"]
X.SCANNER = S.Scanner(req["with"], C.tool(req["with"]))
if req["version"]:
    S.Scanner.version = lambda self, env: req["version"].strip()
if req["sandbox"]:
    S._in_a_sandbox = lambda: tuple(req["sandbox"])
scanned, scan = [], X.scan_and_redact
def noted(items, *a, **kw):
    scanned.append(len(items))
    if req["fails"] and any(req["fails"] in t for _k, t in items):
        raise X.SecretScanError("invented")
    return scan(items, *a, **kw)
X.scan_and_redact = noted
if req["batches"] is not None:
    collect.BATCH_DOCS = names.WRITE_BATCH = 1
    left, rest, again = [req["batches"]], collect._clean_again, names.scan_again
    def stop():
        left[0] -= 1
        if left[0] < 0 and req["signal"]:
            os.kill(os.getpid(), req["signal"])
        return left[0] < 0
    collect._clean_again = lambda db, staging, stats, _stop, *more: rest(db, staging, stats, stop, *more)
    names.scan_again = lambda db, staging, _stop: again(db, staging, stop)
rc = collect.main(req["args"] + ["--json"])
print(json.dumps({"rc": rc, "scans": len(scanned), "texts": sum(scanned)}))
''' % str(SRC)

ALNUM = string.ascii_letters + string.digits


def key():
    """A key of a kind gitleaks has no rule for."""
    return "AIK_%s_" % "CI" + "".join(secrets.choice(ALNUM) for _ in range(28)) + "a7Qz"


@unittest.skipUnless(_scanners.have(_scanners.GITLEAKS) and _scanners.have(_scanners.BETTERLEAKS),
                     "gitleaks and Betterleaks aren't both installed")
class ScannerChange(Base):
    TEXTS = "SELECT chunk_id, text_hash FROM chunks ORDER BY 1"

    def setUp(self):
        Base.setUp(self)
        self.p = self.w.base / "one_run.py"
        self.p.write_text(RUN, encoding="utf-8")
        self.wall = RP.open_wall(self)

    def go(self, scanner="betterleaks", *args, batches=None, version="", fails="", sandbox=None, rc=0, signal=0):
        got, out, err = self.w.run(str(self.p), json.dumps({
            "with": scanner, "batches": batches, "args": list(args), "version": version, "fails": fails,
            "sandbox": sandbox, "signal": signal, "wall": self.wall}))
        if got and got == -signal:
            return None
        self.assertEqual(got, 0, err[-3000:])
        got = json.loads(out.splitlines()[-1])
        self.assertEqual(got["rc"], rc, (out[-1500:], err[-1500:]))
        self.told = out + err
        return got

    def said(self, event):
        """What the log holds of an event, without its time."""
        out = []
        for p in sorted((self.w.state / "logs").glob("events-*.jsonl")):
            out += [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines()]
        return [{k: v for k, v in e.items() if k not in ("ts", "kind", "pid")} for e in out if e["kind"] == event]

    def world(self):
        """A file, one whose key is in the second piece's place, a conversation, and a photo with a key in its name
        that a document mentions; and a file with no key."""
        self.keys = {n: key() for n in ("file", "convo", "name", "mention")}
        self.write("Docs/plan.md", words="The robot's word is %s, he said.\n\n[lamp](lamp.jpg)" % self.keys["file"])
        self.write("Docs/plain.md", words="The kettle is blue. See kettle.jpg and %s.jpg." % self.keys["mention"])
        for n in ("lamp", "kettle", "x " + self.keys["name"]):
            (self.home / ("Docs/%s.jpg" % n)).write_bytes(b"\x89")
        self.many("Docs/more", 4)
        transcript(self.projects, "-garden", SIDS[0], "The robot's word is %s." % self.keys["convo"])
        self.rows(yes(self.home / "Docs"), names={"search": True})
        self.go("gitleaks")
        self.assertEqual(self.still(), ["file", "convo", "name", "mention"])

    def still(self):
        """Whose key still stands somewhere in the index."""
        texts = [t for sql in ("SELECT text FROM chunks", "SELECT folder || '/' || name FROM names",
                               "SELECT name FROM mentions") for t, in self.sql(sql)]
        return [n for n, k in self.keys.items() if any(k in t for t in texts)]

    def due(self):
        names = self.sql("SELECT 1 FROM meta WHERE key='names_scan_again'")
        return len(self.sql("SELECT 1 FROM scan_again")), names != []

    def mark(self):
        return [v.split(" ")[0] for v, in self.sql("SELECT value FROM meta WHERE key='scanned_by'")]

    def test_everything_stored_is_read_once(self):
        self.world()
        self.assertEqual((self.mark(), self.due()), (["gitleaks"], (0, False)))
        was = self.sql(self.TEXTS)
        docs = "SELECT doc_id, path, content_hash, source_key, n_chunks FROM documents ORDER BY 1"
        rows, n = self.sql(docs), len(self.sql("SELECT 1 FROM names"))
        self.go()
        self.assertEqual((self.still(), self.mark(), self.due()), ([], ["betterleaks"], (0, False)))
        self.assertEqual(self.said("secret-scan-again"), [{"documents": len(rows), "scanner": "betterleaks"}])
        now = self.sql(self.TEXTS)
        self.assertEqual((len(now), len(set(was) - set(now))), (len(was), 3))    # every other piece keeps its row
        self.assertEqual((self.sql(docs), len(self.sql("SELECT 1 FROM names"))), (rows, n))
        self.assertEqual(len(self.sql("SELECT 1 FROM names WHERE withheld=1 AND name LIKE '%redacted: aikido%'")), 1)
        for text, h in self.sql("SELECT text, text_hash FROM chunks"):
            self.assertEqual(C.sha256_text(text), h)
        self.go()                                        # the names of the changed files are taken from them anew
        gen = self.sql("SELECT value FROM meta WHERE key='index_gen'")
        self.assertEqual(self.go()["scans"], 0)          # and then nothing is read again
        self.assertEqual((self.sql(self.TEXTS), self.sql("SELECT value FROM meta WHERE key='index_gen'")), (now, gen))
        self.assertIn("lamp.jpg", [n for n, in self.sql("SELECT name FROM mentions")])
        self.assertEqual((len(self.said("secret-scan-again")), self.still()), (1, []))

    def test_a_new_index_is_read_once(self):
        """Nothing was stored before the scanner was known, so the names the first run lists aren't read twice."""
        self.write("Docs/plan.md")
        (self.home / "Docs/lamp.jpg").write_bytes(b"\x89")
        self.rows(yes(self.home / "Docs"), names={"search": True})
        self.go(batches=0)                               # a second reading would have to wait for the next run
        self.assertEqual((self.mark(), self.due()), (["betterleaks"], (0, False)))
        self.assertEqual([n for n, in self.sql("SELECT name FROM names")], ["lamp.jpg"])

    def test_a_run_that_ends_goes_on_in_the_next(self):
        self.world()
        docs, seen = len(self.sql("SELECT 1 FROM documents")), []
        for _ in range(60):
            self.go(batches=2)
            seen.append(self.due())
            if seen[-1] == (0, False):
                break
        self.assertEqual([n for n, _names in seen[:4]], [docs - 2, docs - 4, docs - 6, max(docs - 8, 0)])
        self.assertGreater(len([1 for n, names in seen if not n and names]), 1)      # the names, one after another too
        self.assertEqual((self.still(), len(self.said("secret-scan-again"))), ([], 1))

    def test_runs_that_are_killed_go_on_too(self):
        """A run that is killed leaves no row of its own, so the last one stays an earlier version's, which says nothing
        of a scanner nor of a second reading."""
        for sig in (signal.SIGKILL, signal.SIGTERM):     # as in a logout or a restart
            with self.subTest(signal=sig):
                for i in range(6):                       # which the second reading alone would note once more each time
                    self.write("Docs/escaped %d.md" % i, words="The kettle%s_%d is blue." % (chr(92), i))
                self.world()
                self.sql("DELETE FROM meta WHERE key LIKE 'scanned_by%' OR key LIKE 'scan_readings%'")
                self.sql("UPDATE runs SET stats=json_remove(stats, '$.scanned_by', '$.scan_readings')")
                noted, killed = len(self.said("secret-scan-again")), 0
                while killed < 30 and self.go(batches=2, signal=sig) is None:
                    killed += 1
                self.assertIn(killed, range(3, 30))      # and then one that came to its end
                self.assertEqual((self.due(), self.still()), ((0, False), []))
                self.assertEqual(len(self.said("secret-scan-again")) - noted, 2)    # one of each

    def test_what_the_new_scanner_cant_finish_keeps_its_text(self):
        self.world()
        self.go(fails=self.keys["convo"])
        self.assertEqual((self.still(), self.sql("SELECT tried IS NOT NULL FROM scan_again")), (["convo"], [(1,)]))
        self.assertEqual(json.loads(self.w.run(CLI, "status", "--no-scan", "--json")[1])["scan_left"]["documents"], 1)
        self.sql("UPDATE scan_again SET tried=tried-?", 25 * 3600)
        self.go(fails=self.keys["name"])                 # nobody waits for a name: the next run tries again
        self.assertEqual((self.still(), self.due()), ([], (0, False)))

    def test_a_name_the_new_scanner_cant_finish(self):
        self.world()
        self.go(fails=self.keys["name"])
        self.assertEqual((self.still(), self.due()), (["name"], (0, True)))
        self.go()
        self.assertEqual((self.still(), self.due()), ([], (0, False)))

    def test_a_mentioned_name_with_a_key_its_text_doesnt_show(self):
        """The name goes, and the document's text and its other names stay."""
        self.world()
        self.keys["alone"] = key()
        self.sql("DELETE FROM mentions WHERE doc_id=(SELECT doc_id FROM documents WHERE path LIKE '%/n00.md')")
        for name in ("%s.jpg" % self.keys["alone"], "lamp.jpg"):
            self.sql("INSERT OR IGNORE INTO mentions(doc_id, name, whole) SELECT doc_id, ?, 0 FROM documents WHERE "
                     "path LIKE '%/n00.md'", name)
        rows = "SELECT name FROM mentions WHERE doc_id=(SELECT doc_id FROM documents WHERE path LIKE '%/n00.md')"
        self.assertEqual(len(self.sql(rows)), 2)
        self.go()
        self.assertEqual((self.still(), self.sql(rows)), ([], [("lamp.jpg",)]))

    def test_gitleaks_reads_nothing_again(self):
        """Neither at the update of an index it read, nor in another version of it, nor after Betterleaks."""
        self.world()
        self.sql("DELETE FROM meta WHERE key='scanned_by'")
        self.sql("UPDATE runs SET stats=json_remove(stats, '$.scanned_by')")
        for version in ("", "8.99.0"):
            self.assertEqual((self.go("gitleaks", version=version)["scans"], self.due()), (0, (0, False)))
        self.go()
        self.go()                                        # the names the changed files mention are taken anew
        self.assertEqual((self.go("gitleaks")["scans"], self.mark()), (0, ["gitleaks"]))
        self.assertEqual(len(self.said("secret-scan-again")), 1)

    def test_when_everything_is_read_again(self):
        """Another version of Betterleaks; gitleaks in between, if only in a run over a part; an earlier hayfind in
        between, whose run says nothing of a scanner."""
        self.world()
        self.go()
        self.go()

        def again(want):
            n = len(self.said("secret-scan-again"))
            self.go(version=now)
            self.assertEqual((len(self.said("secret-scan-again")) - n, self.due()), (want, (0, False)))
        now = ""
        again(0)
        now = "2.0.4"
        again(1)
        again(0)
        self.write("Docs/new.md", words="The robot's word is %s." % self.keys["file"])
        self.go("gitleaks", "--limit", "1")
        self.assertEqual((self.still(), self.mark()), (["file"], []))
        again(1)
        self.assertEqual(self.still(), [])
        self.sql("UPDATE runs SET stats=json_remove(stats, '$.scanned_by') WHERE rowid=(SELECT MAX(rowid) FROM runs)")
        self.go("betterleaks", "--limit", "1", version=now)
        self.assertEqual(self.mark(), [])                # that run's own row says it now
        again(1)
        again(0)

    def test_a_scanner_that_says_no_version(self):
        """Nothing is noted, and nothing counts as read by it."""
        self.world()
        self.go(version=" ")
        self.assertEqual((self.mark(), self.due(), self.said("secret-scan-again")), ([], (0, False), []))
        self.go()
        self.assertEqual(self.still(), [])
        self.go(version=" ")
        self.assertEqual(self.mark(), ["betterleaks"])   # the same program: it may only have been slow to answer

    def test_in_another_sandbox(self):
        """One that allows the network: the run says why, and neither a new text nor an old one is touched."""
        self.world()
        was = self.sql(self.TEXTS)
        self.write("Docs/new.md", words="The robot said no word.")
        self.go(sandbox=[True, False], rc=1)
        self.assertIn(S.OTHER_SANDBOX, self.told)
        for why in ("a sandbox that allows the network", "can't be kept from it", "nothing is stored", "outside that"):
            self.assertIn(why, S.OTHER_SANDBOX)
        self.assertEqual(self.sql(self.TEXTS), was)

    def packed(self, rel, *names):
        out = io.BytesIO()
        with zipfile.ZipFile(out, "w") as z:
            for n in names:
                z.writestr(n, "# Leek\n\nLeek soup for two people with bread and butter.\n")
        (self.home / rel).write_bytes(out.getvalue())

    PLAIN = ["Docs/m.zip", "Docs/m.zip//b.md"] + ["Docs/more/n%02d.md" % i for i in range(4)]

    def named(self):
        """Keys in the names of a folder with more files than one run may delete, a file, an archive and a file in
        another archive; and files without any."""
        self.keys = {n: key() for n in ("folder", "file", "archive", "inside")}
        self.many("Docs/%s" % self.keys["folder"], 30)
        self.write("Docs/%s.md" % self.keys["file"])
        self.packed("Docs/%s.zip" % self.keys["archive"], "a.md", "c.md")
        self.packed("Docs/m.zip", "b.md", "%s.md" % self.keys["inside"])
        self.many("Docs/more", 4)
        self.rows(yes(self.home / "Docs"), names={"search": True})
        self.go("gitleaks")
        self.assertEqual(len(self.files()), 30 + 1 + 3 + 1 + len(self.PLAIN))

    def left(self):
        """Whose key a file of the state folder still holds, in any case; the log and the runs' rows among them."""
        words = {k[8:-4].lower(): n for n, k in self.keys.items()}
        self.w.stop_server()
        out = set()
        for top, _dirs, files in os.walk(str(self.w.state)):
            for f in files:
                with open(os.path.join(top, f), "rb") as fh:
                    blob = (os.path.join(top, f).encode() + fh.read()).lower()
                out |= {n for w, n in words.items() if w.encode() in blob}
        return sorted(out)

    def test_a_key_in_a_path(self):
        """The documents go, more than a run may delete, and nothing of their names stays. The files are as they were."""
        self.named()
        self.assertEqual(self.left(), sorted(self.keys))
        plain = "SELECT chunk_id, text_hash FROM chunks WHERE doc_id LIKE 'file:Docs/more/%' ORDER BY 1"
        was = self.sql(plain)
        hashes = "SELECT DISTINCT text_hash FROM chunks"
        all_of_them = set(self.sql(hashes))
        gen = int(self.sql("SELECT value FROM meta WHERE key='index_gen'")[0][0])
        self.go()
        self.assertEqual((self.files(), self.left(), self.due()), (self.PLAIN, [], (0, False)))
        self.assertEqual(self.said("secret-in-path"), [{"documents": 35}])
        self.assertEqual(self.sql(plain), was)
        self.assertEqual(all_of_them - set(self.sql(hashes)) - set(self.sql("SELECT value FROM to_clean WHERE what='vector'")),
                         set())                          # what the next gc takes the vectors of
        self.assertGreater(int(self.sql("SELECT value FROM meta WHERE key='index_gen'")[0][0]), gen)
        for sql in ("chunks", "members", "mention_marks", "mentions", "doc_tags"):
            self.assertEqual(self.sql("SELECT count(*) FROM %s WHERE doc_id NOT IN (SELECT doc_id FROM documents)" % sql),
                             [(0,)], sql)
        told = self.w.run(CLI, "status", "--json")
        self.assertFalse([n for n, k in self.keys.items() if k in told[1] + told[2] + self.told])
        for _ in range(2):                               # read from the disk again, and refused each time
            self.go()
            self.assertEqual((self.files(), self.left()), (self.PLAIN, []))
        self.assertEqual(len(self.said("secret-in-path")), 1)

    def test_a_key_in_a_path_with_gitleaks_alone(self):
        """It has read the paths by the same rules: nothing is looked through."""
        self.named()
        was = self.files()
        self.go("gitleaks")
        self.assertEqual((self.files(), self.said("secret-in-path")), (was, []))

    def test_a_key_in_a_path_on_a_drive_that_is_away(self):
        self.named()
        (self.home / "Docs").rename(self.home.parent / "away")
        self.go(rc=6)
        self.assertEqual((self.files(), self.left(), self.due()), (self.PLAIN, [], (0, False)))
        (self.home.parent / "away").rename(self.home / "Docs")
        self.go()
        self.assertEqual((self.files(), self.left()), (self.PLAIN, []))

    def test_a_key_in_a_path_when_a_run_ends_early(self):
        self.named()
        for sig in (0, signal.SIGKILL):
            for _ in range(4):
                n = len(self.files())
                self.go(batches=3, signal=sig)
                self.assertIn(n - len(self.files()), range(0, 6))      # an archive takes the two files in it along
        self.assertGreater(len(self.files()), len(self.PLAIN))
        self.go()
        self.assertEqual((self.files(), self.left(), self.due()), (self.PLAIN, [], (0, False)))

    def test_a_path_the_new_scanner_cant_finish(self):
        self.named()
        self.go(fails=self.keys["file"])
        self.assertEqual((self.files(), self.left()), (sorted(self.PLAIN + ["Docs/%s.md" % self.keys["file"]]), ["file"]))
        self.sql("UPDATE scan_again SET tried=tried-?", 25 * 3600)
        self.go()
        self.assertEqual((self.files(), self.left()), (self.PLAIN, []))

    def test_a_key_in_the_folder_of_a_conversation(self):
        """It stays, whether its transcript is still there or gone, and its path is stored with the marks."""
        self.keys = {"folder": key(), "gone": key()}
        for n, sid in zip(("folder", "gone"), SIDS):
            transcript(self.projects, "-beds-" + self.keys[n], sid, "the quokkalantern in the shed")
        self.write("Docs/plain.md")
        self.rows(yes(self.home / "Docs"))
        self.go("gitleaks")
        (self.projects / ("-beds-" + self.keys["gone"]) / (SIDS[1] + ".jsonl")).unlink()
        both = sorted("convo:" + s for s in SIDS[:2])
        for _ in range(2):
            self.go()
            self.assertEqual((self.found("quokkalantern"), self.said("secret-in-path")), (both, []))
            paths = [p for p, in self.sql("SELECT path FROM documents WHERE source='convo' ORDER BY doc_id")]
            for sid, path in zip(sorted(SIDS[:2]), paths):
                self.assertRegex(path, r"\[redacted: .*/%s\.jsonl$" % sid)
            self.assertEqual([n for n in self.keys if any(self.keys[n] in str(r) for t in ("documents", "chunks")
                                                          for r in self.sql("SELECT * FROM " + t))], [])
        self.assertEqual(self.sql("SELECT state FROM documents WHERE doc_id=?", "convo:" + SIDS[1]), [("missing",)])

    def test_a_key_in_the_address_of_a_page(self):
        """Its text goes, its copy and its row too, and the link in the conversation is stored with the marks."""
        self.keys = {"page": key()}
        url = "https://example.org/beds/%s/list" % self.keys["page"]
        transcript(self.projects, "-garden", SIDS[0], "see %s and https://example.org/sheds" % url)
        self.write("Docs/plain.md")
        self.rows(yes(self.home / "Docs"))
        self.go("gitleaks")
        self.page(url, "quokkalantern", "beds.md")
        self.page("https://example.org/sheds", "quokkalantern", "sheds.md")
        self.go("gitleaks")
        pages = "SELECT doc_id FROM documents WHERE source='page' ORDER BY 1"
        self.assertEqual(self.sql(pages), [("page:" + url,), ("page:https://example.org/sheds",)])
        self.go()
        self.assertEqual((self.sql(pages), self.due()), ([("page:https://example.org/sheds",)], (0, False)))
        self.assertEqual((self.left(), sorted(os.listdir(str(self.w.state / "pages/snap")))), ([], ["sheds.md"]))
        self.assertEqual(self.sql("SELECT count(*) FROM documents WHERE source='convo'"), [(1,)])

    def test_the_old_text_of_a_changed_file(self):
        """A file that changed before its stored text was read again: the clean-up takes the old text out of the
        index's file. No other text here has a key, which would call for the clean-up as well."""
        self.keys = {"file": key()}
        self.write("Docs/plan.md", words="The robot's word is %s, he said." % self.keys["file"])
        self.many("Docs/more", 4)
        self.rows(yes(self.home / "Docs"))
        self.go("gitleaks")
        self.assertEqual(self.still(), ["file"])
        self.write("Docs/plan.md", words="The robot said no word.")
        self.go()
        self.assertEqual(self.still(), [])
        import datetime as dt
        at = dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=25)
        self.sql("INSERT OR REPLACE INTO meta(key, value) VALUES ('clean_done', ?)", at.isoformat(timespec="seconds"))
        self.go()
        ends = [k[8:] for k in self.keys.values()]
        held = [f for f, _w in self.holding(*(ends + [k.lower() for k in ends])) if not f.startswith("stores/")]
        self.assertEqual(held, [])


class TestAnyListed(unittest.TestCase):
    def test_a_list_that_was_given_up_may_hold_a_file(self):
        """The next run may be able to read it again, so its names are still to be looked through."""
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        self.assertFalse(names.any_listed(db), "no list")
        db.executescript("CREATE TABLE names(name); CREATE TABLE names_fts(x);")
        self.assertFalse(names.any_listed(db), "an empty list")
        names._give_up(db)
        self.assertTrue(names.any_listed(db))


if __name__ == "__main__":
    unittest.main()
