"""test_s_upgrade_places.py: an index the real 0.1.7 wheel made, on this version, back on 0.1.7, and forward again.

    HAYFIND_TEST_WHEEL_017=/path/to/hayfind-0.1.7-py3-none-any.whl scripts/run-tests.sh test_s_upgrade_places

Every PDF gets its pages, no text and no document id is another one, and no piece gets a hash that had no vector. What 0.1.7
writes in between has no place until this version has read it again, and never the place of another piece.

The presentations, spreadsheets, CSV files, saved mails and saved pages 0.1.7 passed over come in with the first run,
once. Back on 0.1.7 everything else stays as it was, and forward again they are there as before. Without the wheel, or
without pdftotext, this file skips.

The PDFs are the published set's (scripts/bench_files.py). Every program is a child process under a temp HOME; stdlib only.
"""
from __future__ import annotations

import json
import os
import unittest
import zipfile

from _harness import SRC, require_temp_home     # noqa: E402

require_temp_home("test_s_upgrade_places")

from _collection_controls import CLI          # noqa: E402
from _decks import Slide, odp, pptx          # noqa: E402
from _old_office import ppt, xls          # noqa: E402
from _reader_process import OPEN          # noqa: E402
from _removal_checks import Base, yes          # noqa: E402
from _saved_files import emlx, mail, webarchive          # noqa: E402
from _sheet_files import Sheet, ods, xlsx          # noqa: E402
from test_s_places import bench_set, real_pdftotext          # noqa: E402
from hayfind import places          # noqa: E402

WHEEL = os.environ.get("HAYFIND_TEST_WHEEL_017")

# One collect of the package in req["src"], and what it does at night when "heavy". The suite runs in a sandbox, where no
# other one can start, so the converters run without theirs.
RUN = r'''
import json, sys
req = json.loads(sys.argv[1])
sys.path.insert(0, req["src"])
from hayfind import collect, common as C, derived as D
from hayfind.readers import files as F
assert C.__file__.startswith(req["src"]), C.__file__
try:
    from hayfind.readers import runner
    runner.SANDBOX_EXEC = req["wall"]
except ImportError:
    pass
rc = collect.main(["--json"])
out = {}
if req["heavy"]:
    quiet = lambda *a, **k: None
    D.check(out=quiet)
    D.gate(out=quiet)
    out = D.apply(limit=500, out=quiet)
print(json.dumps({"rc": rc, "applied": out, "rules": F.PDF_RULES}))
'''


@unittest.skipUnless(WHEEL, "HAYFIND_TEST_WHEEL_017 names no 0.1.7 wheel")
class Sides(Base):
    """A home folder with documents, and both versions' packages."""
    maxDiff = 3000

    def setUp(self):
        Base.setUp(self)
        self.old = self.w.base / "old"
        with zipfile.ZipFile(WHEEL) as z:
            z.extractall(str(self.old))
        self.wall = self.w.base / "open-wall"
        self.wall.write_text(OPEN, encoding="utf-8")
        self.wall.chmod(0o755)
        (self.w.base / "one_run.py").write_text(RUN, encoding="utf-8")
        (self.home / "Docs").mkdir()
        self.write("Docs/note.md")
        self.rows(yes(self.home / "Docs"))

    def go(self, old=False, heavy=False):
        rc, out, err = self.w.run(str(self.w.base / "one_run.py"), json.dumps(
            {"src": str(self.old if old else SRC), "wall": str(self.wall), "heavy": heavy}))
        self.assertEqual(rc, 0, err[-3000:])
        got = json.loads(out.splitlines()[-1])
        self.assertEqual((got["rc"], got["rules"]), (0, "1" if old else "2"), err[-2000:])
        return got["applied"]

    def index(self):
        """The documents and their pieces, but for the mark for a table (order.py), which a document gets when it's written."""
        docs = self.sql("SELECT doc_id, title, path, content_hash, source_key, extra FROM documents ORDER BY doc_id")
        return {"docs": [d[:-1] + ({k: v for k, v in json.loads(d[-1]).items() if k != "kind"},) for d in docs],
                "pieces": self.sql("SELECT doc_id, seq, text, text_hash FROM chunks ORDER BY doc_id, seq")}

    def of(self, doc_id):
        db = self.w.db()
        try:
            return places.of_document(db, doc_id)
        finally:
            db.close()


@unittest.skipUnless(real_pdftotext(), "pdftotext isn't installed")
class AnIndexOf017(Sides):
    def setUp(self):
        Sides.setUp(self)
        s = bench_set()
        if s is None:
            self.skipTest("this tree has no scripts/bench_files.py")
        self.pdfs = sorted({d.key: d for d in s.docs if d.format == "pdf" and d.kind == "long"}.values(), key=lambda d: d.key)[:6]
        self.assertEqual(len(self.pdfs), 6)
        for i, d in enumerate(self.pdfs):
            (self.home / "Docs" / ("p%d.pdf" % i)).write_bytes(d.data)

    def right(self, i, doc=None):
        """The pages of Docs/p<i>.pdf are its own: each of its facts stands on a page of a piece that holds it."""
        doc = doc or self.pdfs[i]
        doc_id = "file:Docs/p%d.pdf" % i
        texts, own = [x for x, in self.sql("SELECT text FROM chunks WHERE doc_id=? ORDER BY seq", doc_id)], self.of(doc_id)
        self.assertTrue(texts and all(own), doc_id)
        for i, _f in doc.facts:
            at = doc.fact_at[i]
            held = [p for p, text in zip(own, texts) if at["line"] in text]
            self.assertTrue(held and all(p.first <= at["page"] <= p.last for p in held), (doc_id, at, held))

    def test_there_and_back_and_there_again(self):
        self.go(old=True, heavy=True)
        self.assertEqual(self.sql("SELECT name FROM sqlite_master WHERE name='places'"), [])
        before = self.index()
        self.assertGreater(len(before["pieces"]), 12)

        self.go()                                        # the first run reads nothing again
        self.assertEqual(self.index(), before)
        applied = self.go(heavy=True)
        self.assertEqual((applied["done"], applied["failed"], applied["left"]), (6, 0, 0))
        self.assertEqual(self.index(), before)           # text_hash too: every vector stays
        for i in range(6):
            self.right(i)

        ids = {i for i, in self.sql("SELECT chunk_id FROM chunks")}
        self.go(old=True)                                # back: 0.1.7 collects, one file changed meanwhile, and the one
        last, = self.sql("SELECT d.path FROM chunks c JOIN documents d ON d.doc_id = c.doc_id "      # with the last id went
                         "WHERE d.path LIKE '%.pdf' AND d.path NOT LIKE '%p0.pdf' ORDER BY chunk_id DESC LIMIT 1")[0]
        gone = int(os.path.basename(last)[1:-4])
        os.unlink(str(self.home / "Docs" / os.path.basename(last)))
        self.go(old=True)
        (self.home / "Docs" / "p0.pdf").write_bytes(self.pdfs[1].data)
        (self.home / "Docs" / ("p%d.pdf" % gone)).write_bytes(self.pdfs[gone].data)
        self.go(old=True)
        new = {i for doc in (0, gone) for i, in self.sql("SELECT chunk_id FROM chunks WHERE doc_id=?", "file:Docs/p%d.pdf" % doc)}
        self.assertTrue(new and min(new) > max(ids), (sorted(new), max(ids)))        # no id is given twice
        self.assertEqual({p for doc in (0, gone) for p in self.of("file:Docs/p%d.pdf" % doc)}, {None})
        self.go(old=True, heavy=True)
        rc, out, err = self.w.run(str(self.old / "hayfind" / "libexec" / "hayfind"), "search",
                                  self.pdfs[2].fact_at[self.pdfs[2].facts[0][0]]["line"], "--exact", "--json", "--no-log")
        self.assertEqual(rc, 0, err[-2000:])
        self.w.stop_server()
        self.assertEqual(self.sql("SELECT count(*) FROM places WHERE chunk_id NOT IN (SELECT chunk_id FROM chunks)"), [(0,)])

        self.go()                                        # forward: no place of a piece that was there before
        self.assertEqual({p for p in self.of("file:Docs/p0.pdf")}, {None})
        for i in range(1, 6):
            own = self.of("file:Docs/p%d.pdf" % i)
            if any(own):                                 # 0.1.7's heavy work may have read it again by its own rules
                self.right(i)
        rc, out, err = self.w.run(CLI, "search", "quincewort", "--exact", "--json", "--no-log")
        self.assertIn(rc, (0, 1), err[-2000:])
        self.w.stop_server()

        self.go(heavy=True)
        self.right(0, self.pdfs[1])
        for i in range(1, 6):
            self.right(i)


class NewKinds(Sides):
    """Files 0.1.7 has no reader for."""
    NEW = {"file:Docs/beds.xlsx": places.Place("sheet", 12, 12, "Beds"), "file:Docs/beds.ods": places.Place("sheet", 12, 12, "Beds"),
           "file:Docs/beds.xls": places.Place("sheet", 12, 12, "Beds"),
           "file:Docs/beds.csv": places.Place("row", 12, 12), "file:Docs/beds.tsv": places.Place("row", 12, 12),
           "file:Docs/talk.pptx": places.Place("slide", 2, 2, "Dates"), "file:Docs/talk.odp": places.Place("slide", 2, 2, "Dates"),
           "file:Docs/talk.ppt": places.Place("slide", 2, 2, "Dates"),
           "file:Docs/a.emlx": None, "file:Docs/b.webarchive": None}

    def setUp(self):
        Sides.setUp(self)
        docs = self.home / "Docs"
        rows = [["Plant", "Bed"]] + [["plant%dx" % n, "Bed %d" % n] for n in range(2, 12)] + [["quincewort", "Bed 12"]]
        xlsx(str(docs / "beds.xlsx"), [Sheet("Beds", rows)])
        ods(str(docs / "beds.ods"), [Sheet("Beds", rows)])
        xls(str(docs / "beds.xls"), [Sheet("Beds", rows)])
        for name, sep in (("beds.csv", ","), ("beds.tsv", "\t")):
            (docs / name).write_text("\n".join(sep.join(r) for r in rows), encoding="utf-8")
        for name, write in (("talk.pptx", pptx), ("talk.odp", odp), ("talk.ppt", ppt)):
            write(str(docs / name), [Slide("Costs", ["seeds"]), Slide("Dates", ["The quincewort goes out in April"])])
        (docs / "a.emlx").write_bytes(emlx(mail("The quincewort goes out in April")))
        (docs / "b.webarchive").write_bytes(webarchive("<p>The quincewort goes out in April</p>"))

    def here(self):
        return {d for d, in self.sql("SELECT doc_id FROM documents")}

    def quincewort(self):
        """Where each file says it."""
        got = {}
        for d in self.here():
            texts = [x for x, in self.sql("SELECT text FROM chunks WHERE doc_id=? ORDER BY seq", d)]
            got.update((d, p) for x, p in zip(texts, self.of(d)) if "quincewort" in x and d in self.NEW)
        return got

    def changed(self):
        return json.loads(self.sql("SELECT stats FROM runs ORDER BY run_id DESC LIMIT 1")[0][0]).get("docs_changed", 0)

    def test_there_and_back_and_there_again(self):
        self.go(old=True, heavy=True)
        old, before = self.here(), self.index()
        self.assertEqual(old & set(self.NEW), set())
        self.assertIn("file:Docs/note.md", old)

        self.go()
        self.assertEqual((self.changed(), self.quincewort()), (len(self.NEW), self.NEW))
        self.assertEqual(self.here(), old | set(self.NEW))
        after = self.index()
        for part in ("docs", "pieces"):
            self.assertEqual([x for x in after[part] if x[0] in old], before[part])
        self.go()                                        # once
        self.assertEqual((self.changed(), self.index()), (0, after))

        self.go(old=True)
        self.go(old=True, heavy=True)
        self.assertEqual(self.index(), before)
        rc, out, err = self.w.run(str(self.old / "hayfind" / "libexec" / "hayfind"), "search", "note", "--exact", "--json", "--no-log")
        self.assertIn(rc, (0, 1), err[-2000:])
        self.w.stop_server()

        self.go()
        self.assertEqual((self.index(), self.quincewort()), (after, self.NEW))
        self.go()
        self.assertEqual(self.changed(), 0)
        rc, out, err = self.w.run(CLI, "search", "quincewort", "-k", str(len(self.NEW)), "--exact", "--json", "--no-log")
        self.assertEqual(rc, 0, err[-2000:])
        self.assertEqual({r["doc_id"]: (r.get("place") or {}).get("text") for r in json.loads(out)["results"]},
                         {d: p and places.words(p) for d, p in self.NEW.items()})
        self.w.stop_server()


if __name__ == "__main__":
    unittest.main()
