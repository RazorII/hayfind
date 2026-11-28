"""test_s_rederive_later_root.py: the re-derive gate makes a later root's converted file again, and leaves alone what
the walk would leave alone (a user's exclusion, a file an earlier root reads), on /usr/bin/python3.

A file of a later root is the document file:<absolute path> (readers/files.py), so files.rederive finds the root
whose walk names it, rather than treating every absolute id as gone (which would mark its queue row done and never
re-derive it). Exclusions come from the guard's own excluded(), as the walk applies them.

The world is test_s_collect's temp tree with _derived_checks' fake converters; every fixture is invented.
"""
from __future__ import annotations

import contextlib
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from _derived_checks import C, D, PDF_TEXT, pdf_producer, files_reader, world, write_world   # noqa: E402


def first_root():
    """The files reader's first root, as the temp tree set it."""
    return Path(files_reader._root())


TWO_TEXT = "Bicycle chain care: degrease, rinse, dry, then one drop of oil on every roller."


class TestRederiveLaterRoot(unittest.TestCase):
    def setUp(self):
        self.staging = Path(tempfile.mkdtemp(prefix="hf-dstg-", dir="/tmp"))
        self.addCleanup(shutil.rmtree, str(self.staging), True)

    def two(self, t):
        """A second root beside the first, holding one PDF (the fakes read it as text), and its document id."""
        two = t.dir / "two"
        (two / "shed").mkdir(parents=True)
        (two / "shed" / "chain.pdf").write_text(TWO_TEXT)
        return two, "file:" + str(two / "shed" / "chain.pdf")

    @contextlib.contextmanager
    def roots(self, t, *later):
        """The profile's roots as the reader and the guard see them: the first root, then `later` (the guard opens
        only under a reader's named places, and the files reader's are every root)."""
        roots = [first_root()] + list(later)
        with mock.patch.object(C, "ROOT_PATHS", tuple(roots)), mock.patch.dict(C.ROOTS, {"file": roots}):
            yield

    def made(self, doc_id):
        doc = files_reader.rederive(doc_id, self.staging)
        if doc is not None:
            D.take(doc.doc_id, doc.content_hash)
        return doc

    def test_a_later_roots_file_is_made_again_under_its_root(self):
        with world() as t:
            write_world(t)
            two, doc_id = self.two(t)
            with self.roots(t, two):
                doc = files_reader.rederive(doc_id, self.staging)
                self.assertIsNotNone(doc)
                self.assertEqual((doc.doc_id, doc.path), (doc_id, doc_id[len("file:"):]))
                self.assertIn(TWO_TEXT, doc.chunks[0].text)
                self.assertEqual(doc.ws, [])                             # folder tags are the first root's only
                self.assertEqual(D.take(doc.doc_id, doc.content_hash)[1], pdf_producer())
                st, doc, key = D._make_one(files_reader.rederive, "pdf", doc_id, self.staging)
                self.assertEqual((st, key), ("made", D.producer_key(pdf_producer())))
                D.take(doc.doc_id, doc.content_hash)
                self.assertIsNotNone(self.made("file:docs/a.pdf"))        # the first root's, as before
                for gone in ("file:" + str(two / "shed" / "none.pdf"), "file:" + str(two) + "/shed/../shed/chain.pdf",
                             "file:" + str(t.dir / "elsewhere" / "chain.pdf"), "file:" + str(two)):
                    self.assertIsNone(self.made(gone), gone)
                (two / ".hidden").mkdir()
                (two / ".hidden" / "x.pdf").write_text(TWO_TEXT)
                self.assertIsNone(self.made("file:" + str(two / ".hidden" / "x.pdf")))
            self.assertIsNone(self.made(doc_id))                         # the root left the profile: gone
            self.assertEqual(D._MADE, {})

    def test_the_users_exclusions_leave_a_later_roots_file_alone(self):
        with world() as t:
            write_world(t)
            two, doc_id = self.two(t)
            with self.roots(t, two), \
                    mock.patch.dict(C.SETTINGS, {"exclude.paths": [str(two / "shed")],
                                                 "exclude.marker_file": ".hayfind-ignore"}):
                self.assertIsNone(self.made(doc_id))
                self.assertIsNotNone(self.made("file:docs/a.pdf"))
            with self.roots(t, two), \
                    mock.patch.dict(C.SETTINGS, {"exclude.paths": [], "exclude.marker_file": ".hayfind-ignore"}):
                self.assertIsNotNone(self.made(doc_id))
                (two / "shed" / ".hayfind-ignore").write_text("")
                self.assertIsNone(self.made(doc_id))
                (first_root() / "docs" / ".hayfind-ignore").write_text("")  # the first root's, by the marker too
                self.assertIsNone(self.made("file:docs/a.pdf"))
            self.assertEqual(D._MADE, {})

    def test_a_file_an_earlier_root_reads_is_left_to_it(self):
        with world() as t:
            write_world(t)
            inner = first_root() / "docs"
            alias = t.dir / "alias"
            os.symlink(str(inner), str(alias))
            for later in (inner, alias):                                 # inside the first root; through a link
                with self.roots(t, later):
                    self.assertIsNone(self.made("file:" + str(later / "a.pdf")), later)
                    self.assertIsNotNone(self.made("file:docs/a.pdf"))
            outer = t.dir / "outer"
            (outer / "inner").mkdir(parents=True)
            (outer / "inner" / "deep.pdf").write_text(PDF_TEXT["docs/b.pdf"])
            (outer / "top.pdf").write_text(PDF_TEXT["docs/c.pdf"])
            with self.roots(t, outer / "inner", outer):
                self.assertIsNotNone(self.made("file:" + str(outer / "inner" / "deep.pdf")))   # its first root's
                self.assertIsNotNone(self.made("file:" + str(outer / "top.pdf")))
            self.assertEqual(D._MADE, {})


if __name__ == "__main__":
    unittest.main()
