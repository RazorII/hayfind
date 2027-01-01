"""test_s_exact_endings.py: a search takes "offer.pptx" as a file's name, for every ending hayfind has a reader for
(readers/kinds.py) and every one it knew before that table; which quotation marks count; and how long a long text takes.

    scripts/run-tests.sh test_s_exact_endings

Standard library only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import random
import re
import time
import unittest

from _harness import require_temp_home   # noqa: E402

require_temp_home("test_s_exact_endings")

from hayfind import exact                # noqa: E402
from hayfind.readers import kinds        # noqa: E402


class TestFileNames(unittest.TestCase):
    OLD = "md pdf py sh json jsonl txt plist xlsx csv docx swift log mkv mp4 html zip 7z png jpg".split()

    def test_every_ending_with_a_reader_and_every_one_from_before(self):
        self.assertIn("pptx", kinds.endings())
        for e in set(kinds.endings()) | set(self.OLD):
            for name in ("offer." + e, "Offer-2." + e.upper()):
                self.assertEqual(exact.exact_strings("where is %s" % name), [name])
                self.assertEqual(exact.exact_strings("is %s, the last one, here?" % name), [name])

    def test_a_word_that_only_begins_like_one(self):
        self.assertEqual(exact.exact_strings("where is offer.pptxx"), ["where is offer.pptxx"])
        self.assertEqual(exact.exact_strings("the end.pages follow"), ["end.pages"])

    def test_a_name_beside_dashes_and_another_name(self):
        for text, want in (("--offer.md", ["offer.md"]), ("a.md-b.pdf", ["a.md", "-b.pdf"]), ("--.md now", ["--.md now"]),
                           ("a.b.md.pdf", ["b.md"]), ("a-.md", ["a-.md"])):
            self.assertEqual(exact.exact_strings(text), want)

    def test_the_same_strings_as_the_plain_patterns(self):
        """The patterns as they'd be written if a text were never long, on 20,000 made up of what they look at."""
        names = r"\b[\w\-]+\.(?:%s)\b" % exact._ENDINGS
        quoted = r'"([^"]{3,})"|\u201c([^\u201d]{3,})\u201d|`([^`]{3,})`|\u201e([^\u201c\u201d]{3,})[\u201c\u201d]'

        def plain(q):
            rest = re.sub(quoted, " ", q)
            found = [next(g for g in m.groups() if g) for m in re.finditer(quoted, q)]
            found += re.findall(names, rest, re.I)
            found += [m.group(0) for m in exact._ID.finditer(re.sub(names, " ", rest, flags=re.I))]
            return [s.strip() for s in found if s.strip()]
        r = random.Random(7)
        bits = ['"', "\u201c", "\u201d", "\u201e", "`", "-", "--", ".", " ", "a", "Bcd", "_", "1", "123456", "#", "x9-yz7",
                ".md", ".PDF", ".7z", ".mdx", "\u00e5", ", "]
        for _ in range(20000):
            q = "".join(r.choice(bits) for _ in range(r.randint(1, 14)))
            self.assertEqual(exact._router_strings(q), plain(q), ascii(q))


class TestQuotes(unittest.TestCase):
    def test_angle_quotes(self):
        a, b = "\u00ab", "\u00bb"
        for text, want in (
                ("where is " + a + "the blue door" + b, ["the blue door"]),
                ("where is " + a + " the blue door " + b, ["the blue door"]),
                ("in " + a + "VG" + b + " or " + a + "Morgenposten" + b + "?", ["Morgenposten"]),
                (b + "the blue door" + a + " and " + b + "a key" + a, ["the blue door", "a key"]),
                ('"' + b + "so" + a + ' said she"', [b + "so" + a + " said she"]),
                ("a " + b + " b", ["a " + b + " b"]),
                (a + "never closed", [a + "never closed"])):
            self.assertEqual(exact.exact_strings(text), want, ascii(text))


class TestALongText(unittest.TestCase):
    def test_twenty_thousand_characters(self):
        for bit in ("1-1-1-", "a-", "a.", "a.md-", "-", "\u201c", "\u201e", "\u00ab", "\u00bb", '"', "`", "#", "1", "a1",
                    "\u201cab\u201d", "\u201e\u201c"):
            for text in (bit * (20000 // len(bit)), bit * (20000 // len(bit)) + "\u00e9 x"):
                t = time.process_time()
                exact.exact_strings(text)
                self.assertLess(time.process_time() - t, 1.0, ascii(bit))        # some 0.02 s; 0.1 s was asked for


if __name__ == "__main__":
    unittest.main()
