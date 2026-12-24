"""test_s_exact_rule.py - exact.has_exact_string(question): should this question's search be fused with exact search?

The rule says yes when the exact search would take a string out of the question (hayfind.exact._router_strings), and
that string is more than a number with its word or unit on it ("1080p", "24-hour", "the 1990s").

TestPublishedRuns gives each published run of the Files and PDFs set (docs/benchmarks/files) the fused rank where
the rule says yes and the fast rank where it says no, and holds the outcome against fast search alone. That set can't
show a wrong yes: tests/test_s_bench_files_questions.py keeps every string the exact search takes out of its other
240 questions. TestNumberWords and TestPlainQuestions hold invented questions for that side.

    scripts/run-tests.sh test_s_exact_rule

Standard library only. Nothing reaches the network and nothing is written.
"""
from __future__ import annotations

import json
import os
import unicodedata
import unittest
from pathlib import Path

from _harness import PKG, require_temp_home, temp_tree     # noqa: E402,F401  (puts the package on sys.path)

_T = temp_tree("hf-xrule-")
os.environ.setdefault("HAYFIND_FAKE_MODELS", "1")
os.environ.setdefault("HAYFIND_DRY_MAIL", "1")
require_temp_home("test_s_exact_rule")

from hayfind import exact     # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
QUESTIONS_FILE = ROOT / "scripts" / "bench_files_questions.json"
RUNS = ROOT / "docs" / "benchmarks" / "files"
AA = chr(0xE5)


def mrr10(ranks):
    return sum(1.0 / r for r in ranks if r and r <= 10) / len(ranks)


class TestExactStrings(unittest.TestCase):
    def test_a_code_a_file_name_a_long_number_or_a_quote_is_a_yes(self):
        for q in ("Which invoice has the reference QX7-55210?", "Where is parts-list.csv kept?",
                  "Finn billetten med nummer 48120077", 'Which note says "bring the blue folder"?',
                  "What did we decide in #42?", "Where do I use html2canvas?", "Error TL-6058 in the release notes",
                  "Which build is 64bd0ab?"):
            self.assertIs(exact.has_exact_string(q), True, q)

    def test_one_string_is_enough_beside_a_number_word(self):
        self.assertIs(exact.has_exact_string("Is the 1080p screen on invoice QX7-55210?"), True)


class TestNumberWords(unittest.TestCase):
    def test_a_number_with_a_word_or_a_unit_on_it_is_a_no(self):
        for w in ("1080p", "1080P", "1920px", "300DPI", "128GB", "128gb", "100kWh", "1200W", "2400MHz", "300Mbps",
                  "10GbE", "1500kr", "500ml", "24-hour", "24-Hour", "9-year-old", "1990s", "1980-tallet",
                  "15-%sringen" % AA, "2.5-litre", "16GB-RAM", "12TB-disk", "230V-anlegg"):
            q = "What did I write about the %s one?" % w
            self.assertTrue(exact._router_strings(q), "the exact search takes nothing, so this shows nothing: " + w)
            self.assertIs(exact.has_exact_string(q), False, w)

    def test_a_decomposed_letter_reads_as_the_composed_one(self):
        self.assertIs(exact.has_exact_string(unicodedata.normalize("NFD", "Hvem er 1500-%sringen?" % AA)), False)

    def test_a_code_that_starts_with_digits_is_a_yes_in_either_case(self):
        for w in ("08255-IB", "5886E", "731QX8RB", "7f3a2b", "12-AB-9", "4481cafe", "1234-AB", "2024001-A",
                  "990123xyz"):
            for v in (w, w.lower()):
                self.assertIs(exact.has_exact_string("Which order is %s?" % v), True, v)

    def test_capitals_after_the_hyphen_are_a_code(self):
        self.assertIs(exact.has_exact_string("Which order is 1234-ABC?"), True)

    def test_a_long_number_with_a_unit_is_a_yes(self):
        self.assertIs(exact.has_exact_string("Which invoice was 250000kr?"), True)

    def test_a_quoted_number_word_is_a_yes(self):
        for q in ('Which note says "1080p"?', "Which note says `1080p`?", "Which note says \u201c1080p\u201d?"):
            self.assertIs(exact.has_exact_string(q), True, q)


class TestPlainQuestions(unittest.TestCase):
    def test_words_dates_and_short_numbers_are_a_no(self):
        for q in ("", "   ", None, "When is the rent due?", "What was the phone bill for October 2025?",
                  "Hvor mye betalte jeg 14. mai 2025?", "Who came to the meeting on 2025-03-14?",
                  "How many of the 12 boats were sold?", 'Nothing between the quotes: "    "'):
            self.assertIs(exact.has_exact_string(q), False, q)


class TestPublishedRuns(unittest.TestCase):
    """Fused where the rule says yes, fast elsewhere, on every published run of the set."""

    def setUp(self):
        self.questions = [x["question"] for x in json.loads(QUESTIONS_FILE.read_text(encoding="utf-8"))["questions"]]

    def test_the_rule_finds_the_60_exact_string_questions_and_lifts_every_run(self):
        yes = [exact.has_exact_string(q) for q in self.questions]
        files = sorted(RUNS.glob("*.json"))
        self.assertGreaterEqual(len(files), 3)
        for f in files:
            r = json.loads(f.read_text(encoding="utf-8"))["result"]
            fast, fused, kinds = r["ranks"]["fast"], r["ranks"]["fused"], r["groups"]["kind"]
            with self.subTest(run=f.name):
                self.assertEqual(len(fast), len(self.questions))
                ruled = [b if y else a for y, a, b in zip(yes, fast, fused)]
                self.assertGreater(mrr10(ruled), mrr10(fast))
                self.assertGreater(ruled.count(1), fast.count(1))
                self.assertEqual(yes, [k == "literal" for k in kinds])


if __name__ == "__main__":
    unittest.main()
