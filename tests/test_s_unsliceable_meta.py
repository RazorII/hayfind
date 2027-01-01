"""test_s_unsliceable_meta.py: a document whose meta item no slicing is safe for keeps its text, with its meta
withheld, when its path line, scanned alone, is clean (redact.redact_docs).

    scripts/run-tests.sh test_s_unsliceable_meta

Where the secret scan stages a big item as overlapping slices, an item no slicing is shown safe for comes back
withheld, rule ls-unsliceable (redact.UNSLICEABLE). A document's meta item holds its path, and a finding in the
path refuses the document, since the path is also its id; so redact_docs also scans, alone, the path line of a
meta item of FRAGMENT_MIN_BYTES or more. When the meta item comes back withheld so and its path line comes back
clean, the document is kept with its meta withheld (its title from its source and id, no links, no extra text),
as when a finding in its meta can't be placed, and counted as meta withheld; a finding in the path, or a path line
the scan didn't read, still refuses it, and so does a meta item withheld for any other reason. A small meta item
is scanned as before, with no path line of its own.

TestTheRule drives redact_docs over a stand-in scan. On a tree whose scan doesn't slice (redact has no
UNSLICEABLE) nothing comes back so and redact_docs scans no path line alone; there the class checks that a meta
item withheld under that rule id still refuses its document, as it always did. TestWithGitleaks runs one case
through gitleaks: a conversation with one 30,000-character link among 2,500, its meta item over 100,000 bytes.
Where the scan slices, no slicing is safe for that item, and the document is kept with its meta withheld; where
it doesn't, the item is scanned whole and the document kept as it is. A key in its path refuses it either way.
That class skips without gitleaks, as the other gitleaks tests do. The texts are invented and the keys random:
never a real secret.

stdlib only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import os
import secrets
import shutil
import string
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from _harness import require_temp_home, temp_tree  # noqa: E402

_T = temp_tree("hf-um-")         # a temp tree for every folder, unless the runner gave one
os.environ.setdefault("HAYFIND_FAKE_MODELS", "1")
os.environ.setdefault("HAYFIND_DRY_MAIL", "1")
require_temp_home("test_s_unsliceable_meta")

from hayfind import common as C            # noqa: E402
from hayfind import redact as X            # noqa: E402

import _scanners as SC                     # noqa: E402

REAL = SC.SCANNER.path                     # what the package runs, resolved before any test patches it
HAVE_GITLEAKS = os.path.isabs(REAL) and os.path.isfile(REAL) and os.access(REAL, os.X_OK)
SLICES = hasattr(X, "UNSLICEABLE")         # whether this tree's scan stages big items as slices
RULE = getattr(X, "UNSLICEABLE", "ls-unsliceable")   # its rule id (that value, on a tree whose scan doesn't slice)
# Random text leaves out l and L, so none can hold "false" or "null", which gitleaks' global allowlist lets
# through: a test's key is then always reported.
ALNUM = string.ascii_letters.replace("l", "").replace("L", "") + string.digits
DOC_UUID = "22222222-2222-4759-893f-13945942549b"


def rnd(n):
    return "".join(secrets.choice(ALNUM) for _ in range(n))


def fake_pat():
    return "ghp_" + rnd(36)                # GitHub's token shape, random


def convo(path, links, chunk="Session: Links - 2026-10-01\nAlex: hi"):
    return C.Doc(doc_id="convo:" + DOC_UUID, source="convo", title="Links", date="2026-10-01",
                 date_last="2026-10-01", path=path, content_hash="h", source_key="k",
                 chunks=[C.ChunkIn(0, chunk, None)], extra={"project": "-p"}, links=list(links))


def many_links(n=2500, width=30):
    return [C.Link("https://example.com/a/%s" % rnd(width), "cited", None) for _ in range(n)]


def path_line(doc):
    return "path: " + doc.path + "\n"


def stand_in(meta_answer, path_answer=None, seen=None):
    """A scan_and_redact that gives meta_answer for a meta item, path_answer for a path line scanned alone, and
    every other item back as it came, with no finding; each item it got goes into `seen`. The documents'
    runs and card-exempt keys redact_docs passes are left unread."""
    def scan(items, staging_dir, runs=(), cards=None):
        out = {}
        for key, text in items:
            if seen is not None:
                seen.append((key, text))
            if text.startswith("path: ") and text.count("\n") == 1:
                out[key] = path_answer
            elif text.startswith("path: "):
                out[key] = meta_answer
            else:
                out[key] = (text, 0, [])
        return out
    return scan


class Staging(object):
    def setUp(self):
        self.staging = Path(os.path.realpath(tempfile.mkdtemp(prefix="hf-um-st-", dir="/tmp")))
        self.addCleanup(shutil.rmtree, str(self.staging), True)

    def assert_nothing_staged(self):
        self.assertEqual(list(self.staging.glob("scan-*")), [], "scan_and_redact left staged text behind")


class TestTheRule(Staging, unittest.TestCase):
    def setUp(self):
        super(TestTheRule, self).setUp()
        self.doc = convo("-p/%s.jsonl" % DOC_UUID, many_links())
        self.assertGreaterEqual(len(X.meta_item(self.doc).encode("utf-8")), X.FRAGMENT_MIN_BYTES)

    def run_scan(self, docs, meta_answer, path_answer):
        seen = []
        with mock.patch.object(X, "scan_and_redact", stand_in(meta_answer, path_answer, seen)):
            kept, stats = X.redact_docs(docs, self.staging)
        return kept, stats, seen

    def refused_as_before(self, kept, stats, seen, n=1):
        """A tree whose scan doesn't slice: no path line scanned alone, and a meta item that comes back withheld
        refuses its document, as it always did."""
        self.assertEqual([t for _, t in seen if t.startswith("path: ") and t.count("\n") == 1], [])
        self.assertEqual((kept, stats["refused_secret_path"], stats["meta_withheld"]), ([], n, 0))

    def test_a_clean_path_keeps_the_document_with_its_meta_withheld(self):
        d = self.doc
        kept, stats, seen = self.run_scan([d], (None, 0, [RULE]), (path_line(d), 0, []))
        if not SLICES:
            return self.refused_as_before(kept, stats, seen)
        self.assertEqual([t for _, t in seen if t == path_line(d)], [path_line(d)])   # its path line, alone
        self.assertEqual(len(seen), 3)                   # the chunk, the meta item and the path line
        self.assertEqual([k.doc_id for k in kept], [d.doc_id])
        self.assertEqual(kept[0], X._withheld(d))        # as when a finding in its meta can't be placed
        self.assertEqual((kept[0].links, kept[0].path, kept[0].chunks[0].text), ([], d.path, d.chunks[0].text))
        self.assertNotEqual(kept[0].title, d.title)
        self.assertEqual(kept[0].extra, {})
        self.assertEqual((stats["meta_withheld"], stats["refused_secret_path"], stats["redactions"],
                          stats["redactions." + RULE]), (1, 0, 0, 1))

    def test_a_finding_at_a_cut_and_a_clean_path(self):
        """A meta item withheld because a long finding met a cut uncovered: its findings counted, the document
        kept with its meta withheld."""
        d = self.doc
        kept, stats, seen = self.run_scan([d], (None, 1, ["github-pat", RULE]), (path_line(d), 0, []))
        if not SLICES:
            return self.refused_as_before(kept, stats, seen)
        self.assertEqual(kept, [X._withheld(d)])
        self.assertEqual((stats["meta_withheld"], stats["redactions"], stats["redactions.github-pat"],
                          stats["redactions." + RULE]), (1, 1, 1, 1))

    def test_a_finding_in_the_path_refuses_it(self):
        d = self.doc
        kept, stats, _ = self.run_scan([d], (None, 0, [RULE]), ("path: [redacted: github-pat]\n", 1, ["github-pat"]))
        self.assertEqual((kept, stats["refused_secret_path"], stats["meta_withheld"]), ([], 1, 0))

    def test_a_path_line_the_scan_didnt_read_refuses_it(self):
        d = self.doc
        for answer in ((None, 0, ["ls-unscanned"]), (None, 0, [RULE]), (path_line(d), 0, ["ls-unscanned"])):
            kept, stats, _ = self.run_scan([d], (None, 0, [RULE]), answer)
            self.assertEqual((kept, stats["refused_secret_path"]), ([], 1), answer)

    def test_a_meta_item_withheld_for_another_reason_is_refused(self):
        d = self.doc
        kept, stats, _ = self.run_scan([d], (None, 1, ["github-pat"]), (path_line(d), 0, []))
        self.assertEqual((kept, stats["refused_secret_path"]), ([], 1))

    def test_a_small_meta_item_has_no_path_line_of_its_own(self):
        small = convo("-p/%s.jsonl" % DOC_UUID, many_links(3))
        kept, stats, seen = self.run_scan([small], (None, 0, [RULE]), (path_line(small), 0, []))
        self.assertEqual(len(seen), 2)                   # the chunk and the meta item
        self.assertEqual((kept, stats["refused_secret_path"]), ([], 1))
        kept, stats, seen = self.run_scan([small], (X.meta_item(small), 0, []), None)
        self.assertEqual(kept, [small])

    def test_each_document_by_its_own_path_line(self):
        """In a batch, each big meta item's own path line decides: a clean one keeps its document, one with a
        finding refuses its own only; a small document beside them is scanned as before."""
        clean = self.doc
        keyed = convo("-p/%s/%s.jsonl" % (rnd(8), DOC_UUID), many_links())
        small = convo("-p/small.jsonl", many_links(2))

        def scan(items, staging_dir, runs=(), cards=None):
            out = {}
            for key, text in items:
                if text == path_line(keyed):
                    out[key] = ("path: [redacted: github-pat]\n", 1, ["github-pat"])
                elif text.startswith("path: ") and text.count("\n") == 1:
                    out[key] = (text, 0, [])
                elif text.startswith("path: ") and len(text.encode("utf-8")) >= X.FRAGMENT_MIN_BYTES:
                    out[key] = (None, 0, [RULE])
                else:
                    out[key] = (text, 0, [])
            return out
        with mock.patch.object(X, "scan_and_redact", scan):
            kept, stats = X.redact_docs([clean, keyed, small], self.staging)
        self.assertEqual(kept, [X._withheld(clean), small] if SLICES else [small])
        self.assertEqual((stats["meta_withheld"], stats["refused_secret_path"]), (1, 1) if SLICES else (0, 2))


@unittest.skipUnless(HAVE_GITLEAKS, "the secret scan needs gitleaks")
class TestWithGitleaks(Staging, unittest.TestCase):
    def test_a_long_link_among_many(self):
        """One 30,000-character link among 2,500, no secret anywhere: where the scan slices, no slicing is safe
        for the meta item, its path line is clean, and the document is kept with its meta withheld (title from
        its id, no links), counted as meta withheld, rule ls-unsliceable; where it doesn't slice, the item is
        scanned whole and the document kept as it is. With a key in the path it is refused."""
        links = many_links() + [C.Link("https://example.com/img?d=" + rnd(30000), "cited", None)]
        doc = convo("-p/%s.jsonl" % DOC_UUID, links)
        self.assertGreaterEqual(len(X.meta_item(doc).encode("utf-8")), X.FRAGMENT_MIN_BYTES)
        kept, stats = X.redact_docs([doc], self.staging)
        self.assertEqual([d.doc_id for d in kept], [doc.doc_id])
        self.assertEqual(kept[0].chunks[0].text, doc.chunks[0].text)
        self.assertEqual(stats["refused_secret_path"], 0)
        if SLICES:
            self.assertIs(X._slice_plan(X.meta_item(doc)), X.UNSLICEABLE)
            self.assertEqual(kept[0].links, [])
            self.assertNotEqual(kept[0].title, "Links")
            self.assertEqual((stats["meta_withheld"], stats["redactions." + RULE]), (1, 1))
        else:
            self.assertEqual((kept[0].links, kept[0].title), (doc.links, "Links"))
            self.assertEqual((stats["meta_withheld"], stats["redactions"]), (0, 0))
        self.assert_nothing_staged()
        bad = convo("-p/%s/%s.jsonl" % (fake_pat(), DOC_UUID), links)
        kept, stats = X.redact_docs([bad], self.staging)
        self.assertEqual((kept, stats["refused_secret_path"]), ([], 1))
        self.assert_nothing_staged()


if __name__ == "__main__":
    unittest.main()
