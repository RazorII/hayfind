"""test_s_rule_edges.py: three edges of the secret scan's text and rules.

    scripts/run-tests.sh test_s_rule_edges

A document's title, extra strings, links and session-file paths are scanned as one meta item of tagged lines, a line
break inside a value written as an escape. TestMetaLineBreaks: the escape is followed by a space, so a rule that
wants a word boundary or a blank before a key still sees one after a line break, and reading the item back gives
every value as it was; with gitleaks, a key on the line after a title's first line is redacted as one after a space
is, in a title and in an extra string, with a carriage return too, and a key's lines in a title are still redacted;
the key-lines rule reads the escape with its space, within the window bound.

ls-google-app-password runs on any text holding the words "app password", so its four groups of four lowercase
letters or sixteen in a row could match prose anywhere in a chunk, or anywhere in a sliced item through the slice
prefix. TestAppPasswordNearItsWords, with gitleaks: such words mid-sentence, far from "app password", are stored as
they are, in a chunk and in a sliced item; a password near the words, or alone on its line (after a label at most),
is still redacted; and a word the first pass left is left again by the second, even where a redaction brought it
closer to the words.

ls-url-credential takes a URL's query or fragment value named like a credential. TestUrlCredentialValue: its value
runs on through every character RFC 3986 lets a query value hold up to the next & ; # or blank (! * $ ' ( ) , : @ ?
among them), and the ] { } | ^ the WHATWG URL Standard leaves raw in a query (its [ ends the value, since every
redaction mark starts with one), as redact.redact_url takes a link's whole value, and the rule is measured from its
anchors (MEASURED_RULES), so the window bound holds a value however it is punctuated; with gitleaks, a password
holding any of them is redacted whole, and the parameter after it is kept.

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

import _scanners as SC                     # noqa: E402

REAL = SC.SCANNER.path                     # what the package runs, resolved before any test patches it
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


LOWER = "abcdefghijkmnopqrsuvwxyz"            # no l or t: a random password never holds "null", "true" or "false"
PROSE = ("garden", "compost", "river", "lamp", "window", "orange", "table", "kettle", "bridge", "pencil", "cloud")


def group4():
    return " ".join(rnd(4, LOWER) for _ in range(4))


def filler(n, seed=1):
    rng = random.Random(seed)
    out = []
    while len(" ".join(out)) < n:
        out.append(rng.choice(PROSE))
    return " ".join(out)[:n].strip()


@unittest.skipUnless(HAVE_GITLEAKS, "the secret scan needs gitleaks")
class TestAppPasswordNearItsWords(Staging, unittest.TestCase):
    RULE = "ls-google-app-password"

    def scan(self, items):
        out = X.scan_and_redact(items, self.staging)
        self.assert_nothing_staged()
        return out

    def test_words_mid_sentence_far_from_the_words_are_kept(self):
        text = ("Steps to make an app password for the mail client.\n" + filler(300) + "\nPress create and then"
                " copy this into the settings, which is among the responsibilities of whoever runs the mail.\n")
        self.assertEqual(self.scan([("far", text)])["far"], (text, 0, []))

    def test_a_password_near_the_words_or_alone_on_its_line_is_redacted(self):
        mark = "[redacted: %s]" % self.RULE
        near, labelled, joined, alone = group4(), group4(), rnd(16, LOWER), group4()
        items = [("near", "my Google app password is %s for the laptop\n" % near),
                 ("after", "%s is the app password for mail\n" % near),
                 ("list", "App passwords\n" + filler(300) + "\nMail: %s\nCalendar - %s\n" % (labelled, joined)),
                 ("alone", "the app password is below\n" + filler(400) + "\n" + alone + "\n" + filler(50) + "\n")]
        out = self.scan(items)
        for key, text in items:
            with self.subTest(item=key):
                red, n, rules = out[key]
                self.assertIsNotNone(red)
                self.assertGreaterEqual(rules.count(self.RULE), 1)
                for secret in (near, labelled, joined, alone):
                    self.assertNotIn(secret, red)
                self.assertIn(mark, red)

    def test_a_word_the_first_pass_left_is_left_again(self):
        token = "eyJ" + rnd(30) + ".eyJ" + rnd(300) + "." + rnd(40)
        text = "app password\n" + token + "\nthe responsibilities of the team\n"
        red, n, rules = self.scan([("t", text)])["t"]
        self.assertEqual(red, text.replace(token, "[redacted: jwt]"))
        self.assertEqual(rules, ["jwt"])

    def test_words_mid_sentence_in_a_sliced_item_are_kept(self):
        body = ("the app password is below\n" + (filler(990, 3) + "\n") * 80 + "then copy this into the box\n"
                + (filler(990, 4) + "\n") * 80)
        self.assertGreaterEqual(len(body.encode("utf-8")), X.FRAGMENT_MIN_BYTES)
        self.assertEqual(self.scan([("big", body)])["big"], (body, 0, []))


SPECIAL = "!*$'(),:@?"              # characters RFC 3986 lets a query value hold besides letters, digits and -._~%+/=
SPECIAL += "]{}|^"                  # and those the WHATWG URL Standard leaves raw in a query besides, but the [


def url_rule():
    (rule,) = [r for r in R.RULES if r["id"] == "ls-url-credential"]
    return rule


class TestUrlCredentialValue(unittest.TestCase):
    def test_the_value_runs_on_through_every_query_character(self):
        rx = re.compile(url_rule()["regex"])
        for ch in SPECIAL:
            with self.subTest(ch=ch):
                value = "Q" + rnd(5) + ch + rnd(6)
                for sep in ("&page=2", ";v=1", "#top", " next", ""):
                    m = rx.search("https://example.com/login?password=" + value + sep)
                    self.assertEqual(m.group(), "?password=" + value)
                self.assertEqual(X.redact_url("https://example.com/login?password=" + value + "&page=2"),
                                 ("https://example.com/login?password=[redacted]&page=2", True))

    def test_a_closing_parenthesis_or_quote_after_the_value_goes_with_it(self):
        """The value class holds ) and ', so the one that closes a Markdown link or a quoted string right after the
        value is taken with it: a lost character in the stored text, never a part of the value left in it."""
        rx = re.compile(url_rule()["regex"])
        value = "Q" + rnd(11)
        for text, closing in (("see [the link](https://example.com/cb?token=%s) and more" % value, ")"),
                              ("url = 'https://example.com/cb?token=%s'\n" % value, "'"),
                              ("open https://example.com/cb?token=%s, then sign in" % value, ",")):
            with self.subTest(closing=closing):
                self.assertEqual(rx.search(text).group(), "?token=" + value + closing)

    def test_its_value_is_measured_from_its_anchors(self):
        value_class = R.URL_VALUE_CHARS
        self.assertTrue(url_rule()["regex"].endswith("=[" + value_class + "]{4,}"))
        chars = set()
        i = 0
        while i < len(value_class):
            if value_class[i] == chr(92):           # an escaped character: itself
                chars.add(value_class[i + 1])
                i += 2
            elif value_class[i + 1:i + 2] == "-" and i + 2 < len(value_class):
                chars.update(chr(c) for c in range(ord(value_class[i]), ord(value_class[i + 2]) + 1))
                i += 3
            else:
                chars.add(value_class[i])
                i += 1
        self.assertTrue(set(SPECIAL) <= chars)
        self.assertIn("ls-url-credential", X.MEASURED_RULES)
        for ch in SPECIAL:
            with self.subTest(ch=ch):
                value = "Q" + rnd(5) + ch * 3000 + rnd(6)
                text = "see https://example.com/login?password=%s&page=2 ok" % value
                self.assertGreaterEqual(X._window_bound(text), len("?password=" + value))


@unittest.skipUnless(HAVE_GITLEAKS, "the secret scan needs gitleaks")
class TestUrlCredentialValueScanned(Staging, unittest.TestCase):
    def test_a_password_holding_any_of_them_is_redacted_whole(self):
        items, values = [], {}
        for n, ch in enumerate(SPECIAL):
            value = "Q" + rnd(5) + ch + rnd(6)
            values[str(n)] = value
            items.append((str(n), "sign in at https://example.com/login?password=%s&page=2 today\n" % value))
        out = X.scan_and_redact(items, self.staging)
        self.assert_nothing_staged()
        for key, text in items:
            with self.subTest(ch=SPECIAL[int(key)]):
                red, n, rules = out[key]
                self.assertEqual(red, text.replace("?password=" + values[key], "[redacted: ls-url-credential]"))
                self.assertEqual(rules, ["ls-url-credential"])


if __name__ == "__main__":
    unittest.main()
