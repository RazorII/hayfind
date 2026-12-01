"""test_s_chunk_cuts.py: a secret that a reader's windows cut is redacted in every chunk that holds a part of it.

    scripts/run-tests.sh test_s_chunk_cuts

The files, notes, pages and conversations readers cut a long text into windows of common.WINDOW characters that
overlap by common.OVERLAP, each chunk its header line and then its window, and the secret scan reads one chunk at a
time. A secret longer than the overlap that crosses a cut is then whole in no chunk, so no chunk reports it, while
the chunks beside the cut hold all of it between them; and a secret whole in one chunk can still leave its first or
last part in the overlap of the chunk beside it. redact.scan_and_redact therefore also scans the text around each
cut, the windows joined back into the text they were cut from, and redacts a finding that crosses a chunk's edge in
every chunk that holds a part of it.

TestSeams, without gitleaks: the four readers' windows are found as runs, and nothing else is (two sections, a
single chunk, chunks that aren't windows); a run that fits in one seam is scanned whole; a longer one's seams each
reach past both edges of every cut they're for by more than the window bound and stay under a slice's size; with
another gitleaks, or a stretch no seam of a slice's size can hold, the long run has no seam; and a marked seam's
spans map back to the text before marking. TestSecretsAcrossChunkCuts, with gitleaks: for each of the four readers' chunk layouts, a long signed token on its
own line at several offsets, and a private key written as a string concatenation and as a quoted block across a cut,
leave no part of themselves in any stored chunk; a token whole inside one chunk is redacted and counted as before;
a document with no secret is stored as it was; a token across a cut in a 300 KB file is redacted in both chunks;
a long run no seam can cover, a seam gitleaks didn't read and a seam that still holds a finding across an edge after
redacting each withhold the chunks they cover. The classes that run gitleaks skip without it, as the other
gitleaks tests do. The texts are invented and the keys random: never a real secret. Every key marker is made at run
time (pem_marker), so no line of this file spells one out.

stdlib only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import os
import random
import secrets
import shutil
import string
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

from _harness import require_temp_home, temp_tree, zoned  # noqa: E402

_T = temp_tree("hf-cc-")         # a temp tree for every folder, unless the runner gave one
os.environ.setdefault("HAYFIND_FAKE_MODELS", "1")
os.environ.setdefault("HAYFIND_DRY_MAIL", "1")
require_temp_home("test_s_chunk_cuts")

from hayfind import common as C            # noqa: E402
from hayfind import redact as X            # noqa: E402
from hayfind.readers import convo as V     # noqa: E402
from hayfind.readers import files as F     # noqa: E402
from hayfind.readers import pages as P     # noqa: E402

REAL = X.GITLEAKS                          # what the package runs, resolved before any test patches it
HAVE_GITLEAKS = os.path.isabs(REAL) and os.path.isfile(REAL) and os.access(REAL, os.X_OK)
# Random secrets leave out l and L, so none can hold "false" or "null", which gitleaks' global allowlist lets
# through: a test's key is then always reported.
ALNUM = string.ascii_letters.replace("l", "").replace("L", "") + string.digits
B64 = ALNUM + "+/"
URL64 = ALNUM + "-_"
DATE = "2026-10-01"
WORDS = ("garden", "compost", "river", "lamp", "window", "orange", "table", "kettle", "bridge", "pencil", "cloud",
         "harbor", "meadow", "copper", "violet", "thunder", "basket", "lantern", "pebble", "willow")
DASHES = "-" * 5                           # the dash run on each side of a PEM armour line
# A signed token's first part: {"alg":"RS256","typ":"JWT"} in base64url, as every such token starts.
TOKEN_HEAD = "eyJhbGciOiJSUzI1NiIsInR5cCI6IkpXVCJ9"


def rnd(n, alphabet=ALNUM):
    return "".join(secrets.choice(alphabet) for _ in range(n))


def pem_marker(edge, kind=""):
    """A private key's PEM armour line, edge "BEGIN" or "END", made by repetition: no line of this file spells a key
    marker out."""
    return DASHES + edge + " " + (kind + " " if kind else "") + "PRIVATE KEY" + DASHES


def mkdtemp(prefix):
    return Path(os.path.realpath(tempfile.mkdtemp(prefix=prefix, dir="/tmp")))


def prose(n, seed):
    """n characters of lines of invented words, no line break at either end."""
    rng = random.Random(seed)
    out, size = [], 0
    while size < n + 200:
        line = " ".join(rng.choice(WORDS) for _ in range(rng.randint(4, 14)))
        out.append(line)
        size += len(line) + 1
    return "\n".join(out)[:n].strip().replace("\n\n", "\n") + "."


def signed_token(size=1879):
    """An invented RS256 token of `size` characters: the usual first part, a random second part and a 342-character
    signature (a 2048-bit one in base64url)."""
    rest = size - len(TOKEN_HEAD) - 2 - 342
    return TOKEN_HEAD + "." + "eyJ" + rnd(rest - 3, URL64) + "." + rnd(342, URL64)


def key_lines(n=25):
    return [rnd(64, B64) for _ in range(n)] + [rnd(40, B64) + "=="]


def concatenated_key(lines):
    """A private key written as a string concatenation in code, each line a quoted string with an escaped line
    break."""
    out = ['key = ("' + pem_marker("BEGIN", "RSA") + '\\n" +']
    out += ['       "%s\\n" +' % ln for ln in lines]
    out.append('       "' + pem_marker("END", "RSA") + '\\n")')
    return "\n".join(out)


def quoted_key(lines):
    """A private key quoted in Markdown, each line after "> "."""
    return "\n".join("> " + ln for ln in [pem_marker("BEGIN", "RSA")] + lines + [pem_marker("END", "RSA")])


def text_with(secret, at, size=9000, seed=3):
    """size characters of prose with secret on its own lines from character `at` on."""
    before = prose(at - 1, seed)[:at - 1].ljust(at - 1, "x")
    return before + "\n" + secret + "\n" + prose(size, seed + 1)


def pieces(secret, n=16):
    """Every n-character piece of secret's random parts (its fixed parts and markers left out), stepping by n//2."""
    parts = [p for p in secret.replace(TOKEN_HEAD, "\n").split("\n")]
    out = []
    for p in parts:
        p = p.strip(' "+\\n>()=')
        if DASHES in p or len(p) < n:
            continue
        out += [p[i:i + n] for i in range(0, len(p) - n + 1, n // 2)]
    return out


# ------------------------------------------------------------------ the four readers' chunk layouts

def file_doc(body, name):
    rel = "notes/%s.md" % name
    return C.Doc(doc_id="file:" + rel, source="file", title=name, date=DATE, date_last=DATE, path=rel,
                 content_hash=C.sha256_text(body), source_key="1", chunks=F.chunks_for(rel, "md", body, None, DATE),
                 born=zoned(DATE + "T00:00:00"))


def note_doc(body, name):
    """The layout the notes reader builds (readers/apple.py): its header line, then each window."""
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


def window_body(doc):
    """The text the document's windows were cut from: the first chunk's window and each later one's part after the
    overlap (every chunk here is its header line, then its window)."""
    head = doc.chunks[0].text.split("\n", 1)[0] + "\n"
    out = doc.chunks[0].text[len(head):]
    for ch in doc.chunks[1:]:
        assert ch.text.startswith(head)
        out += ch.text[len(head) + C.OVERLAP:]
    return out


class TestSeams(unittest.TestCase):
    def runs(self, doc):
        texts = [ch.text for ch in doc.chunks]
        return X._cut_runs(texts, list(range(len(texts))))

    def test_the_readers_windows_are_found_as_runs(self):
        for reader, make in READERS:
            with self.subTest(reader=reader):
                doc = make(prose(9000, 5), "%s-runs" % reader)
                head = doc.chunks[0].text.split("\n", 1)[0] + "\n"
                self.assertEqual(self.runs(doc), [(list(range(len(doc.chunks))), len(head))])
                self.assertGreaterEqual(len(doc.chunks), 4)

    def test_nothing_else_is_a_run(self):
        two = "# One\n" + prose(4000, 6) + "\n# Two\n" + prose(4000, 7)
        doc = file_doc(two, "two-sections")
        runs = self.runs(doc)
        self.assertEqual(len(runs), 2)                  # each section's windows, never joined to the other's
        self.assertEqual(sum(len(r) for r, _h in runs), len(doc.chunks))
        self.assertEqual(self.runs(file_doc(prose(2000, 8), "short")), [])
        texts = ["Item: a\n" + prose(3000, 9), "Item: a\n" + prose(3000, 10)]
        self.assertEqual(X._cut_runs(texts, [0, 1]), [])  # full-length chunks that don't overlap
        doc = note_doc(prose(9000, 5), "shifted")
        texts = [ch.text for ch in doc.chunks]
        self.assertEqual(len(texts), 4)
        texts[1] = texts[1][:-1]                        # the second window one character short: no cut after it
        h = len(texts[0]) - C.WINDOW
        self.assertEqual(X._cut_runs(texts, list(range(len(texts)))), [([0, 1], h), ([2, 3], h)])

    def test_a_run_that_fits_is_one_seam_holding_all_of_it(self):
        doc = page_doc(prose(20000, 12), "whole")
        (run, h), = self.runs(doc)
        texts = [ch.text for ch in doc.chunks]
        (seam,) = X._run_seams(texts, run, h)
        body = window_body(doc)
        self.assertEqual((seam.g0, seam.g1, seam.n), (0, len(body), len(body)))
        self.assertEqual(seam.text, X._slice_prefix(texts[0][:h] + body) + body)
        self.assertEqual(len(seam.members), len(texts))
        step = C.WINDOW - C.OVERLAP
        self.assertEqual(seam.own, tuple(sorted(x for m in range(1, len(texts)) for x in (m * step, m * step + C.OVERLAP))))

    def test_a_long_runs_seams_reach_past_every_cut_and_stay_under_a_slice(self):
        body = prose(300000, 13)
        doc = file_doc(body, "long")
        (run, h), = self.runs(doc)
        texts = [ch.text for ch in doc.chunks]
        with mock.patch.object(X, "_gitleaks_version", lambda: X.BOUNDS_GITLEAKS):
            seams = X._run_seams(texts, run, h)
        r = X._window_bound(texts[0][:h] + body)
        self.assertGreater(len(seams), 3)
        step = C.WINDOW - C.OVERLAP
        cuts = list(range(1, len(run)))
        covered = []
        for s in seams:
            self.assertLessEqual(len(body[s.g0:s.g1].encode("utf-8")), X.SLICE_BYTES)
            self.assertLess(len(s.text.encode("utf-8")) + 43, X.FRAGMENT_MIN_BYTES)
            self.assertEqual(s.text[s.pre:], body[s.g0:s.g1])
            for m in cuts:
                a = m * step
                if a in s.own:
                    covered.append(m)
                    self.assertTrue(s.g0 == 0 or s.g0 < a - r, m)
                    self.assertTrue(s.g1 == len(body) or s.g1 > a + C.OVERLAP + r, m)
                    held = [i for i, _a, _n, _h in s.members]
                    self.assertIn(run[m - 1], held)
                    self.assertIn(run[m], held)
        self.assertEqual(sorted(covered), cuts)          # every cut, by one seam
        with mock.patch.object(X, "_gitleaks_version", lambda: "8.0.0"):
            self.assertIs(X._run_seams(texts, run, h), X.UNSLICEABLE)
        blob = file_doc(body[:100000] + "\n" + rnd(60000, B64) + "\n" + body[:100000], "blob")
        (run, h), = self.runs(blob)
        with mock.patch.object(X, "_gitleaks_version", lambda: X.BOUNDS_GITLEAKS):
            self.assertIs(X._run_seams([ch.text for ch in blob.chunks], run, h), X.UNSLICEABLE)

    def test_a_marked_seams_spans_map_back(self):
        text = "abcdefghij" * 3
        marked, places = X._mark(text, [(2, 5, "x"), (4, 8, "y"), (20, 22, "z")])
        self.assertEqual(marked, "ab[redacted: x+y]ijabcdefghij[redacted: z]cdefghij")
        self.assertEqual(X._unmark(places, 0, 2), (0, 2))
        self.assertEqual(X._unmark(places, 3, 4), (2, 8))       # inside a mark: all it stands for
        self.assertEqual(X._unmark(places, 17, 19), (8, 10))
        self.assertEqual(X._unmark(places, 16, 18), (2, 9))
        i = marked.index("cdefghij", 30)
        self.assertEqual(X._unmark(places, i, len(marked)), (22, 30))
        self.assertEqual(X._unmark(places, 18, i), (9, 22))


class Staging(object):
    def setUp(self):
        self.staging = mkdtemp("hf-cc-st-")
        self.addCleanup(shutil.rmtree, str(self.staging), True)

    def assert_nothing_staged(self):
        self.assertEqual(list(self.staging.glob("scan-*")), [], "scan_and_redact left staged text behind")


@unittest.skipUnless(HAVE_GITLEAKS, "the secret scan needs gitleaks")
class TestSecretsAcrossChunkCuts(Staging, unittest.TestCase):
    def check(self, cases):
        """cases: [(label, doc, secret, across)]. Every document is kept, no chunk withheld, and no stored chunk holds
        a piece of its secret; `across`: the secret is whole in no chunk before the scan (it crosses a cut)."""
        for label, doc, secret, across in cases:
            whole = [ch for ch in doc.chunks if secret in ch.text]
            held = [ch for ch in doc.chunks if any(p in ch.text for p in pieces(secret))]
            self.assertGreater(len(doc.chunks), 1, label)
            self.assertEqual(bool(across), not whole, label)
            if across:
                self.assertGreaterEqual(len(held), 2, label)
        kept, stats = X.redact_docs([d for _l, d, _s, _a in cases], self.staging)
        self.assertEqual(len(kept), len(cases))
        for (label, doc, secret, _a), got in zip(cases, kept):
            with self.subTest(case=label):
                self.assertEqual(got.doc_id, doc.doc_id)
                self.assertEqual(len(got.chunks), len(doc.chunks))
                for ch in got.chunks:
                    self.assertNotEqual(ch.text, X.withheld_line(doc), "a chunk was withheld")
                    left = [p for p in pieces(secret) if p in ch.text]
                    self.assertEqual(left, [], "chunk %d keeps %d piece(s) of the secret" % (ch.seq, len(left)))
        self.assertEqual(stats["chunks_withheld"], 0)
        self.assert_nothing_staged()
        return kept, stats

    def test_a_long_signed_token_on_its_own_line_is_redacted_in_every_chunk(self):
        """A 1,879-character token at offsets 500, 1,200, 1,700, 2,300 and 2,650 of the windowed text: whole in the
        first chunk at 500, across the first cut at the others."""
        cases = []
        for reader, make in READERS:
            for at in (500, 1200, 1700, 2300, 2650):
                token = signed_token()
                doc = make(text_with(token, at), "%s-token-%d" % (reader, at))
                cases.append(("%s at %d" % (reader, at), doc, token, at != 500))
        self.check(cases)

    def test_a_token_the_size_of_a_directory_token_at_many_offsets(self):
        """A 1,934-character token at every 97th offset from 100 to 5,800: across one cut or two, or whole."""
        cases = []
        reader, make = READERS[0]
        for at in range(100, 5800, 97):
            token = signed_token(1934)
            doc = make(text_with(token, at), "token-%d" % at)
            body = window_body(doc)
            s = body.index(token)
            cases.append(("files at %d" % at, doc, token, not any(token in ch.text for ch in doc.chunks)))
            self.assertEqual(s, at)
        self.check(cases)

    def test_a_key_written_as_a_concatenation_or_a_quoted_block_across_a_cut(self):
        cases = []
        for reader, make in READERS:
            for form, build in (("concatenation", concatenated_key), ("quoted", quoted_key)):
                for at in (1800, 2600):
                    key = build(key_lines())
                    doc = make(text_with(key, at), "%s-%s-%d" % (reader, form, at))
                    cases.append(("%s %s at %d" % (reader, form, at), doc, key, True))
        self.check(cases)

    def test_a_secret_inside_one_chunk_is_redacted_and_counted_as_before(self):
        token = signed_token(400)
        doc = file_doc(text_with(token, 1000), "inside")
        kept, stats = self.check([("inside", doc, token, False)])
        self.assertEqual(stats["redactions"], 1)
        self.assertEqual(stats["redactions.jwt"], 1)
        self.assertEqual(kept[0].chunks[0].text, doc.chunks[0].text.replace(token, "[redacted: jwt]"))
        self.assertEqual([ch.text for ch in kept[0].chunks[1:]], [ch.text for ch in doc.chunks[1:]])

    def test_a_document_with_no_secret_is_stored_as_it_was(self):
        docs = [make(prose(9000, 11), "%s-plain" % reader) for reader, make in READERS]
        kept, stats = X.redact_docs(docs, self.staging)
        self.assertEqual([[ch.text for ch in d.chunks] for d in kept], [[ch.text for ch in d.chunks] for d in docs])
        self.assertEqual(stats["redactions"], 0)
        self.assert_nothing_staged()


    def test_a_token_across_a_cut_in_a_long_file(self):
        token = signed_token(1934)
        body = prose(150000, 14)
        at = 150000 // (C.WINDOW - C.OVERLAP) * (C.WINDOW - C.OVERLAP) + 2600      # across a cut near the middle
        doc = file_doc(text_with(token, at, 150000, 14), "long-token")
        self.assertGreater(len(window_body(doc).encode("utf-8")), X.SLICE_BYTES)
        self.check([("long file", doc, token, True)])

    def check_withheld(self, docs, stats_rule, wrap=None):
        if wrap:
            with mock.patch.object(X, "_gitleaks", wrap):
                kept, stats = X.redact_docs(docs, self.staging)
        else:
            kept, stats = X.redact_docs(docs, self.staging)
        self.assertEqual([d.doc_id for d in kept], [d.doc_id for d in docs])
        for got, doc in zip(kept, docs):
            self.assertEqual([ch.text for ch in got.chunks], [X.withheld_line(doc)] * len(doc.chunks))
        self.assertEqual(stats["chunks_withheld"], sum(len(d.chunks) for d in docs))
        n = sum(len(d.chunks) for d in docs)
        self.assertEqual(stats["redactions." + stats_rule] == n, stats_rule in (X.UNSLICEABLE, X.UNSCANNED))
        self.assertGreaterEqual(stats["redactions." + stats_rule], n)
        self.assert_nothing_staged()

    def test_a_long_run_no_seam_can_cover_is_withheld(self):
        body = prose(100000, 15) + "\n" + rnd(60000, B64) + "\n" + prose(100000, 16)
        self.check_withheld([file_doc(body, "blob")], X.UNSLICEABLE)

    def test_a_seam_gitleaks_did_not_read_withholds_its_chunks(self):
        token = signed_token()
        doc = note_doc(text_with(token, 2300), "unread")
        seam_file = "%d.txt" % (len(doc.chunks) + 1)      # its chunks, its meta item, then the seam
        real = X._gitleaks

        def drop_seam_canary(work, in_dir, *canary):
            found = real(work, in_dir, *canary)
            if os.path.basename(in_dir) == "chunks":
                self.assertTrue(os.path.exists(os.path.join(in_dir, seam_file)))
                n = int(seam_file.split(".")[0])
                found[n] = [f for f in found.get(n, []) if f["rule"] != X.CANARY_RULE]
            return found
        self.check_withheld([doc], X.UNSCANNED, drop_seam_canary)

    def test_a_seam_still_holding_a_finding_withholds_its_chunks(self):
        token = signed_token()
        doc = page_doc(text_with(token, 1700), "still")
        n = len(doc.chunks) + 1
        real = X._gitleaks

        def seam_still_finds(work, in_dir, *canary):
            found = real(work, in_dir, *canary)
            if os.path.basename(in_dir) == "check":
                with open(os.path.join(in_dir, "%d.txt" % n), encoding="utf-8") as f:
                    lines = f.read().split("\n")
                found[n] = found.get(n, []) + [{"rule": "jwt", "sl": 2, "sc": 2, "el": len(lines) - 2, "ec": 2}]
            return found
        self.check_withheld([doc], "jwt", seam_still_finds)


if __name__ == "__main__":
    unittest.main()
