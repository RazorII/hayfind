"""test_s_card_words.py: a card number beside the word for "card" in Dutch, French, Italian, Portuguese or Spanish
is redacted, and a number with no card word near it is left as it was.

    scripts/run-tests.sh test_s_card_words

redact_cards replaces a 15- or 16-digit number that passes Luhn and starts with a card prefix at its length when a
word of CARD_WORDS is within 40 characters of it, matched in the casefolded text, so a word in capitals or inside a
longer word (a plural, a compound) counts too. TestTheNewWords: each new word on the kind of line a card's number is
written on, in capitals too, before and after the number, spaced and hyphenated, and the Portuguese plural, whose
stem the singular isn't part of, with its accents and, as receipts and bank texts often print it, without them;
each counts within 40 characters and not beyond, as the older words do.
TestAsBefore: lines with no card word, a number that fails Luhn, one too long, a 15-digit one without the Amex
prefix and an exempt line are left alone beside the new words too; and every text without a new word comes out of
redact_cards exactly as it does with the older words alone. The numbers are made up here and pass Luhn: never a
real card.

stdlib only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import os
import random
import string
import unittest
from unittest import mock

from _harness import require_temp_home, temp_tree  # noqa: E402

_T = temp_tree("hf-cw-")         # a temp tree for every folder, unless the runner gave one
os.environ.setdefault("HAYFIND_FAKE_MODELS", "1")
os.environ.setdefault("HAYFIND_DRY_MAIL", "1")
require_temp_home("test_s_card_words")

from hayfind import redact as X            # noqa: E402

RED = "[redacted: card-number]"
NEW_WORDS = ("carte", "tarjeta", "carta", "cart\u00e3o", "cart\u00f5es", "cartoes", "kaart")
OLD_WORDS = tuple(w for w in X.CARD_WORDS if w not in NEW_WORDS)

# The line a card's number is written on, in each new word's language: {} is the number.
LINES = (
    ("carte", "Num\u00e9ro de carte : {}"),                  # French
    ("carte", "Paiement par carte bancaire {} accept\u00e9"),
    ("tarjeta", "N\u00famero de tarjeta: {}"),                # Spanish
    ("tarjeta", "Pagado con tarjetas {}"),
    ("carta", "Numero della carta: {}"),                  # Italian
    ("carta", "Pagato con carta {}"),
    ("cart\u00e3o", "N\u00famero do cart\u00e3o: {}"),          # Portuguese
    ("cart\u00f5es", "Meus cart\u00f5es: {}"),                     # its plural
    ("cartoes", "Meus cartoes: {}"),                      # the plural without accents
    ("kaart", "Kaartnummer: {}"),                         # Dutch
    ("kaart", "betaald met bankkaart {}"),
)

# The same kind of line with no card word: an order, an invoice, a reference.
NO_WORD = (
    "Commande n\u00b0 {}",
    "Pedido {} enviado",
    "Numero d'ordine {}",
    "Fatura {} paga",
    "Bestelling {} verzonden",
    "Referenz {}",
)


def luhn_number(prefix, length, seed):
    rnd = random.Random(seed)
    while True:
        body = prefix + "".join(rnd.choice(string.digits) for _ in range(length - len(prefix) - 1))
        for check in string.digits:
            if X._luhn(body + check):
                return body + check


VISA = luhn_number("4", 16, 11)
MASTER = luhn_number("53", 16, 12)
AMEX = luhn_number("37", 15, 13)


def grouped(n, sep):
    return sep.join(n[i:i + 4] for i in range(0, len(n), 4))


class TestTheNewWords(unittest.TestCase):
    def test_the_new_words_are_card_words(self):
        for w in NEW_WORDS:
            self.assertIn(w, X.CARD_WORDS)
        self.assertEqual(len(set(X.CARD_WORDS)), len(X.CARD_WORDS))
        for w in X.CARD_WORDS:
            self.assertEqual(w, w.casefold())                          # matched in casefolded text

    def test_a_number_beside_each_new_word_is_redacted(self):
        for word, line in LINES:
            for n in (VISA, MASTER, AMEX, grouped(VISA, " "), grouped(MASTER, "-")):
                text = line.format(n)
                with self.subTest(word=word, text=text):
                    self.assertIn(word, text.casefold())
                    self.assertFalse(any(w in text.casefold() for w in OLD_WORDS))   # only the new word
                    out, k = X.redact_cards(text)
                    self.assertEqual(k, 1)
                    self.assertEqual(out, line.format(RED))

    def test_in_capitals_too(self):
        for text in ("NUM\u00c9RO DE CARTE: {}", "TARJETA {}", "CARTA {}", "CART\u00c3O {}", "CART\u00d5ES {}", "KAART {}",
                     "CARTOES {}", "Carte {}", "Tarjeta {}", "Carta {}", "Cart\u00e3o {}", "Kaart {}"):
            with self.subTest(text=text):
                self.assertEqual(X.redact_cards(text.format(VISA)), (text.format(RED), 1))

    def test_before_and_after_the_number(self):
        for w in NEW_WORDS:
            with self.subTest(word=w):
                self.assertEqual(X.redact_cards("%s %s" % (w, VISA)), ("%s %s" % (w, RED), 1))
                self.assertEqual(X.redact_cards("%s %s" % (VISA, w)), ("%s %s" % (RED, w), 1))

    def test_within_40_characters_and_not_beyond(self):
        for w in NEW_WORDS + ("card", "karte"):
            with self.subTest(word=w):
                near = w + " " * (40 - len(w)) + VISA                  # the word's first letter 40 before
                self.assertEqual(X.redact_cards(near)[1], 1)
                far = w + " " * (41 - len(w)) + VISA                   # one further: out of the window
                self.assertEqual(X.redact_cards(far), (far, 0))
                near = VISA + " " * (40 - len(w)) + w                  # its last letter 40 after
                self.assertEqual(X.redact_cards(near)[1], 1)
                far = VISA + " " * (41 - len(w)) + w
                self.assertEqual(X.redact_cards(far), (far, 0))

    def test_two_numbers_two_redactions(self):
        text = "Carte {} et carta {}\nkaart {}".format(VISA, MASTER, AMEX)
        out, k = X.redact_cards(text)
        self.assertEqual((out, k), ("Carte {0} et carta {0}\nkaart {0}".format(RED), 3))


class TestAsBefore(unittest.TestCase):
    def test_no_card_word_no_redaction(self):
        for line in NO_WORD:
            for n in (VISA, MASTER, AMEX, grouped(VISA, " ")):
                text = line.format(n)
                with self.subTest(text=text):
                    self.assertFalse(any(w in text.casefold() for w in X.CARD_WORDS))
                    self.assertEqual(X.redact_cards(text), (text, 0))

    def test_not_a_card_number_beside_a_new_word(self):
        bad = VISA[:-1] + str((int(VISA[-1]) + 1) % 10)               # fails Luhn
        for w in NEW_WORDS:
            for text in ("%s %s" % (w, bad),
                         "%s %s" % (w, VISA + "123"),                     # 19 digits: an id
                         "%s %s" % (w, VISA[:15]),                        # 15 digits without the Amex prefix
                         "%s %s" % (w, luhn_number("9", 16, 14))):        # no card prefix
                with self.subTest(text=text):
                    self.assertEqual(X.redact_cards(text), (text, 0))

    def test_an_exempt_line_stays_beside_a_new_word(self):
        text = "order_no: %s carte\nnote: tarjeta %s" % (VISA, VISA)
        self.assertEqual(X.redact_cards(text, ("order_no",)), ("order_no: %s carte\nnote: tarjeta %s" % (VISA, RED), 1))
        self.assertEqual(X.redact_cards("Kaartnummer: %s" % VISA, ("kaartnummer",)), ("Kaartnummer: %s" % VISA, 0))

    def test_without_a_new_word_the_same_as_the_older_words_alone(self):
        texts = [line.format(n) for line in NO_WORD for n in (VISA, AMEX)]
        texts += ["card %s" % VISA, "Kreditkarte %s" % grouped(MASTER, "-"), "paid by visa %s" % AMEX,
                  "debit %s and order %s" % (VISA, MASTER), "", "no digits at all",
                  "card %s" % (VISA + "1"), "credit\n" + MASTER]
        for text in texts:
            self.assertFalse(any(w in text.casefold() for w in NEW_WORDS))
        now = [X.redact_cards(t) for t in texts]
        with mock.patch.object(X, "CARD_WORDS", OLD_WORDS):
            before = [X.redact_cards(t) for t in texts]
        self.assertEqual(now, before)
        self.assertEqual(sum(k for _, k in now), 6)


if __name__ == "__main__":
    unittest.main()
