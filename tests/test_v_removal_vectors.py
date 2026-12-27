"""test_v_removal_vectors.py: the vectors of a text the person took out of hayfind (embed.gc_run, with fake models).

- A forgotten text's vectors go with the next `hayfind gc`, and out of the file; a text another document has as well
  keeps its own.
- Of a folder that is left out they stay 30 days, so bringing it back embeds nothing again.
- Of a stored text that is cleaned where it lies (collect._clean_again), the old vector goes and a search by meaning finds
  the new text.
- `hayfind-run removal vectors-due` says whether a gc has something to do at once, which the job asks.

    scripts/run-tests.sh test_v_removal_vectors
"""
from __future__ import annotations

import json
import os
import secrets
import sqlite3
import sys
import unittest

import _harness                                    # noqa: F401  (puts the package on sys.path)
from _collection_controls import transcript          # noqa: E402
from _removal_checks import Base, SIDS, no, yes


class Vectors(Base):
    def setUp(self):
        super().setUp()
        env = self.w.env
        self.w.env = lambda *a, **kw: dict(env(*a, **kw), HAYFIND_VENV_PYTHON=sys.executable, HAYFIND_FAKE_MODELS="1")

    def hayfind(self, *args):
        rc, out, err = self.w.run(os.path.join(str(_harness.LIBEXEC), "hayfind-run"), *args)
        self.assertEqual(rc, 0, err[-2000:])
        return out + err

    def due(self):
        return self.w.run(os.path.join(str(_harness.LIBEXEC), "hayfind-run"), "removal", "vectors-due")[0] == 0

    def space(self):
        folders = [n for n in os.listdir(str(self.w.state / "vec")) if n != "main.json"]
        self.assertEqual(len(folders), 1, folders)
        return self.w.state / "vec" / folders[0]

    def hashes(self, table="vid"):
        db = sqlite3.connect(str(self.space() / "vec.db"))
        try:
            return {h for (h,) in db.execute("SELECT text_hash FROM " + table)}
        finally:
            db.close()

    def of(self, doc):
        return {h for (h,) in self.sql("SELECT text_hash FROM chunks WHERE doc_id=?", doc)}

    def world(self):
        for rel, text in (("Papers/a.md", "the orchids"), ("Private/b.md", "a quiet lantern"), ("Private/c.md", "both")):
            self.write(rel)
            (self.home / rel).write_text("# One title\n\n" + text + " " * 3 + "words enough for one chunk\n",
                                         encoding="utf-8")
        self.rows(yes(self.home))
        self.collect()
        self.hayfind("embed", "run", "--model", "main")
        self.b, self.c = self.of("file:Private/b.md"), self.of("file:Private/c.md")
        self.assertTrue(self.b | self.c <= self.hashes())
        # another document with the text of c.md, letter for letter
        self.sql("UPDATE chunks SET text_hash=? WHERE doc_id='file:Papers/a.md'", sorted(self.c)[0])
        self.hayfind("embed", "gc")                                   # the month's VACUUM is done, so none comes by itself
        self.assertFalse(self.due())

    def test_a_forgotten_text(self):
        self.world()
        for ref in ("file:Private/b.md", "file:Private/c.md"):
            self.assertEqual(self.w.run(os.path.join(str(_harness.LIBEXEC), "hayfind"), "forget", ref)[0], 0)
        self.assertTrue(self.due())
        self.assertTrue(self.b <= self.hashes())
        self.hayfind("embed", "gc")
        self.assertEqual((self.b & self.hashes(), self.c <= self.hashes()), (set(), True))
        self.assertFalse(self.due())
        self.w.stop_server()
        for name in os.listdir(str(self.space())):
            blob = (self.space() / name).read_bytes()
            self.assertFalse([h for h in self.b if h.encode() in blob or bytes.fromhex(h) in blob], name)

    def test_left_out_and_back(self):
        self.world()
        before = self.hashes()
        self.leave_out(yes(self.home), no(self.home / "Private"))
        self.collect()
        self.assertFalse(self.due())
        self.hayfind("embed", "gc")
        self.assertEqual(self.hashes(), before)
        self.command(set={"locations": [yes(self.home)]}, apply=True)
        self.collect()
        self.assertEqual(self.of("file:Private/b.md"), self.b)
        self.assertTrue(self.b | self.c <= self.hashes())             # nothing is left to embed
        self.hayfind("embed", "run", "--model", "main")
        self.assertEqual(self.hashes(), before)

    def test_a_stored_text_that_is_cleaned(self):
        self.write("Papers/a.md")
        transcript(self.projects, "-garden", SIDS[0], "The robot's word is lost. A quiet lantern stands beside the shed")
        self.rows(yes(self.home))
        self.collect()
        from hayfind import common as C
        k = "npm" + "_" + "".join(secrets.choice("abcdefghijkmnopqrstuvwxyz0123456789") for _ in range(36))
        (n, text), = self.sql("SELECT chunk_id, text FROM chunks WHERE doc_id LIKE 'convo:%'")
        text = text.replace("is lost.", "is %s." % k)              # as an earlier version stored it
        self.assertIn(k, text)
        old = C.sha256_text(text)
        self.sql("UPDATE chunks SET text=?, text_hash=? WHERE chunk_id=?", text, old, n)
        self.sql("DELETE FROM meta WHERE key='scan_readings'")
        self.hayfind("embed", "run", "--model", "main")
        self.hayfind("embed", "gc")
        self.assertIn(old, self.hashes())
        self.collect()
        (doc, now, new), = self.sql("SELECT doc_id, text, text_hash FROM chunks WHERE doc_id LIKE 'convo:%'")
        self.assertEqual(now, text.replace(k, "[redacted: npm-access-token]"))
        self.assertTrue(self.due())
        self.hayfind("embed", "run", "--model", "main")
        self.hayfind("embed", "gc")
        self.assertEqual((old in self.hashes(), new in self.hashes(), self.due()), (False, True, False))
        rc, out, err = self.w.run(os.path.join(str(_harness.LIBEXEC), "hayfind"), "search", now, "--fast", "--json", "--no-log")
        self.assertEqual(rc, 0, err[-2000:])
        self.assertEqual(json.loads(out)["results"][0]["doc_id"], doc)
        self.assertNotIn(k, out)
        self.w.stop_server()

    def test_without_vectors_nothing_stays_due(self):
        self.write("Papers/a.md")
        self.rows(yes(self.home))
        self.collect()
        self.assertEqual(self.w.run(os.path.join(str(_harness.LIBEXEC), "hayfind"), "forget", "file:Papers/a.md")[0], 0)
        self.assertTrue(self.due())
        self.hayfind("embed", "gc")
        self.assertFalse(self.due())


del Base                                           # its own class has no tests

if __name__ == "__main__":
    unittest.main()
