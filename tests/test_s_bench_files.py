"""test_s_bench_files.py - scripts/bench_files.py, the Files and PDFs benchmark. So far: the schema of its text file
(tests/fixtures/bench-files-text-schema.json), which scripts/bench_files_text.json is written against. The fixture
loads and is ASCII in its canonical form; its groups give section 4's 392 documents (162 PDFs, 230 files) and its
needs section 5's 300 questions by kind and format; the letters it allows outside ASCII are the twelve Norwegian
and accented ones, each in Latin-1 and cp1252; no slot may be a name; its example, one entry of each kind, meets
every rule; and each rule refuses the example once that rule is broken in it.

    scripts/run-tests.sh test_s_bench_files

Standard library only. Nothing reaches the network; nothing is written.
"""
from __future__ import annotations

import copy
import json
import re
import unicodedata
import unittest
from pathlib import Path

from _harness import PKG             # noqa: E402,F401  (puts the package on sys.path; work tree or deploy)
from hayfind import redact           # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
SCHEMA_FILE = ROOT / "tests" / "fixtures" / "bench-files-text-schema.json"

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
