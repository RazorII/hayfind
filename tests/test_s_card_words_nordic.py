"""test_s_card_words_nordic.py: a card number beside a Danish, Norwegian or Swedish compound that names a card is
redacted; "kort" alone, which also means "short", is no card word; and a number with no card word near it is left as
it was.

    scripts/run-tests.sh test_s_card_words_nordic

redact_cards replaces a 15- or 16-digit number that passes Luhn and starts with a card prefix at its length when a
word of CARD_WORDS is within 40 characters of it, matched in the casefolded text, so a word in capitals counts too.
TestTheCompounds: each compound on the kind of line a card's number is written on, with Visa, Mastercard and
Amex-shaped numbers, plain, spaced and hyphenated, in capitals too, before and after the number; each counts within
40 characters and not beyond, as the older words do. TestKortAlone: "kort" alone, on a card line too, and the words
for "short" that hold it, are left alone beside a number. TestAsBefore: lines with no card word, a number that isn't
a card's and an exempt line are left alone beside the compounds too; and every text without a compound comes out of
redact_cards exactly as it does with the list before them. The numbers are made up here and pass Luhn: never a real
card.

stdlib only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import os
import random
import string
import unittest
from unittest import mock

from _harness import require_temp_home, temp_tree  # noqa: E402

_T = temp_tree("hf-cwn-")        # a temp tree for every folder, unless the runner gave one
os.environ.setdefault("HAYFIND_FAKE_MODELS", "1")
os.environ.setdefault("HAYFIND_DRY_MAIL", "1")
require_temp_home("test_s_card_words_nordic")

from hayfind import redact as X            # noqa: E402

RED = "[redacted: card-number]"
COMPOUNDS = ("bankkort", "betalingskort", "betalkort", "dankort", "debetkort", "kortnummer", "kreditkort",
             "kredittkort")
# main's 17 words before 0.1.6, written out rather than read from the code under test, so a word dropped or one
# not approved fails here
MAIN_WORDS = ("card", "visa", "mastercard", "amex", "credit", "debit", "kreditkarte", "karte", "kártya",
              "carte", "tarjeta", "carta", "cartão", "cartões", "cartoes", "kaart",
              "\u0e1a\u0e31\u0e15\u0e23")
BEFORE = MAIN_WORDS

# The line a card's number is written on, for each compound: {} is the number.
LINES = (
    ("kortnummer", "Kortnummer: {}"),
    ("bankkort", "Bankkort {}"),
    ("betalingskort", "Betalingskort {}"),
    ("kredittkort", "Kredittkort {}"),
    ("kreditkort", "Kreditkort {}"),
    ("betalkort", "Betalkort {}"),
    ("dankort", "Dankort {}"),
    ("debetkort", "Debetkort {}"),
)

# "kort" alone, on a card line and as the word for "short" and its forms: no card word.
KORT_ALONE = (
    "Betalt med kort {}",
    "kort {}",
    "{} kort",
    "Kort ventetid {}",
    "Korte svar {}",
    "Kortere vei {}",
    "Kortest tid {}",
)

# The same kind of line with no card word: an order, an invoice, a reference.
NO_WORD = (
    "Ordre {}",
    "Faktura {} betalt",
    "Referanse {}",
    "Kvittering nr. {}",
)


def luhn_number(prefix, length, seed):
    rnd = random.Random(seed)
    while True:
        body = prefix + "".join(rnd.choice(string.digits) for _ in range(length - len(prefix) - 1))
        for check in string.digits:
            if X._luhn(body + check):
                return body + check


VISA = luhn_number("4", 16, 21)
MASTER = luhn_number("52", 16, 22)
AMEX = luhn_number("34", 15, 23)


def grouped(n, sep):
    """The number in the groups it is printed in: 4-6-5 for 15 digits, 4-4-4-4 for 16."""
    cuts = (0, 4, 10, 15) if len(n) == 15 else (0, 4, 8, 12, 16)
    return sep.join(n[a:b] for a, b in zip(cuts, cuts[1:]))


NUMBERS = tuple(f for n in (VISA, MASTER, AMEX) for f in (n, grouped(n, " "), grouped(n, "-")))


def has_card_word(text, words):
    return any(w in text.casefold() for w in words)


class TestTheCompounds(unittest.TestCase):
    def test_the_compounds_are_card_words_and_kort_alone_is_not(self):
        self.assertEqual(len(MAIN_WORDS), 17)
        self.assertEqual(X.CARD_WORDS, MAIN_WORDS[:-1] + COMPOUNDS + MAIN_WORDS[-1:])   # nothing else added or dropped
        self.assertNotIn("kort", X.CARD_WORDS)
        self.assertEqual(len(set(X.CARD_WORDS)), len(X.CARD_WORDS))
        for w in X.CARD_WORDS:
            self.assertEqual(w, w.casefold())                          # matched in casefolded text
        self.assertEqual(sorted(w for w, _ in LINES), sorted(COMPOUNDS))   # a line for each

    def test_a_number_beside_each_compound_is_redacted(self):
        for word, line in LINES:
            for n in NUMBERS:
                text = line.format(n)
                with self.subTest(word=word, text=text):
                    self.assertIn(word, text.casefold())
                    self.assertFalse(has_card_word(text, BEFORE))       # only the compound
                    self.assertEqual(X.redact_cards(text), (line.format(RED), 1))

    def test_in_capitals_too(self):
        for word, line in LINES:
            for n in (VISA, grouped(MASTER, " "), grouped(AMEX, "-")):
                for form in (line.upper(), line.lower()):
                    text = form.format(n)
                    with self.subTest(text=text):
                        self.assertEqual(X.redact_cards(text), (form.format(RED), 1))

    def test_before_and_after_the_number(self):
        for w in COMPOUNDS:
            for form in (w, w.upper(), w.title()):
                for n in (VISA, MASTER, AMEX):
                    with self.subTest(word=form, number=n):
                        self.assertEqual(X.redact_cards("%s %s" % (form, n)), ("%s %s" % (form, RED), 1))
                        self.assertEqual(X.redact_cards("%s %s" % (n, form)), ("%s %s" % (RED, form), 1))

    def test_within_40_characters_and_not_beyond(self):
        for w in COMPOUNDS:
            for n in (VISA, AMEX):
                with self.subTest(word=w, number=n):
                    near = w + " " * (40 - len(w)) + n                  # the word's first letter 40 before
                    self.assertEqual(X.redact_cards(near), (near.replace(n, RED), 1))
                    far = w + " " * (41 - len(w)) + n                   # one further: out of the window
                    self.assertEqual(X.redact_cards(far), (far, 0))
                    near = n + " " * (40 - len(w)) + w                  # its last letter 40 after
                    self.assertEqual(X.redact_cards(near), (near.replace(n, RED), 1))
                    far = n + " " * (41 - len(w)) + w
                    self.assertEqual(X.redact_cards(far), (far, 0))

    def test_two_numbers_two_redactions(self):
        text = "Bankkort {} og dankort {}\nKortnummer: {}".format(VISA, MASTER, AMEX)
        self.assertEqual(X.redact_cards(text), ("Bankkort {0} og dankort {0}\nKortnummer: {0}".format(RED), 3))


class TestKortAlone(unittest.TestCase):
    def test_kort_alone_is_no_card_word(self):
        for line in KORT_ALONE:
            for n in NUMBERS:
                for form in (line, line.upper()):
                    text = form.format(n)
                    with self.subTest(text=text):
                        self.assertIn("kort", text.casefold())
                        self.assertFalse(has_card_word(text, X.CARD_WORDS))
                        self.assertEqual(X.redact_cards(text), (text, 0))

    def test_kort_alone_beside_an_older_word_counts_by_that_word(self):
        text = "Betalt med kort (Visa) {}".format(VISA)
        self.assertEqual(X.redact_cards(text), ("Betalt med kort (Visa) {}".format(RED), 1))


class TestAsBefore(unittest.TestCase):
    def test_no_card_word_no_redaction(self):
        for line in NO_WORD:
            for n in NUMBERS:
                text = line.format(n)
                with self.subTest(text=text):
                    self.assertFalse(has_card_word(text, X.CARD_WORDS))
                    self.assertEqual(X.redact_cards(text), (text, 0))

    def test_not_a_card_number_beside_a_compound(self):
        bad = VISA[:-1] + str((int(VISA[-1]) + 1) % 10)               # fails Luhn
        for w in COMPOUNDS:
            for text in ("%s %s" % (w, bad),
                         "%s %s" % (w, VISA + "123"),                     # 19 digits: an id
                         "%s %s" % (w, VISA[:15]),                        # 15 digits without the Amex prefix
                         "%s %s" % (w, luhn_number("9", 16, 24))):        # no card prefix
                with self.subTest(text=text):
                    self.assertEqual(X.redact_cards(text), (text, 0))

    def test_an_exempt_line_stays_beside_a_compound(self):
        text = "ordre: %s bankkort\nnotat: dankort %s" % (VISA, VISA)
        self.assertEqual(X.redact_cards(text, ("ordre",)), ("ordre: %s bankkort\nnotat: dankort %s" % (VISA, RED), 1))
        self.assertEqual(X.redact_cards("Kortnummer: %s" % VISA, ("kortnummer",)), ("Kortnummer: %s" % VISA, 0))

    def test_without_a_compound_the_same_as_the_list_before_them(self):
        texts = [line.format(n) for line in NO_WORD + KORT_ALONE for n in (VISA, AMEX)]
        texts += ["card %s" % VISA, "Kreditkarte %s" % grouped(MASTER, "-"), "paid by visa %s" % AMEX,
                  "debit %s and order %s" % (VISA, MASTER), "", "no digits at all",
                  "card %s" % (VISA + "1"), "credit\n" + MASTER, "Kaartnummer: %s" % VISA,
                  "Betalt med kort (Visa) %s" % VISA]
        for text in texts:
            self.assertFalse(has_card_word(text, COMPOUNDS))
        now = [X.redact_cards(t) for t in texts]
        with mock.patch.object(X, "CARD_WORDS", BEFORE):
            before = [X.redact_cards(t) for t in texts]
        self.assertEqual(now, before)
        self.assertEqual(sum(k for _, k in now), 8)


if __name__ == "__main__":
    unittest.main()
