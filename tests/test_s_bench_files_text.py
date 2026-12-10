"""test_s_bench_files_text.py - scripts/bench_files_text.json, the made-up texts the Files and PDFs benchmark writes
its documents from, against the schema kept in tests/fixtures/bench-files-text-schema.json. The file is JSON in
its canonical form (sorted keys, indent 1, letters as written), UTF-8 and NFC, with nothing outside printable ASCII
but the twelve letters the schema allows; its contract and top keys are the schema's; every entry has its kind's
fields and only those, sits in a group of its kind with the group's language and format, exactly as many entries as the
group has documents, and a family or long PDF follows its row of the set's document table; no slot is a name or
named like a built-in placeholder, every slot is used, and every placeholder is known; no text holds a run of more
than 11 digits or a card-shaped one, a phone number or a URL with a user, an e-mail address is at example.com, .org
or .net only, no line prints two numbers side by side, and no technical file names a password, secret, token or API
key, however it is spelled; each fact sits in one plain line of 90 characters or fewer filled in, an amount with
its currency as the word beside it or a label before it, a number with its unit after it and a duration without,
with the kinds and type its entry and slot allow; each card (the entry's about, then the fact's want) is English
and shares no word of four letters or more with the fact's line; a number fact can be no other number its document
prints, a choice fact's options appear nowhere else in its document; and every bank is in one language, holds 40
sentences or more, none twice, with no digit and no placeholder. Each rule is shown to refuse the file once it is
broken in that rule's way.

    scripts/run-tests.sh test_s_bench_files_text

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
TEXT_FILE = ROOT / "scripts" / "bench_files_text.json"
SCHEMA_FILE = ROOT / "tests" / "fixtures" / "bench-files-text-schema.json"

ALLOWED = "".join(chr(c) for c in (0xE6, 0xF8, 0xE5, 0xC6, 0xD8, 0xC5, 0xE9, 0xC9, 0xFC, 0xDC, 0xF6, 0xD6))
PLACEHOLDER = re.compile(r"\{([A-Za-z_][A-Za-z0-9_]*)\}")
WORD = re.compile(r"\w+")
DIGITS = re.compile(r"[0-9]+")
INTEGER = re.compile(r"(?<![0-9])[0-9]+(?![0-9])")
PATH_CHARS = re.compile(r"^[A-Za-z0-9._ ()/{}-]+$")
DATE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")
ENTRY_ID = re.compile(r"^(?P<group>[A-Z]+-[A-Z]+)-[0-9]{2}$")
SLOT_NAME = re.compile(r"^[a-z][a-z0-9_]*$")
EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@([A-Za-z0-9-]+(?:[.][A-Za-z0-9-]+)+)")
EMAIL_DOMAINS = ("example.com", "example.org", "example.net")
URL_USER = re.compile(r"[A-Za-z][A-Za-z0-9+.-]*://[^/\s@?#]*@")
PHONE_SIGN = re.compile(r"(?<![0-9A-Za-z])\+[0-9]{1,3} ?[0-9]{2}")
PHONE_GROUPS = re.compile(r"(?<![0-9])[0-9]{2,4}(?: [0-9]{2,4})+(?![0-9])")
PHONE_WORD = re.compile(r"(?i)(?<![a-z])(?:telefon|tlf|mobil|phone|mobile|tel)(?![a-z])[^0-9{]{0,12}([0-9][0-9 ]*)")
PHONE_DIGITS = 8
SECRET_WORDS = ("password", "secret", "token", "api_key")
SECRET_SPELLINGS = ("password", "passwd", "secret", "token", "apikey")
TECHNICAL_GROUPS = ("T-EN", "T-NO")
CURRENCY_WORDS = ("kr", "NOK", "GBP", "EUR")
LONGEST_FACT_LINE = 90
LONGEST_DIGIT_RUN = 11
CARD_WORD = 4
FEWEST_BANK_LINES = 40
YEARS = (2000, 2099)
LAST_DAY = 31

# The set's document table, one row per family and long PDF.
ROWS = {
    "F-POWER": {"lang": "no", "sender": "Lysvik Kraft AS", "path": "regninger/strom/strom-{yyyy}-{mm}.pdf",
                "pages": [2, 2], "name_style": "dated", "title_style": "specific",
                "title_starts": "Str" + chr(0xF8) + "mregning",
                "period": {"every": "month", "first": "2025-01", "count": 12}},
    "F-PAY": {"lang": "no", "sender": "Tysbastmo Verksted AS", "path": "jobb/lonn/lonnsslipp ({n}).pdf",
              "pages": [1, 1], "name_style": "opaque", "title_style": "none", "title": None,
              "period": {"every": "month", "first": "2025-01", "count": 12}},
    "F-BANK": {"lang": "no", "sender": "Mj" + chr(0xF8) + "lb" + chr(0xE6) + "rvik Sparebank",
               "path": "bank/kontoutskrift_{yyyy}_{mm}.pdf",
               "pages": [3, 3], "name_style": "dated", "title_style": "generic", "title": "Kontoutskrift",
               "period": {"every": "month", "first": "2025-01", "count": 12}},
    "F-NET": {"lang": "no", "sender": "Fjelltr" + chr(0xE5) + "d Nett AS", "path": "regninger/faktura-{invoice}.pdf",
              "pages": [1, 1], "name_style": "opaque", "title_style": "none", "title": None,
              "period": {"every": "month", "first": "2025-01", "count": 12}},
    "F-PRINT": {"lang": "en", "sender": "Wraxholme Print Ltd", "path": "invoices/{invoice}.pdf", "pages": [1, 2],
                "name_style": "opaque", "title_style": "specific", "title_starts": "Invoice",
                "period": {"every": "dates"}},
    "F-PHONE": {"lang": "en", "sender": "Kylvoby Mobile", "path": "phone/statement ({n}).pdf", "pages": [2, 2],
                "name_style": "opaque", "title_style": "generic", "title": "Your bill",
                "period": {"every": "month", "first": "2025-01", "count": 12}},
    "F-ENERGY": {"lang": "en", "sender": "Fyddercombe Energy", "path": "home/energy/fyddercombe-{yyyy}-Q{q}.pdf",
                 "pages": [2, 2], "name_style": "dated", "title_style": "none", "title": None,
                 "period": {"every": "quarter", "first": "2023-Q1", "count": 12}},
    "F-INS": {"lang": "en", "sender": "Tamsin Mutual", "path": "insurance/home-renewal-{yyyy}.pdf",
              "pages": [2, 2], "name_style": "dated", "title_style": "specific",
              "title_starts": "Home insurance renewal",
              "period": {"every": "year", "first": "2014", "count": 12}},
    "L-COOP": {"lang": "no", "path": "borettslag/arsberetning-2024.pdf", "pages": 72, "name_style": "descriptive",
               "title_style": "specific",
               "title": chr(0xC5) + "rsberetning 2024 - M" + chr(0xE5) + "keberget Borettslag"},
    "L-PLAN": {"lang": "no", "path": "kommune/kommunedelplan-vann-avlop.pdf", "pages": 96,
               "name_style": "descriptive", "title_style": "none", "title": None},
    "L-HEAT": {"lang": "no", "path": "hus/varmepumpe-brukerhandbok.pdf", "pages": 64, "name_style": "descriptive",
               "title_style": "generic", "title": "Brukerh" + chr(0xE5) + "ndbok"},
    "L-BREAD": {"lang": "en", "path": "manuals/tolvane-bm90-manual.pdf", "pages": 80, "name_style": "descriptive",
                "title_style": "specific", "title_starts": "Tolvane BM90"},
    "L-TRUST": {"lang": "en", "path": "clubs/rowing-trust-annual-report-2024.pdf", "pages": 60,
                "name_style": "descriptive", "title_style": "none", "title": None},
    "L-PUMP": {"lang": "en", "path": "work/marrowfield/pumping-station-design-notes.pdf", "pages": 120,
               "name_style": "descriptive", "title_style": "specific",
               "title": "Marrowfield Pumping Station Upgrade - Design Notes"},
}

MONTHS = {
    "no": ["januar", "februar", "mars", "april", "mai", "juni", "juli", "august", "september", "oktober",
           "november", "desember"],
    "en": ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
           "November", "December"],
}
UNIT_WORDS = {"no": {"minutes": "minutter", "hours": "timer", "days": "dager"},
              "en": {"minutes": "minutes", "hours": "hours", "days": "days"}}


def load_schema():
    return json.loads(SCHEMA_FILE.read_text(encoding="ascii"))


def load_raw():
    return TEXT_FILE.read_bytes()


def load_text():
    return json.loads(load_raw().decode("utf-8"))


def canonical(doc):
    return json.dumps(doc, sort_keys=True, indent=1, ensure_ascii=False) + "\n"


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
    return isinstance(v, list) and len(v) == 2 and all(type(n) is int for n in v) and v[0] <= v[1]


def grouped(n, lang):
    """An integer with groups of three apart, as the schema writes it: 1 482 (no), 1,482 (en)."""
    s = "{:,}".format(n)
    return s.replace(",", " ") if lang == "no" else s


def amount_text(hundredths, lang):
    whole, cents = divmod(hundredths, 100)
    return grouped(whole, lang) + ("," if lang == "no" else ".") + "%02d" % cents


def widest(slot, lang):
    """The longest text a slot can be filled in with, by the schema's formats."""
    t = slot["type"]
    if t == "amount":
        return max((amount_text(v, lang) for v in (slot["lo"], slot["hi"])), key=len)
    if t == "number":
        return max((grouped(v, lang) for v in (slot["lo"], slot["hi"])), key=len)
    if t == "duration":
        return max((grouped(v, lang) for v in (slot["lo"], slot["hi"])), key=len) + " " + \
            UNIT_WORDS[lang][slot["unit"]]
    if t == "date":
        if slot.get("style", "long") == "numeric":
            return "30.09.2025"
        return "30. " + max(MONTHS[lang], key=len) + " 2025"
    if t == "month":
        return max(MONTHS[lang], key=len) + " 2025"
    if t == "id":
        return slot["pattern"]
    if t == "choice":
        return max(slot["options"], key=len)
    return "?" * 20


def builtin_widest(name, e, lang):
    if name in ("period", "period_en"):
        return max(max(MONTHS[lang], key=len) + " 2025", "4. kvartal 2025", key=len)
    if name == "doc_date":
        return "30. " + max(MONTHS[lang], key=len) + " 2025"
    if name == "sender":
        return e.get("sender") or ""
    return {"yyyy": "2025", "mm": "12", "q": "4", "n": "12", "year": "2025"}.get(name, "?" * 20)


def filled_widest(text, e, slots):
    lang = e["lang"]

    def one(m):
        n = m.group(1)
        return widest(slots[n], lang) if n in slots else builtin_widest(n, e, lang)
    return PLACEHOLDER.sub(one, text)


def phone_shaped(t):
    """A country code, groups of two to four digits with single spaces between them, or digits after a phone's
    word, eight digits or more in all."""
    if PHONE_SIGN.search(t):
        return True
    runs = [m.group(0) for m in PHONE_GROUPS.finditer(t)] + [m.group(1) for m in PHONE_WORD.finditer(t)]
    return any(len(r.replace(" ", "")) >= PHONE_DIGITS for r in runs)


def token_shape(name, e, slots):
    """What a placeholder prints, as one token that starts and ends as its value does (a digit or a letter)."""
    lang = e.get("lang")
    sl = slots.get(name)
    if isinstance(sl, dict):
        t, hi = sl.get("type"), sl.get("hi")
        if t == "amount" and type(hi) is int:
            v = amount_text(hi, lang)
        elif t in ("number", "duration") and type(hi) is int:
            v = grouped(hi, lang) + (" x" if t == "duration" else "")
        elif t == "id" and isinstance(sl.get("pattern"), str):
            v = sl["pattern"].replace("#", "5").replace("@", "A")
        elif t == "date":
            v = "30.09.2025" if sl.get("style") == "numeric" else "30. x 2025"
        elif t == "month":
            v = "x 2025"
        elif t == "choice" and isinstance(sl.get("options"), list) and sl["options"]:
            v = max((str(o) for o in sl["options"]), key=len)
        else:
            v = "x"
    elif name in ("period", "period_en"):
        p = e.get("period")
        every = p.get("every") if isinstance(p, dict) else None
        en = name == "period_en" or lang == "en"
        v = {"year": "2025", "dates": "30. x 2025", "quarter": "Q4 2025" if en else "4. x 2025"}.get(every, "x 2025")
    elif name == "sender":
        v = e.get("sender") if isinstance(e.get("sender"), str) else "x"
    else:
        v = {"doc_date": "30. x 2025", "yyyy": "2025", "year": "2025", "mm": "12", "q": "4", "n": "12"}.get(name, "x")
    return "_".join(v.split()) or "x"


def side_by_side(text, e, slots):
    """Whether a line prints two numbers with nothing but a space between them."""
    tokens = PLACEHOLDER.sub(lambda m: token_shape(m.group(1), e, slots), text).split()
    return any(a[-1] in "0123456789" and b[0] in "0123456789" for a, b in zip(tokens, tokens[1:]))


def integer_range(slot):
    """The integers a numeric slot can print: a number or duration's own, an amount's whole part."""
    if slot["type"] in ("number", "duration"):
        return slot["lo"], slot["hi"]
    if slot["type"] == "amount":
        return slot["lo"] // 100, slot["hi"] // 100
    return None


class TextRules:
    """Every rule this file is held to, each a method adding problems; run() gives them all (empty: none)."""

    def __init__(self, schema, doc, raw=None):
        self.s, self.doc, self.raw, self.problems = schema, doc, raw, []

    def bad(self, where, what):
        self.problems.append("%s: %s" % (where, what))

    # The whole file.
    def run(self):
        if self.raw is not None:
            self.encoding()
        doc = self.doc
        if not isinstance(doc, dict) or set(doc) != set(self.s["top"]):
            self.bad("top", "keys are not %s" % sorted(self.s["top"]))
            return self.problems
        d = self.s["describes"]
        if doc["contract"] != d["contract"] or doc["version"] != d["version"]:
            self.bad("top", "contract or version")
        self.strings()
        self.banks()
        self.entries()
        self.text_share()
        return self.problems

    def encoding(self):
        try:
            text = self.raw.decode("utf-8")
            doc = json.loads(text)
        except (UnicodeDecodeError, ValueError) as e:
            self.bad("file", "not UTF-8 JSON (%s)" % type(e).__name__)
            return
        if text != canonical(doc):
            self.bad("file", "not in its canonical form (sorted keys, indent 1, letters as written, one newline)")
        odd = sorted({c for c in text if not (" " <= c <= "~") and c != "\n" and c not in ALLOWED})
        if odd:
            self.bad("file", "characters outside ASCII and the allowed letters: %s" % [hex(ord(c)) for c in odd])

    def strings(self):
        for t in strings_of(self.doc):
            if unicodedata.normalize("NFC", t) != t:
                self.bad("text", "not NFC: %r" % t[:40])
            odd = sorted({c for c in t if not (" " <= c <= "~") and c not in ALLOWED})
            if odd:
                self.bad("text", "characters outside ASCII and the allowed letters: %s" % [hex(ord(c)) for c in odd])
            if any(len(r) > LONGEST_DIGIT_RUN for r in DIGITS.findall(t)):
                self.bad("text", "a run of more than %d digits" % LONGEST_DIGIT_RUN)
            if redact._CARD.search(t):
                self.bad("text", "a card-shaped digit run")
            for m in EMAIL.finditer(t):
                if m.group(1).casefold() not in EMAIL_DOMAINS:
                    self.bad("text", "an e-mail address outside %s" % (EMAIL_DOMAINS,))
            if URL_USER.search(t):
                self.bad("text", "a URL with a user")
            if phone_shaped(t):
                self.bad("text", "a phone number")

    # Banks.
    def banks(self):
        banks = self.doc["banks"]
        if not isinstance(banks, dict):
            self.bad("banks", "not an object")
            return
        used = set()
        for spec in self.s["entries"].values():
            for e in self.doc[spec["list"]]:
                if isinstance(e, dict):
                    used |= {b for b, _ in self.bank_uses(e)}
        for name, bank in sorted(banks.items()):
            where = "bank " + name
            if not re.match(r"^[a-z][a-z0-9-]*$", name):
                self.bad(where, "name")
            if not isinstance(bank, dict) or set(bank) != set(self.s["bank"]["required"]):
                self.bad(where, "keys")
                continue
            if bank["lang"] not in ("no", "en"):
                self.bad(where, "lang")
            lines = bank["lines"]
            if not isinstance(lines, list) or not all(isinstance(x, str) and x.strip() == x and x for x in lines):
                self.bad(where, "lines are not non-empty, trimmed strings")
                continue
            if len(lines) < FEWEST_BANK_LINES:
                self.bad(where, "fewer than %d lines" % FEWEST_BANK_LINES)
            if len(set(lines)) != len(lines):
                self.bad(where, "a line twice")
            if any("{" in x or "}" in x for x in lines):
                self.bad(where, "a bank line holds a placeholder")
            if any(DIGITS.search(x) for x in lines):
                self.bad(where, "a bank line holds a digit")
            if name not in used:
                self.bad(where, "no entry uses it")

    def bank_uses(self, e):
        """(bank, where) for every bank an entry's lines and chapters draw from."""
        out = []
        for key in ("lines", "front"):
            for ln in e.get(key) or ():
                if isinstance(ln, dict) and "bank" in ln:
                    out.append((ln["bank"], key))
        for c in e.get("chapters") or ():
            if isinstance(c, dict) and "bank" in c:
                out.append((c["bank"], "chapters"))
        return out

    # Entries.
    def entries(self):
        seen, counts = set(), {}
        for kind, spec in sorted(self.s["entries"].items()):
            items = self.doc[spec["list"]]
            if not isinstance(items, list):
                self.bad(kind, "not a list")
                continue
            for e in items:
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
        for g, gs in sorted(self.s["groups"].items()):
            n = counts.get(g, 0)
            if n > gs["entries"]:
                self.bad("group " + g, "%d entries, more than its %d" % (n, gs["entries"]))
            elif n < gs["entries"]:
                self.bad("group " + g, "%d entries, fewer than its %d" % (n, gs["entries"]))
        for g in sorted(ROWS):
            if g not in counts:
                self.bad("group " + g, "has a row but no entry")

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
        lang = e["lang"]
        if lang != gs["lang"]:
            self.bad(where, "lang is not the group's")
        if e["format"] not in gs["format"].split("|"):
            self.bad(where, "format is not the group's")
        self.fields(kind, e, where)
        if kind in ("family", "long"):
            self.row(group, kind, e, where)
        slots = self.slots(kind, e, where)
        if slots is None:
            return group
        builtins = set(s["placeholders"][kind])
        texts = self.texts(kind, e, where, slots, builtins)
        for ln in texts["strings"] + texts["others"] + texts["rows"] + texts["facts"]:
            if side_by_side(ln, e, slots):
                self.bad(where, "two numbers side by side: %r" % ln[:40])
        for b, _ in self.bank_uses(e):
            bank = self.doc["banks"].get(b)
            if bank is None:
                self.bad(where, "bank %s isn't there" % b)
            elif bank.get("lang") != lang:
                self.bad(where, "bank %s is in another language" % b)
        if group in TECHNICAL_GROUPS:
            self.secret_words(e, where)
        if "about" in req:
            self.card(e["about"], where + " about", allow=())
        if "facts" in e:
            self.facts(kind, spec, e, slots, texts, where)
        return group

    def fields(self, kind, e, where):
        path = e["path"]
        if not (isinstance(path, str) and PATH_CHARS.match(path) and path.endswith("." + e["format"])
                and not path.startswith("/") and ".." not in path.split("/")):
            self.bad(where, "path")
        if "name_style" in e and e["name_style"] not in ("dated", "opaque", "descriptive"):
            self.bad(where, "name_style")
        if "title" in e:
            if e["title_style"] not in ("specific", "generic", "none") or \
                    (e["title"] is None) != (e["title_style"] == "none"):
                self.bad(where, "title and title_style don't agree")
            if isinstance(e["title"], str) and any(not ("a" <= c.lower() <= "z") and c not in " ,.-()" + ALLOWED
                                                   and not c.isdigit() and c not in "{}_" for c in e["title"]):
                self.bad(where, "a title holds more than letters, digits and plain marks")
        if "date" in e and not (isinstance(e["date"], str) and DATE.match(e["date"])):
            self.bad(where, "date")
        if "pages" in e:
            ok = (type(e["pages"]) is int and 60 <= e["pages"] <= 120) if kind == "long" else is_range(e["pages"])
            if not ok:
                self.bad(where, "pages")
        for key in ("header", "sender"):
            if key in e and not (isinstance(e[key], str) and e[key]):
                self.bad(where, key)
        if kind == "family":
            self.period(e["period"], where)
        if kind == "long":
            ch = e["chapters"]
            if not (isinstance(ch, list) and len(ch) >= 3 and all(
                    isinstance(c, dict) and set(c) == {"h", "bank"} and isinstance(c["h"], str) and c["h"]
                    and not DIGITS.search(c["h"]) for c in ch)):
                self.bad(where, "chapters (at least 3, each a heading with no digit and a bank)")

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
        if p["count"] != sp["count"]:
            self.bad(where, "period count")
        if not (type(p["issue_day"]) is int and 1 <= p["issue_day"] <= 28):
            self.bad(where, "period issue_day")

    def row(self, group, kind, e, where):
        r = ROWS.get(group)
        if r is None:
            self.bad(where, "no row for %s in this test's ROWS" % group)
            return
        for key in ("lang", "sender", "path", "pages", "name_style", "title_style", "title"):
            if key in r and e.get(key) != r[key]:
                self.bad(where, "%s is %r, its row says %r" % (key, e.get(key), r[key]))
        if "title_starts" in r and not (isinstance(e.get("title"), str) and e["title"].startswith(r["title_starts"])):
            self.bad(where, "title doesn't start as its row says")
        if "period" in r:
            p = e["period"]
            if not isinstance(p, dict) or any(p.get(k) != v for k, v in r["period"].items()):
                self.bad(where, "period is not its row's")

    def slots(self, kind, e, where):
        st = self.s["slots"]
        slots = e["slots"]
        if not isinstance(slots, dict):
            self.bad(where, "slots")
            return None
        every_builtin = {n for v in self.s["placeholders"].values() if isinstance(v, list) for n in v}
        for name, v in sorted(slots.items()):
            w = "%s slot %s" % (where, name)
            if name == "name" or name in every_builtin or not SLOT_NAME.match(name):
                self.bad(w, "refused slot name")
            if not isinstance(v, dict) or v.get("type") not in st["types"]:
                self.bad(w, "slot type")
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
            if ty == "number" and "unit" in v and not (isinstance(v["unit"], str) and v["unit"]):
                self.bad(w, "unit")
            if ty == "date" and (not is_range(v["offset_days"]) or v.get("style", "long") not in ("long", "numeric")):
                self.bad(w, "offset_days or style")
            if ty == "month" and not is_range(v["offset_months"]):
                self.bad(w, "offset_months")
            if ty == "id":
                pat = v["pattern"]
                if not (isinstance(pat, str) and pat and all(" " <= c <= "~" for c in pat)
                        and max(len(r) for r in re.findall(r"#*", pat)) <= LONGEST_DIGIT_RUN):
                    self.bad(w, "pattern")
            if ty == "choice" and not (isinstance(v["options"], list) and v["options"]
                                       and all(isinstance(o, str) and o for o in v["options"])
                                       and len(set(v["options"])) == len(v["options"])):
                self.bad(w, "options")
            if "same_in_family" in v and v["same_in_family"] is not True:
                self.bad(w, "same_in_family is true or absent")
        return slots

    def texts(self, kind, e, where, slots, builtins):
        """Check every line form and placeholder; give {'strings': [...], 'others': [...]}: the plain string
        lines, and every other text the entry prints (headings, rows, title, header, sender, its banks' lines)."""
        strings, others, cells, rows = [], [], [], []
        lines = e["front"] if kind == "long" else e["lines"]
        if not isinstance(lines, list):
            self.bad(where, "lines")
            lines = []
        for ln in lines:
            if isinstance(ln, str):
                strings.append(ln)
            elif isinstance(ln, dict) and set(ln) == {"h"} and isinstance(ln["h"], str):
                others.append(ln["h"])
            elif isinstance(ln, dict) and set(ln) in ({"row"}, {"row", "repeat"}):
                if not (isinstance(ln["row"], list) and ln["row"] and all(isinstance(c, str) for c in ln["row"])):
                    self.bad(where, "row")
                    continue
                if "repeat" in ln and not is_range(ln["repeat"]):
                    self.bad(where, "row repeat")
                if kind in ("file", "filler"):
                    self.bad(where, "a row in a file")
                others.extend(ln["row"])
                cells.extend(ln["row"])
                rows.append(" ".join(ln["row"]))
            elif isinstance(ln, dict) and set(ln) == {"bank", "n"}:
                if not is_range(ln["n"]) or ln["n"][0] < 1:
                    self.bad(where, "bank line's n")
            elif isinstance(ln, dict) and ln == {"page": True}:
                if kind in ("file", "filler"):
                    self.bad(where, "a page break in a file")
            else:
                self.bad(where, "a line of no known form")
        if kind == "long":
            others.extend(c["h"] for c in e["chapters"] if isinstance(c, dict) and isinstance(c.get("h"), str))
        for key in ("title", "header", "sender"):
            if isinstance(e.get(key), str):
                others.append(e[key])
        for b, _ in self.bank_uses(e):
            bank = self.doc["banks"].get(b)
            if isinstance(bank, dict) and isinstance(bank.get("lines"), list):
                others.extend(x for x in bank["lines"] if isinstance(x, str))
        fact_lines = [f["line"] for f in e.get("facts") or ()
                      if isinstance(f, dict) and isinstance(f.get("line"), str)]
        used = set()
        for t in strings + others + fact_lines:
            for n in PLACEHOLDER.findall(t):
                used.add(n)
                if n not in slots and n not in builtins:
                    self.bad(where, "unknown placeholder {%s}" % n)
        for n in PLACEHOLDER.findall(e["path"]):
            used.add(n)
            if n not in builtins and not (n in slots and slots[n].get("type") == "id"):
                self.bad(where, "path placeholder {%s} is neither built in nor an id slot" % n)
        for n in sorted(set(slots) - used):
            self.bad(where, "slot %s is unused" % n)
        return {"strings": strings, "others": others, "cells": cells, "rows": rows, "facts": fact_lines}

    def secret_words(self, e, where):
        """The secret-field names as written, and in any spelling: one word or two, any case, joined by a space, a
        hyphen, an underscore or nothing (API key, api-key, apiKey), or shortened (passwd)."""
        for t in strings_of(e):
            low = t.casefold()
            words = re.findall(r"[a-z]+", re.sub(r"([a-z])([A-Z])", r"\1 \2", t).casefold())
            pairs = [a + b for a, b in zip(words, words[1:])]
            found = {w for w in SECRET_WORDS if w in low}
            found |= {s for s in SECRET_SPELLINGS if any(s in w for w in words) or s in pairs}
            for w in sorted(found):
                self.bad(where, "a technical file names a secret's field (%s)" % w)

    def card(self, text, where, allow, line=None):
        if not isinstance(text, str) or not text:
            self.bad(where, "empty")
            return
        if not text.isascii():
            self.bad(where, "a card is English, ASCII")
        for n in PLACEHOLDER.findall(text):
            if n not in allow:
                self.bad(where, "placeholder {%s}" % n)
        if line is not None:
            shared = content_words(text) & content_words(line)
            if shared:
                self.bad(where, "shares a word of %d letters or more with the fact's line: %s"
                         % (CARD_WORD, sorted(shared)))

    def facts(self, kind, spec, e, slots, texts, where):
        sf = self.s["facts"]
        facts = e["facts"]
        if not isinstance(facts, list):
            self.bad(where, "facts")
            return
        need = set(sf["required"]) | (set(sf["long_required_also"]) if kind == "long" else set())
        kinds_seen = {}
        own_lines = []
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
            if not (isinstance(kinds, list) and kinds and len(set(kinds)) == len(kinds)
                    and set(kinds) <= set(spec["fact_kinds"])):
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
                ok = ok and not any(tag in x for x in texts["strings"] + texts["others"])
                ok = ok and not any(tag in o["line"] for o in facts
                                    if o is not f and isinstance(o, dict) and isinstance(o.get("line"), str))
            else:
                holding = [x for x in texts["strings"] if tag in x]
                line = holding[0] if holding else None
                ok = len(holding) == 1 and line.count(tag) == 1 and not any(tag in x for x in texts["others"])
                if tag in e["path"] and "literal" not in kinds:
                    ok = False
            if not ok:
                self.bad(w, "the slot isn't in exactly one plain line")
                continue
            own_lines.append(line)
            filled = filled_widest(line, e, slots)
            if len(filled) > LONGEST_FACT_LINE:
                self.bad(w, "the fact's line can be longer than %d characters filled in (%d)"
                         % (LONGEST_FACT_LINE, len(filled)))
            if slot["type"] == "amount" and not self.beside_currency(line, tag):
                self.bad(w, "an amount's line names no currency or a label beside it")
            self.unit_after(slot, line, tag, e["lang"], w)
            self.card(f["want"], w + " want", allow=self.s["placeholders"]["card"], line=line)
            self.card(e["about"], w + " about", allow=(), line=line)
            self.number_alone(e, f["slot"], slots, texts, facts, w)
            self.choice_alone(e, f["slot"], slot, texts, facts, f, w)
        for ln in texts["strings"] + texts["cells"]:
            for n in PLACEHOLDER.findall(ln):
                sl = slots.get(n)
                if sl and sl["type"] == "amount" and not self.beside_currency(ln, "{%s}" % n):
                    self.bad(where, "an amount's line names no currency or a label beside it")
        for k, n in spec["min_facts"].items():
            have = len(facts) if k == "any" else kinds_seen.get(k, 0)
            if have < n:
                self.bad(where, "fewer than %d %s facts" % (n, k))

    def unit_after(self, slot, line, tag, lang, where):
        """A number's unit is what its line writes right after it; a duration writes its own unit, so its line
        doesn't repeat it."""
        after = line.partition(tag)[2]
        if slot["type"] == "number" and "unit" in slot and not after.startswith(" " + slot["unit"]):
            self.bad(where, "the line doesn't write the number's unit %r right after it" % slot["unit"])
        if slot["type"] == "duration":
            unit = UNIT_WORDS[lang][slot["unit"]]
            if WORD.findall(after[:len(unit) + 2].casefold())[:1] == [unit]:
                self.bad(where, "the line repeats the duration's unit %r after it" % unit)

    @staticmethod
    def beside_currency(line, tag):
        """An amount's currency is the whole word right before or right after it, or a label (a colon) comes before
        it; a word that only starts or ends with a currency's letters is not one."""
        before, _, after = line.partition(tag)
        near = WORD.findall(before)[-1:] + WORD.findall(after)[:1]
        return bool(set(near) & set(CURRENCY_WORDS)) or before.rstrip().endswith(":")

    def number_alone(self, e, name, slots, texts, facts, where):
        """A number or duration fact must be no other number its document can print: not a page number, a day of
        the month or a year, not any integer its texts write, and not inside another numeric slot's range."""
        slot = slots[name]
        if slot["type"] not in ("number", "duration"):
            return
        lo, hi = slot["lo"], slot["hi"]
        pages = e.get("pages")
        top_page = pages if type(pages) is int else (pages[1] if is_range(pages) else 0)
        if lo <= max(top_page, LAST_DAY):
            self.bad(where, "a number fact's range reaches a page number or a day of the month")
        if lo <= YEARS[1] and hi >= YEARS[0]:
            self.bad(where, "a number fact's range holds a year")
        written = set()
        for t in texts["strings"] + texts["others"] + [o["line"] for o in facts
                                                       if isinstance(o, dict) and isinstance(o.get("line"), str)]:
            written |= {int(x) for x in INTEGER.findall(PLACEHOLDER.sub(" ", t))}
        if any(lo <= x <= hi for x in written):
            self.bad(where, "a number fact's range holds an integer its document writes")
        for other, spec in sorted(slots.items()):
            if other == name:
                continue
            r = integer_range(spec)
            if r and r[0] <= hi and lo <= r[1]:
                self.bad(where, "a number fact's range overlaps slot %s's" % other)

    def choice_alone(self, e, name, slot, texts, facts, f, where):
        """A choice fact's options appear nowhere else in its document."""
        if slot["type"] != "choice":
            return
        own = f["line"] if "line" in f else None
        rest = [t for t in texts["strings"] + texts["others"] if "{%s}" % name not in t]
        rest += [o["line"] for o in facts if isinstance(o, dict) and isinstance(o.get("line"), str) and o is not f]
        body = "\n".join(PLACEHOLDER.sub(" ", t) for t in rest).casefold()
        if own is not None:
            body += "\n" + PLACEHOLDER.sub(" ", own).casefold()
        for opt in slot["options"]:
            if re.search(r"(?<!\w)" + re.escape(opt.casefold()) + r"(?!\w)", body):
                self.bad(where, "a choice option appears elsewhere in its document: %r" % opt)

    def text_share(self):
        n = t = 0
        for spec in self.s["entries"].values():
            for e in self.doc[spec["list"]]:
                for f in (e.get("facts") or ()) if isinstance(e, dict) else ():
                    if isinstance(f, dict):
                        n += 1
                        t += f.get("type") == "text"
        if n and t * 10 > n:
            self.bad("facts", "%d of %d facts are of type text, more than a tenth" % (t, n))


def check(doc, raw=None):
    return TextRules(load_schema(), doc, raw).run()


class TestTheFile(unittest.TestCase):
    def setUp(self):
        self.raw = load_raw()
        self.doc = load_text()
        self.s = load_schema()

    def test_it_is_utf8_json_in_its_canonical_form(self):
        text = self.raw.decode("utf-8")
        self.assertEqual(text, canonical(json.loads(text)))

    def test_nothing_outside_ascii_but_the_twelve_letters(self):
        self.assertEqual(ALLOWED, self.s["encoding"]["non_ascii_allowed"])
        odd = {c for c in self.raw.decode("utf-8") if not (" " <= c <= "~") and c != "\n" and c not in ALLOWED}
        self.assertEqual(odd, set())

    def test_every_string_is_nfc(self):
        self.assertEqual([t for t in strings_of(self.doc) if unicodedata.normalize("NFC", t) != t], [])

    def test_it_names_its_contract(self):
        self.assertEqual(self.doc["contract"], "hayfind-bench-files-text")
        self.assertEqual(self.doc["version"], 1)
        self.assertEqual(set(self.doc), set(self.s["top"]))

    def test_it_meets_every_rule(self):
        self.assertEqual(TextRules(self.s, self.doc, self.raw).run(), [])

    def test_the_written_families_and_long_pdfs_are_their_rows(self):
        have = {e["id"] for e in self.doc["families"] + self.doc["long"]}
        self.assertEqual(have, set(ROWS))

    def test_no_slot_is_a_name(self):
        for spec in self.s["entries"].values():
            for e in self.doc[spec["list"]]:
                for name, v in e["slots"].items():
                    self.assertNotEqual(name, "name")
                    self.assertNotEqual(v["type"], "name")

    def test_no_digit_run_longer_than_eleven_and_no_card_shape(self):
        for t in strings_of(self.doc):
            self.assertLessEqual(max([len(r) for r in DIGITS.findall(t)] or [0]), LONGEST_DIGIT_RUN, t)
            self.assertIsNone(redact._CARD.search(t), t)

    def test_every_bank_has_forty_sentences(self):
        for name, bank in self.doc["banks"].items():
            self.assertGreaterEqual(len(bank["lines"]), FEWEST_BANK_LINES, name)


class TestEachRuleRefuses(unittest.TestCase):
    """Each rule refuses a copy of the file broken in its way, naming what's wrong."""

    def setUp(self):
        self.s = load_schema()
        self.doc = load_text()

    def problems(self, change):
        doc = copy.deepcopy(self.doc)
        change(doc)
        return TextRules(self.s, doc, canonical(doc).encode("utf-8")).run()

    def test_a_file_not_in_its_canonical_form(self):
        raw = json.dumps(self.doc, sort_keys=True, indent=2, ensure_ascii=False).encode("utf-8")
        self.assertTrue(any("canonical" in p for p in TextRules(self.s, self.doc, raw).run()))
        raw = json.dumps(self.doc, sort_keys=True, indent=1, ensure_ascii=True).encode("utf-8") + b"\n"
        self.assertTrue(any("canonical" in p for p in TextRules(self.s, self.doc, raw).run()))

    def test_each_break(self):
        fam = lambda d: [e for e in d["families"] if e["id"] == "F-POWER"][0]    # noqa: E731
        heat = lambda d: [e for e in d["long"] if e["id"] == "L-HEAT"][0]       # noqa: E731
        bank = lambda d: d["banks"][heat(d)["chapters"][0]["bank"]]               # noqa: E731
        num = lambda d: [f for f in heat(d)["facts"] if f["type"] == "number"][0]  # noqa: E731
        choice = lambda d: [f for f in heat(d)["facts"] if f["type"] == "name"][0]  # noqa: E731
        amount = lambda d: [f for f in fam(d)["facts"] if f["type"] == "amount"][0]  # noqa: E731

        def fam_line_of(d, slot):
            lines = fam(d)["lines"]
            return [i for i, x in enumerate(lines) if isinstance(x, str) and "{%s}" % slot in x][0]

        def text_facts(d):
            # one more than a ninth of the facts the file holds: over a tenth of them all, whatever the file's size
            have = sum(len(e.get("facts") or ()) for spec in self.s["entries"].values() for e in d[spec["list"]])
            for i in range(have // 9 + 1):
                heat(d)["facts"].append({"kinds": ["deep"], "line": "Merk: {t%d}." % i, "slot": "t%d" % i,
                                         "type": "text", "want": "a remark"})
                heat(d)["slots"]["t%d" % i] = {"type": "choice", "options": ["x%d" % i]}

        def technical(line):
            return lambda d: d["files"].append({"about": "A settings page.", "date": "2025-03-20", "facts": [
                {"kinds": ["literal"], "slot": "key", "type": "id", "want": "the setting that sets the pace"}],
                "format": "md", "group": "T-EN", "id": "T-EN-01", "lang": "en",
                "lines": ["# Settings", line, "Set {key} to change the rate."],
                "name_style": "descriptive", "path": "projects/x/settings.md",
                "slots": {"key": {"options": ["flush_interval_ms"], "type": "choice"}}})

        cases = {
            "a curly quote": (lambda d: bank(d)["lines"].append(chr(0x201C) + "Hei" + chr(0x201D)), "0x201c"),
            "a dash": (lambda d: bank(d)["lines"].append("en " + chr(0x2013) + " to"), "0x2013"),
            "a no-break space": (lambda d: bank(d)["lines"].append("Hei" + chr(0xA0) + "der"), "0xa0"),
            "a decomposed letter": (lambda d: bank(d)["lines"].append("Hva n" + "a" + chr(0x30A) + "?"), "not NFC"),
            "twelve digits in a row": (lambda d: fam(d)["lines"].append("Konto 123456789012"), "more than 11"),
            "a card-shaped run": (lambda d: fam(d)["lines"].append("Kort 4111 1111 1111 1111"), "card-shaped"),
            "an e-mail address elsewhere": (lambda d: fam(d)["lines"].append("Skriv til post@example.invalid"),
                                            "e-mail"),
            "a secret word in a technical file": (technical("api_key = none"), "secret"),
            "a secret word in two words": (technical("Your API key goes here."), "secret"),
            "a secret word in camel case": (technical("apiKey = none"), "secret"),
            "a secret word shortened": (technical("passwd = none"), "secret"),
            "a phone number": (lambda d: fam(d)["lines"].append("Telefon: 00 00 00 00"), "phone number"),
            "a phone number with a country code": (lambda d: fam(d)["lines"].append("Ring +47 00000000"),
                                                   "phone number"),
            "a URL with a user": (lambda d: fam(d)["lines"].append("Se https://kunde:hemmelig@example.com/side"),
                                  "a URL with a user"),
            "two slots side by side": (lambda d: fam(d)["lines"].append("Snitt {price} {markup} kr"),
                                       "two numbers side by side"),
            "two written numbers side by side": (lambda d: fam(d)["lines"].append("Avlest 12 34"),
                                                 "two numbers side by side"),
            "a slot named name": (lambda d: fam(d)["slots"].update(name={"type": "choice", "options": ["X"]}),
                                  "refused slot name"),
            "a slot named like a built-in": (lambda d: fam(d)["slots"].update(period={"type": "choice",
                                                                                      "options": ["X"]}),
                                             "refused slot name"),
            "a slot of type name": (lambda d: fam(d)["slots"].update(who={"type": "name", "options": ["X"]}),
                                    "slot type"),
            "an unused slot": (lambda d: fam(d)["slots"].update(spare={"type": "id", "pattern": "###"}),
                               "slot spare is unused"),
            "an unknown placeholder": (lambda d: fam(d)["lines"].append("Sendt {when}"), "{when}"),
            "a missing field": (lambda d: heat(d).pop("about"), "missing ['about']"),
            "an unknown field": (lambda d: heat(d).update(signed_by="X"), "unknown ['signed_by']"),
            "a row it doesn't follow": (lambda d: fam(d).update(pages=[1, 2]), "its row says"),
            "a long PDF it doesn't follow": (lambda d: heat(d).update(pages=72), "its row says"),
            "a row with no entry": (lambda d: d["long"].remove(heat(d)), "has a row but no entry"),
            "a group over its count": (lambda d: d["long"].append(copy.deepcopy(heat(d))), "more than its 1"),
            "a group short of its count": (lambda d: d["oneoffs"].pop(), "fewer than its 30"),
            "a fact's slot twice": (lambda d: fam(d)["lines"].append("Igjen: {%s} kr" % amount(d)["slot"]),
                                    "exactly one plain line"),
            "a deep fact's slot in a bank": (lambda d: bank(d)["lines"].append("Se {%s}." % num(d)["slot"]),
                                             "a bank line holds a placeholder"),
            "a fact line too long filled in": (
                lambda d: num(d).update(line=num(d)["line"] + " og mer" * 12), "longer than 90"),
            "an amount with no currency or label": (
                lambda d: fam(d)["lines"].__setitem__(fam_line_of(d, amount(d)["slot"]),
                                                      "Summen ble {%s} denne gangen" % amount(d)["slot"]),
                "no currency or a label"),
            "a word after an amount that a window cuts to a currency": (
                lambda d: fam(d)["lines"].__setitem__(fam_line_of(d, amount(d)["slot"]),
                                                      chr(0xC5) + " betale {%s} er sendt kravet" % amount(d)["slot"]),
                "no currency or a label"),
            "a card sharing a word": (lambda d: num(d).update(want=" ".join(content_words(num(d)["line"]))),
                                      "shares a word"),
            "a card not in English letters": (lambda d: heat(d).update(about="En h" + chr(0xE5) + "ndbok"),
                                              "a card is English"),
            "a card with a slot": (lambda d: num(d).update(want="the value {%s}" % num(d)["slot"]), "placeholder"),
            "a literal fact not an id": (lambda d: num(d).update(kinds=["literal"]), "a literal fact has type id"),
            "a kind the entry can't have": (lambda d: num(d).update(kinds=["lookalike"]), "kinds"),
            "a lookalike on a family-wide slot": (lambda d: fam(d)["facts"].append(
                {"slot": "customer", "type": "id", "kinds": ["lookalike"], "want": "the client code"}),
                "the same in every period"),
            "too few lookalike facts": (lambda d: fam(d).update(facts=[f for f in fam(d)["facts"]
                                                                        if "lookalike" not in f["kinds"]][:1]
                                                              + [f for f in fam(d)["facts"]
                                                                 if "lookalike" in f["kinds"]][:1]),
                                        "fewer than 2 lookalike facts"),
            "too few deep facts": (lambda d: heat(d).update(facts=heat(d)["facts"][:3]), "fewer than 10 deep facts"),
            "a number fact a page could be": (lambda d: heat(d)["slots"][num(d)["slot"]].update(lo=12),
                                              "page number or a day"),
            "a number fact a year could be": (lambda d: heat(d)["slots"][num(d)["slot"]].update(lo=1990, hi=2010),
                                              "holds a year"),
            "a number fact its text writes": (lambda d: heat(d)["front"].append(
                "Se kapittel %d." % heat(d)["slots"][num(d)["slot"]]["lo"]), "an integer its document writes"),
            "two number ranges that overlap": (lambda d: heat(d)["slots"][num(d)["slot"]].update(lo=65, hi=4900),
                                               "overlaps slot"),
            "a choice option elsewhere": (lambda d: bank(d)["lines"].append(
                "Velg " + heat(d)["slots"][choice(d)["slot"]]["options"][0] + " om natten."),
                "a choice option appears elsewhere"),
            "a number's unit not after it": (lambda d: heat(d)["slots"][num(d)["slot"]].update(unit="liter"),
                                             "the number's unit"),
            "a duration's unit written twice": (
                lambda d: [f.update(line=f["line"].replace("{%s}" % f["slot"], "{%s} %s" % (f["slot"],
                           UNIT_WORDS["no"][heat(d)["slots"][f["slot"]]["unit"]])))
                           for f in heat(d)["facts"] if f["type"] == "duration"], "repeats the duration's unit"),
            "an amount in a row with no currency": (lambda d: fam(d)["lines"].append({"row": ["Sum", "{markup}"]}),
                                                    "no currency or a label"),
            "a bank line with a digit": (lambda d: bank(d)["lines"].append("Vent i 5 sekunder."), "holds a digit"),
            "a bank of 39 lines": (lambda d: bank(d).update(lines=bank(d)["lines"][:39]), "fewer than 40"),
            "a bank line twice": (lambda d: bank(d)["lines"].append(bank(d)["lines"][0]), "a line twice"),
            "a bank of another language": (lambda d: bank(d).update(lang="en"), "in another language"),
            "a bank no entry uses": (lambda d: d["banks"].update(spare={"lang": "no", "lines": ["Hei."] * 1}),
                                     "no entry uses it"),
            "a chapter heading with a digit": (lambda d: heat(d)["chapters"][0].update(h="Kapittel 3"), "chapters"),
            "a title with odd marks": (lambda d: heat(d).update(title="Brukerh" + chr(0xE5) + "ndbok!"),
                                       "plain marks"),
            "an unknown top key": (lambda d: d.update(extra=[]), "top: keys"),
            "text facts over a tenth": (text_facts, "more than a tenth"),
        }
        self.assertEqual(TextRules(self.s, self.doc, load_raw()).run(), [])
        for what, (change, expect) in cases.items():
            with self.subTest(what=what):
                problems = self.problems(change)
                self.assertTrue(any(expect in p for p in problems), (what, problems))


if __name__ == "__main__":
    unittest.main()
