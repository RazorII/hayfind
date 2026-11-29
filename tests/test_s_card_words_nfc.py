"""test_s_card_words_nfc.py: a card word whose accented letter is written as a plain letter and a combining mark,
as a PDF's text layer often gives it, counts as that word, so a card number beside it is redacted; the composed
words, and texts NFC leaves alone, come out as before.

    scripts/run-tests.sh test_s_card_words_nfc

redact_cards takes the 40 characters on each side of a card-shaped number, counted in the text as written, and looks
for a word of CARD_WORDS in that stretch casefolded, then, if none is there, in the same stretch put in NFC and
casefolded. TestDecomposed: each card word that NFD changes (those with an accented letter), decomposed, before and
after the number, in capitals and on a whole line written decomposed, beside a number that passes Luhn, is redacted,
and the rest of the text comes back as it was written, still decomposed; for the words whose decomposed form holds
no other card word, the NFC step is what finds them. A number that isn't a card's, or one on an exempt line, stays
as it was beside a decomposed word too. TestComposed: the same words composed are redacted as before, and a
compatibility form NFC leaves alone (a fullwidth word) isn't a card word, as before. TestAsWritten: a word found as
written still counts when a mark that composes with its last letter follows it, though NFC would make it another
word. TestTheWindow: the 40 characters are counted before NFC, so a decomposed word, longer as written than
composed, counts within 40 characters as written and not beyond. The numbers are made up here and pass Luhn: never a
real card.

stdlib only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import os
import random
import string
import unicodedata
import unittest

from _harness import require_temp_home, temp_tree  # noqa: E402

_T = temp_tree("hf-cn-")         # a temp tree for every folder, unless the runner gave one
os.environ.setdefault("HAYFIND_FAKE_MODELS", "1")
os.environ.setdefault("HAYFIND_DRY_MAIL", "1")
require_temp_home("test_s_card_words_nfc")

from hayfind import redact as X            # noqa: E402

RED = "[redacted: card-number]"


def nfd(s):
    return unicodedata.normalize("NFD", s)


def written(text):
    """Whether a card word is in the text as written: casefolded, without NFC."""
    return any(w in text.casefold() for w in X.CARD_WORDS)


# The card words NFD changes, and of those the ones whose decomposed form holds no other card word.
ACCENTED = tuple(w for w in X.CARD_WORDS if nfd(w) != w)
NFC_ONLY = tuple(w for w in ACCENTED if not written(nfd(w)))

# The line a card's number is written on, for the accented words: {} is the number.
LINES = (
    ("k\u00e1rtya", "K\u00e1rtyasz\u00e1m: {}"),                  # Hungarian
    ("k\u00e1rtya", "Bankk\u00e1rtya {} elfogadva"),
    ("cart\u00e3o", "N\u00famero do cart\u00e3o: {}"),              # Portuguese
    ("cart\u00f5es", "Meus cart\u00f5es: {}"),                      # its plural
    ("cart\u00f5es", "Cart\u00f5es aceitos {}"),
)


def luhn_number(prefix, length, seed):
    rnd = random.Random(seed)
    while True:
        body = prefix + "".join(rnd.choice(string.digits) for _ in range(length - len(prefix) - 1))
        for check in string.digits:
            if X._luhn(body + check):
                return body + check


VISA = luhn_number("4", 16, 21)
MASTER = luhn_number("53", 16, 22)
AMEX = luhn_number("37", 15, 23)
NUMBERS = (VISA, MASTER, AMEX, " ".join(VISA[i:i + 4] for i in range(0, 16, 4)),
           "-".join(MASTER[i:i + 4] for i in range(0, 16, 4)))


class TestDecomposed(unittest.TestCase):
    def test_the_accented_words(self):
        self.assertTrue({"k\u00e1rtya", "cart\u00e3o", "cart\u00f5es"} <= set(ACCENTED))
        self.assertTrue({"k\u00e1rtya", "cart\u00f5es"} <= set(NFC_ONLY))
        self.assertTrue({w for w, _ in LINES} <= set(ACCENTED))
        for w in ACCENTED:
            self.assertEqual(unicodedata.normalize("NFC", w), w)              # the list holds them composed
            self.assertGreater(len(nfd(w)), len(w))                           # a letter and a mark, as written

    def test_a_number_beside_each_decomposed_word_is_redacted(self):
        for w in ACCENTED:
            for form in (w, w.upper(), w.title()):
                d = nfd(form)
                for n in NUMBERS:
                    for text in ("%s %s" % (d, n), "%s %s" % (n, d), "%s: %s ok" % (d, n)):
                        with self.subTest(text=ascii(text)):
                            self.assertEqual(X.redact_cards(text), (text.replace(n, RED), 1))

    def test_on_a_whole_line_written_decomposed(self):
        for word, line in LINES:
            for n in NUMBERS:
                text = nfd(line.format(n))
                with self.subTest(text=ascii(text)):
                    self.assertNotEqual(text, line.format(n))                  # it is decomposed
                    self.assertIn(nfd(word), text.casefold())
                    out, k = X.redact_cards(text)
                    self.assertEqual((out, k), (nfd(line.format(RED)), 1))     # the rest as it was written
                    self.assertEqual(unicodedata.normalize("NFC", out), line.format(RED))

    def test_the_nfc_step_is_what_finds_them(self):
        seen = 0
        for word, line in LINES:
            if word not in NFC_ONLY:
                continue
            text = nfd(line.format(VISA))
            with self.subTest(text=ascii(text)):
                self.assertFalse(written(text))                                # no card word as written
                self.assertEqual(X.redact_cards(text), (nfd(line.format(RED)), 1))
                seen += 1
        self.assertEqual(seen, 4)
        self.assertIn("carta", nfd("cart\u00e3o"))                          # found through carta before too
        self.assertNotIn("cart\u00e3o", NFC_ONLY)

    def test_two_numbers_each_beside_its_own_word(self):
        k, p = nfd("K\u00e1rtya"), "cart\u00f5es"
        text = "%s %s%s%s %s" % (k, VISA, " " * 50, p, MASTER)
        self.assertEqual(X.redact_cards(text), ("%s %s%s%s %s" % (k, RED, " " * 50, p, RED), 2))
        text = "%s %s%s%s %s" % (p, VISA, " " * 50, nfd(p), MASTER)
        self.assertEqual(X.redact_cards(text), ("%s %s%s%s %s" % (p, RED, " " * 50, nfd(p), RED), 2))

    def test_not_a_card_number_beside_a_decomposed_word(self):
        bad = VISA[:-1] + str((int(VISA[-1]) + 1) % 10)                       # fails Luhn
        for w in ACCENTED:
            d = nfd(w)
            for text in ("%s %s" % (d, bad),
                         "%s %s" % (d, VISA + "123"),                          # 19 digits: an id
                         "%s %s" % (d, VISA[:15]),                             # 15 digits without the Amex prefix
                         "%s %s" % (d, luhn_number("9", 16, 24))):             # no card prefix
                with self.subTest(text=ascii(text)):
                    self.assertEqual(X.redact_cards(text), (text, 0))

    def test_an_exempt_line_stays_beside_a_decomposed_word(self):
        d = nfd("k\u00e1rtya")
        text = "order_no: %s %s\nnote: %s %s" % (VISA, d, d, VISA)
        self.assertEqual(X.redact_cards(text, ("order_no",)),
                         ("order_no: %s %s\nnote: %s %s" % (VISA, d, d, RED), 1))


class TestComposed(unittest.TestCase):
    def test_the_composed_words_as_before(self):
        for word, line in LINES:
            for n in NUMBERS:
                text = line.format(n)
                with self.subTest(text=ascii(text)):
                    self.assertEqual(unicodedata.normalize("NFC", text), text)
                    self.assertTrue(written(text))                             # found without the NFC step too
                    self.assertEqual(X.redact_cards(text), (line.format(RED), 1))
        for w in ACCENTED:
            for form in (w, w.upper(), w.title()):
                with self.subTest(form=ascii(form)):
                    self.assertEqual(X.redact_cards("%s %s" % (form, VISA)), ("%s %s" % (form, RED), 1))
                    self.assertEqual(X.redact_cards("%s %s" % (VISA, form)), ("%s %s" % (RED, form), 1))

    def test_a_form_nfc_leaves_alone_is_not_a_card_word(self):
        wide = "".join(chr(0xFEE0 + ord(c)) for c in "card")                   # fullwidth: a compatibility form
        self.assertEqual(unicodedata.normalize("NFC", wide), wide)            # NFC keeps it as it is
        for text in ("%s %s" % (wide, VISA), "%s %s" % (VISA, wide.upper())):
            with self.subTest(text=ascii(text)):
                self.assertFalse(written(text))
                self.assertEqual(X.redact_cards(text), (text, 0))


# Marks that compose with a letter. composing_mark gives the first that makes one character with `letter` which
# casefolding keeps whole (t with a diaeresis composes, but casefolds back into t and the mark).
MARKS = tuple(chr(c) for c in (0x0301, 0x0300, 0x0302, 0x0303, 0x0308, 0x0307, 0x030C, 0x0327, 0x0323))


def composing_mark(letter):
    for m in MARKS:
        c = unicodedata.normalize("NFC", letter + m)
        if len(c) == 1 and len(c.casefold()) == 1:
            return m
    return None


class TestAsWritten(unittest.TestCase):
    def test_a_word_found_as_written_still_counts(self):
        seen = 0
        for w in X.CARD_WORDS:
            for form in (w, w.upper()):
                m = composing_mark(form[-1])
                if m is None:
                    continue
                d = form + m                                # NFC puts the mark on the last letter: another word
                for text in ("%s %s" % (d, VISA), "%s %s" % (VISA, d)):
                    with self.subTest(text=ascii(text)):
                        self.assertTrue(written(text))
                        self.assertFalse(written(unicodedata.normalize("NFC", text)))
                        self.assertEqual(X.redact_cards(text), (text.replace(VISA, RED), 1))
                        seen += 1
        skipped = [w for w in X.CARD_WORDS if composing_mark(w[-1]) is None]
        self.assertLessEqual(len(skipped), 1)                              # only the Thai word
        self.assertTrue(all(0x0E00 <= ord(c) <= 0x0E7F for w in skipped for c in w))
        self.assertEqual(seen, 4 * (len(X.CARD_WORDS) - len(skipped)))                # each word, in capitals too


class TestTheWindow(unittest.TestCase):
    def test_within_40_characters_as_written_and_not_beyond(self):
        for w in NFC_ONLY:
            for d in (nfd(w), nfd(w.upper())):
                with self.subTest(word=ascii(d)):
                    near = d + " " * (40 - len(d)) + VISA                      # its first letter 40 before
                    self.assertEqual(X.redact_cards(near), (near.replace(VISA, RED), 1))
                    far = d + " " * (41 - len(d)) + VISA                       # one further: out of the window
                    self.assertEqual(X.redact_cards(far), (far, 0))
                    near = VISA + " " * (40 - len(d)) + d                      # its last letter 40 after
                    self.assertEqual(X.redact_cards(near), (near.replace(VISA, RED), 1))
                    far = VISA + " " * (41 - len(d)) + d
                    self.assertEqual(X.redact_cards(far), (far, 0))


if __name__ == "__main__":
    unittest.main()
