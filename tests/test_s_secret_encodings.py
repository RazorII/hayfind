"""test_s_secret_encodings.py: a key in a text file that isn't UTF-8, from the file to the stored text.

    scripts/run-tests.sh test_s_secret_encodings

The secret scan reads what the files reader made of the bytes. A Latin-1 file with an accented comment and a UTF-16 one,
with its mark and without, each hold an invented key: a whole collect stores the words around it, and a mark in the
key's place. Invented files under a temp HOME; every program is a child process on this interpreter.
"""
from __future__ import annotations

import codecs
import secrets
import string
import tempfile
import unittest

from _harness import SRC, require_temp_home     # noqa: E402

require_temp_home("test_s_secret_encodings")

import _scanners          # noqa: E402
from _removal_checks import Base, yes          # noqa: E402
from hayfind import redact as X          # noqa: E402
from hayfind.readers import charset, page          # noqa: E402

ALNUM = string.ascii_letters.replace("l", "").replace("L", "") + string.digits
E_ACUTE, U_UMLAUT = chr(0xe9), chr(0xfc)
ORDERS = (("little", codecs.BOM_UTF16_LE, "utf-16-le"), ("big", codecs.BOM_UTF16_BE, "utf-16-be"),
          ("little, no mark", b"", "utf-16-le"), ("big, no mark", b"", "utf-16-be"),
          ("32, little", codecs.BOM_UTF32_LE, "utf-32-le"), ("32, big", codecs.BOM_UTF32_BE, "utf-32-be"),
          ("32, little, no mark", b"", "utf-32-le"), ("32, big, no mark", b"", "utf-32-be"))
# Lines of languages whose letters have few zero bytes: Russian, Chinese, Japanese.
LINES = ("\u041f\u0440\u0438\u0432\u0435\u0442, \u043c\u0438\u0440. ", "\u4f60\u597d\uff0c\u4e00\u676f\u8336\u3002\n",
         "\u3053\u3093\u306b\u3061\u306f\u300c\u4e16\u754c\u300d\n")


@unittest.skipUnless(_scanners.have(_scanners.SCANNER), "needs Betterleaks or gitleaks")
class OtherEncodings(Base):
    name = "settings.txt"

    def stored(self, encode, which="text"):
        """What a collect stores of a settings file `encode` made the bytes of, its key as KEY."""
        pat = "ghp_" + "".join(secrets.choice(ALNUM) for _ in range(36))       # GitHub's token shape, random
        text = "# cl%s du caf%s, f%sr das B%sro\nname = kettle\ntoken = %s\ncolour = blue\n" % (
            E_ACUTE, E_ACUTE, U_UMLAUT, U_UMLAUT, pat)
        p = self.home / "Docs" / self.name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(encode(text))
        self.rows(yes(self.home / "Docs"))
        self.collect()
        got = self.sql("SELECT %s FROM chunks" % which)[0][-1]
        self.assertNotIn(pat[4:], got)
        self.assertEqual(self.holding(pat, pat.encode("utf-16-le").decode("ascii")), [])
        return got

    def check(self, encode, comment="# cl%s du caf%s, f%sr das B%sro\n" % (E_ACUTE, E_ACUTE, U_UMLAUT, U_UMLAUT)):
        got = self.stored(encode)
        self.assertIn(comment, got)
        self.assertIn("name = kettle\ntoken = [redacted: github-pat]\ncolour = blue", got)

    def test_latin_1(self):
        """Read as UTF-8: the accents are lost, the key is found."""
        self.check(lambda t: t.encode("latin-1"), "# cl_ du caf_, f_r das B_ro\n".replace("_", chr(0xfffd)))

    def test_utf_16_and_32(self):
        for name, mark, codec in ORDERS:
            with self.subTest(order=name):
                self.check(lambda t: mark + t.encode(codec))

    def test_letters_with_few_zero_bytes(self):
        """Without a mark: the text is read as it was written, and one in an older set with a stray zero isn't."""
        for line in LINES:
            for codec in ("utf-16-le", "utf-16-be", "utf-32-le", "utf-32-be"):
                with self.subTest(line=ascii(line), codec=codec):
                    text = line * 500 + "\ntoken = kettle\n"
                    self.assertEqual(charset.plain(text.encode(codec)), text)
            for codec in ("cp1251", "gbk", "shift_jis", "cp874", "utf-8"):
                raw = (line * 500).encode(codec, "ignore")
                for at in (100, 101):
                    self.assertIsNone(charset.wide(raw[:at] + b"\0" + raw[at:]), (ascii(line), codec))

    def test_another_encoding_further_on(self):
        """UTF-8 first and UTF-16 or UTF-32 at the end, as two programs that write to one log leave it; and Chinese in
        which no zero byte tells what it is before the key's."""
        for codec in ("utf-16-le", "utf-16-be", "utf-32-le", "utf-32-be"):
            with self.subTest(codec=codec):
                got = self.stored(lambda t: b"the kettle is blue\n" * 400 + t.encode(codec), "MAX(text)")
                self.assertIn("name = kettle\ntoken = [redacted: github-pat]\ncolour = blue", got)
        got = self.stored(lambda t: ("\u4f60\u597d\u4e16\u754c" * 2000 + "\n" + t).encode("utf-16-le"),
                          "MAX(rowid), text")
        self.assertIn("token = [redacted: github-pat]", got)

    def test_zeros_nothing_explains(self):
        """Such a file is kept by its name only; one long run of them is a hole in a log, whose text is read."""
        got = self.stored(lambda t: ("\0\0\0\0\0".join(t)).encode())
        self.assertRegex(got, r"\AFile: \S*settings\.txt\Z")
        self.assertEqual(charset.plain(b"\0" * 5000 + b"the kettle"), "\0" * 5000 + "the kettle")

    def test_a_list_with_zeros_between_its_names(self):
        """Names or fields of a fixed length: the zeros are blanks. A word among them cut into pieces of one, two or
        three letters still keeps the file by its name only."""
        names = ["kettle", "rake", "spout", "lamp", "a", "barrow"] * 60
        self.assertEqual(charset.plain("\0".join(names).encode()), " ".join(names))
        self.assertEqual(charset.plain(b"".join(n.encode().ljust(10, b"\0") for n in names)), " ".join(names) + " ")
        pat = "ghp_" + "".join(secrets.choice(ALNUM) for _ in range(36))
        for gap in (1, 3, 4, 5, 9, 20):
            for part in ("%s", "%s ", "\n%s"):
                with self.subTest(gap=gap, part=part):
                    word = ("\0" * gap).join(part % c for c in pat)
                    got = charset.plain("\0".join(names + [word] + names).encode())
                    if pat not in got:
                        self.assertEqual(got, "")
            for size in (2, 3):
                with self.subTest(gap=gap, size=size):
                    word = ("\0" * gap).join(pat[i:i + size] for i in range(0, len(pat), size))
                    self.assertEqual(charset.plain("\0".join(names + [word] + names).encode()), "")
        got = self.stored(lambda t: "\0".join(names).encode() + b"\0" + t.encode())
        self.assertIn("kettle rake spout", got)
        self.assertIn("token = [redacted: github-pat]", got)

    def test_lines_in_utf_16_all_through_a_log(self):
        """Every fifth: the others aren't UTF-16."""
        lines = ["line %d of the log\n" % i for i in range(200)]
        for codec in ("utf-16-le", "utf-16-be"):
            raw = b"".join(t.encode(codec if i % 5 == 0 else "utf-8") for i, t in enumerate(lines))
            with self.subTest(codec=codec):
                self.assertEqual(charset.plain(raw).replace("\0", ""), "".join(lines))
                got = self.stored(lambda t: raw + t.encode(codec), "MAX(text)")
                self.assertIn("token = [redacted: github-pat]", got)

    def test_a_text_with_zeros_from_another_reader(self):
        """The scan itself puts such letters together, whatever it was that read them."""
        pat = "ghp_" + "".join(secrets.choice(ALNUM) for _ in range(36))
        with tempfile.TemporaryDirectory() as d:
            got = X.scan_and_redact([(0, "a b\0c " + "\0".join("token = %s ok" % pat))], d)[0]
        self.assertEqual(got[0], "a b c token = [redacted: github-pat] ok")

    def test_a_page_in_utf_16(self):
        """By the page's reader alone: the same text as in UTF-8, so the scan finds in it what it finds there."""
        p, html = self.w.base / "settings.html", "<h1>caf%s</h1><pre>token = kettle</pre>" % E_ACUTE
        p.write_text(html, encoding="utf-8")
        want = page.text(str(p)).text
        self.assertIn("token = kettle", want)
        for name, mark, codec in ORDERS:
            with self.subTest(order=name):
                p.write_bytes(mark + html.encode(codec))
                self.assertEqual(page.text(str(p)).text, want)

    def test_one_stored_letter_by_letter_is_read_once_more(self):
        """An earlier version read UTF-16 as UTF-8: every letter with a blank beside it, the key too."""
        p = self.w.base / "earlier.py"
        p.write_text("import sys\nsys.path.insert(0, %r)\nfrom hayfind import collect\n"
                     "from hayfind.readers import charset, files\ncharset.wide = lambda raw: None\n"
                     "charset.together = lambda t: t\n"
                     "charset.plain = lambda raw: raw.decode('utf-8', 'replace')\n"
                     "files.wide_again = lambda db: None\nsys.exit(collect.main(['--json']))\n" % str(SRC),
                     encoding="utf-8")
        text = "colour = blue\ntoken = ghp_%s\n" % "".join(secrets.choice(ALNUM) for _ in range(36))
        self.write("Docs/plain.txt", words="a b c d e f g h i j k, said the kettle")
        (self.home / "Docs" / "settings.txt").write_bytes(text.encode("utf-16"))
        self.rows(yes(self.home / "Docs"))
        self.assertEqual(self.w.run(str(p))[0], 0)
        texts = "SELECT c.text FROM chunks c JOIN documents d USING(doc_id) WHERE d.path LIKE '%settings.txt'"
        self.assertIn("t o k e n", self.sql(texts)[0][0])
        kept = self.sql("SELECT chunk_id FROM chunks WHERE doc_id LIKE '%plain.txt'")
        self.collect()
        self.assertIn("t o k e n", self.sql(texts)[0][0])            # read by this version's rules, it says
        self.sql("DELETE FROM meta WHERE key='scanned_by'")
        self.collect()
        self.assertIn("token = [redacted: github-pat]", self.sql(texts)[0][0])
        self.assertEqual(self.sql("SELECT chunk_id FROM chunks WHERE doc_id LIKE '%plain.txt'"), kept)


if __name__ == "__main__":
    unittest.main()
