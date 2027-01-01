"""test_s_office_files.py: presentations, spreadsheets, CSV files and Apple's own from a folder to a search result.

    scripts/run-tests.sh test_s_office_files

Nothing stands in for the readers here: a collect starts each one's own process, on files made below (_decks.py,
_sheet_files.py, _old_office.py and _iwork_files.py), and gitleaks really runs. Only the wall is left out, since the suite runs in one (_reader_process.py).

- Found: by a word, with the slide, sheet and row a person sees in the program that shows the file.
- Passwords: a sheet, a table and a file of them, and a key in a cell or a name: none of it in the state folder.
- Again: damaged, changed and deleted files, and the same text whichever way it is made.
- Shown: hayfind search and show, their JSON, and the two tools of the MCP server.

Every file is invented; no key stands here in full. stdlib only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import collections
import contextlib
import gzip
import io
import json
import os
import shutil
import sys
import unittest
import zipfile
from unittest import mock

import test_s_collect as SC                                                      # noqa: E402
from test_s_collect import C, files_reader as F                                  # noqa: E402
import _reader_process as RP                                                     # noqa: E402
from _old_office import ppt, xls                                                 # noqa: E402
from _decks import Slide, odp, pptx                                              # noqa: E402
import _iwork_files as I                                                         # noqa: E402
from _sheet_files import Sheet, ods, ods_row, xlsx                          # noqa: E402
import test_s_places as SP                                                       # noqa: E402
from test_s_places import found, show, stored, token                             # noqa: E402
from hayfind import client, cmd_mcp, cmd_search, exact, mentions, places         # noqa: E402
from hayfind.readers import formats as FM, runner as RUN                         # noqa: E402

P = places.Place
PLANTS = ("leek", "chard", "fennel", "parsnip", "celery", "radish", "turnip", "borage", "lovage", "sorrel", "quincewort")
BEDS = [["Plant", "Bed", "Note"]] + [[p, "Bed %s" % "ABC"[i % 3], "sown in week %d" % (i + 9)] for i, p in enumerate(PLANTS)]
TALK = [Slide("Costs", ["Compost and seeds"]), Slide("Dates", ["The marrowfat goes out in April"], notes=["Ask about the billhook"]),
        Slide("Kept back", ["A larkspur for later"], hidden=True), Slide("Beds", table=[["Bed", "Plant"], ["North", "salsify"]])]


def apple(path, sheets=(), slides=(), text="", form="file", change=None):
    """A document of Numbers (a table for each sheet), Keynote (the slides' own tables too) or Pages (the first sheet as a
    table behind the text), as its ending says."""
    d = I.Doc()
    if path.endswith(".numbers"):
        return d.numbers(path, [I.Sheet(s.name, [d.table("Table 1", s.rows)]) for s in sheets], form=form, change=change)
    if path.endswith(".key"):
        return d.keynote(path, [I.Slide(s.title, s.body, [d.table("Table 1", s.table)] if s.table else (), s.notes or (), s.hidden)
                                for s in slides], form=form, change=change)
    tables = [d.table("Table 1", s.rows, pages=True) for s in sheets[:1]]
    return d.pages(path, d.text(text + "\n\ufffc" * len(tables), attached=[(len(text) + 1, t) for t in tables]), form=form, change=change)


_OPENED = []
sys.addaudithook(lambda event, args: _OPENED.append(args[0]) if event == "open" and _OPENED else None)


@contextlib.contextmanager
def opened():
    """The name of every file this process opens; a reader's process gets a copy with another name."""
    _OPENED.append("-")
    try:
        yield _OPENED
    finally:
        _OPENED.clear()


def plus(*names):
    """BEDS and a word of this file's own in its last row."""
    return BEDS[:-1] + [[BEDS[-1][0]] + list(names)]


class Case(unittest.TestCase):
    maxDiff = 3000

    def setUp(self):
        RP.open_wall(self)
        tree = SC.Tree()
        self.t = tree.__enter__()
        self.addCleanup(tree.__exit__, None, None, None)
        self.t.write("note.md", "# Garden\n\nThe heron stands at the pond every morning, all of March.\n")

    def path(self, rel):
        p = self.t.files_root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        return str(p)

    def run_(self):
        """One collect, and the files whose readers it started."""
        FM.fresh()
        asked, real = [], RUN.read
        with mock.patch.object(RUN, "read", lambda kind, copy, name: asked.append(name) or real(kind, copy, name)):
            got = self.t.collect(["file"])
        self.assertTrue(got["ok"], got)
        return got, asked

    def text(self, rel):
        return "\n".join(self.t.texts("file:" + rel))

    def nowhere(self, *words):
        """Neither in a file of the state folder nor behind any word of the index."""
        for w in words:
            self.assertEqual(SP.Secrets.holding(self, self.t, w), [], w[:4])
            self.assertEqual(found(self.t, w), {}, w[:4])


class Found(Case):
    def test_a_slide(self):
        """In the order it is shown in, whatever the file calls its parts."""
        pptx(self.path("talk.pptx"), TALK, order=[2, 1, 3, 4])
        odp(self.path("talk.odp"), TALK)
        for name in ("talk.ppt", "talk.pps"):            # one slide's texts in the slide, the other's in the document's list
            ppt(self.path(name), TALK, order=[2, 1, 3, 4], outline=name.endswith("pps"), before=[Slide("Kohlrabi", ["marrowfat goes"])])
        self.run_()
        for words, first, second in (
                ("marrowfat goes", "slide 1 “Dates”", "slide 2 “Dates”"), ("about the billhook", "slide 1 “Dates”", "slide 2 “Dates”"),
                ("compost", "slide 2 “Costs”", "slide 1 “Costs”"), ("larkspur", "hidden slide 3 “Kept back”", "hidden slide 3 “Kept back”"),
                ("salsify", "slide 4 “Beds”", "slide 4 “Beds”")):
            self.assertEqual(found(self.t, words), {"file:talk.pptx": first, "file:talk.odp": second,
                                                    "file:talk.ppt": first, "file:talk.pps": first}, words)
        self.assertEqual(found(self.t, "kohlrabi"), {})  # a slide from before the last save

    def test_apples_own(self):
        """As one file, and as a folder with the same parts in it."""
        sheets, forms = [Sheet("Cover", [["Nothing here"]]), Sheet("Beds", BEDS)], ("file", "folder", "zip in folder")
        for i, form in enumerate(forms):                 # a search shows one of two that say the same
            for e in ("numbers", "key", "pages"):
                apple(self.path("%d.%s" % (i, e)), sheets[::-1 if e == "pages" else 1], TALK + [Slide("Slide of %d" % i)],
                      "The heather number %d\nA letter" % i, form)
        self.run_()

        def all_(place, *ends):
            return {"file:%d.%s" % (i, e): place for i in range(3) for e in ends}
        for words, want in (
                ("quincewort", dict(all_("row 12 of sheet “Beds – Table 1”", "numbers"), **all_(None, "pages"))),
                ("nothing here", all_("row 1 of sheet “Cover – Table 1”", "numbers")),
                ("marrowfat", all_("slide 2 “Dates”", "key")), ("about the billhook", all_("slide 2 “Dates”", "key")),
                ("larkspur", all_("hidden slide 3 “Kept back”", "key")), ("salsify", all_("slide 4 “Beds”", "key")),
                ("heather", all_(None, "pages"))):
            self.assertEqual(found(self.t, words), want, words)
        self.assertEqual(self.text("0.pages").split("\n")[:4], ["File: 0.pages", "The heather number 0", "A letter", "Plant | Bed | Note"])
        self.assertIn("Beds – Table 1\nPlant: quincewort | Bed: Bed B | Note: sown in week 19", self.text("1.numbers"))
        self.assertEqual({self.t.doc("file:0." + e)["extra"]["kind"] for e in ("numbers", "key", "pages")},
                         {"table", "other"})

    def test_apples_own_with_a_password(self):
        """Known by its name, and no error."""
        for e in ("numbers", "key", "pages"):
            apple(self.path("quincewort." + e), [Sheet("Beds", BEDS)], TALK, "marrowfat", change={".iwpv2": bytes(99)})
        got, asked = self.run_()
        self.assertEqual((got.get("errors", 0), len(asked)), (0, 3))
        for e in ("numbers", "key", "pages"):
            self.assertEqual(self.text("quincewort." + e), "File: quincewort." + e)
        self.nowhere("marrowfat")

    def test_apples_own_as_a_folder_that_gets_a_password(self):
        forms = {"%d.%s" % (i, e): form for i, form in enumerate(("folder", "zip in folder")) for e in ("numbers", "key", "pages")}
        names = sorted(forms)

        def write(change):
            for n in names:
                shutil.rmtree(self.path(n), ignore_errors=True)
                apple(self.path(n), [Sheet("Beds", BEDS)], TALK, "marrowfat", forms[n], change)
        write({})
        self.run_()
        for n in names:
            self.assertRegex(self.text(n), "marrowfat|quincewort")
        write({".iwpv2": bytes(99), ".iwph": b"a hint"})
        got, asked = self.run_()
        self.assertEqual((got.get("errors", 0), sorted(asked)), (0, names))
        for n in names:
            self.assertEqual(self.text(n), "File: " + n)
        self.assertEqual([found(self.t, w) for w in ("quincewort", "marrowfat")], [{}, {}])
        got, asked = self.run_()
        self.assertEqual((got.get("errors", 0), got.get("docs_changed", 0), asked), (0, 0, []))

    def test_the_files_in_an_archive_arent_read(self):
        with zipfile.ZipFile(self.path("beds.zip"), "w") as z:
            z.writestr("letter.txt", "The quincewort goes behind the shed.")
        with gzip.open(self.path("letter.txt.gz"), "wb") as f:
            f.write(b"The quincewort goes behind the shed.")
        with mock.patch.object(RUN, "members", side_effect=AssertionError("an archive was opened")):
            _got, asked = self.run_()
        self.assertEqual(asked, [])
        self.nowhere("quincewort")

    def test_a_slide_without_a_title(self):
        pptx(self.path("talk.pptx"), [Slide("Costs", ["seeds"]), Slide(None, ["only a larkspur"])])
        self.run_()
        self.assertEqual(found(self.t, "larkspur"), {"file:talk.pptx": "slide 2"})

    def test_a_row(self):
        """A title above the table, and rows that are empty: each keeps the number the spreadsheet program shows."""
        rows = [["Beds of this year"], [], BEDS[0]] + BEDS[1:6] + [[]] * 4 + BEDS[6:]
        self.assertEqual(rows[17][0], "quincewort")                      # row 18
        numbered = [(i, r) for i, r in enumerate(rows, 1) if r]          # .xlsx leaves empty rows out
        for name in ("beds.xlsx", "beds.xlsm"):                          # not the same file twice: a search shows one
            xlsx(self.path(name), [Sheet("Cover", [["Nothing here"]]), Sheet("Beds", numbered)], title=name)
        ods(self.path("beds.ods"), [Sheet("Cover", [["Nothing here"]]), Sheet("Beds", rows[:8] + [ods_row([None], 4)] + rows[12:])])
        xls(self.path("beds.xls"), [Sheet("Cover", [["Nothing here"]]), Sheet("Beds", numbered)])
        self.run_()
        all_ = ["file:beds." + e for e in ("xlsx", "xlsm", "ods", "xls")]
        for words, place in (("quincewort", "row 18 of sheet “Beds”"), ("celery", "row 8 of sheet “Beds”"),
                             ("radish", "row 13 of sheet “Beds”"), ("beds of this year", "rows 1–3 of sheet “Beds”"),
                             ("nothing here", "row 1 of sheet “Cover”")):
            self.assertEqual(found(self.t, words), dict.fromkeys(all_, place), words)
        for d in all_:
            self.assertIn("Beds\nPlant: quincewort | Bed: Bed B | Note: sown in week 19", "\n".join(self.t.texts(d)))

    def test_a_sheet_and_a_slide_the_file_hides(self):
        """They are found like any other, and every answer says so: whoever opens the file doesn't see them."""
        for state in ("hidden", "veryHidden"):
            sheets = [Sheet("Shown", [["billhook"]]), Sheet("Old", [["quincewort %s" % state]], state)]
            xlsx(self.path(state + ".xlsx"), sheets)
            xls(self.path(state + ".xls"), sheets)
        ods(self.path("hidden.ods"), [Sheet("Shown", [["billhook"]]), Sheet("Old", [["quincewort hidden"]], "hidden")])
        slides = [Slide("Costs", ["compost"]), Slide("Backup", ["larkspur"], hidden=True)]
        pptx(self.path("talk.pptx"), slides)
        odp(self.path("talk.odp"), slides)
        ppt(self.path("talk.ppt"), slides)
        self.run_()
        old = "row 1 of hidden sheet “Old”"
        for state, ends in (("hidden", ("xlsx", "xls", "ods")), ("veryHidden", ("xlsx", "xls"))):
            self.assertEqual(found(self.t, "quincewort " + state), {"file:%s.%s" % (state, e): old for e in ends})
        talks = ["file:talk." + e for e in ("pptx", "odp", "ppt")]
        self.assertEqual(found(self.t, "larkspur"), dict.fromkeys(talks, "hidden slide 2 “Backup”"))
        self.assertEqual(found(self.t, "compost"), dict.fromkeys(talks, "slide 1 “Costs”"))
        for d in talks:
            self.assertEqual([c["place"]["hidden"] for c in show(d)["chunks"]], [False, True], d)
        # shown again: nothing in its text changes, and the answers do
        pptx(self.path("talk.pptx"), [Slide("Costs", ["compost"]), Slide("Backup", ["larkspur"])])
        self.run_()
        self.assertEqual(found(self.t, "larkspur")["file:talk.pptx"], "slide 2 “Backup”")

    def test_a_row_of_a_csv_file(self):
        """A row is a row of the table, as a spreadsheet program counts: a cell's line breaks begin none, an empty line is one."""
        def lines(sep):
            for i, r in enumerate(BEDS):
                yield sep.join(r[:2] + ['"%s\n\nand ""more"" %s"' % (r[2], sep) if i in (2, 5) else r[2]])
        for name, sep, end in (("beds.csv", ",", "\r\n"), ("list.csv", ";", "\n"), ("beds.tsv", "\t", "\n")):
            head = ["Beds of this year", "", ""]                         # the table's header is row 4
            self.t.write(name, end.join("\n".join(head + list(lines(sep))).split("\n")) + end)
        self.run_()
        all_ = ["file:beds.csv", "file:list.csv", "file:beds.tsv"]
        for words, place in (("leek", "row 5"), ("chard", "row 6"), ("celery", "row 9"), ("quincewort", "row 15"),
                             ("beds of this year", "rows 1–4")):
            self.assertEqual(found(self.t, words), dict.fromkeys(all_, place), words)
        self.assertEqual({self.t.doc(d)["extra"]["kind"] for d in all_}, {"table"})

    def test_more_rows_than_have_a_piece_of_their_own(self):
        """The first 2,000 rows under the header have one each. After them a piece holds many, and names the first and last."""
        rows = [["Plant", "Bed", "Weight"]] + [["plant%dx" % n, "Bed %d" % (n % 40), str(n * 3)] for n in range(2, 2161)]
        xlsx(self.path("harvest.xlsx"), [Sheet("Harvest", rows), Sheet("Shed", [["billhook", "wall"]])])
        self.run_()
        own = stored(self.t)["file:harvest.xlsx"]
        self.assertEqual(own[:3], [P("sheet", 1, 1, "Harvest"), P("sheet", 2, 2, "Harvest"), P("sheet", 3, 3, "Harvest")])
        self.assertEqual(own[2000], P("sheet", 2001, 2001, "Harvest"))
        blocks = own[2001:-1]
        self.assertGreater(len(blocks), 1)
        self.assertEqual((blocks[0].first, blocks[-1].last, own[-1]), (2002, 2160, P("sheet", 1, 1, "Shed")))
        for a, b in zip(blocks, blocks[1:]):
            self.assertEqual(a.last + 1, b.first)
        self.assertEqual(found(self.t, "plant2001x"), {"file:harvest.xlsx": "row 2,001 of sheet “Harvest”"})
        for n in (2002, 2100, 2160):
            b, = [p for p in blocks if p.first <= n <= p.last]
            self.assertEqual(found(self.t, "plant%dx" % n), {"file:harvest.xlsx": places.words(b)})

    def test_the_same_word_on_two_sheets_one_of_them_hidden(self):
        sheets = [Sheet("Shown", BEDS), Sheet("Put away", plus("Bed Z", "a larkspur beside it"), "hidden")]
        xlsx(self.path("beds.xlsx"), sheets)
        ods(self.path("beds.ods"), sheets)
        xls(self.path("beds.xls"), sheets)
        self.run_()
        all_ = ("file:beds.xlsx", "file:beds.ods", "file:beds.xls")
        for d in all_:
            self.assertEqual([p.name for p, x in zip(stored(self.t)[d], self.t.texts(d)) if "quincewort" in x],
                             ["Shown", "Put away"])
        self.assertEqual(found(self.t, "larkspur"), dict.fromkeys(all_, "row 12 of hidden sheet “Put away”"))


class Passwords(Case):
    HIDDEN = ("moonlit%dheron" % 4837, "tinfoil%dkettle" % 9152)
    LOGINS = [["Site", "User", "Password"]] + [["shop%d.example" % i, "ada", w] for i, w in enumerate(HIDDEN)]

    def test_a_sheet_of_them_beside_an_ordinary_one(self):
        sheets = [Sheet("Logins", self.LOGINS), Sheet("Beds", BEDS)]
        xlsx(self.path("home.xlsx"), sheets)
        ods(self.path("home.ods"), sheets)
        xls(self.path("home.xls"), sheets)
        self.t.write("export.xls", "<table>%s</table>" % "".join("<tr><td>%s</tr>" % "<td>".join(r) for r in self.LOGINS))
        self.t.write("access.csv", "\n".join(",".join(r) for r in self.LOGINS) + "\n")
        for write, name in ((pptx, "talk.pptx"), (ppt, "talk.ppt")):
            write(self.path(name), [Slide("Wifi", ["Welcome to the billhook club"], table=self.LOGINS), TALK[0]])
        for e in ("numbers", "key", "pages"):
            apple(self.path("list." + e), sheets, [Slide("Wifi", ["Welcome to the thimble club"], table=self.LOGINS)],
                  "Welcome to the thimble club")
        self.run_()
        self.assertEqual({p.name for p in stored(self.t)["file:list.numbers"]}, {"Beds – Table 1"})
        self.assertEqual(set(found(self.t, "thimble")), {"file:list.key", "file:list.pages"})
        os.unlink(self.path("list.numbers"))
        self.run_()
        self.assertEqual(found(self.t, "quincewort"),
                         dict.fromkeys(("file:home.xlsx", "file:home.ods", "file:home.xls"), "row 12 of sheet “Beds”"))
        self.assertEqual(found(self.t, "billhook"), dict.fromkeys(("file:talk.pptx", "file:talk.ppt"), "slide 1 “Wifi”"))
        for n in ("access.csv", "export.xls"):
            self.assertEqual(self.t.texts("file:" + n), ["File: " + n])
        self.assertEqual({p.name for d in ("xlsx", "ods", "xls") for p in stored(self.t)["file:home." + d]}, {"Beds"})
        self.nowhere(*self.HIDDEN)
        self.nowhere("shop0.example")

    def test_a_file_called_after_them_is_never_opened(self):
        names = ["Passwords." + e for e in ("xlsx", "xlsm", "ods", "xls", "csv", "tsv", "pptx", "odp", "ppt", "pps", "numbers", "pages")]
        for n in names:
            shutil.copy(self.made("beds" + os.path.splitext(n)[1]), self.path(n))
        with opened() as seen:
            _got, asked = self.run_()
            seen = [os.path.basename(str(x)) for x in seen]
        self.assertIn("note.md", seen)
        self.assertEqual([n for n in names if n in seen or n in asked], [])
        for n in names:
            self.assertEqual(self.t.texts("file:" + n), ["File: " + n])
        self.nowhere("quincewort", "marrowfat")

    def made(self, name):
        """A file with ordinary words, outside the folder."""
        p, ext = str(self.t.dir / name), os.path.splitext(name)[1]
        if ext in (".csv", ".tsv"):
            with open(p, "w", encoding="utf-8") as f:
                f.write("\n".join((",", "\t")[ext == ".tsv"].join(r) for r in BEDS))
        elif ext in (".numbers", ".pages", ".key"):
            apple(p, [Sheet("Beds", BEDS)], TALK, "A letter")
        elif ext in (".pptx", ".odp", ".ppt", ".pps"):
            {".pptx": pptx, ".odp": odp}.get(ext, ppt)(
                p, TALK + [Slide("Thanks")] * (ext == ".pps"))         # a search shows one of two files that say the same
        else:
            {".ods": ods, ".xls": xls}.get(ext, xlsx)(p, [Sheet("Beds", BEDS)])
        return p

    def test_a_file_that_is_a_key(self):
        """A private key may end in .key as a presentation does. As text or bytes it is never handed to a reader."""
        kinds = {"plan.key": "-----%s RSA %s KEY-----\n%s\n" % ("BEGIN", "PRIVATE", "quincewort\n" * 9), "site.key": b"0\x82\x04\xa4 quincewort" * 9}
        kinds.update({"front.key": b"PK\3\4" + kinds["plan.key"].encode(), "gap.key": b"PK\3\4" + bytes(26) + kinds["plan.key"].encode()})
        for n, data in kinds.items():
            self.t.write(n, data)
        for n, parts in (("zipped.key", ("id_rsa",)), ("like.key", ("Index/Document.iwa", "Index/key.pem"))):
            with zipfile.ZipFile(self.path(n), "w") as z:
                for part in parts:
                    z.writestr(part, kinds["plan.key"])
        apple(self.path("talk.key"), slides=TALK)
        with open(self.path("talk.key"), "rb") as f:
            self.t.write("behind.key", f.read() + kinds["plan.key"].encode())
        apple(self.path("server.key"), slides=[Slide("Tithonia")])
        _got, asked = self.run_()
        self.assertEqual(asked, ["talk.key"])
        self.assertEqual(self.t.docs("file"), {"file:note.md", "file:talk.key"})
        self.nowhere("quincewort", "tithonia")
        for n in ("plan", "site", "front", "gap", "zipped", "like", "behind"):
            self.assertEqual(SP.Secrets.holding(self, self.t, n + ".key"), [], n)

    def test_a_key(self):
        """In a cell, a sheet's name, a slide's title and its notes."""
        keys = [token() for _ in range(12)]
        for i, (write, name) in enumerate(((xlsx, "beds.xlsx"), (ods, "beds.ods"), (xls, "beds.xls"))):
            write(self.path(name), [Sheet("Beds " + keys[i], plus("Bed Z", "the larkspur, " + keys[i + 3]))])
        for i, (write, name) in enumerate(((pptx, "talk.pptx"), (odp, "talk.odp"), (ppt, "talk.ppt"))):
            write(self.path(name), [Slide("Plan " + keys[i + 6], ["The larkspur blooms"], notes=["call: " + keys[i + 9]])])
        self.t.write("list.csv", "\n".join(",".join(r) for r in plus("Bed Z", "larkspur " + keys[0])))
        self.run_()
        got = found(self.t, "larkspur")
        self.assertEqual(set(got), {"file:" + n for n in ("beds.xlsx", "beds.ods", "beds.xls", "talk.pptx", "talk.odp", "talk.ppt", "list.csv")})
        for d, words in (("file:beds.xlsx", "row 12 of sheet “Beds"), ("file:beds.ods", "row 12 of sheet “Beds"),
                         ("file:beds.xls", "row 12 of sheet “Beds"), ("file:talk.ppt", "slide 1 “Plan"),
                         ("file:talk.pptx", "slide 1 “Plan"), ("file:talk.odp", "slide 1 “Plan"), ("file:list.csv", "row 12")):
            self.assertTrue(got[d].startswith(words), got[d])
            self.assertIn("[redacted", "\n".join(self.t.texts(d)))
        self.nowhere(*[k[8:] for k in keys])


class Again(Case):
    ALL = ("beds.xlsx", "beds.xlsm", "beds.ods", "beds.xls", "beds.csv", "beds.tsv", "talk.pptx", "talk.odp", "talk.ppt", "talk.pps")

    def fill(self):
        for n in self.ALL:
            shutil.copy(Passwords.made(self, "made-" + n), self.path(n))

    def test_nothing_is_read_twice(self):
        self.fill()
        got, asked = self.run_()
        self.assertEqual((got["docs_changed"], sorted(asked)), (len(self.ALL) + 1, sorted(self.ALL)))
        got, asked = self.run_()
        self.assertEqual((got.get("docs_changed", 0), asked), (0, []))
        for n in self.ALL:                               # saved again as it was
            os.utime(self.path(n), (1.79e9, 1.79e9))
        self.assertEqual(self.run_()[1], [])

    def test_a_damaged_file_is_marked_once(self):
        self.fill()
        broken = [n for n in self.ALL if not n.endswith(("csv", "tsv"))]
        for n in broken:
            with open(self.path(n), "r+b") as f:
                f.truncate(os.path.getsize(self.path(n)) // 2)
        self.t.write("beds.csv", b"PK\3\4" + bytes(range(256)) * 9)
        got, asked = self.run_()
        self.assertEqual((got["errors"], sorted(asked)), (len(broken) + 1, sorted(self.ALL)))
        for n in broken + ["beds.csv"]:
            self.assertEqual((self.t.texts("file:" + n), stored(self.t)["file:" + n]), (["File: " + n], [None]))
        got, asked = self.run_()
        self.assertEqual((got.get("errors", 0), got.get("docs_changed", 0), asked), (0, 0, []))

    def test_a_changed_file_brings_its_new_places(self):
        self.fill()
        self.run_()
        xlsx(self.path("beds.xlsx"), [Sheet("Plan", [["Beds"], []] + plus("Bed Z", "by the larkspur"))])
        pptx(self.path("talk.pptx"), [TALK[2]] + TALK[:2])
        self.t.write("beds.csv", "\n" * 7 + "\n".join(",".join(r) for r in BEDS))
        got, asked = self.run_()
        self.assertEqual((got["docs_changed"], sorted(asked)), (3, ["beds.csv", "beds.xlsx", "talk.pptx"]))
        self.assertEqual(found(self.t, "by the larkspur"), {"file:beds.xlsx": "row 14 of sheet “Plan”"})
        self.assertEqual(found(self.t, "quincewort"), {
            "file:beds.xlsx": "row 14 of sheet “Plan”", "file:beds.xlsm": "row 12 of sheet “Beds”",
            "file:beds.ods": "row 12 of sheet “Beds”", "file:beds.xls": "row 12 of sheet “Beds”", "file:beds.csv": "row 19", "file:beds.tsv": "row 12"})
        self.assertEqual(found(self.t, "marrowfat"), {"file:talk.pptx": "slide 3 “Dates”", **dict.fromkeys(
            ("file:talk.odp", "file:talk.ppt", "file:talk.pps"), "slide 2 “Dates”")})
        self.assertEqual(found(self.t, "salsify"), dict.fromkeys(
            ("file:talk.odp", "file:talk.ppt", "file:talk.pps"), "slide 4 “Beds”"))
        self.assertEqual({p.name for p in stored(self.t)["file:beds.xlsx"]}, {"Plan"})

    def test_a_deleted_file_is_gone(self):
        self.fill()
        self.run_()
        for n in ("beds.xlsx", "beds.xls", "beds.csv", "talk.pptx", "talk.ppt", "talk.pps"):
            os.unlink(self.path(n))
        self.run_()
        self.assertEqual(self.t.docs("file"), {"file:" + n for n in ("note.md", "beds.xlsm", "beds.ods", "beds.tsv", "talk.odp")})
        self.assertEqual(set(found(self.t, "quincewort")), {"file:beds.xlsm", "file:beds.ods", "file:beds.tsv"})
        self.assertEqual(self.t.q("SELECT count(*) FROM places WHERE chunk_id NOT IN (SELECT chunk_id FROM chunks)"), [(0,)])

    def test_the_same_text_whichever_way(self):
        """In the run, made again, and read for the names of other files alone."""
        self.fill()
        self.whichever_way(self.ALL)

    def test_apples_own(self):
        """Read once, the same text whichever way, and marked once when it is damaged. A presentation without its list of
        parts might be any other file named .key, and is left alone like one."""
        names = ["beds.numbers", "list.pages", "talk.key"]
        for n in names:
            Passwords.made(self, n)
            shutil.copy(str(self.t.dir / n), self.path(n))
        self.whichever_way(names)
        self.assertEqual(self.run_()[1], [])
        for n in names:
            with open(self.path(n), "r+b") as f:
                f.truncate(os.path.getsize(self.path(n)) // 2)
        got, asked = self.run_()
        self.assertEqual((got["errors"], sorted(asked)), (2, names[:2]))
        self.assertEqual(self.t.docs("file"), {"file:note.md"} | {"file:" + n for n in names[:2]})
        for n in names[:2]:
            self.assertEqual(self.t.texts("file:" + n), ["File: " + n])
        got, asked = self.run_()
        self.assertEqual((got.get("errors", 0), asked), (0, []))

    def whichever_way(self, names):
        self.run_()
        have = stored(self.t)
        for n in names:
            doc = F.rederive("file:" + n, C.P.staging)
            self.assertEqual([c.text for c in doc.chunks], self.t.texts("file:" + n), n)
            self.assertEqual([c.place for c in doc.chunks], have["file:" + n], n)
            said = []
            ctx = C.ScanCtx(full=True, known={}, stats=collections.Counter(), staging=C.P.staging)
            ctx.mentions = mock.Mock(take=lambda *a: said.append(a))
            p = self.path(n)
            F.read_doc(p, n, os.stat(p), ctx)
            F._names_again(p, n, F.kind_of(n), os.stat(p), doc.content_hash, ctx, None)
            once, again = said
            self.assertEqual(once[:4], again[:4])
            self.assertIn("marrowfat" if n.startswith("talk") else "quincewort", once[3])

    def test_a_file_named_in_a_cell_and_on_a_slide(self):
        self.t.write("maps/orchard.smmx", b"\0\1a mind map")
        xlsx(self.path("beds.xlsx"), [Sheet("Beds", plus("Bed Z", "orchard.smmx"))])
        pptx(self.path("talk.pptx"), [Slide("Plan", ["See orchard.smmx"])])
        self.run_()
        for n in ("beds.xlsx", "talk.pptx"):
            self.assertIn("orchard.smmx", repr(mentions.of(self.t.db(), "file:" + n, "file", n)), n)


class Shown(Case):
    """The place in every way out; what each looks like is test_s_places.py's."""

    def setUp(self):
        Case.setUp(self)
        xlsx(self.path("beds.xlsx"), [Sheet("Beds", BEDS)])
        pptx(self.path("talk.pptx"), TALK)
        self.t.write("list.csv", "\n".join(",".join(r) for r in plus("Bed Z", "larkspur")))
        self.run_()

    def test_a_search(self):
        for words, place in (("week 19", "row 12 of sheet “Beds”"), ("marrowfat", "slide 2 “Dates”"), ("bed z", "row 12")):
            r = exact.exact_search(self.t.db(), words, C.Scope(), k=5)
            self.assertEqual([x["place"]["text"] for x in r], [place])
            answer = {"ok": True, "search_id": 1, "mode_used": "exact", "notes": [], "results": [
                dict({"rank": 1, "date": None, "state": "live", "flags": []}, **r[0])]}
            for out in (client.format_results(answer), cmd_mcp.format_results(answer, "exact")):
                self.assertIn("place: %s\n" % place, out)

    def test_show_and_read(self):
        for doc_id, seq, place in (("file:beds.xlsx", 11, P("sheet", 12, 12, "Beds")), ("file:talk.pptx", 1, P("slide", 2, 2, "Dates")),
                                   ("file:list.csv", 11, P("row", 12, 12))):
            d, words = show(doc_id), places.words(place)
            self.assertEqual(d["chunks"][seq]["place"], dict(place._asdict(), text=words))
            self.assertIn("[place: %s]\n" % words, cmd_mcp.format_document(d, 0)[0])
            for as_json in (False, True):
                out = io.StringIO()
                with mock.patch.object(client, "request", lambda op, **req: {"ok": True, "doc": show(req["doc_id"])}), \
                        contextlib.redirect_stdout(out):
                    self.assertEqual(cmd_search.cmd_show(mock.Mock(json=as_json, chunk=None, doc=doc_id)), 0)
                if as_json:
                    self.assertEqual(json.loads(out.getvalue())["chunks"][seq]["place"], d["chunks"][seq]["place"])
                else:
                    self.assertRegex(out.getvalue(), "\n--- chunk %d · [0-9-]{10} · %s ---\n" % (seq, words))


if __name__ == "__main__":
    unittest.main()
