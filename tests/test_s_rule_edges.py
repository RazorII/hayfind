"""test_s_rule_edges.py: three edges of the secret scan's text and rules.

    scripts/run-tests.sh test_s_rule_edges

A document's title, extra strings, links and session-file paths are scanned as one meta item of tagged lines, a line
break inside a value written as an escape. TestMetaLineBreaks: the escape is followed by a space, so a rule that
wants a word boundary or a blank before a key still sees one after a line break, and reading the item back gives
every value as it was; with gitleaks, a key on the line after a title's first line is redacted as one after a space
is, in a title and in an extra string, with a carriage return too, and a key's lines in a title are still redacted;
the key-lines rule reads the escape with its space, within the window bound.

The classes that run gitleaks skip without it, as the other gitleaks tests do. The texts are invented and the keys
random: never a real secret.

stdlib only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import os
import random
import re
import secrets
import shutil
import string
import tempfile
import unittest
from pathlib import Path

from _harness import require_temp_home, temp_tree, zoned  # noqa: E402

_T = temp_tree("hf-re-")         # a temp tree for every folder, unless the runner gave one
os.environ.setdefault("HAYFIND_FAKE_MODELS", "1")
os.environ.setdefault("HAYFIND_DRY_MAIL", "1")
require_temp_home("test_s_rule_edges")

from hayfind import common as C            # noqa: E402
from hayfind import redact as X            # noqa: E402
from hayfind import redact_rules as R      # noqa: E402

REAL = X.GITLEAKS                          # what the package runs, resolved before any test patches it
HAVE_GITLEAKS = os.path.isabs(REAL) and os.path.isfile(REAL) and os.access(REAL, os.X_OK)
ALNUM = string.ascii_letters.replace("l", "").replace("L", "") + string.digits
B64 = ALNUM + "+/"
DATE = "2026-10-01"


def rnd(n, alphabet=ALNUM):
    return "".join(secrets.choice(alphabet) for _ in range(n))


def access_key():
    """An invented cloud access key id of the shape gitleaks' aws-access-token reads, its prefix made at run time."""
    return "AK" + "IA" + rnd(16, "ABCDEFGHIJKMNOPQRSTUVWXYZ234567")


def mkdtemp(prefix):
    return Path(os.path.realpath(tempfile.mkdtemp(prefix=prefix, dir="/tmp")))


def note_doc(title, body="a short note about the garden", folder="Notes", n=0):
    head = "Note: %s · %s · %s" % (title.split("\n")[0], folder, DATE)
    return C.Doc(doc_id="note:%08X-0000-4500-8B0C-8A75FB1A4240" % n, source="note", title=title, date=DATE,
                 date_last=DATE, path="", content_hash=C.sha256_text(body), source_key="1",
                 chunks=[C.ChunkIn(0, head + "\n" + body, DATE)], extra={"folder": folder},
                 born=zoned(DATE + "T00:00:00"))


class Staging(object):
    def setUp(self):
        self.staging = mkdtemp("hf-re-st-")
        self.addCleanup(shutil.rmtree, str(self.staging), True)

    def assert_nothing_staged(self):
        self.assertEqual(list(self.staging.glob("scan-*")), [], "scan_and_redact left staged text behind")


class TestMetaLineBreaks(unittest.TestCase):
    def test_reading_the_item_back_gives_every_value_as_it_was(self):
        rng = random.Random(4)
        parts = ["\n", "\r", "\r\n", "\\", "\\n", "\\r", " ", "  ", "n", "r", "key", "\n ", "\r ", "\\\n"]
        for _ in range(3000):
            s = "".join(rng.choice(parts) for _ in range(rng.randint(0, 12)))
            e = X._esc(s)
            self.assertNotIn("\n", e)
            self.assertNotIn("\r", e)
            self.assertEqual(X._unesc(e), s, repr(s))

    def test_a_line_break_is_followed_by_a_blank(self):
        self.assertEqual(X._esc("Keys\nAB"), "Keys\\n AB")
        self.assertEqual(X._esc("Keys\r\nAB"), "Keys\\r\\n AB")
        self.assertEqual(X._esc("Keys\rAB"), "Keys\\r AB")
        self.assertEqual(X._unesc("Keys\\n[redacted: x]"), "Keys\n[redacted: x]")   # a redaction took the blank
        doc = note_doc("Keys\nnext line")
        self.assertIn("title: Keys\\n next line\n", X.meta_item(doc))
        self.assertEqual(X._apply_meta(doc, X.meta_item(doc))[0], doc)

    def test_the_key_lines_rule_reads_the_escape_and_its_blank_within_its_bound(self):
        """ls-pem-body takes an escaped line break with the space after it, and the window bound still holds its
        longest match: lines of 70 characters each after an escaped carriage return and line break."""
        rx = re.compile([r["regex"] for r in R.RULES if r["id"] == "ls-pem-body"][0])
        bs = chr(92)
        for brk in (bs + "n ", bs + "r" + bs + "n ", bs + "n", "\n"):
            with self.subTest(brk=repr(brk)):
                text = "x" * 12 + brk + brk.join(rnd(70, B64) for _ in range(9)) + brk + "end"
                m = rx.search(text)
                self.assertIsNotNone(m)
                self.assertGreaterEqual(m.end() - m.start(), 8 * 70)
                self.assertGreaterEqual(X._pem_body_bound(text.encode("ascii")), m.end() - m.start())


@unittest.skipUnless(HAVE_GITLEAKS, "the secret scan needs gitleaks")
class TestMetaKeysAfterALineBreak(Staging, unittest.TestCase):
    def test_a_key_after_a_line_break_is_redacted_as_one_after_a_space_is(self):
        cases = []
        for n, (title, folder) in enumerate((("Keys\n%s", "Notes"), ("Keys %s", "Notes"), ("Keys\r\n%s", "Notes"),
                                            ("Keys\r%s", "Notes"), ("A note", "Keys\n%s"))):
            key = access_key()
            cases.append((key, note_doc(title.replace("%s", key), folder=folder.replace("%s", key), n=n)))
        kept, stats = X.redact_docs([d for _k, d in cases], self.staging)
        self.assertEqual(len(kept), len(cases))
        for (key, doc), got in zip(cases, kept):
            with self.subTest(title=doc.title.replace(key, "<key>"), folder=doc.extra["folder"].replace(key, "<key>")):
                self.assertNotIn(key, got.title)
                self.assertNotIn(key, got.extra.get("folder", ""))
                self.assertNotEqual(got.title, X._withheld(doc).title)    # redacted in place, not withheld
        self.assertGreaterEqual(stats["redactions.aws-access-token"], len(cases))
        self.assertEqual(stats["meta_withheld"], 0)
        self.assert_nothing_staged()

    def test_a_keys_lines_in_a_title_are_still_redacted(self):
        lines = [rnd(64, B64) for _ in range(6)]
        doc = note_doc("pasted\n" + "\n".join(lines) + "\nend")
        kept, stats = X.redact_docs([doc], self.staging)
        self.assertEqual(len(kept), 1)
        for ln in lines:
            self.assertNotIn(ln[8:40], kept[0].title)
        self.assertGreaterEqual(stats["redactions.ls-pem-body"], 1)
        self.assert_nothing_staged()


if __name__ == "__main__":
    unittest.main()
