"""test_s_password_names.py: files called just "Passwords" or the like (denylist.just_passwords), and what the guard
refuses by name as before.

Every file is invented and holds nothing. stdlib only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import os
import subprocess
import sys
import unicodedata
import unittest
from unittest import mock

import _kinds_tree as T
from _kinds_tree import C, F
from hayfind import denylist as DL
from hayfind import derived as D
from hayfind import guard as G
from hayfind.readers import tables_guard as TG
from test_s_collect import fts_hits

TEXT = "Name | Remark\nBed | the quincewort corner"
ALL = (".xlsx", ".csv", ".pptx", ".key", ".pages", ".numbers", ".ods", ".zip")


class Names(unittest.TestCase):
    def test_just_that(self):
        for n in ("Passwords", "password", "LOGINS", "Secrets", "credentials", "Passwords 2026", "Passwords (1)",
                  "Passwords [2]", "2026-01-03 Logins", "Logins copy", "Logins copy 3",
                  "Copy of Passwords", "Passwörter", "Passwörter Kopie 2", "Kopie von Zugangsdaten", "Kennwort",
                  "jelszavak", "Jelszó (2)", "jelszó másolata", "contraseñas", "Contrasenas copia", "claves",
                  "credenciales", "mots de passe", "Mot de passe - copie", "identifiants", "passord",
                  "Logins & Passwords", "login_data"):
            for form in ("NFC", "NFD"):
                with self.subTest(n, form=form):
                    self.assertTrue(DL.just_passwords(unicodedata.normalize(form, n)))

    def test_written_so_that_it_only_looks_like_that(self):
        """What nobody sees in a name, and letters of full width, don't make it another name."""
        wide = "".join(chr(ord(c) + 0xFEE0) for c in "Passwords")
        for n in ["Pass" + chr(x) + "words" for x in (0x200B, 0xAD, 0x2060, 0xFEFF, 0x202E, 0x34F, 0xFE0F, 0x3164, 0xE0101)] + [
                wide, chr(0x200E) + "Passwords 2026", "P" + chr(0xAD) + "asswo" + chr(0x200B) + chr(0x308) + "rter"]:
            with self.subTest(ascii(n)):
                self.assertTrue(DL.just_passwords(n))
        self.assertFalse(DL.just_passwords(chr(0x200B)))
        self.assertFalse(DL.just_passwords(wide + " policy"))

    def test_more_words(self):
        more = DL.phrases(("quince wort, larkspur",))
        for n, told in (("Larkspur (2)", True), ("Quince-Wort copy", True), ("quince", False), ("Passwords", True)):
            self.assertEqual(DL.just_passwords(n, more), told, n)
        self.assertFalse(DL.just_passwords("Larkspur"))
        glued = DL.phrases(("marrow",))
        for n, told in (("marrowlarkspur", True), ("Marrow larkspur", True), ("larkspur marrow", True), ("marrow", False),
                        ("marrowpasswords", True), ("larkspurmarrow", False), ("marrowpeas", False)):
            self.assertEqual(DL.just_passwords(n, more, glued), told, n)
        self.assertFalse(DL.just_passwords("marrowpasswords"))

    def test_more_than_that(self):
        for n in ("Secrets of the Universe", "Password policy", "Login page texts", "copy", "Copy of", "2026", "", "()",
                  "Passwordsx", "Trade secrets", "mot", "datos", "Geheimnisse der Alpen", "Schedule"):
            with self.subTest(n):
                self.assertFalse(DL.just_passwords(n))


class Files(unittest.TestCase):
    def test_not_opened(self):
        with T.Tree(on=ALL) as t:
            shut = ["Passwords 2026.xlsx", "Passwords (1).csv", unicodedata.normalize("NFD", "Passwörter.xlsx"),
                    "Logins copy.pptx", "Zugangsdaten.pages", "claves.numbers", "Passwords.key",
                    "Passwords.csv.xlsx", "Pass" + chr(0x200B) + "words.xlsx", "secrets.txt.key",
                    TG.FILE_COPIES + TG.FILE_NAMES.split(", ")[0] + ".xlsx"]
            for n in shut:
                t.zip("a/" + n, TEXT)
            t.zip("a/Secrets of the Universe.pptx", "larkspur in the north")
            t.write("a/Passwords.md", "# Beds\n\nWords about the marrowfat peas in the garden and nothing else.\n")
            opened, real = [], G.safe_open

            def opens(p, *a, **kw):
                opened.append(os.path.basename(str(p)))
                return real(p, *a, **kw)
            with mock.patch.object(G, "safe_open", opens):
                r = t.run()
            self.assertEqual((t.reader.calls, r.get("errors", 0)), (["Secrets of the Universe.pptx"], 0))
            self.assertEqual([n for n in shut if n in opened], ["Passwords.key", "secrets.txt.key"])   # is it a key?
            self.assertEqual((fts_hits(t, "quincewort"), fts_hits(t, "larkspur"), fts_hits(t, "marrowfat")), (0, 1, 1))
            for n in shut:
                rel = "a/" + C.nfc(n)
                self.assertEqual(t.text(rel), "File: " + rel)
            self.assertGreater(fts_hits(t, "claves"), 0)
            r = t.run()
            self.assertEqual((t.reader.calls, r.get("docs_changed", 0)), ([], 0))

    def test_an_ending_of_its_own(self):
        for n, told in (("Passwords.csv.xlsx", True), ("Passwords.TXT.zip", True), ("Logins.xls.csv", True),
                        ("Passwords.csv.tsv.xlsx", False), ("Passwords.larkspur.xlsx", False), ("Beds.csv.xlsx", False)):
            self.assertEqual(F._shut_by_name("a/" + n, F.K.KINDS[F._ending(n)].kind), told, n)

    def test_words_of_the_check_for_tables(self):
        """tables_guard brings the Thai ones. They're looked up when such a file is met, not when hayfind starts."""
        names, copy = TG.FILE_NAMES.split(", "), TG.FILE_COPIES
        self.assertEqual((len(names), len(set(names)), len(copy.split(", "))), (13, 13, 1))
        shut = lambda n: F._shut_by_name("a/%s.xlsx" % n, "sheet")
        for w in names:
            for n in (w, w + " 2026", w + " (2)", copy + w, copy + " " + w + "_1", w + " " + copy, w + ".csv",
                      "Passwords " + w, w[:2] + chr(0x200B) + w[2:]):
                for form in ("NFC", "NFD", "NFKC"):
                    self.assertTrue(shut(unicodedata.normalize(form, n)), ascii(n))
            for n in (w + w[:3], w + " policy", copy + w + w[:3], w[:-1]):
                self.assertFalse(shut(n), ascii(n))
        for w in (copy, copy + copy, copy + "larkspur", TG._TH_PASSWORD_WEAK, *TG._TH_SECRET.split(", "),
                  *TG._TH_NUMBER.split(", "), *TG._TH_USER.split(", "), *TG._TH_ADDRESS_ALONE.split(", ")):
            self.assertFalse(shut(w), ascii(w))
        self.assertTrue(shut(copy + "Passwords"))
        out = subprocess.run([sys.executable, "-B", "-c", "import sys; from hayfind.readers import files; "
                              "print('hayfind.readers.tables_guard' in sys.modules)"], stdout=subprocess.PIPE)
        self.assertEqual(out.stdout.split(), [b"False"])

    def test_private_keys(self):
        """None gets a document by its name: neither one called so, nor one that is only in iCloud and may be one."""
        key = "-----BEGIN %s KEY-----\nAAAA\n" % "PRIVATE"
        with T.Tree() as t:
            for n in ("secret.key", "credentials.key", "passwords.key", "deploy.key"):
                t.write(n, key)
            t.run()
            self.assertEqual((t.docs(), t.reader.calls), (set(), []))
            self.assertIsNone(F.rederive("file:passwords.key", str(t.dir)))
            t.zip("logins.key", TEXT)
            real = C.is_dataless
            with mock.patch.object(C, "is_dataless", lambda st: real(st) or os.path.isfile(str(t.files_root / "logins.key"))
                                   and st.st_ino == os.lstat(str(t.files_root / "logins.key")).st_ino):
                t.run()
                self.assertEqual(t.docs(), set())
                with self.assertRaises(D.Unavailable):
                    F.rederive("file:logins.key", str(t.dir))
            t.run()
            self.assertEqual((t.docs(), t.text("logins.key")), ({"file:logins.key"}, "File: logins.key"))
            t.write("logins.key", key)
            t.run()
            self.assertEqual(t.docs(), set())

    def test_one_that_was_read_before(self):
        """The list learns a word: what the index had of the file goes. It lets one go: the file is read."""
        with T.Tree() as t:
            t.zip("Logins.xlsx", TEXT)
            with mock.patch.object(DL, "just_passwords", lambda *a: False):
                t.run()
            self.assertEqual(fts_hits(t, "quincewort"), 1)
            t.run()
            self.assertEqual((fts_hits(t, "quincewort"), t.reader.calls), (0, []))
            with mock.patch.object(DL, "just_passwords", lambda *a: False):
                t.run()
            self.assertEqual(fts_hits(t, "quincewort"), 1)

    def test_made_again(self):
        with T.Tree() as t:
            t.zip("Logins.xlsx", TEXT)
            t.run()
            staging = t.dir / "again"
            staging.mkdir()
            doc = F.rederive("file:Logins.xlsx", str(staging))
            self.assertEqual((t.reader.calls, [c.text for c in doc.chunks]), ([], ["File: Logins.xlsx"]))
            self.assertEqual(D.take(doc.doc_id, doc.content_hash), ("sheet", None))

    def test_what_the_guard_says(self):
        """No new ending is a document's for the guard: these names stay refused, those with an old one aren't."""
        with T.Tree() as t:
            top = str(t.files_root)
            said = {n: bool(G.refuse(os.path.join(top, n), False, on_disk=True)) for n in (
                "secrets.xlsx", "secrets.csv", "secrets.odp", "secret.msg", "credentials.zip", "cookies.7z",
                "credentials.tar.gz", "my-secrets.pptm", "secrets.xlsm", "server.key", "private.key")}
        self.assertEqual([n for n, x in said.items() if not x], ["secrets.xlsx", "secrets.csv"])
        self.assertEqual(DL.DOC_EXT & {"odp", "msg", "zip", "tar", "gz", "7z", "pptm", "xlsm", "ppsx", "pps"}, set())


if __name__ == "__main__":
    unittest.main()
