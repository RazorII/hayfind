"""test_s_escaped_keys.py: a key written with Markdown's backslash escapes goes as the same key without them does.

    scripts/run-tests.sh test_s_escaped_keys

Markdown lets a backslash stand before any ASCII punctuation, and an app that exports Markdown writes many of them. The
scan reads each text that holds one a second time without them (redact._plain). TestPlain, without gitleaks: what counts
as an escape, and the way back to the text as written. TestKeys: keys of many kinds in a text, each compared with the same
text without its escapes; in a file, a conversation, a note, their titles, extra strings, links and session files, in
windows cut from one text, over a section's join and in a text long enough to be sliced; and what a scan without its
canary, or with a finding left, withholds. TestOrdinary: Windows paths, LaTeX, regular expressions and escaped Markdown
stay as they are. The texts are invented and the keys random: never a real secret; no line of this file spells a key's
marker out.

stdlib only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import os
import random
import re
import secrets
import string
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from _harness import require_temp_home, temp_tree  # noqa: E402

_T = temp_tree("hf-ek-")         # a temp tree for every folder, unless the runner gave one
os.environ.setdefault("HAYFIND_FAKE_MODELS", "1")
os.environ.setdefault("HAYFIND_DRY_MAIL", "1")
require_temp_home("test_s_escaped_keys")

from hayfind import common as C            # noqa: E402
from hayfind import redact as X            # noqa: E402

import _scanners as SC                     # noqa: E402

REAL = SC.SCANNER.path                     # what the package runs, resolved before any test patches it
HAVE_GITLEAKS = os.path.isabs(REAL) and os.path.isfile(REAL) and os.access(REAL, os.X_OK)
ALNUM = string.ascii_letters.replace("l", "").replace("L", "") + string.digits      # never "false" or "null"
B = "\\"
DASHES = "-" * 5
MARK = re.compile(r"\[redacted: [^\]\n]*\]")
WORDS = ("garden", "compost", "river", "lamp", "window", "orange", "table", "kettle", "bridge", "pencil", "cloud")


def rnd(n, alphabet=ALNUM):
    return "".join(secrets.choice(alphabet) for _ in range(n))


def escaped(t, times=1):
    """t with `times` backslashes before every ASCII punctuation character."""
    return "".join(B * times + c if c in string.punctuation else c for c in t)


def keys():
    """{kind: a line with one invented key of it}, built from parts."""
    pem = DASHES + "%s RSA PRIVATE" + " KEY" + DASHES
    return {
        "github": "the bot uses " + "ghp" + "_" + rnd(36) + " for now",
        "slack": "post to https://hooks." + "slack.com/services/T" + rnd(8, string.ascii_uppercase) + "/B"
                 + rnd(8, string.ascii_uppercase) + "/" + rnd(24),
        "stripe": "charge with sk" + "_live_" + rnd(24),
        "gitlab": "mirror: glpat" + "-" + rnd(20),
        "url": "clone https://robin:" + rnd(7) + "!" + rnd(9) + "@git.example.com/a.git",
        "query": "open https://files.example.com/x?access_token=" + rnd(30) + "&page=2",
        "curl": "curl -%s robin:" % "u" + rnd(8) + "%" + rnd(8) + " https://api.example.com/v1",
        "app": "app-password: " + " ".join(rnd(4, "abcdefghijkmnopqrstuvwxyz") for _ in range(4)),
        "pem": pem % "BEGIN" + "\n" + "\n".join(rnd(64, ALNUM + "+/") for _ in range(6)) + "\n" + pem % "END",
    }


def doc(source, doc_id, chunks, title="Plan", extra=None, links=(), files=(), gaps=()):
    path = doc_id.split(":", 1)[1]
    return C.Doc(doc_id=doc_id, source=source, title=title, path=path, date="2026-10-01", date_last=None,
                 content_hash="h", source_key="k", extra=extra or {}, links=list(links), files=list(files), gaps=list(gaps),
                 chunks=[C.ChunkIn(seq=i, text=t, date="2026-10-01") for i, t in enumerate(chunks)])


class TestPlain(unittest.TestCase):
    def test_what_an_escape_is(self):
        for c in string.punctuation:
            if c != B:
                self.assertEqual(X._plain("a" + B + c + "b").text, "a" + c + "b", c)
                self.assertEqual(X._plain("a" + B * 2 + c + "b").text, "a" + c + "b", c)
        for t in ("C:" + B + "Users" + B + "robin", B + "alpha + " + B + "beta", B + "d{3}", "a" + B + "nb", "plain_text",
                  "ends with one" + B, B + " blank", B + "\u00e9", ""):
            self.assertIsNone(X._plain(t), t)

    def test_the_way_back(self):
        rand = random.Random(20261224)
        for _ in range(300):
            t = "".join(rand.choice(("a", "\u00e9", "_", "\n", B, B * 2, B * 3, "-", "\U0001d11e")) for _ in range(30))
            v = X._plain(t)
            if v is None:
                continue
            for i, c in enumerate(v.text):               # every character stands where the view says
                a, z = v.back(i, i + 1)
                self.assertEqual((t[a:z], z), (c, a + 1), (t, i))
            a, z = v.back(3, 9)
            self.assertEqual(X._ESCAPES.sub("", t[a:z]), v.text[3:9])

    def test_gitleaks_gets_more_time_for_the_texts_without_their_escapes(self):
        """By their share of the bytes, and never past four times the limit; without any it keeps the limit."""
        for more, times in ((0, 1), (100, 2), (200, 3), (900, 4)):
            self.assertEqual(X._timeout([(0, "a" * 100), (1, "b" * more)], [1]), times * X.TIMEOUT_S, more)
        self.assertEqual(X._timeout([], []), X.TIMEOUT_S)

    def test_a_long_run_of_backslashes_is_read_once(self):
        got = []
        for n in (50000, 400000):
            t = (B * n + "a") + (B * n + "_")
            t0 = time.process_time()
            self.assertEqual(X._plain(t).text, B * n + "a_")
            got.append(time.process_time() - t0)
        self.assertLess(got[1], 5)                       # a pattern that starts anew at each one takes minutes


@unittest.skipUnless(HAVE_GITLEAKS, "gitleaks isn't installed")
class Scans(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp(prefix="ek-", dir=_T))

    def scan(self, texts, **kw):
        res = X.scan_and_redact(list(enumerate(texts)), self.d, **kw)
        return [res[i] for i in range(len(texts))]

    def docs(self, *docs):
        kept, stats = X.redact_docs(list(docs), self.d)
        return kept, stats


class TestKeys(Scans):
    def test_as_the_same_text_without_escapes(self):
        """Each kind, with one backslash before every punctuation character and with two (a JSON string's): what is left
        is what is left of the plain text, with its escapes, and nothing beside the key is missing."""
        for times in (1, 2):
            ks = keys()
            plain = ["Before it, a word_or two.\n%s\nAfter (it), the rest.\n" % k for k in ks.values()]
            want = self.scan(plain)
            got = self.scan([escaped(t, times) for t in plain])
            for kind, t, w, g in zip(ks, plain, want, got):
                with self.subTest(kind=kind, times=times):
                    self.assertGreaterEqual(w[1], 1)
                    self.assertIsNotNone(g[0], g)
                    self.assertLessEqual(set(g[2]), set(w[2]))       # one of the names of a key block's is enough
                    parts = MARK.split(g[0])
                    self.assertEqual("".join(X._ESCAPES.sub("", p + "_")[:-1] for p in parts), "".join(MARK.split(w[0])))
                    self.assertTrue(g[0].startswith(escaped("Before it, a word_or two.\n", times)))
                    self.assertTrue(g[0].endswith(escaped("After (it), the rest.\n", times)))

    def test_one_escape_is_enough(self):
        k = "ghp" + "_" + rnd(36)
        a, b, c = self.scan(["with %s." % k.replace("_", B + "_"), "%s%s and %s" % (B, "*x*", k), "`%s`" % k])
        self.assertEqual(a[0], "with [redacted: github-pat].")
        self.assertEqual(b[0], B + "*x* and [redacted: github-pat]")
        self.assertEqual((a[1], b[1], c[1]), (1, 1, 1))

    def test_every_place_of_a_document(self):
        k = "ghp" + B + "_" + rnd(36)
        bare = k.replace(B, "")
        link = C.Link(url_norm="https://example.com/" + k, kind="x", ts=None)
        file_ = C.FileRef(path="/Users/example/" + k + ".txt", op="read", ts=None)
        docs = [doc("file", "file:a.md", ["a.md\nThe key is %s, he said." % k], title="Key " + k),
                doc("convo", "convo:" + "1" * 8, ["Robin\nUse %s here" % k], links=[link], files=[file_]),
                doc("note", "note:n1", ["Note\n%s" % k], title=k),
                doc("reminder", "reminder:r1", ["Reminder\nrenew %s" % k])]
        kept, stats = self.docs(*docs)
        self.assertEqual(len(kept), 4)
        self.assertNotIn(bare[4:], repr(kept))
        self.assertEqual(kept[0].chunks[0].text, "a.md\nThe key is [redacted: github-pat], he said.")
        self.assertEqual(kept[0].title, "Key [redacted: github-pat]")
        self.assertEqual(stats.get("chunks_withheld", 0), 0)
        kept, stats = self.docs(doc("file", "file:%s.md" % k, ["x\ny"]))         # the path is its id
        self.assertEqual((kept, stats["refused_secret_path"]), ([], 1))

    def test_in_windows_and_over_a_join(self):
        """A long escaped key at places around a cut leaves no part of itself in either chunk; and a key whose rule needs
        an escaped word that stands in the section before."""
        head = "eyJhbGciOiJSUzI1NiIsInR5cCI6IkpXVCJ9"      # {"alg":"RS256","typ":"JWT"}
        rand = random.Random(3)
        for at in (C.WINDOW - 700, C.WINDOW - 300, C.WINDOW - 20):
            key = head + "." + "eyJ" + rnd(500) + "." + rnd(300, ALNUM + "-_").strip("-_")
            fill = lambda n: "".join(rand.choice(WORDS) + rand.choice((" ", " ", ".\n")) for _ in range(n))[:n]
            text = fill(at)[:-1] + "\n" + escaped(key) + "\n" + fill(3000)
            chunks = ["a.md\n" + w for w in C.windows(text)]
            self.assertGreater(len(chunks), 1)
            kept, stats = self.docs(doc("file", "file:a.md", chunks))
            stored = "\n".join(c.text for c in kept[0].chunks)
            bits = [p for p in re.split(r"[^A-Za-z0-9]+", key) if len(p) > 12]
            self.assertFalse([b for b in bits if b[:12] in stored or b[-12:] in stored], at)
            self.assertEqual(stats.get("chunks_withheld", 0), 0)
        pw = " ".join(rnd(4, "abcdefghijkmnopqrstuvwxyz") for _ in range(4))
        kept, _stats = self.docs(doc("file", "file:b.md", ["b.md\nMail: the app" + B + "-password", "b.md\nis " + pw + " now"]))
        self.assertNotIn(pw, kept[0].chunks[1].text)

    def test_what_one_window_shows_goes_from_the_other(self):
        """An app password whose word, escaped, stands in the heading alone: the window that begins with it shows it,
        and the window before, where the same words lie far below that heading, loses it as well."""
        rand = random.Random(5)
        fill = lambda n: (" ".join(rand.choice(WORDS) for _ in range(n)))[:n]
        for word in ("app-password", "app" + B + "-password"):
            pw = " ".join(rnd(4, "abcdefghijkmnopqrstuvwxyz") for _ in range(4))
            text = fill(C.WINDOW - 300 + 12) + " " + pw + " " + fill(2500)
            chunks = ["b.md > Mail " + word + "\n" + w for w in C.windows(text)]
            self.assertEqual([pw in c for c in chunks], [True, True])
            kept, _stats = self.docs(doc("file", "file:b.md", chunks))
            self.assertEqual([pw in c.text for c in kept[0].chunks], [False, False], word)

    def test_in_a_text_long_enough_for_slices(self):
        rand = random.Random(4)
        words = lambda n: "".join(rand.choice(WORDS) + rand.choice((" ", B + "_", ".\n")) for _ in range(n))
        ks = [("ghp" + "_" + rnd(36)) for _ in range(6)]
        t = "".join(words(6000) + "\n" + k.replace("_", B + "_") + "\n" for k in ks)
        self.assertGreater(len(t), 2 * X.FRAGMENT_MIN_BYTES)
        (red, n, _rules), = self.scan([t])
        want = t
        for k in ks:
            want = want.replace(k.replace("_", B + "_"), "[redacted: github-pat]")
        self.assertEqual((red, n), (want, 6))

    def test_what_isnt_read_or_not_clean_is_withheld(self):
        k = "ghp" + "_" + rnd(36)
        texts = ["a" + B + "_b", "nothing", "x" + B + "_y " + k]
        real = X._run_scanner

        def lost(work, d, canary=None, timeout=None):    # the canary of every text without its escapes is missing
            found = real(work, d, canary, timeout)
            return {i: [f for f in fs if i < 3 or i == max(found)] for i, fs in found.items()}
        with mock.patch.object(X, "_run_scanner", lost):
            got = self.scan(texts)
        self.assertEqual([g[0] for g in got], [None, "nothing", None])
        self.assertIn(X.UNSCANNED, got[0][2])
        both = "%s and %s" % (k.replace("_", B + "_"), "ghp" + "_" + rnd(36))
        with mock.patch.object(X, "_beside", lambda spans, own: []):             # it was found and not redacted
            (red, _n, rules), = self.scan([both])
        self.assertIsNone(red)
        self.assertIn("github-pat", rules)


ORDINARY = {
    "windows": r"Copy C:\Users\Public\.config\app\_cache\2026-10-01\(old)\file_name.txt to \\server\share$\#archive\.",
    "latex": r"\[ \frac{\alpha\_1}{\beta\,x} \leq \{ a \mid b \} \]  \texttt{sk\_test\_name} \% done \& \$5 \\ \hline",
    "regex": r"^https?:\/\/[^:]+:[^@]+@[\w\.-]+\/(\d{4})\-(\d{2})\?token\=(.*)$ and (\/\/.+:.*@) and \.\*\+\?\|\[\]",
    "markdown": r"1\. A \*star\*, a \_line\_, \[a link\]\(https\://example.com/a\_b\) and a \`tick\` \- so \"it\" says\!",
    "json": r'{\"password_hint\": \"the usual\", \"token_count\": 512, \"path\": \"C:\\Users\\Public\"}',
}


class TestOrdinary(Scans):
    def test_nothing_is_lost(self):
        for kind, t in ORDINARY.items():
            with self.subTest(kind=kind):
                (red, n, rules), = self.scan([t])
                self.assertEqual((red, n, rules), (t, 0, []))

    def test_a_password_in_an_escaped_link_isnt_a_pattern(self):
        pw = rnd(12) + "!"
        (red, n, _r), = self.scan([r"see https:\/\/robin:%s@db.example.com\/x and https:\/\/[^:]+:[^@]+@" % pw])
        self.assertEqual(n, 1)
        self.assertNotIn(pw, red)
        self.assertTrue(red.endswith(r"@"), red)


if __name__ == "__main__":
    unittest.main()
