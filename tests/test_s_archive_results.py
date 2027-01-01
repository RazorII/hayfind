"""test_s_archive_results.py: what is shown of a file in an archive, and what links there are.

    scripts/run-tests.sh test_s_archive_results

Every program here is the package's copy of test_s_archive_rules, and asked as a person or an app does:
`hayfind search` and `show`, the search server's op `link`, and the texts `hayfind mcp` makes of the answers.

- Shown: the archive and the name in it, beside a page or a sheet's rows; of a file and its copy in an archive the file.
- Links: they open the archive and say so; `link` by a name or a path in there; mentions name no file in an archive.
- EachKind: a zip with a file of every kind there is a reader for, found, moved, changed and forgotten.

Every file is invented; stdlib only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import functools
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

import test_s_archive_rules as AR                                                # noqa: E402
from test_s_archive_members import note, sheet                                   # noqa: E402
from test_s_reader_archive import zipped                                         # noqa: E402
import _iwork_files as I                                                         # noqa: E402
import _decks as DK                                                              # noqa: E402
import _old_office as OO                                                         # noqa: E402
import _saved_files as SF                                                        # noqa: E402
from _decks import Slide                                                         # noqa: E402
from _sheet_files import Sheet, ods, xlsx                                        # noqa: E402
import _reader_process as RP                                                     # noqa: E402
import _removal_checks as RC                                                     # noqa: E402
from hayfind.readers import files as F, kinds as K                               # noqa: E402
from hayfind import cmd_mcp as MCP, file_links as FL, order, places, registry         # noqa: E402

no, yes = AR.no, AR.yes
CLOUD = FL.CLOUD + "/Papers"
ASK = """import json, sys
sys.path.insert(0, %r)
from hayfind import client
print(json.dumps([client.request("link", path=p, asker="me") for p in json.loads(sys.argv[1])]))
"""


class Case(AR.OnACopy):
    def setUp(self):
        super().setUp()
        self.asker = self.w.base / "asker.py"
        self.asker.write_text(ASK % str(self.tree), encoding="utf-8")

    def search(self, words):
        rc, out, err = self.w.run(RC.CLI, "search", words, "--exact", "--json", "--no-log")
        self.assertIn(rc, (0, 1), err[-2000:])
        return json.loads(out)

    def links(self, *paths):
        rc, out, err = self.w.run(str(self.asker), json.dumps([str(p) for p in paths]))
        self.assertEqual(rc, 0, err[-3000:])
        return json.loads(out)

    def look(self):
        """Has it looked where the profile's folders lead, as a whole run does, with nothing taken out."""
        p = self.w.base / "look.py"
        p.write_text("import sys\nsys.path.insert(0, %r)\nfrom hayfind import common as C, syncs\ndb = C.open_index()\n"
                     "syncs.leads(db, C.rules())\ndb.commit()\n" % str(self.tree), encoding="utf-8")
        self.assertEqual(self.w.run(str(p))[0], 0)

    def told(self, *paths):
        """What `link` says of each: None for a refusal, else the file's path and, in an archive, its name there."""
        return [(r["file"] and r["file"]["path"], r.get("inside")) if r["ok"] else None for r in self.links(*paths)]


class Shown(Case):
    def test_the_archive_and_the_name_in_it(self):
        self.put("Papers/x.zip", [("Letters/offer.docx", RP.small_docx("The quokkalantern offer stands until May.")),
                                  ("beds.xlsx", sheet([["quokkapantry", "North"], ["leek", "South"]], self.tmp)),
                                  ("in.zip", zipped([("deep.md", note("quokkadeep"))])), ("plan.pdf", RP.pdf("quokkapage"))])
        (self.home / "loose.pdf").write_bytes(RP.pdf("quokkaloose"))
        self.rows(yes(self.home))
        self.collect()
        page = self.search("quokkaloose")["results"][0]["place"]                 # None without poppler
        for word, name, place in (
                ("quokkalantern", "Letters/offer.docx", "in “x.zip”: “Letters/offer.docx”"),
                ("quokkadeep", "in.zip/deep.md", "in “x.zip”: “in.zip/deep.md”"),
                ("quokkapage", "plan.pdf", "in “x.zip”: “plan.pdf”" + ", page 1" * bool(page)),
                ("quokkapantry", "beds.xlsx", "in “x.zip”: “beds.xlsx”, rows 1–3 of sheet “Beds”")):
            resp = self.search(word)
            r, = resp["results"]
            self.assertEqual((r["path"], r["inside"], r["locations"]), ("Papers/x.zip", name, ["Papers/x.zip/" + name]))
            line = "place: " + place
            self.assertIn(line + "\n", self.cli("search", word, "--exact", "--no-log"))
            self.assertIn(line + "\n", MCP.format_results(resp, "exact"))
            shown = self.cli("show", r["doc_id"])
            self.assertIn("place: in “x.zip”: “%s”\n" % name, shown)
            d = json.loads(self.cli("show", r["doc_id"], "--json"))
            self.assertEqual(d["inside"], name)
            self.assertIn("place: in “x.zip”: “%s”\n" % name, MCP.format_document(d, 0)[0])
            self.assertEqual(json.loads(self.cli("show", "Papers/x.zip/" + name, "--json"))["doc_id"], r["doc_id"])
        d = json.loads(self.cli("show", "Papers/x.zip", "--json"))
        self.assertIsNone(d["inside"])
        self.assertNotIn("place:", self.cli("show", "Papers/x.zip"))

    def test_a_name_that_would_break_out_of_its_line(self):
        line = places.line({"path": "a]b”.zip", "inside": "x“] link: /\u200bn.md"})
        self.assertEqual(line.count("“") + line.count("”"), 4)
        self.assertNotIn("]", line)
        self.assertNotIn("\u200b", line)
        for r in ({"path": "x.zip", "inside": 7}, {"path": "x.zip", "inside": " "}, {"path": None, "inside": "a"}, {}):
            self.assertIsNone(places.line(r))
        self.assertIn("inside", registry.RESERVED_RESULT_KEYS)

    def test_a_file_goes_before_its_copy_in_an_archive(self):
        """Whatever the dates, and though its folder is one for old things."""
        text = "quokkalantern"
        self.put("Papers/x.zip", [("Letters/offer.md", text), ("again/offer.md", text), ("only.md", "quokkapantry")])
        old = self.home / "_archive" / "a long name of a folder" / "offer.md"
        old.parent.mkdir(parents=True)
        old.write_bytes(note(text))
        os.utime(str(old), (1710400000, 1710400000))                             # in 2024
        self.rows(yes(self.home))
        self.collect()
        r, = self.search(text)["results"]
        rel = "_archive/a long name of a folder/offer.md"
        self.assertEqual((r["doc_id"], r["inside"], r["date"]), ("file:" + rel, None, "2024-03-14"))
        self.assertEqual(sorted(r["locations"]), ["Papers/x.zip/Letters/offer.md", "Papers/x.zip/again/offer.md", rel])
        self.assertIn("a copy of it stays, in an archive: Papers/x.zip/", self.cli("forget", rel))
        r, = self.search(text)["results"]
        self.assertEqual((r["path"], r["inside"]), ("Papers/x.zip", "Letters/offer.md"))

    def test_the_order_of_work(self):
        """Files in archives come after all others, though they are the newest, and tables after them."""
        self.put("Papers/x.zip", [("a.md", "celery"), ("t.csv", b"plant,bed\nleek,north\nchard,south\n")])
        self.write("Papers/n.md")
        self.rows(yes(self.home))
        self.collect()
        self.sql("UPDATE documents SET date='2024-01-02', date_last='2024-01-02' WHERE doc_id='file:Papers/n.md'")
        texts = dict(self.sql("SELECT text_hash, doc_id FROM chunks"))
        db = self.w.db()
        self.addCleanup(db.close)
        for since in (None, 20260101):                                           # as in the first run, and in a later one
            got = [texts[h] for h in order.arrange(db, {h: 10 for h in texts}, since=since, today=20261230).hashes]
            self.assertEqual(got[-2:], ["file:Papers/x.zip//a.md", "file:Papers/x.zip//t.csv"])
            self.assertEqual(sorted(got[:-2]), ["file:Papers/n.md", "file:Papers/x.zip"])


class Links(Case):
    def cloud(self, files):
        self.put(CLOUD + "/x.zip", files)
        self.rows(yes(self.home), yes(self.home / FL.CLOUD))
        self.collect()

    def test_a_link_opens_the_archive_and_says_so(self):
        self.cloud([("Letters/offer.md", "quokkalantern")])
        resp = self.search("quokkalantern")
        r, = resp["results"]
        zipfile = str(self.home / CLOUD / "x.zip")
        self.assertEqual(r["mac_link"], FL.on_mac(zipfile))
        self.assertTrue(r["link"].endswith("/Papers/x.zip"))
        text = self.cli("search", "quokkalantern", "--exact", "--no-log")
        self.assertNotIn("link", text)                                           # `show` has them
        text = self.cli("show", r["doc_id"])
        self.assertIn("link to the archive on this Mac: " + r["mac_link"], text)
        self.assertIn("link to the archive on iPhone or iPad: " + r["link"], text)
        d = json.loads(self.cli("show", r["doc_id"], "--json"))
        got, = self.links("offer.md")
        for t in (MCP.format_results(resp, "exact"), MCP.format_document(d, 0)[0], MCP.format_link(got)):
            self.assertIn("(opens the archive on this Mac; ", t)
            self.assertIn("(opens the archive in the Files app on an iPhone or iPad; ", t)
            self.assertIn("[x.zip](%s)" % r["mac_link"], t)
            self.assertIn("in “x.zip”: “Letters/offer.md”", t)
        own = MCP.format_results(self.search("Letters/offer.md"), "exact")       # the archive itself
        self.assertNotIn("opens the archive", own.split("\n\n")[1])

    def test_by_a_name_or_a_path_in_an_archive(self):
        self.put("Papers/x.zip", [("Letters/offer.md", "leek"), ("both.md", "chard"), ("in.zip", zipped([("deep.md", note(
            "fennel"))])), ("a/two.md", "parsnip"), ("b/two.md", "celery"), ("Letters/Case.md", "radish")])
        self.put("Papers/y.zip", [("both2.md", "turnip"), ("three.md", "borage")])
        self.put("Old/y.zip", [("three.md", "lovage"), ("beds.md", "x1")])
        self.write("Work/both.md", "Work/y.zip.md", "Work/a/lots.md", "Work/b/lots.md")
        self.put("Papers/z.zip", [("lots.md", "sorrel")])
        self.rows(yes(self.home))
        self.collect()
        x, zipped_ = self.home / "Papers/x.zip", "Papers/x.zip"
        for asked, want in (
                ("offer.md", (zipped_, "Letters/offer.md")), ("OFFER.md", (zipped_, "Letters/offer.md")),
                ("deep.md", (zipped_, "in.zip/deep.md")), ("case.MD", (zipped_, "Letters/Case.md")),
                (x / "Letters/offer.md", (zipped_, "Letters/offer.md")), (x / "in.zip/deep.md", (zipped_, "in.zip/deep.md")),
                ("~/Papers/x.zip/letters/offer.md", (zipped_, "Letters/offer.md")), (x, (zipped_, None)),
                (x / "a/two.md", (zipped_, "a/two.md")), ("x.zip", (zipped_, None)),
                ("both.md", ("Work/both.md", None)), (x / "both.md", (zipped_, "both.md")),
                ("two.md", None), ("three.md", None), ("lots.md", None), (x / "Letters", None), (x / "nothere.md", None),
                (self.home / "Papers/z.zip/lots.md", ("Papers/z.zip", "lots.md")), ("nothere.md", None)):
            self.assertEqual(self.told(asked), [want], asked)
        self.assertEqual(self.links("offer.md")[0]["mac_link"], FL.on_mac(str(x)))
        leads = str(self.home / "Old/y.zip")             # of an archive read through a link, the row the index job keeps
        self.sql("INSERT INTO link_targets VALUES ('file:Papers/x.zip', '%s')" % leads)
        self.assertEqual(self.links("offer.md")[0]["mac_link"], FL.on_mac(leads))

    def test_what_may_not_be_named(self):
        """The rules in force now count, for the archive and for each name in it."""
        self.put("Papers/x.zip", [("Letters/offer.md", "leek"), ("Private/two.md", "chard")])
        self.put("Work/y.zip", [("two.md", "fennel"), ("one.md", "celery")])
        self.rows(yes(self.home))
        self.collect()
        x = self.home / "Papers/x.zip"
        self.assertEqual(self.told("two.md", "one.md"), [None, ("Work/y.zip", "one.md")])
        self.rows(yes(self.home), no(self.home / "Work"))
        self.look()
        self.assertEqual(self.told("two.md", "one.md"), [("Papers/x.zip", "Private/two.md"), None])
        self.rows(yes(self.home), exclude={"patterns": ["two.*"]})
        self.assertEqual(self.told("two.md", x / "Private/two.md", "offer.md", x),
                         [None, None, ("Papers/x.zip", "Letters/offer.md"), ("Papers/x.zip", None)])

    def test_mentions(self):
        """Of an archive, though it has files in it; of no file in there; and by one in there of a file on the disk, but
        of none when two have the name: no folder is nearer than another."""
        self.put("Papers/x.zip", [("Letters/offer.md", "leek")] + [("n%03d.md" % i, "leek n%d" % i) for i in range(230)] + [
            ("Letters/memo.md", b"The figures for the shed are in budget-2026.xlsx and twice-2026.xlsx, and offer.md says who pays.\n")])
        xlsx = sheet([["leek", "North"]], self.tmp)
        (self.home / "Old").mkdir()
        for name in ("Papers/budget-2026.xlsx", "Papers/twice-2026.xlsx", "Old/twice-2026.xlsx"):
            (self.home / name).write_bytes(xlsx)
        (self.home / "Papers" / "note.md").write_text(
            "All the quokkalantern papers are in x.zip, the offer itself in offer.md, both from March.\n", encoding="utf-8")
        self.rows(yes(self.home))
        self.collect()
        r, = self.search("quokkalantern")["results"]
        self.assertEqual([m["path"] for m in r["mentions"]], ["Papers/x.zip"])
        r, = [r for r in self.search("who pays")["results"]]
        self.assertEqual((r["inside"], [m["path"] for m in r["mentions"]]),
                         ("Letters/memo.md", ["Papers/budget-2026.xlsx"]))


class EachKind(Case):
    """One archive with a file of each kind, from the index run to the last trace of it."""

    @staticmethod
    def pages(p, w):
        d = I.Doc()
        d.pages(p, d.text("The %s goes behind the shed" % w))

    @staticmethod
    def numbers(p, w):
        d = I.Doc()
        d.numbers(p, [I.Sheet("Beds", [d.table("Plants", [["Plant", "Bed"], [w, "North"], ["leek", "South"]])])])

    def one_of_each(self):
        """[(name in the archive, the one word only it has, its bytes)]"""
        d = Path(tempfile.mkdtemp(dir=str(self.tmp)))
        rows = lambda w: [Sheet("Beds", [["Plant", "Bed"], [w, "North"], ["leek", "South"]])]      # noqa: E731
        deck = lambda w: [Slide("Plan", ["The %s goes behind the shed" % w])]                       # noqa: E731
        page = "<html><body><h1>Garden</h1><p>The %s goes behind the shed, beside the old wall.</p></body></html>"

        def written(ending, make, what):
            p = str(d / ("made" + ending))
            make(p, what)
            with open(p, "rb") as f:
                return f.read()

        def office(ending, w):
            src, out = str(d / "made.txt"), str(d / ("made" + ending))
            with open(src, "wb") as f:
                f.write(note(w))
            subprocess.run(["/usr/bin/textutil", "-convert", ending[1:], "-output", out, src], check=True, timeout=60)
            with open(out, "rb") as f:
                return f.read()
        made = {
            ".md": note, ".markdown": note, ".txt": note, ".html": lambda w: (page % w).encode(),
            ".htm": lambda w: (page % w).encode(), ".pdf": RP.pdf, ".docx": lambda w: RP.small_docx("The %s goes." % w),
            ".eml": lambda w: SF.mail("The %s goes behind the shed." % w),
            ".emlx": lambda w: SF.emlx(SF.mail("The %s goes behind the shed." % w)),
            ".webarchive": lambda w: SF.webarchive(page % w),
            ".csv": lambda w: ("Plant,Bed\n%s,North\nleek,South\n" % w).encode(),
            ".tsv": lambda w: ("Plant\tBed\n%s\tNorth\nleek\tSouth\n" % w).encode()}
        for e in (".doc", ".rtf", ".odt"):
            made[e] = functools.partial(office, e)
        for e, make, what in ((".xlsx", xlsx, rows), (".xlsm", xlsx, rows), (".ods", ods, rows), (".xls", OO.xls, rows),
                              (".pptx", DK.pptx, deck), (".pptm", DK.pptx, deck), (".ppsx", DK.pptx, deck), (".odp", DK.odp, deck),
                              (".ppt", OO.ppt, deck), (".pps", OO.ppt, deck)):
            made[e] = lambda w, e=e, make=make, what=what: written(e, make, what(w))
        for e, make in ((".pages", self.pages),
                        (".numbers", self.numbers),
                        (".key", lambda p, w: I.Doc().keynote(p, [I.Slide("Plan", ["The %s goes behind the shed" % w])]))):
            made[e] = lambda w, e=e, make=make: written(e, make, w)
        # nothing is forgotten here once a kind joins: Outlook's has no reader so far
        there = {e for e, k in K.KINDS.items() if k.kind != K.ARCHIVE and os.path.exists(
            str(self.tree / "hayfind" / "readers" / (k.module + ".py")))}
        self.assertEqual(set(made), (F.EXTS | there))
        return [("Part %s/zebra%sq%s" % (e[1:], e[1:], e), "quokka%sq" % e[1:], make("quokka%sq" % e[1:]))
                for e, make in sorted(made.items())]

    def test_from_the_first_run_to_the_last_trace(self):
        each = self.one_of_each()
        files = [(n, data) for n, _w, data in each]
        self.put("Papers/x.zip", files)
        self.write("Papers/a.md")
        self.rows(yes(self.home))
        self.collect()
        for name, word, _data in each:
            r, = [r for r in self.search(word)["results"] if r["inside"]]
            self.assertEqual((r["path"], r["inside"]), ("Papers/x.zip", name))
            self.assertEqual(self.told(self.home / "Papers/x.zip" / name), [("Papers/x.zip", name)])
        self.assertEqual(len(self.files()), len(each) + 2)

        os.rename(str(self.home / "Papers"), str(self.home / "Letters"))         # the folder moves
        self.collect()
        self.assertEqual({r["path"] for _n, w, _d in each for r in self.search(w)["results"] if r["inside"]}, {"Letters/x.zip"})
        self.assertEqual(len(self.files()), len(each) + 2)

        self.put("Letters/x.zip", [("New/" + n if n.endswith((".xls", ".eml")) else n, data) for n, data in files
                                   if not n.endswith((".ppt", ".rtf"))] + [("fresh.md", "quokkafresh")])
        self.collect()                                   # the archive is another one
        for name, word, _data in each:
            want = [] if name.endswith((".ppt", ".rtf")) else ["New/" + name if name.endswith((".xls", ".eml")) else name]
            self.assertEqual([r["inside"] for r in self.search(word)["results"] if r["inside"]], want)
        self.assertEqual([r["inside"] for r in self.search("quokkafresh")["results"] if r["inside"]], ["fresh.md"])

        for name, _word, _data in each[::2]:             # every second one is forgotten, the rest with the archive
            if name.endswith((".ppt", ".rtf")):
                continue
            name = "New/" + name if name.endswith((".xls", ".eml")) else name
            self.cli("forget", "Letters/x.zip/" + name)
        self.collect()
        for name, word, _data in each[::2]:
            self.assertEqual([r["inside"] for r in self.search(word)["results"] if r["inside"]], [], name)
            self.assertEqual(self.holding(word, word.replace("quokka", "zebra")), [], name)
        self.cli("forget", "Letters/x.zip")
        self.collect()
        self.assertEqual((self.files(), self.holding("quokka", "zebra", "fresh.md")), (["Letters/a.md"], []))


if __name__ == "__main__":
    unittest.main()
