"""test_s_bench_files.py - scripts/bench_files.py, the Files and PDFs benchmark.

The schema of its text file (tests/fixtures/bench-files-text-schema.json), which scripts/bench_files_text.json is
written against: the fixture loads and is ASCII in its canonical form; its groups give section 4's 392 documents (162
PDFs, 230 files) and its needs section 5's 300 questions by kind and format; the letters it allows outside ASCII are
the twelve Norwegian and accented ones, each in Latin-1 and cp1252; no slot may be a name; its example, one entry of
each kind, meets every rule; and each rule refuses the example once that rule is broken in it.

The script, on a stand-in text file this test writes (invented and neutral, as big as the set): keyed choice and its
fixed values, and a new entry leaving every other document's bytes as they were; the number, amount, date, month and
duration formats and the forms an answer may give; the PDF writer, a fixed page byte for byte, with nothing in it
that differs between runs or Macs; the generator, every fact once in its document and in none of its look-alikes,
every text distinct, no card-shaped digit run, nothing hayfind's redaction finds, section 5's plan, the deep facts
in their bands, the key and the cards; generate, the same bytes twice, file times and modes, its refusals and its
pins; the measures and the fused list; compare, the same arithmetic as hayfind's report; grade and its rule;
combine and table; pdftotext reading every fact line; and the command line. The published set gets the same set
checks once its text file is written.

    scripts/run-tests.sh test_s_bench_files

Standard library only. Nothing reaches the network; what is written goes into temp folders under /tmp. The
redaction check needs Betterleaks or gitleaks and the pdftotext checks poppler; each skips without it.
"""
from __future__ import annotations

import argparse
import contextlib
import copy
import datetime as dt
import hashlib
import importlib.util
import io
import json
import os
import pwd
import random
import re
import shutil
import socket
import stat
import statistics
import subprocess
import sys
import tempfile
import unicodedata
import unittest
from pathlib import Path
from unittest import mock

from _harness import PKG, require_temp_home, temp_tree     # noqa: E402  (puts the package on sys.path)

_T = temp_tree("hf-bf-")         # a temp tree for every folder, unless the runner gave one
os.environ.setdefault("HAYFIND_FAKE_MODELS", "1")
os.environ.setdefault("HAYFIND_DRY_MAIL", "1")
require_temp_home("test_s_bench_files")

from hayfind import redact           # noqa: E402
from hayfind import report           # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
SCHEMA_FILE = ROOT / "tests" / "fixtures" / "bench-files-text-schema.json"
SCRIPT = ROOT / "scripts" / "bench_files.py"
# fixed values of keyed choice and of the PDF writer: a change to either changes every set
KEYED_A = 3487882134634954956
PICK_X = "b"
NUM_Y = 11
NUMS_1_6 = [6, 3, 1, 3, 3, 1, 1, 5]
PAGE_SHA256 = "ddeced0bfd8a2b92c049761904614072d39d09e4c439fe2795a66b02272dbf27"
TITLED_PAGE_SHA256 = "399647f8ea91e06737ea7e64beeef688a5a8bfdf70b5276b9da7d8e59f985f88"

ALLOWED = "".join(chr(c) for c in (0xE6, 0xF8, 0xE5, 0xC6, 0xD8, 0xC5, 0xE9, 0xC9, 0xFC, 0xDC, 0xF6, 0xD6))
PLACEHOLDER = re.compile(r"\{([A-Za-z_][A-Za-z0-9_]*)\}")
WORD = re.compile(r"\w+")
DIGITS = re.compile(r"[0-9]+")
PATH_CHARS = re.compile(r"^[A-Za-z0-9._ ()/{}-]+$")
DATE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")
ENTRY_ID = re.compile(r"^(?P<group>[A-Z]+-[A-Z]+)-[0-9]{2}$")
FIRST = {"month": re.compile(r"^[0-9]{4}-[0-9]{2}$"), "quarter": re.compile(r"^[0-9]{4}-Q[1-4]$"),
         "year": re.compile(r"^[0-9]{4}$")}
NAME_STYLES = ("dated", "opaque", "descriptive")
TITLE_STYLES = ("specific", "generic", "none")
LONGEST_FACT_LINE = 90
LONGEST_DIGIT_RUN = 11
CARD_WORD = 4


def load_schema():
    return json.loads(SCHEMA_FILE.read_text(encoding="ascii"))


def strings_of(x):
    if isinstance(x, str):
        yield x
    elif isinstance(x, list):
        for v in x:
            yield from strings_of(v)
    elif isinstance(x, dict):
        for k, v in x.items():
            yield from strings_of(k)
            yield from strings_of(v)


def content_words(s):
    return {w for w in WORD.findall(PLACEHOLDER.sub(" ", s).casefold()) if len(w) >= CARD_WORD}


def is_range(v):
    return (isinstance(v, list) and len(v) == 2 and all(type(n) is int for n in v) and v[0] <= v[1])


class TextCheck:
    """The schema's rules over a text file, as a list of problems (empty: it meets them). strict adds what only
    the whole file can meet: the groups' entry counts, each entry's least facts, each bank's least lines."""

    def __init__(self, schema, doc, strict=False):
        self.s, self.doc, self.strict, self.problems = schema, doc, strict, []

    def bad(self, where, what):
        self.problems.append("%s: %s" % (where, what))

    def run(self):
        s, doc = self.s, self.doc
        if not isinstance(doc, dict) or set(doc) != set(s["top"]):
            self.bad("top", "keys are not %s" % sorted(s["top"]))
            return self.problems
        d = s["describes"]
        if doc["contract"] != d["contract"] or doc["version"] != d["version"]:
            self.bad("top", "contract or version")
        self.text_rules()
        for name, bank in sorted(doc["banks"].items()):
            self.bank(name, bank)
        seen = set()
        counts = {}
        for kind, spec in sorted(s["entries"].items()):
            for e in doc[spec["list"]]:
                where = "%s %s" % (kind, e.get("id") if isinstance(e, dict) else "?")
                if not isinstance(e, dict):
                    self.bad(where, "not an object")
                    continue
                if e.get("id") in seen:
                    self.bad(where, "id twice")
                seen.add(e.get("id"))
                group = self.entry(kind, spec, e, where)
                if group:
                    counts[group] = counts.get(group, 0) + 1
        if self.strict:
            for g, gs in sorted(s["groups"].items()):
                if counts.get(g, 0) != gs["entries"]:
                    self.bad("group " + g, "%d entries, not %d" % (counts.get(g, 0), gs["entries"]))
        return self.problems

    def text_rules(self):
        for t in strings_of(self.doc):
            if unicodedata.normalize("NFC", t) != t:
                self.bad("text", "not NFC")
            odd = sorted({c for c in t if not (" " <= c <= "~") and c not in ALLOWED})
            if odd:
                self.bad("text", "characters outside ASCII and the allowed letters: %s" % [hex(ord(c)) for c in odd])
            if any(len(r) > LONGEST_DIGIT_RUN for r in DIGITS.findall(t)):
                self.bad("text", "a run of more than %d digits" % LONGEST_DIGIT_RUN)
            if redact._CARD.search(t):
                self.bad("text", "a card-shaped digit run")

    def bank(self, name, bank):
        where = "bank " + name
        if not isinstance(bank, dict) or set(bank) != set(self.s["bank"]["required"]):
            self.bad(where, "keys")
            return
        if bank["lang"] not in ("no", "en"):
            self.bad(where, "lang")
        lines = bank["lines"]
        if not isinstance(lines, list) or not all(isinstance(x, str) and x for x in lines):
            self.bad(where, "lines are not non-empty strings")
            return
        if any("{" in x or "}" in x for x in lines):
            self.bad(where, "a bank line holds a placeholder")
        if self.strict and len(lines) < self.s["bank"]["min_lines"]:
            self.bad(where, "fewer than %d lines" % self.s["bank"]["min_lines"])

    def entry(self, kind, spec, e, where):
        s = self.s
        req, opt = spec["required"], spec["optional"]
        missing = sorted(set(req) - set(e))
        unknown = sorted(set(e) - set(req) - set(opt))
        if missing:
            self.bad(where, "missing %s" % missing)
        if unknown:
            self.bad(where, "unknown %s" % unknown)
        if missing:
            return None
        group = e["id"] if req["id"] == "group" else e["group"]
        gs = s["groups"].get(group)
        if gs is None or gs["entry"] != kind:
            self.bad(where, "group %r is not a %s group" % (group, kind))
            return None
        if req["id"] == "entry_id":
            m = ENTRY_ID.match(e["id"]) if isinstance(e["id"], str) else None
            if not m or m.group("group") != group:
                self.bad(where, "id is not %s-NN" % group)
        if e["lang"] != gs["lang"]:
            self.bad(where, "lang is not the group's")
        if e["format"] not in gs["format"].split("|"):
            self.bad(where, "format is not the group's")
        path = e["path"]
        if not (isinstance(path, str) and PATH_CHARS.match(path) and path.endswith("." + e["format"])
                and not path.startswith("/") and ".." not in path.split("/")):
            self.bad(where, "path")
        if "name_style" in e and e["name_style"] not in NAME_STYLES:
            self.bad(where, "name_style")
        if "title" in e:
            if e["title_style"] not in TITLE_STYLES or (e["title"] is None) != (e["title_style"] == "none"):
                self.bad(where, "title and title_style don't agree")
        if "date" in e and not (isinstance(e["date"], str) and DATE.match(e["date"])):
            self.bad(where, "date")
        if "pages" in e:
            ok = (type(e["pages"]) is int and 60 <= e["pages"] <= 120) if kind == "long" else is_range(e["pages"])
            if not ok:
                self.bad(where, "pages")
        if kind == "family":
            self.period(e["period"], where)
        builtins = set(s["placeholders"][kind])
        slots = self.slots(kind, e["slots"], builtins, where)
        if slots is None:
            return group
        lines = e["front"] if kind == "long" else e["lines"]
        string_lines, other_texts = self.lines(lines, where, slots, builtins, kind)
        if kind == "long":
            self.chapters(e["chapters"], where)
        for key in ("title", "header", "sender"):
            if isinstance(e.get(key), str):
                other_texts.append(e[key])
                self.placeholders(e[key], slots, builtins, where + " " + key)
        self.placeholders(path, {n for n, v in slots.items() if v.get("type") == "id"}, builtins, where + " path")
        if "about" in req:
            self.card(e["about"], where + " about", allow=())
        if "facts" in e:
            self.facts(kind, spec, e, slots, string_lines, other_texts, where)
        return group

    def period(self, p, where):
        sp = self.s["period"]
        if not isinstance(p, dict) or p.get("every") not in sp["every"]:
            self.bad(where, "period")
            return
        need = sp["required"][p["every"]]
        if set(p) != set(need) | {"every"}:
            self.bad(where, "period keys")
            return
        if p["every"] == "dates":
            if not (isinstance(p["dates"], list) and len(p["dates"]) == sp["count"]
                    and all(isinstance(x, str) and DATE.match(x) for x in p["dates"])):
                self.bad(where, "period dates")
            return
        if p["count"] != sp["count"] or not FIRST[p["every"]].match(str(p["first"])):
            self.bad(where, "period first or count")
        if not (type(p["issue_day"]) is int and 1 <= p["issue_day"] <= 28):
            self.bad(where, "period issue_day")

    def slots(self, kind, slots, builtins, where):
        st = self.s["slots"]
        if not isinstance(slots, dict):
            self.bad(where, "slots")
            return None
        for name, v in sorted(slots.items()):
            w = "%s slot %s" % (where, name)
            if name == "name" or name in builtins or not re.match(r"^[a-z][a-z0-9_]*$", name):
                self.bad(w, "refused slot name")
            if not isinstance(v, dict) or v.get("type") not in st["types"]:
                self.bad(w, "type")
                continue
            t = st["types"][v["type"]]
            allowed = set(t["required"]) | set(t.get("optional", ())) | {"type"}
            if kind == "family":
                allowed |= set(st["optional_any"])
            if not set(t["required"]) <= set(v) or not set(v) <= allowed:
                self.bad(w, "keys")
                continue
            ty = v["type"]
            if ty in ("amount", "number", "duration") and not is_range([v["lo"], v["hi"]]):
                self.bad(w, "lo and hi")
            if ty == "amount" and v["currency"] not in ("NOK", "GBP", "EUR"):
                self.bad(w, "currency")
            if ty == "duration" and v["unit"] not in ("minutes", "hours", "days"):
                self.bad(w, "unit")
            if ty == "date" and not is_range(v["offset_days"]):
                self.bad(w, "offset_days")
            if ty == "date" and v.get("style", "long") not in ("long", "numeric"):
                self.bad(w, "style")
            if ty == "month" and not is_range(v["offset_months"]):
                self.bad(w, "offset_months")
            if ty == "id":
                pat = v["pattern"]
                if not (isinstance(pat, str) and pat and all(" " <= c <= "~" for c in pat)
                        and max(len(r) for r in re.findall(r"#*", pat)) <= LONGEST_DIGIT_RUN):
                    self.bad(w, "pattern")
            if ty == "choice" and not (isinstance(v["options"], list) and v["options"]
                                       and all(isinstance(o, str) and o for o in v["options"])):
                self.bad(w, "options")
        return slots

    def placeholders(self, text, slots, builtins, where):
        for n in PLACEHOLDER.findall(text):
            if n not in slots and n not in builtins:
                self.bad(where, "unknown placeholder {%s}" % n)

    def lines(self, lines, where, slots, builtins, kind):
        strings, others = [], []
        if not isinstance(lines, list):
            self.bad(where, "lines")
            return strings, others
        for ln in lines:
            if isinstance(ln, str):
                strings.append(ln)
                self.placeholders(ln, slots, builtins, where)
            elif isinstance(ln, dict) and set(ln) == {"h"} and isinstance(ln["h"], str):
                others.append(ln["h"])
                self.placeholders(ln["h"], slots, builtins, where)
            elif isinstance(ln, dict) and set(ln) in ({"row"}, {"row", "repeat"}):
                if not (isinstance(ln["row"], list) and ln["row"] and all(isinstance(c, str) for c in ln["row"])):
                    self.bad(where, "row")
                    continue
                if "repeat" in ln and not is_range(ln["repeat"]):
                    self.bad(where, "row repeat")
                if kind in ("file", "filler"):
                    self.bad(where, "a row in a file")
                others.extend(ln["row"])
                for c in ln["row"]:
                    self.placeholders(c, slots, builtins, where)
            elif isinstance(ln, dict) and set(ln) == {"bank", "n"}:
                if ln["bank"] not in self.doc["banks"] or not is_range(ln["n"]):
                    self.bad(where, "bank line")
            elif isinstance(ln, dict) and ln == {"page": True}:
                if kind in ("file", "filler"):
                    self.bad(where, "a page break in a file")
            else:
                self.bad(where, "a line of no known form")
        return strings, others

    def chapters(self, chapters, where):
        if not (isinstance(chapters, list) and len(chapters) >= 3 and all(
                isinstance(c, dict) and set(c) == {"h", "bank"} and isinstance(c["h"], str)
                and c["bank"] in self.doc["banks"] for c in chapters)):
            self.bad(where, "chapters")

    def card(self, text, where, allow, line=None):
        if not isinstance(text, str) or not text:
            self.bad(where, "empty")
            return
        if not text.isascii():
            self.bad(where, "a card is English, ASCII")
        for n in PLACEHOLDER.findall(text):
            if n not in allow:
                self.bad(where, "placeholder {%s}" % n)
        if line is not None and content_words(text) & content_words(line):
            self.bad(where, "shares a word of %d letters or more with the fact's line" % CARD_WORD)

    def facts(self, kind, spec, e, slots, string_lines, other_texts, where):
        sf = self.s["facts"]
        facts = e["facts"]
        if not isinstance(facts, list):
            self.bad(where, "facts")
            return
        need = set(sf["required"]) | (set(sf["long_required_also"]) if kind == "long" else set())
        kinds_seen = {}
        for i, f in enumerate(facts):
            w = "%s fact %d" % (where, i)
            if not isinstance(f, dict) or set(f) != need:
                self.bad(w, "keys")
                continue
            slot = slots.get(f["slot"])
            if slot is None:
                self.bad(w, "no such slot")
                continue
            if f["type"] not in sf["types"] or slot.get("type") not in sf["slot_types"].get(f["type"], ()):
                self.bad(w, "type doesn't fit the slot")
            kinds = f["kinds"]
            if not (isinstance(kinds, list) and kinds and set(kinds) <= set(spec["fact_kinds"])):
                self.bad(w, "kinds")
                continue
            if ("literal" in kinds) != (f["type"] == "id"):
                self.bad(w, "a literal fact has type id, and only it")
            if "lookalike" in kinds and slot.get("same_in_family"):
                self.bad(w, "a lookalike fact on a slot the same in every period")
            for k in kinds:
                kinds_seen[k] = kinds_seen.get(k, 0) + 1
            tag = "{%s}" % f["slot"]
            if kind == "long":
                line = f["line"]
                ok = isinstance(line, str) and line.count(tag) == 1
                ok = ok and not any(tag in x for x in string_lines + other_texts)
                ok = ok and not any(tag in o["line"] for o in facts if o is not f and isinstance(o, dict))
                if isinstance(line, str):
                    self.placeholders(line, slots, set(self.s["placeholders"][kind]), w)
            else:
                holding = [x for x in string_lines if tag in x]
                line = holding[0] if holding else None
                ok = len(holding) == 1 and line.count(tag) == 1 and not any(tag in x for x in other_texts)
                if tag in e["path"] and "literal" not in kinds:
                    ok = False
            if not ok:
                self.bad(w, "the slot isn't in exactly one plain line")
                continue
            if len(line) > LONGEST_FACT_LINE:
                self.bad(w, "the fact's line is longer than %d characters" % LONGEST_FACT_LINE)
            self.card(f["want"], w + " want", allow=self.s["placeholders"]["card"], line=line)
            self.card(e["about"], w + " about", allow=(), line=line)
        if self.strict:
            for k, n in spec["min_facts"].items():
                have = len(facts) if k == "any" else kinds_seen.get(k, 0)
                if have < n:
                    self.bad(where, "fewer than %d %s facts" % (n, k))


EXPECT = {
    "a slot named name": "refused slot name", "a slot of type name": "slot who: type",
    "a missing field": "missing ['about']", "an unknown field": "unknown ['signed_by']",
    "a fact on no slot": "no such slot", "a fact's slot in a row": "exactly one plain line",
    "a fact's slot in the title": "exactly one plain line", "a fact's slot twice": "exactly one plain line",
    "a curly quote": "0x201c", "a dash": "0x2013", "a no-break space": "0xa0", "a decomposed letter": "not NFC",
    "twelve digits in a row": "more than 11 digits", "a card-shaped run": "card-shaped",
    "a pattern of twelve digits": "permit: pattern", "a card sharing a word": "shares a word",
    "a card with a slot": "placeholder {zone}", "a card not in English letters": "a card is English",
    "a literal fact not an id": "a literal fact has type id", "an id fact not literal": "a literal fact has type id",
    "a kind the entry can't have": "fact 0: kinds", "a lookalike on a family-wide slot": "the same in every period",
    "a title with no title style": "title_style don't agree", "a path outside corpus": "O-EN-01: path",
    "a path of another format": "O-EN-01: path", "a non-literal fact in the path": "exactly one plain line",
    "an unknown placeholder": "{when}", "a family placeholder in a one-off": "{period}",
    "a row in a file": "a row in a file", "a bank line with a slot": "a bank line holds a placeholder",
    "a bank that isn't there": "bank line", "an entry id of another group": "id is not O-EN-NN",
    "a language not the group's": "lang is not the group's", "a long PDF of 40 pages": "L-BREAD: pages",
    "two chapters": "chapters", "a deep fact's slot outside its line": "exactly one plain line",
    "a fact line too long": "longer than 90", "a period of eleven": "period first or count",
    "an unknown period": "F-POWER: period", "an unknown top key": "top: keys", "an id used twice": "id twice",
}


class TestTheFixture(unittest.TestCase):
    def setUp(self):
        self.raw = SCHEMA_FILE.read_bytes()
        self.s = load_schema()

    def test_it_is_ascii_in_its_canonical_form(self):
        self.assertTrue(self.raw.isascii())
        text = json.dumps(self.s, sort_keys=True, indent=1, ensure_ascii=True) + "\n"
        self.assertEqual(self.raw.decode("ascii"), text)

    def test_it_names_the_file_and_contract_it_describes(self):
        self.assertEqual((self.s["contract"], self.s["version"]), ("hayfind-bench-files-text-schema", 1))
        self.assertEqual(self.s["describes"], {"file": "scripts/bench_files_text.json",
                                               "contract": "hayfind-bench-files-text", "version": 1})
        self.assertEqual(set(self.s["top"]), {"contract", "version", "families", "long", "oneoffs", "files",
                                              "filler", "banks"})

    def test_the_letters_allowed_outside_ascii(self):
        allowed = self.s["encoding"]["non_ascii_allowed"]
        self.assertEqual(allowed, ALLOWED)
        self.assertEqual(len(allowed), 12)
        for c in allowed:
            self.assertEqual(c.encode("cp1252"), c.encode("latin-1"))
            self.assertEqual(unicodedata.normalize("NFC", c), c)

    def test_the_groups_make_section_4s_documents(self):
        groups = self.s["groups"]
        docs = sum(g["documents"] for g in groups.values())
        pdf = sum(g["documents"] for g in groups.values() if g["format"] == "pdf")
        self.assertEqual(docs, self.s["totals"]["documents"])
        self.assertEqual((docs, pdf, docs - pdf), (392, 162, 230))
        self.assertEqual(self.s["totals"], {"documents": 392, "pdf": 162, "files": 230})
        by_kind = {}
        for g in groups.values():
            by_kind[g["entry"]] = by_kind.get(g["entry"], 0) + g["entries"]
        self.assertEqual(by_kind, {"family": 8, "long": 6, "oneoff": 60, "file": 170, "filler": 60})
        no = sum(g["documents"] for g in groups.values() if g["lang"] == "no")
        self.assertEqual(no, 4 * 12 + 3 + 30 + 40 + 10 + 20 + 30)
        for name, g in groups.items():
            if g["entry"] in ("family", "long"):
                self.assertEqual(g["entries"], 1, name)

    def test_the_needs_make_section_5s_questions(self):
        needs = self.s["needs"]
        total = sum(n["questions"] for n in needs)
        self.assertEqual(total, 300)

        def by(key):
            out = {}
            for n in needs:
                out[n[key]] = out.get(n[key], 0) + n["questions"]
            return out
        self.assertEqual(by("kind"), {"lookalike": 90, "deep": 45, "other": 105, "literal": 60})
        self.assertEqual(by("format"), {"pdf": 225, "md": 50, "txt": 25})

    def test_each_entry_kind_says_its_fields_and_fact_kinds(self):
        entries = self.s["entries"]
        self.assertEqual(set(entries), {"family", "long", "oneoff", "file", "filler"})
        lists = sorted(e["list"] for e in entries.values())
        self.assertEqual(lists, sorted(set(self.s["top"]) - {"contract", "version", "banks"}))
        for name, e in entries.items():
            for key in ("id", "lang", "format", "path", "lines" if name != "long" else "front", "slots"):
                self.assertIn(key, e["required"], name)
            self.assertFalse(set(e["required"]) & set(e["optional"]), name)
            self.assertLessEqual(set(e["fact_kinds"]), {"lookalike", "deep", "other", "literal"})
            self.assertEqual("facts" in e["required"], bool(e["fact_kinds"]), name)
            self.assertEqual("about" in e["required"], bool(e["fact_kinds"]), name)
        self.assertEqual(entries["filler"]["fact_kinds"], [])

    def test_no_slot_holds_a_name(self):
        st = self.s["slots"]
        self.assertNotIn("name", st["types"])
        self.assertIn("a slot named name", st["refused"])
        self.assertIn("a slot of type name", st["refused"])
        for ty, slot_types in self.s["facts"]["slot_types"].items():
            self.assertLessEqual(set(slot_types), set(st["types"]), ty)

    def test_every_fact_type_has_its_slot_types(self):
        sf = self.s["facts"]
        self.assertEqual(sf["types"], ["amount", "date", "month", "number", "duration", "name", "id", "text"])
        self.assertEqual(set(sf["slot_types"]), set(sf["types"]))


class TestTheExample(unittest.TestCase):
    def setUp(self):
        self.s = load_schema()
        self.ex = self.s["example"]

    def check(self, doc, strict=False):
        return TextCheck(self.s, doc, strict=strict).run()

    def test_it_meets_every_rule(self):
        self.assertEqual(self.check(self.ex), [])

    def test_it_holds_an_entry_of_each_kind_and_norwegian_letters(self):
        for spec in self.s["entries"].values():
            self.assertTrue(self.ex[spec["list"]], spec["list"])
        letters = {c for t in strings_of(self.ex) for c in t if not c.isascii()}
        self.assertTrue(letters)
        self.assertLessEqual(letters, set(ALLOWED))

    def test_it_is_not_the_whole_set(self):
        problems = self.check(self.ex, strict=True)
        self.assertTrue(any(p.startswith("group F-PAY") for p in problems))
        self.assertTrue(any("fewer than 10 deep facts" in p for p in problems))
        self.assertTrue(any("fewer than 40 lines" in p for p in problems))

    def broken(self, change):
        doc = copy.deepcopy(self.ex)
        change(doc)
        return self.check(doc)

    def test_each_rule_refuses_what_it_is_for(self):
        fam = lambda d: d["families"][0]          # noqa: E731
        one = lambda d: d["oneoffs"][0]           # noqa: E731
        cases = {
            "a slot named name": lambda d: one(d)["slots"].update(name={"type": "choice", "options": ["X"]}),
            "a slot of type name": lambda d: one(d)["slots"].update(who={"type": "name", "options": ["X"]}),
            "a missing field": lambda d: fam(d).pop("about"),
            "an unknown field": lambda d: one(d).update(signed_by="X"),
            "a fact on no slot": lambda d: one(d)["facts"][0].update(slot="nowhere"),
            "a fact's slot in a row": lambda d: fam(d)["lines"].append({"row": ["Sum", "{total} kr"]}),
            "a fact's slot in the title": lambda d: fam(d).update(title="Regning {total}"),
            "a fact's slot twice": lambda d: fam(d)["lines"].append("Igjen: {total} kr"),
            "a curly quote": lambda d: one(d)["lines"].append(chr(0x201C) + "Hello" + chr(0x201D)),
            "a dash": lambda d: one(d)["lines"].append("one " + chr(0x2013) + " two"),
            "a no-break space": lambda d: one(d)["lines"].append("12" + chr(0xA0) + "kr"),
            "a decomposed letter": lambda d: one(d)["lines"].append("a" + chr(0x30A)),
            "twelve digits in a row": lambda d: one(d)["lines"].append("Konto 123456789012"),
            "a card-shaped run": lambda d: one(d)["lines"].append("4111 1111 1111 1111"),
            "a pattern of twelve digits": lambda d: one(d)["slots"]["permit"].update(pattern="#" * 12),
            "a card sharing a word": lambda d: one(d)["facts"][1].update(want="the permit reference"),
            "a card with a slot": lambda d: one(d)["facts"][0].update(want="the zone {zone}"),
            "a card not in English letters": lambda d: one(d).update(about="Et brev om " + chr(0xE5) + "r"),
            "a literal fact not an id": lambda d: one(d)["facts"][0].update(kinds=["literal"]),
            "an id fact not literal": lambda d: one(d)["facts"][1].update(kinds=["other"]),
            "a kind the entry can't have": lambda d: one(d)["facts"][0].update(kinds=["deep"]),
            "a lookalike on a family-wide slot": lambda d: fam(d)["facts"].append(
                {"slot": "customer", "type": "id", "kinds": ["lookalike"], "want": "the client code"}),
            "a title with no title style": lambda d: one(d).update(title="Parking permit"),
            "a path outside corpus": lambda d: one(d).update(path="../letters/x.pdf"),
            "a path of another format": lambda d: one(d).update(path="letters/x.md"),
            "a non-literal fact in the path": lambda d: one(d).update(path="letters/{zone}.pdf"),
            "an unknown placeholder": lambda d: one(d)["lines"].append("Sent {when}"),
            "a family placeholder in a one-off": lambda d: one(d)["lines"].append("For {period}"),
            "a row in a file": lambda d: d["files"][0]["lines"].append({"row": ["a", "b"]}),
            "a bank line with a slot": lambda d: d["banks"]["garden-en"]["lines"].append("Plant {n} bulbs."),
            "a bank that isn't there": lambda d: d["filler"][0]["lines"].append({"bank": "none", "n": [1, 2]}),
            "an entry id of another group": lambda d: one(d).update(id="O-NO-01"),
            "a language not the group's": lambda d: one(d).update(lang="no"),
            "a long PDF of 40 pages": lambda d: d["long"][0].update(pages=40),
            "two chapters": lambda d: d["long"][0]["chapters"].pop(),
            "a deep fact's slot outside its line": lambda d: d["long"][0]["front"].append("Rest {rest}"),
            "a fact line too long": lambda d: one(d)["lines"].__setitem__(
                2, "Valid in parking area: {zone}" + " and so on" * 8),
            "a period of eleven": lambda d: fam(d)["period"].update(count=11),
            "an unknown period": lambda d: fam(d)["period"].update(every="week"),
            "an unknown top key": lambda d: d.update(extra=[]),
            "an id used twice": lambda d: d["files"][1].update(id="N-NO-01", group="N-NO", lang="no"),
        }
        self.assertEqual(self.check(self.ex), [])
        self.assertEqual(set(cases), set(EXPECT))
        for what, change in cases.items():
            with self.subTest(what=what):
                problems = self.broken(change)
                self.assertTrue(any(EXPECT[what] in p for p in problems), (what, problems))


if __name__ == "__main__":
    unittest.main()


# ------------------------------------------------------------------ the script


def load_script():
    spec = importlib.util.spec_from_file_location("bench_files_s", str(SCRIPT))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


B = load_script() if SCRIPT.is_file() else None
AE, OE, AA = chr(0xE6), chr(0xF8), chr(0xE5)

# ------------------------------------------------------------------ a stand-in text file: invented, neutral, whole

BANK_WORDS = {
    "en": (("The office", "The service desk", "Our team", "The archive", "The workshop", "The front desk"),
           ("opens", "checks", "updates", "reviews", "sorts", "stores", "prints", "labels"),
           ("the letters", "the forms", "the boxes", "the records", "the folders", "the parcels"),
           ("every week.", "in the morning.", "after lunch.", "before the weekend.", "on request.", "by hand.")),
    "no": (("Kontoret", "Arkivet", "Verkstedet", "Resepsjonen", "Teamet v" + AA + "rt", "Lageret"),
           (AA + "pner", "sjekker", "oppdaterer", "sorterer", "lagrer", "merker", "skriver ut", "leser"),
           ("brevene", "skjemaene", "boksene", "mappene", "pakkene", "arkene"),
           ("hver uke.", "om morgenen.", "etter lunsj.", "f" + OE + "r helgen.", "p" + AA + " foresp" + OE + "rsel.",
            "for h" + AA + "nd.")),
}
FAMILY_PERIODS = (
    {"every": "month", "first": "2024-01", "count": 12, "issue_day": 5},
    {"every": "quarter", "first": "2021-Q2", "count": 12, "issue_day": 10},
    {"every": "year", "first": "2012", "count": 12, "issue_month": 2, "issue_day": 3},
    {"every": "dates", "dates": ["2025-%02d-%02d" % (m, 3 + 2 * m) for m in range(1, 13)]},
)
FAMILY_WORDS = {"en": {"bill": "Invoice", "total": "Total to pay", "used": "Used this period", "due": "Pay by",
                       "ref": "Reference", "fee": "Fixed fee", "item": "Item", "cust": "Customer", "date": "Date"},
                "no": {"bill": "Faktura", "total": AA + " betale", "used": "Brukt denne perioden", "due": "Forfall",
                       "ref": "Referanse", "fee": "Fastledd", "item": "Post", "cust": "Kunde", "date": "Dato"}}
FAMILY_IDS = {"no": ("F-BANK", "F-NET", "F-PAY", "F-POWER"), "en": ("F-ENERGY", "F-INS", "F-PHONE", "F-PRINT")}
LONG_IDS = {"no": ("L-COOP", "L-HEAT", "L-PLAN"), "en": ("L-BREAD", "L-PUMP", "L-TRUST")}


def bank_lines(lang, first, n=40):
    """n distinct sentences in `lang`, no digit, each starting with `first`."""
    subj, verb, obj, tail = BANK_WORDS[lang]
    out, i = [], 0
    while len(out) < n:
        s = "%s %s %s %s %s" % (first, subj[i % 6].lower(), verb[(i // 6) % 8], obj[(i // 48 + i) % 6],
                                tail[(i * 5) % 6])
        if s not in out:
            out.append(s)
        i += 1
    return out


def family_entry(k, lang, period, title_style):
    w = FAMILY_WORDS[lang]
    fid = FAMILY_IDS[lang][k]
    path = ("bills/%s/%s-{n}.pdf" % (fid.lower(), lang) if period["every"] == "dates"
            else "bills/%s/%s-{yyyy}-{mm}.pdf" % (fid.lower(), lang))
    title = {"none": None, "specific": "%s {period}" % w["bill"], "generic": w["bill"]}[title_style]
    return {
        "id": fid, "lang": lang, "format": "pdf",
        "sender": "Sample Utility %d %s" % (k, "AS" if lang == "no" else "Ltd"),
        "about": "A regular bill from a made-up utility company.", "header": "{sender}",
        "name_style": "opaque" if period["every"] == "dates" else "dated", "title": title, "title_style": title_style,
        "pages": [2, 3], "path": path, "period": period,
        "slots": {"customer": {"type": "id", "pattern": "C-######", "same_in_family": True},
                  "total": {"type": "amount", "lo": 31000, "hi": 980000, "currency": "NOK"},
                  "usage": {"type": "number", "lo": 1000, "hi": 99999, "unit": "kWh"},
                  "due": {"type": "date", "offset_days": [14, 21]},
                  "ref": {"type": "id", "pattern": "R-@@####-@"},
                  "fee": {"type": "amount", "lo": 18000, "hi": 18000, "currency": "NOK"},
                  "item": {"type": "amount", "lo": 100, "hi": 999, "currency": "NOK"}},
        "lines": [{"h": "%s {period}" % w["bill"]}, "%s: {customer}" % w["cust"], "%s: {doc_date}" % w["date"],
                  "%s: {usage} kWh" % w["used"], {"row": [w["fee"], "{fee} kr"]},
                  {"row": [w["item"], "{item} kr"], "repeat": [1, 3]},
                  "%s: {total} kr" % w["total"], "%s: {due}" % w["due"], "%s: {ref}" % w["ref"], {"page": True},
                  {"bank": "b-%s" % lang, "n": [3, 5]}],
        "facts": [{"slot": "total", "type": "amount", "kinds": ["lookalike"], "want": "the sum for {period_en}"},
                  {"slot": "usage", "type": "number", "kinds": ["lookalike"], "want": "the use in {period_en}"},
                  {"slot": "due", "type": "date", "kinds": ["lookalike"], "want": "the last day for {period_en}"},
                  {"slot": "ref", "type": "id", "kinds": ["literal"], "want": "the code of {period_en}"}]}


def long_entry(k, lang, pages):
    slots, facts = {}, []
    kinds = (("number", {"type": "number", "lo": 10000, "hi": 99999, "unit": "units"}, "Part %d holds {s%d} units."),
             ("amount", {"type": "amount", "lo": 100000, "hi": 9999999, "currency": "NOK"}, "Part %d costs {s%d} kr."),
             ("duration", {"type": "duration", "lo": 100, "hi": 999, "unit": "minutes"}, "Part %d runs {s%d}."),
             ("number", {"type": "number", "lo": 10000, "hi": 99999}, "Part %d weighs {s%d} grams."))
    for i in range(10):
        t, spec, line = kinds[i % 4]
        slots["s%d" % i] = dict(spec)
        facts.append({"slot": "s%d" % i, "type": t, "kinds": ["deep"], "line": line % (i + 1, i),
                      "want": "a figure of block %s" % "abcdefghij"[i]})
    slots["d0"] = {"type": "date", "offset_days": [30, 900]}
    facts.append({"slot": "d0", "type": "date", "kinds": ["deep"], "line": "Service is due on {d0}.",
                  "want": "the next maintenance day"})
    slots["m0"] = {"type": "month", "offset_months": [6, 60]}
    facts.append({"slot": "m0", "type": "month", "kinds": ["deep"], "line": "Support ends in {m0}.",
                  "want": "the last month of help"})
    for i in range(2):
        slots["p%d" % i] = {"type": "id", "pattern": "PN-%d-#####" % (i + 1)}
        facts.append({"slot": "p%d" % i, "type": "id", "kinds": ["literal"], "line": "Spare code: {p%d}" % i,
                      "want": "the replacement item number"})
    return {"id": LONG_IDS[lang][k], "lang": lang, "format": "pdf", "date": "2024-0%d-1%d" % (k + 1, k),
            "about": "A long manual for a made-up machine.", "header": "Sample Machine %s%d" % (lang.upper(), k),
            "name_style": "descriptive", "title": "Sample Machine %d" % k if k % 2 else None,
            "title_style": "specific" if k % 2 else "none", "pages": pages,
            "path": "manuals/%s-machine-%d.pdf" % (lang, k), "slots": slots, "facts": facts,
            "front": [{"h": "Sample Machine %d" % k}, "Manual", ""],
            "chapters": [{"h": "Part one", "bank": "b-%s" % lang}, {"h": "Part two", "bank": "c-%s" % lang},
                         {"h": "Part three", "bank": "b-%s" % lang}]}


def oneoff_entry(k, lang):
    return {"id": "O-%s-%02d" % (lang.upper(), k), "group": "O-%s" % lang.upper(), "lang": lang, "format": "pdf",
            "date": "2025-%02d-%02d" % (k % 12 + 1, k % 27 + 1), "sender": "Sample Shop %d" % k,
            "about": "A receipt from a made-up shop.", "header": "{sender}", "name_style": "descriptive",
            "title": "Receipt %d" % k if k % 3 == 0 else None, "title_style": "generic" if k % 3 == 0 else "none",
            "pages": [1, 1], "path": "receipts/%s/receipt-%02d.pdf" % (lang, k),
            "slots": {"paid": {"type": "amount", "lo": 1000, "hi": 999999, "currency": "NOK"},
                      "order": {"type": "id", "pattern": "OR-%02d-####" % k},
                      "point": {"type": "choice", "options": ["North Gate", "East Hall", "West Yard"]}},
            "lines": ["Receipt from {sender}", "Bought on {doc_date}", "Paid: {paid} kr", "Order: {order}",
                      "Pickup: {point}", "", {"bank": "b-%s" % lang, "n": [2, 3]}],
            "facts": [{"slot": "paid" if k % 2 else "point", "type": "amount" if k % 2 else "name",
                       "kinds": ["other"], "want": "the money handed over" if k % 2 else "where to collect it"},
                      {"slot": "order", "type": "id", "kinds": ["literal"], "want": "the purchase reference"}]}


def file_entry(group, k, lang, fmt):
    return {"id": "%s-%02d" % (group, k), "group": group, "lang": lang, "format": fmt,
            "date": "2025-%02d-%02d" % (k % 12 + 1, k % 28 + 1), "about": "A short note.",
            "name_style": "descriptive", "path": "%s/note-%02d.%s" % (group.lower(), k, fmt),
            "slots": {"walk": {"type": "duration", "lo": 2, "hi": 9, "unit": "hours"},
                      "key": {"type": "id", "pattern": "key_%02d_@@@" % k}},
            "lines": ["Note %d" % k, "", "The trip takes {walk}.", "Set {key} to change it.",
                      {"bank": "b-%s" % lang, "n": [2, 4]}],
            "facts": [{"slot": "walk", "type": "duration", "kinds": ["other"], "want": "the travel time"},
                      {"slot": "key", "type": "id", "kinds": ["literal"], "want": "which option to edit"}]}


def filler_entry(group, k, lang, fmt):
    return {"id": "%s-%02d" % (group, k), "group": group, "lang": lang, "format": fmt,
            "path": "other/%s-%02d.%s" % (group.lower(), k, fmt), "slots": {},
            "lines": ["Notes %d" % k, "", {"bank": "c-%s" % lang, "n": [3, 6]}]}


def fixture_bank(full=True, long_pages=60):
    """A text file the schema takes (strict when `full`): section 4's 392 documents, or a few of each kind."""
    banks = {"%s-%s" % (b, lang): {"lang": lang, "lines": bank_lines(lang, "Alpha" if b == "b" else "Beta")}
             for b in ("b", "c") for lang in ("no", "en")}
    styles = ("specific", "generic", "none", "specific")
    nfam = 4 if full else 1
    fams = [family_entry(k, lang, FAMILY_PERIODS[(k + j) % 4], styles[(k + 2 * j) % 4])
            for j, lang in enumerate(("no", "en")) for k in range(nfam)]
    longs = [long_entry(k, lang, long_pages) for lang in ("no", "en") for k in range(3 if full else 1)]
    ones = [oneoff_entry(k, lang) for lang in ("no", "en") for k in range(1, 31 if full else 4)]
    groups = (("N-NO", "no", "md", 40), ("N-EN", "en", "md", 40), ("T-EN", "en", "md", 40), ("T-NO", "no", "md", 10),
              ("X-EN", "en", "txt", 20), ("X-NO", "no", "txt", 20))
    files = [file_entry(g, k, lang, fmt) for g, lang, fmt, n in groups for k in range(1, (n if full else 2) + 1)]
    fill = [filler_entry(g, k, lang, ("md", "txt")[k % 2]) for g, lang in (("FILL-NO", "no"), ("FILL-EN", "en"))
            for k in range(1, 31 if full else 2)]
    return {"contract": "hayfind-bench-files-text", "version": 1, "banks": banks, "families": fams, "long": longs,
            "oneoffs": ones, "files": files, "filler": fill}


SMALL_PLAN = {
    "quotas": {"lookalike": {"no>no": 2, "en>en": 2, "no>en": 1, "en>no": 1},
               "deep": {"no>no": 1, "en>en": 1, "no>en": 1, "en>no": 1},
               "other": {"no>no": 2, "en>en": 2, "no>en": 1, "en>no": 1},
               "literal": {"no>no": 1, "en>en": 1, "no>en": 1, "en>no": 1}},
    "formats": {"lookalike": {"pdf": 6}, "deep": {"pdf": 4}, "other": {"pdf": 2, "md": 2, "txt": 2},
                "literal": {"pdf": 2, "md": 1, "txt": 1}},
    "bands": {"mid": 2, "late": 2},
    "chat": {"lookalike": {"no": 1, "en": 1}, "deep": {"no": 1, "en": 1}, "other": {"no": 1, "en": 1},
             "literal": {"no": 1, "en": 0}}}

# section 5's table, written out again here (not read from the script): questions per kind and pair, per kind and
# format, the deep questions' bands, and the chat questions per kind and question language
SECTION_5 = {"lookalike": {"no>no": 36, "en>en": 36, "no>en": 9, "en>no": 9},
             "deep": {"no>no": 15, "en>en": 15, "no>en": 8, "en>no": 7},
             "other": {"no>no": 33, "en>en": 33, "no>en": 20, "en>no": 19},
             "literal": {"no>no": 21, "en>en": 21, "no>en": 8, "en>no": 10}}
SECTION_5_FORMATS = {"lookalike": {"pdf": 90}, "deep": {"pdf": 45}, "other": {"pdf": 60, "md": 30, "txt": 15},
                     "literal": {"pdf": 30, "md": 20, "txt": 10}}
SECTION_5_CHAT = {"lookalike": {"no": 5, "en": 4}, "deep": {"no": 2, "en": 3}, "other": {"no": 5, "en": 5},
                  "literal": {"no": 3, "en": 3}}

_SETS = {}


def fixture_set():
    """The whole stand-in set, made once."""
    if "full" not in _SETS:
        _SETS["full"] = B.build_set(fixture_bank())
    return _SETS["full"]


def have(tool):
    return shutil.which(tool, path=os.pathsep.join([os.environ.get("PATH", ""), "/opt/homebrew/bin",
                                                     "/usr/local/bin"]))


def write_data(folder, bank=None, questions=None):
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "bench_files_text.json").write_text(json.dumps(bank or fixture_bank(full=False), ensure_ascii=False),
                                                 encoding="utf-8")
    if questions is not None:
        (folder / "bench_files_questions.json").write_text(json.dumps({"questions": questions}), encoding="utf-8")
    return folder


def boundary_count(text, forms):
    """How often any of `forms` occurs in `text` with no letter or digit beside it: this test's own count, NFC and
    lower case, the separators inside a number's groups of three digits taken out."""
    def norm(s):
        s = " ".join(unicodedata.normalize("NFC", s).casefold().split())
        return re.sub("(?<=[0-9])[,. ](?=[0-9]{3}(?![0-9]))", "", s)
    t = norm(text)
    n = 0
    for f in set(norm(f) for f in forms):
        n += len(re.findall(r"(?<![^\W_])" + re.escape(f) + r"(?![^\W_])", t))
    return n


@unittest.skipUnless((ROOT / "scripts").is_dir(), "scripts/ is only in a work tree")
class Script(unittest.TestCase):
    def setUp(self):
        self.assertIsNotNone(B, "scripts/bench_files.py isn't there")

    def tmpdir(self):
        d = Path(os.path.realpath(tempfile.mkdtemp(prefix="hf-bf-", dir="/tmp")))
        self.addCleanup(shutil.rmtree, str(d), True)
        return d


class TestKeyedChoice(Script):
    def test_fixed_vectors(self):
        self.assertEqual(B.SET_NAME, "hayfind-files-1")
        for key in ("a", "q001", "F-POWER/03/total", "plan/deep/L-COOP/s3"):
            want = int.from_bytes(hashlib.sha256(("hayfind-files-1/" + key).encode("utf-8")).digest()[:8], "big")
            self.assertEqual(B.keyed(key), want, key)
        self.assertEqual(B.keyed("a"), KEYED_A)
        self.assertEqual(B.pick("x", "abcdefg"), PICK_X)
        self.assertEqual(B.num("y", 10, 20), NUM_Y)
        self.assertEqual(B.share("z"), B.keyed("z") / 2.0 ** 64)
        self.assertEqual([B.num("n/%d" % i, 1, 6) for i in range(8)], NUMS_1_6)
        with self.assertRaises(ValueError):
            B.num("y", 3, 2)
        with self.assertRaises(ValueError):
            B.pick("x", [])

    def test_a_new_entry_leaves_every_other_document_as_it_was(self):
        before = {d.path: d.data for d in fixture_set().docs}
        bank = fixture_bank()
        bank["filler"].append(filler_entry("FILL-EN", 31, "en", "txt"))
        bank["files"].append(file_entry("N-EN", 41, "en", "md"))
        after = {d.path: d.data for d in B.build_set(bank).docs}
        self.assertEqual(sorted(set(after) - set(before)), ["n-en/note-41.md", "other/fill-en-31.txt"])
        for path, data in before.items():
            self.assertEqual(after[path], data, path)


class TestFormats(Script):
    def test_amounts(self):
        self.assertEqual((B.fmt_amount(231840, "no"), B.fmt_amount(231840, "en")), ("2 318,40", "2,318.40"))
        self.assertEqual((B.fmt_amount(5, "no"), B.fmt_amount(5, "en")), ("0,05", "0.05"))
        self.assertEqual((B.fmt_amount(123456789, "no"), B.fmt_amount(123456789, "en")),
                         ("1 234 567,89", "1,234,567.89"))
        self.assertEqual(B.amount_forms(231840), ["2 318,40", "2318,40", "2 318.40", "2318.40", "2,318.40"])
        self.assertEqual(B.amount_forms(98765), ["987,65", "987.65"])

    def test_numbers(self):
        self.assertEqual((B.fmt_number(1482, "no"), B.fmt_number(1482, "en")), ("1 482", "1,482"))
        self.assertEqual((B.fmt_number(12, "no"), B.fmt_number(1000000, "en")), ("12", "1,000,000"))
        self.assertEqual(B.number_forms(1482), ["1 482", "1482", "1,482"])
        self.assertEqual(B.number_forms(750), ["750"])

    def test_dates_and_months(self):
        d = dt.date(2025, 3, 14)
        self.assertEqual((B.fmt_date(d, "no"), B.fmt_date(d, "en")), ("14. mars 2025", "14 March 2025"))
        self.assertEqual((B.fmt_date(d, "no", "numeric"), B.fmt_date(d, "en", "numeric")), ("14.03.2025", "2025-03-14"))
        self.assertEqual(B.date_forms(d), ["14.03.2025", "14. mars 2025", "14 March 2025", "March 14, 2025",
                                           "2025-03-14"])
        self.assertEqual((B.fmt_month(2028, 3, "no"), B.fmt_month(2028, 3, "en")), ("mars 2028", "March 2028"))
        self.assertEqual(B.month_forms(2028, 3), ["March 2028", "mars 2028", "2028-03", "03.2028"])
        self.assertEqual([B.MONTHS["no"][i] for i in (0, 4, 11)], ["januar", "mai", "desember"])

    def test_durations(self):
        self.assertEqual((B.fmt_duration(1, "minutes", "no"), B.fmt_duration(52, "minutes", "en")),
                         ("1 minutt", "52 minutes"))
        self.assertEqual((B.fmt_duration(3, "hours", "no"), B.fmt_duration(1, "hours", "en")), ("3 timer", "1 hour"))
        self.assertEqual((B.fmt_duration(1, "days", "no"), B.fmt_duration(9, "days", "en")), ("1 dag", "9 days"))
        self.assertEqual(B.duration_forms(52, "minutes"), ["52 min", "52 minutes", "52 minutter"])
        self.assertEqual(B.duration_forms(3, "hours"), ["3 hours", "3 timer"])

    def test_periods(self):
        q = ("quarter", 2024, 1, dt.date(2024, 4, 10))
        self.assertEqual(B._period_places(q, "no")[:2], ("1. kvartal 2024", "Q1 2024"))
        self.assertEqual(B._period_places(q, "en")[:2], ("Q1 2024", "Q1 2024"))
        self.assertEqual(B._period_places(("month", 2025, 3, dt.date(2025, 4, 5)), "no")[:2],
                         ("mars 2025", "March 2025"))
        self.assertEqual(B._period_places(("year", 2019, None, dt.date(2019, 2, 3)), "no")[:2], ("2019", "2019"))


class TestThePdfWriter(Script):
    def page(self, title=None):
        ops = B.page_ops("Example header", [("text", "First line (one)", 10, False), ("row", ["Cell one", "Cell two"]),
                                            ("blank",), ("text", "A heading", 12, True)], "Page 1 of 1")
        return B.pdf_bytes([ops], title)

    def test_a_fixed_page(self):
        self.assertEqual(hashlib.sha256(self.page()).hexdigest(), PAGE_SHA256)
        self.assertEqual(hashlib.sha256(self.page("Example title")).hexdigest(), TITLED_PAGE_SHA256)

    def test_nothing_that_differs_between_runs_or_macs(self):
        for data in (self.page(), self.page("Example title")):
            self.assertTrue(data.startswith(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n"))
            for word in (b"/ID", b"FlateDecode", b"/CreationDate", b"/ModDate", b"/Producer", b"/Creator"):
                self.assertNotIn(word, data)
            data[15:].decode("ascii")
        self.assertNotIn(b"/Info", self.page())
        self.assertIn(b"/Info", self.page("Example title"))

    def test_the_cross_reference_table(self):
        data = self.page("Example title")
        start = int(data.rsplit(b"startxref\n", 1)[1].split(b"\n")[0])
        self.assertTrue(data[start:].startswith(b"xref\n0 "))
        lines = data[start:].split(b"\n")
        n = int(lines[1].split()[1])
        for i in range(1, n):
            off = int(lines[2 + i][:10])
            self.assertTrue(data[off:].startswith(b"%d 0 obj\n" % i), i)

    def test_text_in_winansi(self):
        self.assertEqual(B.pdf_string("bl" + AA + " (x) \\"), "bl\\345 \\(x\\) \\\\")
        with self.assertRaises(UnicodeEncodeError):
            B.pdf_string("snow " + chr(0x2603))
        self.assertEqual(B.pdf_title("Str" + OE + "m"), "Str\\370m")
        with self.assertRaises(ValueError):
            B.pdf_title("it" + chr(0x2019) + "s")

    @unittest.skipUnless(have("pdftotext"), "needs poppler's pdftotext")
    def test_pdftotext_reads_each_line(self):
        d = self.tmpdir()
        (d / "p.pdf").write_bytes(self.page("Example title"))
        out = subprocess.run([have("pdftotext"), "-enc", "UTF-8", str(d / "p.pdf"), "-"], capture_output=True,
                             timeout=60, check=True).stdout.decode("utf-8")
        for line in ("Example header", "First line (one)", "A heading", "Page 1 of 1"):
            self.assertIn(line, out)
        info = subprocess.run([have("pdfinfo"), str(d / "p.pdf")], capture_output=True, timeout=60)
        self.assertEqual((info.returncode, info.stderr), (0, b""))
        self.assertIn(b"Example title", info.stdout)


class SetChecks(object):
    """The checks every set must pass: the stand-in's here, the published one's in TestThePublishedSet."""

    def the_set(self):
        return fixture_set()

    def test_counts(self):
        self.assertEqual(self.the_set().counts(), {"documents": 392, "pdfs": 162, "files": 230, "questions": 300})

    def test_every_fact_once_in_its_document_and_in_no_sibling(self):
        for c in self.the_set().slots:
            at = c.doc.fact_at[c.fact[0]]
            forms = at["value"].accept
            text = c.doc.text + ("\n" + c.doc.title if c.doc.title else "")
            self.assertEqual(boundary_count(text, forms), 1, c.id)
            self.assertIn(at["line"], c.doc.text.split("\n"), c.id)
            self.assertEqual(c.doc.text[at["offset"]:at["offset"] + len(at["line"])], at["line"], c.id)
            for s in c.doc.siblings:
                self.assertEqual(boundary_count(s.text + "\n" + (s.title or ""), forms), 0, c.id)

    def test_every_text_distinct_and_every_path_once(self):
        docs = self.the_set().docs
        self.assertEqual(len({d.text for d in docs}), len(docs))
        self.assertEqual(len({d.path for d in docs}), len(docs))
        for d in docs:
            self.assertTrue(d.path.isascii() and d.path.endswith("." + d.format), d.path)

    def test_no_card_shaped_digit_run(self):
        for d in self.the_set().docs:
            for t in (d.text, d.title or "", d.path):
                self.assertIsNone(redact._CARD.search(t), d.path)

    @unittest.skipUnless(redact.SCANNER.there(), "needs a secret scanner")
    def test_hayfinds_redaction_finds_nothing(self):
        staging = Path(os.path.realpath(tempfile.mkdtemp(prefix="hf-bf-st-", dir="/tmp")))
        self.addCleanup(shutil.rmtree, str(staging), True)
        items = [(d.path, d.text) for d in self.the_set().docs]
        items += [(d.path + "#title", d.title) for d in self.the_set().docs if d.title]
        got = redact.scan_and_redact(items, staging)
        found = sorted(k for k, (red, n, ids) in got.items() if n or red is None or ids)
        self.assertEqual(found, [])

    def test_the_plan_is_section_5s(self):
        slots = self.the_set().slots
        for kind in SECTION_5:
            pairs = {p: sum(1 for c in slots if c.kind == kind and c.pair == p) for p in SECTION_5[kind]}
            self.assertEqual(pairs, SECTION_5[kind], kind)
            formats = {f: sum(1 for c in slots if c.kind == kind and c.doc.format == f)
                       for f in SECTION_5_FORMATS[kind]}
            self.assertEqual(formats, SECTION_5_FORMATS[kind], kind)
            chat = {lang: sum(1 for c in slots if c.kind == kind and c.chat and c.pair.startswith(lang))
                    for lang in ("no", "en")}
            self.assertEqual(chat, SECTION_5_CHAT[kind], kind)
        self.assertEqual(sum(1 for c in slots if c.chat), 30)
        self.assertEqual([c.id for c in slots], ["q%03d" % i for i in range(1, 301)])
        for c in slots:
            self.assertEqual(c.pair.split(">")[1], c.doc.lang, c.id)
        others = [c.doc.path for c in slots if c.kind == "other" and c.doc.format == "pdf"]
        self.assertEqual(len(others), len(set(others)))                 # one question per one-off

    def test_deep_facts_lie_in_their_bands(self):
        deep = [c for c in self.the_set().slots if c.kind == "deep"]
        self.assertEqual(sorted(c.band for c in deep).count("mid"), 15)
        self.assertEqual(sorted(c.band for c in deep).count("late"), 30)
        for c in deep:
            depth = c.doc.fact_at[c.fact[0]]["depth"]
            if c.band == "mid":
                self.assertTrue(0.50 <= depth < 0.75, (c.id, depth))
            else:
                self.assertTrue(0.75 <= depth <= 1.0, (c.id, depth))
            self.assertEqual(c.doc.kind, "long")

    def test_the_key_and_the_cards(self):
        s = self.the_set()
        key, cards = s.key(), s.cards()["cards"]
        self.assertEqual(key["rule"], B.RULE)
        self.assertEqual(sorted(key["questions"]), sorted(cards))
        for qid, k in key["questions"].items():
            self.assertEqual(set(k) - {"siblings", "band"},
                             {"kind", "pair", "format", "path", "name_style", "title_style", "page", "offset", "depth",
                              "line", "fact", "question", "copy_run", "chat"})
            self.assertEqual("siblings" in k, k["kind"] == "lookalike")
            self.assertEqual(len(k.get("siblings", [None] * 11)), 11)
            self.assertEqual(set(k["fact"]), {"type", "value", "accept"})
            self.assertEqual(k["page"] is None, k["format"] != "pdf")
            card = cards[qid]
            self.assertEqual(set(card) - {"literal"}, {"kind", "language", "card"})
            self.assertEqual(card["language"], k["pair"].split(">")[0])
            self.assertIn(" You want: ", card["card"])
            self.assertNotIn(k["line"], card["card"])
            self.assertNotIn(k["path"], card["card"])
            self.assertEqual(card.get("literal"), k["fact"]["value"] if k["kind"] == "literal" else None)


class TestTheGenerator(SetChecks, Script):
    def test_the_stand_in_meets_the_schema(self):
        self.assertEqual(TextCheck(load_schema(), fixture_bank(), strict=True).run(), [])
        self.assertEqual(TextCheck(load_schema(), fixture_bank(full=False)).run(), [])

    def test_long_pdfs_have_their_page_count_and_files_their_dates(self):
        s = self.the_set()
        self.assertEqual([d.pages for d in s.docs if d.kind == "long"], [60] * 6)
        self.assertEqual({d.date for d in s.docs if d.kind == "filler"}, {dt.date(2025, 6, 15)})
        fam = [d for d in s.docs if d.entry["id"] == "F-BANK"]
        self.assertEqual(len(fam), 12)
        self.assertEqual(len({d.text.split("\n")[0] for d in fam}), 1)        # one sender's header on each

    def test_a_data_error_names_the_place_never_the_text(self):
        bank = fixture_bank(full=False)
        bank["oneoffs"][0]["lines"].append("Paid again: {paid} kr")
        with self.assertRaises(B.CheckFailed) as cm:
            B.build_set(bank, plan=SMALL_PLAN)
        self.assertEqual(str(cm.exception),
                         "bench_files_text.json can't be read as the set's data (oneoffs[0].facts[0])")
        bank = fixture_bank(full=False)
        bank["files"][0]["lines"][0] = "Note {when}"
        with self.assertRaises(B.CheckFailed) as cm:
            B.build_set(bank, plan=SMALL_PLAN)
        self.assertIn("(files[0].lines[0]: {when})", str(cm.exception))
        bank = fixture_bank(full=False)
        bank["version"] = 2
        d = write_data(self.tmpdir(), bank)
        with self.assertRaises(B.CheckFailed) as cm:
            B.load_set(d, SMALL_PLAN)
        self.assertEqual(str(cm.exception), "bench_files_text.json can't be read as the set's data (contract, version)")
        (d / "bench_files_text.json").write_text("{", encoding="utf-8")
        with self.assertRaises(B.CheckFailed) as cm:
            B.load_set(d, SMALL_PLAN)
        self.assertEqual(str(cm.exception), "bench_files_text.json can't be read as the set's data (JSONDecodeError)")

    def test_a_plan_the_facts_cant_meet(self):
        plan = copy.deepcopy(SMALL_PLAN)
        plan["quotas"]["deep"]["no>no"] = 40
        plan["formats"]["deep"]["pdf"] = 43
        with self.assertRaises(B.CheckFailed) as cm:
            B.build_set(fixture_bank(full=False), plan=plan)
        self.assertIn("(plan: deep", str(cm.exception))

    def test_bounds_below_zero_or_the_wrong_way_round(self):
        doc = argparse.Namespace(lang="no")
        for spec in ({"type": "amount", "lo": 500, "hi": 100, "currency": "NOK"},
                     {"type": "amount", "lo": -231840, "hi": 100, "currency": "NOK"},
                     {"type": "number", "lo": 9, "hi": 1}, {"type": "number", "lo": -123, "hi": 5},
                     {"type": "duration", "lo": 9, "hi": 2, "unit": "hours"},
                     {"type": "duration", "lo": -1, "hi": 2, "unit": "hours"}):
            with self.assertRaises(B.DataError, msg=repr(spec)) as cm:
                B.draw(spec, "k", doc, "w")
            self.assertEqual(cm.exception.where, "w.lo", repr(spec))
        self.assertEqual(B.draw({"type": "amount", "lo": 0, "hi": 0, "currency": "NOK"}, "k", doc, "w").text, "0,00")
        bank = fixture_bank(full=False)
        bank["oneoffs"][0]["slots"]["paid"]["lo"] = -100
        with self.assertRaises(B.CheckFailed) as cm:
            B.build_set(bank, plan=SMALL_PLAN)
        self.assertEqual(str(cm.exception),
                         "bench_files_text.json can't be read as the set's data (oneoffs[0].slots.paid.lo)")

    def test_paths_one_letter_case_apart_and_dot_folders(self):
        for first, second in (("n-no/note-01.md", "N-NO/NOTE-01.md"),       # one file, on a Mac's disk
                              ("n-no/note-01.md", "N-NO/note-02.md")):      # one folder, named two ways
            bank = fixture_bank(full=False)
            bank["files"][0]["path"], bank["files"][1]["path"] = first, second
            with self.assertRaises(B.CheckFailed) as cm:
                B.build_set(bank, plan=SMALL_PLAN)
            self.assertRegex(str(cm.exception), r"^bench_files_text\.json can't be read as the set's data "
                                                r"\(files\[[01]\]\.path\)$")
        for path in ("n-no/./note-01.md", "./n-no/note-01.md"):
            bank = fixture_bank(full=False)
            bank["files"][0]["path"] = path
            with self.assertRaises(B.CheckFailed) as cm:
                B.build_set(bank, plan=SMALL_PLAN)
            self.assertEqual(str(cm.exception), "bench_files_text.json can't be read as the set's data "
                                                "(files[0].path)")


@unittest.skipUnless((ROOT / "scripts" / "bench_files_text.json").is_file(), "the set's text file isn't written yet")
class TestThePublishedSet(SetChecks, Script):
    def the_set(self):
        if "published" not in _SETS:
            _SETS["published"] = B.load_set()
        return _SETS["published"]

    def test_the_pins(self):
        """The script pins this set: both data files are the pinned ones, generate writes the pinned documents, and
        a stand-in is refused as another set."""
        for pin in (B.TEXT_SHA256, B.QUESTIONS_SHA256, B.CORPUS_SHA256):
            self.assertTrue(isinstance(pin, str) and re.fullmatch("[0-9a-f]{64}", pin), pin)
        self.assertEqual(B.data_hashes(self.the_set()), ("match", None))
        out = self.tmpdir() / "set"
        line = B.generate(out)
        self.assertEqual((line["corpus_sha256"], line["matches"]), (B.CORPUS_SHA256, True))
        self.assertEqual(hashlib.sha256((out / "MANIFEST.json").read_bytes()).hexdigest(), B.CORPUS_SHA256)
        with self.assertRaises(B.CheckFailed) as cm:
            B.generate(self.tmpdir() / "o", write_data(self.tmpdir()), SMALL_PLAN)
        self.assertEqual(str(cm.exception), "bench_files_text.json isn't the published one (its SHA-256 differs), so "
                                            "the set isn't the published set")


def set_pins_aside(case):
    """For one test, the published set's pins as before they were set, so generate takes a stand-in."""
    for name in ("TEXT_SHA256", "QUESTIONS_SHA256", "CORPUS_SHA256"):
        patcher = mock.patch.object(B, name, None)
        patcher.start()
        case.addCleanup(patcher.stop)


class TestGenerate(Script):
    def setUp(self):
        super().setUp()
        set_pins_aside(self)

    def test_twice_the_same_bytes(self):
        data = write_data(self.tmpdir())
        a, b = self.tmpdir() / "a", self.tmpdir() / "b"
        la, lb = B.generate(a, data, SMALL_PLAN), B.generate(b, data, SMALL_PLAN)
        self.assertEqual(la, lb)
        for name in ("MANIFEST.json", "key.json", "cards.json"):
            self.assertEqual((a / name).read_bytes(), (b / name).read_bytes(), name)
        man = (a / "MANIFEST.json").read_bytes()
        self.assertEqual(la["corpus_sha256"], hashlib.sha256(man).hexdigest())
        self.assertFalse(la["matches"])                     # the pins are set aside here
        doc = json.loads(man)
        self.assertEqual(doc["set"], "hayfind-files-1")
        self.assertEqual([d["path"] for d in doc["documents"]], sorted(d["path"] for d in doc["documents"]))
        for d in doc["documents"]:
            blob = (a / "corpus" / d["path"]).read_bytes()
            self.assertEqual((len(blob), hashlib.sha256(blob).hexdigest()), (d["size"], d["sha256"]))
        self.assertEqual(la["documents"], len(doc["documents"]))
        with mock.patch.object(B, "CORPUS_SHA256", la["corpus_sha256"]):
            self.assertTrue(B.generate(self.tmpdir() / "c", data, SMALL_PLAN)["matches"])
        with mock.patch.object(B, "CORPUS_SHA256", "0" * 64):
            with self.assertRaises(B.CheckFailed) as cm:
                B.generate(self.tmpdir() / "d", data, SMALL_PLAN)
        self.assertEqual(str(cm.exception), "the set came out with other bytes than the published ones (its "
                                            "manifest's SHA-256 differs)")

    def test_file_times_and_modes(self):
        out = self.tmpdir() / "out"
        B.generate(out, write_data(self.tmpdir()), SMALL_PLAN)
        dates = {}
        for e in fixture_bank(full=False)["oneoffs"] + fixture_bank(full=False)["files"]:
            dates[e["path"]] = e["date"]
        seen = 0
        for p in sorted((out / "corpus").rglob("*")):
            mode = stat.S_IMODE(os.lstat(str(p)).st_mode)
            self.assertEqual(mode, 0o700 if p.is_dir() else 0o600, p.name)
            if p.is_file():
                when = dt.datetime.fromtimestamp(p.stat().st_mtime, dt.timezone.utc)
                self.assertEqual((when.hour, when.minute, when.second), (12, 0, 0), p.name)
                rel = p.relative_to(out / "corpus").as_posix()
                if rel in dates:
                    self.assertEqual(when.date().isoformat(), dates[rel], rel)
                    seen += 1
                if rel.startswith("other/"):
                    self.assertEqual(when.date(), dt.date(2025, 6, 15))
        self.assertEqual(seen, 18)                         # the stand-in's six one-offs and twelve files
        for name in ("key.json", "cards.json", "MANIFEST.json"):
            self.assertEqual(stat.S_IMODE(os.lstat(str(out / name)).st_mode), 0o600)

    def test_refuses_a_folder_that_isnt_empty(self):
        out = self.tmpdir()
        (out / "x").write_text("x", encoding="utf-8")
        with self.assertRaises(B.Refused) as cm:
            B.generate(out, write_data(self.tmpdir()), SMALL_PLAN)
        self.assertEqual(str(cm.exception), "%s isn't empty: generate writes only into a new or empty folder" % out)
        self.assertEqual(os.listdir(str(out)), ["x"])

    def test_two_at_once_into_one_folder(self):
        """Another generate writing into the same new folder meanwhile: refused, and its files left as they are."""
        data = write_data(self.tmpdir())
        real = B.write_set
        planted = []

        def other_writes(name):
            def write_set(s, corpus, *args, **kw):
                p = Path(corpus) / sorted(d.path for d in s.docs)[0]
                if name == "key.json":
                    p = Path(corpus).parent / "key.json"
                else:                                            # the other got to the first document first
                    p.parent.mkdir(parents=True)
                    p.write_text("other", encoding="utf-8")
                planted.append(p)
                real(s, corpus, *args, **kw)
                if name == "key.json":                           # the other wrote its key while this one wrote
                    p.write_text("other", encoding="utf-8")
            return write_set
        for name in ("corpus", "key.json"):
            out = self.tmpdir() / "set"
            with mock.patch.object(B, "write_set", other_writes(name)):
                with self.assertRaises(B.Refused, msg=name) as cm:
                    B.generate(out, data, SMALL_PLAN)
            self.assertEqual(str(cm.exception), "%s isn't empty: generate writes only into a new or empty folder"
                             % out)
            self.assertEqual(planted[-1].read_text(encoding="utf-8"), "other", name)

    def test_the_command_line_on_the_whole_stand_in(self):
        data = write_data(self.tmpdir(), fixture_bank())
        out = self.tmpdir() / "set"
        buf = io.StringIO()
        with mock.patch.object(B, "script_dir", lambda: data), contextlib.redirect_stdout(buf):
            self.assertEqual(B.main(["generate", "--out", str(out)]), 0)
        line = json.loads(buf.getvalue().strip().splitlines()[-1])
        sha = hashlib.sha256((out / "MANIFEST.json").read_bytes()).hexdigest()
        self.assertEqual(line, {"corpus_sha256": sha, "documents": 392, "files": 230, "matches": False, "pdfs": 162,
                                "questions": 300})
        self.assertEqual(buf.getvalue().strip(), json.dumps(line, sort_keys=True))
        err = io.StringIO()
        with mock.patch.object(B, "script_dir", lambda: data), contextlib.redirect_stderr(err):
            self.assertEqual(B.main(["generate", "--out", str(out)]), 3)
        self.assertEqual(err.getvalue(), "bench: refused: %s isn't empty: generate writes only into a new or empty "
                                         "folder\n" % out)

    def test_pinned_data_files(self):
        data = write_data(self.tmpdir())
        sha = hashlib.sha256((data / "bench_files_text.json").read_bytes()).hexdigest()
        with mock.patch.object(B, "TEXT_SHA256", "0" * 64):
            with self.assertRaises(B.CheckFailed) as cm:
                B.generate(self.tmpdir() / "o", data, SMALL_PLAN)
        self.assertEqual(str(cm.exception), "bench_files_text.json isn't the published one (its SHA-256 differs), so "
                                            "the set isn't the published set")
        with mock.patch.object(B, "TEXT_SHA256", sha), mock.patch.object(B, "QUESTIONS_SHA256", "0" * 64):
            with self.assertRaises(B.CheckFailed) as cm:
                B.generate(self.tmpdir() / "o", data, SMALL_PLAN)
        self.assertEqual(str(cm.exception), "bench_files_questions.json isn't the published one (its SHA-256 "
                                            "differs), so the set isn't the published set")
        self.assertEqual(B.data_hashes(B.load_set(data, SMALL_PLAN))[0], "unset")

    def test_questions_go_into_the_key(self):
        ids = B.load_set(write_data(self.tmpdir()), SMALL_PLAN).ids
        qs = [{"id": i, "question": "What was the figure in case %s?" % i} for i in ids]
        data = write_data(self.tmpdir(), questions=qs)
        out = self.tmpdir() / "o"
        B.generate(out, data, SMALL_PLAN)
        key = json.loads((out / "key.json").read_text(encoding="utf-8"))["questions"]
        self.assertEqual({i: k["question"] for i, k in key.items()}, {q["id"]: q["question"] for q in qs})
        self.assertTrue(all(isinstance(k["copy_run"], int) for k in key.values()))
        data = write_data(self.tmpdir(), questions=qs + [{"id": "q999", "question": "And this?"}])
        with self.assertRaises(B.CheckFailed) as cm:
            B.generate(self.tmpdir() / "o", data, SMALL_PLAN)
        self.assertEqual(str(cm.exception), "bench_files_questions.json can't be read as the set's data (q999)")

    def test_copy_run(self):
        doc = "The trip takes 4 hours from the car park to the cabin."
        self.assertEqual(B.copy_run("How long does the trip take from the car park?", doc), 4)   # from the car park
        self.assertEqual(B.copy_run("Nothing here matches", doc), 0)
        self.assertEqual(B.copy_run("THE TRIP TAKES", doc), 3)
        self.assertEqual(B.copy_run('Order "OR-07-1234" is set?', "Order: OR-07-1234 is set", "OR-07-1234"), 4)
        self.assertEqual(B.copy_run('Order "OR-07-1234" is set?', "Order: OR-07-1234 is set"), 6)
        self.assertEqual(B.copy_run('Where is "OR-07-1234" set?', "Order: OR-07-1234 is set", "OR-07-1234"), 1)


def run_result(label, **kw):
    """A finished run's result as run writes it, invented, with real models on the published set."""
    groups = {"kind": ["lookalike", "deep", "other", "literal"], "pair": ["no>no", "en>en", "no>en", "en>no"],
              "format": ["pdf", "pdf", "file", "file"]}
    ranks = {"fast": [1, 2, 0, 5], "exact": [3, 1, 1, 0], "fused": [1, 1, 2, 7], "full": None}
    quality = {ph: B.quality_of(ranks[ph], groups) for ph in ("fast", "exact", "fused")}
    r = {"contract": "hayfind-bench-files", "version": 1, "run": label, "fake_models": False,
         "started_utc": "2026-12-10T08:00:00Z", "ended_utc": "2026-12-10T09:00:00Z", "wall_s": 3600.0,
         "machine": {"model": "Mac16,7", "chip": "Apple M4 Pro", "memory_gb": 48, "macos": "27.1",
                     "macos_build": "27B1", "arch": "arm64"},
         "hayfind": {"wheel_sha256": "a" * 64, "version": "0.1.5"},
         "tools": {"pdftotext": "26.01.0", "pdfinfo": "26.01.0", "scanner": "betterleaks 2.0.3"},
         "dataset": {"set": "hayfind-files-1", "corpus_sha256": "c" * 64, "text_sha256": "d" * 64,
                     "questions_sha256": "e" * 64, "ids_sha256": "f" * 64, "hashes_match": "match", "documents": 392,
                     "pdfs": 162, "files": 230, "questions": 4},
         "profile": {"tier": "small", "embedder": "f2llm-v2-0.6b", "reranker": None, "gpu_lock": "the test home's own"},
         "install": {"measured": None, "sizes_kib": None}, "index": {}, "groups": groups,
         "search": {"fast": {"mode": "fast", "queries": 4, "per_query": [{"id": "q001", "client_ms": 10.0,
                                                                         "server_ms": 8.0}]}},
         "ranks": ranks, "quality": quality, "notes": [], "script_sha256": "b" * 64}
    r.update(kw)
    return r


class TestMeasures(Script):
    def test_ranks_on_canned_lists(self):
        self.assertEqual(B.rank_of(["a", "b", "c"], "b"), 2)
        self.assertEqual(B.rank_of(["a", "b"], "z"), 0)
        m = B.measures([1, 2, 0, 11, 5])
        self.assertEqual(m, {"mrr": round((1 + 0.5 + 1 / 11.0 + 0.2) / 5, 4), "mrr@10": round(1.7 / 5, 4),
                             "recall@1": 0.2, "recall@5": 0.6, "recall@10": 0.6})
        self.assertEqual(B.measures([]), {k: None for k in ("mrr", "mrr@10", "recall@1", "recall@5", "recall@10")})
        q = B.quality_of([1, 0, 3, 2], {"kind": ["deep", "deep", "other", "literal"],
                                        "pair": ["no>no", "en>no", "no>no", "en>en"],
                                        "format": ["pdf", "pdf", "file", "file"]})
        self.assertEqual(q["kind"]["deep"]["mrr"], 0.5)
        self.assertIsNone(q["kind"]["lookalike"]["mrr"])
        self.assertEqual(q["format"]["file"]["recall@1"], 0.0)
        self.assertEqual(q["pair"]["no>no"]["mrr"], round((1 + 1 / 3.0) / 2, 4))

    def test_fuse(self):
        self.assertEqual(B.fuse(["a", "b", "c"], ["c", "d"]), ["c", "a", "b", "d"])
        self.assertEqual(B.fuse(["x", "y"], ["y", "x"]), ["x", "y"])           # a tie: the better fast rank first
        self.assertEqual(B.fuse([], ["b", "a"]), ["b", "a"])
        self.assertEqual(B.fuse([], []), [])
        many = ["d%02d" % i for i in range(50)]
        self.assertEqual(len(B.fuse(many, ["e%02d" % i for i in range(50)])), 100)


class TestCompare(Script):
    LISTS = {"A better": ([1.0] * 30, [0.5] * 30), "B better": ([0.25] * 20 + [1.0], [1.0] * 20 + [0.5]),
             "no measurable difference": ([1.0, 0.5, 0.2, 0.0] * 5, [0.5, 1.0, 0.2, 0.1] * 5),
             "all ties": ([0.5, 1.0, 0.0] * 4, [0.5, 1.0, 0.0] * 4), "an empty group": ([], [])}

    def test_the_same_as_hayfind_report(self):
        for name, (a, b) in self.LISTS.items():
            self.assertEqual(B.compare(a, b), report.compare(a, b), name)
        self.assertEqual(B.compare(*self.LISTS["A better"])["verdict"], "A better")
        self.assertEqual(B.compare(*self.LISTS["B better"])["verdict"], "B better")
        self.assertEqual(B.compare(*self.LISTS["all ties"])["verdict"], "no measurable difference")
        self.assertEqual(B.compare(*self.LISTS["an empty group"])["verdict"], "no data")

    def test_an_interval_from_many_distinct_differences(self):
        """Lists fine enough that the bootstrap means beside the interval's two ends differ from them, so an
        interval read one place off would show."""
        a = [1.0 / ((i * 7) % 11 + 1) for i in range(40)]
        b = [1.0 / ((i * 5) % 13 + 1) for i in range(40)]
        rnd = random.Random(64)
        d = [x - y for x, y in zip(a, b)]
        boots = sorted(statistics.fmean(rnd.choices(d, k=len(d))) for _ in range(5000))
        self.assertTrue(boots[123] < boots[124] < boots[125] and boots[4873] < boots[4874] < boots[4875])
        c = report.compare(a, b)
        self.assertEqual((c["lo"], c["hi"]), (boots[124], boots[4874]))
        self.assertEqual(B.compare(a, b), c)
        self.assertEqual(B.compare(b, a), report.compare(b, a))

    def test_two_runs(self):
        a = run_result("run-a")
        b = run_result("run-b", profile={"tier": "small", "embedder": "voyage-4-nano", "reranker": None,
                                         "gpu_lock": "the test home's own"},
                       ranks={"fast": [2, 2, 1, 0], "exact": [1, 1, 1, 1], "fused": [1, 1, 1, 1], "full": None})
        lines = B.compare_runs([a, b]).split("\n")
        self.assertEqual(lines[0], "Paired by question, fast mode: run-a (f2llm-v2-0.6b) against run-b "
                                   "(voyage-4-nano), 4 questions. Difference is run-a's MRR minus run-b's.")
        self.assertEqual(lines[1], "")
        self.assertEqual(lines[2], "| Questions | n | MRR, run-a | MRR, run-b | Difference | 95% interval | Better for "
                                   "run-a | Better for run-b | Sign test p | Verdict |")
        self.assertEqual(lines[3], "|---|---|---|---|---|---|---|---|---|---|")
        self.assertEqual([ln.split(" | ")[0][2:] for ln in lines[4:]],
                         ["All", "PDF answers", "File answers", "Look-alikes", "Deep in a long PDF", "Other words",
                          "Exact string", "Norwegian, Norwegian", "English, English", "Norwegian, English",
                          "English, Norwegian"])
        c = report.compare([1.0, 0.5, 0.0, 0.2], [0.5, 0.5, 1.0, 0.0])
        self.assertEqual(lines[4], "| All | 4 | 0.425 | 0.500 | %+.3f | [%+.3f, %+.3f] | 2 | 1 | %.3f | no measurable "
                                   "difference |" % (c["d_mrr"], c["lo"], c["hi"], c["p"]))
        one = B.compare_runs([a, run_result("run-c", groups={"kind": ["deep"] * 4, "pair": ["no>no"] * 4,
                                                             "format": ["pdf"] * 4})])
        self.assertIn("| Look-alikes | 1 |", one)                      # the groups are the first run's

    def test_refusals(self):
        a = run_result("run-a")
        for runs in ([a], [a, a, a]):
            with self.assertRaises(B.CheckFailed) as cm:
                B.compare_runs(runs)
            self.assertEqual(str(cm.exception), "give compare two runs: two result files, or set files that hold two "
                                                "runs between them")
        other = run_result("run-b")
        other["dataset"] = dict(other["dataset"], corpus_sha256="9" * 64)
        with self.assertRaises(B.CheckFailed) as cm:
            B.compare_runs([a, other])
        self.assertEqual(str(cm.exception), "run-a and run-b ran on other questions or another set, so they don't "
                                            "compare")
        exact_only = run_result("run-b", ranks={"fast": None, "exact": [1, 1, 1, 1], "fused": None, "full": None})
        with self.assertRaises(B.CheckFailed) as cm:
            B.compare_runs([a, exact_only])
        self.assertEqual(str(cm.exception), "run-b has no fast phase to compare")

    def test_the_command_line(self):
        d = self.tmpdir()
        (d / "a.json").write_text(json.dumps(run_result("run-a")), encoding="utf-8")
        (d / "set.json").write_text(json.dumps({"contract": "hayfind-bench-files-set", "version": 1,
                                                "runs": [run_result("run-b"), run_result("run-c")]}), encoding="utf-8")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(B.main(["compare", str(d / "set.json")]), 0)
        self.assertTrue(out.getvalue().startswith("Paired by question, fast mode: run-b (f2llm-v2-0.6b) against run-c"))
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertEqual(B.main(["compare", str(d / "a.json"), str(d / "set.json")]), 1)
        self.assertEqual(err.getvalue(), "bench: failed: give compare two runs: two result files, or set files that "
                                         "hold two runs between them\n")


class TestGrade(Script):
    def test_the_rule(self):
        forms = B.amount_forms(231840)
        for answer in ("It was 2,318.40 kr.", "2 318.40", "2318.40", "kr 2 318,40", "NOK 2" + chr(0xA0) + "318,40",
                       "2" + chr(0x202F) + "318,40"):
            self.assertTrue(B.holds(answer, forms), answer)
        self.assertFalse(B.holds("1750", ["750"]))
        self.assertFalse(B.holds("120 %", ["20 %"]))
        self.assertTrue(B.holds("about 20 % of it", ["20 %"]))
        self.assertFalse(B.holds("2318,401", forms))
        self.assertFalse(B.holds("x2318,40", forms))
        self.assertTrue(B.holds("(2318,40)", forms))
        decomposed = unicodedata.normalize("NFD", "Forfall " + AA + "PEN")
        self.assertTrue(B.holds(decomposed, ["forfall " + AA + "pen"]))
        self.assertTrue(B.holds("Strasse 4", ["Stra" + chr(0xDF) + "e 4"]))
        self.assertTrue(B.holds("the code is OR-07-1234.", ["OR-07-1234"]))
        self.assertFalse(B.holds("the code is OR-07-12345", ["OR-07-1234"]))
        self.assertEqual(B.normalise("  2,318.40   KR "), "2318.40 kr")
        self.assertEqual(B.normalise("14.03.2025"), "14.03.2025")
        self.assertEqual(B.normalise("1 234 567,89"), "1234567,89")

    def setUp(self):
        super().setUp()
        set_pins_aside(self)
        self.out = self.tmpdir() / "set"
        B.generate(self.out, write_data(self.tmpdir()), SMALL_PLAN)
        self.key = json.loads((self.out / "key.json").read_text(encoding="utf-8"))["questions"]

    def answers(self, rows, raw=None):
        p = self.tmpdir() / "answers.jsonl"
        p.write_text(raw if raw is not None else "".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
        return p

    def test_facts_kept(self):
        ids = sorted(self.key)
        rows = [{"id": i, "answer": "It says %s." % self.key[i]["fact"]["accept"][-1]} for i in ids[:10]]
        rows.append({"id": ids[10], "answer": "I can't tell."})
        lines = B.grade(self.out, self.answers(rows)).split("\n")
        self.assertEqual(lines[:4], ["Facts kept, of the answers in answers.jsonl (an answer missing counts as not "
                                     "kept):", "", "| Questions | n | Kept | Share |", "|---|---|---|---|"])
        self.assertEqual(lines[4], "| All | 20 | 10 | 0.500 |")
        chat = [i for i in ids if self.key[i]["chat"]]
        kept_chat = sum(1 for i in chat if i in ids[:10])
        self.assertEqual(lines[5], "| Chat questions | %d | %d | %.3f |" % (len(chat), kept_chat,
                                                                          kept_chat / float(len(chat))))
        labels = [ln.split(" | ")[0][2:] for ln in lines[6:]]
        self.assertEqual(labels, ["PDF answers", "File answers", "Look-alikes", "Deep in a long PDF", "Other words",
                                  "Exact string", "Norwegian, Norwegian", "English, English", "Norwegian, English",
                                  "English, Norwegian"])

    def test_refusals(self):
        with self.assertRaises(B.CheckFailed) as cm:
            B.grade(self.out, self.answers([{"id": "q001", "answer": "x"}, {"id": "q777", "answer": "y"}]))
        self.assertEqual(str(cm.exception), "answers.jsonl answers 1 questions the set doesn't have, such as q777")
        for raw in ('{"id": "q001"}\n', "not json\n", '["q001", "x"]\n', '{"id": 1, "answer": "x"}\n'):
            with self.assertRaises(B.CheckFailed) as cm:
                B.grade(self.out, self.answers(None, raw='\n{"id": "q002", "answer": "x"}\n' + raw))
            self.assertEqual(str(cm.exception), 'line 3 of answers.jsonl isn\'t a JSON object with an "id" and an '
                                                '"answer"')
        empty = self.tmpdir()
        with self.assertRaises(B.CheckFailed) as cm:
            B.grade(empty, self.answers([]))
        self.assertEqual(str(cm.exception), "%s holds no key.json: give grade the folder generate wrote" % empty)
        self.assertEqual(sorted(os.listdir(str(self.out))), ["MANIFEST.json", "cards.json", "corpus", "key.json"])

    def test_answers_holding_line_and_paragraph_separators(self):
        """json.dumps(ensure_ascii=False) writes U+2028, U+2029 and U+0085 as they are; only a newline (or CR LF)
        ends a line."""
        ids = sorted(self.key)
        fact = [self.key[i]["fact"]["accept"][-1] for i in ids[:3]]
        rows = [{"id": ids[0], "answer": "First" + chr(0x2028) + "it says %s." % fact[0]},
                {"id": ids[1], "answer": "Next" + chr(0x85) + "it says %s." % fact[1]},
                {"id": ids[2], "answer": "Then" + chr(0x2029) + "it says %s." % fact[2]}]
        raw = "".join(json.dumps(r, ensure_ascii=False) + end for r, end in zip(rows, ("\n", "\r\n", "\n")))
        lines = B.grade(self.out, self.answers(None, raw=raw)).split("\n")
        self.assertEqual(lines[4], "| All | 20 | 3 | 0.150 |")

    def test_answers_after_a_byte_order_mark(self):
        ids = sorted(self.key)
        p = self.tmpdir() / "answers.jsonl"
        row = {"id": ids[0], "answer": "It says %s." % self.key[ids[0]]["fact"]["accept"][-1]}
        p.write_bytes(b"\xef\xbb\xbf" + (json.dumps(row) + "\n").encode("utf-8"))
        self.assertEqual(B.grade(self.out, p).split("\n")[4], "| All | 20 | 1 | 0.050 |")


class TestTheRuleOnNumbers(Script):
    """grade's rule on numbers: the separators come out only inside a number written in groups of three digits, two
    numbers side by side stay two, and a form inside another number isn't kept."""

    def test_normalise_joins_only_a_number_written_in_groups(self):
        for text, want in (("2,318.40", "2318.40"), ("2 318.40", "2318.40"), ("2" + chr(0xA0) + "318,40", "2318,40"),
                           ("1 234 567", "1234567"), ("1,234,567", "1234567"),
                           ("In March 2025 750 kWh", "in march 2025 750 kwh"), ("Q3 750 kWh", "q3 750 kwh"),
                           ("Model M4 318,40 kr", "model m4 318,40 kr")):
            self.assertEqual(B.normalise(text), want, text)

    def test_a_number_beside_another_number_is_kept(self):
        d = dt.date
        for text, forms in (("In March 2025 750 kWh were used", B.number_forms(750)),
                            ("In March 2025, 750 kWh", B.number_forms(750)), ("Q3 750 kWh", B.number_forms(750)),
                            ("Model M4 318,40 kr", B.amount_forms(31840)),
                            ("Totalt 2 318,40 kr", B.amount_forms(231840)), ("2,318.40", B.amount_forms(231840)),
                            ("1 234 567 kroner", B.number_forms(1234567)), ("It weighs 42 kg.", B.number_forms(42)),
                            ("It was 42.", B.number_forms(42)), ("42, then 7", B.number_forms(42)),
                            ("(42)", B.number_forms(42)), ("14.03.2025", B.date_forms(d(2025, 3, 14))),
                            ("2025-03-14", B.date_forms(d(2025, 3, 14)))):
            self.assertTrue(B.holds(text, forms), text)

    def test_a_form_inside_another_number_is_not_kept(self):
        for text, forms in (("Totalt 1 436,42 kr", B.number_forms(42)), ("42,50 kr", B.number_forms(42)),
                            ("42.50", B.number_forms(42)), ("kl. 14.42", B.number_forms(42)),
                            ("1 318,40", B.amount_forms(31840)), ("2025750", B.number_forms(750)),
                            ("14.03.2025", B.month_forms(2025, 3))):
            self.assertFalse(B.holds(text, forms), text)


class TestCombine(Script):
    """combine: the one published file of several runs (refusals as test_s_bench_scifact's), and table reading it."""

    def setUp(self):
        super().setUp()
        self.tmp = self.tmpdir()
        self.home = str(self.tmp / "acct")
        os.makedirs(self.home)

    def put(self, folder, result):
        d = self.tmp / folder
        d.mkdir()
        (d / "result.json").write_text(json.dumps(result, indent=1, sort_keys=True), encoding="utf-8")
        return str(d / "result.json")

    def combine(self, paths, names=(), refuse=()):
        return B.combine(paths, self.tmp / "set.json", refuse=refuse, home=self.home, names=list(names))

    def refused(self, result, names=(), refuse=(), says=None):
        with self.assertRaises(B.CheckFailed) as cm:
            self.combine([self.put("out-%d" % len(os.listdir(str(self.tmp))), result)], names, refuse)
        self.assertFalse((self.tmp / "set.json").exists())
        if says:
            self.assertIn(says, str(cm.exception))
        return str(cm.exception)

    def test_one_set_in_label_order_with_sorted_keys(self):
        paths = [self.put("o1", run_result("pro-small")), self.put("o2", run_result("pro-large"))]
        self.assertEqual(self.combine(paths), ["pro-large", "pro-small"])
        text = (self.tmp / "set.json").read_text(encoding="utf-8")
        doc = json.loads(text)
        self.assertEqual((doc["contract"], doc["version"]), ("hayfind-bench-files-set", 1))
        self.assertEqual(doc["runs"][0], run_result("pro-large", started_utc="2026-12-10", ended_utc="2026-12-10"))
        self.assertEqual(text, json.dumps(doc, ensure_ascii=False, indent=1, sort_keys=True) + "\n")
        self.assertIsNone(B.TIME_OF_DAY.search(text))

    def test_refusals(self):
        self.refused(run_result("x", fake_models=True), says="is a run with fake models (or doesn't say)")
        self.refused(run_result("x", contract="hayfind-bench-other"), says="contract")
        self.refused(run_result("x", version=2), says="is version 2 of the result, not 1")
        self.refused(run_result("x", failed="CheckFailed: embed exited 1"), says="is a run that failed")
        self.refused(run_result(""), says="has no run label")
        msg = self.refused(run_result("x", dataset=dict(run_result("x")["dataset"], hashes_match="unset")))
        self.assertTrue(msg.endswith("/result.json ran on another set than the published one"), msg)
        self.refused(run_result("x", notes=["ran 2026-01-02 09:15"]), says="names a time of day")
        self.refused(run_result("x", notes=["in %s/bench" % self.home]), says="names a path")
        self.refused(run_result("x", notes=["by standinacct"]), names=["standinacct"], says="names a name")
        self.refused(run_result("x", notes=["on other-mac-9"]), refuse=["Other-Mac-9"], says="names a name")
        r = run_result("x")
        r["search"]["fast"]["per_query"][0]["question"] = "a question"
        self.assertIn('under the key "question"', self.refused(r, says="query's text"))
        paths = [self.put("a", run_result("same")), self.put("b", run_result("same"))]
        with self.assertRaises(B.CheckFailed) as cm:
            self.combine(paths)
        self.assertIn("both labelled same", str(cm.exception))
        paths = [self.put("m1", run_result("one")),
                 self.put("m2", run_result("two", machine=dict(run_result("x")["machine"], chip="Apple M2")))]
        with self.assertRaises(B.CheckFailed) as cm:
            self.combine(paths)
        self.assertEqual(str(cm.exception), "the runs come from more than one Mac: give combine the runs of one Mac")
        self.assertFalse((self.tmp / "set.json").exists())
        (self.tmp / "set.json").write_text("{}", encoding="utf-8")
        with self.assertRaises(B.Refused):
            self.combine([self.put("ok", run_result("ok"))])

    def test_refuses_a_planted_path(self):
        planted = os.path.join(self.home, "bench", "out-t1")
        msg = self.refused(run_result("x", notes=["the logs are in %s" % planted]), says="names a path")
        self.assertNotIn(planted, msg)
        users = "/" + "Users/"                         # written apart, so this file holds no such path itself
        self.refused(run_result("x", install={"measured": None, "reported": {"from": users + "example/th"},
                                              "sizes_kib": None}), says="names a path")
        self.refused(run_result("x", notes=[os.path.realpath(self.home) + "/x"]), says="names a path")
        # another account's home folder with no slash after it, and in another letter case
        self.refused(run_result("x", notes=["home %sotheracct" % users]), says="names a path")
        self.refused(run_result("x", install={"measured": None, "reported": {"from": users.upper() + "otheracct"},
                                              "sizes_kib": None}), says="names a path")
        # the Shared folder there, and the folder itself, are no one's home
        shared = run_result("x", notes=["in %sShared" % users, "in %sShared, then." % users, users[:-1]])
        self.assertEqual(self.combine([self.put("shared", shared)]), ["x"])

    def test_refuses_a_path_an_address_or_a_time_in_a_typed_label(self):
        def typed(text):
            return (run_result(text), dict(run_result("x"), conditions={"sensors": {"source": text}}))
        users = "/" + "Users"                          # written apart, so this file holds no such path itself
        for text, kind in (("/Volumes/Jane Backup/bench", "a path"), ("on /Volumes/Jane", "a path"),
                           ("(/opt/x)", "a path"), ("two lines\n/opt/x", "a path"), ("file:///opt/x", "a path"),
                           ("//nas/share", "a path"), ("~/Private/taxes", "a path"), ("~jane/taxes", "a path"),
                           (users + "/Shared/bench", "a path"), ("jane@example.org", "an email address"),
                           ("run 14:05", "a time of day"), ("9:05 am", "a time of day")):
            for where, result in zip(("--label", "--sensors-label"), typed(text)):
                with self.subTest(text=text, where=where):
                    msg = self.refused(result, says="names " + kind)
                    self.assertNotIn(text, msg)
        self.refused(dict(run_result("x"), extra={"~/Private/taxes": 1}), says="names a path")       # a key
        # a slash that is no path, a ratio, a model's tag and a duration in a note stay; so do the words
        # bench_conditions.py writes itself
        for n, text in enumerate(("M1/16 GB", "BeIR/scifact", "count / 4.5", "ratio 3:2", "f2llm-v2-0.6b@8786315a",
                                  "~16 GB", "https://example.com/x")):
            for m, result in enumerate(typed(text)):
                with self.subTest(text=text, typed=m):
                    self.combine([self.put("ok-%d-%d" % (n, m), result)])
                    (self.tmp / "set.json").unlink()
        words = dict(run_result("x"), notes=["the hub's bar read 12/12 in 00:18"], conditions={
            "not_clean": ["background jobs weren't checked (/bin/ps can't run, as in a sandbox)"]})
        self.assertEqual(self.combine([self.put("words", words)]), ["x"])

    def test_the_published_runs_pass(self):
        paths = sorted((ROOT / "docs" / "benchmarks" / "files").glob("*.json"))
        self.assertTrue(paths)
        for p in paths:
            with self.subTest(file=p.name):
                result = json.loads(p.read_text(encoding="utf-8"))["result"]
                self.assertEqual(B.set_private_strings(result, self.home, []), [])

    def test_names_of_an_account_and_a_mac(self):
        apos = chr(0x2019)                                     # the apostrophe macOS puts in a computer name
        names = B.names_of("standinacct", " Maxi Max Example-Person ",
                           ["bench-host-77.local", "Stand-In%ss Mac Mini\n" % apos, "Bench-Host-77", "", None])
        for n in ("standinacct", "Maxi Max Example-Person", "Maxi", "Example", "Person", "bench-host-77.local",
                  "bench-host-77", "Stand-In%ss Mac Mini" % apos, "Bench-Host-77"):
            self.assertIn(n, names)
        for n in ("Max", "Mac", "Mini", "Stand", ""):        # too short alone, or a word of a computer name
            self.assertNotIn(n, names)
        self.assertEqual(len(names), len(set(names)))
        # a word of the full name alone is refused; a chip that holds a short word of it is not
        self.refused(run_result("maxi-pro-t1"), names, says="names a name")
        self.refused(run_result("x", notes=["by PERSON"]), names, says="names a name")
        self.refused(run_result("x", notes=["on stand-in%ss mac mini" % apos]), names, says="names a name")
        self.assertEqual(self.combine([self.put("max", run_result("x", chip="Apple M4 Max"))], names), ["x"])

    def test_refuses_a_planted_host_or_account(self):
        names = ["Bench-Host-77", "bench-host-77.local", "standinacct", "Stand In Person"]
        msg = self.refused(run_result("x", machine={"model": "Mac15,3", "chip": "Apple M1", "host": "bench-host-77"}),
                           names, says="names a name")
        self.assertNotIn("bench-host-77", msg.lower())
        self.refused(run_result("x", notes=["run by STANDINACCT"]), names, says="names a name")
        self.refused(run_result("x", notes=["by stand in person"]), names, says="names a name")
        # private strings are looked for first: no later message (here, two runs with one label) repeats one
        with self.assertRaises(B.CheckFailed) as cm:
            self.combine([self.put("dup-a", run_result("by-standinacct")),
                          self.put("dup-b", run_result("by-standinacct"))], names)
        self.assertIn("names a name", str(cm.exception))
        self.assertNotIn("standinacct", str(cm.exception).lower())
        self.refused(run_result("x", contract="by-standinacct"), names, says="names a name")
        # whole words only: a longer word holding a name is no hit, and short names are never looked for
        self.assertEqual(self.combine([self.put("ok", run_result("x", notes=["standinaccts", "an M1 run"]))],
                                      names + ["M1", "an"]), ["x"])

    def test_refuses_the_accounts_own_names_and_this_macs_host(self):
        own = B.own_names()
        pw = pwd.getpwuid(os.getuid())
        full = (pw.pw_gecos or "").split(",")[0].strip()
        host = socket.gethostname()
        macs = [host, host.split(".")[0]]
        for key in ("ComputerName", "LocalHostName"):          # the names under Sharing, when this Mac gives them
            try:
                got = subprocess.run(["/usr/sbin/scutil", "--get", key], capture_output=True, text=True, timeout=5,
                                     stdin=subprocess.DEVNULL)
            except (OSError, subprocess.SubprocessError):
                continue
            n = got.stdout.strip() if got.returncode == 0 else ""
            macs += [n, n.split(".")[0]]
        words = [w for w in re.findall(r"[^\W\d_]+", full) if len(w) >= B.NAME_PART_MIN]
        planted = [n for n in dict.fromkeys([pw.pw_name, full] + words + macs)
                   if len(n) >= B.NAME_MIN and n != "localhost"]
        if not planted:
            self.skipTest("no name of 3 characters or more to plant")
        for i, n in enumerate(planted):
            self.assertTrue(n in own, "planted name %d isn't one of own_names()" % i)   # never print a name
            shout = n.upper() if len(n.upper()) == len(n) else n
            with self.assertRaises(B.CheckFailed, msg="planted name %d" % i) as cm:
                B.combine([self.put("own-%d" % i, run_result("x", notes=["by " + shout]))], self.tmp / "set.json")
            self.assertFalse(n.lower() in str(cm.exception).lower(), "planted name %d is in the message" % i)
            self.assertFalse((self.tmp / "set.json").exists())
        with self.assertRaises(B.CheckFailed):                 # the account's real home folder, by default
            B.combine([self.put("own-home", run_result("x", notes=[B.account_home() + "/x"]))], self.tmp / "set.json")

    def test_table_refuses_a_set_of_another_version(self):
        for v in (2, 0, True, "1", None):                    # True == 1 in Python, and is still no version
            (self.tmp / "s2.json").write_text(json.dumps({"contract": "hayfind-bench-files-set", "version": v,
                                                          "runs": []}), encoding="utf-8")
            with self.assertRaises(B.CheckFailed, msg=repr(v)) as cm:
                B.load_results([str(self.tmp / "s2.json")])
            self.assertEqual(str(cm.exception), "s2.json is a set of another version (%s), or holds no runs"
                             % json.dumps(v))
        (self.tmp / "s2.json").write_text(json.dumps({"contract": "hayfind-bench-files-set", "version": 1,
                                                      "runs": {}}), encoding="utf-8")
        with self.assertRaises(B.CheckFailed):
            B.load_results([str(self.tmp / "s2.json")])

    def test_compare_and_table_refuse_what_isnt_a_run(self):
        (self.tmp / "bad.json").write_text("{not json", encoding="utf-8")
        (self.tmp / "list.json").write_text("[1, 2]", encoding="utf-8")
        (self.tmp / "other.json").write_text(json.dumps(run_result("x", contract="hayfind-bench-other")),
                                             encoding="utf-8")
        (self.tmp / "key.json").write_text(json.dumps({"questions": {}}), encoding="utf-8")
        cases = {"missing.json": "missing.json can't be read as JSON (FileNotFoundError)",
                 "bad.json": "bad.json can't be read as JSON (JSONDecodeError)",
                 "list.json": "list.json isn't a run's result (not a JSON object)",
                 "other.json": "other.json isn't a run's result: its contract is \"hayfind-bench-other\", not "
                               "hayfind-bench-files",
                 "key.json": "key.json isn't a run's result: its contract is null, not hayfind-bench-files"}
        for name, says in sorted(cases.items()):
            with self.assertRaises(B.CheckFailed, msg=name) as cm:
                B.load_results([str(self.tmp / name)])
            self.assertEqual(str(cm.exception), says)
            for cmd in ("compare", "table"):
                err = io.StringIO()
                with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
                    self.assertEqual(B.main([cmd, str(self.tmp / name), str(self.tmp / name)]), 1, (cmd, name))
                self.assertEqual(err.getvalue(), "bench: failed: %s\n" % says, (cmd, name))
        self.assertEqual(len(B.load_results([self.put("run", run_result("x"))])), 1)

    def test_the_command_line(self):
        paths = [self.put("o1", run_result("pro-t1")), self.put("o2", run_result("air-t1")),
                 self.put("o3", run_result("pro-full"))]
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = B.main(["combine", "--out", str(self.tmp / "set.json")] + paths)
        self.assertEqual(code, 0, err.getvalue())
        self.assertEqual(out.getvalue(), '{"runs": ["air-t1", "pro-full", "pro-t1"], "set": "set.json"}\n')
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(B.main(["combine", "--out", str(self.tmp / "set.json")] + paths), 3)   # there already
        fake = self.put("out-fake", run_result("fake-t1", fake_models=True))
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertEqual(B.main(["combine", "--out", str(self.tmp / "set2.json"), fake] + paths), 1)
        self.assertTrue(err.getvalue().startswith("bench: failed: "), err.getvalue())
        self.assertFalse((self.tmp / "set2.json").exists())
        for argv, says in ((["combine", "--refuse", "ab", "--out", str(self.tmp / "set3.json")] + paths,
                            "--refuse takes names of 3 characters or more"),
                           (["combine", "--out", str(self.tmp / "set3.json")], "RESULT.json")):
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                with self.assertRaises(SystemExit) as cm:
                    B.main(argv)
            self.assertEqual(cm.exception.code, 2)
            self.assertIn(says, err.getvalue())
        self.assertFalse((self.tmp / "set3.json").exists())

    def test_table(self):
        lines = B.table([run_result("pro-small", notes=["the set or its data files aren't the published ones "
                                                         "(--accept-other-data)"])]).split("\n")
        self.assertEqual(lines[0], "pro-small: Apple M4 Pro, 48 GB, Mac16,7, macOS 27.1; hayfind 0.1.5; "
                                   "pdftotext 26.01.0; f2llm-v2-0.6b")
        self.assertEqual(lines[1:4], ["", "| Mode | MRR | MRR@10 | Recall@1 | Recall@5 | Recall@10 |",
                                      "|---|---|---|---|---|---|"])
        self.assertEqual(lines[4], "| fast | 0.425 | 0.425 | 0.250 | 0.750 | 0.750 |")
        self.assertEqual([ln.split(" |")[0] for ln in lines[5:7]], ["| exact", "| fused"])
        self.assertEqual(lines[7:10], ["", "| Questions | n | fast | exact | fused |", "|---|---|---|---|---|"])
        self.assertEqual(lines[10], "| All | 4 | 0.425 | 0.583 | 0.661 |")
        self.assertEqual(lines[11], "| PDF answers | 2 | 0.750 | 0.667 | 1.000 |")
        self.assertEqual(len(lines), 10 + 11 + 2)
        self.assertEqual(lines[-1], "the set or its data files aren't the published ones (--accept-other-data)")
        full = run_result("pro-large", profile={"tier": "large", "embedder": "nemotron3-8b",
                                                "reranker": "nemotron35-rerank-8b", "gpu_lock": "shared"})
        full["ranks"]["full"] = [1, 1, 1, 1]
        full["quality"]["full"] = B.quality_of([1, 1, 1, 1], full["groups"])
        text = B.table([full])
        self.assertIn("| full | 1.000 | 1.000 | 1.000 | 1.000 | 1.000 |", text)
        self.assertIn("| Questions | n | fast | exact | fused | full |", text)
        self.assertIn("nemotron3-8b + nemotron35-rerank-8b", text)
        self.assertIn("pro\\_x", B.table([run_result("pro_x")]))


class TestATestHomeUsedBefore(Script):
    """run in a test home an earlier run of this script left (its marker there): a profile there is refused before
    anything is written; a corpus there is kept when it holds the set's bytes and fails the run when it doesn't; and
    a failure whose text names the test home is still recorded, by its kind alone."""

    @classmethod
    def setUpClass(cls):
        cls.root = Path(os.path.realpath(tempfile.mkdtemp(prefix="hf-bf-", dir="/tmp")))
        if B is None:
            return
        data = write_data(cls.root / "data", fixture_bank(full=False))
        ids = B.load_set(str(data), SMALL_PLAN).ids
        cls.data = write_data(data, fixture_bank(full=False),
                              [{"id": i, "question": "Which document holds case %s?" % i} for i in ids])
        cls.set = B.load_set(str(cls.data), SMALL_PLAN, need_questions=True)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(str(cls.root), ignore_errors=True)

    def args(self, th, out):
        return argparse.Namespace(test_home=str(th), tier="small", embedder=None, label="again", out=str(out),
                                  wheel=None, fake_models=True, hayfind_src=str(PKG.parent),
                                  venv_python=sys.executable, gpu_lock_dir=None, share_gpu_lock=False,
                                  python_from=None, uv_cache_from=None, hub_from=None, uv=None, sandbox=False,
                                  accept_other_data=True, data_dir=str(self.data), plan=SMALL_PLAN)

    def used_home(self, profile=False):
        """A test home as an earlier run left it once it had written the corpus (and with `profile`, the profile)."""
        d = self.tmpdir()
        th = d / "th"
        B.Runner(self.args(th, d / "out-1")).make_home()
        B.write_set(self.set, th / "corpus")
        if profile:
            B.write_profile(str(th), B.make_profile(str(th), "small", "stand-in", None))
        return th

    def corpus_is_the_sets(self, th):
        for d in self.set.docs:
            p = th / "corpus" / d.path
            self.assertEqual((p.read_bytes(), os.lstat(str(p)).st_mtime), (d.data, B.file_time(d.date)), d.path)

    def test_a_profile_there_is_refused_before_anything_is_written(self):
        th = self.used_home(profile=True)
        before = sorted(str(p) for p in th.rglob("*"))
        out = th.parent / "out-2"
        with self.assertRaises(B.Refused) as cm:
            B.Runner(self.args(th, out)).run()
        self.assertEqual(str(cm.exception), "%s has a profile already" % th)
        self.assertFalse(out.exists())
        self.assertEqual(sorted(str(p) for p in th.rglob("*")), before)

    def test_the_sets_corpus_there_is_kept(self):
        th = self.used_home()
        out = th.parent / "out-2"
        with mock.patch.object(B, "find_tool", return_value=None):
            with self.assertRaises(B.CheckFailed) as cm:
                B.Runner(self.args(th, out)).run()
        says = "pdftotext isn't there: hayfind reads PDFs with poppler's pdftotext (brew install poppler)"
        self.assertEqual(str(cm.exception), says)
        self.assertEqual(json.loads((out / "result-failed.json").read_text(encoding="utf-8"))["failed"],
                         "CheckFailed: " + says)
        self.corpus_is_the_sets(th)

    def test_other_bytes_there_fail_the_run_and_stay_as_they_are(self):
        outside = self.tmpdir() / "outside.txt"
        outside.write_text("not the set's", encoding="utf-8")
        first = sorted(d.path for d in self.set.docs)[0]
        for how in ("bytes", "link", "folder link", "corpus link"):
            th = self.used_home()
            p = th / "corpus" / first
            if how == "bytes":
                p.write_bytes(p.read_bytes() + b"\n")
            elif how == "link":
                p.unlink()
                os.symlink(str(outside), str(p))
            else:
                link = p.parent if how == "folder link" else th / "corpus"
                shutil.rmtree(str(link))
                os.symlink(str(outside.parent), str(link))
            out = th.parent / "out-2"
            with self.assertRaises(B.CheckFailed, msg=how) as cm:
                B.Runner(self.args(th, out)).run()
            self.assertEqual(str(cm.exception), B.OTHER_BYTES, how)
            self.assertEqual(json.loads((out / "result-failed.json").read_text(encoding="utf-8"))["failed"],
                             "CheckFailed: " + B.OTHER_BYTES, how)
            self.assertEqual(sorted(os.listdir(str(outside.parent))), ["outside.txt"], how)
            self.assertEqual(outside.read_text(encoding="utf-8"), "not the set's", how)

    def test_a_failure_naming_the_test_home_is_recorded_by_its_kind(self):
        d = self.tmpdir()
        th, out = d / "th", d / "out"

        def write_set(s, corpus, *args, **kw):
            raise FileExistsError(17, "File exists", os.path.join(str(corpus), "x.pdf"))
        with mock.patch.object(B, "write_set", write_set):
            with self.assertRaises(FileExistsError):
                B.Runner(self.args(th, out)).run()
        rec = json.loads((out / "result-failed.json").read_text(encoding="utf-8"))
        self.assertEqual(rec["failed"], "FileExistsError")
        self.assertNotIn(str(d), json.dumps(rec))


@unittest.skipUnless(have("pdftotext"), "needs poppler's pdftotext")
class TestPdftotextReadsEveryFact(Script):
    def test_every_pdf_fact_line(self):
        s = fixture_set()
        corpus = self.tmpdir() / "corpus"
        B.write_set(s, corpus)
        self.assertEqual(B.pdf_facts_read(s, have("pdftotext"), corpus), (0, 225))
        for d in s.docs:
            if d.format != "pdf" or not d.fact_at:
                continue
            out = subprocess.run([have("pdftotext"), "-enc", "UTF-8", str(corpus / d.path), "-"], capture_output=True,
                                 timeout=120, check=True).stdout.decode("utf-8")
            text = " ".join(unicodedata.normalize("NFC", out).split())
            for at in d.fact_at.values():
                self.assertIn(" ".join(at["line"].split()), text, d.path)


class TestCommandLine(Script):
    def test_run_keeps_its_options_and_defaults(self):
        ap = B.build_parser()
        sub = next(a for a in ap._actions if isinstance(a, argparse._SubParsersAction))
        self.assertEqual(sorted(sub.choices), ["combine", "compare", "generate", "grade", "run", "table"])
        run = sub.choices["run"]
        opts = sorted(o for a in run._actions for o in a.option_strings if o.startswith("--"))
        self.assertEqual(opts, ["--accept-other-data", "--embedder", "--fake-models", "--gate", "--gpu-lock-dir",
                                "--hayfind-src", "--help", "--hub-from", "--label", "--no-conditions",
                                "--no-sandbox", "--out", "--python-from", "--sensors", "--sensors-label",
                                "--share-gpu-lock", "--test-home", "--tier", "--uv", "--uv-cache-from",
                                "--venv-python", "--wheel"])
        a = run.parse_args(["--test-home", "/tmp/x", "--tier", "small", "--label", "l", "--out", "/tmp/o"])
        self.assertEqual((a.sandbox, a.accept_other_data, a.embedder, a.fake_models, a.share_gpu_lock),
                         (True, False, None, False, False))
        with contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit):
                run.parse_args(["--test-home", "/tmp/x", "--tier", "exact", "--label", "l", "--out", "/tmp/o"])
        err = io.StringIO()
        with contextlib.redirect_stderr(err), self.assertRaises(SystemExit) as cm:
            B.main(["run", "--test-home", "/tmp/x", "--tier", "small", "--label", "l", "--out", "/tmp/o"])
        self.assertEqual(cm.exception.code, 2)
        self.assertIn("give --wheel (a real install) or --fake-models (with --hayfind-src and --venv-python)",
                      err.getvalue())

    def test_no_command_prints_the_help(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(B.main([]), 2)
        self.assertIn("hayfind on a set of files and PDFs this script makes", out.getvalue())

    def test_the_tier_and_its_models(self):
        src = str(PKG.parent)
        self.assertEqual(B.tier_models("small", src=src)[:2], ("f2llm-v2-0.6b", None))
        self.assertEqual(B.tier_models("small", "voyage-4-nano", src=src)[:2], ("voyage-4-nano", None))
        emb, rr, repos = B.tier_models("large", src=src)
        self.assertEqual((emb, rr), ("nemotron3-8b", "nemotron35-rerank-8b"))
        self.assertEqual(sorted(repos), ["nemotron3-8b", "nemotron35-rerank-8b"])
        with self.assertRaises(B.CheckFailed) as cm:
            B.tier_models("medium", "voyage-4-nano", src=src)
        self.assertEqual(str(cm.exception), "tier medium runs f2llm-v2-4b, not voyage-4-nano")
        with self.assertRaises(B.CheckFailed) as cm:
            B.tier_models("small", src=self.tmpdir())
        self.assertIn("(its hayfind/tiers.json can't be read)", str(cm.exception))
        self.assertEqual(B.moved_from_of("f2llm-v2-0.6b", "no/such-repo", src=src), None)

    def test_the_module_says_what_it_is(self):
        self.assertTrue(B.__doc__.startswith("bench_files.py: how well hayfind finds the right file or PDF"))
        self.assertTrue(SCRIPT.read_bytes().isascii())
