"""test_s_reader_charset.py: which character set a text file is in (readers/charset.py).

    scripts/run-tests.sh test_s_reader_charset
"""
from __future__ import annotations

import time
import unittest

from _harness import require_temp_home, temp_tree
_T = temp_tree("ls-charset-")
require_temp_home("test_s_reader_charset")

from hayfind.readers import charset as C  # noqa: E402

WEST = ("cp1252", "mac_roman")
TEXTS = (
    (WEST, "Die Möwe saß auf dem Geländer."), (WEST, "La pièce est fermée jusqu’à jeudi."),
    (WEST, "El señor Ibáñez pagó la reparación del balcón."), (WEST, "Não há mais pães no balcão."),
    (WEST, "Gli affitti non sono più bassi; però è così."), (WEST, "Øystein kjøpte fløte på lørdag."),
    (WEST, "Räkmacka och öl på Åland"), (WEST, "Één reünie, twee cafés"),
    (WEST, "Kundennr;Straße;Größe\n17;Mühlgasse;groß\n18;Am Bühl;mäßig\n"),
    (("cp1250",), "Az őszi eső elmosta a töltést."), (("cp1250",), "Wójt gminy ogłosił przetarg na żwir."),
    (("cp1250",), "Příští schůze bude v úterý večer."), (("cp1250",), "Účet za plyn príde až budúci týždeň."),
    (("cp1250",), "Račun za struju stiže sljedeći tjedan, a plaćanje kasni."),
    (("cp1250",), "Számla;Összeg;Fizetve\nVízdíj;4200;igen\nFűtés;11900;nem\n"),
    (("cp874",), "\u0e1d\u0e19\u0e15\u0e01\u0e2b\u0e19\u0e31\u0e01\u0e15\u0e31\u0e49\u0e07\u0e41\u0e15\u0e48\u0e40"
         "\u0e21\u0e37\u0e48\u0e2d\u0e04\u0e37\u0e19"),
    (("cp874",), "\u0e43\u0e1a\u0e40\u0e2a\u0e23\u0e47\u0e08;\u0e23\u0e32\u0e04\u0e32;\u0e08\u0e48\u0e32\u0e22"
         "\u0e41\u0e25\u0e49\u0e27\n"
     "\u0e2a\u0e32\u0e22\u0e22\u0e32\u0e07;80;\u0e43\u0e0a\u0e48\n\u0e01\u0e23\u0e30\u0e16\u0e32\u0e07;45;\u0e44"
          "\u0e21\u0e48\n"))


class TestCharset(unittest.TestCase):
    def test_the_older_sets(self):
        for sets, text in TEXTS:
            for name in sets:
                self.assertEqual(C.decode(text.encode(name)), text, name)

    def test_every_thai_letter(self):
        """No words: the bytes the set has for its consonants and its vowels, three and one."""
        raw = b"17;" + b"".join(bytes((0xA1 + i % 46, 0xA1 + i * 7 % 46, 0xD2, 0xA1 + i * 5 % 46)) for i in range(46))
        self.assertEqual(C.sniff(raw + b";18\n"), "cp874")
        self.assertEqual(C.decode(raw + b";18\n"), raw.decode("cp874") + ";18\n")
        self.assertNotEqual(C.sniff(raw[:20] + b"\xff" + raw[20:]), "cp874")

    def test_unicode_with_and_without_a_mark(self):
        for sets, text in TEXTS + ((WEST, "Name,No\nrake,3\n"),):
            for name in ("utf-8", "utf-8-sig", "utf-16", "utf-16-le", "utf-16-be"):
                if "\n" in text or name[-3:] not in ("-le", "-be") or sets != ("cp874",):
                    self.assertEqual(C.decode(text.encode(name)), text, name)
            self.assertEqual(C.decode(b"\xfe\xff" + text.encode("utf-16-be")), text)

    def test_letters_with_few_zero_bytes(self):
        """UTF-16 and UTF-32 without a mark, where only the blanks have a zero byte beside them in UTF-16; and one zero
        byte in the older set makes no UTF-16 of it."""
        for text in [t.replace("\n", " ") + " " for sets, t in TEXTS if sets == ("cp874",)]:
            for name in ("utf-16-le", "utf-16-be", "utf-32-le", "utf-32-be"):
                self.assertEqual(C.plain((text * 200 + "token = kettle").encode(name)), text * 200 + "token = kettle")
            raw = (text * 200).encode("cp874")
            self.assertEqual([C.wide(raw[:n] + b"\0" + raw[n:]) for n in (100, 101)], [None, None])

    def test_a_letter_beyond_ascii_far_down(self):
        for sets, text in TEXTS[9:]:
            raw = b"17;18;19\n" * 200_000 + text.encode(sets[0])
            self.assertTrue(C.decode(raw).endswith(text), sets)
            raw = b"x" * 200_000 + b" " + text.replace("\n", " ").encode(sets[0])
            self.assertTrue(C.decode(raw).endswith(text.replace("\n", " ")), sets)

    def test_bytes_without_a_letter_are_replaced(self):
        german = "Größe;Straße;Öl\n".encode("cp1252") * 6_000
        self.assertEqual(C.decode(german + b"\x81\n")[-3:], "\n\ufffd\n")
        self.assertEqual(C.decode("a,ä".encode("utf-16")[:-1])[-1], "\ufffd")
        self.assertEqual(C.decode(b""), "")

    def test_a_long_file_takes_no_time(self):
        for raw in (b"\xe4" * 8_000_000, b"\xe4\n" * 4_000_000, b"\n" * 8_000_000 + b"\xe4",
                    b"a\n" * 4_000_000 + b"\xe4"):
            t = time.monotonic()
            C.sniff(raw)
            self.assertLess(time.monotonic() - t, 5)


if __name__ == "__main__":
    unittest.main()
