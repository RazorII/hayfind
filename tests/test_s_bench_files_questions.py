"""test_s_bench_files_questions.py - scripts/bench_files_questions.json, the Files and PDFs set's 300 questions.

The file is UTF-8 JSON in its canonical form (sorted keys, indent 1, letters as written), {"questions": [{"id",
"question"}]} and nothing else, sorted by id, every question NFC, with nothing outside printable ASCII but the twelve
letters the set's texts allow. It holds exactly one question for each id of the plan scripts/bench_files.py draws from
scripts/bench_files_text.json.

Each question meets the rules for its kind, one test per rule. Every question shares at most four words in a row
with its document's text (NFC, lower case, Python's \\w+ words, an exact-string question's string counted as one
word), is in the language its pair asks first, and names no date relative to when it is asked ("last year", "i
fjor"). A look-alike, deep or other-words question holds nothing hayfind's exact search takes as an exact string
(hayfind.exact._router_strings finds nothing); a deep question's fact lies past the start of its band (0.50 of its
document's text for 15 questions, 0.75 for 30); an other-words question has no digit and no word of four letters or
more from its document's path or PDF title; an exact-string question holds exactly one exact string, the one its
card quotes. key.json, as generate writes it, gives each question the same count of words in a row as this test.

question_rules(question, row) gives the rules one question breaks, as (rule, detail) pairs, and plan_rows() each
plan id's row, so a script can check questions before they go into the file. Each rule is also shown to refuse an
invented question that breaks it.

    scripts/run-tests.sh test_s_bench_files_questions

Standard library only. Nothing reaches the network; generate writes into a temp folder under /tmp.
"""
from __future__ import annotations

import importlib.util
import json
import os
import re
import shutil
import tempfile
import unicodedata
import unittest
from pathlib import Path

from _harness import PKG, require_temp_home, temp_tree     # noqa: E402,F401  (puts the package on sys.path)

_T = temp_tree("hf-bfq-")        # a temp tree for every folder, unless the runner gave one
os.environ.setdefault("HAYFIND_FAKE_MODELS", "1")
os.environ.setdefault("HAYFIND_DRY_MAIL", "1")
require_temp_home("test_s_bench_files_questions")

from hayfind.exact import _router_strings as R     # noqa: E402  (the router --exact searches with)

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
SCRIPT = SCRIPTS / "bench_files.py"
QUESTIONS_FILE = SCRIPTS / "bench_files_questions.json"
TEXT_FILE = SCRIPTS / "bench_files_text.json"

AE, OE, AA = chr(0xE6), chr(0xF8), chr(0xE5)
# the twelve letters allowed outside ASCII: ae, o-slash, a-ring in both cases, e-acute, u-umlaut, o-umlaut
ALLOWED = "".join(chr(c) for c in (0xE6, 0xF8, 0xE5, 0xC6, 0xD8, 0xC5, 0xE9, 0xC9, 0xFC, 0xDC, 0xF6, 0xD6))
WORD = re.compile(r"\w+")
LETTERS = re.compile(r"[^\W\d_]+")   # a run of letters only: no digit, no underscore
LITERAL_WORD = chr(0)            # an exact string, counted as one word; \w+ never makes it
MOST_WORDS_IN_A_ROW = 4
NAME_WORD = 4                    # a word of the path or title this long or longer is the document's own
BAND_START = {"mid": 0.50, "late": 0.75}
BAND_COUNT = {"mid": 15, "late": 30}
KINDS = ("lookalike", "deep", "other", "literal")
NOT_EXACT = ("lookalike", "deep", "other")
QUOTED = re.compile(r'"[^"]*"|`[^`]*`')


def _nb(s):
    """Norwegian letters written as {ae}, {oe} and {aa}, so this file stays ASCII."""
    return s.replace("{ae}", AE).replace("{oe}", OE).replace("{aa}", AA)


# Words only one of the two languages uses in a question. Words both use, or that mean something else in the other
# ("i", "for", "to", "at", "by", "man", "mine", "be", "as", "under"), count for neither.
EN_WORDS = frozenset((
    "the a an of on in from with about into out up after before than what which when where who whom whose why how "
    "did does do was were is are has have had my me we our us you your they their them there it its this that these "
    "those and or not if any much many can could would should will need get got say said says one".split()))
NO_WORDS = frozenset(_nb(
    "hva hvilken hvilket hvilke hvor hvordan n{aa}r hvem hvorfor hvis var er jeg meg min mitt vi oss v{aa}r "
    "v{aa}rt v{aa}re du deg din ditt dine det den de dem en et ei og p{aa} av til fra med som om har hadde ble blir "
    "bli skal skulle kan kunne m{aa} m{aa}tte ikke ogs{aa} etter f{oe}r hos noe noen mye mange sto st{aa}r ved sa "
    "si fikk f{aa}r f{aa} hver hvert hele sin sitt sine seg dette disse denne enn eller fordi da s{aa}").split())

# Dates that only mean something from the day the question is asked.
_EN_UNITS = "year|month|week|quarter|spring|summer|autumn|fall|winter|time"
_NO_UNITS = _nb("uke|uka|uken|m{aa}ned|m{aa}neden|{aa}r|{aa}ret|kvartal|kvartalet|sommer|vinter|h{oe}st")
# "the last quarter of 2024" and "siste kvartal i 2024" name a date; "the last quarter" and "siste kvartal" alone
# don't. A final "sist" is "last time"; "sist i dokumentet" isn't a date.
RELATIVE_DATES = [re.compile(r"(?<!\w)%s(?!\w)" % p) for p in (
    r"(?:yesterday|today|tonight|tomorrow|ago|recently|lately|the other day)",
    r"(?:last|next|previous|past) (?:%s)(?! of\b)" % _EN_UNITS,
    r"this (?:%s)" % _EN_UNITS,
    _nb(r"i (?:g{aa}r|forg{aa}rs|dag|morgen|overmorgen|fjor|forfjor|{aa}r|sommer|vinter|h{oe}st)"),
    _nb(r"(?:i(?:for)?fjor|(?:for)?fjor{aa}r\w*|{aa}rets)"),
    _nb(r"(?:for )?nylig"),
    r"(?:forrige|neste|denne|dette) (?:%s)" % _NO_UNITS,
    r"siste (?:%s)(?! (?:i|av)\b| \d)" % _NO_UNITS,
    r"(?:forrige|neste|siste|sist) gang",
    r"sist(?=[\s?.!]*$)",
    _nb(r"for \w+ (?:{aa}r|m{aa}neder|uker|dager) siden"),
)]


def load_script():
    spec = importlib.util.spec_from_file_location("bench_files_q", str(SCRIPT))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def plan_rows(data_dir=None, the_set=None):
    """Each plan id's row: its kind, pair, format, document (path, PDF title, text), the fact's line and depth, a
    deep slot's band and an exact-string slot's string. From the set bench_files.py builds out of the text file in
    `data_dir` (default scripts/), or from `the_set` when given."""
    if the_set is None:
        b = load_script()
        data, _sha = b.load_text(Path(data_dir or SCRIPTS) / "bench_files_text.json")
        the_set = b.build_set(data)
    rows = {}
    for c in the_set.slots:
        at = c.doc.fact_at[c.fact[0]]
        rows[c.id] = {"kind": c.kind, "pair": c.pair, "format": c.doc.format, "path": c.doc.path,
                      "title": c.doc.title, "text": c.doc.text, "line": at["line"], "depth": at["depth"],
                      "band": c.band, "literal": at["value"].value if c.kind == "literal" else None}
    return rows


def words(text, literal=None):
    """`text`'s words: NFC, lower case, \\w+ runs, and `literal` (when given) one word wherever it stands."""
    t = unicodedata.normalize("NFC", text).casefold()
    if not literal:
        return WORD.findall(t)
    out = []
    for i, part in enumerate(t.split(unicodedata.normalize("NFC", literal).casefold())):
        if i:
            out.append(LITERAL_WORD)
        out += WORD.findall(part)
    return out


def words_in_a_row(question, text, literal=None):
    """The most words in a row `question` shares with `text`."""
    q, d = words(question, literal), words(text, literal)
    starts = {}
    for p, w in enumerate(d):
        starts.setdefault(w, []).append(p)
    most = 0
    for i, w in enumerate(q):
        for p in starts.get(w, ()):
            n = 1
            while i + n < len(q) and p + n < len(d) and q[i + n] == d[p + n]:
                n += 1
            most = max(most, n)
    return most


def question_language(question):
    """"en" or "no" by the words only one language uses (quoted runs left out), or None when they tie."""
    found = WORD.findall(QUOTED.sub(" ", unicodedata.normalize("NFC", question)).casefold())
    en = sum(1 for w in found if w in EN_WORDS)
    no = sum(1 for w in found if w in NO_WORDS)
    return "en" if en > no else "no" if no > en else None


def relative_dates(question):
    t = " ".join(unicodedata.normalize("NFC", question).casefold().split())
    return sorted({m.group(0) for rx in RELATIVE_DATES for m in rx.finditer(t)})


def name_words(row):
    """The words of four letters or more in the document's path and PDF title: its \\w+ words, and the runs of
    letters inside them ("invoice" in invoice_7731, "scan" in scan0031)."""
    found = []
    for s in (row["path"], row.get("title") or ""):
        t = unicodedata.normalize("NFC", s).casefold()
        found += WORD.findall(t) + LETTERS.findall(t)
    return {w for w in found if len(w) >= NAME_WORD}


def odd_letters(question):
    return sorted({c for c in question if not (" " <= c <= "~") and c not in ALLOWED})


def question_rules(question, row):
    """The rules `question` breaks for its plan row (plan_rows()), as (rule, detail) pairs; [] when it meets them
    all. Rules: missing, letters, nfc, copy_run, language, relative_date, router, depth, digit, name_word, literal."""
    if not isinstance(question, str) or not question.strip():
        return [("missing", "no question for this id")]
    out = []
    odd = odd_letters(question)
    if odd:
        out.append(("letters", "outside printable ASCII and the twelve letters: %s"
                    % ", ".join("U+%04X" % ord(c) for c in odd)))
    if unicodedata.normalize("NFC", question) != question:
        out.append(("nfc", "not in Unicode NFC"))
    q = unicodedata.normalize("NFC", question)
    kind = row["kind"]
    n = words_in_a_row(q, row["text"], row["literal"] if kind == "literal" else None)
    if n > MOST_WORDS_IN_A_ROW:
        out.append(("copy_run", "%d words in a row from its document (at most %d)" % (n, MOST_WORDS_IN_A_ROW)))
    want, got = row["pair"].split(">")[0], question_language(q)
    if got != want:
        out.append(("language", "reads as %s, its pair asks in %s" % (got or "neither language", want)))
    rel = relative_dates(q)
    if rel:
        out.append(("relative_date", "a date relative to the day it is asked: %s" % ", ".join(rel)))
    found = R(q)
    if kind in NOT_EXACT and found:
        out.append(("router", "the exact search would take %s as exact strings" % found))
    if kind == "deep" and not row["depth"] >= BAND_START.get(row["band"], 2.0):
        out.append(("depth", "the fact lies at %.3f of its document, before its %s band" % (row["depth"], row["band"])))
    if kind == "other":
        if any(c.isdigit() for c in q):
            out.append(("digit", "digits: %s" % ", ".join(re.findall(r"\d+", q) or [c for c in q if c.isdigit()])))
        named = sorted(set(words(q)) & name_words(row))
        if named:
            out.append(("name_word", "words of its document's path or title: %s" % ", ".join(named)))
    if kind == "literal" and found != [row["literal"]]:
        out.append(("literal", "the exact search would take %s, not exactly [%r]" % (found, row["literal"])))
    return out


# ------------------------------------------------------------------ the file and the set, read once

_CACHE = {}


def raw_file():
    if "raw" not in _CACHE:
        _CACHE["raw"] = QUESTIONS_FILE.read_bytes()
    return _CACHE["raw"]


def questions():
    """{id: question} from the file; it must be UTF-8 JSON of the shape {"questions": [{"id", "question"}]}."""
    if "questions" not in _CACHE:
        doc = json.loads(raw_file().decode("utf-8"))
        if not isinstance(doc, dict) or set(doc) != {"questions"} or not isinstance(doc["questions"], list):
            raise AssertionError("the file isn't {\"questions\": [...]} and nothing else")
        out = {}
        for i, q in enumerate(doc["questions"]):
            if not isinstance(q, dict) or set(q) != {"id", "question"} or not isinstance(q["id"], str):
                raise AssertionError("questions[%d] isn't {\"id\", \"question\"}" % i)
            if q["id"] in out:
                raise AssertionError("questions[%d]: %s twice" % (i, q["id"]))
            out[q["id"]] = q["question"]
        _CACHE["questions"] = out
    return _CACHE["questions"]


def rows():
    if "rows" not in _CACHE:
        _CACHE["rows"] = plan_rows()
    return _CACHE["rows"]


def generated_key():
    """key.json as generate writes it, with this file's questions."""
    if "key" not in _CACHE:
        b = load_script()
        out = tempfile.mkdtemp(prefix="hf-bfq-gen-")
        try:
            b.generate(os.path.join(out, "set"), data_dir=str(SCRIPTS))
            with open(os.path.join(out, "set", "key.json"), "rb") as f:
                _CACHE["key"] = json.loads(f.read().decode("ascii"))
        finally:
            shutil.rmtree(out, ignore_errors=True)
    return _CACHE["key"]


def broken(kinds=KINDS, rule=None):
    """Every plan id of `kinds` whose question breaks a rule (only `rule`, when given): {id: [(rule, detail)]}."""
    qs, out = questions(), {}
    for qid, row in sorted(rows().items()):
        if row["kind"] not in kinds:
            continue
        got = [r for r in question_rules(qs.get(qid), row) if rule is None or r[0] in (rule, "missing")]
        if got:
            out[qid] = got
    return out


class TestTheFile(unittest.TestCase):
    def test_it_is_utf8_json_in_its_canonical_form(self):
        text = raw_file().decode("utf-8")
        self.assertEqual(text, json.dumps(json.loads(text), sort_keys=True, indent=1, ensure_ascii=False) + "\n")

    def test_it_holds_the_questions_and_nothing_else_sorted_by_id(self):
        qs = questions()
        ids = [q["id"] for q in json.loads(raw_file().decode("utf-8"))["questions"]]
        self.assertEqual(ids, sorted(ids))
        self.assertEqual([i for i, q in qs.items() if not isinstance(q, str) or not q.strip()], [])

    def test_exactly_one_question_per_plan_id(self):
        have, plan = set(questions()), set(rows())
        self.assertEqual(len(plan), 300)
        self.assertEqual(sorted(plan - have), [], "plan ids with no question")
        self.assertEqual(sorted(have - plan), [], "questions for ids the plan doesn't have")

    def test_nothing_outside_ascii_but_the_twelve_letters(self):
        text = raw_file().decode("utf-8")
        self.assertEqual(sorted({c for c in text if not (" " <= c <= "~") and c != "\n" and c not in ALLOWED}), [])

    def test_every_question_is_nfc(self):
        self.assertEqual([i for i, q in sorted(questions().items()) if unicodedata.normalize("NFC", q) != q], [])


class TestTheRules(unittest.TestCase):
    def test_all_at_most_four_words_in_a_row_from_its_document(self):
        self.assertEqual(broken(rule="copy_run"), {})

    def test_all_in_the_language_its_pair_asks_first(self):
        self.assertEqual(broken(rule="language"), {})

    def test_all_no_date_relative_to_the_day_it_is_asked(self):
        self.assertEqual(broken(rule="relative_date"), {})

    def test_lookalike_no_exact_string(self):
        self.assertEqual(broken(("lookalike",), "router"), {})

    def test_deep_no_exact_string_and_the_fact_past_the_start_of_its_band(self):
        deep = {i: r for i, r in rows().items() if r["kind"] == "deep"}
        self.assertEqual({b: sum(1 for r in deep.values() if r["band"] == b) for b in BAND_COUNT}, BAND_COUNT)
        self.assertEqual(broken(("deep",), "router"), {})
        self.assertEqual(broken(("deep",), "depth"), {})

    def test_other_no_exact_string_no_digit_no_word_of_the_path_or_title(self):
        for rule in ("router", "digit", "name_word"):
            with self.subTest(rule=rule):
                self.assertEqual(broken(("other",), rule), {})

    def test_literal_exactly_the_one_string_its_card_quotes(self):
        self.assertEqual(broken(("literal",), "literal"), {})

    def test_every_question_meets_every_rule(self):
        self.assertEqual(broken(), {})

    def test_key_json_counts_the_same_words_in_a_row(self):
        key, qs = generated_key()["questions"], questions()
        self.assertEqual(sorted(key), sorted(rows()))
        wrong = {}
        for qid, row in sorted(rows().items()):
            own = words_in_a_row(qs[qid], row["text"], row["literal"]) if qid in qs else None
            if key[qid]["question"] != qs.get(qid) or key[qid]["copy_run"] != own:
                wrong[qid] = (key[qid]["copy_run"], own)
        self.assertEqual(wrong, {})


# ------------------------------------------------------------------ each rule refuses what breaks it (invented data)

DOC = ("The workshop sends the yearly report to every member in the spring.\n"
       "Amount owed for the roof work: 1,234.50 GBP\n"
       "Booking reference: QX7-55210\n")
ROW = {"kind": "other", "pair": "en>en", "format": "md", "path": "notes/garden-shed-plans.md", "title": None,
       "text": DOC, "line": "Amount owed for the roof work: 1,234.50 GBP", "depth": 0.4, "band": None,
       "literal": None}


def row(**kw):
    r = dict(ROW)
    r.update(kw)
    return r


class TestEachRuleRefuses(unittest.TestCase):
    def rules(self, question, r):
        return [name for name, _detail in question_rules(question, r)]

    def test_a_question_that_meets_every_rule(self):
        self.assertEqual(question_rules("How much did I owe for the repairs up top?", ROW), [])
        self.assertEqual(question_rules(_nb("Hvor mye skyldte jeg for arbeidet p{aa} taket?"), row(pair="no>en")), [])
        lit = row(kind="literal", literal="QX7-55210")
        self.assertEqual(question_rules("Which booking was QX7-55210 about?", lit), [])
        self.assertEqual(question_rules("What does the setting \"owed_for\" do?", row(kind="literal",
                                                                                     literal="owed_for")), [])

    def test_each_break(self):
        cases = {
            "missing": ("", ROW),
            "letters": ("How much did I owe for the repairs" + chr(0x2013) + "up top?", ROW),
            "nfc": ("How much did I owe for the cafe" + chr(0x301) + " repairs?", ROW),
            "copy_run": ("When does the workshop send the yearly report to every member?", ROW),
            "language": (_nb("Hvor mye skyldte jeg for arbeidet p{aa} taket?"), ROW),
            "relative_date": ("How much did I owe for the repairs last year?", ROW),
            "router": ("How much did I owe on booking QX7-55210?", row(kind="lookalike")),
            "depth": ("How much did I owe for the repairs up top?", row(kind="deep", band="late", depth=0.74)),
            "digit": ("How much did I owe for the 2 repairs up top?", ROW),
            "name_word": ("How much did I owe for the garden repairs?", ROW),
            "literal": ("Which booking was mine?", row(kind="literal", literal="QX7-55210")),
        }
        for rule, (question, r) in sorted(cases.items()):
            with self.subTest(rule=rule):
                self.assertIn(rule, self.rules(question, r))

    def test_name_words_inside_digits_and_underscores(self):
        invoice, scan = row(path="downloads/invoice_7731.pdf"), row(path="scans/scan0031.pdf")
        titled = row(path="misc/file-a.pdf", title="Ticket0042 for the concert")
        for question, r in (("Which brand did the invoice name?", invoice), ("What did the scan say?", scan),
                            ("Which ticket was it?", titled)):
            with self.subTest(question=question):
                self.assertIn("name_word", self.rules(question, r))
        self.assertEqual(question_rules("Which brand did the bill name?", invoice), [])
        self.assertEqual(question_rules("What did the copy say?", scan), [])

    def test_relative_dates_in_both_languages(self):
        for q in ("What did I pay yesterday?", "What was the bill this month?", "How much was it two years ago?",
                  "What was the bill for the last month?", "What was the total for the last year?",
                  "What did the previous year cost?", "What did I pay over the past year?",
                  "What did I pay this past winter?", "What did I pay the last time?",
                  "What did the last quarter cost?",
                  _nb("Hva betalte jeg i fjor?"), _nb("Hva kostet det forrige m{aa}ned?"),
                  _nb("Hva sto det for tre {aa}r siden?"), "Hva betalte jeg ifjor?",
                  _nb("Hva var fjor{aa}rets str{oe}mregning?"), _nb("Hva var {aa}rets regning?"),
                  "Hva betalte jeg forrige gang?", "Hva betalte jeg sist?",
                  _nb("Hva betalte jeg den siste m{aa}neden?"), _nb("Hva kostet siste kvartal?")):
            with self.subTest(q=q):
                self.assertNotEqual(relative_dates(q), [])
        for q in ("What did the last quarter of the year cost?", "What did the last quarter of 2024 cost?",
                  _nb("Hva kostet siste kvartal i 2024?"), _nb("Hva kostet den siste m{aa}neden av avtalen?"),
                  _nb("Hva sto sist i dokumentet?"), _nb("Hva kostet fjordturen?"),
                  _nb("Hva sto i v{aa}r avtale?")):
            with self.subTest(q=q):
                self.assertEqual(relative_dates(q), [])

    def test_the_language_of_a_question(self):
        self.assertEqual(question_language("What was the total on the power bill?"), "en")
        self.assertEqual(question_language(_nb("Hva var totalen p{aa} str{oe}mregningen?")), "no")
        self.assertEqual(question_language("Power bill total?"), None)
        self.assertEqual(question_language(_nb("Which bill did Mj{oe}lb{ae}rvik send?")), "en")

    def test_words_in_a_row_counts_an_exact_string_as_one_word(self):
        self.assertEqual(words_in_a_row("the yearly report to every member", DOC), 6)
        self.assertEqual(words_in_a_row("reference QX7-55210 please", DOC, "QX7-55210"), 2)
        self.assertEqual(words_in_a_row("reference QX7-55210 please", DOC), 3)


if __name__ == "__main__":
    unittest.main()
