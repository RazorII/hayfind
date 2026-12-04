"""test_s_scan_reach.py: how far the secret scan reads a document's sections joined, and where the text of a finding
is looked for afterwards.

    scripts/run-tests.sh test_s_scan_reach

TestJoinWindows, without gitleaks: a document's sections were read joined as one text (past 96,000 bytes, in
stretches around each join whose prefix lines held the far keywords of the whole document), so a rule whose words
needn't be in its match (the app-password rule, six of gitleaks') ran on all of it once its words were anywhere in the
document. Now only a window around each join is read, redact._join_reach() characters on each side, and only where
one of those words is in the window; its prefix lines hold that window's own.

TestFarProse, with gitleaks: ordinary prose with a run of four 4-letter words or a 16-letter word, in a dated line, a
list line, a heading or the title, sections away from the words "app password" in the same document, a document of
over 96,000 bytes among them. The app-password rule kept such a match as "alone on its line" in the joined text,
thousands of characters from its words, and it was redacted, in the title and the header lines too; it is stored as
written now. So is a match on the other side of a join from its words that lies past the window, while an app
password alone on its line inside the window is still redacted.

TestFindingTextElsewhere, with gitleaks: a 16-letter word in a file's path, or such a word or four 4-letter words as
a document's title, that the app-password rule took in a chunk's header line, near its words or alone on that line,
as it does in a chunk on its own: its text was then looked for in the document's path, which refused the document, and
in the title and every chunk's header line, which were redacted. A finding's text now never refuses a document or
changes its title, and in header lines, extra strings, links and session-file paths it is redacted only outside the
document's path and title as they stand there; a secret under a later heading is still taken out of the header lines
that repeat that heading.

TestCardPattern, without gitleaks: the card rule's pattern began with its checks on what comes before a number, so
re tried a match at every place in a text; it now starts with the number's first digit, and finds the same numbers.
TestCardsReadOnce, with gitleaks: redact_docs read every document's card numbers a second time after the scan had read
them; it now takes the scan's, and the numbers redacted in the title are the same.

The classes that run gitleaks skip without it, as the other gitleaks tests do. The texts are invented and the
passwords random: never a real secret.

stdlib only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import collections
import dataclasses
import os
import random
import re
import secrets
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from _harness import require_temp_home, temp_tree, zoned  # noqa: E402

_T = temp_tree("hf-sr-")         # a temp tree for every folder, unless the runner gave one
os.environ.setdefault("HAYFIND_FAKE_MODELS", "1")
os.environ.setdefault("HAYFIND_DRY_MAIL", "1")
require_temp_home("test_s_scan_reach")

from hayfind import common as C            # noqa: E402
from hayfind import redact as X            # noqa: E402
from hayfind.readers import files as F     # noqa: E402
from hayfind.readers import pages as P     # noqa: E402

REAL = X.GITLEAKS                          # what the package runs, resolved before any test patches it
HAVE_GITLEAKS = os.path.isabs(REAL) and os.path.isfile(REAL) and os.access(REAL, os.X_OK)
DATE = "2026-10-01"
# No word of four letters or sixteen, no digit and no card word: a planted run is the only match the app-password
# rule can make in this prose.
WORDS = ("garden", "compost", "river", "window", "orange", "table", "kettle", "bridge", "pencil", "cloud", "harbor",
         "meadow", "copper", "violet", "thunder", "basket", "lantern", "pebble", "willow", "ladder")
LOWER = "abcdefghijkmnopqrsuvwxyz"         # no l or t: a random password never holds "null", "true" or "false"
KEY_LINE = "The app password policy is in the handbook."
RUN4 = "lamp walk roof tile"               # four 4-letter words: what the app-password rule's regex takes
WORD16 = "responsibilities"                # sixteen letters: the same
APP = "ls-google-app-password"
APP_MARK = "[redacted: %s]" % APP


def reach():
    """How far a join's window reaches on each side; 144 where the tree has no windows (its far prose must then still
    be past it)."""
    got = getattr(X, "_join_reach", None)
    return got() if got is not None else 144


def prose(n, seed):
    """n characters of lines of invented words, no line break at either end, ending in a full stop."""
    rng = random.Random(seed)
    out, size = [], 0
    while size < n + 200:
        line = " ".join(rng.choice(WORDS) for _ in range(rng.randint(4, 14)))
        out.append(line)
        size += len(line) + 1
    return "\n".join(out)[:n].strip().rstrip(" ") + "."


def text_of(*parts):
    return "\n".join(parts) + "\n"


def app_password():
    return " ".join("".join(secrets.choice(LOWER) for _ in range(4)) for _ in range(4))


def mkdtemp(prefix):
    return Path(os.path.realpath(tempfile.mkdtemp(prefix=prefix, dir="/tmp")))


def file_doc(body, rel):
    title = F._one_line(F._first_heading(body)) or os.path.basename(rel)
    return C.Doc(doc_id="file:" + rel, source="file", title=title, date=DATE, date_last=DATE, path=rel,
                 content_hash=C.sha256_text(body), source_key="1",
                 chunks=F.chunks_for(rel, "md", body, None, DATE), born=zoned(DATE + "T00:00:00"),
                 gaps=F.heading_gaps(body))


def page_doc(body, name, title=None):
    url = "https://example.com/%s" % name
    title = name if title is None else title
    return C.Doc(doc_id="page:" + url, source="page", title=title, date=DATE, date_last=DATE, path=url,
                 content_hash=C.sha256_text(body), source_key="1", chunks=P.page_chunks(title, url, body, DATE),
                 born=zoned(DATE + "T00:00:00"))


def read_file(test, rel, body):
    """The files reader's own Doc (read_doc) for a file at rel holding body, in a temp folder."""
    d = mkdtemp("hf-sr-f-")
    test.addCleanup(shutil.rmtree, str(d), True)
    p = d / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(body, encoding="utf-8")
    ctx = C.ScanCtx(full=True, known={}, stats=collections.Counter(), staging=d / "staging")
    with mock.patch.object(C, "ROOTS", dict(C.ROOTS, file=[d])):     # the temp folder as the files reader's root
        return F.read_doc(str(p), rel, os.stat(str(p)), ctx)


def read_page(test, name, body, title):
    """The pages reader's own Doc (_one) for a snapshot of https://example.com/<name> titled `title` holding body."""
    C.P.snap.mkdir(parents=True, exist_ok=True)
    snap = "sr-%s.md" % name
    (C.P.snap / snap).write_text("---\ntitle: %s\n---\n%s" % (title, body), encoding="utf-8")
    test.addCleanup(lambda: (C.P.snap / snap).unlink())
    url = "https://example.com/%s" % name
    ctx = C.ScanCtx(full=True, known={}, stats=collections.Counter(), staging=mkdtemp("hf-sr-p-"))
    test.addCleanup(shutil.rmtree, str(ctx.staging), True)
    return P._one(ctx, (url, url, snap, DATE + "T10:00:00Z", "link", None, DATE + "T10:00:00Z"), {}, {})


class Staging(object):
    def setUp(self):
        self.staging = mkdtemp("hf-sr-st-")
        self.addCleanup(shutil.rmtree, str(self.staging), True)

    def assert_nothing_staged(self):
        self.assertEqual(list(self.staging.glob("scan-*")), [], "scan_and_redact left staged text behind")

    def assert_as_written(self, docs):
        """Every document kept, nothing in it redacted: chunks, title, path and id as the reader made them."""
        kept, stats = X.redact_docs(docs, self.staging)
        self.assertEqual([d.doc_id for d in kept], [d.doc_id for d in docs])
        for doc, got in zip(docs, kept):
            with self.subTest(doc=doc.doc_id):
                self.assertEqual([ch.text for ch in got.chunks], [ch.text for ch in doc.chunks])
                self.assertEqual((got.title, got.path), (doc.title, doc.path))
        self.assertEqual(stats["redactions"], 0)
        self.assertEqual(stats["refused_secret_path"] + stats["meta_withheld"] + stats["chunks_withheld"], 0)
        self.assert_nothing_staged()


# ------------------------------------------------------------------ where the joined reading looks

class TestJoinWindows(unittest.TestCase):
    """_doc_seams' windows, read without gitleaks (its version is taken as the pinned one)."""

    def seams(self, doc):
        texts = [X._clean(ch.text) for ch in doc.chunks]
        gaps = {p: [X._clean(g) for g in gs] for p, gs in X._gap_map(doc).items()}
        with mock.patch.object(X, "_gitleaks_version", lambda: X.BOUNDS_GITLEAKS):
            seams, unpinned = X._doc_seams(texts, list(range(len(texts))), gaps)
        whole = X._doc_text(texts, list(range(len(texts))), gaps)
        self.assertEqual(unpinned, 0)
        return seams, whole

    def check_window(self, seam, body, joins):
        r = reach()
        text = seam.text[seam.pre:]
        self.assertEqual(text, body[seam.g0:seam.g1])
        self.assertTrue([j for j in joins if seam.g0 == max(0, j - r) and seam.g1 == min(len(body), j + 1 + r)],
                        "a window isn't the reach around a join")
        low = text.lower()
        self.assertTrue([k for k in X._far_keywords() if k in low], "a window without a far keyword was read")
        for line in seam.text[:seam.pre].split("\n")[:-2]:      # its prefix lines: the window's own words
            self.assertIn(line, low)

    def test_sections_without_the_words_are_not_read_joined(self):
        doc = file_doc(text_of(prose(800, 1), "## Garden", prose(800, 2), "## Kitchen", prose(800, 3),
                               "## Short", "### Shorter", prose(500, 4)), "notes/plain.md")
        self.assertGreaterEqual(len(doc.chunks), 4)
        self.assertTrue(doc.gaps)
        seams, _whole = self.seams(doc)
        self.assertEqual(seams, [])

    def test_only_the_joins_whose_window_holds_the_words(self):
        doc = file_doc(text_of(prose(900, 5), "## Garden", prose(900, 6), KEY_LINE, "## Kitchen", prose(900, 7),
                               "## Week two", prose(900, 8), "## Week three", prose(900, 9)), "notes/five.md")
        seams, (body, _members, joins) = self.seams(doc)
        self.assertEqual(len(joins), 4)
        self.assertEqual(len(seams), 1)                  # the join right after the words, and no other
        self.check_window(seams[0], body, joins)
        self.assertIn(KEY_LINE.lower(), seams[0].text[seams[0].pre:].lower())
        self.assertTrue(seams[0].g0 <= joins[1] < seams[0].g1)
        self.assertLessEqual(len(seams[0].text) - seams[0].pre, 2 * reach() + 1)

    def test_a_long_document_reads_no_more(self):
        """Over 96,000 bytes: no stretch around every join with every far keyword of the document."""
        parts = [prose(300, 10), KEY_LINE]
        for n in range(60):
            parts += ["## Part %s" % "abcdefghijklmnopqrstuvwxyz"[n % 26] * 3, prose(2000, 20 + n)]
        doc = file_doc(text_of(*parts), "notes/long.md")
        self.assertGreater(len("".join(ch.text for ch in doc.chunks).encode("utf-8")), X.SLICE_BYTES)
        seams, (body, _members, joins) = self.seams(doc)
        self.assertEqual(len(seams), 1)
        self.check_window(seams[0], body, joins)

    def test_the_window_holds_words_and_match_across_a_short_heading(self):
        """The words in a heading in no chunk, the match under the next one: the window around either join holds
        both, and the prefix lines name the words."""
        pw = app_password()
        doc = file_doc(text_of(prose(600, 11), "## App password", "### Mail", pw + " is the one for the mail client.",
                               prose(600, 12)), "notes/gap.md")
        self.assertIn((1, "## App password"), doc.gaps)
        seams, (body, _members, joins) = self.seams(doc)
        self.assertTrue(seams)
        for s in seams:
            self.check_window(s, body, joins)
            self.assertIn("app password\n", s.text[:s.pre])
            self.assertIn(pw, s.text[s.pre:])
            self.assertIn("## App password", s.text[s.pre:])

    def test_the_reach(self):
        """The app-password rule's own reach (its words within 100 characters of its match), its longest match (19)
        and the longest far keyword: a match within the rule's reach of its words, on either side of a join, lies in
        one window with them."""
        n = X.NEAR_RULES[APP]
        self.assertEqual(reach(), n + 19 + max(len(k) for k in X._far_keywords()))
        word = "app-specific password"
        for k, apart in enumerate((0, 40, n - 1)):
            with self.subTest(apart=apart):
                pw = app_password()
                fill = ("w" * (apart - 1) + " ") if apart else ""
                after = text_of(prose(600, 13), "Mail client, the " + word, "## Mail", fill[9:] + pw, prose(600, 14))
                before = text_of(prose(600, 15), "The mail client: " + pw, "## Mail", fill[9:] + word, prose(600, 16))
                for m, text in enumerate((after, before)):
                    first, second = (word, pw) if m == 0 else (pw, word)
                    gone = text.index(second) - (text.index(first) + len(first))
                    self.assertLessEqual(gone, max(apart, 9))
                    doc = file_doc(text, "notes/reach-%d-%d.md" % (k, m))
                    self.assertEqual(len(doc.chunks), 2)
                    seams, (body, _members, joins) = self.seams(doc)
                    self.assertTrue(seams)
                    for s in seams:
                        self.check_window(s, body, joins)
                        self.assertIn(word, s.text[s.pre:])
                        self.assertIn(pw, s.text[s.pre:])


# ------------------------------------------------------------------ ordinary prose far from the words

@unittest.skipUnless(HAVE_GITLEAKS, "the secret scan needs gitleaks")
class TestFarProse(Staging, unittest.TestCase):
    def far(self, line, seed, heading="## Week two"):
        """The words ending the first section; `line` two sections and some 1,500 characters on."""
        return text_of(prose(500, seed), KEY_LINE, prose(300, seed + 1), "## Garden", prose(1200, seed + 2), heading,
                       prose(300, seed + 3), line, prose(300, seed + 4))

    def test_a_dated_line_sections_away(self):
        text = self.far("On 2026-03-12 " + RUN4 + ".", 30)
        self.assert_as_written([file_doc(text, "notes/dated.md"), page_doc(text, "dated")])

    def test_a_list_line_with_a_long_word_sections_away(self):
        text = self.far("- " + WORD16 + ".", 40)
        self.assert_as_written([file_doc(text, "notes/listed.md"), page_doc(text, "listed")])

    def test_a_heading_sections_away(self):
        """Its chunks' header lines repeat it too."""
        text = self.far("", 50, heading="## " + RUN4)
        doc = file_doc(text, "notes/heading.md")
        self.assertTrue([ch for ch in doc.chunks if ch.text.split("\n", 1)[0].endswith(RUN4)])
        self.assert_as_written([doc, page_doc(text, "heading")])

    def test_the_title_sections_away(self):
        """The first heading is the title: it stays the title, and in the header lines."""
        text = text_of("# " + WORD16, prose(600, 60), "## Garden", prose(1200, 61), "## Kitchen", prose(300, 62),
                       KEY_LINE, prose(300, 63))
        doc = read_file(self, "notes/titled.md", text)
        self.assertEqual(doc.title, WORD16)
        self.assert_as_written([doc])

    def test_a_short_heading_with_the_words_and_prose_sections_on(self):
        text = text_of(prose(500, 70), "## App password", "### Rules", prose(300, 71), "## Garden", prose(900, 72),
                       "- " + RUN4 + ".", prose(300, 73))
        doc = read_file(self, "notes/rules.md", text)
        self.assertIn((1, "## App password"), doc.gaps)
        self.assert_as_written([doc])

    def test_past_the_window_on_the_other_side_of_a_join(self):
        """The words end one section; under the next heading, a run alone on its line further on than the window
        reaches (main read it in the joined text and took it as alone)."""
        r = reach()
        text = text_of(prose(500, 80), "Notes on the app password:", "## Week two", prose(r + 60, 81),
                       "- " + RUN4 + ".", prose(300, 82))
        self.assertGreater(text.index(RUN4) - text.index("## Week two"), r)
        self.assert_as_written([file_doc(text, "notes/past.md"), page_doc(text, "past")])

    def test_a_long_document(self):
        """Over 96,000 bytes, read in stretches around each join: the run lies inside the stretch of a join, far
        from the words."""
        parts = [prose(300, 90), KEY_LINE]
        for n in range(50):
            parts += ["## Part %s" % "abcdefghijklmnopqrstuvwxyz"[n % 26] * 3, prose(2000, 100 + n)]
            if n == 30:
                parts.append("On 2026-03-12 " + RUN4 + ".")
        text = text_of(*parts)
        doc = file_doc(text, "notes/long.md")
        self.assertGreater(len(text.encode("utf-8")), X.SLICE_BYTES)
        self.assert_as_written([doc])

    def test_an_app_password_alone_inside_the_window_is_still_redacted(self):
        """Further than 100 characters from its words, alone on its line, on the other side of a join: inside the
        window, so it is redacted, as it would be in one chunk."""
        pw = app_password()
        line = "Set up in the account settings for the laptop mail client, on the second machine as well, today."
        text = text_of(prose(500, 110), "Here is the new app password:", "## Mail", line, pw, prose(400, 111))
        gap = text.index(pw) - (text.index("app password") + len("app password"))
        self.assertGreater(gap, X.NEAR_RULES[APP])
        self.assertLess(text.index(pw) + len(pw) - text.index("## Mail"), reach())
        doc = file_doc(text, "notes/alone.md")
        self.assertFalse([ch for ch in doc.chunks if pw in ch.text and "app password" in ch.text])
        kept, stats = X.redact_docs([doc], self.staging)
        self.assertEqual(len(kept), 1)
        for ch in kept[0].chunks:
            self.assertNotIn(pw, ch.text)
        self.assertEqual(stats["redactions." + APP], 1)
        self.assert_nothing_staged()


# ------------------------------------------------------------------ a finding's text in the path, title and headers

class TestFindingTextInThePath(Staging, unittest.TestCase):
    """Without gitleaks (a stand-in scan)."""

    def test_a_long_word_in_the_path_the_meta_withheld(self):
        """A document whose meta item no slicing is safe for is kept with its meta withheld when its path holds no
        secret and no card number, a finding's text from its chunks included."""
        rel = "-p/%s/33333333-3333-4759-893f-13945942549b.jsonl" % WORD16
        links = [C.Link("https://example.com/a/%s" % "".join(secrets.choice(LOWER) for _ in range(30)), "cited", None)
                 for _ in range(2500)]
        d = C.Doc(doc_id="convo:33333333-3333-4759-893f-13945942549b", source="convo", title="Links", date=DATE,
                  date_last=DATE, path=rel, content_hash="h", source_key="k",
                  chunks=[C.ChunkIn(0, "Session: Links - %s\nAlex: the mail one." % DATE, None)],
                  extra={"project": "-p"}, links=links)
        self.assertGreaterEqual(len(X.meta_item(d).encode("utf-8")), X.FRAGMENT_MIN_BYTES)

        def scan(items, staging_dir, runs=(), cards=None):
            out = X._Found((k, (None, 0, [X.UNSLICEABLE]) if t.startswith("path: ") and t.count("\n") > 1
                            else (t, 0, [])) for k, t in items)
            out.found = [{WORD16: [APP]} for _r in runs]
            return out
        with mock.patch.object(X, "scan_and_redact", scan):
            kept, stats = X.redact_docs([d], self.staging)
        self.assertEqual(kept, [X._withheld(d)])
        self.assertEqual((stats["meta_withheld"], stats["refused_secret_path"]), (1, 0))


@unittest.skipUnless(HAVE_GITLEAKS, "the secret scan needs gitleaks")
class TestFindingTextElsewhere(Staging, unittest.TestCase):
    def kept_one(self, doc):
        kept, stats = X.redact_docs([doc], self.staging)
        self.assertEqual([d.doc_id for d in kept], [doc.doc_id], "the document was refused")
        self.assertEqual(stats["refused_secret_path"], 0)
        self.assertEqual((kept[0].title, kept[0].path), (doc.title, doc.path))
        self.assert_nothing_staged()
        return kept[0], stats

    def assert_others_as_written(self, doc, got, word):
        """Every chunk but the one holding the rule's words is stored as the reader made it."""
        for ch, new in zip(doc.chunks, got.chunks):
            if "app password" not in ch.text:
                self.assertEqual(new.text, ch.text)
                self.assertIn(word, new.text.split("\n", 1)[0])     # the header line still names the path or title

    def test_a_long_word_in_the_path(self):
        """The header line names the path, the 16-letter word in it alone between / and . : the chunk holding the
        rule's words takes it there, as a chunk on its own always did; the document is kept, its path and id as
        they are, and no other chunk's header line changes."""
        text = text_of(prose(300, 120), KEY_LINE, prose(400, 121), "## Garden", prose(900, 122), "## Kitchen",
                       prose(900, 123))
        doc = file_doc(text, "notes/%s.md" % WORD16)
        self.assertGreaterEqual(len(doc.chunks), 3)
        got, _stats = self.kept_one(doc)
        self.assert_others_as_written(doc, got, WORD16)

    def test_a_long_word_as_the_title(self):
        """The first heading, the title, in the same section as the rule's words: that chunk takes the word in its
        header line and its heading line, as it always did; the title stays."""
        text = text_of("# " + WORD16, prose(200, 130), KEY_LINE, prose(300, 131), "## Garden", prose(900, 132),
                       "## Kitchen", prose(900, 133))
        doc = read_file(self, "notes/plan.md", text)
        self.assertEqual(doc.title, WORD16)
        got, _stats = self.kept_one(doc)
        for ch, new in zip(doc.chunks, got.chunks):
            if "app password" not in ch.text:
                self.assertEqual(new.text, ch.text)

    def test_four_words_as_a_page_title(self):
        """A page's title is in every chunk's header line: the chunk holding the rule's words takes it there, and no
        other header line or the title changes."""
        text = text_of(prose(400, 140), "## Garden", prose(900, 141), KEY_LINE, prose(300, 142), "## Kitchen",
                       prose(900, 143), "## Shed", prose(900, 144))
        doc = read_page(self, "four", text, RUN4)
        self.assertEqual(doc.title, RUN4)
        self.assertGreaterEqual(len(doc.chunks), 4)
        self.assertTrue(all(RUN4 in ch.text.split("\n", 1)[0] for ch in doc.chunks))
        got, _stats = self.kept_one(doc)
        self.assert_others_as_written(doc, got, RUN4)

    def test_a_secret_under_a_later_heading_leaves_its_header_lines(self):
        """Not the title: an app password in a later heading, its words ending the section before, is redacted in
        that section's chunk and in the header lines that repeat the heading."""
        pw = app_password()
        text = text_of("# Plan", prose(400, 150), "The mail app password is this one:", "## Key " + pw,
                       prose(4000, 151), "## Garden", prose(400, 152))
        doc = read_file(self, "notes/later.md", text)
        self.assertEqual(doc.title, "Plan")
        holding = [ch for ch in doc.chunks if pw in ch.text]
        self.assertGreaterEqual(len(holding), 2)         # a run of windows under that heading
        got, stats = self.kept_one(doc)
        for ch in got.chunks:
            self.assertNotIn(pw, ch.text)
        self.assertTrue(all(new.text.split("\n", 1)[0].endswith("Key " + APP_MARK)
                            for ch, new in zip(doc.chunks, got.chunks) if ch in holding))
        self.assertGreaterEqual(stats["redactions." + APP], len(holding) + 1)

    def test_an_extra_string(self):
        """A finding's text in an extra string is redacted there; where an extra string repeats the title, the
        title's text in it stays as the title does."""
        pw = app_password()
        text = text_of(prose(300, 160), "The mail app password is this one:", "## Key " + pw, prose(400, 161))
        doc = file_doc(text, "notes/extra.md")
        self.assertEqual(doc.title, "Key " + pw)
        doc = dataclasses.replace(doc, extra={"folder": "notes", "ext": "md", "eml_subject": "Re: Key " + pw,
                                              "eml_to": "the code " + pw})
        got, _stats = self.kept_one(doc)
        self.assertEqual(got.extra["eml_to"], "the code " + APP_MARK)
        self.assertEqual(got.extra["eml_subject"], "Re: Key " + pw)
        self.assertEqual(got.extra["folder"], "notes")
        for ch in got.chunks:
            self.assertNotIn("## Key " + pw, ch.text)


# ------------------------------------------------------------------ the card rule's cost

class TestCardPattern(unittest.TestCase):
    BEFORE = re.compile(r"(?<![0-9])(?<![0-9][ -])([0-9](?:[ -]?[0-9]){14,15})(?![ -]?[0-9])")

    def test_the_same_numbers(self):
        self.assertTrue(X._CARD.pattern.startswith("([0-9]"))
        rng = random.Random(20261204)
        alphabet = "0123456789" * 6 + " -" * 4 + "ab\n"
        texts = ["".join(rng.choice(alphabet) for _ in range(rng.randint(1, 90))) for _ in range(5000)]
        texts += ["4111 1111 1111 1111", "x4111-1111-1111-1111x", "1 4111111111111111", "1-4111111111111111",
                  "41111111111111112", "4111111111111111 2", "378282246310005", "12 378282246310005 34"]
        found = 0
        for t in texts:
            want = [m.span(1) for m in self.BEFORE.finditer(t)]
            self.assertEqual([m.span(1) for m in X._CARD.finditer(t)], want, repr(t))
            found += len(want)
        self.assertGreater(found, 100)


@unittest.skipUnless(HAVE_GITLEAKS, "the secret scan needs gitleaks")
class TestCardsReadOnce(Staging, unittest.TestCase):
    def test_the_scans_numbers(self):
        number = "4" + "".join(secrets.choice("0123456789") for _ in range(14))
        number += [c for c in "0123456789" if X._luhn(number + c)][0]
        text = text_of(prose(300, 170), "Paid with this card:", "## Payment", number + " expires next year.",
                       prose(300, 171))
        doc = dataclasses.replace(file_doc(text, "notes/paid.md"), title="Order " + number)
        want = X._doc_card_digits([doc], [X._spec("file").card_exempt_keys])
        self.assertEqual(want, [{number}])
        with mock.patch.object(X, "_doc_card_digits", side_effect=AssertionError("read again")):
            kept, _stats = X.redact_docs([doc], self.staging)
        self.assertEqual(kept[0].title, "Order [redacted: %s]" % X.CARD_RULE)
        for ch in kept[0].chunks:
            self.assertNotIn(number, ch.text)
        self.assert_nothing_staged()


if __name__ == "__main__":
    unittest.main()
