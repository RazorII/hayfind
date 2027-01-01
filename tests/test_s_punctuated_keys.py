"""test_s_punctuated_keys.py: a key goes also where closing punctuation comes right after it, and the punctuation stays.

    scripts/run-tests.sh test_s_punctuated_keys

Most of gitleaks' rules want a blank, a quotation mark or the text's end right after a key. The scan reads a text that holds
closing punctuation after what may be a key a second time with blanks for it (redact._closings); after a key with a
beginning of its own one mark counts whatever follows it, and <, &, #, @ and what isn't ASCII as well (redact._inner). A
blank gitleaks doesn't know, such as one that doesn't break, counts as an ordinary one. TestTest, without
gitleaks: which punctuation, after which words, and the way back. TestRules: every rule of the gitleaks that runs which asks
for such an end is covered. TestKeys: every kind and every mark, plain and with Markdown's escapes, in the middle of a
sentence, at a line's end and at the text's. TestOrdinary: texts that stay as they are. The texts are invented and the keys
random: never a real secret; no line of this file spells a key's marker out.

stdlib only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import random
import re
import string
import time
import unittest

import test_s_escaped_keys as E          # its temp home first
import _scanners          # noqa: E402
import test_s_fragment_cuts as F         # noqa: E402

from hayfind import common as C          # noqa: E402
from hayfind import redact as X          # noqa: E402
from hayfind import redact_rules as R          # noqa: E402

B, rnd, escaped = "\\", E.rnd, E.escaped
LOWER = "abcdefghijkmnopqrstuvwxyz"
NUMBER = (string.digits * 2)[:16]
MARKS = ".,:!?)]}>*~|" + B + "\u201d\u2019\u00bb\u201c\u2018\u00ab\u203a\u2039\u2026"
SEVERAL = ("**", "**,", ").", "~~", "...", ".)", "\u201d.", "**" + B)
BLANKS = [chr(c) for c in [0xA0, 0x2028, 0x2029, 0x202F, 0x3000, 0xFEFF] + list(range(0x2000, 0x200C))]
ANY = ("#x", "@x", "\u2014on", "\u2013", "\u6f22\u5b57", "\u3002", "\u3001x", "\u2022", "\u201e", "\u00b0", "\u0301",
       "\U0001f600", "\uff09")                            # what comes right after a key with a beginning of its own
PLACES = (" and more", "\nNext line", "\r\nNext line", "", "\n")
TAIL = "(?:[\\x60'\"\\s;]|\\\\[nr]|$)"           # how the rules this is about end


def keys():
    """{kind: (what stands before it, an invented key, its rule)}, built from parts."""
    return {
        "npm": ("The word is ", "npm" + "_" + rnd(36, LOWER + string.digits), "npm-access-token"),
        "sendgrid": ("The word is ", "SG" + "." + rnd(66), "sendgrid-api-token"),
        "anthropic": ("The word is ", "sk-ant-" + "api03-" + rnd(93) + "AA", "anthropic-api-key"),
        "openai": ("The word is ", "sk-" + "proj-" + rnd(74) + "T3Blbk" + "FJ" + rnd(74), "openai-api-key"),
        "hf": ("The word is ", "hf" + "_" + rnd(34, LOWER), "huggingface-access-token"),
        "google": ("The word is ", "AI" + "za" + rnd(35), "gcp-api-key"),
        "stripe": ("The word is ", "sk" + "_live_" + rnd(24), "stripe-access-token"),
        "github": ("The word is ", "ghp" + "_" + rnd(36), "github-pat"),
        "general": ("The robot's api_token: ", rnd(12) + "7" + rnd(19) + "k", "generic-api-key"),
    }


def azure():
    return "aB" + "c4Q" + "~" + rnd(31)


class TestTest(unittest.TestCase):
    def test_which_punctuation(self):
        k = keys()["npm"][1]
        for m in list(MARKS) + list(SEVERAL) + BLANKS:
            for rest in PLACES + ('" he said', B + "nNext", "`"):
                if m.endswith(B) and rest[:1] in tuple('"`'):
                    continue                             # an escape
                t = "It is " + k + m + rest
                v = X._plain(t)
                self.assertIsNotNone(v, (m, rest))
                self.assertEqual(v.text, "It is " + k + " " * len(m) + rest, (m, rest))
                self.assertTrue(X.read_twice(t) and X.key_before_mark(t))
        for end in (".x", ",x", "*x", "<", "</b>", "&", "&x=1", ",2026-01-01", "|b", "),(", ":x") + ANY + ("\u00a0x", "\u200bx"):
            # one mark, whatever follows
            t = "It is " + k + end
            self.assertEqual(X._plain(t).text, "It is " + k + " " + end[1:], end)
            self.assertTrue(X.read_twice(t) and X.key_before_mark(t), end)
        for end in (" ", "\n", '"', "'", ";", "`", "", "-", "=", "_", "/", "+", B + "n"):
            t = "It is " + k + end
            self.assertIsNone(X._plain(t), end)
            self.assertFalse(X.read_twice(t) or X.key_before_mark(t), end)

    def test_after_which_words(self):
        for t in ("api_token: abc4defghi.", "token=abc4defghi,", "(token => 'abc4defghi.')", "key = %s." % NUMBER,
                  "https://example.com/?token=abc4defghi)", "secret||abc4defghi|"):
            self.assertTrue(X.key_before_mark(t), t)
        for t in ("A sentence. Another, with (brackets), and **bold**.", "On 2026-10-01, at 10:15:30.", "See /usr/share/x1.txt.",
                  "file: docs/plan-2026-10.md, then", "https://example.com/robot-2026-10-01.html.", "call: 0123456789.",
                  "value: understanding.", "The word abc4defghijkl.", "[redacted: 1password-secret-key].", "x" * 40 + "."):
            self.assertFalse(X.read_twice(t), t)

    def test_a_key_known_only_by_the_sign_before_it(self):
        """White space or the end has to follow the mark, as before; a blank of any kind is white space."""
        for c in BLANKS:
            for t in ("api_token: abc4defghi%sx", "token=abc4defghi%s", "key = 0123456789012345.%sx"):
                v = X._plain(t % c)
                self.assertTrue(X.read_twice(t % c) and " " in v.text[-4:], (t, ascii(c)))
        for c in ("\u2014", "\u3002", "\u00e9", "\u6f22"):
            self.assertFalse(X.read_twice("api_token: abc4defghi%sx" % c), ascii(c))
        for t in ("api_token: abc4defghi,x", "token=abc4defghi&x=1", "token=abc4defghi</b>", "key = %s.x" % NUMBER):
            self.assertFalse(X.read_twice(t), t)

    def test_a_mark_that_belongs_to_the_key(self):
        """A dot, a ~ or a | inside a key of a kind that has them there isn't the one after it."""
        for k in (keys()["sendgrid"][1][:25] + "." + rnd(43), "ey" + rnd(20) + "." + "ey" + rnd(30) + "." + rnd(30),
                  "abc" + "4Q" + "~" + rnd(31), "1" * 15 + "|" + rnd(27), "hv" + "s." + rnd(95)):
            self.assertIsNone(X._plain("It is %s and more" % k), len(k))
            v = X._plain("It is %s,x and more" % k)
            self.assertEqual(v.text, "It is %s x and more" % k)

    def test_the_way_back(self):
        """Every character stands where the view says, blanks for the punctuation, and a finding ends before it."""
        k = keys()["npm"][1]
        for t in ("\u00e9 %s**, x" % k, escaped("a_b \U0001d11e %s**, x" % k), "%s. %s)." % (k, k)):
            v = X._plain(t)
            at = v.text.index("npm")
            self.assertEqual(v.blanks[0][0], at + 40)
            for e in (at + 40, at + 41):                   # without and with the blank a rule's match takes in
                a, z = v.back(at, v.key_end(at, e))
                self.assertEqual(X._ESCAPES.sub("", t[a:z] + "x")[:-1], k)
            for i, c in enumerate(v.text):
                a, z = v.back(i, i + 1)
                self.assertIn(c, (t[a:z], " "))

    def test_a_mark_before_an_azure_key(self):
        """That rule asks for a sign before its key as well."""
        k = azure()
        for m in "*|[{~#@;.!<\u201e\u201c\u00ab\u2014\u00a0\u6f22":
            for rest in (m, " and more"):
                v = X._plain("It is %s%s%s" % (m, k, rest))
                self.assertEqual(v.text[:7 + len(k)], "It is  " + k, ascii(m))
                self.assertEqual((v.key_start(6, 7 + len(k)), v.key_start(7, 7 + len(k)), v.key_start(3, 9)), (7, 7, 3))
        for t in ("It is %s and more", "It is (%s and more", "%s and more", "x%s and more"):
            self.assertIsNone(X._plain(t % k), t)
        self.assertIsNone(X._plain("**%s and more" % keys()["npm"][1]))
        self.assertIsNone(X._plain("It is |ab.%s and more" % keys()["npm"][1]))       # no other kind

    def test_long_texts_are_read_once(self):
        k = keys()["npm"][1]
        for unit, more in (("a1", k), (".", k), ("**.x", k), (k + ",", "x"), (k + "=", "x"), (k[:20], ",x"),
                           ("ey" + "a" * 17 + ".", ",x"), (k + ". ", ""), ("=a", "1234567890."), (":", "x"),
                           ("|1", "."), ("ey", "."), ("s.", "."), ("sc_abcde", "."),
                           ("*abc4Q~", "x"), ("\u00a0", "x"), (k + "\u00a0", "x"), ("abc4Q~" + "a" * 31, ".")):
            t = unit * (400000 // len(unit)) + more
            t0 = time.process_time()
            X.read_twice(t)
            X._plain(t)
            self.assertLess(time.process_time() - t0, 10, unit)
        t = k + "." * 400000 + "x"                         # no blank after them
        t0 = time.process_time()
        self.assertTrue(X.read_twice(t))
        self.assertLess(time.process_time() - t0, 10)


def drawn(p, rand):
    """A text that a parsed pattern matches, drawn with `rand`; repeats at their fewest."""
    out = []
    for op, av in p:
        name = str(op)
        if name == "LITERAL":
            out.append(chr(av))
        elif name == "IN":
            out.append(rand.choice([c for c in string.ascii_letters + string.digits + "_-+/=.|% " if _in(c, av)]))
        elif name in ("MAX_REPEAT", "MIN_REPEAT"):
            out += [drawn(av[2], rand) for _ in range(av[0])]
        elif name == "SUBPATTERN":
            out.append(drawn(av[-1], rand))
        elif name == "BRANCH":
            out.append(drawn(rand.choice(av[1]), rand))
        elif name == "ANY":
            out.append("a")
        elif name != "AT":
            raise ValueError(name)
    return "".join(out)


def _in(c, items):
    hit, neg = False, False
    for op, av in items:
        name = str(op)
        if name == "NEGATE":
            neg = True
        elif name == "LITERAL":
            hit = hit or ord(c) == av
        elif name == "RANGE":
            hit = hit or av[0] <= ord(c) <= av[1]
        elif name == "CATEGORY":
            kinds = {"CATEGORY_WORD": r"\w", "CATEGORY_DIGIT": r"\d", "CATEGORY_SPACE": r"\s", "CATEGORY_NOT_WORD": r"\W",
                     "CATEGORY_NOT_DIGIT": r"\D", "CATEGORY_NOT_SPACE": r"\S"}
            hit = hit or re.match(kinds[str(av)], c) is not None
    return hit != neg


@unittest.skipUnless(E.HAVE_GITLEAKS, "gitleaks isn't installed")
class TestRules(unittest.TestCase):
    def test_every_rule_that_asks_for_an_end(self):
        """Texts drawn from each such rule, then a full stop: each is read twice. The general rule takes nothing without a
        digit, and a drawn key of another kind that has none, or only a few digits, says nothing here."""
        rules = F.default_rules()
        if rules is None:
            self.skipTest("this gitleaks holds no default rules to read")
        rand, seen, missed = random.Random(20261225), 0, {}
        for rid, rx, _kw, _path in rules:
            if not rx or not rx.endswith(TAIL):
                continue
            seen += 1
            p, _ci = F.parse(rx[:-len(TAIL)])
            signed = "|:|=>|" in rx
            for _ in range(20):
                t = re.sub(r"(?:[\s'\"`;]|\\[nr])\Z", "", drawn(p, rand))      # one of its branches draws the end too
                last = re.split(r"[=:>,|\s'\"`]+", t)[-1].rstrip(".")        # a full stop the rule takes itself
                if signed and not (len(last) >= 10 and re.search(r"[0-9]", last)
                                   and (re.search("[A-Za-z]", last) or len(last) >= 16)):
                    continue
                if not X.read_twice("so " + t + ". And"):
                    missed.setdefault(rid, "%d characters" % len(t))
        self.assertGreater(seen, 100)
        self.assertEqual(missed, {})


    def test_the_rules_that_begin_with_a_line_break(self):
        """gitleaks places such a finding from that break on, and its end one too early (scanner.Scanner). One begins
        with a group of its own that takes one break, and none with more."""
        def first(p):
            """(whether a match of it may begin with a line break, whether it may be empty)"""
            for op, av in p:
                name = str(op)
                if name == "AT":
                    continue
                if name == "SUBPATTERN":
                    got = first(av[-1])
                elif name == "BRANCH":
                    each = [first(x) for x in av[1]]
                    got = any(x for x, _e in each), any(e for _x, e in each)
                elif name in ("MAX_REPEAT", "MIN_REPEAT", "POSSESSIVE_REPEAT"):
                    x, e = first(av[2])
                    got = x, e or av[0] == 0
                elif name == "IN":
                    got = _in("\n", av), False
                else:
                    got = name == "LITERAL" and av == 10 or name == "NOT_LITERAL" and av != 10, False
                if got[0] or not got[1]:
                    return got
            return False, True
        rules = F.default_rules()
        if rules is None:
            self.skipTest("this gitleaks holds no default rules to read")
        all_ = [(i, rx) for i, rx, _kw, _path in rules if rx] + [(r["id"], r["regex"]) for r in R.RULES]
        self.assertGreater(len(all_), 220)
        self.assertEqual([i for i, rx in all_ if first(F.parse(rx)[0])[0]], ["azure-ad-client-secret"])


class TestKeys(E.Scans):
    def keys(self):
        """keys(), whose general one is drawn again while the scan passes over it with a blank after it: a word of
        everyday code may stand in it by chance."""
        while True:
            got = keys()
            before, k, _rule = got["general"]
            if k not in self.scan([before + k + " and more"])[0][0]:
                return got

    def check(self, marks, rests, escapes):
        for kind, (before, k, rule) in self.keys().items():
            cases = [(m, r) for m in marks for r in rests]
            how = escaped if escapes else str
            got = self.scan([how(before + k + m + r) for m, r in cases])
            for (m, r), (red, n, rules) in zip(cases, got):
                with self.subTest(kind=kind, mark=m, rest=r, escapes=escapes):
                    self.assertIsNotNone(red, rules)
                    self.assertNotIn(k[8:], red.replace(B, ""))
                    if kind == "general":                # its rule takes in the word before; its key may end with dots,
                        rest = how(m + r) if m.strip(".") else r.strip()     # and then the blank goes as well, as ever
                        self.assertTrue(red.endswith(rest), (red, rest))
                        continue
                    ends = {how(m + r)}
                    if m[0] == ")" and not escapes and _scanners.SCANNER.name == "betterleaks":
                        ends.add(m[1:] + r)              # some of its rules take the bracket in, as a quotation mark
                    start = how(before) + "[redacted: %s]" % rule
                    self.assertIn((red, n, rules), [(start + e, 1, [rule]) for e in ends])

    def test_every_mark_everywhere(self):
        self.check(MARKS, PLACES, False)

    def test_every_mark_with_escapes(self):
        self.check(MARKS, PLACES, True)

    def test_several_marks(self):
        for escapes in (False, True):
            self.check(SEVERAL, PLACES, escapes)

    def test_every_blank(self):
        """After a key of any kind, whatever follows, with a mark before it or without."""
        self.check(BLANKS, ("and more", " x", "", "\n"), False)
        self.check(["." + c for c in BLANKS], ("and more",), False)

    def azure(self, cases):
        """[(before, after)] -> what the scan makes of an Azure key between them, the mark for it written KEY."""
        k = azure()
        out = []
        for (red, n, rules), (a, z) in zip(self.scan([a + k + z for a, z in cases]), cases):
            self.assertEqual((red is None, n, rules), (False, 1, ["azure-ad-client-secret"]), ascii((a, z)))
            self.assertNotIn(k[8:], red)
            out.append(red.replace("[redacted: azure-ad-client-secret]", "KEY"))
        return out

    def test_a_key_at_the_start_of_a_line(self):
        """The line break its rule takes in stays, and so does the rest of the line."""
        for before in ("One two.\n", "One two.\r\n", "One\n\n", "\n", ""):
            rests = [z + tail for z in ("\u201d", "\u2019", "\u2014", "\u00a0", "**", "\u6f22") for tail in
                     (" omega end, more words here", " omega end\nand a line")]
            self.assertEqual(self.azure([(before, z) for z in rests]), [before + "KEY" + z for z in rests], ascii(before))
            rests = [z + " omega end, more words here\nand a line" for z in (",", ")", " ", "<")]    # its rule takes one in
            self.assertEqual(self.azure([(before, z) for z in rests]), [before + "KEY" + z[1:] for z in rests], ascii(before))
            self.assertEqual(self.azure([(before, z) for z in ("", "\n", "\nnext", "\r\nnext", '"')]),
                             [before + "KEY" + z for z in ("", "\n", "\nnext", "\nnext", "")], ascii(before))
            # A period may belong to such a key, so the rule takes it in, and the blank after it.
            self.assertEqual(self.azure([(before, ". omega end\nand a line")]), [before + "KEYomega end\nand a line"])

    def test_a_mark_before_the_key(self):
        cases = [("We took " + a, z + " omega end") for a, z in (
            ("**", "**"), ("|", "|"), ("[", "]"), ("~~", "~~"), ("\u201e", "\u201c"), ("\u201c", "\u201d"),
            ("\u2014", "\u2014"), ("#", "."), ("{", "}"))]
        self.assertEqual(self.azure(cases), [a + "KEY" + z for a, z in cases])

    def test_a_mark_and_then_anything(self):
        """A row of a CSV file, a table's cell without blanks, a link, a page's source: the key goes and all around it stays."""
        around = (("name,", ",2026-01-01"), ("|a|", "|b|"), ("https://example.com/a?key=", "&x=1"), ("<b>", "</b>")) + tuple(("x ", z) for z in ANY)
        for kind, (_before, k, rule) in keys().items():
            if kind == "general":                        # known only by the word before it
                continue
            got = self.scan([a + k + z for a, z in around])
            for (a, z), (red, n, rules) in zip(around, got):
                with self.subTest(kind=kind, before=a):
                    self.assertIsNotNone(red, rules)
                    self.assertNotIn(k[8:], red)
                    self.assertTrue(red.endswith("]" + z), red)
                    if a != "https://example.com/a?key=":     # another rule may take a link's in as well
                        self.assertEqual((red, n, rules), (a + "[redacted: %s]" % rule + z, 1, [rule]))

    def test_every_place_of_a_document(self):
        k = [keys()["npm"][1] for _ in range(4)]
        kept, _stats = self.docs(E.doc("file", "file:a.md", ["a.md\nThe word is %s." % k[0]], title="Of %s, a plan" % k[1],
                                       extra={"pdf_title": "The (%s)" % k[2]}, links=[C.Link("https://example.com/%s." % k[3], "x", None)]))
        d, = kept
        said = repr((d.title, d.extra, d.links, [c.text for c in d.chunks]))
        self.assertEqual([x for x in k if x in said], [])
        self.assertTrue(d.chunks[0].text.endswith("The word is [redacted: npm-access-token]."))

    def test_in_windows_cut_from_one_text(self):
        rand = random.Random(6)
        words = lambda n: "".join(rand.choice(E.WORDS) + rand.choice((" ", " ", ".\n")) for _ in range(n))[:n]
        for at in (C.WINDOW - 200, C.WINDOW - 60, C.WINDOW - 20):
            k = keys()["anthropic"][1]
            chunks = ["a.md\n" + w for w in C.windows(words(at)[:-1] + " " + k + "**, " + words(3000))]
            self.assertGreater(len(chunks), 1)
            kept, _stats = self.docs(E.doc("file", "file:a.md", chunks))
            stored = "\n".join(c.text for c in kept[0].chunks)
            self.assertFalse(k[13:30] in stored or k[-20:] in stored, at)


ORDINARY = {
    "prose": "On 2026-10-01, at 10:15:30, the lamp (no. 4711-22) came: \u201cIt works.\u201d **Really?** Yes\u2026",
    "paths": "See docs/plan-2026-10-01.md, src/a1/b2_c3.py: line 12; https://example.com/a1b2c3d4e5f6?page=12345678901.",
    "table": "| id | sum |\n|----|----|\n|a1b2c3d4e5|1234567890123|\n",
    "code": "x = compute_value2(first_value1, second=third_value3), y: List[int32_value]; z = {'width_px': 1234567890}.",
    "hash": "commit 3f786850e387550fdab836ed7e6dc881de23001b. sha256: 9 files, 12 changes!",
    "latex": r"$\alpha_{12} = \frac{a1b2c3d4e5}{2}$, and \cite{robin2026garden}.",
}


class TestOrdinary(E.Scans):
    def test_nothing_is_lost(self):
        for kind, t in ORDINARY.items():
            with self.subTest(kind=kind):
                (red, n, rules), = self.scan([t])
                self.assertEqual((red, n, rules), (t, 0, []))

    def test_a_text_without_such_a_word_is_read_once(self):
        k = keys()["npm"][1]
        got, real = [], X._stage_and_scan
        self.addCleanup(setattr, X, "_stage_and_scan", real)
        X._stage_and_scan = lambda work, name, staged, *a: got.append(len(staged)) or real(work, name, staged, *a)
        self.scan(["A lamp, a (table), and a kettle."] * 5)
        self.scan(["A lamp."] * 4 + ["It is %s." % k])
        self.assertEqual(got[:2], [5, 6], got)           # and what the second pass reads


if __name__ == "__main__":
    unittest.main()
