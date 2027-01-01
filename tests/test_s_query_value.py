"""test_s_query_value.py: a credential's value in a URL query, every character of it, and what measures it.

    scripts/run-tests.sh test_s_query_value

redact_rules' ls-url-credential takes a URL's query or fragment value named like a credential. RFC 3986 lets a query
hold, unencoded, the unreserved characters (letters, digits, - . _ ~), percent escapes, the sub-delimiters
(! $ & ' ( ) * + , ; =), and : @ / ?; the WHATWG URL Standard, which browsers follow, also leaves [ ] { } | ^ raw in a
query, and none of those ends a URL in prose. The value runs through every one of them but & and ;, which part one
parameter from the next, and the [, up to a # or a blank, as redact.redact_url takes a link's whole value, a ? inside
it or at its start included. The [ ends it because redact_url's own placeholder ([redacted]) and every redaction mark
start with one: a second scan must find nothing in redacted text, and a value of fewer than four characters right
before a mark would run on into it. " < > ` and the backslash end it too, as they end a URL in HTML, Markdown, JSON
and code, and so does a character beyond ASCII, since Thai text has no blank to stop at.

TestQueryValue, without gitleaks: the value class is exactly that set; a value holding any of them, or starting with
one, is taken whole, and redact_url agrees; one starting with a [, a placeholder or a mark, is no match; each
character kept out, the [ among them, ends the value. TestMeasuredFromItsAnchors, without gitleaks: the rule is
measured from its anchors (redact.MEASURED_RULES): on invented texts every match it can make starts at one of the
stretches redact._url_credential_spans gives and lies inside it, the window bound holds the longest, and a blank-free
line of numbers and punctuation with no credential name in it is no long stretch, so the key characters
(redact.RUN_CHARS) stay the ones gitleaks' own one-line rules take. TestQueryValueScanned, with gitleaks: a password
holding a ? or starting with one is redacted whole; a long value across a window cut leaves no part of itself in any
stored chunk; one longer than a seam can hold withholds the chunks around it; a long blank-free line of punctuated
numbers withholds nothing; redact_url's placeholder or a mark after a credential's name is left as it is; and a value
of three characters or fewer right before a credential the scan redacts (a signed link's expiry, say) stays, while
nothing is withheld, in an item or a document. The classes that run gitleaks skip without it, as the other gitleaks
tests do. The texts are invented and the values random: never a real secret.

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

_T = temp_tree("hf-qv-")         # a temp tree for every folder, unless the runner gave one
os.environ.setdefault("HAYFIND_FAKE_MODELS", "1")
os.environ.setdefault("HAYFIND_DRY_MAIL", "1")
require_temp_home("test_s_query_value")

from hayfind import common as C            # noqa: E402
from hayfind import redact as X            # noqa: E402
from hayfind import redact_rules as R      # noqa: E402
from hayfind.readers import files as F     # noqa: E402

import _scanners as SC                     # noqa: E402

REAL = SC.SCANNER.path                     # what the package runs, resolved before any test patches it
HAVE_GITLEAKS = os.path.isabs(REAL) and os.path.isfile(REAL) and os.access(REAL, os.X_OK)
ALNUM = string.ascii_letters.replace("l", "").replace("L", "") + string.digits
DATE = "2026-10-01"
WORDS = ("garden", "compost", "river", "lamp", "window", "orange", "table", "kettle", "bridge", "pencil", "cloud")
STEP = C.WINDOW - C.OVERLAP
# RFC 3986's query characters besides letters and digits: unreserved, a percent escape's %, the sub-delimiters, and
# : @ / ?; and those the WHATWG URL Standard leaves raw in a query besides, but the [ that starts every redaction mark.
# & and ; part one parameter from the next.
QUERY = "-._~" + "%" + "!$&'()*+,;=" + ":@/?"
WHATWG = "]{}|^"
VALUE = QUERY.replace("&", "").replace(";", "") + WHATWG
# What ends a value: the [, what ends a URL in HTML, Markdown, JSON and code, and characters beyond ASCII (Thai, a
# letter with an accent, a dash), besides the blank, & ; and #.
ENDS = "[" + '"<>`' + chr(92) + chr(0xE01) + chr(0xE34) + chr(0xE9) + chr(0x2013) + chr(0x3002)
HEX = "0123456789abcdef"


def rnd(n, alphabet=ALNUM):
    return "".join(secrets.choice(alphabet) for _ in range(n))


def mkdtemp(prefix):
    return Path(os.path.realpath(tempfile.mkdtemp(prefix=prefix, dir="/tmp")))


def prose(n, seed):
    rng = random.Random(seed)
    out, size = [], 0
    while size < n + 200:
        line = " ".join(rng.choice(WORDS) for _ in range(rng.randint(4, 14)))
        out.append(line)
        size += len(line) + 1
    return "\n".join(out)[:n].strip().replace("\n\n", "\n") + "."


def rule():
    (r,) = [r for r in R.RULES if r["id"] == "ls-url-credential"]
    return r


def class_chars(body):
    """The characters of a regex character class's body (ranges expanded; a backslash escapes the character after
    it)."""
    chars, i = set(), 0
    while i < len(body):
        if body[i] == chr(92):
            chars.add(body[i + 1])
            i += 2
        elif body[i + 1:i + 2] == "-" and i + 2 < len(body):
            chars.update(chr(c) for c in range(ord(body[i]), ord(body[i + 2]) + 1))
            i += 3
        else:
            chars.add(body[i])
            i += 1
    return chars


def file_doc(body, name):
    rel = "data/%s.md" % name
    return C.Doc(doc_id="file:" + rel, source="file", title=name, date=DATE, date_last=DATE, path=rel,
                 content_hash=C.sha256_text(body), source_key="1", chunks=F.chunks_for(rel, "md", body, None, DATE),
                 born=zoned(DATE + "T00:00:00"))


def numbers_line(n, seed=3, seps=",:'()!$*"):
    """One blank-free line of about n characters: numbers, each followed by one of seps."""
    rng = random.Random(seed)
    out, size = [], 0
    while size < n:
        piece = "%d.%02d%s" % (rng.randint(0, 9999), rng.randint(0, 99), rng.choice(seps))
        out.append(piece)
        size += len(piece)
    return "".join(out)


class TestQueryValue(unittest.TestCase):
    def test_its_value_class_is_the_query_characters_but_the_parameter_breaks(self):
        want = set(string.ascii_letters + string.digits + VALUE)
        self.assertEqual(class_chars(R.URL_VALUE_CHARS), want)
        self.assertNotIn("[", class_chars(R.URL_VALUE_CHARS))
        self.assertTrue(rule()["regex"].endswith("=[" + R.URL_VALUE_CHARS + "]{4,}"))

    def test_a_value_holding_or_starting_with_any_of_them_is_taken_whole(self):
        rx = re.compile(rule()["regex"])
        for ch in VALUE:
            for value in ("Q" + rnd(5) + ch + rnd(6), rnd(8) + ch, ch + rnd(8)):
                with self.subTest(value=value):
                    for sep in ("&page=2", ";v=1", "#top", " next", "\n", ""):
                        m = rx.search("https://example.com/login?password=" + value + sep)
                        self.assertEqual(m.group(), "?password=" + value)
                    self.assertEqual(X.redact_url("https://example.com/login?password=" + value + "&page=2"),
                                     ("https://example.com/login?password=[redacted]&page=2", True))

    def test_a_value_starting_with_a_bracket_is_no_match(self):
        """redact_url's placeholder and a redaction mark after a credential's name stay as they are, so a link's key
        stays the same and a second scan finds nothing in redacted text."""
        rx = re.compile(rule()["regex"])
        for value in ("[redacted]", "[redacted: github-pat]", "[redacted: card-number]", "[" + rnd(12)):
            with self.subTest(value=value):
                self.assertIsNone(rx.search("https://example.com/cb?token=%s&x=1 ok" % value))
                self.assertEqual(X._url_credential_spans("https://example.com/cb?token=%s&x=1 ok" % value), [])

    def test_each_character_kept_out_ends_the_value(self):
        rx = re.compile(rule()["regex"])
        self.assertEqual(class_chars(R.URL_VALUE_CHARS) & set(ENDS), set())
        for ch in ENDS:
            with self.subTest(ch="U+%04X" % ord(ch)):
                value = "Q" + rnd(9)
                m = rx.search("https://example.com/cb?token=%s%s%s next" % (value, ch, rnd(6)))
                self.assertEqual(m.group(), "?token=" + value)

    def test_a_question_mark_inside_a_value_is_not_a_new_query(self):
        rx = re.compile(rule()["regex"])
        value = "Tr0ub4dor?Horse9?x=1"
        m = rx.search("open https://example.com/a?token=%s&next=home now" % value)
        self.assertEqual(m.group(), "?token=" + value)


class TestMeasuredFromItsAnchors(unittest.TestCase):
    def test_it_is_a_measured_rule_and_the_key_characters_stay_gitleaks_own(self):
        self.assertIn("ls-url-credential", X.MEASURED_RULES)
        self.assertNotIn("ls-url-credential", X.ONE_LINE_RULES)
        self.assertEqual([c for c in "!$'()*,:?" + WHATWG if c in X.RUN_CHARS], [])

    def every_match(self, text):
        """[(start, end)]: the longest match the rule's regex makes at every place it can start."""
        rx = re.compile(rule()["regex"])
        out = []
        for p in range(len(text)):
            if text[p] in "?&;#":
                m = rx.match(text, p)
                if m:
                    out.append(m.span())
        return out

    def test_every_match_lies_in_a_measured_stretch_from_its_anchor(self):
        rng = random.Random(7)
        names = ["token", "password", "x-amz-signature", "api_key", "my.session.id", "rlkey", "page", "q", "id",
                 "access_token", "X-Goog-Credential", "PASSWD", "to" + chr(0x212A) + "en", chr(0x17F) + "ecret"]
        pieces = ["?", "&", ";", "#", "=", " ", "\n", "/", ":", "@", "!", "'", "(", ")", ",", "$", "*", "+", "%2F",
                  "-", ".", "_", "~", "a", "Z", "9", "k", chr(0x17F), chr(0x212A), chr(0xFC)]
        pieces += list("[" + WHATWG + '"<>`')
        found = 0
        for _ in range(400):
            parts = []
            for _k in range(rng.randint(1, 30)):
                if rng.random() < 0.35:
                    parts.append(rng.choice("?&;#") + rng.choice(names) + "=")
                else:
                    parts.append("".join(rng.choice(pieces) for _j in range(rng.randint(1, 12))))
            text = "".join(parts)
            spans = X._url_credential_spans(text)
            bound = X._url_credential_bound(text)
            for s, e in self.every_match(text):
                found += 1
                self.assertTrue(any(a <= s and e <= z for a, z in spans), (text, s, e, spans))
                self.assertLessEqual(len(text[s:e].encode("utf-8")), bound)
                self.assertLessEqual(len(text[s:e].encode("utf-8")), X._window_bound(text))
        self.assertGreater(found, 300)

    def test_a_long_value_is_measured_whole(self):
        value = "".join(secrets.choice(string.ascii_letters + string.digits + VALUE) for _ in range(30000))
        text = "see https://example.com/cb?signature=" + value + "&x=1 ok"
        (span,) = X._url_credential_spans(text)
        self.assertEqual(text[span[0]:span[1]], "?signature=" + value)
        self.assertGreaterEqual(X._window_bound(text), len("?signature=" + value))

    def test_a_blank_free_line_of_punctuated_numbers_is_no_long_stretch(self):
        for seps in (",:'()!$*", ",:'()!$*?"):
            with self.subTest(seps=seps):
                line = numbers_line(200000, seps=seps)
                self.assertGreater(len(line), 200000)
                self.assertEqual(X._url_credential_spans(line), [])
                self.assertLess(X._window_bound(line), 4 * X.LONGEST_BOUNDED_MATCH)
                text = prose(20000, 1) + "\n" + line + "\n" + prose(20000, 2)
                cuts = [(c, c + C.OVERLAP) for c in range(STEP, len(text) - C.WINDOW, STEP)]
                for (lo, hi), (c1, c2) in zip(X._cut_stretches(text, cuts), cuts):
                    self.assertLess(hi - lo, c2 - c1 + 2 * 3 * X.LONGEST_BOUNDED_MATCH + 3)


class Staging(object):
    def setUp(self):
        self.staging = mkdtemp("hf-qv-st-")
        self.addCleanup(shutil.rmtree, str(self.staging), True)

    def assert_nothing_staged(self):
        self.assertEqual(list(self.staging.glob("scan-*")), [], "scan_and_redact left staged text behind")


@unittest.skipUnless(HAVE_GITLEAKS, "the secret scan needs gitleaks")
class TestQueryValueScanned(Staging, unittest.TestCase):
    def test_a_password_holding_or_starting_with_a_question_mark_is_redacted_whole(self):
        items, values = [], {}
        for n, value in enumerate(("Tr0ub4dor?Horse9", "?Tr0ub4dorHorse9", "Q" + rnd(6) + "?" + rnd(6) + "?")):
            values[str(n)] = value
            items.append((str(n), "sign in at https://example.com/login?password=%s&next=home today\n" % value))
        out = X.scan_and_redact(items, self.staging)
        self.assert_nothing_staged()
        for key, text in items:
            with self.subTest(value=values[key]):
                red, n, rules = out[key]
                self.assertEqual(red, text.replace("?password=" + values[key], "[redacted: ls-url-credential]"))
                self.assertEqual(rules, ["ls-url-credential"])

    def test_a_placeholder_or_a_mark_after_a_name_is_left_as_it_is(self):
        items = [("link", "link https://example.com/cb?token=[redacted]&x=1 ok\n"),
                 ("mark", "see https://example.com/cb?token=[redacted: github-pat]&x=1 ok\n")]
        out = X.scan_and_redact(items, self.staging)
        self.assert_nothing_staged()
        for key, text in items:
            with self.subTest(key=key):
                self.assertEqual(out[key], (text, 0, []))

    def test_a_short_value_before_a_redacted_one_stays_and_nothing_is_withheld(self):
        """The first pass leaves a value of three characters or fewer and redacts the credential after it, whose mark
        then follows that short value directly: the second scan must not read the two as one value."""
        items, short, secret = [], {}, {}
        for n in range(4):
            for sep in "&;#":
                key = "%d%s" % (n, sep)
                short[key], secret[key] = rnd(n), rnd(14)
                items.append((key, "see https://example.com/cb?token=%s%spassword=%s ok\n" % (short[key], sep,
                                                                                               secret[key])))
        signed = {
            "amz": ("get https://files.example.com/f.txt?X-Amz-Algorithm=AWS4-HMAC-SHA256&X-Amz-Credential=" + rnd(20) +
                    "/20261201/us-east-1/s3/aws4_request&X-Amz-Date=20261201T000000Z&X-Amz-Expires=300"
                    "&X-Amz-SignedHeaders=host&X-Amz-Signature=" + rnd(64, HEX) + " ok\n", "&X-Amz-Expires=300"),
            "goog": ("get https://store.example.com/b/o?X-Goog-Algorithm=GOOG4-RSA-SHA256&X-Goog-Credential=" +
                     rnd(20) + "&X-Goog-Date=20261201T000000Z&X-Goog-Expires=900&X-Goog-SignedHeaders=host"
                     "&X-Goog-Signature=" + rnd(64, HEX) + " ok\n", "&X-Goog-Expires=900")}
        items += [(key, text) for key, (text, _) in signed.items()]
        out = X.scan_and_redact(items, self.staging)
        self.assert_nothing_staged()
        for key, text in items:
            with self.subTest(key=key):
                red, n, rules = out[key]
                self.assertIsNotNone(red, "withheld")
                self.assertIn("ls-url-credential", rules)
                if key in signed:
                    self.assertIn(signed[key][1] + "[redacted: ", red)
                    self.assertNotIn(text.split("Signature=")[1].split()[0], red)
                else:
                    self.assertIn("?token=%s[redacted: " % short[key], red)
                    self.assertNotIn(secret[key], red)
        text, expiry = signed["amz"]
        doc = file_doc(prose(3000, 10) + "\n" + text + prose(3000, 11), "signed-link")
        kept, stats = X.redact_docs([doc], self.staging)
        self.assertEqual(stats["chunks_withheld"], 0)
        stored = "".join(ch.text for ch in kept[0].chunks)
        self.assertIn(expiry + "[redacted: ", stored)
        self.assertNotIn(text.split("Signature=")[1].split()[0], stored)
        self.assert_nothing_staged()

    def test_a_long_value_across_a_cut_leaves_no_part_in_any_chunk(self):
        value = "".join(secrets.choice(ALNUM + "?!,:'()*$" + WHATWG) for _ in range(6000))
        url = "https://example.com/cb?signature=" + value
        at = 3 * STEP - 2500
        body = prose(at - 1, 4)[:at - 1].ljust(at - 1, "x") + "\n" + url + "\n" + prose(12000, 5)
        doc = file_doc(body, "long-value")
        self.assertFalse(any(url in ch.text for ch in doc.chunks))
        kept, stats = X.redact_docs([doc], self.staging)
        self.assertEqual(stats["chunks_withheld"], 0)
        for ch in kept[0].chunks:
            for i in range(0, len(value) - 16, 8):
                self.assertNotIn(value[i:i + 16], ch.text, ch.seq)
        self.assert_nothing_staged()

    def test_a_value_longer_than_a_seam_withholds_the_chunks_around_it(self):
        value = "".join(secrets.choice(ALNUM + "?!,:'()*$") for _ in range(100000))
        body = prose(30000, 6) + "\nhttps://example.com/cb?token=" + value + "\n" + prose(30000, 7)
        doc = file_doc(body, "huge-value")
        kept, stats = X.redact_docs([doc], self.staging)
        self.assertGreater(stats["chunks_withheld"], 30)
        for ch in kept[0].chunks:
            for i in range(0, len(value) - 16, 997):
                self.assertNotIn(value[i:i + 16], ch.text, ch.seq)
        self.assert_nothing_staged()

    def test_a_long_blank_free_line_of_punctuated_numbers_withholds_nothing(self):
        body = prose(20000, 8) + "\n" + numbers_line(200000) + "\n" + prose(20000, 9)
        doc = file_doc(body, "series")
        kept, stats = X.redact_docs([doc], self.staging)
        self.assertEqual(stats["chunks_withheld"], 0)
        self.assertEqual([ch.text for ch in kept[0].chunks], [ch.text for ch in doc.chunks])
        self.assert_nothing_staged()


if __name__ == "__main__":
    unittest.main()
