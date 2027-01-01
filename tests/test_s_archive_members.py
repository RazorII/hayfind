"""test_s_archive_members.py: the files in an archive as documents of their own, stored in parts.

    scripts/run-tests.sh test_s_archive_members

The archives are real ones and their reader's own process lists them and hands the files over. Where a fault is needed
(a reader that is stopped, a list from one a file took over), Faulty stands between the two. Archives are switched on
here alone: Case.setUp. Only the wall is left out, since the suite runs in one (_reader_process.py).

- Entries: ids, dates, rows and names; what is left out is counted and never named.
- In parts: a run that ends before the archive does, and the next one.
- Lacking: no process, room or open file left on this Mac.
- Changed: files that went, that came, and that stayed the same.
- Limits: files, rows, text and bytes over an archive and the one in it.

Every file is invented; no key stands here in full. stdlib only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import contextlib
import errno
import gzip
import io
import os
import shutil
import sqlite3
import tarfile
import time
import unicodedata
import unittest
import zipfile
from unittest import mock

import test_s_collect as SC                                                      # noqa: E402
from test_s_collect import C, L, files_reader as F                               # noqa: E402
import _iwork_files as I                                                         # noqa: E402
import _reader_process as RP                                                     # noqa: E402
from _sheet_files import Sheet, xlsx                                             # noqa: E402
import test_s_office_files as TO                                                 # noqa: E402
from test_s_places import token                                                  # noqa: E402
from test_s_reader_archive import made, zipped                                   # noqa: E402
from hayfind import derived, file_counts as FC, members as MB, redact as X, removal                 # noqa: E402
from hayfind.readers import child, formats as FM, in_archive as IN, kinds as K, runner as RUN     # noqa: E402

BEDS = ("leek", "chard", "fennel", "parsnip", "celery", "radish", "turnip", "borage", "lovage", "sorrel")


def note(word):
    return ("The %s goes behind the shed, beside the old wall.\n" % word).encode()


def sheet(rows, dir_):
    p = os.path.join(str(dir_), "made.xlsx")
    xlsx(p, [Sheet("Beds", [["Plant", "Bed"]] + rows)])
    with open(p, "rb") as f:
        return f.read()


class Faulty(object):
    """runner.members with a hook before each file, and another list than the reader's."""

    def __init__(self, real, before=None, listed=None):
        self.real, self.before, self.listed, self.taken, self.opened = real, before, listed, [], 0

    def __call__(self, kind, copy, name):
        a, me = self.real(kind, copy, name), self
        self.opened, self.copy = self.opened + 1, copy

        class One(object):
            list = me.listed(a.list) if me.listed else a.list
            ended, close = property(lambda _s: a.ended), a.close

            def take(self, no, ext):
                me.taken.append(a.list.members[no].name)
                if me.before:
                    me.before(a.list.members[no].name)
                return a.take(no, ext)
        return One()


class Case(TO.Case):
    def setUp(self):
        super().setUp()
        self.spy = Faulty(RUN.members)
        RP.patch(self, RUN, "members", self.spy)

    def put(self, name, files, make=zipped):
        with open(self.path(name), "wb") as f:
            f.write(files if isinstance(files, bytes) else make(files))

    def run_(self, **kw):
        FM.fresh()
        del self.spy.taken[:]
        self.spy.opened = 0
        got = self.t.collect(["file"], **kw)
        self.assertTrue(got["ok"], got)
        return got

    def inside(self, name="x.zip"):
        """{name inside: its text}"""
        n = len("file:%s//" % name)
        return {d[n:]: self.text(d[5:]) for d in self.t.docs("file") if d.startswith("file:%s//" % name)}

    def key(self, doc_id):
        return self.t.q("SELECT source_key FROM documents WHERE doc_id=?", doc_id)[0][0]

    def extra(self, doc_id):
        return C.json.loads(self.t.q("SELECT extra FROM documents WHERE doc_id=?", doc_id)[0][0])

    def whole(self, name="x.zip"):
        return not self.key("file:" + name).startswith((MB.PART, "wait:", "aside:"))


class Names(unittest.TestCase):
    def test_a_name_that_could_mean_something_else(self):
        for n in ("a.txt", "Letters/offer.docx", "a b/\u00e9.md", "C:x", "...", "a/..b"):
            self.assertEqual(MB.judged(n), n)
        self.assertEqual(MB.judged("e\u0301.md"), "\u00e9.md")
        for n in ("", "../x", "a/../b", "/etc/x", "a//b", "./a", "a/", "a\nb", "a\x00b", "a\u202eb", "a\u200bb", "C:/x",
                  "C:\\x", "a\\b", "\ud800", "\ufeffa", ".."):
            self.assertIsNone(MB.judged(n), ascii(n))

    def test_ids(self):
        ids = MB.ids_of("file:x.zip", ["a.txt", "in.zip", "a.txt", None, "in.zip", "a.txt"])
        self.assertEqual(ids, ["file:x.zip//a.txt", "file:x.zip//in.zip", "file:x.zip//a.txt/./2", None,
                               "file:x.zip//in.zip/./2", "file:x.zip//a.txt/./3"])
        deep = MB.ids_of(ids[4], ["b/a.txt", "b/a.txt"])[1]
        self.assertEqual((MB.archive_of(deep), MB.inner(deep)), ("file:x.zip", "in.zip/b/a.txt"))
        self.assertEqual(MB.shown(deep, "p/x.zip"), "p/x.zip/in.zip/b/a.txt")
        same = {MB.forgotten_id("file:x.zip//" + n) for n in (
            "in.zip//\u00c9a.txt", "In.zip//e\u0301A.TXT/./2", "in.zip/./3//\u00e9a.txt")}
        self.assertEqual(len(same), 1)
        self.assertEqual({MB.forgotten_id("file:x.zip//" + n) in same for n in ("in.zip/\u00e9a.txt", "in.zip//ea.txt")},
                         {False})
        sharp = {MB.forgotten_id("file:x.zip//Ma%s.txt" % s) for s in (chr(0xdf), chr(0x1e9e), "ss", "SS")}
        self.assertEqual(len(sharp), 1)
        marks = {MB.forgotten_id("file:x.zip//%s.txt" % "".join(map(chr, n))) for n in ((0x1fb4,), (0x1fbc, 0x301))}
        self.assertEqual(len(marks), 1, "a letter with two marks, small and capital")
        self.assertRegex(same.pop(), r"\Afile:x\.zip//\./[0-9a-f]{64}\Z")
        self.assertEqual((MB.shown("file:a.txt", "a.txt"), MB.archive_of("page:http://x//y")), ("a.txt", "page:http://x//y"))


class Entries(Case):
    def test_each_file_is_a_document(self):
        self.put("Papers/x.zip", [("Letters/offer.docx", RP.small_docx("The quincewort offer stands until May.")),
                                  ("a.txt", note("larkspur")), ("Letters/plan.md", b"# Beds\n\nThe billhook is in the shed, beside the old wall and the rake.\n"),
                                  ("beds.xlsx", sheet([[b, "North"] for b in BEDS], self.t.dir))])
        self.run_()
        name = "Papers/x.zip"
        self.assertEqual(set(self.inside(name)), {"Letters/offer.docx", "a.txt", "Letters/plan.md", "beds.xlsx"})
        self.assertIn("File: Papers/x.zip/Letters/offer.docx\n", self.inside(name)["Letters/offer.docx"])
        self.assertIn("quincewort", self.inside(name)["Letters/offer.docx"])
        self.assertIn("File: Papers/x.zip/Letters/plan.md › Beds", self.inside(name)["Letters/plan.md"])
        self.assertEqual(self.t.q("SELECT DISTINCT path FROM documents WHERE doc_id LIKE 'file:Papers/x.zip%'"), [(name,)])
        self.assertEqual(dict(self.t.q("SELECT doc_id, title FROM documents WHERE doc_id LIKE '%//%'")),
                         {"file:Papers/x.zip//Letters/offer.docx": "offer.docx", "file:Papers/x.zip//a.txt": "a.txt",
                          "file:Papers/x.zip//Letters/plan.md": "Beds", "file:Papers/x.zip//beds.xlsx": "beds.xlsx"})
        self.assertEqual({r[0] for r in self.t.q("SELECT date FROM documents WHERE doc_id LIKE '%//%'")}, {"2026-03-14"})
        self.assertEqual([self.extra("file:Papers/x.zip//" + n)["kind"] for n in ("a.txt", "beds.xlsx")], ["member", "table"])
        self.assertEqual(self.t.q("SELECT archive, name, rows, cut FROM members WHERE doc_id='file:Papers/x.zip//beds.xlsx'"),
                         [("file:Papers/x.zip", "beds.xlsx", 10, 0)])
        text = self.text(name)
        for n in self.inside(name):
            self.assertIn(n, text)
        self.assertNotIn("quincewort", text)
        self.assertEqual((self.extra("file:Papers/x.zip").get("members"), self.extra("file:Papers/x.zip").get("members_left")),
                         (4, None))
        self.assertTrue(self.whole(name))
        self.assertEqual(self.t.q("SELECT count(*) FROM doc_producer WHERE doc_id LIKE 'file:Papers/x.zip%'"), [(2,)])
        self.assertEqual([n for _d, _s, names in os.walk(str(C.P.staging)) for n in names], [])

    def test_a_zip_has_a_clocks_time_and_a_tar_has_the_right_one(self):
        from zoneinfo import ZoneInfo
        def restore(old=os.environ.get("TZ")):
            os.environ.pop("TZ", None)
            if old is not None:
                os.environ["TZ"] = old
            time.tzset()
        self.addCleanup(restore)
        os.environ["TZ"] = "Europe/Paris"
        time.tzset()
        RP.patch(self, C, "ZONE", ZoneInfo("Europe/Paris"))
        out = io.BytesIO()
        clocks = {"summer.txt": (2026, 7, 14, 23, 30, 0), "winter.txt": (2026, 1, 14, 0, 10, 0),
                  "gap.txt": (2026, 3, 29, 2, 30, 0), "none.txt": (1980, 1, 1, 0, 0, 0)}
        with zipfile.ZipFile(out, "w") as z:
            for n, at in clocks.items():
                z.writestr(zipfile.ZipInfo(n, at), note("leek"))
        self.put("x.zip", out.getvalue())
        self.put("y.tar", made([("x.zip", out.getvalue())]))
        self.run_()

        def times(name):
            n = len("file:%s//" % name)
            return {d[n:]: (day, born) for d, day, born in self.t.q(
                "SELECT doc_id, date, born FROM documents WHERE doc_id LIKE ?", "file:%s//%%" % name)}
        got = times("x.zip")
        self.assertEqual({n: got[n] for n in ("summer.txt", "winter.txt", "gap.txt")}, {
            "summer.txt": ("2026-07-14", "2026-07-14T23:30:00+02:00"),
            "winter.txt": ("2026-01-14", "2026-01-14T00:10:00+01:00"),
            "gap.txt": ("2026-03-29", "2026-03-29T03:30:00+02:00")})             # half past two wasn't
        self.assertEqual(got["none.txt"], self.t.q("SELECT date, born FROM documents WHERE doc_id='file:x.zip'")[0])
        self.assertEqual(times("y.tar")["x.zip//summer.txt"], got["summer.txt"])
        with tarfile.open(self.path("z.tar"), "w") as t:
            i = tarfile.TarInfo("a.txt")
            i.size, i.mtime = len(note("leek")), 1784064600                      # 23:30 in Paris
            t.addfile(i, io.BytesIO(note("leek")))
        self.run_()
        self.assertEqual(times("z.tar")["a.txt"], got["summer.txt"])

    def test_nothing_is_opened_again(self):
        self.put("x.zip", [("a.txt", note("larkspur"))])
        self.run_()
        before = self.t.docs()
        got = self.run_()
        self.assertEqual((self.spy.opened, got.get("docs_deleted", 0), got["docs_unchanged"]), (0, 0, 2))      # and note.md
        self.assertEqual(self.t.docs(), before)

    def test_touched_only(self):
        self.put("x.zip", [("a.txt", note("larkspur"))])
        self.run_()
        os.utime(self.path("x.zip"), (1, 1))
        self.run_()
        self.assertEqual((self.spy.opened, set(self.inside()), self.whole()), (0, {"a.txt"}, True))
        self.run_()
        self.assertEqual(self.spy.opened, 0)

    def test_tars_and_packed_ones(self):
        import gzip
        self.put("x.tar", [("a.txt", note("larkspur")), ("b/c.md", note("billhook"))], made)
        self.put("y.tar.gz", gzip.compress(made([("a.txt", note("quincewort"))])))
        self.put("letter.txt.gz", gzip.compress(note("salsify")))
        self.run_()
        self.assertEqual(set(self.inside("x.tar")), {"a.txt", "b/c.md"})
        self.assertIn("quincewort", self.inside("y.tar.gz")["a.txt"])
        self.assertEqual([("salsify" in t) for t in self.inside("letter.txt.gz").values()], [True])

    def test_the_same_name_twice_and_in_two_forms(self):
        self.put("x.tar", [("a.txt", note("leek")), ("a.txt", note("chard")), ("A.txt", note("fennel")),
                           ("\u00e9.txt", note("parsnip")), ("e\u0301.txt", note("celery"))], made)
        self.run_()
        got = self.inside("x.tar")
        self.assertEqual({k: next(b for b in BEDS if b in v) for k, v in got.items()},
                         {"a.txt": "leek", "a.txt/./2": "chard", "A.txt": "fennel", "\u00e9.txt": "parsnip",
                          "\u00e9.txt/./2": "celery"})
        self.assertIn("File: x.tar/a.txt\n", got["a.txt/./2"])
        self.assertTrue(all(unicodedata.is_normalized("NFC", d) for d in self.t.docs()))

    def test_what_is_left_out_is_counted_and_never_named(self):
        key = "-----BEGIN %s KEY-----\nbillhook\n" % "PRIVATE"
        self.put("x.zip", [("a.txt", note("larkspur")), ("photo-marrowfat.jpg", b"\xff\xd8"), (".salsify/b.txt", note("leek")),
                           ("node_modules/chervil.md", note("leek")), ("Node_Modules/tansy.md", note("leek")),
                           ("__MACOSX/lovage.txt", note("leek")), ("sorrel.key", key.encode()), ("~$borage.docx", b"x")])
        self.run_()
        self.assertEqual(set(self.inside()), {"a.txt"})
        self.assertEqual((self.extra("file:x.zip")["members"], self.extra("file:x.zip")["members_left"]), (1, 7))
        self.nowhere("marrowfat", "salsify", "chervil", "tansy", "lovage", "sorrel", "borage", "billhook")

    def test_a_list_from_a_reader_that_was_taken_over(self):
        """Names that would lead somewhere else are counted; the others keep their own numbers."""
        bad = ["../../note.md", "/etc/marrowfat.txt", "", "a\nsalsify.txt", "C:\\chervil.txt", "a\u202etansy.txt", "good.txt"]
        self.put("x.zip", [("%d.txt" % i, note(BEDS[i])) for i in range(len(bad))])
        self.spy.listed = lambda l: l._replace(members=tuple(m._replace(name=n) for m, n in zip(l.members, bad)))
        self.run_()
        self.assertEqual({k: "turnip" in v for k, v in self.inside().items()}, {"good.txt": True})
        self.assertEqual((self.spy.taken, self.extra("file:x.zip")["members_left"]), (["6.txt"], 6))
        self.nowhere("marrowfat", "salsify", "chervil", "tansy")

    def test_a_file_of_passwords_by_its_name(self):
        self.put("x.zip", [("Passwords.csv", b"Site,Word\nshed,billhook\n"), ("Keys/Logins.zip", zipped([("a.txt", note("salsify"))])),
                           ("a.txt", note("larkspur"))])
        self.put("Logins.zip", [("a.txt", note("quincewort"))])
        self.run_()
        self.assertEqual(self.spy.taken, ["a.txt"])
        self.assertEqual(self.inside()["Passwords.csv"].strip(), "File: x.zip/Passwords.csv")
        self.assertEqual((self.inside("Logins.zip"), self.text("Logins.zip").strip()), ({}, "File: Logins.zip"))
        self.nowhere("billhook", "salsify", "quincewort")

    def test_passwords_packed_alone_and_in_a_folder(self):
        """A file called just Passwords is one with .gz behind its ending too, on the disk and in an archive. A folder's
        name says nothing, in neither."""
        table = b"Site,Bed\nshed,%s\n"
        self.put("x.zip", [("Passwords.csv.gz", gzip.compress(table % b"billhook")),
                           ("Passwords/data.csv", table % b"larkspur"), ("a/Logins.csv", table % b"tansy")])
        for rel, data in (("b/Passwords.csv.gz", gzip.compress(table % b"salsify")),
                          ("Passwords/data.csv", table % b"leek")):
            (self.t.files_root / rel).parent.mkdir(exist_ok=True)
            (self.t.files_root / rel).write_bytes(data)
        self.run_()
        self.assertIn("larkspur", self.inside()["Passwords/data.csv"])
        self.assertIn("leek", self.text("Passwords/data.csv"))
        self.assertEqual(self.text("b/Passwords.csv.gz").strip(), "File: b/Passwords.csv.gz")
        self.nowhere("billhook", "salsify", "tansy")

    def test_a_key_file_that_is_no_presentation(self):
        self.assertTrue(F._takes("web.key"))
        self.put("x.zip", [("a.txt", note("leek")), ("web.key", note("quincewort")),
                           ("two.key", zipped([("billhook.txt", note("salsify"))]))])
        self.run_()
        self.assertEqual((set(self.inside()), self.extra("file:x.zip")["members_left"]), ({"a.txt"}, 2))
        self.nowhere("quincewort", "web.key", "two.key", "billhook", "salsify")

    def test_documents_of_pages_numbers_and_keynote(self):
        made_ = []
        for ending, what in ((".pages", lambda d, p: d.pages(p, d.text("The quincewort is behind the shed"))),
                             (".numbers", lambda d, p: d.numbers(p, [I.Sheet("Beds", [d.table("Plants", [
                                 ["Plant", "Bed"], ["larkspur", "North"]])])])),
                             (".key", lambda d, p: d.keynote(p, [I.Slide("Opening", ["The billhook is sharp"])]))):
            p = os.path.join(str(self.t.dir), "made" + ending)
            what(I.Doc(), p)
            with open(p, "rb") as f:
                made_.append(("plan" + ending, f.read()))
        self.put("x.zip", made_)
        self.run_()
        got = self.inside()
        self.assertEqual({n: [w in got[n] for w in ("quincewort", "larkspur", "billhook")] for n in got}, {
            "plan.pages": [True, False, False], "plan.numbers": [False, True, False], "plan.key": [False, False, True]})
        self.assertTrue(self.whole())
        self.run_()
        self.assertEqual(self.spy.opened, 0)

    def test_a_secret_in_a_text_and_in_a_name(self):
        a, b = token(), token()
        self.put("x.zip", [("a.txt", ("The larkspur key is %s today.\n" % a).encode()), ("b/%s.txt" % b, note("billhook")),
                           ("c.txt", note("salsify"))])
        self.run_()
        self.assertEqual(set(self.inside()), {"a.txt", "c.txt"})
        self.assertTrue(self.whole())
        self.assertEqual(self.extra("file:x.zip")["members"], 2)
        self.nowhere(a, b, "billhook")
        self.run_()
        self.assertEqual(self.spy.opened, 0)

    def test_an_archive_in_an_archive(self):
        deeper = zipped([("d.txt", note("chervil"))])
        self.put("x.zip", [("in.zip", zipped([("b/a.txt", note("larkspur")), ("deeper.zip", deeper)])), ("a.txt", note("leek")),
                           ("broken.zip", b"PK\x03\x04 no archive")])
        self.run_()
        self.assertEqual(set(self.inside()), {"in.zip//b/a.txt", "a.txt"})
        self.assertIn("File: x.zip/in.zip/b/a.txt\n", self.inside()["in.zip//b/a.txt"])
        self.assertEqual((self.extra("file:x.zip")["members"], self.extra("file:x.zip")["members_left"]), (2, 2))
        self.assertTrue(self.whole())
        self.nowhere("chervil")

    def test_an_archive_in_icloud_and_one_that_isnt_read_now(self):
        self.put("x.zip", [("a.txt", note("larkspur"))])
        self.run_()
        with mock.patch.object(C, "is_dataless", lambda st: st.st_size == os.path.getsize(self.path("x.zip"))):
            got = self.run_()
        self.assertEqual((got["evicted_skipped"], got.get("docs_deleted", 0)), (1, 0))
        self.assertEqual(set(self.t.q("SELECT state FROM documents WHERE doc_id LIKE 'file:x.zip%'")), {("evicted",)})
        self.run_()
        self.assertEqual(set(self.t.q("SELECT state FROM documents WHERE doc_id LIKE 'file:x.zip%'")), {("live",)})
        with mock.patch.object(FM, "on", lambda: {}):
            self.run_()
        self.assertEqual(set(self.inside()), {"a.txt"})

    def test_a_document_that_goes_takes_its_row_along(self):
        self.put("x.zip", [("a.txt", note("larkspur")), ("b.txt", note("leek"))])
        self.run_()
        db = C.open_index()
        self.addCleanup(db.close)
        removal.remove(db, ["file:x.zip//a.txt"])
        db.commit()
        self.assertEqual(db.execute("SELECT name FROM members").fetchall(), [("b.txt",)])
        plain = sqlite3.connect(str(C.P.index_db))       # as an older hayfind does, which doesn't know the table
        self.addCleanup(plain.close)
        plain.execute("PRAGMA foreign_keys=ON")
        plain.execute("DELETE FROM documents WHERE doc_id='file:x.zip//b.txt'")
        self.assertEqual(plain.execute("SELECT count(*) FROM members").fetchone(), (0,))


class InParts(Case):
    def setUp(self):
        super().setUp()
        self.files = [("%s.txt" % b, note(b)) for b in BEDS]
        self.put("x.zip", self.files)

    def all_there(self):
        self.assertEqual(self.inside(), {"%s.txt" % b: "File: x.zip/%s.txt\n%s" % (b, note(b).decode().strip()) for b in BEDS})
        self.assertEqual(self.extra("file:x.zip")["members"], len(BEDS))
        self.assertTrue(self.whole())
        self.assertEqual(len(self.t.q("SELECT * FROM members WHERE archive='file:x.zip'")), len(BEDS))

    def test_a_stop_and_the_next_run(self):
        def stop(name):
            if name == "celery.txt":
                raise RUN.Stopped("this step has to end")
        self.spy.before = stop
        got = self.run_()
        self.assertEqual((set(self.inside()), self.whole(), got.get("left")), ({b + ".txt" for b in BEDS[:4]}, False, 1))
        self.assertEqual(self.extra("file:x.zip")["members"], 4)
        self.spy.before = None
        self.run_()
        self.assertEqual(self.spy.taken, [b + ".txt" for b in BEDS[4:]])
        self.all_there()
        self.run_()
        self.assertEqual(self.spy.opened, 0)

    def test_killed_after_the_first_write(self):
        """Every batch is two documents; the process ends with the second."""
        real, n = L._store, []

        class Killed(BaseException):
            pass

        def store(*a, **kw):
            n.append(1)
            if len(n) == 3:
                raise Killed()
            return real(*a, **kw)
        with mock.patch.object(L, "BATCH_DOCS", 2), mock.patch.object(L, "_store", store), self.assertRaises(Killed):
            self.run_()
        there = set(self.inside())
        self.assertTrue(0 < len(there) < len(BEDS), there)
        self.assertFalse(self.whole())
        self.run_()
        self.assertEqual(set(self.spy.taken), {b + ".txt" for b in BEDS} - there)
        self.all_there()

    def test_a_stop_before_the_list(self):
        """It had its turn: what is new comes before it."""
        def stop(_archive, *_args):
            raise RUN.Stopped("this step has to end")
        with mock.patch.object(IN._Open, "__init__", stop):
            self.run_()
        self.assertEqual(self.inside(), {})
        self.put("y.zip", [("b.txt", note("salsify"))])
        self.run_()
        self.assertEqual(self.spy.taken[0], "b.txt")
        self.all_there()

    def test_how_the_status_counts_them(self):
        """Once each, and one that isn't finished as one to be read again."""
        self.put("bad.zip", b"PK\x03\x04 nothing")
        data = bytearray(zipped([("a.txt", note("quincewort"))]))
        data[data.index(b"PK\x03\x04") + 6] |= 1
        data[data.index(b"PK\x01\x02") + 8] |= 1
        self.put("shut.zip", bytes(data))
        self.clock(200)
        self.run_()
        self.assertEqual(self.counted(), {"searchable": 1, "members": 3, "again": 1, "damaged": 1, "locked": 1})
        with contextlib.closing(C.open_index(readonly=True)) as db:
            self.assertEqual(FC.names(db), {w: [n] for w, n in (
                ("again", "x.zip"), ("damaged", "bad.zip"), ("locked", "shut.zip"))})
        for _ in range(3):
            self.run_()
        self.all_there()
        self.assertEqual(self.counted(), {"searchable": 1, "members": 10, "damaged": 1, "locked": 1})

    def counted(self):
        with contextlib.closing(C.open_index(readonly=True)) as db:
            got = FC.gather(db)
        self.assertEqual(got.pop("text", {}), {"searchable": 1})
        self.assertEqual(set(got), {"archive"})
        return got["archive"]

    def clock(self, step):
        """Each file takes `step` seconds of the ten minutes."""
        now, real = [0.0], time.monotonic
        RP.patch(self, F, "time", mock.Mock(monotonic=lambda: now[0] + real() / 1e6))
        self.spy.before = lambda _name: now.__setitem__(0, now[0] + step)

    def test_ten_minutes_a_run(self):
        self.clock(200)
        for n, left in ((3, 1), (6, 1), (9, 1), (10, 0)):
            got = self.run_()
            self.assertEqual((len(self.inside()), got.get("left", 0), got["incomplete"], self.whole()), (n, left, [], not left))
        self.all_there()

    def slow_lists(self, step):
        """The list of each archive in the archive takes `step` seconds, and nothing else any."""
        self.clock(0)
        real, now = RUN.members, F.time.monotonic

        def members(kind, copy, name):
            if name.startswith("in"):
                self.at[0] += step
            return real(kind, copy, name)
        self.at = [0.0]
        F.time.monotonic = lambda: now() + self.at[0]
        RP.patch(self, RUN, "members", members)

    def others(self):
        """A small archive and a table that come after the first run."""
        self.put("y.zip", [("b.txt", note("salsify"))])
        with open(self.path("new.xlsx"), "wb") as f:
            f.write(sheet([["Chervil", "North"]], self.t.dir))

    def others_there(self):
        return "b.txt" in self.inside("y.zip") and "file:new.xlsx" in self.t.docs()

    def test_an_archive_made_anew_before_every_run(self):
        """It needs more than a run's ten minutes each time. The others don't wait for it."""
        self.clock(200)
        for run in range(7):
            self.put("x.zip", [("%s.txt" % b, note("%s-%d" % (b, run))) for b in BEDS])
            self.run_()
            self.assertGreater(len(self.inside()), 1, run)
            if run == 0:
                self.others()
            else:
                self.assertEqual(self.others_there(), True, run)
        for _ in range(4):                               # left alone, it gets done
            self.run_()
        self.assertTrue(self.whole())
        self.assertEqual(len(self.inside()), len(BEDS))
        self.assertTrue(all("-6 goes" in t for t in self.inside().values()))

    def test_two_archives_take_turns(self):
        """Each needs four runs, and gets one after the other."""
        self.clock(200)
        self.put("y.zip", self.files)
        got = []
        for _ in range(8):
            self.run_()
            got.append((len(self.inside()), len(self.inside("y.zip"))))
        self.assertEqual(got[:6], [(3, 0), (3, 3), (6, 3), (6, 6), (9, 6), (9, 9)])
        self.assertEqual((got[7], self.whole(), self.whole("y.zip")), ((10, 10), True, True))

    def test_slow_lists_of_archives_inside(self):
        """Fifteen minutes for the lists alone, in every run. What each run reads stays, and once nothing more comes of
        it, it's done."""
        self.slow_lists(110)
        self.put("x.zip", [("in%d.zip" % i, zipped([("%s.txt" % BEDS[i], note(BEDS[i]))])) for i in range(8)])
        self.run_()
        self.assertEqual(len(self.inside()), 5)
        self.others()
        for run in range(5):
            self.run_()
            self.assertEqual((len(self.inside()), self.others_there()), (8, True), run)
            for i in range(8):
                self.assertIn("in%d.zip/%s.txt" % (i, BEDS[i]), self.text("x.zip"))
        self.assertTrue(self.whole())
        self.assertNotIn("members_left", self.extra("file:x.zip"))
        self.spy.opened = 0
        self.run_()
        self.assertEqual(self.spy.opened, 0)

    def test_slow_lists_and_files(self):
        """Each run ends within one of the archives inside, and the later ones come to the rest of it."""
        self.slow_lists(110)
        self.spy.before = lambda name: self.at.__setitem__(0, self.at[0] + 60 * name.endswith(".txt"))
        self.put("x.zip", [("in%02d.zip" % i, zipped([("%d%s.txt" % (i, n), note("%s%d" % (n, i))) for n in "ab"]))
                           for i in range(12)])
        had = 0
        for _run in range(16):
            self.run_()
            self.assertGreaterEqual(len(self.inside()), had)
            had = len(self.inside())
            if self.whole():
                break
        self.assertEqual((had, self.whole()), (24, True))
        self.assertNotIn("members_left", self.extra("file:x.zip"))

    def test_slow_lists_with_nothing_in_them(self):
        """Runs that begin with it and to which it gives nothing count as tries."""
        self.slow_lists(110)
        self.put("x.zip", [("in%02d.zip" % i, zipped([("a.jpg", b"x")])) for i in range(30)] + [("a.txt", note("leek"))])
        for run in range(4):
            self.run_()
            if run == 0:
                self.others()
        self.assertEqual((set(self.inside()), self.whole(), self.others_there()), ({"a.txt"}, True, True))
        self.assertGreaterEqual(self.extra("file:x.zip")["members_left"], 24)
        self.run_()
        self.assertEqual(self.spy.opened, 0)

    def test_a_short_run_is_no_try(self):
        """The step had to end before a word was read, five times over."""
        def stop(_name):
            raise RUN.Stopped("this step has to end")
        self.spy.before = stop
        for _ in range(5):
            self.run_()
            self.assertEqual((self.inside(), self.whole()), ({}, False))
        self.spy.before = None
        self.run_()
        self.all_there()

    def test_one_file_that_never_answers(self):
        """The others are there at once; it is tried in three runs, then its name is all there is of it, and every other
        file is read ahead of it."""
        def slow(name):
            if name == "leek.txt":
                raise RUN._about_file("the reader took too long")
        self.spy.before = slow
        for run in range(2):
            self.run_()
            self.assertEqual((len(self.inside()), self.whole(), self.spy.taken.index("leek.txt")), (9, False, 0), run)
            self.assertEqual(len(self.spy.taken), 1 if run else 10)
        self.run_()
        self.assertEqual((len(self.inside()), self.whole()), (10, True))
        self.assertEqual(self.inside()["leek.txt"].strip(), "File: x.zip/leek.txt")
        self.run_()
        self.assertEqual(self.spy.opened, 0)
        self.put("x.zip", self.files + [("new.txt", note("salsify"))])       # another archive: it's tried again
        self.spy.before = None
        self.run_()
        self.assertIn("leek goes", self.inside()["leek.txt"])

    def test_a_file_that_cant_be_read(self):
        def broken(name):
            if name == "chard.txt":
                raise RUN.NotRead("damaged")
        self.spy.before = broken
        got = self.run_()
        self.assertEqual((got["errors"], self.whole(), len(self.inside())), (1, True, 10))
        self.assertEqual(self.inside()["chard.txt"].strip(), "File: x.zip/chard.txt")
        self.nowhere_in_the_log("chard")
        self.put("y.zip", [("a.txt", note("sorrel")), ("in.zip", zipped([("b.txt", note("leek")), ("chard.txt", note("chard"))]))])
        self.run_()
        said = []
        for name in os.listdir(str(C.P.logs)):
            with open(os.path.join(str(C.P.logs), name), encoding="utf-8") as f:
                said += [e["file"] for e in map(C.json.loads, f) if e["kind"] == "read-error"]
        self.assertEqual(said, [str(BEDS.index("chard") + 1), "2/2"], "its number in the archive")

    def test_converters_that_fail_name_no_file(self):
        self.put("x.zip", [("chard-%s" % n, b"PK\x03\x04 no such file") for n in ("a.docx", "b.xlsx", "c.pdf", "d.doc", "e.odt")])
        self.run_()
        self.assertTrue(self.whole())
        self.assertGreater(len(self.t.q("SELECT 1 FROM members")), 3)
        self.nowhere_in_the_log("chard")

    def nowhere_in_the_log(self, word):
        for d, _s, names in os.walk(str(C.P.logs)):
            for n in names:
                with open(os.path.join(d, n), encoding="utf-8") as f:
                    self.assertNotIn(word, f.read())

    def test_a_reader_that_fails_over_the_archive(self):
        """In three runs in which nothing came of it: what is there counts, the rest is counted."""
        def fails(name):
            if name == "fennel.txt":
                raise RUN.about_reader("the archive's reader ends again and again")
        self.spy.before = fails
        self.run_()
        self.assertEqual((len(self.inside()), self.whole()), (2, False))
        self.run_()
        self.run_()
        self.assertFalse(self.whole())
        self.run_()
        self.assertEqual((set(self.inside()), self.whole()), ({"leek.txt", "chard.txt"}, True))
        self.assertEqual(self.extra("file:x.zip")["members_left"], 8)
        self.run_()
        self.assertEqual(self.spy.opened, 0)

    def test_a_list_that_takes_too_long(self):
        def never(_kind, _copy, _name):
            raise RUN._about_file("the reader took over 120 s")
        with mock.patch.object(RUN, "members", never):
            for run in range(3):
                self.run_()
                self.assertEqual((self.inside(), self.whole()), ({}, run == 2))
                self.assertEqual(self.text("x.zip").strip(), "File: x.zip")
        self.run_()
        self.assertEqual(self.spy.opened, 0)

    def test_a_list_that_takes_too_long_of_a_changed_archive(self):
        self.run_()
        self.put("x.zip", self.files[1:])
        with mock.patch.object(RUN, "members", side_effect=lambda *_a: (_ for _ in ()).throw(RUN._about_file("too long"))):
            self.run_()
            self.run_()
            self.assertEqual(len(self.inside()), 10)
            self.run_()
        self.assertEqual((self.inside(), self.whole()), ({}, True))

    def test_a_scan_that_fails_over_one_file(self):
        """The secret scan can't finish a file: the archive waits for it in three runs, then the file has its name."""
        real = X.redact_docs

        def scan(docs, staging, *a, **kw):
            if any("celery goes" in c.text for d in docs for c in d.chunks):
                raise X.SecretScanError("no")
            return real(docs, staging, *a, **kw)
        with mock.patch.object(X, "redact_docs", scan):
            for run in range(4):
                FM.fresh()
                self.t.collect(["file"])
                self.assertEqual(len(self.inside()), 10, run)
                if self.whole():
                    break
            self.assertTrue(self.whole())
            self.assertGreaterEqual(run, 2)
            self.assertEqual(self.inside()["celery.txt"].strip(), "File: x.zip/celery.txt")
            self.run_()
            self.assertEqual(self.spy.opened, 0)

    def test_a_scan_that_fails_over_the_archives_own_entry(self):
        """Over the names in it: after three runs it has its own name alone, and isn't listed again."""
        real = X.redact_docs

        def scan(docs, staging, *a, **kw):
            if any(d.doc_id == "file:x.zip" and "leek.txt" in c.text for d in docs for c in d.chunks):
                raise X.SecretScanError("no")
            return real(docs, staging, *a, **kw)
        opened = []
        with mock.patch.object(X, "redact_docs", scan):
            for _ in range(7):
                FM.fresh()
                self.spy.opened = 0
                self.t.collect(["file"])
                self.assertEqual(len(self.inside()), 10)
                opened.append(self.spy.opened > 0)
        self.assertEqual((opened[0], opened[-3:], self.whole()), (True, [False] * 3, True))
        self.assertEqual(self.text("x.zip").strip(), "File: x.zip")
        self.put("x.zip", [("fennel.txt", note("fennel"))])
        self.run_()
        self.assertEqual((set(self.inside()), self.whole()), ({"fennel.txt"}, True))
        self.assertIn("fennel.txt", self.text("x.zip"))

    def test_the_copy_is_changed_while_it_is_read(self):
        def change(name):
            if name == "fennel.txt":
                os.utime(self.spy.copy, (1, 1))
        self.spy.before = change
        self.run_()
        self.assertEqual((set(self.inside()), self.whole()), ({"leek.txt", "chard.txt"}, False))
        self.spy.before = None
        self.run_()
        self.all_there()

    def test_asked_in_rising_order_only(self):
        """A file that gave no answer before comes last, from a reader started anew."""
        asked, real = [], RUN.Archive.take

        def take(a, no, ext=""):
            asked.append((a, no))
            return real(a, no, ext)

        def slow(name):
            if name == "leek.txt":
                raise RUN._about_file("too long")
            if name == "celery.txt":
                raise RUN.Stopped("this step has to end")
        self.spy.before = slow
        self.run_()
        self.spy.before = None
        with mock.patch.object(RUN.Archive, "take", take):
            self.run_()
        self.assertEqual(self.spy.taken, [b + ".txt" for b in BEDS[4:] + BEDS[:1]])
        self.assertEqual([no for _a, no in asked], [4, 5, 6, 7, 8, 9, 0])
        self.assertEqual(len({id(a) for a, _no in asked}), 2)
        self.assertIsNot(asked[-1][0], asked[-2][0])
        self.all_there()

    def test_forgotten_while_it_was_away(self):
        """Neither it nor its files come back, and the reader stops at once."""
        db = C.open_index()
        cols = [c[1] for c in db.execute("PRAGMA table_info(forgotten)")]
        db.execute("INSERT INTO forgotten(%s) VALUES (%s)" % (",".join(cols), ",".join("?" * len(cols))),
                   ["file:x.zip" if c == "doc_id" else "x.zip" for c in cols])
        db.commit()
        db.close()
        self.run_()
        self.assertEqual((self.inside(), self.spy.taken), ({}, []))
        self.assertNotIn("file:x.zip", self.t.docs())


class Lacking(Case):
    """What this Mac has no room, no process or no open file left for: nothing is taken for read, and nothing goes."""

    def setUp(self):
        super().setUp()
        self.live, self.most, real = 0, 0, RUN.members

        def members(kind, copy, name):
            a, done = real(kind, copy, name), []
            close = a.close

            def closing():
                if not done:
                    done.append(1)
                    self.live -= 1
                close()
            type(a).close = lambda _s: closing()         # Faulty makes a class for each
            self.live += 1
            self.most = max(self.most, self.live)
            return a
        RP.patch(self, RUN, "members", members)

    def inner(self, n, word=""):
        return [("in%03d.zip" % i, zipped([("a.txt", note("%s-%d" % (word or "leek", i)))])) for i in range(n)]

    def test_archives_inside_are_closed_one_by_one(self):
        seen = []
        self.spy.before = lambda _n: seen.append(sum(len(names) for _d, _s, names in os.walk(str(C.P.staging))))
        self.put("x.zip", self.inner(6) + [("deep.zip", zipped([("a/in.zip", zipped([("b.txt", note("chard"))]))]))])
        self.run_()
        self.assertEqual(len(self.inside()), 6)
        self.assertEqual((self.most, self.live), (2, 0))
        self.assertLessEqual(max(seen), 2, "the archive's copy, and that of the one in it")

    def test_many_archives_inside_and_few_open_files(self):
        import resource
        soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
        self.put("x.zip", self.inner(150))
        resource.setrlimit(resource.RLIMIT_NOFILE, (256, hard))
        try:
            self.run_()
        finally:
            resource.setrlimit(resource.RLIMIT_NOFILE, (soft, hard))
        self.assertEqual((len(self.inside()), self.whole(), self.most), (150, True, 2))

    def lacks(self, what, name, fails, files=None, inside=5):
        """A run reads the archive, its content changes, and four runs lack something. Then one doesn't."""
        with self.subTest(name):
            self.put("x.zip", files("leek") if files else self.inner(inside, "leek"))
            self.run_()
            was = self.inside()
            self.assertEqual((len(was), self.whole()), (inside, True))
            self.put("x.zip", files("chard") if files else self.inner(inside, "chard"))
            for run in range(4):
                with mock.patch.object(what, name, fails(getattr(what, name))):
                    self.run_()
                self.assertEqual(set(self.inside()), set(was), run)
                self.assertFalse(self.whole(), run)
            self.run_()
            self.assertEqual((len(self.inside()), self.whole()), (inside, True))
            self.assertTrue(all("chard" in t for t in self.inside().values()))

    def test_no_process(self):
        def fails(real):
            n = [0]

            def start(*a, **kw):
                n[0] += "start_new_session" in kw        # the secret scan's own ends the run: nothing is stored
                if n[0] > 2 and "start_new_session" in kw:                 # behind the known file's and the archive's
                    raise BlockingIOError(errno.EAGAIN, "no process")
                return real(*a, **kw)
            return start
        self.lacks(RUN.subprocess, "Popen", fails)

    def test_no_room_for_a_copy(self):
        def fails(real):
            def make(*a, **kw):
                if kw.get("suffix") in (".txt", ".zip") and self.live:
                    raise OSError(errno.ENOSPC, "no room")
                return real(*a, **kw)
            return make
        self.lacks(RUN.tempfile, "mkstemp", fails)
        self.lacks(RUN.tempfile, "mkstemp", fails, lambda w: [("%d.txt" % i, note(w)) for i in range(3)], 3)

    def test_no_open_file_for_what_is_handed_over(self):
        def fails(real):
            def open_(path, *a, **kw):
                if path == RUN.HANDOVER:
                    raise OSError(errno.EMFILE, "too many open files")
                return real(path, *a, **kw)
            return open_
        self.lacks(RUN.os, "open", fails)

    def test_no_room_for_a_converter(self):
        def fails(_real):
            def text(_copy):
                raise OSError(errno.ENOSPC, "no room")
            return text
        self.lacks(F, "office_text", fails, lambda w: [("%d.docx" % i, RP.small_docx("The %s." % w)) for i in range(2)], 2)

    def test_the_readers_child_has_no_disk(self):
        def ask(_a, _no):
            os.unlink(_a.copy)                           # this process can't read it either
            raise RUN._Died(child.NO_FILE)
        self.lacks(RUN.Archive, "_ask", lambda _real: ask)

    def test_a_child_that_blames_the_disk(self):
        """What a reader's child says of the disk or of its own program may be the file's doing. This process finds both
        well, so it's a try, and the file's old text goes after some."""
        real_ask, real_answer, real_record = RUN.Archive._ask, RUN.Archive._answer, RUN._record
        evil, there = "evil.txt", {"gone.txt": note("sorrel"), "k.txt": note("leek")}
        code = [0]

        def ask(a, no):
            if a.list.members[no].name == evil:
                raise RUN._Died(code[0])
            return real_ask(a, no)

        def answer(a, check):
            if check is child.read_members and a._name == evil:
                raise RUN._Died(code[0])
            return real_answer(a, check)

        def record(module, copy, name, *more):
            if name == evil:
                raise RUN._Died(code[0])
            return real_record(module, copy, name, *more)
        cases = (("a member", "evil.txt", [("evil.txt", note("a")), ("later.txt", note("fennel"))],
                  {"evil.txt", "k.txt", "later.txt"}),
                 ("an archive in it", "evil.zip", [("evil.zip", zipped([("q.txt", note("q"))])),
                                                   ("later.zip", zipped([("b.txt", note("fennel"))]))],
                  {"k.txt", "later.zip//b.txt"}),
                 ("a member's reader", "evil.xlsx", [("evil.xlsx", sheet([["fennel", "North"]], self.t.dir)),
                                                     ("later.txt", note("fennel"))],
                  {"evil.xlsx", "k.txt", "later.txt"}))
        with mock.patch.object(RUN.Archive, "_ask", ask), mock.patch.object(RUN.Archive, "_answer", answer), \
                mock.patch.object(RUN, "_record", record):
            for code[0] in (child.NO_READER, child.NO_FILE):
                for what, evil, files, want in cases:
                    with self.subTest(what, code=code[0]):
                        self.put("x.zip", list(there.items()))
                        self.run_()
                        self.assertEqual(set(self.inside()), set(there))
                        self.put("x.zip", [("k.txt", there["k.txt"])] + files)
                        self.run_()
                        self.assertIn(max(want - {evil}, key=len), self.inside(), "what is behind it is read at once")
                        for _ in range(F._Waits.TRIES):
                            self.run_()
                        self.assertEqual((set(self.inside()), self.whole()), (want, True))
                evil = "evil.zip"
                with self.subTest("a file on the disk", code=code[0]):
                    self.put(evil, zipped([("gone.txt", note("sorrel"))]))
                    evil = "none"
                    self.run_()
                    self.assertEqual(set(self.inside("evil.zip")), {"gone.txt"})
                    evil = "evil.zip"
                    self.put(evil, zipped([("gone.txt", note("sorrel")), ("b.txt", note("fennel"))]))
                    for _ in range(F._Waits.TRIES + 1):
                        self.run_()
                    self.assertEqual(self.inside("evil.zip"), {})
                    os.unlink(self.path(evil))

    def test_the_copy_is_another_one_in_every_run(self):
        def same(_o):
            raise RUN.NotLooked("it changed")
        self.lacks(IN._Open, "_same", lambda _real: same)

    def test_what_is_lacking_comes_behind_the_others(self):
        self.put("x.zip", self.inner(3))
        with mock.patch.object(RUN.Archive, "_ask", side_effect=RUN.NotLooked("none")):
            got = self.run_()
        self.assertEqual((self.whole(), got.get("left")), (False, 1))
        self.put("new.zip", [("b.txt", note("salsify"))])
        order, real = [], IN.Archive.items

        def items(a, *args):
            order.append(a.own.name)
            return real(a, *args)
        with mock.patch.object(IN.Archive, "items", items):
            self.run_()
        self.assertEqual(order, ["new.zip", "x.zip"])
        self.assertTrue(self.whole())


class Changed(Case):
    def test_files_that_went_and_came(self):
        self.put("x.zip", [("a.txt", note("leek")), ("b.txt", note("chard")), ("c.txt", note("fennel"))])
        self.run_()
        rowid = self.t.q("SELECT min(chunk_id) FROM chunks WHERE doc_id='file:x.zip//a.txt'")
        self.put("x.zip", [("a.txt", note("leek")), ("b.txt", note("salsify")), ("d.txt", note("larkspur"))])
        got = self.run_()
        self.assertEqual({k: v.split("The ")[1].split()[0] for k, v in self.inside().items()},
                         {"a.txt": "leek", "b.txt": "salsify", "d.txt": "larkspur"})
        self.assertEqual((got["docs_deleted"], self.whole()), (1, True))
        self.assertEqual(self.t.q("SELECT min(chunk_id) FROM chunks WHERE doc_id='file:x.zip//a.txt'"), rowid)
        self.assertEqual(len({k for k, in self.t.q("SELECT source_key FROM documents WHERE doc_id LIKE '%//%'")}), 1)
        self.nowhere("chard", "fennel")
        self.run_()
        self.assertEqual(self.spy.opened, 0)

    def test_many_that_went_are_no_large_delete(self):
        self.put("x.zip", [("%02d.txt" % i, note("bed %d" % i)) for i in range(60)])
        self.run_()
        self.put("x.zip", [("00.txt", note("bed 0"))])
        got = self.run_()
        self.assertEqual((got["docs_deleted"], set(self.inside()), self.t.alerts), (59, {"00.txt"}, []))

    def test_stopped_in_a_changed_archive(self):
        """What it held stays until the new content is read whole; going back to the old one, all of it is read again."""
        old = [("a.txt", note("leek")), ("b.txt", note("chard"))]
        self.put("x.zip", old)
        os.utime(self.path("x.zip"), (5, 5))
        self.run_()
        self.put("x.zip", [("a.txt", note("salsify")), ("c.txt", note("larkspur"))])

        def stop(name):
            if name == "c.txt":
                raise RUN.Stopped("this step has to end")
        self.spy.before = stop
        self.run_()
        self.assertEqual((set(self.inside()), self.whole()), ({"a.txt", "b.txt"}, False))
        self.assertIn("salsify", self.inside()["a.txt"])
        self.spy.before = None
        self.put("x.zip", old)
        os.utime(self.path("x.zip"), (5, 5))
        self.run_()
        self.assertEqual({k: v.split("The ")[1].split()[0] for k, v in self.inside().items()}, {"a.txt": "leek", "b.txt": "chard"})
        self.assertTrue(self.whole())

    def test_killed_in_a_changed_archive_and_the_old_one_is_back(self):
        """With its old time or a new one: the new content's files that got in are gone again."""
        old = [("%s.txt" % b, note(b)) for b in BEDS[:4]]

        class Killed(BaseException):
            pass
        for name, then in (("x.zip", 5), ("y.zip", 9)):
            with self.subTest(name):
                self.put(name, old)
                os.utime(self.path(name), (5, 5))
                self.run_()
                self.put(name, [("%s.txt" % b, note("salsify")) for b in BEDS])
                real, n = L._store, []

                def store(*a, **kw):
                    n.append(1)
                    if len(n) == 3:
                        raise Killed()
                    return real(*a, **kw)
                with mock.patch.object(L, "BATCH_DOCS", 2), mock.patch.object(L, "_store", store), self.assertRaises(Killed):
                    self.run_()
                self.assertIn("salsify", "".join(self.inside(name).values()))
                self.put(name, old)
                os.utime(self.path(name), (then, then))
                self.run_()
                self.assertEqual({k: v.split("The ")[1].split()[0] for k, v in self.inside(name).items()},
                                 {"%s.txt" % b: b for b in BEDS[:4]})
                self.assertTrue(self.whole(name))

    def replaced(self, data):
        self.put("x.zip", [("a.txt", note("quincewort"))])
        self.run_()
        self.put("x.zip", data)
        self.run_()
        self.assertEqual((self.inside(), self.whole(), self.text("x.zip")), ({}, True, "File: x.zip"))
        self.nowhere("quincewort")
        self.run_()
        self.assertEqual(self.spy.opened, 0)

    def test_damaged_since(self):
        self.replaced(b"PK\x03\x04 nothing")

    def test_locked_since(self):
        data = bytearray(zipped([("a.txt", note("quincewort"))]))
        data[data.index(b"PK\x03\x04") + 6] |= 1         # the bits that say it's encrypted
        data[data.index(b"PK\x01\x02") + 8] |= 1
        self.replaced(bytes(data))

    def test_gone_or_shut_since(self):
        for n in ("x.zip", "y.zip"):
            self.put(n, [("a.txt", note("quincewort"))])
        self.run_()
        os.unlink(self.path("x.zip"))
        shutil.move(self.path("y.zip"), self.path("Passwords.zip"))
        self.run_()
        self.nowhere("quincewort")
        self.assertEqual(self.t.q("SELECT count(*) FROM members"), [(0,)])

    def test_shut_by_a_name_that_was_let_through(self):
        self.put("Logins.zip", [("a.txt", note("quincewort"))])
        with mock.patch.object(F, "_shut_by_name", lambda *_a: False):
            self.run_()
        self.assertEqual(set(self.inside("Logins.zip")), {"a.txt"})
        self.run_()
        self.assertEqual((self.inside("Logins.zip"), self.text("Logins.zip")), ({}, "File: Logins.zip"))
        self.nowhere("quincewort")

    def test_everything_anew(self):
        self.put("x.zip", [("a.txt", note("leek")), ("b.txt", note("chard"))])
        self.run_()
        self.run_(full=True)
        self.assertEqual((self.spy.taken, set(self.inside()), self.whole()), (["a.txt", "b.txt"], {"a.txt", "b.txt"}, True))


class Limits(Case):
    def test_the_number_of_files(self):
        self.put("x.zip", [("%d.txt" % i, note("bed %d" % i)) for i in range(4)] + [("in.zip", zipped([("a.txt", note("leek"))]))]
                 + [("z%d.txt" % i, note("row %d" % i)) for i in range(4)])
        with mock.patch.object(IN.A, "MAX_READ", 7):
            self.run_()
        self.assertEqual(set(self.inside()), {"0.txt", "1.txt", "2.txt", "3.txt", "z0.txt", "z1.txt"})
        self.assertEqual((self.extra("file:x.zip")["members_left"], self.whole()), (3, True))

    def test_the_number_of_files_over_two_runs(self):
        self.put("x.zip", [("%s.txt" % b, note(b)) for b in BEDS[:6]])

        def stop(name):
            if name == "fennel.txt":
                raise RUN.Stopped("this step has to end")
        self.spy.before = stop
        with mock.patch.object(IN.A, "MAX_READ", 4):
            self.run_()
            self.assertEqual((len(self.inside()), self.whole()), (2, False))
            self.spy.before = None
            self.run_()
        self.assertEqual(set(self.inside()), {b + ".txt" for b in BEDS[:4]})
        self.assertEqual((self.extra("file:x.zip")["members_left"], self.whole()), (2, True))

    def test_rows_over_all_files(self):
        """Every row is there, but only so many of an archive have a piece of their own, in whichever run they're read."""
        one = [sheet([["%s%d" % (b, i), "North"] for i in range(20)], self.t.dir) for b in BEDS[:4]]
        self.put("x.zip", [("%d.xlsx" % i, d) for i, d in enumerate(one)])

        def stop(name):
            if name == "2.xlsx":
                raise RUN.Stopped("this step has to end")
        with mock.patch.object(IN, "MAX_ROWS", 50):
            self.spy.before = stop
            self.run_()
            self.spy.before = None
            self.run_()
            rows = self.t.q("SELECT name, rows, cut FROM members ORDER BY name")
            self.assertEqual(rows, [("0.xlsx", 20, 0), ("1.xlsx", 20, 0), ("2.xlsx", 10, 1), ("3.xlsx", 0, 1)])
            self.assertIn("parsnip19", self.inside()["3.xlsx"])
            self.put("x.zip", [("%d.xlsx" % i, d) for i, d in enumerate(one) if i])            # room for more now
            self.run_()
            rows = self.t.q("SELECT name, rows, cut FROM members ORDER BY name")
        self.assertEqual(rows, [("1.xlsx", 20, 0), ("2.xlsx", 20, 0), ("3.xlsx", 10, 1)])

    def test_text_and_bytes(self):
        big = b"The leek bed. " * 300
        files = [("a.txt", big), ("b.txt", big), ("c.txt", big)]
        self.put("x.zip", files)
        with mock.patch.object(IN, "MAX_TEXT", 6000):
            self.run_()
        self.assertEqual(set(self.inside()), {"a.txt", "b.txt"})
        self.put("y.zip", files)
        with mock.patch.object(IN.A, "MAX_UNPACKED", 2 * len(big)):
            self.run_()
        self.assertEqual(set(self.inside("y.zip")), {"a.txt", "b.txt"})
        self.put("z.zip", [("a.txt", note("leek")), ("in.tar.gz", TO.gzip.compress(made(files))), ("d.txt", note("chard"))])
        with mock.patch.object(IN.A, "MAX_UNPACKED", 3 * len(big)):
            self.run_()
        self.assertEqual(set(self.inside("z.zip")), {"a.txt", "d.txt"})
        self.assertTrue(all(self.whole(n) for n in ("x.zip", "y.zip", "z.zip")))

    def test_a_list_that_was_cut(self):
        self.put("x.zip", [("a.txt", note("leek"))])
        self.spy.listed = lambda l: child.Members(l.members, 5, l.flags)
        self.run_()
        self.assertTrue(self.extra("file:x.zip")["truncated"])


if __name__ == "__main__":
    unittest.main()
