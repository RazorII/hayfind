"""test_s_window_views.py: what one view of a windowed text redacts is redacted in every chunk holding it.

    scripts/run-tests.sh test_s_window_views

The files, notes, pages and conversations readers cut a long text into windows (common.windows), each chunk its
header line and then its window, and the secret scan reads several views of that text: each chunk, and the text
around each cut joined back (redact's seams). The views differ at a window's edges: a chunk has its header and a
line break before its window and nothing after it, where the text has the window before and the next one after. So a
rule that reads what lies around its match (a word boundary or a line's start at an edge, words near the match as
ls-google-app-password and the card-number rule read them, a card word in the header) can find a match in one view
and none in another view of the same characters, and a chunk could store what the chunk beside it redacts. And the
card-number rule runs outside gitleaks, on each chunk alone, so a card number a cut splits, or keeps from its card
word, was never seen whole.

redact.scan_and_redact therefore puts every finding one chunk keeps (gitleaks' and the card rule's) on every other
chunk of the same text that holds a part of it, and runs the card rule on the text the windows were cut from as well,
its findings put on every chunk holding a part of them. The card pass after the scan, for a number a redaction
brought within 40 characters of its word, puts what it finds on every chunk holding a part of it too.

TestSpread, without gitleaks: a finding in a chunk's window goes onto the chunks beside it that hold a part of it,
at that part, and one in the header onto every chunk's header; the card rule's findings in the joined text go onto
the chunks holding them. TestCardNumbersAcrossCuts, with gitleaks: for each of the four readers' layouts, a card
number whole in an overlap with its card word only in the chunk before, across a window's start or end, in groups of
four and with hyphens, and a card word only in the header, leaves no digit of itself in any stored chunk; a number
the card rule on the text as written doesn't take, but which a redaction brings near its word in one chunk, is
redacted in the chunk beside it too; a number that fails the card checks is stored as it is. TestWindowEdges, with gitleaks:
an app password whose words are only in the header, mid-sentence just after a window's start, and an access key that
only a window's start or end sets apart, are redacted in both chunks holding them. The classes that run gitleaks
skip without it, as the other gitleaks tests do. The texts are invented and the numbers and keys random: never a
real secret.

stdlib only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import base64
import os
import random
import re
import secrets
import shutil
import string
import tempfile
import types
import unittest
from pathlib import Path

from _harness import require_temp_home, temp_tree, zoned  # noqa: E402

_T = temp_tree("hf-wv-")         # a temp tree for every folder, unless the runner gave one
os.environ.setdefault("HAYFIND_FAKE_MODELS", "1")
os.environ.setdefault("HAYFIND_DRY_MAIL", "1")
require_temp_home("test_s_window_views")

from hayfind import common as C            # noqa: E402
from hayfind import redact as X            # noqa: E402
from hayfind.readers import convo as V     # noqa: E402
from hayfind.readers import files as F     # noqa: E402
from hayfind.readers import pages as P     # noqa: E402

import _scanners as SC                     # noqa: E402

REAL = SC.SCANNER.path                     # what the package runs, resolved before any test patches it
HAVE_GITLEAKS = os.path.isabs(REAL) and os.path.isfile(REAL) and os.access(REAL, os.X_OK)
DATE = "2026-10-01"
WORDS = ("garden", "compost", "river", "lamp", "window", "orange", "table", "kettle", "bridge", "pencil", "cloud",
         "harbor", "meadow", "copper", "violet", "thunder", "basket", "lantern", "pebble", "willow")
STEP = C.WINDOW - C.OVERLAP                # where the second window starts; the first ends at C.WINDOW
LOWER = "abcdefghijkmnopqrsuvwxyz"         # no l or t: a random password never holds "null", "true" or "false"
KEY_CHARS = "ABCDEFGHIJKMNOPQRSTUVWXYZ234567"


def rnd(n, alphabet):
    return "".join(secrets.choice(alphabet) for _ in range(n))


def mkdtemp(prefix):
    return Path(os.path.realpath(tempfile.mkdtemp(prefix=prefix, dir="/tmp")))


def prose(n, seed):
    """n characters of lines of invented words (no digit, no card word), no line break at either end."""
    rng = random.Random(seed)
    out, size = [], 0
    while size < n + 200:
        line = " ".join(rng.choice(WORDS) for _ in range(rng.randint(4, 14)))
        out.append(line)
        size += len(line) + 1
    return "\n".join(out)[:n].strip().replace("\n\n", "\n") + "."


def card_number(luhn=True):
    """An invented 16-digit number with a card prefix (4), passing the Luhn check, or failing it."""
    d = "4" + rnd(14, string.digits)
    for c in string.digits:
        if X._luhn(d + c) == luhn:
            return d + c


def grouped(number, sep):
    return sep.join(number[i:i + 4] for i in range(0, 16, 4))


def access_key():
    """An invented cloud access key id of the shape gitleaks' aws-access-token reads, its prefix made at run time."""
    return "AK" + "IA" + rnd(16, KEY_CHARS)


def app_password():
    return " ".join(rnd(4, LOWER) for _ in range(4))


# ------------------------------------------------------------------ the four readers' chunk layouts

def file_doc(body, name):
    rel = "notes/%s.md" % name
    return C.Doc(doc_id="file:" + rel, source="file", title=name, date=DATE, date_last=DATE, path=rel,
                 content_hash=C.sha256_text(body), source_key="1", chunks=F.chunks_for(rel, "md", body, None, DATE),
                 born=zoned(DATE + "T00:00:00"))


def note_doc(body, name):
    """The layout the notes reader builds: its header line (the note's name, folder and date), then each window."""
    head = "Note: %s · %s · %s" % (name, "Notes", DATE)
    return C.Doc(doc_id="note:%s-0000-4500-8B0C-8A75FB1A4240" % name[:8].upper().ljust(8, "0"), source="note",
                 title=name, date=DATE, date_last=DATE, path="", content_hash=C.sha256_text(body), source_key="1",
                 chunks=[C.ChunkIn(i, "%s\n%s" % (head, piece), DATE) for i, piece in enumerate(C.windows(body))],
                 extra={"folder": "Notes"}, born=zoned(DATE + "T00:00:00"))


def page_doc(body, name):
    url = "https://example.com/%s" % name
    return C.Doc(doc_id="page:" + url, source="page", title=name, date=DATE, date_last=DATE, path=url,
                 content_hash=C.sha256_text(body), source_key="1", chunks=P.page_chunks(name, url, body, DATE),
                 born=zoned(DATE + "T00:00:00"))


def convo_doc(body, name):
    """The conversations reader's own build_doc over one exchange whose reply is body."""
    s = types.SimpleNamespace(custom=name, ai=None, cwd=None, files={}, links={},
                              exchanges=[{"ts": DATE + "T10:00:00Z", "owner": "where did we put it?",
                                          "claude": [body]}])
    st = types.SimpleNamespace(st_mtime=1.0e9, st_mtime_ns=10 ** 18, st_size=len(body), st_birthtime=1.0e9)
    sid = "%s-2222-43de-8bfa-aa0514d4157d" % name[:8].lower().ljust(8, "0")
    return V.build_doc("-p/%s.jsonl" % sid, s, st)


READERS = (("files", file_doc), ("notes", note_doc), ("pages", page_doc), ("conversations", convo_doc))


def head_of(doc):
    return doc.chunks[0].text.split("\n", 1)[0] + "\n"


def window_body(doc):
    """The text the document's windows were cut from: the first chunk's window and each later one's part after the
    overlap (every chunk here is its header line, then its window)."""
    head = head_of(doc)
    out = doc.chunks[0].text[len(head):]
    for ch in doc.chunks[1:]:
        assert ch.text.startswith(head)
        out += ch.text[len(head) + C.OVERLAP:]
    return out


def placed(make, name, before, secret, at, seed=19):
    """make's document whose windowed text is prose, a line break, `before`, then secret from character `at` on, then
    a line break and prose. A reader that puts text of its own before the body moves the secret: the prose before it
    is shortened by as much."""
    shift = 0
    for _ in range(3):
        n = at - len(before) - shift
        text = prose(n - 1, seed)[:n - 1].ljust(n - 1, "x") + "\n" + before + secret + "\n" + prose(6000, seed + 1)
        doc = make(text, name)
        got = window_body(doc).index(secret)
        if got == at:
            return doc
        shift += got - at
    raise AssertionError("the secret didn't land at %d in %s" % (at, name))


class Staging(object):
    def setUp(self):
        self.staging = mkdtemp("hf-wv-st-")
        self.addCleanup(shutil.rmtree, str(self.staging), True)

    def assert_nothing_staged(self):
        self.assertEqual(list(self.staging.glob("scan-*")), [], "scan_and_redact left staged text behind")


class TestSpread(unittest.TestCase):
    """Three chunks of one text: a header of h characters, then windows starting 0, STEP and 2 * STEP into it."""
    H = 10

    def members(self, n=3):
        return tuple((i, i * STEP, C.WINDOW, self.H) for i in range(n))

    def test_a_finding_in_an_overlap_goes_onto_the_chunk_beside_it(self):
        h = self.H
        got = X._spread(self.members(), {1: [(h + 5, h + 25, "r")]})        # 5 to 25 into the second window
        self.assertEqual(got, {0: [(h + STEP + 5, h + STEP + 25, "r")]})
        got = X._spread(self.members(), {0: [(h + C.WINDOW - 4, h + C.WINDOW, "r")]})   # the first window's end
        self.assertEqual(got, {1: [(h + C.OVERLAP - 4, h + C.OVERLAP, "r")]})

    def test_a_finding_across_an_edge_goes_on_as_the_part_each_chunk_holds(self):
        h = self.H
        got = X._spread(self.members(), {0: [(h + STEP - 7, h + STEP + 9, "r")]})       # across the second's start
        self.assertEqual(got, {1: [(h, h + 9, "r")]})
        got = X._spread(self.members(), {1: [(h + C.OVERLAP - 3, h + C.OVERLAP + 12, "r")]})   # the first's end
        self.assertEqual(got, {0: [(h + C.WINDOW - 3, h + C.WINDOW, "r")]})

    def test_a_finding_no_other_chunk_holds_stays_where_it_is(self):
        h = self.H
        self.assertEqual(X._spread(self.members(), {1: [(h + 1000, h + 1040, "r")]}), {})

    def test_a_finding_in_the_header_goes_onto_every_header(self):
        got = X._spread(self.members(), {2: [(2, 7, "r")]})
        self.assertEqual(got, {0: [(2, 7, "r")], 1: [(2, 7, "r")]})
        h = self.H
        got = X._spread(self.members(), {1: [(h - 2, h + 3, "r")]})          # header and the window's first three
        self.assertEqual(got, {0: [(h - 2, h, "r"), (h + STEP, h + STEP + 3, "r")], 2: [(h - 2, h, "r")]})

    def test_the_card_rule_reads_the_text_the_windows_were_cut_from(self):
        """A card number across the second window's start, its card word only in the first window: no chunk alone
        shows the rule a match, the joined text does, and both chunks get the part they hold."""
        number = card_number()
        body = prose(STEP - 15, 1)[:STEP - 15].ljust(STEP - 15, "x") + " paid by card " + number + " " + prose(4000, 2)
        at = body.index(number)
        self.assertEqual(at, STEP - 1)
        head = "Note: n · Notes · %s\n" % DATE
        texts = [head + w for w in C.windows(body)]
        self.assertEqual(X.redact_cards(texts[0], ())[1], 1)            # the first chunk alone: whole, its word
        self.assertNotIn(number, texts[1])
        self.assertEqual(X.redact_cards(texts[1], ())[1], 0)            # the second chunk alone: 15 digits
        got = X._card_findings(texts, [list(range(len(texts)))], [()])
        h = len(head)
        self.assertEqual(got[0], [(h + at, h + at + 16, X.CARD_RULE)])
        self.assertEqual(got[1], [(h, h + 15, X.CARD_RULE)])
        self.assertNotIn(2, got)


@unittest.skipUnless(HAVE_GITLEAKS, "the secret scan needs gitleaks")
class TestCardNumbersAcrossCuts(Staging, unittest.TestCase):
    def build(self):
        """[(label, doc, number as written)]: for each reader, a card number whole in the overlap with its card word
        only before the second window; across the second window's start; with six digits after it; across the first
        window's end with its card word after it; in groups of four in the overlap; with hyphens across the second
        window's start."""
        cases = []
        for reader, make in READERS:
            for n, (before, at, sep, after) in enumerate((
                    ("paid by card ", STEP + 1, "", ""),
                    ("paid by card ", STEP - 1, "", ""),
                    ("paid by card ", STEP - 10, "", ""),
                    ("paid ", C.WINDOW - 5, "", " with the card."),
                    ("paid by card ", STEP + 1, " ", ""),
                    ("paid by card ", STEP - 3, "-", ""))):
                number = card_number()
                shown = grouped(number, sep) if sep else number
                doc = placed(make, "%s-n%d" % (reader, n), before, shown + after, at)
                cases.append(("%s %d" % (reader, n), doc, shown))
        return cases

    def check(self, cases):
        """Every document kept, no chunk withheld, and no digit left in any stored chunk's window (the prose holds
        none, so every digit there is the number's)."""
        kept, stats = X.redact_docs([d for _l, d, _s in cases], self.staging)
        self.assertEqual([d.doc_id for d in kept], [d.doc_id for _l, d, _s in cases])
        for (label, doc, shown), got in zip(cases, kept):
            with self.subTest(case=label):
                head = head_of(doc)
                for ch in got.chunks:
                    self.assertNotEqual(ch.text, X.withheld_line(doc), "a chunk was withheld")
                    self.assertTrue(ch.text.startswith(head), ch.seq)
                    self.assertEqual(re.findall("[0-9]", ch.text[len(head):]), [], "chunk %d keeps digits" % ch.seq)
                for orig, ch in zip(doc.chunks, got.chunks):
                    if re.search("[0-9]", orig.text[len(head):]):
                        self.assertIn("[redacted: %s]" % X.CARD_RULE, ch.text, ch.seq)
        self.assertEqual(stats["chunks_withheld"], 0)
        self.assert_nothing_staged()
        return kept, stats

    def test_a_card_number_a_cut_splits_or_keeps_from_its_word_leaves_no_digit(self):
        cases = self.build()
        for label, doc, shown in cases:
            body = window_body(doc)
            at = body.index(shown)
            held = [ch.seq for ch in doc.chunks if shown in ch.text]
            near = body[max(0, at - 40):at + len(shown) + 40].lower()
            self.assertIn("card", near, label)
            alone = [X.redact_cards(ch.text[len(head_of(doc)):], ())[1] for ch in doc.chunks]
            self.assertLess(sum(alone), sum(1 for ch in doc.chunks if re.search("[0-9]", ch.text[len(head_of(doc)):])),
                            "%s: some chunk alone misses its part (the case this test is for)" % label)
            self.assertTrue(held, label)
        self.check(cases)

    def test_a_card_word_only_in_the_header(self):
        """A note named for a card: its header sits just before each window, so the chunk whose window starts just
        before the number reads the word; the chunk before holds the number far from its header and reads none."""
        number = card_number()
        doc = placed(note_doc, "card-ledger", "sum ", number, STEP + 4)
        body = window_body(doc)
        self.assertNotIn("card", body.lower())
        self.assertEqual([ch.seq for ch in doc.chunks if number in ch.text], [0, 1])
        self.assertEqual(X.redact_cards(doc.chunks[1].text, ())[1], 1)
        self.assertEqual(X.redact_cards(doc.chunks[0].text, ())[1], 0)
        self.check([("header", doc, number)])

    def test_the_card_pass_after_the_scan_redacts_the_chunk_beside_it(self):
        """A number whose card word is about 90 characters before it, a token between them: the card rule on the
        text as written finds no card. The card pass after the scan reads each redacted chunk, for a number a
        redaction brought within 40 characters of its word: the first chunk, which holds the word and the whole
        token, shows it, and it is redacted there and in the chunk beside it, whose window starts inside the token
        and has no word near it."""
        number = card_number()
        header = base64.urlsafe_b64encode(b'{"alg":"RS256","typ":"JWT"}').decode("ascii").rstrip("=")
        letters = re.sub("[aeAE]", "", string.ascii_letters)     # so no card word comes up by chance
        token = header + ".ey" + rnd(24, letters) + "." + rnd(24, letters)
        doc = placed(note_doc, "token-then-number", "paid by card " + token + " ", number, STEP + 85)
        body = window_body(doc)
        self.assertEqual(X.redact_cards(body, ())[1], 0)
        self.assertGreater(body.index(number) - body.index(" card ") - len(" card "), 40)
        self.assertLess(body.index(token), STEP)
        self.assertEqual([ch.seq for ch in doc.chunks if number in ch.text], [0, 1])
        kept, stats = X.redact_docs([doc], self.staging)
        got = kept[0].chunks
        self.assertEqual([token[-20:] in ch.text for ch in got], [False] * len(got))
        self.assertNotIn(number, got[0].text)
        self.assertIn(X.CARD_RULE, got[0].text)
        self.assertNotIn(number, got[1].text)
        self.assertIn(X.CARD_RULE, got[1].text)
        self.assertEqual(stats["chunks_withheld"], 0)
        self.assert_nothing_staged()

    def test_a_number_that_fails_the_card_checks_is_stored_as_it_is(self):
        docs = [placed(make, "%s-plain" % reader, "paid by card ", card_number(luhn=False), STEP - 1)
                for reader, make in READERS]
        kept, stats = X.redact_docs(docs, self.staging)
        self.assertEqual([[ch.text for ch in d.chunks] for d in kept], [[ch.text for ch in d.chunks] for d in docs])
        self.assertEqual(stats["redactions"], 0)
        self.assert_nothing_staged()


@unittest.skipUnless(HAVE_GITLEAKS, "the secret scan needs gitleaks")
class TestWindowEdges(Staging, unittest.TestCase):
    def check(self, cases):
        kept, stats = X.redact_docs([d for _l, d, _s in cases], self.staging)
        self.assertEqual(stats["chunks_withheld"], 0)
        for (label, doc, secret), got in zip(cases, kept):
            with self.subTest(case=label):
                held = [ch.seq for ch in doc.chunks if secret in ch.text]
                self.assertGreaterEqual(len(held), 2, "the case needs the secret whole in two chunks")
                for ch in got.chunks:
                    self.assertNotIn(secret, ch.text, ch.seq)
                    self.assertNotIn(secret[:9], ch.text, ch.seq)
                    self.assertNotIn(secret[-9:], ch.text, ch.seq)
        self.assert_nothing_staged()
        return kept, stats

    def test_an_app_password_whose_words_are_only_in_the_header(self):
        """The words name the note, so they are in every chunk's header: the chunk whose window starts just before
        the password reads them within 100 characters; the chunk before holds the password mid-sentence, far from
        its header."""
        pw = app_password()
        doc = placed(note_doc, "app-password-mail", "then use ", pw + " to sign in to the mail on the desk", STEP + 2)
        self.assertNotIn("app password", window_body(doc).lower())
        self.assertNotIn("app-password", window_body(doc).lower())
        self.check([("header words", doc, pw)])

    def test_a_key_only_a_windows_start_sets_apart(self):
        """An access key glued to the letters before it, the second window starting at the key: that chunk reads a
        word boundary before it (its header's line break), the text and the chunk before don't."""
        cases = []
        for reader, make in READERS:
            key = access_key()
            cases.append((reader, placed(make, "%s-start" % reader, "ref", key, STEP), key))
        self.check(cases)

    def test_a_key_only_a_windows_end_sets_apart(self):
        """An access key followed by more key letters, the first window ending right after the key: that chunk
        reads a word boundary after it, the text and the chunk after don't."""
        cases = []
        for reader, make in READERS:
            key = access_key()
            cases.append((reader, placed(make, "%s-end" % reader, " ", key + "QQQQ", C.WINDOW - 20), key))
        self.check(cases)


if __name__ == "__main__":
    unittest.main()
