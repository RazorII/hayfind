"""test_s_scan_edges.py: four places where one view of a document redacted a secret and another stored it.

    scripts/run-tests.sh test_s_scan_edges

TestUrlSecondQuestionMark, without gitleaks: a credential named right after a second ? in a link's query or fragment
belongs to the value of the parameter before it, so redact.redact_url read its name as part of that value and kept it,
where the chunk rule (ls-url-credential) takes it at that ?. redact_url now redacts it there, and after a second # in
a fragment, when its value is one the chunk rule takes (four characters or more), so a link's key no longer carries it
and the page fetcher refuses the link; a ? in an ordinary value, or a shorter value, changes nothing.

TestMetaCardRule, without gitleaks: the card rule read a document's title and extra strings, never its links or its
session-file paths, so a card number after a card word in a link's query was stored in the link while the same text in
a chunk was redacted. It now reads every link and session-file path too, and a card number in the document's own
path (also its id) refuses the document, as any finding there does. A number that fails the card checks, or has no
card word near it, is kept. TestTitleCardFromChunks, with gitleaks: a note titled with a card number in a folder
named for cards had it redacted in every chunk's header (the folder's name is the card word there) but stored in its
title; a number the card rule finds in a document's chunks is now redacted in its title, extra strings, links and
session-file paths too.

TestCardPassBesideAChunk, with gitleaks: the card pass after the scan, for a number a redaction brought within 40
characters of its card word, read each chunk alone, so the chunk beside it, which holds the same number in the
overlap, stored it. It now puts what it finds on every chunk of the text holding a part of it, as the scan does. It
reads each chunk once, as the scan left it, as it always did: a number near only a mark it made itself stays, in every
chunk holding it.

TestWordsAcrossSections, with gitleaks: a reader that splits a text at its headings keeps each section's chunks
apart, so a card word or an app password's words ending one section, or in a heading the reader puts in no chunk
(under 40 characters, right before another heading), were never near the secret under the next heading. A document's
chunks are now scanned joined across their sections, with those headings in their places (Doc.gaps), as well, past
96,000 bytes in stretches around each join; a joined text gitleaks didn't read withholds its chunks.
TestReadersHandTheScanWhatTheyDrop, without gitleaks: the files and pages readers give each such heading with the seq
of the chunk it comes before, and their chunks are as before.
TestKeptDocsCarryNoGaps, with gitleaks: the Docs redact_docs returns carried those headings' text still, a secret
in one included; they now carry none.
TestFoundTextInTitleAndHeaders, with gitleaks: the files reader also takes the first heading as the title, and each
chunk's header line names the heading it is under. A secret the scan finds in such a heading only with the section
before it is redacted in the chunk whose text holds the heading; the title, its copy in a header line or an extra
string, and the path are left as they are, and the document is kept: a finding's text is never looked for in the path
or the title, which may hold it as ordinary words (test_s_scan_reach), and the meta item's own scan judges both.
TestThePathWhenTheMetaIsWithheld, without gitleaks (a stand-in scan): a document whose meta item no slicing is safe
for is kept with its meta withheld when its path line is clean, and its path, also its id, was kept then even when
it held a card number its chunks showed. Such a document is now refused; one whose path holds only a finding's text
from its chunks is kept, as with a clean path.

TestOrdinaryText: ordinary sectioned text with card words, dates, short numbers and numbers that fail Luhn is stored
as it is, with short headings too, and so is a card number with no card word in either section, one whose word a
short heading keeps more than 40 characters away, and a card-shaped number near only a mark the card pass after the
scan made.

The classes that run gitleaks skip without it, as the other gitleaks tests do. The texts are invented and the numbers
and passwords random: never a real secret.

stdlib only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import base64
import collections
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
from unittest import mock

from _harness import require_temp_home, temp_tree, zoned  # noqa: E402

_T = temp_tree("hf-se-")         # a temp tree for every folder, unless the runner gave one
os.environ.setdefault("HAYFIND_FAKE_MODELS", "1")
os.environ.setdefault("HAYFIND_DRY_MAIL", "1")
require_temp_home("test_s_scan_edges")

from hayfind import common as C            # noqa: E402
from hayfind import fetch                  # noqa: E402
from hayfind import redact as X            # noqa: E402
from hayfind.readers import convo as V     # noqa: E402
from hayfind.readers import files as F     # noqa: E402
from hayfind.readers import pages as P     # noqa: E402
import _reader_process as RP               # noqa: E402

import _scanners as SC                     # noqa: E402

REAL = SC.SCANNER.path                     # what the package runs, resolved before any test patches it
HAVE_GITLEAKS = os.path.isabs(REAL) and os.path.isfile(REAL) and os.access(REAL, os.X_OK)
DATE = "2026-10-01"
WORDS = ("garden", "compost", "river", "lamp", "window", "orange", "table", "kettle", "bridge", "pencil", "cloud",
         "harbor", "meadow", "copper", "violet", "thunder", "basket", "lantern", "pebble", "willow")
STEP = C.WINDOW - C.OVERLAP                # where the second window starts; the first ends at C.WINDOW
LOWER = "abcdefghijkmnopqrsuvwxyz"         # no l or t: a random password never holds "null", "true" or "false"
MARK = "[redacted: %s]" % X.CARD_RULE
CARD_MARK = r"\[redacted: (?:[^\]]*\+)?%s(?:\+[^\]]*)?\]" % X.CARD_RULE    # alone, or merged with a mark beside it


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


def card_number(luhn=True, first="4"):
    """An invented 16-digit number with a card prefix, passing the Luhn check, or failing it."""
    d = first + rnd(15 - len(first), string.digits)
    for c in string.digits:
        if X._luhn(d + c) == luhn:
            return d + c


def grouped(number, sep=" "):
    return sep.join(number[i:i + 4] for i in range(0, 16, 4))


def app_password():
    return " ".join(rnd(4, LOWER) for _ in range(4))


def file_doc(body, name, folder="notes"):
    rel = "%s/%s.md" % (folder, name)
    return C.Doc(doc_id="file:" + rel, source="file", title=name, date=DATE, date_last=DATE, path=rel,
                 content_hash=C.sha256_text(body), source_key="1", chunks=F.chunks_for(rel, "md", body, None, DATE),
                 born=zoned(DATE + "T00:00:00"))


def note_doc(body, name, folder="Notes", title=None):
    """The layout the notes reader builds: its header line (the note's name, folder and date), then each window."""
    title = name if title is None else title
    head = "Note: %s · %s · %s" % (title, folder, DATE)
    return C.Doc(doc_id="note:%s-0000-4500-8B0C-8A75FB1A4240" % name[:8].upper().ljust(8, "0"), source="note",
                 title=title, date=DATE, date_last=DATE, path="", content_hash=C.sha256_text(body), source_key="1",
                 chunks=[C.ChunkIn(i, "%s\n%s" % (head, piece), DATE) for i, piece in enumerate(C.windows(body))],
                 extra={"folder": folder}, born=zoned(DATE + "T00:00:00"))


def page_doc(body, name):
    url = "https://example.com/%s" % name
    return C.Doc(doc_id="page:" + url, source="page", title=name, date=DATE, date_last=DATE, path=url,
                 content_hash=C.sha256_text(body), source_key="1", chunks=P.page_chunks(name, url, body, DATE),
                 born=zoned(DATE + "T00:00:00"))


def convo_doc(body, name, links=(), files=()):
    """The conversations reader's own build_doc over one exchange whose reply is body, with links and session files."""
    s = types.SimpleNamespace(custom=name, ai=None, cwd=None,
                              files={(p, "read"): (DATE + "T10:00:00Z", 1) for p in files},
                              links={(u, "reply"): DATE + "T10:00:00Z" for u in links},
                              exchanges=[{"ts": DATE + "T10:00:00Z", "owner": "where did we put it?",
                                          "claude": [body]}])
    st = types.SimpleNamespace(st_mtime=1.0e9, st_mtime_ns=10 ** 18, st_size=len(body), st_birthtime=1.0e9)
    sid = "%s-2222-43de-8bfa-aa0514d4157d" % name[:8].lower().ljust(8, "0")
    return V.build_doc("-p/%s.jsonl" % sid, s, st)


def read_file(test, rel, body):
    """The files reader's own Doc (read_doc) for a file at rel holding body, in a temp folder."""
    d = mkdtemp("hf-se-f-")
    test.addCleanup(shutil.rmtree, str(d), True)
    p = d / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(body, encoding="utf-8")
    ctx = C.ScanCtx(full=True, known={}, stats=collections.Counter(), staging=d / "staging")
    with mock.patch.object(C, "ROOTS", dict(C.ROOTS, file=[d])):     # the temp folder as the files reader's root
        return F.read_doc(str(p), rel, os.stat(str(p)), ctx)


def read_page(test, name, body):
    """The pages reader's own Doc (_one) for a snapshot of a page at https://example.com/<name> holding body."""
    C.P.snap.mkdir(parents=True, exist_ok=True)
    snap = "se-%s.md" % name
    (C.P.snap / snap).write_text("---\ntitle: %s\n---\n%s" % (name, body), encoding="utf-8")
    test.addCleanup(lambda: (C.P.snap / snap).unlink())
    url = "https://example.com/%s" % name
    ctx = C.ScanCtx(full=True, known={}, stats=collections.Counter(), staging=mkdtemp("hf-se-p-"))
    test.addCleanup(shutil.rmtree, str(ctx.staging), True)
    return P._one(ctx, (url, url, snap, DATE + "T10:00:00Z", "link", None, DATE + "T10:00:00Z"), {}, {})


def head_of(doc):
    return doc.chunks[0].text.split("\n", 1)[0] + "\n"


def window_body(doc):
    """The text the document's windows were cut from (every chunk here is its header line, then its window)."""
    head = head_of(doc)
    out = doc.chunks[0].text[len(head):]
    for ch in doc.chunks[1:]:
        assert ch.text.startswith(head)
        out += ch.text[len(head) + C.OVERLAP:]
    return out


def placed(make, name, before, secret, at, seed=19):
    """make's document whose windowed text is prose, a line break, `before`, then secret from character `at` on, then
    a line break and prose."""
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


def digits_of(s):
    return re.sub("[^0-9]", "", s)


class Staging(object):
    def setUp(self):
        self.staging = mkdtemp("hf-se-st-")
        self.addCleanup(shutil.rmtree, str(self.staging), True)

    def assert_nothing_staged(self):
        self.assertEqual(list(self.staging.glob("scan-*")), [], "scan_and_redact left staged text behind")


# ------------------------------------------------------------------ a credential after a second ?

class TestUrlSecondQuestionMark(unittest.TestCase):
    PW = "Tr0ub4dorHorse9"

    def test_a_password_after_a_second_question_mark(self):
        url = "https://app.example.com/cb?x=1?password=" + self.PW
        got, had = X.redact_url(url)
        self.assertTrue(had)
        self.assertNotIn(self.PW, got)
        self.assertEqual(got, "https://app.example.com/cb?x=1?password=[redacted]")

    def test_it_starts_where_the_chunk_rule_starts(self):
        url = "https://app.example.com/cb?x=1?password=" + self.PW
        spans = X._url_credential_spans(url)
        self.assertEqual([s for s, _e in spans], [url.index("?password=")])
        got, _had = X.redact_url(url)
        self.assertEqual(got[:url.index("?password=") + len("?password=")], url[:url.index("=" + self.PW) + 1])

    def test_a_token_in_a_link_inside_a_value(self):
        tok = rnd(24, string.ascii_letters + string.digits)
        url = "https://login.example.com/start?continue=https://app.example.com/cb?access_token=" + tok
        got, had = X.redact_url(url)
        self.assertTrue(had)
        self.assertNotIn(tok, got)
        self.assertTrue(got.endswith("?access_token=[redacted]"), got)

    def test_an_exact_name_after_a_question_mark_at_the_query_start(self):
        sig = rnd(20, string.ascii_letters + string.digits)
        got, had = X.redact_url("https://cdn.example.com/f.bin??sig=" + sig)
        self.assertTrue(had)
        self.assertNotIn(sig, got)

    def test_in_a_fragment(self):
        tok = rnd(20, string.ascii_letters + string.digits)
        got, had = X.redact_url("https://app.example.com/#a=1?token=" + tok)
        self.assertTrue(had)
        self.assertNotIn(tok, got)

    def test_after_a_second_hash_in_a_fragment(self):
        tok = rnd(20, string.ascii_letters + string.digits)
        url = "https://app.example.com/cb?x=1#y=2#access_token=" + tok
        self.assertEqual([s for s, _e in X._url_credential_spans(url)], [url.index("#access_token=")])
        got, had = X.redact_url(url)
        self.assertTrue(had)
        self.assertNotIn(tok, got)
        self.assertEqual(got, "https://app.example.com/cb?x=1#y=2#access_token=[redacted]")

    def test_a_value_the_chunk_rule_doesnt_take_stays(self):
        """After a ? or # inside a value, a credential's name is redacted only with a value the chunk rule takes (four
        characters or more of a URL value): shorter, the link, its key and the fetcher are as before."""
        for url in ("https://app.example.com/cb?x=1?code=ab", "https://app.example.com/#a=1#key=xyz",
                    "https://app.example.com/cb?x=1?token=[ab]"):
            with self.subTest(url=url):
                self.assertEqual(X._url_credential_spans(url), [])
                self.assertEqual(X.redact_url(url), (url, False))
                self.assertIsNone(fetch.skip_reason(url))

    def test_the_key_and_the_fetcher(self):
        url = "https://app.example.com/cb?x=1?password=" + self.PW
        self.assertNotIn(self.PW, C.normalize_url(url))
        self.assertEqual(fetch.skip_reason(url), "credentials")

    def test_an_ordinary_question_mark_changes_nothing(self):
        for url in ("https://search.example.com/q?text=what?next=home",
                    "https://search.example.com/q?text=why?&page=2",
                    "https://forum.example.com/t?id=12?sort=new#top",
                    "https://app.example.com/a?b=c?d",
                    "https://app.example.com/p?x=1?keyboard=us",
                    "https://app.example.com/p?ref=a?password=",
                    "https://app.example.com/#a=1#ref=main"):
            with self.subTest(url=url):
                self.assertEqual(X.redact_url(url), (url, False))

    def test_the_first_value_still_comes_first(self):
        tok = rnd(20, string.ascii_letters + string.digits)
        url = "https://app.example.com/cb?token=%s?password=other" % tok
        got, had = X.redact_url(url)
        self.assertTrue(had)
        self.assertEqual(got, "https://app.example.com/cb?token=[redacted]")


# ------------------------------------------------------------------ the card rule over links and paths

class TestMetaCardRule(unittest.TestCase):
    def test_a_card_number_in_a_link(self):
        number = card_number()
        link = "https://shop.example.com/pay?cardnumber=%s&exp=1227" % number
        doc = convo_doc("Paid at the shop, the receipt is in the folder.", "linkcard", links=[link])
        self.assertEqual(len(doc.links), 1)
        got, withheld = X._apply_meta(doc, X.meta_item(doc))
        self.assertFalse(withheld)
        self.assertNotIn(number, got.links[0].url_norm)
        self.assertIn(MARK, got.links[0].url_norm)

    def test_a_card_number_in_a_session_file_path(self):
        number = card_number()
        path = "/tmp/payments/card %s.txt" % grouped(number)
        doc = convo_doc("Read the payment file.", "filecard", files=[path])
        self.assertEqual(len(doc.files), 1)
        got, _w = X._apply_meta(doc, X.meta_item(doc))
        self.assertNotIn(grouped(number), got.files[0].path)
        self.assertIn(MARK, got.files[0].path)

    def test_a_card_number_in_the_documents_own_path_refuses_it(self):
        number = card_number()
        doc = file_doc("Nothing in here but " + prose(300, 3), number, folder="cards")
        self.assertEqual(X._apply_meta(doc, X.meta_item(doc)), (None, False))
        self.assertIsNone(X.apply_meta(doc, X.meta_item(doc), 0))

    def test_numbers_that_arent_cards_stay(self):
        bad = card_number(luhn=False)
        far = card_number()
        links = ["https://shop.example.com/pay?cardnumber=%s&exp=1227" % bad,
                 "https://shop.example.com/orders/%s?view=full" % far,
                 "https://shop.example.com/card?id=12345&qty=4"]
        files = ["/tmp/cards/%s.txt" % bad, "/tmp/orders/%s.txt" % far]
        doc = convo_doc("An order without a card.", "nocards", links=links, files=files)
        got, _w = X._apply_meta(doc, X.meta_item(doc))
        self.assertEqual([l.url_norm for l in got.links], [l.url_norm for l in doc.links])
        self.assertEqual([f.path for f in got.files], [f.path for f in doc.files])
        plain = file_doc("Nothing here " + prose(300, 4), "order-%s" % far, folder="receipts")
        self.assertEqual(X._apply_meta(plain, X.meta_item(plain))[0].path, plain.path)

    def test_a_number_a_chunk_judged_a_card_is_redacted_in_the_title(self):
        number = card_number()
        doc = note_doc("sum " + prose(400, 5), "ledger", folder="Cards", title=grouped(number))
        got, _w = X._apply_meta(doc, X.meta_item(doc), {number})
        self.assertNotIn(grouped(number), got.title)
        self.assertIn(MARK, got.title)
        other = card_number()
        got, _w = X._apply_meta(doc, X.meta_item(doc), {other})
        self.assertEqual(got.title, doc.title)


@unittest.skipUnless(HAVE_GITLEAKS, "the secret scan needs gitleaks")
class TestTitleCardFromChunks(Staging, unittest.TestCase):
    def test_a_note_titled_with_a_card_number_in_a_card_folder(self):
        number = card_number()
        title = grouped(number)
        doc = note_doc("sum of the month " + prose(400, 60), "titled", folder="Cards", title=title)
        self.assertEqual(X.redact_cards(doc.title, ())[1], 0)
        self.assertEqual(X.redact_cards(doc.chunks[0].text, ())[1], 1)
        kept, _stats = X.redact_docs([doc], self.staging)
        self.assertEqual(len(kept), 1)
        self.assertNotIn(title, kept[0].title)
        self.assertNotIn(number, kept[0].title)
        self.assertIn(MARK, kept[0].title)
        for ch in kept[0].chunks:
            self.assertNotIn(title, ch.text)
        self.assert_nothing_staged()

    def test_a_link_and_its_number_in_the_reply(self):
        number = card_number()
        link = "https://shop.example.com/pay?cardnumber=%s&exp=1227" % number
        doc = convo_doc("Opened %s to pay." % link, "replylink", links=[link])
        kept, _stats = X.redact_docs([doc], self.staging)
        self.assertNotIn(number, kept[0].links[0].url_norm)
        for ch in kept[0].chunks:
            self.assertNotIn(number, ch.text)
        self.assert_nothing_staged()


# ------------------------------------------------------------------ the card pass beside a chunk

@unittest.skipUnless(HAVE_GITLEAKS, "the secret scan needs gitleaks")
class TestCardPassBesideAChunk(Staging, unittest.TestCase):
    def token(self):
        header = base64.urlsafe_b64encode(b'{"alg":"RS256","typ":"JWT"}').decode("ascii").rstrip("=")
        letters = re.sub("[aeAE]", "", string.ascii_letters)     # so no card word comes up by chance
        return header + ".ey" + rnd(24, letters) + "." + rnd(24, letters)

    def test_the_number_a_redaction_brings_near_its_word_leaves_both_chunks(self):
        """A number whose card word is about 90 characters before it, a token between them: the card rule on the
        text as written finds no card. Redacting the token brings the word within 40 characters in the first chunk,
        which holds the word, the token and the number; the second chunk's window starts inside the token and holds
        the number, but no word near it. Neither chunk may store it."""
        cases = []
        for name, make in (("notes", note_doc), ("files", file_doc)):
            number = card_number()
            token = self.token()
            doc = placed(make, "token-%s" % name, "paid by card " + token + " ", number, STEP + 85)
            body = window_body(doc)
            self.assertEqual(X.redact_cards(body, ())[1], 0)
            self.assertLess(body.index(token), STEP)
            self.assertEqual([ch.seq for ch in doc.chunks if number in ch.text], [0, 1])
            cases.append((name, doc, number, token))
        kept, stats = X.redact_docs([d for _n, d, _x, _t in cases], self.staging)
        self.assertEqual(stats["chunks_withheld"], 0)
        for (name, doc, number, token), got in zip(cases, kept):
            with self.subTest(reader=name):
                for ch in got.chunks:
                    self.assertNotIn(number, ch.text, ch.seq)
                    self.assertNotIn(token[-20:], ch.text, ch.seq)
                self.assertRegex(got.chunks[0].text, CARD_MARK)
                self.assertRegex(got.chunks[1].text, CARD_MARK)
        self.assert_nothing_staged()

    def test_a_number_the_card_mark_brings_near_leaves_both_chunks(self):
        """Two numbers 25 characters apart, a card word only before the first, the first ending where the second
        window starts: the second is a card only once the first is redacted (its mark holds the word), in the first
        chunk, and it sits in the overlap, whole in both chunks; the second chunk holds no part of the first."""
        first, second = card_number(), card_number(first="51")
        gap = " and then " + "x" * 14 + " "
        doc = placed(note_doc, "two-numbers", "paid by card " + first + gap, second, STEP + 25)
        body = window_body(doc)
        self.assertEqual(X.redact_cards(body, ())[1], 1)
        self.assertEqual([ch.seq for ch in doc.chunks if second in ch.text], [0, 1])
        kept, stats = X.redact_docs([doc], self.staging)
        self.assertEqual(stats["chunks_withheld"], 0)
        for ch in kept[0].chunks:
            self.assertNotIn(first, ch.text, ch.seq)
            self.assertNotIn(second, ch.text, ch.seq)
        self.assert_nothing_staged()


    def test_one_step_past_a_card_mark_and_every_chunk_agrees(self):
        """Three numbers 26 characters apart, a card word only before the first, 43 characters before the second:
        the scan finds the first, and the pass after it the second, since the first's mark holds the word "card", as
        the card pass after the scan always did. The third is a card only through the second's mark, which the pass
        made itself, so it stays as it was, in every chunk holding it: it starts just after the third window does,
        so the second and third chunks hold it, and the third chunk holds neither of the others."""
        n1, n2, n3 = card_number(), card_number(), card_number()
        gap = " then label " + "x" * 13 + " "
        doc = placed(note_doc, "chainedge", "paid by card " + n1 + gap + n2 + gap, n3, 2 * STEP + 5)
        self.assertEqual(X.redact_cards(window_body(doc), ())[1], 1)
        self.assertEqual([ch.seq for ch in doc.chunks if n3 in ch.text], [1, 2])
        self.assertEqual([ch.seq for ch in doc.chunks if n1 in ch.text or n2 in ch.text], [1])
        kept, stats = X.redact_docs([doc], self.staging)
        self.assertEqual(stats["chunks_withheld"], 0)
        for ch in kept[0].chunks:
            self.assertNotIn(n1, ch.text, ch.seq)
            self.assertNotIn(n2, ch.text, ch.seq)
        self.assertEqual([ch.seq for ch in kept[0].chunks if n3 in ch.text], [1, 2])
        self.assertEqual(stats["redactions." + X.CARD_RULE], 2)
        self.assert_nothing_staged()


# ------------------------------------------------------------------ words and their match in two sections

def sectioned(first, heading, second, seed):
    """A markdown text of two sections: prose then `first` (its last line), and under `heading` the line `second`
    then prose."""
    return (prose(400, seed) + "\n" + first + "\n## " + heading + "\n" + second + "\n" + prose(400, seed + 1))


@unittest.skipUnless(HAVE_GITLEAKS, "the secret scan needs gitleaks")
class TestWordsAcrossSections(Staging, unittest.TestCase):
    def check(self, docs, secrets_):
        kept, stats = X.redact_docs(docs, self.staging)
        self.assertEqual([d.doc_id for d in kept], [d.doc_id for d in docs])
        self.assertEqual(stats["chunks_withheld"], 0)
        for doc, got, secret in zip(docs, kept, secrets_):
            with self.subTest(doc=doc.doc_id):
                self.assertTrue(len(doc.chunks) >= 2 or doc.gaps)      # sections, or a section and a gap
                held = [ch.seq for ch in doc.chunks if secret in ch.text]
                self.assertTrue(held)
                self.assertTrue(all("## " in doc.chunks[i].text for i in held), "the secret isn't under the heading")
                for ch in got.chunks:
                    self.assertNotIn(secret, ch.text, ch.seq)
        self.assert_nothing_staged()
        return kept, stats

    def test_a_card_word_ending_the_section_before(self):
        docs, numbers = [], []
        for n, (make, sep) in enumerate(((file_doc, ""), (file_doc, " "), (page_doc, ""), (page_doc, "-"))):
            number = card_number()
            shown = grouped(number, sep) if sep else number
            text = sectioned("Paid with this card:", "Payment", shown + " expires next year.", 30 + n)
            doc = make(text, "split-%d" % n)
            self.assertEqual(X.redact_cards(text, ())[1], 1)
            self.assertEqual(sum(X.redact_cards(ch.text, ())[1] for ch in doc.chunks), 0)
            docs.append(doc)
            numbers.append(shown)
        self.check(docs, numbers)

    def test_app_password_words_ending_the_section_before(self):
        pw = app_password()
        text = sectioned("Here is the new app password for the mail:", "Mail", pw, 40)
        doc = file_doc(text, "split-mail")
        self.assertNotIn("app password", doc.chunks[-1].text.lower())
        self.assertNotIn("app-password", doc.chunks[-1].text.lower())
        self.check([doc], [pw])

    def test_a_window_run_then_a_section(self):
        """The first section long enough to be cut into windows, the card word at its end, the number under the
        next heading."""
        number = card_number()
        text = prose(5000, 50) + "\nPaid with this card:\n## Payment\n" + number + " expires.\n" + prose(400, 51)
        doc = file_doc(text, "long-then-short")
        self.assertGreaterEqual(len(doc.chunks), 3)
        self.check([doc], [number])


    def test_a_card_word_in_a_heading_too_short_to_be_a_chunk(self):
        """A heading of under 40 characters right before another heading is a block the readers put in no chunk
        (common.heading_chunks drops it): its card word was read nowhere near the number under the next heading."""
        docs, numbers = [], []
        for n, (read, sep, first) in enumerate(((read_file, "", False), (read_file, " ", False),
                                                (read_file, "", True), (read_page, "-", False))):
            number = card_number()
            shown = grouped(number, sep) if sep else number
            under = "## Credit card\n### Payment\n" + shown + " expires next year, paid in full at the shop.\n"
            text = (under if first else prose(400, 110 + n) + "\n" + under) + prose(400, 120 + n)
            doc = read(self, "notes/short-%d.md" % n if read is read_file else "short-%d" % n, text)
            self.assertEqual(X.redact_cards(text, ())[1], 1)
            self.assertEqual(sum(X.redact_cards(ch.text, ())[1] for ch in doc.chunks), 0)
            self.assertFalse([ch.seq for ch in doc.chunks if "Credit card" in ch.text])
            docs.append(doc)
            numbers.append(shown)
        self.check(docs, numbers)

    def test_app_password_words_in_a_heading_too_short_to_be_a_chunk(self):
        pw = app_password()
        text = prose(400, 130) + "\n## App password\n### Mail\n" + pw + " is the one for the laptop mail client.\n" \
            + prose(400, 131)
        doc = read_file(self, "notes/short-mail.md", text)
        self.assertFalse([ch.seq for ch in doc.chunks if "app password" in ch.text.lower()])
        self.check([doc], [pw])

    def test_long_texts_across_a_heading(self):
        """Over 96,000 bytes, a document's sections are read joined in stretches around each join: the app password's
        words ending one section, and in a heading too short to be a chunk, with the password under the next."""
        pw1, pw2 = app_password(), app_password()
        a = prose(110000, 140) + "\nHere is the new app password for the mail:\n## Mail\n" + pw1 + "\n" \
            + prose(110000, 141)
        b = prose(110000, 142) + "\n## App password\n### Mail\n" + pw2 + " is the one for the laptop mail client.\n" \
            + prose(110000, 143)
        docs = [read_file(self, "notes/long-mail.md", a), read_file(self, "notes/long-short.md", b)]
        for text in (a, b):
            self.assertGreater(len(text.encode("utf-8")), X.SLICE_BYTES)
        self.check(docs, [pw1, pw2])

    def test_a_document_seam_gitleaks_did_not_read_withholds_its_chunks(self):
        pw = app_password()
        doc = file_doc(sectioned("Here is the new app password for the mail:", "Mail", pw, 150), "unread-sections")
        self.assertEqual(len(doc.chunks), 2)
        n = len(doc.chunks) + 1                          # its chunks, its meta item, then its sections' seam
        real = X._run_scanner

        def drop_seam_canary(work, in_dir, *rest):
            found = real(work, in_dir, *rest)
            if os.path.basename(in_dir) == "chunks":
                self.assertTrue(os.path.exists(os.path.join(in_dir, "%d.txt" % n)))
                found[n] = [f for f in found.get(n, []) if f["rule"] != X.CANARY_RULE]
            return found
        with mock.patch.object(X, "_run_scanner", drop_seam_canary):
            kept, stats = X.redact_docs([doc], self.staging)
        self.assertEqual([ch.text for ch in kept[0].chunks], [X.withheld_line(doc)] * 2)
        self.assertEqual(stats["chunks_withheld"], 2)
        self.assertGreaterEqual(stats["redactions." + X.UNSCANNED], 2)
        self.assert_nothing_staged()


class TestReadersHandTheScanWhatTheyDrop(unittest.TestCase):
    def test_a_heading_too_short_to_be_a_chunk(self):
        number = card_number()
        text = prose(400, 160) + "\n# Plan\n## Credit card\n### Payment\n" + number \
            + " expires next year, paid in full at the shop.\n" + prose(400, 161) + "\n## End"
        doc = read_file(self, "notes/plan.md", text)
        self.assertEqual([ch.text for ch in doc.chunks],
                         [ch.text for ch in F.chunks_for("notes/plan.md", "md", text, None, DATE)])
        self.assertEqual(doc.gaps, [(1, "# Plan"), (1, "## Credit card"), (2, "## End")])
        page = read_page(self, "plan", text)
        self.assertEqual([ch.text for ch in page.chunks],
                         [ch.text for ch in P.page_chunks("plan", page.path, text, DATE)])
        self.assertEqual(page.gaps, [(1, "# Plan"), (1, "## Credit card"), (2, "## End")])

    def test_none_without_headings_or_in_other_kinds(self):
        self.assertEqual(read_file(self, "notes/plain.md", prose(5000, 162)).gaps, [])
        html = "<html><body><h1>Card</h1><h2>Payment</h2><p>%s</p></body></html>" % prose(400, 163)
        RP.open_wall(self)
        doc = read_file(self, "notes/plain.html", html)
        self.assertEqual((doc.gaps, "Payment" in doc.chunks[0].text), ([], True))

    def test_the_counts_follow_the_windows(self):
        text = "# Top\n## Sub\n" + prose(7000, 164) + "\n## Gap\n## Next\n" + prose(500, 165)
        chunks = F.chunks_for("x.md", "md", text, None, DATE)
        self.assertEqual(F.heading_gaps(text), [(0, "# Top"), (len(chunks) - 1, "## Gap")])
        self.assertEqual(F.heading_gaps(""), [])
        self.assertEqual(F.heading_gaps("# One\n## Two"), [(0, "# One"), (0, "## Two")])


@unittest.skipUnless(HAVE_GITLEAKS, "the secret scan needs gitleaks")
class TestKeptDocsCarryNoGaps(Staging, unittest.TestCase):
    def test_every_doc_returned_has_no_gaps(self):
        """Every Doc redact_docs returns has empty gaps; the Docs passed in keep theirs."""
        pw = app_password()
        heading = "## App password " + pw
        self.assertLess(len(heading), 40)
        secret = read_file(self, "notes/heading-secret.md", prose(400, 210) + "\n" + heading + "\n### Mail\n"
                           + "The laptop mail client uses it.\n" + prose(400, 211))
        plain = read_file(self, "notes/heading-plain.md", prose(400, 212) + "\n# Plan\n## Garden\n### Beds\n"
                          + prose(400, 213))
        page = read_page(self, "heading-page", prose(400, 214) + "\n## Credit card\n### Payment\n" + card_number()
                         + " expires next year, paid in full at the shop.\n" + prose(400, 215))
        none = file_doc(prose(400, 216), "no-gaps")
        docs = [secret, plain, page, none]
        before = [list(d.gaps) for d in docs]
        self.assertTrue(all(before[:3]))
        self.assertIn(heading, [t for _s, t in secret.gaps])
        self.assertFalse([ch.seq for ch in secret.chunks if pw in ch.text])
        kept, _stats = X.redact_docs(docs, self.staging)
        self.assertEqual([d.doc_id for d in kept], [d.doc_id for d in docs])
        self.assertEqual([d.gaps for d in kept], [[]] * len(docs))
        self.assertEqual([d.gaps for d in docs], before)
        self.assertNotIn(pw, repr(kept[0]))
        self.assert_nothing_staged()


APP_MARK = "[redacted: ls-google-app-password]"


@unittest.skipUnless(HAVE_GITLEAKS, "the secret scan needs gitleaks")
class TestFoundTextInTitleAndHeaders(Staging, unittest.TestCase):
    """An app password in a short heading, its words in the section before: the scan finds it only in the window
    around the join between the two, and the title and the chunks' header lines hold the heading too. It is redacted
    in the chunk text holding the heading; the title, which is that heading, is left as it is, and so is its copy in
    a header line or an extra string."""
    def text(self, pw, gap):
        return (prose(200, 220) + "\nThe mail app password is this one.\n## Key " + pw
                + ("\n### Next\n" if gap else "\n") + prose(300, 221))

    def assert_kept_as_titled(self, kept, stats, pw):
        self.assertEqual(len(kept), 1)
        self.assertEqual(kept[0].title, "Key " + pw)
        self.assertEqual(stats["refused_secret_path"] + stats["meta_withheld"] + stats["chunks_withheld"], 0)
        self.assert_nothing_staged()

    def test_a_heading_in_no_chunk_is_the_title(self):
        pw = app_password()
        doc = read_file(self, "notes/gap-title.md", self.text(pw, True))
        self.assertIn("## Key " + pw, [t for _s, t in doc.gaps])
        self.assertEqual(doc.title, "Key " + pw)
        self.assertFalse([ch.seq for ch in doc.chunks if pw in ch.text])
        kept, stats = X.redact_docs([doc], self.staging)
        self.assert_kept_as_titled(kept, stats, pw)
        self.assertEqual([ch.text for ch in kept[0].chunks], [ch.text for ch in doc.chunks])
        self.assertEqual(stats["redactions"], 0)

    def test_a_heading_in_a_chunk_and_its_header_line(self):
        pw = app_password()
        doc = read_file(self, "notes/chunk-title.md", self.text(pw, False))
        self.assertEqual(doc.title, "Key " + pw)
        holding = [ch for ch in doc.chunks if pw in ch.text]
        self.assertTrue(holding)
        self.assertTrue(all(pw in ch.text.split("\n", 1)[0] for ch in holding))
        kept, stats = X.redact_docs([doc], self.staging)
        self.assert_kept_as_titled(kept, stats, pw)
        for ch in kept[0].chunks:
            if ch.seq in [h.seq for h in holding]:
                head, body = ch.text.split("\n", 1)
                self.assertTrue(head.endswith(" Key " + pw), head)      # the title's copy
                self.assertNotIn(pw, body)
                self.assertIn("## Key " + APP_MARK, body)
                self.assertEqual(ch.redactions, 1)
        self.assertEqual(stats["redactions"], 1)

    def test_an_extra_string_and_the_path(self):
        pw = app_password()
        text = self.text(pw, True)

        def doc_at(rel):
            return C.Doc(doc_id="file:" + rel, source="file", title="Key " + pw, date=DATE, date_last=DATE, path=rel,
                         content_hash=C.sha256_text(text), source_key="1", chunks=F.chunks_for(rel, "md", text, None,
                                                                                               DATE),
                         extra={"folder": "notes", "ext": "md", "eml_subject": "Re: Key " + pw},
                         born=zoned(DATE + "T00:00:00"), gaps=F.heading_gaps(text))
        for rel in ("notes/key-%s.md" % pw, "notes/key.md"):
            with self.subTest(path=rel):
                doc = doc_at(rel)
                kept, stats = X.redact_docs([doc], self.staging)
                self.assert_kept_as_titled(kept, stats, pw)
                self.assertEqual((kept[0].doc_id, kept[0].path), (doc.doc_id, rel))
                self.assertEqual(kept[0].extra, doc.extra)
                # the chunk holding the words takes the password alone in its header line's path, as a chunk on its
                # own always did; no other chunk changes
                took = [ch.seq for ch in doc.chunks if "app password" in ch.text and pw in ch.text]
                for ch, new in zip(doc.chunks, kept[0].chunks):
                    if ch.seq in took:
                        self.assertEqual(new.text, ch.text.replace(pw, APP_MARK, 1))
                    else:
                        self.assertEqual(new.text, ch.text)
                self.assertEqual(stats["redactions"], len(took))


class TestThePathWhenTheMetaIsWithheld(Staging, unittest.TestCase):
    UUID = "33333333-3333-4759-893f-13945942549b"

    def doc(self, folder, chunk):
        links = [C.Link("https://example.com/a/%s" % rnd(30, LOWER), "cited", None) for _ in range(2500)]
        d = C.Doc(doc_id="convo:" + self.UUID, source="convo", title="Links", date=DATE, date_last=DATE,
                  path="-p/%s/%s.jsonl" % (folder, self.UUID), content_hash="h", source_key="k",
                  chunks=[C.ChunkIn(0, "Session: Links - %s\nAlex: %s" % (DATE, chunk), None)],
                  extra={"project": "-p"}, links=links)
        self.assertGreaterEqual(len(X.meta_item(d).encode("utf-8")), X.FRAGMENT_MIN_BYTES)
        return d

    def run_scan(self, docs, found):
        """A scan_and_redact that withholds each big meta item as unsliceable, gives every other item back as it
        came, and `found` as each run's finding texts."""
        def scan(items, staging_dir, runs=(), cards=None):
            out = X._Found((k, (None, 0, [X.UNSLICEABLE]) if t.startswith("path: ") and t.count("\n") > 1
                            else (t, 0, [])) for k, t in items)
            out.found = [dict(found) for _r in runs]
            return out
        with mock.patch.object(X, "scan_and_redact", scan):
            return X.redact_docs(docs, self.staging)

    @unittest.skipUnless(hasattr(X, "UNSLICEABLE"), "this tree's scan doesn't slice")
    def test_a_clean_path_keeps_it(self):
        d = self.doc("plain", "paid by card today.")
        kept, stats = self.run_scan([d], {})
        self.assertEqual(kept, [X._withheld(d)])
        self.assertEqual((stats["meta_withheld"], stats["refused_secret_path"]), (1, 0))

    @unittest.skipUnless(hasattr(X, "UNSLICEABLE"), "this tree's scan doesn't slice")
    def test_a_card_number_its_chunks_showed(self):
        number = card_number()
        d = self.doc(number, "paid by card %s today." % number)
        self.assertEqual(X._card_hits(d.path, None), [])
        self.assertIn(number, X._doc_card_digits([d], [X._spec("convo").card_exempt_keys])[0])
        kept, stats = self.run_scan([d], {})
        self.assertEqual((kept, stats["refused_secret_path"], stats["meta_withheld"]), ([], 1, 0))

    @unittest.skipUnless(hasattr(X, "UNSLICEABLE"), "this tree's scan doesn't slice")
    def test_a_finding_text(self):
        """A finding's text from its chunks in its path, or not: kept with its meta withheld either way."""
        pw = app_password()
        for folder in ("key " + pw, "key"):
            d = self.doc(folder, "the mail one.")
            kept, stats = self.run_scan([d], {pw: ["ls-google-app-password"]})
            self.assertEqual(kept, [X._withheld(d)])
            self.assertEqual((stats["meta_withheld"], stats["refused_secret_path"]), (1, 0))


@unittest.skipUnless(HAVE_GITLEAKS, "the secret scan needs gitleaks")
class TestOrdinaryText(Staging, unittest.TestCase):
    def test_sections_with_card_words_and_numbers_that_arent_cards(self):
        bad = card_number(luhn=False)
        other = card_number(first="9")              # passes Luhn, no card prefix
        texts = [
            sectioned("The card game ends at nine:", "Results", "%s points in round 2026-10-01." % bad, 70),
            sectioned("Gift card balance below:", "Balance", "%s was the order, 12 items, 4 boxes." % other, 71),
            sectioned("We need a new credit union branch:", "Phone", "+1 555 0100 2233 4455 call after 5.", 72),
            sectioned("Visa appointment notes:", "Dates", "2026-10-01, 2026-11-15 and 2027-01-09 at 10:30.", 73),
            sectioned("The app password policy changed:", "Words", "Use the manager to keep it safe.", 74),
        ]
        docs = [file_doc(t, "plain-%d" % n) for n, t in enumerate(texts)]
        kept, stats = X.redact_docs(docs, self.staging)
        self.assertEqual(stats["redactions"], 0)
        self.assertEqual([[ch.text for ch in d.chunks] for d in kept], [[ch.text for ch in d.chunks] for d in docs])
        self.assertEqual([d.title for d in kept], [d.title for d in docs])
        self.assert_nothing_staged()

    def test_a_short_heading_block_between_keeps_its_distance(self):
        """A card word 47 characters before the number in the file, with a heading of under 40 characters and
        another heading between them: read joined without the short heading, the two were 9 apart."""
        number = card_number()
        heading = "## Notes about the parcel and its lid"
        self.assertLess(len(heading), 40)
        text = (prose(400, 170) + "\nThe box was paid by card\n" + heading + "\n### Box\n" + number
                + " was the parcel label on the return box, written on the lid.\n" + prose(400, 171))
        self.assertEqual(X.redact_cards(text, ())[1], 0)
        doc = read_file(self, "notes/parcel.md", text)
        kept, stats = X.redact_docs([doc], self.staging)
        self.assertEqual(stats["redactions"], 0)
        self.assertEqual([ch.text for ch in kept[0].chunks], [ch.text for ch in doc.chunks])
        self.assert_nothing_staged()

    def test_short_heading_blocks_with_ordinary_words(self):
        bad = card_number(luhn=False)
        other = card_number(first="9")              # passes Luhn, no card prefix
        unders = [
            "## Card games\n### Results\n%s points in round 2026-10-01, a close one.\n" % bad,
            "## Visa appointment\n### Dates\n2026-10-01, 2026-11-15 and 2027-01-09 at 10:30.\n",
            "## Credit union\n### Phone\n+1 555 0100 2233 4455 call after 5 on weekdays.\n",
            "## App password policy\n### Rules\nUse twelve characters and keep them in the manager.\n",
            "## Gift card\n### Order\n%s was the order, 12 items, 4 boxes.\n" % other,
        ]
        docs = [read_file(self, "notes/plain-%d.md" % n, prose(400, 180 + n) + "\n" + u + prose(400, 190 + n))
                for n, u in enumerate(unders)]
        self.assertTrue(all(d.gaps for d in docs))
        kept, stats = X.redact_docs(docs, self.staging)
        self.assertEqual(stats["redactions"], 0)
        self.assertEqual([[ch.text for ch in d.chunks] for d in kept], [[ch.text for ch in d.chunks] for d in docs])
        self.assertEqual([d.title for d in kept], [d.title for d in docs])
        self.assert_nothing_staged()

    def test_numbers_after_a_card_mark_stay_as_they_were(self):
        """Six numbers 12 characters apart after a card word: the word is within 40 characters of the first two, and
        the third is within 40 of the second's mark, so the card pass after the scan takes it, as it always did; the
        rest are near only the marks that pass made, and stay."""
        nums = [card_number() for _ in range(6)]
        body = "paid by card " + " then label ".join(nums) + " in the ledger.\n" + prose(300, 200)
        doc = file_doc(body, "chain")
        self.assertEqual(len(doc.chunks), 1)
        self.assertEqual(X.redact_cards(body, ())[1], 2)
        kept, stats = X.redact_docs([doc], self.staging)
        self.assertEqual([n in kept[0].chunks[0].text for n in nums], [False, False, False, True, True, True])
        self.assertEqual(stats["redactions." + X.CARD_RULE], 3)
        self.assert_nothing_staged()

    def test_a_card_number_with_no_word_in_either_section(self):
        number = card_number()
        text = sectioned("The river was high this week:", "Garden", number + " was the label on the box.", 80)
        doc = file_doc(text, "no-word")
        kept, stats = X.redact_docs([doc], self.staging)
        self.assertEqual(stats["redactions"], 0)
        self.assertEqual([ch.text for ch in kept[0].chunks], [ch.text for ch in doc.chunks])
        self.assert_nothing_staged()


if __name__ == "__main__":
    unittest.main()
